"""Security headers, the Origin check and CORS (batch 7).

- Every response gets headers that stop it being framed, sniffed or cached by shared
  caches, and a Content-Security-Policy that lets an API response run nothing
  (the interactive /docs page, when turned on, gets its own looser policy).
- A browser request that changes something (not GET, HEAD or OPTIONS) must come from
  the app's own origin or one in ``GATEWAY_ALLOWED_ORIGINS``. SameSite cookies and the
  CSRF token already stop cross-site requests; this is a second, independent check, and
  it also covers the routes that create a session (login, sign-up, guest).
- CORS is off unless ``GATEWAY_CORS_ORIGINS`` names the sites allowed to call the API.
"""

from __future__ import annotations

import json

from fastapi import FastAPI
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import AppSettings
from app.errors import error_body

API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
DOCS_CSP = (
    "default-src 'none'; script-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
    "style-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; img-src 'self' data: "
    "https://fastapi.tiangolo.com; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
)
DOCS_PATHS = ("/docs", "/redoc")
UNSAFE = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class SecurityHeaders:
    def __init__(self, app: ASGIApp, settings: AppSettings) -> None:
        self.app = app
        self.settings = settings
        # Page images are loaded by <img>; from another site only when CORS is on.
        self.corp = b"cross-origin" if settings.cors_origins else b"same-origin"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        docs = scope["path"].startswith(DOCS_PATHS)

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("x-content-type-options", "nosniff")
                headers.setdefault("x-frame-options", "DENY")
                headers.setdefault("referrer-policy", "no-referrer")
                headers.setdefault("cross-origin-opener-policy", "same-origin")
                headers.setdefault("cross-origin-resource-policy", self.corp.decode())
                headers.setdefault(
                    "permissions-policy", "camera=(), microphone=(), geolocation=(), payment=()"
                )
                headers.setdefault("content-security-policy", DOCS_CSP if docs else API_CSP)
                # Reports hold document text: never kept by shared caches.
                headers.setdefault("cache-control", "no-store")
                if self.settings.hsts:
                    headers.setdefault(
                        "strict-transport-security", "max-age=31536000; includeSubDomains"
                    )
            await send(message)

        await self.app(scope, receive, with_headers)


def _own_origins(scope: Scope) -> set[str]:
    headers = Headers(scope=scope)
    host = headers.get("host", "")
    scheme = scope.get("scheme", "http")
    return {f"{scheme}://{host}"} if host else set()


class OriginCheck:
    def __init__(self, app: ASGIApp, settings: AppSettings) -> None:
        self.app = app
        self.allowed = {o.rstrip("/") for o in [*settings.allowed_origins, *settings.cors_origins]}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in UNSAFE:
            origin = Headers(scope=scope).get("origin")
            # Browsers send Origin on every cross-site POST. Programs (API keys) may not.
            if origin is not None and origin not in self.allowed | _own_origins(scope):
                body = json.dumps(
                    error_body("bad_origin", "This request came from another site.")
                ).encode()
                await send(
                    {
                        "type": "http.response.start",
                        "status": 403,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode()),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


def install(app: FastAPI, settings: AppSettings) -> None:
    """Order matters: the last one added runs first."""
    app.add_middleware(OriginCheck, settings=settings)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "DELETE"],
            allow_headers=["content-type", "x-csrf-token", "authorization"],
            max_age=600,
        )
    app.add_middleware(SecurityHeaders, settings=settings)
