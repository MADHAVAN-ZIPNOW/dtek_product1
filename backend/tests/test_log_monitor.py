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


def test_live_feed_requests_have_status_and_time_and_no_query():
    m = log_monitor.LogMonitor()
    m.record_request("GET", "/api/app/calls?token=abc", 200, 12.4)
    m.record_request("POST", "/api/app/calls", 500, 80)
    m.record_request("GET", "/api/health", 200, 1)  # not listed
    m.record_request("GET", "/x", 200, 5, 2048, "116.73.151.9, 10.0.0.1", "Mozilla/5.0 Chrome/120")
    assert m.snapshot()["lines"][0]["who"] == "116.73.151.x · Chrome" and m.snapshot()["lines"][0]["size"] == 2048
    first = m.snapshot()
    assert [(x["status"], x["ms"], x["level"]) for x in first["lines"]][1:] == [(500, 80, "ERROR"), (200, 12, "INFO")]
    assert "abc" not in str(first) and first["requests"]["server_errors"] == 1 and first["requests"]["total"] == 3
    assert m.snapshot(hide_requests=True)["lines"] == []
    assert m.snapshot(since=first["now"])["lines"] == []
    assert first["topics"][-1]["lines"] == 0  # a request line is not counted as a "call" log line


def test_security_headers_and_no_public_api_map():
    from app.main import create_app
    c = TestClient(create_app())
    r = c.get("/api/health")
    assert r.headers["strict-transport-security"].startswith("max-age=") and r.headers["x-frame-options"] == "SAMEORIGIN"
    assert r.headers["referrer-policy"] and "microphone=(self)" in r.headers["permissions-policy"]
    assert c.get("/openapi.json").headers.get("content-type", "").startswith("application/json") is False
