"""Accounts, sessions, CSRF, per-account access and API keys (batch 7), on Postgres."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import auth, scans
from app import runner as runner_module
from app.db import Database
from app.filestore import page_key
from app.filestore.local import LocalStore
from app.models import Account, ApiKey, AuthSession
from scanner.cache import ScopedCache
from scanner.models import ScanResult, Verdict
from tests.api.conftest import AppFactory

PNG = b"\x89PNG\r\n\x1a\n"
PASSWORD = "correct horse battery 42"  # noqa: S105 (a test password)


def _anonymous(make_client: AppFactory, **kw: Any) -> TestClient:
    return make_client(account=False, **kw)


def _csrf(client: TestClient) -> None:
    """Send the CSRF cookie back in the header, as the frontend does."""
    client.headers[auth.CSRF_HEADER] = client.cookies.get(auth.CSRF_COOKIE) or ""


def _signup(client: TestClient, email: str = "Ana@Example.com") -> dict[str, Any]:
    response = client.post("/auth/signup", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    _csrf(client)
    body: dict[str, Any] = response.json()
    return body


def _done_scan(db: Database, owner: uuid.UUID, store: LocalStore | None = None) -> uuid.UUID:
    prefix = uuid.uuid4().hex
    scan_id = scans.create(db, "private.pdf", 10, prefix, queued=False, owner_id=owner)
    result = ScanResult(
        scanner_version="t", sha256="0", size_bytes=1, page_count=1,
        verdict=Verdict.PASSED, reasons=[],
    )  # fmt: skip
    if store is not None:
        store.put(page_key(prefix, 1), PNG, "image/png")
    assert scans.finish(db, scan_id, result, 1 if store else 0)
    return scan_id


# --- signing in --------------------------------------------------------------------------


def test_nobody_signed_in_gets_401(make_client: AppFactory) -> None:
    client = _anonymous(make_client)
    for response in (client.get("/scans"), client.get("/auth/me"), client.post("/scans/sample")):
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "not_signed_in"


def test_continue_as_guest_sets_safe_cookies(make_client: AppFactory) -> None:
    client = _anonymous(make_client)
    response = client.post("/auth/guest")
    assert response.json() == {"kind": "guest", "email": None, "via": "cookie"}
    cookies = response.headers.get_list("set-cookie")
    session = next(c for c in cookies if c.startswith(auth.SESSION_COOKIE + "="))
    csrf = next(c for c in cookies if c.startswith(auth.CSRF_COOKIE + "="))
    assert "HttpOnly" in session and "Secure" in session and "SameSite=lax" in session
    assert "HttpOnly" not in csrf and "Secure" in csrf
    assert client.get("/auth/me").json()["kind"] == "guest"
    assert client.get("/scans").json() == {"scans": []}


def test_signup_login_logout(make_client: AppFactory, db: Database) -> None:
    client = _anonymous(make_client)
    assert _signup(client) == {"kind": "user", "email": "ana@example.com", "via": "cookie"}
    with db.session() as s:
        account = s.scalars(select(Account).where(Account.email == "ana@example.com")).one()
        assert account.password_hash and account.password_hash.startswith("$argon2id$")
        assert PASSWORD not in account.password_hash
    assert client.post("/auth/logout").status_code == 204
    assert client.get("/auth/me").status_code == 401

    other = _anonymous(make_client)
    login = other.post("/auth/login", json={"email": " ANA@example.com ", "password": PASSWORD})
    assert login.status_code == 200 and login.json()["email"] == "ana@example.com"
    assert other.get("/auth/me").json()["kind"] == "user"


def test_session_tokens_are_stored_hashed(make_client: AppFactory, db: Database) -> None:
    client = _anonymous(make_client)
    client.post("/auth/guest")
    token = client.cookies.get(auth.SESSION_COOKIE)
    assert token
    with db.session() as s:
        stored = list(s.scalars(select(AuthSession.token_hash)))
    assert token not in stored and auth.token_hash(token) in stored


def test_wrong_password_and_unknown_email_look_the_same(make_client: AppFactory) -> None:
    _signup(_anonymous(make_client), "bo@example.com")
    client = _anonymous(make_client)
    wrong = client.post("/auth/login", json={"email": "bo@example.com", "password": "nope-nope"})
    unknown = client.post("/auth/login", json={"email": "no@example.com", "password": "nope-nope"})
    bad = client.post("/auth/login", json={"email": "not an email", "password": "nope-nope"})
    assert wrong.status_code == unknown.status_code == bad.status_code == 401
    assert wrong.json() == unknown.json() == bad.json()


@pytest.mark.parametrize(
    ("email", "password", "code"),
    [
        ("bad", PASSWORD, "invalid_email"),
        ("a@b.co", "short", "weak_password"),
        ("a@b.co", "longenough", "weak_password"),  # no number
        ("a@b.co", "12345678", "weak_password"),  # no letter
        ("mia1@example.com", "MIA1@example.com", "weak_password"),  # the email itself
        ("a@b.co", "x" * 199 + "1", "long_password"),
    ],
)
def test_signup_checks_its_input(
    make_client: AppFactory, email: str, password: str, code: str
) -> None:
    response = _anonymous(make_client).post(
        "/auth/signup", json={"email": email, "password": password}
    )
    assert response.status_code == 422 and response.json()["error"]["code"] == code


def test_email_can_only_sign_up_once(make_client: AppFactory) -> None:
    _signup(_anonymous(make_client), "cy@example.com")
    again = _anonymous(make_client).post(
        "/auth/signup", json={"email": "CY@example.com", "password": PASSWORD}
    )
    assert again.status_code == 409 and again.json()["error"]["code"] == "email_taken"


def test_guest_who_signs_up_keeps_their_checks(make_client: AppFactory, db: Database) -> None:
    client = make_client()
    scan_id = _done_scan(db, client.account)  # type: ignore[attr-defined]
    _signup(client, "dee@example.com")
    assert client.get(f"/scans/{scan_id}").status_code == 200
    with db.session() as s:
        assert s.get(Account, client.account).kind == "user"  # type: ignore[attr-defined, union-attr]


def test_guest_who_logs_in_brings_their_checks(make_client: AppFactory, db: Database) -> None:
    _signup(_anonymous(make_client), "eve@example.com")
    guest = make_client()
    scan_id = _done_scan(db, guest.account)  # type: ignore[attr-defined]
    login = guest.post("/auth/login", json={"email": "eve@example.com", "password": PASSWORD})
    assert login.status_code == 200
    _csrf(guest)
    assert [s["id"] for s in guest.get("/scans").json()["scans"]] == [str(scan_id)]
    with db.session() as s:
        assert s.get(Account, guest.account) is None  # type: ignore[attr-defined]


# --- CSRF and origins ---------------------------------------------------------------------


def test_cookie_requests_that_change_something_need_the_csrf_token(
    make_client: AppFactory, db: Database
) -> None:
    client = make_client()
    scan_id = _done_scan(db, client.account)  # type: ignore[attr-defined]
    token = client.headers.pop(auth.CSRF_HEADER)
    for response in (client.delete(f"/scans/{scan_id}"), client.post("/scans/sample")):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "csrf_failed"
    client.headers[auth.CSRF_HEADER] = "0" * 64
    assert client.delete(f"/scans/{scan_id}").status_code == 403
    client.headers[auth.CSRF_HEADER] = token
    assert client.delete(f"/scans/{scan_id}").status_code == 204


def test_requests_from_another_site_are_refused(make_client: AppFactory) -> None:
    client = _anonymous(make_client)
    response = client.post("/auth/guest", headers={"origin": "https://evil.example"})
    assert response.status_code == 403 and response.json()["error"]["code"] == "bad_origin"
    own = client.post("/auth/guest", headers={"origin": "https://testserver"})
    dev = client.post("/auth/guest", headers={"origin": "http://127.0.0.1:5173"})
    assert own.status_code == 200 and dev.status_code == 200


# --- each account sees only its own checks ------------------------------------------------


def test_another_accounts_check_is_not_found(
    make_client: AppFactory, db: Database, tmp_path: Any
) -> None:
    owner = make_client()
    store = LocalStore(tmp_path / "files")
    scan_id = _done_scan(db, owner.account, store)  # type: ignore[attr-defined]
    assert owner.get(f"/scans/{scan_id}/pages/1").content == PNG

    stranger = make_client()
    for response in (
        stranger.get(f"/scans/{scan_id}"),
        stranger.get(f"/scans/{scan_id}/pages/1"),
        stranger.get(f"/scans/{scan_id}/pages/1/text"),
        stranger.delete(f"/scans/{scan_id}"),
    ):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "scan_not_found"
    assert stranger.get("/scans").json() == {"scans": []}
    assert [s["id"] for s in owner.get("/scans").json()["scans"]] == [str(scan_id)]


def test_scans_from_before_accounts_are_shown_to_nobody(
    make_client: AppFactory, db: Database
) -> None:
    legacy = scans.create(db, "old.pdf", 10, "0" * 32, queued=False)  # no owner
    client = make_client()
    assert client.get(f"/scans/{legacy}").status_code == 404
    assert client.get("/scans").json() == {"scans": []}


def test_ocr_cache_is_scoped_to_the_account(
    make_client: AppFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Any] = []

    def fake_scan(data: bytes, *args: Any, **kwargs: Any) -> ScanResult:
        seen.append(kwargs["cache"])
        raise RuntimeError("stopped by the test")

    monkeypatch.setattr(runner_module, "scan_pdf", fake_scan)
    a, b = make_client(runner="inline"), make_client(runner="inline")
    a.post("/scans/sample")
    b.post("/scans/sample")
    assert len(seen) == 2 and all(isinstance(c, ScopedCache) for c in seen)
    assert seen[0]._scope == str(a.account) and seen[1]._scope == str(b.account)  # type: ignore[attr-defined]


# --- API keys -----------------------------------------------------------------------------


def test_api_keys_for_users(make_client: AppFactory, db: Database) -> None:
    user = _anonymous(make_client)
    _signup(user, "fay@example.com")
    created = user.post("/auth/api-keys", json={"name": "my script"})
    assert created.status_code == 201
    key = created.json()["key"]
    assert key.startswith("pgw_") and created.json()["prefix"] == key[:10]
    listed = user.get("/auth/api-keys").json()["keys"]
    assert [k["name"] for k in listed] == ["my script"] and "key" not in listed[0]
    with db.session() as s:
        assert key not in list(s.scalars(select(ApiKey.key_hash)))

    program = _anonymous(make_client)
    headers = {"authorization": f"Bearer {key}"}
    assert program.get("/auth/me", headers=headers).json() == {
        "kind": "user",
        "email": "fay@example.com",
        "via": "api_key",
    }
    # No cookie, so no CSRF token is needed; keys cannot make more keys.
    assert program.get("/scans", headers=headers).status_code == 200
    again = program.post("/auth/api-keys", json={"name": "x"}, headers=headers)
    assert again.status_code == 403

    key_id = created.json()["id"]
    assert user.delete(f"/auth/api-keys/{key_id}").status_code == 204
    gone = program.get("/scans", headers=headers)
    assert gone.status_code == 401 and gone.json()["error"]["code"] == "bad_api_key"


def test_guests_cannot_make_api_keys(make_client: AppFactory) -> None:
    response = make_client().post("/auth/api-keys", json={"name": "x"})
    assert response.status_code == 403 and response.json()["error"]["code"] == "guest_not_allowed"


@pytest.mark.parametrize("header", ["Bearer pgw_nope", "Basic abc", "Bearer ", "pgw_x"])
def test_bad_api_keys_are_refused(make_client: AppFactory, header: str) -> None:
    response = _anonymous(make_client).get("/scans", headers={"authorization": header})
    assert response.status_code == 401 and response.json()["error"]["code"] == "bad_api_key"


def test_api_key_count_is_limited(make_client: AppFactory) -> None:
    user = _anonymous(make_client, max_api_keys=2)
    _signup(user, "gus@example.com")
    for name in ("a", "b"):
        assert user.post("/auth/api-keys", json={"name": name}).status_code == 201
    third = user.post("/auth/api-keys", json={"name": "c"})
    assert third.status_code == 409 and third.json()["error"]["code"] == "too_many_keys"
