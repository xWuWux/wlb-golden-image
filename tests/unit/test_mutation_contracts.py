"""Regresje bramki mutant × konsument (#340)."""

from pathlib import Path

import mutation_contracts as mc
import pytest


@pytest.mark.parametrize(
    ("rc", "report", "status"),
    [
        (0, "1..0\n", "no-tests"),
        (0, "1..1\nok 1 a # skip offline\n", "error"),
        (127, "1..1\n", "error"),
        (1, "1..1\nnot ok 1 a\n# crash\n", "error"),
        (1, "1..1\nnot ok 1 a\n# contract:a\n", "killed"),
    ],
)
def test_tap_requires_exact_assertion(rc, report, status):
    assert mc.verdict(rc, report, "a", True) == status


@pytest.mark.parametrize("element", ["<error/>", "<skipped/>", "<failure message='setup failed'/>"])
def test_pytest_infrastructure_failure(element):
    report = f"<testsuite><testcase>{element}</testcase></testsuite>"
    assert mc.verdict(1, report, "a", False) == "error"


def test_survivor_is_independent_and_source_restored(tmp_path: Path):
    (tmp_path / "values.py").write_text("value = 1\n")
    (tmp_path / "test_values.py").write_text(
        "from values import value\n"
        "def test_strict():\n    assert value == 1, 'contract:value'\n"
        "def test_weak():\n    assert value > 0\n"
    )
    group = {
        "source": "values.py",
        "test": "test_values.py",
        "inputs": [],
        "consumers": {"strict": "test_strict", "weak": "test_weak", "absent": "test_missing"},
        "mutations": [["alter", "value = 1", "value = 2", "value"]],
    }
    rows = mc.run_group(tmp_path, "value", group, tmp_path)
    assert [r["status"] for r in rows] == ["killed", "survived", "baseline-no-tests"]
    assert (tmp_path / "values.py").read_text() == "value = 1\n"


def test_reviewed_matrix_has_both_languages_and_all_variants():
    groups = mc.catalog(mc.ROOT)
    assert set(groups["deployment-values"]["consumers"]) == {"env-example", "cloud-init-base", "cloud-init-optional"}
    assert all(set(groups[name]["consumers"]) == {"http", "https"} for name in ("hub-rules", "hub-rollback"))
    assert set(groups["apparmor-switched"]["consumers"]) == {"two-profiles"}
    assert set(groups["snapshot-algorithm-integrity"]["consumers"]) == {"algorithm"}
    for suffix in (".py", ".bats"):
        assert sum(len(g["mutations"]) for g in groups.values() if g["test"].endswith(suffix)) >= 5


def test_junit_rejects_doctype():
    assert mc.verdict(0, "<!DOCTYPE testsuite><testsuite><testcase/></testsuite>", "value", False) == "error"


def _write_catalog(tmp_path: Path, payload: str) -> Path:
    path = tmp_path / "ci" / "mutations" / "abstractions.yml"
    path.parent.mkdir(parents=True)
    path.write_text(payload, encoding="utf-8")
    return path


def _minimal_group(tmp_path: Path, **overrides) -> dict:
    source = tmp_path / "source.sh"
    source.write_text("echo old\n", encoding="utf-8")
    test = tmp_path / "test.bats"
    test.write_text('@test "x" { true; }\n', encoding="utf-8")
    group = {
        "owner": "platforma",
        "risk": "critical",
        "source": "source.sh",
        "test": "test.bats",
        "inputs": [],
        "consumers": {"one": "x"},
        "mutations": [["change", "echo old", "echo new", "x"]],
    }
    group.update(overrides)
    return {"valid": group}


def _catalog_yaml(tmp_path: Path, groups: dict) -> Path:
    import yaml

    return _write_catalog(tmp_path, yaml.safe_dump(groups, sort_keys=False))


