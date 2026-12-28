#!/usr/bin/env python3
"""Szkielet harnessu dual-run (#25, WP7): macierz parytetu GitHub Actions <-> GitLab CI.

Porównuje wyniki 15 jobów ``.github/workflows/ci.yml`` oraz 3 workflowów pomocniczych
(``release``, ``telemetry``, ``retry``) z przebiegiem pipeline'u GitLab (projekt ``62``).
Do czasu uruchomienia GitLab CI na ``tanuki.gumed.edu.pl`` działa w trybie stub
(``--gitlab-stub``) albo na zapisanych zrzutach JSON z ``gh api`` / ``glab api``.

Przykłady:
    python3 ci/dual_run_parity.py --repo xWuWux/wlb-golden-image --gh-run-id 12345 --gitlab-stub
    python3 ci/dual_run_parity.py --gh-run-id 12345 --gh-extra-run-id 12346 --gl-pipeline-id 67890
    python3 ci/dual_run_parity.py --gh-json gh.json --gl-json gl.json --out build/parity.md

Uwaga dla ``main`` i tagów ``v*`` (refy chronione):
- w GitLabie job ``telemetry`` działa w stage ``.post``, a na GitHubie to osobny workflow
  ``ci-observability.yml`` (``workflow_run``) — na ``main`` bez ``--gh-extra-run-id`` zgłosi ``telemetry=FAIL``;
- na tagach ``v*`` job ``release`` działa w child pipeline'ie ``etap-5``, a na GitHubie to osobny
  workflow ``release.yml`` — na tagu bez ``--gh-extra-run-id`` zgłosi ``release=FAIL``.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

DEFAULT_GH_REPO = "xWuWux/wlb-golden-image"
DEFAULT_GL_PROJECT_ID = "62"

STATUS_PRECEDENCE = {
    "failure": 7,
    "timed_out": 6,
    "cancelled": 5,
    "running": 4,
    "pending": 3,
    "manual": 2,
    "success": 1,
    "skipped": 0,
    "stub": -1,
    "missing": -2,
}


@dataclass(frozen=True)
class JobSpec:
    """Definicja kanonicznego joba w macierzy parytetu."""

    canonical_id: str
    workflow: str
    gh_name: str
    gl_name: str
    wp3_implemented: bool = False
    github_only: bool = False
    gl_protected_only: bool = False
    gl_rules_gated: bool = False
    note: str = ""


# Kolejność kanoniczna: 15 jobów ci.yml + 3 workflowy poboczne (#25).
PARITY_JOBS: tuple[JobSpec, ...] = (
    JobSpec(
        "net-preflight",
        "ci.yml",
        "0. Net-preflight (źródła komponentów)",
        "net-preflight",
        False,
        False,
        False,
        False,
        "etap 0",
    ),
    JobSpec("lint", "ci.yml", "1. Lint, format i sekrety", "lint", True, False, False, False, "WP3 (#436)"),
    JobSpec(
        "formal-logic",
        "ci.yml",
        "4d. Modele wydania i decyzji eksportowej",
        "formal-logic",
        True,
        False,
        False,
        True,
        "WP3+ / #458 (Lean, rules:changes)",
    ),
    JobSpec("build-check", "ci.yml", "2. Build test", "build-check", True, False, False, False, "WP3 (#436)"),
    JobSpec("security", "ci.yml", "3. Security & compliance", "security", True, False, False, False, "WP3 (#436)"),
    JobSpec(
        "security-report",
        "ci.yml",
        "3r. Publikacja Code scanning",
        "security-report",
        False,
        True,
        False,
        False,
        "GitHub-only (security-events: write, upload-sarif); brak 1:1 w GitLab Free (artefakt SARIF)",
    ),
    JobSpec(
        "observability",
        "ci.yml",
        "3.5. Kontrakty obrazu",
        "observability",
        True,
        False,
        False,
        False,
        "WP3 (#436) + split #449 (observability-wazuh/#17, observability-vnc/#106)",
    ),
    JobSpec("unit", "ci.yml", "4. Testy jednostkowe + pokrycie", "unit", True, False, False, False, "WP3 (#436)"),
    JobSpec("mutation", "ci.yml", "4b. Testy mutacyjne", "mutation", True, False, False, False, "WP3 (#436)"),
    JobSpec(
        "flaky-detect",
        "ci.yml",
        "4c. Detekcja niestabilności (kolejność)",
        "flaky-detect",
        True,
        False,
        False,
        True,
        "WP3+ / #458 (rules: schedule/web/api/etykieta)",
    ),
    JobSpec(
        "build-base",
        "ci.yml",
        "5a. Budowa bazy",
        "build-base",
        False,
        False,
        True,
        False,
        "WP4 / #451 (gitlab_stage5 child, KVM; refy chronione)",
    ),
    JobSpec(
        "integration",
        "ci.yml",
        "5. Integracja",
        "integration",
        False,
        False,
        True,
        False,
        "WP4 / #451 (gitlab_stage5 child, matrix integration:<flavor>; refy chronione)",
    ),
    JobSpec("perf", "ci.yml", "6a. Benchmarki wydajności", "perf", False, False, False, False, "WP9 (KVM)"),
    JobSpec(
        "ephemeral",
        "ci.yml",
        "6b. Wdrożenie tymczasowe (OpenStack)",
        "ephemeral",
        False,
        False,
        False,
        False,
        "WP10 / #15 (docelowo Proxmox)",
    ),
    JobSpec(
        "cloud",
        "ci.yml",
        "6c. Wdrożenie w chmurze",  # prefiks nazwy joba-macierzy (jak "5. Integracja")
        "cloud",
        False,
        False,
        False,
        False,
        "#497: report-only, macierz stacków aws-emu/libvirt; GitLab do wdrożenia (decyzja 2026-12-28)",
    ),
    JobSpec(
        "ready",
        "ci.yml",
        "Gotowe do code review",
        "ready",
        False,
        True,
        False,
        False,
        "GitHub-only (NEEDS/ready.sh); w #436 zastąpione statusem pipeline'u (#428)",
    ),
    JobSpec(
        "release",
        "release.yml",
        "Wydanie obrazu (tag)",
        "release",
        True,
        False,
        True,
        True,
        "WP5 / #481 (tagi v*, gitlab_stage5 child; GH wymaga --gh-extra-run-id dla release.yml)",
    ),
    JobSpec(
        "telemetry",
        "ci-observability.yml",
        "Telemetria przebiegu CI",
        "telemetry",
        True,
        False,
        True,
        False,
        "WP5 (.post + API; refy chronione; GH wymaga --gh-extra-run-id dla ci-observability.yml)",
    ),
    JobSpec(
        "retry",
        "ci-retry.yml",
        "Ponowienie po awarii infrastruktury",
        "retry-scan",
        True,
        False,
        True,
        True,
        "WP5 (#25a: native retry + retry-scan schedule WLB_RETRY_SCAN=1; "
        "GH --gh-extra-run-id ci-retry.yml, GL --gl-extra-pipeline-id)",
    ),
)

SPEC_BY_ID = {spec.canonical_id: spec for spec in PARITY_JOBS}
GH_NAME_TO_ID = {spec.gh_name: spec.canonical_id for spec in PARITY_JOBS}
GL_NAME_TO_ID = {spec.gl_name: spec.canonical_id for spec in PARITY_JOBS}
# #449: na GitLabie 3.5 rozbite bez Dockera na statyczny job observability + 2 joby w obrazach docelowych.
GL_OBSERVABILITY_SPLITS: dict[str, tuple[str, str]] = {
    "observability-wazuh": ("wazuh", "GitLab-only split (#17 dekodery/reguły Wazuh; w GH wewnątrz 3.5)"),
    "observability-vnc": ("vnc", "GitLab-only split (#106 smoke TigerVNC; w GH wewnątrz 3.5)"),
}
STAGE5_SKIPPED_JOB = "etap-5-pominiety"
MATRIX_PREFIX_GH = re.compile(r"^5\.\s*Integracja\s*\(([^)]+)\)$")
CLOUD_MATRIX_GH = re.compile(r"^6c\.\s*Wdrożenie w chmurze\s*\(Pulumi,\s*([^)]+)\)$")
MATRIX_SUFFIX_GL = re.compile(r"^([a-z0-9-]+)(?::\s*\[([^\]]+)\]|:\s*([a-z0-9_-]+)|\s+\(([^)]+)\))$")
RUNBOOK_PIPELINE_RE = re.compile(r"^##\s+2\.\s+[^\n]*?#(\d+)\b(?:[^\n]*?\bref=([^\s),]+))?", re.MULTILINE)

# Plan docelowego routingu runnerów IP_CMC wg .gitlab-ci.yml (#449, #451, #458).
GITLAB_RUNNER_PLAN = {
    "lint": "ipcmc-cortex-builder (tags: [image-build])",
    "formal-logic": "ipcmc-cortex-builder (tags: [image-build], rules:changes)",
    "build-check": "ipcmc-cortex-builder (tags: [image-build])",
    "security": "ipcmc-cortex-builder (tags: [image-build])",
    "observability": "ipcmc-cortex-builder (tags: [image-build])",
    "unit": "ipcmc-cortex-builder (tags: [image-build])",
    "mutation": "ipcmc-cortex-builder (tags: [image-build])",
    "flaky-detect": "ipcmc-cortex-builder (tags: [image-build], rules: opt-in)",
    "build-base": "ipcmc-cortex-kvm (tags: [kvm], gitlab_stage5 child [Niezweryfikowane])",
    "integration": "ipcmc-cortex-kvm (tags: [kvm], gitlab_stage5 child [Niezweryfikowane])",
    "release": "ipcmc-cortex-kvm (tags: [kvm], gitlab_stage5 child, tagi v*)",
    "telemetry": "ipcmc-cortex-builder (tags: [image-build], .post, refy chronione)",
    "retry": "ipcmc-cortex-builder (tags: [image-build], schedule WLB_RETRY_SCAN=1, refy chronione)",
}


class ParityCliError(RuntimeError):
    """Błąd wywołania narzędzia CLI (gh/glab) lub parsowania jego wyjścia."""


@dataclass
class NormalizedJob:
    """Znormalizowany wynik pojedynczego joba z GitHub Actions albo GitLab CI."""

    canonical_id: str
    raw_name: str
    platform: str
    status: str
    exit_code: int | None = None
    duration_s: float | None = None
    url: str | None = None
    allow_failure: bool = False
    flavor: str | None = None
    runner: str | None = None
    note: str = ""


@dataclass
class ParityRow:
    """Pojedynczy wiersz macierzy parytetu (1 z 18 jobów albo flavor macierzy)."""

    canonical_id: str
    workflow: str
    gh_status: str
    gh_exit_code: int | None
    gh_duration_s: float | None
    gl_status: str
    gl_exit_code: int | None
    gl_duration_s: float | None
    duration_delta_s: float | None
    parity: str
    note: str = ""
    flavor: str | None = None
    gl_runner: str | None = None
    gh_url: str | None = None
    gl_url: str | None = None


@dataclass
class ParityReport:
    """Pełny raport porównania dual-run Actions <-> GitLab CI."""

    gh_repo: str
    gl_project_id: str
    gh_run_id: int | None = None
    gl_pipeline_id: int | None = None
    gl_child_pipeline_ids: list[int] = field(default_factory=list)
    sha: str | None = None
    gh_sha: str | None = None
    gl_sha: str | None = None
    sha_match: bool | None = None
    ref: str | None = None
    gh_ref: str | None = None
    gl_ref: str | None = None
    ref_match: bool | None = None
    stub_mode: bool = False
    rows: list[ParityRow] = field(default_factory=list)
    flavor_rows: list[ParityRow] = field(default_factory=list)
    observability_split_rows: list[ParityRow] = field(default_factory=list)
    extra_gitlab_jobs: list[str] = field(default_factory=list)
    summary: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def _run_cli_json(argv: list[str]) -> object:
    """Wykonuje narzędzie CLI (gh/glab) bez powłoki i zwraca sparsowany JSON."""
    tool = argv[0] if argv else "cli"
    try:
        res = subprocess.run(argv, check=True, capture_output=True, text=True, timeout=60)  # noqa: S603
    except FileNotFoundError as exc:
        raise ParityCliError(f"Brak wymaganego narzędzia CLI w PATH: {tool}") from exc
    except subprocess.TimeoutExpired as exc:
        raise ParityCliError(f"Przekroczony limit czasu dla {tool}") from exc
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or "").strip()
        detail = f": {stderr}" if stderr else f" (kod {exc.returncode})"
        raise ParityCliError(f"Polecenie {tool} nie powiodło się{detail}") from exc

    text = res.stdout.strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        # `gh api --paginate` zwraca czasem wiele obiektów JSON jeden po drugim.
        decoder = json.JSONDecoder()
        items, idx = [], 0
        try:
            while idx < len(text):
                obj, end = decoder.raw_decode(text, idx)
                items.append(obj)
                idx = end
                while idx < len(text) and text[idx].isspace():
                    idx += 1
        except json.JSONDecodeError as inner_exc:
            raise ParityCliError(f"Niepoprawny JSON z {tool}: {inner_exc}") from exc
        return items


def _parse_iso_duration(start: str | None, end: str | None) -> float | None:
    """Wylicza czas w sekundach między dwoma znacznikami ISO-8601."""
    if not start or not end:
        return None
    t0 = datetime.fromisoformat(start.replace("Z", "+00:00"))
    t1 = datetime.fromisoformat(end.replace("Z", "+00:00"))
    return round(max(0.0, (t1 - t0).total_seconds()), 2)


def _status_to_exit_code(status: str, explicit_code: object = None) -> int | None:
    if isinstance(explicit_code, int) and not isinstance(explicit_code, bool):
        return explicit_code
    if status == "success":
        return 0
    if status in ("failure", "timed_out"):
        return 1
    return None


def normalize_github_job_name(raw_name: str) -> tuple[str | None, str | None]:
    """Mapuje nazwę joba GitHub Actions na `(canonical_id, flavor)`."""
    if raw_name in GH_NAME_TO_ID:
        return GH_NAME_TO_ID[raw_name], None
    if raw_name in SPEC_BY_ID:
        return raw_name, None
    match = MATRIX_PREFIX_GH.match(raw_name.strip())
    if match:
        flavor = match.group(1).strip()
        return "integration", None if "${{" in flavor else flavor
    # 6c (#497): macierz stacków — „6c. Wdrożenie w chmurze (Pulumi, aws-emu)" → ("cloud", "aws-emu")
    match = CLOUD_MATRIX_GH.match(raw_name.strip())
    if match:
        stack = match.group(1).strip()
        return "cloud", None if "${{" in stack else stack
    return None, None


def normalize_gitlab_job_name(raw_name: str) -> tuple[str | None, str | None]:
    """Mapuje nazwę joba GitLab CI na `(canonical_id, flavor/split)`."""
    clean = raw_name.strip()
    if clean in GL_NAME_TO_ID:
        return GL_NAME_TO_ID[clean], None
    if clean in GL_OBSERVABILITY_SPLITS:
        return "observability", GL_OBSERVABILITY_SPLITS[clean][0]
    match = MATRIX_SUFFIX_GL.match(clean)
    if match:
        base = match.group(1)
        flavor = next((g for g in match.groups()[1:] if g), None)
        if base in GL_NAME_TO_ID:
            return GL_NAME_TO_ID[base], flavor.strip() if flavor else None
    return None, None


def _normalize_gh_status(job: dict) -> str:
    conclusion = (job.get("conclusion") or "").lower()
    if conclusion in ("success", "failure", "cancelled", "timed_out", "skipped"):
        return conclusion
    if conclusion == "neutral":
        return "success"
    if conclusion in ("action_required", "startup_failure"):
        return "failure"
    raw_status = (job.get("status") or "").lower()
    if raw_status == "in_progress":
        return "running"
    if raw_status in ("queued", "waiting", "pending", "requested"):
        return "pending"
    return "missing"


def _normalize_gl_status(job: dict) -> str:
    raw = (job.get("status") or "").lower()
    mapping = {
        "success": "success",
        "failed": "failure",
        "blocked": "failure",
        "canceled": "cancelled",
        "cancelled": "cancelled",
        "skipped": "skipped",
        "manual": "manual",
        "running": "running",
        "created": "pending",
        "waiting_for_resource": "pending",
        "preparing": "pending",
        "pending": "pending",
        "stub": "stub",
    }
    return mapping.get(raw, "missing")


def _extract_gh_job_list(payload: object) -> list[dict]:
    if isinstance(payload, dict):
        return list(payload.get("jobs") or [])
    if isinstance(payload, list):
        jobs: list[dict] = []
        for entry in payload:
            if isinstance(entry, dict) and "jobs" in entry:
                jobs.extend(entry.get("jobs") or [])
            elif isinstance(entry, dict):
                jobs.append(entry)
        return jobs
    return []


def parse_github_jobs(payload: object) -> tuple[dict[str, list[NormalizedJob]], list[str]]:
    """Parsuje odpowiedź `gh api .../jobs` -> `{canonical_id: [NormalizedJob, ...]}`."""
    grouped: dict[str, list[NormalizedJob]] = {}
    unmapped: list[str] = []
    for raw in _extract_gh_job_list(payload):
        raw_name = raw.get("name") or ""
        canonical_id, flavor = normalize_github_job_name(raw_name)
        if not canonical_id:
            unmapped.append(raw_name)
            continue
        status = _normalize_gh_status(raw)
        duration = raw.get("duration_s")
        if duration is None:
            duration = _parse_iso_duration(raw.get("started_at"), raw.get("completed_at"))
        item = NormalizedJob(
            canonical_id=canonical_id,
            raw_name=raw_name,
            platform="github",
            status=status,
            exit_code=_status_to_exit_code(status, raw.get("exit_code")),
            duration_s=round(float(duration), 2) if duration is not None else None,
            url=raw.get("html_url"),
            flavor=flavor,
        )
        grouped.setdefault(canonical_id, []).append(item)
    return grouped, unmapped


def _extract_gl_runner(raw: dict) -> str | None:
    runner = raw.get("runner")
    if isinstance(runner, dict):
        val = runner.get("description") or runner.get("name")
        return str(val) if val else None
    val = runner or raw.get("runner_name")
    return str(val) if val else None


def _extract_gl_job_list(payload: object) -> list[dict]:
    """Wyciąga listę jobów z obiektu lub listy GitLab API (wraz z potokami podrzędnymi)."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    jobs = list(payload.get("jobs") or payload.get("items") or [])
    jobs.extend(payload.get("child_jobs") or [])
    for child in payload.get("child_pipelines") or []:
        if isinstance(child, dict):
            jobs.extend(child.get("jobs") or [])
    return [item for item in jobs if isinstance(item, dict)]


