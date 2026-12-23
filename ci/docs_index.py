#!/usr/bin/env python3
"""Generator i walidator centralnego indeksu dokumentacji `docs/README.md` (#502 P4).

Wejście: wszystkie pliki `docs/**/*.md` poza samym `docs/README.md`.
Wyjście: `docs/README.md` — sekcje wg katalogu, tytuł z pierwszego nagłówka `# `,
linki względne względem `docs/README.md`, deterministyczna kolejność (katalogi i pliki
sortowane leksykograficznie po ścieżce POSIX).

Tryby:
- bez `--check`: zapisuje/aktualizuje `docs/README.md`;
- `--check`: niczego nie zapisuje; zwraca 0, gdy indeks jest aktualny, 1, gdy jest
  nieaktualny (wypisuje unified diff), 2 przy błędzie wejścia (brak katalogu `docs/`,
  plik bez nagłówka `# `, błąd odczytu lub kodowania itp.).

Bezpieczeństwo wejścia: symlinki (plik `.md`, katalog pod `docs/`, sam `docs/` lub
`docs/README.md`) są błędem wejścia (2) — indeks nie czyta i nie zapisuje niczego poza
`docs/`. Zapis jest atomowy (plik tymczasowy w `docs/` + `os.replace`).

Tytuł: pierwszy nagłówek ATX poziomu 1 (`# `, do 3 spacji wcięcia, bez BOM i bez
zamykających `#`) poza blokami kodu ogrodzonymi wg CommonMark (znak i długość płotka).
"""

from __future__ import annotations

import argparse
import difflib
import os
import re
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

INDEX_RELATIVE_PATH = "README.md"
_INDEX_HEADER = """# Indeks dokumentacji WLB

> Plik generowany automatycznie z `docs/**/*.md` przez `python3 ci/docs_index.py`.
> Nie edytuj ręcznie — zmień dokument źródłowy i uruchom generator. W CI
> `python3 ci/docs_index.py --check` wykrywa nieaktualny indeks.
"""
# Nagłówek ATX poziomu 1: do 3 spacji wcięcia; opcjonalna sekwencja zamykająca `#` po spacji.
_H1_RE: re.Pattern[str] = re.compile(r"^ {0,3}#[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$")
# Płotek bloku kodu (CommonMark): do 3 spacji wcięcia, >=3 znaki ` albo ~, potem info string.
_FENCE_RE: re.Pattern[str] = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
# Znaki pozostawiane w celu linku bez kodowania (reszta: percent-encoding, np. spacja, `(`, `#`).
_LINK_SAFE = "/-._~"
_INDEX_MODE = 0o644


class DocsIndexError(Exception):
    """Błąd wejścia uniemożliwiający zbudowanie indeksu."""


@dataclass(frozen=True)
class Document:
    """Pojedynczy dokument wejściowy z tytułem z pierwszego nagłówka `# `."""

    relative_path: str
    title: str

    @property
    def directory(self) -> str:
        parent = self.relative_path.rpartition("/")[0]
        return parent or "."


def _read_document(path: Path, display_path: str) -> str:
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise DocsIndexError(f"nie można odczytać {display_path}: {error}") from error


def extract_title(text: str, display_path: str) -> str:
    """Zwraca treść pierwszego nagłówka `# ` poza blokami kodu; brak nagłówka to błąd wejścia.

    Blok kodu zamyka dopiero płotek z tym samym znakiem, nie krótszy i bez info stringu
    (CommonMark 4.5); płotek z backtickami nie może mieć backticka w info stringu.
    """
    fence: tuple[str, int] | None = None  # (znak płotka, długość) otwartego bloku kodu
    for raw_line in text.removeprefix("\ufeff").splitlines():
        fence_match = _FENCE_RE.match(raw_line)
        if fence is not None:
            if fence_match:
                marker, info = fence_match.group(1), fence_match.group(2)
                if marker[0] == fence[0] and len(marker) >= fence[1] and not info.strip():
                    fence = None
            continue
        if fence_match:
            marker, info = fence_match.group(1), fence_match.group(2)
            if not (marker[0] == "`" and "`" in info):
                fence = (marker[0], len(marker))
                continue
        match = _H1_RE.match(raw_line)
        if match:
            return match.group(1).strip()
    raise DocsIndexError(f"brak nagłówka '# ' w pliku {display_path}")


def _check_docs_dir(docs_dir: Path) -> None:
    """`docs_dir` musi być prawdziwym katalogiem (nie symlinkiem), inaczej błąd wejścia."""
    if docs_dir.is_symlink():
        raise DocsIndexError(f"symlink nie jest dozwolony: {docs_dir}")
    if not docs_dir.is_dir():
        raise DocsIndexError(f"katalog dokumentacji nie istnieje: {docs_dir}")


