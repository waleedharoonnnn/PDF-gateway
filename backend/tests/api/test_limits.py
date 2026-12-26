"""Rate limits and daily check limits, counted in Postgres (batch 7)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from app import auth, limits, scans
from app import runner as runner_module
from app.db import Database
from app.models import Account, AuthSession, RateCounter
from scanner.models import ScanResult
from tests.api.conftest import AppFactory

PASSWORD = "correct horse battery 42"  # noqa: S105 (a test password)


@pytest.fixture
def quick_scans(monkeypatch: pytest.MonkeyPatch) -> None:
    """Scans end at once (failed), so limits can be tested without OCR."""

    def stop(data: bytes, *args: Any, **kwargs: Any) -> ScanResult:
        raise RuntimeError("stopped by the test")

    monkeypatch.setattr(runner_module, "scan_pdf", stop)


def _code(response: Any) -> str:
    code: str = response.json()["error"]["code"]
    return code


def test_daily_limit_per_guest(make_client: AppFactory, quick_scans: None) -> None:
    client = make_client(runner="inline", daily_scans_per_guest=2)
    assert client.post("/scans/sample").status_code == 200
    assert client.post("/scans/sample").status_code == 200
    third = client.post("/scans/sample")
    assert third.status_code == 429 and _code(third) == "daily_limit_account"
    assert "tomorrow" in third.json()["error"]["message"]
    # Another guest still has their own allowance.
    assert (
        make_client(runner="inline", daily_scans_per_guest=2).post("/scans/sample").status_code
        == 200
    )


def test_site_wide_daily_limit(make_client: AppFactory, quick_scans: None) -> None:
    first = make_client(runner="inline", daily_scan_limit=1)
    assert first.post("/scans/sample").status_code == 200
    other = make_client(runner="inline", daily_scan_limit=1)
    refused = other.post("/scans/sample")
    assert refused.status_code == 429 and _code(refused) == "daily_limit"
    assert refused.json()["error"]["message"] == limits.DAILY_SITE


def test_one_check_at_a_time_per_account(make_client: AppFactory, db: Database) -> None:
    client = make_client()
    scans.create(db, "a.pdf", 10, "0" * 32, queued=False, owner_id=client.account)  # type: ignore[attr-defined]
    response = client.post("/scans/sample")
    assert response.status_code == 429 and _code(response) == "one_at_a_time"


def test_scans_per_address(make_client: AppFactory, quick_scans: None) -> None:
    a = make_client(runner="inline", scans_per_ip_hour=1)
    assert a.post("/scans/sample").status_code == 200
    b = make_client(runner="inline", scans_per_ip_hour=1)  # same address (testclient)
    assert _code(b.post("/scans/sample")) == "too_many_requests"


def test_logins_per_email_are_limited(make_client: AppFactory) -> None:
    client = make_client(account=False, logins_per_email_15min=3)
    body = {"email": "hal@example.com", "password": "wrong-password"}
    codes = [client.post("/auth/login", json=body).status_code for _ in range(4)]
    assert codes == [401, 401, 401, 429]


def test_guest_sessions_per_address_are_limited(make_client: AppFactory) -> None:
    codes = []
    for _ in range(3):
        client = make_client(account=False, guests_per_ip_hour=2)
        codes.append(client.post("/auth/guest").status_code)
    assert codes == [200, 200, 429]


def test_signups_per_address_are_limited(make_client: AppFactory) -> None:
    codes = []
    for n in range(3):
        client = make_client(account=False, signups_per_ip_hour=2)
        response = client.post(
            "/auth/signup", json={"email": f"u{n}@example.com", "password": PASSWORD}
        )
        codes.append(response.status_code)
    assert codes == [200, 200, 429]


def test_counter_keys_hold_no_email_or_address(make_client: AppFactory, db: Database) -> None:
    client = make_client(account=False)
    client.post("/auth/login", json={"email": "ivy@example.com", "password": "wrong-pass"})
    with db.session() as s:
        keys = list(s.scalars(select(RateCounter.key)))
    assert keys and not any("ivy" in k or "testclient" in k for k in keys)


def test_cleanup_removes_expired_sessions_counters_and_empty_guests(db: Database) -> None:
    guest = auth.create_guest(db)
    auth.create_session(db, guest, 3600)
    kept = auth.create_guest(db)
    auth.create_session(db, kept, 3600)
    limits.count(db, "test:key", 60)
    with db.session() as s:
        past = datetime.now(UTC) - timedelta(days=1)
        s.execute(
            update(AuthSession).where(AuthSession.account_id == guest).values(expires_at=past)
        )
        s.execute(update(RateCounter).values(expires_at=past))
    report = auth.cleanup(db)
    assert (report.sessions, report.counters, report.guests) == (1, 1, 1)
    with db.session() as s:
        assert s.get(Account, guest) is None and s.get(Account, kept) is not None
