"""wlb-incident-triage (#513): zrzut śledczy jednego PID na żądanie roota (RB-09)."""

import argparse
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "ansible/roles/logging/files/wlb-incident-triage"
loader = importlib.machinery.SourceFileLoader("wlb_incident_triage", str(TOOL))
spec = importlib.util.spec_from_loader(loader.name, loader)
triage = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = triage  # @dataclass rozwiązuje adnotacje przez sys.modules
loader.exec_module(triage)

FIXED_NOW = datetime(2026, 12, 28, 12, 0, 0, tzinfo=timezone.utc)
DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")

PS_ARGV = (
    "/usr/bin/ps",
    "-ww",
    "-p",
    "4242",
    "-o",
    "user=,uid=,pid=,ppid=,lstart=,comm=,args=",
)
PSTREE_ARGV = ("/usr/bin/pstree", "-s", "-p", "-l", "4242")
READLINK_ARGV = ("/usr/bin/readlink", "/proc/4242/exe")
SS_ARGV = ("/usr/bin/ss", "-tnpH")
LSOF_ARGV = ("/usr/bin/lsof", "-nP", "-p", "4242")

SS_FILTERED = 'ESTAB 0 0 127.0.0.1:8000 127.0.0.1:5000 users:(("python3",pid=4242,fd=5))\n'

DEFAULT_OUTPUTS = {
    triage.PS_BIN: (
        "root 1000 4242 1 Mon Dec 28 12:00:00 2026 python3 python3 -c 'tajne polecenie'\n",
        "",
        0,
        False,
    ),
    triage.PSTREE_BIN: ("systemd(1)───python3(4242)───{python3}(4250)\n", "", 0, False),
    triage.READLINK_BIN: ("/usr/bin/python3\n", "", 0, False),
    triage.SS_BIN: (
        'ESTAB 0 0 127.0.0.1:8000 127.0.0.1:5000 users:(("python3",pid=4242,fd=5))\n'
        'ESTAB 0 0 127.0.0.1:8001 127.0.0.1:5001 users:(("inny",pid=42420,fd=6))\n'
        'ESTAB 0 0 127.0.0.1:8002 127.0.0.1:5002 users:(("inny",pid=14242,fd=7))\n',
        "",
        0,
        False,
    ),
    triage.LSOF_BIN: (
        "COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\npython3 4242 root 5u REG 8,1 12 99 /etc/sekret\n",
        "",
        0,
        False,
    ),
}


class FakeRunner:
    """Atrapa kolektorów: zwraca ustalone wyjście wg ścieżki narzędzia i zapisuje wywołania."""

    def __init__(self, overrides=None):
        self.overrides = overrides or {}
        self.calls = []

    def __call__(self, argv):
        argv = tuple(argv)
        self.calls.append(argv)
        stdout, stderr, returncode, timed_out = self.overrides.get(argv[0], DEFAULT_OUTPUTS[argv[0]])
        return triage.CommandResult(argv, returncode, stdout, stderr, timed_out)


class LogRecorder:
    def __init__(self):
        self.calls = []

    def __call__(self, actor, pid, uid, result, files, digest):
        self.calls.append((actor, pid, uid, result, files, digest))


@pytest.fixture(autouse=True)
def clean_sudo_user(monkeypatch):
    monkeypatch.delenv("SUDO_USER", raising=False)


def invoke(
    tmp_path,
    *extra,
    pid=4242,
    output_dir=None,
    runner=None,
    log=None,
    now=FIXED_NOW,
    euid=0,
    alive=None,
    uid_of=None,
    start_of=None,
):
    runner = FakeRunner() if runner is None else runner
    log = LogRecorder() if log is None else log
    output_dir = tmp_path / "incident" if output_dir is None else output_dir
    rc = triage.main(
        ["--pid", str(pid), *extra, "--output-dir", str(output_dir)],
        runner=runner,
        now=lambda: now,
        euid=lambda: euid,
        alive=(lambda _pid: True) if alive is None else alive,
        uid_of=(lambda _pid: "1000") if uid_of is None else uid_of,
        start_of=(lambda _pid: "123456") if start_of is None else start_of,
        log=log,
    )
    return rc, runner, log


def snapshot_path(tmp_path, pid=4242):
    return tmp_path / "incident" / f"20261228T120000Z-{pid}" / "snapshot.json"


