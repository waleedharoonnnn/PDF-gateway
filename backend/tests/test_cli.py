import json
from pathlib import Path

import pytest

from scanner.cli import main
from tests.conftest import ATTACKS, GENERATED


def test_inspect_prints_both_extractions(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["inspect", str(ATTACKS / "actualtext.pdf")]) == 0
    out = capsys.readouterr().out
    for name in ("pypdfium2", "pypdf"):
        assert f"--- {name}" in out
    assert "900.00 USD" in out and "100.00 USD" in out


def test_inspect_prints_static_checks(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["inspect", str(ATTACKS / "invisible_text.pdf")]) == 0
    out = capsys.readouterr().out
    assert "--- static checks (1 signal(s), 0 error(s))" in out
    assert "[medium] invisible_text" in out and "render_mode=3" in out


def test_inspect_json_includes_findings(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["inspect", "--json", str(ATTACKS / "font_mapping.pdf")]) == 0
    page = json.loads(capsys.readouterr().out)["pages"][0]
    assert [f["type"] for f in page["static_findings"]] == ["font_map_mismatch"]
    assert page["check_errors"] == []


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


@pytest.mark.tesseract
def test_scan_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["scan", str(GENERATED / "clean_single.pdf")]) == 0
    out = capsys.readouterr().out
    assert out.startswith("PASSED") and "safe text" in out
    assert main(["scan", str(ATTACKS / "invisible_text.pdf")]) == 3
    out = capsys.readouterr().out
    assert out.startswith("NEEDS REVIEW") and "The file has text that is not on the page" in out
    bad = tmp_path / "x.pdf"
    bad.write_bytes(b"not a pdf")
    assert main(["scan", str(bad)]) == 2
    assert capsys.readouterr().out.startswith("BLOCKED")


@pytest.mark.tesseract
def test_scan_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["scan", "--json", str(ATTACKS / "actualtext.pdf")]) == 3
    data = json.loads(capsys.readouterr().out)
    assert data["verdict"] == "needs_review"
    titles = [f["title"] for f in data["findings"]]
    assert "A number changes from 100.00 to 900.00" in titles
    assert "A hidden label changes the number from 100.00 to 900.00" in titles
    assert data["safe_text"][0]["page"] == 1
