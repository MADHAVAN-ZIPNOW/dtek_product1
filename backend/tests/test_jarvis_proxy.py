"""The forwarder that lets Jarvis run inside the Meetings Agent window."""
import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes import jarvis_proxy


def make_client(handler):
    app = FastAPI()
    app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app.include_router(jarvis_proxy.router)
    return TestClient(app)


def test_forwards_path_query_body_and_owner_key_but_not_the_meetings_cookie(monkeypatch):
    monkeypatch.setenv("JARVIS_URL", "http://jarvis.test:8010")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(url=str(request.url), method=request.method, body=request.content, headers=dict(request.headers))
        return httpx.Response(201, json={"ok": True}, headers={"Set-Cookie": "x=1", "X-Custom": "yes"})

    res = make_client(handler).post(
        "/api/jarvis/memory/items?limit=5", json={"text": "hello"},
        headers={"X-Owner-Key": "k" * 20, "Cookie": "pr_session=secret", "Origin": "http://localhost:5181"},
    )
    assert res.status_code == 201 and res.json() == {"ok": True}
    assert seen["url"] == "http://jarvis.test:8010/api/jarvis/memory/items?limit=5"
    assert seen["method"] == "POST" and b"hello" in seen["body"]
    assert seen["headers"]["x-owner-key"] == "k" * 20
    assert "cookie" not in seen["headers"] and "origin" not in seen["headers"]  # the Meetings sign-in never reaches Jarvis
    assert "set-cookie" not in res.headers and res.headers["x-custom"] == "yes"


def test_passes_jarvis_errors_through_unchanged():
    res = make_client(lambda r: httpx.Response(401, json={"detail": "That owner key was not accepted."})).get("/api/jarvis/memory/items")
    assert res.status_code == 401 and res.json()["detail"].startswith("That owner key")


def test_says_so_clearly_when_jarvis_is_not_running():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    res = make_client(handler).get("/api/jarvis/health")
    assert res.status_code == 503 and "Jarvis is not running" in res.json()["detail"]