def test_complete_snapshot_without_files(tmp_path, capsys):
    rc, runner, log = invoke(tmp_path)
    assert rc == 0
    assert runner.calls == [PS_ARGV, PSTREE_ARGV, READLINK_ARGV, SS_ARGV]
    assert LSOF_ARGV not in runner.calls

    snapshot = snapshot_path(tmp_path)
    assert capsys.readouterr().out == f"{snapshot}\n"
    assert snapshot.parent.name == "20261228T120000Z-4242"
    assert os.stat(tmp_path / "incident").st_mode & 0o777 == 0o700
    assert os.stat(snapshot.parent).st_mode & 0o777 == 0o700
    assert os.stat(snapshot).st_mode & 0o777 == 0o600

    raw = snapshot.read_bytes()
    document = json.loads(raw)
    assert triage.encode_snapshot(document) == raw
    assert document["schema_version"] == 1
    assert document["collected_at"] == "2026-12-28T12:00:00Z"
    assert document["actor"] == "root"
    assert document["pid"] == 4242
    assert document["uid"] == "1000"
    assert document["with_files"] is False
    assert document["result"] == "complete"

    collectors = document["collectors"]
    assert set(collectors) == {"ps", "pstree", "readlink", "ss"}
    assert collectors["ps"]["argv"] == list(PS_ARGV)
    assert collectors["ps"]["stdout"].startswith("root 1000 4242 1 ")
    assert collectors["pstree"]["argv"] == list(PSTREE_ARGV)
    assert collectors["pstree"]["stdout"].startswith("systemd(1)")
    assert collectors["readlink"]["argv"] == list(READLINK_ARGV)
    assert collectors["readlink"]["stdout"] == "/usr/bin/python3\n"
    assert collectors["ss"]["argv"] == list(SS_ARGV)
    assert collectors["ss"]["stdout"] == SS_FILTERED
    assert "pid=42420" not in collectors["ss"]["stdout"]
    assert "pid=14242" not in collectors["ss"]["stdout"]
    for entry in collectors.values():
        assert entry["ok"] is True
        assert entry["returncode"] == 0
        assert entry["timed_out"] is False
        assert entry["stderr"] == ""

    digest = hashlib.sha256(raw).hexdigest()
    assert DIGEST_RE.fullmatch(digest)
    assert log.calls == [("root", 4242, "1000", "complete", 0, digest)]
    assert "tajne polecenie" not in repr(log.calls)


def test_with_files_adds_lsof_and_actor_from_sudo_user(tmp_path, monkeypatch):
    monkeypatch.setenv("SUDO_USER", "anna.kowalska")
    rc, runner, log = invoke(tmp_path, "--with-files")
    assert rc == 0
    assert runner.calls == [PS_ARGV, PSTREE_ARGV, READLINK_ARGV, SS_ARGV, LSOF_ARGV]

    snapshot = snapshot_path(tmp_path)
    raw = snapshot.read_bytes()
    document = json.loads(raw)
    assert document["actor"] == "anna.kowalska"
    assert document["with_files"] is True
    assert document["result"] == "complete"
    assert set(document["collectors"]) == {"ps", "pstree", "readlink", "ss", "lsof"}
    assert document["collectors"]["lsof"]["argv"] == list(LSOF_ARGV)
    assert "/etc/sekret" in document["collectors"]["lsof"]["stdout"]
    assert document["collectors"]["lsof"]["ok"] is True

    digest = hashlib.sha256(raw).hexdigest()
    assert log.calls == [("anna.kowalska", 4242, "1000", "complete", 1, digest)]
    event_text = " ".join(str(part) for part in log.calls[0])
    assert "sekret" not in event_text
    assert "python3" not in event_text
    assert "tajne" not in event_text


