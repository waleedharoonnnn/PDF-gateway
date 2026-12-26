"""The parsing worker has no network access (batch 8, scanner/netblock.py).

The filter's logic is checked everywhere with a small BPF interpreter. The real kernel
tests need Linux (CI, Docker, WSL) and are skipped with a reason elsewhere.
"""

from __future__ import annotations

import struct
import sys

import pytest

from scanner import netblock
from scanner.config import ScannerSettings
from scanner.errors import IntakeError, RejectCode
from scanner.pipeline import inspect_pdf
from scanner.sandbox import run_worker
from tests import sandbox_targets as t
from tests.conftest import GENERATED

LINUX = sys.platform.startswith("linux")
needs_linux = pytest.mark.skipif(not LINUX, reason="seccomp exists only on Linux")
DENY = netblock.SECCOMP_RET_ERRNO | netblock.EACCES


def run_filter(code: bytes, arch: int, nr: int) -> int:
    """Interpret the classic-BPF program for one syscall, as the kernel would."""
    data = struct.pack("<iIQ6Q", nr, arch, 0, 0, 0, 0, 0, 0, 0)
    ins = [struct.unpack("<HBBI", code[i : i + 8]) for i in range(0, len(code), 8)]
    acc, pc = 0, 0
    for _ in range(len(ins) + 1):
        op, jt, jf, k = ins[pc]
        if op == netblock.BPF_LD | netblock.BPF_W | netblock.BPF_ABS:
            (acc,) = struct.unpack_from("<I", data, k)
            pc += 1
        elif op == netblock.BPF_JMP | netblock.BPF_JEQ | netblock.BPF_K:
            pc += 1 + (jt if acc == k else jf)
        elif op == netblock.BPF_JMP | netblock.BPF_JGE | netblock.BPF_K:
            pc += 1 + (jt if acc >= k else jf)
        elif op == netblock.BPF_RET | netblock.BPF_K:
            return k
        else:
            raise AssertionError(f"unexpected instruction {op:#x}")
    raise AssertionError("program did not return")


@pytest.mark.parametrize("name", sorted(netblock.ARCHES))
def test_filter_refuses_sockets_and_allows_the_rest(name: str) -> None:
    arch = netblock.ARCHES[name]
    code = netblock.build_filter(arch)
    for nr in arch.blocked:
        assert run_filter(code, arch.audit, nr) == DENY
    for nr in (0, 1, 3, 9, 60, 63, 64, 93, 231, 300):  # read, write, close, mmap, exit...
        if nr not in arch.blocked:
            assert run_filter(code, arch.audit, nr) == netblock.SECCOMP_RET_ALLOW


@pytest.mark.parametrize("name", sorted(netblock.ARCHES))
def test_filter_kills_a_process_of_another_cpu(name: str) -> None:
    arch = netblock.ARCHES[name]
    other = 0x40000003  # i386
    assert run_filter(netblock.build_filter(arch), other, 0) == netblock.SECCOMP_RET_KILL_PROCESS


def test_filter_refuses_the_x32_abi() -> None:
    arch = netblock.ARCHES["x86_64"]
    code = netblock.build_filter(arch)
    assert run_filter(code, arch.audit, netblock.X32_SYSCALL_BIT | 41) == DENY
    assert run_filter(code, arch.audit, netblock.X32_SYSCALL_BIT | 0) == DENY


@pytest.mark.skipif(LINUX, reason="checks the behavior on systems without seccomp")
def test_not_available_outside_linux() -> None:
    assert netblock.block_network() is False


def test_worker_refuses_to_parse_when_the_block_fails(settings: ScannerSettings) -> None:
    data = (GENERATED / "clean_single.pdf").read_bytes()
    with pytest.raises(IntakeError) as caught:
        run_worker(
            t.failing_netblock,
            (data, settings.model_dump()),
            base_timeout_s=20,
            page_timeout_s=20,
            total_timeout=lambda n: 60,
        )
    assert caught.value.code == RejectCode.INTERNAL_ERROR


@needs_linux
def test_worker_cannot_open_any_socket() -> None:
    _, pages = run_worker(
        t.netblock_probe, (), base_timeout_s=20, page_timeout_s=20, total_timeout=lambda n: 30
    )
    result = pages[0]
    assert result["applied"] is True
    for kind in ("inet", "inet6", "unix", "socketpair"):
        assert result[kind] == netblock.EACCES, kind


@needs_linux
def test_parsing_works_with_the_network_blocked(settings: ScannerSettings) -> None:
    assert settings.worker_block_network
    result = inspect_pdf((GENERATED / "clean_single.pdf").read_bytes(), settings)
    assert result.page_count >= 1