def _normalize_gl_raw_job(
    raw: dict,
    canonical_id: str,
    flavor: str | None = None,
    override_status: str | None = None,
    extra_note: str = "",
) -> NormalizedJob:
    raw_name = raw.get("name") or ""
    status = override_status or _normalize_gl_status(raw)
    duration = raw.get("duration")
    if duration is None:
        duration = _parse_iso_duration(raw.get("started_at"), raw.get("finished_at"))
    runner_name = _extract_gl_runner(raw)
    allow_failure = bool(raw.get("allow_failure", False))
    notes: list[str] = []
    if allow_failure and status == "failure":
        notes.append("allow_failure")
    if raw.get("failure_reason"):
        notes.append(str(raw["failure_reason"]))
    if raw.get("note"):
        notes.append(str(raw["note"]))
    if extra_note:
        notes.append(extra_note)
    return NormalizedJob(
        canonical_id=canonical_id,
        raw_name=raw_name,
        platform="gitlab",
        status=status,
        exit_code=_status_to_exit_code(status, raw.get("exit_code")),
        duration_s=round(float(duration), 2) if duration is not None else None,
        url=raw.get("web_url"),
        allow_failure=allow_failure,
        flavor=flavor,
        runner=runner_name,
        note="; ".join(notes),
    )


