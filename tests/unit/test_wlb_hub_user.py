"""wlb-hub-user na prawdziwej bazie JupyterHub (ta sama główna wersja co w TLJH 2.0)."""

import functools
import io
import os
import pathlib
import sqlite3
import threading
import time
import types

import bcrypt
import pytest
from jupyterhub import orm
from nativeauthenticator.orm import UserInfo
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session


@pytest.fixture(autouse=True)
def audit_log(hub_user, monkeypatch):
    """Przechwytuje syslog narzędzia: lista (priorytet, treść); openlog zapisuje ident i facility."""
    events = []
    monkeypatch.setattr(hub_user.syslog, "openlog", lambda **kw: events.append(("openlog", kw)))
    monkeypatch.setattr(hub_user.syslog, "syslog", lambda prio, msg: events.append((prio, msg)))
    monkeypatch.delenv("SUDO_UID", raising=False)
    return events


def audit_messages(events):
    return [msg for prio, msg in events if prio != "openlog"]


@pytest.fixture
def hub_db(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path}/jupyterhub.sqlite"
    orm.new_session_factory(url)  # inicjalizacja schematu jak przy pierwszym starcie huba
    monkeypatch.setenv("WLB_HUB_DB_URL", url)
    return url


def user_info(url, login):
    with Session(create_engine(url)) as db:
        return db.query(UserInfo).filter_by(username=login).first()


def test_tworzy_zatwierdzone_konto_z_wygenerowanym_haslem(hub_user, hub_db, capsys):
    hub_user.main(["Anna.Kowalska"])
    password = capsys.readouterr().out.strip()
    assert len(password) >= hub_user.MIN_PASSWORD_LENGTH

    info = user_info(hub_db, "anna.kowalska")  # login znormalizowany do małych liter
    assert info.is_authorized
    assert bcrypt.checkpw(password.encode(), info.password)


def test_ponowne_wywolanie_resetuje_haslo(hub_user, hub_db, capsys):
    hub_user.main(["anna"])
    first = capsys.readouterr().out.strip()
    hub_user.main(["anna"])
    second = capsys.readouterr().out.strip()

    info = user_info(hub_db, "anna")
    assert first != second
    assert bcrypt.checkpw(second.encode(), info.password)
    assert not bcrypt.checkpw(first.encode(), info.password)


def test_ponowne_wywolanie_zatwierdza_wniosek_o_konto(hub_user, hub_db, capsys):
    with Session(create_engine(hub_db)) as db:
        db.add(UserInfo(username="piotr", password=b"x", is_authorized=False))
        db.commit()
    hub_user.main(["piotr"])
    assert user_info(hub_db, "piotr").is_authorized


def test_if_missing_nie_zmienia_istniejacego_konta(hub_user, hub_db, capsys):
    hub_user.main(["a01"])
    original = capsys.readouterr().out.strip()
    hub_user.main(["a01", "--if-missing"])
    assert capsys.readouterr().out == ""
    assert bcrypt.checkpw(original.encode(), user_info(hub_db, "a01").password)


def test_if_missing_zaklada_brakujace_konto(hub_user, hub_db, capsys):
    hub_user.main(["nowy", "--if-missing"])
    assert capsys.readouterr().out.strip()
    assert user_info(hub_db, "nowy").is_authorized


def test_haslo_ze_stdin(hub_user, hub_db, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("bardzo-dlugie-haslo\n"))
    hub_user.main(["ewa", "--password-stdin"])
    assert capsys.readouterr().out == ""  # hasło podane przez użytkownika nie jest wypisywane
    assert bcrypt.checkpw(b"bardzo-dlugie-haslo", user_info(hub_db, "ewa").password)


def test_za_krotkie_haslo_ze_stdin(hub_user, hub_db, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("krotkie\n"))
    with pytest.raises(SystemExit, match="co najmniej 12"):
        hub_user.main(["ewa", "--password-stdin"])
    assert user_info(hub_db, "ewa") is None


@pytest.mark.parametrize("login", ["_root", "Zły login", "a" * 33, "", "../etc"])
def test_nieprawidlowy_login(hub_user, hub_db, login):
    with pytest.raises(SystemExit, match="Nieprawidłowy login"):
        hub_user.main([login])


def test_niezainicjalizowana_baza(hub_user, tmp_path, monkeypatch):
    monkeypatch.setenv("WLB_HUB_DB_URL", f"sqlite:///{tmp_path}/pusta.sqlite")
    with pytest.raises(SystemExit, match="nie jest zainicjalizowana"):
        hub_user.main(["anna"])


