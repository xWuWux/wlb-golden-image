"""Testy oceny mutacji dla etapu 4b (ci/mutation_score.py).

Kluczowa decyzja z review: `tested_percent` = killed / (killed + unlisted + timeouts + unknown),
`total_percent` dolicza `no_tests` do mianownika. Allowlisted survivory są równoważne, więc nie
zaniżają wyniku; unlisted, timeout i nieznany status czerwienią. `no_tests` jest błędem, domyślna
zapadka `max_no_tests=0` nie pozwala mu wystąpić, a `total_minimum` jest osobną bramką.
"""

from ci import mutation_score as ms


def statuses(**counts: int) -> dict[str, list[str]]:
    return {status: [f"{status}-{i}" for i in range(count)] for status, count in counts.items()}


def test_allowlisted_nie_zbija_progu():
    score = ms.evaluate(
        statuses(killed=1, survived=5), {"survived-0", "survived-1", "survived-2", "survived-3", "survived-4"}, []
    )
    assert score.percent == 100.0
    assert score.failures(85.0) == []


def test_szesnascie_killed_cztery_allowed_to_100_proc():
    allowed = {"survived-0", "survived-1", "survived-2", "survived-3"}
    score = ms.evaluate(statuses(killed=16, survived=4), allowed, [])
    assert score.scored == 16
    assert score.percent == 100.0
    assert score.failures(85.0) == []


def test_unlisted_liczy_sie_do_mianownika_i_czerwieni():
    score = ms.evaluate(statuses(killed=1, survived=1), set(), [])
    assert score.percent == 50.0
    assert any("spoza allowlisty" in f for f in score.failures(85.0))
    assert any("< 85%" in f for f in score.failures(85.0))


def test_no_tests_wchodzi_do_total_i_czerwieni():
    score = ms.evaluate(statuses(killed=4, survived=0, **{"no tests": 40}), set(), [])
    assert score.scored == 4
    assert score.percent == 100.0
    assert score.total_scored == 44
    assert score.total_percent == 9.090909090909092
    assert score.no_tests == 40
    assert any("bez testów" in f for f in score.failures(85.0))


def test_no_tests_ratchet_allows_baseline_but_not_growth():
    score = ms.evaluate(statuses(killed=4, survived=0, **{"no tests": 40}), set(), [], max_no_tests=40)
    assert score.failures(85.0) == []
    grown = ms.evaluate(statuses(killed=4, survived=0, **{"no tests": 41}), set(), [], max_no_tests=40)
    assert any("bez testów" in f for f in grown.failures(85.0))


def test_total_percent_has_own_gate():
    # Nawet gdy ratchet dopuszcza dług, total_percent musi przekroczyć własny próg.
    score = ms.evaluate(statuses(killed=4, survived=0, **{"no tests": 40}), set(), [], max_no_tests=40)
    failures = score.failures(85.0, total_minimum=85.0)
    assert any("Wynik całości" in f for f in failures)
    assert any("9.1% < 85%" in f for f in failures)


def test_same_no_tests_to_zero_procent():
    score = ms.evaluate(statuses(**{"no tests": 10}), set(), [])
    assert score.scored == 0
    assert score.percent == 0.0
    assert score.total_scored == 10
    assert score.total_percent == 0.0
    assert any("bez testów" in f for f in score.failures(85.0))


def test_nieznany_status_to_blad():
    score = ms.evaluate(statuses(killed=1, suspicious=2), set(), [])
    assert score.scored == 3
    assert score.percent == 33.333333333333336
    assert score.unknown == {"suspicious": 2}
    assert any("Nieznane statusy" in f for f in score.failures(85.0))


def test_timeout_to_blad():
    score = ms.evaluate(statuses(killed=1, timeout=1), set(), [])
    assert score.scored == 2
    assert score.percent == 50.0
    assert any("timeout" in f for f in score.failures(85.0))


def test_allowlista_bez_uzasadnienia_to_blad():
    score = ms.evaluate(statuses(killed=1), set(), ["allow.txt:2: brak uzasadnienia po #"])
    assert any("bez uzasadnienia" in f for f in score.failures(85.0))


def test_nieaktualna_allowlista_to_ostrzezenie_nie_blad(tmp_path):
    path = tmp_path / "allow.txt"
    path.write_text("m-1  # równoważny\n")
    allowed, errors = ms.load_allowlist(path)
    score = ms.evaluate(statuses(killed=2), allowed, errors)
    assert score.stale == ["m-1"]
    assert score.failures(85.0) == []


def test_load_allowlist_pomija_komentarze_i_puste(tmp_path):
    path = tmp_path / "allow.txt"
    path.write_text("# nagłówek\n\nm-1  # powód\n")
    allowed, errors = ms.load_allowlist(path)
    assert allowed == {"m-1"}
    assert errors == []


def test_parse_results_radzi_sobie_z_nazwami_i_statusami():
    text = "a.x__mutmut_1: killed\nb.x__mutmut_2: no tests\nc.x__mutmut_3: survived\n"
    assert ms.parse_results(text) == {
        "killed": ["a.x__mutmut_1"],
        "no tests": ["b.x__mutmut_2"],
        "survived": ["c.x__mutmut_3"],
    }


def test_render_zawiera_tabele_i_listy():
    score = ms.evaluate(statuses(killed=1, survived=2), {"survived-0"}, [])
    text = ms.render(score, 85.0, 85.0)
    assert "| Zabite |" in text
    assert "Próg całości" in text
    assert "spoza allowlisty" in text
    assert "`survived-1`" in text


