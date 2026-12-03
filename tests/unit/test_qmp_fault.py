"""Testy harnessu iniekcji awarii QMP (#400): parsowanie faz, śledzenie logu, klient QMP.

Pełny scenariusz crash-consistency wymaga KVM; integracja nie jest jeszcze wdrożona. Tutaj — bez KVM —
pokrywamy logikę, którą da się odizolować: wyłuskiwanie znacznika fazy z linii konsoli, walidację
listy faz, uporządkowaną iniekcję resetu (w tym re-emisję faz po reboocie) oraz handshake klienta
QMP wobec atrapy serwera na gnieździe unix.
"""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tests" / "lib"))

import qmp_fault  # noqa: E402


@pytest.mark.parametrize("line", ["zwykła linia logu", "", "wlb-firstboot: configuring"])
def test_parse_marker_ignores_nonmarkers(line: str) -> None:
    # #400
    assert qmp_fault.parse_marker(line) is None


# --- parse_crash_phases ----------------------------------------------------------------
def test_parse_crash_phases_ok() -> None:
    # #400
    assert qmp_fault.parse_crash_phases("accounts_created, hub_db_ready") == [
        "accounts_created",
        "hub_db_ready",
    ]


def test_parse_crash_phases_trims_and_drops_empty() -> None:
    # #400
    assert qmp_fault.parse_crash_phases(" done_written ,, ") == ["done_written"]


def test_parse_crash_phases_rejects_unknown() -> None:
    # #400
    with pytest.raises(ValueError, match="nieznane fazy"):
        qmp_fault.parse_crash_phases("accounts_created,nope")


# --- inject (czysta logika iniekcji) ---------------------------------------------------
def test_inject_triggers_each_phase_in_order() -> None:
    # #400
    calls: list[str] = []
    phases = ["accounts_created", "hub_db_ready"]
    # Strumień naśladuje reboot: po resecie na accounts_created firstboot re-emituje tę fazę,
    # zanim dojdzie do hub_db_ready — ponowne accounts_created MUSI zostać zignorowane.
    lines = [
        marker("accounts_created"),
        marker("firewall_phase1_locked"),
        marker("accounts_created", BOOT_B),  # nowy boot, wcześniejsza faza
        marker("hub_db_ready", BOOT_B),
        marker("done_written"),
    ]
    remaining = qmp_fault.inject(iter(lines), phases, lambda: calls.append("reset"))
    assert remaining == []
    assert calls == ["reset", "reset"]  # dokładnie dwa resety, nie trzy


def test_inject_reports_unreached_phases() -> None:
    # #400
    calls: list[str] = []
    lines = [marker("accounts_created")]
    remaining = qmp_fault.inject(iter(lines), ["accounts_created", "hub_db_ready"], lambda: calls.append("r"))
    assert remaining == ["hub_db_ready"]
    assert calls == ["r"]


def test_inject_stops_after_last_phase() -> None:
    # #400
    calls: list[str] = []
    # Po wykonaniu jedynej fazy dalsze linie nie wywołują resetu.
    lines = [marker("accounts_created"), marker("accounts_created")]
    remaining = qmp_fault.inject(iter(lines), ["accounts_created"], lambda: calls.append("r"))
    assert remaining == []
    assert calls == ["r"]


# --- follow_lines ----------------------------------------------------------------------
def test_follow_lines_yields_complete_lines(tmp_path: Path) -> None:
    # #400
    log = tmp_path / "serial.log"
    log.write_text("linia1\nWLB_FIRSTBOOT_PHASE=accounts_created\nniepełna", encoding="utf-8")
    deadline = time.monotonic() + 1.0
    got = list(qmp_fault.follow_lines(str(log), deadline, poll=0.01))
    # Pełne linie oddane, ostatnia (bez \n) pominięta do czasu domknięcia.
    assert got[:2] == ["linia1", "WLB_FIRSTBOOT_PHASE=accounts_created"]
    assert "niepełna" not in got


