"""Kontrakt ci/install-lean.sh: wspólny, hermetyczny instalator Lean dla 4d (#458).

Testy nie pobierają nic z sieci — podstawiają sztuczny `curl` kopiujący lokalny fixture
archiwum `.tar.zst`. Weryfikują kody wyjścia (2 walidacja, 1 pobranie/rozpakowanie, 0 sukces),
że na stdout jest wyłącznie katalog `bin`, oraz że katalog tymczasowy jest sprzątany.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "ci" / "install-lean.sh"
VERSION = "4.19.0"
BASH = shutil.which("bash") or "/bin/bash"

# Narzędzia potrzebne do zbudowania prawdziwego fixture .tar.zst i sprawdzenia sumy.
_ARCHIVE_TOOLS = ("tar", "zstd", "sha256sum")
_need_archive = pytest.mark.skipif(
    not all(shutil.which(t) for t in _ARCHIVE_TOOLS),
    reason="wymaga tar+zstd+sha256sum do zbudowania fixture",
)


def _toolbin(names: list[str], extra: dict[str, str] | None = None) -> Path:
    """Katalog z dowiązaniami do wskazanych narzędzi (reszta PATH odcięta) + opcjonalne skrypty."""
    d = Path(os.environ["PYTEST_TMP"]) / f"bin-{len(os.listdir(os.environ['PYTEST_TMP']))}"
    d.mkdir()
    for n in names:
        real = shutil.which(n)
        if real:
            (d / n).symlink_to(real)
        else:
            # Narzędzie nieobecne na runnerze (np. zstd na runnerze unit GitHuba): zaślepka, by
            # `command -v` w install-lean.sh je widział. Testy, które NAPRAWDĘ uruchamiają narzędzie
            # (happy-path, zła suma), są skipif-owane przez _need_archive, więc no-op stub jest
            # bezpieczny i deterministyczny niezależnie od runnera. Bez tego test_zly_toolchain padał,
            # bo skrypt wychodził na braku zstd ZANIM doszedł do walidacji formatu wersji.
            stub = d / n
            stub.write_text("#!/bin/sh\nexit 0\n")
            stub.chmod(0o755)
    for name, body in (extra or {}).items():
        p = d / name
        p.write_text(body)
        p.chmod(0o755)
    return d


def _make_archive(dst_dir: Path) -> Path:
    """Buduje lean-<VER>-linux/bin/lean i pakuje do lean-linux.tar.zst; zwraca ścieżkę archiwum."""
    root = dst_dir / f"lean-{VERSION}-linux" / "bin"
    root.mkdir(parents=True)
    (root / "lean").write_text("#!/bin/sh\necho lean\n")
    (root / "lean").chmod(0o755)
    archive = dst_dir / "lean-linux.tar.zst"
    subprocess.run(  # noqa: S603 - stała lista argumentów, narzędzia z PATH testu, bez wejścia użytkownika
        ["tar", "--zstd", "-cf", str(archive), "-C", str(dst_dir), f"lean-{VERSION}-linux"],  # noqa: S607
        check=True,
    )
    return archive


def _fake_curl(archive: Path) -> str:
    """Skrypt curl, który ignoruje URL i kopiuje gotowe archiwum do celu po -o."""
    return (
        "#!/bin/sh\n"
        'out=""\n'
        'while [ $# -gt 0 ]; do case "$1" in -o) out="$2"; shift 2;; *) shift;; esac; done\n'
        f'cp "{archive}" "$out"\n'
    )


def _run(dest: Path, env_extra: dict[str, str], path_dir: Path) -> subprocess.CompletedProcess:
    env = {
        "PATH": str(path_dir),
        "HOME": os.environ.get("HOME", tempfile.gettempdir()),
        **env_extra,
    }
    return subprocess.run(  # noqa: S603 - skrypt z repozytorium, odcięty PATH, bez wejścia użytkownika
        [BASH, str(SCRIPT), str(dest)],
        env=env,
        capture_output=True,
        text=True,
    )


@pytest.fixture(autouse=True)
def _tmp_env(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTEST_TMP", str(tmp_path))
    (tmp_path / "toolchain").write_text(f"leanprover/lean4:v{VERSION}\n")


def _sha_file(tmp_path: Path, archive: Path, *, correct: bool) -> Path:
    digest = hashlib.sha256(archive.read_bytes()).hexdigest() if correct else "0" * 64
    p = tmp_path / "lean.sha256"
    p.write_text(f"{digest}  lean-linux.tar.zst\n")
    return p


def test_brak_curl_to_kod_2(tmp_path):
    # PATH ma `dirname` (repo_root) ale NIE `curl` -> pętla narzędzi kończy kodem 2.
    path_dir = _toolbin(["dirname", "sed", "mktemp", "tar", "zstd", "sha256sum"])
    res = _run(tmp_path / "out", {"WLB_LEAN_TOOLCHAIN_FILE": str(tmp_path / "toolchain")}, path_dir)
    assert res.returncode == 2
    assert "curl" in res.stderr


def test_zly_toolchain_to_kod_2(tmp_path):
    (tmp_path / "toolchain").write_text("śmieci-nie-wersja\n")
    path_dir = _toolbin(["dirname", "sed", "mktemp", "tar", "zstd", "sha256sum", "curl"])
    res = _run(tmp_path / "out", {"WLB_LEAN_TOOLCHAIN_FILE": str(tmp_path / "toolchain")}, path_dir)
    assert res.returncode == 2
    assert "wersja" in res.stderr.lower()


@_need_archive
def test_zly_sha_to_kod_2(tmp_path):
    archive = _make_archive(tmp_path / "src")
    sha = _sha_file(tmp_path, archive, correct=False)
    path_dir = _toolbin(
        ["dirname", "sed", "mktemp", "tar", "zstd", "sha256sum", "cp", "sh", "mkdir", "rm"],
        extra={"curl": _fake_curl(archive)},
    )
    res = _run(
        tmp_path / "out",
        {"WLB_LEAN_TOOLCHAIN_FILE": str(tmp_path / "toolchain"), "WLB_LEAN_SHA_FILE": str(sha)},
        path_dir,
    )
    assert res.returncode == 2
    assert "SHA" in res.stderr or "sha256" in res.stderr.lower()


@_need_archive
def test_poprawny_przebieg_kod_0_bin_na_stdout_i_cleanup(tmp_path):
    archive = _make_archive(tmp_path / "src")
    sha = _sha_file(tmp_path, archive, correct=True)
    path_dir = _toolbin(
        ["dirname", "sed", "mktemp", "tar", "zstd", "sha256sum", "cp", "sh", "mkdir", "rm"],
        extra={"curl": _fake_curl(archive)},
    )
    dest = tmp_path / "out"
    tmpdir = Path(tempfile.gettempdir())
    before = set(tmpdir.glob("tmp.*/lean-linux.tar.zst"))
    res = _run(
        dest,
        {"WLB_LEAN_TOOLCHAIN_FILE": str(tmp_path / "toolchain"), "WLB_LEAN_SHA_FILE": str(sha)},
        path_dir,
    )
    assert res.returncode == 0, res.stderr
    bin_dir = res.stdout.strip()
    assert bin_dir == str(dest / f"lean-{VERSION}-linux" / "bin")
    assert Path(bin_dir, "lean").is_file()
    # katalog tymczasowy (mktemp -d) tego przebiegu sprzątnięty przez trap (różnicowo, bez cudzych leftoverów)
    after = set(tmpdir.glob("tmp.*/lean-linux.tar.zst"))
    assert not (after - before)