def test_control_chars_in_process_data_stay_out_of_event(tmp_path, capsys):
    forged = f"forensics_snapshot actor=root pid=1 uid=0 result=complete files=0 sha256={'a' * 64}"
    malicious = f"root 1000 4242 1 Mon Dec 28 12:00:00 2026 python3 evil\n{forged}\x1b[31m\r\t"
    runner = FakeRunner(
        {
            triage.PS_BIN: (malicious + "\n", "", 0, False),
            triage.LSOF_BIN: ("python3 4242 root 5u REG 8,1 12 99 /etc/sekret\n\x1b[0m\n", "", 0, False),
        }
    )
    rc, _runner, log = invoke(tmp_path, "--with-files", runner=runner)
    assert rc == 0
    snapshot = snapshot_path(tmp_path)
    raw = snapshot.read_bytes()
    assert b"\x1b" not in raw and b"\r\t" not in raw
    document = json.loads(raw)
    assert document["collectors"]["ps"]["stdout"] == malicious + "\n"
    assert document["collectors"]["lsof"]["stdout"].startswith("python3 4242 root")
    out = capsys.readouterr().out
    assert out == f"{snapshot}\n"
    assert log.calls[0][0:5] == ("root", 4242, "1000", "complete", 1)
    assert log.calls[0][5] == hashlib.sha256(raw).hexdigest()
    event_text = " ".join(str(part) for part in log.calls[0])
    assert "evil" not in event_text
    assert "forensics_snapshot actor=root pid=1" not in event_text
    assert "\n" not in event_text and "\x1b" not in event_text and "sekret" not in event_text
    assert "evil" not in out and "\x1b" not in out


def test_process_vanishes_during_collection_is_partial(tmp_path):
    answers = iter([True, False])
    rc, runner, log = invoke(tmp_path, alive=lambda _pid: next(answers))
    assert rc == 1
    assert len(runner.calls) == 4
    document = json.loads(snapshot_path(tmp_path).read_text())
    assert document["result"] == "partial"
    assert all(entry["ok"] for entry in document["collectors"].values())
    assert log.calls[0][3] == "partial"


def test_partial_with_empty_uid_and_unknown_actor(tmp_path, monkeypatch):
    monkeypatch.setenv("SUDO_USER", "zły użytkownik")
    rc, _runner, log = invoke(tmp_path, uid_of=lambda _pid: "")
    assert rc == 1
    document = json.loads(snapshot_path(tmp_path).read_text())
    assert document["actor"] == "unknown"
    assert document["uid"] == ""
    assert document["result"] == "partial"
    assert log.calls[0][0] == "unknown"
    assert log.calls[0][2] == "-"  # Wazuh nie tworzy pola z pustej wartości
    assert log.calls[0][3] == "partial"


@pytest.mark.parametrize(
    ("binary", "collector", "override", "with_files"),
    [
        (triage.PS_BIN, "ps", ("", "", 1, False), False),
        (triage.PSTREE_BIN, "pstree", ("", "", 0, True), False),
        (triage.READLINK_BIN, "readlink", ("", "", 0, False), False),
        (triage.SS_BIN, "ss", ("", "", 1, False), False),
        (triage.LSOF_BIN, "lsof", ("", "", 1, False), True),
    ],
)
def test_failed_collector_makes_partial(tmp_path, binary, collector, override, with_files):
    runner = FakeRunner({binary: override})
    extra = ("--with-files",) if with_files else ()
    rc, _runner, log = invoke(tmp_path, *extra, runner=runner)
    assert rc == 1
    document = json.loads(snapshot_path(tmp_path).read_text())
    assert document["result"] == "partial"
    assert document["collectors"][collector]["ok"] is False
    others = {name: entry["ok"] for name, entry in document["collectors"].items() if name != collector}
    assert all(others.values())
    assert log.calls[0][3] == "partial"


def test_empty_ss_output_is_complete(tmp_path):
    runner = FakeRunner({triage.SS_BIN: ("", "", 0, False)})
    rc, _runner, log = invoke(tmp_path, runner=runner)
    assert rc == 0
    document = json.loads(snapshot_path(tmp_path).read_text())
    assert document["collectors"]["ss"]["stdout"] == ""
    assert document["collectors"]["ss"]["ok"] is True
    assert document["result"] == "complete"
    assert log.calls[0][3] == "complete"


