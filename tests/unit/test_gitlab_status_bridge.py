"""Mostek statusów GitLab → GitHub: mapowanie, SHA MR, dedupe i dry-run (#25, WP5)."""

import json
from pathlib import Path

import gitlab_status_bridge as gsb
import pytest

PIPELINE = {
    "id": 9232,
    "sha": "deadbeef",
    "ref": "main",
    "status": "success",
    "web_url": "https://tanuki/pipelines/9232",
}


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("success", "success"),
        ("failed", "failure"),
        ("canceled", "error"),
        ("skipped", "error"),
        ("manual", "error"),
        ("running", "pending"),
        ("pending", "pending"),
        ("created", "pending"),
        ("nieznany", "error"),
        (None, "error"),
    ],
)
def test_state_mapping_is_fail_closed(status, expected):
    assert gsb.state_for(status) == expected


def test_build_status_payload_and_truncation():
    payload = gsb.build_status(PIPELINE, "deadbeef")
    assert payload == {
        "state": "success",
        "context": "dual-run/gitlab",
        "description": "GitLab pipeline #9232: success",
        "target_url": "https://tanuki/pipelines/9232",
    }
    long = gsb.build_status({**PIPELINE, "id": "x" * 200}, "deadbeef", context="c" * 200)
    assert len(long["context"]) == gsb.MAX_CONTEXT
    assert len(long["description"]) == gsb.MAX_DESCRIPTION


def test_build_status_requires_sha():
    with pytest.raises(gsb.BridgeError, match="SHA"):
        gsb.build_status(PIPELINE, "")


class FakeGitLab:
    def __init__(self, mr=None):
        self.mr = mr

    def merge_request(self, iid):
        assert str(iid) == "7"
        return self.mr or {"diff_refs": {"head_sha": "headsha"}, "sha": "mergesha"}


def test_resolve_sha_prefers_explicit():
    assert gsb.resolve_sha(PIPELINE, explicit="explicit") == "explicit"


def test_resolve_sha_branch_uses_pipeline_sha():
    assert gsb.resolve_sha(PIPELINE) == "deadbeef"


def test_resolve_sha_mr_uses_head_sha_not_merge_commit():
    mr_pipeline = {**PIPELINE, "ref": "refs/merge-requests/7/head", "sha": "mergesha"}
    assert gsb.resolve_sha(mr_pipeline, FakeGitLab()) == "headsha"


def test_resolve_sha_mr_without_head_fails():
    mr_pipeline = {**PIPELINE, "ref": "refs/merge-requests/7/head"}
    with pytest.raises(gsb.BridgeError, match="head_sha"):
        gsb.resolve_sha(mr_pipeline, FakeGitLab({"diff_refs": {}}))


def test_should_post_dedupes_same_context():
    desired = gsb.build_status(PIPELINE, "deadbeef")
    assert gsb.should_post([], desired)
    assert not gsb.should_post([desired], desired)
    assert gsb.should_post([{**desired, "state": "failure"}], desired)
    assert gsb.should_post([{**desired, "context": "inny"}], desired)


class FakeGitHub:
    def __init__(self, statuses=None):
        self.statuses_list = statuses or []
        self.posted = []

    def statuses(self, sha):
        assert sha == "deadbeef"
        return self.statuses_list

    def post(self, sha, payload):
        self.posted.append((sha, payload))
        return {}


