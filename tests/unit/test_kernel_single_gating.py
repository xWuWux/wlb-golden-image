"""Regresja dla gatingu „jedno jądro" w ci/integration.sh (#9).

Dwa wymagania utwardzenia:
  (a) kernel_single() jest fail-closed — brak/niepełny dpkg-status zwraca 1, nie 0 („pomijam"),
  (b) kryterium biegnie nie tylko dla general/all, ale też dla flavorów pochodnych
      (memory/histologia/radiologia/pediatria), bo acceptance() zbiera dpkg-status także tam.

Test czyta tekst skryptu (bez uruchamiania etapu 5/KVM), jak test_network_gates.py.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INTEGRATION = ROOT / "ci" / "integration.sh"


def _kernel_single_block() -> str:
    src = INTEGRATION.read_text(encoding="utf-8")
    start = src.index("kernel_single() {")
    end = src.index("\n}\n", start) + 3
    return src[start:end]


def test_kernel_single_fail_closed_na_braku_artefaktu():
    block = _kernel_single_block()
    assert "Brak dpkg-status z VM" in block
    assert "return 1" in block
    # Dawne zachowanie: brak artefaktu = „pomijam" (echo + return 0). Nie może wrócić.
    assert 'echo "Brak dpkg-status z VM — pomijam"' not in block
    assert "return 0" not in block
    assert re.search(r"\[\[ -s \$ARTIFACTS/dpkg-status \]\] \|\| \{.*?return 1", block, re.S)


def test_flavory_pochodne_tez_wołają_kernel_single():
    src = INTEGRATION.read_text(encoding="utf-8")
    case = src.split("case $FLAVOR in", 1)[1]
    branches = dict(re.findall(r"^  ([\w|* ]+)\)\n(.*?)(?=^  [\w|* ]+\)\n|^esac)", case, re.M | re.S))
    for flavor in ("general", "memory", "histologia", "radiologia", "pediatria", "all | *"):
        body = branches[flavor]
        assert "kernel_single" in body, f"brak kernel_single w gałęzi {flavor!r}"
