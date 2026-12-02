#!/usr/bin/env python3
"""Bounded QMP fault injection for firstboot (#400).

Start BEFORE QEMU writes; the harness exclusively creates a new serial log (0600).
The parent directory must be trusted. Wait for "serial ready" before starting the
writer; it must open this same inode and must not replace the path. A marker selects an observed phase,
not an exact instruction boundary: the guest continues until QEMU handles reset.
Each injection requires both a matching command reply and a host RESET event.
Subsequent phases must belong to a different kernel boot_id. Success confirms
injections only; guest recovery, durability and firewall assertions belong to E2E.

CLI/env: --serial/WLB_SERIAL_LOG, --qmp-socket/WLB_QMP_SOCKET,
--phases/WLB_CRASH_PHASES (unique comma-separated phase names),
--timeout/WLB_CRASH_TIMEOUT (finite positive seconds, shared across all I/O).
Exit: 0 confirmed injections; 1 missing evidence/I/O/protocol/deadline;
2 invalid configuration. Observed log rotation/truncation is an error, not replay.
Use a trusted append-only log and an exclusive QMP endpoint: RESET events have
no command id. This harness is not an authenticity boundary for guest output.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import re
import socket
import sys
import time
from collections.abc import Callable, Iterable, Iterator
from uuid import UUID

PHASE_PREFIX = "WLB_FIRSTBOOT_PHASE="
MAX_RECORD_BYTES = 64 * 1024
SerialIdentity = tuple[int, int]  # st_dev, st_ino; retained FD prevents inode reuse.
MARKER_RE = re.compile(
    r"(?:\[[ \t]*[0-9]+(?:\.[0-9]+)?\][ \t]+|wlb-firstboot:[ \t]+)?"
    r"WLB_FIRSTBOOT_PHASE=(?P<phase>[a-z0-9_]+)[ \t]+boot_id=(?P<boot>[0-9a-f-]+)"
)
VALID_PHASES: tuple[str, ...] = (
    "accounts_created",
    "firewall_phase1_locked",
    "hub_db_ready",
    "firewall_phase2_open",
    "done_written",
)


def parse_marker(line: str) -> tuple[str, str] | None:
    """Match one complete serial record; reject echoed/ambiguous/legacy markers."""
    if PHASE_PREFIX not in line:
        return None
    match = MARKER_RE.fullmatch(line.removesuffix("\n").removesuffix("\r"))
    if match is None or match["phase"] not in VALID_PHASES:
        raise QmpError("invalid or ambiguous phase marker")
    phase, boot = match["phase"], match["boot"]
    try:
        valid = str(UUID(boot)) == boot
    except ValueError:
        valid = False
    if not valid:
        raise QmpError("invalid boot_id")
    return phase, boot


def parse_crash_phases(raw: str) -> list[str]:
    """Parse unique known phases; an empty experiment is a configuration error."""
    phases = [p.strip() for p in raw.split(",") if p.strip()]
    unknown = [p for p in phases if p not in VALID_PHASES]
    if unknown:
        raise ValueError(f"nieznane fazy w WLB_CRASH_PHASES: {unknown}")
    if not phases or len(phases) != len(set(phases)):
        raise ValueError("phases must be nonempty and unique")
    if "done_written" in phases[:-1]:
        raise ValueError("done_written must be last: firstboot skips subsequent boots")
    return phases


def positive_seconds(raw: str) -> float:
    value = float(raw)
    if not math.isfinite(value) or value <= 0:
        raise ValueError("timeout must be finite and positive")
    return value


class QmpError(RuntimeError):
    """Missing or invalid experimental evidence, including QMP protocol errors."""


class QmpClient:
    """One outstanding command; replies correlated by id, shared absolute deadline."""

    def __init__(self, sock: socket.socket, deadline: float) -> None:
        self._sock = sock
        self._deadline = deadline
        self._buf = b""
        self._command_id = 0

    def _remaining(self) -> float:
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise QmpError("QMP deadline exceeded")
        return remaining

    @classmethod
    def connect(cls, path: str, timeout: float = 30.0) -> QmpClient:
        """Handshake within one finite timeout; close the socket on every failure."""
        timeout = positive_seconds(str(timeout))
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client = cls(sock, time.monotonic() + timeout)
        try:
            sock.settimeout(client._remaining())
            sock.connect(path)
            if not isinstance(client._read_json().get("QMP"), dict):
                raise QmpError("invalid QMP greeting")
            client.execute("qmp_capabilities")
            return client
        except BaseException:
            client.close()
            raise

    def _read_json(self) -> dict:
        while b"\n" not in self._buf:
            self._sock.settimeout(self._remaining())
            chunk = self._sock.recv(4096)
            if not chunk:
                raise QmpError("QMP socket closed before evidence was complete")
            self._buf += chunk
            if len(self._buf.split(b"\n", 1)[0]) > MAX_RECORD_BYTES:
                raise QmpError("QMP record too large")
        self._remaining()  # Buffered events cannot extend the deadline.
        line, self._buf = self._buf.split(b"\n", 1)
        try:
            msg = json.loads(line)
        except (ValueError, UnicodeError) as exc:
            raise QmpError("invalid QMP JSON") from exc
        if not isinstance(msg, dict):
            raise QmpError("QMP message must be an object")
        return msg

    def execute(self, command: str, *, require_reset: bool = False) -> dict:
        """Require the matching reply and, for reset, its host RESET event (either order)."""
        self._command_id += 1
        command_id = self._command_id
        self._sock.settimeout(self._remaining())
        self._sock.sendall((json.dumps({"execute": command, "id": command_id}) + "\r\n").encode())
        result: dict | None = None
        reset_seen = not require_reset
        while result is None or not reset_seen:
            msg = self._read_json()
            if "event" in msg:
                if require_reset and msg["event"] == "RESET":
                    data = msg.get("data", {})
                    if (
                        not isinstance(data, dict)
                        or data.get("guest") is not False
                        or data.get("reason") != "host-qmp-system-reset"
                    ):
                        raise QmpError("RESET was not caused by the host QMP command")
                    reset_seen = True
                continue
            if type(msg.get("id")) is not int or msg["id"] != command_id:
                raise QmpError("mismatched QMP response id")
            if "error" in msg:
                raise QmpError(f"QMP {command} błąd: {msg['error']}")
            if not isinstance(msg.get("return"), dict):
                raise QmpError("invalid QMP return")
            result = msg["return"]
        return result

    def system_reset(self) -> None:
        self.execute("system_reset", require_reset=True)

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self._sock.close()


def follow_lines(
    path: str, deadline: float, poll: float = 0.2, *, expected: SerialIdentity | None = None
) -> Iterator[str]:
    """Follow a single append-only log with bounded reads, lines and elapsed time."""
    poll = positive_seconds(str(poll))
    pos = 0
    pending = b""
    identity = expected
    while time.monotonic() < deadline:
        try:
            with open(path, "rb") as fh:
                stat = os.fstat(fh.fileno())
                current = (stat.st_dev, stat.st_ino)
                if identity is not None and (identity != current or stat.st_size < pos):
                    raise QmpError("serial log replaced or truncated")
                identity = current
                fh.seek(pos)
                data = fh.read(MAX_RECORD_BYTES)
                pos = fh.tell()
        except FileNotFoundError:
            if identity is not None:
                raise QmpError("serial log disappeared") from None
            data = b""
        if not data:
            time.sleep(min(poll, max(0, deadline - time.monotonic())))
            continue
        pending += data
        while b"\n" in pending:
            line, pending = pending.split(b"\n", 1)
            if len(line) > MAX_RECORD_BYTES:
                raise QmpError("serial line too large")
            if time.monotonic() >= deadline:
                return
            yield line.decode("utf-8", errors="replace")
        if len(pending) > MAX_RECORD_BYTES:
            raise QmpError("serial line too large")


def inject(lines: Iterable[str], phases: list[str], reset: Callable[[], None]) -> list[str]:
    """Confirm injections in distinct source boots; do not wait for final reboot/recovery."""
    pending = parse_crash_phases(",".join(phases))
    reset_boots: set[str] = set()
    for line in lines:
        marker = parse_marker(line)
        if marker is None:
            continue
        phase, boot = marker
        if boot in reset_boots or phase != pending[0]:
            continue
        reset()  # Must raise on missing reply/RESET evidence.
        print(f"qmp_fault: RESET confirmed after observed phase={phase} boot_id={boot}", flush=True)
        reset_boots.add(boot)
        pending.pop(0)
        if not pending:
            return []  # Do not request one more serial line after the last reset.
    return pending


def run(serial: str, qmp_socket: str, phases: list[str], timeout: float) -> int:
    """Exclusively create the log before the writer starts; confirm injections only."""
    try:
        phases = parse_crash_phases(",".join(phases))
        timeout = positive_seconds(str(timeout))
    except ValueError as exc:
        print(f"qmp_fault: {exc}", file=sys.stderr)
        return 2
    deadline = time.monotonic() + timeout

    def reset() -> None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise QmpError("experiment deadline exceeded")
        client = QmpClient.connect(qmp_socket, timeout=remaining)
        try:
            client.system_reset()
        finally:
            client.close()

    try:
        # Retain this descriptor throughout the experiment so an unlinked inode
        # cannot be reused while follow_lines validates the path's identity.
        with os.fdopen(os.open(serial, os.O_RDONLY | os.O_CREAT | os.O_EXCL, 0o600), "rb") as owned:
            stat = os.fstat(owned.fileno())
            expected: SerialIdentity = (stat.st_dev, stat.st_ino)
            print(f"qmp_fault: serial ready dev={expected[0]} ino={expected[1]}", flush=True)
            remaining = inject(follow_lines(serial, deadline, expected=expected), phases, reset)
            if remaining:
                # follow_lines follows temporary EOF; it ends only at deadline.
                raise QmpError(f"deadline reached; unreached phases: {remaining}")
    except FileExistsError:
        print("qmp_fault: serial path already exists; use a new path per experiment", file=sys.stderr)
        return 1
    except (OSError, QmpError) as exc:
        print(f"qmp_fault: {exc}", file=sys.stderr)
        return 1
    print("qmp_fault: all injections confirmed; reboot and recovery not verified", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QMP reset after an observed firstboot phase (#400)")
    parser.add_argument("--serial", default=os.environ.get("WLB_SERIAL_LOG", "build/test/serial.log"))
    parser.add_argument("--qmp-socket", default=os.environ.get("WLB_QMP_SOCKET", "build/test/qmp.sock"))
    parser.add_argument("--phases", default=os.environ.get("WLB_CRASH_PHASES", "accounts_created,hub_db_ready"))
    parser.add_argument("--timeout", default=os.environ.get("WLB_CRASH_TIMEOUT", "600"))
    args = parser.parse_args(argv)
    try:
        phases = parse_crash_phases(args.phases)
        timeout = positive_seconds(args.timeout)
    except ValueError as exc:
        print(f"qmp_fault: {exc}", file=sys.stderr)
        return 2
    return run(args.serial, args.qmp_socket, phases, timeout)


if __name__ == "__main__":
    sys.exit(main())
