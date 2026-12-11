"""ProcessRegistry.add honours a cancel that ran before the process was registered."""

from __future__ import annotations

import subprocess
import threading

import pytest

from flacflow.core.export.mp3_encoder import ProcessRegistry


def sleeper() -> subprocess.Popen:
    return subprocess.Popen(["sleep", "30"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def test_add_with_a_set_cancel_kills_the_process():
    cancel = threading.Event()
    cancel.set()
    p = sleeper()
    ProcessRegistry().add(p, cancel)
    assert p.wait(timeout=10) < 0  # killed by a signal


def test_add_without_a_cancel_leaves_it_running():
    reg = ProcessRegistry()
    p = sleeper()
    try:
        reg.add(p, threading.Event())
        assert p.poll() is None
    finally:
        reg.kill_all()
        p.wait(timeout=10)


class Cancelled(Exception):
    pass


def test_add_with_a_raising_check_kills_unregisters_and_propagates():
    def check() -> None:
        raise Cancelled

    reg = ProcessRegistry()
    p = sleeper()
    with pytest.raises(Cancelled):
        reg.add(p, check=check)
    assert p.poll() is not None  # killed and reaped
    assert not reg._procs  # noqa: SLF001 - nothing left registered


def test_add_with_a_quiet_check_registers_normally():
    reg = ProcessRegistry()
    p = sleeper()
    try:
        reg.add(p, check=lambda: None)
        assert p in reg._procs  # noqa: SLF001
    finally:
        reg.kill_all()
        p.wait(timeout=10)
