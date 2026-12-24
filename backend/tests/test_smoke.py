from fastapi.testclient import TestClient

from app.main import app
from scanner.config import ScannerSettings


def test_health() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_settings_defaults() -> None:
    settings = ScannerSettings(_env_file=None)
    assert settings.max_pages == 30
    assert settings.max_file_bytes == 10 * 1024 * 1024
    assert settings.render_dpi == 200


def test_total_timeout_grows_with_pages() -> None:
    settings = ScannerSettings(_env_file=None)
    assert settings.total_timeout_s(30) > settings.total_timeout_s(1)


def test_settings_from_env(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("GATEWAY_MAX_PAGES", "4")
    assert ScannerSettings(_env_file=None).max_pages == 4
