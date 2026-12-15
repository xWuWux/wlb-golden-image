"""Kontrakt anty-drift: dokumentacja CI ↔ `.gitlab-ci.yml` i `ci/gitlab_stage5.py` (#491).

Łapie rozjazdy, które łatwo przeoczyć w ręcznej aktualizacji runbooków: brakujące lub
nieaktualne nazwy parent-stage (w tym wbudowany `.post` używany przez `telemetry`),
pominięte kluczowe zmienne oraz opis wycofanego `artifacts:reports:sast` bez zastrzeżenia.
Asercje są celowo odporne: sprawdzają obecność nazw/tokenów po normalizacji, a nie pełne
zdania ani numery linii.
"""

from __future__ import annotations

import importlib.util
import os
import re
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType

import yaml

REPO = Path(__file__).resolve().parents[2]
GITLAB_CI = REPO / ".gitlab-ci.yml"
STAGE5_PY = REPO / "ci" / "gitlab_stage5.py"
RUNBOOKS = (
    REPO / "docs" / "runbooks" / "RB-etapy-ci.md",
    REPO / "docs" / "testy-pipeline.md",
    REPO / "docs" / "ci-runbook.md",
)
KEY_VARIABLES = ("GITLAB_TOKEN", "GITLAB_RETRY_TOKEN", "WLB_RELEASE_UPLOAD_QCOW2")
RETIRED_PATTERNS = ("artifacts:reports:sast",)
RETIRED_CAVEAT_RE = re.compile(r"nie\s+(?:jest\s+)?u[żz]ywa(?:my|n\w*)|historyczn\w*|wycofan\w*")
_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+")
_NON_JOB_KEYS = frozenset(
    {
        "after_script",
        "before_script",
        "cache",
        "default",
        "image",
        "include",
        "services",
        "spec",
        "stages",
        "variables",
        "workflow",
    }
)


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _collapse_ws(text: str) -> str:
    return re.sub(r"\s+", " ", _normalize(text))


def _has_token(text: str, token: str) -> bool:
    """Czy `token` występuje jako samodzielna nazwa (nie fragment innego słowa/ścieżki)."""
    normalized = _normalize(text)
    needle = _normalize(token)
    pattern = rf"(?<![a-z0-9ąćęłńóśźż_.-]){re.escape(needle)}(?![a-z0-9ąćęłńóśźż_-])"
    return re.search(pattern, normalized) is not None


def extract_gitlab_stages(path: Path | str) -> list[str]:
    """Stage'e z `.gitlab-ci.yml`: zadeklarowane w `stages:` + stage'e jobów spoza listy (np. `.post`)."""
    config = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    stages: list[str] = []
    seen: set[str] = set()
    for stage in config.get("stages") or []:
        name = str(stage)
        if name not in seen:
            seen.add(name)
            stages.append(name)
    for name, job in config.items():
        if str(name).startswith(".") or name in _NON_JOB_KEYS or not isinstance(job, dict):
            continue
        stage = job.get("stage")
        if isinstance(stage, str) and stage and stage not in seen:
            seen.add(stage)
            stages.append(stage)
    return stages


