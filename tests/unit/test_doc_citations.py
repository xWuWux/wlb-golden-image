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


def test_jednoczlonowa_nazwa_i_root_docs_w_scan(tmp_path):
    # Znane dokumenty korzenia (README.md:9999) są sprawdzane w scan() / --gate;
    # przypadkowa nazwa bez '/' (x.sh:10) nadal jest pomijana jako wieloznaczna.
    root = _repo(
        tmp_path,
        {"docs/d.md": "patrz `README.md:9999` oraz `README.md:1` i `x.sh:10`"},
        {"README.md": "# Tytuł\n"},
    )
    findings = scan(root, "docs")
    assert [(f.citation.path, f.citation.line, f.reason) for f in findings] == [
        ("README.md", 9999, "linia-poza-zakresem")
    ]
    assert main(["--root", str(root), "--scope", "docs", "--gate"]) == 1


def test_rozwiazanie_wzgledem_katalogu_dokumentu(tmp_path):
    # plik istnieje względem katalogu dokumentu (docs/rel/x.sh), nie względem korzenia
    root = _repo(tmp_path, {"docs/d.md": "`rel/x.sh:2`"}, {"docs/rel/x.sh": FIVE})
    assert scan(root, "docs") == []


def test_zakres_all_obejmuje_cale_repo(tmp_path):
    root = _repo(tmp_path, {"docs/d.md": "OK", "README.md": "`ci/t.sh:9`"}, {"ci/t.sh": FIVE})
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


def test_main_zly_root_i_scope_zwracaja_2(tmp_path):
    assert main(["--root", str(tmp_path / "nie-ma"), "--scope", "docs"]) == 2
    root = _repo(tmp_path, {"docs/d.md": "`ci/t.sh:1`"}, {"ci/t.sh": FIVE})
    assert main(["--root", str(root), "--scope", "docs-all"]) == 2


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


def test_iter_markdown_pomija_katalogi_techniczne(tmp_path):
    root = _repo(
        tmp_path,
        {
            "docs/d.md": "OK",
            "docs/vendor/v.md": "`ci/nope.sh:1`",
            "docs/node_modules/n.md": "`ci/nope.sh:2`",
            "docs/.venv/x.md": "`ci/nope.sh:3`",
        },
    )
    assert scan(root, "docs") == []
    assert scan_content(root, "docs") == []
    assert scan_status_contradictions(root, "docs") == []


def test_pusta_linia_zakres_mieszany_i_plik_pusty(tmp_path):
    root = _repo(
        tmp_path,
        {"docs/d.md": "`ci/t.sh:2` `ci/t.sh:2-3` `ci/t.sh:3` `ci/t.sh:1-2` `ci/e.sh:1`"},
        {"ci/t.sh": "L1\n   \n\nL4\n", "ci/e.sh": ""},
    )
    findings = scan(root, "docs")
    assert [(f.citation.path, f.citation.bounds(), f.reason) for f in findings] == [
        ("ci/t.sh", (2, 2), "pusta-linia"),
        ("ci/t.sh", (2, 3), "pusta-linia"),
        ("ci/t.sh", (3, 3), "pusta-linia"),
        ("ci/e.sh", (1, 1), "linia-poza-zakresem"),
    ]
    assert findings[0].detail == "cytowana linia ci/t.sh:2 jest pusta"
    assert findings[1].detail == "cytowana linia ci/t.sh:2-3 jest pusta"
    assert "ma 0 linii" in findings[3].detail


def test_sciezki_poza_repo_pomijane(tmp_path):
    outer = tmp_path / "outside.sh"
    outer.write_text(FIVE, encoding="utf-8")
    root = _repo(tmp_path / "repo", {"docs/d.md": "`ci/link.sh:1` `../outside.sh:2`"})
    (root / "ci").mkdir(parents=True, exist_ok=True)
    (root / "ci/link.sh").symlink_to(outer)
    findings = scan(root, "docs")
    assert [f.reason for f in findings] == ["brak-pliku", "brak-pliku"]


