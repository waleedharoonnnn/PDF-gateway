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
