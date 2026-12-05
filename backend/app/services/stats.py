"""Simple usage numbers for the owner of the app: how many people signed up, how many are active, how many downloaded the app.
Only counts are kept (no names, no content). Stored with the rest of the app's data."""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

KEY = "stats/app.json"


def _day(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else time.time(), timezone.utc).strftime("%Y-%m-%d")


class AppStats:
    def __init__(self, storage) -> None:
        self._storage = storage
        self._lock = threading.Lock()
        self._data: dict[str, Any] | None = None
        self._flushed = 0.0
        self._dirty = False

    def _load(self) -> dict[str, Any]:
        if self._data is None:
            try:
                raw = self._storage.get(KEY)
                self._data = json.loads(raw.decode("utf8")) if raw else {}
            except (ValueError, OSError):
                self._data = {}
            self._data.setdefault("downloads", {"total": 0, "days": {}, "versions": {}, "updates": 0, "update_days": {}})
            self._data.setdefault("seen", {})  # person id -> last time they used the app
        return self._data

    def _save(self) -> None:
        self._storage.put(KEY, json.dumps(self._data, ensure_ascii=False).encode("utf8"))
        self._flushed, self._dirty = time.time(), False

    def download(self, version: str, update: bool) -> None:
        with self._lock:
            d = self._load()["downloads"]
            day = _day()
            if update:
                d["updates"] += 1
                d["update_days"][day] = d["update_days"].get(day, 0) + 1
            else:
                d["total"] += 1
                d["days"][day] = d["days"].get(day, 0) + 1
                d["versions"][version or "?"] = d["versions"].get(version or "?", 0) + 1
            self._save()

    def seen(self, user_id: str) -> None:
        """The person used the app just now (written to storage at most once a minute)."""
        with self._lock:
            seen = self._load()["seen"]
            now = time.time()
            if now - seen.get(user_id, 0) < 300:
                return
            seen[user_id] = now
            self._dirty = True
            if now - self._flushed > 60:
                self._save()

    def snapshot(self, users: dict[str, dict], calls_total: int) -> dict[str, Any]:
        with self._lock:
            data = self._load()
            now = time.time()
            today = _day(now)
            days = lambda n: {_day(now - i * 86400) for i in range(n)}  # noqa: E731
            d = data["downloads"]
            created = [float(u.get("created", 0)) for u in users.values()]
            seen = data["seen"]
            countries: dict[str, int] = {}
            for u in users.values():
                countries[u.get("country") or "not chosen"] = countries.get(u.get("country") or "not chosen", 0) + 1
            recent = sorted(users.values(), key=lambda u: -float(u.get("created", 0)))[:8]
            series = [{"day": _day(now - i * 86400), "downloads": d["days"].get(_day(now - i * 86400), 0),
                       "signups": sum(1 for c in created if _day(c) == _day(now - i * 86400))} for i in range(13, -1, -1)]
            return {
                "users": {"total": len(users), "today": sum(1 for c in created if _day(c) == today), "last7": sum(1 for c in created if now - c < 7 * 86400),
                          "last30": sum(1 for c in created if now - c < 30 * 86400),
                          "active_today": sum(1 for t in seen.values() if now - t < 86400), "active7": sum(1 for t in seen.values() if now - t < 7 * 86400),
                          "active30": sum(1 for t in seen.values() if now - t < 30 * 86400)},
                "downloads": {"total": d["total"], "today": d["days"].get(today, 0), "last7": sum(v for k, v in d["days"].items() if k in days(7)),
                              "last30": sum(v for k, v in d["days"].items() if k in days(30)), "updates": d["updates"], "versions": d["versions"]},
                "calls": {"total": calls_total}, "countries": countries, "series": series,
                "recent": [{"name": (u["name"].split() or ["?"])[0], "when": _day(float(u.get("created", 0))), "country": u.get("country", "")} for u in recent],
            }
