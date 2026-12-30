from __future__ import annotations

from pathlib import Path

import check_actions_pins as cap
import pytest

_VALID_SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"
_VALID_DIGEST = "a" * 64


@pytest.mark.parametrize(
    "value",
    [
        f"actions/checkout@{_VALID_SHA}",
        f"github/codeql-action/upload-sarif@{_VALID_SHA}",
        f"owner/repo/.github/workflows/ci.yml@{_VALID_SHA}",
        "./.github/actions/local-helper",
        "./.github/workflows/reusable.yml",
        f"docker://ghcr.io/example/tool@sha256:{_VALID_DIGEST}",
    ],
)
def test_validate_uses_accepts_valid_refs(value: str) -> None:
    assert cap.validate_uses(value) is None


@pytest.mark.parametrize(
    ("value", "fragment"),
    [
        ("actions/checkout@v7", "pełnym 40-znakowym SHA"),
        ("actions/checkout@main", "pełnym 40-znakowym SHA"),
        ("actions/checkout@3d3c42e", "pełnym 40-znakowym SHA"),
        (f"actions/checkout@{_VALID_SHA.upper()}", "pełnym 40-znakowym SHA"),
        ("actions/checkout", "brak @"),
        ("checkout@" + _VALID_SHA, "niepoprawna nazwa"),
        ("actions/checkout@", "pełnym 40-znakowym SHA"),
        ("docker://alpine:latest", "@sha256:"),
        ("docker://alpine@sha256:1234", "niepoprawny digest"),
        ("actions/checkout@${{ inputs.ref }}", "dynamiczne wyrażenie"),
        ("", "pusta wartość"),
        (None, "łańcuchem znaków"),
    ],
)
def test_validate_uses_rejects_invalid_refs(value: object, fragment: str) -> None:
    reason = cap.validate_uses(value)
    assert reason is not None
    assert fragment in reason


def test_check_workflow_text_checks_steps_and_reusable_jobs_only() -> None:
    wf = f"""\
name: sample
on:
  push:
    branches: [main]
jobs:
  reusable_ok:
    uses: owner/repo/.github/workflows/build.yml@{_VALID_SHA}
  reusable_bad:
    uses: owner/repo/.github/workflows/build.yml@v2
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@{_VALID_SHA} # v7.0.1
        with:
          uses: not-an-action-reference
      - name: unpinned
        uses: actions/setup-python@v7
      - name: local
        uses: ./.github/actions/my-action
      - name: non_scalar
        uses: [actions/checkout@v7]
"""
    count, violations = cap.check_workflow_text(wf, ".github/workflows/sample.yml")
    assert count == 6
    assert [(v.line, v.value) for v in violations] == [
        (9, "owner/repo/.github/workflows/build.yml@v2"),
        (17, "actions/setup-python@v7"),
        (21, "None"),
    ]


def test_check_workflow_text_handles_empty_or_no_jobs() -> None:
    assert cap.check_workflow_text("", "empty.yml") == (0, [])
    assert cap.check_workflow_text("name: no-jobs\n", "no-jobs.yml") == (0, [])


def test_check_workflow_text_invalid_yaml_raises() -> None:
    with pytest.raises(cap.WorkflowParseError, match="błąd parsowania YAML"):
        cap.check_workflow_text("jobs: [\n", "broken.yml")


def test_scan_workflows_and_main_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # Missing .github/workflows -> rc 2
    assert cap.main(["--root", str(tmp_path)]) == 2
    assert "brak katalogu workflowów" in capsys.readouterr().err

    wf_dir = tmp_path / ".github" / "workflows"
    wf_dir.mkdir(parents=True)
    (wf_dir / "ok.yml").write_text(
        f"jobs:\n  a:\n    steps:\n      - uses: actions/checkout@{_VALID_SHA}\n", encoding="utf-8"
    )
    (wf_dir / "notes.txt").write_text("uses: actions/checkout@v7\n", encoding="utf-8")

    assert cap.main(["--root", str(tmp_path)]) == 0
    assert "wszystkie przypięte do pełnego SHA" in capsys.readouterr().out

    (wf_dir / "bad.yaml").write_text("jobs:\n  b:\n    steps:\n      - uses: actions/checkout@v7\n", encoding="utf-8")
    assert cap.main(["--root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert ".github/workflows/bad.yaml:4: actions/checkout@v7" in out
    assert "BŁĄD: 1" in out

    (wf_dir / "bad.yaml").write_text("jobs: [\n", encoding="utf-8")
    assert cap.main(["--root", str(tmp_path)]) == 2
    assert "błąd parsowania YAML" in capsys.readouterr().err


def test_repo_workflows_pass() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    n_files, n_uses, violations = cap.scan_workflows(repo_root)
    assert n_files >= 1
    assert n_uses >= 1
    assert violations == []
