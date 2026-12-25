"""CPU and memory limits for the parsing worker, applied by the worker to itself.

The worker calls ``apply_limits`` first thing, before it parses any PDF bytes, so a
hostile file is never parsed without them. If the limits cannot be applied,
the worker refuses to parse (fail closed).

- Windows: a Job Object with a per-process memory limit, a per-process CPU time limit,
  one active process (the worker cannot start other programs) and kill-on-close.
  Over the memory limit, allocations fail (MemoryError or a crash); over the CPU
  limit, Windows ends the process.
- Linux: ``RLIMIT_AS`` (address space) and ``RLIMIT_CPU`` (SIGXCPU at the soft limit,
  SIGKILL one second later), ``RLIMIT_NPROC`` is left alone because it is per user,
  and core dumps are disabled.
- Other systems (macOS): not supported; ``apply_limits`` raises, so parsing is refused.
  Set ``GATEWAY_WORKER_LIMITS_REQUIRED=false`` only for local development there.
"""

from __future__ import annotations

import sys
from typing import Any

_job_handle: Any = None  # keeps the Windows job alive for the life of the process

# Exit codes that mean the operating system stopped the worker for using too much CPU.
# Linux: killed by SIGXCPU. Windows: the job ends the process with STATUS_QUOTA_EXCEEDED.
SIGXCPU = 24
STATUS_QUOTA_EXCEEDED = 0xC0000044
CPU_LIMIT_EXIT_CODES = {STATUS_QUOTA_EXCEEDED} if sys.platform == "win32" else {-SIGXCPU}


class LimitsUnavailableError(RuntimeError):
    pass


def apply_limits(memory_mb: int, cpu_seconds: int) -> None:
    if sys.platform == "win32":
        _apply_windows(memory_mb, cpu_seconds)
    elif sys.platform.startswith("linux"):
        _apply_posix(memory_mb, cpu_seconds)
    else:
        raise LimitsUnavailableError(f"worker limits are not supported on {sys.platform}")


def _apply_posix(memory_mb: int, cpu_seconds: int) -> None:
    if sys.platform == "win32":  # the resource module does not exist on Windows
        raise LimitsUnavailableError("POSIX limits are not available on Windows")
    else:
        import resource

        memory = memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _apply_windows(memory_mb: int, cpu_seconds: int) -> None:
    assert sys.platform == "win32"
    import ctypes
    from ctypes import wintypes

    global _job_handle

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
        )]  # fmt: skip

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimits),
            ("IoInfo", IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    limit_process_time = 0x0002
    limit_active_process = 0x0008
    limit_process_memory = 0x0100
    limit_die_on_unhandled_exception = 0x0400  # no error dialog that would hang the worker
    limit_kill_on_job_close = 0x2000
    job_object_extended_limit_information = 9

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
    ]  # fmt: skip
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.SetErrorMode.argtypes = [wintypes.UINT]

    # No "program has stopped working" dialogs for crashes inside this process.
    sem_failcriticalerrors, sem_nogpfaulterrorbox = 0x0001, 0x0002
    kernel32.SetErrorMode(sem_failcriticalerrors | sem_nogpfaulterrorbox)

    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise LimitsUnavailableError(f"CreateJobObject failed ({ctypes.get_last_error()})")
    info = ExtendedLimits()
    basic = info.BasicLimitInformation
    basic.LimitFlags = (
        limit_process_time
        | limit_active_process
        | limit_process_memory
        | limit_die_on_unhandled_exception
        | limit_kill_on_job_close
    )
    basic.PerProcessUserTimeLimit = cpu_seconds * 10_000_000  # 100-nanosecond units
    basic.ActiveProcessLimit = 1
    info.ProcessMemoryLimit = memory_mb * 1024 * 1024
    if not kernel32.SetInformationJobObject(
        job, job_object_extended_limit_information, ctypes.byref(info), ctypes.sizeof(info)
    ):
        raise LimitsUnavailableError(f"SetInformationJobObject failed ({ctypes.get_last_error()})")
    if not kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess()):
        raise LimitsUnavailableError(f"AssignProcessToJobObject failed ({ctypes.get_last_error()})")
    _job_handle = job
