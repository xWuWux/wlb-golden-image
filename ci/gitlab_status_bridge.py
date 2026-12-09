#!/usr/bin/env python3
"""Mostek statusów dual-run: wynik pipeline GitLaba → commit status na GitHubie (#25, WP5).

Mirror GitHub→GitLab zachowuje SHA, więc dla pipeline'u gałęzi `pipeline.sha` jest tym samym
commitem co GitHub. Dla pipeline'u MR GitLab używa merge-commita; mostek czyta wtedy
`merge_requests/<iid>` i bierze `diff_refs.head_sha`, czyli faktyczny HEAD źródła.

Domyślnie działa **dry-run** (bez tokenu i bez zapisu). Aktywacja to jawne `--post` oraz
`GITHUB_TOKEN`; `GITLAB_TOKEN`/`CI_JOB_TOKEN` tylko do odczytu pipeline'u. Status jest
niewymagany w branch protection — GitHub Actions pozostaje bramką do cutoveru.

    python3 ci/gitlab_status_bridge.py --repo OWNER/REPO --pipeline-json pipeline.json
    python3 ci/gitlab_status_bridge.py --repo OWNER/REPO --sha SHA --post
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

from ci_gitlab import GitLab, GitLabError

GITHUB_API = "https://api.github.com"
DEFAULT_CONTEXT = "dual-run/gitlab"
MAX_DESCRIPTION = 140
MAX_CONTEXT = 100
MERGE_REQUEST_REF = re.compile(r"^refs/merge-requests/(\d+)/(?:head|merge)$")

# GitLab pipeline status -> GitHub commit status state. `skipped`/`manual`/`canceled` nie są
# zielone: dla dual-run brak wyniku nie może udawać sukcesu.
STATUS_TO_STATE = {
    "success": "success",
    "failed": "failure",
    "canceled": "error",
    "cancelled": "error",
    "skipped": "error",
    "manual": "error",
    "blocked": "error",
    "created": "pending",
    "waiting_for_resource": "pending",
    "preparing": "pending",
    "pending": "pending",
    "running": "pending",
    "scheduled": "pending",
}


class BridgeError(RuntimeError):
    """Błąd mostka: brak pipeline'u, zły SHA, błąd API lub nieznany status."""


def state_for(status: str | None) -> str:
    """Mapuje status GitLaba na stan GitHub commit status; nieznany = `error` (fail-closed)."""
    return STATUS_TO_STATE.get(status or "", "error")


def truncate(value: str | None, limit: int) -> str:
    return (value or "")[:limit]


def build_status(pipeline: dict, sha: str, context: str = DEFAULT_CONTEXT) -> dict:
    """Buduje ładunek GitHub commit status z pipeline'u GitLaba."""
    if not sha:
        raise BridgeError("brak SHA commita")
    status = pipeline.get("status") or "unknown"
    pipeline_id = pipeline.get("id", "?")
    return {
        "state": state_for(status),
        "context": truncate(context, MAX_CONTEXT),
        "description": truncate(f"GitLab pipeline #{pipeline_id}: {status}", MAX_DESCRIPTION),
        "target_url": pipeline.get("web_url"),
    }


def resolve_sha(pipeline: dict, gitlab: GitLab | None = None, explicit: str | None = None) -> str:
    """SHA commita GitHub, na który ma trafić status.

    Jawny `--sha` ma pierwszeństwo. Dla pipeline'u MR bierzemy `diff_refs.head_sha`, bo
    `pipeline.sha` jest merge-commitem GitLaba, którego GitHub nie zna.
    """
    if explicit:
        return explicit
    ref = pipeline.get("ref") or ""
    match = MERGE_REQUEST_REF.match(ref)
    if match and gitlab is None:
        raise BridgeError("pipeline MR wymaga --sha albo klienta GitLaba do odczytu head_sha")
    if match and gitlab is not None:
        mr = gitlab.merge_request(match.group(1))
        head = (mr.get("diff_refs") or {}).get("head_sha") or mr.get("sha")
        if head:
            return head
        raise BridgeError(f"MR !{match.group(1)} nie ma head_sha")
    sha = pipeline.get("sha")
    if not sha:
        raise BridgeError("pipeline nie ma SHA, a nie podano --sha")
    return sha


