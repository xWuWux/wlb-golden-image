#!/usr/bin/env python3
"""Walidator halucynacji CYTATÓW `plik:linia` w dokumentacji (anty-halucynacja, #394).

Uzupełnia rodzinę testów anty-halucynacyjnych (symbol_refs.py — symbole; check_package_existence.py
— pakiety; deployment_vars.py — zmienne wdrożeniowe). Tu sprawdzamy, że cytaty postaci
`ścieżka/do/pliku.ext:LINIA` (lub `:LINIA-LINIA`) w Markdown wskazują ISTNIEJĄCY plik ORAZ linię
w jego zakresie. To łapie klasę błędów z #394 (klaster błędnych numerów linii w cytatach runbooków):
dokument twierdzi „patrz X:120", a X ma 90 linii albo w ogóle nie istnieje.

Zasady:
- Deterministyczny, offline, bez sieci i LLM.
- Tylko cytaty z separatorem katalogu (`a/b.ext:N`) — jednoczłonowe `plik.ext:N` są zbyt
  wieloznaczne (skrót) i są pomijane, by nie generować fałszywych trafień.
- URL-e (`http://host/x.md:5`), wersje obrazów (`ubuntu:24.04`) i porty (`localhost:8080`) nie
  pasują (wymagane realne rozszerzenie pliku + brak `://` tuż przed cytatem).
- Ścieżkę rozwiązujemy względem korzenia repo ORAZ katalogu cytującego dokumentu (dowolne trafia).
- Zakres `:A-B` sprawdza większy z końców.
- Domyślnie tryb raportowy (exit 0). Bramkuje kodem 1 przy `--gate` lub `WLB_DOC_CITATIONS_GATING=1`.
- Błąd konfiguracji / parsera -> kod 2.
"""

from __future__ import annotations

import argparse
import os
import re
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
# Wzorzec SCP (`user@host:ścieżka`) — zewnętrzny odnośnik, nie cytat repo.
_SCP_RE = re.compile(r"[\w.\-]+@[\w.\-]+:")
# Jawny escape: linia z tym znacznikiem jest pomijana (np. przykłady składni cytatu w dokumentacji).
_IGNORE_MARK = "doc-citations:ignore"
# Katalogi pomijane przy przeszukiwaniu dokumentów i przy rozwiązywaniu basename.
_SKIP_DIRS = {".git", ".tools", "node_modules", "vendor", ".venv", "__pycache__", ".mypy_cache"}


@dataclass(frozen=True)
class Citation:
    doc: str  # ścieżka dokumentu (względem root)
    doc_line: int  # numer linii w dokumencie, gdzie jest cytat
    path: str  # cytowana ścieżka
    line: int  # cytowany numer linii (większy koniec zakresu)


@dataclass(frozen=True)
class Finding:
    citation: Citation
    reason: str  # "brak-pliku" | "linia-poza-zakresem"
    detail: str


def iter_markdown(root: Path, scope: str) -> list[Path]:
    """Lista plików .md w zakresie. scope='docs' -> docs/**; scope='all' -> całe repo (bez vendoru)."""
    base = root if scope == "all" else root / scope
    if not base.exists():
        return []  # brak katalogu zakresu = brak dokumentów do sprawdzenia (nie błąd)
    out: list[Path] = []
    for p in sorted(base.rglob("*.md")):
        if any(part in _SKIP_DIRS for part in p.relative_to(root).parts):
            continue
        out.append(p)
    return out


def _looks_external(line: str, start: int) -> bool:
    """Czy dopasowanie jest częścią zewnętrznego odnośnika (URL / SCP), a nie cytatu pliku repo?
    Cofamy się do początku ciągłego (bez spacji) tokenu zawierającego dopasowanie i szukamy w nim
    `://` (URL; `start + 2` obejmuje dwa znaki `//` samego dopasowania, więc łapie też URL bez portu
    `https://host/x.md:5`, gdzie match zaczyna się od `//host`) lub wzorca SCP `user@host:`
    (`git@github.com:org/repo/x.md:5`)."""
    i = start
    while i > 0 and not line[i - 1].isspace():
        i -= 1
    prefix = line[i:start]
    return "://" in line[i : start + 2] or bool(_SCP_RE.search(prefix))


def find_citations(text: str, doc_rel: str) -> list[Citation]:
    out: list[Citation] = []
    in_fence = False
    for lineno, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence or _IGNORE_MARK in raw:
            continue  # blok fenced (przykłady składni) lub jawny escape `doc-citations:ignore`
        for m in _CITATION_RE.finditer(raw):
            path = m.group("path")
            if path.startswith("/"):
                continue  # ścieżka absolutna (/etc/..., ścieżki VM) lub URL `//host/...` — nie cytat repo
            if _looks_external(raw, m.start()):
                continue  # URL z portem lub SCP `user@host:`
            a = int(m.group("a"))
            b = int(m.group("b")) if m.group("b") else a
            out.append(Citation(doc=doc_rel, doc_line=lineno, path=path, line=max(a, b)))
    return out


def _count_lines(path: Path) -> int:
    with path.open("rb") as fh:
        data = fh.read()
    if not data:
        return 0
    n = data.count(b"\n")
    # plik bez końcowego newline ma o 1 linię więcej niż liczba `\n`.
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
    if not 1 <= cit.line <= total:
        return Finding(
            cit,
            "linia-poza-zakresem",
            f"cytat wskazuje linię {cit.line}, a {cit.path} ma {total} linii",
        )
    return None


def scan(root: Path, scope: str) -> list[Finding]:
    findings: list[Finding] = []
    for doc in iter_markdown(root, scope):
        rel = str(doc.relative_to(root))
        text = doc.read_text(encoding="utf-8", errors="replace")
        for cit in find_citations(text, rel):
            f = check_citation(cit, root)
            if f is not None:
                findings.append(f)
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
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        # --help kończy się kodem 0 (nie błąd); błąd parsowania argumentów -> 2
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

    if not findings:
        print("doc_citations: brak błędnych cytatów plik:linia.")
        return 0

    print(f"\nZnaleziono {len(findings)} błędnych cytatów plik:linia:")
    print(_format(findings))
    if is_gating:
        print("\n### BRAMKA doc_citations — FAIL (cytaty wskazują nieistniejące pliki/linie)", file=sys.stderr)
        return 1
    print(
        "\n### RAPORT doc_citations — znaleziono naruszenia (tryb report-only; "
        "bramka: --gate lub WLB_DOC_CITATIONS_GATING=1)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
