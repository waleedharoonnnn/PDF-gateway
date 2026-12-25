import json
from pathlib import Path

import pytest

from scanner.cli import main
from tests.conftest import ATTACKS, GENERATED


def test_inspect_prints_three_extractions(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["inspect", str(ATTACKS / "actualtext.pdf")]) == 0
    out = capsys.readouterr().out
    for name in ("pypdfium2", "pdfplumber", "pypdf"):
        assert f"--- {name}" in out
    assert "900.00 USD" in out and "100.00 USD" in out


def test_inspect_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["inspect", "--json", str(GENERATED / "clean_12_pages.pdf")]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["page_count"] == 12
    assert len(data["pages"]) == 12


def test_save_pages(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "pages"
    assert (
        main(["inspect", str(GENERATED / "clean_rotated_cropped.pdf"), "--save-pages", str(out)])
        == 0
    )
    assert sorted(p.name for p in out.iterdir()) == [f"page-00{i}.png" for i in range(1, 5)]


def test_rejected_file_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "x.pdf"
    bad.write_bytes(b"not a pdf")
    assert main(["inspect", str(bad)]) == 2
    assert "not_pdf" in capsys.readouterr().err


def test_missing_file_exits_2(tmp_path: Path) -> None:
    assert main(["inspect", str(tmp_path / "missing.pdf")]) == 2
