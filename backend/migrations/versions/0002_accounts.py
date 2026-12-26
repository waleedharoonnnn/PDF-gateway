"""Accounts, login sessions, API keys, rate-limit counters, and an owner per scan.

Scans from before this revision keep no owner: nobody can see them, and they are
deleted with the normal 30-day cleanup.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _now() -> sa.sql.elements.TextClause:
    return sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("email", sa.String(254), nullable=True, unique=True),
        sa.Column("password_hash", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_now(), nullable=False),
        sa.CheckConstraint("kind IN ('guest', 'user')", name="accounts_kind_valid"),
        sa.CheckConstraint(
            "kind = 'guest' OR (email IS NOT NULL AND password_hash IS NOT NULL)",
            name="accounts_user_has_login",
        ),
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("sessions_account_idx", "sessions", ["account_id"])
    op.create_index("sessions_expires_idx", "sessions", ["expires_at"])
    op.create_table(
        "api_keys",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("prefix", sa.String(16), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_now(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("api_keys_account_idx", "api_keys", ["account_id"])
    op.create_table(
        "rate_counters",
        sa.Column("key", sa.String(128), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key", "window_start", name="rate_counters_pkey"),
    )
    op.create_index("rate_counters_expires_idx", "rate_counters", ["expires_at"])
    # ALTER TABLE does not go through the schema map, so name the schema (the one the
    # version table is in: GATEWAY_DB_SCHEMA, or a test schema).
    schema = op.get_context().version_table_schema
    op.add_column("scans", sa.Column("owner_id", sa.Uuid(), nullable=True), schema=schema)
    op.create_foreign_key(
        "scans_owner_id_fkey",
        "scans",
        "accounts",
        ["owner_id"],
        ["id"],
        ondelete="CASCADE",
        source_schema=schema,
        referent_schema=schema,
    )
    op.create_index("scans_owner_created_idx", "scans", ["owner_id", "created_at"])


def downgrade() -> None:
    schema = op.get_context().version_table_schema
    op.drop_index("scans_owner_created_idx", table_name="scans")
    op.drop_constraint("scans_owner_id_fkey", "scans", schema=schema)
    op.drop_column("scans", "owner_id", schema=schema)
    op.drop_index("rate_counters_expires_idx", table_name="rate_counters")
    op.drop_table("rate_counters")
    op.drop_index("api_keys_account_idx", table_name="api_keys")
    op.drop_table("api_keys")
    op.drop_index("sessions_expires_idx", table_name="sessions")
    op.drop_index("sessions_account_idx", table_name="sessions")
    op.drop_table("sessions")
    op.drop_table("accounts")
