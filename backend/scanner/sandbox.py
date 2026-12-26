"""Run PDF parsing in a separate process so a bad file cannot crash or hang the caller.

Protocol (``scanner/wire.py``, JSON and raw bytes, never pickle): the worker gets the
sending end of a pipe as its first argument and sends ``meta`` (the page count), then
one ``page`` per page, then ``done``, or ``error`` at any point. ``decode_page`` turns a
page's JSON and byte frames into the caller's result and validates them; anything
malformed fails closed.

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

from scanner import wire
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
    decode_page: Callable[[Any, list[bytes]], Any] | None = None,
    max_blob_bytes: int = 0,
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
                kind, data, blobs = wire.receive(receiver, max_blob_bytes)
            except (EOFError, OSError):
                raise _ended(proc) from None
            except wire.ProtocolError:
                raise _unexpected() from None
            last = time.monotonic()
            if kind == "meta" and page_count is None and type(data) is int and data >= 0:
                page_count = data
                deadline = start + total_timeout(page_count)
                gap = page_timeout_s
            elif kind == "page" and page_count is not None and len(results) < page_count:
                results.append(_decode(decode_page, data, blobs))
                if on_page:
                    on_page(len(results), page_count)
            elif kind == "error":
                raise _error(data)
            elif kind == "done" and page_count is not None and len(results) == page_count:
                return page_count, results
            else:
                raise _unexpected()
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


def _unexpected() -> IntakeError:
    return IntakeError(RejectCode.INTERNAL_ERROR, "The reader sent an unexpected reply.")


def _error(data: Any) -> IntakeError:
    try:
        return wire.decode_error(data)
    except wire.ProtocolError:
        return _unexpected()


def _decode(
    decode_page: Callable[[Any, list[bytes]], Any] | None, data: Any, blobs: list[bytes]
) -> Any:
    if decode_page is None:
        if blobs:
            raise _unexpected()
        return data
    try:
        return decode_page(data, blobs)
    except IntakeError:
        raise
    except Exception:  # validation errors, wrong types, bad PNGs: never trusted
        raise _unexpected() from None
