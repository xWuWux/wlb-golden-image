"""Fail-fast lock_drift po 5a (#421) i ograniczenia pip dla bootstrapu TLJH."""

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]


def test_build_base_runs_lock_drift_before_flavor_matrix():
    text = (REPO / "ci/integration.sh").read_text(encoding="utf-8")
    branch = text.split("if [[ ${1:-} == build-base", 1)[1].split("FLAVOR=", 1)[0]
    assert "WLB_LOCK_DRIFT_IN_BASE" in branch
    assert "lock_drift" in branch
    assert branch.index("lock_drift") < branch.index("finish")


def test_github_build_base_sets_lock_drift_flag():
    workflow = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    job = workflow["jobs"]["build-base"]
    step = next(step for step in job["steps"] if "ci/integration.sh build-base" in step.get("run", ""))
    assert step["env"]["WLB_LOCK_DRIFT_IN_BASE"] == "1"


def test_tljh_bootstrap_uses_pip_constraints_from_lock():
    tasks = yaml.safe_load((REPO / "ansible/roles/tljh/tasks/main.yml").read_text(encoding="utf-8"))
    install = next(task for task in tasks if task.get("name") == "Instalacja TLJH")
    assert install["environment"]["PIP_CONSTRAINT"] == "/opt/wlb/envs/python/pip-constraints.txt"
    assert any("pip-constraints.txt" in str(task.get("ansible.builtin.shell", "")) for task in tasks)