def should_post(existing: list[dict], desired: dict) -> bool:
    """Czy wysłać status? GitHub dopisuje historię, więc unikamy identycznego wpisu."""
    same = [s for s in existing if s.get("context") == desired.get("context")]
    if not same:
        return True
    latest = same[0]  # GitHub zwraca od najnowszego
    return any(latest.get(key) != desired.get(key) for key in ("state", "description", "target_url"))


def http_json(url: str, token: str | None, data: bytes | None = None, headers: dict | None = None):
    """GitHub API: tylko http(s), token w `Authorization: Bearer`."""
    if not url.startswith(("https://", "http://")):
        raise ValueError(f"dozwolone tylko http(s): {url}")
    req = urllib.request.Request(url, data=data, headers=headers or {})  # noqa: S310 - sprawdzone wyżej
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310  # nosec B310
        body = resp.read()
    return json.loads(body) if body else {}


class GitHubStatus:
    """Minimalny klient commit statusów GitHuba."""

    def __init__(self, repo: str, token: str | None, fetch=http_json):
        self.repo, self.token, self.fetch = repo, token, fetch

    def statuses(self, sha: str) -> list[dict]:
        url = f"{GITHUB_API}/repos/{self.repo}/commits/{sha}/statuses?per_page=100"
        data = self.fetch(url, self.token)
        return data if isinstance(data, list) else []

    def post(self, sha: str, payload: dict) -> dict:
        url = f"{GITHUB_API}/repos/{self.repo}/statuses/{sha}"
        return self.fetch(url, self.token, json.dumps(payload).encode(), {"Content-Type": "application/json"})


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BridgeError(f"nie można odczytać {path}: {exc}") from exc


def main(argv=None, gitlab: GitLab | None = None, github: GitHubStatus | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"), help="OWNER/REPO")
    parser.add_argument("--sha", help="SHA commita GitHub (domyślnie z pipeline'u)")
    parser.add_argument("--pipeline-id", type=int, help="ID pipeline'u GitLaba")
    parser.add_argument("--pipeline-json", type=Path, help="offline: zapisany pipeline GitLaba")
    parser.add_argument("--statuses-json", type=Path, help="offline: istniejące statusy GitHuba")
    parser.add_argument("--project-id", default=os.environ.get("CI_PROJECT_ID", "62"))
    parser.add_argument("--gitlab-url", default=os.environ.get("CI_API_V4_URL"))
    parser.add_argument("--context", default=DEFAULT_CONTEXT)
    parser.add_argument("--post", action="store_true", help="aktywacja: wyślij status do GitHuba")
    args = parser.parse_args(argv)

    if args.pipeline_json:
        pipeline = _load_json(args.pipeline_json)
    else:
        gl = gitlab or GitLab(args.gitlab_url, args.project_id)
        if args.pipeline_id:
            pipeline = gl.pipeline(args.pipeline_id)
        elif args.sha:
            pipeline = gl.latest_pipeline(args.sha)
            if not pipeline:
                raise BridgeError(f"brak pipeline'u GitLaba dla SHA {args.sha}")
        else:
            raise BridgeError("podaj --pipeline-id, --sha albo --pipeline-json")

    sha = resolve_sha(pipeline, gitlab, args.sha)
    desired = build_status(pipeline, sha, args.context)

    if args.statuses_json:
        existing = _load_json(args.statuses_json)
    elif args.post:
        if not args.repo:
            raise BridgeError("--post wymaga --repo (albo GITHUB_REPOSITORY)")
        gh = github or GitHubStatus(args.repo, os.environ.get("GITHUB_TOKEN"))
        existing = gh.statuses(sha)
    else:
        existing = []

    post = args.post and should_post(existing, desired)
    if args.post:
        if not args.repo:
            raise BridgeError("--post wymaga --repo (albo GITHUB_REPOSITORY)")
        gh = github or GitHubStatus(args.repo, os.environ.get("GITHUB_TOKEN"))
        if post:
            gh.post(sha, desired)
    result = {
        "sha": sha,
        "pipeline_id": pipeline.get("id"),
        "status": pipeline.get("status"),
        "payload": desired,
        "posted": bool(post),
        "dry_run": not args.post,
    }
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":  # pragma: no cover
    try:
        sys.exit(main())
    except (BridgeError, GitLabError, urllib.error.URLError, OSError, ValueError) as exc:
        print(f"BŁĄD mostka statusów: {exc}", file=sys.stderr)
        sys.exit(2)
