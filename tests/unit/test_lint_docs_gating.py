"""#367: bramki dokumentacji w etapie 1 są domyślnie WŁĄCZONE (decyzja właściciela 2026-12-30).

`ci/lint.sh` dodaje `--gate` do `symbol_refs` i `doc_citations`, gdy zmienna nie jest ustawiona na `0`.
Test wykonuje sam fragment budujący argumenty, z atrapą `run_check`, więc nie uruchamia lintów.
"""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LINT = (ROOT / "ci/lint.sh").read_text()


def _block(start: str, end: str) -> str:
    return LINT.split(start, 1)[1].split(end, 1)[0]


SYMBOL = "symbol_refs_args=()" + _block("symbol_refs_args=()", "# Baza diffu")
DOC = "doc_citations_args=(--check-content --check-status)" + _block(
    "doc_citations_args=(--check-content --check-status)", "# centralny indeks"
)


def _args(block: str, env: dict[str, str]) -> str:
    script = 'set -euo pipefail\nhas_diff_base=0\ndiff_base=\nrun_check() { shift; printf "%s\\n" "$*"; }\n' + block
    clean = {k: v for k, v in os.environ.items() if not k.startswith("WLB_")}
    out = subprocess.run(  # noqa: S603  # fragment repozytorium, atrapa run_check
        ["/bin/bash", "-c", script], env={**clean, **env}, capture_output=True, text=True, check=True
    )
    return out.stdout


@pytest.mark.parametrize(
    ("block", "var"),
    [(SYMBOL, "WLB_SYMBOL_REFS_GATING"), (DOC, "WLB_DOC_CITATIONS_GATING")],
)
def test_gate_on_by_default_and_explicit_opt_out(block, var):
    assert "--gate" in _args(block, {})
    assert "--gate" in _args(block, {var: "1"})
    assert "--gate" not in _args(block, {var: "0"})
