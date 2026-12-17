"""Kontrakt .gitlab-ci.yml ↔ ci/formal-paths.txt oraz wymogi parytetu 0/4c/4d (#458, review agy/pi).

Zapobiega cichemu rozjazdowi YAML ↔ docs/skrypty: lista changes:paths w `formal-logic` musi
dokładnie odpowiadać `ci/formal-paths.txt` (to samo źródło czyta `ci/changes.sh`), a joby 0/4c/4d
muszą mieć uzgodnione timeouty, reguły i semantykę allow_failure.
"""

from __future__ import annotations

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
CI = yaml.safe_load((REPO / ".gitlab-ci.yml").read_text())
FORMAL_PATHS = REPO / "ci" / "formal-paths.txt"


def _formal_paths() -> list[str]:
    return [ln.strip() for ln in FORMAL_PATHS.read_text().splitlines() if ln.strip()]


def _expected_glob_paths() -> set[str]:
    # Katalog -> `<dir>/**/*` (GitLab rules:changes, FNM_PATHNAME); plik -> dosłownie.
    return {f"{p}/**/*" if (REPO / p).is_dir() else p for p in _formal_paths()}


def test_workflow_tag_rule_is_first() -> None:
    rules = CI["workflow"]["rules"]
    assert rules[0]["if"] == r"$CI_COMMIT_TAG =~ /^v[0-9]+\.[0-9]+\.[0-9]+$/"
    assert all("CI_COMMIT_TAG" not in r.get("if", "") for r in rules[1:])


def test_net_preflight_timeout_gitdepth_exit_codes() -> None:
    job = CI["net-preflight"]
    assert job["timeout"] == "5m"
    assert job["variables"]["GIT_DEPTH"] == "1"
    # rc 1 raportowy (reference/gating), rc 2 (błąd narzędzia) czerwony.
    assert job["allow_failure"] == {"exit_codes": [1]}


def test_formal_logic_needs_timeout_before_script() -> None:
    job = CI["formal-logic"]
    assert job["needs"] == ["changes", "lint"]
    assert job["timeout"] == "15m"
    assert job["before_script"] == []


def test_formal_logic_changes_paths_match_formal_paths_file() -> None:
    changes_paths: set[str] | None = None
    for rule in CI["formal-logic"]["rules"]:
        if isinstance(rule, dict) and "changes" in rule:
            ch = rule["changes"]
            changes_paths = set(ch["paths"] if isinstance(ch, dict) else ch)
    assert changes_paths is not None, "formal-logic musi mieć regułę changes:paths"
    assert changes_paths == _expected_glob_paths()


def test_formal_logic_first_rule_forces_schedule_web_api() -> None:
    cond = CI["formal-logic"]["rules"][0].get("if", "")
    assert '"schedule"' in cond and '"web"' in cond and '"api"' in cond


def test_flaky_detect_timeout_schedule_guard_and_exact_label_regex() -> None:
    job = CI["flaky-detect"]
    assert job["timeout"] == "35m"
    assert job["allow_failure"] is True
    rules = job["rules"]
    sched = next(r["if"] for r in rules if "schedule" in r.get("if", ""))
    assert 'WLB_FLAKY_DETECT == "1"' in sched
    assert "CI_DEFAULT_BRANCH" in sched
    label = next(r["if"] for r in rules if "CI_MERGE_REQUEST_LABELS" in r.get("if", ""))
    assert "/(^|,)flaky-detect(,|$)/" in label


def test_formal_paths_file_nonempty_and_all_exist() -> None:
    paths = _formal_paths()
    assert paths, "ci/formal-paths.txt nie może być pusty (fail-closed w ci/changes.sh)"
    missing = [p for p in paths if not (REPO / p).exists()]
    assert not missing, f"ścieżki 4d nie istnieją: {missing}"


def test_telemetry_post_stage_allow_failure_lean_env() -> None:
    # Odpowiednik GitHub ci-observability.yml: stage `.post`, niebramkujący, lekkie środowisko.
    job = CI["telemetry"]
    assert job["stage"] == ".post"
    assert job["allow_failure"] is True
    assert job["timeout"] == "10m"
    assert job["before_script"] == []  # ubuntu:24.04 -> python3 instalowany w script
    assert job["cache"] == []
    # nazwa joba = `telemetry` dla parytetu z harnessem WP7 (ci/dual_run_parity.py gl_name)
    assert "telemetry" in CI


def test_telemetry_rules_protected_always_no_mr() -> None:
    rules = CI["telemetry"]["rules"]
    mr = next(r for r in rules if "merge_request_event" in r.get("if", ""))
    assert mr["when"] == "never"  # nie na MR (parytet: GitHub workflow_run tylko z main)
    prot = next(r for r in rules if "CI_COMMIT_REF_PROTECTED" in r.get("if", ""))
    assert prot["when"] == "always"  # chronione refy, także przy porażce wcześniejszych etapów


