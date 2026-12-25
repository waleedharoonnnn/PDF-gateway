"""API test fixtures.

Database tests run against Postgres, never SQLite: each test session creates a throwaway
schema (``test_<random>``) in the database from DATABASE_URL_DIRECT / DATABASE_URL,
migrates it with Alembic and drops it at the end, so app data is never touched. They are
skipped with a reason when no database is configured.
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, text

from app.config import AppSettings
from app.db import Database, make_engine
from app.main import create_app
from app.models import Scan
from scanner.config import ScannerSettings

BACKEND = Path(__file__).resolve().parents[2]


def migrate(engine: Engine, schema: str) -> None:
    cfg = Config(str(BACKEND / "alembic.ini"))
    with engine.begin() as connection:
        cfg.attributes["connection"] = connection
        cfg.attributes["schema"] = schema
        command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def db_settings() -> Iterator[AppSettings]:
    base = AppSettings()
    if base.database_url is None:
        pytest.skip("DATABASE_URL is not set: put the Neon URLs in backend/.env")
    schema = f"test_{secrets.token_hex(6)}"
    settings = base.model_copy(update={"db_schema": schema})
    engine = make_engine(settings, direct=True)
    try:
        with engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        migrate(engine, schema)
        yield settings
    finally:
        with engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()


@pytest.fixture
def db(db_settings: AppSettings) -> Iterator[Database]:
    # Never let a test session touch the app's own tables.
    assert db_settings.db_schema.startswith("test_")
    database = Database(make_engine(db_settings))
    with database.session() as s:
        # Through the ORM, so the schema map sends it to the test schema. Raw SQL text
        # would not be mapped and would hit the app's public.scans.
        s.execute(delete(Scan))
    yield database
    database.dispose()


@pytest.fixture
def scanner_settings() -> ScannerSettings:
    return ScannerSettings(_env_file=None)  # type: ignore[call-arg]


AppFactory = Callable[..., TestClient]


@pytest.fixture
def make_client(
    db: Database, db_settings: AppSettings, scanner_settings: ScannerSettings, tmp_path: Path
) -> Iterator[AppFactory]:
    """``make_client(runner="inline", ...)`` starts the app (with its lifespan)."""
    clients: list[TestClient] = []

    def factory(**overrides: Any) -> TestClient:
        update = {"storage_dir": tmp_path / "files", **overrides}
        settings = db_settings.model_copy(update=update)
        client = TestClient(create_app(settings, scanner_settings))
        client.__enter__()
        clients.append(client)
        return client

    yield factory
    for client in clients:
        client.__exit__(None, None, None)


def wait_done(client: TestClient, scan_id: str, timeout: float = 180) -> dict[str, Any]:
    """Poll until the scan is done or failed. Checks that no unfinished scan has a verdict."""
    deadline = time.monotonic() + timeout
    while True:
        body: dict[str, Any] = client.get(f"/scans/{scan_id}").json()
        if body["status"] in ("done", "failed"):
            return body
        assert body["verdict"] is None, "a scan that is still checking must have no verdict"
        assert body["findings"] == [] and body["safe_text"] == []
        if time.monotonic() > deadline:
            raise AssertionError(f"scan still {body['status']} after {timeout} s")
        time.sleep(0.5)
