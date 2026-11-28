import pytest

from app.config import get_settings


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("AZURE_TENANT_ID", "tenant-123")
    monkeypatch.setenv("AZURE_CLIENT_ID", "client-123")
    monkeypatch.setenv("AZURE_CLIENT_SECRET", "secret-123")
    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:5173")
    monkeypatch.setenv("DATABASE_URL", "")  # tests never touch a real database (a developer's .env may set one)
    monkeypatch.setenv("CALL_DIR", str(tmp_path / "calls"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
