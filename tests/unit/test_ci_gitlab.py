"""Adapter GitLaba: normalizacja pipeline/jobów, retry i latest SHA (#25, WP5)."""

import ci_gitlab as gl
import pytest


def test_conclusion_mapping_is_fail_closed():
    assert gl.conclusion("success") == "success"
    assert gl.conclusion("failed") == "failure"
    assert gl.conclusion("canceled") == "cancelled"
    assert gl.conclusion("running") == "in_progress"
    assert gl.conclusion("nieznany") == "failure"
    assert gl.conclusion(None) == "failure"


class FakeFetch:
    def __init__(self):
        self.calls = []

    def __call__(self, url, token, data=None, headers=None):
        self.calls.append((url, token, data, headers))
        if "/pipelines/9232" in url and url.endswith("/jobs?per_page=100"):
            return [
                {
                    "id": 1,
                    "name": "unit",
                    "status": "success",
                    "created_at": "2026-12-09T10:00:00Z",
                    "started_at": "2026-12-09T10:00:01Z",
                    "finished_at": "2026-12-09T10:01:00Z",
                    "runner": {"description": "ipcmc-cortex-builder"},
                    "web_url": "https://tanuki/jobs/1",
                },
                {
                    "id": 2,
                    "name": "mutation",
                    "status": "failed",
                    "failure_reason": "runner_system_failure",
                    "allow_failure": False,
                    "web_url": "https://tanuki/jobs/2",
                },
            ]
        if "/pipelines/9232" in url:
            return {
                "id": 9232,
                "iid": 12,
                "sha": "deadbeef",
                "ref": "main",
                "status": "success",
                "source": "push",
                "created_at": "2026-12-09T10:00:00Z",
                "started_at": "2026-12-09T10:00:01Z",
                "finished_at": "2026-12-09T10:02:00Z",
                "web_url": "https://tanuki/pipelines/9232",
            }
        if "pipelines?sha=deadbeef" in url:
            return [{"id": 9232, "sha": "deadbeef"}]
        if "pipelines?per_page=2" in url:
            return [{"id": 9232}]
        if "merge_requests/7" in url:
            return {"iid": 7, "diff_refs": {"head_sha": "headsha"}, "sha": "mergesha"}
        if "repository/commits?ref_name=main" in url:
            return [{"id": "deadbeef"}]
        if url.endswith("/pipelines/9232/retry"):
            return {}
        raise AssertionError(f"nieoczekiwany URL: {url}")


def test_run_and_jobs_normalization():
    fetch = FakeFetch()
    gitlab = gl.GitLab("https://tanuki/api/v4", "62", "tok", fetch)
    run = gitlab.run(9232)
    assert run["id"] == 9232
    assert run["conclusion"] == "success"
    assert run["head_sha"] == "deadbeef"
    assert run["repository"]["full_name"] == "62"
    jobs = gitlab.jobs(9232)
    assert jobs[0]["conclusion"] == "success"
    assert jobs[0]["runner_name"] == "ipcmc-cortex-builder"
    assert jobs[1]["conclusion"] == "failure"
    assert jobs[1]["failure_reason"] == "runner_system_failure"
    assert gitlab.annotations(jobs[0]) == []


def test_latest_pipeline_merge_request_and_latest_sha():
    gitlab = gl.GitLab("https://tanuki/api/v4", "62", "tok", FakeFetch())
    assert gitlab.latest_pipeline("deadbeef")["id"] == 9232
    assert gitlab.merge_request(7)["diff_refs"]["head_sha"] == "headsha"
    assert gitlab.latest_sha("main") == "deadbeef"


def test_history_and_retry():
    fetch = FakeFetch()
    gitlab = gl.GitLab("https://tanuki/api/v4", "62", "tok", fetch)
    history = gitlab.history("62", 2)
    assert history[0]["run"]["id"] == 9232
    assert len(history[0]["jobs"]) == 2
    gitlab.retry_failed(9232)
    assert fetch.calls[-1][2] == b"{}"


def test_api_error_is_wrapped():
    def boom(url, token, data=None, headers=None):
        raise OSError("sieć")

    gitlab = gl.GitLab("https://tanuki/api/v4", "62", "tok", boom)
    with pytest.raises(gl.GitLabError, match="GitLab API"):
        gitlab.pipeline(1)


def test_latest_pipeline_empty_and_latest_sha_empty():
    def fetch(url, token, data=None, headers=None):
        if "pipelines?sha=" in url:
            return []
        if "repository/commits" in url:
            return []
        raise AssertionError(url)

    gitlab = gl.GitLab("https://tanuki/api/v4", "62", "tok", fetch)
    assert gitlab.latest_pipeline("deadbeef") is None
    with pytest.raises(gl.GitLabError, match="brak commita"):
        gitlab.latest_sha("main")


