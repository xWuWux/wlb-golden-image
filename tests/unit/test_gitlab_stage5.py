"""Etap 5 w GitLab CI: potok podrzędny z flag ci/changes.sh (ci/gitlab_stage5.py)."""

import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ci"))
import gitlab_stage5 as s5

FLAGS = ("image", "radiologia", "memory", "histologia", "pediatria")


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
    assert doc["stages"] == ["baza", "integracja"]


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
    assert any("/dev/kvm" in line for line in job["before_script"])
    assert "qemu-system-x86" in " ".join(job["before_script"])


def test_main_prints_json_yaml(env, monkeypatch):
    env(image="true")
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    assert s5.main() == 0
    assert "build-base" in json.loads(out.getvalue())
