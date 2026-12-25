"""Temporary files of a scan: page images and the file's words, never the PDF.

Two backends chosen by ``GATEWAY_STORAGE_BACKEND``: local disk (the laptop or a server)
and a private Vercel Blob store. Keys are ``<random prefix>/<name>``; the prefix is 32
random hex characters per scan and the names are fixed, so a key never holds anything
from the uploaded file. Files are deleted after ``GATEWAY_FILE_RETENTION_HOURS``.
"""

from __future__ import annotations

import re
import secrets
from typing import Protocol

from app.config import AppSettings, StorageBackend

_KEY = re.compile(r"^[0-9a-f]{32}/(page-[1-9][0-9]{0,3}\.png|text\.json)$")

TEXT_FILE = "text.json"


class FileStore(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> None: ...

    def get(self, key: str) -> bytes | None:
        """The file's bytes, or None when it does not exist."""
        ...

    def delete(self, keys: list[str]) -> None:
        """Delete these files. Files that do not exist are ignored."""
        ...


class StorageError(RuntimeError):
    """A file could not be stored, read or deleted. The message is fixed text."""


def new_prefix() -> str:
    return secrets.token_hex(16)


def page_key(prefix: str, page: int) -> str:
    return check_key(f"{prefix}/page-{page}.png")


def text_key(prefix: str) -> str:
    return check_key(f"{prefix}/{TEXT_FILE}")


def scan_keys(prefix: str, pages: int) -> list[str]:
    return [text_key(prefix)] + [page_key(prefix, n) for n in range(1, pages + 1)]


def check_key(key: str) -> str:
    if not _KEY.match(key):
        raise ValueError("invalid file key")
    return key


def make_store(settings: AppSettings) -> FileStore:
    if settings.storage_backend == StorageBackend.VERCEL_BLOB:
        from app.filestore.blob import BlobStore

        if settings.blob_token is None:
            raise ValueError("BLOB_READ_WRITE_TOKEN is required for the vercel_blob backend")
        return BlobStore(settings.blob_token.get_secret_value(), settings.blob_prefix)
    from app.filestore.local import LocalStore

    return LocalStore(settings.storage_dir)
