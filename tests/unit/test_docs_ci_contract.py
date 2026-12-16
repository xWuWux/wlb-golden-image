"""Kontrakt anty-drift: dokumentacja CI ↔ `.gitlab-ci.yml` i `ci/gitlab_stage5.py` (#491).

Łapie rozjazdy, które łatwo przeoczyć w ręcznej aktualizacji runbooków: brakujące lub
nieaktualne nazwy parent-stage (w tym wbudowany `.post` używany przez `telemetry`),
pominięte joby i kluczowe zmienne oraz opis wycofanego `artifacts:reports:sast` bez
zastrzeżenia. Asercje są celowo odporne: sprawdzają obecność nazw/tokenów po normalizacji,
a nie pełne zdania ani numery linii.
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
RB_ETAPY_CI = REPO / "docs" / "runbooks" / "RB-etapy-ci.md"
TESTY_PIPELINE = REPO / "docs" / "testy-pipeline.md"
CI_RUNBOOK = REPO / "docs" / "ci-runbook.md"
STAGE_RUNBOOKS = (RB_ETAPY_CI, TESTY_PIPELINE, CI_RUNBOOK)
RETIRED_CHECK_DOCS = (
    *STAGE_RUNBOOKS,
    REPO / "docs" / "runbooks" / "RB-cutover-gitlab.md",
    REPO / "docs" / "runbooks" / "RB-migracja-gitlab.md",
    REPO / "docs" / "runbooks" / "RB-runnery-testy.md",
)
KEY_VARIABLES = (
    "GITLAB_TOKEN",
    "GITLAB_RETRY_TOKEN",
    "WLB_RELEASE_UPLOAD_QCOW2",
    "WLB_OTEL_LOGS_ONLY",
    "PERF_ENFORCE",
)
REQUIRED_VARIABLE_DOCS: dict[str, tuple[Path, ...]] = {
    "GITLAB_TOKEN": (RB_ETAPY_CI, CI_RUNBOOK),
    "GITLAB_RETRY_TOKEN": (RB_ETAPY_CI, CI_RUNBOOK),
    "WLB_RELEASE_UPLOAD_QCOW2": (RB_ETAPY_CI,),
    "WLB_OTEL_LOGS_ONLY": (RB_ETAPY_CI, CI_RUNBOOK),
    "PERF_ENFORCE": (RB_ETAPY_CI,),
}
RETIRED_PATTERNS = ("artifacts:reports:sast",)
RETIRED_CAVEAT_RE = re.compile(
    r"nie\s+(?:jest\s+)?u[żz]ywa(?:my|n\w*)|nieu[żz]ywan\w*|historyczn\w*|wycofan\w*",
    re.IGNORECASE,
)
_SENTENCE_BREAK_RE = re.compile(r"[.!?](?=(?:\s+(?:[A-ZĄĆĘŁŃÓŚŹŻ]|$))|$)")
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
_STAGE5_ENV = {
    "CI_COMMIT_TAG": "",
    "CI_PIPELINE_ID": "1",
    "PARENT_PIPELINE_ID": "1",
    "WLB_RELEASE_UPLOAD_QCOW2": "0",
}


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _plain_markdown(text: str) -> str:
    collapsed = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text))
    return re.sub(r"[*`]", "", collapsed)


def _has_token(text: str, token: str) -> bool:
    """Czy `token` występuje jako samodzielna nazwa (nie fragment słowa/ścieżki/pliku)."""
    normalized = _normalize(text)
    needle = _normalize(token)
    pattern = rf"(?<![a-z0-9ąćęłńóśźż_./-]){re.escape(needle)}(?![a-z0-9ąćęłńóśźż_./-])"
    return re.search(pattern, normalized) is not None


def _resolve_stage(config: dict, name: str, stack: frozenset[str] = frozenset()) -> str | None:
    job = config.get(name)
    if not isinstance(job, dict):
        return None
    stage = job.get("stage")
    if isinstance(stage, str) and stage:
        return stage
    extends = job.get("extends")
    parents = [extends] if isinstance(extends, str) else extends if isinstance(extends, list) else []
    for parent in parents:
        if not isinstance(parent, str) or parent in stack or parent not in config:
            continue
        resolved = _resolve_stage(config, parent, stack | {name})
        if resolved:
            return resolved
    return None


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
        key = str(name)
        if key.startswith(".") or name in _NON_JOB_KEYS or not isinstance(job, dict):
            continue
        stage = _resolve_stage(config, key)
        if stage and stage not in seen:
            seen.add(stage)
            stages.append(stage)
    return stages


def extract_gitlab_jobs(path: Path | str) -> set[str]:
    """Nazwy rzeczywistych jobów z `.gitlab-ci.yml` (bez szablonów `.x` i kluczy globalnych)."""
    config = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return {
        str(name)
        for name, value in config.items()
        if not str(name).startswith(".") and name not in _NON_JOB_KEYS and isinstance(value, dict)
    }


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
    enabled = {
        **_STAGE5_ENV,
        "image": "true",
        "perf": "true",
        **{flavor: "true" for flavor in flavors},
    }
    disabled = {
        **_STAGE5_ENV,
        "image": "false",
        "perf": "false",
        **{flavor: "false" for flavor in flavors},
    }
    jobs: set[str] = set()
    with _env(enabled):
        jobs |= _pipeline_jobs(module.pipeline())
    with _env(disabled):
        jobs |= _pipeline_jobs(module.pipeline())
    return jobs


def _unit_for_match(normalized: str, match: re.Match[str]) -> str:
    lines = normalized.splitlines()
    line_idx = normalized.count("\n", 0, match.start())
    line = lines[line_idx]
    stripped = line.lstrip()
    if stripped.startswith(("|", "#")):
        return line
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
    return "\n".join(lines[start : end + 1])


def _retired_contexts(text: str, pattern: str) -> list[str]:
    """Zdania z wystąpieniem wzorca: wiersz tabeli/nagłówka albo pozycja listy/akapit."""
    normalized = unicodedata.normalize("NFKC", text)
    needle = re.escape(pattern)
    flags = re.IGNORECASE
    contexts: list[str] = []
    for match in re.finditer(needle, normalized, flags):
        unit = _unit_for_match(normalized, match)
        plain = _plain_markdown(unit)
        for unit_match in re.finditer(needle, plain, flags):
            prefix = plain[: unit_match.start()]
            breaks = list(_SENTENCE_BREAK_RE.finditer(prefix))
            start = breaks[-1].end() if breaks else 0
            suffix = plain[unit_match.end() :]
            break_after = _SENTENCE_BREAK_RE.search(suffix)
            end = unit_match.end() + (break_after.start() if break_after else len(suffix))
            context = plain[start:end].strip()
            if context and context not in contexts:
                contexts.append(context)
    return contexts


def _stage5_job_aliases(job: str) -> tuple[str, ...]:
    # Rodziny jobów z sufiksem wariantu mogą być w runbooku opisane zbiorczo, np. `integration:<flavor>`.
    if ":" in job:
        prefix = job.split(":", 1)[0]
        return (job, f"{prefix}:<flavor>", f"{prefix}:*")
    return (job,)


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
        ".base: {stage: inherited}\n"
        "job: {extends: .base, script: [echo]}\n"
        "post: {stage: .post, script: [echo]}\n"
        ".hidden: {stage: .pre, script: [echo]}\n",
        encoding="utf-8",
    )
    assert extract_gitlab_stages(ci_file) == ["a", "b", "inherited", ".post"]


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


def test_has_token_rejects_path_fragments() -> None:
    assert not _has_token("ci/lint.sh", "lint")
    assert not _has_token("ci/security.sh", "security")
    assert not _has_token("build/ci-logs/", "build")
    assert not _has_token("https://x/.post/y", ".post")
    assert _has_token("`lint`", "lint")


def test_runbooks_list_current_parent_stages_and_post() -> None:
    expected = extract_gitlab_stages(GITLAB_CI)
    assert ".post" in expected
    for doc in STAGE_RUNBOOKS:
        text = doc.read_text(encoding="utf-8")
        missing = [stage for stage in expected if not _has_token(text, stage)]
        assert not missing, f"{doc.relative_to(REPO)} nie wymienia stage'y GitLab CI: {missing}"


def test_rb_etapy_ci_covers_parent_jobs() -> None:
    text = RB_ETAPY_CI.read_text(encoding="utf-8")
    missing = sorted(job for job in extract_gitlab_jobs(GITLAB_CI) if not _has_token(text, job))
    assert not missing, f"RB-etapy-ci.md nie wymienia jobów parent: {missing}"


def test_rb_etapy_ci_covers_stage5_jobs() -> None:
    text = RB_ETAPY_CI.read_text(encoding="utf-8")
    missing = sorted(
        job
        for job in extract_stage5_jobs(STAGE5_PY)
        if not any(_has_token(text, alias) for alias in _stage5_job_aliases(job))
    )
    assert not missing, f"RB-etapy-ci.md nie wymienia jobów child stage5: {missing}"


def test_runbooks_cover_key_ci_variables() -> None:
    assert set(KEY_VARIABLES) == set(REQUIRED_VARIABLE_DOCS)
    for variable, docs in REQUIRED_VARIABLE_DOCS.items():
        for doc in docs:
            text = doc.read_text(encoding="utf-8")
            assert _has_token(text, variable), f"{doc.relative_to(REPO)} nie opisuje zmiennej {variable}"


def test_retired_caveat_is_sentence_scoped() -> None:
    false_positive = "Na GitLabie używamy artifacts:reports:sast. Inny wariant był historyczny."
    contexts = _retired_contexts(false_positive, "artifacts:reports:sast")
    assert contexts
    assert not any(RETIRED_CAVEAT_RE.search(context) for context in contexts)
    for positive in (
        "Na GitLabie **nie** używamy `artifacts:reports:sast`.",
        "Na GitLabie `artifacts:reports:sast` jest nieużywany.",
        "Historyczny `artifacts:reports:sast` — nie stosujemy dziś.",
    ):
        positive_contexts = _retired_contexts(positive, "artifacts:reports:sast")
        assert positive_contexts
        assert all(RETIRED_CAVEAT_RE.search(context) for context in positive_contexts)


def test_retired_patterns_only_with_caveat() -> None:
    for doc in RETIRED_CHECK_DOCS:
        text = doc.read_text(encoding="utf-8")
        for pattern in RETIRED_PATTERNS:
            for context in _retired_contexts(text, pattern):
                assert RETIRED_CAVEAT_RE.search(context), (
                    f"{doc.relative_to(REPO)}: wycofany wzorzec `{pattern}` bez zastrzeżenia "
                    f"'nie używamy'/historyczne: {context[:240]!r}"
                )
