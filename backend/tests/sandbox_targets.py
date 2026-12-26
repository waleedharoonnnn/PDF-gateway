"""Misbehaving worker functions for sandbox tests (must be importable by the child)."""

import os
import time
from multiprocessing.connection import Connection

from scanner.wire import send, send_error


def hang_before_meta(conn: Connection) -> None:
    time.sleep(60)


def hang_on_page(conn: Connection) -> None:
    send(conn, "meta", 3)
    send(conn, "page", "p1")
    time.sleep(60)


def slow_pages(conn: Connection) -> None:
    send(conn, "meta", 3)
    for i in range(3):
        time.sleep(0.6)
        send(conn, "page", i)
    send(conn, "done")


def crash(conn: Connection) -> None:
    send(conn, "meta", 1)
    os._exit(3)


def garbage(conn: Connection) -> None:
    conn.send_bytes(b"not json")


def done_too_early(conn: Connection) -> None:
    send(conn, "meta", 2)
    send(conn, "page", 1)
    send(conn, "done")


def good(conn: Connection) -> None:
    send(conn, "meta", 2)
    send(conn, "page", "a")
    send(conn, "page", "b")
    send(conn, "done")


def exit_silently(conn: Connection) -> None:
    conn.close()
    os._exit(0)


def limited(conn: Connection, memory_mb: int, cpu_seconds: int, action: str) -> None:
    """Apply the real worker limits, then misbehave."""
    from scanner.errors import IntakeError, RejectCode
    from scanner.limits import apply_limits

    apply_limits(memory_mb, cpu_seconds)
    send(conn, "meta", 1)
    if action == "memory":
        try:
            hog = [bytearray(64 * 1024 * 1024) for _ in range(64)]  # 4 GB
            send(conn, "page", len(hog))
        except MemoryError:
            send_error(conn, IntakeError(RejectCode.MEMORY_LIMIT, "memory"))
    elif action == "cpu":
        while True:
            pass
    elif action == "spawn":
        import subprocess

        try:
            subprocess.run(  # noqa: S603 - fixed command, testing that spawning is blocked
                ["cmd", "/c", "echo", "x"] if os.name == "nt" else ["true"], check=True
            )
            send(conn, "page", "spawned")
        except OSError:
            send(conn, "page", "blocked")
        send(conn, "done")


# --- A hijacked worker (batch 7): every trick must fail closed in the caller ---------


def sends_pickle(conn: Connection) -> None:
    import pickle

    send(conn, "meta", 1)
    conn.send_bytes(pickle.dumps(("page", "x")))  # a pickle is never unpickled


def oversized_frame(conn: Connection) -> None:
    send(conn, "meta", 1)
    conn.send_bytes(b'{"kind": "page", "data": null, "blobs": 1}')
    conn.send_bytes(b"x" * (2 * 1024 * 1024))  # over the 1 MB limit the test sets


def blob_without_decoder(conn: Connection) -> None:
    send(conn, "meta", 1)
    send(conn, "page", "x", (b"extra",))


def fake_error(conn: Connection) -> None:
    conn.send_bytes(
        b'{"kind": "error", "data": {"code": "made_up", "message": "Hi\\u202e\\u0007 there"}, '
        b'"blobs": 0}'
    )


def nan_header(conn: Connection) -> None:
    conn.send_bytes(b'{"kind": "meta", "data": NaN, "blobs": 0}')


def extra_page(conn: Connection) -> None:
    send(conn, "meta", 1)
    send(conn, "page", "a")
    send(conn, "page", "b")
    send(conn, "done")


def report_environment(conn: Connection) -> None:
    """Scrub like the real worker, then say whether a secret is still visible."""
    from scanner.pipeline import scrub_environment

    scrub_environment()
    send(conn, "meta", 1)
    send(conn, "page", "DATABASE_URL" in os.environ)
    send(conn, "done")
