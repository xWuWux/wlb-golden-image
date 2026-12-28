"""Kontrakt czasowych wyjątków osv-scannera dla skanu zależności (ci/osv-scanner-source.toml, #501).

Wyjątek w SCA wyłącza bramkę bezpieczeństwa dla konkretnej luki — musi więc być krótki, uzasadniony
i śledzony. Ten test pilnuje formy wyjątku; samo wygaśnięcie egzekwuje osv-scanner (po `ignoreUntil`
luka wraca do raportu i etap 3 jest czerwony), więc test nie zależy od tego, czy data już minęła.
"""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import tomllib

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG = REPO_ROOT / "ci/osv-scanner-source.toml"
MAX_DAYS = 90
_GHSA = re.compile(r"^GHSA(-[23456789cfghjmpqrvwx]{4}){3}$")
_ISSUE = re.compile(r"#\d+")


def ignores() -> list[dict]:
    return tomllib.loads(CONFIG.read_text(encoding="utf-8")).get("IgnoredVulns", [])


def check(entries: list[dict], now: datetime) -> list[str]:
    """Naruszenia zasad wyjątków (puste = zgodne)."""
    errors: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        vuln = str(entry.get("id", ""))
        if not _GHSA.match(vuln):
            errors.append(f"{vuln or '<brak id>'}: id musi być identyfikatorem GHSA")
        if vuln in seen:
            errors.append(f"{vuln}: zduplikowany wyjątek")
        seen.add(vuln)
        until = entry.get("ignoreUntil")
        if not isinstance(until, datetime) or until.tzinfo is None:
            errors.append(f"{vuln}: ignoreUntil musi być datą ze strefą (RFC 3339), wyjątek bez końca jest zakazany")
        elif until > now + timedelta(days=MAX_DAYS):
            errors.append(f"{vuln}: ignoreUntil {until:%Y-%m-%d} dalej niż {MAX_DAYS} dni")
        if not _ISSUE.search(str(entry.get("reason", ""))):
            errors.append(f"{vuln}: reason musi wskazywać zgłoszenie śledzące (#NNN)")
    return errors


def test_wyjatki_w_repozytorium_sa_zgodne():
    assert check(ignores(), datetime.now(UTC)) == []


def test_konfiguracja_jest_wpieta_w_sca():
    # plik bez --config w ci/security.sh byłby martwą dokumentacją: luki dalej czerwieniłyby etap 3
    assert "--config ci/osv-scanner-source.toml" in (REPO_ROOT / "ci/security.sh").read_text(encoding="utf-8")


NOW = datetime(2026, 12, 22, tzinfo=UTC)
OK = {"id": "GHSA-c3cf-rq9c-2hg9", "ignoreUntil": NOW + timedelta(days=90), "reason": "#501: brak poprawki"}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"id": "CVE-2026-1"}, "identyfikatorem GHSA"),
        ({"ignoreUntil": None}, "wyjątek bez końca"),
        ({"ignoreUntil": datetime(2027, 3, 22)}, "wyjątek bez końca"),  # bez strefy
        ({"ignoreUntil": NOW + timedelta(days=91)}, "dalej niż 90 dni"),
        ({"reason": "upstream"}, "zgłoszenie śledzące"),
    ],
)
def test_naruszenia_sa_wykrywane(change, message):
    errors = check([{**OK, **change}], NOW)
    assert any(message in error for error in errors), errors


def test_duplikat_i_poprawny_wpis():
    assert check([OK], NOW) == []
    assert any("zduplikowany" in error for error in check([OK, OK], NOW))
    # wygasły wyjątek nie jest błędem testu — egzekwuje go osv-scanner w etapie 3
    assert check([{**OK, "ignoreUntil": NOW - timedelta(days=1)}], NOW) == []
