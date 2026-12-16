"""Diagnoza nieudanych przebiegów CI i decyzja o automatycznym ponowieniu (bez sieci)."""

import ci_gitlab as gl
import pytest

import ci_failures as cf

RUN = {"id": 7, "name": "CI", "run_number": 4, "run_attempt": 1, "conclusion": "failure", "head_branch": "ci/pipeline",
       "head_sha": "abc", "repository": {"full_name": "o/r"}}  # fmt: skip


def job(name, conclusion, steps, check=None):
    return {"name": name, "conclusion": conclusion, "html_url": f"https://x/{name}", "check_run_url": check,
            "steps": [{"name": n, "conclusion": c} for n, c in steps]}  # fmt: skip


# przebieg #4 z PR #1: runner zabity przez OOM osv-scannera — krok "cancelled", job "failure"
INFRA = job("5. Integracja", "failure", [("integration", "success"), ("Podatności", "cancelled")], "https://api/c/1")
TEST = job("2. Build test", "failure", [("checkout", "success"), ("build-check", "failure")], "https://api/c/2")
OOM = job("3. Security", "failure", [("security", "failure")], "https://api/c/3")
GATE = job(cf.GATE_JOB, "failure", [("ready", "failure")], "https://api/c/4")
ANNOTATIONS = {
    "https://api/c/1/annotations": [{"title": None, "message": "The operation was canceled."}],
    "https://api/c/2/annotations": [{"title": "FAIL: 2. Build test", "message": "Kod wyjścia 1"}],
    "https://api/c/3/annotations": [{"title": "OOM: 3. Security", "message": "limit 6G"}],
    "https://api/c/4/annotations": [],
}


class FakeGitHub:
    token = "tok"

    def __init__(self, jobs, run=None, latest="abc"):
        self._jobs, self._run, self.latest, self.posted = jobs, run or RUN, latest, []

    def fetch(self, url, token, data=None, headers=None):
        if data is not None:
            self.posted.append(url)
            return {}
        return ANNOTATIONS.get(url, [])

    def get(self, path):
        assert path == "branches/ci/pipeline"
        return {"commit": {"sha": self.latest}}

    def run(self, run_id):
        return self._run

    def jobs(self, run_id, attempt):
        return self._jobs


@pytest.mark.parametrize(
    "j, annotations, run_conclusion, expected",
    [
        (INFRA, ANNOTATIONS["https://api/c/1/annotations"], "failure", "infra"),
        (TEST, ANNOTATIONS["https://api/c/2/annotations"], "failure", "test"),
        (OOM, ANNOTATIONS["https://api/c/3/annotations"], "failure", "oom"),
        (job("x", "failure", [("a", "failure")]), [{"title": "TIMEOUT: x"}], "failure", "timeout"),
        (job("x", "timed_out", []), [], "failure", "timeout"),
        (job("x", "cancelled", [("a", "cancelled")]), [], "cancelled", "cancelled"),
        (job("x", "cancelled", []), [], "failure", "infra"),
        (
            job("x", "failure", [("a", "success")]),
            [{"message": "runner has received a shutdown signal"}],
            "failure",
            "infra",
        ),
        # przebieg #5: HTTP 504 z releases.hashicorp.com przy instalacji Packera
        (
            job("x", "failure", [("setup-packer", "failure")]),
            [{"message": "Request failed with status code 504"}],
            "failure",
            "infra",
        ),
        (
            job("x", "failure", [("a", "failure")]),
            [{"message": "curl: (6) Could not resolve host: x"}],
            "failure",
            "infra",
        ),
        (job("x", "failure", [("a", "failure")]), [{"message": "Kod wyjścia 1 po 5s"}], "failure", "test"),
        (job("x", "failure", [("Dostęp do KVM", "failure")]), [{"title": "INFRA: brak KVM"}], "failure", "infra"),
        (job("x", "success", []), [], "failure", None),
        (job("x", "skipped", []), [], "failure", None),
    ],
)
def test_classify_job(j, annotations, run_conclusion, expected):
    assert cf.classify_job(j, annotations, run_conclusion) == expected


def test_diagnoza_pomija_bramke_koncowa():
    rows = cf.diagnose(FakeGitHub([INFRA, GATE]), RUN, [INFRA, GATE])
    assert [(r["job"], r["category"], r["step"]) for r in rows] == [("5. Integracja", "infra", "Podatności")]


