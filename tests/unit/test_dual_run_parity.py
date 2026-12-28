"""Testy jednostkowe harnessu dual-run i raportu parytetu (WP7, na zaślepkach)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

import dual_run_parity as drp

REPO_ROOT = Path(__file__).resolve().parents[2]


def _gh_job(
    name: str,
    conclusion: str | None = "success",
    status: str = "completed",
    started: str = "2026-12-07T10:00:00Z",
    completed: str = "2026-12-07T10:00:15Z",
    url: str | None = None,
    **extra,
) -> dict:
    item = {
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "started_at": started,
        "completed_at": completed,
        "html_url": url or f"https://github.com/o/r/runs/{name}",
    }
    item.update(extra)
    return item


def _gl_job(
    name: str,
    status: str = "success",
    duration: float | None = 12.5,
    url: str | None = None,
    **extra,
) -> dict:
    item = {
        "name": name,
        "status": status,
        "duration": duration,
        "web_url": url or f"https://tanuki.example/jobs/{name}",
    }
    item.update(extra)
    return item


def test_parity_jobs_matches_all_github_workflows():
    """Macierz musi pokrywać wszystkie 16 jobów ci.yml + release + telemetry + retry."""
    expected_ids = set()
    workflow_names: dict[str, str] = {}
    for wf in ("ci.yml", "release.yml", "ci-observability.yml", "ci-retry.yml"):
        data = yaml.safe_load((REPO_ROOT / ".github/workflows" / wf).read_text(encoding="utf-8"))
        for jid, jcfg in data["jobs"].items():
            expected_ids.add(jid)
            workflow_names[jid] = jcfg["name"]

    assert len(expected_ids) == 19
    assert [s.canonical_id for s in drp.PARITY_JOBS] == [
        "net-preflight",
        "lint",
        "formal-logic",
        "build-check",
        "security",
        "security-report",
        "observability",
        "unit",
        "mutation",
        "flaky-detect",
        "build-base",
        "integration",
        "perf",
        "ephemeral",
        "cloud",
        "ready",
        "release",
        "telemetry",
        "retry",
    ]
    assert {s.canonical_id for s in drp.PARITY_JOBS} == expected_ids
    for spec in drp.PARITY_JOBS:
        if spec.canonical_id not in ("integration", "cloud"):  # joby-macierze: nazwa = prefiks + (wartość)
            assert spec.gh_name == workflow_names[spec.canonical_id]
        else:
            assert workflow_names[spec.canonical_id].startswith(spec.gh_name)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("1. Lint, format i sekrety", ("lint", None)),
        ("lint", ("lint", None)),
        ("5. Integracja (general)", ("integration", "general")),
        ("5. Integracja (radiologia)", ("integration", "radiologia")),
        ("5. Integracja (${{ matrix.flavor }})", ("integration", None)),
        ("nieznany-job", (None, None)),
    ],
)
def test_normalize_github_job_name(raw, expected):
    assert drp.normalize_github_job_name(raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("lint", ("lint", None)),
        ("observability-wazuh", ("observability", "wazuh")),
        ("observability-vnc", ("observability", "vnc")),
        ("build-base", ("build-base", None)),
        ("integration:general", ("integration", "general")),
        ("integration: [general]", ("integration", "general")),
        ("integration:pediatria", ("integration", "pediatria")),
        ("integration (memory)", ("integration", "memory")),
        ("changes", (None, None)),
    ],
)
def test_normalize_gitlab_job_name(raw, expected):
    assert drp.normalize_gitlab_job_name(raw) == expected


def test_parse_github_jobs_paginated_and_statuses():
    payload = [
        {
            "jobs": [
                _gh_job("1. Lint, format i sekrety", "success", completed="2026-12-07T10:00:10Z"),
                _gh_job("2. Build test", "neutral"),
                _gh_job("3. Security & compliance", "action_required"),
                _gh_job("5. Integracja (general)", "success", completed="2026-12-07T10:05:00Z"),
                _gh_job("5. Integracja (radiologia)", "failure", completed="2026-12-07T10:07:00Z"),
            ]
        },
        {
            "jobs": [
                _gh_job("4. Testy jednostkowe + pokrycie", None, status="in_progress", completed=None),
                _gh_job("4b. Testy mutacyjne", None, status="queued", completed=None),
                _gh_job("4c. Detekcja niestabilności (kolejność)", None, status="unknown", completed=None),
                _gh_job("custom-helper", "success"),
            ]
        },
    ]
    grouped, unmapped = drp.parse_github_jobs(payload)
    assert unmapped == ["custom-helper"]
    assert grouped["lint"][0].status == "success"
    assert grouped["lint"][0].exit_code == 0
    assert grouped["lint"][0].duration_s == 10.0
    assert grouped["build-check"][0].status == "success"
    assert grouped["security"][0].status == "failure"
    assert grouped["security"][0].exit_code == 1
    assert grouped["unit"][0].status == "running"
    assert grouped["mutation"][0].status == "pending"
    assert grouped["flaky-detect"][0].status == "missing"
    assert [(j.flavor, j.status) for j in grouped["integration"]] == [
        ("general", "success"),
        ("radiologia", "failure"),
    ]


def test_parse_github_jobs_non_collection_returns_empty():
    grouped, unmapped = drp.parse_github_jobs("invalid")
    assert grouped == {}
    assert unmapped == []


def test_parse_gitlab_jobs_statuses_durations_and_extras():
    payload = [
        _gl_job("changes", "success", duration=4.2, runner={"description": "docker"}),
        _gl_job(
            "lint",
            "success",
            duration=None,
            started_at="2026-12-07T10:00:00Z",
            finished_at="2026-12-07T10:00:08Z",
            runner={"description": "tanuki-docker-r1"},
        ),
        _gl_job("security", "failed", duration=25.0, allow_failure=True, failure_reason="script_failure", exit_code=2),
        _gl_job("unit", "canceled", duration=5.0),
        _gl_job("mutation", "manual", duration=None),
        _gl_job("perf", "created", duration=None),
        _gl_job("ephemeral", "skipped", duration=0.0),
        _gl_job("integration: [general]", "success", duration=310.0, runner_name="ipcmc-cortex-kvm"),
    ]
    grouped, extra = drp.parse_gitlab_jobs({"jobs": payload})
    assert extra == ["changes (success, 4s, docker)"]
    assert grouped["lint"][0].duration_s == 8.0
    assert grouped["lint"][0].runner == "tanuki-docker-r1"
    assert grouped["security"][0].status == "failure"
    assert grouped["security"][0].exit_code == 2
    assert grouped["security"][0].note == "allow_failure; script_failure"
    assert grouped["unit"][0].status == "cancelled"
    assert grouped["mutation"][0].status == "manual"
    assert grouped["perf"][0].status == "pending"
    assert grouped["ephemeral"][0].status == "skipped"
    assert grouped["integration"][0].flavor == "general"
    assert grouped["integration"][0].runner == "ipcmc-cortex-kvm"

    assert drp.parse_gitlab_jobs("invalid") == ({}, [])


def test_fetch_github_and_gitlab_with_stubbed_cli():
    calls = []

    def fake_cli(argv: list[str]):
        calls.append(argv)
        if argv[:2] == ["gh", "api"] and argv[2].endswith("/runs/100"):
            return {"id": 100, "head_sha": "deadbeef", "head_branch": "main", "repository": {"full_name": "o/r"}}
        if argv[:3] == ["gh", "api", "--paginate"] and "/runs/100/" in argv[3]:
            return {"jobs": [_gh_job("1. Lint, format i sekrety", "success")]}
        if argv[:3] == ["gh", "api", "--paginate"] and "/runs/101/" in argv[3]:
            return [_gh_job("Wydanie obrazu (tag)", "success")]
        if argv[:2] == ["glab", "api"] and argv[2] == "projects/62/pipelines/555":
            return {"id": 555, "sha": "deadbeef", "ref": "main"}
        if argv[:3] == ["glab", "api", "--paginate"] and "pipelines/555/jobs" in argv[3]:
            return [_gl_job("lint", "success", duration=9.0), _gl_job("release", "success", duration=90.0)]
        if argv[:3] == ["glab", "api", "--paginate"] and "pipelines/555/bridges" in argv[3]:
            return [{"name": "etap-5", "downstream_pipeline": {"id": 556, "status": "success"}}]
        if argv[:3] == ["glab", "api", "--paginate"] and "pipelines/556/jobs" in argv[3]:
            return [
                _gl_job("build-base", "success", duration=400.0),
                _gl_job("integration:general", "success", duration=600.0),
            ]
        raise AssertionError(f"Nieoczekiwane wywołanie CLI: {argv}")

    gh_grouped, gh_meta, _ = drp.fetch_github_run("o/r", 100, extra_run_ids=[101], run_cli=fake_cli)
    gl_grouped, gl_meta, _ = drp.fetch_gitlab_pipeline("62", 555, stub=False, run_cli=fake_cli)
    assert gh_meta["head_sha"] == "deadbeef"
    assert "lint" in gh_grouped
    assert "release" in gh_grouped
    assert gl_meta["id"] == 555
    assert gl_meta["child_pipeline_ids"] == [556]
    assert gl_grouped["release"][0].duration_s == 90.0
    assert gl_grouped["build-base"][0].status == "success"
    assert gl_grouped["integration"][0].flavor == "general"

    # Tryb stub nie woła glab api
    before = len(calls)
    stub_grouped, stub_meta, stub_extra = drp.fetch_gitlab_pipeline("62", None, stub=True, run_cli=fake_cli)
    assert len(calls) == before
    assert len(stub_grouped) == 19
    assert stub_meta["status"] == "stub"
    assert stub_extra == []


def test_build_parity_matrix_and_divergences():
    gh_jobs = [
        _gh_job(spec.gh_name, "success")
        for spec in drp.PARITY_JOBS
        if spec.canonical_id not in ("integration", "ephemeral", "retry", "ready")
    ]
    gh_jobs.extend(
        [
            _gh_job("5. Integracja (general)", "success", completed="2026-12-07T10:10:00Z"),
            _gh_job("5. Integracja (radiologia)", "failure", completed="2026-12-07T10:15:00Z", exit_code=1),
            _gh_job("6b. Wdrożenie tymczasowe (OpenStack)", "skipped"),
            _gh_job("Gotowe do code review", "failure"),
        ]
    )
    gl_jobs = [
        _gl_job("changes", "success", duration=2.0),
        _gl_job("lint", "success", duration=11.0),
        _gl_job("formal-logic", "skipped", duration=0.0),
        _gl_job("build-check", "failed", duration=20.0, exit_code=2),
        _gl_job("security", "failed", duration=15.0, exit_code=2),  # vs GH success -> FAIL
        _gl_job("observability", "success", duration=5.0),
        _gl_job("unit", "running", duration=3.0),
        _gl_job("mutation", "success", duration=40.0),
        _gl_job("telemetry", "success", duration=8.0),
        _gl_job("integration: [general]", "success", duration=500.0),
        _gl_job("integration: [radiologia]", "failed", duration=700.0, exit_code=2),
    ]
    gh_grouped, _ = drp.parse_github_jobs({"jobs": gh_jobs})
    # Wymuś exit_code=2 na GH security, a w build-check GH miał success -> testujemy oba rodzaje rozbieżności
    gl_grouped, extra = drp.parse_gitlab_jobs(gl_jobs)

    report = drp.build_parity_matrix(
        gh_grouped,
        gl_grouped,
        gh_meta={"id": 10, "head_sha": "abc123", "head_branch": "main", "repository": {"full_name": "o/r"}},
        gl_meta={"id": 20, "project_id": "62"},
        extra_gitlab_jobs=extra,
        stub_mode=False,
    )
    by_id = {r.canonical_id: r for r in report.rows}
    assert by_id["lint"].parity == "PASS"
    assert by_id["lint"].duration_delta_s == -4.0  # 11.0 - 15.0
    assert by_id["build-check"].parity == "FAIL"
    assert by_id["formal-logic"].parity == "FAIL"  # GH success vs GL skipped
    assert by_id["unit"].parity == "PENDING"
    assert by_id["ephemeral"].parity == "SKIP"  # GH skipped & GL brak (nie-WP3)
    assert by_id["retry"].parity == "SKIP"  # brak po obu stronach
    assert by_id["ready"].parity == "GH_ONLY"  # GitHub-only (NEEDS/ready.sh)
    assert by_id["security-report"].parity == "GH_ONLY"  # GitHub-only (Code scanning)
    assert by_id["telemetry"].parity == "PASS"  # WP5 (.post + ci-observability.yml)
    assert by_id["integration"].parity == "FAIL"  # matrix radiologia rc=1 vs rc=2

    flavors = {r.flavor: r for r in report.flavor_rows}
    assert flavors["general"].parity == "PASS"
    assert flavors["radiologia"].parity == "FAIL"
    assert "kod wyjścia 1 != 2" in flavors["radiologia"].note

    md = drp.render_markdown(report)
    assert "## Rozbicie macierzy `integration` per flavor" in md
    assert "## Rozbieżności i braki" in md
    assert "## Etapy GitHub-only (bez odpowiednika 1:1 w GitLab)" in md
    assert "`changes (success, 2s)`" in md


def test_classify_parity_edge_cases():
    wp3_spec = drp.SPEC_BY_ID["lint"]
    gh_only_spec = drp.SPEC_BY_ID["ready"]
    gh_skip = drp.NormalizedJob("lint", "1. Lint", "github", "skipped")
    gl_ok = drp.NormalizedJob("lint", "lint", "gitlab", "success", exit_code=0)
    assert drp._classify_parity(wp3_spec, gh_skip, None, stub_mode=False)[0] == "MISSING"
    assert drp._classify_parity(wp3_spec, None, gl_ok, stub_mode=False)[0] == "FAIL"
    assert drp._classify_parity(wp3_spec, gh_skip, gl_ok, stub_mode=False)[0] == "FAIL"
    assert drp._classify_parity(gh_only_spec, gh_skip, None, stub_mode=False)[0] == "GH_ONLY"


def test_main_stub_and_strict_and_offline_json(tmp_path, capsys):
    gh_file = tmp_path / "gh.json"
    gl_file = tmp_path / "gl.json"
    out_md = tmp_path / "out/parity.md"
    out_json = tmp_path / "out/parity.json"

    gh_file.write_text(
        json.dumps(
            {
                "run": {"id": 77, "head_sha": "cafe", "head_branch": "feat/x"},
                "jobs": [
                    _gh_job("1. Lint, format i sekrety", "success"),
                    _gh_job("5. Integracja (general)", "success"),
                    _gh_job("unmapped-job", "success"),
                ],
            }
        ),
        encoding="utf-8",
    )

    # 1. Tryb stub z gh-json -> exit 0, w trybie --strict -> exit 1
    rc_stub = drp.main(["--gh-json", str(gh_file), "--gitlab-stub"], run_cli=lambda _: {})
    assert rc_stub == 0
    stdout = capsys.readouterr().out
    assert "STUB (CI w projekcie `62` nieuruchomione)" in stdout
    assert "`gh:unmapped-job`" in stdout

    rc_strict = drp.main(["--gh-json", str(gh_file), "--gitlab-stub", "--strict"], run_cli=lambda _: {})
    assert rc_strict == 1
    capsys.readouterr()

    # 2. Offline json oba (pełny PASS) -> zapis plików MD i JSON, exit 0
    gl_file.write_text(
        json.dumps(
            {
                "pipeline": {"id": 88, "sha": "cafe", "ref": "feat/x"},
                "jobs": [
                    _gl_job("lint", "success", duration=10.0),
                    _gl_job("integration: [general]", "success", duration=20.0),
                ],
            }
        ),
        encoding="utf-8",
    )
    rc_ok = drp.main(
        [
            "--gh-json",
            str(gh_file),
            "--gl-json",
            str(gl_file),
            "--out",
            str(out_md),
            "--json-out",
            str(out_json),
        ]
    )
    assert rc_ok == 0
    assert out_md.exists() and "# Raport parytetu dual-run" in out_md.read_text(encoding="utf-8")
    parsed_json = json.loads(out_json.read_text(encoding="utf-8"))
    assert parsed_json["summary"]["PASS"] == 2
    assert parsed_json["gh_run_id"] == 77
    assert parsed_json["gl_pipeline_id"] == 88


def test_parse_gitlab_runbook_table_9089(tmp_path):
    """Sprawdza parsowanie realnej macierzy #9089 w formacie RB-runnery-testy.md."""
    rb_md = """## 2. Pierwszy realny pipeline `#9089` (2026-12-07, source=schedule, ref=main)

| Job | Etap | Status | Czas | Runner | Przyczyna porażki |
|---|---|---|---|---|---|
| `changes` | przygotowanie | ✅ success | 27 s | docker | — |
| `lint` | lint | ✅ success | 71 s | `tanuki-docker-r1` | — |
| `build-check` | build | ❌ failed | 95 s | `tanuki-docker-r1` | `ssh-keygen: command not found` |
| `security` | security | ❌ failed | 47 s | docker | `sudo: command not found` |
| `observability` | security | ❌ failed | 55 s | docker | `certifi/cacert.pem` |
| `unit` | test | ❌ failed | 25 s | docker | `Unable to locate package kcov` |
| `mutation` | mutacje | ⏭️ skipped | — | — | zależy od `unit` (failed) |
"""
    rb_path = tmp_path / "RB-runnery-testy.md"
    rb_path.write_text(rb_md, encoding="utf-8")
    gh_path = tmp_path / "gh.json"
    gh_path.write_text(
        json.dumps(
            {
                "run": {"id": 47866528244, "head_sha": "240ec0a", "head_branch": "main"},
                "jobs": [_gh_job(s.gh_name, "success") for s in drp.PARITY_JOBS if s.wp3_implemented],
            }
        ),
        encoding="utf-8",
    )
    out_md = tmp_path / "parity-9089.md"
    rc = drp.main(["--gh-json", str(gh_path), "--gl-runbook", str(rb_path), "--out", str(out_md)])
    assert rc == 1
    content = out_md.read_text(encoding="utf-8")
    assert "pipeline `#9089` (projekt `62`)" in content
    assert "`tanuki-docker-r1`" in content
    assert "`changes (success, 27s, docker)`" in content
    assert "ssh-keygen: command not found" in content
    assert "Unable to locate package kcov" in content
    assert "**lint**" not in content  # lint passed, nie trafia do rozbieżności
    assert "- **build-check** (`FAIL`):" in content


