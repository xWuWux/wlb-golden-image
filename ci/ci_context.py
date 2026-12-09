"""Neutralny kontekst CI dla adapterów Pythona (#25, WP5).

`ci/common.sh` jest jedynym miejscem, które zna surowe zmienne GitHub/GitLab w powłoce.
Ten moduł jest jego odpowiednikiem dla Pythona: czyta najpierw neutralne `WLB_CI_*`, potem
zmienne platformy. Dzięki temu `ci_telemetry.py` i `ci_failures.py` nie muszą wymagać
`GITHUB_RUN_ID`; na GitLabie wystarczy `CI_PIPELINE_ID`.

    >>> from ci_context import context
    >>> ctx = context({"GITLAB_CI": "true", "CI_PIPELINE_ID": "9232"})
    >>> (ctx.platform, ctx.pipeline_id)
    ('gitlab', '9232')
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class CiContext:
    """Znormalizowane wejście CI: platforma, identyfikator przebiegu, SHA i ref."""

    platform: str
    pipeline_id: str
    sha: str
    ref: str


def platform(env: Mapping[str, str] | None = None) -> str:
    """`github` | `gitlab` | `local`; jawne `WLB_CI_PLATFORM` ma pierwszeństwo."""
    e = os.environ if env is None else env
    explicit = e.get("WLB_CI_PLATFORM")
    if explicit:
        return explicit
    if e.get("GITHUB_ACTIONS"):
        return "github"
    if e.get("GITLAB_CI"):
        return "gitlab"
    return "local"


def pipeline_id(env: Mapping[str, str] | None = None) -> str:
    """Neutralny identyfikator przebiegu.

    Kolejność: `WLB_CI_RUN_ID` (jawne nadpisanie) → `CI_PIPELINE_ID` (GitLab) →
    `GITHUB_RUN_ID` (kompatybilność GitHub) → `local`. W nowych workflow należy ustawiać
    `WLB_CI_RUN_ID`, żeby kod nie zależał od nazwy zmiennej platformy.
    """
    e = os.environ if env is None else env
    for key in ("WLB_CI_RUN_ID", "CI_PIPELINE_ID", "GITHUB_RUN_ID"):
        value = e.get(key)
        if value:
            return value
    return "local"


def sha(env: Mapping[str, str] | None = None) -> str:
    """SHA commita: `WLB_CI_SHA` → `GITHUB_SHA` → `CI_COMMIT_SHA`."""
    e = os.environ if env is None else env
    for key in ("WLB_CI_SHA", "GITHUB_SHA", "CI_COMMIT_SHA"):
        value = e.get(key)
        if value:
            return value
    return ""


def ref(env: Mapping[str, str] | None = None) -> str:
    """Nazwa refa: `WLB_CI_REF` → `GITHUB_REF_NAME` → `CI_COMMIT_REF_NAME`."""
    e = os.environ if env is None else env
    for key in ("WLB_CI_REF", "GITHUB_REF_NAME", "CI_COMMIT_REF_NAME"):
        value = e.get(key)
        if value:
            return value
    return ""


def context(env: Mapping[str, str] | None = None) -> CiContext:
    """Pełny kontekst CI z jednym źródłem precedencji."""
    e = os.environ if env is None else env
    return CiContext(platform(e), pipeline_id(e), sha(e), ref(e))
