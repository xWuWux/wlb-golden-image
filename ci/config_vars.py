#!/usr/bin/env python3
"""Kontrola użycia zmiennych konfiguracyjnych (Ansible + Packer) poza komentarzami.

W odróżnieniu od `ci/deployment_vars.py` (który pilnuje kontraktu wdrożeniowego
`/etc/wlb/lab.env` ↔ `wlb-firstboot` ↔ przykłady `cloud-init`), ten moduł wykrywa
zmienne zdefiniowane w:
  - `ansible/group_vars/*.yml` / `*.yaml` (klucze najwyższego poziomu),
  - `ansible/roles/*/defaults/*.yml` / `*.yaml` oraz `ansible/roles/*/vars/*.yml` / `*.yaml`,
  - `packer/**/*.pkr.hcl` (deklaracje `variable "<nazwa>"`),

które nie mają żadnego odwołania poza komentarzami w plikach kodu (z wyłączeniem
dokumentacji `.md`/`.rst`/`.txt` i samych plików definicji):
  - dla Ansible: w `ansible/`, `packer/`, `ci/`, `tests/`; rozróżnia:
      * `unused`        — zero odwołań w kodzie poza definicją i komentarzami,
      * `only_non_prod` — użyta wyłącznie w `ci/` lub `tests/` (brak w `ansible/`/`packer/`),
      * `duplicate`     — ta sama nazwa zdefiniowana w więcej niż jednym pliku definicji
                          (raportowane osobno; druga definicja nie liczy się jako użycie);
    zmienna użyta wyłącznie w wartościach kluczy w plikach definicji (np. helper DRY)
    ma status `self_only` i nie jest zgłaszana domyślnie (pomocnicza).
  - dla Packera: wymaga odwołania `var.<nazwa>` poza komentarzami w `packer/`
    (duplikat deklaracji `variable "<nazwa>"` raportowany osobno jako `duplicate`).

Tryb domyślny jest raportowy (kod wyjścia 0). Bramkowanie włączają:
  - `--gate`     — kod 1 przy dowolnym trafieniu (`unused`, `only_non_prod`, `duplicate`),
  - `--gate-new` — kod 1 tylko przy trafieniu oznaczonym `[NOWA/ZMIENIONA w diff]` (wymaga `--diff-base`).

Przy błędzie parsowania YAML (`yaml.YAMLError`) skrypt wypisuje czytelny komunikat i zwraca 2.
Przy nieosiągalnym `--diff-base` (np. płytki klon `fetch-depth: 1` w CI) skrypt wypisuje
ostrzeżenie i kontynuuje pełny skan bez oznaczania diffu — w trybie raportowym nadal zwraca 0.
"""

from __future__ import annotations

import argparse
import io
import re
import shutil
import subprocess
import sys
import tokenize
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml

VarKind = Literal["ansible", "packer"]
VarStatus = Literal["used", "self_only", "only_non_prod", "unused", "duplicate"]

_PACKER_VAR_RE = re.compile(r'^[ \t]*variable[ \t]+"(?P<name>[A-Za-z_][A-Za-z0-9_]*)"', re.MULTILINE)
_JINJA_COMMENT_RE = re.compile(r"\{#.*?#\}", re.DOTALL)
_HCL_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_SHELL_HEREDOC_RE = re.compile(r"<<-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
_HCL_HEREDOC_RE = re.compile(r"<<-?[ \t]*([A-Za-z_][A-Za-z0-9_]*)")
_SHEBANG_SHELL_RE = re.compile(r"^#!.*\b(?:ba|da|a|k|z)?sh\b")
_SHEBANG_PYTHON_RE = re.compile(r"^#!.*\bpython[0-9.]*\b")
_DIFF_FILE_RE = re.compile(r"^\+\+\+ b/(?P<path>.+)$")
_DIFF_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(?P<start>\d+)(?:,(?P<count>\d+))? @@")
_WORD_BOUNDARY_BEFORE = set(" \t;&|()")

_PROD_PREFIXES = ("ansible/", "packer/")
_NON_PROD_PREFIXES = ("ci/", "tests/")
_SEARCH_PREFIXES = _PROD_PREFIXES + _NON_PROD_PREFIXES
_DOC_AND_BINARY_SUFFIXES = (
    ".md",
    ".rst",
    ".txt",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".ico",
    ".svg",
    ".woff",
    ".woff2",
    ".ttf",
    ".gz",
    ".tar",
    ".zip",
    ".jar",
    ".deb",
    ".qcow2",
    ".pdf",
    ".pyc",
)
_HCL_SUFFIXES = (".hcl", ".pkrvars.hcl")
_SHELL_SUFFIXES = (".sh", ".bash", ".bats")
_JINJA_SUFFIXES = (".j2", ".yml", ".yaml")
_ANSIBLE_DEF_GLOBS = (
    "ansible/group_vars/*.yml",
    "ansible/group_vars/*.yaml",
    "ansible/roles/*/defaults/*.yml",
    "ansible/roles/*/defaults/*.yaml",
    "ansible/roles/*/vars/*.yml",
    "ansible/roles/*/vars/*.yaml",
)


class ConfigParseError(ValueError):
    """Czytelny błąd składni pliku definicji (np. uszkodzony YAML)."""


@dataclass(frozen=True)
class VarDef:
    """Definicja zmiennej konfiguracyjnej z dokładną lokalizacją."""

    name: str
    kind: VarKind
    path: str
    line: int
    key_span: tuple[int, int] | None = None  # (start_col, end_col) w linii `line` (0-indexed)


@dataclass(frozen=True)
class Finding:
    """Wynik kontroli dla pojedynczej zmiennej."""

    var: VarDef
    status: VarStatus
    is_new_in_diff: bool = False
    detail: str = ""


def strip_jinja_comments(text: str) -> str:
    """Usuwa komentarze Jinja2 `{# ... #}` z zachowaniem numerów linii."""
    return _JINJA_COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)


