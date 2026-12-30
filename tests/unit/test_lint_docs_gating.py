"""#367: bramki dokumentacji w etapie 1 są domyślnie WŁĄCZONE (decyzja właściciela 2026-12-30).

`ci/lint.sh` wylicza tryb funkcją `docs_gating`: nieustawiona lub pusta zmienna oraz `1` dają bramkę,
`0` daje raport, każda inna wartość to błąd konfiguracji (rc 2, fail-closed). Test wykonuje samą
funkcję wyciętą z `ci/lint.sh` (po jej definicji, nie po komentarzach) i sprawdza, że obie bramki z
niej korzystają.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LINT = (ROOT / "ci/lint.sh").read_text()
FUNC = re.search(r"^docs_gating\(\) \{\n.*?^\}\n", LINT, re.M | re.S)
VARS = ("WLB_SYMBOL_REFS_GATING", "WLB_DOC_CITATIONS_GATING")


def _gating(var: str, value: str | None) -> subprocess.CompletedProcess[str]:
    assert FUNC, "brak funkcji docs_gating w ci/lint.sh"
    env = {k: v for k, v in os.environ.items() if not k.startswith("WLB_")}
    if value is not None:
        env[var] = value
    script = "set -euo pipefail\n" + FUNC.group(0) + f"docs_gating {var}\n"
    return subprocess.run(  # noqa: S603  # funkcja z repozytorium
        ["/bin/bash", "-c", script], env=env, capture_output=True, text=True, check=False
    )


@pytest.mark.parametrize("var", VARS)
@pytest.mark.parametrize(("value", "expected"), [(None, "1"), ("", "1"), ("1", "1"), ("0", "0")])
def test_allowed_values(var, value, expected):
    out = _gating(var, value)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == expected


@pytest.mark.parametrize("var", VARS)
@pytest.mark.parametrize("value", ["true", "yes", "2", " 1", "false"])
def test_other_values_are_config_error(var, value):
    out = _gating(var, value)
    assert out.returncode == 2
    assert f"BŁĄD: {var}=" in out.stderr


@pytest.mark.parametrize(
    ("var", "flag_var", "args"),
    [
        ("WLB_SYMBOL_REFS_GATING", "symbol_refs_gating", "symbol_refs_args"),
        ("WLB_DOC_CITATIONS_GATING", "doc_citations_gating", "doc_citations_args"),
    ],
)
def test_both_gates_use_docs_gating(var, flag_var, args):
    assert f"{flag_var}=$(docs_gating {var})" in LINT
    assert re.search(rf"if \(\({flag_var} == 1\)\); then\n\s+{args}\+=\(--gate\)", LINT)
