"""Kontrakt etapu 3: security sprawdza także pakiety z manifestów CI (--ecosystems ci-pip)."""

from pathlib import Path

from ci import check_package_existence as cpe

ROOT = Path(__file__).resolve().parents[2]


def test_security_script_runs_ci_pip_ecosystem():
    """Etap 3 musi przekazywać ci-pip, inaczej parser requirements jest martwy w CI."""
    script = (ROOT / "ci" / "security.sh").read_text(encoding="utf-8")
    assert "--ecosystems python,r,linux,ci-pip" in script


def test_ci_pip_blocks_hallucinated_requirement(tmp_path: Path, monkeypatch, capsys):
    """Zmyślony pakiet w ci/requirements-*.txt blokuje security (fail-closed), bez sieci."""
    req_dir = tmp_path / "ci"
    req_dir.mkdir(parents=True)
    manifest = "pytest==9.2.0\nzmyslony-pakiet-ci-pip==1.0.0\n"
    # Parser agy czyta locki .txt; przyszłościowo może czytać manifesty .in — test ma działać dla obu.
    (req_dir / "requirements-unit.in").write_text(manifest, encoding="utf-8")
    (req_dir / "requirements-unit.txt").write_text(manifest, encoding="utf-8")

    monkeypatch.setattr(
        cpe,
        "default_fetch",
        lambda url: 404 if "zmyslony-pakiet-ci-pip" in url else 200,
    )

    rc = cpe.main(["--root", str(tmp_path), "--ecosystems", "ci-pip"])
    captured = capsys.readouterr()

    assert rc == 1
    assert "zmyslony-pakiet-ci-pip" in captured.err
    assert "ci/requirements-unit.txt" in captured.err
