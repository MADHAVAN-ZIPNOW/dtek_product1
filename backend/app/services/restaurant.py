"""Restaurant orders by voice: the waiter's phone listens, the server turns speech into orders per table, prices come from the owner's menu Excel,
and a bill is made when the table is done.

Privacy: the audio is never stored (it is read from memory and dropped) and neither is what was said. Only the resulting orders and bills are kept,
encrypted, per account.
"""
from __future__ import annotations

import asyncio
import base64
import difflib
import hashlib
import html
import io
import json
import logging
import os
import re
import secrets
import textwrap
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse
from zoneinfo import ZoneInfo

import httpx
from cryptography.fernet import Fernet, InvalidToken
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

logger = logging.getLogger("pr_assistant.restaurant")

MAX_ITEMS, MAX_LINES, MAX_OPEN = 1000, 60, 40
NAME_HEAD = ("item", "name", "dish", "food", "menu", "product", "particulars", "description")
PRICE_HEAD = ("price", "rate", "amount", "cost", "mrp")
ALT_HEAD = ("tamil", "alt", "local", "alias", "other", "தமிழ்")
CAT_HEAD = ("category", "section", "group", "type")
NOT_SPEECH = {"thank you", "thanks", "thanks for watching", "you", "bye", "okay", "ok", "hmm", "mm"}


class RestaurantError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message, self.status = message, status


def _now() -> datetime:
    try:
        return datetime.now(ZoneInfo(os.getenv("CALL_TZ", "Asia/Kolkata")))
    except Exception:  # noqa: BLE001 - no time zone data on this machine: India time
        return datetime.now(timezone(timedelta(hours=5, minutes=30)))


def norm(text: str) -> str:
    """Lower case, letters and digits only: how names are compared."""
    return " ".join(re.sub(r"[^\w]+", " ", unicodedata.normalize("NFKC", text or "").lower(), flags=re.UNICODE).split())


