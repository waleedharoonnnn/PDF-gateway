"""Alembic environment. Uses the direct (non-pooled) Neon URL when it is set.

Tables are written without a schema; the connection's ``schema_translate_map`` puts them
in ``GATEWAY_DB_SCHEMA``, and the version table goes there too. Tests pass their own
connection (``config.attributes["connection"]``) to migrate a throwaway schema.
"""

from __future__ import annotations

from alembic import context
from sqlalchemy.engine import Connection

from app.config import AppSettings
from app.db import make_engine
from app.models import Base

config = context.config
target_metadata = Base.metadata


def _run(connection: Connection, schema: str) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        version_table_schema=schema,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    given: Connection | None = config.attributes.get("connection")
    if given is not None:
        schema = config.attributes.get("schema", "public")
        _run(given, schema)
        return
    settings = AppSettings()
    engine = make_engine(settings, direct=True)
    try:
        with engine.connect() as connection:
            _run(connection, settings.db_schema)
    finally:
        engine.dispose()


if context.is_offline_mode():
    raise SystemExit("Offline SQL generation is not supported; run against a database.")
run_migrations_online()