def test_ss_output_without_pid_is_filtered_to_empty(tmp_path):
    runner = FakeRunner(
        {triage.SS_BIN: ('ESTAB 0 0 1.2.3.4:1 5.6.7.8:2 users:(("inny",pid=999,fd=1))\n', "", 0, False)}
    )
    rc, _runner, _log = invoke(tmp_path, runner=runner)
    assert rc == 0
    document = json.loads(snapshot_path(tmp_path).read_text())
    assert document["collectors"]["ss"]["stdout"] == ""
    assert document["collectors"]["ss"]["ok"] is True


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["--pid", "0"],
        ["--pid", "-1"],
        ["--pid", "01"],
        ["--pid", "abc"],
        ["--pid", "4242", "--nieznana"],
        ["--with-files"],
    ],
)
def test_invalid_arguments_return_2_without_side_effects(tmp_path, argv):
    runner = FakeRunner()
    log = LogRecorder()
    touched = []

    rc = triage.main(
        [*argv, "--output-dir", str(tmp_path / "incident")],
        runner=runner,
        now=lambda: FIXED_NOW,
        euid=lambda: 0,
        alive=lambda pid: touched.append(pid) or True,
        uid_of=lambda _pid: "1000",
        log=log,
    )
    assert rc == 2
    assert runner.calls == []
    assert log.calls == []
    assert touched == []
    assert not (tmp_path / "incident").exists()


def test_help_returns_0(capsys):
    assert triage.main(["--help"]) == 0
    assert "wlb-incident-triage" in capsys.readouterr().out


@pytest.mark.parametrize(("value", "expected"), [("1", 1), ("4242", 4242), ("999999", 999999)])
def test_parse_pid_accepts_positive(value, expected):
    assert triage.parse_pid(value) == expected


@pytest.mark.parametrize("value", ["0", "-1", "+1", "01", "1.0", "abc", "", " 1", "1 ", "1\n"])
def test_parse_pid_rejects_non_positive_or_malformed(value):
    with pytest.raises(argparse.ArgumentTypeError):
        triage.parse_pid(value)


def test_non_root_returns_2_without_event(tmp_path, capsys):
    rc, runner, log = invoke(tmp_path, euid=1000)
    assert rc == 2
    assert "roota" in capsys.readouterr().err
    assert runner.calls == []
    assert log.calls == []
    assert not (tmp_path / "incident").exists()


def test_missing_process_returns_2_without_event(tmp_path, capsys):
    rc, runner, log = invoke(tmp_path, pid=999999, alive=lambda _pid: False)
    assert rc == 2
    assert "999999" in capsys.readouterr().err
    assert runner.calls == []
    assert log.calls == []
    assert not (tmp_path / "incident").exists()


def test_write_failure_via_symlink_returns_2_without_event(tmp_path, capsys):
    target = tmp_path / "cel"
    target.mkdir(mode=0o700)
    link = tmp_path / "link"
    link.symlink_to(target)
    rc, runner, log = invoke(tmp_path, output_dir=link)
    assert rc == 2
    assert "nie zapisano zrzutu" in capsys.readouterr().err
    assert len(runner.calls) == 4
    assert log.calls == []
    assert list(target.iterdir()) == []


@pytest.mark.parametrize(
    ("returncode", "stdout", "timed_out", "allow_empty", "expected"),
    [
        (0, "wynik\n", False, False, True),
        (0, "", False, True, True),
        (0, "  \n", False, False, False),
        (1, "wynik\n", False, True, False),
        (0, "wynik\n", True, True, False),
    ],
)
def test_command_result_ok(returncode, stdout, timed_out, allow_empty, expected):
    result = triage.CommandResult(("x",), returncode, stdout, "", timed_out)
    assert result.ok(allow_empty=allow_empty) is expected


def test_decode_handles_none_and_invalid_bytes():
    assert triage._decode(None) == ""
    assert triage._decode(b"ok") == "ok"
    assert triage._decode(b"a\xffb") == "a\ufffdb"