def test_citation_metadata_bounds_i_odwrocony_zakres():
    (cit,) = find_citations("x `ci/t.sh:4-2` y", "docs/d.md")
    assert (cit.doc, cit.doc_line, cit.path) == ("docs/d.md", 1, "ci/t.sh")
    assert (cit.line_start, cit.line) == (2, 4)
    assert cit.bounds() == (2, 4)
    assert cit.doc_text == "x `ci/t.sh:4-2` y"
    assert cit.doc_text[cit.match_start : cit.match_end] == "ci/t.sh:4-2"


def test_root_docs_tylko_w_trybie_content():
    assert find_citations("`README.md:2` `CHANGELOG.md:6`", "docs/d.md") == []
    text = "`README.md:2` `docs/README.md:3` `xREADME.md:4` http://h/README.md:5 `CHANGELOG.md:6-7`"
    cits = find_citations(text, "docs/d.md", include_root_docs=True)
    assert {(c.path, c.line_start, c.line) for c in cits} == {
        ("README.md", 2, 2),
        ("docs/README.md", 3, 3),
        ("CHANGELOG.md", 6, 7),
    }


def test_commonmark_plotki_tilde_dlugosc_i_info():
    tilde = "~~~\n```\n`ci/nope.sh:1`\n~~~ extra\n`ci/nope.sh:2`\n~~~~\n`ci/t.sh:2`\n"
    cits = find_citations(tilde, "docs/d.md")
    assert [(c.path, c.line, c.doc_line) for c in cits] == [("ci/t.sh", 2, 7)]

    longer = "````\n```\n`ci/nope.sh:3`\n````\n`ci/t.sh:3`\n"
    cits = find_citations(longer, "docs/d.md")
    assert [(c.path, c.line, c.doc_line) for c in cits] == [("ci/t.sh", 3, 5)]

    # w CommonMark info płotka backtickowego nie może zawierać backticka -> linia nie otwiera bloku
    not_fence = "```info` `ci/t.sh:1`\n`ci/t.sh:2`\n"
    cits = find_citations(not_fence, "docs/d.md")
    assert [(c.path, c.line, c.doc_line) for c in cits] == [("ci/t.sh", 1, 1), ("ci/t.sh", 2, 2)]

    assert find_citations("   ```\n`ci/nope.sh:9`\n", "docs/d.md") == []


def test_content_pomija_brak_pliku_i_poza_zakresem(tmp_path):
    root = _repo(
        tmp_path,
        {"docs/d.md": "`ci/nope.py:1` `ci/x.py:9` `README.md:9`"},
        {"ci/x.py": "line\n", "README.md": "# H\n"},
    )
    assert scan_content(root, "docs") == []


def test_content_fraza_w_zakresie_i_token_w_zakresie(tmp_path):
    target = "def real_fn():\n    return   1\n"
    root = _repo(
        tmp_path,
        {"docs/d.md": "`ci/x.py:1-2` „return 1” oraz `real_fn` (`ci/x.py:1-2`)"},
        {"ci/x.py": target},
    )
    assert scan_content(root, "docs") == []


def test_tylko_naglowek_tilde_fence_zakres_i_plik_py(tmp_path):
    target = "# Nagłówek\n\n~~~\n# komentarz\n~~~\n"
    root = _repo(
        tmp_path,
        {"docs/d.md": "`docs/t.md:1` `docs/t.md:1-2` `docs/t.md:4` `ci/x.py:1`"},
        {"docs/t.md": target, "ci/x.py": "# komentarz\n"},
    )
    findings = scan_content(root, "docs")
    assert [(f.reason, f.citation.path, f.citation.line) for f in findings] == [("tylko-naglowek", "docs/t.md", 1)]


def test_parse_diff_shifts_wiele_przypadkow():
    diff = (
        "@@ -1,0 +2,1 @@\n+x\n"
        "+++ b/a.py\n"
        "@@ -10 +10 @@\n-a\n+b\n"
        "@@ -20,0 +21,2 @@\n+x\n+y\n"
        "@@ -5,0 +6,1 @@\n+z\n"
        "+++ b/b.py\n"
        "@@ -5,3 +4,0 @@\n-a\n-b\n-c\n"
        "@@ zly naglowek @@\n"
        "+++ b/c.py\n"
    )
    assert parse_diff_shifts(diff) == {"a.py": 6, "b.py": 4}