def test_follow_lines_tolerates_missing_file(tmp_path: Path) -> None:
    # #400
    missing = tmp_path / "brak.log"
    deadline = time.monotonic() + 0.2
    # Brak pliku nie może rzucać — pętla kończy się na deadline bez linii.
    assert list(qmp_fault.follow_lines(str(missing), deadline, poll=0.01)) == []


# --- QmpClient (atrapa serwera QMP na gnieździe unix) ----------------------------------
class _FakeQmpServer:
    """Atrapa serwera QMP: wysyła powitanie, odpowiada {"return": {}} i zapisuje polecenia."""

    def __init__(self, path: str) -> None:
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(path)
        self._sock.listen(1)
        self.commands: list[str] = []
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        conn, _ = self._sock.accept()
        with conn:
            conn.sendall(b'{"QMP": {"version": {"qemu": {"major": 9}}, "capabilities": []}}\r\n')
            buf = b""
            while True:
                try:
                    chunk = conn.recv(4096)
                except OSError:
                    return
                if not chunk:
                    return
                buf += chunk
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    raw = raw.strip()
                    if not raw:
                        continue
                    msg = json.loads(raw.decode())
                    self.commands.append(msg.get("execute", ""))
                    conn.sendall((json.dumps({"return": {}, "id": msg["id"]}) + "\r\n").encode())
                    if msg["execute"] == "system_reset":
                        conn.sendall(b'{"event":"RESET","data":{"guest":false,"reason":"host-qmp-system-reset"}}\r\n')

    def close(self) -> None:
        self._sock.close()


def test_qmp_client_handshake_and_reset(tmp_path: Path) -> None:
    # #400
    sock_path = str(tmp_path / "qmp.sock")
    server = _FakeQmpServer(sock_path)
    try:
        client = qmp_fault.QmpClient.connect(sock_path, timeout=5.0)
        client.system_reset()
        client.close()
    finally:
        server.close()
    # Deterministyczna kolejność: capabilities (handshake) przed system_reset.
    deadline = time.monotonic() + 2.0
    while "system_reset" not in server.commands and time.monotonic() < deadline:
        time.sleep(0.01)
    assert server.commands == ["qmp_capabilities", "system_reset"]


def test_qmp_client_raises_on_error_response(tmp_path: Path) -> None:
    # #400
    sock_path = str(tmp_path / "qmp-err.sock")
    # Bind SYNCHRONICZNIE przed startem wątku — inaczej klient łączy się, zanim gniazdo powstanie.
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(sock_path)
    srv.listen(1)

    def serve() -> None:
        conn, _ = srv.accept()
        with conn:
            conn.sendall(b'{"QMP": {"version": {}}}\r\n')
            msg = json.loads(conn.recv(4096))  # qmp_capabilities
            conn.sendall(
                (json.dumps({"error": {"class": "GenericError", "desc": "nie"}, "id": msg["id"]}) + "\r\n").encode()
            )

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        with pytest.raises(qmp_fault.QmpError, match="błąd"):
            qmp_fault.QmpClient.connect(sock_path, timeout=5.0)
    finally:
        srv.close()


# --- Regressions for evidence and deadlines (#400) -------------------
BOOT_A = "11111111-1111-4111-8111-111111111111"
BOOT_B = "22222222-2222-4222-8222-222222222222"


def marker(phase: str, boot: str = BOOT_A) -> str:
    return f"WLB_FIRSTBOOT_PHASE={phase} boot_id={boot}"


def test_buffered_phases_from_previous_boot_do_not_trigger_reset() -> None:
    # #400
    calls: list[str] = []
    lines = [marker("accounts_created"), marker("hub_db_ready"), marker("done_written")]
    remaining = qmp_fault.inject(lines, ["accounts_created", "hub_db_ready"], lambda: calls.append("reset"))
    assert calls == ["reset"]
    assert remaining == ["hub_db_ready"]


