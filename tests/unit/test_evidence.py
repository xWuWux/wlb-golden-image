"""Testy kontraktu koperty dowodowej (#414, etap 1) — offline, fixtures z sekcji Odbiór."""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import FrozenInstanceError, asdict
from pathlib import Path

import evidence as ev
import perf_summary as ps
import pytest

COMMIT = "a" * 40
IMAGE = "b" * 64
HARNESS = "c" * 64
ENVIRONMENT = "d" * 64
ARTIFACT_SHA = "e" * 64


def make_observation(**overrides: object) -> dict[str, object]:
    observation: dict[str, object] = {
        "metric_id": "boot_to_ready_s",
        "kind": "gauge",
        "unit": "s",
        "status": "measured",
        "value": 12.5,
        "samples": [10.0, 12.5, 15.0],
        "numerator": None,
        "denominator": None,
        "detail_ref": None,
    }
    observation.update(overrides)
    return observation


def make_counter(**overrides: object) -> dict[str, object]:
    observation = make_observation(
        metric_id="restart_count",
        kind="counter",
        unit="count",
        value=6.0,
        samples=[1, 2, 3],
    )
    observation.update(overrides)
    return observation


def make_ratio(**overrides: object) -> dict[str, object]:
    observation = make_observation(
        metric_id="error_ratio",
        kind="ratio",
        unit="1",
        value=0.25,
        samples=[],
        numerator=1,
        denominator=4,
    )
    observation.update(overrides)
    return observation


def make_test_result(**overrides: object) -> dict[str, object]:
    observation = make_observation(
        metric_id="tests/unit/test_x.py::test_ok",
        kind="test_result",
        unit="1",
        status="measured",
        value=1.0,
        samples=[],
        detail_ref="reports/junit.xml",
    )
    observation.update(overrides)
    return observation


def make_document(**overrides: object) -> dict[str, object]:
    document: dict[str, object] = {
        "schema_version": 1,
        "run_id": "123456",
        "attempt": 1,
        "commit_sha": COMMIT,
        "image_sha256": IMAGE,
        "suite": "unit",
        "flavor": "general",
        "profile_id": "default",
        "collected_at_utc": "2026-12-29T13:00:00Z",
        "harness_hash": HARNESS,
        "environment_hash": ENVIRONMENT,
        "observations": [make_observation()],
        "sources": [{"path": "reports/junit.xml", "sha256": ARTIFACT_SHA}],
    }
    document.update(overrides)
    return document


def valid_envelope(**overrides: object) -> ev.EvidenceEnvelope:
    document = make_document()
    values: dict[str, object] = {
        "schema_version": 1,
        "run_id": document["run_id"],
        "attempt": document["attempt"],
        "commit_sha": document["commit_sha"],
        "image_sha256": document["image_sha256"],
        "suite": document["suite"],
        "flavor": document["flavor"],
        "profile_id": document["profile_id"],
        "collected_at_utc": document["collected_at_utc"],
        "harness_hash": document["harness_hash"],
        "environment_hash": document["environment_hash"],
        "observations": (
            ev.Observation(
                metric_id="boot_to_ready_s",
                kind="gauge",
                unit="s",
                status="measured",
                value=12.5,
                samples=(10.0, 12.5, 15.0),
            ),
        ),
        "sources": (ev.ArtifactRef(path="reports/junit.xml", sha256=ARTIFACT_SHA),),
    }
    values.update(overrides)
    return ev.EvidenceEnvelope(**values)  # type: ignore[arg-type]


REQUIREMENT = ev.EvidenceRequirement(
    suite="unit",
    profile_id="default",
    required_metric_ids=("boot_to_ready_s",),
    required_test_ids=(),
)


# --- prawidłowe fixtures i model danych ---------------------------------------


def test_valid_envelope_normalizes_types_and_is_frozen():
    envelope = ev.validate_evidence(make_document(), (REQUIREMENT,))

    assert envelope.schema_version == 1
    assert envelope.run_id == "123456"
    assert envelope.attempt == 1
    assert envelope.commit_sha == COMMIT
    assert envelope.image_sha256 == IMAGE
    assert envelope.observations[0].value == 12.5
    assert isinstance(envelope.observations, tuple)
    assert envelope.observations[0].samples == (10.0, 12.5, 15.0)
    assert isinstance(envelope.sources, tuple)
    assert envelope.sources[0] == ev.ArtifactRef("reports/junit.xml", ARTIFACT_SHA)
    with pytest.raises(FrozenInstanceError):
        envelope.run_id = "x"  # type: ignore[misc]


def test_valid_all_kinds_and_statuses():
    observations = [
        make_observation(),
        make_counter(),
        make_ratio(),
        make_ratio(metric_id="rating_percent", unit="%", value=25.0),
        make_ratio(metric_id="ratio_without_value", value=None),
        make_test_result(),
        make_test_result(metric_id="test_failed", value=0.0),
        make_observation(metric_id="gauge_missing", status="missing", value=None, samples=[]),
        make_counter(metric_id="counter_invalid", status="invalid", value=None, samples=[]),
        make_ratio(
            metric_id="ratio_not_applicable", status="not_applicable", value=None, numerator=None, denominator=None
        ),
        make_test_result(metric_id="test_skipped", status="not_applicable", value=None, detail_ref=None),
        make_test_result(metric_id="test_missing", status="missing", value=None, detail_ref=None),
    ]
    document = make_document(observations=observations, image_sha256=None, sources=[])
    envelope = ev.validate_evidence(document, ())

    assert len(envelope.observations) == len(observations)
    assert envelope.image_sha256 is None
    assert envelope.sources == ()
    assert envelope.observations[7].status == "missing"
    assert envelope.observations[7].value is None
    assert envelope.observations[9].kind == "ratio"
    assert envelope.observations[6].kind == "test_result"
    assert envelope.observations[6].value == 0.0
    assert envelope.observations[10].status == "not_applicable"
    assert envelope.observations[10].detail_ref is None
    assert envelope.observations[11].status == "missing"
    assert envelope.observations[11].value is None