def parse_gitlab_jobs(payload: object) -> tuple[dict[str, list[NormalizedJob]], list[str]]:
    """Parsuje odpowiedź `glab api projects/<id>/pipelines/<pid>/jobs` (+ child) -> słownik kanoniczny."""
    raw_jobs = _extract_gl_job_list(payload)
    grouped: dict[str, list[NormalizedJob]] = {}
    extra: list[str] = []
    stage5_skipped_raw: dict | None = None

    for raw in raw_jobs:
        raw_name = raw.get("name") or ""
        clean_name = raw_name.strip()
        if clean_name == STAGE5_SKIPPED_JOB:
            stage5_skipped_raw = raw
            continue
        canonical_id, flavor = normalize_gitlab_job_name(raw_name)
        if not canonical_id:
            status = _normalize_gl_status(raw)
            duration = raw.get("duration")
            if duration is None:
                duration = _parse_iso_duration(raw.get("started_at"), raw.get("finished_at"))
            runner_name = _extract_gl_runner(raw)
            extra_info = ", ".join(
                p for p in (status, f"{float(duration):.0f}s" if duration is not None else "", runner_name or "") if p
            )
            extra.append(f"{raw_name} ({extra_info})" if extra_info else raw_name)
            continue
        grouped.setdefault(canonical_id, []).append(_normalize_gl_raw_job(raw, canonical_id, flavor=flavor))

    if stage5_skipped_raw is not None:
        if "build-base" not in grouped and "integration" not in grouped:
            raw_status = _normalize_gl_status(stage5_skipped_raw)
            synth_status = "skipped" if raw_status == "success" else raw_status
            note = (
                "etap-5-pominiety (image=false w gitlab_stage5)"
                if raw_status == "success"
                else f"etap-5-pominiety ({raw_status})"
            )
            for target_id in ("build-base", "integration"):
                grouped.setdefault(target_id, []).append(
                    _normalize_gl_raw_job(
                        stage5_skipped_raw,
                        target_id,
                        override_status=synth_status,
                        extra_note=note,
                    )
                )
        else:
            extra.append(STAGE5_SKIPPED_JOB)

    return grouped, extra


def _normalize_runbook_cause(job_name: str, cause: str) -> str:
    """Oznacza niezweryfikowane czynniki poboczne w opisie przyczyny (np. brak systemd/rsyslog)."""
    if job_name == "build-check" and "(+ brak systemd/rsyslog)" in cause:
        return cause.replace(
            "(+ brak systemd/rsyslog)", "(czynnik poboczny [potencjalne, Niezweryfikowane]: brak systemd/rsyslog)"
        )
    return cause


