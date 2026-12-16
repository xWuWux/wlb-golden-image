#!/usr/bin/env python3
"""Diagnoza nieudanego przebiegu CI i decyzja o automatycznym ponowieniu.

Każdy nieudany job dostaje kategorię i ścieżkę z docs/ci-runbook.md:
  test       błąd testu lub narzędzia — wymaga poprawki kodu, bez ponawiania
  oom        strażnik (ci/guard.sh) zabił proces po przekroczeniu limitu pamięci
  timeout    przekroczony limit czasu (strażnik albo timeout-minutes joba)
  infra      runner przerwał job bez błędu testu ("The operation was canceled", utrata runnera)
             albo przejściowy błąd sieci/usługi zewnętrznej (HTTP 5xx, timeout, DNS, limit API)
  cancelled  anulowane: nowszy commit w PR albo ręcznie

Automatyczne ponowienie (tylko nieudane joby, jeden raz) wyłącznie dla kategorii infra, i tylko gdy
przebieg dotyczy najnowszego commita gałęzi.

    python3 ci/ci_failures.py diagnose --repo OWNER/REPO --run-id ID
    python3 ci/ci_failures.py retry    --repo OWNER/REPO --run-id ID   # diagnoza + ewentualne ponowienie
"""

from __future__ import annotations

import argparse
import os
import re
import sys

from ci_context import context as ci_context
from ci_gitlab import GitLab, GitLabError

from ci_telemetry import API, GitHub

RUNBOOK = "docs/ci-runbook.md"
GATE_JOB = "Gotowe do code review"  # bramka końcowa — jej niepowodzenie to skutek, nie przyczyna
CATEGORIES = {
    "test": ("Błąd testu lub narzędzia", "popraw kod — logi kroku i artefakty joba"),
    "oom": ("Brak pamięci (strażnik zabił proces)", "zmniejsz zużycie albo podnieś limit --memory"),
    "timeout": ("Przekroczony limit czasu", "sprawdź, na czym proces utknął; podnieś limit tylko z uzasadnieniem"),
    "infra": ("Awaria infrastruktury (runner lub usługa zewnętrzna)", "automatyczne ponowienie raz; potem runbook"),
    "cancelled": ("Anulowane (nowszy commit albo ręcznie)", "nic — liczy się najnowszy przebieg"),
}
INFRA_MESSAGES = ("The operation was canceled", "lost communication", "shutdown signal", "runner has received")
# przejściowe błędy sieci i usług zewnętrznych (pobieranie narzędzi, API) — nie wynikają z kodu
TRANSIENT_NETWORK = re.compile(
    r"status code 5\d\d|HTTP 5\d\d|\b50[234]\b|ETIMEDOUT|ECONNRESET|ENOTFOUND|ECONNREFUSED|socket hang up"
    r"|Could not resolve host|Temporary failure in name resolution|Connection timed out|TLS handshake timeout"
    r"|rate limit exceeded|secondary rate limit",
    re.IGNORECASE,
)


def classify_job(job: dict, annotations: list[dict], run_conclusion: str | None) -> str | None:
    conclusion = job.get("conclusion")
    if conclusion in (None, "success", "skipped", "neutral"):
        return None
    # allow_failure w GitLabie nie blokuje pipeline'u; nie może udawać realnej porażki.
    if job.get("allow_failure") and conclusion not in ("success", "skipped", "neutral"):
        return None
    titles = [a.get("title") or "" for a in annotations]
    messages = [a.get("message") or "" for a in annotations]
    reason = job.get("failure_reason") or ""
    if reason == "runner_system_failure" or any(t.startswith("INFRA:") for t in titles):
        return "infra"
    if reason == "stuck_or_timeout_failure":
        return "timeout"
    if any(t.startswith("OOM:") for t in titles):
        return "oom"
    if conclusion == "timed_out" or any(t.startswith("TIMEOUT:") for t in titles):
        return "timeout"
    if conclusion == "cancelled" and run_conclusion == "cancelled":
        return "cancelled"
    steps = job.get("steps") or []
    step_failed = any(s.get("conclusion") == "failure" for s in steps)
    step_cancelled = any(s.get("conclusion") == "cancelled" for s in steps)
    infra_msg = any(m in msg for msg in messages for m in INFRA_MESSAGES)
    if (step_cancelled or infra_msg or conclusion == "cancelled") and not step_failed:
        return "infra"
    if any(TRANSIENT_NETWORK.search(msg) for msg in messages):
        return "infra"
    return "test"