def test_schema_version_default_on_envelope_is_1():
    envelope = valid_envelope(schema_version=None)
    # jawne nadpisanie None ma zostać odrzucone przy walidacji, a domyślna wartość to 1
    assert (
        ev.EvidenceEnvelope(
            run_id="r",
            attempt=1,
            commit_sha=COMMIT,
            image_sha256=None,
            suite="unit",
            flavor="general",
            profile_id="default",
            collected_at_utc="2026-12-29T00:00:00Z",
            harness_hash=HARNESS,
            environment_hash=ENVIRONMENT,
            observations=(ev.Observation("m", "gauge", "s", "missing"),),
            sources=(),
        ).schema_version
        == 1
    )
    with pytest.raises(ev.EvidenceError):
        ev.validate_evidence(asdict(envelope), ())


def test_requirements_matching_and_test_result_ids():
    requirement = ev.EvidenceRequirement(
        suite="unit",
        profile_id="default",
        required_metric_ids=("boot_to_ready_s", "error_ratio"),
        required_test_ids=("tests/unit/test_x.py::test_ok",),
    )
    document = make_document(observations=[make_observation(), make_ratio(), make_test_result()])
    envelope = ev.validate_evidence(document, (requirement,))
    assert len(envelope.observations) == 3

    # obecność ≠ sukces: missing/invalid spełnia wymaganie obecności; ocena należy do #416
    for status in ("missing", "invalid"):
        unavailable_metric = make_observation(status=status, value=None, samples=[])
        assert ev.validate_evidence(
            make_document(observations=[unavailable_metric, make_ratio(), make_test_result()]), (requirement,)
        )

    missing_test = make_test_result(status="missing", value=None, detail_ref=None)
    assert ev.validate_evidence(
        make_document(observations=[make_observation(), make_ratio(), missing_test]), (requirement,)
    )


# --- walidacja pól koperty ----------------------------------------------------


def test_missing_and_extra_keys_rejected():
    missing = make_document()
    del missing["run_id"]
    with pytest.raises(ev.EvidenceError, match="brak"):
        ev.validate_evidence(missing, ())

    extra = make_document(extra_field="x")
    with pytest.raises(ev.EvidenceError, match="nadmiarowe"):
        ev.validate_evidence(extra, ())

    observation = make_observation(extra="x")
    with pytest.raises(ev.EvidenceError, match="nadmiarowe"):
        ev.validate_evidence(make_document(observations=[observation]), ())


@pytest.mark.parametrize("schema_version", [0, 2, "1", 1.0, True, None])
def test_unknown_or_invalid_schema_version_rejected(schema_version):
    with pytest.raises(ev.EvidenceError, match="schema_version"):
        ev.validate_evidence(make_document(schema_version=schema_version), ())


@pytest.mark.parametrize("attempt", [0, -1, 1.5, True, "1", None])
def test_invalid_attempt_rejected(attempt):
    with pytest.raises(ev.EvidenceError, match="attempt"):
        ev.validate_evidence(make_document(attempt=attempt), ())


@pytest.mark.parametrize(
    "field",
    ["run_id", "suite", "flavor", "profile_id", "collected_at_utc"],
)
@pytest.mark.parametrize("value", ["", "   ", 123, None, "z\x00x"])
def test_empty_or_invalid_identifiers_rejected(field, value):
    with pytest.raises(ev.EvidenceError):
        ev.validate_evidence(make_document(**{field: value}), ())


@pytest.mark.parametrize("run_id", ["1", "123456", "987654321012345678901234567890", "local"])
def test_run_id_accepts_positive_integer_or_explicit_local(run_id):
    envelope = ev.validate_evidence(make_document(run_id=run_id), ())
    assert envelope.run_id == run_id


# "0" to cichy default z ci/flaky_report.py:216; "local" to jawna wartość ci_run_id()
# z ci/common.sh:53-54 dla przebiegów lokalnych. Wszystko inne jest odrzucane.
@pytest.mark.parametrize(
    "run_id",
    [
        "0",
        "00",
        "000000",
        "unknown",
        "UNKNOWN",
        "Unknown",
        "local ",
        " local",
        "LOCAL",
        "Local",
        "",
        "   ",
        "\t\n",
        "-1",
        "+1",
        "01",
        "0123",
        "1.0",
        "1e5",
        "1a",
        "a1",
        "1 2",
        "123\n",
        " 123",
        "123 ",
        "0x10",
        "None",
        "null",
        "NaN",
        "١٢٣",
    ],
)
def test_run_id_rejects_placeholders_and_unexpected_formats(run_id):
    with pytest.raises(ev.EvidenceError, match="run_id"):
        ev.validate_evidence(make_document(run_id=run_id), ())


@pytest.mark.parametrize("run_id", ["0", "unknown", "", "   ", "other"])
def test_run_id_rejects_placeholders_in_python_envelope_write(tmp_path, run_id):
    envelope = valid_envelope(run_id=run_id)
    target = tmp_path / "should-not-be-created.json"
    with pytest.raises(ev.EvidenceError, match="run_id"):
        ev.write_evidence(target, envelope)
    assert not target.exists()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("commit_sha", "a" * 39),
        ("commit_sha", "a" * 41),
        ("commit_sha", "g" * 40),
        ("commit_sha", "A" * 40),
        ("commit_sha", 123),
        ("commit_sha", None),
        ("image_sha256", "b" * 63),
        ("image_sha256", "b" * 65),
        ("image_sha256", "z" * 64),
        ("image_sha256", "B" * 64),
        ("image_sha256", 123),
        ("harness_hash", "c" * 63),
        ("harness_hash", "C" * 64),
        ("harness_hash", None),
        ("environment_hash", "d" * 63),
        ("environment_hash", "D" * 64),
        ("environment_hash", 1),
    ],
)
def test_invalid_hashes_rejected(field, value):
    with pytest.raises(ev.EvidenceError):
        ev.validate_evidence(make_document(**{field: value}), ())


@pytest.mark.parametrize("value", [[], "x", None, 1])
def test_document_must_be_mapping(value):
    with pytest.raises(ev.EvidenceError, match="obiekt"):
        ev.validate_evidence(value, ())  # type: ignore[arg-type]