def _num(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if value >= 0 else None
    m = re.search(r"\d[\d,]*(?:\.\d+)?", str(value or ""))
    return float(m.group(0).replace(",", "")) if m else None


def ascii_text(text: str) -> str:
    """Thermal printers print plain letters: the rupee sign becomes "Rs" and anything else they cannot print is dropped."""
    text = (text or "").replace("₹", "Rs ").replace("£", "GBP ").replace("€", "EUR ").replace("•", "-").replace("–", "-").replace("—", "-")
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().strip()


# ------------------------------------------------------------------ the menu Excel
def parse_menu_xlsx(data: bytes) -> list[dict[str, Any]]:
    """Reads the owner's menu: a sheet with a name column and a price column (headers like Item/Price are found by name; otherwise the first two
    columns are used). Optional columns: a second name (for example Tamil) and a category."""
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    except Exception as exc:  # noqa: BLE001
        raise RestaurantError("That is not an Excel file (.xlsx).") from exc
    rows = [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
    cols = {"name": 0, "price": 1, "alt": None, "cat": None}
    start = 0
    for i, row in enumerate(rows[:6]):
        cells = [norm(str(c or "")) for c in row]
        n = next((j for j, c in enumerate(cells) if any(h in c for h in NAME_HEAD)), None)
        p = next((j for j, c in enumerate(cells) if j != n and any(h in c for h in PRICE_HEAD)), None)
        if n is not None and p is not None:
            cols = {"name": n, "price": p, "alt": next((j for j, c in enumerate(cells) if j not in (n, p) and any(h in c for h in ALT_HEAD)), None),
                    "cat": next((j for j, c in enumerate(cells) if j not in (n, p) and any(h in c for h in CAT_HEAD)), None)}
            start = i + 1
            break

    def cell(row: list, key: str) -> Any:
        j = cols[key]
        return row[j] if j is not None and j < len(row) else None

    items: dict[str, dict[str, Any]] = {}
    for row in rows[start:]:
        name, price = str(cell(row, "name") or "").strip(), _num(cell(row, "price"))
        if not name or price is None:
            continue
        items[norm(name)] = {"name": name[:80], "price": round(price, 2), "alt": str(cell(row, "alt") or "").strip()[:80], "category": str(cell(row, "cat") or "").strip()[:40]}
        if len(items) >= MAX_ITEMS:
            break
    if not items:
        raise RestaurantError("No food items with prices were found. Use two columns: Item and Price.")
    return list(items.values())


def sample_menu_xlsx() -> bytes:
    """The ready-made Indian menu (about 300 dishes with prices, Tamil names and details) as an Excel file the owner can edit and upload."""
    from .indian_menu import build_xlsx
    return build_xlsx()


def find_item(menu: list[dict[str, Any]], text: str, cutoff: float = 0.74) -> dict[str, Any] | None:
    """The menu item a spoken or typed name means: exact first, then the closest spelling (speech-to-text is rarely exact)."""
    t = norm(text)
    if not t:
        return None
    keys: dict[str, dict[str, Any]] = {}
    for it in menu:
        keys[norm(it["name"])] = it
    for it in menu:  # names without a note in brackets: "Idli (2 pcs)" is also found by "idli"
        for label in (it["name"], it.get("alt") or ""):
            if label:
                keys.setdefault(norm(re.sub(r"\([^)]*\)", " ", label)), it)
    if t in keys:
        return keys[t]
    close = difflib.get_close_matches(t, list(keys), n=1, cutoff=cutoff)
    if not close:
        return None
    return keys[close[0]] if words_covered(t, close[0]) else None  # "chicken fry" must never become "chicken curry"


def _word_in(word: str, pool: list[str]) -> bool:
    return any(word == p or difflib.SequenceMatcher(None, word, p).ratio() >= 0.8 for p in pool)


def words_covered(spoken: str, menu_name: str) -> bool:
    """True when every real word of the spoken name has a close match in the menu name (different spelling is fine, a different dish word is not)."""
    pool = norm(re.sub(r"\([^)]*\)", " ", menu_name)).split()
    return all(_word_in(w, pool) for w in norm(spoken).split() if len(w) >= 3 and not w.isdigit() and w not in FILLER and w not in ("one", "two", "six", "ten"))


def spoken_for(menu_name: str, heard: str) -> str | None:
    """The part of what was said that the dish came from (so a wrong guess by the model can be shown as what the waiter really said)."""
    best, best_score = None, 0.0
    for seg in re.split(r"\s*(?:,|;|and|&|plus)\s*", heard or "", flags=re.I):
        words = [w for w in norm(seg).split() if w not in FILLER and w not in NUMBER_WORDS and not w.isdigit()]
        pool = norm(re.sub(r"\([^)]*\)", " ", menu_name)).split()
        score = sum(1 for w in words if _word_in(w, pool))
        if words and score > best_score:
            best, best_score = " ".join(words), score
    return best.title()[:80] if best else None


# ------------------------------------------------------------------ the owner's Excel online (OneDrive, SharePoint, Google Sheets)
ALLOWED_HOSTS = ("google.com", "googleusercontent.com", "sharepoint.com", "live.com", "1drv.ms", "1drv.com", "microsoft.com", "onedrive.com", "office.com")
MAX_MENU_BYTES = 5 * 1024 * 1024


def link_ok(url: str) -> bool:
    """Only https links to the Excel services the owner uses: the server never fetches any other address."""
    u = urlparse(url or "")
    host = (u.hostname or "").lower()
    return u.scheme == "https" and any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)


def direct_url(link: str) -> str:
    """The address that gives the .xlsx file itself, from the link the owner copied in Excel online."""
    link = (link or "").strip()
    u = urlparse(link)
    host = (u.hostname or "").lower()
    if host.endswith("docs.google.com"):
        m = re.search(r"/spreadsheets/d/([\w-]+)", u.path)
        if m:
            return f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=xlsx"
    if host.endswith("sharepoint.com"):
        q = dict(parse_qsl(u.query))
        q["download"] = "1"
        return urlunparse(u._replace(query=urlencode(q)))
    if host.endswith("1drv.ms") or host == "onedrive.live.com":
        enc = base64.urlsafe_b64encode(link.encode()).decode().rstrip("=")
        return f"https://api.onedrive.com/v1.0/shares/u!{enc}/root/content"
    return link


async def fetch_menu_xlsx(http, link: str) -> bytes:
    """Downloads the owner's menu Excel from the shared link. Needs a link that anyone with it can view."""
    if http is None:
        raise RestaurantError("The server cannot reach the link right now.", 503)
    url = direct_url(link)
    res = None
    for _ in range(6):
        if not link_ok(url):
            raise RestaurantError("That link is not a OneDrive, SharePoint or Google Sheets link.", 422)
        try:
            res = await http.get(url, follow_redirects=False, timeout=30)
        except Exception as exc:  # noqa: BLE001
            raise RestaurantError("The link could not be reached just now. Try again in a minute.", 503) from exc
        if res.status_code in (301, 302, 303, 307, 308) and res.headers.get("location"):
            url = urljoin(url, res.headers["location"])
            continue
        break
    if res is None or res.status_code != 200:
        raise RestaurantError(f"The link could not be opened (error {getattr(res, 'status_code', 0)}). Share the Excel with 'Anyone with the link can view'.", 400)
    data = res.content
    if len(data) > MAX_MENU_BYTES:
        raise RestaurantError("That menu file is too big.", 413)
    if not data.startswith(b"PK"):
        raise RestaurantError("The link opens a web page, not the Excel file. In Excel online choose Share, then 'Anyone with the link can view' (not 'specific people').", 400)
    return data


# ------------------------------------------------------------------ the store
class RestaurantStore:
    def __init__(self, storage, secret: str) -> None:
        self._storage = storage
        self._fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(("restaurant:" + secret).encode()).digest()))
        self._raw: dict[str, tuple[float, bytes | None]] = {}  # key -> (when read, stored bytes): the Orders screen asks every 2 s, so reads within 2 s come from memory

    def _key(self, user_id: str, name: str) -> str:
        return f"rest/{hashlib.sha256(user_id.encode()).hexdigest()[:24]}/{name}.enc"

    def _read(self, user_id: str, name: str, default: Any) -> Any:
        try:
            key = self._key(user_id, name)
            hit = self._raw.get(key)
            if hit and time.monotonic() - hit[0] < 2.0:
                raw = hit[1]
            else:
                raw = self._storage.get(key)
                self._raw[key] = (time.monotonic(), raw)
            return json.loads(self._fernet.decrypt(raw)) if raw else default
        except (InvalidToken, ValueError):
            return default

    def _write(self, user_id: str, name: str, value: Any) -> None:
        key, blob = self._key(user_id, name), self._fernet.encrypt(json.dumps(value, ensure_ascii=False).encode())
        self._storage.put(key, blob)
        self._raw[key] = (time.monotonic(), blob)  # the next read sees this write at once

    def delete_all(self, user_id: str) -> None:
        """Everything kept for this restaurant: profile, menu, orders and bills."""
        prefix = self._key(user_id, "")[:-len(".enc")]
        for key in self._storage.keys(prefix):
            self._storage.delete(key)
        self._raw.clear()

    # ---- restaurant details and menu ----
    def profile(self, user_id: str) -> dict[str, Any]:
        base = {"name": "My Restaurant", "tagline": "Fresh and tasty, served with love", "address": "", "phone": "", "gstin": "", "gst_percent": 5.0,
                "footer": "Thank you! Please visit again.", "paper": 32, "auto_print": False, "tax_label": "GST", "currency": "Rs", "date_format": "DMY"}
        return base | self._read(user_id, "profile", {})

    def set_profile(self, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
        cur = self.profile(user_id)
        for k in ("name", "tagline", "address", "phone", "gstin", "footer"):
            if k in data and data[k] is not None:
                cur[k] = str(data[k]).strip()[:120]
        if data.get("gst_percent") is not None:
            cur["gst_percent"] = max(0.0, min(40.0, float(data["gst_percent"])))
        if data.get("tax_label") is not None:
            cur["tax_label"] = str(data["tax_label"]).strip()[:20] or "Tax"
        if data.get("currency") is not None:
            cur["currency"] = str(data["currency"]).strip()[:6] or "Rs"
        if data.get("date_format") in ("DMY", "MDY", "ISO"):
            cur["date_format"] = data["date_format"]
        if data.get("paper") in (32, 42, 48):
            cur["paper"] = int(data["paper"])
        if data.get("auto_print") is not None:
            cur["auto_print"] = bool(data["auto_print"])
        self._write(user_id, "profile", cur)
        return cur

    def menu(self, user_id: str) -> list[dict[str, Any]]:
        return self._read(user_id, "menu", {"items": []})["items"]

    def set_menu(self, user_id: str, items: list[dict[str, Any]]) -> None:
        self._write(user_id, "menu", {"items": items, "updated": time.time()})

    def menu_link(self, user_id: str) -> dict[str, Any]:
        return self._read(user_id, "menulink", {})

    def set_menu_link(self, user_id: str, url: str, ok: bool, error: str, count: int) -> None:
        self._write(user_id, "menulink", {"url": url, "ok": ok, "error": error[:200], "count": count, "checked": time.time()})

    def clear_menu_link(self, user_id: str) -> None:
        self._write(user_id, "menulink", {})

    def save_menu_item(self, user_id: str, original: str, name: str, price: float, alt: str = "", category: str = "") -> dict[str, Any]:
        """Change one dish (its price, name, second name, category) or add a new one (original = ""). Open tables and new bills follow the new price at once."""
        name = " ".join((name or "").split())[:80]
        if not name:
            raise RestaurantError("Type the dish name.", 422)
        if price is None or price < 0 or price > 100000:
            raise RestaurantError("Type a price.", 422)
        items = self.menu(user_id)
        slot = next((i for i in items if norm(i["name"]) == norm(original)), None) if original else None
        if original and slot is None:
            raise RestaurantError("That dish is not on the menu.", 404)
        clash = next((i for i in items if norm(i["name"]) == norm(name) and i is not slot), None)
        if clash is not None:
            raise RestaurantError("A dish with that name is already on the menu.", 409)
        if len(items) >= MAX_ITEMS and slot is None:
            raise RestaurantError("The menu is full.", 409)
        entry = {"name": name, "price": round(float(price), 2), "alt": (alt or "").strip()[:80], "category": (category or "").strip()[:40]}
        if slot is None:
            items.append(entry)
        else:
            slot.update(entry)
        self.set_menu(user_id, items)
        return entry

    def delete_menu_item(self, user_id: str, name: str) -> None:
        items = self.menu(user_id)
        keep = [i for i in items if norm(i["name"]) != norm(name)]
        if len(keep) == len(items):
            raise RestaurantError("That dish is not on the menu.", 404)
        self.set_menu(user_id, keep)

    # ---- orders ----
    def _doc(self, user_id: str) -> dict[str, Any]:
        doc = self._read(user_id, "orders", {})
        return {"orders": doc.get("orders", []), "current": doc.get("current"), "counter": doc.get("counter", {"day": "", "n": 0}), "kot_n": doc.get("kot_n", 0)}

    def _save(self, user_id: str, doc: dict[str, Any]) -> None:
        billed = [o for o in doc["orders"] if o["status"] == "billed"]
        keep = [o for o in doc["orders"] if o["status"] == "open"] + billed[-300:]  # the last 300 bills stay for reprinting
        self._write(user_id, "orders", {**doc, "orders": keep})

    @staticmethod
    def _open(doc: dict[str, Any], table: int) -> dict[str, Any] | None:
        return next((o for o in doc["orders"] if o["status"] == "open" and o["table"] == table), None)

    @staticmethod
    def _new_order(doc: dict[str, Any], table: int) -> dict[str, Any]:
        if sum(1 for o in doc["orders"] if o["status"] == "open") >= MAX_OPEN:
            raise RestaurantError("Too many open tables. Bill or cancel some first.", 409)
        order = {"id": secrets.token_hex(6), "table": table, "status": "open", "items": [], "opened": time.time(), "updated": time.time(), "bill_requested": False}
        doc["orders"].append(order)
        return order

    @staticmethod
    def totals(order: dict[str, Any], profile: dict[str, Any]) -> dict[str, float]:
        sub = round(sum(i["qty"] * i["price"] for i in order["items"]), 2)
        tax = round(sub * profile["gst_percent"] / 100, 2)
        half = round(tax / 2, 2)
        raw = sub + tax
        if profile.get("currency", "Rs") in ("Rs", "₹"):  # rupee bills are rounded to the whole rupee
            total = float(round(raw))
            return {"subtotal": sub, "cgst": half, "sgst": round(tax - half, 2), "round_off": round(total - raw, 2), "total": total}
        return {"subtotal": sub, "cgst": half, "sgst": round(tax - half, 2), "round_off": 0.0, "total": round(raw, 2)}  # dollars, pounds, euros: to the cent

    def _prices(self, user_id: str, menu: list[dict[str, Any]] | None = None) -> dict[str, float]:
        return {norm(i["name"]): i["price"] for i in (menu if menu is not None else self.menu(user_id))}

    @staticmethod
    def _reprice(order: dict[str, Any], prices: dict[str, float]) -> None:
        """Items on the menu always cost what the menu says NOW: when the owner uploads new prices, open tables and new bills follow."""
        for i in order["items"]:
            if i.get("known") and norm(i["name"]) in prices:
                i["price"] = prices[norm(i["name"])]

    def view(self, order: dict[str, Any], profile: dict[str, Any], prices: dict[str, float] | None = None) -> dict[str, Any]:
        if prices:
            self._reprice(order, prices)
        return {k: order[k] for k in ("id", "table", "status", "items", "opened", "updated", "bill_requested")} | {"totals": self.totals(order, profile)} | (
            {"bill_no": order["bill"]["no"]} if order.get("bill") else {})

    def state(self, user_id: str) -> dict[str, Any]:
        menu = self.menu(user_id)  # once
        doc, prof, prices = self._doc(user_id), self.profile(user_id), self._prices(user_id, menu)
        today = _now().strftime("%Y-%m-%d")
        done = [o for o in doc["orders"] if o["status"] == "billed" and o.get("bill", {}).get("date_iso") == today]
        link = self.menu_link(user_id)
        return {"profile": prof, "menuCount": len(menu), "current": doc["current"],
                "menuLink": {"set": bool(link.get("url")), "ok": link.get("ok", True), "error": link.get("error", ""), "checked": link.get("checked", 0)},
                "open": [self.view(o, prof, prices) for o in sorted(doc["orders"], key=lambda o: -o["updated"]) if o["status"] == "open"],
                "today": {"bills": len(done), "total": sum(o["bill"]["total"] for o in done),
                          "recent": [{"id": o["id"], "table": o["table"], "no": o["bill"]["no"], "total": o["bill"]["total"], "time": o["bill"]["time"]} for o in done[-8:][::-1]]}}

    def apply(self, user_id: str, ops: dict[str, Any]) -> list[str]:
        """Applies what was understood: open or switch table, add, remove, set quantity, ask for the bill. Returns short sentences for the screen."""
        doc, menu, changes = self._doc(user_id), self.menu(user_id), []
        order = None
        table = ops.get("table")
        if isinstance(table, int) and 0 < table < 1000:
            order = self._open(doc, table)
            if order is None:
                order = self._new_order(doc, table)
                changes.append(f"Table {table} opened")
            elif doc["current"] != order["id"]:
                changes.append(f"Back to table {table}")  # also saved: the next items go to this table
            doc["current"] = order["id"]
        else:
            order = next((o for o in doc["orders"] if o["id"] == doc["current"] and o["status"] == "open"), None)
        wants = ops.get("add") or ops.get("remove") or ops.get("set") or ops.get("bill") or ops.get("replace")
        if order is None and wants:
            order = self._open(doc, 0) or self._new_order(doc, 0)  # items said before any table number: kept under "no table" until the waiter names it
            doc["current"] = order["id"]
            changes.append("Order started without a table number")

        def line_for(name: str, note: str = "") -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
            it = find_item(menu, name)
            nm = it["name"] if it else name.strip()[:80]
            return next((l for l in order["items"] if norm(l["name"]) == norm(nm) and l.get("note", "") == note), None), it

        for a in ops.get("add") or []:
            name, qty, note = str(a.get("item") or "").strip(), max(1, min(50, int(a.get("qty") or 1))), str(a.get("note") or "").strip()[:60]
            if not name:
                continue
            line, it = line_for(name, note)
            if line:
                line["qty"] = min(99, line["qty"] + qty)
            elif len(order["items"]) < MAX_LINES:
                order["items"].append({"name": it["name"] if it else name[:80], "qty": qty, "price": it["price"] if it else 0.0, "note": note, "known": bool(it)})
            changes.append(f"+{qty} {it['name'] if it else name}" + ("" if it else " (not on the menu)"))
        for r in ops.get("remove") or []:
            line, _ = line_for(str(r.get("item") or ""))
            if not line:
                line = next((l for l in order["items"] if norm(str(r.get("item") or "")) and norm(str(r.get("item"))) in norm(l["name"])), None)
            if line:
                qty = max(1, int(r.get("qty") or 1))
                line["qty"] -= qty
                changes.append(f"-{min(qty, line['qty'] + qty)} {line['name']}")
                if line["qty"] <= 0:
                    order["items"].remove(line)
        for s in ops.get("set") or []:
            line, it = line_for(str(s.get("item") or ""))
            qty = int(s.get("qty") if s.get("qty") is not None else 1)
            if line:
                line["qty"] = max(0, min(99, qty))
                changes.append(f"{line['name']} now {line['qty']}")
                if line["qty"] == 0:
                    order["items"].remove(line)
        for rp in ops.get("replace") or []:
            if not order["items"]:
                break
            src = str(rp.get("from") or "")
            target = find_item(menu, str(rp["to"]))
            new_name = target["name"] if target else str(rp["to"]).strip()
            hit = None
            if src.strip():
                key = find_item(menu, src)
                hit = next((l for l in order["items"] if norm(l["name"]) == norm(key["name"] if key else src)), None) or next(
                    (l for l in order["items"] if norm(src) and norm(src) in norm(l["name"])), None)
            else:
                hit = order["items"][-1]  # "the last one is wrong": the dish added most recently
            if hit is None:
                continue
            old = hit["name"]
            other = next((l for l in order["items"] if l is not hit and norm(l["name"]) == norm(new_name) and l.get("note", "") == hit.get("note", "")), None)
            if other:
                other["qty"] = min(99, other["qty"] + hit["qty"])
                order["items"].remove(hit)
            else:
                hit.update(name=new_name, price=target["price"] if target else 0.0, known=bool(target))
            changes.append(f"{old} changed to {new_name}")
        if ops.get("bill") and order is not None and order["items"]:
            order["bill_requested"] = True
            changes.append("Bill requested")
        if order is not None:
            order["updated"] = time.time()
        if changes:
            self._save(user_id, doc)
        return changes

    def edit_item(self, user_id: str, order_id: str, name: str, qty: int) -> dict[str, Any]:
        doc = self._doc(user_id)
        order = next((o for o in doc["orders"] if o["id"] == order_id and o["status"] == "open"), None)
        if order is None:
            raise RestaurantError("That table is not open.", 404)
        line = next((l for l in order["items"] if l["name"] == name), None)
        if line is None:
            raise RestaurantError("That item is not on this table.", 404)
        line["qty"] = max(0, min(99, qty))
        if line["qty"] == 0:
            order["items"].remove(line)
        order["updated"] = time.time()
        self._save(user_id, doc)
        return self.view(order, self.profile(user_id), self._prices(user_id))

    def replace_item(self, user_id: str, order_id: str, name: str, to: str) -> dict[str, Any]:
        """The waiter fixes a dish that was heard wrongly ("roll" instead of "grill"): the line becomes the dish they pick, with the same quantity and note."""
        doc, menu = self._doc(user_id), self.menu(user_id)
        order = next((o for o in doc["orders"] if o["id"] == order_id and o["status"] == "open"), None)
        if order is None:
            raise RestaurantError("That table is not open.", 404)
        line = next((l for l in order["items"] if l["name"] == name), None)
        if line is None:
            raise RestaurantError("That item is not on this table.", 404)
        to = " ".join((to or "").split())[:80]
        if not to:
            raise RestaurantError("Type or choose the right dish.", 422)
        item = find_item(menu, to)
        new_name = item["name"] if item else to
        other = next((l for l in order["items"] if l is not line and norm(l["name"]) == norm(new_name) and l.get("note", "") == line.get("note", "")), None)
        if other:  # the right dish is already on the table: join the two lines
            other["qty"] = min(99, other["qty"] + line["qty"])
            order["items"].remove(line)
        else:
            line.update(name=new_name, price=item["price"] if item else 0.0, known=bool(item))
        order["updated"] = time.time()
        self._save(user_id, doc)
        return self.view(order, self.profile(user_id), self._prices(user_id))

    def set_table(self, user_id: str, order_id: str, table: int) -> dict[str, Any]:
        doc = self._doc(user_id)
        order = next((o for o in doc["orders"] if o["id"] == order_id and o["status"] == "open"), None)
        if order is None:
            raise RestaurantError("That table is not open.", 404)
        other = self._open(doc, table)
        if other is not None and other is not order:  # naming a table that is already open merges the two orders
            for l in order["items"]:
                same = next((x for x in other["items"] if x["name"] == l["name"] and x.get("note", "") == l.get("note", "")), None)
                if same:
                    same["qty"] = min(99, same["qty"] + l["qty"])
                else:
                    other["items"].append(l)
            doc["orders"].remove(order)
            order = other
        order["table"] = table
        doc["current"] = order["id"]
        order["updated"] = time.time()
        self._save(user_id, doc)
        return self.view(order, self.profile(user_id), self._prices(user_id))

    def cancel(self, user_id: str, order_id: str) -> None:
        doc = self._doc(user_id)
        before = len(doc["orders"])
        doc["orders"] = [o for o in doc["orders"] if not (o["id"] == order_id and o["status"] == "open")]
        if len(doc["orders"]) == before:
            raise RestaurantError("That table is not open.", 404)
        if doc["current"] == order_id:
            doc["current"] = None
        self._save(user_id, doc)

    def make_bill(self, user_id: str, order_id: str) -> dict[str, Any]:
        """Finishes the table: a numbered bill with totals. Asking again for a billed table returns the same bill (reprint)."""
        doc, prof = self._doc(user_id), self.profile(user_id)
        order = next((o for o in doc["orders"] if o["id"] == order_id), None)
        if order is None:
            raise RestaurantError("That table was not found.", 404)
        if order["status"] == "billed":
            return order["bill"]
        if not order["items"]:
            raise RestaurantError("There is nothing on this table yet.", 409)
        self._reprice(order, self._prices(user_id))
        now = _now()
        day = now.strftime("%Y%m%d")
        if doc["counter"].get("day") != day:
            doc["counter"] = {"day": day, "n": 0}
        doc["counter"]["n"] += 1
        t = self.totals(order, prof)
        bill = {"no": f"B-{day}-{doc['counter']['n']:03d}", "date": now.strftime({"MDY": "%m/%d/%Y", "ISO": "%Y-%m-%d"}.get(prof.get("date_format"), "%d/%m/%Y")), "date_iso": now.strftime("%Y-%m-%d"), "time": now.strftime("%H:%M"),
                "tax_label": prof.get("tax_label", "GST"), "currency": prof.get("currency", "Rs"),
                "table": order["table"], "restaurant": {k: prof[k] for k in ("name", "tagline", "address", "phone", "gstin", "footer")}, "gst_percent": prof["gst_percent"],
                "items": [{"name": i["name"], "qty": i["qty"], "price": i["price"], "amount": round(i["qty"] * i["price"], 2), "note": i.get("note", "")} for i in order["items"]],
                **t}
        order["status"], order["bill"], order["bill_requested"] = "billed", bill, False
        if doc["current"] == order_id:
            doc["current"] = None
        self._save(user_id, doc)
        return bill

    def get_bill(self, user_id: str, order_id: str) -> dict[str, Any]:
        order = next((o for o in self._doc(user_id)["orders"] if o["id"] == order_id and o["status"] == "billed"), None)
        if order is None:
            raise RestaurantError("That bill was not found.", 404)
        return order["bill"]


    def kot(self, user_id: str, order_id: str, again: bool = False) -> dict[str, Any]:
        """The kitchen slip: only what has NOT been sent to the kitchen yet (so a second round of dishes prints just the new dishes). again=True prints the whole table."""
        doc = self._doc(user_id)
        order = next((o for o in doc["orders"] if o["id"] == order_id and o["status"] == "open"), None)
        if order is None:
            raise RestaurantError("That table is not open.", 404)
        items = []
        for i in order["items"]:
            sent = 0 if again else min(int(i.get("kot", 0)), i["qty"])
            if i["qty"] > sent:
                items.append({"name": i["name"], "qty": i["qty"] - sent, "note": i.get("note", "")})
            i["kot"] = i["qty"]
        if not items:
            raise RestaurantError("Nothing new for the kitchen: every dish was already sent.", 409)
        doc["kot_n"] = int(doc.get("kot_n", 0)) + 1
        self._save(user_id, doc)
        return {"table": order["table"], "time": _now().strftime("%H:%M"), "no": doc["kot_n"], "items": items}


# ------------------------------------------------------------------ the bill on paper
def kot_lines(kot: dict[str, Any], width: int = 32) -> list[dict[str, Any]]:
    """The kitchen slip as styled printer lines: the table big, each dish with its quantity. Letters only (printers cannot print Tamil)."""
    out: list[dict[str, Any]] = []

    def add(text: str = "", align: str = "left", bold: bool = False, big: bool = False) -> None:
        text = ascii_text(text) if text else ""
        size = width // 2 if big else width
        for part in (textwrap.wrap(text, size) or [""]) if len(text) > size else [text]:
            out.append({"t": part, "align": align, "bold": bold, "big": big})

    add("=" * width)
    add("KITCHEN ORDER", "center", True)
    add(("TABLE " + str(kot["table"])) if kot["table"] else "NO TABLE", "center", True, True)
    add(f"#{kot['no']}   {kot['time']}", "center")
    add("-" * width)
    for it in kot["items"]:
        add(f"{it['qty']} x {ascii_text(it['name']) or 'Item'}", bold=True, big=True)
        if it.get("note"):
            add("   (" + it["note"] + ")")
    add("=" * width)
    add("")
    add("")
    return out


def receipt_lines(bill: dict[str, Any], width: int = 32) -> list[dict[str, Any]]:
    """The bill as styled lines for a thermal printer ({"t": text, "align": left|center, "bold": bool, "big": bool}). Plain letters only: printers cannot print Tamil."""
    r = bill["restaurant"]
    out: list[dict[str, Any]] = []

    def add(text: str = "", align: str = "left", bold: bool = False, big: bool = False) -> None:
        text = ascii_text(text) if text else ""
        size = width // 2 if big else width  # double-width text takes two columns per letter
        for part in (textwrap.wrap(text, size) or [""]) if len(text) > size else [text]:
            out.append({"t": part, "align": align, "bold": bold, "big": big})

    def two(left: str, right: str, w: int = width) -> str:
        left, right = ascii_text(left), ascii_text(right)
        return left[: max(1, w - len(right) - 1)].ljust(w - len(right)) + right

    heavy, light = "=" * width, "-" * width
    add(heavy)
    add(r["name"].upper(), "center", True, True)
    if r.get("tagline"):
        add(r["tagline"], "center")
    for part in (r.get("address"), ("Ph: " + r["phone"]) if r.get("phone") else "", ("GSTIN: " + r["gstin"]) if r.get("gstin") else ""):
        if part:
            add(part, "center")
    add(heavy)
    add(two("Bill: " + bill["no"], ""))
    add(two("Date: " + bill["date"], "Time: " + bill["time"]))
    add("Table: " + ("-" if not bill["table"] else str(bill["table"])), bold=True)
    add(light)
    add(two("Item", "Qty   Amount"), bold=True)
    add(light)
    qty_w = 14  # room for "Qty   Amount" on the right
    for it in bill["items"]:
        name = ascii_text(it["name"]) or "Item"
        room = max(8, width - qty_w)
        pieces = [name[i:i + room] for i in range(0, len(name), room)] or [name]
        add(two(pieces[0], f"{it['qty']:>3} {it['amount']:>9.2f}"))
        for extra in pieces[1:]:
            add("  " + extra)
        if it.get("note"):
            add("  (" + it["note"] + ")")
    add(light)
    add(two("Sub total", f"{bill['subtotal']:.2f}"))
    label = bill.get("tax_label", "GST")
    if bill["gst_percent"] and label.upper() == "GST":  # India: the tax is shown as CGST and SGST
        add(two(f"CGST {bill['gst_percent'] / 2:g}%", f"{bill['cgst']:.2f}"))
        add(two(f"SGST {bill['gst_percent'] / 2:g}%", f"{bill['sgst']:.2f}"))
    elif bill["gst_percent"]:  # VAT, sales tax, any other tax: one line
        add(two(f"{label} {bill['gst_percent']:g}%", f"{bill['cgst'] + bill['sgst']:.2f}"))
    if bill["round_off"]:
        add(two("Round off", f"{bill['round_off']:+.2f}"))
    add(heavy)
    cur = bill.get("currency", "Rs")
    amount = f"{bill['total']:.0f}" if cur in ("Rs", "₹") else f"{bill['total']:.2f}"
    cur_txt = ascii_text(cur) or "Rs"
    add(two("TOTAL", f"{cur_txt}{'' if cur_txt == '$' else ' '}{amount}", width // 2), bold=True, big=True)  # double-width letters: half the columns
    add(heavy)
    add(r.get("footer") or "Thank you! Please visit again.", "center")
    add("")
    add("")
    return out


def receipt_text(bill: dict[str, Any], width: int = 32) -> str:
    return "\n".join(l["t"] if l["align"] == "left" else l["t"].center(width) for l in receipt_lines(bill, width))


def bill_html(bill: dict[str, Any]) -> str:
    """A bill that looks good on a phone, on A4 paper and when shared or printed from any app."""
    r, e = bill["restaurant"], html.escape
    cur = "&#8377;" if bill.get("currency", "Rs") in ("Rs", "₹") else e(bill.get("currency", ""))
    rows = "".join(
        f"<div class=it><div class=q>{i['qty']}&times;</div><div class=nm><b>{e(i['name'])}</b>{('<small>' + e(i['note']) + '</small>') if i.get('note') else ''}"
        f"<small>{cur} {i['price']:.2f} each</small></div><div class=am>{i['amount']:.2f}</div></div>" for i in bill["items"])
    label = bill.get("tax_label", "GST")
    if bill["gst_percent"] and label.upper() == "GST":
        gst = f"<div><span>CGST {bill['gst_percent'] / 2:g}%</span><span>{bill['cgst']:.2f}</span></div><div><span>SGST {bill['gst_percent'] / 2:g}%</span><span>{bill['sgst']:.2f}</span></div>"
    elif bill["gst_percent"]:
        gst = f"<div><span>{e(label)} {bill['gst_percent']:g}%</span><span>{bill['cgst'] + bill['sgst']:.2f}</span></div>"
    else:
        gst = ""
    addr = " · ".join(x for x in (r.get("address") or "", ("Ph " + r["phone"]) if r.get("phone") else "") if x)
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Bill {e(bill['no'])}</title><style>
body{{margin:0;background:#e8efec;font-family:"Segoe UI",system-ui,"Noto Sans Tamil",sans-serif;color:#1b2440;line-height:1.4}}
.bill{{max-width:400px;margin:20px auto;background:#fff;border-radius:6px;box-shadow:0 10px 30px #0b1d4a33;padding-bottom:14px}}
.head{{text-align:center;padding:28px 22px 18px;border-bottom:2px dashed #cfd7ee}}.head h1{{margin:0;font-size:26px;color:#0F3D32}}.head p{{margin:5px 0 0;color:#55607e;font-size:13px}}.head .tg{{font-style:italic}}
.meta{{display:flex;justify-content:space-between;padding:14px 22px;border-bottom:2px dashed #cfd7ee}}.meta div{{flex:1;text-align:center}}.meta span{{display:block;font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:#7a86a6}}.meta b{{display:block;font-size:15px;margin-top:3px}}
.items{{padding:8px 22px}}.it{{display:flex;gap:12px;align-items:flex-start;padding:12px 0;border-bottom:1px solid #eef1fa}}.it:last-child{{border:0}}
.q{{flex:none;min-width:36px;text-align:center;background:#E3F5EE;color:#0E8A6B;border-radius:8px;padding:4px 0;font-weight:700;font-size:14px}}
.nm{{flex:1;min-width:0}}.nm b{{display:block;font-size:15px;font-weight:600}}.nm small{{display:block;font-size:12px;color:#7a86a6;margin-top:2px}}.am{{flex:none;font-weight:700;font-size:15px}}
.sum{{padding:10px 22px 12px;border-top:2px dashed #cfd7ee}}.sum div{{display:flex;justify-content:space-between;padding:5px 0;font-size:14px;color:#3a4562}}
.total{{display:flex;justify-content:space-between;align-items:center;margin:0 16px;padding:16px 18px;border-radius:14px;background:#0F3D32;color:#fff;font-size:22px;font-weight:800}}
.foot{{text-align:center;padding:18px 20px 6px;color:#55607e;font-size:13px}}
@media print{{body{{background:#fff}}.bill{{box-shadow:none;margin:0 auto}}}}</style></head><body><div class="bill">
<div class="head"><h1>{e(r['name'])}</h1>{('<p class=tg>' + e(r['tagline']) + '</p>') if r.get('tagline') else ''}{('<p>' + e(addr) + '</p>') if addr else ''}{('<p>GSTIN ' + e(r['gstin']) + '</p>') if r.get('gstin') else ''}</div>
<div class="meta"><div><span>Bill</span><b>{e(bill['no'])}</b></div><div><span>Table</span><b>{bill['table'] or '-'}</b></div><div><span>{e(bill['date'])}</span><b>{e(bill['time'])}</b></div></div>
<div class="items">{rows}</div>
<div class="sum"><div><span>Sub total</span><span>{bill['subtotal']:.2f}</span></div>{gst}{('<div><span>Round off</span><span>' + format(bill['round_off'], '+.2f') + '</span></div>') if bill['round_off'] else ''}</div>
<div class="total"><span>TOTAL</span><span>{cur} {bill['total']:.2f}</span></div>
<div class="foot">{e(r.get('footer') or 'Thank you! Please visit again.')}</div></div></body></html>"""


# ------------------------------------------------------------------ voice -> orders
OPS_SYSTEM = """You are the order-taking brain of a restaurant waiter's phone. The phone stays in the waiter's pocket and hears the waiter and the customers. You get a short piece of what was said (speech-to-text: it can have mistakes and mixes English and Tamil) and you answer with what changed in the orders.

RULES
- The waiter names a table with a number: "table 5", "table no 12", "டேபிள் 3". Put it in "table".
- Customers order food and drinks with a quantity: "two butter naan", "oru paneer tikka", "ரெண்டு தோசை". Put each in "add" with "qty" (1 when no number is said). Use the EXACT menu name only when the dish said is that dish. A different dish is NOT a fit: "chicken fry" is not "chicken curry", "mutton fry" is not "mutton curry". If no dish on the menu is the one said, write the dish exactly as it was said.
- A change to an order ("cancel one naan", "make it three", "no onion in that dosa") goes in "remove", "set" (exact new quantity) or the item's "note".
- A dish heard wrongly ("change roll to grill", "not the roll, the grill", "last one is wrong, tandoori chicken") goes in "replace": {{"from": the wrong dish as it is on the order ("" = the last one added), "to": the right dish}}.
- "bill", "bill please", "that's all", "பில்" -> "bill": true.
- IGNORE everything that is not an order, a table or the bill (talk between customers, the waiter chatting): answer with everything empty. Never invent an item or a quantity.

MENU: {menu}
RIGHT NOW: {now}

Answer with ONE JSON object only: {{"table": null, "add": [{{"item": "", "qty": 1, "note": ""}}], "remove": [{{"item": "", "qty": 1}}], "set": [{{"item": "", "qty": 2}}], "replace": [{{"from": "", "to": ""}}], "bill": false}}
"""


# ---- the fast path: simple lines are understood at once, without asking the model ----
NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
                "oru": 1, "ondru": 1, "rendu": 2, "irandu": 2, "moonu": 3, "munu": 3, "naalu": 4, "anju": 5, "aaru": 6, "ezhu": 7, "ettu": 8, "onbadhu": 9, "pathu": 10,
                "ஒரு": 1, "ஒன்று": 1, "இரண்டு": 2, "ரெண்டு": 2, "மூன்று": 3, "மூணு": 3, "நான்கு": 4, "நாலு": 4, "ஐந்து": 5, "அஞ்சு": 5, "ஆறு": 6, "ஏழு": 7, "எட்டு": 8, "ஒன்பது": 9, "பத்து": 10}
FILLER = {"please", "i", "we", "want", "would", "like", "give", "me", "us", "need", "also", "add", "get", "bring", "order", "then", "and", "plus", "the", "some"}
TABLE_RE_OLD = re.compile(r"(?:\btable|டேபிள்)\s*(?:no\.?|number|நம்பர்)?\s*(\d{1,3})", re.I)
TABLE_RE = re.compile(r"(?:\btable|டேபிள்)\s*(?:no\.?|number|நம்பர்)?\s*(\d{1,3}|" + "|".join(sorted((w for w in NUMBER_WORDS if w not in ("a", "an")), key=len, reverse=True)) + r")\b", re.I)
REPLACE_RE = re.compile(r"^\W*(?:(?:please|ok|okay|sorry)\W+)*(?:change|replace|swap|correct)\s+(?:the\s+)?(?:last\s+(?:one|item|dish)\s+)?(.*?)\s*(?:to|with|into|as)\s+(.+?)\W*$", re.I)
NOT_RE = re.compile(r"^\W*(?:not|no)\s+(.+?)\s*,?\s*(?:it'?s|its|it is|but|I said|we said|said)\s+(.+?)\W*$", re.I)
BILL_RE = re.compile(r"^(?:\W|\b(?:the|a|please|ok|okay|and|that's|thats|that|is|all|for|us|me|can|we|i|get|give|bring)\b)*(?:bill|check|பில்)(?:\W|\b(?:please|now|kondu|vaanga|kudunga|கொடுங்க|கொண்டு|வாங்க))*$", re.I)
SKIP_WORDS = {"cancel", "remove", "delete", "no", "not", "change", "instead", "make", "extra", "without", "less", "more", "reduce", "increase", "மாத்து", "வேண்டாம்"}


def _table_number(raw: str) -> int | None:
    raw = raw.strip().lower()
    n = int(raw) if raw.isdigit() else NUMBER_WORDS.get(raw)
    return n if n and 0 < n < 1000 else None


def quick_split(text: str, menu: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str]:
    """Understands the plain parts without the model: a table number (digits or words), the word bill, "two butter naan and one paneer tikka" and
    "change roll to grill". Returns (what was understood, the words it could not understand). The model is only asked about those words."""
    t = " ".join((text or "").split())
    if not t:
        return None, ""
    if BILL_RE.match(t):
        return {"table": None, "add": [], "remove": [], "set": [], "bill": True}, ""
    ops: dict[str, Any] = {"table": None, "add": [], "remove": [], "set": [], "bill": False, "replace": []}
    rm = REPLACE_RE.match(t) or NOT_RE.match(t)
    if rm:  # "change roll to grill", "not roll, it's grill": fix a dish by voice
        a, b = rm.group(1).strip(), rm.group(2).strip()
        target = find_item(menu, b, cutoff=0.85)
        if target is not None and (a or t.lower().find("last") >= 0):
            ops["replace"].append({"from": a, "to": target["name"]})
            return ops, ""
        return None, t
    m = TABLE_RE.search(t)
    if m:
        ops["table"] = _table_number(m.group(1))
        t = (t[: m.start()] + " , " + t[m.end():]).strip()
    words = norm(t).split()
    if not words:
        return (ops, "") if ops["table"] else (None, "")
    if any(w in SKIP_WORDS for w in words):
        return (ops if ops["table"] else None), t
    if re.search(r"\bbill\b|பில்", t, re.I):  # "that's all, bill please" mixed with items
        return (ops if ops["table"] else None), t
    unknown: list[str] = []
    for seg in re.split(r"\s*(?:,|;|\band\b|&|\bplus\b|\bmattum\b|மற்றும்)\s*", t, flags=re.I):
        w = [x for x in norm(seg).split() if x not in FILLER]
        if not w:
            continue
        qty, rest = 1, w
        if w[0].isdigit():
            qty, rest = int(w[0]), w[1:]
            if rest and rest[0] in ("x", "nos", "no"):
                rest = rest[1:]
        elif w[0] in NUMBER_WORDS:
            qty, rest = NUMBER_WORDS[w[0]], w[1:]
        if not rest or not 1 <= qty <= 50:
            unknown.append(seg)
            continue
        item = find_item(menu, " ".join(rest), cutoff=0.85)
        if item is None:
            unknown.append(seg)
            continue
        ops["add"].append({"item": item["name"], "qty": qty, "note": ""})
    understood = ops if (ops["table"] or ops["add"]) else None
    return understood, " , ".join(x for x in unknown if x.strip())


def seems_order_talk(text: str, menu: list[dict[str, Any]]) -> bool:
    """False for chatter that has no number, no table or bill word and no dish word in it: nothing to ask the model about."""
    t = norm(text)
    if re.search(r"\d|table|bill|cancel|remove|டேபிள்|பில்|இட்லி|தோசை", t):
        return True
    toks = set(t.split())
    if toks & set(NUMBER_WORDS):
        return True
    return bool(relevant_menu(menu, text, limit=3) and any(w in norm(" ".join(i["name"] + " " + (i.get("alt") or "") for i in menu)).split() for w in toks if len(w) >= 3))


def relevant_menu(menu: list[dict[str, Any]], text: str, limit: int = 80) -> list[dict[str, Any]]:
    """The dishes worth showing the model for this piece of speech: those sharing a word with it (English or the second name), best first. A short
    piece with no match gets the start of the whole menu instead, so a dish said in Tamil can still be named."""
    words = {w for w in norm(text).split() if len(w) >= 3}
    scored: list[tuple[float, dict[str, Any]]] = []
    for it in menu:
        pool = set(norm(it["name"] + " " + (it.get("alt") or "")).split())
        score = sum(1.0 for w in words if w in pool) + sum(0.6 for w in words if w not in pool and any(difflib.SequenceMatcher(None, w, p).ratio() >= 0.8 for p in pool))
        if score:
            scored.append((score, it))
    best = [it for _, it in sorted(scored, key=lambda x: -x[0])[:limit]]
    return best if len(best) >= 5 else best + [it for it in menu if it not in best][: 120 - len(best)]


def clean_ops(raw: Any) -> dict[str, Any]:
    """Makes whatever the model returned safe: right types, sensible numbers, nothing unknown."""
    if not isinstance(raw, dict):
        return {}

    def lst(key: str, qty_default: int | None) -> list[dict[str, Any]]:
        out = []
        for x in raw.get(key) or []:
            if isinstance(x, dict) and str(x.get("item") or "").strip():
                try:
                    q = int(x.get("qty")) if x.get("qty") is not None else qty_default
                except (TypeError, ValueError):
                    q = qty_default
                out.append({"item": str(x["item"]).strip()[:80], "qty": q, "note": str(x.get("note") or "").strip()[:60]})
        return out

    replace = [{"from": str(x.get("from") or "").strip()[:80], "to": str(x["to"]).strip()[:80]} for x in (raw.get("replace") or []) if isinstance(x, dict) and str(x.get("to") or "").strip()]
    table = raw.get("table")
    try:
        table = int(table) if table not in (None, "", False) else None
    except (TypeError, ValueError):
        table = None
    return {"table": table, "add": lst("add", 1), "remove": lst("remove", 1), "set": lst("set", 1), "replace": replace, "bill": raw.get("bill") is True}


class RestaurantAgent:
    def __init__(self, claude, model: str, store: RestaurantStore, http: httpx.AsyncClient) -> None:
        self.claude, self.model, self.store, self.http = claude, model, store, http
        self._locks: dict[str, asyncio.Lock] = {}
        self._heard: dict[str, list[dict[str, Any]]] = {}  # in memory only: the last few order-like lines per restaurant, so the waiter can see what was understood
        self._refreshing: set[str] = set()

    def _options(self, system: str):
        from pathlib import Path
        from claude_agent_sdk import ClaudeAgentOptions
        scratch = Path(os.getenv("TMPDIR") or "/tmp") / "pr-assistant-calls"
        scratch.mkdir(parents=True, exist_ok=True)
        return ClaudeAgentOptions(
            model=self.model or None, cwd=str(scratch), permission_mode="dontAsk", strict_mcp_config=True, setting_sources=[], system_prompt=system,
            tools=[], allowed_tools=[], max_turns=3, env={"ANTHROPIC_API_KEY": "", "ANTHROPIC_AUTH_TOKEN": ""},
            disallowed_tools=["Bash", "Read", "Write", "Edit", "Glob", "Grep", "WebFetch", "WebSearch", "NotebookEdit", "Task", "TodoWrite"],
        )

    async def _stt_gemini(self, wav: bytes, menu: list[dict[str, Any]]) -> str | None:
        """Gemini reads the piece of audio (it copes well with noisy rooms and Tamil-English mixing). "" = no clear speech, None = Gemini could not be used (Groq is tried next)."""
        key = os.getenv("GEMINI_API_KEY", "").strip()
        if not key or os.getenv("RESTAURANT_STT", "").strip().lower() == "groq":
            return None
        model = os.getenv("RESTAURANT_GEMINI_MODEL", "gemini-3.5-transcribe").strip() or "gemini-3.5-transcribe"
        dishes = ", ".join(i["name"] for i in menu[:80])[:1500]
        prompt = ("This is a short recording from a waiter's phone in a noisy restaurant. The waiter and customers speak English, Tamil or a mix. "
                  "Write down only what is said about an order, a table number or the bill, in the words spoken. Write dish names in English letters. "
                  "Ignore music, kitchen noise, other tables and chatter you cannot make out clearly. Never invent words. "
                  "Answer with the words only, nothing else. If there is no clear order talk, answer exactly: NONE. Dishes on this menu: " + dishes)
        body = {"contents": [{"parts": [{"text": prompt}, {"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(wav).decode()}}]}],
                "generationConfig": {"temperature": 0, "maxOutputTokens": 200}}
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            res = await self.http.post(url, headers={"x-goog-api-key": key}, json=body, timeout=30)
        except (httpx.TimeoutException, httpx.TransportError):
            return None
        if res.status_code != 200:
            logger.warning("Gemini speech step answered HTTP %s", res.status_code)
            return None
        try:
            text = "".join(p.get("text", "") for p in res.json()["candidates"][0]["content"]["parts"]).strip()
        except (KeyError, IndexError, ValueError, TypeError):
            return ""  # nothing was heard
        text = text.strip(" \"'`")
        if not text or text.upper().rstrip(".") == "NONE" or norm(text) in NOT_SPEECH or len(norm(text).split()) < 2 and not re.search(r"\d|table|bill", text, re.I):
            return ""
        return text[:600]

    async def _stt(self, wav: bytes, menu: list[dict[str, Any]]) -> str:
        """One short piece of audio to words. Returns "" for silence, noise and the phrases Whisper invents on quiet audio."""
        from . import speech_groq
        heard = await self._stt_gemini(wav, menu)
        if heard is not None:
            return heard
        key = speech_groq.api_key()
        if not key:
            raise RestaurantError("GROQ_API_KEY is not set on the server, so voice cannot be read.", 503)
        prompt = ("Table 5. Two butter naan, one paneer tikka. Bill please. " + ", ".join(i["name"] for i in menu[:60]))[:500]
        data = {"model": speech_groq.model(), "response_format": "verbose_json", "temperature": "0", "prompt": prompt}
        lang = os.getenv("RESTAURANT_LANGUAGE", "").strip()
        if lang:
            data["language"] = lang
        last = ""
        for attempt in range(3):
            try:
                res = await self.http.post(speech_groq.URL, headers={"Authorization": f"Bearer {key}"}, data=data, files={"file": ("order.wav", wav, "audio/wav")}, timeout=60)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last = str(exc)
            else:
                if res.status_code == 200:
                    result = res.json()
                    segs = [s for s in result.get("segments") or [] if s.get("no_speech_prob", 0) <= 0.6 and s.get("avg_logprob", 0) >= -1.3]
                    text = " ".join(s.get("text", "").strip() for s in segs).strip() if result.get("segments") else str(result.get("text") or "").strip()
                    if speech_groq.echoes_hint(text, prompt, run=4) or norm(text) in NOT_SPEECH or len(norm(text).split()) < 2 and not re.search(r"\d|table|bill", text, re.I):
                        return ""
                    return text
                last = f"HTTP {res.status_code}"
                if res.status_code in (401, 403):
                    raise RestaurantError("Groq refused the API key.", 503)
                if res.status_code < 500 and res.status_code != 429:
                    raise RestaurantError("The audio could not be read.", 422)
            await asyncio.sleep(1.5 * (attempt + 1))
        raise RestaurantError("Speech reading is busy. " + last, 503)

    async def _groq_answer(self, system: str, text: str) -> str | None:
        """The same question to text models on Groq, in turn (RESTAURANT_GROQ_MODEL, default openai/gpt-oss-120b then openai/gpt-oss-20b: about 0.8 s each).
        None when Groq is not set up or none of them answers: then Claude is asked."""
        from . import speech_groq
        key = speech_groq.api_key()
        if not key or self.http is None:
            return None
        for model in [m.strip() for m in os.getenv("RESTAURANT_GROQ_MODEL", "openai/gpt-oss-120b,openai/gpt-oss-20b").split(",") if m.strip()]:
            body = {"model": model, "temperature": 0, "response_format": {"type": "json_object"}, "reasoning_effort": "low",
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": "What was just said: " + text}]}
            try:
                res = await self.http.post("https://api.groq.com/openai/v1/chat/completions", json=body, headers={"Authorization": f"Bearer {key}"}, timeout=20)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Groq order step (%s) failed (%s)", model, type(exc).__name__)
                continue
            if res.status_code == 200:
                try:
                    return str(res.json()["choices"][0]["message"]["content"] or "")
                except Exception:  # noqa: BLE001
                    continue
            logger.warning("Groq order step (%s) answered HTTP %s", model, res.status_code)
        return None

    async def _ops(self, text: str, menu: list[dict[str, Any]], user_id: str) -> dict[str, Any]:
        state = self.store.state(user_id)
        cur = next((o for o in state["open"] if o["id"] == state["current"]), None)
        now = (f"table {cur['table'] or 'not named yet'}; on the bill: " + (", ".join(f"{i['qty']} x {i['name']}" for i in cur["items"]) or "nothing yet")) if cur else "no table is open"
        names = ", ".join(i["name"] + (f" / {i['alt']}" if i.get("alt") else "") for i in relevant_menu(menu, text))[:6000] or "(the menu is empty)"
        system = OPS_SYSTEM.format(menu=names, now=now)
        answer = None
        if os.getenv("RESTAURANT_AI", "groq").strip().lower() != "claude":
            answer = await self._groq_answer(system, text)  # a fast text model on Groq: well under a second
        if answer is None:
            answer = await self.claude.run_custom(f"What was just said: {text}", self._options(system), timeout=60)  # the backup: slower, but works when Groq does not answer
        m = re.search(r"\{.*\}", answer, re.S)
        try:
            ops = clean_ops(json.loads(m.group(0)) if m else {})
        except ValueError:
            return {}
        for a in ops.get("add") or []:  # the model may pick the nearest dish; a dish whose words were not said is shown as said, not guessed
            it = find_item(menu, a["item"], cutoff=0.99)
            heard = norm(text).split()
            if it is not None and not all(_word_in(w, heard) for w in norm(re.sub(r"\([^)]*\)", " ", it["name"])).split() if len(w) >= 3):
                heard_as = spoken_for(it["name"], text)
                if heard_as and find_item(menu, heard_as) is None:
                    a["item"] = heard_as
        return ops

    def _note(self, user_id: str, text: str, changes: list[str], status: str) -> dict[str, Any]:
        entry = {"text": text[:200], "changes": list(changes), "status": status, "at": time.time()}
        log = self._heard.setdefault(user_id, [])
        log.insert(0, entry)
        del log[5:]
        return entry

    def full_state(self, user_id: str) -> dict[str, Any]:
        st = self.store.state(user_id)
        st["heard"] = [dict(e) for e in self._heard.get(user_id, [])]
        return st

    async def refresh_menu(self, user_id: str, max_age: float = 60.0) -> None:
        """If the owner connected an online Excel, read it again (at most once per max_age seconds): a price changed and saved there shows up here."""
        link = self.store.menu_link(user_id)
        if not link.get("url") or time.time() - link.get("checked", 0) < max_age or user_id in self._refreshing:
            return
        self._refreshing.add(user_id)
        try:
            items = parse_menu_xlsx(await fetch_menu_xlsx(self.http, link["url"]))
            self.store.set_menu(user_id, items)
            self.store.set_menu_link(user_id, link["url"], True, "", len(items))
        except RestaurantError as exc:
            self.store.set_menu_link(user_id, link["url"], False, exc.message, link.get("count", 0))  # the old menu stays in use
        except Exception:  # noqa: BLE001
            self.store.set_menu_link(user_id, link["url"], False, "The link could not be read just now.", link.get("count", 0))
        finally:
            self._refreshing.discard(user_id)

    async def connect_link(self, user_id: str, url: str) -> dict[str, Any]:
        url = (url or "").strip()
        if not link_ok(direct_url(url)):
            raise RestaurantError("That link is not a OneDrive, SharePoint or Google Sheets link.", 422)
        items = parse_menu_xlsx(await fetch_menu_xlsx(self.http, url))
        self.store.set_menu(user_id, items)
        self.store.set_menu_link(user_id, url, True, "", len(items))
        return {"count": len(items)}

    async def say(self, user_id: str, text: str, wait: bool = True) -> dict[str, Any]:
        """Words (spoken or typed) in, changes to the orders out. What is plain is understood and saved at once. For an odd word or a correction the model is
        asked: typed lines wait for it (the screen shows the result); spoken lines let it finish in the background, because nobody waits for the voice."""
        text = " ".join(text.split())[:600]
        if not text:
            return {"heard": "", "changes": [], "state": self.full_state(user_id)}
        lock = self._locks.setdefault(user_id, asyncio.Lock())
        await lock.acquire()  # one piece at a time per restaurant, so the order stays in order
        background = False
        try:
            menu = self.store.menu(user_id)
            ops, rest = quick_split(text, menu)
            changes = self.store.apply(user_id, ops) if ops else []
            needs_model = bool(rest) and seems_order_talk(rest, menu)
            entry = None
            if changes or needs_model or seems_order_talk(text, menu):  # chatter is never remembered
                entry = self._note(user_id, text, changes, "working" if needs_model else ("done" if changes else "missed"))
            if needs_model:
                if wait:
                    try:
                        changes = changes + self.store.apply(user_id, await self._ops(rest, menu, user_id))
                    except Exception:
                        entry["status"] = "failed"
                        raise
                    entry.update(changes=list(changes), status="done" if changes else "missed")
                else:
                    task = asyncio.create_task(self._finish(user_id, rest, menu, entry))
                    task.add_done_callback(lambda _t: lock.release())
                    background = True
        finally:
            if not background:
                lock.release()
        return {"heard": text if changes else "", "changes": changes, "state": self.full_state(user_id)}

    async def _finish(self, user_id: str, rest: str, menu: list[dict[str, Any]], entry: dict[str, Any] | None) -> None:
        try:
            more = self.store.apply(user_id, await self._ops(rest, menu, user_id))
            if entry is not None:
                entry["changes"] = list(entry["changes"]) + more
                entry["status"] = "done" if entry["changes"] else "missed"
        except Exception as exc:  # noqa: BLE001 - the plain part is already saved; the waiter can fix the rest by hand
            logger.warning("order step failed: %s", type(exc).__name__)
            if entry is not None:
                entry["status"] = "failed"

    async def listen(self, user_id: str, wav: bytes) -> dict[str, Any]:
        text = await self._stt(wav, self.store.menu(user_id))
        if not text:
            return {"heard": "", "changes": [], "state": self.full_state(user_id)}
        return await self.say(user_id, text, wait=False)