def test_gh_only_summary_and_runner_plan_hidden_on_skip():
    """Weryfikuje licznik GH_ONLY, opis SKIP oraz ukrycie GITLAB_RUNNER_PLAN przy SKIP."""
    specs = {s.canonical_id: s for s in drp.PARITY_JOBS}
    gh_grouped, _ = drp.parse_github_jobs(
        [
            _gh_job(specs["lint"].gh_name, "success"),
            _gh_job(specs["build-check"].gh_name, "success"),
            _gh_job(specs["integration"].gh_name, "success"),
            _gh_job(specs["security-report"].gh_name, "success"),
            _gh_job(specs["ready"].gh_name, "success"),
        ]
    )
    report = drp.build_parity_matrix(gh_grouped, {}, stub_mode=False)
    assert report.summary["GH_ONLY"] == 2
    md = drp.render_markdown(report)
    assert "GH_ONLY=2" in md
    assert "Status `GH_ONLY` dotyczy wyłącznie etapów GitHub-only obecnych w porównywanym runie GH" in md

    rows_by_id = {r.canonical_id: r for r in report.rows}
    assert rows_by_id["mutation"].parity == "SKIP"
    assert rows_by_id["integration"].parity == "MISSING"
    assert rows_by_id["build-check"].parity == "MISSING"

    mutation_line = next(line for line in md.splitlines() if line.startswith("| `mutation` |"))
    assert "tanuki-docker-r1" not in mutation_line
    assert "| — | — | **SKIP** |" in mutation_line

    integration_line = next(line for line in md.splitlines() if line.startswith("| `integration` |"))
    assert "ipcmc-cortex-kvm" in integration_line

    build_line = next(line for line in md.splitlines() if line.startswith("| `build-check` |"))
    assert "ipcmc-cortex-builder" in build_line