@pytest.mark.parametrize("value", [[], "x", 1])
def test_observations_must_be_nonempty_sequence(value):
    with pytest.raises(ev.EvidenceError):
        ev.validate_evidence(make_document(observations=value), ())


@pytest.mark.parametrize("value", ["x", 1, None])
def test_sources_must_be_sequence_but_may_be_empty(value):
    with pytest.raises(ev.EvidenceError):
        ev.validate_evidence(make_document(sources=value), ())
    assert ev.validate_evidence(make_document(sources=[]), ()).sources == ()


def test_empty_observations_rejected_as_no_evidence():
    with pytest.raises(ev.EvidenceError, match="pusta lista"):
        ev.validate_evidence(make_document(observations=[]), ())


def test_duplicate_metric_id_rejected():
    observations = [make_observation(), make_observation()]
    with pytest.raises(ev.EvidenceError, match="duplikat metric_id"):
        ev.validate_evidence(make_document(observations=observations), ())


def test_observation_must_be_mapping_and_have_exact_keys():
    with pytest.raises(ev.EvidenceError, match="obiekt"):
        ev.validate_evidence(make_document(observations=["x"]), ())
    observation = make_observation()
    del observation["unit"]
    with pytest.raises(ev.EvidenceError, match="brak"):
        ev.validate_evidence(make_document(observations=[observation]), ())


@pytest.mark.parametrize("kind", ["", "histogram", 1, None])
def test_unknown_kind_rejected(kind):
    with pytest.raises(ev.EvidenceError, match="kind"):
        ev.validate_evidence(make_document(observations=[make_observation(kind=kind)]), ())


@pytest.mark.parametrize("status", ["", "ok", 1, None])
def test_unknown_status_rejected(status):
    with pytest.raises(ev.EvidenceError, match="status"):
        ev.validate_evidence(make_document(observations=[make_observation(status=status)]), ())


@pytest.mark.parametrize("unit", ["", "MB/s", "min", "SECONDS", 1, None])
def test_unit_outside_closed_allowlist_rejected(unit):
    with pytest.raises(ev.EvidenceError, match="ALLOWED_UNITS"):
        ev.validate_evidence(make_document(observations=[make_observation(unit=unit)]), ())


def test_closed_allowlist_accepts_declared_and_perf_units():
    assert frozenset({"s", "ms", "B", "GiB", "MiB/s", "1", "%", "count"}) == ev.ALLOWED_UNITS
    # reużywamy istniejących jednostek perf (ci/perf_summary.py:52-53: workspace_write_mbps/read_mbps)
    assert set(ps.UNITS.values()) <= ev.ALLOWED_UNITS
    assert {"s", "ms", "MiB/s"} <= ev.ALLOWED_UNITS
    for unit in ev.ALLOWED_UNITS:
        obs = (
            make_observation(unit=unit)
            if unit not in ("1", "%")
            else make_ratio(unit=unit, value=0.25 if unit == "1" else 25.0)
        )
        assert ev.validate_evidence(make_document(observations=[obs]), ()).observations[0].unit == unit


# --- liczby, bool, NaN/Inf, sumy ----------------------------------------------


def test_numeric_fields_reject_bool_and_non_numbers():
    for value in (True, False, "1", None if False else "x"):
        with pytest.raises(ev.EvidenceError):
            ev.validate_evidence(make_document(observations=[make_observation(value=value)]), ())


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_numbers_rejected(bad):
    with pytest.raises(ev.EvidenceError, match="skończonej"):
        ev.validate_evidence(make_document(observations=[make_observation(value=bad)]), ())
    with pytest.raises(ev.EvidenceError):
        ev.validate_evidence(
            make_document(observations=[make_observation(metric_id="m2", value=1.0, samples=[1.0, bad])]),
            (),
        )


def test_bool_rejected_in_samples_and_ratio_integers():
    with pytest.raises(ev.EvidenceError):
        ev.validate_evidence(make_document(observations=[make_observation(samples=[1.0, True])]), ())
    with pytest.raises(ev.EvidenceError):
        ev.validate_evidence(make_document(observations=[make_ratio(numerator=True)]), ())
    with pytest.raises(ev.EvidenceError):
        ev.validate_evidence(make_document(observations=[make_ratio(denominator=False)]), ())
    with pytest.raises(ev.EvidenceError):
        ev.validate_evidence(make_document(observations=[make_ratio(numerator=1.0, value=0.25)]), ())


def test_overflowing_integer_rejected_as_number():
    with pytest.raises(ev.EvidenceError, match="zakres"):
        ev.validate_evidence(make_document(observations=[make_observation(value=10**400)]), ())


def test_samples_must_be_list_of_finite_numbers():
    with pytest.raises(ev.EvidenceError, match="listy"):
        ev.validate_evidence(make_document(observations=[make_observation(samples="1,2")]), ())
    with pytest.raises(ev.EvidenceError):
        ev.validate_evidence(make_document(observations=[make_observation(samples=[1.0, "2"])]), ())


def test_gauge_and_counter_value_rules():
    with pytest.raises(ev.EvidenceError, match="wymaga value"):
        ev.validate_evidence(make_document(observations=[make_observation(value=None)]), ())
    with pytest.raises(ev.EvidenceError, match="value=None"):
        ev.validate_evidence(
            make_document(observations=[make_observation(status="missing", value=0.0, samples=[])]),
            (),
        )
    with pytest.raises(ev.EvidenceError, match="samples"):
        ev.validate_evidence(
            make_document(observations=[make_observation(status="not_applicable", value=None, samples=[1.0])]),
            (),
        )
    with pytest.raises(ev.EvidenceError, match="numerator"):
        ev.validate_evidence(make_document(observations=[make_observation(numerator=1, denominator=2)]), ())
    with pytest.raises(ev.EvidenceError, match="numerator"):
        ev.validate_evidence(make_document(observations=[make_counter(numerator=1)]), ())


