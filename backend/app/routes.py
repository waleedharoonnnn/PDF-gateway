"""HTTP routes. Scan ids are random UUIDs.

Every scan route needs a caller (a guest, a user, or an API key; see app/auth.py) and
sees only that caller's scans: another account's scan answers 404, like a missing one.
New checks are counted against the rate and daily limits (app/limits.py).
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, Query, Request, Response, UploadFile
from fastapi import Path as PathParam
from fastapi.concurrency import run_in_threadpool

from app import limits as rate_limits
from app import scans
from app.auth import CurrentPrincipal, Principal
from app.config import RunnerMode
from app.errors import ApiError
from app.filestore import page_key, text_key
from app.models import Scan, ScanStatus, ScanStepName
from app.runner import ScanRunner
from app.schemas import (
    ErrorResponse,
    FilesState,
    Health,
    Limits,
    PageText,
    ScanDetail,
    ScanFailure,
    ScanList,
    ScanListItem,
)
from app.upload import clean_file_name
from scanner import __version__
from scanner.models import ScanResult, Verdict

SAMPLE = Path(__file__).resolve().parent / "samples" / "sample.pdf"
SAMPLE_NAME = "sample-12-pages.pdf"

PageNumber = Annotated[int, PathParam(ge=1, le=9999)]

ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 410, 413, 422, 429, 500, 503)
}

router = APIRouter(responses=ERRORS)


def runner(request: Request) -> ScanRunner:
    found: ScanRunner | None = request.app.state.runner
    if found is None:
        raise ApiError(503, "database_unavailable", "The database is not configured.")
    return found


def _scan_or_404(r: ScanRunner, scan_id: uuid.UUID, owner: Principal) -> Scan:
    scan = scans.get(r.db, scan_id, r.settings.scan_stale_after_s, owner.account_id)
    if scan is None:
        raise ApiError(404, "scan_not_found", "This check does not exist or was deleted.")
    return scan


def _files_state(scan: Scan) -> FilesState:
    if scan.files_deleted_at is not None:
        return FilesState.EXPIRED
    return FilesState.AVAILABLE if scan.page_images > 0 else FilesState.NONE


def detail(scan: Scan, r: ScanRunner) -> ScanDetail:
    result = ScanResult.model_validate(scan.result) if scan.result else None
    files = _files_state(scan)
    done = scan.status == ScanStatus.DONE and result is not None
    return ScanDetail(
        id=scan.id,
        file_name=scan.file_name,
        size_bytes=scan.size_bytes,
        created_at=scan.created_at,
        finished_at=scan.finished_at,
        status=ScanStatus(scan.status),
        step=ScanStepName(scan.step),
        pages_done=scan.pages_done,
        pages_total=scan.pages_total,
        verdict=result.verdict if done and result else None,
        reasons=result.reasons if done and result else [],
        rejected=result.rejected if done and result else None,
        page_count=scan.page_count,
        differences=scan.differences,
        pages_affected=scan.pages_affected,
        findings=result.findings if done and result else [],
        pages=result.pages if done and result else [],
        safe_text=result.safe_text if done and result else [],
        error=(
            ScanFailure(code=scan.error_code or "error", message=scan.error_message or "")
            if scan.status == ScanStatus.FAILED
            else None
        ),
        files=files,
        files_expire_at=(
            scan.created_at + timedelta(seconds=r.settings.file_retention_s)
            if files == FilesState.AVAILABLE
            else None
        ),
    )


def _allow_new_scan(request: Request, r: ScanRunner, owner: Principal) -> None:
    if scans.active_count(r.db, owner.account_id) > 0:
        raise ApiError(
            429, "one_at_a_time", "Wait for your current check to finish, then try again."
        )
    rate_limits.check_scan_allowed(
        r.db,
        r.settings,
        str(owner.account_id),
        owner.is_guest,
        rate_limits.client_key(request),
    )


async def _submit(
    r: ScanRunner, name: str, data: bytes, response: Response, owner: Principal
) -> ScanDetail:
    scan_id = await run_in_threadpool(r.submit, name, data, owner.account_id)
    del data
    if r.settings.runner == RunnerMode.INLINE:
        response.status_code = 200
    return detail(await run_in_threadpool(_scan_or_404, r, scan_id, owner), r)


@router.post("/scans", status_code=202, response_model=ScanDetail, tags=["scans"])
async def create_scan(
    request: Request,
    response: Response,
    owner: CurrentPrincipal,
    file: Annotated[UploadFile, File(description="The PDF to check")],
) -> ScanDetail:
    """Upload a PDF. Returns 202 with the new scan while it is checked in the background
    (200 with the finished scan when the runner is inline). Files that are not PDFs,
    too large, encrypted or damaged are not refused here: their scan ends BLOCKED, with
    the reason."""
    r = runner(request)
    await run_in_threadpool(_allow_new_scan, request, r, owner)
    name = clean_file_name(file.filename)
    data = await file.read()
    await file.close()
    return await _submit(r, name, data, response, owner)


@router.post("/scans/sample", status_code=202, response_model=ScanDetail, tags=["scans"])
async def create_sample_scan(
    request: Request, response: Response, owner: CurrentPrincipal
) -> ScanDetail:
    """Check the bundled 12-page sample (two pages have differences)."""
    r = runner(request)
    await run_in_threadpool(_allow_new_scan, request, r, owner)
    return await _submit(r, SAMPLE_NAME, SAMPLE.read_bytes(), response, owner)


@router.get("/scans", response_model=ScanList, tags=["scans"])
def list_scans(
    request: Request,
    owner: CurrentPrincipal,
    limit: Annotated[int | None, Query(ge=1, le=100)] = None,
) -> ScanList:
    """Your recent checks, newest first."""
    r = runner(request)
    rows = scans.recent(
        r.db,
        limit or r.settings.recent_scans_limit,
        r.settings.scan_stale_after_s,
        owner.account_id,
    )
    return ScanList(
        scans=[
            ScanListItem(
                id=s.id,
                file_name=s.file_name,
                created_at=s.created_at,
                status=ScanStatus(s.status),
                verdict=Verdict(s.verdict) if s.verdict and s.status == ScanStatus.DONE else None,
                differences=s.differences,
                pages_affected=s.pages_affected,
                page_count=s.page_count,
            )
            for s in rows
        ]
    )


@router.get("/scans/{scan_id}", response_model=ScanDetail, tags=["scans"])
def get_scan(request: Request, scan_id: uuid.UUID, owner: CurrentPrincipal) -> ScanDetail:
    """Status and progress; the verdict, findings and safe text once status is "done"."""
    r = runner(request)
    return detail(_scan_or_404(r, scan_id, owner), r)


def _page_file(r: ScanRunner, scan: Scan, n: int, key: str) -> bytes:
    if scan.files_deleted_at is not None:
        raise ApiError(410, "files_expired", "The page images of this check were deleted.")
    if not 1 <= n <= scan.page_images:
        raise ApiError(404, "page_not_found", "This page does not exist.")
    data = r.store.get(key)
    if data is None:
        raise ApiError(404, "page_not_found", "This page does not exist.")
    return data


@router.get(
    "/scans/{scan_id}/pages/{n}",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}, "description": "The rendered page"}},
    tags=["pages"],
)
def get_page_image(
    request: Request, scan_id: uuid.UUID, n: PageNumber, owner: CurrentPrincipal
) -> Response:
    """The rendered page as PNG, at display size."""
    r = runner(request)
    scan = _scan_or_404(r, scan_id, owner)
    data = _page_file(r, scan, n, page_key(scan.files_prefix, n))
    return Response(
        data,
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/scans/{scan_id}/pages/{n}/text", response_model=PageText, tags=["pages"])
def get_page_text(
    request: Request, scan_id: uuid.UUID, n: PageNumber, owner: CurrentPrincipal
) -> PageText:
    """What the file says on page ``n``: each extractor's text and word boxes."""
    r = runner(request)
    scan = _scan_or_404(r, scan_id, owner)
    raw = _page_file(r, scan, n, text_key(scan.files_prefix))
    pages = json.loads(raw)["pages"]
    return PageText.model_validate(pages[n - 1])


@router.delete("/scans/{scan_id}", status_code=204, tags=["scans"])
def delete_scan(request: Request, scan_id: uuid.UUID, owner: CurrentPrincipal) -> Response:
    """Delete a check, its page images and the file's words."""
    r = runner(request)
    scan = _scan_or_404(r, scan_id, owner)
    if scan.status in (ScanStatus.QUEUED, ScanStatus.CHECKING):
        raise ApiError(409, "still_checking", "This file is still being checked.")
    if scan.page_images > 0 and scan.files_deleted_at is None:
        r.store.delete(scans.keys_of(scan))
    scans.remove(r.db, scan.id)
    return Response(status_code=204)


@router.get("/limits", response_model=Limits, tags=["service"])
def limits(request: Request) -> Limits:
    """Upload limits, for the hint under the drop zone."""
    s = request.app.state.scanner_settings
    return Limits(
        max_file_mb=s.max_file_mb,
        max_file_bytes=s.max_file_bytes,
        max_pages=s.max_pages,
        file_retention_hours=request.app.state.settings.file_retention_hours,
    )


@router.get("/health", response_model=Health, tags=["service"])
def health() -> Health:
    """Liveness only: it never touches the database, so monitors cannot keep it awake."""
    return Health(status="ok", version=__version__)
