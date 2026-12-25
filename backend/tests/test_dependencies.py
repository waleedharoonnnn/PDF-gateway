"""Banned and minimum-version dependencies (see docs/project-context.md section 6).

pdfplumber pins pdfminer.six 20260107, which has unfixed denial-of-service bugs
(CVE-2026-148942, CVE-2026-152864). Vulnerability databases do not link those CVEs to
the PyPI package, so pip-audit alone would not catch them: this test does.
"""

import importlib.metadata as md
import importlib.util
import re
from pathlib import Path

import pytest

BANNED = ("pdfplumber", "pdfminer.six", "pdfminer-six", "pymupdf", "fitz")
LOCK = Path(__file__).resolve().parents[1] / "uv.lock"


@pytest.mark.parametrize("name", BANNED)
def test_banned_package_not_installed(name: str) -> None:
    with pytest.raises(md.PackageNotFoundError):
        md.distribution(name)


@pytest.mark.parametrize("module", ["pdfplumber", "pdfminer", "fitz", "pymupdf"])
def test_banned_module_not_importable(module: str) -> None:
    assert importlib.util.find_spec(module) is None


def test_banned_packages_not_in_lock_file() -> None:
    names = set(re.findall(r'^name = "([^"]+)"', LOCK.read_text(encoding="utf-8"), re.M))
    assert names, "could not read package names from uv.lock"
    assert not {n.lower().replace("_", "-") for n in names} & {b.replace(".", "-") for b in BANNED}


def test_pypdf_is_7_2_or_newer() -> None:
    # CVE-2026-150312: memory exhaustion through crafted CMaps, fixed in 7.2.0.
    major, minor = (int(p) for p in md.version("pypdf").split(".")[:2])
    assert (major, minor) >= (7, 2)
