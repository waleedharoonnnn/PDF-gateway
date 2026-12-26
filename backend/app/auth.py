"""Accounts, login sessions and API keys (batch 7).

Who can use the API:

- **Guests** ("Continue as guest"): one click makes an anonymous account and a session.
- **Users**: sign up and log in with an email and a password. No verification email yet.
- **Programs**: ``Authorization: Bearer <API key>``. Keys belong to a user account.

Everything a person checks belongs to their account: nobody else can list, read or
delete it, and another account's scan answers 404, exactly like a missing one.

Stored: argon2id password hashes, and SHA-256 hashes of session tokens and API keys
(both random, 256 bits, so a fast hash is enough). The browser keeps the session token
in an httpOnly, Secure, SameSite=Lax cookie. Requests that change something and come
with that cookie must also send ``X-CSRF-Token``, a value derived from the session token
and given to the page in a readable cookie. API key requests carry no cookie, so they
need no CSRF token.

Emails, passwords and tokens are never logged.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import APIRouter, Depends, Request, Response
from fastapi import Path as PathParam
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from app import limits
from app.config import AppSettings
from app.db import Database
from app.errors import ApiError
from app.models import Account, AccountKind, ApiKey, AuthSession, Scan

SESSION_COOKIE = "gw_session"
CSRF_COOKIE = "gw_csrf"
CSRF_HEADER = "x-csrf-token"
API_KEY_PREFIX = "pgw_"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# OWASP's argon2id settings (19 MiB, 2 passes, 1 lane). At most two hashes run at once,
# so a burst of logins cannot use up the server's memory.
_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
_hash_slots = threading.BoundedSemaphore(2)
_dummy_hash: str | None = None

MIN_PASSWORD = 8
MAX_PASSWORD = 128
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]+$")


# --- passwords and tokens ---------------------------------------------------------------


def hash_password(password: str) -> str:
    with _hash_slots:
        return _hasher.hash(password)


def verify_password(stored: str | None, password: str) -> bool:
    """Constant work whether or not the account exists (``stored`` None)."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password(secrets.token_urlsafe(16))
    with _hash_slots:
        try:
            return _hasher.verify(stored or _dummy_hash, password) and stored is not None
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False


def normalize_email(raw: str) -> str:
    email = raw.strip().lower()
    if len(email) > 254 or not _EMAIL.match(email):
        raise ApiError(422, "invalid_email", "Enter a valid email address.")
    return email


def check_password(password: str, email: str) -> None:
    """The sign-up rules, the same list the sign-up form shows (design/design.md): at least
    8 characters, a letter, a number, and not the email itself. Logging in checks none of
    them, so an older account still gets in."""
    if len(password) < MIN_PASSWORD:
        raise ApiError(
            422, "weak_password", f"Use a password of at least {MIN_PASSWORD} characters."
        )
    if not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        raise ApiError(422, "weak_password", "Use at least one letter and one number.")
    if password.strip().lower() == email:
        raise ApiError(422, "weak_password", "Use a password that is not your email.")
    if len(password) > MAX_PASSWORD:
        raise ApiError(
            422, "long_password", f"Use a password of at most {MAX_PASSWORD} characters."
        )


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_for(session_token: str) -> str:
    """The CSRF token of a session: unguessable without the httpOnly session token."""
    return hmac.new(session_token.encode(), b"pdf-gateway csrf", hashlib.sha256).hexdigest()


# --- who is asking ------------------------------------------------------------------------


@dataclass(frozen=True)
class Principal:
    account_id: uuid.UUID
    kind: str
    email: str | None
    via: Literal["cookie", "api_key"]
    session_token: str | None = None  # cookie logins: needed for the CSRF check

    @property
    def is_guest(self) -> bool:
        return self.kind == AccountKind.GUEST


