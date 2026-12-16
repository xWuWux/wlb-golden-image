"""Etap 5 w GitLab CI: potok podrzędny z flag ci/changes.sh (ci/gitlab_stage5.py)."""

import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ci"))
import gitlab_stage5 as s5

FLAGS = ("image", "radiologia", "memory", "histologia", "pediatria", "perf")


@pytest.fixture
def env(monkeypatch):
    for name in FLAGS:
        monkeypatch.delenv(name, raising=False)

    def set_flags(**flags):
        for name, value in flags.items():
            monkeypatch.setenv(name, value)

    return set_flags


def test_no_image_change_gives_single_info_job(env):
    env(image="false", radiologia="true")
    doc = s5.pipeline()
    jobs = [k for k in doc if k not in ("variables", "stages")]
    assert jobs == ["etap-5-pominiety"]
    assert doc["etap-5-pominiety"]["tags"] == ["kvm"]


def test_general_always_and_flavors_by_flags(env):
    env(image="true", memory="true", pediatria="TRUE")
    doc = s5.pipeline()
    assert s5.flavors() == ["general", "memory", "pediatria"]
    assert [k for k in doc if k.startswith("integration:")] == [
        "integration:general",
        "integration:memory",
        "integration:pediatria",
    ]
    assert doc["stages"] == ["baza", "integracja", "perf", "release"]
    assert "perf" not in doc  # job perf tylko przy fladze perf (opt-in)


def test_perf_job_opt_in(env):
    env(image="true", perf="true")
    job = s5.pipeline()["perf"]
    assert job["stage"] == "perf" and job["needs"] == ["build-base"] and job["tags"] == ["kvm"]
    assert job["variables"]["PERF_ENFORCE"] == "0" and job["variables"]["PERF_REPEAT"] == "3"
    assert "ci/perf.sh" in job["script"]
    assert 'cp -a "/ci-images/wlb-golden-image/$PARENT_PIPELINE_ID/output/." output/' in job["script"]
    assert job["artifacts"]["when"] == "always" and job["artifacts"]["paths"] == ["build/perf/"]


def test_integration_matches_github_contract(env):
    env(image="true", histologia="true")
    job = s5.pipeline()["integration:histologia"]
    v = job["variables"]
    assert v["REUSE_IMAGE"] == "1" and v["WLB_FLAVOR"] == "histologia"
    assert v["WLB_BUILD_HISTOLOGIA"] == "1" and v["WLB_BUILD_RADIOLOGIA"] == "0"
    assert {"WLB_LYNIS_GATING", "WLB_LYNIS_BASELINE", "WLB_CHANNEL_GATING"} <= v.keys()
    assert job["needs"] == ["build-base"] and job["tags"] == ["kvm"]
    assert job["timeout"] == "180m"
    script = "\n".join(job["script"])
    assert 'export IMAGE_DATE=$(cat "/ci-images/wlb-golden-image/$PARENT_PIPELINE_ID/image_date")' in script
    assert "--timeout 150m" in script and "ci/integration.sh image-sca" in script
    assert job["artifacts"]["when"] == "always"


def test_build_base_hands_off_image_and_date(env):
    env(image="true")
    job = s5.pipeline()["build-base"]
    script = "\n".join(job["script"])
    assert "ci/integration.sh build-base" in script and "--timeout 70m" in script
    assert "/ci-images/wlb-golden-image/$PARENT_PIPELINE_ID" in script
    assert "image_date" in script
    assert job["variables"]["WLB_LOCK_DRIFT_IN_BASE"] == "1"
    assert any("/dev/kvm" in line for line in job["before_script"])
    assert "qemu-system-x86" in " ".join(job["before_script"])


