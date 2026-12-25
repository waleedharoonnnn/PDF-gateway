"""A private Vercel Blob store, through Vercel's ``vercel-blob`` SDK (MIT).

The store must be created as private: files are only read through the API, never by a
public URL. The SDK reads ``BLOB_READ_WRITE_TOKEN`` from the environment; on the laptop
the token may come from backend/.env, so it is copied into the environment here.
Blob's own expiry is JavaScript-only, so the app deletes files itself (see cleanup).
"""

from __future__ import annotations

import os

from app.filestore import StorageError, check_key


class BlobStore:
    def __init__(self, token: str, prefix: str) -> None:
        os.environ.setdefault("BLOB_READ_WRITE_TOKEN", token)
        self.prefix = prefix

    def _path(self, key: str) -> str:
        return f"{self.prefix}/{check_key(key)}"

    def put(self, key: str, data: bytes, content_type: str) -> None:
        from vercel.blob import sync as blob

        try:
            blob.put_blob(
                self._path(key),
                data,
                access="private",
                content_type=content_type,
                allow_overwrite=True,
            )
        except Exception as exc:  # SDK messages can name the path; keep ours fixed
            raise StorageError("A file could not be saved.") from exc

    def get(self, key: str) -> bytes | None:
        from vercel.blob import sync as blob

        try:
            return blob.get_blob(self._path(key), access="private").body
        except blob.BlobNotFoundError:
            return None
        except Exception as exc:
            raise StorageError("A file could not be read.") from exc

    def delete(self, keys: list[str]) -> None:
        from vercel.blob import sync as blob

        paths = [self._path(k) for k in keys]
        try:
            for i in range(0, len(paths), 1000):  # at most 1,000 per request
                blob.delete_blob(paths[i : i + 1000])
        except Exception as exc:
            raise StorageError("A file could not be deleted.") from exc
