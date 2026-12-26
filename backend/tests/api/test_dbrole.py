"""The app's least-privilege role can use rows, never change tables (batch 8, app/dbrole.py).

Makes a throwaway NOLOGIN role, applies the grants to the test schema, acts as that role
and drops it again."""

from __future__ import annotations

import secrets
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import ProgrammingError

from app.config import AppSettings
from app.db import make_engine
from app.dbrole import grant_statements

TABLES = ("accounts", "sessions", "api_keys", "rate_counters", "scans")


@pytest.fixture
def owner(db_settings: AppSettings) -> Iterator[Engine]:
    engine = make_engine(db_settings, direct=True)
    yield engine
    engine.dispose()


@pytest.fixture
def role(owner: Engine, db_settings: AppSettings) -> Iterator[str]:
    name = f"test_app_{secrets.token_hex(6)}"
    with owner.begin() as c:
        c.execute(text(f'CREATE ROLE "{name}" NOLOGIN'))
        c.execute(text(f'GRANT "{name}" TO CURRENT_USER'))  # so the test can SET ROLE
        for statement in grant_statements(name, db_settings.db_schema):
            c.execute(text(statement))
    yield name
    with owner.begin() as c:
        c.execute(text(f'DROP OWNED BY "{name}"'))
        c.execute(text(f'DROP ROLE "{name}"'))


def as_role(c: Connection, role: str) -> None:
    c.execute(text(f'SET LOCAL ROLE "{role}"'))


def refused(owner: Engine, role: str, sql: str) -> bool:
    """True when Postgres refuses ``sql`` for lack of privilege (SQLSTATE 42501)."""
    with owner.connect() as c:
        tx = c.begin()
        try:
            as_role(c, role)
            c.execute(text(sql))
        except ProgrammingError as exc:
            return "42501" in str(exc.orig)
        finally:
            tx.rollback()
        return False


def test_names_are_checked() -> None:
    with pytest.raises(ValueError):
        grant_statements('x"; DROP TABLE scans; --', "public")


# The SQL below is built from the validated test schema name and fixed table names.


def test_app_role_can_use_every_row(owner: Engine, role: str, db_settings: AppSettings) -> None:
    schema = db_settings.db_schema
    with owner.connect() as c, c.begin():
        as_role(c, role)
        for table in TABLES:
            c.execute(text(f'SELECT count(*) FROM "{schema}"."{table}"'))  # noqa: S608
            for right in ("INSERT", "UPDATE", "DELETE"):
                allowed = c.execute(
                    text("SELECT has_table_privilege(:t, :p)"),
                    {"t": f"{schema}.{table}", "p": right},
                ).scalar_one()
                assert allowed, f"{right} on {table}"
        c.execute(text(f'DELETE FROM "{schema}"."rate_counters" WHERE false'))  # noqa: S608
        c.execute(text(f'SELECT version_num FROM "{schema}"."alembic_version"'))  # noqa: S608


@pytest.mark.parametrize(
    "sql",
    [
        'DROP TABLE "{s}"."scans"',
        'TRUNCATE "{s}"."accounts"',
        'ALTER TABLE "{s}"."scans" ADD COLUMN x int',
        'CREATE TABLE "{s}"."planted" (x int)',
        'DELETE FROM "{s}"."alembic_version"',
        'UPDATE "{s}"."alembic_version" SET version_num = \'x\'',
    ],
)
def test_app_role_cannot_change_tables(
    owner: Engine, role: str, db_settings: AppSettings, sql: str
) -> None:
    assert refused(owner, role, sql.format(s=db_settings.db_schema))


def test_tables_from_later_migrations_get_the_same_rights(
    owner: Engine, role: str, db_settings: AppSettings
) -> None:
    schema = db_settings.db_schema
    with owner.begin() as c:
        c.execute(text(f'CREATE TABLE "{schema}"."later" (x int)'))
    try:
        with owner.connect() as c, c.begin():
            as_role(c, role)
            c.execute(text(f'INSERT INTO "{schema}"."later" VALUES (1)'))  # noqa: S608
            c.execute(text(f'DELETE FROM "{schema}"."later"'))  # noqa: S608
        assert refused(owner, role, f'DROP TABLE "{schema}"."later"')
    finally:
        with owner.begin() as c:
            c.execute(text(f'DROP TABLE "{schema}"."later"'))