def diagnose(gh: GitHub, run: dict, jobs: list[dict]) -> list[dict]:
    rows = []
    for job in jobs:
        if job["name"] == GATE_JOB:
            continue
        annotations = (
            gh.annotations(job)
            if hasattr(gh, "annotations")
            else (gh.fetch(f"{job['check_run_url']}/annotations", gh.token) if job.get("check_run_url") else [])
        )
        category = classify_job(job, annotations, run.get("conclusion"))
        if category:
            failed_step = next(
                (s["name"] for s in job.get("steps") or [] if s.get("conclusion") in ("failure", "cancelled")), "—"
            )
            row = {"job": job["name"], "category": category, "step": failed_step, "url": job.get("html_url")}
            if "pipeline_id" in job:
                row["pipeline_id"] = job["pipeline_id"]
            rows.append(row)
    return rows


def should_retry(gh: GitHub, run: dict, rows: list[dict]) -> tuple[bool, str]:
    if not rows:
        return False, "brak nieudanych jobów"
    if run.get("run_attempt", 1) >= 2:
        return False, "przebieg był już ponawiany — dalej ręcznie według runbooka"
    if hasattr(gh, "is_retried") and gh.is_retried(run["id"]):
        return False, "przebieg był już ponawiany — dalej ręcznie według runbooka"
    if run.get("conclusion") == "cancelled":
        return False, "przebieg anulowany"
    categories = {r["category"] for r in rows}
    if not categories <= {"infra"}:
        return False, "są błędy inne niż awaria infrastruktury (" + ", ".join(sorted(categories - {"infra"})) + ")"
    latest = (
        gh.latest_sha(run["head_branch"])
        if hasattr(gh, "latest_sha")
        else gh.get(f"branches/{run['head_branch']}")["commit"]["sha"]
    )
    if latest != run["head_sha"]:
        return False, "gałąź ma nowszy commit — liczy się jego przebieg"
    return True, "tylko awaria infrastruktury na najnowszym commicie"


def report(run: dict, rows: list[dict], decision: tuple[bool, str] | None) -> str:
    repo, sha = run.get("repository", {}).get("full_name"), run.get("head_sha")
    runbook = run.get("runbook_url") or (
        f"https://github.com/{repo}/blob/{sha}/{RUNBOOK}" if repo and "/" in repo and sha else RUNBOOK
    )
    lines = [f"## Diagnoza przebiegu {run.get('name')} #{run.get('run_number', run['id'])}", ""]
    if not rows:
        return "\n".join([*lines, "Brak nieudanych jobów.", ""])
    lines += ["| Job | Kategoria | Krok | Co dalej |", "|---|---|---|---|"]
    for r in rows:
        label, action = CATEGORIES[r["category"]]
        lines.append(
            f"| [{r['job']}]({r['url']}) | {label} | {r['step']} | {action} ([runbook]({runbook}#{r['category']})) |"
        )
    if decision is not None:
        lines += ["", f"**Automatyczne ponowienie: {'TAK' if decision[0] else 'NIE'}** — {decision[1]}."]
    return "\n".join(lines) + "\n"