def _strip_line_comments(line: str, prefixes: tuple[str, ...]) -> str:
    """Obcina komentarz liniowy (`#` lub `//`) poza cudzysłowami pojedynczymi i podwójnymi."""
    quote: str | None = None
    escaped = False
    i = 0
    length = len(line)
    while i < length:
        ch = line[i]
        if quote is not None:
            if escaped:
                escaped = False
            elif ch == "\\" and quote == '"':
                escaped = True
            elif ch == quote:
                quote = None
            i += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            i += 1
            continue
        for prefix in prefixes:
            if line.startswith(prefix, i):
                return line[:i]
        i += 1
    return line


def _strip_shell_comments(text: str) -> str:
    """Usuwa komentarze powłoki z poszanowaniem `${#...}`, `${v#p}`, `$#`, cudzysłowów i heredoców."""
    out: list[str] = []
    heredoc_end: str | None = None
    for line in text.splitlines():
        if heredoc_end is not None:
            out.append(line)
            if line.strip() == heredoc_end:
                heredoc_end = None
            continue
        quote: str | None = None
        escaped = False
        param_depth = 0
        cut: int | None = None
        i = 0
        length = len(line)
        while i < length:
            ch = line[i]
            if quote is not None:
                if escaped:
                    escaped = False
                elif ch == "\\" and quote == '"':
                    escaped = True
                elif ch == quote:
                    quote = None
                i += 1
                continue
            if escaped:
                escaped = False
                i += 1
                continue
            if ch == "\\":
                escaped = True
                i += 1
                continue
            if ch in ('"', "'"):
                quote = ch
                i += 1
                continue
            if ch == "$" and i + 1 < length and line[i + 1] == "{":
                param_depth += 1
                i += 2
                continue
            if param_depth > 0:
                if ch == "{":
                    param_depth += 1
                elif ch == "}":
                    param_depth -= 1
                i += 1
                continue
            if ch == "#" and (i == 0 or line[i - 1] in _WORD_BOUNDARY_BEFORE):
                cut = i
                break
            i += 1
        cleaned = line if cut is None else line[:cut]
        out.append(cleaned)
        if m := _SHELL_HEREDOC_RE.search(cleaned):
            heredoc_end = m.group(2)
    return "\n".join(out)


def _strip_python_comments(text: str) -> str:
    """Usuwa tokeny komentarzy Pythona przez `tokenize` (nie rusza stringów ani f-stringów)."""
    lines = text.splitlines(keepends=True)
    if not lines:
        return ""
    comment_spans: list[tuple[int, int]] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                comment_spans.append((tok.start[0] - 1, tok.start[1]))
    except (tokenize.TokenError, IndentationError):
        return "\n".join(_strip_line_comments(line, ("#",)) for line in text.splitlines())
    for row, col in comment_spans:
        line = lines[row]
        ending = "\n" if line.endswith("\n") else ""
        lines[row] = line[:col] + ending
    return "".join(lines)