def test_domyslna_baza_na_dysku_roboczym(hub_user):
    assert hub_user.DEFAULT_DB_URL == "sqlite:////workspace/.wlb-hub/jupyterhub.sqlite"


# --- Tryby odczytu dla bezpiecznego provisioningu w wlb-firstboot (#102) ----------------------


def exit_code(hub_user, argv, stdin="", monkeypatch=None):
    if monkeypatch is not None:
        monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    try:
        hub_user.main(argv)
    except SystemExit as exc:
        return exc.code
    return 0


def test_check_rozroznia_istniejace_i_brakujace_konto(hub_user, hub_db, capsys):
    assert exit_code(hub_user, ["u01", "--check"]) == hub_user.EXIT_MISSING  # tabela wtyczki jeszcze nie istnieje
    hub_user.main(["u01"])
    capsys.readouterr()
    assert exit_code(hub_user, ["u01", "--check"]) == 0
    assert exit_code(hub_user, ["u02", "--check"]) == hub_user.EXIT_MISSING
    assert capsys.readouterr().out == ""  # tryb odczytu nie wypisuje hasła
    assert user_info(hub_db, "u02") is None  # i niczego nie zakłada


def test_verify_sprawdza_haslo_bez_zmiany_konta(hub_user, hub_db, capsys, monkeypatch):
    hub_user.main(["u01"])
    password = capsys.readouterr().out.strip()
    stored = user_info(hub_db, "u01").password
    assert exit_code(hub_user, ["u01", "--verify"], password + "\n", monkeypatch) == 0
    assert exit_code(hub_user, ["u01", "--verify"], "inne-haslo-123\n", monkeypatch) == hub_user.EXIT_MISMATCH
    assert exit_code(hub_user, ["u09", "--verify"], password + "\n", monkeypatch) == hub_user.EXIT_MISSING
    assert user_info(hub_db, "u01").password == stored


def test_verify_uszkodzony_zapis_hasla_nie_pasuje(hub_user, hub_db, monkeypatch):
    with Session(create_engine(hub_db)) as db:
        UserInfo.__table__.create(db.get_bind(), checkfirst=True)
        db.add(UserInfo(username="u01", password=b"nie-bcrypt", is_authorized=True))
        db.commit()
    assert exit_code(hub_user, ["u01", "--verify"], "cokolwiek-dlugiego\n", monkeypatch) == hub_user.EXIT_MISMATCH


def test_tryby_odczytu_na_niezainicjalizowanej_bazie_to_blad(hub_user, tmp_path, monkeypatch):
    monkeypatch.setenv("WLB_HUB_DB_URL", f"sqlite:///{tmp_path}/pusta.sqlite")
    with pytest.raises(SystemExit, match="nie jest zainicjalizowana"):
        hub_user.main(["u01", "--check"])


@pytest.mark.parametrize(
    "argv",
    [
        ["u01", "--check", "--password-stdin"],
        ["u01", "--verify", "--password-stdin"],
        ["u01", "--check", "--if-missing"],
        ["u01", "--verify", "--check"],
    ],
)
def test_tryby_wykluczaja_sie(hub_user, hub_db, argv):
    with pytest.raises(SystemExit) as exc:
        hub_user.main(argv)
    assert exc.value.code == 2  # błąd wywołania argparse, nie odpowiedź o koncie
    assert user_info(hub_db, "u01") is None


# --- Reset tylko istniejącego konta: --if-exists (#510) ------------------------------------


def test_if_exists_brak_konta_nie_zaklada_go(hub_user, hub_db, capsys, audit_log):
    hub_user.main(["a01"])  # tabela wtyczki istnieje, ale konta u01 nie ma
    capsys.readouterr()
    assert exit_code(hub_user, ["u01", "--if-exists"]) == hub_user.EXIT_MISSING
    out = capsys.readouterr()
    assert out.out == ""  # żadnego hasła na stdout
    assert "nie istnieje" in out.err
    assert user_info(hub_db, "u01") is None
    expected = f"hub_password_set login=u01 mode=if_exists result=missing caller_uid={os.getuid()}"
    assert audit_messages(audit_log)[-1] == expected


