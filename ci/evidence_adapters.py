#!/usr/bin/env python3
"""Adaptery perf i JUnit/flaky do koperty dowodowej CI (#414, etap 2; tracker #411).

Działa offline na zapisanych plikach bez ponownego bootu VM i bez zmiany formatów ani kodów
wyjścia `ci/perf_summary.py` oraz `ci/flaky_report.py`. Wszystkie typy koperty, walidacja,
atomowy zapis i funkcje skrótów pochodzą wyłącznie z `ci/evidence.py` (etap 1, #524).

Publiczny interfejs:
- `perf_to_evidence(results, samples, env, *, commit_sha, run_id, attempt, flavor, profile_id, ...)`
  — buduje kopertę `suite="perf"` z istniejących plików `ci/perf.sh` (`results.txt`,
  `samples.txt`, `env.txt`) i nazw metryk z `ci/perf-budget.env` / `perf_summary.UNITS`.
  Brak lub niepoprawny `image_sha256` w `env.txt` → `EvidenceError`.
  **Wymaganie dla konsumenta (#416):** gdy `ci/perf.sh` padnie przed zapisem `env.txt`
  (albo bez poprawnego `image_sha256`), adapter/CLI nie zapisuje pliku koperty —
  BRAK pliku koperty `perf` musi być traktowany przez #416 jako `status="missing"`,
  nigdy jako „nic do oceny” ani sukces.
- `junit_to_evidence(reports, *, suite, commit_sha, run_id, attempt, flavor, profile_id, ...)`
  — buduje kopertę z raportów JUnit XML (reusing `flaky_report.parse_junit`).
  Brak katalogu/plików → jawny `status="missing"`; uszkodzony lub pusty XML → `status="invalid"`.
  Nigdy nie zamienia braku/błędu raportu na pustą listę („0 failures”).
- `main(argv)` — małe CLI (`perf` | `junit`) wywoływane z jobów 6a i 4 w GitHub Actions.
  Brak `GITHUB_SHA`/`GITHUB_RUN_ID`/`GITHUB_RUN_ATTEMPT` → `EvidenceError` (bez cichych
  domyślnych `unknown`/`0`/`1`). Przełącznik `WLB_EVIDENCE_GATING`:
  - `"0"` (domyślnie): błąd walidacji = ostrzeżenie (`::warning::` na GitHubie / stderr), rc 0;
  - `"1"`: błąd walidacji = rc 1.

Uwaga o `harness_hash` dla `perf` (decyzja 2026-12-29 z komentarza #414):
domyślna lista obejmuje `(ci/perf.sh, tests/perf-remote.sh, ci/perf-budget.env)`. Włączenie
`ci/perf-budget.env` oznacza, że każda zmiana progów zmienia tożsamość aparatury.
"""

from __future__ import annotations

import argparse
import hashlib
import math
import os
import platform
import re
import statistics
import sys
from collections.abc import Sequence
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, cast

# Umożliwia wywołanie zarówno jako `python3 ci/evidence_adapters.py`, jak i `import ci.evidence_adapters`.
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from ci import evidence as ev  # noqa: E402
from ci import flaky_report as fr  # noqa: E402
from ci import perf_summary as ps  # noqa: E402

DEFAULT_PERF_BUDGET = Path("ci/perf-budget.env")
DEFAULT_PERF_HARNESS: tuple[Path, ...] = (
    Path("ci/perf.sh"),
    Path("tests/perf-remote.sh"),
    Path("ci/perf-budget.env"),
)
DEFAULT_JUNIT_HARNESS: tuple[Path, ...] = (
    Path("ci/unit.sh"),
    Path("ci/flaky_report.py"),
)
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_SHA1_RE = re.compile(r"^[0-9a-f]{40}$")
_ATTEMPT_RE = re.compile(r"^[1-9][0-9]*$")
_ERROR_METRIC_RE = re.compile(r"^ERROR\s+([a-z][a-z0-9_]*)\b")
GatingMode = Literal["0", "1"]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _artifact_rel_path(path: Path, root: Path) -> str:
    """Zwróć bezpieczną ścieżkę względną dla `ArtifactRef.path` (bez absolutnej i `..`)."""
    resolved_root = root.resolve()
    try:
        resolved = path.resolve()
        return resolved.relative_to(resolved_root).as_posix()
    except (OSError, ValueError):
        return path.name