def test_counter_sum_mismatch_rejected_but_matching_sum_accepted():
    good = ev.validate_evidence(make_document(observations=[make_counter(samples=[1.0, 2.0, 3.0])]), ())
    assert good.observations[0].value == 6.0

    with pytest.raises(ev.EvidenceError, match="niezgodne sumy"):
        ev.validate_evidence(
            make_document(observations=[make_counter(value=10.0, samples=[1.0, 2.0, 3.0])]),
            (),
        )

    # pusty samples jest dozwolony dla counter bez próbek
    assert ev.validate_evidence(make_document(observations=[make_counter(samples=[])]), ()).observations[0].value == 6.0


def test_ratio_rules_denominator_zero_and_consistency():
    with pytest.raises(ev.EvidenceError, match="denominator > 0"):
        ev.validate_evidence(make_document(observations=[make_ratio(denominator=0, value=None)]), ())
    with pytest.raises(ev.EvidenceError, match="denominator > 0"):
        ev.validate_evidence(make_document(observations=[make_ratio(denominator=-1)]), ())
    with pytest.raises(ev.EvidenceError, match="numerator >= 0"):
        ev.validate_evidence(make_document(observations=[make_ratio(numerator=-1, value=None)]), ())
    with pytest.raises(ev.EvidenceError, match="wymaga numerator"):
        ev.validate_evidence(make_document(observations=[make_ratio(numerator=None)]), ())
    with pytest.raises(ev.EvidenceError, match="wymaga numerator"):
        ev.validate_evidence(make_document(observations=[make_ratio(denominator=None)]), ())
    with pytest.raises(ev.EvidenceError, match="niezgodne sumy"):
        ev.validate_evidence(make_document(observations=[make_ratio(value=0.9)]), ())
    with pytest.raises(ev.EvidenceError, match="niezgodne sumy"):
        ev.validate_evidence(make_document(observations=[make_ratio(unit="%", value=90.0)]), ())
    with pytest.raises(ev.EvidenceError, match="samples"):
        ev.validate_evidence(make_document(observations=[make_ratio(samples=[1.0])]), ())
    with pytest.raises(ev.EvidenceError, match="value=None"):
        ev.validate_evidence(
            make_document(observations=[make_ratio(status="missing", value=0.0, numerator=None, denominator=None)]),
            (),
        )
    with pytest.raises(ev.EvidenceError, match="numerator"):
        ev.validate_evidence(
            make_document(observations=[make_ratio(status="invalid", value=None, numerator=1, denominator=4)]),
            (),
        )

    # ratio bez value nadal jest poprawnym measured (konsument może wyliczyć z licznika/mianownika)
    assert ev.validate_evidence(make_document(observations=[make_ratio(value=None)]), ()).observations[0].value is None


def test_test_result_rules():
    # measured: 1.0 = pass, 0.0 = fail/error; detail_ref wymagany
    for value in (0.0, 1.0):
        envelope = ev.validate_evidence(make_document(observations=[make_test_result(value=value)]), ())
        assert envelope.observations[0].value == value
        assert envelope.observations[0].detail_ref == "reports/junit.xml"

    with pytest.raises(ev.EvidenceError, match="detail_ref"):
        ev.validate_evidence(make_document(observations=[make_test_result(detail_ref=None)]), ())
    with pytest.raises(ev.EvidenceError, match="detail_ref"):
        ev.validate_evidence(make_document(observations=[make_test_result(detail_ref="  ")]), ())
    for bad_value in (None, 0.5, 2.0):
        with pytest.raises(ev.EvidenceError, match=r"0\.0.*1\.0"):
            ev.validate_evidence(make_document(observations=[make_test_result(value=bad_value)]), ())
    with pytest.raises(ev.EvidenceError, match="samples"):
        ev.validate_evidence(make_document(observations=[make_test_result(samples=[1.0])]), ())
    with pytest.raises(ev.EvidenceError, match="numerator"):
        ev.validate_evidence(make_document(observations=[make_test_result(numerator=1)]), ())
    with pytest.raises(ev.EvidenceError, match="value=None"):
        ev.validate_evidence(make_document(observations=[make_test_result(status="invalid", value=0.0)]), ())

    # not_applicable = skipped; missing/invalid = brak/uszkodzony raport; detail_ref opcjonalny
    for status in ("missing", "invalid", "not_applicable"):
        envelope = ev.validate_evidence(
            make_document(observations=[make_test_result(status=status, value=None, detail_ref=None)]),
            (),
        )
        assert envelope.observations[0].status == status
        assert envelope.observations[0].value is None
        assert envelope.observations[0].detail_ref is None


def test_image_sha256_required_only_for_image_measurement_suites():
    with pytest.raises(ev.EvidenceError, match="image_sha256"):
        ev.validate_evidence(make_document(suite="perf", image_sha256=None), ())
    for suite in sorted(ev.IMAGE_REQUIRED_SUITES):
        with pytest.raises(ev.EvidenceError, match="image_sha256"):
            ev.validate_evidence(make_document(suite=suite, image_sha256=None), ())

    # job 4 unit może biegać bez tożsamości obrazu
    assert ev.validate_evidence(make_document(suite="unit", image_sha256=None), ()).image_sha256 is None
    # perf z digestem przechodzi
    assert ev.validate_evidence(make_document(suite="perf", image_sha256=IMAGE), ()).image_sha256 == IMAGE


def test_invalid_gauge_counter_status_and_detail_ref_optional():
    for status in ("missing", "invalid"):
        envelope = ev.validate_evidence(
            make_document(
                observations=[
                    make_observation(
                        metric_id=f"m_{status}",
                        status=status,
                        value=None,
                        samples=[],
                        detail_ref="reports/why.txt",
                    )
                ]
            ),
            (),
        )
        assert envelope.observations[0].value is None
        assert envelope.observations[0].detail_ref == "reports/why.txt"