def test_image_version_from_tag_and_release_job(env, monkeypatch):
    env(image="true")
    monkeypatch.setenv("CI_COMMIT_TAG", "v1.2.3")
    doc = s5.pipeline()
    assert doc["variables"]["IMAGE_VERSION"] == "1.2.3"
    assert doc["stages"] == ["baza", "integracja", "perf", "release"]
    job = doc["release"]
    assert job["stage"] == "release"
    assert job["needs"] == [{"job": "integration:general", "artifacts": True}]
    assert job["tags"] == ["kvm"]
    assert job["timeout"] == "240m"
    assert job["resource_group"] == "release-$CI_COMMIT_TAG"
    assert "CI_COMMIT_TAG" in job["rules"][0]["if"]
    script = "\n".join(job["script"])
    assert 'ci/release.sh "$CI_COMMIT_TAG"' in script
    assert 'ci/gitlab_release.sh "$CI_COMMIT_TAG"' in script
    assert "libguestfs-tools" in script and "linux-image-virtual" in script
    assert "libguestfs-test-tool" in script
    assert 'cp -a "/ci-images/wlb-golden-image/$PARENT_PIPELINE_ID/artifacts/." build/artifacts/' in script
    assert 'cp -a "/ci-images/wlb-golden-image/$PARENT_PIPELINE_ID/artifacts" build/artifacts' not in script
    assert job["variables"]["WLB_RELEASE_UPLOAD_QCOW2"] == "0"
    monkeypatch.setenv("WLB_RELEASE_UPLOAD_QCOW2", "1")
    assert s5.pipeline()["release"]["variables"]["WLB_RELEASE_UPLOAD_QCOW2"] == "1"


def test_image_version_fallback_without_tag(env, monkeypatch):
    env(image="true")
    monkeypatch.delenv("CI_COMMIT_TAG", raising=False)
    monkeypatch.setenv("PARENT_PIPELINE_ID", "123")
    assert s5.image_version() == "0.0.0-ci.123"
    assert s5.pipeline()["variables"]["IMAGE_VERSION"] == "0.0.0-ci.123"


def test_stage5_jobs_have_native_retry(env):
    env(image="true", memory="true")
    doc = s5.pipeline()
    expected = {"max": 1, "when": ["runner_system_failure", "api_failure", "scheduler_failure"]}
    for name in ("build-base", "integration:general", "integration:memory", "wazuh-siem:general"):
        assert doc[name]["retry"] == expected
    assert "retry" not in doc["release"]  # publikacja nie jest retry'owana automatycznie


def test_main_prints_json_yaml(env, monkeypatch):
    env(image="true")
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    assert s5.main() == 0
    assert "build-base" in json.loads(out.getvalue())


def test_wazuh_probe_runs_in_manager_image_on_siem_log(env):
    env(image="true", memory="true")
    doc = s5.pipeline()
    assert [k for k in doc if k.startswith("wazuh-siem:")] == ["wazuh-siem:general"]
    job = doc["wazuh-siem:general"]
    assert job["image"]["name"] == s5.WAZUH_IMAGE and job["image"]["entrypoint"] == [""]
    assert job["needs"] == [{"job": "integration:general", "artifacts": True}]
    assert job["variables"] == {"WAZUH_IN_IMAGE": "1"}
    assert "build/ci-logs/siem.log" in "\n".join(job["script"])
    assert doc["integration:general"]["variables"]["WLB_PROBES"] == "jobs"


def test_wazuh_image_matches_logtest_script():
    script = (Path(__file__).resolve().parents[2] / "ci/wazuh-logtest.sh").read_text()
    assert s5.WAZUH_IMAGE in script


def test_guard_log_handoff_is_job_local(env):
    """Błąd 5a daje log, udane 5a nie przekazuje wpisów do logu integracji."""
    env(image="true", radiologia="true", pediatria="true", histologia="true", memory="true")
    doc = s5.pipeline()
    base = doc["build-base"]["artifacts"]
    assert base["when"] == "on_failure"
    assert base["paths"] == ["build/ci-logs/guard.jsonl"]
    for flavor in s5.flavors():
        artifact = doc[f"integration:{flavor}"]["artifacts"]
        assert artifact["when"] == "always"
        assert "build/ci-logs/" in artifact["paths"]
