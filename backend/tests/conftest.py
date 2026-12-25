from __future__ import annotations

from pathlib import Path

import pytest

from scanner.config import ScannerSettings

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
ATTACKS = FIXTURES / "attacks"
GENERATED = FIXTURES / "generated"


@pytest.fixture
def settings() -> ScannerSettings:
    return ScannerSettings(_env_file=None)  # type: ignore[call-arg]
