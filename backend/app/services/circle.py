"""People you are connected with: a one-time e-mail OTP links two accounts, then they can see each other's live location (steps, kilometres), chat and call.

Rules that keep it safe:
- A link only becomes active when the OTHER person enters the code that was e-mailed to THEIR address, while signed in with that address.
- Location only flows while the link is active AND the person who owns the location has sharing switched on for that link. Either person can pause or end it at any time.
- Everything is stored encrypted (same approach as calls). Only the two people in a link can read it; anyone else gets "not found".
"""
from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import json
import math
import re
import secrets
import time
from datetime import datetime, timezone
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

OTP_MINUTES, OTP_TRIES = 15, 5
ID_RE = re.compile(r"^[0-9a-f]{16}$")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_MESSAGES, MAX_TRAIL = 500, 400


class CircleError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message, self.status = message, status


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    (la1, lo1), (la2, lo2) = a, b
    p1, p2 = math.radians(la1), math.radians(la2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lo2 - lo1) / 2) ** 2
    return 12742 * math.asin(min(1.0, math.sqrt(h)))


class CircleStore:
    def __init__(self, storage, secret: str) -> None:
        self._storage, self._secret = storage, secret.encode()
        self._fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(("circle:" + secret).encode()).digest()))
        self._links: dict[str, dict[str, Any]] | None = None

    # ---- encrypted documents ----
    def _read(self, key: str, default: Any) -> Any:
        try:
            raw = self._storage.get(key)
            return json.loads(self._fernet.decrypt(raw)) if raw else default
        except (InvalidToken, ValueError):
            return default

    def _write(self, key: str, value: Any) -> None:
        self._storage.put(key, self._fernet.encrypt(json.dumps(value, ensure_ascii=False).encode()))
        if key.startswith("circle/link/") and self._links is not None and isinstance(value, dict) and value.get("id"):
            self._links[value["id"]] = copy.deepcopy(value)

    @staticmethod
    def _uid(user_id: str) -> str:
        return hashlib.sha256(user_id.encode()).hexdigest()[:24]

    def _code_hash(self, link_id: str, code: str) -> str:
        return hmac.new(self._secret, f"{link_id}:{code}".encode(), hashlib.sha256).hexdigest()

    # ---- links ----
    def _loaded(self) -> dict[str, dict[str, Any]]:
        """Every link, read and decrypted once, then kept in memory (links are small, and every change goes through _write below)."""
        if self._links is None:
            self._links = {}
            for key, raw in self._storage.items("circle/link/"):
                try:
                    link = json.loads(self._fernet.decrypt(raw))
                except (InvalidToken, ValueError):
                    continue
                self._links[link["id"]] = link
        return self._links

    def _link(self, link_id: str) -> dict[str, Any] | None:
        if not ID_RE.match(link_id or ""):
            return None
        link = self._loaded().get(link_id)
        return copy.deepcopy(link) if link is not None else None  # a copy: a caller that changes it and then fails must not change what is kept

    def _all_links(self) -> list[dict[str, Any]]:
        return list(self._loaded().values())  # read only

    @staticmethod
    def _mine(link: dict[str, Any], user: dict) -> bool:
        return user["id"] == link["a"] or (link["status"] != "pending" and user["id"] == link.get("b")) or (
            link["status"] == "pending" and user["email"].lower() == link["b_email"])

    def get_link(self, user: dict, link_id: str) -> dict[str, Any]:
        link = self._link(link_id)
        if not link or not self._mine(link, user) or link["status"] == "ended":
            raise CircleError("Not found.", 404)
        return link

    def invite(self, user: dict, email: str) -> tuple[dict[str, Any], str]:
        email = email.strip().lower()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) or len(email) > 120:
            raise CircleError("Enter a valid e-mail address.", 422)
        if email == user["email"].lower():
            raise CircleError("That is your own e-mail address.", 422)
        link = next((link for link in self._all_links() if link["status"] != "ended" and link["a"] == user["id"] and link["b_email"] == email), None)
        if link and link["status"] == "active":
            raise CircleError("You are already connected with this person.", 409)
        if not link:
            link = {"id": secrets.token_hex(8), "a": user["id"], "a_name": user["name"], "a_email": user["email"].lower(), "b_email": email, "b": "",
                    "b_name": "", "status": "pending", "created": time.time(), "share": {}}
        code = f"{secrets.randbelow(10**6):06d}"
        link.update(otp=self._code_hash(link["id"], code), otp_expires=time.time() + OTP_MINUTES * 60, tries=0)
        self._write(f"circle/link/{link['id']}.enc", link)
        return link, code

    def accept(self, user: dict, link_id: str, code: str) -> dict[str, Any]:
        link = self._link(link_id)
        if not link or link["status"] != "pending" or user["email"].lower() != link["b_email"]:
            raise CircleError("Not found.", 404)  # also what a stranger sees: no hint that an invitation exists
        if time.time() > link["otp_expires"]:
            raise CircleError("This code has expired. Ask them to send a new one.", 410)
        if link["tries"] >= OTP_TRIES:
            raise CircleError("Too many wrong codes. Ask them to send a new one.", 429)
        link["tries"] += 1
        if not hmac.compare_digest(link["otp"], self._code_hash(link_id, re.sub(r"\D", "", code or ""))):
            self._write(f"circle/link/{link_id}.enc", link)
            raise CircleError("That code is not right.", 400)
        link.update(status="active", b=user["id"], b_name=user["name"], otp="", share={link["a"]: True, user["id"]: True}, accepted=time.time())
        self._write(f"circle/link/{link_id}.enc", link)
        return link

    def links_for(self, user: dict) -> list[dict[str, Any]]:
        rows = []
        for link in self._all_links():
            if link["status"] == "ended" or not self._mine(link, user):
                continue
            mine_side = user["id"] == link["a"]
            other_name = (link["b_name"] or link["b_email"]) if mine_side else link["a_name"]
            row = {"id": link["id"], "status": link["status"], "name": other_name, "email": link["b_email"] if mine_side else link["a_email"],
                   "direction": "sent" if mine_side else "received", "created": link["created"]}
            if link["status"] == "active":
                row["iShare"] = bool(link["share"].get(user["id"]))
                row["theyShare"] = bool(link["share"].get(link["b"] if mine_side else link["a"]))
            rows.append(row)
        return sorted(rows, key=lambda r: r["created"], reverse=True)

    def end(self, user: dict, link_id: str) -> None:
        link = self.get_link(user, link_id)
        link["status"] = "ended"
        self._write(f"circle/link/{link_id}.enc", link)
        self._storage.delete(f"circle/msg/{link_id}.enc")

    def set_share(self, user: dict, link_id: str, on: bool) -> None:
        link = self.get_link(user, link_id)
        if link["status"] != "active":
            raise CircleError("Not connected yet.", 409)
        link["share"][user["id"]] = bool(on)
        self._write(f"circle/link/{link_id}.enc", link)

    @staticmethod
    def other_id(link: dict[str, Any], user: dict) -> str:
        return link["b"] if user["id"] == link["a"] else link["a"]

    # ---- location ----
    def post_location(self, user: dict, lat: float, lon: float, accuracy: float, steps: int, day: str, screen_min: int = 0) -> dict[str, Any]:
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise CircleError("That location is not valid.", 422)
        day = day if DAY_RE.match(day or "") else datetime.now(timezone.utc).strftime("%Y-%m-%d")
        key = f"circle/loc/{self._uid(user['id'])}.enc"
        cur = self._read(key, {})
        now = time.time()
        km = float(cur.get("km", 0.0)) if cur.get("day") == day else 0.0
        trail = list(cur.get("trail", [])) if cur.get("day") == day else []
        if cur.get("day") == day and "lat" in cur:
            hop = haversine_km((cur["lat"], cur["lon"]), (lat, lon))
            if accuracy <= 100 and 0.02 <= hop <= 50:  # ignore GPS jitter (under 20 m or a poor fix) and impossible jumps
                km += hop
        if accuracy <= 200 and (not trail or haversine_km((trail[-1][1], trail[-1][2]), (lat, lon)) >= 0.02):
            trail.append([round(now), round(lat, 5), round(lon, 5)])
        doc = {"lat": lat, "lon": lon, "acc": accuracy, "ts": now, "day": day, "km": round(km, 3), "steps": max(int(steps), 0), "screen": max(int(screen_min), 0),
               "trail": trail[-MAX_TRAIL:]}
        self._write(key, doc)
        return {"km": doc["km"], "steps": doc["steps"], "screenMinutes": doc["screen"]}

    def read_location(self, viewer: dict, link_id: str) -> dict[str, Any]:
        link = self.get_link(viewer, link_id)
        if link["status"] != "active":
            raise CircleError("Not connected yet.", 409)
        other = self.other_id(link, viewer)
        if not link["share"].get(other):
            return {"sharing": False}
        doc = self._read(f"circle/loc/{self._uid(other)}.enc", None)
        if not doc:
            return {"sharing": True, "known": False}
        return {"sharing": True, "known": True, "lat": doc["lat"], "lon": doc["lon"], "accuracy": doc["acc"], "updated": doc["ts"], "km": doc["km"],
                "steps": doc["steps"], "screenMinutes": doc.get("screen", 0), "day": doc["day"], "trail": doc["trail"],
                "googleMaps": "https://www.google.com/maps?q=%s,%s" % (doc["lat"], doc["lon"])}

    # ---- chat ----
    def add_message(self, user: dict, link_id: str, kind: str, text: str = "", media: str = "", extra: dict | None = None) -> dict[str, Any]:
        link = self.get_link(user, link_id)
        if link["status"] != "active":
            raise CircleError("Not connected yet.", 409)
        key = f"circle/msg/{link_id}.enc"
        msgs = self._read(key, [])
        last = msgs[-1]["n"] if msgs else 0
        m = {"n": last + 1, "from": user["id"], "kind": kind, "text": text[:4000], "media": media, "ts": time.time()} | (extra or {})
        self._write(key, (msgs + [m])[-MAX_MESSAGES:])
        return m

    def messages(self, user: dict, link_id: str, after: int = 0) -> list[dict[str, Any]]:
        self.get_link(user, link_id)
        return [m | {"mine": m["from"] == user["id"]} for m in self._read(f"circle/msg/{link_id}.enc", []) if m["n"] > after]

    def put_media(self, link_id: str, media_id: str, data: bytes) -> None:
        self._storage.put(f"circle/media/{link_id}/{media_id}.enc", self._fernet.encrypt(data))

    def delete_media(self, link_id: str) -> None:
        for key in self._storage.keys(f"circle/media/{link_id}/"):
            self._storage.delete(key)

    def get_media(self, user: dict, link_id: str, media_id: str) -> bytes | None:
        self.get_link(user, link_id)
        if not ID_RE.match(media_id or ""):
            return None
        try:
            raw = self._storage.get(f"circle/media/{link_id}/{media_id}.enc")
            return self._fernet.decrypt(raw) if raw else None
        except InvalidToken:
            return None