def _source_ref(path: Path, root: Path) -> ev.ArtifactRef:
    return ev.ArtifactRef(path=_artifact_rel_path(path, root), sha256=_file_sha256(path))


def _parse_env_file(env_path: Path) -> dict[str, str]:
    """Parsuje `build/perf/env.txt` (`klucz wartość`, pierwsza spacja rozdziela)."""
    if not env_path.is_file():
        raise ev.EvidenceError(f"brak pliku env.txt: {env_path}")
    try:
        text = env_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ev.EvidenceError(f"nie można odczytać env.txt ({env_path}): {exc}") from exc
    entries: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        key = parts[0]
        value = parts[1].strip() if len(parts) > 1 else ""
        entries[key] = value
    return entries


def _env_value(entries: dict[str, str], key: str) -> str:
    value = entries.get(key, "").strip()
    return value if value else "unavailable"


def _runner_image_from_environ() -> str:
    # GitHub Actions ustawia dokładnie nazwy mieszane ImageOS/ImageVersion (actions/runner-images).
    image_os = os.environ.get("ImageOS", "").strip()  # noqa: SIM112
    image_version = os.environ.get("ImageVersion", "").strip()  # noqa: SIM112
    if image_os and image_version:
        return f"{image_os}-{image_version}"
    if image_os:
        return image_os
    return "unavailable"


def _extract_error_metrics(errors: Sequence[str]) -> set[str]:
    metrics: set[str] = set()
    for line in errors:
        match = _ERROR_METRIC_RE.match(line.strip())
        if match:
            metrics.add(match.group(1))
    return metrics


def _resolve_root(root: Path | None) -> Path:
    return (_REPO_ROOT if root is None else Path(root)).resolve()


def _resolve_harness(paths: Sequence[Path], root: Path) -> str:
    return ev.harness_hash(paths, root)