def test_telemetry_artifacts_and_platform_flag() -> None:
    job = CI["telemetry"]
    art = job["artifacts"]
    assert art["when"] == "always"
    assert "build/ci-telemetry/" in art["paths"]
    assert art["expire_in"] == "90 days"
    script = "\n".join(job["script"])
    assert "--platform gitlab" in script
    assert "$CI_PIPELINE_ID" in script
    assert "GITLAB_TOKEN" in script  # brak PAT -> pomija się
    # PAT-only: env -u CI_JOB_TOKEN wymusza PAT niezależnie od priorytetu tokenów w ci_gitlab.py (#464);
    # projekt 62 nie ma READ_PIPELINES dla job-tokena, więc CI_JOB_TOKEN by nie przeszedł.
    assert "env -u CI_JOB_TOKEN" in script


def test_telemetry_skips_softly_without_pat_and_shallow_clone() -> None:
    job = CI["telemetry"]
    # GIT_DEPTH:1 — job nie potrzebuje historii gita (globalne GIT_DEPTH:0 jest zbędne tutaj).
    assert job["variables"]["GIT_DEPTH"] == "1"
    script = "\n".join(job["script"])
    # Strażnik braku PAT: pusty GITLAB_TOKEN => miękkie `exit 0` PRZED wywołaniem ci_telemetry.py
    # (nie polegamy tylko na obecności stringa — sprawdzamy sam warunek skip + kod wyjścia).
    assert '[ -z "${GITLAB_TOKEN:-}" ]' in script
    guard = script.split('[ -z "${GITLAB_TOKEN:-}" ]', 1)[1]
    assert "exit 0" in guard.split("ci_telemetry.py", 1)[0], "skip musi być przed wywołaniem telemetrii"


def _uses_guard(script: object) -> bool:
    """GitLab dopuszcza zagnieżdżone listy poleceń, np. przy użyciu kotwic YAML."""
    if isinstance(script, list):
        return any(_uses_guard(step) for step in script)
    return isinstance(script, str) and "ci/guard.sh " in script


def test_guard_log_available_on_parent_failure() -> None:
    """Każdy job uruchamiający guard musi udostępnić jego ścieżkę dla diagnozy #480."""
    guarded = {name: job for name, job in CI.items() if isinstance(job, dict) and _uses_guard(job.get("script"))}
    assert {"lint", "security", "unit", "mutation"} <= guarded.keys()
    for name, job in guarded.items():
        artifact = job["artifacts"]
        assert artifact["when"] in {"on_failure", "always"}, name
        assert "build/ci-logs/guard.jsonl" in artifact["paths"], name
        assert "build/ci-logs/" not in artifact["paths"], name
    # Istniejące raporty muszą pozostać dostępne również przy sukcesie.
    for name, path in (("security", "build/code-scanning/"), ("flaky-detect", "build/ci-logs/flaky-detect.json")):
        assert CI[name]["artifacts"]["when"] == "always"
        assert path in CI[name]["artifacts"]["paths"]


def test_changes_tag_forces_empty_base_so_image_is_true() -> None:
    """Tag vX.Y.Z musi zerować BASE przed ci/changes.sh, aby image=true nie zostało pominięte przez doc_only."""
    changes_script = "\n".join(str(step) for step in CI["changes"]["script"])
    assert "CI_COMMIT_TAG" in changes_script
    assert 'export BASE=""' in changes_script


def test_default_retry_and_retry_scan_job_contract() -> None:
    """Natywne retry w default dotyczy tylko infra; retry-scan jest wyizolowany przez WLB_RETRY_SCAN=1."""
    assert CI["default"]["retry"] == {
        "max": 1,
        "when": ["runner_system_failure", "api_failure", "scheduler_failure"],
    }
    job = CI["retry-scan"]
    assert job["stage"] == "przygotowanie"
    assert job["before_script"] == []
    assert job["cache"] == []
    assert job["timeout"] == "5m"
    assert job["variables"]["GIT_DEPTH"] == "1"
    script = "\n".join(job["script"])
    assert "ci/ci_failures.py scan" in script
    assert "--token-env GITLAB_RETRY_TOKEN" in script
    rules = job["rules"]
    assert all('WLB_RETRY_SCAN == "1"' in r.get("if", "") for r in rules)
    sched = next(r["if"] for r in rules if "schedule" in r.get("if", ""))
    assert "CI_DEFAULT_BRANCH" in sched
    # Normalne joby muszą wyciszać się podczas skanu WLB_RETRY_SCAN=1, aby nie odpalać buildów co 15m.
    for name in ("changes", "lint", "unit", "formal-logic", "flaky-detect", "etap-5", "telemetry"):
        job_cfg = CI[name]
        job_rules = CI[job_cfg["extends"]]["rules"] if "extends" in job_cfg else job_cfg["rules"]
        assert any("WLB_RETRY_SCAN" in r.get("if", "") for r in job_rules), f"{name} nie izoluje WLB_RETRY_SCAN"
