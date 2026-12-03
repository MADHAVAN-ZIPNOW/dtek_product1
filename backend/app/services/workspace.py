"""The owner's business profile for the phone app: name, logo, profession, GST, payment link, and where finished calls are sent (a webhook).

Kept encrypted per account, the same way as calls. The profile feeds the quote, the invoice, the proposal deck and the profession templates.
"""
from __future__ import annotations

import base64
import hashlib
import io
import ipaddress
import json
import re
import socket
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken

PROFESSIONS = ("general", "real_estate", "recruiting", "contracting", "consulting")
DATE_FORMATS = ("DMY", "MDY", "ISO")
REGIONS = ("us", "uk", "eu", "in", "other")
CONSENT_VERSION = 1  # raise it when the notice text changes: everyone is asked again
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
MAX_LOGO = 3 * 1024 * 1024


class WorkspaceError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message, self.status = message, status


def public_https(url: str) -> bool:
    """True for an https address on the public internet. Used before the server calls a web address the owner typed (a webhook): never an address inside our own network."""
    u = urlparse(url or "")
    host = u.hostname or ""
    if u.scheme != "https" or not host or len(url) > 600:
        return False
    try:
        infos = socket.getaddrinfo(host, u.port or 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            return False
    return True


class WorkspaceStore:
    def __init__(self, storage, secret: str) -> None:
        self._storage = storage
        self._fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(("workspace:" + secret).encode()).digest()))

    def _key(self, user_id: str, name: str) -> str:
        return f"ws/{hashlib.sha256(user_id.encode()).hexdigest()[:24]}/{name}.enc"

    def _read(self, user_id: str, name: str, default: Any) -> Any:
        try:
            raw = self._storage.get(self._key(user_id, name))
            return json.loads(self._fernet.decrypt(raw)) if raw else default
        except (InvalidToken, ValueError):
            return default

    def _write(self, user_id: str, name: str, value: Any) -> None:
        self._storage.put(self._key(user_id, name), self._fernet.encrypt(json.dumps(value, ensure_ascii=False).encode()))

    # ---- profile ----
    def get(self, user_id: str) -> dict[str, Any]:
        base = {"profession": "general", "business_name": "", "tagline": "", "phone": "", "email": "", "address": "", "brand_color": "#0078D4", "payment_link": "",
                "webhook_url": "", "gst_percent": 0.0, "tax_label": "Tax", "currency": "Rs", "date_format": "DMY", "consent": {}, "terms": "Valid for 15 days. Taxes extra unless shown.", "languages": {}, "logo": False}
        out = base | self._read(user_id, "profile", {})
        out["logo"] = self._storage.get(self._key(user_id, "logo")) is not None
        return out

    def set(self, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
        cur = self.get(user_id)
        cur.pop("logo", None)
        for k in ("business_name", "tagline", "phone", "email", "address", "terms"):
            if data.get(k) is not None:
                cur[k] = str(data[k]).strip()[:200]
        if data.get("profession") is not None:
            if data["profession"] not in PROFESSIONS:
                raise WorkspaceError("Choose one of the listed professions.", 422)
            cur["profession"] = data["profession"]
        if data.get("brand_color") is not None:
            if not HEX.match(str(data["brand_color"])):
                raise WorkspaceError("The colour must look like #0078D4.", 422)
            cur["brand_color"] = str(data["brand_color"]).upper()
        if data.get("gst_percent") is not None:
            cur["gst_percent"] = max(0.0, min(40.0, float(data["gst_percent"])))
        if data.get("tax_label") is not None:
            cur["tax_label"] = str(data["tax_label"]).strip()[:20] or "Tax"
        if data.get("currency") is not None:
            cur["currency"] = str(data["currency"]).strip()[:6] or "Rs"
        if data.get("date_format") is not None:
            if data["date_format"] not in DATE_FORMATS:
                raise WorkspaceError("Choose DD/MM/YYYY, MM/DD/YYYY or YYYY-MM-DD.", 422)
            cur["date_format"] = data["date_format"]
        for k in ("payment_link", "webhook_url"):
            if data.get(k) is not None:
                v = str(data[k]).strip()
                if v and not v.lower().startswith("https://"):
                    raise WorkspaceError("A link must start with https://", 422)
                cur[k] = v[:600]
        if data.get("languages") is not None and isinstance(data["languages"], dict):
            cur["languages"] = {str(k)[:60]: str(v)[:30] for k, v in list(data["languages"].items())[:300]}
        self._write(user_id, "profile", cur)
        return self.get(user_id)

    # ---- the recording notice: the owner confirms once that they will tell people their calls are recorded ----
    def set_consent(self, user_id: str, region: str) -> dict[str, Any]:
        if region not in REGIONS:
            raise WorkspaceError("Choose your region.", 422)
        cur = self._read(user_id, "profile", {})
        cur["consent"] = {"accepted_at": datetime.now().isoformat(timespec="seconds"), "version": CONSENT_VERSION, "region": region}
        self._write(user_id, "profile", cur)
        return cur["consent"]

    def consent_ok(self, user_id: str) -> bool:
        c = self._read(user_id, "profile", {}).get("consent") or {}
        return bool(c.get("accepted_at")) and int(c.get("version") or 0) >= CONSENT_VERSION

    def remember_language(self, user_id: str, contact_key: str, language: str) -> None:
        cur = self._read(user_id, "profile", {})
        langs = dict(cur.get("languages") or {})
        langs[contact_key] = language
        cur["languages"] = langs
        self._write(user_id, "profile", cur)

    # ---- logo ----
    def set_logo(self, user_id: str, data: bytes) -> None:
        if len(data) > MAX_LOGO:
            raise WorkspaceError("That logo is too big (3 MB at most).", 413)
        if not (data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff"):
            raise WorkspaceError("The logo must be a PNG or JPG picture.", 415)
        try:
            from PIL import Image
            img = Image.open(io.BytesIO(data))
            img.load()
            img.thumbnail((700, 700))
            buf = io.BytesIO()
            img.convert("RGBA").save(buf, "PNG")
            data = buf.getvalue()
        except Exception as exc:  # noqa: BLE001
            raise WorkspaceError("That picture could not be read.", 415) from exc
        self._storage.put(self._key(user_id, "logo"), self._fernet.encrypt(data))

    def get_logo(self, user_id: str) -> bytes | None:
        try:
            raw = self._storage.get(self._key(user_id, "logo"))
            return self._fernet.decrypt(raw) if raw else None
        except InvalidToken:
            return None

    def delete_logo(self, user_id: str) -> None:
        self._storage.delete(self._key(user_id, "logo"))

    # ---- numbers for quotes and invoices: Q-2026-0001, INV-2026-0001 ----
    def next_number(self, user_id: str, kind: str) -> str:
        counters = self._read(user_id, "numbers", {})
        year = datetime.now().strftime("%Y")
        key = f"{kind}-{year}"
        counters[key] = int(counters.get(key, 0)) + 1
        self._write(user_id, "numbers", counters)
        return f"{'Q' if kind == 'quote' else 'INV'}-{year}-{counters[key]:04d}"