@pytest.mark.parametrize(
    "jobs, run, latest, expected",
    [
        ([INFRA], RUN, "abc", (True, "tylko awaria infrastruktury na najnowszym commicie")),
        ([INFRA, TEST], RUN, "abc", (False, "są błędy inne niż awaria infrastruktury (test)")),
        (
            [INFRA],
            {**RUN, "run_attempt": 2},
            "abc",
            (False, "przebieg był już ponawiany — dalej ręcznie według runbooka"),
        ),
        ([INFRA], {**RUN, "conclusion": "cancelled"}, "abc", (False, "przebieg anulowany")),
        ([INFRA], RUN, "nowszy", (False, "gałąź ma nowszy commit — liczy się jego przebieg")),
        ([], RUN, "abc", (False, "brak nieudanych jobów")),
    ],
)
def test_should_retry(jobs, run, latest, expected):
    gh = FakeGitHub(jobs, run, latest)
    assert cf.should_retry(gh, run, cf.diagnose(gh, run, jobs)) == expected


def test_retry_zleca_ponowienie_tylko_dla_infra(capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    gh = FakeGitHub([INFRA, GATE])
    assert cf.main(["retry", "--repo", "o/r", "--run-id", "7"], gh=gh) == 0
    assert gh.posted == [f"{cf.API}/repos/o/r/actions/runs/7/rerun-failed-jobs"]
    out = capsys.readouterr().out
    assert "**Automatyczne ponowienie: TAK**" in out
    assert "https://github.com/o/r/blob/abc/docs/ci-runbook.md#infra" in out

    gh = FakeGitHub([INFRA, TEST])
    cf.main(["retry", "--repo", "o/r", "--run-id", "7"], gh=gh)
    assert gh.posted == []


def test_diagnose_bez_decyzji_i_bez_bledow(capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    cf.main(["diagnose", "--repo", "o/r", "--run-id", "7"], gh=FakeGitHub([TEST]))
    out = capsys.readouterr().out
    assert "Błąd testu lub narzędzia" in out and "Automatyczne ponowienie" not in out
    assert "Brak nieudanych jobów." in cf.report({"id": 1}, [], None)


# --- WP5: neutralny pipeline-id i adapter GitLaba ------------------------------------------------


class FakeGitLabFailures:
    def __init__(self):
        self.retried = []

    def run(self, pipeline_id):
        return {**RUN, "id": pipeline_id, "workflow_id": "62", "head_branch": "main"}

    def jobs(self, pipeline_id, attempt):
        return [
            {
                **INFRA,
                "conclusion": "failure",
                "failure_reason": "runner_system_failure",
                "check_run_url": None,
            }
        ]

    def annotations(self, job):
        return []

    def latest_sha(self, ref):
        assert ref == "main"
        return "abc"

    def retry_failed(self, pipeline_id):
        self.retried.append(pipeline_id)


def test_main_gitlab_pipeline_id_and_retry(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    fake = FakeGitLabFailures()
    monkeypatch.setattr(cf, "GitLab", lambda *a, **k: fake)
    assert cf.main(["retry", "--platform", "gitlab", "--pipeline-id", "9232"], gh=fake) == 0
    assert fake.retried == [9232]
    out = capsys.readouterr().out
    assert "Automatyczne ponowienie: TAK" in out


def test_main_neutral_pipeline_id_from_env(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setenv("WLB_CI_RUN_ID", "77")
    gh = FakeGitHub([TEST])
    assert cf.main(["diagnose", "--repo", "o/r"], gh=gh) == 0
    assert "Błąd testu lub narzędzia" in capsys.readouterr().out


def test_allow_failure_job_is_not_real_failure():
    allowed = {**TEST, "allow_failure": True}
    assert cf.classify_job(allowed, [], "failure") is None


def test_retry_with_pipeline_id_uses_run_id_in_url():
    gh = FakeGitHub([INFRA, GATE])
    assert cf.main(["retry", "--repo", "o/r", "--pipeline-id", "9232", "--platform", "github"], gh=gh) == 0
    assert gh.posted == [f"{cf.API}/repos/o/r/actions/runs/9232/rerun-failed-jobs"]


def test_non_numeric_pipeline_id_is_parser_error(monkeypatch):
    monkeypatch.setenv("WLB_CI_RUN_ID", "abc")
    with pytest.raises(SystemExit):
        cf.main(["diagnose", "--repo", "o/r"], gh=FakeGitHub([TEST]))


def _make_gitlab_for_retry(parent_jobs, child_jobs, bridges, guard_logs=None, retried_parent=None, retried_child=None):
    posted = []
    guard_logs = guard_logs or {}
    retried_parent = retried_parent if retried_parent is not None else parent_jobs
    retried_child = retried_child if retried_child is not None else child_jobs

    def fetch(url, token, data=None, headers=None):
        if data is not None and url.endswith("/retry"):
            posted.append(url)
            return {}
        if url.endswith("/pipelines/10017"):
            return {"id": 10017, "iid": 5, "ref": "main", "sha": "abc", "status": "failed", "web_url": "u"}
        if "repository/commits?ref_name=main" in url:
            return [{"id": "abc"}]
        if "pipelines/10017/jobs?include_retried=true" in url:
            return retried_parent
        if "pipelines/10018/jobs?include_retried=true" in url:
            return retried_child
        if "pipelines/10017/jobs?per_page=100" in url:
            return parent_jobs
        if "pipelines/10018/jobs?per_page=100" in url:
            return child_jobs
        if "pipelines/10017/bridges" in url:
            return bridges
        if "pipelines/10018/bridges" in url:
            return []
        raise AssertionError(url)

    def fetch_text(url, token, headers=None):
        for jid, content in guard_logs.items():
            if f"/jobs/{jid}/artifacts/build/ci-logs/guard.jsonl" in url:
                return content
        return None

    provider = gl.GitLab("https://tanuki/api/v4", "62", "tok", fetch=fetch, fetch_text=fetch_text)
    return provider, posted


def test_gitlab_bridges_retry_once_then_stops_on_duplicate_name(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    parent = [{"id": 1, "name": "lint", "status": "success"}]
    child = [{"id": 20, "name": "build-base", "status": "failed", "failure_reason": "runner_system_failure"}]
    bridges = [{"id": 2, "name": "etap-5", "status": "failed", "downstream_pipeline": {"id": 10018}}]

    # 1. próba: brak duplikatów (brak też klucza retried) -> ponawia child 10018
    provider, posted = _make_gitlab_for_retry(parent, child, bridges)
    monkeypatch.setattr(cf, "GitLab", lambda *a, **k: provider)
    assert cf.main(["retry", "--platform", "gitlab", "--pipeline-id", "10017"]) == 0
    assert posted == ["https://tanuki/api/v4/projects/62/pipelines/10018/retry"]

    # 2. próba: duplikat nazwy build-base w ?include_retried=true -> STOP
    retried_child = [
        {"id": 20, "name": "build-base", "status": "failed", "failure_reason": "runner_system_failure"},
        {"id": 21, "name": "build-base", "status": "failed", "failure_reason": "runner_system_failure"},
    ]
    provider2, posted2 = _make_gitlab_for_retry(parent, child, bridges, retried_child=retried_child)
    monkeypatch.setattr(cf, "GitLab", lambda *a, **k: provider2)
    assert cf.main(["retry", "--platform", "gitlab", "--pipeline-id", "10017"]) == 0
    assert posted2 == []
    assert "przebieg był już ponawiany" in capsys.readouterr().out


def test_gitlab_mixed_pipeline_infra_and_test_never_retries(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    parent = [{"id": 1, "name": "lint", "status": "success"}]
    child = [
        {"id": 20, "name": "build-base", "status": "failed", "failure_reason": "runner_system_failure"},
        {"id": 21, "name": "integration:memory", "status": "failed", "failure_reason": "script_failure"},
    ]
    bridges = [{"id": 2, "name": "etap-5", "status": "failed", "downstream_pipeline": {"id": 10018}}]
    guard_logs = {
        21: (
            '{"name": "5. Integracja (memory)", "category": "FAIL", "optional": false,'
            ' "exit_code": 1, "infra": false}\n'
        )
    }
    provider, posted = _make_gitlab_for_retry(parent, child, bridges, guard_logs=guard_logs)
    monkeypatch.setattr(cf, "GitLab", lambda *a, **k: provider)
    assert cf.main(["retry", "--platform", "gitlab", "--pipeline-id", "10017"]) == 0
    assert posted == []
    assert "Automatyczne ponowienie: NIE" in capsys.readouterr().out


def test_gitlab_guard_jsonl_infra_retries_while_oom_and_timeout_never_retry(monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    parent = [{"id": 1, "name": "security", "status": "failed", "failure_reason": "script_failure"}]

    infra_log = '{"name": "3. Security", "category": "INFRA", "optional": false, "exit_code": 0, "infra": true}\n'
    provider_infra, posted_infra = _make_gitlab_for_retry(
        parent,
        [],
        [],
        guard_logs={1: infra_log},
    )
    monkeypatch.setattr(cf, "GitLab", lambda *a, **k: provider_infra)
    assert cf.main(["retry", "--platform", "gitlab", "--pipeline-id", "10017"]) == 0
    assert posted_infra == ["https://tanuki/api/v4/projects/62/pipelines/10017/retry"]

    for bad_cat, code in (("OOM", 137), ("TIMEOUT", 124)):
        provider_bad, posted_bad = _make_gitlab_for_retry(
            parent,
            [],
            [],
            guard_logs={
                1: f'{{"name": "3. Security", "category": "{bad_cat}", "optional": false, "exit_code": {code}}}\n'
            },
        )
        monkeypatch.setattr(cf, "GitLab", lambda *a, _p=provider_bad, **k: _p)
        assert cf.main(["retry", "--platform", "gitlab", "--pipeline-id", "10017"]) == 0
        assert posted_bad == []


def test_gitlab_retry_defaults_to_retry_token_env_and_fails_closed(monkeypatch):
    monkeypatch.setenv("GITLAB_TOKEN", "read-only-pat")
    monkeypatch.delenv("GITLAB_RETRY_TOKEN", raising=False)
    monkeypatch.delenv("CI_JOB_TOKEN", raising=False)
    # Brak GITLAB_RETRY_TOKEN -> błąd parsera (exit 2), bez cichego użycia read_api GITLAB_TOKEN.
    with pytest.raises(SystemExit) as exc:
        cf.main(["retry", "--platform", "gitlab", "--pipeline-id", "10017"])
    assert exc.value.code == 2

    captured = {}

    def fake_gitlab_cls(url, pid, token_env=None):
        captured["token_env"] = token_env
        provider, _ = _make_gitlab_for_retry([{"id": 1, "name": "lint", "status": "success"}], [], [])
        return provider

    monkeypatch.setattr(cf, "GitLab", fake_gitlab_cls)
    assert cf.main(["retry", "--platform", "gitlab", "--pipeline-id", "10017"]) == 0
    assert captured["token_env"] == "GITLAB_RETRY_TOKEN"

    assert cf.main(["retry", "--platform", "gitlab", "--pipeline-id", "10017", "--token-env", "CUSTOM_TOK"]) == 0
    assert captured["token_env"] == "CUSTOM_TOK"


def test_gitlab_scan_retries_only_infra_pipelines_once(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setenv("CI_PIPELINE_ID", "99999")
    posted = []

    def fetch(url, token, data=None, headers=None):
        if data is not None and url.endswith("/retry"):
            posted.append(url)
            return {}
        if "pipelines?status=failed" in url:
            return [{"id": 10017}, {"id": 10019}, {"id": 99999}]
        if url.endswith("/pipelines/10017"):
            return {"id": 10017, "iid": 5, "ref": "main", "sha": "abc", "status": "failed", "web_url": "u1"}
        if url.endswith("/pipelines/10019"):
            return {"id": 10019, "iid": 6, "ref": "main", "sha": "abc", "status": "failed", "web_url": "u2"}
        if "repository/commits?ref_name=main" in url:
            return [{"id": "abc"}]
        if "pipelines/10017/jobs" in url:
            return [{"id": 1, "name": "lint", "status": "failed", "failure_reason": "runner_system_failure"}]
        if "pipelines/10019/jobs" in url:
            return [{"id": 2, "name": "unit", "status": "failed", "failure_reason": "script_failure"}]
        if "bridges" in url:
            return []
        raise AssertionError(url)

    provider = gl.GitLab("https://tanuki/api/v4", "62", "retry-tok", fetch=fetch, fetch_text=lambda *a, **k: None)
    monkeypatch.setattr(cf, "GitLab", lambda *a, **k: provider)
    assert cf.main(["scan", "--platform", "gitlab", "--limit", "5"]) == 0
    assert posted == ["https://tanuki/api/v4/projects/62/pipelines/10017/retry"]
    out = capsys.readouterr().out
    assert "Zlecono ponowienie nieudanych jobów pipeline'u #10017." in out