def test_find_drifted_citations_granica_bez_zmian_i_root_docs(tmp_path):
    import shutil
    import subprocess

    git_bin = shutil.which("git") or "/usr/bin/git"

    def _git(*args: str) -> None:
        subprocess.run([git_bin, "-C", str(tmp_path), *args], check=True)  # noqa: S603  # nosec B603

    root = _repo(
        tmp_path,
        {"docs/d.md": "`ci/x.py:2` `ci/x.py:3` `ci/nope.py:9` `README.md:2`"},
        {"ci/x.py": "a\nb\nc\n", "README.md": "# T\nx\n"},
    )
    _git("init", "-q")
    _git("config", "user.email", "t@example.com")
    _git("config", "user.name", "t")
    _git("add", ".")
    _git("commit", "-qm", "init")

    (tmp_path / "ci/x.py").write_text("a\nb\nNEW\nc\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# NEW\n# T\nx\n", encoding="utf-8")
    _git("add", ".")
    _git("commit", "-qm", "shift")

    assert find_drifted_citations(root, "docs", "HEAD") == []
    drift = find_drifted_citations(root, "docs", "HEAD~1")
    assert [(f.citation.path, f.citation.line, f.reason) for f in drift] == [
        ("ci/x.py", 3, "mozliwy-dryf"),
        ("README.md", 2, "mozliwy-dryf"),
    ]


def test_find_drifted_citations_three_dot_nie_zglosi_zmian_tylko_na_base(tmp_path):
    import shutil
    import subprocess

    git_bin = shutil.which("git") or "/usr/bin/git"

    def _git(*args: str) -> None:
        subprocess.run([git_bin, "-C", str(tmp_path), *args], check=True)  # noqa: S603  # nosec B603

    base_lines = "".join(f"L{i}\n" for i in range(1, 25))
    root = _repo(tmp_path, {"docs/d.md": "`ci/x.py:10`"}, {"ci/x.py": base_lines})
    _git("init", "-q", "-b", "main")
    _git("config", "user.email", "t@example.com")
    _git("config", "user.name", "t")
    _git("add", ".")
    _git("commit", "-qm", "base")

    # Gałąź zmienia tylko linię 20 (po cytowanej :10).
    _git("checkout", "-qb", "feat")
    (tmp_path / "ci/x.py").write_text(base_lines.replace("L20\n", "L20\nFEAT\n"), encoding="utf-8")
    _git("add", "ci/x.py")
    _git("commit", "-qm", "feat change at 20")

    # main dodaje 3 linie na początku pliku — dwukropkowy diff zgłosiłby dryf od :1.
    _git("checkout", "-q", "main")
    (tmp_path / "ci/x.py").write_text("M1\nM2\nM3\n" + base_lines, encoding="utf-8")
    _git("add", "ci/x.py")
    _git("commit", "-qm", "main change at top")

    _git("checkout", "-q", "feat")
    assert find_drifted_citations(root, "docs", "main") == []


def test_main_blad_diff_base_nie_psuje_raportu(tmp_path, capsys):
    root = _repo(tmp_path, {"docs/d.md": "`ci/t.sh:1`"}, {"ci/t.sh": FIVE})
    assert main(["--root", str(root), "--scope", "docs", "--diff-base", "nie-ma-takiej-rewizji"]) == 0
    err = capsys.readouterr().err
    assert "[RAPORT --diff-base nie-ma-takiej-rewizji pominięty:" in err


def test_scan_status_contradictions_pomija_bloki_kodu(tmp_path):
    rb_fenced_todo = "# RB\n\n> **STATUS: OPERACYJNY**\n\n## 0. Checklista\n\n```md\n- [ ] przykład w kodzie\n```\n"
    rb_fenced_status = "```md\nSTATUS: OPERACYJNY\n```\n\n- [ ] poza nagłówkiem\n"
    root = _repo(
        tmp_path,
        {"docs/runbooks/fenced.md": rb_fenced_todo, "docs/runbooks/status_in_code.md": rb_fenced_status},
    )
    assert scan_status_contradictions(root, "docs") == []


