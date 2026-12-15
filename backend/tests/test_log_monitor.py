import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import get_settings
from app.routes import app_routes
from app.services.app_users import UserStore
from app.services.rate_limit import RateLimiter
from app.services.storage import FileStorage

from app.services import log_monitor


def test_monitor_masks_private_text_and_counts():
    m = log_monitor.LogMonitor()
    log = logging.getLogger("test.monitor")
    log.addHandler(m)
    log.setLevel(logging.INFO)
    log.warning("Candidate sheet: call 1 | sent=False | answer for +91 98765 43210 and a@b.com key gsk_abcdefghijkl123")
    log.error("boom")
    log.info("fine")
    snap = m.snapshot()
    text = " ".join(x["msg"] for x in snap["lines"])
    assert "98765" not in text and "a@b.com" not in text and "abcdefghijkl123" not in text
    assert snap["last_24h"] == {"ERROR": 1, "WARNING": 1, "INFO": 1}
    assert [t for t in snap["topics"] if t["name"] == "WeCare4U sheet"][0]["problems"] == 1
    assert [x["level"] for x in m.snapshot(level="ERROR")["lines"]] == ["ERROR"]
    assert len(m.snapshot(search="fine")["lines"]) == 1
    log.removeHandler(m)



@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(app_routes, "_limiter", RateLimiter(max_requests=1000, window_seconds=60))
    app = FastAPI()
    app.state.users = UserStore(FileStorage(tmp_path), "secret")
    app.include_router(app_routes.router)
    app.include_router(app_routes.public)
    app.dependency_overrides[get_settings] = lambda: type("S", (), {"admin_users": ("boss@x.com",)})()
    return TestClient(app)


def _up(client, email):
    t = client.post("/api/app/signup", json={"name": "Test User", "email": email, "password": "longenough1"}).json()["token"]
    return {"Authorization": f"Bearer {t}"}


def test_only_the_owner_reads_the_logs_and_the_page_is_public(client):
    assert client.get("/api/app/admin/logs").status_code == 401
    assert client.get("/api/app/admin/logs", headers=_up(client, "user@x.com")).status_code == 403
    ok = client.get("/api/app/admin/logs?level=ERROR", headers=_up(client, "boss@x.com"))
    assert ok.status_code == 200 and "last_24h" in ok.json()
    page = client.get("/monitor")
    assert page.status_code == 200 and "Owner sign-in" in page.text and page.headers["x-frame-options"] == "DENY"