def test_last_reset_does_not_consume_another_line() -> None:
    # #400
    def lines():
        yield marker("accounts_created")
        pytest.fail("inject waited for serial after the final reset")

    assert qmp_fault.inject(lines(), ["accounts_created"], lambda: None) == []


def test_marker_without_boot_identity_is_not_reset_evidence() -> None:
    # #400
    with pytest.raises(qmp_fault.QmpError):
        qmp_fault.inject(["WLB_FIRSTBOOT_PHASE=accounts_created"], ["accounts_created"], lambda: pytest.fail("reset"))


@pytest.mark.parametrize("phases", ["", "accounts_created,accounts_created"])
def test_empty_or_duplicate_phase_configuration_is_rejected(phases: str) -> None:
    # #400
    with pytest.raises(ValueError):
        qmp_fault.parse_crash_phases(phases)


@pytest.mark.parametrize("timeout", ["0", "-1", "nan", "inf"])
def test_invalid_timeout_is_configuration_error(timeout: str, tmp_path: Path) -> None:
    # #400
    assert qmp_fault.main(["--serial", str(tmp_path / "missing"), "--timeout", timeout]) == 2


def test_old_serial_log_is_not_replayed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # #400
    log = tmp_path / "serial"
    log.write_text(marker("accounts_created") + "\n")
    monkeypatch.setattr(qmp_fault.QmpClient, "connect", lambda *a, **k: pytest.fail("replayed history"))
    assert qmp_fault.run(str(log), str(tmp_path / "qmp"), ["accounts_created"], 1) == 1


@pytest.mark.parametrize("event_first", [False, True])
def test_reset_requires_reply_and_matching_event_in_either_order(event_first: bool) -> None:
    # #400
    left, right = socket.socketpair()
    client = qmp_fault.QmpClient(left, time.monotonic() + 1)
    reply = {"return": {}, "id": 1}
    event = {"event": "RESET", "data": {"guest": False, "reason": "host-qmp-system-reset"}}
    messages = [event, reply] if event_first else [reply, event]
    try:
        right.sendall(b"".join(json.dumps(m).encode() + b"\n" for m in messages))
        client.system_reset()
        assert json.loads(right.recv(4096)) == {"execute": "system_reset", "id": 1}
    finally:
        client.close()
        right.close()


@pytest.mark.parametrize(
    "messages",
    [
        [{"return": {}, "id": 1}],  # ACK without RESET is not an injection.
        [{"event": "RESET", "data": {"guest": False, "reason": "host-qmp-system-reset"}}],
        [{"return": {}, "id": 999}],
        [{"event": "RESET", "data": {"guest": True, "reason": "guest-reset"}}],
        [{"event": "RESET", "data": []}],
        [42],
    ],
)
def test_incomplete_or_wrong_qmp_evidence_fails(messages: list) -> None:
    # #400
    left, right = socket.socketpair()
    client = qmp_fault.QmpClient(left, time.monotonic() + 0.1)
    try:
        right.sendall(b"".join(json.dumps(m).encode() + b"\n" for m in messages))
        right.shutdown(socket.SHUT_WR)
        with pytest.raises(qmp_fault.QmpError):
            client.system_reset()
    finally:
        client.close()
        right.close()


def test_async_event_stream_cannot_extend_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    # #400
    clock = [0.0]

    class EventSocket:
        def settimeout(self, value):
            assert 0 < value <= 1

        def sendall(self, data):
            pass

        def recv(self, size):
            clock[0] += 0.4
            assert clock[0] < 2, "per-read timeout allowed an unbounded stream"
            return b'{"event":"STOP"}\n'

    monkeypatch.setattr(qmp_fault.time, "monotonic", lambda: clock[0])
    client = qmp_fault.QmpClient(EventSocket(), 1)
    with pytest.raises(qmp_fault.QmpError, match="deadline"):
        client.system_reset()


