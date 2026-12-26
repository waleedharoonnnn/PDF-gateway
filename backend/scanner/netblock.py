"""Take network access away from the parsing worker (batch 8; Linux only).

The worker installs a seccomp filter on itself before it reads a byte of the PDF. From
then on, the kernel refuses every new socket (``socket`` and ``socketpair`` fail with
EACCES) and ``io_uring_setup`` (io_uring can open sockets without the ``socket`` call).
The filter is inherited by any thread or process the worker might start and can never
be removed. A hijacked worker therefore cannot reach the database, the Blob store or
anything else, even though the app's container must have network access itself.

Why seccomp: it needs no privileges (``PR_SET_NO_NEW_PRIVS`` plus a filter), it works
inside Docker's default seccomp profile, and it needs no extra package. Network
namespaces would need CAP_SYS_ADMIN, which a container should not have.

The pipe to the app was opened before the filter, so it keeps working. Syscalls of the
other ABI on the same CPU (x32 on x86_64) are refused too, and a filter built for
another CPU kills the process instead of letting anything through.

Not available on Windows or macOS: ``block_network`` returns False there (the laptop
runs without it; Docker and Linux servers run with it). On Linux a failure raises, and
the worker refuses to parse (fail closed).
"""

from __future__ import annotations

import ctypes
import platform
import struct
import sys

# struct sock_filter instruction classes and fields (linux/filter.h)
BPF_LD, BPF_W, BPF_ABS = 0x00, 0x00, 0x20
BPF_JMP, BPF_JEQ, BPF_JGE, BPF_K = 0x05, 0x10, 0x30, 0x00
BPF_RET = 0x06

# linux/seccomp.h
SECCOMP_RET_KILL_PROCESS = 0x80000000
SECCOMP_RET_ERRNO = 0x00050000
SECCOMP_RET_ALLOW = 0x7FFF0000
SECCOMP_SET_MODE_FILTER = 1
SECCOMP_FILTER_FLAG_TSYNC = 1  # apply to every thread of the process
PR_SET_NO_NEW_PRIVS = 38
EACCES = 13

# struct seccomp_data offsets: nr (int), arch (u32), instruction_pointer (u64), args[6]
OFF_NR, OFF_ARCH = 0, 4

X32_SYSCALL_BIT = 0x40000000


class Arch:
    def __init__(self, audit: int, seccomp: int, blocked: tuple[int, ...], x32: bool) -> None:
        self.audit = audit  # AUDIT_ARCH_* value the kernel reports
        self.seccomp = seccomp  # number of the seccomp syscall
        self.blocked = blocked  # syscalls that fail with EACCES
        self.x32 = x32  # the CPU also has the x32 ABI, which must be refused


# socket, socketpair, io_uring_setup
ARCHES = {
    "x86_64": Arch(0xC000003E, 317, (41, 53, 425), x32=True),
    "aarch64": Arch(0xC00000B7, 277, (198, 199, 425), x32=False),
}


class NetworkBlockError(RuntimeError):
    pass


def _ins(code: int, k: int, jt: int = 0, jf: int = 0) -> bytes:
    return struct.pack("<HBBI", code, jt, jf, k)


def build_filter(arch: Arch) -> bytes:
    """The BPF program as raw ``struct sock_filter`` entries (8 bytes each)."""
    prog: list[bytes] = []
    blocked = list(arch.blocked)
    # Layout:  0 load arch | 1 arch ok? | 2 load nr | [3 x32?] | one JEQ per blocked call
    #          | allow | deny | kill
    checks = len(blocked) + (1 if arch.x32 else 0)
    # Index of each RET relative to the instruction after the arch check (index 2).
    allow_at = 2 + 1 + checks
    deny_at, kill_at = allow_at + 1, allow_at + 2
    prog.append(_ins(BPF_LD | BPF_W | BPF_ABS, OFF_ARCH))
    prog.append(_ins(BPF_JMP | BPF_JEQ | BPF_K, arch.audit, jt=0, jf=kill_at - 2))
    prog.append(_ins(BPF_LD | BPF_W | BPF_ABS, OFF_NR))
    i = 3
    if arch.x32:
        prog.append(_ins(BPF_JMP | BPF_JGE | BPF_K, X32_SYSCALL_BIT, jt=deny_at - i - 1, jf=0))
        i += 1
    for nr in blocked:
        prog.append(_ins(BPF_JMP | BPF_JEQ | BPF_K, nr, jt=deny_at - i - 1, jf=0))
        i += 1
    assert i == allow_at
    prog.append(_ins(BPF_RET | BPF_K, SECCOMP_RET_ALLOW))
    prog.append(_ins(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EACCES))
    prog.append(_ins(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS))
    return b"".join(prog)


def current_arch() -> Arch | None:
    return ARCHES.get(platform.machine().lower())


def block_network() -> bool:
    """Install the filter on this process. False where it is not available (not Linux)."""
    if not sys.platform.startswith("linux"):
        return False
    arch = current_arch()
    if arch is None:
        raise NetworkBlockError(f"no network filter for {platform.machine()}")
    code = build_filter(arch)
    count = len(code) // 8
    buffer = ctypes.create_string_buffer(code, len(code))

    class SockFprog(ctypes.Structure):
        _fields_ = (("len", ctypes.c_ushort), ("filter", ctypes.c_void_p))

    prog = SockFprog(count, ctypes.cast(buffer, ctypes.c_void_p))
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        raise NetworkBlockError(f"prctl failed: errno {ctypes.get_errno()}")
    libc.syscall.restype = ctypes.c_long
    result = libc.syscall(
        ctypes.c_long(arch.seccomp),
        ctypes.c_long(SECCOMP_SET_MODE_FILTER),
        ctypes.c_long(SECCOMP_FILTER_FLAG_TSYNC),
        ctypes.byref(prog),
    )
    if result != 0:
        raise NetworkBlockError(f"seccomp failed: errno {ctypes.get_errno()}")
    return True
