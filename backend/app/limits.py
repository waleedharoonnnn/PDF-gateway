"""Rate limits and the daily check limit (batch 7).

Two layers:

- ``RequestLimit``: every request, per client address, counted in this process's memory.
  Cheap; it stops floods. On Vercel every function instance counts on its own.
- ``hit``: a counter in Postgres per key and fixed time window, shared by every process.
  Used where it matters: logins, sign-ups, guest sessions, and every new check
  (per address, per account per day, and for the whole site per day). The site-wide
  daily limit keeps the free plans (Neon, Vercel, Blob) from being used up, which would
  cut the service off for a month (docs/project-context.md section 12).

Counter keys never hold an email or an address in clear text: both are hashed.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import threading
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func
from sqlalchemy.dialects.postgresql import insert
from starlette.requests import Request
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import AppSettings
from app.db import Database
from app.errors import ApiError, error_body
from app.models import RateCounter

TOO_MANY = "Too many requests. Wait a few minutes and try again."
DAY_S = 86400


def hidden(value: str) -> str:
    """A stable, non-reversible name for an email or address inside a counter key."""
    return hashlib.sha256(("pdf-gateway|" + value).encode()).hexdigest()[:32]


def window_start(now: datetime, window_s: int) -> datetime:
    epoch = int(now.timestamp())
    return datetime.fromtimestamp(epoch - epoch % window_s, UTC)


def count(db: Database, key: str, window_s: int) -> int:
    """Add one to ``key`` in the current window and return the new count."""
    now = datetime.now(UTC)
    start = window_start(now, window_s)
    values = insert(RateCounter).values(
        key=key, window_start=start, count=1, expires_at=start + timedelta(seconds=window_s)
    )
    stmt = values.on_conflict_do_update(
        constraint="rate_counters_pkey", set_={"count": RateCounter.count + 1}
    ).returning(RateCounter.count)
    with db.session() as s:
        return int(s.execute(stmt).scalar_one())


def hit(
    db: Database,
    key: str,
    window_s: int,
    limit: int,
    code: str = "too_many_requests",
    message: str = TOO_MANY,
) -> None:
    """Count one use of ``key``; 429 once more than ``limit`` were counted in the window."""
    if count(db, key, window_s) > limit:
        raise ApiError(429, code, message)


def cleanup(db: Database) -> int:
    with db.session() as s:
        return len(
            s.execute(
                delete(RateCounter)
                .where(RateCounter.expires_at < func.now())
                .returning(RateCounter.key)
            ).all()
        )


# --- the client's address ------------------------------------------------------------------


def _networks(values: list[str]) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network] | None:
    """None means "trust any proxy" (["*"])."""
    if "*" in values:
        return None
    return [ipaddress.ip_network(v, strict=False) for v in values]


def _is_trusted(
    address: str, networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] | None
) -> bool:
    if networks is None:
        return True
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip in n for n in networks)


def client_ip(scope: Scope, settings: AppSettings) -> str:
    """The client's address. A forwarded header is used only when the connection comes
    from a trusted proxy, and then the nearest address no trusted proxy added."""
    client = scope.get("client")
    peer = client[0] if client else "unknown"
    if not settings.trusted_proxies:
        return peer
    networks = _networks(settings.trusted_proxies)
    if not _is_trusted(peer, networks):
        return peer
    name = settings.forwarded_header.encode()
    values = [v.decode("latin-1") for k, v in scope.get("headers", []) if k == name]
    hops = [h.strip() for v in values for h in v.split(",") if h.strip()]
    for hop in reversed(hops):
        if networks is None:
            return _valid_ip(hop) or peer  # behind one trusted proxy: its view of the client
        if not _is_trusted(hop, networks):
            return _valid_ip(hop) or peer
    return peer


def _valid_ip(value: str) -> str | None:
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def client_key(request: Request) -> str:
    """The client's address, hashed, for counter keys."""
    settings: AppSettings = request.app.state.settings
    return hidden(client_ip(request.scope, settings))


# --- every request, in memory --------------------------------------------------------------


class _Windows:
    """Fixed one-minute windows per key, in memory."""

    def __init__(self, max_keys: int = 50_000) -> None:
        self.max_keys = max_keys
        self._counts: dict[str, int] = {}
        self._minute = 0
        self._lock = threading.Lock()

    def add(self, key: str) -> int:
        minute = int(time.time() // 60)
        with self._lock:
            if minute != self._minute or len(self._counts) >= self.max_keys:
                self._counts.clear()
                self._minute = minute
            self._counts[key] = self._counts.get(key, 0) + 1
            return self._counts[key]


class RequestLimit:
    """Pure ASGI middleware: at most ``requests_per_minute`` per client address."""

    def __init__(self, app: ASGIApp, settings: AppSettings) -> None:
        self.app = app
        self.settings = settings
        self.windows = _Windows()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] == "/health":
            await self.app(scope, receive, send)
            return
        ip = client_ip(scope, self.settings)
        if self.windows.add(ip) > self.settings.requests_per_minute:
            body = json.dumps(error_body("too_many_requests", TOO_MANY)).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 429,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode()),
                        (b"retry-after", b"60"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)


# --- new checks -------------------------------------------------------------------------------

DAILY_SITE = "Today's checks are used up. Try again tomorrow."
DAILY_ACCOUNT = "You have used today's checks. Try again tomorrow."


def check_scan_allowed(
    db: Database, settings: AppSettings, account_key: str, is_guest: bool, ip_key: str
) -> None:
    """Count a new check against every limit. The site-wide count goes last, so a check
    refused for another reason does not use up everyone's allowance."""
    hit(db, f"scan:ip:{ip_key}", 3600, settings.scans_per_ip_hour)
    daily = settings.daily_scans_per_guest if is_guest else settings.daily_scans_per_user
    hit(db, f"scan:day:{account_key}", DAY_S, daily, "daily_limit_account", DAILY_ACCOUNT)
    hit(db, "scan:day:site", DAY_S, settings.daily_scan_limit, "daily_limit", DAILY_SITE)
