"""Upload limits and file names.

The request body is limited before it is read: by Content-Length when given, and by
counting bytes as they arrive (chunked uploads). Uploads are parsed in memory, never
spooled to a temporary file, so the PDF is not written to disk.
"""

from __future__ import annotations

import json
import unicodedata
from pathlib import PurePosixPath, PureWindowsPath

from starlette.formparsers import MultiPartParser
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.errors import ApiError, error_body

# Multipart boundaries, headers and the file-name field.
MULTIPART_OVERHEAD = 64 * 1024
# Every request without an upload.
DEFAULT_MAX_BODY = 64 * 1024

DEFAULT_FILE_NAME = "untitled.pdf"
MAX_FILE_NAME = 200


class BodyTooLarge(ApiError):
    def __init__(self) -> None:
        super().__init__(413, "too_large", "The upload is too large.")


def keep_uploads_in_memory(max_bytes: int) -> None:
    """Starlette writes uploads above 1 MB to a temporary file; keep them in memory."""
    MultiPartParser.spool_max_size = max(MultiPartParser.spool_max_size, max_bytes)


class BodyLimit:
    """Pure ASGI middleware: ``upload_paths`` may send ``upload_max`` bytes, others less."""

    def __init__(self, app: ASGIApp, upload_paths: tuple[str, ...], upload_max: int) -> None:
        self.app = app
        self.upload_paths = upload_paths
        self.upload_max = upload_max

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = self.upload_max if scope["path"] in self.upload_paths else DEFAULT_MAX_BODY
        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    too_large = int(value) > limit
                except ValueError:
                    too_large = True
                if too_large:
                    await _send_413(send)
                    return
        received = 0

        async def counted() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise BodyTooLarge  # handled by the app's error handler: same shape
            return message

        await self.app(scope, counted, send)


async def _send_413(send: Send) -> None:
    body = json.dumps(error_body("too_large", "The upload is too large.")).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def clean_file_name(raw: str | None) -> str:
    """A display name: no folders, no control or invisible format characters, bounded."""
    if not raw:
        return DEFAULT_FILE_NAME
    name = PureWindowsPath(PurePosixPath(raw).name).name  # drop both kinds of folder
    name = unicodedata.normalize("NFC", name)
    # Cc: control characters. Cf: format characters such as bidi overrides and zero width.
    name = "".join(" " if ch.isspace() else ch for ch in name)
    name = "".join(ch for ch in name if unicodedata.category(ch) not in ("Cc", "Cf", "Cs"))
    name = " ".join(name.split()).strip(" .")
    if not name:
        return DEFAULT_FILE_NAME
    if len(name) > MAX_FILE_NAME:
        stem, dot, ext = name.rpartition(".")
        if dot and 0 < len(ext) <= 10:
            name = stem[: MAX_FILE_NAME - len(ext) - 2] + "…." + ext
        else:
            name = name[: MAX_FILE_NAME - 1] + "…"
    return name
