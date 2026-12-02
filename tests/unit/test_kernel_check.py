"""Testy kryterium „jedno jądro w obrazie" (#9) — parsowanie dpkg-status, bez VM."""

import kernel_check as kc


def stanza(pkg, status="install ok installed"):
    return f"Package: {pkg}\nStatus: {status}\nVersion: 1\n"


def dpkg(*pkgs):
    # realistyczny fragment /var/lib/dpkg/status: stanzy oddzielone pustą linią
    return "\n".join(stanza(p) for p in pkgs)


ONE = (
    "linux-image-6.8.0-142-generic",
    "linux-modules-6.8.0-142-generic",
    "linux-headers-6.8.0-142-generic",
    "linux-tools-6.8.0-142",
    "linux-tools-6.8.0-142-generic",
    # meta-pakiety bez wersji — muszą być ignorowane
    "linux-image-virtual",
    "linux-tools-common",
    "linux-generic",
)

TWO = (*ONE, "linux-image-6.8.0-139-generic", "linux-modules-6.8.0-139-generic")


def test_jedno_jadro_ok():
    vers, problems = kc.check(dpkg(*ONE))
    assert problems == []
    assert vers["linux-image"] == {"6.8.0-142"}
    assert vers["linux-tools"] == {"6.8.0-142"}


def test_meta_pakiety_ignorowane():
    vers, _ = kc.check(dpkg(*ONE))
    # linux-image-virtual / linux-tools-common / linux-generic nie dokładają wersji
    assert all(len(v) <= 1 for v in vers.values())


def test_dwa_jadra_wykryte():
    _vers, problems = kc.check(dpkg(*TWO))
    rodziny = dict(problems)
    assert rodziny["linux-image"] == ["6.8.0-139", "6.8.0-142"]
    assert rodziny["linux-modules"] == ["6.8.0-139", "6.8.0-142"]


def test_pakiet_niezainstalowany_nie_liczy_sie():
    text = (
        stanza("linux-image-6.8.0-142-generic")
        + "\n"
        + stanza("linux-image-6.8.0-139-generic", status="deinstall ok config-files")
    )
    vers, problems = kc.check(text)
    assert problems == []
    assert vers["linux-image"] == {"6.8.0-142"}


def test_modules_extra_rozpoznane_odrebnie():
    vers, _ = kc.check(dpkg("linux-modules-extra-6.8.0-142-generic"))
    assert vers["linux-modules-extra"] == {"6.8.0-142"}
    assert vers["linux-modules"] == set()


def test_main_kod_wyjscia(tmp_path):
    good = tmp_path / "good"
    good.write_text(dpkg(*ONE), encoding="utf-8")
    assert kc.main(["kernel_check.py", str(good)]) == 0
    bad = tmp_path / "bad"
    bad.write_text(dpkg(*TWO), encoding="utf-8")
    assert kc.main(["kernel_check.py", str(bad)]) == 1


def test_brak_pliku_to_blad(tmp_path):
    # Fail-closed (#9): brak artefaktu nie jest „pomijam" — kryterium jest nieweryfikowalne.
    assert kc.main(["kernel_check.py", str(tmp_path / "nie-ma")]) == 1


def test_pusty_status_to_blad(tmp_path, capsys):
    p = tmp_path / "empty"
    p.write_text("", encoding="utf-8")
    assert kc.main(["kernel_check.py", str(p)]) == 1
    err = capsys.readouterr().err
    assert "brak zainstalowanego linux-image" in err


def test_brak_linux_image_to_blad(tmp_path, capsys):
    # Moduły bez linux-image: niepełny dpkg-status albo obraz bez jądra — błąd, nie „OK".
    p = tmp_path / "no-image"
    p.write_text(dpkg("linux-modules-6.8.0-142-generic"), encoding="utf-8")
    assert kc.main(["kernel_check.py", str(p)]) == 1
    err = capsys.readouterr().err
    assert "brak zainstalowanego linux-image" in err


def test_unsigned_image_jest_rozpoznawany(tmp_path, capsys):
    # Canonical publikuje też warianty bez podpisu; brak rozpoznania dawałby fałszywy FAIL.
    p = tmp_path / "unsigned"
    p.write_text(dpkg("linux-image-unsigned-6.8.0-142-generic"), encoding="utf-8")
    assert kc.main(["kernel_check.py", str(p)]) == 0
    out = capsys.readouterr().out
    assert "linux-image: 6.8.0-142" in out


def test_meta_pakiet_z_wersja_nie_liczy_sie():
    # `linux-image-generic` ma pole Version, ale nie jest jądrem (meta-pakiet) — nie może
    # dodać wersji ani zamaskować braku linux-image.
    text = "Package: linux-image-generic\nStatus: install ok installed\nVersion: 6.8.0-142.142\n"
    vers, problems = kc.check(text)
    assert vers["linux-image"] == set()
    assert problems == []


def test_niepoprawny_utf8_to_blad(tmp_path, capsys):
    # Wcześniej errors="replace" maskowało uszkodzone bajty i plik mógł wyglądać na poprawny.
    p = tmp_path / "bad-utf8"
    p.write_bytes(b"Package: linux-image-6.8.0-142-generic\nStatus: install ok installed\nVersion: 1\n\xff\xfe")
    assert kc.main(["kernel_check.py", str(p)]) == 1
    err = capsys.readouterr().err
    assert "nieczytelny dpkg-status" in err


def test_niekompletny_stanza_jest_ignorowany(tmp_path, capsys):
    # Rekord bez Status nie jest zainstalowanym pakietem; brak linux-image => fail-closed.
    p = tmp_path / "partial"
    p.write_text("Package: linux-image-6.8.0-142-generic\n", encoding="utf-8")
    assert kc.main(["kernel_check.py", str(p)]) == 1
    err = capsys.readouterr().err
    assert "brak zainstalowanego linux-image" in err


def test_jedno_jadro_nadal_ok(tmp_path):
    # Kontrola dodatnia: poprawny obraz nadal przechodzi po utwardzeniu.
    p = tmp_path / "good"
    p.write_text(dpkg(*ONE), encoding="utf-8")
    assert kc.main(["kernel_check.py", str(p)]) == 0
