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
    find_drifted_citations,
    main,
    parse_diff_shifts,
    scan,
    scan_content,
    scan_status_contradictions,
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


def test_pusta_linia_pojedyncza_i_zakres(tmp_path):
    content = "L1\n\n\nL4\n"
    root = _repo(
        tmp_path,
        {"docs/d.md": "`ci/t.sh:2` i `ci/t.sh:2-3` oraz `ci/t.sh:1-2`"},
        {"ci/t.sh": content},
    )
    findings = scan(root, "docs")
    assert [f.reason for f in findings] == ["pusta-linia", "pusta-linia"]
    assert [f.citation.bounds() for f in findings] == [(2, 2), (2, 3)]


def test_niezgodna_fraza_i_root_docs(tmp_path):
    readme = "## Otwarte kwestie\n\nInna treść\n"
    root = _repo(
        tmp_path,
        {"docs/d.md": "(`README.md:3` „Otwarte kwestie”) oraz (`README.md:1` „otwarte  kwestie”)"},
        {"README.md": readme},
    )
    findings = scan_content(root, "docs")
    mismatch = [f for f in findings if f.reason == "niezgodna-fraza"]
    assert len(mismatch) == 1
    assert mismatch[0].citation.path == "README.md"
    assert mismatch[0].citation.line == 3


def test_brak_tokenu_obok_cytatu(tmp_path):
    code = "def real_fn():\n    return 1\n"
    root = _repo(
        tmp_path,
        {"docs/d.md": "`real_fn` (`ci/x.py:1`) oraz `missing_fn` (`ci/x.py:1-2`)"},
        {"ci/x.py": code},
    )
    findings = scan_content(root, "docs")
    assert [f.reason for f in findings] == ["brak-tokenu"]
    assert "missing_fn" in findings[0].detail


def test_tylko_naglowek_pomija_komentarze_w_bloku_kodu(tmp_path):
    target = "# Nagłówek\n\n```sh\n# komentarz bash\n```\n"
    root = _repo(
        tmp_path,
        {"docs/d.md": "`docs/t.md:1` i `docs/t.md:4`"},
        {"docs/t.md": target},
    )
    findings = scan_content(root, "docs")
    assert [f.reason for f in findings] == ["tylko-naglowek"]
    assert findings[0].citation.line == 1


def test_parse_diff_shifts_i_find_drifted_citations(tmp_path):
    import shutil
    import subprocess

    diff = "@@ -10,0 +11,3 @@\n+a\n+b\n+c\n"
    assert parse_diff_shifts("+++ b/ci/x.py\n" + diff) == {"ci/x.py": 11}
    assert parse_diff_shifts("+++ b/ci/x.py\n@@ -10,1 +10,1 @@\n-a\n+b\n") == {}

    git_bin = shutil.which("git") or "/usr/bin/git"

    def _git(*args: str) -> None:
        subprocess.run([git_bin, "-C", str(tmp_path), *args], check=True)  # noqa: S603  # nosec B603

    _repo(tmp_path, {"docs/d.md": "`ci/x.py:3` i `ci/x.py:1`"}, {"ci/x.py": "a\nb\nc\n"})
    _git("init", "-q")
    _git("config", "user.email", "t@example.com")
    _git("config", "user.name", "t")
    _git("add", ".")
    _git("commit", "-qm", "init")

    (tmp_path / "ci/x.py").write_text("NEW\na\nb\nc\n", encoding="utf-8")
    _git("add", "ci/x.py")
    _git("commit", "-qm", "shift")

    drift = find_drifted_citations(tmp_path, "docs", "HEAD~1")
    assert len(drift) == 2
    assert all(f.reason == "mozliwy-dryf" for f in drift)


def test_scan_status_contradictions(tmp_path):
    rb_bad = "# RB\n\n> **STATUS: mechanizm OPERACYJNY**\n\n## 0. Checklista startu\n\n- [x] ok\n- [ ] brak\n"
    rb_draft = "# RB\n\n> **STATUS: DRAFT**\n\n## 0. Checklista\n\n- [ ] brak\n"
    rb_ok = "# RB\n\n> **STATUS: OPERACYJNY**\n\n## 0. Checklista\n\n- [x] ok\n"
    root = _repo(
        tmp_path,
        {"docs/runbooks/bad.md": rb_bad, "docs/runbooks/draft.md": rb_draft, "docs/runbooks/ok.md": rb_ok},
    )
    findings = scan_status_contradictions(root, "docs")
    assert [f.citation.doc for f in findings] == ["docs/runbooks/bad.md"]
    assert findings[0].reason == "status-vs-checklist"


def test_main_flagi_raportowe_zwracaja_0(tmp_path, capsys):
    root = _repo(
        tmp_path,
        {"docs/runbooks/r.md": "# R\n\n> **STATUS: OPERACYJNY**\n\n- [ ] todo\n\n`README.md:1`"},
        {"README.md": "# Tytuł\n"},
    )
    assert main(["--root", str(root), "--scope", "docs", "--gate", "--check-content", "--check-status"]) == 0
    out = capsys.readouterr().out
    assert "[RAPORT --check-content]" in out
    assert "[RAPORT --check-status]" in out
