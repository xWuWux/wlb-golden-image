"""wlb-audit-resume (IMG-007, #32, #513): wznowienie zapisu auditd po SUSPEND tylko przy miejscu."""

import importlib.machinery
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
ROLE = ROOT / "ansible/roles/audit"
loader = importlib.machinery.SourceFileLoader("wlb_audit_resume", str(ROLE / "files/wlb-audit-resume"))
spec = importlib.util.spec_from_loader(loader.name, loader)
resume = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = resume  # @dataclass rozwiązuje adnotacje przez sys.modules
loader.exec_module(resume)

# Formaty write_logging_state potwierdzone w binariach auditd (strings): 3.1.2-2.1build1 i
# 3.1.2-2.1ubuntu0.1 (Ubuntu 24.04 — obraz WLB) oraz 4.1.2-1ubuntu0.1 (Ubuntu 26.04: „= ... MiB").
STATE = """audit version = 3.1.2
current time = 12/28/26 12:00:00
process priority = -4
writing to logs = yes
current log size = 2048 KB
max log size = 51200 KB
logs detected last rotate/shift = 0
space left on partition = {space}
Logging partition free space {free} MB
space_left setting 2560 MB
admin_space_left setting {admin} MB
logging suspended = {suspended}
file system space action performed = no
admin space action performed = no
disk error detected = no
"""


STATE_V4 = """audit version = 4.1.2
writing to logs = yes
Logging partition free space = {free} MiB
space_left setting = 2560 MiB
admin_space_left setting = {admin} MiB
logging suspended = {suspended}
"""


def state(suspended="yes", free=2000, admin=1024, space="no"):
    return STATE.format(suspended=suspended, free=free, admin=admin, space=space)


def parsed(suspended="yes", free=2000, admin=1024):
    return resume.AuditState(suspended == "yes", free, admin)


class Recorder:
    def __init__(self):
        self.events = []
        self.commands = []

    def log(self, result, free, threshold, reason):
        self.events.append((result, free, threshold, reason))

    def run(self, argv):
        self.commands.append(list(argv))


def test_parse_state_reads_suspension_and_space():
    parsed = resume.parse_state(state(suspended="yes", free=123, admin=45))
    assert parsed == resume.AuditState(suspended=True, free_mb=123, admin_space_left_mb=45)
    assert resume.parse_state(state(suspended="no")).suspended is False


def test_parse_state_auditd4_format():
    text = STATE_V4.format(suspended="yes", free=321, admin=12)
    assert resume.parse_state(text) == resume.AuditState(True, 321, 12)


def test_parse_state_without_logging_fields_is_error():
    # auditd bez zapisu do pliku (write_logs=no) nie wypisuje pól miejsca — nie zgadujemy stanu.
    with pytest.raises(resume.ResumeError) as error:
        resume.parse_state("audit version = 3.1.2\nwriting to logs = no\n")
    assert error.value.code == "state_incomplete"


@pytest.mark.parametrize(("admin", "expected"), [(1024, 1536), (0, 1), (1, 2), (3, 5), (3072, 3584), (5120, 5632)])
def test_threshold_has_margin_and_minimum(admin, expected):
    assert resume.resume_threshold_mb(resume.AuditState(True, 0, admin)) == expected


def test_not_suspended_does_nothing_and_logs_nothing():
    rec = Recorder()
    assert resume.run_once(fetch_state=lambda: parsed(suspended="no"), run=rec.run, log=rec.log) == 0
    assert rec.commands == [] and rec.events == []


def sequence(*states):
    """fetch_state zwracający kolejne stany (ostatni powtarzany); wyjątek w liście = rzucany."""
    items = list(states)

    def fetch():
        item = items.pop(0) if len(items) > 1 else items[0]
        if isinstance(item, Exception):
            raise item
        return item

    return fetch


