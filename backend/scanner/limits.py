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

``limit_child`` puts the same memory and CPU limits on a program the caller started
(Tesseract): on Windows one shared job object (several OCR processes run at once), on
Linux ``prlimit`` on the child's pid. It is applied right after the program starts,
while it still waits for its image on stdin.
"""

from __future__ import annotations

import sys
import threading
from typing import Any

_job_handle: Any = None  # keeps the Windows job alive for the life of the process
_child_jobs: dict[tuple[int, int], Any] = {}  # (memory_mb, cpu_seconds) -> job, for OCR
_child_lock = threading.Lock()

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


def limit_child(proc: Any, memory_mb: int, cpu_seconds: int) -> None:
    """Limit a started ``subprocess.Popen``. Raises LimitsUnavailableError on failure."""
    if sys.platform == "win32":
        with _child_lock:
            key = (memory_mb, cpu_seconds)
            job = _child_jobs.get(key)
            if job is None:
                job = _child_jobs[key] = _windows_job(memory_mb, cpu_seconds, single=False)
        _windows_assign(job, int(proc._handle))
    elif sys.platform.startswith("linux"):
        import resource

        memory = memory_mb * 1024 * 1024
        try:
            resource.prlimit(proc.pid, resource.RLIMIT_AS, (memory, memory))
            resource.prlimit(proc.pid, resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
        except (OSError, ValueError) as exc:
            raise LimitsUnavailableError("prlimit failed") from exc
    else:
        raise LimitsUnavailableError(f"limits are not supported on {sys.platform}")


def _apply_windows(memory_mb: int, cpu_seconds: int) -> None:
    global _job_handle
    import ctypes

    if sys.platform != "win32":  # an assert here is ignored by mypy 2.5 on Linux
        raise LimitsUnavailableError("Windows only")

    job = _windows_job(memory_mb, cpu_seconds, single=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    _windows_assign(job, kernel32.GetCurrentProcess())
    _job_handle = job


def _windows_assign(job: Any, process: Any) -> None:
    import ctypes
    from ctypes import wintypes

    if sys.platform != "win32":
        raise LimitsUnavailableError("Windows only")

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    if not kernel32.AssignProcessToJobObject(job, process):
        raise LimitsUnavailableError(f"AssignProcessToJobObject failed ({ctypes.get_last_error()})")


def _windows_job(memory_mb: int, cpu_seconds: int, *, single: bool) -> Any:
    """A job with per-process memory and CPU limits. ``single``: one active process (the
    worker may not start programs) and no error dialogs for this process."""
    import ctypes
    from ctypes import wintypes

    if sys.platform != "win32":
        raise LimitsUnavailableError("Windows only")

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
    kernel32.SetErrorMode.argtypes = [wintypes.UINT]

    if single:  # no "program has stopped working" dialogs for crashes inside this process
        sem_failcriticalerrors, sem_nogpfaulterrorbox = 0x0001, 0x0002
        kernel32.SetErrorMode(sem_failcriticalerrors | sem_nogpfaulterrorbox)

    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise LimitsUnavailableError(f"CreateJobObject failed ({ctypes.get_last_error()})")
    info = ExtendedLimits()
    basic = info.BasicLimitInformation
    basic.LimitFlags = (
        limit_process_time
        | limit_process_memory
        | limit_die_on_unhandled_exception
        | limit_kill_on_job_close
        | (limit_active_process if single else 0)
    )
    basic.PerProcessUserTimeLimit = cpu_seconds * 10_000_000  # 100-nanosecond units
    basic.ActiveProcessLimit = 1 if single else 0
    info.ProcessMemoryLimit = memory_mb * 1024 * 1024
    if not kernel32.SetInformationJobObject(
        job, job_object_extended_limit_information, ctypes.byref(info), ctypes.sizeof(info)
    ):
        raise LimitsUnavailableError(f"SetInformationJobObject failed ({ctypes.get_last_error()})")
    return job
