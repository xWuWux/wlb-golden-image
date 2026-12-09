"""Neutralny kontekst CI: precedencja WLB_CI_* > platforma > local (#25, WP5)."""

import ci_context as cc


def test_platform_explicit_and_detected():
    assert cc.platform({"WLB_CI_PLATFORM": "gitlab", "GITHUB_ACTIONS": "true"}) == "gitlab"
    assert cc.platform({"GITHUB_ACTIONS": "true"}) == "github"
    assert cc.platform({"GITLAB_CI": "true"}) == "gitlab"
    assert cc.platform({}) == "local"


def test_pipeline_id_precedence_and_local():
    assert cc.pipeline_id({"WLB_CI_RUN_ID": "333", "CI_PIPELINE_ID": "222", "GITHUB_RUN_ID": "111"}) == "333"
    assert cc.pipeline_id({"CI_PIPELINE_ID": "222", "GITHUB_RUN_ID": "111"}) == "222"
    assert cc.pipeline_id({"GITHUB_RUN_ID": "111"}) == "111"
    assert cc.pipeline_id({}) == "local"


def test_sha_and_ref_precedence():
    assert cc.sha({"WLB_CI_SHA": "aaa", "GITHUB_SHA": "bbb", "CI_COMMIT_SHA": "ccc"}) == "aaa"
    assert cc.sha({"GITHUB_SHA": "bbb", "CI_COMMIT_SHA": "ccc"}) == "bbb"
    assert cc.sha({"CI_COMMIT_SHA": "ccc"}) == "ccc"
    assert cc.ref({"WLB_CI_REF": "w", "GITHUB_REF_NAME": "g", "CI_COMMIT_REF_NAME": "c"}) == "w"
    assert cc.ref({"CI_COMMIT_REF_NAME": "c"}) == "c"


def test_context_bundle():
    ctx = cc.context(
        {"GITLAB_CI": "true", "CI_PIPELINE_ID": "9232", "CI_COMMIT_SHA": "deadbeef", "CI_COMMIT_REF_NAME": "main"}
    )
    assert (ctx.platform, ctx.pipeline_id, ctx.sha, ctx.ref) == ("gitlab", "9232", "deadbeef", "main")