def test_suspended_with_space_sends_resume_and_reports_after_verification():
    rec = Recorder()
    fetch = sequence(parsed(free=2000, admin=1024), parsed(suspended="no", free=2000, admin=1024))
    rc = resume.run_once(fetch_state=fetch, run=rec.run, auditctl="/x/auditctl", log=rec.log)
    assert rc == 0
    assert rec.commands == [["/x/auditctl", "--signal", "resume"]]
    assert rec.events == [("resumed", 2000, 1536, "space_available")]


def test_resume_not_confirmed_is_failure_not_false_resumed():
    # recenzja opencode #514 P2: rc 0 auditctl to tylko wysłany sygnał — bez suspended=no nie ma „resumed"
    rec = Recorder()
    rc = resume.run_once(fetch_state=lambda: parsed(free=2000, admin=1024), run=rec.run, log=rec.log)
    assert rc == 1
    assert rec.events == [("failed", 2000, 1536, "resume_unverified")]


def test_resume_verification_tolerates_transient_state_error():
    rec = Recorder()
    fetch = sequence(parsed(), resume.ResumeError("state_timeout"), parsed(suspended="no", free=1900))
    assert resume.run_once(fetch_state=fetch, run=rec.run, log=rec.log) == 0
    assert rec.events == [("resumed", 1900, 1536, "space_available")]


def test_suspended_below_threshold_waits_loudly_without_signal():
    rec = Recorder()
    assert resume.run_once(fetch_state=lambda: parsed(free=1535, admin=1024), run=rec.run, log=rec.log) == 0
    assert rec.commands == []
    assert rec.events == [("waiting", 1535, 1536, "low_space")]


def test_resume_signal_failure_is_reported():
    rec = Recorder()

    def failing(argv):
        raise resume.ResumeError("auditctl_failed")

    assert resume.run_once(fetch_state=lambda: parsed(), run=failing, log=rec.log) == 1
    assert rec.events == [("failed", 2000, 1536, "resume_signal_failed")]


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (resume.ResumeError("state_timeout"), "state_timeout"),
        (resume.ResumeError("state_incomplete"), "state_incomplete"),
        (OSError("brak"), "state_unavailable"),
        (subprocess.TimeoutExpired("auditctl", 10), "state_unavailable"),
    ],
)
def test_state_failure_is_reported(error, reason):
    rec = Recorder()

    def fetch():
        raise error

    assert resume.run_once(fetch_state=fetch, run=rec.run, log=rec.log) == 1
    assert rec.events == [("failed", None, None, reason)] and rec.commands == []


def test_request_state_waits_for_fresh_complete_report(tmp_path):
    state_file = tmp_path / "auditd.state"
    state_file.write_text("stary raport\n")
    old = state_file.stat().st_mtime_ns
    calls, sleeps = [], []

    def run(argv):
        calls.append(list(argv))

    def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 1:  # auditd w trakcie zapisu (fopen/fprintf) — raport niepełny
            state_file.write_text("audit version = 3.1.2\nwriting to logs = yes\n")
            os.utime(state_file, ns=(old + 10**9, old + 10**9))
        if len(sleeps) == 3:  # zapis dokończony
            state_file.write_text(state())
            os.utime(state_file, ns=(old + 2 * 10**9, old + 2 * 10**9))

    result = resume.request_state([state_file], "/x/auditctl", run=run, sleep=sleep)
    assert calls == [["/x/auditctl", "--signal", "state"]]
    assert result == parsed()
    assert len(sleeps) == 3


def test_request_state_picks_file_that_changed_auditd4_path(tmp_path):
    v3, v4 = tmp_path / "auditd.state", tmp_path / "audit" / "auditd.state"
    v4.parent.mkdir()
    v3.write_text(state(suspended="no"))  # stary raport 3.x — bez zmiany mtime, ignorowany

    def run(argv):
        v4.write_text(STATE_V4.format(suspended="yes", free=10, admin=5))

    assert resume.request_state([v3, v4], "/x/auditctl", run=run, sleep=lambda s: None) == parsed("yes", 10, 5)


