"""Image completeness and base identity for the platform release (#224)."""

import hashlib
import json
import sys
from pathlib import Path

import pytest
from platform_image_cases import FAULTS, stage_candidate

from ci.verify_platform_images import CATALOG, main, unique_keys, verify


def test_catalog_covers_packer_variants():
    names = {p.name.removesuffix(".pkr.hcl") for p in (CATALOG.parents[1] / "packer").glob("wlb-*.pkr.hcl")}
    assert set(json.loads(CATALOG.read_text())) == names


@pytest.mark.parametrize("fault", ["none", "reordered", *FAULTS])
def test_candidate(tmp_path: Path, fault: str):
    manifest = stage_candidate(tmp_path, fault)
    if fault not in FAULTS:
        verify("1.2.0", manifest, tmp_path)
    else:
        with pytest.raises(ValueError, match=FAULTS[fault]):
            verify("1.2.0", manifest, tmp_path)


def test_duplicate_variant():
    with pytest.raises(ValueError, match="duplicate"):
        json.loads('{"wlb-memory": 1, "wlb-memory": 2}', object_pairs_hook=unique_keys)


def _candidate(tmp_path: Path, payload: object) -> Path:
    manifest = tmp_path / "candidate.json"
    manifest.write_text(json.dumps(payload))
    return manifest


def test_manifest_duplicate_key_is_rejected(tmp_path: Path):
    # Duplikat klucza w manifeście musi zostać odrzucony przez object_pairs_hook=unique_keys.
    manifest = tmp_path / "candidate.json"
    manifest.write_text('{"schema": 1, "schema": 2, "version": "1.2.0", "images": {}}')
    with pytest.raises(ValueError, match="duplicate JSON key"):
        verify("1.2.0", manifest, tmp_path)


def test_catalog_duplicate_key_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    catalog = tmp_path / "catalog.json"
    catalog.write_text('{"wlb-general": null, "wlb-general": null}')
    monkeypatch.setattr("ci.verify_platform_images.CATALOG", catalog)
    with pytest.raises(ValueError, match="duplicate JSON key"):
        verify("1.2.0", _candidate(tmp_path, {"schema": 1, "version": "1.2.0", "images": {}}), tmp_path)


def test_candidate_must_be_a_dict(tmp_path: Path):
    with pytest.raises(ValueError, match=r"^invalid candidate fields$"):
        verify("1.2.0", _candidate(tmp_path, ["schema", "version", "images"]), tmp_path)


def test_candidate_missing_field_is_rejected(tmp_path: Path):
    # Guard pól musi odrzucić brak "images" jako ValueError, nie KeyError/TypeError.
    with pytest.raises(ValueError, match=r"^invalid candidate fields$"):
        verify("1.2.0", _candidate(tmp_path, {"schema": 1, "version": "1.2.0"}), tmp_path)


def test_candidate_extra_field_is_rejected(tmp_path: Path):
    payload = {"schema": 1, "version": "1.2.0", "images": {}, "extra": True}
    with pytest.raises(ValueError, match=r"^invalid candidate fields$"):
        verify("1.2.0", _candidate(tmp_path, payload), tmp_path)


def test_schema_must_be_int_one(tmp_path: Path):
    # schema=2 łapie warunek wartości; schema=True przechodzi == 1, więc potrzebny guard typu.
    with pytest.raises(ValueError, match=r"^invalid schema or target version$"):
        verify("1.2.0", _candidate(tmp_path, {"schema": 2, "version": "1.2.0", "images": {}}), tmp_path)
    with pytest.raises(ValueError, match=r"^invalid schema or target version$"):
        verify("1.2.0", _candidate(tmp_path, {"schema": True, "version": "1.2.0", "images": {}}), tmp_path)


def test_top_level_version_must_match(tmp_path: Path):
    with pytest.raises(ValueError, match=r"^invalid schema or target version$"):
        verify("1.2.0", _candidate(tmp_path, {"schema": 1, "version": "1.1.0", "images": {}}), tmp_path)


def test_images_must_be_a_dict(tmp_path: Path):
    payload = {"schema": 1, "version": "1.2.0", "images": ["wlb-general"]}
    with pytest.raises(ValueError, match=r"^image set differs from the release catalog$"):
        verify("1.2.0", _candidate(tmp_path, payload), tmp_path)