def _load_stage5_module(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("_docs_ci_contract_stage5", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"nie można załadować modułu stage5 z {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@contextmanager
def _env(overrides: dict[str, str]) -> Iterator[None]:
    previous = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _pipeline_jobs(doc: dict) -> set[str]:
    return {str(name) for name, value in doc.items() if isinstance(value, dict) and name not in _NON_JOB_KEYS}


def extract_stage5_jobs(path: Path | str) -> set[str]:
    """Wszystkie nazwy jobów, które `ci/gitlab_stage5.py` może wygenerować dla wariantów flag."""
    module = _load_stage5_module(Path(path))
    flavors = tuple(str(flavor) for flavor in getattr(module, "FLAVORS", ()))
    enabled = {"image": "true", "perf": "true", **{flavor: "true" for flavor in flavors}}
    disabled = {"image": "false", "perf": "false", **{flavor: "false" for flavor in flavors}}
    jobs: set[str] = set()
    with _env(enabled):
        jobs |= _pipeline_jobs(module.pipeline())
    with _env(disabled):
        jobs |= _pipeline_jobs(module.pipeline())
    return jobs


def _retired_contexts(text: str, pattern: str) -> list[str]:
    """Kontekst wystąpienia wzorca: wiersz tabeli albo pozycja listy / akapit."""
    normalized = unicodedata.normalize("NFKC", text).casefold()
    needle = pattern.casefold()
    lines = normalized.splitlines()
    contexts: list[str] = []
    for match in re.finditer(re.escape(needle), normalized):
        line_idx = normalized.count("\n", 0, match.start())
        line = lines[line_idx]
        stripped = line.lstrip()
        if stripped.startswith("|") or stripped.startswith("#"):
            contexts.append(_collapse_ws(line))
            continue
        start = line_idx
        if not _LIST_ITEM_RE.match(line):
            while start > 0:
                previous = lines[start - 1]
                previous_stripped = previous.lstrip()
                if not previous_stripped or previous_stripped.startswith(("#", "|")):
                    break
                start -= 1
                if _LIST_ITEM_RE.match(previous):
                    break
        end = line_idx
        while end + 1 < len(lines):
            following = lines[end + 1]
            following_stripped = following.lstrip()
            if not following_stripped or following_stripped.startswith(("#", "|")) or _LIST_ITEM_RE.match(following):
                break
            end += 1
        contexts.append(_collapse_ws("\n".join(lines[start : end + 1])))
    return contexts


def test_extract_gitlab_stages_includes_declared_and_post() -> None:
    declared = yaml.safe_load(GITLAB_CI.read_text(encoding="utf-8"))["stages"]
    stages = extract_gitlab_stages(GITLAB_CI)
    assert stages[: len(declared)] == declared
    assert ".post" in stages, "job `telemetry` używa stage `.post` — kontrakt musi go uwzględniać"
    assert len(stages) == len(set(stages))


def test_extract_gitlab_stages_adds_only_job_stages(tmp_path: Path) -> None:
    ci_file = tmp_path / "ci.yml"
    ci_file.write_text(
        "stages: [a, b]\n"
        "job: {stage: a, script: [echo]}\n"
        "post: {stage: .post, script: [echo]}\n"
        ".hidden: {stage: .pre, script: [echo]}\n",
        encoding="utf-8",
    )
    assert extract_gitlab_stages(ci_file) == ["a", "b", ".post"]


def test_extract_stage5_jobs_covers_conditional_jobs() -> None:
    jobs = extract_stage5_jobs(STAGE5_PY)
    assert {
        "build-base",
        "integration:general",
        "integration:radiologia",
        "integration:memory",
        "integration:histologia",
        "integration:pediatria",
        "wazuh-siem:general",
        "perf",
        "release",
        "etap-5-pominiety",
    } <= jobs
    assert not ({"stages", "variables"} & jobs)


def test_runbooks_list_current_parent_stages_and_post() -> None:
    expected = extract_gitlab_stages(GITLAB_CI)
    assert ".post" in expected
    for doc in RUNBOOKS:
        text = doc.read_text(encoding="utf-8")
        missing = [stage for stage in expected if not _has_token(text, stage)]
        assert not missing, f"{doc.relative_to(REPO)} nie wymienia stage'y GitLab CI: {missing}"


def test_runbooks_cover_key_ci_variables() -> None:
    combined = "\n".join(doc.read_text(encoding="utf-8") for doc in RUNBOOKS)
    missing = [variable for variable in KEY_VARIABLES if not _has_token(combined, variable)]
    assert not missing, f"runbooki nie opisują kluczowych zmiennych CI: {missing}"


def test_retired_patterns_only_with_caveat() -> None:
    for doc in RUNBOOKS:
        text = doc.read_text(encoding="utf-8")
        for pattern in RETIRED_PATTERNS:
            for context in _retired_contexts(text, pattern):
                assert RETIRED_CAVEAT_RE.search(context), (
                    f"{doc.relative_to(REPO)}: wycofany wzorzec `{pattern}` bez zastrzeżenia "
                    f"'nie używamy'/historyczne: {context[:240]!r}"
                )
