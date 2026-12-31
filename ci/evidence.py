"""Wersjonowany kontrakt koperty dowodowej CI (#414, etap 1; tracker #411).

Moduł jest offline i korzysta wyłącznie ze standardowej biblioteki. Oddziela zebrane
obserwacje od polityki oceny: waliduje strukturę i kompletność koperty względem
zaufanego `EvidenceRequirement`, ale nie uruchamia ponownie VM ani nie zamienia braku
pomiaru na zero/sukces. `status="missing"` i `status="invalid"` są jawnymi obserwacjami;
pusta lista obserwacji jest błędem, więc wygaśnięcie raportu nie może udawać braku porażek.

Kontrakt pól `Observation` jest zamknięty względem `kind`/`status`:
- `gauge`/`counter`: przy `measured` wymagają skończonego `value`; przy pozostałych
  statusach `value is None` i puste `samples`. Dla `counter` niepuste `samples` muszą
  sumować się do `value` (wykrywa niezgodne sumy). `numerator`/`denominator` są zabronione.
- `ratio`: przy `measured` wymaga całkowitych `numerator >= 0` i `denominator > 0` (ratio
  z mianownikiem 0 jest błędem), pustych `samples`; jeśli `value` jest podane, musi być
  zgodne z `numerator/denominator` (dla `unit="%"` w skali procentowej). Przy pozostałych
  statusach `value`, `numerator` i `denominator` są `None`.
- `test_result`: przy `status="measured"` wymaga niepustego `detail_ref` wskazującego
  per-test raport oraz `value` równego `1.0` (pass) albo `0.0` (fail/error). Dla skipped
  używany jest `status="not_applicable"`, a dla brakującego/uszkodzonego raportu
  `status="missing"`/`"invalid"`; przy tych statusach `value` jest `None`, a `detail_ref`
  jest opcjonalny. `numerator`/`denominator` i `samples` są zawsze zabronione.
- `samples` są dozwolone wyłącznie dla `gauge`/`counter` przy `status="measured"`.

Zamknięta lista `ALLOWED_UNITS` obejmuje jednostki realnie używane przez kolektory i
ocenę: `s`, `ms`, `MiB/s` (perf; reuse `UNITS` z `ci/perf_summary.py`), `B`, `GiB`
(rozmiar obrazu), `1`, `%` (wskaźniki/ratio), `count` (liczniki/testy). Nieznana jednostka
jest błędem, żeby nie porównywać np. sekund z bajtami.

`image_sha256` może być `None` dla przebiegów bez pomiaru obrazu/VM (np. job 4 `unit`),
ale jest obowiązkowy, gdy `suite` oznacza pomiar obrazu/VM (`IMAGE_REQUIRED_SUITES`,
w tym `perf` — zgodnie z #414). Brak digestu dla takiej suity to `EvidenceError`.

`run_id` musi być dodatnią liczbą całkowitą bez wiodących zer (identyfikator przebiegu
GitHub/GitLab) albo jawną wartością `"local"` zwracaną przez `ci_run_id()`
(`ci/common.sh:53-54`). Wartości zastępcze (`"0"`, `"unknown"`, puste po `strip()`) są
odrzucane — `ci/flaky_report.py:216` używa `"0"` jako cichego domyślnego `run_id`.

`load_evidence` czyta maksymalnie `MAX_EVIDENCE_BYTES` bajtów i parsuje wyłącznie JSON
(`object_pairs_hook` odrzuca duplikaty kluczy, `parse_constant` odrzuca NaN/Infinity);
nie wykonuje kodu z raportu. `write_evidence` zapisuje deterministyczny JSON atomowo:
plik tymczasowy w tym samym katalogu, `fsync`, `os.replace`.

Definicje skrótów z komentarza #414 (2026-12-29):
- `harness_hash` = SHA-256 posortowanej listy `(ścieżka względna, sha256 pliku)`.
- `environment_hash` = SHA-256 kanonicznej reprezentacji obrazu runnera, jądra i QEMU.

Kod operuje na `str`/`int`/`float`/`None` z JSON-a; `bool` nigdy nie jest liczbą.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal, cast

MAX_EVIDENCE_BYTES: int = 8 * 1024 * 1024

ObservationKind = Literal["gauge", "counter", "ratio", "test_result"]
ObservationStatus = Literal["measured", "missing", "invalid", "not_applicable"]

ALLOWED_UNITS: frozenset[str] = frozenset({"s", "ms", "B", "GiB", "MiB/s", "1", "%", "count"})
IMAGE_REQUIRED_SUITES: frozenset[str] = frozenset({"perf", "integration", "image_size", "acceptance"})

_KINDS: frozenset[str] = frozenset({"gauge", "counter", "ratio", "test_result"})
_STATUSES: frozenset[str] = frozenset({"measured", "missing", "invalid", "not_applicable"})
_SHA1_RE = re.compile(r"^[0-9a-f]{40}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_RUN_ID_RE = re.compile(r"^[1-9][0-9]*$")
_RUN_ID_LOCAL = "local"
_SUITE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_FLAVOR_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")

_ENVELOPE_KEYS = frozenset(
    {
        "schema_version",
        "run_id",
        "attempt",
        "commit_sha",
        "image_sha256",
        "suite",
        "flavor",
        "profile_id",
        "collected_at_utc",
        "harness_hash",
        "environment_hash",
        "observations",
        "sources",
    }
)
_OBSERVATION_KEYS = frozenset(
    {
        "metric_id",
        "kind",
        "unit",
        "status",
        "value",
        "samples",
        "numerator",
        "denominator",
        "detail_ref",
    }
)
_ARTIFACT_KEYS = frozenset({"path", "sha256"})

__all__ = [
    "ALLOWED_UNITS",
    "IMAGE_REQUIRED_SUITES",
    "MAX_EVIDENCE_BYTES",
    "ArtifactRef",
    "EvidenceEnvelope",
    "EvidenceError",
    "EvidenceRequirement",
    "Observation",
    "ObservationKind",
    "ObservationStatus",
    "environment_hash",
    "evidence_filename",
    "harness_hash",
    "load_evidence",
    "matches_run",
    "validate_evidence",
    "write_evidence",
]


class EvidenceError(ValueError):
    """Błąd kontraktu koperty dowodowej (walidacja, odczyt lub dopasowanie przebiegu)."""


@dataclass(frozen=True)
class ArtifactRef:
    """Wskazanie artefaktu źródłowego w paczce dowodowej.

    `path` jest ścieżką względną wewnątrz paczki (bez absolutnej, `..` i NUL), a `sha256`
    to 64 małe znaki hex. SHA-256 wykrywa zmianę bajtów, ale sam nie uwierzytelnia autora.
    """

    path: str
    sha256: str


@dataclass(frozen=True)
class Observation:
    """Pojedyncza obserwacja pomiarowa albo wynik testu.

    Pola opcjonalne mają domyślnie `None`/pustą krotkę, ale walidacja wymusza ich zgodność
    z `kind` i `status` (patrz docstring modułu).
    """

    metric_id: str
    kind: ObservationKind
    unit: str
    status: ObservationStatus
    value: float | None = None
    samples: tuple[float, ...] = ()
    numerator: int | None = None
    denominator: int | None = None
    detail_ref: str | None = None


@dataclass(frozen=True)
class EvidenceRequirement:
    """Wymagania profilu pochodzące z zaufanej polityki, nigdy z walidowanego raportu.

    Obecność ≠ sukces: wymagane identyfikatory muszą jedynie wystąpić w kopercie, więc
    obserwacja ze statusem `missing`/`invalid` spełnia wymaganie obecności. Ocena wartości
    i statusów należy do #416, nie do walidacji kontraktu.
    """

    suite: str
    profile_id: str
    required_metric_ids: tuple[str, ...] = ()
    required_test_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvidenceEnvelope:
    """Wersjonowana koperta dowodowa jednego przebiegu (schema_version=1).

    `schema_version` ma domyślnie 1 i jest polem keyword-only, żeby zachować kolejność pól
    z kontraktu #414 bez naruszania reguły dataclasses o polach z wartością domyślną.
    """

    schema_version: int = field(default=1, kw_only=True)
    run_id: str
    attempt: int
    commit_sha: str
    image_sha256: str | None
    suite: str
    flavor: str
    profile_id: str
    collected_at_utc: str
    harness_hash: str
    environment_hash: str
    observations: tuple[Observation, ...]
    sources: tuple[ArtifactRef, ...]


def _is_int(value: object) -> bool:
    """Zwróć True tylko dla `int`, nigdy dla `bool` (w Pythonie bool dziedziczy po int)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _require_mapping(value: object, context: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise EvidenceError(f"{context}: oczekiwano obiektu (mapping)")
    return value


def _check_keys(mapping: Mapping[str, object], expected: frozenset[str], context: str) -> None:
    actual = set(mapping)
    if actual == expected:
        return
    missing = sorted(str(key) for key in expected - actual)
    extra = sorted(str(key) for key in actual - expected)
    raise EvidenceError(f"{context}: niezgodny zestaw pól (brak={missing}, nadmiarowe={extra})")


def _require_nonempty_str(value: object, context: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise EvidenceError(f"{context}: oczekiwano niepustego łańcucha")
    if "\x00" in value:
        raise EvidenceError(f"{context}: łańcuch nie może zawierać NUL")
    return value


def _require_run_id(value: object, context: str) -> str:
    run_id = _require_nonempty_str(value, context)
    if run_id == _RUN_ID_LOCAL or _RUN_ID_RE.fullmatch(run_id):
        return run_id
    raise EvidenceError(
        f"{context}: niedozwolona wartość {run_id!r}; oczekiwano dodatniej liczby całkowitej "
        f"bez wiodących zer albo {_RUN_ID_LOCAL!r} (ci/common.sh:53-54); wartości zastępcze "
        "takie jak '0' lub 'unknown' są odrzucane"
    )


def _require_sha(value: object, pattern: re.Pattern[str], context: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        length = 40 if pattern is _SHA1_RE else 64
        raise EvidenceError(f"{context}: oczekiwano {length} małych znaków hex")
    return value


def _require_int(value: object, context: str, *, minimum: int | None = None) -> int:
    if not _is_int(value):
        raise EvidenceError(f"{context}: oczekiwano liczby całkowitej")
    number = int(value)  # type: ignore[arg-type]
    if minimum is not None and number < minimum:
        raise EvidenceError(f"{context}: wartość {number} musi być >= {minimum}")
    return number


def _require_number(value: object, context: str) -> float:
    if not _is_number(value):
        raise EvidenceError(f"{context}: oczekiwano skończonej liczby (bool nie jest liczbą)")
    try:
        number = float(value)  # type: ignore[arg-type]
    except OverflowError as exc:
        raise EvidenceError(f"{context}: liczba poza zakresem float") from exc
    if not math.isfinite(number):
        raise EvidenceError(f"{context}: oczekiwano skończonej liczby (NaN/Inf odrzucone)")
    return number


def _validate_relative_path(path: str, context: str) -> None:
    # NUL jest już odrzucany przez _require_nonempty_str dla ArtifactRef.path.
    normalized = path.replace("\\", "/")
    if normalized.startswith("/") or _DRIVE_PREFIX_RE.match(normalized):
        raise EvidenceError(f"{context}: ścieżka musi być względna")
    if any(part == ".." for part in normalized.split("/")):
        raise EvidenceError(f"{context}: ścieżka nie może zawierać traversal ('..')")


def _validate_artifact_ref(raw: object, context: str) -> ArtifactRef:
    mapping = _require_mapping(raw, context)
    _check_keys(mapping, _ARTIFACT_KEYS, context)
    path = _require_nonempty_str(mapping["path"], f"{context}.path")
    _validate_relative_path(path, f"{context}.path")
    sha256 = _require_sha(mapping["sha256"], _SHA256_RE, f"{context}.sha256")
    return ArtifactRef(path=path, sha256=sha256)


def _validate_observation(raw: object, context: str) -> Observation:
    mapping = _require_mapping(raw, context)
    _check_keys(mapping, _OBSERVATION_KEYS, context)
    metric_id = _require_nonempty_str(mapping["metric_id"], f"{context}.metric_id")
    kind_raw = mapping["kind"]
    if not isinstance(kind_raw, str) or kind_raw not in _KINDS:
        raise EvidenceError(f"{context}.kind: nieznany rodzaj obserwacji {kind_raw!r}")
    status_raw = mapping["status"]
    if not isinstance(status_raw, str) or status_raw not in _STATUSES:
        raise EvidenceError(f"{context}.status: nieznany status obserwacji {status_raw!r}")
    unit_raw = mapping["unit"]
    if not isinstance(unit_raw, str) or unit_raw not in ALLOWED_UNITS:
        raise EvidenceError(f"{context}.unit: jednostka {unit_raw!r} spoza ALLOWED_UNITS")

    value_raw = mapping["value"]
    value = None if value_raw is None else _require_number(value_raw, f"{context}.value")

    samples_raw = mapping["samples"]
    if not isinstance(samples_raw, (list, tuple)):
        raise EvidenceError(f"{context}.samples: oczekiwano listy liczb")
    samples = tuple(_require_number(sample, f"{context}.samples[{index}]") for index, sample in enumerate(samples_raw))

    numerator_raw = mapping["numerator"]
    numerator = None if numerator_raw is None else _require_int(numerator_raw, f"{context}.numerator")
    denominator_raw = mapping["denominator"]
    denominator = None if denominator_raw is None else _require_int(denominator_raw, f"{context}.denominator")

    detail_raw = mapping["detail_ref"]
    detail_ref = None if detail_raw is None else _require_nonempty_str(detail_raw, f"{context}.detail_ref")

    kind = cast(ObservationKind, kind_raw)
    status = cast(ObservationStatus, status_raw)
    measured = status == "measured"

    if kind in ("gauge", "counter"):
        if numerator is not None or denominator is not None:
            raise EvidenceError(f"{context}: {kind} nie może mieć numerator/denominator")
        if measured:
            if value is None:
                raise EvidenceError(f"{context}: {kind} przy status=measured wymaga value")
        else:
            if value is not None:
                raise EvidenceError(f"{context}: {kind} przy status={status} wymaga value=None")
            if samples:
                raise EvidenceError(f"{context}: {kind} przy status={status} nie może mieć samples")
        if kind == "counter" and measured and samples:
            total = math.fsum(samples)
            if not math.isclose(cast(float, value), total, rel_tol=1e-9, abs_tol=1e-9):
                raise EvidenceError(f"{context}: niezgodne sumy counter: value={value!r}, suma(samples)={total!r}")
    elif kind == "ratio":
        if samples:
            raise EvidenceError(f"{context}: ratio nie może mieć samples")
        if measured:
            if numerator is None or denominator is None:
                raise EvidenceError(f"{context}: ratio przy status=measured wymaga numerator i denominator")
            if numerator < 0:
                raise EvidenceError(f"{context}: ratio wymaga numerator >= 0")
            if denominator <= 0:
                raise EvidenceError(f"{context}: ratio wymaga denominator > 0")
            if value is not None and unit_raw in ("1", "%"):
                expected = numerator / denominator * (100.0 if unit_raw == "%" else 1.0)
                if not math.isclose(value, expected, rel_tol=1e-9, abs_tol=1e-9):
                    raise EvidenceError(
                        f"{context}: niezgodne sumy ratio: value={value!r}, numerator/denominator={expected!r}"
                    )
        else:
            if value is not None:
                raise EvidenceError(f"{context}: ratio przy status={status} wymaga value=None")
            if numerator is not None or denominator is not None:
                raise EvidenceError(f"{context}: ratio przy status={status} nie może mieć numerator/denominator")
    else:  # test_result
        if samples:
            raise EvidenceError(f"{context}: test_result nie może mieć samples")
        if numerator is not None or denominator is not None:
            raise EvidenceError(f"{context}: test_result nie może mieć numerator/denominator")
        if measured:
            if detail_ref is None:
                raise EvidenceError(f"{context}: test_result przy status=measured wymaga detail_ref")
            if value not in (0.0, 1.0):
                raise EvidenceError(
                    f"{context}: test_result przy status=measured wymaga value 0.0 (fail) albo 1.0 (pass)"
                )
        elif value is not None:
            raise EvidenceError(f"{context}: test_result przy status={status} wymaga value=None")

    return Observation(
        metric_id=metric_id,
        kind=kind,
        unit=unit_raw,
        status=status,
        value=value,
        samples=samples,
        numerator=numerator,
        denominator=denominator,
        detail_ref=detail_ref,
    )


def _validate_requirement(requirement: object, context: str) -> EvidenceRequirement:
    if not isinstance(requirement, EvidenceRequirement):
        raise EvidenceError(f"{context}: oczekiwano EvidenceRequirement")
    suite = _require_nonempty_str(requirement.suite, f"{context}.suite")
    profile_id = _require_nonempty_str(requirement.profile_id, f"{context}.profile_id")

    def ids_tuple(values: object, field_name: str) -> tuple[str, ...]:
        if not isinstance(values, (tuple, list)):
            raise EvidenceError(f"{context}.{field_name}: oczekiwano krotki identyfikatorów")
        return tuple(
            _require_nonempty_str(value, f"{context}.{field_name}[{index}]") for index, value in enumerate(values)
        )

    return EvidenceRequirement(
        suite=suite,
        profile_id=profile_id,
        required_metric_ids=ids_tuple(requirement.required_metric_ids, "required_metric_ids"),
        required_test_ids=ids_tuple(requirement.required_test_ids, "required_test_ids"),
    )


def _enforce_requirements(
    envelope: EvidenceEnvelope,
    requirements: tuple[EvidenceRequirement, ...],
) -> None:
    if isinstance(requirements, (str, bytes)) or not isinstance(requirements, (tuple, list)):
        raise EvidenceError("requirements: oczekiwano sekwencji EvidenceRequirement")
    checked = tuple(
        _validate_requirement(requirement, f"requirements[{index}]") for index, requirement in enumerate(requirements)
    )
    if not checked:
        return
    matching = [
        requirement
        for requirement in checked
        if requirement.suite == envelope.suite and requirement.profile_id == envelope.profile_id
    ]
    if not matching:
        raise EvidenceError(
            f"requirements: brak wymagań dla suite={envelope.suite!r}, profile_id={envelope.profile_id!r}"
        )
    available_metrics = {observation.metric_id for observation in envelope.observations}
    available_tests = {
        observation.metric_id for observation in envelope.observations if observation.kind == "test_result"
    }
    for requirement in matching:
        missing_metrics = sorted(set(requirement.required_metric_ids) - available_metrics)
        if missing_metrics:
            raise EvidenceError(f"requirements: brak wymaganych metryk {missing_metrics}")
        missing_tests = sorted(set(requirement.required_test_ids) - available_tests)
        if missing_tests:
            raise EvidenceError(f"requirements: brak wymaganych testów {missing_tests}")


def validate_evidence(
    document: Mapping[str, object],
    requirements: tuple[EvidenceRequirement, ...],
) -> EvidenceEnvelope:
    """Zweryfikuj dokument JSON koperty i wymagania profilu, zwróć `EvidenceEnvelope`.

    Argumenty:
    - `document`: zdekodowany obiekt JSON (albo równoważny `Mapping`) o dokładnie polach
      kontraktu #414; nadmiarowe/brakujące pola są błędem.
    - `requirements`: krotka `EvidenceRequirement` z zaufanej polityki. Pusta krotka
      oznacza walidację wyłącznie strukturalną (używaną przez `load_evidence`). Gdy
      wymagania są podane, koperta musi pasować do co najmniej jednego z nich po
      `(suite, profile_id)`, a wszystkie wymagane identyfikatory muszą być obecne
      (dla `required_test_ids` jako obserwacje `kind="test_result"`). **Obecność ≠ sukces:**
      obserwacja `missing`/`invalid` spełnia wymaganie obecności; ocena należy do #416.

    `run_id` musi być dodatnią liczbą całkowitą bez wiodących zer albo jawnym `"local"`
    z `ci_run_id()` (`ci/common.sh:53-54`); wartości zastępcze `"0"`/`"unknown"` i puste
    są odrzucane.

    Wartości: nowy, znormalizowany `EvidenceEnvelope` (liczby jako `float`, `int` bez
    `bool`, `samples` jako krotka). Błąd: `EvidenceError` przy każdej niezgodności,
    w tym dla pustej listy obserwacji, duplikatu `metric_id`, złego SHA, złej jednostki,
    NaN/Inf, `bool` jako liczby, `ratio` z mianownikiem 0, niezgodnych sum oraz braku
    `image_sha256` dla suity z `IMAGE_REQUIRED_SUITES` (np. `perf`). Dla `unit` (job 4)
    `image_sha256=None` jest dozwolone; przy `test_result` status `measured` wymaga
    `value` 1.0/0.0 i `detail_ref`, a `not_applicable` oznacza skipped.
    """
    mapping = _require_mapping(document, "koperta")
    _check_keys(mapping, _ENVELOPE_KEYS, "koperta")

    schema_version = mapping["schema_version"]
    if not _is_int(schema_version):
        raise EvidenceError("koperta.schema_version: oczekiwano liczby całkowitej 1")
    if schema_version != 1:
        raise EvidenceError(f"koperta.schema_version: nieznana wersja {schema_version!r} (obsługiwana: 1)")

    run_id = _require_run_id(mapping["run_id"], "koperta.run_id")
    attempt = _require_int(mapping["attempt"], "koperta.attempt", minimum=1)
    commit_sha = _require_sha(mapping["commit_sha"], _SHA1_RE, "koperta.commit_sha")
    image_raw = mapping["image_sha256"]
    image_sha256 = None if image_raw is None else _require_sha(image_raw, _SHA256_RE, "koperta.image_sha256")
    suite = _require_nonempty_str(mapping["suite"], "koperta.suite")
    if image_sha256 is None and suite in IMAGE_REQUIRED_SUITES:
        raise EvidenceError(f"koperta.image_sha256: wymagany dla suity {suite!r} (pomiar obrazu/VM)")
    flavor = _require_nonempty_str(mapping["flavor"], "koperta.flavor")
    profile_id = _require_nonempty_str(mapping["profile_id"], "koperta.profile_id")
    collected_at_utc = _require_nonempty_str(mapping["collected_at_utc"], "koperta.collected_at_utc")
    harness_hash = _require_sha(mapping["harness_hash"], _SHA256_RE, "koperta.harness_hash")
    environment_hash = _require_sha(mapping["environment_hash"], _SHA256_RE, "koperta.environment_hash")

    observations_raw = mapping["observations"]
    if not isinstance(observations_raw, (list, tuple)):
        raise EvidenceError("koperta.observations: oczekiwano listy obserwacji")
    if not observations_raw:
        raise EvidenceError("koperta.observations: pusta lista nie jest dowodem (użyj status=missing)")
    observations: list[Observation] = []
    seen_metric_ids: set[str] = set()
    for index, raw_observation in enumerate(observations_raw):
        observation = _validate_observation(raw_observation, f"koperta.observations[{index}]")
        if observation.metric_id in seen_metric_ids:
            raise EvidenceError(f"koperta.observations[{index}]: duplikat metric_id {observation.metric_id!r}")
        seen_metric_ids.add(observation.metric_id)
        observations.append(observation)

    sources_raw = mapping["sources"]
    if not isinstance(sources_raw, (list, tuple)):
        raise EvidenceError("koperta.sources: oczekiwano listy ArtifactRef")
    sources = tuple(
        _validate_artifact_ref(raw_source, f"koperta.sources[{index}]") for index, raw_source in enumerate(sources_raw)
    )

    envelope = EvidenceEnvelope(
        schema_version=1,
        run_id=run_id,
        attempt=attempt,
        commit_sha=commit_sha,
        image_sha256=image_sha256,
        suite=suite,
        flavor=flavor,
        profile_id=profile_id,
        collected_at_utc=collected_at_utc,
        harness_hash=harness_hash,
        environment_hash=environment_hash,
        observations=tuple(observations),
        sources=sources,
    )
    _enforce_requirements(envelope, requirements)
    return envelope


def _reject_json_constant(raw: str) -> object:
    raise EvidenceError(f"niedozwolona stała JSON {raw!r} (NaN/Infinity)")


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise EvidenceError(f"duplikat klucza JSON: {key!r}")
        result[key] = value
    return result


def load_evidence(path: Path) -> EvidenceEnvelope:
    """Wczytaj kopertę z pliku JSON bez wykonywania kodu, z limitem rozmiaru.

    Argument `path`: ścieżka pliku. Odczyt jest ograniczony do `MAX_EVIDENCE_BYTES + 1`
    bajtów (przekroczenie limitu -> `EvidenceError`). Duplikaty kluczy JSON oraz stałe
    NaN/Infinity są odrzucane przez `object_pairs_hook`/`parse_constant`. Brak pliku,
    pusty lub ucięty JSON, niepoprawne UTF-8 i błędy struktury również dają `EvidenceError`.
    Wynik przechodzi walidację strukturalną (`validate_evidence(..., requirements=())`).
    """
    file_path = Path(path)
    try:
        with file_path.open("rb") as handle:
            payload = handle.read(MAX_EVIDENCE_BYTES + 1)
    except OSError as exc:
        raise EvidenceError(f"nie można odczytać dowodu {file_path}: {exc}") from exc
    if len(payload) > MAX_EVIDENCE_BYTES:
        raise EvidenceError(f"dowód {file_path}: przekroczony limit {MAX_EVIDENCE_BYTES} B")
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise EvidenceError(f"dowód {file_path}: niepoprawne kodowanie UTF-8") from exc
    try:
        document = json.loads(
            text,
            object_pairs_hook=_no_duplicate_keys,
            parse_constant=_reject_json_constant,
        )
    except EvidenceError:
        raise
    except (json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise EvidenceError(f"dowód {file_path}: niepoprawny lub ucięty JSON: {exc}") from exc
    if not isinstance(document, Mapping):
        raise EvidenceError(f"dowód {file_path}: oczekiwano obiektu JSON na najwyższym poziomie")
    return validate_evidence(document, ())


def write_evidence(path: Path, envelope: EvidenceEnvelope) -> None:
    """Zapisz kopertę atomowo i deterministycznie jako JSON (`sort_keys=True`).

    Argumenty: `path` — plik docelowy; `envelope` — koperta, która przed zapisem przechodzi
    walidację strukturalną (błędna koperta nie tworzy pliku). Zapis używa pliku tymczasowego
    w katalogu docelowym, `fsync` i `os.replace`; przy błędzie plik tymczasowy jest usuwany,
    a plik docelowy nie powstaje (lub zostaje poprzednia wersja). `allow_nan=False` blokuje
    też NaN/Inf na poziomie serializacji.
    """
    if not isinstance(envelope, EvidenceEnvelope):
        raise EvidenceError("write_evidence: oczekiwano EvidenceEnvelope")
    validated = validate_evidence(cast(Mapping[str, object], asdict(envelope)), ())
    payload = (
        json.dumps(
            asdict(validated),
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
        )
        + "\n"
    )
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, target)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary_path.unlink(missing_ok=True)
        raise


def evidence_filename(suite: str, flavor: str, attempt: int) -> str:
    """Zwróć deterministyczną nazwę `<suite>-<flavor>-<attempt>.json`.

    Walidacja znaków zapobiega kolizjom i traversal: `suite` to małe litery/cyfry/`_`
    zaczynające się literą (bez `-`), `flavor` to małe litery/cyfry/`.`/`_`/`-` zaczynające
    się literą lub cyfrą, a `attempt` to całkowita liczba >= 1. Brak `-` w `suite` sprawia,
    że pierwszy `-` jednoznacznie oddziela suitę od flavora, więc różne pary
    `(suite, flavor)` i różne próby nie mogą wygenerować tej samej nazwy pliku.
    """
    if not isinstance(suite, str) or not _SUITE_RE.fullmatch(suite):
        raise EvidenceError(f"evidence_filename: nieprawidłowa nazwa suity {suite!r}")
    if not isinstance(flavor, str) or not _FLAVOR_RE.fullmatch(flavor):
        raise EvidenceError(f"evidence_filename: nieprawidłowa nazwa flavora {flavor!r}")
    if not _is_int(attempt) or attempt < 1:
        raise EvidenceError(f"evidence_filename: attempt musi być liczbą całkowitą >= 1, jest {attempt!r}")
    return f"{suite}-{flavor}-{attempt}.json"


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise EvidenceError(f"nie można odczytać pliku {path}: {exc}") from exc
    return digest.hexdigest()


def harness_hash(paths: Sequence[Path], root: Path) -> str:
    """Policz SHA-256 posortowanej listy `(ścieżka względna, sha256 pliku)` aparatury.

    Argumenty:
    - `paths`: niepusta sekwencja plików (absolutnych albo względnych wobec `root`);
      każdy musi leżeć wewnątrz `root` (także po rozwiązaniu symlinków), być plikiem,
      a zduplikowane ścieżki kanoniczne są błędem.
    - `root`: katalog bazowy; ścieżki w hashu są względne wobec niego w notacji POSIX.

    Kanoniczna reprezentacja to `json.dumps(sorted([(ścieżka, sha256), ...]),
    separators=(",", ":"), ensure_ascii=False)` w UTF-8; z tego liczony jest SHA-256.
    Kolejność argumentów nie ma znaczenia, zmiana treści lub ścieżki zmienia wynik.

    Ostrzeżenie (świadoma konsekwencja z komentarza #414): dla perf `paths` obejmuje
    `ci/perf.sh`, `tests/perf-remote.sh` i `ci/perf-budget.env`. Włączenie pliku progów
    `ci/perf-budget.env` oznacza, że każda zmiana budżetu/polityki zmienia tożsamość
    aparatury (`harness_hash`), co odbiega od zasady „zmiana progu nie zmienia pomiaru”
    i może przerywać ciągłość historii w #415 przy kalibracji (#10). Alternatywą jest
    osobny `policy_hash` z progami i `harness_hash` bez nich.
    """
    root_path = Path(root)
    try:
        root_resolved = root_path.resolve(strict=True)
    except OSError as exc:
        raise EvidenceError(f"harness_hash: nie można rozwiązać root {root_path}: {exc}") from exc
    if not root_resolved.is_dir():
        raise EvidenceError(f"harness_hash: root {root_path} nie jest katalogiem")
    if isinstance(paths, (str, bytes)) or not isinstance(paths, Sequence):
        raise EvidenceError("harness_hash: paths musi być sekwencją ścieżek")
    if not paths:
        raise EvidenceError("harness_hash: paths nie może być puste")

    pairs: dict[str, str] = {}
    for raw_path in paths:
        try:
            candidate = Path(raw_path)
        except TypeError as exc:
            raise EvidenceError(f"harness_hash: nieprawidłowa ścieżka {raw_path!r}") from exc
        if not candidate.is_absolute():
            candidate = root_resolved / candidate
        try:
            resolved = candidate.resolve(strict=True)
        except OSError as exc:
            raise EvidenceError(f"harness_hash: brak pliku {candidate}: {exc}") from exc
        if not resolved.is_relative_to(root_resolved):
            raise EvidenceError(f"harness_hash: ścieżka {raw_path!s} wykracza poza root")
        if not resolved.is_file():
            raise EvidenceError(f"harness_hash: {raw_path!s} nie jest plikiem")
        relative = resolved.relative_to(root_resolved).as_posix()
        if relative in pairs:
            raise EvidenceError(f"harness_hash: duplikat ścieżki {relative!r}")
        pairs[relative] = _file_sha256(resolved)

    canonical = json.dumps(
        sorted(pairs.items()),
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def environment_hash(runner_image: str, kernel: str, qemu: str) -> str:
    """Policz SHA-256 kanonicznej reprezentacji środowiska runnera.

    Argumenty `runner_image`, `kernel`, `qemu` muszą być niepustymi łańcuchami. Kanoniczna
    reprezentacja to lista JSON `[runner_image, kernel, qemu]` (`separators=(",", ":")`,
    `ensure_ascii=False`) zakodowana w UTF-8; SHA-256 z tych bajtów jest zwracany jako
    64 małych znaków hex.
    """
    values = []
    for name, value in (("runner_image", runner_image), ("kernel", kernel), ("qemu", qemu)):
        values.append(_require_nonempty_str(value, f"environment_hash.{name}"))
    canonical = json.dumps(values, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def matches_run(
    envelope: EvidenceEnvelope,
    *,
    commit_sha: str,
    run_id: str,
    attempt: int,
    flavor: str,
    image_sha256: str | None,
) -> None:
    """Sprawdź, że koperta należy do wskazanego przebiegu; w razie różnicy podnieś `EvidenceError`.

    Porównuje `commit_sha` (40 hex), `run_id` (dodatnia liczba całkowita bez wiodących
    zer albo `"local"` z `ci_run_id()`, `ci/common.sh:53-54`), `attempt` (>= 1),
    `flavor` oraz `image_sha256` (64 hex albo `None`). `None` oznacza przebieg bez
    tożsamości obrazu, więc koperta z innym obrazem (także z digestem, gdy oczekiwano
    `None`, i odwrotnie) jest odrzucana. Sukces zwraca `None`; nic nie modyfikuje.
    """
    if not isinstance(envelope, EvidenceEnvelope):
        raise EvidenceError("matches_run: oczekiwano EvidenceEnvelope")
    expected_commit = _require_sha(commit_sha, _SHA1_RE, "commit_sha")
    expected_run_id = _require_run_id(run_id, "run_id")
    expected_attempt = _require_int(attempt, "attempt", minimum=1)
    expected_flavor = _require_nonempty_str(flavor, "flavor")
    expected_image = None if image_sha256 is None else _require_sha(image_sha256, _SHA256_RE, "image_sha256")

    mismatches: list[str] = []
    if envelope.commit_sha != expected_commit:
        mismatches.append("commit_sha")
    if envelope.run_id != expected_run_id:
        mismatches.append("run_id")
    if envelope.attempt != expected_attempt:
        mismatches.append("attempt")
    if envelope.flavor != expected_flavor:
        mismatches.append("flavor")
    if envelope.image_sha256 != expected_image:
        mismatches.append("image_sha256")
    if mismatches:
        raise EvidenceError(f"dowód nie należy do tego przebiegu (niezgodne: {', '.join(mismatches)})")