def test_render_markdown_without_gh_only_explains_skip():
    """Nawet bez wierszy GH_ONLY raport wyjaśnia rozróżnienie GH_ONLY vs SKIP."""
    report = drp.build_parity_matrix({}, {}, stub_mode=False)
    assert report.summary["GH_ONLY"] == 0
    md = drp.render_markdown(report)
    assert "Status `GH_ONLY` dotyczy wyłącznie etapów GitHub-only obecnych w porównywanym runie GH" in md


def test_parse_gitlab_runbook_normalizes_unverified_build_check_cause():
    """Niepotwierdzona przyczyna '(+ brak systemd/rsyslog)' zostaje oznaczona jako [potencjalne, Niezweryfikowane]."""
    rb_md = (
        "## 2. Pierwszy realny pipeline `#9089` (2026-12-07, source=schedule, ref=main)\n\n"
        "| Job | Etap | Status | Czas | Runner | Przyczyna porażki |\n"
        "|---|---|---|---|---|---|\n"
        "| `build-check` | build | ❌ failed | 95 s | `tanuki-docker-r1` "
        "| `ssh-keygen: command not found` (+ brak systemd/rsyslog) |\n"
    )
    gl_grouped, gl_meta, _ = drp.parse_gitlab_runbook_table(rb_md)
    assert gl_meta["id"] == 9089
    assert gl_meta["ref"] == "main"
    cause = gl_grouped["build-check"][0].note
    assert "ssh-keygen: command not found" in cause
    assert "[potencjalne, Niezweryfikowane]" in cause
    assert "(+ brak systemd/rsyslog)" not in cause