def test_request_state_timeout_and_incomplete(tmp_path):
    state_file = tmp_path / "auditd.state"
    with pytest.raises(resume.ResumeError) as error:
        resume.request_state([state_file], "/x/auditctl", run=lambda argv: None, wait_seconds=0.3, sleep=lambda s: None)
    assert error.value.code == "state_timeout"

    def run_partial(argv):
        state_file.write_text("writing to logs = no\n")

    with pytest.raises(resume.ResumeError) as error:
        resume.request_state([state_file], "/x/auditctl", run=run_partial, wait_seconds=0.3, sleep=lambda s: None)
    assert error.value.code == "state_incomplete"


def test_default_state_files_cover_auditd3_and_auditd4():
    assert set(resume.STATE_FILES) == {Path("/var/run/auditd.state"), Path("/run/audit/auditd.state")}


def test_run_raises_on_nonzero_exit(monkeypatch):
    monkeypatch.setattr(resume.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1))
    with pytest.raises(resume.ResumeError):
        resume._run(["/x/auditctl", "--signal", "state"])
    monkeypatch.setattr(resume.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0))
    resume._run(["/x/auditctl", "--signal", "state"])


def test_emit_matches_contract_fields(monkeypatch):
    sent = []
    monkeypatch.setattr(resume.syslog, "openlog", lambda **kw: sent.append(("open", kw["ident"])))
    monkeypatch.setattr(resume.syslog, "syslog", lambda prio, msg: sent.append(("msg", msg)))
    resume.emit("failed", None, None, "state_unavailable")
    resume.emit("resumed", 10, 5, "space_available")
    contract = yaml.safe_load((ROOT / "observability/contract.yml").read_text())
    event = next(e for e in contract["events"] if e["name"] == "audit.resume")
    assert sent[0] == ("open", event["source"]["tag"])
    for kind, msg in sent:
        if kind != "msg":
            continue
        marker, _, rest = msg.partition(" ")
        assert marker == event["source"]["marker"]
        values = dict(item.split("=", 1) for item in rest.split(" "))
        assert set(values) == set(event["fields"])
        for name, pattern in event["fields"].items():
            assert re.search(pattern, values[name]), (name, values[name])


def test_main_rejects_arguments_and_non_root(monkeypatch, capsys):
    assert resume.main(["--cokolwiek"]) == 2
    monkeypatch.setattr(resume.os, "geteuid", lambda: 1000)
    assert resume.main([]) == 2
    assert "roota" in capsys.readouterr().err
    monkeypatch.setattr(resume.os, "geteuid", lambda: 0)
    monkeypatch.setattr(resume, "run_once", lambda: 0)
    assert resume.main([]) == 0


def test_role_applies_img007_policy_and_backlog():
    defaults = yaml.safe_load((ROOT / "ansible/group_vars/all.yml").read_text())
    conf = defaults["wlb_auditd_conf"]
    # IMG-007: ciągłość — żadnej akcji zatrzymującej VM; SUSPEND tylko przy pełnym dysku (z auto-resume).
    assert not {v.upper() for v in conf.values()} & {"HALT", "SINGLE"}
    assert conf["disk_full_action"] == "SUSPEND"
    assert conf["admin_space_left_action"] == "ROTATE"
    assert conf["space_left_action"] == "SYSLOG"
    assert int(conf["space_left"].rstrip("%")) > int(conf["admin_space_left"].rstrip("%"))
    assert int(defaults["wlb_audit_backlog_limit"]) >= 8192

    tasks = yaml.safe_load((ROLE / "tasks/main.yml").read_text())
    by_name = {t["name"]: t for t in tasks}
    conf_task = by_name["Polityka miejsca na dysku audytu (auditd.conf, IMG-007)"]
    assert conf_task["ansible.builtin.lineinfile"]["path"] == "/etc/audit/auditd.conf"
    assert conf_task["notify"] == "Restart auditd"
    backlog = by_name["Limit buforów audytu (IMG-007, zgłoszenie 513)"]["ansible.builtin.copy"]
    # augenrules(8): pliki w kolejności nazw, ostatnie -b wygrywa — nasz plik musi sortować się po audit.rules
    assert Path(backlog["dest"]).name > "audit.rules"
    assert "-b {{ wlb_audit_backlog_limit | int }}" in backlog["content"]
    assert (
        by_name["Helper wznowienia zapisu audytu"]["ansible.builtin.copy"]["dest"] == "/usr/local/sbin/wlb-audit-resume"
    )
    assert by_name["Włącz timer wznowienia zapisu audytu"]["ansible.builtin.systemd_service"]["enabled"] is True