def _process_pipeline(
    provider: GitHub | GitLab,
    run_id: int,
    platform: str,
    repo: str | None,
    do_retry: bool,
) -> tuple[str, bool]:
    """Diagnozuje pojedynczy przebieg/pipeline i opcjonalnie zleca ponowienie infra."""
    run = provider.run(run_id)
    attempt = run.get("run_attempt", 1)
    raw_jobs = (
        provider.jobs_with_bridges(run_id, attempt)
        if hasattr(provider, "jobs_with_bridges")
        else provider.jobs(run_id, attempt)
    )
    rows = diagnose(provider, run, raw_jobs)
    decision = should_retry(provider, run, rows) if do_retry else None
    text = report(run, rows, decision)
    retried = False
    if decision and decision[0]:
        if platform == "gitlab":
            target_ids = list(dict.fromkeys(r.get("pipeline_id") or run_id for r in rows))
            for pid in target_ids:
                provider.retry_failed(pid)
        else:
            provider.fetch(
                f"{API}/repos/{repo}/actions/runs/{run_id}/rerun-failed-jobs",
                provider.token,
                b"{}",
            )
        retried = True
    return text, retried


def main(argv=None, gh: GitHub | GitLab | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["diagnose", "retry", "scan"])
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"))
    parser.add_argument("--run-id", type=int, help="alias zgodności; lepiej --pipeline-id")
    parser.add_argument("--pipeline-id", type=int, help="neutralny identyfikator przebiegu")
    parser.add_argument("--platform", choices=["github", "gitlab"], help="domyślnie wykrywana")
    parser.add_argument("--project-id", default=os.environ.get("CI_PROJECT_ID", "62"))
    parser.add_argument("--gitlab-url", default=os.environ.get("CI_API_V4_URL"))
    parser.add_argument(
        "--token-env",
        default=None,
        help="nazwa zmiennej z tokenem GitLab (dla retry/scan domyślnie GITLAB_RETRY_TOKEN)",
    )
    parser.add_argument("--limit", type=int, default=10, help="liczba nieudanych pipeline'ów dla scan")
    args = parser.parse_args(argv)

    ctx = ci_context()
    platform = args.platform or ("github" if gh is not None else ctx.platform)
    if args.command == "scan" and platform != "gitlab":
        parser.error("podkomenda scan obsługuje tylko --platform gitlab")
    if args.limit < 1:
        parser.error("--limit musi być >= 1")

    token_env = args.token_env
    if platform == "gitlab" and token_env is None and args.command in ("retry", "scan"):
        token_env = "GITLAB_RETRY_TOKEN"  # noqa: S105

    if platform == "gitlab":
        provider = GitLab(args.gitlab_url, args.project_id, token_env=token_env)
        if gh is None and args.command in ("retry", "scan") and not getattr(provider, "token", None):
            parser.error(f"brak tokenu API w zmiennej {token_env} (wymagany scope api)")
    elif gh is not None:
        provider = gh
    else:
        if not args.repo:
            parser.error("--repo jest wymagane dla GitHuba (albo GITHUB_REPOSITORY)")
        provider = GitHub(args.repo, os.environ.get("GITHUB_TOKEN"))

    if args.command == "scan":
        candidates = provider.failed_pipelines(limit=args.limit)
        if not candidates:
            print("Brak nieudanych pipeline'ów do sprawdzenia.")
            return 0
        for item in candidates:
            pid = item.get("id")
            if not pid or str(pid) == str(ctx.pipeline_id):
                continue
            try:
                text, retried = _process_pipeline(provider, int(pid), platform, args.repo, do_retry=True)
            except GitLabError as exc:
                print(f"Pomijam pipeline #{pid}: {exc}", file=sys.stderr)
                continue
            print(text)
            if retried:
                print(f"Zlecono ponowienie nieudanych jobów pipeline'u #{pid}.")
        return 0

    raw_id = args.pipeline_id or args.run_id or ctx.pipeline_id
    if raw_id in ("", "local"):
        parser.error("podaj --pipeline-id (albo ustaw WLB_CI_RUN_ID/CI_PIPELINE_ID)")
    try:
        run_id = int(raw_id)
    except (TypeError, ValueError):
        parser.error(f"pipeline-id nie jest liczbą: {raw_id}")

    text, retried = _process_pipeline(provider, run_id, platform, args.repo, do_retry=(args.command == "retry"))
    print(text)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):  # pragma: no cover
        with open(path, "a") as f:
            f.write(text)
    if retried:
        print("Zlecono ponowienie nieudanych jobów.")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
