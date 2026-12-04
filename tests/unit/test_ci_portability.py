"""Kontrakt przenośności warstwy CI (#25, IC20-804).

Skrypty ``ci/*.sh`` mają być niezależne od platformy: zmienne i adnotacje specyficzne dla
GitHub Actions (``GITHUB_*``, ``::error::``/``::group::``) żyją TYLKO w shimie ``ci/common.sh``
(funkcje ``ci_base_ref``/``ci_ref_name``/``ci_run_id``/``ci_summary_file``/``ci_annotate`` oraz
``step``/``endstep``). Pozostałe skrypty wołają ten shim.

Test jest zapadką (ratchet): pilnuje plików już przeniesionych i blokuje REGRESJĘ (nowy plik
albo nowe odwołanie do ``GITHUB_*`` poza allowlistą). ALLOWLIST to pliki jeszcze nieprzeniesione
— każdy z uzasadnieniem; lista ma się KURCZYĆ wraz z postępem WP2, nie rosnąć.
"""

import re
from pathlib import Path

CI_DIR = Path(__file__).resolve().parents[2] / "ci"

# Pliki, które wolno jeszcze odwoływać się do GITHUB_*/adnotacji. Skracać przy konwersji.
ALLOWLIST = {
    "common.sh": "shim platformy — jedyne miejsce, które zna GITHUB_*/CI_*",
    "image-meta.sh": "biblioteka źródłowana samodzielnie (release.bats) — przenośny fallback "
    "GITHUB_RUN_ID/CI_PIPELINE_ID bez zależności od shimu",
    "enable-kvm.sh": "standalone, uruchamiany PRZED narzędziami (bez source common.sh)",
    "guard.sh": "niskopoziomowy wrapper owijający wszystko, też konteksty bez common.sh",
    "ready.sh": "inline-Python + struktura NEEDS (GitHub) — osobny redesign ready.py (WP)",
    "net-preflight.sh": "etap 0, standalone z własnym annotate/summary (konwersja: kolejny inkrement)",
    "changes.sh": "GITHUB_OUTPUT tylko w komentarzu; format wyjścia do uogólnienia (WP)",
    "security.sh": "defensywne `env -u GITHUB_OUTPUT GITHUB_STEP_SUMMARY` dla podprocesu",
    "perf.sh": "GITHUB_RUN_ID — do konwersji na ci_run_id (kolejny inkrement)",
    "ephemeral-openstack.sh": "GITHUB_RUN_ID — do konwersji na ci_run_id (kolejny inkrement)",
}

GITHUB_VAR = re.compile(r"\bGITHUB_[A-Z_]+")
# Komendy workflow GitHuba: ::group::/::endgroup:: oraz ::error|warning|notice <...>
ANNOTATION = re.compile(r"::(?:group|endgroup)::|::(?:error|warning|notice)\b")

SHIM_FUNCS = (
    "ci_platform",
    "ci_base_ref",
    "ci_ref_name",
    "ci_run_id",
    "ci_summary_file",
    "ci_annotate",
)


def _scripts():
    return sorted(p for p in CI_DIR.glob("*.sh"))


def test_common_sh_defines_shim():
    common = (CI_DIR / "common.sh").read_text(encoding="utf-8")
    missing = [f for f in SHIM_FUNCS if f"{f}()" not in common]
    assert not missing, f"common.sh nie definiuje funkcji shimu: {missing}"


def test_no_github_vars_outside_allowlist():
    offenders = {}
    for script in _scripts():
        if script.name in ALLOWLIST:
            continue
        hits = [
            (i, line.strip())
            for i, line in enumerate(script.read_text(encoding="utf-8").splitlines(), 1)
            if GITHUB_VAR.search(line)
        ]
        if hits:
            offenders[script.name] = hits
    assert not offenders, (
        "Skrypty poza shimem odwołują się do GITHUB_* — użyj ci_base_ref/ci_ref_name/"
        f"ci_run_id/ci_summary_file z common.sh:\n{offenders}"
    )


def test_no_github_annotations_outside_allowlist():
    offenders = {}
    for script in _scripts():
        if script.name in ALLOWLIST:
            continue
        hits = [
            (i, line.strip())
            for i, line in enumerate(script.read_text(encoding="utf-8").splitlines(), 1)
            if ANNOTATION.search(line)
        ]
        if hits:
            offenders[script.name] = hits
    assert not offenders, f"Skrypty poza shimem używają adnotacji GitHub — użyj ci_annotate:\n{offenders}"


def test_allowlist_has_no_stale_entries():
    """Allowlista nie może wymieniać nieistniejących plików (sprzątanie po konwersji)."""
    names = {p.name for p in _scripts()}
    stale = [name for name in ALLOWLIST if name not in names]
    assert not stale, f"Allowlista wymienia nieistniejące skrypty: {stale}"