def test_run_cli_json_errors_and_main_exit_code_2(monkeypatch, capsys):
    """Błędy CLI (brak binarki, CalledProcessError, timeout, zły JSON) zwracają czytelny kod 2 bez tracebacka."""
    import subprocess as sp

    def raise_not_found(*args, **kwargs):
        raise FileNotFoundError("no such file")

    monkeypatch.setattr(drp.subprocess, "run", raise_not_found)
    with pytest.raises(drp.ParityCliError, match="Brak wymaganego narzędzia CLI"):
        drp._run_cli_json(["gh", "api", "foo"])

    def raise_called_process(*args, **kwargs):
        raise sp.CalledProcessError(returncode=1, cmd=["gh"], stderr="HTTP 404 Not Found")

    monkeypatch.setattr(drp.subprocess, "run", raise_called_process)
    with pytest.raises(drp.ParityCliError, match="HTTP 404 Not Found"):
        drp._run_cli_json(["gh", "api", "foo"])

    def raise_timeout(*args, **kwargs):
        raise sp.TimeoutExpired(cmd=["glab"], timeout=30)

    monkeypatch.setattr(drp.subprocess, "run", raise_timeout)
    with pytest.raises(drp.ParityCliError, match="Przekroczony limit czasu"):
        drp._run_cli_json(["glab", "api", "bar"])

    class FakeCompleted:
        stdout = "{not-json"

    monkeypatch.setattr(drp.subprocess, "run", lambda *a, **kw: FakeCompleted())
    with pytest.raises(drp.ParityCliError, match="Niepoprawny JSON"):
        drp._run_cli_json(["gh", "api", "foo"])

    def failing_cli(_cmd):
        raise drp.ParityCliError("Błąd wywołania gh (kod 1): API rate limit")

    rc = drp.main(["--gh-run-id", "123", "--gitlab-stub"], run_cli=failing_cli)
    assert rc == 2
    assert "API rate limit" in capsys.readouterr().err


def test_parse_gitlab_runbook_validation_and_cli_override(tmp_path, capsys):
    """Waliduje brak tabeli / brak metadanych pipeline oraz nadpisanie --gl-pipeline-id i --gl-ref."""
    with pytest.raises(ValueError, match="Brak wierszy jobów"):
        drp.parse_gitlab_runbook_table("# Brak tabeli\n")

    rb_no_meta = """| Job | Etap | Status | Czas | Runner | Przyczyna porażki |
|---|---|---|---|---|---|
| `lint` | lint | ✅ success | 71 s | `tanuki-docker-r1` | — |
"""
    with pytest.raises(ValueError, match="Brak ID pipeline'u lub refa"):
        drp.parse_gitlab_runbook_table(rb_no_meta)

    gl_grouped, gl_meta, _ = drp.parse_gitlab_runbook_table(rb_no_meta, pipeline_id=9123, ref="feat/ci")
    assert len(gl_grouped["lint"]) == 1
    assert gl_meta["id"] == 9123
    assert gl_meta["ref"] == "feat/ci"

    rb_file = tmp_path / "rb-no-meta.md"
    rb_file.write_text(rb_no_meta, encoding="utf-8")
    assert drp.main(["--gl-runbook", str(rb_file)]) == 2
    assert "Brak ID pipeline'u lub refa" in capsys.readouterr().err

    gh_file = tmp_path / "gh-lint.json"
    gh_file.write_text(json.dumps({"jobs": [_gh_job("1. Lint, format i sekrety", "success")]}), encoding="utf-8")
    out_md = tmp_path / "out.md"
    rc_ok = drp.main(
        [
            "--gh-json",
            str(gh_file),
            "--gl-runbook",
            str(rb_file),
            "--gl-pipeline-id",
            "9123",
            "--gl-ref",
            "feat/ci",
            "--out",
            str(out_md),
        ]
    )
    assert rc_ok == 0
    content = out_md.read_text(encoding="utf-8")
    assert "pipeline `#9123`" in content
    assert "`feat/ci`" in content