def _markdown_paths(docs_dir: Path) -> list[Path]:
    """Ścieżki `*.md` pod `docs_dir` bez podążania za symlinkami.

    Symlink do katalogu lub pliku `.md` to błąd wejścia (mógłby wciągnąć tytuł spoza `docs/`);
    `os.walk(followlinks=False)` nie schodzi do symlinkowanych katalogów, więc sprawdzamy je jawnie.
    """
    paths: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(docs_dir, followlinks=False):
        base = Path(dirpath)
        for name in dirnames:
            candidate = base / name
            if candidate.is_symlink():
                raise DocsIndexError(f"symlink nie jest dozwolony: docs/{candidate.relative_to(docs_dir).as_posix()}")
            if name.endswith(".md"):
                paths.append(candidate)  # katalog `*.md` — zgłoszony niżej jako nie-plik
        for name in filenames:
            if name.endswith(".md"):
                paths.append(base / name)
    return paths


def collect_documents(docs_dir: Path) -> list[Document]:
    """Wczytuje dokumenty z `docs_dir` (bez `docs/README.md`) w deterministycznej kolejności."""
    _check_docs_dir(docs_dir)
    documents: list[Document] = []
    for path in sorted(_markdown_paths(docs_dir), key=lambda item: item.relative_to(docs_dir).as_posix()):
        relative_path = path.relative_to(docs_dir).as_posix()
        if relative_path == INDEX_RELATIVE_PATH:
            continue
        display_path = f"docs/{relative_path}"
        if path.is_symlink():
            raise DocsIndexError(f"symlink nie jest dozwolony: {display_path}")
        if not path.is_file():
            raise DocsIndexError(f"element nie jest zwykłym plikiem: {display_path}")
        title = extract_title(_read_document(path, display_path), display_path)
        documents.append(Document(relative_path=relative_path, title=title))
    return documents


def _escape_link_text(title: str) -> str:
    return title.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def _encode_link_target(relative_path: str) -> str:
    """Cel linku Markdown: percent-encoding wszystkiego poza `/-._~` i alfanumerycznymi."""
    return quote(relative_path, safe=_LINK_SAFE)


def render_index(docs_dir: Path) -> str:
    """Renderuje całą zawartość `docs/README.md` na podstawie drzewa `docs_dir`."""
    documents = collect_documents(docs_dir)
    grouped: dict[str, list[Document]] = {}
    for document in documents:
        grouped.setdefault(document.directory, []).append(document)

    lines = _INDEX_HEADER.rstrip("\n").splitlines()
    for directory in sorted(grouped, key=lambda name: (name != ".", name)):
        section_path = "docs/" if directory == "." else f"docs/{directory}/"
        lines.extend(["", f"## {section_path}", ""])
        for document in grouped[directory]:
            lines.append(f"- [{_escape_link_text(document.title)}]({_encode_link_target(document.relative_path)})")
    return "\n".join(lines) + "\n"


def _unified_diff(current: str, expected: str) -> str:
    # Ostatnia linia pliku bez końcowego `\n` nie może skleić się z następną linią diffu.
    return "".join(
        line if line.endswith("\n") else line + "\n"
        for line in difflib.unified_diff(
            current.splitlines(keepends=True),
            expected.splitlines(keepends=True),
            fromfile="docs/README.md (obecny)",
            tofile="docs/README.md (oczekiwany)",
        )
    )


def _write_atomic(output_path: Path, data: bytes) -> None:
    """Zapis przez plik tymczasowy w tym samym katalogu i `os.replace` — bez częściowego pliku."""
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=output_path.parent, prefix=".docs_index.", delete=False) as handle:
            tmp_path = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, _INDEX_MODE)
        os.replace(tmp_path, output_path)
    except OSError:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generuje lub sprawdza indeks dokumentacji docs/README.md.")
    parser.add_argument("--root", default=".", help="korzeń repozytorium (domyślnie: .)")
    parser.add_argument(
        "--check",
        action="store_true",
        help="tylko sprawdź aktualność indeksu: 0 aktualny, 1 nieaktualny (z diffem), 2 błąd wejścia",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code in (0, None) else 2

    root = Path(args.root)
    if not root.is_dir():
        print(f"BŁĄD: katalog repozytorium nie istnieje: {root}", file=sys.stderr)
        return 2

    docs_dir = root / "docs"
    output_path = docs_dir / INDEX_RELATIVE_PATH
    try:
        expected = render_index(docs_dir)
        if output_path.is_symlink():
            raise DocsIndexError(f"symlink nie jest dozwolony: docs/{INDEX_RELATIVE_PATH}")
    except DocsIndexError as error:
        print(f"BŁĄD: {error}", file=sys.stderr)
        return 2

    if not args.check:
        try:
            _write_atomic(output_path, expected.encode("utf-8"))
        except OSError as error:
            print(f"BŁĄD: nie można zapisać {output_path}: {error}", file=sys.stderr)
            return 2
        print(f"docs_index: zapisano {output_path}")
        return 0

    current: str | None
    try:
        current = output_path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        current = None
    except (OSError, UnicodeDecodeError) as error:
        print(f"BŁĄD: nie można odczytać {output_path}: {error}", file=sys.stderr)
        return 2

    if current == expected:
        print("docs_index: indeks aktualny.")
        return 0

    if current is None:
        print("docs_index: brak docs/README.md — indeks nieaktualny.")
        print(_unified_diff("", expected), end="")
    else:
        print("docs_index: docs/README.md nieaktualny — uruchom `python3 ci/docs_index.py`.")
        print(_unified_diff(current, expected), end="")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