def perf_to_evidence(
    results: Path,
    samples: Path,
    env: Path,
    *,
    commit_sha: str,
    run_id: str,
    attempt: int,
    flavor: str,
    profile_id: str,
    budget: Path | None = None,
    root: Path | None = None,
    harness_paths: Sequence[Path] | None = None,
    collected_at_utc: str | None = None,
) -> ev.EvidenceEnvelope:
    """Buduje zwalidowaną kopertę `suite="perf"` z plików `ci/perf.sh`.

    Zachowuje istniejące nazwy metryk (`ci/perf-budget.env` / `perf_summary.UNITS`), surowe
    serie w `Observation.samples` oraz `ArtifactRef` (ścieżka + sha256) w `sources`.
    Brak pliku `env.txt` lub brak poprawnego 64-hex `image_sha256` → `EvidenceError`.
    Brak/uszkodzenie `results.txt` albo `samples.txt` → obserwacje `missing`/`invalid`
    (nigdy pusta lista ani fałszywe zero).

    Wymaganie dla konsumenta (#416): jeśli `ci/perf.sh` zakończy się błędem przed
    zapisem `env.txt` (lub bez poprawnego `image_sha256`), koperta `perf` nie powstaje
    (wymóg `IMAGE_REQUIRED_SUITES` w `ci/evidence.py`). Konsument (#416) musi uznać
    BRAK pliku koperty `perf` za `status="missing"`, a nie za „nic do oceny”.
    """
    base_root = _resolve_root(root)
    env_entries = _parse_env_file(Path(env))
    image_sha256 = env_entries.get("image_sha256", "").strip()
    if not _SHA256_RE.fullmatch(image_sha256):
        raise ev.EvidenceError(f"env.txt: wymagany poprawny 64-znakowy hex image_sha256, otrzymano {image_sha256!r}")

    budget_path = base_root / DEFAULT_PERF_BUDGET if budget is None else Path(budget)
    try:
        budget_map = ps.parse_budget(budget_path)
    except (OSError, ps.PerfError) as exc:
        raise ev.EvidenceError(f"niepoprawny plik budżetu perf ({budget_path}): {exc}") from exc

    results_path = Path(results)
    samples_path = Path(samples)
    sources: list[ev.ArtifactRef] = []

    measured: dict[str, tuple[float, str]] = {}
    errors: list[str] = []
    results_state: Literal["ok", "missing", "invalid"] = "ok"
    results_error_detail = ""
    if not results_path.is_file():
        results_state = "missing"
        results_error_detail = f"brak pliku {_artifact_rel_path(results_path, base_root)}"
    else:
        sources.append(_source_ref(results_path, base_root))
        try:
            measured, errors = ps.parse_results(results_path)
        except (OSError, ps.PerfError, UnicodeDecodeError) as exc:
            results_state = "invalid"
            results_error_detail = f"błąd parsowania results.txt: {exc}"

    sample_map: dict[str, tuple[float, ...]] = {}
    samples_state: Literal["ok", "missing", "invalid"] = "ok"
    samples_error_detail = ""
    if not samples_path.is_file():
        samples_state = "missing"
        samples_error_detail = f"brak pliku {_artifact_rel_path(samples_path, base_root)}"
    else:
        sources.append(_source_ref(samples_path, base_root))
        try:
            sample_map = ps.parse_samples(samples_path)
        except (OSError, ps.PerfError, UnicodeDecodeError) as exc:
            samples_state = "invalid"
            samples_error_detail = f"błąd parsowania samples.txt: {exc}"

    sources.append(_source_ref(Path(env), base_root))

    error_metrics = _extract_error_metrics(errors)
    results_rel = _artifact_rel_path(results_path, base_root)
    samples_rel = _artifact_rel_path(samples_path, base_root)

    observations: list[ev.Observation] = []
    for metric_id in budget_map:
        unit = ps.UNITS[metric_id]
        if results_state == "invalid":
            observations.append(
                ev.Observation(
                    metric_id=metric_id,
                    kind="gauge",
                    unit=unit,
                    status="invalid",
                    detail_ref=f"{results_rel}: {results_error_detail}",
                )
            )
            continue
        if results_state == "missing":
            observations.append(
                ev.Observation(
                    metric_id=metric_id,
                    kind="gauge",
                    unit=unit,
                    status="missing",
                    detail_ref=results_error_detail,
                )
            )
            continue
        if metric_id in error_metrics and metric_id not in measured:
            observations.append(
                ev.Observation(
                    metric_id=metric_id,
                    kind="gauge",
                    unit=unit,
                    status="invalid",
                    detail_ref=f"{results_rel}: ERROR {metric_id}",
                )
            )
            continue
        if metric_id not in measured:
            observations.append(
                ev.Observation(
                    metric_id=metric_id,
                    kind="gauge",
                    unit=unit,
                    status="missing",
                    detail_ref=results_rel,
                )
            )
            continue

        value, measured_unit = measured[metric_id]
        if measured_unit != unit:
            observations.append(
                ev.Observation(
                    metric_id=metric_id,
                    kind="gauge",
                    unit=unit,
                    status="invalid",
                    detail_ref=f"{results_rel}: niezgodna jednostka {measured_unit!r} != {unit!r}",
                )
            )
            continue
        if samples_state != "ok":
            observations.append(
                ev.Observation(
                    metric_id=metric_id,
                    kind="gauge",
                    unit=unit,
                    status="invalid" if samples_state == "invalid" else "missing",
                    detail_ref=samples_error_detail,
                )
            )
            continue
        series = sample_map.get(metric_id, ())
        if not series:
            observations.append(
                ev.Observation(
                    metric_id=metric_id,
                    kind="gauge",
                    unit=unit,
                    status="invalid",
                    detail_ref=f"{samples_rel}: brak próbek dla {metric_id}",
                )
            )
            continue
        if not math.isclose(value, statistics.median(series), rel_tol=0, abs_tol=1e-6):
            observations.append(
                ev.Observation(
                    metric_id=metric_id,
                    kind="gauge",
                    unit=unit,
                    status="invalid",
                    detail_ref=f"{samples_rel}: wartość {value:g} != mediana({list(series)})",
                )
            )
            continue
        if metric_id in error_metrics:
            observations.append(
                ev.Observation(
                    metric_id=metric_id,
                    kind="gauge",
                    unit=unit,
                    status="invalid",
                    detail_ref=f"{results_rel}: pomiar zawiera ERROR dla {metric_id}",
                )
            )
            continue
        observations.append(
            ev.Observation(
                metric_id=metric_id,
                kind="gauge",
                unit=unit,
                status="measured",
                value=value,
                samples=series,
                detail_ref=results_rel,
            )
        )

    # P2: metryki, próbki i linie ERROR spoza budżetu muszą być widoczne jako invalid
    # (nigdy po cichu pominięte — perf_summary.py zwraca wtedy rc 2).
    extra_metrics = sorted((set(measured) | set(sample_map) | error_metrics) - set(budget_map))
    for extra_id in extra_metrics:
        sources_list: list[str] = []
        if extra_id in measured:
            sources_list.append("pomiar w results.txt")
        if extra_id in sample_map:
            sources_list.append("próbka w samples.txt")
        if extra_id in error_metrics:
            sources_list.append("ERROR w results.txt")
        unit = ps.UNITS.get(extra_id, "count")
        observations.append(
            ev.Observation(
                metric_id=extra_id,
                kind="gauge",
                unit=unit,
                status="invalid",
                detail_ref=f"{results_rel}: metryka spoza budżetu ({', '.join(sources_list)})",
            )
        )
    for idx, line in enumerate(errors, start=1):
        if not _ERROR_METRIC_RE.match(line.strip()):
            observations.append(
                ev.Observation(
                    metric_id=f"perf::error::{idx}",
                    kind="gauge",
                    unit="count",
                    status="invalid",
                    detail_ref=f"{results_rel}: {line}",
                )
            )

    eff_harness_paths = DEFAULT_PERF_HARNESS if harness_paths is None else harness_paths
    env_hash = ev.environment_hash(
        _env_value(env_entries, "runner_image"),
        _env_value(env_entries, "kernel"),
        _env_value(env_entries, "qemu"),
    )
    envelope = ev.EvidenceEnvelope(
        schema_version=1,
        run_id=run_id,
        attempt=attempt,
        commit_sha=commit_sha,
        image_sha256=image_sha256,
        suite="perf",
        flavor=flavor,
        profile_id=profile_id,
        collected_at_utc=collected_at_utc or _utc_now(),
        harness_hash=_resolve_harness(eff_harness_paths, base_root),
        environment_hash=env_hash,
        observations=tuple(observations),
        sources=tuple(sources),
    )
    return ev.validate_evidence(cast(dict[str, object], asdict(envelope)), ())


