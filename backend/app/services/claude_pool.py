"""claude_pool.py - for TalkWise (Python 3.10+, needs httpx, which the app already uses). Drop it in backend/app/services/.

Follows the shared Claude account that Team Pulse rotates (so TalkWise does not rotate on its own) and reports each Claude call to Team Pulse,
where Claude Monitor > Apps shows TalkWise's percentage.

Env on the TalkWise server:
  POOL_APP_KEY  = the "talkwise" key (Team-Pulse\\.env, line POOL_KEY_TALKWISE). Server only, never in an app or web page.
  TEAMPULSE_URL = https://team-pulse-0ai1.onrender.com   (default)
Set SHARED_CLAUDE_TOKENS to empty on TalkWise so it does not run its own second rotation. If Team Pulse is unreachable the previous token stays in use.

Startup (lifespan), once:   pool = ClaudePool(app.state.http); pool.start(app.state.claude_usage)
"""
from __future__ import annotations

import asyncio
import logging
import os
import re

import httpx

log = logging.getLogger("claude_pool")
BASE = os.getenv("TEAMPULSE_URL", "https://team-pulse-0ai1.onrender.com").rstrip("/")
KEY = os.getenv("POOL_APP_KEY", "")
EVERY = 60  # seconds between looks at which account is in use
LIMIT_RE = re.compile(r"usage limit|rate.?limit|limit reached|\b429\b|overloaded", re.I)


class ClaudePool:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self.http = http
        self.label = ""
        self._task: asyncio.Task | None = None

    def _headers(self) -> dict[str, str]:
        return {"X-App-Key": KEY}

    def _use(self, data: dict) -> None:
        token = data.get("token") or ""
        if token:
            # Every Claude process the app starts inherits this variable, so one assignment covers all features.
            os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = token
            self.label = data.get("label") or ""

    async def refresh(self) -> str:
        """Ask Team Pulse which account is in use now and switch to it. Returns its name ('' when unreachable or none set)."""
        if not KEY:
            return ""
        try:
            res = await self.http.get(f"{BASE}/api/pool/token", headers=self._headers(), timeout=15)
            res.raise_for_status()
            self._use(res.json())
        except Exception as exc:  # noqa: BLE001 - keep working on the previous account
            log.warning("Team Pulse not reachable (%s); keeping %s", type(exc).__name__, self.label or "the current account")
        return self.label

    async def limit_hit(self) -> str:
        """The account answered 'usage limit': Team Pulse moves everyone to the account with most room; use that one."""
        if not KEY:
            return ""
        try:
            res = await self.http.post(f"{BASE}/api/pool/limit", params={"label": self.label}, headers=self._headers(), timeout=60)
            res.raise_for_status()
            self._use(res.json())
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not report the limit (%s)", type(exc).__name__)
        return self.label

    async def report(self, ev: dict) -> None:
        """One finished call: {ok, input, output, cost, latency, model, error} (same dict ClaudeUsage.record_event gets). Never raises."""
        if not KEY:
            return
        body = {
            "ok": bool(ev.get("ok", True)), "input": max(0, int(ev.get("input", 0))), "output": max(0, int(ev.get("output", 0))),
            "cost": float(ev.get("cost", 0.0)), "latency": float(ev.get("latency", 0.0)), "model": str(ev.get("model") or "")[:80],
            "error": str(ev.get("error") or "")[:280], "label": self.label,
        }
        try:
            await self.http.post(f"{BASE}/api/pool/usage", json=body, headers=self._headers(), timeout=15)
        except Exception:  # noqa: BLE001 - usage numbers are nice to have, never worth failing a request
            pass

    def start(self, usage=None) -> None:
        """Follow Team Pulse's account every minute, and (if `usage` is the app's ClaudeUsage) forward every recorded call to Team Pulse."""
        if usage is not None and not getattr(usage, "_pool_wrapped", False):
            original = usage.record_event

            def forward(ev: dict) -> None:
                original(ev)
                try:
                    loop = asyncio.get_running_loop()
                    loop.create_task(self.report(ev))
                    if not ev.get("ok", True) and LIMIT_RE.search(str(ev.get("error") or "")):
                        loop.create_task(self.limit_hit())  # this account is full: Team Pulse moves everyone, the next call uses the new one
                except RuntimeError:
                    pass

            usage.record_event = forward  # type: ignore[method-assign]
            usage._pool_wrapped = True  # noqa: SLF001

        async def loop() -> None:
            while True:
                await self.refresh()
                await asyncio.sleep(EVERY)

        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