class _SessionCache:
    """Recent session lookups, so polling a scan does not query the database twice.
    Entries live ``ttl_s``; a logout removes its own entry at once (in this process)."""

    def __init__(self, ttl_s: float = 30.0, max_entries: int = 10_000) -> None:
        self.ttl_s = ttl_s
        self.max_entries = max_entries
        self._items: dict[str, tuple[float, uuid.UUID, str, str | None]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> tuple[uuid.UUID, str, str | None] | None:
        with self._lock:
            item = self._items.get(key)
            if item is None or item[0] < time.monotonic():
                self._items.pop(key, None)
                return None
            return item[1], item[2], item[3]

    def put(self, key: str, account_id: uuid.UUID, kind: str, email: str | None) -> None:
        with self._lock:
            if len(self._items) >= self.max_entries:
                self._items.clear()
            self._items[key] = (time.monotonic() + self.ttl_s, account_id, kind, email)

    def drop(self, key: str) -> None:
        with self._lock:
            self._items.pop(key, None)

    def drop_account(self, account_id: uuid.UUID) -> None:
        with self._lock:
            for key in [k for k, v in self._items.items() if v[1] == account_id]:
                del self._items[key]


sessions_cache = _SessionCache()


def _db(request: Request) -> Database:
    runner = request.app.state.runner
    if runner is None:
        raise ApiError(503, "database_unavailable", "The database is not configured.")
    db: Database = runner.db
    return db


def _settings(request: Request) -> AppSettings:
    settings: AppSettings = request.app.state.settings
    return settings


def lookup_session(db: Database, token: str) -> tuple[uuid.UUID, str, str | None] | None:
    key = token_hash(token)
    cached = sessions_cache.get(key)
    if cached is not None:
        return cached
    with db.session() as s:
        row = s.execute(
            select(Account.id, Account.kind, Account.email)
            .join(AuthSession, AuthSession.account_id == Account.id)
            .where(AuthSession.token_hash == key, AuthSession.expires_at > func.now())
        ).first()
    if row is None:
        return None
    sessions_cache.put(key, row[0], row[1], row[2])
    return row[0], row[1], row[2]


def lookup_api_key(db: Database, key: str) -> tuple[uuid.UUID, str, str | None] | None:
    if not key.startswith(API_KEY_PREFIX) or len(key) > 100:
        return None
    digest = token_hash(key)
    with db.session() as s:
        row = s.execute(
            select(Account.id, Account.kind, Account.email, ApiKey.id, ApiKey.last_used_at)
            .join(ApiKey, ApiKey.account_id == Account.id)
            .where(ApiKey.key_hash == digest)
        ).first()
        if row is None:
            return None
        hour_ago = datetime.now(UTC) - timedelta(hours=1)
        if row[4] is None or row[4] < hour_ago:  # at most one write an hour per key
            s.execute(update(ApiKey).where(ApiKey.id == row[3]).values(last_used_at=func.now()))
    return row[0], row[1], row[2]


def optional_principal(request: Request) -> Principal | None:
    """The caller, or None. API keys win over cookies."""
    header = request.headers.get("authorization", "")
    if header:
        scheme, _, value = header.partition(" ")
        if scheme.lower() != "bearer" or not value.strip():
            raise ApiError(401, "bad_api_key", "This API key is not valid.")
        found = lookup_api_key(_db(request), value.strip())
        if found is None:
            raise ApiError(401, "bad_api_key", "This API key is not valid.")
        return Principal(found[0], found[1], found[2], "api_key")
    token = request.cookies.get(SESSION_COOKIE)
    if not token or len(token) > 100:
        return None
    found = lookup_session(_db(request), token)
    if found is None:
        return None
    return Principal(found[0], found[1], found[2], "cookie", session_token=token)


def check_csrf(request: Request, principal: Principal) -> None:
    if request.method in SAFE_METHODS or principal.via != "cookie":
        return
    sent = request.headers.get(CSRF_HEADER, "")
    expected = csrf_for(principal.session_token or "")
    if not sent or not hmac.compare_digest(sent, expected):
        raise ApiError(403, "csrf_failed", "Reload the page and try again.")


def require_principal(request: Request) -> Principal:
    _db(request)  # no database: 503, before anything else
    principal = optional_principal(request)
    if principal is None:
        raise ApiError(401, "not_signed_in", "Sign in or continue as a guest first.")
    check_csrf(request, principal)
    return principal


def require_user(request: Request) -> Principal:
    principal = require_principal(request)
    if principal.is_guest:
        raise ApiError(403, "guest_not_allowed", "Sign up to use this.")
    return principal


CurrentPrincipal = Annotated[Principal, Depends(require_principal)]
CurrentUser = Annotated[Principal, Depends(require_user)]


# --- database operations ------------------------------------------------------------------


def create_session(db: Database, account_id: uuid.UUID, lifetime_s: float) -> str:
    token = secrets.token_urlsafe(32)
    with db.session() as s:
        s.add(
            AuthSession(
                token_hash=token_hash(token),
                account_id=account_id,
                expires_at=datetime.now(UTC) + timedelta(seconds=lifetime_s),
            )
        )
    return token


def end_session(db: Database, token: str) -> None:
    key = token_hash(token)
    sessions_cache.drop(key)
    with db.session() as s:
        s.execute(delete(AuthSession).where(AuthSession.token_hash == key))


def end_all_sessions(db: Database, account_id: uuid.UUID) -> None:
    sessions_cache.drop_account(account_id)
    with db.session() as s:
        s.execute(delete(AuthSession).where(AuthSession.account_id == account_id))


def create_guest(db: Database) -> uuid.UUID:
    with db.session() as s:
        account = Account(kind=AccountKind.GUEST)
        s.add(account)
        s.flush()
        return account.id


def create_user(db: Database, email: str, password_hash: str) -> uuid.UUID:
    try:
        with db.session() as s:
            account = Account(kind=AccountKind.USER, email=email, password_hash=password_hash)
            s.add(account)
            s.flush()
            return account.id
    except IntegrityError:
        raise _email_taken() from None


def upgrade_guest(db: Database, guest_id: uuid.UUID, email: str, password_hash: str) -> bool:
    """Turn a guest into a user in place, so their checks stay theirs."""
    try:
        with db.session() as s:
            done = s.execute(
                update(Account)
                .where(Account.id == guest_id, Account.kind == AccountKind.GUEST)
                .values(kind=AccountKind.USER, email=email, password_hash=password_hash)
                .returning(Account.id)
            ).all()
    except IntegrityError:
        raise _email_taken() from None
    return bool(done)


def _email_taken() -> ApiError:
    return ApiError(409, "email_taken", "An account with this email already exists. Log in.")


def find_login(db: Database, email: str) -> tuple[uuid.UUID, str | None] | None:
    with db.session() as s:
        row = s.execute(
            select(Account.id, Account.password_hash).where(
                Account.email == email, Account.kind == AccountKind.USER
            )
        ).first()
    return (row[0], row[1]) if row else None


def merge_guest(db: Database, guest_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """A guest logged in to an existing account: their checks move to it."""
    if guest_id == user_id:
        return
    with db.session() as s:
        guest = s.get(Account, guest_id)
        if guest is None or guest.kind != AccountKind.GUEST:
            return
        s.execute(update(Scan).where(Scan.owner_id == guest_id).values(owner_id=user_id))
        s.execute(delete(Account).where(Account.id == guest_id))
    sessions_cache.drop_account(guest_id)


@dataclass
class AuthCleanup:
    sessions: int = 0
    guests: int = 0
    counters: int = 0


def cleanup(db: Database) -> AuthCleanup:
    """Expired sessions and counters, and guests with no session and no checks left."""
    report = AuthCleanup()
    with db.session() as s:
        report.sessions = len(
            s.execute(
                delete(AuthSession)
                .where(AuthSession.expires_at < func.now())
                .returning(AuthSession.id)
            ).all()
        )
    report.counters = limits.cleanup(db)
    with db.session() as s:
        has_session = select(AuthSession.id).where(AuthSession.account_id == Account.id).exists()
        has_scan = select(Scan.id).where(Scan.owner_id == Account.id).exists()
        report.guests = len(
            s.execute(
                delete(Account)
                .where(Account.kind == AccountKind.GUEST, ~has_session, ~has_scan)
                .returning(Account.id)
            ).all()
        )
    return report


# --- cookies --------------------------------------------------------------------------------


def set_login_cookies(
    response: Response, settings: AppSettings, token: str, lifetime_s: float
) -> None:
    common = {"max_age": int(lifetime_s), "path": "/", "secure": settings.cookie_secure}
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax", **common)  # type: ignore[arg-type]
    # Readable by the page, which sends it back in X-CSRF-Token.
    response.set_cookie(CSRF_COOKIE, csrf_for(token), httponly=False, samesite="strict", **common)  # type: ignore[arg-type]


def clear_login_cookies(response: Response, settings: AppSettings) -> None:
    for name in (SESSION_COOKIE, CSRF_COOKIE):
        response.delete_cookie(name, path="/", secure=settings.cookie_secure)


# --- routes -----------------------------------------------------------------------------------


class Credentials(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=1024)


class Me(BaseModel):
    kind: Literal["guest", "user"]
    email: str | None
    via: Literal["cookie", "api_key"]


class ApiKeyInfo(BaseModel):
    id: uuid.UUID
    name: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None


class NewApiKey(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class CreatedApiKey(ApiKeyInfo):
    key: str = Field(description="Shown once. Send it as `Authorization: Bearer <key>`.")


class ApiKeyList(BaseModel):
    keys: list[ApiKeyInfo]


router = APIRouter(prefix="/auth", tags=["auth"])


def _me(kind: str, email: str | None, via: Literal["cookie", "api_key"]) -> Me:
    return Me(kind="guest" if kind == AccountKind.GUEST else "user", email=email, via=via)


@router.get("/me", response_model=Me)
def me(principal: CurrentPrincipal) -> Me:
    """Who is signed in. 401 when nobody is."""
    return _me(principal.kind, principal.email, principal.via)


def _current_guest(request: Request) -> Principal | None:
    """A guest who is signing up or logging in (their checks come along)."""
    try:
        principal = optional_principal(request)
    except ApiError:
        return None
    if principal is None or not principal.is_guest or principal.via != "cookie":
        return None
    check_csrf(request, principal)
    return principal


@router.post("/guest", response_model=Me)
def continue_as_guest(request: Request, response: Response) -> Me:
    """Start a guest session: no email, no password. A signed-in caller stays as is."""
    db, settings = _db(request), _settings(request)
    current = optional_principal(request)
    if current is not None:
        return _me(current.kind, current.email, current.via)
    limits.hit(db, f"guest:ip:{limits.client_key(request)}", 3600, settings.guests_per_ip_hour)
    account_id = create_guest(db)
    token = create_session(db, account_id, settings.guest_session_s)
    set_login_cookies(response, settings, token, settings.guest_session_s)
    return _me(AccountKind.GUEST, None, "cookie")


@router.post("/signup", response_model=Me)
async def signup(request: Request, response: Response, body: Credentials) -> Me:
    """Create an account. A guest who signs up keeps their checks."""
    db, settings = _db(request), _settings(request)
    email = normalize_email(body.email)
    check_password(body.password, email)
    ip = limits.client_key(request)
    await run_in_threadpool(limits.hit, db, f"signup:ip:{ip}", 3600, settings.signups_per_ip_hour)
    guest = await run_in_threadpool(_current_guest, request)
    password_hash = await run_in_threadpool(hash_password, body.password)
    if guest is not None and await run_in_threadpool(
        upgrade_guest, db, guest.account_id, email, password_hash
    ):
        account_id = guest.account_id
        await run_in_threadpool(end_all_sessions, db, account_id)  # a new session id
    else:
        account_id = await run_in_threadpool(create_user, db, email, password_hash)
    token = await run_in_threadpool(create_session, db, account_id, settings.session_s)
    set_login_cookies(response, settings, token, settings.session_s)
    return _me(AccountKind.USER, email, "cookie")


@router.post("/login", response_model=Me)
async def login(request: Request, response: Response, body: Credentials) -> Me:
    """Log in. A wrong password and an unknown email get the same answer."""
    db, settings = _db(request), _settings(request)
    wrong = ApiError(401, "wrong_login", "The email or password is not right.")
    try:
        email = normalize_email(body.email)
    except ApiError:
        raise wrong from None
    ip = limits.client_key(request)
    await run_in_threadpool(limits.hit, db, f"login:ip:{ip}", 900, settings.logins_per_ip_15min)
    await run_in_threadpool(
        limits.hit,
        db,
        f"login:email:{limits.hidden(email)}",
        900,
        settings.logins_per_email_15min,
    )
    found = await run_in_threadpool(find_login, db, email)
    stored = found[1] if found else None
    if not await run_in_threadpool(verify_password, stored, body.password) or found is None:
        raise wrong
    guest = await run_in_threadpool(_current_guest, request)
    if guest is not None:
        await run_in_threadpool(merge_guest, db, guest.account_id, found[0])
    old = request.cookies.get(SESSION_COOKIE)
    if old:
        await run_in_threadpool(end_session, db, old)
    token = await run_in_threadpool(create_session, db, found[0], settings.session_s)
    set_login_cookies(response, settings, token, settings.session_s)
    return _me(AccountKind.USER, email, "cookie")


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response) -> Response:
    """End this session. A guest who logs out can no longer reach their checks."""
    settings = _settings(request)
    principal = optional_principal(request)
    if principal is not None and principal.via == "cookie" and principal.session_token:
        check_csrf(request, principal)
        end_session(_db(request), principal.session_token)
    out = Response(status_code=204)
    clear_login_cookies(out, settings)
    return out


def _key_info(key: ApiKey) -> ApiKeyInfo:
    return ApiKeyInfo(
        id=key.id,
        name=key.name,
        prefix=key.prefix,
        created_at=key.created_at,
        last_used_at=key.last_used_at,
    )


@router.get("/api-keys", response_model=ApiKeyList)
def list_api_keys(request: Request, user: CurrentUser) -> ApiKeyList:
    with _db(request).session() as s:
        keys = s.scalars(
            select(ApiKey).where(ApiKey.account_id == user.account_id).order_by(ApiKey.created_at)
        ).all()
        return ApiKeyList(keys=[_key_info(k) for k in keys])


@router.post("/api-keys", response_model=CreatedApiKey, status_code=201)
def create_api_key(request: Request, user: CurrentUser, body: NewApiKey) -> CreatedApiKey:
    """A key for other programs. It is shown only in this answer."""
    if user.via != "cookie":
        raise ApiError(403, "cookie_required", "Create API keys while signed in on the site.")
    settings = _settings(request)
    name = " ".join("".join(ch for ch in body.name if ch.isprintable()).split()) or "API key"
    key = API_KEY_PREFIX + secrets.token_urlsafe(32)
    with _db(request).session() as s:
        count = s.scalar(
            select(func.count()).select_from(ApiKey).where(ApiKey.account_id == user.account_id)
        )
        if (count or 0) >= settings.max_api_keys:
            raise ApiError(409, "too_many_keys", "Delete an API key before making another.")
        row = ApiKey(
            account_id=user.account_id,
            name=name[:60],
            prefix=key[: len(API_KEY_PREFIX) + 6],
            key_hash=token_hash(key),
        )
        s.add(row)
        s.flush()
        s.refresh(row)
        return CreatedApiKey(**_key_info(row).model_dump(), key=key)


@router.delete("/api-keys/{key_id}", status_code=204)
def delete_api_key(
    request: Request, user: CurrentUser, key_id: Annotated[uuid.UUID, PathParam()]
) -> Response:
    with _db(request).session() as s:
        done = s.execute(
            delete(ApiKey)
            .where(ApiKey.id == key_id, ApiKey.account_id == user.account_id)
            .returning(ApiKey.id)
        ).all()
    if not done:
        raise ApiError(404, "key_not_found", "This API key does not exist.")
    return Response(status_code=204)