# --- ArtifactRef / traversal --------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "",
        "   ",
        "/etc/passwd",
        "../secret",
        "a/../b",
        "..",
        "a/..",
        "a\\..\\b",
        "C:\\secret.txt",
        "C:/secret.txt",
        "//server/share",
        "a\x00b",
    ],
)
def test_artifact_path_traversal_and_absolute_rejected(path):
    with pytest.raises(ev.EvidenceError):
        ev.validate_evidence(make_document(sources=[{"path": path, "sha256": ARTIFACT_SHA}]), ())


@pytest.mark.parametrize("sha256", ["", "e" * 63, "E" * 64, "z" * 64, 1, None])
def test_artifact_sha256_validated(sha256):
    with pytest.raises(ev.EvidenceError):
        ev.validate_evidence(make_document(sources=[{"path": "reports/a.json", "sha256": sha256}]), ())


def test_artifact_must_be_mapping_with_exact_keys():
    with pytest.raises(ev.EvidenceError):
        ev.validate_evidence(make_document(sources=["reports/a.json"]), ())
    with pytest.raises(ev.EvidenceError):
        ev.validate_evidence(make_document(sources=[{"path": "reports/a.json"}]), ())
    with pytest.raises(ev.EvidenceError):
        ev.validate_evidence(
            make_document(sources=[{"path": "reports/a.json", "sha256": ARTIFACT_SHA, "extra": 1}]),
            (),
        )


# --- requirements -------------------------------------------------------------


def test_requirements_missing_metric_or_test_rejected():
    missing_metric = ev.EvidenceRequirement(
        suite="unit", profile_id="default", required_metric_ids=("boot_to_ready_s", "missing_metric")
    )
    with pytest.raises(ev.EvidenceError, match="brak wymaganych metryk"):
        ev.validate_evidence(make_document(), (missing_metric,))

    missing_test = ev.EvidenceRequirement(
        suite="unit", profile_id="default", required_test_ids=("tests/unit/test_x.py::test_ok",)
    )
    with pytest.raises(ev.EvidenceError, match="brak wymaganych testów"):
        ev.validate_evidence(make_document(), (missing_test,))

    # gauge o tym samym metric_id nie zaspokaja required_test_ids
    wrong_kind = ev.EvidenceRequirement(suite="unit", profile_id="default", required_test_ids=("boot_to_ready_s",))
    with pytest.raises(ev.EvidenceError, match="brak wymaganych testów"):
        ev.validate_evidence(make_document(), (wrong_kind,))


def test_requirements_suite_profile_must_match_envelope():
    other = ev.EvidenceRequirement(suite="perf", profile_id="default", required_metric_ids=("boot_to_ready_s",))
    with pytest.raises(ev.EvidenceError, match="brak wymagań"):
        ev.validate_evidence(make_document(), (other,))
    other_profile = ev.EvidenceRequirement(suite="unit", profile_id="other")
    with pytest.raises(ev.EvidenceError, match="brak wymagań"):
        ev.validate_evidence(make_document(), (other_profile,))


def test_requirements_multiple_matching_all_enforced():
    first = ev.EvidenceRequirement(suite="unit", profile_id="default", required_metric_ids=("boot_to_ready_s",))
    second = ev.EvidenceRequirement(suite="unit", profile_id="default", required_metric_ids=("missing_metric",))
    with pytest.raises(ev.EvidenceError, match="missing_metric"):
        ev.validate_evidence(make_document(), (first, second))


def test_requirements_validation_shapes():
    with pytest.raises(ev.EvidenceError, match="sekwencji"):
        ev.validate_evidence(make_document(), None)  # type: ignore[arg-type]
    with pytest.raises(ev.EvidenceError, match="sekwencji"):
        ev.validate_evidence(make_document(), "bad")  # type: ignore[arg-type]
    with pytest.raises(ev.EvidenceError, match="EvidenceRequirement"):
        ev.validate_evidence(make_document(), ("bad",))  # type: ignore[arg-type]
    for bad in (
        ev.EvidenceRequirement(suite="", profile_id="default"),
        ev.EvidenceRequirement(suite="unit", profile_id=""),
        ev.EvidenceRequirement(suite="unit", profile_id="default", required_metric_ids="boot"),
        ev.EvidenceRequirement(suite="unit", profile_id="default", required_metric_ids=("",)),
        ev.EvidenceRequirement(suite="unit", profile_id="default", required_metric_ids=(1,)),  # type: ignore[arg-type]
        ev.EvidenceRequirement(
            suite="unit",
            profile_id="default",
            required_test_ids=[
                "",
            ],
        ),
    ):
        with pytest.raises(ev.EvidenceError):
            ev.validate_evidence(make_document(), (bad,))

    # lista zamiast krotki jest akceptowana (po normalizacji)
    req_list = [ev.EvidenceRequirement(suite="unit", profile_id="default", required_metric_ids=("boot_to_ready_s",))]
    assert ev.validate_evidence(make_document(), req_list)  # type: ignore[arg-type]


# --- JSON: load_evidence / write_evidence ------------------------------------


def test_write_and_load_roundtrip_deterministic_and_sorted(tmp_path):
    envelope = valid_envelope()
    path = tmp_path / "nested" / "unit-general-1.json"
    ev.write_evidence(path, envelope)
    first = path.read_bytes()
    ev.write_evidence(path, envelope)
    second = path.read_bytes()

    assert first == second
    assert first.endswith(b"\n")
    text = first.decode("utf-8")
    assert text.startswith('{\n  "attempt": 1,\n')
    assert json.loads(text)["commit_sha"] == COMMIT
    assert ev.load_evidence(path) == ev.validate_evidence(make_document(), ())


def test_write_evidence_rejects_invalid_envelope_without_creating_file(tmp_path):
    bad = valid_envelope(
        observations=(
            ev.Observation(
                metric_id="bad_ratio",
                kind="ratio",
                unit="1",
                status="measured",
                value=0.5,
                numerator=1,
                denominator=0,
            ),
        )
    )
    target = tmp_path / "bad.json"
    with pytest.raises(ev.EvidenceError):
        ev.write_evidence(target, bad)
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []

    with pytest.raises(ev.EvidenceError, match="EvidenceEnvelope"):
        ev.write_evidence(target, "not-envelope")  # type: ignore[arg-type]


