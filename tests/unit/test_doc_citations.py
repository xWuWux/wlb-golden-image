"""Testy walidatora cytatów `plik:linia` ci/doc_citations.py (anty-halucynacja, #394).

Sprawdzają: wykrycie cytatu do nieistniejącego pliku i do linii poza zakresem (klasa #394),
semantykę zakresu `:A-B`, odrzucenie URL-i / wersji obrazów / portów, pominięcie jednoczłonowych
nazw, rozwiązywanie względem katalogu dokumentu oraz kody wyjścia (raport vs bramka vs błąd).
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ci.doc_citations import (  # noqa: E402
    check_citation,
    find_citations,
    main,
    scan,
)


def _repo(tmp_path: Path, docs: dict[str, str], files: dict[str, str] | None = None) -> Path:
    for rel, content in {**(files or {}), **docs}.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return tmp_path


FIVE = "L1\nL2\nL3\nL4\nL5\n"  # 5 linii


def test_poprawny_cytat_bez_znaleziska(tmp_path):
    root = _repo(tmp_path, {"docs/d.md": "patrz `ci/t.sh:3`"}, {"ci/t.sh": FIVE})
    assert scan(root, "docs") == []


def test_cytat_do_nieistniejacego_pliku(tmp_path):
    root = _repo(tmp_path, {"docs/d.md": "patrz `ci/nope.sh:3`"})
    findings = scan(root, "docs")
    assert len(findings) == 1
    assert findings[0].reason == "brak-pliku"


def test_cytat_do_linii_poza_zakresem(tmp_path):
    root = _repo(tmp_path, {"docs/d.md": "patrz `ci/t.sh:9`"}, {"ci/t.sh": FIVE})
    findings = scan(root, "docs")
    assert len(findings) == 1
    assert findings[0].reason == "linia-poza-zakresem"
    assert "ma 5 linii" in findings[0].detail


def test_zakres_sprawdza_wiekszy_koniec(tmp_path):
    root = _repo(tmp_path, {"docs/d.md": "`ci/t.sh:2-9`"}, {"ci/t.sh": FIVE})
    findings = scan(root, "docs")
    assert len(findings) == 1 and findings[0].citation.line == 9


def test_zakres_w_granicach_ok(tmp_path):
    root = _repo(tmp_path, {"docs/d.md": "`ci/t.sh:2-5`"}, {"ci/t.sh": FIVE})
    assert scan(root, "docs") == []


def test_url_nie_jest_cytatem(tmp_path):
    # x.md nie istnieje, ale to URL -> brak znaleziska (nie fałszywy alarm)
    root = _repo(tmp_path, {"docs/d.md": "zob. http://host:8080/x.md:5 w sieci"})
    assert scan(root, "docs") == []


def test_url_bez_portu_i_scp_nie_sa_cytatami():
    # regresja P2: match zaczyna się od `//host`, więc prefiks `https:` nie zawiera `://`
    for s in (
        "zob. http://host/x.md:5",
        "zob. https://github.com/x/y/blob/main/a.md:5",
        "[link](https://host/x.md:5)",
        "git@github.com:org/repo/file.md:5",
    ):
        assert find_citations(s, "docs/d.md") == [], s


def test_sciezka_absolutna_pomijana(tmp_path):
    # /etc/foo.conf to ścieżka systemowa (VM), nie plik repo -> bez fałszywego alarmu
    root = _repo(tmp_path, {"docs/d.md": "patrz `/etc/foo.conf:5` i `/usr/local/bin/x.sh:10`"})
    assert scan(root, "docs") == []


def test_linia_zero_jest_znaleziskiem(tmp_path):
    root = _repo(tmp_path, {"docs/d.md": "`ci/t.sh:0`"}, {"ci/t.sh": FIVE})
    findings = scan(root, "docs")
    assert len(findings) == 1 and findings[0].reason == "linia-poza-zakresem"


def test_blok_fenced_i_marker_ignore_pomijane(tmp_path):
    # przykład składni w bloku ``` oraz linia z markerem nie generują fałszywych alarmów
    doc = "przed\n```\nprzyklad `ci/nope.sh:99`\n```\n`ci/inne.sh:99` doc-citations:ignore\n"
    root = _repo(tmp_path, {"docs/d.md": doc})
    assert scan(root, "docs") == []


def test_main_help_zwraca_0(tmp_path):
    root = _repo(tmp_path, {"docs/d.md": "x"})
    assert main(["--root", str(root), "--help"]) == 0


def test_wersje_obrazow_i_porty_nie_pasuja():
    for s in ("ubuntu:24.04", "image: ubuntu:26.04", "`localhost:8080`", "wazuh-manager:4.14.9"):
        assert find_citations(s, "d.md") == []


def test_jednoczlonowa_nazwa_pomijana(tmp_path):
    # brak '/' w ścieżce -> zbyt wieloznaczne, pomijamy (bez fałszywego alarmu)
    root = _repo(tmp_path, {"docs/d.md": "patrz README.md:9999"})
    assert scan(root, "docs") == []


def test_rozwiazanie_wzgledem_katalogu_dokumentu(tmp_path):
    # plik istnieje względem katalogu dokumentu (docs/rel/x.sh), nie względem korzenia
    root = _repo(tmp_path, {"docs/d.md": "`rel/x.sh:2`"}, {"docs/rel/x.sh": FIVE})
    assert scan(root, "docs") == []


def test_zakres_all_obejmuje_cale_repo(tmp_path):
    root = _repo(tmp_path, {"README.md": "`ci/t.sh:9`"}, {"ci/t.sh": FIVE})
    # scope docs: README poza zakresem -> brak; scope all: wykrywa
    assert scan(root, "docs") == []
    assert len(scan(root, "all")) == 1


def test_citation_doc_line_i_check_bezposrednio(tmp_path):
    root = _repo(tmp_path, {"docs/d.md": "a\n\n`ci/t.sh:99`"}, {"ci/t.sh": FIVE})
    (cit,) = find_citations((root / "docs/d.md").read_text(), "docs/d.md")
    assert cit.doc_line == 3 and cit.line == 99
    f = check_citation(cit, root)
    assert f is not None and f.reason == "linia-poza-zakresem"


def test_main_raport_zwraca_0_a_bramka_1(tmp_path, capsys):
    root = _repo(tmp_path, {"docs/d.md": "`ci/nope.sh:1`"})
    assert main(["--root", str(root), "--scope", "docs"]) == 0  # report-only
    assert main(["--root", str(root), "--scope", "docs", "--gate"]) == 1  # bramka


def test_main_czysto_zwraca_0(tmp_path):
    root = _repo(tmp_path, {"docs/d.md": "`ci/t.sh:3`"}, {"ci/t.sh": FIVE})
    assert main(["--root", str(root), "--scope", "docs", "--gate"]) == 0


def test_main_bramka_z_env(tmp_path, monkeypatch):
    monkeypatch.setenv("WLB_DOC_CITATIONS_GATING", "1")
    root = _repo(tmp_path, {"docs/d.md": "`ci/nope.sh:1`"})
    assert main(["--root", str(root), "--scope", "docs"]) == 1


def test_main_zly_root_zwraca_2(tmp_path):
    assert main(["--root", str(tmp_path / "nie-ma"), "--scope", "docs"]) == 2
