"""OCR result cache, keyed by file hash, page, scanner version, DPI and OCR engine.

Batch 3 keeps results in memory only, so OCR text is never written to disk here.
Batch 7: the app wraps the shared cache in a ``ScopedCache`` per user, so a repeated
file is only fast for the user who checked it before. Otherwise the time a check takes
would tell one user whether someone else had already checked the same file.
"""

from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict
from typing import Protocol

from scanner.models import PageOcr


class OcrCache(Protocol):
    def get(self, key: str) -> PageOcr | None: ...

    def put(self, key: str, value: PageOcr) -> None: ...


def cache_key(
    sha256: str, page: int, scanner_version: str, dpi: int, engine: str, extra: str = ""
) -> str:
    """``extra`` names what was read when it is not the whole page (an image's hash)."""
    raw = f"{sha256}|{page}|{scanner_version}|{dpi}|{engine}|{extra}"
    return hashlib.sha256(raw.encode()).hexdigest()


class MemoryCache:
    """A thread-safe LRU cache holding at most ``max_entries`` pages."""

    def __init__(self, max_entries: int) -> None:
        self.max_entries = max_entries
        self._items: OrderedDict[str, PageOcr] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> PageOcr | None:
        with self._lock:
            value = self._items.get(key)
            if value is not None:
                self._items.move_to_end(key)
            return value

    def put(self, key: str, value: PageOcr) -> None:
        if self.max_entries <= 0:
            return
        with self._lock:
            self._items[key] = value
            self._items.move_to_end(key)
            while len(self._items) > self.max_entries:
                self._items.popitem(last=False)

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


class ScopedCache:
    """One user's view of a shared cache: keys are mixed with ``scope``."""

    def __init__(self, inner: OcrCache, scope: str) -> None:
        if not scope:
            raise ValueError("a cache scope is required")
        self._inner = inner
        self._scope = scope

    def _key(self, key: str) -> str:
        return hashlib.sha256(f"{self._scope}|{key}".encode()).hexdigest()

    def get(self, key: str) -> PageOcr | None:
        return self._inner.get(self._key(key))

    def put(self, key: str, value: PageOcr) -> None:
        self._inner.put(self._key(key), value)
