"""Runs scans and saves their progress and results.

Two modes (``GATEWAY_RUNNER``):

- ``background``: a thread pool in this process; POST /scans returns at once. Use one
  app process only: at startup every scan still marked running is failed, because a
  restart means it can no longer finish.
- ``inline``: the scan runs inside the upload request (Vercel functions). A function
  killed at its time limit cannot mark its scan; reads then fail scans that saved
  nothing for ``GATEWAY_SCAN_STALE_AFTER_S``.

The PDF stays in memory for the whole scan and is never stored. Progress is written by
a separate thread that keeps only the latest value, so a slow database never holds up
OCR. Page images and the file's words are saved while OCR runs.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

from app import auth, scans
from app.config import AppSettings, RunnerMode
from app.db import Database
from app.errors import ApiError, log_exception
from app.filestore import FileStore, StorageError, new_prefix, page_key, scan_keys, text_key
from app.models import ScanStepName
from scanner.cache import MemoryCache, ScopedCache
from scanner.config import ScannerSettings
from scanner.models import InspectResult, Progress, ScanResult, ScanStep
from scanner.scan import scan_pdf

log = logging.getLogger("app")


class ProgressWriter:
    """Saves the newest progress from its own thread, and a heartbeat while idle."""

    def __init__(self, db: Database, scan_id: uuid.UUID, heartbeat_s: float) -> None:
        self._db = db
        self._id = scan_id
        self._heartbeat_s = heartbeat_s
        self._latest: tuple[str, int, int] | None = None
        self._last: tuple[str, int, int] | None = None
        self._stop = False
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="scan-progress", daemon=True)
        self._thread.start()

    def update(self, step: str, done: int, total: int) -> None:
        with self._lock:
            self._latest = (step, done, total)
        self._wake.set()

    def close(self) -> None:
        """Write the last value, then stop. Called before the result is saved."""
        with self._lock:
            self._stop = True
        self._wake.set()
        self._thread.join(timeout=60)

    def _loop(self) -> None:
        while True:
            woke = self._wake.wait(self._heartbeat_s)
            self._wake.clear()
            with self._lock:
                item, self._latest = self._latest, None
                stop = self._stop
            try:
                if item is not None and item != self._last:
                    scans.set_progress(self._db, self._id, *item)
                    self._last = item
                elif not woke:
                    scans.touch(self._db, self._id)
            except Exception as exc:  # progress is best effort; the result is not
                log_exception("progress write failed", exc)
            if stop:
                return


def progress_step(p: Progress) -> tuple[str, int, int]:
    """Map scanner progress to the API's steps, counted in pages."""
    if p.step == ScanStep.READING:
        return ScanStepName.READING, p.done, p.total
    if p.step == ScanStep.OCR:  # a page counts once both its readings (200, 300 DPI) are done
        return ScanStepName.OCR, p.done, p.total
    if p.step == ScanStep.COMPARING:
        return ScanStepName.COMPARING, p.done, p.total
    return ScanStepName.SAVING, p.done, p.total


