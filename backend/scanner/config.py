"""Scanner settings, read from environment variables (prefix ``GATEWAY_``) or a .env file."""

import os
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
    # Linux: the worker takes its own network access away first (scanner/netblock.py).
    # Other systems have no such filter and run without it. Off only for debugging.
    worker_block_network: bool = True
    # Path to tesseract. When unset: PATH, then the standard install folder (see ocr.py).
    # An explicit path that does not work is an error; there is no silent fallback.
    tesseract_cmd: str | None = None

    # OCR (batch 3; see docs/verdicts.md)
    ocr_lang: str = Field(default="eng", pattern=r"^[A-Za-z0-9_]+(\+[A-Za-z0-9_]+)*$")
    ocr_psm: int = Field(default=3, ge=0, le=13)
    ocr_timeout_s: float = Field(default=60.0, gt=0)  # per page
    # Memory limit for each Tesseract process (its CPU limit is ``ocr_timeout_s``). Applied
    # whenever ``worker_limits_required`` is set, like the parsing worker's limits.
    ocr_memory_mb: int = Field(default=1024, ge=64)
    # Parallel OCR processes. None: CPU cores minus one, between 1 and 4.
    ocr_workers: int | None = Field(default=None, ge=1, le=16)
    ocr_cache_entries: int = Field(default=256, ge=0)  # pages kept in memory; 0 disables
    # Average word confidence (0-100) below which a page needs review.
    ocr_min_page_conf: float = Field(default=75.0, ge=0, le=100)
    # A word of at most two characters, read with a confidence below this, is treated as
    # OCR noise (signatures, lines, textures), unless it is a number or a protected word.
    ocr_noise_max_conf: float = Field(default=60.0, ge=0, le=100)
    # Second OCR reading at another resolution (gap 1; see docs/verdicts.md for the choice).
    # A meaningful difference between the two readings needs review.
    ocr_second_dpi: int = Field(default=300, ge=50, le=600)
    # OCR words (also text inside images) that a person may miss:
    # word box height in points below this is too small to read,
    ocr_min_word_height_pt: float = Field(default=3.0, gt=0)
    # and WCAG contrast between the word's ink and its background below this is too faint.
    ocr_word_min_contrast: float = Field(default=1.5, ge=1)
    # Gap 1 extension: every image is also read at its stored resolution. Images smaller
    # than this many pixels on each side (icons, bullets) are skipped,
    image_ocr_min_side_px: int = Field(default=32, ge=1)
    # and an image with more pixels than this is scaled down to it before OCR (never
    # skipped). Images above ``max_page_pixels`` are not decoded and need review.
    max_image_ocr_pixels: int = Field(default=12_000_000, ge=10_000)
    # Gap 2: a page with no file text and no OCR words is blank only when at most this
    # share of its pixels is ink; otherwise it may hold text OCR could not read.
    blank_max_ink_fraction: float = Field(default=0.001, ge=0, le=1)

    # Comparison
    # Changed words this similar (0-1) are OCR noise, unless a protected word changed.
    ocr_noise_min_similarity: float = Field(default=0.8, ge=0, le=1)
    # Score (0-100) for a file line to be matched to an OCR line.
    line_match_min_score: float = Field(default=50.0, ge=0, le=100)
    # Words per page and side above which a page is not compared (it then needs review).
    max_compare_tokens: int = Field(default=5000, ge=10)

    # Static check thresholds (batch 2; see docs/static-checks.md).
    # Effective font size in points below which text counts as tiny.
    tiny_text_pt: float = Field(default=4.0, gt=0)
    # Share of a text box outside the crop box that counts as off-page.
    offpage_min_fraction: float = Field(default=0.5, gt=0, le=1)
    # WCAG contrast ratio between text color and the rendered background (1 = identical).
    min_contrast_ratio: float = Field(default=1.5, ge=1)
    # A pixel is "ink" when a color channel differs from the box background by this much.
    ink_delta: int = Field(default=48, ge=1, le=255)
    # Share of ink pixels in a text box below which nothing visible was drawn there.
    min_ink_fraction: float = Field(default=0.01, ge=0, lt=1)
    # Fill opacity (0-1) at or below which text counts as transparent.
    transparent_max_alpha: float = Field(default=0.1, ge=0, lt=1)
    # A later shape covers text when it is at least this opaque and covers this share.
    cover_min_alpha: float = Field(default=0.9, gt=0, le=1)
    cover_min_fraction: float = Field(default=0.9, gt=0, le=1)
    # Image share of the page above which invisible text is treated as a scan's OCR layer.
    ocr_layer_min_image_fraction: float = Field(default=0.8, gt=0, le=1)

    @property
    def max_file_bytes(self) -> int:
        return int(self.max_file_mb * 1024 * 1024)

    @property
    def effective_ocr_workers(self) -> int:
        if self.ocr_workers is not None:
            return self.ocr_workers
        return max(1, min(4, (os.cpu_count() or 2) - 1))

    def total_timeout_s(self, pages: int) -> float:
        """Total time limit: grows with page count so normal long files are not cut off."""
        return self.base_timeout_s + self.page_timeout_s * max(pages, 1)


@lru_cache
def get_settings() -> ScannerSettings:
    return ScannerSettings()