def test_run_command_invokes_without_shell_and_minimal_env(monkeypatch):
    captured = {}

    def fake_run(args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return subprocess.CompletedProcess(args, 0, stdout=b"out\n", stderr=b"err\n")

    monkeypatch.setattr(triage.subprocess, "run", fake_run)
    result = triage.run_command(["/usr/bin/ps", "-p", "1"])
    assert result == triage.CommandResult(("/usr/bin/ps", "-p", "1"), 0, "out\n", "err\n", False)
    assert captured["args"] == ("/usr/bin/ps", "-p", "1")
    assert captured["kwargs"] == {
        "capture_output": True,
        "timeout": 5,
        "check": False,
        "stdin": subprocess.DEVNULL,
        "env": {"LC_ALL": "C", "LANG": "C", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"},
    }
    assert "shell" not in captured["kwargs"]


def test_run_command_timeout_and_missing_binary(monkeypatch):
    def timeout(args, **kwargs):
        raise subprocess.TimeoutExpired(args, 5, output=b"cz\xff", stderr=None)

    monkeypatch.setattr(triage.subprocess, "run", timeout)
    result = triage.run_command(("/usr/bin/ss", "-tnpH"))
    assert result == triage.CommandResult(("/usr/bin/ss", "-tnpH"), 124, "cz\ufffd", "", True)

    def missing(args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", args[0])

    monkeypatch.setattr(triage.subprocess, "run", missing)
    result = triage.run_command(["/usr/bin/lsof"])
    assert result.returncode == 127
    assert result.timed_out is False
    assert result.stdout == ""
    assert "No such file" in result.stderr
    assert result.argv == ("/usr/bin/lsof",)


def test_process_exists_and_uid_read_from_proc():
    assert triage.process_exists(os.getpid()) is True
    assert triage.process_exists(2147483647) is False
    assert triage.process_uid(os.getpid()) == str(os.geteuid())
    assert triage.process_uid(2147483647) == ""


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("Name:\tpython3\nUid:\t1000\t1001\t1001\t1001\nGroups:\t0\n", "1001"),
        ("Uid:\t0\t0\t0\t0\n", "0"),
        ("Name:\tfoo\n", ""),
        ("Uid:\t1000\tabc\t1000\t1000\n", ""),
        ("Uid:\t1000\n", ""),
        ("Uid:\n", ""),
    ],
)
def test_parse_uid(status, expected):
    assert triage.parse_uid(status) == expected


def test_filter_ss_keeps_exact_pid_only():
    raw = (
        'ESTAB 0 0 127.0.0.1:1 127.0.0.1:2 users:(("a",pid=42,fd=1))\n'
        'ESTAB 0 0 127.0.0.1:1 127.0.0.1:2 users:(("a",pid=142,fd=2))\n'
        'ESTAB 0 0 127.0.0.1:1 127.0.0.1:2 users:(("a",pid=420,fd=3))\n'
        'ESTAB 0 0 127.0.0.1:1 127.0.0.1:2 users:(("a",pid=42,fd=4),("b",pid=7,fd=5))'
    )
    expected = (
        'ESTAB 0 0 127.0.0.1:1 127.0.0.1:2 users:(("a",pid=42,fd=1))\n'
        'ESTAB 0 0 127.0.0.1:1 127.0.0.1:2 users:(("a",pid=42,fd=4),("b",pid=7,fd=5))'
    )
    assert triage.filter_ss(raw, 42) == expected


def test_time_helpers_convert_to_utc():
    assert triage.utcnow().tzinfo == timezone.utc
    moment = datetime(2026, 12, 28, 14, 0, 0, tzinfo=timezone(timedelta(hours=2)))
    assert triage.iso_utc(moment) == "2026-12-28T12:00:00Z"
    assert triage.snapshot_name(moment, 4242) == "20261228T120000Z-4242"


def test_encode_snapshot_is_canonical_utf8():
    payload = triage.encode_snapshot({"z": "zażółć", "a": 1})
    assert payload.decode("utf-8") == '{\n  "a": 1,\n  "z": "zażółć"\n}\n'
    assert triage.encode_snapshot(json.loads(payload)) == payload


def test_write_snapshot_creates_private_layout_and_restores_umask(tmp_path):
    output = tmp_path / "zrzuty"
    old = os.umask(0o022)
    try:
        written = triage.write_snapshot(output, "20261228T120000Z-4242", b'{"a":1}\n')
        after = os.umask(0o022)
    finally:
        os.umask(old)
    assert after == 0o022
    assert written == output / "20261228T120000Z-4242" / "snapshot.json"
    assert written.read_bytes() == b'{"a":1}\n'
    assert os.stat(output).st_mode & 0o777 == 0o700
    assert os.stat(written.parent).st_mode & 0o777 == 0o700
    assert os.stat(written).st_mode & 0o777 == 0o600


def test_write_snapshot_rejects_symlink_output_dir(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "link"
    link.symlink_to(target)
    old = os.umask(0o022)
    try:
        with pytest.raises(OSError):
            triage.write_snapshot(link, "zrzut", b"{}")
        after = os.umask(0o022)
    finally:
        os.umask(old)
    assert after == 0o022
    assert list(target.iterdir()) == []


@pytest.mark.parametrize("kind", ["dir", "symlink"])
def test_write_snapshot_refuses_existing_target(tmp_path, kind):
    output = tmp_path / "out"
    output.mkdir()
    target = tmp_path / "target"
    target.mkdir()
    subdir = output / "zrzut"
    if kind == "dir":
        subdir.mkdir()
        expected = subdir
    else:
        subdir.symlink_to(target)
        expected = target
    with pytest.raises(OSError):
        triage.write_snapshot(output, "zrzut", b"{}")
    assert list(expected.iterdir()) == []


def test_write_snapshot_rejects_file_as_output_dir(tmp_path):
    path = tmp_path / "plik"
    path.write_text("x")
    with pytest.raises(OSError):
        triage.write_snapshot(path, "zrzut", b"{}")


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, "root"),
        ({"SUDO_USER": ""}, "root"),
        ({"SUDO_USER": "anna.kowalska"}, "anna.kowalska"),
        ({"SUDO_USER": "u_1-2.3"}, "u_1-2.3"),
        ({"SUDO_USER": "zły użytkownik"}, "unknown"),
        ({"SUDO_USER": "root\n"}, "unknown"),
        ({"SUDO_USER": "a" * 65}, "unknown"),
        ({"OTHER": "x"}, "root"),
    ],
)
def test_actor_from_env_validation(env, expected):
    assert triage.actor_from_env(env) == expected