def test_record_must_be_a_dict(tmp_path: Path):
    catalog = json.loads(CATALOG.read_text())
    payload = {"schema": 1, "version": "1.2.0", "images": {name: "not-a-record" for name in catalog}}
    with pytest.raises(ValueError, match="invalid image record"):
        verify("1.2.0", _candidate(tmp_path, payload), tmp_path)


def test_one_byte_image_is_digest_mismatch(tmp_path: Path):
    catalog = json.loads(CATALOG.read_text())
    images = {}
    for name, parent in catalog.items():
        (tmp_path / f"{name}.qcow2").write_bytes(b"x")
        images[name] = {
            "sha256": hashlib.sha256(name.encode()).hexdigest(),
            "version": "1.2.0",
            "base_sha256": hashlib.sha256(parent.encode()).hexdigest() if parent else None,
        }
    payload = {"schema": 1, "version": "1.2.0", "images": images}
    with pytest.raises(ValueError, match="image digest mismatch"):
        verify("1.2.0", _candidate(tmp_path, payload), tmp_path)


def test_target_version_format_is_rejected(tmp_path: Path):
    # "1.2" nie jest X.Y.Z — walidacja wersji docelowej musi odrzucić ją własnym komunikatem.
    with pytest.raises(ValueError, match=r"^expected target version X\.Y\.Z$"):
        verify("1.2", _candidate(tmp_path, {"schema": 1, "version": "1.2", "images": {}}), tmp_path)


def test_record_with_wrong_fields_is_rejected(tmp_path: Path):
    # Guard rekordu musi odrzucić dict z niepełnym zestawem pól jako ValueError, nie KeyError.
    catalog = json.loads(CATALOG.read_text())
    images = {name: {"version": "1.2.0"} for name in catalog}
    payload = {"schema": 1, "version": "1.2.0", "images": images}
    with pytest.raises(ValueError, match=r"^wlb-general: invalid image record$"):
        verify("1.2.0", _candidate(tmp_path, payload), tmp_path)


def test_one_byte_images_are_accepted(tmp_path: Path):
    # Przypadek pozytywny: niepusty plik jest OK, a digest musi się zgadzać. Zabija mutację
    # st_size == 0 -> == 1 (przy 1 bajcie nie może być odrzucenia).
    catalog = json.loads(CATALOG.read_text())
    payload_images = {}
    for name, parent in catalog.items():
        (tmp_path / f"{name}.qcow2").write_bytes(b"x")
        payload_images[name] = {
            "sha256": hashlib.sha256(b"x").hexdigest(),
            "version": "1.2.0",
            "base_sha256": hashlib.sha256(b"x").hexdigest() if parent else None,
        }
    verify("1.2.0", _candidate(tmp_path, {"schema": 1, "version": "1.2.0", "images": payload_images}), tmp_path)


def _run_main(monkeypatch: pytest.MonkeyPatch, *argv: str) -> None:
    monkeypatch.setattr(sys, "argv", ["verify_platform_images.py", *argv])


def test_main_success(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    manifest = stage_candidate(tmp_path, "none")
    _run_main(monkeypatch, "1.2.0", str(manifest), str(tmp_path))
    assert main() == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_main_reports_value_error_on_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    manifest = stage_candidate(tmp_path, "none")
    _run_main(monkeypatch, "1.2", str(manifest), str(tmp_path))
    assert main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "invalid platform image set: expected target version X.Y.Z\n"


def test_main_reports_os_error_on_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    _run_main(monkeypatch, "1.2.0", str(tmp_path / "missing.json"), str(tmp_path))
    assert main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("invalid platform image set: ")


def test_main_help_has_documented_contract(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    _run_main(monkeypatch, "--help")
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 0
    captured = capsys.readouterr()
    assert "Verify the image subset of a WLB platform release candidate" in captured.out
    assert "target platform version X.Y.Z" in captured.out
    assert "trusted staging directory containing <variant>.qcow2" in captured.out
    assert "XX" not in captured.out


def test_main_requires_all_arguments(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    _run_main(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert "the following arguments are required: version, manifest, directory" in captured.err