def _strip_hcl_comments(text: str) -> str:
    """Usuwa komentarze HCL (`/* */`, `//`, `#`) z pominięciem stringów i heredoców `<<EOF`."""
    lines = text.splitlines()
    out: list[str] = []
    heredoc_end: str | None = None
    in_block = False
    for line in lines:
        if heredoc_end is not None:
            out.append(line)
            if line.strip() == heredoc_end:
                heredoc_end = None
            continue
        buf: list[str] = []
        quote: str | None = None
        escaped = False
        i = 0
        length = len(line)
        while i < length:
            if in_block:
                end = line.find("*/", i)
                if end == -1:
                    break
                in_block = False
                i = end + 2
                continue
            ch = line[i]
            if quote is not None:
                buf.append(ch)
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == quote:
                    quote = None
                i += 1
                continue
            if ch == '"':
                quote = ch
                buf.append(ch)
                i += 1
                continue
            if line.startswith("/*", i):
                in_block = True
                i += 2
                continue
            if line.startswith("//", i) or ch == "#":
                break
            buf.append(ch)
            i += 1
        cleaned = "".join(buf)
        out.append(cleaned)
        if m := _HCL_HEREDOC_RE.search(cleaned):
            heredoc_end = m.group(1)
    return "\n".join(out)


def strip_comments(text: str, path: str) -> str:
    """Usuwa komentarze z tekstu pliku zgodnie z językiem pliku i zachowaniem numerów linii."""
    first_line = text.splitlines()[0] if text else ""
    if path.endswith(_HCL_SUFFIXES):
        return _strip_hcl_comments(text)
    if path.endswith(".py") or _SHEBANG_PYTHON_RE.match(first_line):
        return _strip_python_comments(text)
    if path.endswith(_SHELL_SUFFIXES) or _SHEBANG_SHELL_RE.match(first_line):
        return _strip_shell_comments(text)
    cleaned = strip_jinja_comments(text) if path.endswith(_JINJA_SUFFIXES) else text
    return "\n".join(_strip_line_comments(line, ("#",)) for line in cleaned.splitlines())


def _extract_yaml_top_keys(text: str, rel_path: str) -> list[VarDef]:
    """Wyciąga klucze najwyższego poziomu z YAML wraz z numerami linii i pozycją klucza."""
    try:
        node = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError as exc:
        raise ConfigParseError(f"{rel_path}: błąd składni YAML: {exc}") from exc
    if not isinstance(node, yaml.MappingNode):
        return []
    found: list[VarDef] = []
    for key_node, _val_node in node.value:
        if isinstance(key_node, yaml.ScalarNode) and isinstance(key_node.value, str):
            name = key_node.value
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                span = None
                if key_node.start_mark.line == key_node.end_mark.line:
                    span = (key_node.start_mark.column, key_node.end_mark.column)
                found.append(
                    VarDef(
                        name=name,
                        kind="ansible",
                        path=rel_path,
                        line=key_node.start_mark.line + 1,
                        key_span=span,
                    )
                )
    return found


def _extract_packer_vars(text: str, rel_path: str) -> list[VarDef]:
    """Wyciąga deklaracje `variable "<nazwa>"` z pliku `.pkr.hcl` (poza komentarzami)."""
    cleaned = strip_comments(text, rel_path)
    found: list[VarDef] = []
    for match in _PACKER_VAR_RE.finditer(cleaned):
        line_no = cleaned[: match.start()].count("\n") + 1
        found.append(VarDef(name=match.group("name"), kind="packer", path=rel_path, line=line_no))
    return found