def test_qmp_silence_obeys_deadline() -> None:
    # #400
    left, right = socket.socketpair()
    client = qmp_fault.QmpClient(left, time.monotonic() + 0.02)
    try:
        with pytest.raises(TimeoutError):
            client.system_reset()
    finally:
        client.close()
        right.close()


def test_oversized_qmp_record_fails() -> None:
    # #400
    left, right = socket.socketpair()
    client = qmp_fault.QmpClient(left, time.monotonic() + 1)
    try:
        right.sendall(b"x" * (qmp_fault.MAX_RECORD_BYTES + 1) + b"\n")
        with pytest.raises(qmp_fault.QmpError, match="too large"):
            client.system_reset()
    finally:
        client.close()
        right.close()


@pytest.mark.parametrize("rotation", [False, True])
def test_changed_serial_log_is_not_replayed(tmp_path: Path, rotation: bool) -> None:
    # #400
    log = tmp_path / "serial"
    log.write_text("first\n")
    lines = qmp_fault.follow_lines(str(log), time.monotonic() + 1)
    assert next(lines) == "first"
    if rotation:
        log.rename(tmp_path / "old")
    log.write_text("x\n")
    with pytest.raises(qmp_fault.QmpError, match="replaced or truncated"):
        next(lines)


def test_serial_line_without_newline_is_bounded(tmp_path: Path) -> None:
    # #400
    log = tmp_path / "serial"
    log.write_bytes(b"x" * (qmp_fault.MAX_RECORD_BYTES + 1))
    with pytest.raises(qmp_fault.QmpError, match="too large"):
        list(qmp_fault.follow_lines(str(log), time.monotonic() + 1))


def test_invalid_timeout_environment_is_configuration_error(monkeypatch: pytest.MonkeyPatch) -> None:
    # #400
    monkeypatch.setenv("WLB_CRASH_TIMEOUT", "not-a-number")
    assert qmp_fault.main([]) == 2


# --- Review regressions (#400) ------------------------------------------------
@pytest.mark.parametrize("prefix", ["", "[  12.345] ", "wlb-firstboot: "])
def test_marker_accepts_only_supported_envelopes(prefix: str) -> None:
    # #400
    assert qmp_fault.parse_marker(prefix + marker("accounts_created") + "\r\n") == ("accounts_created", BOOT_A)


@pytest.mark.parametrize(
    "line",
    [
        "error: " + marker("accounts_created"),
        "+ echo " + marker("accounts_created"),
        marker("accounts_created") + " " + marker("hub_db_ready"),
        marker("accounts_created") + " trailing",
        "[not a timestamp] " + marker("accounts_created"),
        marker("accounts_created") + "\n" + marker("hub_db_ready"),
    ],
)
def test_marker_rejects_embedded_or_ambiguous_evidence(line: str) -> None:
    # #400
    with pytest.raises(qmp_fault.QmpError):
        qmp_fault.parse_marker(line)


def test_done_written_cannot_precede_another_requested_phase() -> None:
    # #400
    with pytest.raises(ValueError, match="done_written"):
        qmp_fault.parse_crash_phases("done_written,accounts_created")


def test_reverse_phase_order_can_target_separate_boots() -> None:
    # #400: phase order within a boot does not order separate experiments.
    phases = qmp_fault.parse_crash_phases("hub_db_ready,accounts_created")
    calls: list[str] = []
    assert (
        qmp_fault.inject(
            [marker("hub_db_ready"), marker("accounts_created", BOOT_B)], phases, lambda: calls.append("reset")
        )
        == []
    )
    assert calls == ["reset", "reset"]


def test_phase_catalog_matches_production_emitters() -> None:
    # #400
    import re

    source = (REPO_ROOT / "ansible/roles/lab_config/files/wlb-firstboot").read_text()
    assert tuple(re.findall(r"^emit_phase_marker ([a-z0-9_]+)$", source, re.M)) == qmp_fault.VALID_PHASES


