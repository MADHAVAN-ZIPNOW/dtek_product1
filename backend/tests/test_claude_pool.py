import asyncio
import os

import httpx

from app.services import claude_pool


class Usage:
    def __init__(self):
        self.rec = []

    def record_event(self, ev):
        self.rec.append(ev)


def test_follows_team_pulse_account_forwards_calls_and_reports_a_limit(monkeypatch):
    monkeypatch.setattr(claude_pool, "KEY", "k" * 30)
    monkeypatch.setattr(claude_pool, "BASE", "http://tp.test")
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    seen = []

    def handler(req: httpx.Request):
        seen.append((req.method, req.url.path, req.headers.get("x-app-key")))
        if req.url.path == "/api/pool/usage":
            return httpx.Response(204)
        lim = req.url.path == "/api/pool/limit"
        return httpx.Response(200, json={"label": "Mon" if lim else "Abi", "token": "tok-mon" if lim else "tok-abi"})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            pool = claude_pool.ClaudePool(http)
            u = Usage()
            pool.start(u)
            pool.start(u)  # a second start must not wrap twice
            await asyncio.sleep(0.05)
            assert os.environ["CLAUDE_CODE_OAUTH_TOKEN"] == "tok-abi" and pool.label == "Abi"
            u.record_event({"ok": False, "input": 5, "output": 0, "error": "Claude usage limit reached"})
            await asyncio.sleep(0.1)
            assert os.environ["CLAUDE_CODE_OAUTH_TOKEN"] == "tok-mon"
            await pool.stop()
            return u

    u = asyncio.run(go())
    assert len(u.rec) == 1
    paths = [p for _, p, _ in seen]
    assert paths.count("/api/pool/usage") == 1 and "/api/pool/limit" in paths and all(k == "k" * 30 for _, _, k in seen)
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)


def test_does_nothing_without_a_key(monkeypatch):
    monkeypatch.setattr(claude_pool, "KEY", "")

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))) as http:
            pool = claude_pool.ClaudePool(http)
            assert await pool.refresh() == "" and await pool.limit_hit() == ""
            await pool.report({"ok": True})

    asyncio.run(go())