def test_write_evidence_atomic_failure_leaves_no_target_or_temp(tmp_path, monkeypatch):
    target = tmp_path / "evidence.json"
    envelope = valid_envelope()

    def fail_fsync(fd):
        raise OSError("fsync failed")

    monkeypatch.setattr(ev.os, "fsync", fail_fsync)
    with pytest.raises(OSError, match="fsync failed"):
        ev.write_evidence(target, envelope)
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []

    monkeypatch.undo()

    def fail_replace(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(ev.os, "replace", fail_replace)
    with pytest.raises(OSError, match="replace failed"):
        ev.write_evidence(target, envelope)
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


def test_write_evidence_atomic_failure_preserves_existing_target(tmp_path, monkeypatch):
    target = tmp_path / "evidence.json"
    target.write_text("old-content", encoding="utf-8")

    def fail_replace(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(ev.os, "replace", fail_replace)
    with pytest.raises(OSError, match="replace failed"):
        ev.write_evidence(target, valid_envelope())
    assert target.read_text(encoding="utf-8") == "old-content"
    assert [path.name for path in tmp_path.iterdir()] == ["evidence.json"]


def test_load_evidence_missing_directory_empty_and_truncated(tmp_path):
    with pytest.raises(ev.EvidenceError, match="odczytać"):
        ev.load_evidence(tmp_path / "missing.json")
    with pytest.raises(ev.EvidenceError, match="odczytać"):
        ev.load_evidence(tmp_path)

    empty = tmp_path / "empty.json"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ev.EvidenceError, match="JSON"):
        ev.load_evidence(empty)

    empty_object = tmp_path / "empty-object.json"
    empty_object.write_text("{}", encoding="utf-8")
    with pytest.raises(ev.EvidenceError, match="brak"):
        ev.load_evidence(empty_object)

    truncated = tmp_path / "truncated.json"
    truncated.write_text('{"schema_version": 1, "run_id": "x"', encoding="utf-8")
    with pytest.raises(ev.EvidenceError, match="JSON"):
        ev.load_evidence(truncated)


def test_load_evidence_invalid_utf8_and_non_object(tmp_path):
    bad_utf8 = tmp_path / "bad-utf8.json"
    bad_utf8.write_bytes(b"\xff\xfe{}")
    with pytest.raises(ev.EvidenceError, match="UTF-8"):
        ev.load_evidence(bad_utf8)

    array = tmp_path / "array.json"
    array.write_text("[]", encoding="utf-8")
    with pytest.raises(ev.EvidenceError, match="obiektu JSON"):
        ev.load_evidence(array)


def test_load_evidence_rejects_duplicate_keys_at_any_level(tmp_path):
    top_duplicate = tmp_path / "top-duplicate.json"
    top_duplicate.write_text('{"schema_version": 1, "schema_version": 1}', encoding="utf-8")
    with pytest.raises(ev.EvidenceError, match="duplikat klucza"):
        ev.load_evidence(top_duplicate)

    nested = json.dumps(make_document())
    nested = nested.replace('"unit": "s"', '"unit": "s", "unit": "s"')
    nested_path = tmp_path / "nested-duplicate.json"
    nested_path.write_text(nested, encoding="utf-8")
    with pytest.raises(ev.EvidenceError, match="duplikat klucza"):
        ev.load_evidence(nested_path)


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_load_evidence_rejects_nan_and_infinity_constants(tmp_path, constant):
    text = json.dumps(make_document()).replace('"value": 12.5', f'"value": {constant}')
    path = tmp_path / f"{constant}.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ev.EvidenceError, match="NaN"):
        ev.load_evidence(path)


def test_load_evidence_rejects_overflowing_json_number(tmp_path):
    path = tmp_path / "overflow.json"
    text = json.dumps(make_document()).replace('"value": 12.5', '"value": 1e999')
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ev.EvidenceError):
        ev.load_evidence(path)


def test_load_evidence_rejects_deeply_nested_or_huge_integer_json(tmp_path):
    nested = tmp_path / "nested.json"
    nested.write_text("[" * 3000 + "]" * 3000, encoding="utf-8")
    with pytest.raises(ev.EvidenceError):
        ev.load_evidence(nested)

    huge_int = tmp_path / "huge-int.json"
    huge_int.write_text('{"schema_version": ' + "1" * 5000 + "}", encoding="utf-8")
    with pytest.raises(ev.EvidenceError):
        ev.load_evidence(huge_int)


def test_load_evidence_size_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "MAX_EVIDENCE_BYTES", 64)
    payload = json.dumps(make_document())
    assert len(payload) > 64
    path = tmp_path / "oversize.json"
    path.write_text(payload, encoding="utf-8")
    with pytest.raises(ev.EvidenceError, match="limit"):
        ev.load_evidence(path)


def test_load_evidence_does_not_execute_code_from_report(tmp_path):
    marker = tmp_path / "PWNED"
    injected = f"$(touch {marker})"
    payload = make_document(collected_at_utc=injected)
    path = tmp_path / "payload.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    envelope = ev.load_evidence(path)
    assert envelope.collected_at_utc == injected
    assert not marker.exists()


def test_load_evidence_propagates_structural_validation(tmp_path):
    path = tmp_path / "bad-unit.json"
    path.write_text(json.dumps(make_document(observations=[make_observation(unit="MB/s")])), encoding="utf-8")
    with pytest.raises(ev.EvidenceError):
        ev.load_evidence(path)


# --- evidence_filename: kolizje prób i legów macierzy -------------------------


def test_evidence_filename_format_and_uniqueness():
    assert ev.evidence_filename("perf", "general", 1) == "perf-general-1.json"
    assert ev.evidence_filename("unit", "wlb-general", 12) == "unit-wlb-general-12.json"
    names = {
        ev.evidence_filename(suite, flavor, attempt)
        for suite in ("perf", "unit", "integration")
        for flavor in ("general", "radiologia", "wlb-general")
        for attempt in (1, 2, 10)
    }
    assert len(names) == 3 * 3 * 3


