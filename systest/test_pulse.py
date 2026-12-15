"""System tests for the `pulse` tool: protocol, profiles and measurement end to end."""

from __future__ import annotations

import hashlib
import os
import re
import zlib
from pathlib import Path

import pytest

FRAME = re.compile(r"frame (\d+): (\d+) valid, (\d+) invalid, step ([\d.]+) mm")


@pytest.mark.emulator
@pytest.mark.parametrize("text", ["hello", "", "Gocator 3D", "x" * 4096, "Zürich 测量"])
def test_crc_matches_reference(pulse, text):
    result = pulse.run("crc", text)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"{zlib.crc32(text.encode()):08x}"


@pytest.mark.emulator
def test_crc_reads_stdin(pulse):
    payload = "line one\nline two\n"
    result = pulse.run("crc", stdin=payload)
    assert result.stdout.strip() == f"{zlib.crc32(payload.encode()):08x}"


@pytest.mark.emulator
def test_demo_reports_sensor_identity(pulse):
    result = pulse.run("demo")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[0] == "sensor PS-2520 serial SIM0001 firmware 6.3.7"


@pytest.mark.emulator
def test_demo_measures_the_step_on_every_frame(pulse):
    frames = [FRAME.fullmatch(line) for line in pulse.run("demo").stdout.splitlines()[1:]]
    assert len(frames) == 3 and all(frames)
    assert [int(f.group(1)) for f in frames] == [0, 1, 2]
    for f in frames:
        valid, invalid, step = int(f.group(2)), int(f.group(3)), float(f.group(4))
        assert valid + invalid == 64
        assert invalid <= 4  # dropouts stay rare
        assert step == pytest.approx(2.5, abs=0.01)


@pytest.mark.device
def test_device_is_healthy(device):
    status, body = device.get("/health")
    assert status == 200, f"device unhealthy: {body}"
    assert body.get("temperature", 0) < 70


@pytest.mark.device
def test_device_runs_the_build_under_test(device):
    """The device must run the binary this pipeline built, not whatever was flashed last."""
    status, body = device.get("/version")
    assert status == 200
    expected = os.environ.get("PULSE_EXPECT_FIRMWARE")
    if expected:
        assert body["firmware"] == expected
    binary = os.environ.get("PULSE_BIN")
    if binary and body.get("artifact_sha256"):
        assert body["artifact_sha256"] == hashlib.sha256(Path(binary).read_bytes()).hexdigest()
