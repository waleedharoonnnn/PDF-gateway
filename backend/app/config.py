"""App settings (batch 5), read from environment variables or backend/.env.

App settings use the ``GATEWAY_`` prefix like the scanner's. The database URLs and the
Blob token keep the names their providers use: ``DATABASE_URL``, ``DATABASE_URL_DIRECT``
and ``BLOB_READ_WRITE_TOKEN``. See docs/project-context.md section 12.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class StorageBackend(StrEnum):
    LOCAL = "local"  # the laptop or a server with a disk
    VERCEL_BLOB = "vercel_blob"  # a private Vercel Blob store


class RunnerMode(StrEnum):
    BACKGROUND = "background"  # a worker thread in this process (laptop or server)
    INLINE = "inline"  # inside the upload request (Vercel functions)


class LogFormat(StrEnum):
    TEXT = "text"  # readable lines, for the laptop
    JSON = "json"  # one JSON object per line, for servers and log collectors


class DbPool(StrEnum):
    NULL = "null"  # open a connection per use: nothing keeps Neon awake between scans
    QUEUE = "queue"  # keep a few connections open (a local Postgres, or a busy server)


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="GATEWAY_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Database. The pooled ("-pooler") URL is for the app, the direct URL for Alembic.
    database_url: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("DATABASE_URL", "GATEWAY_DATABASE_URL")
    )
    database_url_direct: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("DATABASE_URL_DIRECT", "GATEWAY_DATABASE_URL_DIRECT"),
    )
    # Postgres schema for the app's tables. Tests use a throwaway schema.
    db_schema: str = Field(default="public", pattern=r"^[a-z_][a-z0-9_]{0,62}$")
    db_pool: DbPool = DbPool.NULL

    # Files: page images and the file's words, kept for ``file_retention_hours``.
    storage_backend: StorageBackend = StorageBackend.LOCAL
    # Local disk only. Relative paths are relative to the folder the app starts in.
    storage_dir: Path = Path("data/files")
    blob_token: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("BLOB_READ_WRITE_TOKEN", "GATEWAY_BLOB_TOKEN"),
    )
    # Pathname prefix inside the Blob store, so one store can hold several apps.
    blob_prefix: str = Field(default="pdf-gateway", pattern=r"^[a-z0-9][a-z0-9-]{0,40}$")
    file_retention_hours: float = Field(default=24.0, gt=0)
    # Scan records (verdict, findings, safe text) are deleted after this many days.
    scan_retention_days: float = Field(default=30.0, gt=0)
    # Page images are stored at most this wide (pixels), as compressed PNG.
    page_image_max_width: int = Field(default=1200, ge=200, le=4000)

    # Scan runner.
    runner: RunnerMode = RunnerMode.BACKGROUND
    max_concurrent_scans: int = Field(default=1, ge=1, le=8)  # background mode
    max_queued_scans: int = Field(default=4, ge=0, le=100)  # waiting behind the running ones
    # A scan that is checking but has not saved progress for this long has stopped (for
    # example a Vercel function that hit its time limit). It is then shown as failed.
    scan_stale_after_s: float = Field(default=300.0, ge=30)
    # While a scan runs, its record is touched this often even when no page finishes.
    heartbeat_s: float = Field(default=60.0, ge=1)

    recent_scans_limit: int = Field(default=20, ge=1, le=100)

    # --- Batch 8: logs (app/logs.py). Only allowlisted fields are ever written.
    log_format: LogFormat = LogFormat.TEXT
    log_level: str = Field(default="INFO", pattern=r"^(DEBUG|INFO|WARNING|ERROR)$")

    # --- Batch 7: accounts and sessions ----------------------------------------------
    # Cookies are Secure (sent over HTTPS only; browsers also allow them on
    # http://127.0.0.1 and localhost). Turn off only for a plain-HTTP test host.
    cookie_secure: bool = True
    session_days: float = Field(default=30.0, gt=0)
    guest_session_days: float = Field(default=7.0, gt=0)
    # Browser origins allowed to send requests that change something (checked against
    # the Origin header, on top of the CSRF token). The app's own origin is always
    # allowed. The defaults are the Vite dev server.
    allowed_origins: list[str] = Field(default=["http://127.0.0.1:5173", "http://localhost:5173"])
    # Origins that may call the API from another site (CORS, with cookies). Empty: the
    # frontend reaches the API on its own origin (Vite proxy, or a Vercel rewrite).
    cors_origins: list[str] = Field(default=[])
    # Proxies whose forwarded-address header is trusted, as IPs or networks ("10.0.0.0/8"),
    # or ["*"] when the app is only reachable through one (Vercel). Empty: the address
    # of the connection is the client's.
    trusted_proxies: list[str] = Field(default=[])
    forwarded_header: str = Field(default="x-forwarded-for", pattern=r"^[a-z0-9-]{1,40}$")
    # /docs and /openapi.json. Turn off on the public site.
    api_docs: bool = True
    # Strict-Transport-Security. Turn on when the site is served over HTTPS.
    hsts: bool = False
    max_api_keys: int = Field(default=10, ge=0, le=100)

    # --- Batch 7: limits ---------------------------------------------------------------
    # Every request, per client address and process (cheap, in memory).
    requests_per_minute: int = Field(default=600, ge=10)
    # Counted in the database, so they hold across processes and restarts.
    logins_per_ip_15min: int = Field(default=20, ge=1)
    logins_per_email_15min: int = Field(default=8, ge=1)
    signups_per_ip_hour: int = Field(default=5, ge=1)
    guests_per_ip_hour: int = Field(default=20, ge=1)
    scans_per_ip_hour: int = Field(default=20, ge=1)
    daily_scans_per_guest: int = Field(default=5, ge=1)
    daily_scans_per_user: int = Field(default=25, ge=1)
    # All checks by everyone in one day (UTC). Set it below the free plans' allowances
    # (docs/project-context.md section 12): on Vercel Hobby with Blob, about 12.
    daily_scan_limit: int = Field(default=100, ge=1)

    @model_validator(mode="after")
    def _heartbeat_before_stale(self) -> AppSettings:
        if self.heartbeat_s * 2 > self.scan_stale_after_s:
            raise ValueError("GATEWAY_HEARTBEAT_S must be at most half of SCAN_STALE_AFTER_S")
        return self

    @property
    def session_s(self) -> float:
        return self.session_days * 86400

    @property
    def guest_session_s(self) -> float:
        return self.guest_session_days * 86400

    @property
    def file_retention_s(self) -> float:
        return self.file_retention_hours * 3600

    @property
    def scan_retention_s(self) -> float:
        return self.scan_retention_days * 86400


@lru_cache
def get_app_settings() -> AppSettings:
    return AppSettings()
