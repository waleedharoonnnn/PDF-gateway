"""Postgres through SQLAlchemy and pg8000 (BSD licensed; psycopg is LGPL).

Neon URLs look like ``postgresql://user:pw@host/db?sslmode=require&channel_binding=require``.
pg8000 does not read libpq's ``sslmode``, so it is turned into an SSL context here:
TLS with certificate checks unless the URL says ``sslmode=disable`` (a local Postgres).

By default every use opens a new connection and closes it (``NullPool``), so nothing
holds a connection open and Neon's compute can sleep between scans. With the pooled
Neon URL, PgBouncer does the pooling.
"""

from __future__ import annotations

import ssl
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.config import AppSettings, DbPool

_LIBPQ_ONLY = ("sslmode", "channel_binding", "sslrootcert", "sslcert", "sslkey")


class DatabaseNotConfigured(RuntimeError):
    pass


def prepare_url(raw: str) -> tuple[URL, dict[str, Any]]:
    """Return the SQLAlchemy URL for pg8000 and its ``connect_args``."""
    url = make_url(raw)
    if url.get_backend_name() not in ("postgresql", "postgres"):
        raise ValueError("DATABASE_URL must be a PostgreSQL URL")
    sslmode = str(url.query.get("sslmode", "require"))
    url = url.set(drivername="postgresql+pg8000").difference_update_query(_LIBPQ_ONLY)
    connect_args: dict[str, Any] = {"timeout": 30}
    if sslmode != "disable":
        connect_args["ssl_context"] = ssl.create_default_context()
    return url, connect_args


def make_engine(settings: AppSettings, direct: bool = False) -> Engine:
    secret = (settings.database_url_direct if direct else None) or settings.database_url
    if secret is None:
        raise DatabaseNotConfigured("DATABASE_URL is not set")
    url, connect_args = prepare_url(secret.get_secret_value())
    pool: dict[str, Any] = (
        {"poolclass": NullPool}
        if settings.db_pool == DbPool.NULL
        else {"pool_size": 2, "max_overflow": 2, "pool_pre_ping": True, "pool_recycle": 240}
    )
    engine = create_engine(
        url,
        connect_args=connect_args,
        # SQL parameters hold file names and document text: never put them in errors/logs.
        hide_parameters=True,
        **pool,
    )
    # Tables are defined without a schema; this puts them in the configured one.
    return engine.execution_options(schema_translate_map={None: settings.db_schema})


class Database:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._sessions = sessionmaker(engine, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        with self._sessions() as session, session.begin():
            yield session

    def dispose(self) -> None:
        self.engine.dispose()
