"""Misbehaving worker functions for sandbox tests (must be importable by the child)."""

import os
import time
from multiprocessing.connection import Connection


def hang_before_meta(conn: Connection) -> None:
    time.sleep(60)


def hang_on_page(conn: Connection) -> None:
    conn.send(("meta", 3))
    conn.send(("page", "p1"))
    time.sleep(60)


def slow_pages(conn: Connection) -> None:
    conn.send(("meta", 3))
    for i in range(3):
        time.sleep(0.6)
        conn.send(("page", i))
    conn.send(("done",))


def crash(conn: Connection) -> None:
    conn.send(("meta", 1))
    os._exit(3)


def garbage(conn: Connection) -> None:
    conn.send("not a tuple")


def done_too_early(conn: Connection) -> None:
    conn.send(("meta", 2))
    conn.send(("page", 1))
    conn.send(("done",))


def good(conn: Connection) -> None:
    conn.send(("meta", 2))
    conn.send(("page", "a"))
    conn.send(("page", "b"))
    conn.send(("done",))


def exit_silently(conn: Connection) -> None:
    conn.close()
    os._exit(0)


def limited(conn: Connection, memory_mb: int, cpu_seconds: int, action: str) -> None:
    """Apply the real worker limits, then misbehave."""
    from scanner.errors import IntakeError, RejectCode
    from scanner.limits import apply_limits

    apply_limits(memory_mb, cpu_seconds)
    conn.send(("meta", 1))
    if action == "memory":
        try:
            hog = [bytearray(64 * 1024 * 1024) for _ in range(64)]  # 4 GB
            conn.send(("page", len(hog)))
        except MemoryError:
            conn.send(("error", IntakeError(RejectCode.MEMORY_LIMIT, "memory")))
    elif action == "cpu":
        while True:
            pass
    elif action == "spawn":
        import subprocess

        try:
            subprocess.run(  # noqa: S603 - fixed command, testing that spawning is blocked
                ["cmd", "/c", "echo", "x"] if os.name == "nt" else ["true"], check=True
            )
            conn.send(("page", "spawned"))
        except OSError:
            conn.send(("page", "blocked"))
        conn.send(("done",))