def test_serial_swap_before_first_read_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # #400: reproduce the window between run's admission and the first read.
    log = tmp_path / "serial"
    follow = qmp_fault.follow_lines
    resets: list[str] = []
    from types import SimpleNamespace

    monkeypatch.setattr(
        qmp_fault.QmpClient,
        "connect",
        lambda *a, **k: SimpleNamespace(system_reset=lambda: resets.append("reset"), close=lambda: None),
    )

    def swap(*args, **kwargs):
        if log.exists():
            log.rename(tmp_path / "retained-original")
        log.write_text(marker("accounts_created") + "\n")
        yield from follow(*args, **kwargs)

    monkeypatch.setattr(qmp_fault, "follow_lines", swap)
    assert qmp_fault.run(str(log), "unused", ["accounts_created"], 1) == 1
    assert resets == []


@pytest.mark.parametrize("existing", ["empty", "symlink"])
def test_run_does_not_adopt_existing_serial_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: str
) -> None:
    # #400
    log = tmp_path / "serial"
    if existing == "empty":
        log.touch()
    else:
        log.symlink_to(tmp_path / "missing-target")
    monkeypatch.setattr(qmp_fault, "follow_lines", lambda *a, **k: pytest.fail("adopted existing path"))
    assert qmp_fault.run(str(log), "unused", ["accounts_created"], 1) == 1


def test_run_creates_log_before_writer_and_reports_injection_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    # #400: controlled producer, not a QEMU/guest recovery test.
    from types import SimpleNamespace

    log = tmp_path / "serial"
    follow = qmp_fault.follow_lines
    resets: list[str] = []
    closed: list[bool] = []
    monkeypatch.setattr(
        qmp_fault.QmpClient,
        "connect",
        lambda *a, **k: SimpleNamespace(system_reset=lambda: resets.append("reset"), close=lambda: closed.append(True)),
    )

    def writer(*args, **kwargs):
        stat = log.stat()
        assert (stat.st_dev, stat.st_ino) == kwargs["expected"]
        assert stat.st_mode & 0o777 == 0o600
        # Model the existing-file open used by a controlled serial writer.
        log.write_text(marker("done_written") + "\n")
        yield from follow(*args, **kwargs)

    monkeypatch.setattr(qmp_fault, "follow_lines", writer)
    assert qmp_fault.run(str(log), "unused", ["done_written"], 1) == 0
    assert resets == ["reset"] and closed == [True]
    output = capsys.readouterr().out
    assert "serial ready" in output
    assert "reboot and recovery not verified" in output
    assert log.exists()  # Preserve evidence after completion.


@pytest.mark.parametrize("poll", [0, -1, float("nan"), float("inf")])
def test_follow_lines_rejects_invalid_poll(tmp_path: Path, poll: float) -> None:
    # #400
    with pytest.raises(ValueError, match="positive"):
        list(qmp_fault.follow_lines(str(tmp_path / "missing"), time.monotonic() + 0.01, poll=poll))


def test_many_short_qmp_records_do_not_hide_oversized_record() -> None:
    # #400: test existing receive bound; no new MAX_BUFFER_BYTES is necessary.
    class ChunkSocket:
        payload = b'{"event":"STOP"}\n' * 1000 + b"x" * (qmp_fault.MAX_RECORD_BYTES + 1) + b"\n"

        def settimeout(self, value):
            pass

        def recv(self, size):
            chunk, self.payload = self.payload[:size], self.payload[size:]
            return chunk

    client = qmp_fault.QmpClient(ChunkSocket(), time.monotonic() + 1)
    for _ in range(1000):
        assert client._read_json() == {"event": "STOP"}
        assert len(client._buf) <= qmp_fault.MAX_RECORD_BYTES + 4096
    with pytest.raises(qmp_fault.QmpError, match="too large"):
        client._read_json()