def test_if_exists_bez_tabeli_wtyczki_nie_tworzy_jej(hub_user, hub_db, capsys):
    UserInfo.__table__.drop(create_engine(hub_db))  # baza huba sprzed pierwszego konta wtyczki
    assert exit_code(hub_user, ["u01", "--if-exists"]) == hub_user.EXIT_MISSING
    assert not inspect(create_engine(hub_db)).has_table(UserInfo.__tablename__)


def test_if_exists_resetuje_istniejace_konto(hub_user, hub_db, capsys):
    hub_user.main(["u01"])
    old = capsys.readouterr().out.strip()
    hub_user.main(["u01", "--if-exists"])
    new = capsys.readouterr().out.strip()
    info = user_info(hub_db, "u01")
    assert new and new != old
    assert bcrypt.checkpw(new.encode(), info.password)
    assert not bcrypt.checkpw(old.encode(), info.password)
    assert info.is_authorized


def test_if_exists_z_haslem_ze_stdin(hub_user, hub_db, capsys, monkeypatch):
    hub_user.main(["u01"])
    capsys.readouterr()
    monkeypatch.setattr("sys.stdin", io.StringIO("nowe-haslo-badacza-7\n"))
    hub_user.main(["u01", "--if-exists", "--password-stdin"])
    assert capsys.readouterr().out == ""
    assert bcrypt.checkpw(b"nowe-haslo-badacza-7", user_info(hub_db, "u01").password)


@pytest.mark.parametrize("other", ["--if-missing", "--check", "--verify"])
def test_if_exists_wyklucza_inne_tryby(hub_user, hub_db, other):
    with pytest.raises(SystemExit) as exc:
        hub_user.main(["u01", "--if-exists", other])
    assert exc.value.code == 2


# --- Polityka haseł jak w panelu huba: długość + lista popularnych haseł (#510) --------------


def test_lista_popularnych_hasel_to_lista_nativeauthenticatora(hub_user):
    import nativeauthenticator
    from nativeauthenticator.nativeauthenticator import NativeAuthenticator

    common = hub_user.load_common_passwords()
    assert common and "qwerty123456" in common
    path = pathlib.Path(nativeauthenticator.__file__).parent / "common-credentials.txt"
    assert common == frozenset(path.read_text().splitlines())
    # ten sam wynik co sprawdzenie panelu (check_common_password=True, minimum_password_length=12);
    # metody NativeAuthenticatora na lekkim obiekcie — pełny konstruktor wymaga działającego huba
    auth = types.SimpleNamespace(
        COMMON_PASSWORDS=None, check_common_password=True, minimum_password_length=hub_user.MIN_PASSWORD_LENGTH
    )
    auth.is_password_common = functools.partial(NativeAuthenticator.is_password_common, auth)
    auth.is_password_strong = functools.partial(NativeAuthenticator.is_password_strong, auth)
    for password in ("qwerty123456", "1qaz2wsx3edc", "Qwerty123456", "bardzo-dlugie-haslo", "krotkie"):
        assert (hub_user.password_problem(password) is None) == auth.is_password_strong(password)


@pytest.mark.parametrize("password", ["qwerty123456", "1qaz2wsx3edc", "qwertyqwerty"])
def test_popularne_haslo_ze_stdin_odrzucone(hub_user, hub_db, monkeypatch, audit_log, password):
    monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
    with pytest.raises(SystemExit, match="popularnych haseł"):
        hub_user.main(["ewa", "--password-stdin"])
    assert user_info(hub_db, "ewa") is None
    expected = f"hub_password_set login=ewa mode=upsert result=rejected caller_uid={os.getuid()}"
    assert audit_messages(audit_log) == [expected]
    assert all(password not in msg for msg in audit_messages(audit_log))


def test_popularne_haslo_nie_zmienia_istniejacego_konta(hub_user, hub_db, capsys, monkeypatch):
    hub_user.main(["u01"])
    original = capsys.readouterr().out.strip()
    monkeypatch.setattr("sys.stdin", io.StringIO("qwerty123456\n"))
    with pytest.raises(SystemExit, match="popularnych haseł"):
        hub_user.main(["u01", "--if-exists", "--password-stdin"])
    assert bcrypt.checkpw(original.encode(), user_info(hub_db, "u01").password)


