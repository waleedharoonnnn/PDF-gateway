"""The worker's message format: JSON headers and raw byte frames, never pickle.

The parsing worker handles hostile files. If a crafted PDF ever took control of it, a
pickled reply could run code in the caller, which holds the database and storage
secrets. So the worker only sends bytes: one JSON header per message, followed by
``blobs`` raw frames (PNG images). The caller reads each frame with a size limit,
parses the JSON itself and validates it (the pipeline checks every field with pydantic
and every PNG's size before decoding it).

Header: ``{"kind": "meta" | "page" | "done" | "error", "data": ..., "blobs": n}``.
"""

from __future__ import annotations

import json
import struct
from typing import Any

from scanner.errors import IntakeError, RejectCode

KINDS = ("meta", "page", "done", "error")
MAX_HEADER_BYTES = 64 * 1024 * 1024  # a page's words, boxes and checks
MAX_BLOBS = 10_000  # images per page are far fewer in practice
MAX_MESSAGE = 300  # characters of an error message


class ProtocolError(Exception):
    """The worker's reply is not in the expected format (fail closed)."""


def send(conn: Any, kind: str, data: Any = None, blobs: tuple[bytes, ...] = ()) -> None:
    """Worker side."""
    header = json.dumps({"kind": kind, "data": data, "blobs": len(blobs)}, allow_nan=False)
    conn.send_bytes(header.encode("utf-8"))
    for blob in blobs:
        conn.send_bytes(blob)


def send_error(conn: Any, error: IntakeError) -> None:
    send(conn, "error", {"code": error.code.value, "message": error.message})


def receive(conn: Any, max_blob_bytes: int) -> tuple[str, Any, list[bytes]]:
    """Caller side. Raises ProtocolError for anything malformed or too large, and
    EOFError/OSError when the worker went away."""
    raw = _frame(conn, MAX_HEADER_BYTES)
    try:
        header = json.loads(raw.decode("utf-8"), parse_constant=_no_constants)
    except (UnicodeDecodeError, ValueError):
        raise ProtocolError("not JSON") from None
    if not isinstance(header, dict) or set(header) != {"kind", "data", "blobs"}:
        raise ProtocolError("bad header")
    kind, data, count = header["kind"], header["data"], header["blobs"]
    if kind not in KINDS or type(count) is not int or not 0 <= count <= MAX_BLOBS:
        raise ProtocolError("bad header")
    blobs = [_frame(conn, max_blob_bytes) for _ in range(count)]
    return kind, data, blobs


def _frame(conn: Any, limit: int) -> bytes:
    try:
        return bytes(conn.recv_bytes(limit))
    except OSError as exc:
        # recv_bytes raises OSError("bad message length") for a frame over the limit.
        if "message length" in str(exc):
            raise ProtocolError("frame too large") from None
        raise


def _no_constants(name: str) -> None:
    raise ValueError("NaN and Infinity are not allowed")


def decode_error(data: Any) -> IntakeError:
    """An error sent by the worker. Unknown codes become an internal error; the message
    is bounded and stripped of control characters, since a hijacked worker could send
    anything and the message is shown to the user."""
    if not isinstance(data, dict):
        raise ProtocolError("bad error")
    try:
        code = RejectCode(str(data.get("code")))
    except ValueError:
        code = RejectCode.INTERNAL_ERROR
    message = data.get("message")
    if not isinstance(message, str):
        message = "The file could not be read."
    message = "".join(ch for ch in message if ch.isprintable())[:MAX_MESSAGE]
    return IntakeError(code, message or "The file could not be read.")


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def png_size(png: bytes) -> tuple[int, int]:
    """Width and height from a PNG's header, without decoding it."""
    if len(png) < 24 or not png.startswith(PNG_SIGNATURE) or png[12:16] != b"IHDR":
        raise ProtocolError("not a PNG")
    width, height = struct.unpack(">II", png[16:24])
    return width, height


def check_png(png: bytes, width: int, height: int, max_pixels: int) -> None:
    """The PNG is as large as the worker said, and within the pixel limit. Checked before
    any decoder sees it, so a crafted image cannot use up the caller's memory."""
    if png_size(png) != (width, height) or width < 1 or height < 1:
        raise ProtocolError("PNG size does not match")
    if width * height > max_pixels:
        raise ProtocolError("PNG too large")
