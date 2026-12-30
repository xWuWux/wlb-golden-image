"""Testy jednostkowe adapterów koperty dowodowej (`ci/evidence_adapters.py`, #414 etap 2)."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ci import evidence as ev  # noqa: E402
from ci import evidence_adapters as ea  # noqa: E402
from ci import perf_summary as ps  # noqa: E402

COMMIT_SHA = "a" * 40
IMAGE_SHA = "b" * 64
FIXTURES_JUNIT = REPO_ROOT / "tests/fixtures/junit"


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _setup_perf_root(tmp_path: Path) -> Path:
    """Kopiuje realne pliki aparatury i budżetu perf do tymczasowego repo."""
    for rel in ("ci/perf.sh", "tests/perf-remote.sh", "ci/perf-budget.env"):
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / rel, dst)
    return tmp_path


def _full_perf_files(root: Path, *, env_extra: str = "", image_sha: str | None = IMAGE_SHA) -> tuple[Path, Path, Path]:
    results_lines = [
        "DETAIL hub_login attempt=1 status=302",
        "RAW hub_login_ms 10 20 30",
        "boot_to_ready_s 35 s",
        "hub_login_ms 20 ms",
        "spawn_first_ms 1000 ms",
        "python_import_pandas_ms 400 ms",
        "pandas_groupby_5m_ms 100 ms",
        "r_load_hades_ms 2200 ms",
        "workspace_write_mbps 110 MiB/s",
        "workspace_read_mbps 5100 MiB/s",
    ]
    samples_lines = [
        "SAMPLE boot_to_ready_s 30 35 40",
        "SAMPLE hub_login_ms 10 20 30",
        "SAMPLE spawn_first_ms 990 1000 1010",
        "SAMPLE python_import_pandas_ms 350 400 700",
        "SAMPLE pandas_groupby_5m_ms 95 100 105",
        "SAMPLE r_load_hades_ms 2100 2200 2400",
        "SAMPLE workspace_write_mbps 100 110 130",
        "SAMPLE workspace_read_mbps 5000 5100 5500",
    ]
    env_lines = [
        "image_path output/wlb-general/wlb-general.qcow2",
        "qemu qemu-img version 8.2.2",
        "kernel 6.8.0-49-generic",
        "runner_image ubuntu24-20261129.29.1",
    ]
    if image_sha is not None:
        env_lines.append(f"image_sha256 {image_sha}")
    if env_extra:
        env_lines.append(env_extra)
    return (
        _write(root, "build/perf/results.txt", "\n".join(results_lines) + "\n"),
        _write(root, "build/perf/samples.txt", "\n".join(samples_lines) + "\n"),
        _write(root, "build/perf/env.txt", "\n".join(env_lines) + "\n"),
    )


def _setup_junit_root(tmp_path: Path) -> Path:
    for rel in ("ci/unit.sh", "ci/flaky_report.py"):
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / rel, dst)
    return tmp_path


def test_perf_to_evidence_valid_matches_budget_metrics_and_samples(tmp_path: Path) -> None:
    root = _setup_perf_root(tmp_path)
    results, samples, env = _full_perf_files(root)
    budget = ps.parse_budget(root / "ci/perf-budget.env")

    envelope = ea.perf_to_evidence(
        results,
        samples,
        env,
        commit_sha=COMMIT_SHA,
        run_id="12345",
        attempt=2,
        flavor="general",
        profile_id="ci-perf",
        root=root,
    )

    assert envelope.suite == "perf"
    assert envelope.image_sha256 == IMAGE_SHA
    assert envelope.attempt == 2
    obs_by_id = {o.metric_id: o for o in envelope.observations}
    assert set(obs_by_id) == set(budget)
    assert obs_by_id["boot_to_ready_s"].status == "measured"
    assert obs_by_id["boot_to_ready_s"].value == 35.0
    assert obs_by_id["boot_to_ready_s"].samples == (30.0, 35.0, 40.0)
    assert obs_by_id["workspace_write_mbps"].unit == "MiB/s"
    assert [s.path for s in envelope.sources] == [
        "build/perf/results.txt",
        "build/perf/samples.txt",
        "build/perf/env.txt",
    ]
    assert envelope.harness_hash == ev.harness_hash(
        (Path("ci/perf.sh"), Path("tests/perf-remote.sh"), Path("ci/perf-budget.env")),
        root,
    )
    assert envelope.environment_hash == ev.environment_hash(
        "ubuntu24-20261129.29.1",
        "6.8.0-49-generic",
        "qemu-img version 8.2.2",
    )


def test_perf_to_evidence_missing_or_invalid_image_sha256_raises(tmp_path: Path) -> None:
    root = _setup_perf_root(tmp_path)
    results, samples, env = _full_perf_files(root, image_sha=None)
    with pytest.raises(ev.EvidenceError, match="image_sha256"):
        ea.perf_to_evidence(
            results,
            samples,
            env,
            commit_sha=COMMIT_SHA,
            run_id="1",
            attempt=1,
            flavor="general",
            profile_id="p",
            root=root,
        )

    _, _, env_unverified = _full_perf_files(root, image_sha="unverified")
    with pytest.raises(ev.EvidenceError, match="image_sha256"):
        ea.perf_to_evidence(
            results,
            samples,
            env_unverified,
            commit_sha=COMMIT_SHA,
            run_id="1",
            attempt=1,
            flavor="general",
            profile_id="p",
            root=root,
        )

    with pytest.raises(ev.EvidenceError, match=r"brak pliku env\.txt"):
        ea.perf_to_evidence(
            results,
            samples,
            root / "build/perf/missing-env.txt",
            commit_sha=COMMIT_SHA,
            run_id="1",
            attempt=1,
            flavor="general",
            profile_id="p",
            root=root,
        )


def test_perf_to_evidence_missing_and_invalid_results_and_samples(tmp_path: Path) -> None:
    root = _setup_perf_root(tmp_path)
    _, samples, env = _full_perf_files(root)

    # Brak results.txt -> wszystkie metryki missing
    missing_env = ea.perf_to_evidence(
        root / "build/perf/no-results.txt",
        samples,
        env,
        commit_sha=COMMIT_SHA,
        run_id="1",
        attempt=1,
        flavor="general",
        profile_id="p",
        root=root,
    )
    assert all(o.status == "missing" for o in missing_env.observations)
    assert [s.path for s in missing_env.sources] == ["build/perf/samples.txt", "build/perf/env.txt"]

    # Uszkodzony results.txt -> wszystkie metryki invalid
    bad_results = _write(root, "build/perf/bad-results.txt", "not_a_valid_line\n")
    invalid_env = ea.perf_to_evidence(
        bad_results,
        samples,
        env,
        commit_sha=COMMIT_SHA,
        run_id="1",
        attempt=1,
        flavor="general",
        profile_id="p",
        root=root,
    )
    assert all(o.status == "invalid" for o in invalid_env.observations)

    # Częściowy results.txt: ERROR, brak próbki, zła mediana, ERROR przy istniejącym pomiarze, brak metryki
    partial_results = _write(
        root,
        "build/perf/partial-results.txt",
        "\n".join(
            [
                "ERROR boot_to_ready_s expected=3 observed=1 reason=provisioning_failed",
                "hub_login_ms 20 ms",
                "python_import_pandas_ms 999 ms",
                "pandas_groupby_5m_ms 100 ms",
                "ERROR pandas_groupby_5m_ms expected=3 observed=3 reason=flaky",
            ]
        )
        + "\n",
    )
    partial_samples = _write(
        root,
        "build/perf/partial-samples.txt",
        "\n".join(
            [
                "SAMPLE python_import_pandas_ms 350 400 700",
                "SAMPLE pandas_groupby_5m_ms 100 100 100",
            ]
        )
        + "\n",
    )
    partial_env = ea.perf_to_evidence(
        partial_results,
        partial_samples,
        env,
        commit_sha=COMMIT_SHA,
        run_id="1",
        attempt=1,
        flavor="general",
        profile_id="p",
        root=root,
    )
    by_id = {o.metric_id: o.status for o in partial_env.observations}
    assert by_id["boot_to_ready_s"] == "invalid"
    assert by_id["hub_login_ms"] == "invalid"
    assert by_id["python_import_pandas_ms"] == "invalid"
    assert by_id["pandas_groupby_5m_ms"] == "invalid"
    assert by_id["r_load_hades_ms"] == "missing"

    # Zła jednostka (np. s zamiast ms) -> perf_summary.parse_results odrzuca plik jako invalid
    bad_unit_results = _write(root, "build/perf/bad-unit.txt", "spawn_first_ms 1000 s\n")
    bad_unit_env = ea.perf_to_evidence(
        bad_unit_results,
        samples,
        env,
        commit_sha=COMMIT_SHA,
        run_id="1",
        attempt=1,
        flavor="general",
        profile_id="p",
        root=root,
    )
    assert all(o.status == "invalid" for o in bad_unit_env.observations)

    # Brak samples.txt dla zmierzonej metryki -> missing
    res_only = _write(root, "build/perf/res-only.txt", "boot_to_ready_s 35 s\n")
    no_samples_env = ea.perf_to_evidence(
        res_only,
        root / "build/perf/no-samples.txt",
        env,
        commit_sha=COMMIT_SHA,
        run_id="1",
        attempt=1,
        flavor="general",
        profile_id="p",
        root=root,
    )
    assert {o.metric_id: o.status for o in no_samples_env.observations}["boot_to_ready_s"] == "missing"

    # Uszkodzony samples.txt -> invalid
    bad_samples = _write(root, "build/perf/bad-samples.txt", "BADLINE\n")
    bad_samples_env = ea.perf_to_evidence(
        res_only,
        bad_samples,
        env,
        commit_sha=COMMIT_SHA,
        run_id="1",
        attempt=1,
        flavor="general",
        profile_id="p",
        root=root,
    )
    assert {o.metric_id: o.status for o in bad_samples_env.observations}["boot_to_ready_s"] == "invalid"


def test_perf_to_evidence_flags_unexpected_metrics_samples_and_errors(tmp_path: Path) -> None:
    root = _setup_perf_root(tmp_path)
    results, samples, env = _full_perf_files(root)
    results.write_text(
        results.read_text(encoding="utf-8")
        + "unexpected_ms 1 ms\n"
        + "ERROR ghost_ms expected=3 observed=0 reason=missing\n",
        encoding="utf-8",
    )
    samples.write_text(samples.read_text(encoding="utf-8") + "SAMPLE ghost_ms 1\n", encoding="utf-8")

    envelope = ea.perf_to_evidence(
        results,
        samples,
        env,
        commit_sha=COMMIT_SHA,
        run_id="1",
        attempt=1,
        flavor="general",
        profile_id="ci-perf",
        root=root,
    )
    by_id = {o.metric_id: o for o in envelope.observations}
    assert by_id["unexpected_ms"].status == "invalid"
    assert "pomiar w results.txt" in (by_id["unexpected_ms"].detail_ref or "")
    assert by_id["ghost_ms"].status == "invalid"
    assert "próbka w samples.txt" in (by_id["ghost_ms"].detail_ref or "")
    assert "ERROR w results.txt" in (by_id["ghost_ms"].detail_ref or "")


def test_perf_to_evidence_invalid_budget_raises(tmp_path: Path) -> None:
    root = _setup_perf_root(tmp_path)
    results, samples, env = _full_perf_files(root)
    bad_budget = _write(root, "ci/bad-budget.env", "unknown_ms=10\n")
    with pytest.raises(ev.EvidenceError, match="budżetu"):
        ea.perf_to_evidence(
            results,
            samples,
            env,
            commit_sha=COMMIT_SHA,
            run_id="1",
            attempt=1,
            flavor="general",
            profile_id="p",
            budget=bad_budget,
            root=root,
        )


def test_junit_to_evidence_real_fixtures_and_duplicates(tmp_path: Path) -> None:
    root = _setup_junit_root(tmp_path)
    reports = root / "build/test-reports"
    reports.mkdir(parents=True)
    shutil.copy2(FIXTURES_JUNIT / "acceptance-sample.xml", reports / "acceptance.xml")
    shutil.copy2(FIXTURES_JUNIT / "pytest-subtests-multi-failure.xml", reports / "pytest.xml")
    shutil.copy2(FIXTURES_JUNIT / "skipped-with-reason.xml", reports / "skipped.xml")
    shutil.copy2(FIXTURES_JUNIT / "malformed.xml", reports / "malformed.xml")
    _write(
        root,
        "build/test-reports/empty.xml",
        '<?xml version="1.0"?><testsuite name="empty" tests="0"></testsuite>\n',
    )
    _write(
        root,
        "build/test-reports/bats/report.xml",
        '<?xml version="1.0"?><testsuite name="bats">'
        '<testcase classname="a" name="t1" time="0.1"/>'
        '<testcase classname="a" name="t1" time="0.2"/>'
        '<testcase classname="a" name="t1#2" time="0.3"/>'
        "</testsuite>\n",
    )

    envelope = ea.junit_to_evidence(
        reports,
        suite="unit",
        commit_sha=COMMIT_SHA,
        run_id="99",
        attempt=1,
        flavor="all",
        profile_id="ci-unit",
        root=root,
    )
    assert envelope.image_sha256 is None
    by_id = {o.metric_id: o for o in envelope.observations}
    assert by_id["AppArmor włączony (aa-enabled)"].status == "measured"
    assert by_id["AppArmor włączony (aa-enabled)"].value == 1.0
    assert by_id["Dropin GRUB 60-wlb-apparmor.cfg istnieje"].value == 0.0
    assert by_id["Faktyczne wylogowanie po limicie sesji — test ręczny"].status == "not_applicable"
    assert by_id["Faktyczne wylogowanie po limicie sesji — test ręczny"].value is None
    assert by_id["tests.unit.test_demo::test_sub[0]"].value == 0.0
    assert by_id["tests.unit.test_features::test_proxy_allowlist"].status == "not_applicable"
    assert by_id["unit::malformed::malformed.xml"].status == "invalid"
    assert by_id["unit::empty::empty.xml"].status == "invalid"
    assert "a::t1" in by_id and "a::t1#2" in by_id and "a::t1#2#2" in by_id


def test_cli_non_ascii_and_leading_zero_attempt_and_stdout_warning(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _setup_junit_root(tmp_path)
    out_dir = root / "build/evidence"
    monkeypatch.setenv("WLB_EVIDENCE_GATING", "0")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_SHA", COMMIT_SHA)
    monkeypatch.setenv("GITHUB_RUN_ID", "777")
    for bad_attempt in ("²", "١", "01", "0"):
        monkeypatch.setenv("GITHUB_RUN_ATTEMPT", bad_attempt)
        rc = ea.main(
            [
                "junit",
                "--root",
                str(root),
                "--reports",
                str(root / "missing"),
                "--out-dir",
                str(out_dir),
                "--flavor",
                "all",
                "--profile-id",
                "ci-unit",
            ]
        )
        assert rc == 0
        captured = capsys.readouterr()
        assert "::warning title=evidence::" in captured.out
        assert captured.err == ""
    assert not out_dir.exists()


def test_junit_to_evidence_missing_dir_and_empty_dir_never_zero_failures(tmp_path: Path) -> None:
    root = _setup_junit_root(tmp_path)

    missing = ea.junit_to_evidence(
        root / "build/missing-reports",
        suite="unit",
        commit_sha=COMMIT_SHA,
        run_id="1",
        attempt=1,
        flavor="all",
        profile_id="ci-unit",
        root=root,
    )
    assert len(missing.observations) == 1
    assert missing.observations[0].status == "missing"
    assert missing.observations[0].value is None
    assert missing.sources == ()

    empty_dir = root / "build/empty-reports"
    empty_dir.mkdir(parents=True)
    no_xml = ea.junit_to_evidence(
        empty_dir,
        suite="unit",
        commit_sha=COMMIT_SHA,
        run_id="1",
        attempt=1,
        flavor="all",
        profile_id="ci-unit",
        root=root,
    )
    assert len(no_xml.observations) == 1
    assert no_xml.observations[0].status == "missing"


def test_cli_no_silent_defaults_gating_and_distinct_filenames(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _setup_perf_root(tmp_path)
    _setup_junit_root(root)
    results, samples, env = _full_perf_files(root)
    out_dir = root / "build/evidence"

    for key in ("GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_ACTIONS"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("WLB_EVIDENCE_GATING", "0")

    # Brak GITHUB_SHA przy WLB_EVIDENCE_GATING=0 -> ostrzeżenie + rc 0, plik nie powstaje
    rc = ea.main(
        [
            "perf",
            "--root",
            str(root),
            "--results",
            str(results),
            "--samples",
            str(samples),
            "--env",
            str(env),
            "--out-dir",
            str(out_dir),
            "--flavor",
            "general",
            "--profile-id",
            "ci-perf",
        ]
    )
    assert rc == 0
    assert "GITHUB_SHA" in capsys.readouterr().err
    assert not out_dir.exists()

    # Brak GITHUB_SHA przy WLB_EVIDENCE_GATING=1 -> rc 1
    monkeypatch.setenv("WLB_EVIDENCE_GATING", "1")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    rc_gate = ea.main(
        [
            "junit",
            "--root",
            str(root),
            "--reports",
            str(root / "missing"),
            "--out-dir",
            str(out_dir),
            "--flavor",
            "all",
            "--profile-id",
            "ci-unit",
        ]
    )
    assert rc_gate == 1
    capsys.readouterr()

    # Niepoprawny WLB_EVIDENCE_GATING -> rc 2
    monkeypatch.setenv("WLB_EVIDENCE_GATING", "maybe")
    assert (
        ea.main(
            [
                "junit",
                "--root",
                str(root),
                "--reports",
                str(root / "missing"),
                "--out-dir",
                str(out_dir),
                "--flavor",
                "all",
                "--profile-id",
                "ci-unit",
            ]
        )
        == 2
    )
    capsys.readouterr()

    # Dwie próby / różne flavory zapisują osobne pliki bez nadpisywania
    monkeypatch.setenv("WLB_EVIDENCE_GATING", "0")
    monkeypatch.setenv("GITHUB_SHA", COMMIT_SHA)
    monkeypatch.setenv("GITHUB_RUN_ID", "777")
    for flavor, attempt in (("general", "1"), ("general", "2"), ("memory", "1")):
        monkeypatch.setenv("GITHUB_RUN_ATTEMPT", attempt)
        assert (
            ea.main(
                [
                    "perf",
                    "--root",
                    str(root),
                    "--results",
                    str(results),
                    "--samples",
                    str(samples),
                    "--env",
                    str(env),
                    "--out-dir",
                    str(out_dir),
                    "--flavor",
                    flavor,
                    "--profile-id",
                    "ci-perf",
                ]
            )
            == 0
        )
    produced = sorted(p.name for p in out_dir.glob("*.json"))
    assert produced == ["perf-general-1.json", "perf-general-2.json", "perf-memory-1.json"]
    for name in produced:
        loaded = ev.load_evidence(out_dir / name)
        assert loaded.schema_version == 1


def test_perf_extra_metric_unit_and_sample_source_and_long_attempt(tmp_path, monkeypatch, capsys):
    root = _setup_perf_root(tmp_path)
    results, samples, env = _full_perf_files(root)
    results.write_text(results.read_text(encoding="utf-8") + "unexpected_ms 42 ms\n", encoding="utf-8")
    samples.write_text(samples.read_text(encoding="utf-8") + "SAMPLE sample_only_ms 7\n", encoding="utf-8")

    envelope = ea.perf_to_evidence(
        results,
        samples,
        env,
        commit_sha=COMMIT_SHA,
        run_id="901",
        attempt=1,
        flavor="general",
        profile_id="ci-perf",
        root=root,
    )
    by_id = {o.metric_id: o for o in envelope.observations}
    assert by_id["unexpected_ms"].status == "invalid"
    assert by_id["unexpected_ms"].unit == "ms"
    assert by_id["unexpected_ms"].detail_ref is not None
    assert "results.txt" in by_id["unexpected_ms"].detail_ref
    assert by_id["sample_only_ms"].status == "invalid"
    assert by_id["sample_only_ms"].detail_ref is not None
    assert "samples.txt" in by_id["sample_only_ms"].detail_ref

    out_dir = tmp_path / "out-long"
    monkeypatch.setenv("WLB_EVIDENCE_GATING", "0")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_SHA", COMMIT_SHA)
    monkeypatch.setenv("GITHUB_RUN_ID", "902")
    for bad_attempt in ("1" * 300, "1" * 4301):
        monkeypatch.setenv("GITHUB_RUN_ATTEMPT", bad_attempt)
        rc = ea.main(
            [
                "perf",
                "--root",
                str(root),
                "--results",
                str(results),
                "--samples",
                str(samples),
                "--env",
                str(env),
                "--out-dir",
                str(out_dir),
                "--flavor",
                "general",
                "--profile-id",
                "ci-perf",
            ]
        )
        assert rc == 0
        assert "::warning" in capsys.readouterr().out
    assert not out_dir.exists()