def junit_to_evidence(
    reports: Path,
    *,
    suite: str,
    commit_sha: str,
    run_id: str,
    attempt: int,
    flavor: str,
    profile_id: str,
    root: Path | None = None,
    image_sha256: str | None = None,
    harness_paths: Sequence[Path] | None = None,
    runner_image: str | None = None,
    kernel: str | None = None,
    qemu: str | None = None,
    collected_at_utc: str | None = None,
) -> ev.EvidenceEnvelope:
    """Buduje zwalidowaną kopertę z raportów JUnit XML (reusing `flaky_report.parse_junit`).

    Mapowanie `test_result`:
    - `pass` → `status="measured", value=1.0`,
    - `fail`/`error` → `status="measured", value=0.0`,
    - `skip` → `status="not_applicable", value=None`,
    - brak raportów → `status="missing", value=None`,
    - uszkodzony/pusty XML → `status="invalid", value=None`.
    """
    base_root = _resolve_root(root)
    reports_path = Path(reports)
    sources: list[ev.ArtifactRef] = []
    observations: list[ev.Observation] = []
    used_ids: set[str] = set()

    def unique_id(raw_id: str) -> str:
        if raw_id not in used_ids:
            used_ids.add(raw_id)
            return raw_id
        suffix = 2
        while f"{raw_id}#{suffix}" in used_ids:
            suffix += 1
        candidate = f"{raw_id}#{suffix}"
        used_ids.add(candidate)
        return candidate

    if not reports_path.exists():
        observations.append(
            ev.Observation(
                metric_id=f"{suite}::reports",
                kind="test_result",
                unit="count",
                status="missing",
                detail_ref=f"brak raportów: {_artifact_rel_path(reports_path, base_root)}",
            )
        )
    else:
        xml_files = [reports_path] if reports_path.is_file() else sorted(reports_path.rglob("*.xml"))
        if not xml_files:
            observations.append(
                ev.Observation(
                    metric_id=f"{suite}::reports",
                    kind="test_result",
                    unit="count",
                    status="missing",
                    detail_ref=f"brak plików XML w: {_artifact_rel_path(reports_path, base_root)}",
                )
            )
        else:
            for xml_file in xml_files:
                xml_rel = _artifact_rel_path(xml_file, base_root)
                try:
                    sources.append(_source_ref(xml_file, base_root))
                except OSError as exc:
                    observations.append(
                        ev.Observation(
                            metric_id=unique_id(f"{suite}::unreadable::{xml_file.name}"),
                            kind="test_result",
                            unit="count",
                            status="invalid",
                            detail_ref=f"{xml_rel}: {exc}",
                        )
                    )
                    continue
                try:
                    results = fr.parse_junit(xml_file)
                except (fr.FlakyReportError, FileNotFoundError, OSError, ValueError) as exc:
                    observations.append(
                        ev.Observation(
                            metric_id=unique_id(f"{suite}::malformed::{xml_file.name}"),
                            kind="test_result",
                            unit="count",
                            status="invalid",
                            detail_ref=f"{xml_rel}: {exc}",
                        )
                    )
                    continue
                if not results:
                    observations.append(
                        ev.Observation(
                            metric_id=unique_id(f"{suite}::empty::{xml_file.name}"),
                            kind="test_result",
                            unit="count",
                            status="invalid",
                            detail_ref=f"{xml_rel}: pusty raport bez testcase",
                        )
                    )
                    continue
                for result in results:
                    metric_id = unique_id(result.test_id)
                    if result.status == "pass":
                        status: ev.ObservationStatus = "measured"
                        value: float | None = 1.0
                    elif result.status in ("fail", "error"):
                        status = "measured"
                        value = 0.0
                    else:  # skip
                        status = "not_applicable"
                        value = None
                    observations.append(
                        ev.Observation(
                            metric_id=metric_id,
                            kind="test_result",
                            unit="count",
                            status=status,
                            value=value,
                            detail_ref=xml_rel,
                        )
                    )

    eff_harness_paths = DEFAULT_JUNIT_HARNESS if harness_paths is None else harness_paths
    eff_runner = (runner_image if runner_image is not None else _runner_image_from_environ()) or "unavailable"
    eff_kernel = (kernel if kernel is not None else (platform.release() or "unavailable")) or "unavailable"
    eff_qemu = (qemu if qemu is not None else "unavailable") or "unavailable"
    envelope = ev.EvidenceEnvelope(
        schema_version=1,
        run_id=run_id,
        attempt=attempt,
        commit_sha=commit_sha,
        image_sha256=image_sha256,
        suite=suite,
        flavor=flavor,
        profile_id=profile_id,
        collected_at_utc=collected_at_utc or _utc_now(),
        harness_hash=_resolve_harness(eff_harness_paths, base_root),
        environment_hash=ev.environment_hash(eff_runner, eff_kernel, eff_qemu),
        observations=tuple(observations),
        sources=tuple(sources),
    )
    return ev.validate_evidence(cast(dict[str, object], asdict(envelope)), ())


