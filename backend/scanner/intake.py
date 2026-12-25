"""Intake: cheap byte checks before any parsing, then opening the file with all three parsers.

``check_bytes`` runs in the calling process and never parses the file.
``open_documents`` parses it and must only run inside the sandbox worker.
"""

from __future__ import annotations

import contextlib
import io
from dataclasses import dataclass
from typing import TYPE_CHECKING

from scanner.config import ScannerSettings
from scanner.errors import IntakeError, RejectCode

if TYPE_CHECKING:
    import pdfplumber.pdf
    import pypdf
    import pypdfium2

PDF_MAGIC = b"%PDF-"


def check_bytes(data: bytes, settings: ScannerSettings) -> None:
    if len(data) > settings.max_file_bytes:
        raise IntakeError(
            RejectCode.TOO_LARGE, f"The file is larger than {settings.max_file_mb:g} MB."
        )
    # Strict: the header must be at offset 0. Readers that accept a header later in the
    # file make polyglot files (for example a PDF that is also an HTML page) possible.
    if not data.startswith(PDF_MAGIC):
        raise IntakeError(RejectCode.NOT_PDF, "The file is not a PDF.")


@dataclass
class OpenDocuments:
    pdfium: pypdfium2.PdfDocument
    pypdf: pypdf.PdfReader
    plumber: pdfplumber.pdf.PDF
    page_count: int

    def close(self) -> None:
        for close in (self.plumber.close, self.pdfium.close):
            with contextlib.suppress(Exception):  # closing must never hide the real result
                close()


def open_documents(data: bytes, settings: ScannerSettings) -> OpenDocuments:
    import pdfplumber
    import pypdf
    import pypdfium2 as pdfium

    try:
        doc = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        if exc.err_code == pdfium.raw.FPDF_ERR_PASSWORD:
            raise IntakeError(RejectCode.ENCRYPTED, "The file is password protected.") from None
        raise IntakeError(RejectCode.CORRUPTED, "The file is damaged and cannot be read.") from None

    try:
        reader = pypdf.PdfReader(io.BytesIO(data), strict=False)
        encrypted = reader.is_encrypted
    except Exception:
        doc.close()
        raise IntakeError(RejectCode.CORRUPTED, "The file is damaged and cannot be read.") from None
    if encrypted:
        # Includes owner-password-only files that open without a password: their
        # restrictions mean the file was not meant to be freely read, and we fail closed.
        doc.close()
        raise IntakeError(RejectCode.ENCRYPTED, "The file is encrypted.")

    count = len(doc)
    if count == 0:
        doc.close()
        raise IntakeError(RejectCode.CORRUPTED, "The file has no pages.")
    if count > settings.max_pages:
        doc.close()
        raise IntakeError(
            RejectCode.TOO_MANY_PAGES, f"The file has more than {settings.max_pages} pages."
        )

    try:
        plumber = pdfplumber.open(io.BytesIO(data))
        plumber_count = len(plumber.pages)
        pypdf_count = len(reader.pages)
    except Exception:
        doc.close()
        raise IntakeError(RejectCode.CORRUPTED, "The file is damaged and cannot be read.") from None
    if not count == plumber_count == pypdf_count:
        # Parsers seeing different pages is itself a sign of a malformed or crafted file.
        plumber.close()
        doc.close()
        raise IntakeError(RejectCode.CORRUPTED, "PDF readers disagree on the number of pages.")
    return OpenDocuments(pdfium=doc, pypdf=reader, plumber=plumber, page_count=count)
