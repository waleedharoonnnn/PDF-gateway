"""Structured logs (batch 8): one JSON object per line, with allowlisted fields only.

A scan is logged as one ``scan finished`` event with its id, duration and verdict. Fields
outside ``FIELDS`` are dropped, so a careless ``extra=`` cannot leak a file name or
document text. Exceptions are logged as their type and frames, never their message
(messages can quote file names or document text; see ``app.errors.log_exception``).

``GATEWAY_LOG_FORMAT=json`` on servers (the Docker image sets it), ``text`` on the laptop.
"""

from __future__ import annotations

import json
import logging
import sys
import traceback
from datetime import UTC, datetime
from typing import Any

# The only extra fields a log line may carry.
FIELDS = (
    "scan_id",
    "duration_s",
    "verdict",
    "failure",
    "error_type",
    "count",
    "sessions",
    "guests",
    "counters",
    "files_deleted",
    "scans_deleted",
)
_LOGGERS = ("app", "scanner")
_HANDLER_NAME = "gateway"


def fields_of(record: logging.LogRecord) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name in FIELDS:
        value = record.__dict__.get(name)
        if value is None:
            continue
        if isinstance(value, float):
            value = round(value, 2)
        elif not isinstance(value, (int, bool)):
            value = str(value)
        out[name] = value
    return out


def trace_of(exc: BaseException) -> str:
    """The exception's type and frames, never its message."""
    return type(exc).__name__ + "\n" + "".join(traceback.format_tb(exc.__traceback__))


def _frames(record: logging.LogRecord) -> str | None:
    # Set by app.errors.log_exception. ``exc_info`` is never used: other handlers would
    # print the exception's message.
    trace = record.__dict__.get("trace")
    return trace if isinstance(trace, str) else None


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": record.getMessage(),
            **fields_of(record),
        }
        frames = _frames(record)
        if frames:
            line["exception"] = frames
        return json.dumps(line, ensure_ascii=False)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        parts = [
            datetime.fromtimestamp(record.created).strftime("%H:%M:%S"),
            record.levelname,
            record.name,
            record.getMessage(),
        ]
        parts += [f"{k}={v}" for k, v in fields_of(record).items()]
        text = " ".join(parts)
        frames = _frames(record)
        return text + "\n" + frames if frames else text


def configure(log_format: str, level: str) -> None:
    """Send the app's and scanner's logs to stdout. Safe to call more than once."""
    formatter: logging.Formatter = JsonFormatter() if log_format == "json" else TextFormatter()
    for name in _LOGGERS:
        logger = logging.getLogger(name)
        logger.setLevel(level)
        for handler in list(logger.handlers):
            if handler.get_name() == _HANDLER_NAME:
                logger.removeHandler(handler)
        handler = logging.StreamHandler(sys.stdout)
        handler.set_name(_HANDLER_NAME)
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    if log_format == "json":
        # Uvicorn's own messages (startup, errors) in the same shape. Access logs stay off
        # in the Docker image (--no-access-log): they hold client addresses and paths.
        for name in ("uvicorn", "uvicorn.error"):
            for handler in logging.getLogger(name).handlers:
                handler.setFormatter(formatter)
