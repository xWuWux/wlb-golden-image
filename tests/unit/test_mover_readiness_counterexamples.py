"""Executable limits of the current readiness heuristic (#33, #20).

These are NOT implemented guarantees. Strict xfail keeps known gaps visible;
--runxfail exposes the three failing requirements. Only PrematureClaim is an
expected failure: setup errors, crashes and broken copies must fail normally.
No production behavior is changed. All data is synthetic; sleep/fuser are
scheduled observations, not a test of GIO or kernel process visibility.
"""

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

MOVER = Path(__file__).resolve().parents[2] / "ansible/roles/storage/files/wlb-sluza-out-mover"


class PrematureClaim(AssertionError):
    """A valid bundle was queued before the scenario's producer finished."""


@dataclass
class MoverCase:
    source: Path
    queue: Path
    stubs: Path
    env: dict[str, str]

    def tool(self, name: str, body: str) -> None:
        """Install a test-owned command; name/body are fixed test strings."""
        script = self.stubs / name
        script.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
        script.chmod(0o700)

    def run(self) -> None:
        """Run the actual mover once, with a bounded time and private paths."""
        # Absolute repository script and fixed argument; no external command input.
        subprocess.run(  # noqa: S603
            [str(MOVER), "--once"], env=self.env, check=True, capture_output=True, timeout=10
        )

    def require_deferred(self, expected: bytes) -> None:
        """Fail only after verifying an actual ready bundle of the prefix."""
        bundles = [p for p in self.queue.iterdir() if not p.name.startswith(".")]
        if bundles:
            assert len(bundles) == 1
            bundle = bundles[0]
            manifest = json.loads((bundle / "manifest.json").read_bytes())
            assert manifest["state"] == "pending_review"
            assert (bundle / "payload").read_bytes() == expected
            assert not list(self.queue.glob(".incoming.*"))
            raise PrematureClaim("mover queued the unfinished producer's bytes")
        assert self.source.read_bytes() == expected


@pytest.fixture
def case(tmp_path: Path) -> MoverCase:
    source = tmp_path / "sluza" / "result.csv"
    source.parent.mkdir()
    stubs = tmp_path / "bin"
    stubs.mkdir()
    env = {
        **os.environ,
        "PATH": str(stubs) + ":" + os.environ["PATH"],
        "WLB_SLUZA_OUT": str(source.parent),
        "WLB_EXPORT_QUEUE": str(tmp_path / "queue"),
        "WLB_IMAGE_CONF": str(tmp_path / "missing.conf"),
        "WLB_SLUZA_REJECTED": str(tmp_path / "rejected"),
        "WLB_SLUZA_RECEIPTS": str(tmp_path / "receipts"),
        "WLB_FILE_SETTLE_SECONDS": "20",
        "WLB_STABILITY_SAMPLE_SECONDS": "1",
        "WLB_DIR_SETTLE_SECONDS": "120",
        "TEST_SOURCE": str(source),
    }
    result = MoverCase(source, tmp_path / "queue", stubs, env)
    result.tool("logger", "exit 0")
    result.tool("fuser", "exit 1")
    result.tool("sleep", "exit 0")
    # Fixed clock: an old mtime passes the age gate without waiting in real time.
    result.tool("date", 'if [ "$1" = +%s ]; then echo 2000000000; else exec /usr/bin/date "$@"; fi')
    source.write_bytes(b"prefix")
    os.utime(source, ns=(1_000_000_000, 1_000_000_000))
    return result


@pytest.mark.xfail(strict=True, raises=PrematureClaim, reason="#33: fuser is not checked after the sample")
def test_reopened_during_sample_is_deferred(case: MoverCase) -> None:
    """The producer opens again but has not written its next chunk yet (#33)."""
    case.tool("sleep", 'touch "${TEST_SOURCE}.part"')
    case.tool("fuser", 'test -e "${TEST_SOURCE}.part"')
    case.run()
    assert Path(str(case.source) + ".part").exists()  # the scheduled open happened
    case.require_deferred(b"prefix")


@pytest.mark.xfail(strict=True, raises=PrematureClaim, reason="#33: samples do not compare device/inode identity")
def test_replacement_with_equal_size_and_mtime_is_deferred(case: MoverCase) -> None:
    """A replacement is not two observations of one stable object (#33)."""
    case.tool(
        "sleep",
        'printf change >"${TEST_SOURCE}.part"\n'
        'touch -r "$TEST_SOURCE" "${TEST_SOURCE}.part"\n'
        'mv -T "${TEST_SOURCE}.part" "$TEST_SOURCE"',
    )
    case.run()
    case.require_deferred(b"change")


@pytest.mark.xfail(strict=True, raises=PrematureClaim, reason="#33: silence cannot prove the producer has finished")
def test_pause_longer_than_threshold_does_not_submit_prefix(case: MoverCase) -> None:
    """The next write is scheduled AFTER the mover returns; no sample can see it (#33)."""
    case.run()
    case.require_deferred(b"prefix")
    # Opening in append mode after the mover has returned recreates the old name.
    # No sleep or scheduler race is needed to demonstrate two possible requests.
    with case.source.open("ab") as writer:
        writer.write(b"suffix")
    assert case.source.read_bytes() == b"prefixsuffix"


def test_cooperative_temporary_name_is_ignored_then_accepted(case: MoverCase) -> None:
    """Positive control: an unfinished .part stays out of the review queue (#33)."""
    draft = case.source.with_suffix(".part")
    case.source.rename(draft)
    case.run()
    assert not [p for p in case.queue.iterdir() if not p.name.startswith(".")]
    draft.write_bytes(b"prefixsuffix")
    os.utime(draft, ns=(1_000_000_000, 1_000_000_000))
    draft.rename(case.source)
    case.run()
    (bundle,) = [p for p in case.queue.iterdir() if not p.name.startswith(".")]
    assert (bundle / "payload").read_bytes() == b"prefixsuffix"
    assert not case.source.exists()


def test_detected_growth_is_deferred(case: MoverCase) -> None:
    """Positive control: the existing size sample detects a growing file (#33)."""
    case.tool("sleep", 'printf suffix >>"$TEST_SOURCE"')
    case.run()
    case.require_deferred(b"prefixsuffix")