def test_build_parity_matrix_handles_non_dict_gh_repository():
    """Pole repository będące None lub stringiem w gh_meta nie powoduje AttributeError."""
    r_none = drp.build_parity_matrix({}, {}, gh_meta={"repository": None, "repo": "fallback/repo"})
    assert r_none.gh_repo == "fallback/repo"

    r_str = drp.build_parity_matrix({}, {}, gh_meta={"repository": "org/str-repo"})
    assert r_str.gh_repo == "org/str-repo"


def test_observability_split_pass_fail_and_incomplete():
    """#449 split: observability-wazuh i observability-vnc agregują się fail-closed do observability."""
    gh_grouped, _ = drp.parse_github_jobs(
        [_gh_job("3.5. Kontrakty obrazu", "success", completed="2026-12-07T10:01:20Z")]
    )

    # 1. Wszystkie 3 joby zielone -> observability PASS + tabela split z GL_ONLY
    gl_ok, extra_ok = drp.parse_gitlab_jobs(
        [
            _gl_job("observability", "success", duration=18.0, runner_name="ipcmc-cortex-builder"),
            _gl_job("observability-wazuh", "success", duration=42.0, runner_name="ipcmc-cortex-builder"),
            _gl_job("observability-vnc", "success", duration=35.0, runner_name="ipcmc-cortex-builder"),
        ]
    )
    assert extra_ok == []
    rep_ok = drp.build_parity_matrix(gh_grouped, gl_ok)
    obs_row = next(r for r in rep_ok.rows if r.canonical_id == "observability")
    assert obs_row.parity == "PASS"
    assert obs_row.gl_duration_s == 42.0
    assert {sr.canonical_id: sr.parity for sr in rep_ok.observability_split_rows} == {
        "observability": "PASS",
        "observability-wazuh": "GL_ONLY",
        "observability-vnc": "GL_ONLY",
    }
    md_ok = drp.render_markdown(rep_ok)
    assert "## Rozbicie `observability` (GitLab-only split, #449)" in md_ok
    assert "`observability-wazuh`" in md_ok and "`observability-vnc`" in md_ok

    # 2. Porażka observability-wazuh mimo zielonego observability -> FAIL (fail-closed)
    gl_fail, _ = drp.parse_gitlab_jobs(
        [
            _gl_job("observability", "success", duration=18.0),
            _gl_job("observability-wazuh", "failed", duration=22.0, exit_code=1),
            _gl_job("observability-vnc", "success", duration=30.0),
        ]
    )
    rep_fail = drp.build_parity_matrix(gh_grouped, gl_fail)
    assert next(r for r in rep_fail.rows if r.canonical_id == "observability").parity == "FAIL"
    assert {sr.canonical_id: sr.parity for sr in rep_fail.observability_split_rows}["observability-wazuh"] == "FAIL"

    # 3. Niekompletny split (tylko wazuh bez vnc) -> FAIL
    gl_incomplete, _ = drp.parse_gitlab_jobs(
        [_gl_job("observability", "success"), _gl_job("observability-wazuh", "success")]
    )
    rep_inc = drp.build_parity_matrix(gh_grouped, gl_incomplete)
    obs_inc = next(r for r in rep_inc.rows if r.canonical_id == "observability")
    assert obs_inc.parity == "FAIL"
    assert "split #449 fail-closed" in obs_inc.note

    # 4. P1 fail-closed: static=skipped lub split=skipped NIE może dawać PASS
    gl_static_skip, _ = drp.parse_gitlab_jobs(
        [
            _gl_job("observability", "skipped"),
            _gl_job("observability-wazuh", "success"),
            _gl_job("observability-vnc", "success"),
        ]
    )
    rep_ss = drp.build_parity_matrix(gh_grouped, gl_static_skip)
    assert next(r for r in rep_ss.rows if r.canonical_id == "observability").parity == "FAIL"

    gl_split_skip, _ = drp.parse_gitlab_jobs(
        [
            _gl_job("observability", "success"),
            _gl_job("observability-wazuh", "skipped"),
            _gl_job("observability-vnc", "success"),
        ]
    )
    rep_sp = drp.build_parity_matrix(gh_grouped, gl_split_skip)
    assert next(r for r in rep_sp.rows if r.canonical_id == "observability").parity == "FAIL"
    assert {sr.canonical_id: sr.parity for sr in rep_sp.observability_split_rows}["observability-wazuh"] == "FAIL"


def test_stage5_child_pipeline_skipped_and_child_json(tmp_path):
    """#451 gitlab_stage5 child: etap-5-pominiety -> skipped PASS oraz --gl-child-json offline."""
    gh_skip, _ = drp.parse_github_jobs(
        [_gh_job("5a. Budowa bazy", "skipped"), _gh_job("5. Integracja (${{ matrix.flavor }})", "skipped")]
    )
    gl_skip, extra_skip = drp.parse_gitlab_jobs(
        [_gl_job("etap-5-pominiety", "success", duration=4.0, runner_name="ipcmc-cortex-kvm")]
    )
    assert extra_skip == []
    rep_skip = drp.build_parity_matrix(gh_skip, gl_skip)
    by_id = {r.canonical_id: r for r in rep_skip.rows}
    assert by_id["build-base"].parity == "PASS"
    assert by_id["integration"].parity == "PASS"
    assert "etap-5-pominiety" in by_id["build-base"].note

    # Gdy etap-5-pominiety padł -> propaguje failure
    gl_skip_fail, _ = drp.parse_gitlab_jobs([_gl_job("etap-5-pominiety", "failed")])
    rep_skip_fail = drp.build_parity_matrix(gh_skip, gl_skip_fail)
    assert next(r for r in rep_skip_fail.rows if r.canonical_id == "build-base").parity == "FAIL"

    # CLI offline --gl-json + --gl-child-json
    gh_file = tmp_path / "gh.json"
    gl_file = tmp_path / "gl.json"
    child_file = tmp_path / "gl-child.json"
    out_md = tmp_path / "parity.md"
    gh_file.write_text(
        json.dumps(
            {
                "run": {"id": 4816, "head_sha": "081bff2", "head_branch": "main"},
                "jobs": [
                    _gh_job("1. Lint, format i sekrety", "success"),
                    _gh_job("5a. Budowa bazy", "success"),
                    _gh_job("5. Integracja (general)", "success"),
                ],
            }
        ),
        encoding="utf-8",
    )
    gl_file.write_text(
        json.dumps({"pipeline": {"id": 9354, "sha": "081bff2", "ref": "main"}, "jobs": [_gl_job("lint", "success")]}),
        encoding="utf-8",
    )
    child_file.write_text(
        json.dumps(
            {
                "pipeline": {"id": 9355},
                "jobs": [
                    _gl_job("build-base", "success", duration=1400.0, runner_name="ipcmc-cortex-kvm"),
                    _gl_job("integration:general", "success", duration=1500.0, runner_name="ipcmc-cortex-kvm"),
                ],
            }
        ),
        encoding="utf-8",
    )
    rc = drp.main(
        ["--gh-json", str(gh_file), "--gl-json", str(gl_file), "--gl-child-json", str(child_file), "--out", str(out_md)]
    )
    assert rc == 0
    md = out_md.read_text(encoding="utf-8")
    assert "pipeline `#9354` (projekt `62`) + child `#9355`" in md
    assert "`general`" in md


