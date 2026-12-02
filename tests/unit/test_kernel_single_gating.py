"""Regresja dla gatingu „jedno jądro" w ci/integration.sh (#9).

Wymagania utwardzenia:
  (a) kernel_single() jest fail-closed — brak/niepełny dpkg-status zwraca 1, nie 0 („pomijam"),
  (b) kontrola jądra flavora biegnie PO acceptance() tego samego obrazu, nie po pominiętym buildzie,
  (c) dpkg-status jest pobierany atomowo; nieudany `cat`/`mv` usuwa artefakt i zwraca błąd,
  (d) w trybie `all` jądro bazy jest sprawdzane; flavory mają kontrolę wewnątrz acceptance_with_kernel().

Testy uruchamiają wydzielone funkcje w bashu z atrapami — zamiast dopasowywać strukturę `case` regexem
(recenzja #408). Testy `fetch_dpkg_status` symulują nieudany `mv` przy istniejącym starym artefakcie.
"""

from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INTEGRATION = ROOT / "ci" / "integration.sh"


def _block(name: str) -> str:
    src = INTEGRATION.read_text(encoding="utf-8")
    start = src.index(f"{name}() {{")
    end = src.index("\n}\n", start) + 3
    return src[start:end]


def _run_bash(script: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603 - skrypt z repozytorium, atrapy funkcji, bez wejścia użytkownika
        ["/bin/bash", "-c", script], capture_output=True, text=True, check=False
    )


def _run_dispatch(flavor: str) -> list[str]:
    stubs = """
run_check() { printf '%s\\n' "$2"; }
kernel_single() { printf 'kernel_single\\n'; }
acceptance() { :; }
siem_delivery() { :; }
siem_wazuh() { :; }
migration() { :; }
acceptance_mirror() { :; }
lock_drift() { :; }
hardening_report() { :; }
general_flavor() { :; }
memory_flavor() { :; }
histologia_flavor() { :; }
radiologia_flavor() { :; }
pediatria_flavor() { :; }
"""
    script = f"set -u\n{stubs}\n{_block('flavor_dispatch')}\nFLAVOR={shlex.quote(flavor)}\nflavor_dispatch\n"
    proc = _run_bash(script)
    assert proc.returncode == 0, proc.stderr
    return [line for line in proc.stdout.splitlines() if line]


def _run_fetch(tmp_path: Path, ssh: str, fail_mv: bool = False) -> subprocess.CompletedProcess:
    mv_stub = "mv() { return 1; }\n" if fail_mv else ""
    script = (
        "set -u\n"
        f"ARTIFACTS={shlex.quote(str(tmp_path))}\n"
        f"SSH=({ssh})\n"
        f"{mv_stub}"
        f"{_block('fetch_dpkg_status')}\n"
        "fetch_dpkg_status\n"
        "echo rc=$?\n"
    )
    return _run_bash(script)


def _run_acceptance_with_kernel(accept_rc: int, kernel_rc: int) -> subprocess.CompletedProcess:
    script = (
        "set -u\n"
        f"acceptance() {{ echo acceptance; return {accept_rc}; }}\n"
        f"kernel_single() {{ echo kernel_single; return {kernel_rc}; }}\n"
        f"{_block('acceptance_with_kernel')}\n"
        "acceptance_with_kernel img log\n"
        "echo rc=$?\n"
    )
    return _run_bash(script)


def test_kernel_single_fail_closed_na_braku_artefaktu():
    block = _block("kernel_single")
    assert "Brak dpkg-status z VM" in block
    assert "return 1" in block
    # Dawne zachowanie: brak artefaktu = „pomijam" (echo + return 0). Nie może wrócić.
    assert 'echo "Brak dpkg-status z VM — pomijam"' not in block
    assert "return 0" not in block
    assert "[[ -s $ARTIFACTS/dpkg-status ]] || {" in block


def test_acceptance_uzywa_fetch_dpkg_status():
    src = INTEGRATION.read_text(encoding="utf-8")
    assert "fetch_dpkg_status || rc=1" in src


