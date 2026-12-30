"""#409 P3: tolerancja awarii POBRANIA ZEWNĘTRZNEGO w buildzie flavora (ci/integration.sh).

Fixture'y w tests/fixtures/packer-logs/ to wycięte linie UI z prawdziwych logów packera z 2026-12-29:
- fsl-connection-reset-20261229.log — run 52521729521: fslinstaller `download_file` ->
  `ConnectionResetError` / `URLError [Errno 104]`; host dopiero w `stdout:` (poza oknem ±2).
  Przed poprawką: FAIL (fałszywa czerwień); oczekiwane: tolerancja (SKIP).
- fsl-micromamba-env-20261229.log — nocny run 52502406391: `micromamba env update` bez dowodu sieci.
  Oczekiwane: FAIL (nie zgadujemy przyczyny).
"""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/packer-logs"
UI = "2026/12/29 13:39:56 ui: ==> wlb-radiologia.qemu.wlb_radiologia:         "


def _functions() -> str:
    source = (ROOT / "ci/integration.sh").read_text()
    out = []
    for name in ("_external_fetch_failure", "_fslinstaller_network_failure"):
        body = source.split(f"\n{name}() {{", 1)[1].split("\n}\n", 1)[0]
        out.append(f"{name}() {{{body}\n}}")
    return "\n".join(out)


def tolerated(log: Path) -> bool:
    """True = rozpoznana awaria zewnętrzna (SKIP); uruchamiane z `set -euo pipefail` jak w CI."""
    script = "set -euo pipefail\n" + _functions() + '\nif _external_fetch_failure "$1"; then exit 0; fi\nexit 1'
    result = subprocess.run(  # noqa: S603  # funkcje z repozytorium na lokalnym fixture
        ["/bin/bash", "-c", script, "test", str(log)],
        env={**os.environ, "LC_ALL": "C.UTF-8"},
        capture_output=True,
        check=False,
    )
    assert result.returncode in (0, 1), result.stderr
    return result.returncode == 0


def _write(tmp_path: Path, lines: list[str], prefix: str = UI) -> Path:
    log = tmp_path / "packer.log"
    log.write_text("".join(prefix + line + "\n" for line in lines))
    return log


FSL_DL_TRACEBACK = [
    "Traceback (most recent call last):",
    '  File "/tmp/fslinstaller.py", line 4318, in main',
    "    download_fsl_environment_files(ctx)",
    '  File "/tmp/fslinstaller.py", line 1309, in download_file',
    "    resp    = urlrequest.urlopen(req, **kwargs)",
]


def test_real_connection_reset_is_tolerated():
    assert tolerated(FIXTURES / "fsl-connection-reset-20261229.log")


def test_real_micromamba_failure_without_network_evidence_fails():
    assert not tolerated(FIXTURES / "fsl-micromamba-env-20261229.log")


@pytest.mark.parametrize(
    "final",
    [
        "urllib.error.URLError: <urlopen error [Errno 111] Connection refused>",
        "ConnectionResetError: [Errno 104] Connection reset by peer",
        "TimeoutError: The read operation timed out",
    ],
)
def test_fslinstaller_download_network_error_is_tolerated(tmp_path, final):
    assert tolerated(_write(tmp_path, [*FSL_DL_TRACEBACK, final]))


def test_fslinstaller_http_404_is_real_failure(tmp_path):
    # Zła wersja/URL FSL to realny błąd — nie może być tolerowany jak awaria sieci.
    assert not tolerated(_write(tmp_path, [*FSL_DL_TRACEBACK, "urllib.error.HTTPError: HTTP Error 404: Not Found"]))


def test_window_closes_on_final_exception(tmp_path):
    # Po 404 z download_file późniejszy, NIEZWIĄZANY błąd sieciowy (bez ramki download_file) nie liczy się.
    lines = [
        *FSL_DL_TRACEBACK,
        "urllib.error.HTTPError: HTTP Error 404: Not Found",
        "some_other_step",
        "ConnectionResetError: [Errno 104] Connection reset by peer",
    ]
    assert not tolerated(_write(tmp_path, lines))


def test_network_error_outside_fslinstaller_traceback_is_not_enough(tmp_path):
    lines = ["Traceback (most recent call last):", '  File "/opt/x.py", line 1, in f', "TimeoutError: timed out"]
    assert not tolerated(_write(tmp_path, lines))


def test_rescue_diagnostics_are_ignored(tmp_path):
    # Ogon logu instalatora z rescue (prefiks `fsl-diag| `) może zawierać wcześniejszy, PONOWIONY błąd
    # sieci; nie może przestawić realnego błędu (micromamba) na SKIP.
    diag = ["fsl-diag| " + line for line in [*FSL_DL_TRACEBACK, "ConnectionResetError: [Errno 104] reset"]]
    diag.append("fsl-diag| Downloading from https://fsl.fmrib.ox.ac.uk/fsldownloads/x.yml")
    lines = [*diag, "This command returned an error: /usr/local/fsl/bin/micromamba env"]
    assert not tolerated(_write(tmp_path, lines))


def test_generic_rule_still_matches_single_line_host(tmp_path):
    # Regresja #407: błąd i host w jednej linii (reguła ogólna, okno ±2).
    line = "msg: Request failed: <urlopen error [Errno 111] Connection refused> url: https://fsl.fmrib.ox.ac.uk/x"
    assert tolerated(_write(tmp_path, [line]))


def test_connection_reset_with_host_in_window_is_tolerated(tmp_path):
    lines = ["msg: Connection reset by peer", "url: http://archive.ubuntu.com/ubuntu/pool/x.deb"]
    assert tolerated(_write(tmp_path, lines))


def test_debug_lines_without_ui_prefix_are_ignored(tmp_path):
    # Review #410: surowe linie PACKER_LOG (bez ' ui: ') nie mogą dać fałszywego pozytywu.
    log = _write(tmp_path, [*FSL_DL_TRACEBACK, "ConnectionResetError: x"], prefix="2026/12/29 [DEBUG] ")
    assert not tolerated(log)


def test_missing_log_is_not_tolerated(tmp_path):
    assert not tolerated(tmp_path / "brak.log")