def test_main_dry_run_from_files(tmp_path: Path, capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    pipeline = tmp_path / "pipeline.json"
    pipeline.write_text(json.dumps(PIPELINE))
    statuses = tmp_path / "statuses.json"
    statuses.write_text(json.dumps([gsb.build_status(PIPELINE, "deadbeef")]))
    assert gsb.main(["--repo", "o/r", "--pipeline-json", str(pipeline), "--statuses-json", str(statuses)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["sha"] == "deadbeef"
    assert out["dry_run"] is True
    assert out["posted"] is False
    assert out["payload"]["state"] == "success"


def test_main_post_posts_only_when_changed(tmp_path: Path, capsys):
    pipeline = tmp_path / "pipeline.json"
    pipeline.write_text(json.dumps(PIPELINE))
    gh = FakeGitHub()
    assert gsb.main(["--repo", "o/r", "--pipeline-json", str(pipeline), "--post"], github=gh) == 0
    assert gh.posted == [("deadbeef", gsb.build_status(PIPELINE, "deadbeef"))]
    out = json.loads(capsys.readouterr().out)
    assert out["posted"] is True

    gh2 = FakeGitHub([gsb.build_status(PIPELINE, "deadbeef")])
    assert gsb.main(["--repo", "o/r", "--pipeline-json", str(pipeline), "--post"], github=gh2) == 0
    assert gh2.posted == []
    assert json.loads(capsys.readouterr().out)["posted"] is False


def test_main_uses_gitlab_latest_pipeline_for_sha(tmp_path: Path, capsys):
    class FakeGitLabClient:
        def latest_pipeline(self, sha):
            assert sha == "deadbeef"
            return PIPELINE

        def merge_request(self, iid):
            raise AssertionError("nie powinno pytać o MR")

    assert gsb.main(["--repo", "o/r", "--sha", "deadbeef"], gitlab=FakeGitLabClient()) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["pipeline_id"] == 9232


def test_main_requires_pipeline_source(tmp_path: Path):
    with pytest.raises(gsb.BridgeError, match="podaj"):
        gsb.main(["--repo", "o/r"])


def test_resolve_sha_mr_without_gitlab_requires_explicit_sha():
    mr_pipeline = {**PIPELINE, "ref": "refs/merge-requests/7/head", "sha": "mergesha"}
    with pytest.raises(gsb.BridgeError, match="--sha"):
        gsb.resolve_sha(mr_pipeline)


def test_github_status_client_calls_api():
    calls = []

    def fetch(url, token, data=None, headers=None):
        calls.append((url, token, data, headers))
        if "/statuses/" in url:
            return {"state": "success"}
        return [{"context": "dual-run/gitlab", "state": "success"}]

    gh = gsb.GitHubStatus("o/r", "tok", fetch)
    assert gh.statuses("deadbeef")[0]["state"] == "success"
    assert gh.post("deadbeef", {"state": "success"}) == {"state": "success"}
    assert calls[0][0].endswith("/commits/deadbeef/statuses?per_page=100")
    assert calls[1][0].endswith("/statuses/deadbeef")
    assert calls[1][1] == "tok"


def test_main_pipeline_id_uses_gitlab_client(tmp_path, capsys):
    class FakeGitLabClient:
        def pipeline(self, pipeline_id):
            assert pipeline_id == 9232
            return PIPELINE

        def merge_request(self, iid):
            raise AssertionError("nie powinno pytać o MR")

    assert gsb.main(["--repo", "o/r", "--pipeline-id", "9232"], gitlab=FakeGitLabClient()) == 0
    assert json.loads(capsys.readouterr().out)["pipeline_id"] == 9232


def test_main_post_requires_repo(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    pipeline = tmp_path / "pipeline.json"
    pipeline.write_text(json.dumps(PIPELINE))
    with pytest.raises(gsb.BridgeError, match="--repo"):
        gsb.main(["--pipeline-json", str(pipeline), "--post"])


def test_main_mr_pipeline_uses_built_gitlab_client_for_head_sha(tmp_path, capsys):
    class FakeGitLabClient:
        def pipeline(self, pipeline_id):
            assert pipeline_id == 7
            return {**PIPELINE, "id": 7, "ref": "refs/merge-requests/7/head", "sha": "mergesha"}

        def merge_request(self, iid):
            assert str(iid) == "7"
            return {"diff_refs": {"head_sha": "headsha"}, "sha": "mergesha"}

    assert gsb.main(["--repo", "o/r", "--pipeline-id", "7"], gitlab=FakeGitLabClient()) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["sha"] == "headsha"
    assert out["pipeline_id"] == 7