@pytest.mark.parametrize("suite", ["", "Unit", "unit-test", "../unit", "unit/x", "unit.x", "1unit", None])
def test_evidence_filename_rejects_bad_suite(suite):
    with pytest.raises(ev.EvidenceError):
        ev.evidence_filename(suite, "general", 1)  # type: ignore[arg-type]


@pytest.mark.parametrize("flavor", ["", "General", "../general", "general/x", "-general", ".hidden", "general\n", None])
def test_evidence_filename_rejects_bad_flavor(flavor):
    with pytest.raises(ev.EvidenceError):
        ev.evidence_filename("unit", flavor, 1)  # type: ignore[arg-type]


@pytest.mark.parametrize("attempt", [0, -1, True, "1", 1.5, None])
def test_evidence_filename_rejects_bad_attempt(attempt):
    with pytest.raises(ev.EvidenceError):
        ev.evidence_filename("unit", "general", attempt)  # type: ignore[arg-type]


def test_two_attempts_and_two_flavors_do_not_overwrite_and_keep_samples(tmp_path):
    targets = [
        tmp_path / ev.evidence_filename("perf", flavor, attempt)
        for flavor in ("general", "radiologia")
        for attempt in (1, 2)
    ]
    for index, target in enumerate(targets):
        envelope = valid_envelope(
            flavor="general" if "general" in target.name and "radiologia" not in target.name else "radiologia",
            attempt=1 if target.name.endswith("-1.json") else 2,
            observations=(
                ev.Observation(
                    metric_id="boot_to_ready_s",
                    kind="gauge",
                    unit="s",
                    status="measured",
                    value=float(index),
                    samples=(float(index), 1.5),
                ),
            ),
        )
        ev.write_evidence(target, envelope)

    assert len(set(targets)) == 4
    assert all(target.exists() for target in targets)
    values = [ev.load_evidence(target).observations[0].samples for target in targets]
    assert values == [(0.0, 1.5), (1.0, 1.5), (2.0, 1.5), (3.0, 1.5)]


