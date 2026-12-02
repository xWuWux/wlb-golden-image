#!/usr/bin/env python3
"""Harness iniekcji awarii QMP dla crash-consistency wlb-firstboot (#400).

Helper testowy CI, nie część obrazu produkcyjnego. Śledzi log konsoli szeregowej VM i gdy pojawi
się znacznik fazy firstbootu (``WLB_FIRSTBOOT_PHASE=<faza>``) wskazanej do przerwania, wysyła przez
gniazdo QMP ``system_reset`` — deterministyczny twardy reset w DOKŁADNIE znanym punkcie, bez
zgadywania ``sleep``-em. Każdą fazę przerywa najwyżej raz i w kolejności z ``WLB_CRASH_PHASES``:
po reboocie firstboot wraca idempotentnie (re-emituje wcześniejsze fazy), więc liczy się tylko
pierwsza jeszcze-oczekiwana faza. Po wyczerpaniu listy kończy się sukcesem i pozwala VM dokończyć.

Konfiguracja (CLI lub zmienne środowiskowe):
  --serial / WLB_SERIAL_LOG     log konsoli szeregowej QEMU (-serial file:...), domyślnie build/test/serial.log
  --qmp-socket / WLB_QMP_SOCKET gniazdo QMP QEMU (-qmp unix:...,server,nowait), domyślnie build/test/qmp.sock
  --phases / WLB_CRASH_PHASES   fazy do przerwania, po przecinku; domyślnie accounts_created,hub_db_ready
  --timeout / WLB_CRASH_TIMEOUT górny limit sekund na wszystkie iniekcje; domyślnie 600

Kody wyjścia: 0 = wszystkie iniekcje wykonane; 1 = timeout przed wykonaniem wszystkich; 2 = błędna
konfiguracja faz.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import socket
import sys
import time
from collections.abc import Callable, Iterable, Iterator

PHASE_PREFIX = "WLB_FIRSTBOOT_PHASE="

# Kolejność wykonania w wlb-firstboot (emit_phase_marker); używana do walidacji nazw faz.
VALID_PHASES: tuple[str, ...] = (
    "accounts_created",
    "firewall_phase1_locked",
    "hub_db_ready",
    "firewall_phase2_open",
    "done_written",
)


def parse_phase(line: str) -> str | None:
    """Zwraca nazwę fazy ze znacznika w linii konsoli albo ``None``.

    Dopasowuje OSTATNIE wystąpienie prefiksu (konsola bywa prefiksowana znacznikiem czasu lub
    nazwą jednostki), bierze pierwszy token po ``=`` i przycina białe znaki oraz CR.
    """
    idx = line.rfind(PHASE_PREFIX)
    if idx < 0:
        return None
    rest = line[idx + len(PHASE_PREFIX) :].strip()
    if not rest:
        return None
    return rest.split()[0]


def parse_crash_phases(raw: str) -> list[str]:
    """Parsuje ``WLB_CRASH_PHASES`` (``"a, b ,c"``) do listy; odrzuca nieznane nazwy.

    :raises ValueError: gdy któraś nazwa nie należy do :data:`VALID_PHASES`.
    """
    phases = [p.strip() for p in raw.split(",") if p.strip()]
    unknown = [p for p in phases if p not in VALID_PHASES]
    if unknown:
        raise ValueError(f"nieznane fazy w WLB_CRASH_PHASES: {unknown}; dozwolone: {list(VALID_PHASES)}")
    return phases


class QmpError(RuntimeError):
    """Błąd protokołu QMP (brak odpowiedzi, pole ``error`` w odpowiedzi)."""


class QmpClient:
    """Minimalny klient QMP po gnieździe unix: handshake capabilities + wysyłka poleceń."""

    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self._buf = b""

    @classmethod
    def connect(cls, path: str, timeout: float = 30.0) -> QmpClient:
        """Łączy się z gniazdem QMP, czyta powitanie i wykonuje ``qmp_capabilities``."""
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect(path)
        client = cls(sock)
        client._read_json()  # powitanie serwera: {"QMP": {...}}
        client.execute("qmp_capabilities")
        return client

    def _read_json(self) -> dict:
        while b"\n" not in self._buf:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise QmpError("gniazdo QMP zamknięte przed pełną odpowiedzią")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return json.loads(line.decode())

    def execute(self, command: str) -> dict:
        """Wysyła polecenie QMP i zwraca zawartość ``return`` (pomijając zdarzenia async)."""
        self._sock.sendall((json.dumps({"execute": command}) + "\r\n").encode())
        while True:
            msg = self._read_json()
            if "event" in msg:  # zdarzenia asynchroniczne (RESET itp.) — pomijamy
                continue
            if "error" in msg:
                raise QmpError(f"QMP {command} błąd: {msg['error']}")
            if "return" in msg:
                return msg["return"]

    def system_reset(self) -> None:
        self.execute("system_reset")

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self._sock.close()


def follow_lines(path: str, deadline: float, poll: float = 0.2) -> Iterator[str]:
    """Śledzi plik (jak ``tail -F``) linia po linii aż do ``deadline`` (``time.monotonic``).

    Toleruje brak pliku na starcie (QEMU tworzy go dopiero przy pierwszym zapisie) i wznawia od
    ostatniej pozycji. Oddaje tylko pełne linie (bez ostatniej niezakończonej ``\\n``).
    """
    pos = 0
    pending = ""
    while time.monotonic() < deadline:
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                fh.seek(pos)
                data = fh.read()
                pos = fh.tell()
        except FileNotFoundError:
            time.sleep(poll)
            continue
        if not data:
            time.sleep(poll)
            continue
        pending += data
        while "\n" in pending:
            line, pending = pending.split("\n", 1)
            yield line


def inject(
    lines: Iterable[str],
    phases: list[str],
    reset: Callable[[], None],
) -> list[str]:
    """Dla strumienia linii wywołuje ``reset`` na każdej kolejnej oczekiwanej fazie.

    Zwraca listę faz, których NIE udało się przerwać (strumień skończył się wcześniej). Logika jest
    czysta (bez I/O i QMP) — ``reset`` wstrzykuje efekt, co pozwala ją testować jednostkowo.
    """
    pending = list(phases)
    for line in lines:
        if not pending:
            break
        phase = parse_phase(line)
        if phase is not None and phase == pending[0]:
            reset()
            print(f"qmp_fault: reset na fazie {phase}", flush=True)
            pending.pop(0)
    return pending


def run(serial: str, qmp_socket: str, phases: list[str], timeout: float) -> int:
    """Pętla produkcyjna: follow serial.log + reset QMP na każdej kolejnej fazie."""
    deadline = time.monotonic() + timeout

    def reset() -> None:
        client = QmpClient.connect(qmp_socket)
        try:
            client.system_reset()
        finally:
            client.close()

    remaining = inject(follow_lines(serial, deadline), phases, reset)
    if remaining:
        print(f"qmp_fault: TIMEOUT, niewykonane fazy: {remaining}", file=sys.stderr)
        return 1
    print("qmp_fault: wszystkie iniekcje wykonane", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Iniekcja twardego resetu QMP na znaczniku fazy wlb-firstboot (#400)")
    parser.add_argument("--serial", default=os.environ.get("WLB_SERIAL_LOG", "build/test/serial.log"))
    parser.add_argument("--qmp-socket", default=os.environ.get("WLB_QMP_SOCKET", "build/test/qmp.sock"))
    parser.add_argument("--phases", default=os.environ.get("WLB_CRASH_PHASES", "accounts_created,hub_db_ready"))
    parser.add_argument("--timeout", type=float, default=float(os.environ.get("WLB_CRASH_TIMEOUT", "600")))
    args = parser.parse_args(argv)
    try:
        phases = parse_crash_phases(args.phases)
    except ValueError as exc:
        print(f"qmp_fault: {exc}", file=sys.stderr)
        return 2
    if not phases:
        print("qmp_fault: pusta lista faz — nic do zrobienia", file=sys.stderr)
        return 0
    return run(args.serial, args.qmp_socket, phases, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