def test_gl_rules_gated_4c_4d_parity_and_drift():
    """#458: gl_rules_gated dla 4c/4d daje SKIP przy GH skipped+GL brak, MISSING przy dryfie rules."""
    specs = {s.canonical_id: s for s in drp.PARITY_JOBS}
    assert specs["formal-logic"].wp3_implemented and specs["formal-logic"].gl_rules_gated
    assert specs["flaky-detect"].wp3_implemented and specs["flaky-detect"].gl_rules_gated

    # 1. Brak zmian formal -> GH skipped + GL nieobecny => SKIP; flaky-detect opt-in nieuruchomiony => SKIP
    gh_skip, _ = drp.parse_github_jobs(
        [
            _gh_job("4d. Modele wydania i decyzji eksportowej", "skipped"),
            _gh_job("4c. Detekcja niestabilności (kolejność)", "skipped"),
        ]
    )
    rep_skip = drp.build_parity_matrix(gh_skip, {})
    by_id = {r.canonical_id: r for r in rep_skip.rows}
    assert by_id["formal-logic"].parity == "SKIP"
    assert by_id["flaky-detect"].parity == "SKIP"

    # 2. Dryf rules:changes (GH uruchomił 4d/4c, w GL brak) => MISSING
    gh_run, _ = drp.parse_github_jobs(
        [
            _gh_job("4d. Modele wydania i decyzji eksportowej", "success"),
            _gh_job("4c. Detekcja niestabilności (kolejność)", "success"),
        ]
    )
    rep_miss = drp.build_parity_matrix(gh_run, {})
    assert next(r for r in rep_miss.rows if r.canonical_id == "formal-logic").parity == "MISSING"
    assert next(r for r in rep_miss.rows if r.canonical_id == "flaky-detect").parity == "MISSING"

    # 3. Nadmiarowe uruchomienie GL (GH skipped + GL success) => FAIL
    gl_over, _ = drp.parse_gitlab_jobs([_gl_job("formal-logic", "success", duration=40.0)])
    rep_over = drp.build_parity_matrix(gh_skip, gl_over)
    assert next(r for r in rep_over.rows if r.canonical_id == "formal-logic").parity == "FAIL"

    # 4. Zgodne uruchomienie po obu stronach => PASS
    rep_pass = drp.build_parity_matrix(gh_run, gl_over)
    assert next(r for r in rep_pass.rows if r.canonical_id == "formal-logic").parity == "PASS"


def test_sha_mismatch_both_skipped_wp3_allow_failure_and_edge_cases(tmp_path):
    """Regresje P1/P2/P3 z review #457: SHA mismatch, both-skipped WP3, allow_failure, blocked, child-json."""
    gh_ok, _ = drp.parse_github_jobs([_gh_job("1. Lint, format i sekrety", "success")])
    gl_ok, _ = drp.parse_gitlab_jobs([_gl_job("lint", "success")])

    # 1. P1 SHA mismatch blokuje PASS i ustawia sha_match=False
    rep_bad_sha = drp.build_parity_matrix(
        gh_ok,
        gl_ok,
        gh_meta={"id": 1, "head_sha": "aaaa111", "head_branch": "main"},
        gl_meta={"id": 2, "sha": "bbbb222", "ref": "feat/x", "child_pipeline_ids": ["9355"]},
    )
    assert rep_bad_sha.sha_match is False
    assert rep_bad_sha.ref_match is False
    assert rep_bad_sha.gl_child_pipeline_ids == [9355]
    assert next(r for r in rep_bad_sha.rows if r.canonical_id == "lint").parity == "FAIL"
    assert rep_bad_sha.summary["PASS"] == 0
    md = drp.render_markdown(rep_bad_sha)
    assert "SHA MISMATCH" in md and "REF MISMATCH" in md

    # Krótki vs pełny SHA tego samego commita -> sha_match=True
    rep_same_sha = drp.build_parity_matrix(
        gh_ok, gl_ok, gh_meta={"head_sha": "abc1234567890"}, gl_meta={"sha": "abc1234"}
    )
    assert rep_same_sha.sha_match is True
    assert next(r for r in rep_same_sha.rows if r.canonical_id == "lint").parity == "PASS"

    # 2. P1/P2 wymagany job WP3 skipped po obu stronach => FAIL (nie PASS)
    gh_lint_skip, _ = drp.parse_github_jobs([_gh_job("1. Lint, format i sekrety", "skipped")])
    gl_lint_skip, _ = drp.parse_gitlab_jobs([_gl_job("lint", "skipped")])
    rep_both_skip = drp.build_parity_matrix(gh_lint_skip, gl_lint_skip)
    assert next(r for r in rep_both_skip.rows if r.canonical_id == "lint").parity == "FAIL"

    # 3. P2 allow_failure w GL nadal FAIL (job-level) z jawną notką; blocked -> failure
    gl_allow_fail, _ = drp.parse_gitlab_jobs(
        [
            _gl_job("lint", "failed", allow_failure=True),
            _gl_job("security", "blocked"),
        ]
    )
    assert gl_allow_fail["security"][0].status == "failure"
    rep_af = drp.build_parity_matrix(gh_ok, gl_allow_fail)
    lint_row = next(r for r in rep_af.rows if r.canonical_id == "lint")
    assert lint_row.parity == "FAIL"
    assert "parytet job-level" in lint_row.note

    # 4. P3 --gl-child-json bez --gl-json nie wpada w tryb stub
    gh_s5 = tmp_path / "gh-s5.json"
    child_only = tmp_path / "child-only.json"
    out_json = tmp_path / "child-only-out.json"
    gh_s5.write_text(
        json.dumps({"run": {"id": 10, "head_sha": "abc1234"}, "jobs": [_gh_job("5a. Budowa bazy", "success")]}),
        encoding="utf-8",
    )
    child_only.write_text(
        json.dumps({"pipeline": {"id": 9355, "sha": "abc1234"}, "jobs": [_gl_job("build-base", "success")]}),
        encoding="utf-8",
    )
    rc_child = drp.main(["--gh-json", str(gh_s5), "--gl-child-json", str(child_only), "--json-out", str(out_json)])
    assert rc_child == 0
    parsed = json.loads(out_json.read_text(encoding="utf-8"))
    assert parsed["stub_mode"] is False
    assert parsed["gl_child_pipeline_ids"] == [9355]