def test_catalog_rejects_empty_yaml(tmp_path: Path):
    _write_catalog(tmp_path, "")
    with pytest.raises(ValueError, match="empty contract catalog"):
        mc.catalog(tmp_path)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("owner", ""),
        ("risk", "low"),
        ("consumers", {}),
        ("mutations", []),
        ("test", "test.txt"),
        ("consumers", {"Bad Key": "x"}),
    ],
)
def test_catalog_rejects_invalid_group_fields(tmp_path: Path, field: str, value):
    groups = _minimal_group(tmp_path, **{field: value})
    _catalog_yaml(tmp_path, groups)
    with pytest.raises(ValueError, match=r"invalid|missing"):
        mc.catalog(tmp_path)


@pytest.mark.parametrize("path", ["/etc/passwd", "../outside.sh", "missing.sh"])
def test_catalog_rejects_unsafe_or_missing_paths(tmp_path: Path, path: str):
    groups = _minimal_group(tmp_path, source=path)
    _catalog_yaml(tmp_path, groups)
    with pytest.raises(ValueError, match="invalid input"):
        mc.catalog(tmp_path)


@pytest.mark.parametrize(
    "mutations",
    [
        [["Bad Key", "echo old", "echo new", "x"]],
        [["change", "echo old", "echo old", "x"]],
        [["change", "echo absent", "echo new", "x"]],
        [["change", "echo old", "echo new", "Bad Marker"]],
        [["change", "echo old", "echo new", "x"], ["change", "echo old", "echo new2", "x"]],
    ],
)
def test_catalog_rejects_invalid_mutations(tmp_path: Path, mutations):
    groups = _minimal_group(tmp_path, mutations=mutations)
    _catalog_yaml(tmp_path, groups)
    with pytest.raises(ValueError, match=r"invalid mutation|stale source"):
        mc.catalog(tmp_path)


def test_run_test_timeout_and_missing_xml(tmp_path: Path, monkeypatch):
    class TimeoutResult:
        returncode = 124

    monkeypatch.setattr(mc.subprocess, "run", lambda *args, **kwargs: TimeoutResult())
    assert mc.run_test(tmp_path, "test.py", "test_x", "x", tmp_path / "log") == "timeout"

    class OkResult:
        returncode = 0

    monkeypatch.setattr(mc.subprocess, "run", lambda *args, **kwargs: OkResult())
    # pytest zakończony 0, ale bez JUnit XML -> pusty raport -> ParseError -> "error".
    assert mc.run_test(tmp_path, "test.py", "test_x", "x", tmp_path / "log2") == "error"


def test_main_writes_contracts_and_summary(tmp_path: Path, monkeypatch):
    group = _minimal_group(tmp_path)["valid"]
    monkeypatch.setattr(mc, "ROOT", tmp_path)
    monkeypatch.setattr(mc, "catalog", lambda root: {"valid": group})
    monkeypatch.setattr(
        mc,
        "run_group",
        lambda root, name, group, output: [
            {"contract": name, "source": group["source"], "mutation": "change", "consumer": "one", "status": "killed"}
        ],
    )
    output = tmp_path / "out"
    monkeypatch.setattr("sys.argv", ["mutation_contracts.py", "--output", str(output)])
    assert mc.main() == 0
    assert (output / "contracts.json").is_file()
    assert "1/1" in (output / "contracts-summary.md").read_text(encoding="utf-8")


def test_main_returns_nonzero_when_any_contract_survives(tmp_path: Path, monkeypatch):
    group = _minimal_group(tmp_path)["valid"]
    monkeypatch.setattr(mc, "ROOT", tmp_path)
    monkeypatch.setattr(mc, "catalog", lambda root: {"valid": group})
    monkeypatch.setattr(
        mc,
        "run_group",
        lambda root, name, group, output: [
            {"contract": name, "source": group["source"], "mutation": "change", "consumer": "one", "status": "survived"}
        ],
    )
    output = tmp_path / "out-survived"
    monkeypatch.setattr("sys.argv", ["mutation_contracts.py", "--output", str(output)])
    assert mc.main() == 1
    assert "0/1" in (output / "contracts-summary.md").read_text(encoding="utf-8")
