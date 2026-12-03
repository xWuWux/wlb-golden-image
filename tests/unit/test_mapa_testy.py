"""Offline regeneration must retain labels without hiding new test references (#400)."""

import runpy
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[2] / "ci/mapa-testy.py"


def test_cached_metadata_handles_missing_and_known_states(tmp_path: Path):
    # #400
    module = runpy.run_path(str(MODULE))
    path = tmp_path / "map.md"
    assert module["cached_issues"](str(path)) == ({}, {})
    path.write_text("### \x231 — One  ·  _otwarte_\n### \x232 — Two  ·  _scalone_\n### \x233 — Three  ·  _—_\n")
    titles, states = module["cached_issues"](str(path))
    assert titles == {1: "One", 2: "Two", 3: "Three"}
    assert states == {1: "OPEN", 2: "CLOSED", 3: ""}


@pytest.mark.parametrize("offline", [True, False])
def test_regeneration_preserves_metadata_and_adds_new_refs(tmp_path: Path, monkeypatch, offline: bool):
    # #400
    module = runpy.run_path(str(MODULE))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "tests").mkdir()
    doc = tmp_path / module["DOC"]
    doc.write_text("### \x231 — Existing title  ·  _otwarte_\n")
    (tmp_path / "tests/test_example.py").write_text(
        "def test_old():  \x231\n    pass\ndef test_new():  #400\n    pass\n"
    )
    calls = []

    def unavailable():
        calls.append(True)
        return {}, {}

    monkeypatch.setitem(module["main"].__globals__, "gh_issues", unavailable)
    module["main"](["--offline"] if offline else [])
    result = doc.read_text()
    assert "### \x231 — Existing title  ·  _otwarte_" in result
    assert "### #400" in result and "`test_new`" in result
    assert "statusy nie zostały odświeżone" in result
    assert calls == ([] if offline else [True])
    module["main"](["--offline"])
    assert doc.read_text() == result