def test_http_json_rejects_non_http():
    with pytest.raises(ValueError, match="http"):
        gl.http_json("file:///etc/passwd", None)


def test_gitlab_pat_wins_over_ci_job_token_when_both_present(monkeypatch):
    monkeypatch.setenv("CI_JOB_TOKEN", "job-token")
    monkeypatch.setenv("GITLAB_TOKEN", "pat-token")
    seen = {}

    def fetch(url, token, data=None, headers=None):
        seen.update(url=url, token=token, headers=headers)
        return {"id": 1}

    gl.GitLab("https://tanuki/api/v4", "62", fetch=fetch).get("pipelines/1")
    assert seen["token"] == "pat-token"
    assert seen["headers"] == {"PRIVATE-TOKEN": "pat-token"}


def test_gitlab_pat_uses_private_token_header(monkeypatch):
    monkeypatch.delenv("CI_JOB_TOKEN", raising=False)
    monkeypatch.setenv("GITLAB_TOKEN", "pat-token")
    seen = {}

    def fetch(url, token, data=None, headers=None):
        seen.update(token=token, headers=headers)
        return {}

    gl.GitLab("https://tanuki/api/v4", "62", fetch=fetch).get("pipelines/1")
    assert seen["token"] == "pat-token"
    assert seen["headers"] == {"PRIVATE-TOKEN": "pat-token"}


def test_ci_job_token_falls_back_to_job_token_header(monkeypatch):
    monkeypatch.setenv("CI_JOB_TOKEN", "job-token")
    monkeypatch.delenv("GITLAB_TOKEN", raising=False)
    seen = {}

    def fetch(url, token, data=None, headers=None):
        seen.update(token=token, headers=headers)
        return {}

    gl.GitLab("https://tanuki/api/v4", "62", fetch=fetch).get("pipelines/1")
    assert seen["token"] == "job-token"
    assert seen["headers"] == {"JOB-TOKEN": "job-token"}


def test_explicit_token_uses_private_token_header():
    seen = {}

    def fetch(url, token, data=None, headers=None):
        seen.update(token=token, headers=headers)
        return {}

    gl.GitLab("https://tanuki/api/v4", "62", "explicit-token", fetch).get("pipelines/1")
    assert seen["token"] == "explicit-token"
    assert seen["headers"] == {"PRIVATE-TOKEN": "explicit-token"}


def test_explicit_ci_job_token_uses_job_token_header(monkeypatch):
    monkeypatch.setenv("CI_JOB_TOKEN", "job-token")
    seen = {}

    def fetch(url, token, data=None, headers=None):
        seen.update(token=token, headers=headers)
        return {}

    gl.GitLab("https://tanuki/api/v4", "62", "job-token", fetch).get("pipelines/1")
    assert seen["headers"] == {"JOB-TOKEN": "job-token"}


def test_token_header_detection_is_case_insensitive():
    assert gl._has_token_header({"private-token": "x"})
    assert gl._has_token_header({"Job-Token": "x"})
    assert not gl._has_token_header({"Accept": "application/json"})


def test_run_mr_uses_source_branch_and_head_sha_not_merge_sha():
    def fetch(url, token, data=None, headers=None):
        if "/pipelines/7" in url:
            return {
                "id": 7,
                "iid": 3,
                "sha": "mergesha",
                "ref": "refs/merge-requests/7/head",
                "status": "success",
                "created_at": "2026-12-09T10:00:00Z",
                "web_url": "https://tanuki/pipelines/7",
            }
        if "merge_requests/7" in url:
            return {
                "iid": 7,
                "source_branch": "feat/x",
                "diff_refs": {"head_sha": "headsha"},
                "sha": "mergesha",
            }
        raise AssertionError(url)

    run = gl.GitLab("https://tanuki/api/v4", "62", "tok", fetch).run(7)
    assert run["head_branch"] == "feat/x"
    assert run["head_sha"] == "headsha"


def test_latest_sha_for_mr_ref_uses_head_sha():
    def fetch(url, token, data=None, headers=None):
        if "merge_requests/7" in url:
            return {"diff_refs": {"head_sha": "headsha"}, "sha": "mergesha"}
        raise AssertionError(url)

    gitlab = gl.GitLab("https://tanuki/api/v4", "62", "tok", fetch)
    assert gitlab.latest_sha("refs/merge-requests/7/head") == "headsha"