def test_units_are_hardened_and_periodic():
    service = (ROLE / "files/wlb-audit-resume.service").read_text()
    timer = (ROLE / "files/wlb-audit-resume.timer").read_text()
    assert "ExecStart=/usr/local/sbin/wlb-audit-resume" in service
    for line in ("NoNewPrivileges=true", "ProtectSystem=strict", "ProtectHome=true", "PrivateTmp=true"):
        assert line in service
    assert "OnUnitActiveSec=60s" in timer and "Unit=wlb-audit-resume.service" in timer


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def test_dedup_emits_on_change_and_reminds_not_every_minute(tmp_path):
    sent, clock = [], Clock()
    log = resume.DedupLog(tmp_path / "s" / "last.json", lambda *a: sent.append(a), now=clock, remind_seconds=1800)
    log("waiting", 300, 768, "low_space")
    for _ in range(29):  # 29 kolejnych przebiegów timera co 60 s — bez nowych alertów
        clock.t += 60
        log("waiting", 310, 768, "low_space")
    assert len(sent) == 1
    clock.t += 60  # 30 min od pierwszego — przypomnienie
    log("waiting", 320, 768, "low_space")
    assert len(sent) == 2
    log("failed", None, None, "state_unavailable")  # zmiana stanu — od razu
    assert sent[-1][0] == "failed" and len(sent) == 3
    log("resumed", 1200, 768, "space_available")  # przejście — zawsze, i czyści stan
    log("resumed", 1200, 768, "space_available")
    assert [s[0] for s in sent].count("resumed") == 2
    assert not (tmp_path / "s" / "last.json").exists()


def test_dedup_clear_and_broken_state_never_silence(tmp_path):
    sent = []
    path = tmp_path / "last.json"
    log = resume.DedupLog(path, lambda *a: sent.append(a), now=Clock())
    log("waiting", 1, 2, "low_space")
    log.clear()
    log("waiting", 1, 2, "low_space")
    assert len(sent) == 2
    path.write_text("[]")  # nie-słownik
    log("waiting", 1, 2, "low_space")
    path.write_text("{zepsuty")
    log("waiting", 1, 2, "low_space")
    assert len(sent) == 4


def test_dedup_save_error_still_emits(tmp_path):
    sent = []
    blocker = tmp_path / "plik"
    blocker.write_text("x")  # katalog stanu jest plikiem — zapis się nie uda
    log = resume.DedupLog(blocker / "last.json", lambda *a: sent.append(a), now=Clock())
    log("waiting", 1, 2, "low_space")
    log("waiting", 1, 2, "low_space")
    assert len(sent) == 2  # bez stanu: częściej, ale nigdy cicho


def test_state_dir_from_systemd_or_default(monkeypatch):
    monkeypatch.setenv("STATE_DIRECTORY", "/var/lib/wlb-audit-resume:/inny")
    assert resume.state_dir() == Path("/var/lib/wlb-audit-resume")
    monkeypatch.delenv("STATE_DIRECTORY")
    assert resume.state_dir() == resume.DEFAULT_STATE_DIR


