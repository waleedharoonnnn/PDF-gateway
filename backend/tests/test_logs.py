"""Structured logs carry allowlisted fields only (batch 8, app/logs.py)."""

from __future__ import annotations

import io
import json
import logging
import uuid

import pytest

from app import logs
from app.errors import log_exception


def record(msg: str = "scan finished", **extra: object) -> logging.LogRecord:
    rec = logging.LogRecord("app", logging.INFO, __file__, 1, msg, None, None)
    rec.__dict__.update(extra)
    return rec


def test_json_line_has_scan_id_duration_and_verdict() -> None:
    scan_id = uuid.uuid4()
    line = json.loads(
        logs.JsonFormatter().format(
            record(scan_id=scan_id, duration_s=12.3456, verdict="needs_review")
        )
    )
    assert line["event"] == "scan finished"
    assert line["scan_id"] == str(scan_id)
    assert line["duration_s"] == 12.35
    assert line["verdict"] == "needs_review"
    assert set(line) == {"time", "level", "logger", "event", "scan_id", "duration_s", "verdict"}


@pytest.mark.parametrize("formatter", [logs.JsonFormatter(), logs.TextFormatter()])
def test_fields_outside_the_allowlist_are_dropped(formatter: logging.Formatter) -> None:
    out = formatter.format(record(file_name="SECRET.pdf", text="hidden words", verdict="passed"))
    assert "SECRET" not in out and "hidden words" not in out
    assert "passed" in out


MARKER = "QUOKKA" + "9931"  # built at runtime: tracebacks quote source lines


def raise_with_message() -> None:
    message = "document says " + MARKER
    raise ValueError(message)


def test_exceptions_are_logged_without_their_message(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.ERROR)
    try:
        raise_with_message()
    except ValueError as exc:
        log_exception("scan failed", exc)
    (rec,) = caplog.records
    for formatter in (logs.JsonFormatter(), logs.TextFormatter()):
        out = formatter.format(rec)
        assert MARKER not in out
        assert "ValueError" in out and "raise_with_message" in out
    assert MARKER not in caplog.text


def test_configure_writes_json_to_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    buffer = io.StringIO()
    monkeypatch.setattr("sys.stdout", buffer)
    logs.configure("json", "INFO")
    logs.configure("json", "INFO")  # twice: still one handler
    try:
        logging.getLogger("app").info("scan finished", extra={"verdict": "blocked"})
        lines = buffer.getvalue().splitlines()
        assert len(lines) == 1
        assert json.loads(lines[0])["verdict"] == "blocked"
    finally:
        logs.configure("text", "INFO")
