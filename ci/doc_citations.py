#!/usr/bin/env python3
"""Walidator halucynacji CYTATÓW `plik:linia` w dokumentacji (anty-halucynacja, #394).

Uzupełnia rodzinę testów anty-halucynacyjnych (symbol_refs.py — symbole; check_package_existence.py
— pakiety; deployment_vars.py — zmienne wdrożeniowe). Tu sprawdzamy, że cytaty postaci
`ścieżka/do/pliku.ext:LINIA` (lub `:LINIA-LINIA`) w Markdown wskazują ISTNIEJĄCY plik, linię
w jego zakresie oraz nie wskazują wyłącznie pustej linii (`pusta-linia`).

Dodatkowe tryby raportowe (opcjonalne, bez wpływu na podstawową bramkę `--gate`):
- `--check-content`: heurystyki treści (`niezgodna-fraza`, `brak-tokenu`, `tylko-naglowek`
  z pominięciem bloków kodu w pliku docelowym).
- `--diff-base REF`: detektor dryfu numerów linii — wypisuje cytaty do plików zmienionych
  w `REF...HEAD` (od wspólnego przodka / merge-base).
- `--check-status`: ostrzega, gdy runbook ma w nagłówku `STATUS:` z `OPERACYJNY`/`ZATWIERDZONY`,
  a checklista wstępna zawiera jeszcze niezaznaczone `- [ ]` (z pominięciem bloków kodu).

Zasady:
- Deterministyczny, offline, bez sieci i LLM.
- Cytaty z separatorem katalogu (`a/b.ext:N`) oraz jawna lista znanych dokumentów korzenia
  repo (`README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`).
- URL-e (`http://host/x.md:5`), wersje obrazów (`ubuntu:24.04`) i porty (`localhost:8080`) nie
  pasują (wymagane realne rozszerzenie pliku + brak `://` tuż przed cytatem).
- Ścieżkę rozwiązujemy względem korzenia repo ORAZ katalogu cytującego dokumentu (dowolne trafia).
- Domyślnie tryb raportowy (exit 0). Bramkuje kodem 1 przy `--gate` lub `WLB_DOC_CITATIONS_GATING=1`.
- Błąd konfiguracji / parsera -> kod 2.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

# Rozszerzenia plików, które uznajemy za „cytowalne" (kod/config/docs repo). Wersje obrazów
# (`ubuntu:24.04`) i porty nie mają tych rozszerzeń, więc nie wpadają w regex.
_EXTS = (
    "md",
    "py",
    "sh",
    "bash",
    "yml",
    "yaml",
    "lean",
    "hcl",
    "txt",
    "service",
    "timer",
    "conf",
    "cfg",
    "j2",
    "ini",
    "toml",
)
# `ścieżka-z-/-i-kropkami.ext:LINIA(-LINIA)?` — wymagamy co najmniej jednego `/` w ścieżce.
_CITATION_RE = re.compile(r"(?P<path>[\w.\-]*/[\w./\-]*\.(?:" + "|".join(_EXTS) + r")):(?P<a>\d+)(?:-(?P<b>\d+))?")
# Znane dokumenty w korzeniu repo — sprawdzane w trybie podstawowym oraz raportowych.
_ROOT_DOCS = ("README.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md")
_ROOT_CITATION_RE = re.compile(
    r"(?<![/\w.\-])(?P<path>" + "|".join(re.escape(name) for name in _ROOT_DOCS) + r"):(?P<a>\d+)(?:-(?P<b>\d+))?"
)
# Wzorzec SCP (`user@host:ścieżka`) — zewnętrzny odnośnik, nie cytat repo.
_SCP_RE = re.compile(r"[\w.\-]+@[\w.\-]+:")
# Jawny escape: linia z tym znacznikiem jest pomijana (np. przykłady składni cytatu w dokumentacji).
_IGNORE_MARK = "doc-citations:ignore"
# Katalogi pomijane przy przeszukiwaniu dokumentów i przy rozwiązywaniu basename.
_SKIP_DIRS = {".git", ".tools", "node_modules", "vendor", ".venv", "__pycache__", ".mypy_cache"}
# Fraza w polskich cudzysłowach tuż po cytacie (`README.md:370` „Otwarte kwestie”).
_QUOTED_PHRASE_RE = re.compile(r"""^\s*[`)\]]*\s*„([^”\n]{4,120})”""")
# Identyfikator w backtickach tuż przed `(` + cytatem, np. `foo_bar` (`ci/x.py:42`).
_TOKEN_BEFORE_RE = re.compile(r"`([A-Za-z_][A-Za-z0-9_.\-]{2,64})`\s*\([`'\"]?$")
_MD_HEADING_RE = re.compile(r"^ {0,3}#{1,6}[ \t]+\S")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_HUNK_RE = re.compile(r"^@@ -\d+(?:,(?P<old_n>\d+))? \+(?P<new_s>\d+)(?:,(?P<new_n>\d+))? @@")
_STATUS_HEADER_RE = re.compile(r"\bSTATUS\s*:\s*.*\b(?:OPERACYJNY|ZATWIERDZONY)\b", re.IGNORECASE)
_CHECKLIST_HEADING_RE = re.compile(r"^##\s+(?:0\.\s+|.*(?:checklist|warunk|gotowo))", re.IGNORECASE)
_UNCHECKED_RE = re.compile(r"^\s*-\s+\[\s\](?:\s|$)")


@dataclass(frozen=True)
class Citation:
    doc: str  # ścieżka dokumentu (względem root)
    doc_line: int  # numer linii w dokumencie, gdzie jest cytat
    path: str  # cytowana ścieżka
    line: int  # cytowany numer linii (większy koniec zakresu)
    line_start: int | None = None  # mniejszy koniec zakresu (None -> użyj `line`)
    doc_text: str = ""  # surowa linia z dokumentu (dla kontroli treści)
    match_start: int = 0
    match_end: int = 0

    def bounds(self) -> tuple[int, int]:
        start = self.line if self.line_start is None else self.line_start
        return (min(start, self.line), max(start, self.line))


@dataclass(frozen=True)
class Finding:
    citation: Citation
    reason: str  # brak-pliku | linia-poza-zakresem | pusta-linia | niezgodna-fraza | brak-tokenu | ...
    detail: str


def iter_markdown(root: Path, scope: str) -> list[Path]:
    """Lista plików .md w zakresie. scope='docs' -> docs/**; scope='all' -> całe repo (bez vendoru)."""
    base = root if scope == "all" else root / scope
    if not base.is_dir():
        raise ValueError(f"nieznany zakres --scope '{scope}' (katalog nie istnieje: {base})")
    out: list[Path] = []
    for p in sorted(base.rglob("*.md")):
        if any(part in _SKIP_DIRS for part in p.relative_to(root).parts):
            continue
        out.append(p)
    return out


def _looks_external(line: str, start: int) -> bool:
    """Czy dopasowanie jest częścią zewnętrznego odnośnika (URL / SCP), a nie cytatu pliku repo?"""
    i = start
    while i > 0 and not line[i - 1].isspace():
        i -= 1
    prefix = line[i:start]
    return "://" in line[i : start + 2] or bool(_SCP_RE.search(prefix))


def _iter_non_fenced_lines(text: str) -> Iterable[tuple[int, str]]:
    """Iteruje po liniach spoza bloków kodu (CommonMark: znak i długość płotka)."""
    fence: tuple[str, int] | None = None
    for lineno, raw in enumerate(text.splitlines(), start=1):
        fm = _FENCE_RE.match(raw)
        if fence is not None:
            if fm:
                marker, info = fm.group(1), fm.group(2)
                if marker[0] == fence[0] and len(marker) >= fence[1] and not info.strip():
                    fence = None
            continue
        if fm:
            marker, info = fm.group(1), fm.group(2)
            if not (marker[0] == "`" and "`" in info):
                fence = (marker[0], len(marker))
                continue
        yield lineno, raw


def _fenced_line_numbers(text: str) -> set[int]:
    """Zwraca zbiór numerów linii (1-indexed) leżących wewnątrz bloków kodu Markdown."""
    non_fenced = {lineno for lineno, _ in _iter_non_fenced_lines(text)}
    return {i for i in range(1, len(text.splitlines()) + 1) if i not in non_fenced}


def find_citations(text: str, doc_rel: str, *, include_root_docs: bool = False) -> list[Citation]:
    out: list[Citation] = []
    patterns = (_CITATION_RE, _ROOT_CITATION_RE) if include_root_docs else (_CITATION_RE,)
    for lineno, raw in _iter_non_fenced_lines(text):
        if _IGNORE_MARK in raw:
            continue
        for pat in patterns:
            for m in pat.finditer(raw):
                path = m.group("path")
                if path.startswith("/"):
                    continue  # ścieżka absolutna (/etc/..., ścieżki VM) lub URL `//host/...`
                if _looks_external(raw, m.start()):
                    continue  # URL z portem lub SCP `user@host:`
                a = int(m.group("a"))
                b = int(m.group("b")) if m.group("b") else a
                lo, hi = min(a, b), max(a, b)
                out.append(
                    Citation(
                        doc=doc_rel,
                        doc_line=lineno,
                        path=path,
                        line=hi,
                        line_start=lo,
                        doc_text=raw,
                        match_start=m.start(),
                        match_end=m.end(),
                    )
                )
    return out


def _read_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def _count_lines(path: Path) -> int:
    with path.open("rb") as fh:
        data = fh.read()
    if not data:
        return 0
    n = data.count(b"\n")
    return n if data.endswith(b"\n") else n + 1


def resolve_cited(path: str, doc_dir: Path, root: Path) -> Path | None:
    """Rozwiązuje cytowaną ścieżkę: względem root, potem względem katalogu dokumentu."""
    for cand in (root / path, doc_dir / path):
        try:
            resolved = cand.resolve()
            resolved.relative_to(root)  # nie wychodź poza repo
        except (OSError, ValueError):
            continue
        if resolved.is_file():
            return resolved
    return None


def check_citation(cit: Citation, root: Path) -> Finding | None:
    doc_dir = (root / cit.doc).parent
    resolved = resolve_cited(cit.path, doc_dir, root)
    if resolved is None:
        return Finding(cit, "brak-pliku", f"cytowany plik nie istnieje: {cit.path}")
    total = _count_lines(resolved)
    lo, hi = cit.bounds()
    if not (1 <= lo <= total and 1 <= hi <= total):
        return Finding(
            cit,
            "linia-poza-zakresem",
            f"cytat wskazuje linię {cit.line}, a {cit.path} ma {total} linii",
        )
    lines = _read_lines(resolved)
    if all(line.strip() == "" for line in lines[lo - 1 : hi]):
        label = str(lo) if lo == hi else f"{lo}-{hi}"
        return Finding(
            cit,
            "pusta-linia",
            f"cytowana linia {cit.path}:{label} jest pusta",
        )
    return None


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def check_citation_content(cit: Citation, root: Path) -> list[Finding]:
    """Heurystyki treści dla pojedynczego cytatu (tryb raportowy `--check-content`)."""
    doc_dir = (root / cit.doc).parent
    resolved = resolve_cited(cit.path, doc_dir, root)
    if resolved is None:
        return []
    lines = _read_lines(resolved)
    lo, hi = cit.bounds()
    if not (1 <= lo <= len(lines) and 1 <= hi <= len(lines)):
        return []
    segment = "\n".join(lines[lo - 1 : hi])
    norm_segment = _normalize(segment)
    findings: list[Finding] = []

    if cit.doc_text and cit.match_end:
        tail = cit.doc_text[cit.match_end :]
        if pm := _QUOTED_PHRASE_RE.match(tail):
            phrase = pm.group(1)
            if _normalize(phrase) not in norm_segment:
                findings.append(
                    Finding(cit, "niezgodna-fraza", f"fraza „{phrase}” nie występuje w {cit.path}:{lo}-{hi}")
                )
        head = cit.doc_text[: cit.match_start]
        if tm := _TOKEN_BEFORE_RE.search(head):
            token = tm.group(1)
            if token not in segment:
                findings.append(Finding(cit, "brak-tokenu", f"token `{token}` nie występuje w {cit.path}:{lo}-{hi}"))

    if lo == hi and resolved.suffix == ".md":
        target_text = "\n".join(lines)
        if lo not in _fenced_line_numbers(target_text) and _MD_HEADING_RE.match(lines[lo - 1]):
            findings.append(Finding(cit, "tylko-naglowek", f"{cit.path}:{lo} to sam nagłówek: {lines[lo - 1].strip()}"))
    return findings


def scan(root: Path, scope: str) -> list[Finding]:
    findings: list[Finding] = []
    for doc in iter_markdown(root, scope):
        rel = str(doc.relative_to(root))
        text = doc.read_text(encoding="utf-8", errors="replace")
        for cit in find_citations(text, rel, include_root_docs=True):
            f = check_citation(cit, root)
            if f is not None:
                findings.append(f)
    return findings


def scan_content(root: Path, scope: str) -> list[Finding]:
    findings: list[Finding] = []
    for doc in iter_markdown(root, scope):
        rel = str(doc.relative_to(root))
        text = doc.read_text(encoding="utf-8", errors="replace")
        for cit in find_citations(text, rel, include_root_docs=True):
            findings.extend(check_citation_content(cit, root))
    return findings


def parse_diff_shifts(diff_text: str) -> dict[str, int]:
    """Zwraca {ścieżka_pliku: pierwsza_zmieniona_linia} dla plików o przesuniętej liczbie linii."""
    shifts: dict[str, int] = {}
    current_file: str | None = None
    for raw in diff_text.splitlines():
        if raw.startswith("+++ b/"):
            current_file = raw[6:].strip()
            continue
        if raw.startswith("+++ "):
            current_file = None
            continue
        if current_file is None or not raw.startswith("@@ "):
            continue
        hm = _HUNK_RE.match(raw)
        if not hm:
            continue
        old_n = int(hm.group("old_n")) if hm.group("old_n") is not None else 1
        new_n = int(hm.group("new_n")) if hm.group("new_n") is not None else 1
        new_s = int(hm.group("new_s"))
        if old_n != new_n:
            prev = shifts.get(current_file)
            shifts[current_file] = new_s if prev is None else min(prev, new_s)
    return shifts


def find_drifted_citations(root: Path, scope: str, diff_base: str) -> list[Finding]:
    """Szuka cytatów `plik:N`, gdzie `diff_base...HEAD` przesunął linie przed lub w `N`."""
    git_bin = shutil.which("git") or "/usr/bin/git"
    proc = subprocess.run(  # noqa: S603  # nosec B603
        [git_bin, "-C", str(root), "diff", "-U0", f"{diff_base}...HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
    shifts = parse_diff_shifts(proc.stdout)
    if not shifts:
        return []
    findings: list[Finding] = []
    for doc in iter_markdown(root, scope):
        rel = str(doc.relative_to(root))
        text = doc.read_text(encoding="utf-8", errors="replace")
        for cit in find_citations(text, rel, include_root_docs=True):
            doc_dir = doc.parent
            resolved = resolve_cited(cit.path, doc_dir, root)
            if resolved is None:
                continue
            target_rel = resolved.relative_to(root).as_posix()
            min_line = shifts.get(target_rel)
            if min_line is not None and cit.line >= min_line:
                findings.append(
                    Finding(
                        cit,
                        "mozliwy-dryf",
                        f"plik {target_rel} miał zmianę liczby linii od :{min_line}",
                    )
                )
    return findings


def scan_status_contradictions(root: Path, scope: str) -> list[Finding]:
    """Wykrywa runbooki ze `STATUS: ... OPERACYJNY/ZATWIERDZONY` i otwartymi `- [ ]` przed `## `."""
    findings: list[Finding] = []
    for doc in iter_markdown(root, scope):
        rel = str(doc.relative_to(root))
        text = doc.read_text(encoding="utf-8", errors="replace")
        non_fenced = list(_iter_non_fenced_lines(text))
        status_line: int | None = None
        for idx, line in non_fenced:
            if idx > 25:
                break
            if _STATUS_HEADER_RE.search(line):
                status_line = idx
                break
        if status_line is None:
            continue
        unchecked: list[int] = []
        in_allowed_section = True
        for idx, line in non_fenced:
            if idx > status_line and line.startswith("## "):
                in_allowed_section = bool(_CHECKLIST_HEADING_RE.match(line))
                continue
            if in_allowed_section and _UNCHECKED_RE.match(line):
                unchecked.append(idx)
        if unchecked:
            cit = Citation(doc=rel, doc_line=status_line, path=rel, line=unchecked[0], line_start=unchecked[0])
            sample = ", ".join(str(n) for n in unchecked[:5])
            findings.append(
                Finding(
                    cit,
                    "status-vs-checklist",
                    f"STATUS w :{status_line}, a otwarte checkboxy '- [ ]' w liniach: {sample}",
                )
            )
    return findings


def _format(findings: Iterable[Finding]) -> str:
    return "\n".join(
        f"{f.citation.doc}:{f.citation.doc_line}: {f.citation.path}:{f.citation.line} -> {f.reason} ({f.detail})"
        for f in findings
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Weryfikuje cytaty `plik:linia` w dokumentacji WLB (anty-halucynacja, #394)."
    )
    parser.add_argument("--root", default=".", help="Korzeń repozytorium (domyślnie: .)")
    parser.add_argument(
        "--scope",
        default="docs",
        help="Podkatalog do skanowania (domyślnie: docs; 'all' = całe repo bez vendoru)",
    )
    parser.add_argument(
        "--gate",
        action="store_true",
        help="Tryb bramkujący (kod 1 przy znalezieniu błędnych cytatów)",
    )
    parser.add_argument(
        "--check-content",
        action="store_true",
        help="Raport heurystyk treści (niezgodna-fraza, brak-tokenu, tylko-naglowek)",
    )
    parser.add_argument(
        "--check-status",
        action="store_true",
        help="Raport sprzeczności STATUS OPERACYJNY/ZATWIERDZONY vs otwarte '- [ ]'",
    )
    parser.add_argument(
        "--diff-base",
        default="",
        help="Raport cytatów potencjalnie przesuniętych przez zmiany w DIFF_BASE..HEAD",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code in (0, None) else 2

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"BŁĄD: katalog repozytorium nie istnieje: {root}", file=sys.stderr)
        return 2

    is_gating = args.gate or os.environ.get("WLB_DOC_CITATIONS_GATING", "0") == "1"

    try:
        findings = scan(root, args.scope)
    except Exception as exc:
        print(f"BŁĄD: błąd konfiguracji lub parsera: {exc}", file=sys.stderr)
        return 2

    def _run_report(label: str, fn) -> list[Finding]:
        try:
            return fn()
        except (OSError, subprocess.CalledProcessError, UnicodeDecodeError, ValueError) as exc:
            print(f"[RAPORT {label} pominięty: {exc}]", file=sys.stderr)
            return []

    content_findings = (
        _run_report("--check-content", lambda: scan_content(root, args.scope)) if args.check_content else []
    )
    status_findings = (
        _run_report("--check-status", lambda: scan_status_contradictions(root, args.scope)) if args.check_status else []
    )
    drift_findings = (
        _run_report(f"--diff-base {args.diff_base}", lambda: find_drifted_citations(root, args.scope, args.diff_base))
        if args.diff_base
        else []
    )

    if content_findings:
        print(f"\n[RAPORT --check-content] Wykryto {len(content_findings)} ostrzeżeń treści:")
        print(_format(content_findings))
    if status_findings:
        print(f"\n[RAPORT --check-status] Wykryto {len(status_findings)} ostrzeżeń STATUS vs checklist:")
        print(_format(status_findings))
    if drift_findings:
        print(f"\n[RAPORT --diff-base {args.diff_base}] Wykryto {len(drift_findings)} możliwych dryfów:")
        print(_format(drift_findings))

    if not findings:
        print("doc_citations: brak błędnych cytatów plik:linia.")
        return 0

    print(f"\nZnaleziono {len(findings)} błędnych cytatów plik:linia:")
    print(_format(findings))
    if is_gating:
        print("\n### BRAMKA doc_citations — FAIL (cytaty wskazują nieistniejące pliki/linie/puste)", file=sys.stderr)
        return 1
    print(
        "\n### RAPORT doc_citations — znaleziono naruszenia (tryb report-only; "
        "bramka: --gate lub WLB_DOC_CITATIONS_GATING=1)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
