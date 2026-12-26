"""Security headers, docs, CORS, client addresses and the request limit (batch 7).
These need no database."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import AppSettings
from app.limits import client_ip
from app.main import create_app
from scanner.config import ScannerSettings


def _client(**update: Any) -> TestClient:
    settings = AppSettings(_env_file=None).model_copy(  # type: ignore[call-arg]
        update={"database_url": None, **update}
    )
    return TestClient(create_app(settings, ScannerSettings(_env_file=None)))  # type: ignore[call-arg]


def test_every_answer_has_security_headers() -> None:
    client = _client(hsts=True)
    for response in (client.get("/health"), client.get("/nope"), client.get("/scans")):
        h = response.headers
        assert h["x-content-type-options"] == "nosniff"
        assert h["x-frame-options"] == "DENY"
        assert h["referrer-policy"] == "no-referrer"
        assert h["cross-origin-resource-policy"] == "same-origin"
        assert "default-src 'none'" in h["content-security-policy"]
        assert "frame-ancestors 'none'" in h["content-security-policy"]
        assert h["cache-control"] == "no-store"
        assert h["strict-transport-security"].startswith("max-age=")


def test_hsts_only_when_turned_on() -> None:
    assert "strict-transport-security" not in _client().get("/health").headers


def test_docs_can_be_turned_off() -> None:
    off = _client(api_docs=False)
    assert off.get("/docs").status_code == 404
    assert off.get("/openapi.json").status_code == 404
    on = _client()
    assert on.get("/docs").status_code == 200
    assert "script-src" in on.get("/docs").headers["content-security-policy"]


def test_no_cors_unless_configured() -> None:
    headers = {"origin": "https://other.example", "access-control-request-method": "POST"}
    plain = _client().options("/scans", headers=headers)
    assert "access-control-allow-origin" not in plain.headers
    allowed = _client(cors_origins=["https://app.example"]).options(
        "/scans", headers={**headers, "origin": "https://app.example"}
    )
    assert allowed.headers["access-control-allow-origin"] == "https://app.example"
    assert allowed.headers["access-control-allow-credentials"] == "true"


def test_foreign_origin_is_refused_before_anything_runs() -> None:
    response = _client().post("/auth/guest", headers={"origin": "https://evil.example"})
    assert response.status_code == 403 and response.json()["error"]["code"] == "bad_origin"
    assert response.headers["x-frame-options"] == "DENY"


def test_requests_per_minute_are_limited() -> None:
    client = _client(requests_per_minute=10)
    codes = [client.get("/limits").status_code for _ in range(12)]
    assert codes[:10] == [200] * 10 and codes[10:] == [429, 429]
    assert client.get("/health").status_code == 200  # monitors are never limited


def _scope(peer: str, forwarded: str | None = None) -> dict[str, Any]:
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    return {"client": (peer, 1234), "headers": headers}


@pytest.mark.parametrize(
    ("proxies", "peer", "forwarded", "expected"),
    [
        ([], "1.2.3.4", "9.9.9.9", "1.2.3.4"),  # no trusted proxy: the header is ignored
        (["10.0.0.0/8"], "1.2.3.4", "9.9.9.9", "1.2.3.4"),  # not from the proxy
        (["10.0.0.0/8"], "10.0.0.5", "9.9.9.9", "9.9.9.9"),
        # A client cannot hide behind a forged first hop: the nearest untrusted one counts.
        (["10.0.0.0/8"], "10.0.0.5", "6.6.6.6, 9.9.9.9", "9.9.9.9"),
        (["10.0.0.0/8"], "10.0.0.5", "9.9.9.9, 10.0.0.7", "9.9.9.9"),
        (["*"], "76.0.0.1", "8.8.8.8", "8.8.8.8"),
        (["*"], "76.0.0.1", "not-an-ip", "76.0.0.1"),
    ],
)
def test_client_address(proxies: list[str], peer: str, forwarded: str, expected: str) -> None:
    settings = AppSettings(_env_file=None, trusted_proxies=proxies)  # type: ignore[call-arg]
    assert client_ip(_scope(peer, forwarded), settings) == expected  # type: ignore[arg-type]
