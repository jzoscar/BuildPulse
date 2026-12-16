"""One system-test suite, two targets.

PULSE_TARGET=emulator (default)
    Runs the `pulse` binary that the build step produced (PULSE_BIN) against the simulated
    sensor compiled into it. A cross-built binary runs under QEMU: set PULSE_RUNNER, for
    example "qemu-aarch64 -L /usr/aarch64-linux-gnu".
PULSE_TARGET=device
    Talks to the device that `labforge rig checkout` leased (LABFORGE_DEVICE_HTTP), on a
    self-hosted runner in the lab. Emulator-only tests are skipped, and the other way round.

The same assertions on both targets: a test that passes on the emulator and fails on a device
points at the device or the firmware, not at the test.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
DEFAULT_BIN = REPO / "native" / "build" / "host-release" / "pulse"
TIMEOUT_S = 30


def target() -> str:
    return os.environ.get("PULSE_TARGET", "emulator")


def pytest_collection_modifyitems(config, items):
    for item in items:
        for name in ("emulator", "device"):
            if name in item.keywords and target() != name:
                item.add_marker(pytest.mark.skip(reason=f"needs PULSE_TARGET={name}"))


@dataclass
class Pulse:
    """The built binary, run the way CI runs it (natively or under QEMU)."""

    binary: Path
    runner: list[str]

    def run(self, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
        return subprocess.run([*self.runner, str(self.binary), *args], input=stdin,
                              capture_output=True, text=True, timeout=TIMEOUT_S, check=False)


@pytest.fixture(scope="session")
def pulse() -> Pulse:
    binary = Path(os.environ.get("PULSE_BIN", DEFAULT_BIN))
    if not binary.is_file():
        pytest.fail(f"no binary at {binary}: build first, or set PULSE_BIN")
    return Pulse(binary, shlex.split(os.environ.get("PULSE_RUNNER", "")))


@dataclass
class Device:
    base_url: str

    def get(self, path: str) -> tuple[int, dict]:
        try:
            with urllib.request.urlopen(self.base_url + path, timeout=10) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read() or b"{}")


@pytest.fixture(scope="session")
def device() -> Device:
    url = os.environ.get("LABFORGE_DEVICE_HTTP")
    if not url:
        pytest.fail("LABFORGE_DEVICE_HTTP is not set: lease a device with `labforge rig checkout`")
    return Device(url.rstrip("/"))
