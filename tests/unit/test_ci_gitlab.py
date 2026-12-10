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