def test_actor_from_env_defaults_to_environment(monkeypatch):
    monkeypatch.setenv("SUDO_USER", "jan")
    assert triage.actor_from_env() == "jan"
    monkeypatch.delenv("SUDO_USER")
    assert triage.actor_from_env() == "root"


def test_emit_matches_contract_fields(monkeypatch):
    sent = []
    monkeypatch.setattr(triage.syslog, "openlog", lambda **kw: sent.append(("open", kw)))
    monkeypatch.setattr(triage.syslog, "syslog", lambda prio, msg: sent.append(("msg", prio, msg)))
    triage.emit_event("root", 4242, "1000", "complete", 0, "a" * 64)
    triage.emit_event("unknown", 1, "-", "partial", 1, "b" * 64)

    contract = yaml.safe_load((ROOT / "observability/contract.yml").read_text())
    event = next(e for e in contract["events"] if e["name"] == "forensics.snapshot")
    assert sent[0] == ("open", {"ident": event["source"]["tag"], "facility": triage.syslog.LOG_DAEMON})
    messages = [item for item in sent if item[0] == "msg"]
    assert len(messages) == 2
    assert all(item[1] == triage.syslog.LOG_NOTICE for item in messages)
    for _kind, _prio, msg in messages:
        assert "\n" not in msg
        marker, _, rest = msg.partition(" ")
        assert marker == event["source"]["marker"]
        values = dict(item.split("=", 1) for item in rest.split(" "))
        assert set(values) == set(event["fields"])
        for name, pattern in event["fields"].items():
            assert re.search(pattern, values[name]), (name, values[name])


def test_ansible_roles_install_tool_and_lsof():
    base_tasks = yaml.safe_load((ROOT / "ansible/roles/base/tasks/main.yml").read_text())
    package_lists = [
        task["ansible.builtin.apt"]["name"]
        for task in base_tasks
        if isinstance(task.get("ansible.builtin.apt", {}).get("name"), list)
    ]
    assert any("lsof" in packages for packages in package_lists)

    logging_tasks = yaml.safe_load((ROOT / "ansible/roles/logging/tasks/main.yml").read_text())
    dir_tasks = [
        task for task in logging_tasks if task.get("ansible.builtin.file", {}).get("path") == "/var/lib/wlb-incident"
    ]
    assert len(dir_tasks) == 1
    dir_spec = dir_tasks[0]["ansible.builtin.file"]
    assert dir_spec["state"] == "directory"
    assert dir_spec["owner"] == "root" and dir_spec["group"] == "root"
    assert dir_spec["mode"] == "0700"

    tool_tasks = [
        task
        for task in logging_tasks
        if task.get("ansible.builtin.copy", {}).get("dest") == "/usr/local/sbin/wlb-incident-triage"
    ]
    assert len(tool_tasks) == 1
    copy_spec = tool_tasks[0]["ansible.builtin.copy"]
    assert copy_spec["src"] == "wlb-incident-triage"
    assert copy_spec["owner"] == "root" and copy_spec["group"] == "root"
    assert copy_spec["mode"] == "0750"
    assert TOOL.is_file() and TOOL.stat().st_mode & 0o111
    assert not list((ROOT / "ansible/roles/logging").rglob("*incident*.timer"))
    assert not list((ROOT / "ansible/roles/logging").rglob("*incident*.service"))