def test_main_zwraca_zero_i_zapisuje_summary(tmp_path):
    results = tmp_path / "results.txt"
    results.write_text("m-1: killed\nm-2: survived\n")
    allow = tmp_path / "allow.txt"
    allow.write_text("m-2  # równoważny\n")
    summary = tmp_path / "summary.md"
    assert (
        ms.main(
            [
                "--results",
                str(results),
                "--allowlist",
                str(allow),
                "--minimum",
                "85",
                "--total-minimum",
                "85",
                "--max-no-tests",
                "0",
                "--summary",
                str(summary),
            ]
        )
        == 0
    )
    assert "100.0%" in summary.read_text()


def test_main_zwraca_jeden_przy_unlisted(tmp_path, capsys):
    results = tmp_path / "results.txt"
    results.write_text("m-1: killed\nm-2: survived\n")
    allow = tmp_path / "allow.txt"
    allow.write_text("")
    assert ms.main(["--results", str(results), "--allowlist", str(allow), "--minimum", "85"]) == 1
    assert "spoza allowlisty" in capsys.readouterr().err


def test_main_brak_pliku_allowlisty_nie_wysypuje(tmp_path):
    results = tmp_path / "results.txt"
    results.write_text("m-1: killed\n")
    assert ms.main(["--results", str(results), "--allowlist", str(tmp_path / "nie-ma.txt")]) == 0


def test_module_of_mutant_obsluguje_funkcje_i_metody_klas():
    assert ms.module_of_mutant("ci.verify_platform_images.x_verify__mutmut_88") == "ci.verify_platform_images"
    assert ms.module_of_mutant("ci.mutation_score.xǁScoreǁfailures__mutmut_4") == "ci.mutation_score"
    assert ms.module_of_mutant("ci.foo.x_bar__mutmut_1", known_modules=("ci.foo_bar", "ci.foo")) == "ci.foo"
    assert ms.module_of_mutant("nietypowa-nazwa") == "<unknown>"


def test_parse_file_minimums_walidacja():
    mins, errs = ms.parse_file_minimums(["ci.a=85", "ci.b=100"])
    assert mins == {"ci.a": 85.0, "ci.b": 100.0}
    assert errs == []

    _, bad = ms.parse_file_minimums(
        ["bez-rowna", "=80", "ci.a=", "ci.a=10", "ci.a=20", "ci.x=abc", "ci.y=101", "ci.z=-1", "ci.n=nan"]
    )
    assert len(bad) == 8


def test_per_file_floor_blokuje_slaby_modul_mimo_dobrej_sredniej():
    # Globalnie: 18/20 = 90% >= 85%, ale ci.b ma tylko 0/2 = 0% (no tests) < 85%!
    parsed = {
        "killed": [f"ci.a.x_f__mutmut_{i}" for i in range(18)],
        "no tests": ["ci.b.x_g__mutmut_1", "ci.b.x_g__mutmut_2"],
    }
    score = ms.evaluate(parsed, set(), [], max_no_tests=2, known_modules=("ci.a", "ci.b"))
    assert score.total_percent == 90.0
    failures = score.failures(85.0, total_minimum=85.0, file_minimums={"ci.a": 85.0, "ci.b": 85.0})
    assert any("[ci.b]" in f and "0.0% < 85%" in f for f in failures)
    assert not any("[ci.a]" in f for f in failures)

    text = ms.render(score, 85.0, 85.0, file_minimums={"ci.a": 85.0, "ci.b": 85.0})
    assert "#### Wynik per plik" in text
    assert "| `ci.a` |" in text
    assert "| `ci.b` |" in text


def test_per_file_floor_brak_mutantow_jest_bledem():
    parsed = {"killed": ["ci.a.x_f__mutmut_1"]}
    score = ms.evaluate(parsed, set(), [], known_modules=("ci.a", "ci.missing"))
    failures = score.failures(85.0, file_minimums={"ci.a": 85.0, "ci.missing": 85.0})
    assert any("ci.missing" in f and "brak mutantów" in f for f in failures)


def test_per_file_floor_uwzglednia_allowliste_i_unlisted():
    parsed = {
        "killed": ["ci.a.x_f__mutmut_1", "ci.a.x_f__mutmut_2"],
        "survived": ["ci.a.x_f__mutmut_3", "ci.b.x_g__mutmut_1"],
    }
    score = ms.evaluate(parsed, {"ci.a.x_f__mutmut_3"}, [], known_modules=("ci.a", "ci.b"))
    assert score.by_file["ci.a"].percent == 100.0
    assert score.by_file["ci.b"].percent == 0.0
    failures = score.failures(0.0, file_minimums={"ci.a": 85.0, "ci.b": 85.0})
    assert any("Wynik mutacji [ci.b] 0.0% < 85%" in f for f in failures)
    assert not any("[ci.a]" in f for f in failures)


def test_main_file_minimum_rc0_rc1_rc2(tmp_path, capsys):
    results = tmp_path / "results.txt"
    results.write_text("ci.a.x_f__mutmut_1: killed\nci.b.x_g__mutmut_1: killed\n")
    allow = tmp_path / "allow.txt"
    allow.write_text("")

    assert (
        ms.main(
            [
                "--results",
                str(results),
                "--allowlist",
                str(allow),
                "--file-minimum",
                "ci.a=85",
                "--file-minimum",
                "ci.b=85",
            ]
        )
        == 0
    )
    assert "#### Wynik per plik" in capsys.readouterr().out

    assert ms.main(["--results", str(results), "--allowlist", str(allow), "--file-minimum", "ci.nie_ma=85"]) == 1
    assert "brak mutantów" in capsys.readouterr().err

    assert ms.main(["--results", str(results), "--allowlist", str(allow), "--file-minimum", "bledny"]) == 2
    assert "Niepoprawny format" in capsys.readouterr().err
