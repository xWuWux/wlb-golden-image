#!/usr/bin/env python3
"""Sprawdza przypięcie akcji i workflowów w `.github/workflows/` do pełnego SHA (#258).

Etap 1 (`ci/lint.sh`) uruchamia ten check obok `actionlint`, ponieważ `actionlint`
nie wymusza pinowania do 40-znakowego SHA commitu.

Sprawdzane miejsca w każdym pliku `.github/workflows/*.yml` / `*.yaml`:
- `jobs.<id>.uses` (wywołania reusable workflows — surowiej niż wymóg samej platformy GitHub),
- `jobs.<id>.steps[*].uses` (kroki z akcjami).

Ograniczenie: parser AST (`yaml.compose`) nie rozwija klucza merge YAML (`<<: *anchor`).

Akceptowane wartości:
- pełny, 40-znakowy SHA commitu w małych literach (`owner/repo[/path]@<40 hex>`),
- ścieżka lokalna zaczynająca się od `./`,
- obraz Docker przypięty do digestu (`docker://<ref>@sha256:<64 hex>`).

Kody wyjścia:
- 0: wszystkie sprawdzone wpisy `uses:` spełniają wymóg,
- 1: znaleziono co najmniej jeden nieprzypięty lub niepoprawny wpis `uses:`,
- 2: błąd argumentów CLI, brak katalogu workflowów lub błąd parsowania YAML.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

_FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
_DOCKER_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_ACTION_REF = re.compile(r"^[^/\s]+/[^/\s@]+(?:/[^\s@]+)*$")


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    value: str
    reason: str

    def format(self) -> str:
        return f"{self.path}:{self.line}: {self.value} — {self.reason}"


class WorkflowParseError(Exception):
    """Błąd odczytu lub parsowania pliku workflow YAML."""


def validate_uses(value: object) -> str | None:
    """Zwraca opis błędu dla wartości `uses:` albo `None`, gdy jest poprawna."""
    if not isinstance(value, str):
        return "wartość uses: musi być łańcuchem znaków"
    ref = value.strip()
    if not ref:
        return "pusta wartość uses:"
    if ref.startswith("./"):
        return None
    if "${{" in ref:
        return "dynamiczne wyrażenie w uses: nie jest wspierane przez statyczne pinowanie"
    if ref.startswith("docker://"):
        image = ref[len("docker://") :]
        if "@sha256:" not in image:
            return "akcja docker:// musi być przypięta do digestu @sha256:<64 hex>"
        _, digest = image.rsplit("@", 1)
        if not _DOCKER_DIGEST.match(digest):
            return "niepoprawny digest docker:// (wymagane sha256:<64 małe znaki hex>)"
        return None
    if "@" not in ref:
        return "brak @<40-znakowy SHA commitu>"
    target, pin = ref.rsplit("@", 1)
    if not _ACTION_REF.match(target):
        return "niepoprawna nazwa akcji/workflowu (oczekiwane owner/repo[/path]@<SHA>)"
    if not _FULL_SHA.match(pin):
        return "ref nie jest pełnym 40-znakowym SHA commitu w małych literach"
    return None


def _mapping_get(node: yaml.Node, key: str) -> yaml.Node | None:
    if not isinstance(node, yaml.MappingNode):
        return None
    for k_node, v_node in node.value:
        if isinstance(k_node, yaml.ScalarNode) and k_node.value == key:
            return v_node
    return None


def _mapping_items(node: yaml.Node) -> list[tuple[yaml.Node, yaml.Node]]:
    if not isinstance(node, yaml.MappingNode):
        return []
    return list(node.value)


def _uses_entries(root_node: yaml.Node | None) -> list[tuple[int, object]]:
    """Zwraca listę `(linia_1_based, wartość)` dla `jobs.*.uses` i `jobs.*.steps[*].uses`."""
    if root_node is None:
        return []
    jobs_node = _mapping_get(root_node, "jobs")
    if jobs_node is None:
        return []
    entries: list[tuple[int, object]] = []
    for _, job_node in _mapping_items(jobs_node):
        if not isinstance(job_node, yaml.MappingNode):
            continue
        for key_node, val_node in _mapping_items(job_node):
            if not isinstance(key_node, yaml.ScalarNode):
                continue
            if key_node.value == "uses":
                val = val_node.value if isinstance(val_node, yaml.ScalarNode) else None
                entries.append((key_node.start_mark.line + 1, val))
            elif key_node.value == "steps" and isinstance(val_node, yaml.SequenceNode):
                for step_node in val_node.value:
                    if not isinstance(step_node, yaml.MappingNode):
                        continue
                    for sk_node, sv_node in _mapping_items(step_node):
                        if isinstance(sk_node, yaml.ScalarNode) and sk_node.value == "uses":
                            val = sv_node.value if isinstance(sv_node, yaml.ScalarNode) else None
                            entries.append((sk_node.start_mark.line + 1, val))
    return entries


def check_workflow_text(text: str, rel_path: str) -> tuple[int, list[Violation]]:
    """Sprawdza pojedynczy plik workflow; zwraca `(liczba_uses, naruszenia)`."""
    try:
        node = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError as exc:
        raise WorkflowParseError(f"{rel_path}: błąd parsowania YAML: {exc}") from exc

    entries = _uses_entries(node)
    violations: list[Violation] = []
    for line, val in entries:
        reason = validate_uses(val)
        if reason is not None:
            violations.append(
                Violation(path=rel_path, line=line, value=repr(val) if not isinstance(val, str) else val, reason=reason)
            )
    return len(entries), violations


def scan_workflows(root: Path) -> tuple[int, int, list[Violation]]:
    """Skanuje `.github/workflows/*.yml|*.yaml` pod `root`.

    Zwraca `(liczba_plików, liczba_uses, naruszenia)`.
    """
    wf_dir = root / ".github" / "workflows"
    if not wf_dir.is_dir():
        raise WorkflowParseError(f"brak katalogu workflowów: {wf_dir}")
    files = sorted(p for p in wf_dir.iterdir() if p.is_file() and p.suffix in {".yml", ".yaml"})
    total_uses = 0
    violations: list[Violation] = []
    for path in files:
        rel = path.relative_to(root).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise WorkflowParseError(f"{rel}: błąd odczytu pliku: {exc}") from exc
        count, file_violations = check_workflow_text(text, rel)
        total_uses += count
        violations.extend(file_violations)
    return len(files), total_uses, violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Weryfikacja pinowania `uses:` w workflowach GitHub Actions do pełnego SHA (#258)."
    )
    parser.add_argument("--root", type=Path, default=Path("."), help="Katalog główny repozytorium (domyślnie: .)")
    args = parser.parse_args(argv)

    try:
        n_files, n_uses, violations = scan_workflows(args.root)
    except WorkflowParseError as exc:
        print(f"BŁĄD: {exc}", file=sys.stderr)
        return 2

    for violation in violations:
        print(violation.format())
    if violations:
        print(
            f"BŁĄD: {len(violations)} nieprzypiętych lub niepoprawnych wpisów uses: "
            f"(zeskanowano {n_files} plików, {n_uses} wpisów)"
        )
        return 1
    print(f"actions-pins: {n_files} plików, {n_uses} wpisów uses: — wszystkie przypięte do pełnego SHA")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
