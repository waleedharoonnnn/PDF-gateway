"""The FastAPI app. Start with ``uv run uvicorn app.main:app`` in backend/ (one process).

API docs: /docs. Settings: backend/.env (see .env.example). Run migrations first:
``uv run alembic upgrade head``.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool

from app import auth, errors, logs, security
from app.config import AppSettings, get_app_settings
from app.db import Database, make_engine
from app.filestore import make_store
from app.limits import RequestLimit
from app.routes import router
from app.runner import ScanRunner
from app.upload import MULTIPART_OVERHEAD, BodyLimit, keep_uploads_in_memory
from scanner import __version__
from scanner.config import ScannerSettings, get_settings

log = logging.getLogger("app")


def create_app(
    settings: AppSettings | None = None, scanner_settings: ScannerSettings | None = None
) -> FastAPI:
    settings = settings or get_app_settings()
    scanner_settings = scanner_settings or get_settings()
    logs.configure(settings.log_format, settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        runner: ScanRunner | None = None
        db: Database | None = None
        if settings.database_url is None:
            log.warning("DATABASE_URL is not set: scan routes answer 503")
        else:
            db = Database(make_engine(settings))
            runner = ScanRunner(settings, scanner_settings, db, make_store(settings))
            try:
                await run_in_threadpool(runner.startup)
            except Exception as exc:  # the database may be asleep or unreachable
                errors.log_exception("startup tasks failed", exc)
        app.state.runner = runner
        try:
            yield
        finally:
            if runner is not None:
                await run_in_threadpool(runner.shutdown)
            if db is not None:
                db.dispose()

    app = FastAPI(
        title="PDF Gateway",
        version=__version__,
        summary="Checks a PDF for differences between what a person sees and what a "
        "program extracts.",
        lifespan=lifespan,
        docs_url="/docs" if settings.api_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.api_docs else None,
    )
    app.state.settings = settings
    app.state.scanner_settings = scanner_settings
    app.state.runner = None
    upload_max = scanner_settings.max_file_bytes + MULTIPART_OVERHEAD
    keep_uploads_in_memory(upload_max)
    app.add_middleware(BodyLimit, upload_paths=("/scans",), upload_max=upload_max)
    app.add_middleware(RequestLimit, settings=settings)
    security.install(app, settings)  # outermost: headers on every answer, even a 413 or 429
    errors.install(app)
    app.include_router(auth.router)
    app.include_router(router)
    return app


app = create_app()
