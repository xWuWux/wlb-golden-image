"""Fail-fast lock_drift po 5a (#421) i ograniczenia pip dla bootstrapu TLJH."""

import importlib.util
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


def _flatten_tasks(tasks):
    for task in tasks:
        yield task
        if "block" in task:
            yield from _flatten_tasks(task["block"])
        if "always" in task:
            yield from _flatten_tasks(task["always"])


def test_tljh_bootstrap_uses_pip_constraints_from_lock():
    tasks = list(
        _flatten_tasks(yaml.safe_load((REPO / "ansible/roles/tljh/tasks/main.yml").read_text(encoding="utf-8")))
    )
    install = next(task for task in tasks if task.get("name") == "Instalacja TLJH")
    assert install["environment"]["PIP_CONSTRAINT"] == "/opt/wlb/tljh/pip-constraints.txt"

    block = next(task for task in tasks if task.get("name") == "Ograniczenia pip i bootstrap TLJH (#421)")
    assert block["rescue"][0]["ansible.builtin.fail"]["msg"].startswith("Bootstrap TLJH nie powiódł się")

    copies = [task["ansible.builtin.copy"]["dest"] for task in tasks if "ansible.builtin.copy" in task]
    assert "/opt/wlb/tljh/environment.lock.yml" in copies
    assert "/opt/wlb/tljh/pip_constraints.py" in copies
    assert "/opt/wlb/envs/python/environment.lock.yml" not in copies  # nie koliduje z lockiem obrazu

    commands = [task["ansible.builtin.command"] for task in tasks if "ansible.builtin.command" in task]
    assert any("/opt/wlb/tljh/pip_constraints.py" in str(command) for command in commands)

    removed = [
        task["ansible.builtin.file"]["path"]
        for task in tasks
        if task.get("ansible.builtin.file", {}).get("state") == "absent"
    ]
    assert "/opt/wlb/tljh" in removed


def test_pip_constraints_are_narrow_allowlist_from_real_lock():
    script = REPO / "ansible/roles/tljh/files/pip_constraints.py"
    spec = importlib.util.spec_from_file_location("pip_constraints", script)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    lines = set(module.constraints((REPO / "envs/python/environment.lock.yml").read_text(encoding="utf-8")))
    assert lines == {
        "httpcore==1.0.9",
        "httpcore2==2.18.1",
        "httpx==0.29.0",
        "httpx2==2.18.1",
        "idna==3.22",
        "truststore==0.10.5",
    }
    assert not any(line.startswith(("_", "python", "pip", "pandas")) for line in lines)
