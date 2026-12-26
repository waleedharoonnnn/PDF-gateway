"""OCR cache: keys, LRU eviction, disabled cache, threads."""

import threading

from scanner.cache import MemoryCache, cache_key
from scanner.models import PageOcr


def _ocr(page: int = 1) -> PageOcr:
    return PageOcr(page=page, words=[], engine="test")


def test_key_changes_with_every_part() -> None:
    base = ("a" * 64, 1, "0.1.0", 200, "tesseract 5.4.0")
    keys = {
        cache_key(*base),
        cache_key("b" * 64, 1, "0.1.0", 200, "tesseract 5.4.0"),
        cache_key("a" * 64, 2, "0.1.0", 200, "tesseract 5.4.0"),
        cache_key("a" * 64, 1, "0.2.0", 200, "tesseract 5.4.0"),
        cache_key("a" * 64, 1, "0.1.0", 300, "tesseract 5.4.0"),
        cache_key("a" * 64, 1, "0.1.0", 200, "tesseract 5.5.0"),
    }
    assert len(keys) == 6
    assert cache_key(*base) == cache_key(*base)


def test_lru_eviction() -> None:
    cache = MemoryCache(2)
    cache.put("a", _ocr(1))
    cache.put("b", _ocr(2))
    assert cache.get("a") is not None  # "a" is now the most recent
    cache.put("c", _ocr(3))
    assert cache.get("b") is None and cache.get("a") is not None and len(cache) == 2


def test_zero_disables() -> None:
    cache = MemoryCache(0)
    cache.put("a", _ocr())
    assert cache.get("a") is None and len(cache) == 0


def test_threads() -> None:
    cache = MemoryCache(50)

    def work(n: int) -> None:
        for i in range(200):
            cache.put(f"{n}-{i}", _ocr())
            cache.get(f"{n}-{i // 2}")

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(cache) == 50


def test_scoped_caches_do_not_share_entries() -> None:
    from scanner.cache import MemoryCache, ScopedCache
    from scanner.models import PageOcr

    shared = MemoryCache(10)
    alice, bob = ScopedCache(shared, "alice"), ScopedCache(shared, "bob")
    alice.put("k", PageOcr(page=1, words=[], engine="e"))
    assert alice.get("k") is not None
    assert bob.get("k") is None
    assert shared.get("k") is None  # the raw key is never stored