def discover_definitions(root: Path) -> list[VarDef]:
    """Zwraca posortowaną listę definicji zmiennych Ansible i Packera w repozytorium."""
    defs: list[VarDef] = []
    seen_files: set[Path] = set()
    for pattern in _ANSIBLE_DEF_GLOBS:
        for path in sorted(root.glob(pattern)):
            if not path.is_file() or path in seen_files:
                continue
            seen_files.add(path)
            rel = path.relative_to(root).as_posix()
            defs.extend(_extract_yaml_top_keys(path.read_text(encoding="utf-8"), rel))

    for path in sorted(root.glob("packer/**/*.pkr.hcl")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        defs.extend(_extract_packer_vars(path.read_text(encoding="utf-8"), rel))

    defs.sort(key=lambda d: (d.path, d.line, d.name))
    return defs


def _load_corpus(root: Path) -> dict[str, str]:
    """Ładuje oczyszczony z komentarzy tekst plików kodu z `ansible/`, `packer/`, `ci/`, `tests/`."""
    corpus: dict[str, str] = {}
    for prefix in _SEARCH_PREFIXES:
        base = root / prefix.rstrip("/")
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            if rel.lower().endswith(_DOC_AND_BINARY_SUFFIXES):
                continue
            if "__pycache__" in path.parts:
                continue
            try:
                raw = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            corpus[rel] = strip_comments(raw, rel)
    return corpus


def _remove_def_keys(text: str, file_defs: list[VarDef]) -> str:
    """Usuwa same tokeny definiujące (w tym w cudzysłowach) z linii definicji pliku YAML."""
    lines = text.splitlines()
    for var in file_defs:
        idx = var.line - 1
        if not (0 <= idx < len(lines)):
            continue
        line = lines[idx]
        if var.key_span is not None:
            start_col, end_col = var.key_span
            if 0 <= start_col < end_col <= len(line):
                lines[idx] = line[:start_col] + (" " * (end_col - start_col)) + line[end_col:]
                continue
        lines[idx] = re.sub(rf'^([ \t]*)(["\']?){re.escape(var.name)}\2(?=[ \t]*:)', r"\1", line, count=1)
    return "\n".join(lines)


def classify_var(
    var: VarDef,
    corpus: dict[str, str],
    *,
    def_paths_by_kind: dict[VarKind, set[str]] | None = None,
    defs_by_file: dict[str, list[VarDef]] | None = None,
) -> VarStatus:
    """Klasyfikuje pojedynczą zmienną względem korpusu kodu bez komentarzy i bez plików definicji."""
    if var.kind == "packer":
        pat = re.compile(rf"\bvar\.{re.escape(var.name)}\b")
        for rel, text in corpus.items():
            if rel.startswith("packer/") and pat.search(text):
                return "used"
        return "unused"

    ansible_def_paths = (def_paths_by_kind or {}).get("ansible", {var.path})
    file_defs_map = defs_by_file or {var.path: [var]}
    pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(var.name)}(?![A-Za-z0-9_])")
    in_defs_only = False
    in_non_prod = False
    for rel, text in corpus.items():
        if rel in ansible_def_paths:
            body = _remove_def_keys(text, file_defs_map.get(rel, []))
            if pat.search(body):
                in_defs_only = True
            continue
        if not pat.search(text):
            continue
        if rel.startswith(_PROD_PREFIXES):
            return "used"
        if rel.startswith(_NON_PROD_PREFIXES):
            in_non_prod = True
    if in_defs_only:
        return "self_only"
    if in_non_prod:
        return "only_non_prod"
    return "unused"


def parse_diff_added_lines(diff_text: str) -> dict[str, set[int]]:
    """Parsuje `git diff -U0` i zwraca mapę `{ścieżka: {numery_dodanych_linii}}`."""
    added: dict[str, set[int]] = {}
    current_file: str | None = None
    for line in diff_text.splitlines():
        if line.startswith("+++ "):
            match = _DIFF_FILE_RE.match(line)
            current_file = match.group("path") if match else None
            continue
        if current_file is None:
            continue
        hunk = _DIFF_HUNK_RE.match(line)
        if not hunk:
            continue
        start = int(hunk.group("start"))
        count = int(hunk.group("count")) if hunk.group("count") is not None else 1
        if count <= 0:
            continue
        added.setdefault(current_file, set()).update(range(start, start + count))
    return added