# --- harness_hash / environment_hash ------------------------------------------


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _expected_harness_hash(root: Path, relatives: list[str]) -> str:
    pairs = sorted((rel, _sha256_bytes((root / rel).read_bytes())) for rel in relatives)
    canonical = json.dumps(pairs, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _harness_tree(tmp_path: Path) -> tuple[Path, list[Path], list[str]]:
    root = tmp_path / "repo"
    (root / "ci").mkdir(parents=True)
    (root / "tests").mkdir()
    files = {
        "ci/perf.sh": b"#!/bin/sh\necho perf\n",
        "ci/perf-budget.env": b"boot_to_ready_s=180\n",
        "tests/perf-remote.sh": b"#!/bin/sh\necho remote\n",
    }
    for rel, content in files.items():
        (root / rel).write_bytes(content)
    return root, [root / rel for rel in files], list(files)


def test_harness_hash_is_sorted_deterministic_and_canonical(tmp_path):
    root, paths, relatives = _harness_tree(tmp_path)
    digest = ev.harness_hash(paths, root)
    assert len(digest) == 64
    assert digest == _expected_harness_hash(root, relatives)
    assert ev.harness_hash(list(reversed(paths)), root) == digest
    assert ev.harness_hash([Path(rel) for rel in relatives], root) == digest
    # ta sama lista z absolutnymi ścieżkami wewnątrz root daje ten sam wynik
    assert ev.harness_hash([root / rel for rel in relatives], root) == digest


def test_harness_hash_changes_with_content_path_and_set(tmp_path):
    root, paths, _ = _harness_tree(tmp_path)
    base = ev.harness_hash(paths, root)

    (root / "ci/perf-budget.env").write_text("boot_to_ready_s=200\n", encoding="utf-8")
    assert ev.harness_hash(paths, root) != base

    renamed = root / "ci/perf.sh"
    renamed.write_bytes(b"#!/bin/sh\necho perf\n")
    new_path = root / "ci/perf-copy.sh"
    new_path.write_bytes(renamed.read_bytes())
    assert ev.harness_hash([new_path, paths[1], paths[2]], root) != base
    assert ev.harness_hash([paths[0], paths[1]], root) != ev.harness_hash(paths, root)


def test_harness_hash_rejects_bad_root_and_paths(tmp_path):
    root, paths, _ = _harness_tree(tmp_path)
    with pytest.raises(ev.EvidenceError, match="root"):
        ev.harness_hash(paths, tmp_path / "missing")
    with pytest.raises(ev.EvidenceError, match="katalogiem"):
        ev.harness_hash(paths, paths[0])
    with pytest.raises(ev.EvidenceError, match="sekwencją"):
        ev.harness_hash(str(paths[0]), root)  # type: ignore[arg-type]
    with pytest.raises(ev.EvidenceError, match="puste"):
        ev.harness_hash([], root)
    with pytest.raises(ev.EvidenceError, match="brak pliku"):
        ev.harness_hash([root / "ci/missing.sh"], root)
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    with pytest.raises(ev.EvidenceError, match="poza root"):
        ev.harness_hash([root / ".." / "outside.txt"], root)
    with pytest.raises(ev.EvidenceError, match="plikiem"):
        ev.harness_hash([root / "ci"], root)
    with pytest.raises(ev.EvidenceError, match="duplikat"):
        ev.harness_hash([paths[0], Path("ci/perf.sh")], root)


def test_harness_hash_rejects_symlink_outside_root(tmp_path):
    root, _, _ = _harness_tree(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    link = root / "ci" / "link.sh"
    link.symlink_to(outside)
    with pytest.raises(ev.EvidenceError, match="poza root"):
        ev.harness_hash([link], root)

    inside = root / "ci" / "inside.txt"
    inside.write_text("ok", encoding="utf-8")
    inside_link = root / "ci" / "inside-link.txt"
    inside_link.symlink_to(inside)
    assert ev.harness_hash([inside_link], root) == ev.harness_hash([inside], root)


def test_harness_hash_read_errors_and_invalid_path_type(tmp_path, monkeypatch):
    root, paths, _ = _harness_tree(tmp_path)
    original_open = Path.open

    def broken_open(self, *args, **kwargs):
        if self.name == "perf.sh":
            raise OSError("brak dostępu")
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", broken_open)
    with pytest.raises(ev.EvidenceError, match="odczytać"):
        ev.harness_hash(paths, root)

    monkeypatch.undo()
    with pytest.raises(ev.EvidenceError, match="nieprawidłowa ścieżka"):
        ev.harness_hash([123], root)  # type: ignore[list-item]


def test_environment_hash_is_canonical_and_sensitive():
    runner_image = "ubuntu-24.04-ci@sha256:" + "f" * 64
    kernel = "Linux 6.8.0-45-generic"
    qemu = "QEMU emulator version 8.2.2"
    digest = ev.environment_hash(runner_image, kernel, qemu)
    expected = _sha256_bytes(
        json.dumps([runner_image, kernel, qemu], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )
    assert digest == expected
    assert len(digest) == 64
    assert ev.environment_hash(runner_image, kernel + " x", qemu) != digest
    assert ev.environment_hash(runner_image + " x", kernel, qemu) != digest
    assert ev.environment_hash(runner_image, kernel, qemu + " x") != digest
    # ensure_ascii=False: polski znak jest kodowany UTF-8, nie jako escape
    unicode_digest = ev.environment_hash("obraz-żółć", "jądro", "qemu")
    assert unicode_digest == _sha256_bytes(
        json.dumps(["obraz-żółć", "jądro", "qemu"], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )


@pytest.mark.parametrize(
    ("runner_image", "kernel", "qemu"),
    [
        ("", "k", "q"),
        ("r", "   ", "q"),
        ("r", "k", ""),
        ("r", "k", None),
        (1, "k", "q"),
    ],
)
def test_environment_hash_rejects_invalid_inputs(runner_image, kernel, qemu):
    with pytest.raises(ev.EvidenceError):
        ev.environment_hash(runner_image, kernel, qemu)  # type: ignore[arg-type]


# --- matches_run --------------------------------------------------------------


def test_matches_run_accepts_matching_identity():
    envelope = ev.validate_evidence(make_document(), ())
    assert (
        ev.matches_run(
            envelope,
            commit_sha=COMMIT,
            run_id="123456",
            attempt=1,
            flavor="general",
            image_sha256=IMAGE,
        )
        is None
    )

    no_image = ev.validate_evidence(make_document(image_sha256=None), ())
    assert (
        ev.matches_run(
            no_image,
            commit_sha=COMMIT,
            run_id="123456",
            attempt=1,
            flavor="general",
            image_sha256=None,
        )
        is None
    )

    local_envelope = ev.validate_evidence(make_document(run_id="local"), ())
    assert (
        ev.matches_run(
            local_envelope,
            commit_sha=COMMIT,
            run_id="local",
            attempt=1,
            flavor="general",
            image_sha256=IMAGE,
        )
        is None
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("commit_sha", "f" * 40),
        ("run_id", "999999"),
        ("attempt", 2),
        ("flavor", "radiologia"),
        ("image_sha256", "f" * 64),
    ],
)
def test_matches_run_rejects_each_mismatch(field, value):
    envelope = ev.validate_evidence(make_document(), ())
    arguments = {
        "commit_sha": COMMIT,
        "run_id": "123456",
        "attempt": 1,
        "flavor": "general",
        "image_sha256": IMAGE,
    }
    arguments[field] = value
    with pytest.raises(ev.EvidenceError, match=field):
        ev.matches_run(envelope, **arguments)


def test_matches_run_rejects_image_presence_mismatch_in_both_directions():
    with_image = ev.validate_evidence(make_document(), ())
    without_image = ev.validate_evidence(make_document(image_sha256=None), ())
    with pytest.raises(ev.EvidenceError, match="image_sha256"):
        ev.matches_run(
            with_image,
            commit_sha=COMMIT,
            run_id="123456",
            attempt=1,
            flavor="general",
            image_sha256=None,
        )
    with pytest.raises(ev.EvidenceError, match="image_sha256"):
        ev.matches_run(
            without_image,
            commit_sha=COMMIT,
            run_id="123456",
            attempt=1,
            flavor="general",
            image_sha256=IMAGE,
        )


def test_matches_run_validates_arguments_and_envelope_type():
    envelope = ev.validate_evidence(make_document(), ())
    valid = {
        "commit_sha": COMMIT,
        "run_id": "123456",
        "attempt": 1,
        "flavor": "general",
        "image_sha256": IMAGE,
    }
    for field, value in (
        ("commit_sha", "short"),
        ("run_id", ""),
        ("run_id", "0"),
        ("run_id", "unknown"),
        ("run_id", "   "),
        ("run_id", "other"),
        ("attempt", 0),
        ("attempt", True),
        ("flavor", " "),
        ("image_sha256", "short"),
    ):
        arguments = dict(valid)
        arguments[field] = value
        with pytest.raises(ev.EvidenceError, match=field):
            ev.matches_run(envelope, **arguments)

    with pytest.raises(ev.EvidenceError, match="EvidenceEnvelope"):
        ev.matches_run("not-envelope", **valid)  # type: ignore[arg-type]


def test_matches_run_reports_all_mismatches():
    envelope = ev.validate_evidence(make_document(), ())
    with pytest.raises(ev.EvidenceError) as excinfo:
        ev.matches_run(
            envelope,
            commit_sha="f" * 40,
            run_id="999999",
            attempt=3,
            flavor="radiologia",
            image_sha256="f" * 64,
        )
    message = str(excinfo.value)
    for field in ("commit_sha", "run_id", "attempt", "flavor", "image_sha256"):
        assert field in message


def test_copy_is_independent_of_validated_envelope():
    document = make_document()
    original = copy.deepcopy(document)
    envelope = ev.validate_evidence(document, ())
    assert document == original
    assert envelope.observations[0].metric_id == "boot_to_ready_s"
    # niemodyfikowalność koperty i obserwacji
    with pytest.raises(FrozenInstanceError):
        envelope.observations[0].metric_id = "x"  # type: ignore[misc]