def test_brak_listy_popularnych_hasel_odrzuca_haslo(hub_user, hub_db, monkeypatch):
    # fail-closed: bez listy nie wiadomo, czy hasło jest popularne
    monkeypatch.setattr(hub_user, "COMMON_PASSWORDS_FILE", "nie-ma-takiego-pliku.txt")
    assert hub_user.load_common_passwords() is None
    monkeypatch.setattr("sys.stdin", io.StringIO("bardzo-dlugie-haslo\n"))
    with pytest.raises(SystemExit, match="Nie można odczytać listy"):
        hub_user.main(["ewa", "--password-stdin"])
    assert user_info(hub_db, "ewa") is None


def test_brak_pakietu_z_lista_to_none(hub_user, monkeypatch):
    monkeypatch.setattr(hub_user, "COMMON_PASSWORDS_PACKAGE", "nie_ma_takiego_pakietu_wlb")
    assert hub_user.load_common_passwords() is None


def test_wygenerowane_haslo_nie_zalezy_od_listy(hub_user, hub_db, capsys, monkeypatch):
    # losowe 24 znaki: lista nie jest potrzebna, więc jej brak nie blokuje zakładania kont
    monkeypatch.setattr(hub_user, "COMMON_PASSWORDS_FILE", "nie-ma-takiego-pliku.txt")
    hub_user.main(["anna"])
    assert user_info(hub_db, "anna").is_authorized


def test_if_missing_password_stdin_dziala_bez_listy_popularnych_hasel(hub_user, hub_db, monkeypatch):
    # Regresja P1 (#542): wlb-firstboot:938 woła `--if-missing --password-stdin` z losowym hasłem.
    # Brak/niedostępność listy popularnych haseł nie może blokować zakładania kont przy starcie VM.
    def fail_files(_pkg):
        raise ModuleNotFoundError("brak nativeauthenticator")

    monkeypatch.setattr(hub_user.importlib.resources, "files", fail_files)
    monkeypatch.setattr("sys.stdin", io.StringIO("losowe-haslo-firstboot-123\n"))
    hub_user.main(["u01", "--if-missing", "--password-stdin"])
    info = user_info(hub_db, "u01")
    assert info is not None and info.is_authorized
    assert bcrypt.checkpw(b"losowe-haslo-firstboot-123", info.password)


@pytest.mark.parametrize("mode_args", [[], ["--if-exists"]])
def test_tryby_operatora_bez_listy_odrzucaja_haslo_fail_closed(hub_user, hub_db, capsys, monkeypatch, mode_args):
    if mode_args:
        hub_user.main(["u01"])
        original = capsys.readouterr().out.strip()
    monkeypatch.setattr(hub_user, "COMMON_PASSWORDS_FILE", "nie-ma-takiego-pliku.txt")
    monkeypatch.setattr("sys.stdin", io.StringIO("bardzo-dlugie-haslo-operatora\n"))
    with pytest.raises(SystemExit, match="Nie można odczytać listy"):
        hub_user.main(["u01", *mode_args, "--password-stdin"])
    if mode_args:
        assert bcrypt.checkpw(original.encode(), user_info(hub_db, "u01").password)
    else:
        assert user_info(hub_db, "u01") is None


def test_if_missing_pomija_liste_ale_wymaga_dlugosci(hub_user, hub_db, monkeypatch):
    # Provisioning w wlb-firstboot generuje losowe hasła, więc --if-missing świadomie pomija listę
    # popularnych haseł; minimalna długość (12) pozostaje wymuszona.
    monkeypatch.setattr("sys.stdin", io.StringIO("krotkie\n"))
    with pytest.raises(SystemExit, match="co najmniej 12"):
        hub_user.main(["u02", "--if-missing", "--password-stdin"])
    assert user_info(hub_db, "u02") is None

    monkeypatch.setattr("sys.stdin", io.StringIO("qwerty123456\n"))
    hub_user.main(["u02", "--if-missing", "--password-stdin"])
    assert user_info(hub_db, "u02").is_authorized


# --- Audyt w syslog: hub.password_set (#510) -----------------------------------------------


def test_audyt_zalozenia_i_resetu_bez_hasla(hub_user, hub_db, capsys, monkeypatch, audit_log):
    monkeypatch.setenv("SUDO_UID", "1000")
    hub_user.main(["u01"])
    first = capsys.readouterr().out.strip()
    hub_user.main(["u01", "--if-exists"])
    second = capsys.readouterr().out.strip()
    assert audit_messages(audit_log) == [
        "hub_password_set login=u01 mode=upsert result=created caller_uid=1000",
        "hub_password_set login=u01 mode=if_exists result=reset caller_uid=1000",
    ]
    stored = user_info(hub_db, "u01").password.decode()
    for _, msg in audit_log:
        assert first not in str(msg) and second not in str(msg) and stored not in str(msg)
    assert ("openlog", {"ident": "wlb-hub-user", "facility": hub_user.syslog.LOG_AUTHPRIV}) in audit_log
    prios = [prio for prio, _ in audit_log if prio != "openlog"]
    assert prios == [hub_user.syslog.LOG_NOTICE, hub_user.syslog.LOG_NOTICE]


