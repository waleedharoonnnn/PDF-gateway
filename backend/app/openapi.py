"""Write the API's OpenAPI schema, for the frontend's generated types.

Run in backend/: ``uv run python -m app.openapi ../frontend/src/api/openapi.json``
(``npm run api:types`` in frontend/ does this and then regenerates ``schema.ts``).
Building the schema never touches the database.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from app.config import AppSettings
from app.main import create_app


def schema() -> dict[str, Any]:
    # No database URL: the schema does not depend on settings, and nothing connects.
    return create_app(AppSettings(database_url=None)).openapi()


def render() -> str:
    return json.dumps(schema(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: python -m app.openapi OUTPUT.json", file=sys.stderr)
        return 2
    Path(argv[0]).write_text(render(), encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
