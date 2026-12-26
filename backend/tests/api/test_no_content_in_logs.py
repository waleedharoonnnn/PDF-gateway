"""Nothing from a document, and no login details, ever reaches the logs (batch 7).

A full check through the API (sign-up, upload, report, page text, a broken file and a
wrong login), with every logger at DEBUG: the file name, the document's words, the email
and the password must not appear anywhere in what was logged."""

from __future__ import annotations

import logging

import pytest

from tests.api.conftest import AppFactory
from tests.pdfgen import Page, build_pdf

MARKERS = ("SECRETNAME7741", "MARKERWORD", "QUOKKA9931", "logtest@example.com", "hunter2-pass")


@pytest.mark.tesseract
def test_logs_hold_no_document_text_or_login_details(
    make_client: AppFactory, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    client = make_client(runner="inline", account=False)
    signup = client.post(
        "/auth/signup", json={"email": "logtest@example.com", "password": "hunter2-pass"}
    )
    assert signup.status_code == 200
    client.headers["x-csrf-token"] = client.cookies.get("gw_csrf") or ""

    pdf = build_pdf([Page.text_lines(["MARKERWORD QUOKKA9931", "Total 100"])])
    done = client.post("/scans", files={"file": ("SECRETNAME7741.pdf", pdf, "application/pdf")})
    assert done.status_code == 200 and done.json()["status"] == "done"
    scan_id = done.json()["id"]
    assert client.get(f"/scans/{scan_id}/pages/1/text").status_code == 200
    broken = client.post(
        "/scans", files={"file": ("SECRETNAME7741-b.pdf", b"%PDF-1.7 MARKERWORD", "x/y")}
    )
    assert broken.json()["verdict"] == "blocked"
    other = make_client(account=False)
    other.post("/auth/login", json={"email": "logtest@example.com", "password": "MARKERWORD!"})

    logged = caplog.text
    for marker in MARKERS:
        assert marker not in logged, f"{marker} was logged"
    # One structured line per scan: its id, duration and verdict (batch 8).
    finished = [r for r in caplog.records if r.getMessage() == "scan finished"]
    by_id = {str(r.__dict__["scan_id"]): r for r in finished}
    assert by_id[scan_id].__dict__["verdict"] in ("passed", "needs_review")
    assert by_id[scan_id].__dict__["duration_s"] > 0
    assert "blocked" in {r.__dict__["verdict"] for r in finished}
