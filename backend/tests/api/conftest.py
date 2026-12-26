"""API test fixtures.

Database tests run against Postgres, never SQLite: each test session creates a throwaway
schema (``test_<random>``) in the database from DATABASE_URL_DIRECT / DATABASE_URL,
migrates it with Alembic and drops it at the end, so app data is never touched. They are
skipped with a reason when no database is configured.
"""

from __future__ import annotations

import secrets
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, text

from app import auth
from app.config import AppSettings
from app.db import Database, make_engine
from app.main import create_app
from app.models import Account, RateCounter, Scan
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
        s.execute(delete(Account))
        s.execute(delete(RateCounter))
    yield database
    database.dispose()


@pytest.fixture
def scanner_settings() -> ScannerSettings:
    return ScannerSettings(_env_file=None)  # type: ignore[call-arg]


AppFactory = Callable[..., TestClient]

# Limits high enough that ordinary tests never meet them (tests/api/test_auth.py and
# test_limits.py set their own).
RELAXED = {
    "requests_per_minute": 100_000,
    "logins_per_ip_15min": 1000,
    "logins_per_email_15min": 1000,
    "signups_per_ip_hour": 1000,
    "guests_per_ip_hour": 1000,
    "scans_per_ip_hour": 1000,
    "daily_scans_per_guest": 1000,
    "daily_scans_per_user": 1000,
    "daily_scan_limit": 1000,
}


def sign_in(client: TestClient, db: Database, account: uuid.UUID) -> None:
    """Give ``client`` a session for ``account``, with its CSRF header."""
    token = auth.create_session(db, account, 3600)
    client.cookies.set(auth.SESSION_COOKIE, token)
    client.headers[auth.CSRF_HEADER] = auth.csrf_for(token)
    client.account = account  # type: ignore[attr-defined]


@pytest.fixture
def make_client(
    db: Database, db_settings: AppSettings, scanner_settings: ScannerSettings, tmp_path: Path
) -> Iterator[AppFactory]:
    """``make_client(runner="inline", ...)`` starts the app (with its lifespan), signed in
    as a new guest (``client.account``), or as ``account=<id>``, or nobody with
    ``account=False``."""
    clients: list[TestClient] = []

    def factory(**overrides: Any) -> TestClient:
        account = overrides.pop("account", None)
        update = {"storage_dir": tmp_path / "files", **RELAXED, **overrides}
        settings = db_settings.model_copy(update=update)
        client = TestClient(create_app(settings, scanner_settings), base_url="https://testserver")
        client.__enter__()
        clients.append(client)
        if account is not False:
            sign_in(client, db, account or auth.create_guest(db))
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
