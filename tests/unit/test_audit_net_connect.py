"""Test renderowania szablonu 50-wlb.rules.j2 dla opcjonalnej reguły wlb_net_connect (#513 PR 2)."""

from pathlib import Path

import pytest
import yaml
from jinja2 import Environment, StrictUndefined

REPO_ROOT = Path(__file__).resolve().parents[2]
RULES_TEMPLATE = REPO_ROOT / "ansible/roles/audit/templates/50-wlb.rules.j2"
GROUP_VARS = REPO_ROOT / "ansible/group_vars/all.yml"


def _ansible_bool(value: object) -> bool:
    """Odpowiednik filtra Ansible `bool` (ansible.plugins.filter.core.to_bool): prawda tylko dla
    True, 1 i napisów yes/on/1/true (bez względu na wielkość liter); wszystko inne — fałsz."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        value = value.lower()
    return value in ("yes", "on", "1", "true", 1)


def _render_rules(**overrides) -> str:
    vars_data = yaml.safe_load(GROUP_VARS.read_text(encoding="utf-8"))
    vars_data.update(overrides)
    env = Environment(autoescape=False, undefined=StrictUndefined)  # noqa: S701
    env.filters["bool"] = _ansible_bool
    return env.from_string(RULES_TEMPLATE.read_text(encoding="utf-8")).render(**vars_data)


def test_wlb_audit_net_connect_domyslnie_wylaczone():
    vars_data = yaml.safe_load(GROUP_VARS.read_text(encoding="utf-8"))
    assert vars_data["wlb_audit_net_connect"] is False
    rendered = _render_rules()
    assert "wlb_net_connect" not in rendered
    assert "-S connect" not in rendered


@pytest.mark.parametrize("value", [False, "false", "0", 0, None, "", "no", "off", "False"])
def test_wlb_audit_net_connect_off_nie_emituje_reguly(value):
    rendered = _render_rules(wlb_audit_net_connect=value)
    assert "wlb_net_connect" not in rendered


def test_wlb_audit_net_connect_on_emituje_reguly_ipv4_ipv6_b64_b32():
    rendered = _render_rules(wlb_audit_net_connect=True)
    lines = [line.strip() for line in rendered.splitlines() if "wlb_net_connect" in line and not line.startswith("#")]
    assert lines == [
        "-a always,exit -F arch=b64 -S connect -F saddr_fam=2 -F euid>=10000 -F euid<=59999 -k wlb_net_connect",
        "-a always,exit -F arch=b64 -S connect -F saddr_fam=10 -F euid>=10000 -F euid<=59999 -k wlb_net_connect",
        "-a always,exit -F arch=b32 -S connect -F saddr_fam=2 -F euid>=10000 -F euid<=59999 -k wlb_net_connect",
        "-a always,exit -F arch=b32 -S connect -F saddr_fam=10 -F euid>=10000 -F euid<=59999 -k wlb_net_connect",
    ]
    assert "a2!=110" not in rendered


@pytest.mark.parametrize("value", [True, "true", "yes", "on", "1", 1, "TRUE"])
def test_wlb_audit_net_connect_wartosci_prawdy_ansible(value):
    assert "-k wlb_net_connect" in _render_rules(wlb_audit_net_connect=value)