def test_telemetry_flip_main_extra_run_vs_mr_skip(capsys):
    """Telemetry (WP5): na MR SKIP, na main bez --gh-extra-run-id FAIL z podpowiedzią, z nim PASS."""
    spec = drp.SPEC_BY_ID["telemetry"]
    assert spec.wp3_implemented is True
    assert spec.github_only is False
    assert spec.gl_protected_only is True

    # 1. MR / niechroniony ref: brak telemetry po obu stronach -> SKIP
    mr_report = drp.build_parity_matrix({}, {})
    assert next(r for r in mr_report.rows if r.canonical_id == "telemetry").parity == "SKIP"

    # 2. GH skipped + GL brak przy gl_protected_only=True -> SKIP (nie MISSING mimo wp3_implemented=True)
    gh_skip = drp.NormalizedJob("telemetry", "Telemetria przebiegu CI", "github", "skipped")
    assert drp._classify_parity(spec, gh_skip, None, stub_mode=False)[0] == "SKIP"

    # 3. GH uruchomił ci-observability.yml, ale w GL brak joba -> MISSING
    gh_ok = drp.NormalizedJob("telemetry", "Telemetria przebiegu CI", "github", "success")
    assert drp._classify_parity(spec, gh_ok, None, stub_mode=False)[0] == "MISSING"

    # 4. Main w GL (.post telemetry) bez --gh-extra-run-id -> FAIL + podpowiedź o ci-observability.yml
    def fake_cli_no_extra(argv):
        if argv[:3] == ["gh", "api", "repos/o/r/actions/runs/100"]:
            return {"id": 100, "head_sha": "abc", "head_branch": "main"}
        if argv[:3] == ["gh", "api", "--paginate"] and "runs/100/jobs" in argv[3]:
            return {"jobs": [_gh_job("1. Lint, format i sekrety", "success")]}
        if argv[:2] == ["glab", "api"] and argv[2] == "projects/62/pipelines/500":
            return {"id": 500, "sha": "abc", "ref": "main", "status": "success"}
        if argv[:3] == ["glab", "api", "--paginate"] and "pipelines/500/jobs" in argv[3]:
            return [_gl_job("lint", "success"), _gl_job("telemetry", "success", duration=9.0)]
        if argv[:3] == ["glab", "api", "--paginate"] and "pipelines/500/bridges" in argv[3]:
            return []
        raise AssertionError(f"Nieoczekiwane CLI: {argv}")

    rc_missing_extra = drp.main(
        ["--repo", "o/r", "--gh-run-id", "100", "--gl-pipeline-id", "500"],
        run_cli=fake_cli_no_extra,
    )
    assert rc_missing_extra == 1
    out_missing = capsys.readouterr().out
    assert "`telemetry`" in out_missing
    assert "--gh-extra-run-id" in out_missing and "ci-observability.yml" in out_missing

    # 5. Main z --gh-extra-run-id (ci-observability.yml) -> PASS i rc=0
    def fake_cli_with_extra(argv):
        if argv[:3] == ["gh", "api", "--paginate"] and "runs/101/jobs" in argv[3]:
            return {"jobs": [_gh_job("Telemetria przebiegu CI", "success")]}
        return fake_cli_no_extra(argv)

    rc_with_extra = drp.main(
        ["--repo", "o/r", "--gh-run-id", "100", "--gh-extra-run-id", "101", "--gl-pipeline-id", "500"],
        run_cli=fake_cli_with_extra,
    )
    assert rc_with_extra == 0
    out_ok = capsys.readouterr().out
    telemetry_line = next(line for line in out_ok.splitlines() if line.startswith("| `telemetry` |"))
    assert "**PASS**" in telemetry_line


def test_release_parity_flip_tag_extra_run_vs_non_tag_skip(capsys):
    """Release (WP5): poza tagiem SKIP, na tagu bez --gh-extra-run-id FAIL z podpowiedzią, z nim PASS."""
    spec = drp.SPEC_BY_ID["release"]
    assert spec.wp3_implemented is True
    assert spec.github_only is False
    assert spec.gl_protected_only is True
    assert spec.gl_rules_gated is True
    assert "release" in drp.GITLAB_RUNNER_PLAN

    # 1. Zwykły PR/main bez release po obu stronach -> SKIP
    non_tag = drp.build_parity_matrix({}, {})
    assert next(r for r in non_tag.rows if r.canonical_id == "release").parity == "SKIP"

    # 2. GH skipped + GL brak -> SKIP (gl_rules_gated + gl_protected_only chronią przed MISSING)
    gh_skip = drp.NormalizedJob("release", "Wydanie obrazu (tag)", "github", "skipped")
    assert drp._classify_parity(spec, gh_skip, None, stub_mode=False)[0] == "SKIP"

    # 3. GH release.yml success, ale brak joba release w GL -> MISSING
    gh_ok = drp.NormalizedJob("release", "Wydanie obrazu (tag)", "github", "success")
    assert drp._classify_parity(spec, gh_ok, None, stub_mode=False)[0] == "MISSING"

    # 4. Tag pipeline w GL (child etap-5 z release=success) bez --gh-extra-run-id -> FAIL + podpowiedź
    def fake_cli_tag_no_extra(argv):
        if argv[:3] == ["gh", "api", "repos/o/r/actions/runs/200"]:
            return {"id": 200, "head_sha": "tagsha", "head_branch": "v1.2.3"}
        if argv[:3] == ["gh", "api", "--paginate"] and "runs/200/jobs" in argv[3]:
            return {"jobs": [_gh_job("1. Lint, format i sekrety", "success")]}
        if argv[:2] == ["glab", "api"] and argv[2] == "projects/62/pipelines/600":
            return {"id": 600, "sha": "tagsha", "ref": "v1.2.3", "status": "success"}
        if argv[:3] == ["glab", "api", "--paginate"] and "pipelines/600/jobs" in argv[3]:
            return [_gl_job("lint", "success")]
        if argv[:3] == ["glab", "api", "--paginate"] and "pipelines/600/bridges" in argv[3]:
            return [{"name": "etap-5", "downstream_pipeline": {"id": 601, "status": "success"}}]
        if argv[:3] == ["glab", "api", "--paginate"] and "pipelines/601/jobs" in argv[3]:
            return [_gl_job("release", "success", duration=120.0, runner_name="ipcmc-cortex-kvm")]
        raise AssertionError(f"Nieoczekiwane CLI: {argv}")

    rc_no_extra = drp.main(
        ["--repo", "o/r", "--gh-run-id", "200", "--gl-pipeline-id", "600"],
        run_cli=fake_cli_tag_no_extra,
    )
    assert rc_no_extra == 1
    out_no_extra = capsys.readouterr().out
    assert "`release`" in out_no_extra
    assert "--gh-extra-run-id" in out_no_extra and "release.yml" in out_no_extra

    # 5. Tag pipeline z --gh-extra-run-id (release.yml) -> PASS i rc=0
    def fake_cli_tag_with_extra(argv):
        if argv[:3] == ["gh", "api", "--paginate"] and "runs/201/jobs" in argv[3]:
            return {"jobs": [_gh_job("Wydanie obrazu (tag)", "success")]}
        return fake_cli_tag_no_extra(argv)

    rc_ok = drp.main(
        ["--repo", "o/r", "--gh-run-id", "200", "--gh-extra-run-id", "201", "--gl-pipeline-id", "600"],
        run_cli=fake_cli_tag_with_extra,
    )
    assert rc_ok == 0
    out_ok = capsys.readouterr().out
    release_line = next(line for line in out_ok.splitlines() if line.startswith("| `release` |"))
    assert "**PASS**" in release_line


