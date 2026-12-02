"""Regresja dla gatingu „jedno jądro" w ci/integration.sh (#9).

Wymagania utwardzenia:
  (a) kernel_single() jest fail-closed — brak/niepełny dpkg-status zwraca 1, nie 0 („pomijam"),
  (b) kryterium biegnie nie tylko dla general/all, ale też dla flavorów pochodnych
      (memory/histologia/radiologia/pediatria), bo acceptance() zbiera dpkg-status także tam,
  (c) w trybie `all` jądro jest sprawdzane także po zbudowaniu każdego flavora.

Test (b)/(c) uruchamia WYODRĘBNIONĄ funkcję `flavor_dispatch()` w bashu z atrapami funkcji
checków — zamiast dopasowywać strukturę `case` regexem. Dzięki temu test sprawdza zachowanie
dispatchu, a nie tylko obecność stringa w źródle (recenzja #408).
"""

from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INTEGRATION = ROOT / "ci" / "integration.sh"


def _kernel_single_block() -> str:
    src = INTEGRATION.read_text(encoding="utf-8")
    start = src.index("kernel_single() {")
    end = src.index("\n}\n", start) + 3
    return src[start:end]


def _flavor_dispatch_block() -> str:
    src = INTEGRATION.read_text(encoding="utf-8")
    start = src.index("flavor_dispatch() {")
    end = src.index("\n}\n", start) + 3
    return src[start:end]


def _run_dispatch(flavor: str) -> list[str]:
    """Uruchamia dispatch z atrapami; zwraca nazwy wywołanych checków (drugi argument run_check)."""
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
    script = f"set -u\n{stubs}\n{_flavor_dispatch_block()}\nFLAVOR={shlex.quote(flavor)}\nflavor_dispatch\n"
    proc = subprocess.run(  # noqa: S603 - skrypt z repozytorium, atrapy checków, bez wejścia użytkownika
        ["/bin/bash", "-c", script], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr
    return [line for line in proc.stdout.splitlines() if line]


def test_kernel_single_fail_closed_na_braku_artefaktu():
    block = _kernel_single_block()
    assert "Brak dpkg-status z VM" in block
    assert "return 1" in block
    # Dawne zachowanie: brak artefaktu = „pomijam" (echo + return 0). Nie może wrócić.
    assert 'echo "Brak dpkg-status z VM — pomijam"' not in block
    assert "return 0" not in block
    assert "[[ -s $ARTIFACTS/dpkg-status ]] || {" in block


def test_flavor_dispatch_wola_kernel_single_raz_dla_flavora():
    for flavor in ("general", "memory", "histologia", "radiologia", "pediatria"):
        calls = _run_dispatch(flavor)
        assert calls.count("kernel_single") == 1, f"{flavor}: {calls}"


def test_all_mode_sprawdza_jadro_takze_dla_zbudowanych_flavorow():
    # all: baza + radiologia + memory + histologia (pediatria nie jest dziś budowana w `all`).
    calls = _run_dispatch("all")
    assert calls.count("kernel_single") == 4, calls


def test_dpkg_status_pobierany_atomowo():
    # Częściowy plik po nieudanym `cat` nie może wyglądać na poprawny artefakt (#9/#129).
    src = INTEGRATION.read_text(encoding="utf-8")
    assert "dpkg-status.tmp" in src
    assert 'mv "$ARTIFACTS/dpkg-status.tmp" "$ARTIFACTS/dpkg-status"' in src
    assert '"${SSH[@]}" \'cat /var/lib/dpkg/status\' >"$ARTIFACTS/dpkg-status" || true' not in src