def test_audyt_odmowy_ma_priorytet_warning(hub_user, hub_db, audit_log):
    assert exit_code(hub_user, ["u05", "--if-exists"]) == hub_user.EXIT_MISSING
    assert [prio for prio, _ in audit_log if prio != "openlog"] == [hub_user.syslog.LOG_WARNING]


def test_if_missing_istniejace_konto_bez_zdarzenia(hub_user, hub_db, capsys, audit_log):
    hub_user.main(["a01"])
    audit_log.clear()
    hub_user.main(["a01", "--if-missing"])
    assert audit_messages(audit_log) == []  # hasło nie zmienione — nie ma czego audytować


def test_if_missing_nowe_konto_ma_zdarzenie(hub_user, hub_db, capsys, audit_log, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("losowe-haslo-z-firstboot-1\n"))
    hub_user.main(["u02", "--if-missing", "--password-stdin"])
    assert audit_messages(audit_log)[-1].startswith("hub_password_set login=u02 mode=if_missing result=created ")


@pytest.mark.parametrize(("sudo_uid", "expected"), [("1000", "1000"), ("", None), ("abc", None)])
def test_caller_uid(hub_user, monkeypatch, sudo_uid, expected):
    monkeypatch.setenv("SUDO_UID", sudo_uid)
    assert hub_user.caller_uid() == (expected or str(os.getuid()))


def test_tryby_odczytu_bez_zdarzen_audytu(hub_user, hub_db, capsys, audit_log, monkeypatch):
    hub_user.main(["u01"])
    password = capsys.readouterr().out.strip()
    audit_log.clear()
    exit_code(hub_user, ["u01", "--check"])
    exit_code(hub_user, ["u01", "--verify"], password + "\n", monkeypatch)
    assert audit_log == []


# --- Blokada zapisu SQLite przy działającym hubie (#31) ---------------------------------------


def _hold_write_lock(path, seconds, ready):
    """Trzyma blokadę zapisu (BEGIN IMMEDIATE) przez `seconds`, jak hub w trakcie zapisu/kopii."""
    conn = sqlite3.connect(path, isolation_level=None, timeout=seconds + 5)
    conn.execute("BEGIN IMMEDIATE")
    ready.set()
    time.sleep(seconds)
    conn.execute("ROLLBACK")
    conn.close()


def test_czeka_na_blokade_zapisu_i_konczy_sukcesem(hub_user, hub_db, tmp_path, monkeypatch):
    path = str(tmp_path / "jupyterhub.sqlite")
    ready = threading.Event()
    holder = threading.Thread(target=_hold_write_lock, args=(path, 1.5, ready))
    holder.start()
    ready.wait()
    monkeypatch.setattr(hub_user, "LOCK_TIMEOUT", 3)
    hub_user.main(["anna"])  # czeka ~1,5 s na zwolnienie blokady, potem sukces
    holder.join()
    assert user_info(hub_db, "anna").is_authorized


def test_blokada_dluzsza_niz_timeout_daje_blad(hub_user, hub_db, tmp_path, monkeypatch):
    path = str(tmp_path / "jupyterhub.sqlite")
    ready = threading.Event()
    holder = threading.Thread(target=_hold_write_lock, args=(path, 1.5, ready))
    holder.start()
    ready.wait()
    monkeypatch.setattr(hub_user, "LOCK_TIMEOUT", 0.5)
    with pytest.raises(OperationalError, match="database is locked"):
        hub_user.main(["anna"])
    holder.join()


def test_dwa_rownolegle_wywolania_nie_tworza_duplikatu(hub_user, hub_db):
    # BEGIN IMMEDIATE serializuje odczyt+zapis, więc drugie wywołanie widzi już wstawiony wiersz
    barrier = threading.Barrier(2)

    def run():
        barrier.wait()
        hub_user.main(["anna"])

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    with Session(create_engine(hub_db)) as db:
        assert db.query(UserInfo).filter_by(username="anna").count() == 1