def git_diff_added_lines(root: Path, diff_base: str, def_paths: list[str]) -> tuple[dict[str, set[int]] | None, str]:
    """Zwraca dodane linie w plikach definicji względem `<diff_base>...HEAD`.

    Przy braku `git` lub nieosiągalnym `<diff_base>` (np. shallow clone) zwraca `(None, powód)`
    zamiast przerywać tryb raportowy.
    """
    if not def_paths:
        return {}, ""
    git = shutil.which("git") or "/usr/bin/git"
    verify = subprocess.run(  # noqa: S603
        [git, "-C", str(root), "rev-parse", "--verify", "--quiet", f"{diff_base}^{{commit}}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if verify.returncode != 0:
        return None, f"baza diffu '{diff_base}' niedostępna (np. płytki klon)"
    diff = subprocess.run(  # noqa: S603
        [git, "-C", str(root), "diff", "-U0", "--no-color", f"{diff_base}...HEAD", "--", *def_paths],
        capture_output=True,
        text=True,
        check=False,
    )
    if diff.returncode != 0:
        detail = diff.stderr.strip() or f"kod {diff.returncode}"
        return None, f"nie udało się wyliczyć diffu '{diff_base}...HEAD': {detail}"
    return parse_diff_added_lines(diff.stdout), ""


def check(
    root: Path,
    *,
    defs: list[VarDef] | None = None,
    diff_added: dict[str, set[int]] | None = None,
    include_self_only: bool = False,
) -> tuple[list[Finding], int]:
    """Zwraca `(znaleziska, liczba_sprawdzonych_zmiennych)`."""
    if defs is None:
        defs = discover_definitions(root)
    corpus = _load_corpus(root)

    def_paths_by_kind: dict[VarKind, set[str]] = {"ansible": set(), "packer": set()}
    defs_by_file: dict[str, list[VarDef]] = defaultdict(list)
    by_kind_name: dict[tuple[VarKind, str], list[VarDef]] = defaultdict(list)
    for var in defs:
        def_paths_by_kind[var.kind].add(var.path)
        defs_by_file[var.path].append(var)
        by_kind_name[(var.kind, var.name)].append(var)

    findings: list[Finding] = []
    for var in defs:
        peers = by_kind_name[(var.kind, var.name)]
        is_new = bool(diff_added and var.line in diff_added.get(var.path, set()))
        if len(peers) > 1:
            others = ", ".join(f"{p.path}:{p.line}" for p in peers if p != var)
            findings.append(Finding(var=var, status="duplicate", is_new_in_diff=is_new, detail=others))
        status = classify_var(var, corpus, def_paths_by_kind=def_paths_by_kind, defs_by_file=defs_by_file)
        if status == "used":
            continue
        if status == "self_only" and not include_self_only:
            continue
        findings.append(Finding(var=var, status=status, is_new_in_diff=is_new))
    return findings, len(defs)


def format_finding(finding: Finding, has_diff: bool) -> str:
    """Formatuje pojedynczy wiersz raportu po polsku."""
    var = finding.var
    if finding.status == "unused":
        reason = "brak odwołań poza definicją i komentarzami"
    elif finding.status == "only_non_prod":
        reason = "użyta wyłącznie w ci/ lub tests/ (brak w ansible/ i packer/)"
    elif finding.status == "duplicate":
        reason = f"zduplikowana definicja (także w: {finding.detail})"
    else:
        reason = "użyta wyłącznie w plikach definicji (helper)"
    tag = ""
    if has_diff:
        tag = "[NOWA/ZMIENIONA w diff] " if finding.is_new_in_diff else "[istniejąca] "
    return f"{tag}{var.path}:{var.line}: {var.kind} '{var.name}' — {reason}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Kontrola użycia zmiennych Ansible i Packer poza komentarzami.")
    parser.add_argument("--root", type=Path, default=Path(), help="katalog główny repozytorium")
    parser.add_argument("--diff-base", default="", help="ref/SHA bazy PR/MR do oznaczania nowych zmiennych")
    parser.add_argument(
        "--show-self-only",
        action="store_true",
        help="wypisz też helpery użyte tylko w plikach definicji",
    )
    gate_group = parser.add_mutually_exclusive_group()
    gate_group.add_argument(
        "--gate",
        action="store_true",
        help="zwróć 1 przy dowolnym trafieniu unused/only_non_prod/duplicate",
    )
    gate_group.add_argument(
        "--gate-new",
        action="store_true",
        help="zwróć 1 tylko przy trafieniach [NOWA/ZMIENIONA w diff] (wymaga osiągalnego --diff-base)",
    )
    args = parser.parse_args(argv)

    root = args.root.resolve()
    try:
        defs = discover_definitions(root)
    except ConfigParseError as exc:
        print(f"błąd: {exc}", file=sys.stderr)
        return 2
    def_paths = sorted({d.path for d in defs})

    diff_added: dict[str, set[int]] | None = None
    if args.diff_base:
        diff_added, reason = git_diff_added_lines(root, args.diff_base, def_paths)
        if diff_added is None:
            print(f"uwaga: {reason} — pełny raport bez oznaczania [NOWA/ZMIENIONA w diff]", file=sys.stderr)
            if args.gate_new:
                return 2
    elif args.gate_new:
        print("błąd: --gate-new wymaga podania --diff-base", file=sys.stderr)
        return 2

    findings, total = check(root, defs=defs, diff_added=diff_added, include_self_only=args.show_self_only)
    actionable = [f for f in findings if f.status in ("unused", "only_non_prod", "duplicate")]
    has_diff = diff_added is not None

    for item in findings:
        print(format_finding(item, has_diff=has_diff))

    print(
        f"config_vars: sprawdzono {total} zmiennych "
        f"(unused={sum(f.status == 'unused' for f in actionable)}, "
        f"only_non_prod={sum(f.status == 'only_non_prod' for f in actionable)}, "
        f"duplicate={sum(f.status == 'duplicate' for f in actionable)}"
        + (f", nowe_w_diff={sum(f.is_new_in_diff for f in actionable)}" if has_diff else "")
        + ")"
    )

    if args.gate and actionable:
        return 1
    if args.gate_new and any(f.is_new_in_diff for f in actionable):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
