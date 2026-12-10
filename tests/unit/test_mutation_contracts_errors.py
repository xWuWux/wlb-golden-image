"""Odporność `mutation_contracts.catalog()` na malformed katalog kontraktów.

Kontrakt funkcji: niepoprawny katalog = `ValueError` (fail-closed, czytelny komunikat),
nigdy surowy `KeyError`/`TypeError`/`ValueError` z rozpakowania (traceback). Testy dotyczą
wyłącznie ścieżek błędu dodanych w fix/mutation-contracts-catalog — nie duplikują
pokrycia „szczęśliwej ścieżki" z backfillu (test_mutation_contracts.py).
"""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from ci.mutation_contracts import catalog  # noqa: E402


def _catalog(root: Path, body: str) -> None:
    out = root / "ci" / "mutations"
    out.mkdir(parents=True, exist_ok=True)
    (out / "abstractions.yml").write_text(textwrap.dedent(body), encoding="utf-8")


def _valid_fixture(root: Path) -> None:
    (root / "ci").mkdir(parents=True, exist_ok=True)
    (root / "ci" / "src.py").write_text("value = OLD\n", encoding="utf-8")
    (root / "tests").mkdir(parents=True, exist_ok=True)
    (root / "tests" / "test_x.py").write_text("def test_x():\n    pass\n", encoding="utf-8")


def test_missing_key_raises_valueerror_not_keyerror(tmp_path: Path) -> None:
    # Brak 'owner' — dawniej KeyError + traceback; teraz czytelny ValueError.
    _catalog(
        tmp_path,
        """
        grp:
          risk: normal
          source: ci/src.py
          test: tests/test_x.py
          inputs: []
          consumers: {c: test_x}
          mutations: [[m, "OLD", "NEW", mk]]
        """,
    )
    with pytest.raises(ValueError, match="owner"):
        catalog(tmp_path)


def test_group_not_mapping_raises_valueerror(tmp_path: Path) -> None:
    # Grupa jako lista zamiast obiektu — dawniej TypeError przy group["owner"].
    _catalog(tmp_path, "grp: [1, 2, 3]\n")
    with pytest.raises(ValueError, match="obiekt"):
        catalog(tmp_path)


def test_non_string_name_raises_valueerror_not_typeerror(tmp_path: Path) -> None:
    # Klucz nie-string (YAML `1:` -> int) — dawniej surowy TypeError z ID.fullmatch (P2).
    _catalog(tmp_path, "1: {owner: me, risk: normal}\n")
    with pytest.raises(ValueError, match="invalid contract"):
        catalog(tmp_path)


def test_bad_mutation_arity_raises_valueerror_not_unpack(tmp_path: Path) -> None:
    # Mutacja 3-elementowa — dawniej surowy ValueError z rozpakowania krotki.
    _valid_fixture(tmp_path)
    _catalog(
        tmp_path,
        """
        grp:
          owner: me
          risk: normal
          source: ci/src.py
          test: tests/test_x.py
          inputs: []
          consumers: {c: test_x}
          mutations: [[m, "OLD", "NEW"]]
        """,
    )
    with pytest.raises(ValueError, match="4 pola"):
        catalog(tmp_path)


def test_consumers_not_mapping_raises_valueerror(tmp_path: Path) -> None:
    # consumers jako lista — dawniej AttributeError przy .items().
    _valid_fixture(tmp_path)
    _catalog(
        tmp_path,
        """
        grp:
          owner: me
          risk: normal
          source: ci/src.py
          test: tests/test_x.py
          inputs: []
          consumers: [a, b]
          mutations: [[m, "OLD", "NEW", mk]]
        """,
    )
    with pytest.raises(ValueError):
        catalog(tmp_path)