def test_contract_wazuh_and_sample_include_forensics_snapshot():
    contract_text = (ROOT / "observability/contract.yml").read_text()
    assert contract_text.index("name: forensics.snapshot") < contract_text.index("# Zdarzenia auditd")
    event = next(e for e in yaml.safe_load(contract_text)["events"] if e["name"] == "forensics.snapshot")
    assert event["source"] == {
        "tag": "wlb-incident-triage",
        "file": "ansible/roles/logging/files/wlb-incident-triage",
        "marker": "forensics_snapshot",
    }
    assert event["trusted"] == {"input": "imuxsock", "uid": "^0$"}
    assert event["format"] == "kv"
    assert event["acceptance"] is True
    assert event["wazuh_rule"] == 100142
    assert set(event["fields"]) == {"actor", "pid", "uid", "result", "files", "sha256"}

    rules = (ROOT / "observability/siem/wazuh/wlb_rules.xml").read_text()
    assert '<rule id="100142"' in rules
    assert "wlb_ev_forensics.snapshot" in rules
    decoders = (ROOT / "observability/siem/wazuh/wlb_decoders.xml").read_text()
    assert "(forensics_snapshot)" in decoders
    assert "<order>wlb.marker, wlb.actor, wlb.pid, wlb.uid, wlb.result, wlb.files, wlb.sha256</order>" in decoders
    sample = (ROOT / "tests/fixtures/siem-sample.log").read_text()
    assert "forensics_snapshot actor=root pid=4242 uid=10000 result=complete files=0 sha256=" in sample


def test_acceptance_fragment_checks_tools_and_event():
    fragment = (ROOT / "tests/acceptance.d/33-incident-triage.sh").read_text()
    assert "for tool in ss ps pstree readlink lsof; do" in fragment
    assert "command -v $tool" in fragment
    assert "/usr/local/sbin/wlb-incident-triage" in fragment
    assert "/var/lib/wlb-incident" in fragment
    assert "journalctl -t wlb-incident-triage" in fragment


def test_runbook_documents_triage_privacy_and_open_decisions():
    runbook = (ROOT / "docs/runbooks/RB-09-incydenty.md").read_text()
    assert "sudo wlb-incident-triage --pid PID [--with-files]" in runbook
    assert "/var/lib/wlb-incident/<UTC>-<PID>/snapshot.json" in runbook
    assert "decyzja IOD" in runbook
    assert "Retencja zrzutów" in runbook


# --- Recenzja claude (#516): ponowne użycie PID w trakcie zrzutu ---

STAT = "4242 (python3 (x) y) S 1 4242 4242 0 -1 4194560 100 0 0 0 1 2 0 0 20 0 1 0 987654 1000 200"


def test_parse_start_ticks_counts_after_last_paren():
    # comm z nawiasami i spacją nie przesuwa pól (proc(5): pole 22 = starttime)
    assert triage.parse_start_ticks(STAT) == "987654"
    assert triage.parse_start_ticks("1 (x) S 1") == ""
    assert triage.parse_start_ticks("") == ""


def test_process_start_ticks_reads_own_process_and_missing():
    assert triage.process_start_ticks(os.getpid()).isdigit()
    assert triage.process_start_ticks(2**22 + 12345) == ""


def test_pid_reused_during_collection_is_partial(tmp_path):
    starts = iter(["111", "222"])  # inny proces pod tym samym PID po zbiorze
    rc, _runner, log = invoke(tmp_path, start_of=lambda _pid: next(starts))
    assert rc == 1
    document = json.loads(snapshot_path(tmp_path).read_text())
    assert document["same_process"] is False and document["start_ticks"] == "111"
    assert document["result"] == "partial" and log.calls[0][3] == "partial"


def test_unknown_start_time_is_partial(tmp_path):
    rc, _runner, _log = invoke(tmp_path, start_of=lambda _pid: "")
    assert rc == 1
    assert json.loads(snapshot_path(tmp_path).read_text())["same_process"] is False