def _resolve_run_context(
    commit_sha: str,
    run_id: str,
    attempt: str,
) -> tuple[str, str, int]:
    """Odczytuje jawne identyfikatory przebiegu (bez cichych domyślnych unknown/0/1)."""
    eff_commit = (commit_sha or os.environ.get("GITHUB_SHA", "")).strip()
    if not _SHA1_RE.fullmatch(eff_commit):
        raise ev.EvidenceError(f"brak lub niepoprawny GITHUB_SHA (--commit-sha): {eff_commit!r}")
    eff_run_id = (run_id or os.environ.get("GITHUB_RUN_ID", "")).strip()
    if not eff_run_id:
        raise ev.EvidenceError("brak GITHUB_RUN_ID (--run-id)")
    raw_attempt = (attempt or os.environ.get("GITHUB_RUN_ATTEMPT", "")).strip()
    if not _ATTEMPT_RE.fullmatch(raw_attempt):
        raise ev.EvidenceError(f"brak lub niepoprawny GITHUB_RUN_ATTEMPT (--attempt): {raw_attempt!r}")
    return eff_commit, eff_run_id, int(raw_attempt)


def _parse_gating(raw: str) -> GatingMode:
    value = raw.strip()
    if value == "0":
        return "0"
    if value == "1":
        return "1"
    raise ev.EvidenceError(f"WLB_EVIDENCE_GATING: oczekiwano '0' albo '1', otrzymano {raw!r}")


