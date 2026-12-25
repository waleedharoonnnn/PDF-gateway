"""Local disk: files under ``GATEWAY_STORAGE_DIR``, which the app never serves directly."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

from app.filestore import StorageError, check_key


class LocalStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        path = (self.root / check_key(key)).resolve()
        if self.root not in path.parents:  # check_key already forbids this
            raise ValueError("invalid file key")
        return path

    def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)
        try:
            path.parent.mkdir(exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, path)  # readers never see half a file
        except OSError as exc:
            raise StorageError("A file could not be saved.") from exc

    def get(self, key: str) -> bytes | None:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise StorageError("A file could not be read.") from exc

    def delete(self, keys: list[str]) -> None:
        folders: set[Path] = set()
        for key in keys:
            path = self._path(key)
            folders.add(path.parent)
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                raise StorageError("A file could not be deleted.") from exc
        for folder in folders:
            with contextlib.suppress(OSError):  # not empty (another file), or already gone
                folder.rmdir()