def test_history_does_not_duplicate_pipeline_get():
    calls = []

    def fetch(url, token, data=None, headers=None):
        calls.append(url)
        if "pipelines?per_page=2" in url:
            return [{"id": 9232, "status": "success", "ref": "main", "sha": "deadbeef", "web_url": "u"}]
        if url.endswith("/jobs?per_page=100"):
            return []
        raise AssertionError(url)

    history = gl.GitLab("https://tanuki/api/v4", "62", "tok", fetch).history("62", 2)
    assert history[0]["run"]["id"] == 9232
    assert not any(url.endswith("/pipelines/9232") for url in calls)


def test_is_retried_detects_duplicate_name_without_retried_key():
    def fetch(url, token, data=None, headers=None):
        if "pipelines/100/jobs?include_retried=true" in url:
            return [
                {"id": 1, "name": "lint", "status": "success"},
                {"id": 2, "name": "unit", "status": "failed"},
            ]
        if "pipelines/100/bridges" in url:
            return []
        if "pipelines/101/jobs?include_retried=true" in url:
            # Tanuki 19.6.1 nie zwraca klucza "retried" — sygnałem jest duplikat nazwy.
            return [
                {"id": 10, "name": "unit", "status": "failed"},
                {"id": 11, "name": "unit", "status": "failed"},
            ]
        raise AssertionError(url)

    gitlab = gl.GitLab("https://tanuki/api/v4", "62", "tok", fetch)
    assert gitlab.is_retried(100) is False
    assert gitlab.is_retried(101) is True


def test_jobs_with_bridges_and_child_is_retried():
    def fetch(url, token, data=None, headers=None):
        if "pipelines/10017/jobs?per_page=100" in url:
            return [{"id": 1, "name": "lint", "status": "success"}]
        if "pipelines/10017/bridges" in url:
            return [
                {"id": 2, "name": "etap-5", "status": "failed", "downstream_pipeline": {"id": 10018}},
                {"id": 3, "name": "broken-bridge", "status": "failed", "failure_reason": "api_failure"},
            ]
        if "pipelines/10018/jobs?per_page=100" in url:
            return [{"id": 20, "name": "build-base", "status": "failed", "failure_reason": "runner_system_failure"}]
        if "pipelines/10018/bridges" in url:
            return []
        if "pipelines/10017/jobs?include_retried=true" in url:
            return [{"id": 1, "name": "lint", "status": "success"}]
        if "pipelines/10018/jobs?include_retried=true" in url:
            return [
                {"id": 20, "name": "build-base", "status": "failed"},
                {"id": 21, "name": "build-base", "status": "failed"},
            ]
        raise AssertionError(url)

    gitlab = gl.GitLab("https://tanuki/api/v4", "62", "tok", fetch)
    jobs = gitlab.jobs_with_bridges(10017)
    assert [(j["name"], j["pipeline_id"]) for j in jobs] == [
        ("lint", 10017),
        ("build-base", 10018),
        ("broken-bridge", 10017),
    ]
    assert gitlab.is_retried(10017) is True


@pytest.mark.parametrize(
    "raw_jsonl, expected_titles",
    [
        (
            '{"name": "5. Integracja", "category": "INFRA", "optional": false, "exit_code": 0, "infra": true}\n',
            ["INFRA: 5. Integracja"],
        ),
        (
            '{"name": "step1", "category": "OOM", "optional": false, "exit_code": 137}\n'
            '{"name": "opt", "category": "INFRA", "optional": true, "exit_code": 0}\n',
            ["OOM: step1"],
        ),
        (
            '{"name": "step1", "category": "TIMEOUT", "optional": false, "exit_code": 124}\n',
            ["TIMEOUT: step1"],
        ),
        (
            '{"name": "step1", "category": "FAIL", "optional": false, "exit_code": 1}\n'
            '{"name": "opt", "category": "INFRA", "optional": true, "exit_code": 0}\n',
            [],
        ),
        ('{"name": "step1", "category": "OK", "optional": false, "exit_code": 0}\n', []),
        ("{uszkodzony json\n", []),
        (None, []),
    ],
)
def test_guard_jsonl_to_annotations_is_fail_closed(raw_jsonl, expected_titles):
    anns = gl.guard_jsonl_to_annotations(raw_jsonl)
    assert [a["title"] for a in anns] == expected_titles