def _emit_warning(message: str) -> None:
    if os.environ.get("GITHUB_ACTIONS"):
        escaped = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        # GitHub Actions parsuje komendy workflow (::warning::) na stdout, jak ci_annotate w ci/common.sh.
        print(f"::warning title=evidence::{escaped}")
    else:
        print(f"OSTRZEŻENIE evidence: {message}", file=sys.stderr)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Adaptery perf i JUnit/flaky do koperty dowodowej (#414).")
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", type=Path, default=Path(), help="katalog główny repozytorium")
    common.add_argument("--out-dir", type=Path, required=True, help="katalog zapisu pliku evidence JSON")
    common.add_argument("--flavor", required=True, help="flavor obrazu (np. general, all)")
    common.add_argument("--profile-id", required=True, help="identyfikator profilu polityki")
    common.add_argument("--commit-sha", default="", help="SHA commita (domyślnie GITHUB_SHA)")
    common.add_argument("--run-id", default="", help="ID przebiegu CI (domyślnie GITHUB_RUN_ID)")
    common.add_argument("--attempt", default="", help="numer próby >=1 (domyślnie GITHUB_RUN_ATTEMPT)")

    perf_cmd = sub.add_parser("perf", parents=[common], help="Konwertuj wyniki ci/perf.sh do koperty dowodowej")
    perf_cmd.add_argument("--results", type=Path, required=True)
    perf_cmd.add_argument("--samples", type=Path, required=True)
    perf_cmd.add_argument("--env", type=Path, required=True)
    perf_cmd.add_argument("--budget", type=Path, default=None)

    junit_cmd = sub.add_parser("junit", parents=[common], help="Konwertuj raporty JUnit XML do koperty dowodowej")
    junit_cmd.add_argument("--reports", type=Path, required=True)
    junit_cmd.add_argument("--suite", default="unit")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI (`perf` | `junit`) do generowania koperty dowodowej w CI (#414).

    Dla `perf`: gdy `ci/perf.sh` padnie przed zapisem `env.txt` (brak `image_sha256`),
    plik koperty nie powstaje (`WLB_EVIDENCE_GATING=0`: ostrzeżenie i rc 0; `=1`: rc 1).
    Konsument (#416) musi traktować BRAK pliku koperty `perf` jako `status="missing"`,
    nigdy jako „nic do oceny”.
    """
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        gating = _parse_gating(os.environ.get("WLB_EVIDENCE_GATING", "0"))
    except ev.EvidenceError as exc:
        print(f"BŁĄD konfiguracji evidence: {exc}", file=sys.stderr)
        return 2

    try:
        commit_sha, run_id, attempt = _resolve_run_context(args.commit_sha, args.run_id, args.attempt)
        if args.command == "perf":
            envelope = perf_to_evidence(
                args.results,
                args.samples,
                args.env,
                commit_sha=commit_sha,
                run_id=run_id,
                attempt=attempt,
                flavor=args.flavor,
                profile_id=args.profile_id,
                budget=args.budget,
                root=args.root,
            )
        else:
            envelope = junit_to_evidence(
                args.reports,
                suite=args.suite,
                commit_sha=commit_sha,
                run_id=run_id,
                attempt=attempt,
                flavor=args.flavor,
                profile_id=args.profile_id,
                root=args.root,
            )
        out_path = Path(args.out_dir) / ev.evidence_filename(envelope.suite, envelope.flavor, envelope.attempt)
        ev.write_evidence(out_path, envelope)
    except ev.EvidenceError as exc:
        if gating == "1":
            print(f"BŁĄD evidence: {exc}", file=sys.stderr)
            return 1
        _emit_warning(str(exc))
        return 0

    non_ok = [obs.metric_id for obs in envelope.observations if obs.status in ("missing", "invalid")]
    print(
        f"evidence: zapisano {out_path} "
        f"(suite={envelope.suite}, observations={len(envelope.observations)}, missing_or_invalid={len(non_ok)})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