def test_retry_parity_flip_schedule_extra_pipeline_vs_normal_skip(capsys):
    """Retry (WP5 #25a): normalnie SKIP, GH bez --gl-extra-pipeline-id -> MISSING, z oboma -> PASS."""
    spec = drp.SPEC_BY_ID["retry"]
    assert spec.wp3_implemented is True
    assert spec.github_only is False
    assert spec.gl_protected_only is True
    assert spec.gl_rules_gated is True
    assert spec.gl_name == "retry-scan"
    assert "retry" in drp.GITLAB_RUNNER_PLAN

    # 1. Normalny przebieg bez retry po obu stronach -> SKIP
    normal = drp.build_parity_matrix({}, {})
    assert next(r for r in normal.rows if r.canonical_id == "retry").parity == "SKIP"

    # 2. GH skipped + GL brak -> SKIP (gl_rules_gated + gl_protected_only chronią przed MISSING)
    gh_skip = drp.NormalizedJob("retry", "Ponowienie po awarii infrastruktury", "github", "skipped")
    assert drp._classify_parity(spec, gh_skip, None, stub_mode=False)[0] == "SKIP"

    # 3. GH ci-retry.yml success, ale brak joba retry-scan w GL -> MISSING + podpowiedź --gl-extra-pipeline-id
    gh_ok = drp.NormalizedJob("retry", "Ponowienie po awarii infrastruktury", "github", "success")
    parity, note = drp._classify_parity(spec, gh_ok, None, stub_mode=False)
    assert parity == "MISSING"
    assert "--gl-extra-pipeline-id" in note

    # 4. Z --gh-extra-run-id (ci-retry.yml) oraz --gl-extra-pipeline-id (retry-scan) -> PASS i rc=0
    def fake_cli(argv):
        if argv[:3] == ["gh", "api", "repos/o/r/actions/runs/300"]:
            return {"id": 300, "head_sha": "sha1", "head_branch": "main"}
        if argv[:3] == ["gh", "api", "--paginate"] and "runs/300/jobs" in argv[3]:
            return {"jobs": [_gh_job("1. Lint, format i sekrety", "success")]}
        if argv[:3] == ["gh", "api", "--paginate"] and "runs/301/jobs" in argv[3]:
            return {"jobs": [_gh_job("Ponowienie po awarii infrastruktury", "success")]}
        if argv[:2] == ["glab", "api"] and argv[2] == "projects/62/pipelines/700":
            return {"id": 700, "sha": "sha1", "ref": "main", "status": "success"}
        if argv[:3] == ["glab", "api", "--paginate"] and "pipelines/700/jobs" in argv[3]:
            return [_gl_job("lint", "success")]
        if argv[:3] == ["glab", "api", "--paginate"] and "pipelines/700/bridges" in argv[3]:
            return []
        if argv[:3] == ["glab", "api", "--paginate"] and "pipelines/701/jobs" in argv[3]:
            return [_gl_job("retry-scan", "success", duration=8.0, runner_name="ipcmc-cortex-builder")]
        if argv[:3] == ["glab", "api", "--paginate"] and "pipelines/701/bridges" in argv[3]:
            return []
        raise AssertionError(f"Nieoczekiwane CLI: {argv}")

    rc = drp.main(
        [
            "--repo",
            "o/r",
            "--gh-run-id",
            "300",
            "--gh-extra-run-id",
            "301",
            "--gl-pipeline-id",
            "700",
            "--gl-extra-pipeline-id",
            "701",
        ],
        run_cli=fake_cli,
    )
    assert rc == 0
    out = capsys.readouterr().out
    retry_line = next(line for line in out.splitlines() if line.startswith("| `retry` |"))
    assert "**PASS**" in retry_line


def test_cloud_matrix_job_names_6c_497():
    # 6c to macierz stacków; nazwa joba GitHub zawiera stack (jak flavor w etapie 5).
    assert drp.normalize_github_job_name("6c. Wdrożenie w chmurze (Pulumi, aws-emu)") == ("cloud", "aws-emu")
    assert drp.normalize_github_job_name("6c. Wdrożenie w chmurze (Pulumi, libvirt)") == ("cloud", "libvirt")
    # nierozwinięty szablon przy pominiętym jobie — bez fałszywego „stacka"
    assert drp.normalize_github_job_name("6c. Wdrożenie w chmurze (Pulumi, ${{ matrix.stack }})") == ("cloud", None)
    spec = drp.SPEC_BY_ID["cloud"]
    assert spec.gl_name == "cloud" and spec.wp3_implemented is False and spec.github_only is False
