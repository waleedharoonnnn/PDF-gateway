"""A least-privilege database role for the app (batch 8; docs/security.md item 12).

The app only reads and writes rows. It connects as a role that can do exactly that, so
a bug or an injection in the app cannot drop or change a table. Migrations keep using the
owner role, through ``DATABASE_URL_DIRECT``.

1. Make the role in the Neon console (Roles, New role, for example ``gateway_app``) and
   copy its password.
2. From backend/, with the owner's ``DATABASE_URL_DIRECT`` in .env:
   ``uv run python -m app.dbrole gateway_app`` (add ``--dry-run`` to only print the SQL).
3. Set ``DATABASE_URL`` (the pooled URL) to use ``gateway_app`` and its password. Keep
   ``DATABASE_URL_DIRECT`` on the owner for migrations.

Tables made by later migrations get the same rights automatically (default privileges
of the role that runs the migrations). Run it again any time; it is idempotent.
"""

from __future__ import annotations

import argparse
import re
import sys

from sqlalchemy import text

from app.config import AppSettings
from app.db import make_engine

_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def grant_statements(role: str, schema: str) -> list[str]:
    for name in (role, schema):
        if not _NAME.match(name):
            raise ValueError("role and schema must be plain lowercase names")
    s, r = f'"{schema}"', f'"{role}"'
    return [
        # Nobody but the owner may create objects in the schema.
        f"REVOKE CREATE ON SCHEMA {s} FROM PUBLIC",
        f"REVOKE ALL ON SCHEMA {s} FROM {r}",
        f"GRANT USAGE ON SCHEMA {s} TO {r}",
        f"REVOKE ALL ON ALL TABLES IN SCHEMA {s} FROM {r}",
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {s} TO {r}",
        f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {s} TO {r}",
        # Alembic's bookkeeping is the migrations' business only.
        f"REVOKE INSERT, UPDATE, DELETE ON {s}.alembic_version FROM {r}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA {s} "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {r}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA {s} GRANT USAGE, SELECT ON SEQUENCES TO {r}",
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.dbrole", description=__doc__)
    parser.add_argument("role", help="the app's role, made in the Neon console first")
    parser.add_argument("--dry-run", action="store_true", help="print the SQL, change nothing")
    args = parser.parse_args(argv)
    settings = AppSettings()
    statements = grant_statements(args.role, settings.db_schema)
    if args.dry_run:
        print(";\n".join(statements) + ";")
        return 0
    engine = make_engine(settings, direct=True)
    try:
        with engine.begin() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": args.role}
            ).first()
            if exists is None:
                print("error: make the role in the Neon console first", file=sys.stderr)
                return 1
            for statement in statements:
                connection.execute(text(statement))
    finally:
        engine.dispose()
    print(f"granted row access in schema {settings.db_schema} to {args.role}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
