"""Run PDF parsing in a separate process so a bad file cannot crash or hang the caller.

Protocol: the worker gets the sending end of a pipe as its first argument and sends
``("meta", page_count)``, then ``("page", result)`` per page, then ``("done",)``, or
``("error", IntakeError)`` at any point.

Time limits (fail closed, the worker is killed on any breach):
- before ``meta``: ``base_timeout_s``
- between two messages after ``meta``: ``page_timeout_s``
- overall: ``total_timeout(page_count)`` from the start
"""

from __future__ import annotations

import multiprocessing as mp
import time
from collections.abc import Callable
from multiprocessing.connection import wait as wait_for
from typing import Any

from scanner.errors import IntakeError, RejectCode
from scanner.limits import CPU_LIMIT_EXIT_CODES

_CTX = mp.get_context("spawn")  # no fork: a fresh interpreter shares no state with the caller


def run_worker(
    target: Callable[..., None],
    args: tuple[Any, ...],
    *,
    base_timeout_s: float,
    page_timeout_s: float,
    total_timeout: Callable[[int], float],
    on_page: Callable[[int, int], None] | None = None,
) -> tuple[int, list[Any]]:
    """Run ``target`` in a child process; return ``(page_count, page_results)``."""
    receiver, sender = _CTX.Pipe(duplex=False)
    proc = _CTX.Process(target=target, args=(sender, *args), daemon=True)
    proc.start()
    sender.close()
    start = time.monotonic()
    deadline = start + base_timeout_s
    gap = base_timeout_s
    last = start
    page_count: int | None = None
    results: list[Any] = []
    try:
        while True:
            wait = min(deadline, last + gap) - time.monotonic()
            if wait <= 0:
                raise IntakeError(RejectCode.TIMEOUT, "Reading the file took too long.")
            ready = wait_for([receiver, proc.sentinel], wait)
            if not ready:
                continue
            if receiver not in ready and not receiver.poll():
                # The process ended without a reply: crashed, or stopped by a CPU limit.
                raise _ended(proc)
            try:
                msg = _receive(receiver)
            except IntakeError as exc:
                if exc.code == RejectCode.WORKER_CRASHED:
                    raise _ended(proc) from None
                raise
            last = time.monotonic()
            kind = msg[0]
            if kind == "meta":
                page_count = int(msg[1])
                deadline = start + total_timeout(page_count)
                gap = page_timeout_s
            elif kind == "page" and page_count is not None:
                results.append(msg[1])
                if on_page:
                    on_page(len(results), page_count)
            elif kind == "error" and isinstance(msg[1], IntakeError):
                raise msg[1]
            elif kind == "done" and page_count is not None and len(results) == page_count:
                return page_count, results
            else:
                raise IntakeError(RejectCode.INTERNAL_ERROR, "The reader sent an unexpected reply.")
    finally:
        receiver.close()
        if proc.is_alive():
            proc.kill()
        proc.join(timeout=5)


def _ended(proc: Any) -> IntakeError:
    proc.join(timeout=2)
    if proc.exitcode in CPU_LIMIT_EXIT_CODES:
        return IntakeError(RejectCode.CPU_LIMIT, "Reading the file used too much processing time.")
    return IntakeError(RejectCode.WORKER_CRASHED, "The reader stopped unexpectedly.")


def _receive(receiver: Any) -> tuple[Any, ...]:  # Connection or PipeConnection (Windows)
    try:
        msg = receiver.recv()
    except (EOFError, OSError):
        raise IntakeError(RejectCode.WORKER_CRASHED, "The reader stopped unexpectedly.") from None
    if not isinstance(msg, tuple) or not msg:
        raise IntakeError(RejectCode.INTERNAL_ERROR, "The reader sent an unexpected reply.")
    return msg