def display_png(png: bytes, max_width: int) -> tuple[bytes, int, int]:
    """The page image at display size, as compressed PNG."""
    with Image.open(io.BytesIO(png)) as image:
        image.load()
        page = image.convert("RGB")
    if page.width > max_width:
        height = max(1, round(page.height * max_width / page.width))
        page = page.resize((max_width, height), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    page.save(out, format="PNG", compress_level=9)
    return out.getvalue(), page.width, page.height


class PageFiles:
    """Saves page images and the file's words in a thread, while OCR runs."""

    def __init__(self, store: FileStore, prefix: str, max_width: int) -> None:
        self._store = store
        self._prefix = prefix
        self._max_width = max_width
        self._thread: threading.Thread | None = None
        self._error: BaseException | None = None
        self.saved = 0

    def start(self, inspected: InspectResult) -> None:
        self._thread = threading.Thread(
            target=self._save, args=(inspected,), name="scan-files", daemon=True
        )
        self._thread.start()

    def _save(self, inspected: InspectResult) -> None:
        try:
            pages = []
            for p in inspected.pages:
                png, width, height = display_png(p.render.png, self._max_width)
                self._store.put(page_key(self._prefix, p.page), png, "image/png")
                self.saved = p.page
                pages.append(
                    {
                        "page": p.page,
                        "width_pt": p.info.width_pt,
                        "height_pt": p.info.height_pt,
                        "rotation": p.info.rotation,
                        "image_width_px": width,
                        "image_height_px": height,
                        "extractions": [e.model_dump(mode="json") for e in p.extractions],
                    }
                )
            data = json.dumps(scans.storable({"pages": pages}), ensure_ascii=False).encode()
            self._store.put(text_key(self._prefix), data, "application/json")
        except BaseException as exc:
            self._error = exc

    def wait(self) -> int:
        """Pages saved. Raises StorageError when saving failed."""
        if self._thread is None:
            return 0
        self._thread.join()
        if self._error is not None:
            raise StorageError("The page images could not be saved.") from self._error
        return self.saved

    def keys(self) -> list[str]:
        return scan_keys(self._prefix, self.saved)


class ScanRunner:
    def __init__(
        self,
        settings: AppSettings,
        scanner_settings: ScannerSettings,
        db: Database,
        store: FileStore,
    ) -> None:
        self.settings = settings
        self.scanner_settings = scanner_settings
        self.db = db
        self.store = store
        # OCR results are kept in memory per process, and each account sees only its own
        # entries (ScopedCache), so timing never tells whether someone else checked a file.
        self.cache = MemoryCache(scanner_settings.ocr_cache_entries)
        self._lock = threading.Lock()
        self._waiting: set[uuid.UUID] = set()
        self._running: set[uuid.UUID] = set()
        self._executor: ThreadPoolExecutor | None = None
        if settings.runner == RunnerMode.BACKGROUND:
            self._executor = ThreadPoolExecutor(
                max_workers=settings.max_concurrent_scans, thread_name_prefix="scan"
            )

    # --- lifecycle --------------------------------------------------------------------

    def startup(self) -> None:
        if self._executor is not None:
            failed = scans.fail_all_active(self.db, scans.INTERRUPTED)
            if failed:
                log.warning("interrupted scans marked failed", extra={"count": failed})
        self.cleanup()

    def shutdown(self) -> None:
        """Cancel waiting scans. A running scan finishes before the process exits."""
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)
        with self._lock:
            waiting = list(self._waiting)
            self._waiting.clear()
        try:
            scans.fail(self.db, waiting, scans.SHUTDOWN)
        except Exception as exc:
            log_exception("could not mark cancelled scans", exc)

    def cleanup(self) -> None:
        try:
            done = auth.cleanup(self.db)
            if done.sessions or done.guests or done.counters:
                log.info(
                    "expired accounts cleaned up",
                    extra={
                        "sessions": done.sessions,
                        "guests": done.guests,
                        "counters": done.counters,
                    },
                )
        except Exception as exc:  # retried after the next scan
            log_exception("account cleanup failed", exc)
        try:
            report = scans.cleanup(
                self.db,
                self.store,
                self.settings.file_retention_s,
                self.settings.scan_retention_s,
            )
            if report.files_deleted or report.scans_deleted:
                log.info(
                    "old scans cleaned up",
                    extra={
                        "files_deleted": report.files_deleted,
                        "scans_deleted": report.scans_deleted,
                    },
                )
        except Exception as exc:  # retried after the next scan
            log_exception("cleanup failed", exc)

    # --- scans ------------------------------------------------------------------------

    def submit(self, file_name: str, data: bytes, owner_id: uuid.UUID) -> uuid.UUID:
        """Start a scan. Background mode returns at once; inline mode returns when done."""
        prefix = new_prefix()
        cache = ScopedCache(self.cache, str(owner_id))
        if self._executor is None:
            scan_id = scans.create(
                self.db, file_name, len(data), prefix, queued=False, owner_id=owner_id
            )
            self._run(scan_id, prefix, data, cache)
            return scan_id
        with self._lock:
            busy = len(self._waiting) + len(self._running)
            limit = self.settings.max_concurrent_scans + self.settings.max_queued_scans
            if busy >= limit:
                raise ApiError(
                    503, "busy", "Too many files are being checked. Try again in a few minutes."
                )
            scan_id = scans.create(
                self.db, file_name, len(data), prefix, queued=True, owner_id=owner_id
            )
            self._waiting.add(scan_id)
        self._executor.submit(self._run, scan_id, prefix, data, cache)
        return scan_id

    def _run(self, scan_id: uuid.UUID, prefix: str, data: bytes, cache: ScopedCache) -> None:
        with self._lock:
            self._waiting.discard(scan_id)
            self._running.add(scan_id)
        start = time.perf_counter()
        outcome = "failed"
        try:
            outcome = self._scan(scan_id, prefix, data, cache)
        finally:
            del data
            with self._lock:
                self._running.discard(scan_id)
            # The one log line per scan: its id, duration and verdict, nothing else.
            log.info(
                "scan finished",
                extra={
                    "scan_id": scan_id,
                    "duration_s": time.perf_counter() - start,
                    "verdict": outcome,
                },
            )
            self.cleanup()

    def _scan(self, scan_id: uuid.UUID, prefix: str, data: bytes, cache: ScopedCache) -> str:
        """Run one scan; return its verdict, or "failed"."""
        files = PageFiles(self.store, prefix, self.settings.page_image_max_width)
        writer = ProgressWriter(self.db, scan_id, self.settings.heartbeat_s)
        writer.update(ScanStepName.OPENING, 0, 0)
        result: ScanResult | None = None
        try:
            result = scan_pdf(
                data,
                self.scanner_settings,
                on_progress=lambda p: writer.update(*progress_step(p)),
                cache=cache,
                on_inspected=files.start,
            )
            writer.update(ScanStepName.SAVING, result.page_count, result.page_count)
            saved = files.wait()
        except StorageError as exc:
            writer.close()
            log_exception("saving page files failed", exc)
            self._fail(scan_id, scans.STORAGE, files)
            return "failed"
        except Exception as exc:
            writer.close()
            log_exception("scan failed", exc)
            self._fail(scan_id, scans.INTERNAL, files)
            return "failed"
        writer.close()
        try:
            stored = scans.finish(self.db, scan_id, result, saved)
        except Exception as exc:
            log_exception("saving the result failed", exc)
            self._fail(scan_id, scans.INTERNAL, files)
            return "failed"
        if not stored:  # failed meanwhile (stale) or deleted: keep no orphan files
            self._delete_files(files)
        return result.verdict.value

    def _fail(self, scan_id: uuid.UUID, failure: scans.Failure, files: PageFiles) -> None:
        with contextlib.suppress(StorageError):  # already logged; delete what was saved
            files.wait()
        self._delete_files(files)
        try:
            scans.fail(self.db, [scan_id], failure)
        except Exception as exc:  # the stale check fails it later
            log_exception("could not mark scan failed", exc)

    def _delete_files(self, files: PageFiles) -> None:
        try:
            self.store.delete(files.keys())
        except Exception as exc:
            log_exception("could not delete page files", exc)