def parse_gitlab_runbook_table(
    markdown_text: str,
    pipeline_id: int | None = None,
    ref: str | None = None,
) -> tuple[dict[str, list[NormalizedJob]], dict, list[str]]:
    """Parsuje tabelę wyników pipeline'u GitLab z `docs/runbooks/RB-runnery-testy.md` (#9089)."""
    raw_jobs: list[dict] = []
    for line in markdown_text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or stripped.startswith("|---"):
            continue
        cols = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cols) < 6 or cols[0].lower() == "job":
            continue
        job_name = cols[0].strip("` ")
        status_cell = cols[2].lower()
        if "success" in status_cell:
            status = "success"
        elif "fail" in status_cell:
            status = "failed"
        elif "skip" in status_cell:
            status = "skipped"
        else:
            status = status_cell
        dur_match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*s\b", cols[3])
        duration = float(dur_match.group(1)) if dur_match else None
        runner = cols[4].strip("` ")
        runner_val = None if runner in ("", "—", "-") else runner
        cause = cols[5].strip()
        note = "" if cause in ("", "—", "-") else _normalize_runbook_cause(job_name, cause)
        raw_jobs.append(
            {
                "name": job_name,
                "status": status,
                "duration": duration,
                "runner_name": runner_val,
                "note": note,
            }
        )
    if not raw_jobs:
        raise ValueError("Brak wierszy jobów w tabeli runbooka GitLab (--gl-runbook)")
    pid_match = RUNBOOK_PIPELINE_RE.search(markdown_text)
    parsed_pid = int(pid_match.group(1)) if pid_match else None
    parsed_ref = pid_match.group(2).rstrip("),") if pid_match and pid_match.group(2) else None
    final_pid = pipeline_id if pipeline_id is not None else parsed_pid
    final_ref = ref or parsed_ref
    if final_pid is None or not final_ref:
        raise ValueError("Brak ID pipeline'u lub refa w tabeli runbooka — podaj --gl-pipeline-id i --gl-ref")
    grouped, extra = parse_gitlab_jobs(raw_jobs)
    meta = {"project_id": DEFAULT_GL_PROJECT_ID, "id": final_pid, "ref": final_ref}
    return grouped, meta, extra


def build_gitlab_stub(project_id: str = DEFAULT_GL_PROJECT_ID) -> tuple[dict[str, list[NormalizedJob]], dict]:
    """Buduje bezpieczny stub wyników GitLab CI do czasu uruchomienia pipeline'u w projekcie 62."""
    grouped: dict[str, list[NormalizedJob]] = {}
    for spec in PARITY_JOBS:
        note = f"stub: projekt {project_id} bez uruchomionego CI; {spec.note}".strip("; ")
        grouped[spec.canonical_id] = [
            NormalizedJob(
                canonical_id=spec.canonical_id,
                raw_name=spec.gl_name,
                platform="gitlab",
                status="stub",
                exit_code=None,
                duration_s=None,
                note=note,
            )
        ]
    meta = {"project_id": project_id, "id": None, "status": "stub", "sha": None, "ref": None}
    return grouped, meta


