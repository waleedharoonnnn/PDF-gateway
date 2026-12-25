"""The frontend's copy of the OpenAPI schema must match the API.

The frontend generates its types from ``frontend/src/api/openapi.json``. If this fails,
run ``npm run api:types`` in frontend/ and commit both generated files.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.openapi import main, render

SNAPSHOT = Path(__file__).resolve().parents[2] / "frontend" / "src" / "api" / "openapi.json"


def test_frontend_schema_is_current() -> None:
    assert SNAPSHOT.exists(), "frontend/src/api/openapi.json is missing: run npm run api:types"
    assert SNAPSHOT.read_text(encoding="utf-8") == render(), (
        "The API changed: run `npm run api:types` in frontend/"
    )


def test_schema_has_the_routes_the_ui_uses() -> None:
    paths = json.loads(render())["paths"]
    for path in (
        "/limits",
        "/scans",
        "/scans/sample",
        "/scans/{scan_id}",
        "/scans/{scan_id}/pages/{n}",
        "/scans/{scan_id}/pages/{n}/text",
    ):
        assert path in paths


def test_main_writes_the_schema(tmp_path: Path) -> None:
    out = tmp_path / "openapi.json"
    assert main([str(out)]) == 0
    assert out.read_text(encoding="utf-8") == render()


def test_main_needs_one_argument(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 2
    assert "usage" in capsys.readouterr().err