def test_fetch_dpkg_status_sukces(tmp_path):
    (tmp_path / "dpkg-status").write_text("OLD", encoding="utf-8")
    proc = _run_fetch(tmp_path, "bash -c 'printf %s NEW'")
    assert proc.returncode == 0, proc.stderr
    assert "rc=0" in proc.stdout
    assert (tmp_path / "dpkg-status").read_text(encoding="utf-8") == "NEW"
    assert not (tmp_path / "dpkg-status.tmp").exists()


def test_fetch_dpkg_status_nieudany_cat_usuwa_stary_artefakt(tmp_path):
    (tmp_path / "dpkg-status").write_text("OLD", encoding="utf-8")
    proc = _run_fetch(tmp_path, "false")
    assert proc.returncode == 0, proc.stderr
    assert "rc=1" in proc.stdout
    assert "nie udało się pobrać/zapisać dpkg-status" in proc.stderr
    assert not (tmp_path / "dpkg-status").exists()
    assert not (tmp_path / "dpkg-status.tmp").exists()


def test_fetch_dpkg_status_nieudany_mv_usuwa_stary_artefakt(tmp_path):
    (tmp_path / "dpkg-status").write_text("OLD", encoding="utf-8")
    proc = _run_fetch(tmp_path, "bash -c 'printf %s NEW'", fail_mv=True)
    assert proc.returncode == 0, proc.stderr
    assert "rc=1" in proc.stdout
    assert not (tmp_path / "dpkg-status").exists()
    assert not (tmp_path / "dpkg-status.tmp").exists()


def test_acceptance_with_kernel_kolejnosc_i_propagacja_bledu():
    proc = _run_acceptance_with_kernel(0, 0)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.splitlines()[:2] == ["acceptance", "kernel_single"]
    assert "rc=0" in proc.stdout

    proc = _run_acceptance_with_kernel(1, 0)
    assert "rc=1" in proc.stdout
    assert "kernel_single" not in proc.stdout  # acceptance padło -> nie ma kontroli jądra

    proc = _run_acceptance_with_kernel(0, 1)
    assert "rc=1" in proc.stdout
    assert "kernel_single" in proc.stdout


def test_flavor_dispatch_nie_duplikuje_kontroli_jadra():
    # general/all sprawdzają jądro bazy; flavory mają kontrolę w acceptance_with_kernel().
    for flavor in ("general", "all"):
        calls = _run_dispatch(flavor)
        assert calls.count("kernel_single") == 1, f"{flavor}: {calls}"
    for flavor in ("memory", "histologia", "radiologia", "pediatria", "mirror"):
        calls = _run_dispatch(flavor)
        assert calls.count("kernel_single") == 0, f"{flavor}: {calls}"


def test_flavor_functions_maja_kontrole_jadra_po_akceptacji():
    for name in ("radiologia_flavor", "pediatria_flavor", "memory_flavor", "histologia_flavor"):
        body = _block(name)
        assert "acceptance_with_kernel" in body, name
        # Guard opt-in musi być PRZED kontrolą: pominięty build nie może czytać starego dpkg-status.
        assert body.index("WLB_BUILD_") < body.index("acceptance_with_kernel"), name


def test_pominiety_flavor_nie_wola_kontroli_jadra():
    # Guard opt-in zwraca 0 przed acceptance_with_kernel; w trybie `all` nie ma starego statusu do odczytu.
    for name, flag in (
        ("radiologia_flavor", "WLB_BUILD_RADIOLOGIA"),
        ("pediatria_flavor", "WLB_BUILD_PEDIATRIA"),
        ("memory_flavor", "WLB_BUILD_MEMORY"),
        ("histologia_flavor", "WLB_BUILD_HISTOLOGIA"),
    ):
        script = (
            "set -u\n"
            f"{flag}=0\n"
            "FLAVOR=all\n"
            "acceptance_with_kernel() { echo acceptance_with_kernel; }\n"
            f"{_block(name)}\n"
            f"{name}\n"
            "echo rc=$?\n"
        )
        proc = _run_bash(script)
        assert proc.returncode == 0, proc.stderr
        assert "acceptance_with_kernel" not in proc.stdout, name
        assert "rc=0" in proc.stdout, name
