"""Minimalny adapter GitLaba dla telemetrii, retry i mostka statusów (#25, WP5).

Nie udaje GitHub Actions: normalizuje pipeline/joby GitLaba do kształtu, który już rozumieją
`ci_telemetry.py`, `ci_failures.py` i `gitlab_status_bridge.py`. Dzięki temu logika OTLP,
klasyfikacji błędów i mapowania statusów nie jest duplikowana.

Aktywacja tokenu jest poza tym modułem: `GITLAB_TOKEN` (protected) albo `CI_JOB_TOKEN` czytane
są tylko wtedy, gdy wywołujący rzeczywiście chce iść do API. Testy wstrzykują `fetch`, więc nie
dotykają sieci.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from collections import Counter

DEFAULT_GITLAB_API = "https://tanuki.gumed.edu.pl/api/v4"
DEFAULT_PROJECT_ID = "62"
MERGE_REQUEST_REF = re.compile(r"^refs/merge-requests/(\d+)/(?:head|merge)$")

# GitLab -> znormalizowany wynik w stylu GitHub Actions.
STATUS_TO_CONCLUSION = {
    "success": "success",
    "failed": "failure",
    "canceled": "cancelled",
    "cancelled": "cancelled",
    "skipped": "skipped",
    "manual": "neutral",
    "blocked": "failure",
    "running": "in_progress",
    "pending": "queued",
    "created": "queued",
    "waiting_for_resource": "queued",
    "preparing": "queued",
    "scheduled": "queued",
}


class GitLabError(RuntimeError):
    """Błąd API GitLaba lub nieoczekiwany kształt odpowiedzi."""


def _has_token_header(headers: dict | None) -> bool:
    """Czy w nagłówkach jest już token GitLaba? Nazwy porównujemy bez wielkości liter."""
    return any(name.lower() in ("private-token", "job-token") for name in (headers or {}))


def http_json(url: str, token: str | None, data: bytes | None = None, headers: dict | None = None):
    """Wywołanie GitLab API; tylko http(s).

    `PRIVATE-TOKEN` dla PAT, `JOB-TOKEN` dla `CI_JOB_TOKEN`; gdy nagłówek tokenu jest już
    w `headers` (np. z `GitLab`), nie dopisujemy drugiego.
    """
    if not url.startswith(("https://", "http://")):
        raise ValueError(f"dozwolone tylko http(s): {url}")
    headers = headers or {}
    req = urllib.request.Request(url, data=data, headers=headers)  # noqa: S310 - sprawdzone wyżej
    if token and not _has_token_header(headers):
        req.add_header("PRIVATE-TOKEN", token)
    req.add_header("Accept", "application/json")
    # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310  # nosec B310
        body = resp.read()
    return json.loads(body) if body else {}


def http_text(url: str, token: str | None, headers: dict | None = None) -> str | None:
    """Pobiera surowy tekst/artefakt z GitLab API; 404/410 -> None, tylko http(s)."""
    if not url.startswith(("https://", "http://")):
        raise ValueError(f"dozwolone tylko http(s): {url}")
    headers = dict(headers or {})
    req = urllib.request.Request(url, headers=headers)  # noqa: S310 - sprawdzone wyżej
    if token and not _has_token_header(headers):
        req.add_header("PRIVATE-TOKEN", token)
    try:
        # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
        with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310  # nosec B310
            body = resp.read()
    except urllib.error.HTTPError as exc:
        if exc.code in (404, 410):
            return None
        raise
    return body.decode("utf-8", errors="replace")


def guard_jsonl_to_annotations(raw_text: str | None) -> list[dict]:
    """Konwertuje `build/ci-logs/guard.jsonl` na adnotacje fail-closed dla `classify_job`.

    Tylko nieopcjonalne (`optional != True`) nieudane wpisy ze statusem/kategorią `INFRA`
    bez żadnego `OOM`, `TIMEOUT` ani `FAIL` mogą oznaczyć job jako `infra`.
    Uszkodzony JSON albo brak wpisu błędu → `[]` (zostaje jako `test`, bez retry).
    """
    if not raw_text or not raw_text.strip():
        return []
    entries: list[dict] = []
    for line in raw_text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            return []
        if not isinstance(item, dict):
            return []
        entries.append(item)

    failures: list[tuple[str, str, str]] = []
    for item in entries:
        if item.get("optional") is True:
            continue
        cat = str(item.get("category") or item.get("status") or "").strip().upper()
        if not cat and item.get("infra") is True:
            cat = "INFRA"
        if cat in ("", "OK"):
            continue
        name = str(item.get("name") or "guard")
        code = item.get("exit_code")
        failures.append((cat, name, f"guard.jsonl category={cat} exit_code={code}"))

    if not failures:
        return []
    # Priorytet anty-maskujący: OOM > TIMEOUT > FAIL (test) > INFRA.
    for target, prefix in (("OOM", "OOM"), ("TIMEOUT", "TIMEOUT")):
        matched = [f for f in failures if f[0] == target]
        if matched:
            return [{"title": f"{prefix}: {name}", "message": msg} for _, name, msg in matched]
    if any(cat != "INFRA" for cat, _, _ in failures):
        return []
    return [{"title": f"INFRA: {name}", "message": msg} for _, name, msg in failures]


def conclusion(status: str | None) -> str:
    """Mapuje status GitLaba na `conclusion` GitHub Actions; nieznany status = `failure`."""
    return STATUS_TO_CONCLUSION.get(status or "", "failure")


def _iso(value: str | None) -> str | None:
    return value or None


class GitLab:
    """Cienki klient GitLaba z normalizacją do kontraktu telemetrii/diagnozy."""

    def __init__(
        self,
        base_url: str | None = None,
        project_id: str | int | None = None,
        token: str | None = None,
        fetch=http_json,
        token_header: str | None = None,
        fetch_text=None,
        token_env: str | None = None,
    ):
        self.base_url = (base_url or os.environ.get("CI_API_V4_URL") or DEFAULT_GITLAB_API).rstrip("/")
        self.project_id = str(project_id or os.environ.get("CI_PROJECT_ID") or DEFAULT_PROJECT_ID)
        if token is not None:
            self.token = token
            if token_header:
                self.token_header = token_header
            elif token == os.environ.get("CI_JOB_TOKEN"):
                self.token_header = "JOB-TOKEN"  # noqa: S105
            else:
                self.token_header = "PRIVATE-TOKEN"  # noqa: S105
        elif token_env is not None:
            # Dedykowana zmienna (np. GITLAB_RETRY_TOKEN) — nie spadamy do GITLAB_TOKEN (read_api).
            self.token = os.environ.get(token_env) or None
            if token_header:
                self.token_header = token_header
            elif token_env == "CI_JOB_TOKEN":  # noqa: S105
                self.token_header = "JOB-TOKEN"  # noqa: S105
            else:
                self.token_header = "PRIVATE-TOKEN"  # noqa: S105
        elif os.environ.get("GITLAB_TOKEN"):
            # PAT ma szerszy zakres API (m.in. MR/status bridge); w CI ma pierwszeństwo,
            # dopóki projekt 62 nie potwierdzi dostępu CI_JOB_TOKEN do API pipeline'ów/jobów.
            self.token = os.environ["GITLAB_TOKEN"]
            self.token_header = "PRIVATE-TOKEN"  # noqa: S105
        elif os.environ.get("CI_JOB_TOKEN"):
            self.token = os.environ["CI_JOB_TOKEN"]
            self.token_header = "JOB-TOKEN"  # noqa: S105
        else:
            self.token = None
            self.token_header = "PRIVATE-TOKEN"  # noqa: S105
        self.fetch = fetch
        if fetch_text is not None:
            self.fetch_text = fetch_text
        elif fetch is http_json:
            self.fetch_text = http_text
        else:
            self.fetch_text = None

    def _headers(self) -> dict[str, str]:
        return {self.token_header: self.token} if self.token else {}

    def get_text(self, path: str) -> str | None:
        if self.fetch_text is None:
            return None
        url = f"{self.base_url}/projects/{self.project_id}/{path}"
        try:
            return self.fetch_text(url, self.token, headers=self._headers())
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise GitLabError(f"GitLab API {path}: {exc}") from exc

    def get(self, path: str):
        url = f"{self.base_url}/projects/{self.project_id}/{path}"
        try:
            return self.fetch(url, self.token, headers=self._headers())
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise GitLabError(f"GitLab API {path}: {exc}") from exc

    def post(self, path: str):
        url = f"{self.base_url}/projects/{self.project_id}/{path}"
        try:
            return self.fetch(url, self.token, b"{}", headers=self._headers())
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise GitLabError(f"GitLab API {path}: {exc}") from exc

    def pipeline(self, pipeline_id: int | str) -> dict:
        return self.get(f"pipelines/{pipeline_id}")

    def latest_pipeline(self, sha: str) -> dict | None:
        """Najnowszy pipeline dla SHA; GitLab filtruje po `sha`."""
        data = self.get(f"pipelines?sha={sha}&order_by=id&sort=desc&per_page=1")
        if isinstance(data, list) and data:
            return data[0]
        return None

    def merge_request(self, iid: int | str) -> dict:
        return self.get(f"merge_requests/{iid}")

    def _normalize_run(self, p: dict) -> dict:
        ref = p.get("ref") or ""
        head_branch = ref
        head_sha = p.get("sha")
        match = MERGE_REQUEST_REF.match(ref)
        if match:
            mr = self.merge_request(match.group(1))
            head_branch = mr.get("source_branch") or ref
            head_sha = (mr.get("diff_refs") or {}).get("head_sha") or mr.get("sha") or head_sha
        return {
            "id": p["id"],
            "name": f"GitLab pipeline #{p['id']}",
            "run_number": p.get("iid", p["id"]),
            "run_attempt": 1,
            "workflow_id": self.project_id,
            "conclusion": conclusion(p.get("status")),
            "event": p.get("source"),
            "head_branch": head_branch,
            "head_sha": head_sha,
            "html_url": p.get("web_url"),
            "created_at": p.get("created_at"),
            "run_started_at": _iso(p.get("started_at")) or p.get("created_at"),
            "updated_at": _iso(p.get("finished_at")) or p.get("updated_at") or p.get("created_at"),
            "repository": {"full_name": self.project_id},
            "runbook_url": None,  # GitLab: raport użyje ścieżki względnej, nie github.com
            "status": p.get("status"),
        }

    def run(self, pipeline_id: int | str) -> dict:
        return self._normalize_run(self.pipeline(pipeline_id))

    def _normalize_jobs(self, raw_jobs: list[dict], pipeline_id: int | str) -> list[dict]:
        return [
            {
                "id": j["id"],
                "pipeline_id": pipeline_id,
                "name": j["name"],
                "conclusion": conclusion(j.get("status")),
                "created_at": j.get("created_at"),
                "started_at": j.get("started_at"),
                "completed_at": j.get("finished_at"),
                "runner_name": (j.get("runner") or {}).get("description"),
                "html_url": j.get("web_url"),
                "steps": [],
                "status": j.get("status"),
                "failure_reason": j.get("failure_reason"),
                "allow_failure": bool(j.get("allow_failure")),
            }
            for j in raw_jobs
        ]

    def jobs(self, pipeline_id: int | str, attempt: int = 1) -> list[dict]:
        del attempt  # GitLab nie ma numeru próby w tym samym znaczeniu co GitHub
        data = self.get(f"pipelines/{pipeline_id}/jobs?per_page=100")
        jobs = data if isinstance(data, list) else data.get("jobs", [])
        return self._normalize_jobs(jobs, pipeline_id)

    def bridges(self, pipeline_id: int | str) -> list[dict]:
        data = self.get(f"pipelines/{pipeline_id}/bridges?per_page=100")
        return data if isinstance(data, list) else data.get("bridges", [])

    def jobs_with_bridges(self, pipeline_id: int | str, attempt: int = 1) -> list[dict]:
        """Zwraca joby pipeline'u oraz rekurencyjnie joby z child pipelines (`bridges`)."""
        del attempt
        collected: list[dict] = []
        visited: set[str] = set()

        def walk(pid: int | str) -> None:
            key = str(pid)
            if key in visited:
                return
            visited.add(key)
            collected.extend(self.jobs(pid))
            for bridge in self.bridges(pid):
                downstream = bridge.get("downstream_pipeline")
                if isinstance(downstream, dict) and downstream.get("id") is not None:
                    walk(downstream["id"])
                elif conclusion(bridge.get("status")) not in ("success", "skipped", "neutral") and not bridge.get(
                    "allow_failure"
                ):
                    collected.extend(self._normalize_jobs([bridge], pid))

        walk(pipeline_id)
        return collected

    def is_retried(self, pipeline_id: int | str) -> bool:
        """Wykrywa wcześniejsze ponowienie przez duplikat nazwy w `jobs?include_retried=true`.

        Tanuki (GitLab 19.6.1) nie zwiększa `run_attempt` i nie zwraca pola `retried` w JSON joba,
        więc jedynym pewnym sygnałem jest powtórzona nazwa joba w historii jednego pipeline'u
        (`Counter(name) >= 2`), sprawdzana w parent oraz child pipelines.
        """
        visited: set[str] = set()

        def walk(pid: int | str) -> bool:
            key = str(pid)
            if key in visited:
                return False
            visited.add(key)
            data = self.get(f"pipelines/{pid}/jobs?include_retried=true&per_page=100")
            raw_jobs = data if isinstance(data, list) else data.get("jobs", [])
            counts = Counter(j.get("name") for j in raw_jobs if j.get("name"))
            if any(count >= 2 for count in counts.values()) or any(bool(j.get("retried")) for j in raw_jobs):
                return True
            for bridge in self.bridges(pid):
                downstream = bridge.get("downstream_pipeline")
                if isinstance(downstream, dict) and downstream.get("id") is not None and walk(downstream["id"]):
                    return True
            return False

        return walk(pipeline_id)

    def history(self, workflow_id: int | str | None, limit: int) -> list[dict]:
        del workflow_id  # projekt jest już w `self.project_id`
        data = self.get(f"pipelines?per_page={limit}&order_by=id&sort=desc")
        pipelines = data if isinstance(data, list) else data.get("pipelines", [])
        # Lista pipeline'ów ma już status/ref/SHA; nie dublujemy GET /pipelines/:id.
        return [{"run": self._normalize_run(p), "jobs": self.jobs(p["id"])} for p in pipelines]

    def latest_sha(self, ref: str) -> str:
        match = MERGE_REQUEST_REF.match(ref)
        if match:
            mr = self.merge_request(match.group(1))
            head = (mr.get("diff_refs") or {}).get("head_sha") or mr.get("sha")
            if head:
                return head
            raise GitLabError(f"MR !{match.group(1)} nie ma head_sha")
        data = self.get(f"repository/commits?ref_name={ref}&per_page=1")
        commits = data if isinstance(data, list) else data.get("commits", [])
        if not commits:
            raise GitLabError(f"brak commita dla ref={ref}")
        return commits[0]["id"]

    def annotations(self, job: dict) -> list[dict]:
        """Dla nieudanego `script_failure` czyta artefakt `build/ci-logs/guard.jsonl`."""
        if (
            not job.get("id")
            or job.get("conclusion") != "failure"
            or job.get("allow_failure")
            or job.get("failure_reason") != "script_failure"
        ):
            return []
        raw_text = self.get_text(f"jobs/{job['id']}/artifacts/build/ci-logs/guard.jsonl")
        return guard_jsonl_to_annotations(raw_text)

    def failed_pipelines(self, limit: int = 10) -> list[dict]:
        """Zwraca ostatnie nieudane pipeline'y projektu (do cyklicznego skanu retry)."""
        data = self.get(f"pipelines?status=failed&order_by=id&sort=desc&per_page={int(limit)}")
        return data if isinstance(data, list) else data.get("pipelines", [])

    def retry_failed(self, pipeline_id: int | str) -> None:
        """Ponawia nieudane joby pipeline'u (API GitLaba; tylko w trusted kontekście)."""
        self.post(f"pipelines/{pipeline_id}/retry")