def test_gitlab_annotations_reads_guard_jsonl_only_for_script_failure():
    seen = []

    def fetch_text(url, token, headers=None):
        seen.append(url)
        return '{"name": "3. Security", "category": "INFRA", "optional": false, "exit_code": 0, "infra": true}\n'

    gitlab = gl.GitLab("https://tanuki/api/v4", "62", "tok", fetch=lambda *a, **k: {}, fetch_text=fetch_text)
    script_job = {"id": 99, "conclusion": "failure", "allow_failure": False, "failure_reason": "script_failure"}
    assert [a["title"] for a in gitlab.annotations(script_job)] == ["INFRA: 3. Security"]
    assert seen == ["https://tanuki/api/v4/projects/62/jobs/99/artifacts/build/ci-logs/guard.jsonl"]

    # Dla runner_system_failure i success nie pobieramy artefaktu.
    assert gitlab.annotations({"id": 100, "conclusion": "failure", "failure_reason": "runner_system_failure"}) == []
    assert gitlab.annotations({"id": 101, "conclusion": "success", "failure_reason": None}) == []
    assert len(seen) == 1


def test_http_text_rejects_non_http():
    with pytest.raises(ValueError, match="http"):
        gl.http_text("file:///etc/passwd", None)


def test_http_text_handles_200_404_500_and_get_text_wraps_errors(monkeypatch):
    import io
    import urllib.error

    class FakeResp:
        def __init__(self, payload: bytes):
            self._payload = payload

        def read(self) -> bytes:
            return self._payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    seen = []

    def fake_urlopen(req, timeout=60):
        seen.append((req.full_url, dict(req.header_items())))
        if "missing" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, io.BytesIO(b""))
        if "boom" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 500, "Server Error", {}, io.BytesIO(b""))
        return FakeResp(b'{"category": "INFRA"}\n')

    monkeypatch.setattr(gl.urllib.request, "urlopen", fake_urlopen)
    assert gl.http_text("https://tanuki/ok", "tok") == '{"category": "INFRA"}\n'
    assert gl.http_text("https://tanuki/missing", "tok") is None
    with pytest.raises(urllib.error.HTTPError):
        gl.http_text("https://tanuki/boom", "tok")

    gitlab = gl.GitLab("https://tanuki/api/v4", "62", "tok")
    with pytest.raises(gl.GitLabError, match="GitLab API"):
        gitlab.get_text("jobs/1/artifacts/boom")


def test_guard_jsonl_and_bridge_cycle_edge_cases():
    # infra=true bez pola category nadal działa fail-closed
    assert [a["title"] for a in gl.guard_jsonl_to_annotations('\n{"name":"g","infra":true}\n')] == ["INFRA: g"]
    # lista JSON zamiast słownika -> fail-closed
    assert gl.guard_jsonl_to_annotations("[1, 2]\n") == []

    # Cykl w bridges nie zapętla jobs_with_bridges ani is_retried
    def fetch(url, token, data=None, headers=None):
        if "pipelines/10/jobs?per_page=100" in url:
            return [{"id": 1, "name": "a", "status": "success"}]
        if "pipelines/10/bridges" in url:
            return [{"id": 2, "name": "child", "status": "failed", "downstream_pipeline": {"id": 10}}]
        if "pipelines/10/jobs?include_retried=true" in url:
            return [{"id": 1, "name": "a", "status": "success"}]
        raise AssertionError(url)

    gitlab = gl.GitLab("https://tanuki/api/v4", "62", "tok", fetch)
    assert len(gitlab.jobs_with_bridges(10)) == 1
    assert gitlab.is_retried(10) is False


def test_token_env_isolates_retry_token_from_read_api_pat(monkeypatch):
    monkeypatch.setenv("GITLAB_TOKEN", "read-only-pat")
    monkeypatch.setenv("CI_JOB_TOKEN", "job-tok")
    monkeypatch.setenv("GITLAB_RETRY_TOKEN", "retry-api-pat")
    seen = {}

    def fetch(url, token, data=None, headers=None):
        seen.update(url=url, token=token, headers=headers)
        return [{"id": 501, "status": "failed"}]

    client = gl.GitLab("https://tanuki/api/v4", "62", fetch=fetch, token_env="GITLAB_RETRY_TOKEN")
    assert client.failed_pipelines(limit=5) == [{"id": 501, "status": "failed"}]
    assert "pipelines?status=failed&order_by=id&sort=desc&per_page=5" in seen["url"]
    assert seen["token"] == "retry-api-pat"
    assert seen["headers"] == {"PRIVATE-TOKEN": "retry-api-pat"}

    # Gdy dedykowany token nie jest ustawiony, nie spadamy do GITLAB_TOKEN (read_api).
    monkeypatch.delenv("GITLAB_RETRY_TOKEN")
    empty_client = gl.GitLab("https://tanuki/api/v4", "62", fetch=fetch, token_env="GITLAB_RETRY_TOKEN")
    assert empty_client.token is None
