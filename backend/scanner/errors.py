"""Reasons a file is rejected. Messages are fixed text and never contain document content."""

from enum import StrEnum


class RejectCode(StrEnum):
    NOT_PDF = "not_pdf"
    TOO_LARGE = "too_large"
    TOO_MANY_PAGES = "too_many_pages"
    ENCRYPTED = "encrypted"
    CORRUPTED = "corrupted"
    PAGE_TOO_LARGE = "page_too_large"
    RENDER_FAILED = "render_failed"
    TIMEOUT = "timeout"
    MEMORY_LIMIT = "memory_limit"
    CPU_LIMIT = "cpu_limit"
    WORKER_CRASHED = "worker_crashed"
    OCR_UNAVAILABLE = "ocr_unavailable"
    OCR_TIMEOUT = "ocr_timeout"
    OCR_FAILED = "ocr_failed"
    INTERNAL_ERROR = "internal_error"


class IntakeError(Exception):
    """The file cannot be scanned safely. Always maps to a BLOCKED verdict, never to a pass."""

    def __init__(self, code: RejectCode, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message

    def __reduce__(self) -> tuple[type, tuple[RejectCode, str]]:
        # Keep the code and message intact when sent back from the worker process.
        return (type(self), (self.code, self.message))
