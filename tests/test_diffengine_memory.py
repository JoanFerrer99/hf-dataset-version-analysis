"""Tests de `diffengine.memory`: comparar en un procés fill amb un límit de memòria (T-59), sense xarxa."""

import os
import signal
import sys
import time

import pytest

from diffengine import memory

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="la memòria del fill es llegeix de /proc")

MB = 1024**2


# Les funcions que fa el fill han de ser d'un mòdul: el fill les importa.
def add(a, b):
    return a + b


def fail():
    raise ValueError("no és una taula")


def hold(n_mb):
    block = bytearray(n_mb * MB)
    for i in range(0, len(block), 4096):  # que les pàgines siguin reals
        block[i] = 1
    time.sleep(10)
    return len(block)


def out_of_memory():
    raise MemoryError


def killed_by_the_system():
    os.kill(os.getpid(), signal.SIGKILL)


def crash():
    os._exit(3)


class TestRunWithMemoryLimit:
    def test_the_result_comes_back_from_the_child(self):
        assert memory.run_with_memory_limit(add, (2, 3), 1024 * MB) == 5

    def test_an_error_of_the_child_is_raised_again(self):
        with pytest.raises(ValueError, match="no és una taula"):
            memory.run_with_memory_limit(fail, (), 1024 * MB)

    def test_a_child_over_the_limit_is_stopped(self):
        start = time.monotonic()
        with pytest.raises(memory.MemoryLimitExceeded):
            memory.run_with_memory_limit(hold, (400,), 200 * MB)
        assert time.monotonic() - start < 8  # no espera que acabi

    def test_a_memory_error_counts_as_over_the_limit(self):
        with pytest.raises(memory.MemoryLimitExceeded):
            memory.run_with_memory_limit(out_of_memory, (), 1024 * MB)

    def test_a_child_stopped_by_the_system_counts_as_over_the_limit(self):
        """El sistema, sense memòria, atura el fill (SIGKILL): el pare continua."""
        with pytest.raises(memory.MemoryLimitExceeded):
            memory.run_with_memory_limit(killed_by_the_system, (), 1024 * MB)

    def test_any_other_end_without_a_result_is_not_a_memory_error(self):
        with pytest.raises(ChildProcessError):
            memory.run_with_memory_limit(crash, (), 1024 * MB)

    def test_the_memory_of_a_process_is_read_from_proc(self):
        assert memory.rss_bytes(os.getpid()) > 0
        assert memory.rss_bytes(2**22 + 7) is None