def test_run_once_default_log_deduplicates_and_clears(tmp_path, monkeypatch):
    monkeypatch.setenv("STATE_DIRECTORY", str(tmp_path))
    sent = []
    monkeypatch.setattr(resume, "emit", lambda *a: sent.append(a))
    low = parsed(free=100, admin=1024)
    for _ in range(3):
        assert resume.run_once(fetch_state=lambda: low, run=lambda argv: None) == 0
    assert len(sent) == 1 and (tmp_path / "last.json").exists()
    assert resume.run_once(fetch_state=lambda: parsed(suspended="no"), run=lambda argv: None) == 0
    assert not (tmp_path / "last.json").exists()


def test_service_has_state_directory():
    service = (ROLE / "files/wlb-audit-resume.service").read_text()
    assert "StateDirectory=wlb-audit-resume" in service and "StateDirectoryMode=0700" in service


# --- recenzja opencode #514: zamknięcie incydentu bez wznowienia przez helper, uszkodzony stan ---


def test_not_suspended_after_problem_emits_resumed_once(tmp_path):
    # P1: ktoś wznowił auditd ręcznie / restart — Wazuh musi dostać zamknięcie incydentu (reguła 100143)
    sent = []
    log = resume.DedupLog(tmp_path / "last.json", lambda *a: sent.append(a), now=Clock())
    assert resume.run_once(fetch_state=lambda: parsed(free=100), run=lambda argv: None, log=log) == 0
    assert resume.run_once(fetch_state=lambda: parsed(suspended="no"), run=lambda argv: None, log=log) == 0
    assert resume.run_once(fetch_state=lambda: parsed(suspended="no"), run=lambda argv: None, log=log) == 0
    assert [s[0] for s in sent] == ["waiting", "resumed"]
    assert sent[1] == ("resumed", None, None, "not_suspended")
    assert not (tmp_path / "last.json").exists()


def test_failed_then_not_suspended_also_closes_incident(tmp_path):
    sent = []
    log = resume.DedupLog(tmp_path / "last.json", lambda *a: sent.append(a), now=Clock())
    log("failed", None, None, "state_unavailable")
    log.recovered()
    assert [s[0] for s in sent] == ["failed", "resumed"]


def test_never_problem_not_suspended_is_silent(tmp_path):
    sent = []
    log = resume.DedupLog(tmp_path / "last.json", lambda *a: sent.append(a), now=Clock())
    log.recovered()
    assert sent == []


def test_corrupted_state_file_is_retried_then_failed_event(tmp_path):
    # P2: bajty spoza UTF-8 w pliku stanu nie mogą wywalić helpera bez zdarzenia
    state_file = tmp_path / "auditd.state"

    def run(argv):
        state_file.write_bytes(b"\xff\xfe zepsute")

    with pytest.raises(resume.ResumeError) as error:
        resume.request_state([state_file], "/x/auditctl", run=run, wait_seconds=0.3, sleep=lambda s: None)
    assert error.value.code == "state_incomplete"
    rec = Recorder()

    def fetch():
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "zepsute")

    assert resume.run_once(fetch_state=fetch, run=rec.run, log=rec.log) == 1
    assert rec.events == [("failed", None, None, "state_unavailable")]


def test_timer_is_started_not_only_enabled():
    # P2: na żywym hoście samo enabled nie uruchamia timera do reboota
    tasks = yaml.safe_load((ROLE / "tasks/main.yml").read_text())
    timer = next(t for t in tasks if t["name"] == "Włącz timer wznowienia zapisu audytu")
    assert timer["ansible.builtin.systemd_service"]["state"] == "started"


def test_default_reminder_is_once_per_day():
    # decyzja właściciela 2026-12-28 (recenzja Pi): przypomnienie o trwającym problemie raz na dobę
    assert resume.REMIND_SECONDS == 86400
    assert resume.DedupLog(Path("/nonexistent"), lambda *a: None).remind_seconds == 86400