def fetch_github_run(
    repo: str,
    run_id: int,
    extra_run_ids: Iterable[int] = (),
    run_cli: Callable[[list[str]], object] = _run_cli_json,
) -> tuple[dict[str, list[NormalizedJob]], dict, list[str]]:
    """Pobiera metadane runu oraz joby z GitHub Actions przez ``gh api``."""
    run_meta = run_cli(["gh", "api", f"repos/{repo}/actions/runs/{run_id}"])
    if not isinstance(run_meta, dict):
        run_meta = {}
    all_jobs: list[dict] = _extract_gh_job_list(
        run_cli(["gh", "api", "--paginate", f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100"])
    )
    for extra_id in extra_run_ids:
        all_jobs.extend(
            _extract_gh_job_list(
                run_cli(["gh", "api", "--paginate", f"repos/{repo}/actions/runs/{extra_id}/jobs?per_page=100"])
            )
        )
    grouped, unmapped = parse_github_jobs({"jobs": all_jobs})
    return grouped, run_meta, unmapped


def _extract_gl_bridges(payload: object) -> list[int]:
    if not isinstance(payload, list):
        return []
    child_ids: list[int] = []
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        downstream = entry.get("downstream_pipeline")
        if isinstance(downstream, dict) and isinstance(downstream.get("id"), int):
            cid = downstream["id"]
            if cid not in child_ids:
                child_ids.append(cid)
    return child_ids


def fetch_gitlab_pipeline(
    project_id: str,
    pipeline_id: int | None,
    stub: bool = False,
    child_pipeline_ids: Iterable[int] = (),
    include_bridges: bool = True,
    run_cli: Callable[[list[str]], object] = _run_cli_json,
    extra_pipeline_ids: Iterable[int] = (),
) -> tuple[dict[str, list[NormalizedJob]], dict, list[str]]:
    """Pobiera pipeline, mostki (child pipelines etap 5) i joby przez ``glab api`` albo zwraca stub."""
    explicit_children = list(child_pipeline_ids)
    explicit_extras = [int(pid) for pid in extra_pipeline_ids if pid != pipeline_id]
    if stub or (pipeline_id is None and not explicit_children and not explicit_extras):
        grouped, meta = build_gitlab_stub(project_id)
        return grouped, meta, []
    meta: dict = {"project_id": project_id}
    parent_jobs: list[dict] = []
    resolved_children: list[int] = []
    for cid in explicit_children:
        if cid not in resolved_children:
            resolved_children.append(cid)

    if pipeline_id is not None:
        raw_meta = run_cli(["glab", "api", f"projects/{project_id}/pipelines/{pipeline_id}"])
        if isinstance(raw_meta, dict):
            meta.update(raw_meta)
        parent_jobs = _extract_gl_job_list(
            run_cli(["glab", "api", "--paginate", f"projects/{project_id}/pipelines/{pipeline_id}/jobs"])
        )
        if include_bridges:
            bridges_payload = run_cli(
                ["glab", "api", "--paginate", f"projects/{project_id}/pipelines/{pipeline_id}/bridges"]
            )
            for cid in _extract_gl_bridges(bridges_payload):
                if cid not in resolved_children:
                    resolved_children.append(cid)

    for extra_pid in explicit_extras:
        parent_jobs.extend(
            _extract_gl_job_list(
                run_cli(["glab", "api", "--paginate", f"projects/{project_id}/pipelines/{extra_pid}/jobs"])
            )
        )
        if include_bridges:
            bridges_payload = run_cli(
                ["glab", "api", "--paginate", f"projects/{project_id}/pipelines/{extra_pid}/bridges"]
            )
            for cid in _extract_gl_bridges(bridges_payload):
                if cid not in resolved_children:
                    resolved_children.append(cid)

    child_jobs: list[dict] = []
    for cid in resolved_children:
        child_jobs.extend(
            _extract_gl_job_list(run_cli(["glab", "api", "--paginate", f"projects/{project_id}/pipelines/{cid}/jobs"]))
        )
    if resolved_children:
        meta["child_pipeline_ids"] = resolved_children
    grouped, extra = parse_gitlab_jobs({"jobs": parent_jobs, "child_jobs": child_jobs})
    return grouped, meta, extra


def _aggregate_jobs(jobs: list[NormalizedJob] | None) -> NormalizedJob | None:
    if not jobs:
        return None
    if len(jobs) == 1:
        return jobs[0]
    worst = max(jobs, key=lambda j: STATUS_PRECEDENCE.get(j.status, -99))
    durations = [j.duration_s for j in jobs if j.duration_s is not None]
    wall_duration = round(max(durations), 2) if durations else None
    total_duration = round(sum(durations), 2) if durations else None
    flavors = [j.flavor or j.raw_name for j in jobs]
    note_parts = [f"matrix={len(jobs)} ({', '.join(flavors)})"]
    if total_duration is not None:
        note_parts.append(f"suma={total_duration:.1f}s")
    if worst.note:
        note_parts.append(worst.note)
    return NormalizedJob(
        canonical_id=worst.canonical_id,
        raw_name=worst.raw_name,
        platform=worst.platform,
        status=worst.status,
        exit_code=worst.exit_code,
        duration_s=wall_duration,
        url=worst.url,
        allow_failure=any(j.allow_failure for j in jobs),
        runner=worst.runner,
        note="; ".join(note_parts),
    )


def _classify_parity(
    spec: JobSpec,
    gh_job: NormalizedJob | None,
    gl_job: NormalizedJob | None,
    stub_mode: bool,
) -> tuple[str, str]:
    """Klasyfikuje parytet na poziomie joba (job-level parity; allow_failure w GL nie zmienia statusu FAIL)."""
    gh_status = gh_job.status if gh_job else "missing"
    gl_status = gl_job.status if gl_job else "missing"
    notes = [n for n in (gh_job.note if gh_job else "", gl_job.note if gl_job else "") if n]

    if stub_mode or gl_status == "stub":
        if not notes and spec.note:
            notes.append(spec.note)
        return "STUB", "; ".join(notes)
    if gh_status in ("running", "pending") or gl_status in ("running", "pending"):
        return "PENDING", "; ".join(notes)
    if gh_job is None and gl_job is None:
        return "SKIP", "brak uruchomienia po obu stronach"
    if gh_status == "skipped" and gl_job is None:
        if spec.github_only:
            notes.append(spec.note)
            return "GH_ONLY", "; ".join(n for n in notes if n)
        if spec.gl_rules_gated:
            notes.append("pominięty na GH; w GL nieutworzony przez rules:")
            return "SKIP", "; ".join(n for n in notes if n)
        if spec.gl_protected_only:
            notes.append("pominięty na GH; w GL działa tylko na refach chronionych")
            return "SKIP", "; ".join(n for n in notes if n)
        if spec.wp3_implemented:
            notes.append("job WP3 powinien istnieć jako skipped w GitLab")
            return "MISSING", "; ".join(notes)
        return "SKIP", "; ".join([*notes, "pominięty na GH; brak jeszcze w GL"])
    if gl_job is None:
        if spec.github_only:
            notes.append(spec.note)
            return "GH_ONLY", "; ".join(n for n in notes if n)
        if spec.gl_rules_gated:
            hint = f"uruchomiony na GH ({gh_status}), brak joba w GL (sprawdź rules:)"
            if spec.workflow == "ci-retry.yml":
                hint = f"{hint}; dla `retry-scan` podaj `--gl-extra-pipeline-id <pipeline_id>`"
            notes.append(hint)
            return "MISSING", "; ".join(notes)
        notes.append(spec.note or "brak joba w GitLab CI")
        return "MISSING", "; ".join(notes)
    if gh_job is None:
        notes.append("uruchomiony w GL mimo braku w tym runie GH")
        if spec.workflow != "ci.yml":
            notes.append(f"dla `{spec.workflow}` podaj `--gh-extra-run-id <run_id>`")
        return "FAIL", "; ".join(notes)
    if gh_status == "skipped" and gl_status != "skipped":
        notes.append(f"GH skipped vs GL {gl_status}")
        return "FAIL", "; ".join(notes)
    if gh_status != "skipped" and gl_status == "skipped":
        notes.append(f"GH {gh_status} vs GL skipped")
        return "FAIL", "; ".join(notes)
    if gh_status != gl_status:
        notes.append(f"status {gh_status} != {gl_status}")
        if gl_job.allow_failure and gl_status == "failure":
            notes.append("parytet job-level (allow_failure w GL nie ukrywa FAIL)")
        return "FAIL", "; ".join(notes)
    if gh_job.exit_code is not None and gl_job.exit_code is not None and gh_job.exit_code != gl_job.exit_code:
        notes.append(f"kod wyjścia {gh_job.exit_code} != {gl_job.exit_code}")
        return "FAIL", "; ".join(notes)
    if gh_status == "skipped" and gl_status == "skipped":
        if spec.gl_rules_gated:
            notes.append("pominięty po obu stronach (rules/if)")
            return "SKIP", "; ".join(notes)
        if spec.wp3_implemented and not spec.gl_protected_only:
            notes.append("wymagany job WP3 pominięty po obu stronach (brak dowodu wykonania)")
            return "FAIL", "; ".join(notes)
    return "PASS", "; ".join(notes)


def _duration_delta(gh_s: float | None, gl_s: float | None) -> float | None:
    if gh_s is None or gl_s is None:
        return None
    return round(gl_s - gh_s, 2)


def _build_flavor_rows(
    gh_jobs: list[NormalizedJob],
    gl_jobs: list[NormalizedJob],
    stub_mode: bool,
) -> list[ParityRow]:
    gh_by_flavor = {j.flavor or j.raw_name: j for j in gh_jobs if j.flavor}
    gl_by_flavor = {j.flavor or j.raw_name: j for j in gl_jobs if j.flavor}
    all_flavors = sorted(set(gh_by_flavor) | set(gl_by_flavor))
    rows: list[ParityRow] = []
    spec = SPEC_BY_ID["integration"]
    for flavor in all_flavors:
        gh_j = gh_by_flavor.get(flavor)
        gl_j = gl_by_flavor.get(flavor)
        if stub_mode and gl_j is None:
            gl_j = NormalizedJob("integration", f"integration: [{flavor}]", "gitlab", "stub", flavor=flavor)
        parity, note = _classify_parity(spec, gh_j, gl_j, stub_mode)
        rows.append(
            ParityRow(
                canonical_id=f"integration:{flavor}",
                workflow=spec.workflow,
                gh_status=gh_j.status if gh_j else "missing",
                gh_exit_code=gh_j.exit_code if gh_j else None,
                gh_duration_s=gh_j.duration_s if gh_j else None,
                gl_status=gl_j.status if gl_j else "missing",
                gl_exit_code=gl_j.exit_code if gl_j else None,
                gl_duration_s=gl_j.duration_s if gl_j else None,
                duration_delta_s=_duration_delta(
                    gh_j.duration_s if gh_j else None,
                    gl_j.duration_s if gl_j else None,
                ),
                parity=parity,
                note=note,
                flavor=flavor,
                gl_runner=gl_j.runner if gl_j else None,
                gh_url=gh_j.url if gh_j else None,
                gl_url=gl_j.url if gl_j else None,
            )
        )
    return rows


def _classify_gl_only_split(gl_job: NormalizedJob | None, split_note: str, stub_mode: bool) -> tuple[str, str]:
    if stub_mode:
        return "STUB", split_note
    if gl_job is None:
        return "MISSING", f"brak wymaganego joba split ({split_note})"
    notes = [split_note]
    if gl_job.note:
        notes.append(gl_job.note)
    if gl_job.status in ("running", "pending"):
        return "PENDING", "; ".join(notes)
    if gl_job.status == "success":
        return "GL_ONLY", "; ".join(notes)
    notes.append(f"status {gl_job.status} — wymagany split #449 nie może być pominięty/nieudany")
    return "FAIL", "; ".join(notes)


def _build_observability_split_rows(
    gh_jobs: list[NormalizedJob],
    gl_jobs: list[NormalizedJob],
    stub_mode: bool,
) -> list[ParityRow]:
    gl_by_key = {j.flavor or "static": j for j in gl_jobs}
    if "wazuh" not in gl_by_key and "vnc" not in gl_by_key:
        return []
    gh_obs = _aggregate_jobs(gh_jobs)
    spec = SPEC_BY_ID["observability"]
    rows: list[ParityRow] = []

    gl_static = gl_by_key.get("static")
    static_parity, static_note = _classify_parity(spec, gh_obs, gl_static, stub_mode)
    rows.append(
        ParityRow(
            canonical_id="observability",
            workflow=spec.workflow,
            gh_status=gh_obs.status if gh_obs else "missing",
            gh_exit_code=gh_obs.exit_code if gh_obs else None,
            gh_duration_s=gh_obs.duration_s if gh_obs else None,
            gl_status=gl_static.status if gl_static else "missing",
            gl_exit_code=gl_static.exit_code if gl_static else None,
            gl_duration_s=gl_static.duration_s if gl_static else None,
            duration_delta_s=_duration_delta(
                gh_obs.duration_s if gh_obs else None,
                gl_static.duration_s if gl_static else None,
            ),
            parity=static_parity,
            note=static_note or "kontrakty statyczne (WLB_PROBES=jobs)",
            flavor="static",
            gl_runner=gl_static.runner if gl_static else None,
            gh_url=gh_obs.url if gh_obs else None,
            gl_url=gl_static.url if gl_static else None,
        )
    )

    for gl_name, (probe, split_note) in GL_OBSERVABILITY_SPLITS.items():
        gl_j = gl_by_key.get(probe)
        split_parity, note = _classify_gl_only_split(gl_j, split_note, stub_mode)
        rows.append(
            ParityRow(
                canonical_id=gl_name,
                workflow=".gitlab-ci.yml",
                gh_status="in 3.5" if gh_obs else "missing",
                gh_exit_code=None,
                gh_duration_s=None,
                gl_status=gl_j.status if gl_j else "missing",
                gl_exit_code=gl_j.exit_code if gl_j else None,
                gl_duration_s=gl_j.duration_s if gl_j else None,
                duration_delta_s=None,
                parity=split_parity,
                note=note,
                flavor=probe,
                gl_runner=gl_j.runner if gl_j else None,
                gh_url=gh_obs.url if gh_obs else None,
                gl_url=gl_j.url if gl_j else None,
            )
        )
    return rows


def _compare_sha(gh_sha: str | None, gl_sha: str | None) -> bool | None:
    if not gh_sha or not gl_sha:
        return None
    a, b = gh_sha.strip().lower(), gl_sha.strip().lower()
    if a == b:
        return True
    return min(len(a), len(b)) >= 7 and (a.startswith(b) or b.startswith(a))


def _compare_ref(gh_ref: str | None, gl_ref: str | None) -> bool | None:
    if not gh_ref or not gl_ref:
        return None
    return gh_ref.strip() == gl_ref.strip()


def _parse_child_ids(raw_ids: object) -> list[int]:
    result: list[int] = []
    if not isinstance(raw_ids, list):
        return result
    for raw in raw_ids:
        if isinstance(raw, bool):
            continue
        if isinstance(raw, int):
            cid = raw
        elif isinstance(raw, str) and raw.strip().isdigit():
            cid = int(raw.strip())
        else:
            continue
        if cid not in result:
            result.append(cid)
    return result


def build_parity_matrix(
    gh_grouped: dict[str, list[NormalizedJob]],
    gl_grouped: dict[str, list[NormalizedJob]],
    gh_meta: dict | None = None,
    gl_meta: dict | None = None,
    extra_gitlab_jobs: list[str] | None = None,
    stub_mode: bool = False,
) -> ParityReport:
    """Buduje pełną macierz parytetu dla 15 jobów `ci.yml` + `release`/`telemetry`/`retry`."""
    gh_meta = gh_meta or {}
    gl_meta = gl_meta or {}
    rows: list[ParityRow] = []
    counts = {"PASS": 0, "FAIL": 0, "MISSING": 0, "GH_ONLY": 0, "STUB": 0, "SKIP": 0, "PENDING": 0}

    gh_sha_raw = gh_meta.get("head_sha") or gh_meta.get("sha")
    gl_sha_raw = gl_meta.get("sha") or gl_meta.get("head_sha")
    gh_sha = str(gh_sha_raw) if gh_sha_raw else None
    gl_sha = str(gl_sha_raw) if gl_sha_raw else None
    sha_match = _compare_sha(gh_sha, gl_sha)

    gh_ref_raw = gh_meta.get("head_branch") or gh_meta.get("ref")
    gl_ref_raw = gl_meta.get("ref") or gl_meta.get("head_branch")
    gh_ref = str(gh_ref_raw) if gh_ref_raw else None
    gl_ref = str(gl_ref_raw) if gl_ref_raw else None
    ref_match = _compare_ref(gh_ref, gl_ref)

    obs_split_rows = _build_observability_split_rows(
        gh_grouped.get("observability", []),
        gl_grouped.get("observability", []),
        stub_mode=stub_mode,
    )
    bad_obs_splits = [r for r in obs_split_rows if r.parity in ("FAIL", "MISSING")]
    pend_obs_splits = [r for r in obs_split_rows if r.parity == "PENDING"]

    for spec in PARITY_JOBS:
        gh_agg = _aggregate_jobs(gh_grouped.get(spec.canonical_id))
        gl_agg = _aggregate_jobs(gl_grouped.get(spec.canonical_id))
        parity, note = _classify_parity(spec, gh_agg, gl_agg, stub_mode)
        if spec.canonical_id == "observability" and obs_split_rows and not stub_mode:
            if bad_obs_splits:
                parity = "FAIL"
                details = ", ".join(f"{r.canonical_id}={r.gl_status}" for r in bad_obs_splits)
                note = f"{note}; split #449 fail-closed: {details}".strip("; ")
            elif pend_obs_splits and parity == "PASS":
                parity = "PENDING"
                details = ", ".join(f"{r.canonical_id}={r.gl_status}" for r in pend_obs_splits)
                note = f"{note}; split #449 w toku: {details}".strip("; ")
        if sha_match is False and parity == "PASS":
            parity = "FAIL"
            note = f"{note}; SHA MISMATCH ({gh_sha} != {gl_sha})".strip("; ")
        counts[parity] = counts.get(parity, 0) + 1
        rows.append(
            ParityRow(
                canonical_id=spec.canonical_id,
                workflow=spec.workflow,
                gh_status=gh_agg.status if gh_agg else "missing",
                gh_exit_code=gh_agg.exit_code if gh_agg else None,
                gh_duration_s=gh_agg.duration_s if gh_agg else None,
                gl_status=gl_agg.status if gl_agg else "missing",
                gl_exit_code=gl_agg.exit_code if gl_agg else None,
                gl_duration_s=gl_agg.duration_s if gl_agg else None,
                duration_delta_s=_duration_delta(
                    gh_agg.duration_s if gh_agg else None,
                    gl_agg.duration_s if gl_agg else None,
                ),
                parity=parity,
                note=note,
                gl_runner=gl_agg.runner if gl_agg else None,
                gh_url=gh_agg.url if gh_agg else None,
                gl_url=gl_agg.url if gl_agg else None,
            )
        )

    flavor_rows = _build_flavor_rows(
        gh_grouped.get("integration", []),
        gl_grouped.get("integration", []),
        stub_mode=stub_mode,
    )
    if sha_match is False:
        for fr in flavor_rows:
            if fr.parity == "PASS":
                fr.parity = "FAIL"
                fr.note = f"{fr.note}; SHA MISMATCH ({gh_sha} != {gl_sha})".strip("; ")
    repo_raw = gh_meta.get("repository")
    repo_name = repo_raw.get("full_name") if isinstance(repo_raw, dict) else repo_raw
    child_ids = _parse_child_ids(gl_meta.get("child_pipeline_ids"))
    return ParityReport(
        gh_repo=str(repo_name or gh_meta.get("repo") or DEFAULT_GH_REPO),
        gl_project_id=str(gl_meta.get("project_id") or DEFAULT_GL_PROJECT_ID),
        gh_run_id=gh_meta.get("id"),
        gl_pipeline_id=gl_meta.get("id"),
        gl_child_pipeline_ids=child_ids,
        sha=gh_sha or gl_sha,
        gh_sha=gh_sha,
        gl_sha=gl_sha,
        sha_match=sha_match,
        ref=gh_ref or gl_ref,
        gh_ref=gh_ref,
        gl_ref=gl_ref,
        ref_match=ref_match,
        stub_mode=stub_mode,
        rows=rows,
        flavor_rows=flavor_rows,
        observability_split_rows=obs_split_rows,
        extra_gitlab_jobs=sorted(set(extra_gitlab_jobs or [])),
        summary=counts,
    )


def _fmt_cell(status: str, exit_code: int | None, duration_s: float | None, url: str | None = None) -> str:
    code_txt = f"rc={exit_code}" if exit_code is not None else "rc=—"
    time_txt = f"{duration_s:.1f}s" if duration_s is not None else "—"
    label = f"[{status}]({url})" if url else status
    return f"{label} ({code_txt}, {time_txt})"


def _fmt_delta(delta_s: float | None) -> str:
    if delta_s is None:
        return "—"
    sign = "+" if delta_s > 0 else ""
    return f"{sign}{delta_s:.1f}s"


def render_markdown(report: ParityReport) -> str:
    """Renderuje czytelny raport Markdown z macierzą parytetu i listą rozbieżności."""
    gl_desc = (
        f"STUB (CI w projekcie `{report.gl_project_id}` nieuruchomione)"
        if report.stub_mode
        else f"pipeline `#{report.gl_pipeline_id}` (projekt `{report.gl_project_id}`)"
    )
    if report.gl_child_pipeline_ids and not report.stub_mode:
        child_txt = ", ".join(f"`#{cid}`" for cid in report.gl_child_pipeline_ids)
        gl_desc += f" + child {child_txt}"
    gh_desc = f"run `#{report.gh_run_id}` (`{report.gh_repo}`)" if report.gh_run_id else f"`{report.gh_repo}`"
    sha_line = f"- **Ref / SHA:** `{report.ref or '—'}` @ `{report.sha or '—'}`"
    if report.sha_match is False:
        sha_line = (
            f"- **Ref / SHA:** `{report.ref or '—'}` | **⚠️ SHA MISMATCH:** GH `{report.gh_sha}` != GL `{report.gl_sha}`"
        )
    elif report.gh_sha and report.gl_sha:
        sha_line = f"- **Ref / SHA:** `{report.ref or '—'}` @ `{report.gh_sha}` (GH == GL)"
    if report.ref_match is False:
        sha_line += f" *(⚠️ REF MISMATCH: GH `{report.gh_ref}` != GL `{report.gl_ref}`)*"

    header = [
        "# Raport parytetu dual-run: GitHub Actions <-> GitLab CI",
        "",
        f"- **GitHub Actions:** {gh_desc}",
        f"- **GitLab CI:** {gl_desc}",
        sha_line,
        "- **Podsumowanie:** "
        + ", ".join(
            f"{k}={report.summary.get(k, 0)}" for k in ("PASS", "FAIL", "MISSING", "GH_ONLY", "STUB", "SKIP", "PENDING")
        ),
        "",
        "| Job | Workflow | GitHub Actions | GitLab CI | Runner (GL) | Δ czasu | Parytet | Przyczyna / Uwagi |",
        "|---|---|---|---|---|---:|---|---|",
    ]
    planned_runner_states = ("MISSING", "FAIL", "STUB", "PENDING")
    body = [
        "| `{id}` | `{wf}` | {gh} | {gl} | {runner} | {delta} | **{parity}** | {note} |".format(
            id=r.canonical_id,
            wf=r.workflow,
            gh=_fmt_cell(r.gh_status, r.gh_exit_code, r.gh_duration_s, r.gh_url),
            gl=_fmt_cell(r.gl_status, r.gl_exit_code, r.gl_duration_s, r.gl_url),
            runner=(
                f"`{r.gl_runner}`"
                if r.gl_runner
                else (GITLAB_RUNNER_PLAN.get(r.canonical_id, "—") if r.parity in planned_runner_states else "—")
            ),
            delta=_fmt_delta(r.duration_delta_s),
            parity=r.parity,
            note=r.note or "—",
        )
        for r in report.rows
    ]
    lines = [*header, *body, ""]

    if report.observability_split_rows:
        lines.extend(
            [
                "## Rozbicie `observability` (GitLab-only split, #449)",
                "",
                "| Job (GL) | GitHub Actions | GitLab CI | Runner (GL) | Klasyfikacja | Uwagi |",
                "|---|---|---|---|---|---|",
            ]
        )
        for sr in report.observability_split_rows:
            gh_cell = (
                _fmt_cell(sr.gh_status, sr.gh_exit_code, sr.gh_duration_s, sr.gh_url)
                if sr.canonical_id == "observability"
                else (f"[in 3.5]({sr.gh_url})" if sr.gh_url else sr.gh_status)
            )
            gl_cell = _fmt_cell(sr.gl_status, sr.gl_exit_code, sr.gl_duration_s, sr.gl_url)
            runner_cell = f"`{sr.gl_runner}`" if sr.gl_runner else "—"
            lines.append(
                f"| `{sr.canonical_id}` | {gh_cell} | {gl_cell} | {runner_cell} | **{sr.parity}** | {sr.note or '—'} |"
            )
        lines.append("")

    if report.flavor_rows:
        lines.extend(
            [
                "## Rozbicie macierzy `integration` per flavor",
                "",
                "| Flavor | GitHub Actions | GitLab CI | Δ czasu | Parytet | Uwagi |",
                "|---|---|---|---:|---|---|",
            ]
        )
        for fr in report.flavor_rows:
            lines.append(
                f"| `{fr.flavor}` | {_fmt_cell(fr.gh_status, fr.gh_exit_code, fr.gh_duration_s, fr.gh_url)} | "
                f"{_fmt_cell(fr.gl_status, fr.gl_exit_code, fr.gl_duration_s, fr.gl_url)} | "
                f"{_fmt_delta(fr.duration_delta_s)} | **{fr.parity}** | {fr.note or '—'} |"
            )
        lines.append("")

    if report.extra_gitlab_jobs:
        extras = ", ".join(f"`{j}`" for j in report.extra_gitlab_jobs)
        lines.extend([f"**Dodatkowe joby pomocnicze w GitLabie:** {extras}", ""])

    divergences = [r for r in report.rows if r.parity in ("FAIL", "MISSING")]
    if divergences:
        lines.extend(["## Rozbieżności i braki", ""])
        for d in divergences:
            lines.append(f"- **{d.canonical_id}** (`{d.parity}`): {d.note or 'wymaga analizy'}")
        lines.append("")

    gh_only_note = (
        "> Status `GH_ONLY` dotyczy wyłącznie etapów GitHub-only obecnych w porównywanym runie GH; "
        "etapy nieuruchomione w tym runie (np. `retry` bez `--gh-extra-run-id`) mają status `SKIP`. "
        "Dla `telemetry` (`main`, `ci-observability.yml`), `release` (tagi `v*`, `release.yml`) i "
        "`retry` (`ci-retry.yml`) podaj `--gh-extra-run-id` (dla skanu `retry-scan` w GL także "
        "`--gl-extra-pipeline-id`)."
    )
    gh_only_rows = [r for r in report.rows if r.parity == "GH_ONLY"]
    if gh_only_rows:
        lines.extend(
            [
                "## Etapy GitHub-only (bez odpowiednika 1:1 w GitLab)",
                "",
                gh_only_note,
                "",
            ]
        )
        for g in gh_only_rows:
            lines.append(f"- **{g.canonical_id}** (`GH_ONLY`): {g.note}")
        lines.append("")
    else:
        lines.extend([gh_only_note, ""])

    return "\n".join(lines)


def _load_json_file(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Dual-run parity harness: GitHub Actions <-> GitLab CI")
    p.add_argument("--repo", default=DEFAULT_GH_REPO, help="Repozytorium GitHub (OWNER/REPO)")
    p.add_argument("--gh-run-id", type=int, help="ID głównego przebiegu ci.yml w GitHub Actions")
    p.add_argument(
        "--gh-extra-run-id",
        type=int,
        action="append",
        default=[],
        help="Dodatkowy run GH (release / ci-observability.yml dla telemetry na main / retry)",
    )
    p.add_argument("--gh-json", type=Path, help="Lokalny plik JSON z jobami GitHub Actions (offline)")
    p.add_argument("--gl-project-id", default=DEFAULT_GL_PROJECT_ID, help="ID projektu GitLab (domyślnie 62)")
    p.add_argument("--gl-pipeline-id", type=int, help="ID pipeline'u GitLab")
    p.add_argument(
        "--gl-extra-pipeline-id",
        type=int,
        action="append",
        default=[],
        help="Dodatkowy ID pipeline'u GitLab (np. cykliczny skan retry-scan z WLB_RETRY_SCAN=1)",
    )
    p.add_argument(
        "--gl-child-pipeline-id",
        type=int,
        action="append",
        default=[],
        help="Dodatkowy ID potoku podrzędnego GitLab (np. etap 5 z gitlab_stage5.py)",
    )
    p.add_argument("--gl-ref", help="Referencja/gałąź GitLab (nadpisanie dla --gl-runbook)")
    p.add_argument("--gl-json", type=Path, help="Lokalny plik JSON z jobami GitLab CI (offline)")
    p.add_argument(
        "--gl-child-json",
        type=Path,
        action="append",
        default=[],
        help="Dodatkowy plik JSON potoku podrzędnego GitLab (offline)",
    )
    p.add_argument("--gl-runbook", type=Path, help="Tabela markdown z RB-runnery-testy.md (np. #9089)")
    p.add_argument("--gitlab-stub", action="store_true", help="Wymuś tryb stub dla GitLaba (zanim CI 62 ruszy)")
    p.add_argument("--out", type=Path, help="Ścieżka zapisu raportu Markdown (domyślnie stdout)")
    p.add_argument("--json-out", type=Path, help="Opcjonalny zapis surowej macierzy JSON")
    p.add_argument("--strict", action="store_true", help="Zwróć kod 1 także przy statusach MISSING lub STUB")
    return p


def main(
    argv: list[str] | None = None,
    run_cli: Callable[[list[str]], object] = _run_cli_json,
) -> int:
    args = build_arg_parser().parse_args(argv)
    unmapped_gh: list[str] = []

    stub_mode = bool(
        args.gitlab_stub
        or (
            args.gl_pipeline_id is None
            and not args.gl_extra_pipeline_id
            and not args.gl_json
            and not args.gl_runbook
            and not args.gl_child_json
            and not args.gl_child_pipeline_id
        )
    )
    try:
        if args.gh_json:
            raw_gh = _load_json_file(args.gh_json)
            gh_grouped, unmapped_gh = parse_github_jobs(raw_gh)
            gh_meta = raw_gh.get("run", {}) if isinstance(raw_gh, dict) else {}
            gh_meta.setdefault("repo", args.repo)
            if args.gh_run_id:
                gh_meta.setdefault("id", args.gh_run_id)
        elif args.gh_run_id is not None:
            gh_grouped, gh_meta, unmapped_gh = fetch_github_run(
                args.repo,
                args.gh_run_id,
                args.gh_extra_run_id,
                run_cli=run_cli,
            )
        else:
            gh_grouped, gh_meta = {}, {"repo": args.repo}

        if args.gl_json or args.gl_child_json:
            raw_gl = _load_json_file(args.gl_json) if args.gl_json else {}
            raw_jobs_list = _extract_gl_job_list(raw_gl)
            child_ids: list[int] = []
            for child_path in args.gl_child_json:
                child_payload = _load_json_file(child_path)
                raw_jobs_list.extend(_extract_gl_job_list(child_payload))
                if isinstance(child_payload, dict):
                    cp_meta = child_payload.get("pipeline", {})
                    if isinstance(cp_meta, dict):
                        child_ids.extend(_parse_child_ids([cp_meta.get("id")]))
            gl_grouped, extra_gl = parse_gitlab_jobs(raw_jobs_list)
            gl_meta = raw_gl.get("pipeline", {}) if isinstance(raw_gl, dict) else {}
            gl_meta.setdefault("project_id", args.gl_project_id)
            if args.gl_pipeline_id:
                gl_meta.setdefault("id", args.gl_pipeline_id)
            if child_ids:
                gl_meta["child_pipeline_ids"] = [*_parse_child_ids(gl_meta.get("child_pipeline_ids")), *child_ids]
        elif args.gl_runbook:
            gl_grouped, gl_meta, extra_gl = parse_gitlab_runbook_table(
                args.gl_runbook.read_text(encoding="utf-8"),
                pipeline_id=args.gl_pipeline_id,
                ref=args.gl_ref,
            )
            gl_meta["project_id"] = args.gl_project_id
        else:
            gl_grouped, gl_meta, extra_gl = fetch_gitlab_pipeline(
                args.gl_project_id,
                args.gl_pipeline_id,
                stub=stub_mode,
                child_pipeline_ids=args.gl_child_pipeline_id,
                extra_pipeline_ids=args.gl_extra_pipeline_id,
                run_cli=run_cli,
            )
    except (ParityCliError, ValueError, OSError) as exc:
        print(f"Błąd pobierania lub parsowania danych CI: {exc}", file=sys.stderr)
        return 2

    if unmapped_gh:
        extra_gl = [*extra_gl, *(f"gh:{name}" for name in unmapped_gh)]

    report = build_parity_matrix(
        gh_grouped,
        gl_grouped,
        gh_meta=gh_meta,
        gl_meta=gl_meta,
        extra_gitlab_jobs=extra_gl,
        stub_mode=stub_mode,
    )
    markdown = render_markdown(report)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(markdown, encoding="utf-8")
    else:
        sys.stdout.write(markdown)

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if report.sha_match is False or report.summary.get("FAIL", 0) > 0:
        return 1
    if args.strict and (report.summary.get("MISSING", 0) > 0 or report.summary.get("STUB", 0) > 0):
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
