"""Scanner settings, read from environment variables (prefix ``GATEWAY_``) or a .env file."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ScannerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="GATEWAY_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    max_file_mb: float = Field(default=10.0, gt=0)
    max_pages: int = Field(default=30, gt=0)
    render_dpi: int = Field(default=200, ge=50, le=600)
    # A4 at 200 DPI is about 3.9 million pixels; this stops huge page sizes using all memory.
    max_page_pixels: int = Field(default=40_000_000, gt=0)
    page_timeout_s: float = Field(default=20.0, gt=0)
    base_timeout_s: float = Field(default=15.0, gt=0)
    # Limits for the parsing worker process (see scanner/limits.py). The CPU limit is a
    # backstop behind the wall-clock limits above; it covers the whole worker run.
    worker_memory_mb: int = Field(default=1024, ge=64)
    worker_cpu_seconds: int = Field(default=120, ge=1)
    # Refuse to parse when limits cannot be applied (always true in production).
    worker_limits_required: bool = True
    tesseract_cmd: str | None = None

    @property
    def max_file_bytes(self) -> int:
        return int(self.max_file_mb * 1024 * 1024)

    def total_timeout_s(self, pages: int) -> float:
        """Total time limit: grows with page count so normal long files are not cut off."""
        return self.base_timeout_s + self.page_timeout_s * max(pages, 1)


@lru_cache
def get_settings() -> ScannerSettings:
    return ScannerSettings()
