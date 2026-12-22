"""Etap 6c (#497): kontrakt stacka Pulumi i user-data przed wysłaniem do chmury.

Błąd w user-data wychodzi dopiero na VM (firstboot odrzuca TLS, zapora odcina SSH) — drogo
i późno. Te testy pilnują, żeby 6c odrzucał go lokalnie, zanim cokolwiek powstanie w chmurze.
"""

import os
from pathlib import Path

import cloud_stack as cs
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = (REPO_ROOT / "tests/cloud-init/user-data.yaml").read_text(encoding="utf-8")
PLACEHOLDERS = {
    "SSH_PUBKEY": "ssh-ed25519 AAAA test",
    "SIEM_CA_B64": "Q0E=",
    "HUB_CERT_B64": "Q0VSVA==",
    "HUB_KEY_B64": "S0VZ",
    "HUB_CA_B64": "Q0E=",
}


@pytest.fixture(scope="module")
def contract():
    return cs.firstboot_contract(REPO_ROOT)


def labenv(user_data: str) -> str:
    return cs.labenv_entry(yaml.safe_load(user_data))["content"]


@pytest.mark.parametrize("name", cs.STACKS)
def test_dozwolone_stacki(name):
    assert cs.validate_stack(name) == name


@pytest.mark.parametrize("name", ["localstack", "aws-prod", "", "LIBVIRT"])
def test_nieznany_stack_odrzucony(name):
    with pytest.raises(cs.ContractError, match="nieznany stack"):
        cs.validate_stack(name)


@pytest.mark.parametrize("target", ["aws-prod", "qemu+ssh://kvm-PROD-01/system", "http://prod.local:5000"])
def test_odmowa_produkcji(target):
    with pytest.raises(cs.ContractError, match="produkcyjnych"):
        cs.refuse_production("libvirt", target)


def test_cel_testowy_przechodzi():
    cs.refuse_production("libvirt", "qemu:///system", "http://127.0.0.1:5000")


def test_szablon_6b_renderuje_sie_bez_zmian(contract):
    text = cs.render_user_data(TEMPLATE, PLACEHOLDERS, {}, contract)
    assert "__" not in labenv(text)
    assert text.startswith("#cloud-config\n# Laboratorium testowe")  # bez nadpisań: oryginał z komentarzami


def test_niewypelniony_placeholder_odrzucony(contract):
    # dokładnie błąd 6b: podstawiony tylko klucz SSH, certyfikaty zostają dosłownym tekstem
    with pytest.raises(cs.ContractError, match=r"__HUB_CA_B64__.*__SIEM_CA_B64__"):
        cs.render_user_data(TEMPLATE, {"SSH_PUBKEY": "ssh-ed25519 AAAA"}, {}, contract)


def test_brak_naglowka_cloud_config(contract):
    with pytest.raises(cs.ContractError, match=r"#cloud-config"):
        cs.render_user_data("write_files: []\n", {}, {}, contract)


def test_brak_lab_env(contract):
    with pytest.raises(cs.ContractError, match=r"nie zapisuje /etc/wlb/lab\.env"):
        cs.render_user_data("#cloud-config\nwrite_files:\n  - path: /etc/x\n", {}, {}, contract)


def test_brak_zmiennej_wymaganej(contract):
    required = sorted(name for name, default in contract.items() if default is None)
    assert "LAB_NAME" in required
    broken = TEMPLATE.replace("LAB_NAME=lab-test01", "#LAB_NAME=lab-test01")
    with pytest.raises(cs.ContractError, match="LAB_NAME"):
        cs.render_user_data(broken, PLACEHOLDERS, {}, contract)


def test_nadpisanie_cidr_dla_sieci_nat(contract):
    overrides = {"ADMIN_SSH_CIDR": "192.168.122.0/24", "SIEM_HOST": "192.168.122.1"}
    text = cs.render_user_data(TEMPLATE, PLACEHOLDERS, overrides, contract)
    assert text.startswith("#cloud-config\n")
    values = cs.labenv_values(text)
    assert values["ADMIN_SSH_CIDR"] == "192.168.122.0/24"
    assert values["SIEM_HOST"] == "192.168.122.1"
    assert values["HUB_ALLOWED_CIDR"] == "10.0.2.0/24"  # nienadpisane zostają
    assert labenv(text).count("ADMIN_SSH_CIDR=") == 1


def test_nadpisanie_spoza_kontraktu_odrzucone(contract):
    with pytest.raises(cs.ContractError, match="ADMIN_SSH_CDIR"):
        cs.render_user_data(TEMPLATE, PLACEHOLDERS, {"ADMIN_SSH_CDIR": "10.0.0.0/8"}, contract)


def test_override_labenv_dopisuje_i_nie_rusza_komentarzy():
    content = "A=1\n#B=2\n"
    assert cs.override_labenv(content, {"A": "9", "B": "3"}) == "A=9\n#B=2\nB=3\n"


@pytest.mark.parametrize("bad", ["BEZ_ROWNA", "=x", "maly=1"])
def test_parse_assignments_odrzuca_zla_skladnie(bad):
    with pytest.raises(cs.ContractError, match="niepoprawne przypisanie"):
        cs.parse_assignments([bad])


def test_resolve_image(tmp_path):
    with pytest.raises(cs.ContractError, match="brak obrazu"):
        cs.resolve_image(None, tmp_path)
    with pytest.raises(cs.ContractError, match="brak obrazu"):
        cs.resolve_image(str(tmp_path / "nie.qcow2"), tmp_path)
    old, new = tmp_path / "a" / "old.qcow2", tmp_path / "b" / "new.qcow2"
    for i, path in enumerate((old, new)):
        path.parent.mkdir()
        path.write_bytes(b"x")
        os.utime(path, (1000 + i, 1000 + i))
    assert cs.resolve_image(None, tmp_path) == new
    assert cs.resolve_image(str(old), tmp_path) == old


def test_cli_render_i_bledy(tmp_path, capsys):
    key = tmp_path / "id.pub"
    key.write_text("ssh-ed25519 AAAA cli\n")
    pem = tmp_path / "ca.pem"
    pem.write_bytes(b"PEM")
    out = tmp_path / "user-data"
    template = tmp_path / "t.yaml"
    template.write_text(TEMPLATE)
    args = [
        "--root",
        str(REPO_ROOT),
        "render",
        "--template",
        str(template),
        "--out",
        str(out),
        "--sub",
        f"SSH_PUBKEY={key}",
        "--set",
        "NTP_SERVERS=192.168.122.1",
    ]
    for name in ("SIEM_CA_B64", "HUB_CERT_B64", "HUB_KEY_B64", "HUB_CA_B64"):
        args += ["--sub-b64", f"{name}={pem}"]
    assert cs.main(args) == 0
    values = cs.labenv_values(out.read_text())
    assert values["NTP_SERVERS"] == "192.168.122.1"
    assert "ssh-ed25519 AAAA cli" in out.read_text()

    assert cs.main(["check-stack", "libvirt", "--target", "qemu:///system"]) == 0
    assert cs.main(["check-stack", "libvirt", "--target", "qemu+ssh://prod/system"]) == 2
    assert "produkcyjnych" in capsys.readouterr().err
    assert cs.main(["image", "--output-dir", str(tmp_path)]) == 2