def test_scan_status_contradictions_sekcje_limit_i_pierwsze_piec(tmp_path):
    late = "x\n" * 25 + "STATUS: OPERACYJNY\n\n- [ ] todo\n"
    other = "# RB\n\nSTATUS: OPERACYJNY\n\n## Opis\n\n- [ ] nie checklista\n"
    after = "# RB\n\nSTATUS: OPERACYJNY\n\n## 0. Checklista\n\n- [x] ok\n\n## 1. Opis\n\n- [ ] poza\n"
    allowed = "# RB\n\nstatus: zatwierdzony\n\n## 0. Wstęp\n\n" + "".join(f"- [ ] punkt {i}\n" for i in range(1, 7))
    root = _repo(
        tmp_path,
        {
            "docs/late.md": late,
            "docs/other.md": other,
            "docs/after.md": after,
            "docs/allowed.md": allowed,
        },
    )
    findings = scan_status_contradictions(root, "docs")
    assert len(findings) == 1
    f = findings[0]
    assert f.citation.doc == "docs/allowed.md"
    assert f.citation.doc_line == 3
    assert f.citation.path == "docs/allowed.md"
    assert f.citation.line == 7
    assert f.reason == "status-vs-checklist"
    assert "w :3" in f.detail
    assert "7, 8, 9, 10, 11" in f.detail
    assert "12" not in f.detail


def test_main_diff_base_raport_i_blad_ref(tmp_path, capsys):
    import shutil
    import subprocess

    git_bin = shutil.which("git") or "/usr/bin/git"

    def _git(*args: str) -> None:
        subprocess.run([git_bin, "-C", str(tmp_path), *args], check=True)  # noqa: S603  # nosec B603

    root = _repo(tmp_path, {"docs/d.md": "`ci/x.py:2`"}, {"ci/x.py": "a\nb\n"})
    _git("init", "-q")
    _git("config", "user.email", "t@example.com")
    _git("config", "user.name", "t")
    _git("add", ".")
    _git("commit", "-qm", "init")

    (tmp_path / "ci/x.py").write_text("NEW\na\nb\n", encoding="utf-8")
    _git("add", ".")
    _git("commit", "-qm", "shift")

    assert main(["--root", str(root), "--scope", "docs", "--diff-base", "HEAD~1", "--gate"]) == 0
    out = capsys.readouterr().out
    assert "[RAPORT --diff-base HEAD~1]" in out
    assert "mozliwy-dryf" in out

    assert main(["--root", str(root), "--scope", "docs", "--diff-base", "brak-ref"]) == 0
    assert "[RAPORT --diff-base brak-ref pominięty:" in capsys.readouterr().err


def test_main_nieznany_argument_zwraca_2():
    assert main(["--nie-ma-takiego-flag"]) == 2


def test_regresje_z_review_opencode(tmp_path):
    # (1) :0-N nie gubi 0 w bounds() -> nadal wyłapywane jako linia-poza-zakresem
    (cit,) = find_citations("`ci/t.sh:0-3`", "docs/d.md")
    assert cit.bounds() == (0, 3)
    root = _repo(tmp_path, {"docs/d.md": "`ci/t.sh:0-3`"}, {"ci/t.sh": FIVE})
    assert [f.reason for f in scan(root, "docs")] == ["linia-poza-zakresem"]

    # (2) +++ /dev/null resetuje current_file w parse_diff_shifts()
    diff = "+++ b/a.py\n@@ -10,0 +11,1 @@\n+x\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-a\n-b\n"
    assert parse_diff_shifts(diff) == {"a.py": 11}

    # (3) gołe '- [ ]' bez tekstu po ']' jest wykrywane w scan_status_contradictions
    root_s = _repo(tmp_path / "s", {"docs/runbooks/r.md": "# R\n\nSTATUS: OPERACYJNY\n\n- [ ]\n"})
    assert [f.reason for f in scan_status_contradictions(root_s, "docs")] == ["status-vs-checklist"]
