"""Excel, Word and PowerPoint files for one phone call, and the WhatsApp link.

The rows are the same discussion-log rows the Meetings Agent writes for a meeting (topic, discussion, type, priority, decision, next action,
owner, due date, status), so a call and a meeting read the same way. Text is Tamil script and English (set by the extraction prompt).
"""
from __future__ import annotations

import io
import os
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Any
from urllib.parse import quote

from docx import Document
from docx.shared import Pt, RGBColor
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pptx import Presentation
from pptx.dml.color import RGBColor as PptxColor
from pptx.util import Inches, Pt as PPt

FONT = "Nirmala UI"  # a Windows font that has both Tamil and Latin letters
BLUE = "0078D4"
HEADERS = [("date", "Date"), ("topic", "Topic"), ("summary", "Discussion"), ("type", "Type"), ("priority", "Priority"), ("decision", "Decision"),
           ("next_action", "Next action"), ("owner", "Owner"), ("due_date", "Due"), ("status", "Status")]
IDEA_PREFIXES = ("idea:", "யோசனை:")


def sections(rows: list[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    """Ideas, decisions, action items and other important points, from the extracted rows."""
    out: dict[str, list[dict[str, str]]] = {"ideas": [], "decisions": [], "actions": [], "points": []}
    for r in rows:
        topic = (r.get("topic") or "").strip().lower()
        kind = (r.get("type") or "").strip().lower()
        if topic.startswith(IDEA_PREFIXES):
            out["ideas"].append(r)
        elif kind == "decision":
            out["decisions"].append(r)
        elif kind == "action item":
            out["actions"].append(r)
        else:
            out["points"].append(r)
    return out


def _title(call: dict[str, Any]) -> str:
    return call.get("title") or "Phone call"


def _who(call: dict[str, Any]) -> str:
    bits = [call.get("contact_name") or "", call.get("phone") or ""]
    return " · ".join(b for b in bits if b) or "Unknown caller"


def local_dt(call: dict[str, Any]) -> datetime | None:
    """When the call started, in the person's own time zone (CALL_TZ, default India). The phone sends UTC; a time without a zone is taken as UTC."""
    raw = str(call.get("started_at") or "").strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    try:
        zone: Any = ZoneInfo(os.getenv("CALL_TZ") or "Asia/Kolkata")
    except Exception:  # noqa: BLE001 - no tz database on this machine: India has no daylight saving, so a fixed offset is right
        zone = timezone(timedelta(hours=5, minutes=30))
    return dt.astimezone(zone)


def when_text(call: dict[str, Any]) -> tuple[str, str]:
    """(date, time) as text, for example ("2026-11-28", "15:30")."""
    dt = local_dt(call)
    return (dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M")) if dt else ((call.get("started_at") or "")[:10], "")


def contact_key(call: dict[str, Any]) -> str:
    """Who this conversation was with, as a short stable key: the phone number if there is one (the same person under two names is still one person),
    otherwise the name without emoji and spacing, otherwise "unknown"."""
    digits = re.sub(r"\D", "", call.get("phone") or "")
    if len(digits) >= 7:
        return "p" + digits[-10:]
    name = re.sub(r"[^\w]+", "", (call.get("contact_name") or "").lower(), flags=re.UNICODE)
    return "n" + name[:40] if name else "unknown"


def contact_label(call: dict[str, Any]) -> str:
    """The person's name for the Excel file name: no emoji or characters Windows does not allow."""
    name = re.sub(r"[^\w .\-]+", "", call.get("contact_name") or "", flags=re.UNICODE).strip()
    return name[:40] or (call.get("phone") or "").strip()[:20] or "Unknown contact"


def seed_from_master(master: bytes, call: dict[str, Any]) -> bytes | None:
    """The old single file had everyone in it. When a person gets their own file for the first time, start it with that person's old rows (the old file is left as it is)."""
    try:
        wb = load_workbook(io.BytesIO(master))
        ws = wb[LOG_SHEET] if LOG_SHEET in wb.sheetnames else wb.active
        mine = 0
        for i in range(ws.max_row, 1, -1):
            who = {"contact_name": ws.cell(i, 3).value or "", "phone": str(ws.cell(i, 4).value or "")}
            if contact_key(who) == contact_key(call):
                mine += 1
            else:
                ws.delete_rows(i)
        if not mine:
            return None
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
    except Exception:  # noqa: BLE001 - a damaged old file must never stop new notes
        return None


LOG_SHEET = "Call Log"
LOG_HEADERS = ["Date", "Time", "Contact", "Phone", "Topic", "Discussion", "Type", "Priority", "Decision", "Next action", "Owner", "Due", "Status", "Via"]
LOG_WIDTHS = (12, 8, 22, 16, 34, 60, 14, 10, 34, 34, 16, 14, 14, 16)


ID_COL = 15


def remove_call(existing: bytes, call_id: str) -> bytes:
    """Takes one call's rows out of a person's file (used when the call is moved to another person). Rows without that call's id are never touched."""
    wb = load_workbook(io.BytesIO(existing))
    ws = wb[LOG_SHEET] if LOG_SHEET in wb.sheetnames else wb.active
    for i in range(ws.max_row, 1, -1):
        if call_id and ws.cell(i, ID_COL).value == call_id:
            ws.delete_rows(i)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def via_text(call: dict[str, Any]) -> str:
    """How the conversation happened, for the Via column."""
    return "WhatsApp audio" if call.get("source") == "whatsapp" else "Phone call"


def append_to_log(existing: bytes | None, call: dict[str, Any]) -> bytes:
    """One Excel file PER PERSON the owner talks to: every call or voice message with that person adds its rows (date, time, Via) to the end of it. Nothing already in the file is changed."""
    wb = load_workbook(io.BytesIO(existing)) if existing else Workbook()
    if LOG_SHEET in wb.sheetnames:
        ws = wb[LOG_SHEET]
    else:
        ws = wb.active
        ws.title = LOG_SHEET
        ws.append(LOG_HEADERS)
        for c in ws[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF", name=FONT), PatternFill("solid", fgColor=BLUE)
            c.alignment = Alignment(vertical="center", wrap_text=True)
        for col, width in zip("ABCDEFGHIJKLMN", LOG_WIDTHS):
            ws.column_dimensions[col].width = width
        ws.freeze_panes = "A2"
    if ws.cell(1, len(LOG_HEADERS)).value != "Via":  # a file made before this column existed: add it at the end, nothing else changes
        head = ws.cell(1, len(LOG_HEADERS), "Via")
        head.font, head.fill = Font(bold=True, color="FFFFFF", name=FONT), PatternFill("solid", fgColor=BLUE)
        head.alignment = Alignment(vertical="center", wrap_text=True)
        ws.column_dimensions["N"].width = LOG_WIDTHS[-1]
    if ws.cell(1, ID_COL).value != "ID":  # a hidden column that says which call a row came from, so rows can be moved to another person later
        ws.cell(1, ID_COL, "ID")
        ws.column_dimensions["O"].hidden = True
    date, clock = when_text(call)
    contact, phone = call.get("contact_name") or "", call.get("phone") or ""
    rows = call.get("rows") or [{"topic": _title(call), "summary": call.get("summary", "")}]  # a call with nothing to log still leaves one line
    for r in rows:
        ws.append([date, clock, contact, phone] + [r.get(k, "") for k in ("topic", "summary", "type", "priority", "decision", "next_action", "owner", "due_date", "status")] + [via_text(call)])
        ws.cell(ws.max_row, ID_COL, call.get("id") or "")
        for c in ws[ws.max_row]:
            c.alignment, c.font = Alignment(wrap_text=True, vertical="top"), Font(name=FONT)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _style(doc: Document) -> None:
    st = doc.styles["Normal"]
    st.font.name, st.font.size = FONT, Pt(11)


def build_docx(call: dict[str, Any]) -> bytes:
    doc = Document()
    _style(doc)
    h = doc.add_heading(_title(call), 0)
    for r in h.runs:
        r.font.name, r.font.color.rgb = FONT, RGBColor(0x00, 0x78, 0xD4)
    meta = doc.add_paragraph(f"With: {_who(call)}    Date: {' '.join(when_text(call)).strip()}    "
                             f"Via: {via_text(call)}    Direction: {call.get('direction', '')}")
    meta.runs[0].italic = True
    doc.add_heading("Summary", 1)
    doc.add_paragraph(call.get("summary") or "")
    me, them = call.get("owner_name") or "Me", call.get("contact_name") or call.get("phone") or "The other person"
    doc.add_paragraph(f"Between {me} and {them}.").runs[0].italic = True
    sec = sections(call.get("rows") or [])
    for key, name in (("ideas", "Ideas"), ("decisions", "Decisions")):
        if sec[key]:
            doc.add_heading(name, 1)
            for r in sec[key]:
                p = doc.add_paragraph(style="List Bullet")
                p.add_run((r.get("topic") or "") + ": " if r.get("topic") else "").bold = True
                p.add_run(r.get("decision") or r.get("summary") or "")
    if sec["actions"]:
        doc.add_heading("Action items", 1)
        t = doc.add_table(rows=1, cols=4)
        t.style = "Light Grid Accent 1"
        for c, text in zip(t.rows[0].cells, ("Task", "Owner", "Due", "Priority")):
            c.text = text
        for r in sec["actions"]:
            cells = t.add_row().cells
            for c, text in zip(cells, (r.get("next_action") or r.get("topic") or "", r.get("owner", ""), r.get("due_date", ""), r.get("priority", ""))):
                c.text = text
    if sec["points"]:
        doc.add_heading("Important points", 1)
        for r in sec["points"]:
            p = doc.add_paragraph(style="List Bullet")
            p.add_run((r.get("topic") or "") + ": " if r.get("topic") else "").bold = True
            p.add_run(r.get("summary") or "")
    unread = int((call.get("read") or {}).get("unread") or 0)
    if unread >= 20:  # be honest about what the notes are built on
        gap = doc.add_paragraph(f"Note: about {unread} seconds of the recording had no readable speech (silence, noise or unclear audio), so something said then may be missing.")
        gap.runs[0].italic = True
    dialogue = call.get("dialogue") or []
    if dialogue and any(t.get("speaker") for t in dialogue):
        doc.add_heading("Conversation", 1)
        note = doc.add_paragraph("Who said what is worked out from the words, because the recording is a single channel. A few turns may be attributed to the wrong person.")
        note.runs[0].italic = True
        for t in dialogue:
            p = doc.add_paragraph()
            if t.get("speaker"):
                p.add_run(f"{t.get('speaker')}: ").bold = True
            p.add_run(t.get("text", ""))
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------- the PowerPoint: colourful, one colour per part of the call ----------
NAVY, PAPER, INK = "0A1536", "F4F7FF", "1B2440"
PALETTE = {"ideas": "8B5CF6", "decisions": "2FBF55", "actions": "FF8A00", "points": "2F7DFF"}
TITLES = {"ideas": "Ideas", "decisions": "Decisions", "actions": "Action items", "points": "Important points"}


def _rgb(hex6: str) -> PptxColor:
    return PptxColor(int(hex6[0:2], 16), int(hex6[2:4], 16), int(hex6[4:6], 16))


def build_pptx(call: dict[str, Any]) -> bytes:
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]

    def slide(bg: str):
        sl = prs.slides.add_slide(blank)
        sl.background.fill.solid()
        sl.background.fill.fore_color.rgb = _rgb(bg)
        return sl

    def box(sl, x, y, w, h, fill, shape=MSO_SHAPE.ROUNDED_RECTANGLE, line=None, radius=0.12):
        sh = sl.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
        sh.fill.solid()
        sh.fill.fore_color.rgb = _rgb(fill)
        if line:
            sh.line.color.rgb = _rgb(line)
            sh.line.width = PPt(1.5)
        else:
            sh.line.fill.background()
        sh.shadow.inherit = False
        if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
            sh.adjustments[0] = radius
        return sh

    def text(sl, x, y, w, h, value, size=18, color=INK, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP):
        tb = sl.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        tf = tb.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = anchor
        tf.margin_left = tf.margin_right = Inches(0.08)
        p = tf.paragraphs[0]
        p.alignment = align
        r = p.add_run()
        r.text = value
        r.font.name, r.font.size, r.font.bold = FONT, PPt(size), bold
        r.font.color.rgb = _rgb(color)
        return tb

    def clip(value: str, n: int) -> str:
        value = " ".join(str(value or "").split())
        return value if len(value) <= n else value[: n - 1].rstrip() + "..."

    sec = sections(call.get("rows") or [])
    me, them = call.get("owner_name") or "Me", call.get("contact_name") or call.get("phone") or "The other person"
    date = " ".join(when_text(call)).strip()

    # 1. title: dark, with coloured circles
    s1 = slide(NAVY)
    for (x, y, d, col) in ((9.6, -1.2, 5.2, "2F7DFF"), (11.2, 3.6, 3.6, "8B5CF6"), (-1.0, 5.2, 3.2, "22D3EE"), (7.8, 5.6, 1.6, "FF5AA2")):
        box(s1, x, y, d, d, col, shape=MSO_SHAPE.OVAL)
    box(s1, 0.8, 2.2, 0.18, 2.3, "22D3EE", radius=0.5)
    text(s1, 1.2, 2.0, 9.5, 1.7, clip(_title(call), 70), 44, "FFFFFF", True, anchor=MSO_ANCHOR.MIDDLE)
    text(s1, 1.2, 3.8, 9.5, 0.7, f"{me}  and  {them}", 24, "9FD0FF")
    text(s1, 1.2, 4.5, 9.5, 0.6, date, 18, "C8D4F0")

    # 2. summary: counts as coloured chips
    s2 = slide(PAPER)
    box(s2, 0, 0, 13.333, 1.35, "2F7DFF", shape=MSO_SHAPE.RECTANGLE)
    text(s2, 0.6, 0.25, 12, 0.9, "Summary", 36, "FFFFFF", True, anchor=MSO_ANCHOR.MIDDLE)
    box(s2, 0.6, 1.7, 12.1, 3.0, "FFFFFF", line="C9D8FF")
    text(s2, 0.9, 1.85, 11.5, 2.7, clip(call.get("summary"), 700), 21, INK)
    for i, key in enumerate(("ideas", "decisions", "actions", "points")):
        x = 0.6 + i * 3.08
        box(s2, x, 5.1, 2.9, 1.7, PALETTE[key])
        text(s2, x, 5.2, 2.9, 0.95, str(len(sec[key])), 46, "FFFFFF", True, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
        text(s2, x, 6.1, 2.9, 0.6, TITLES[key], 18, "FFFFFF", False, PP_ALIGN.CENTER)

    # 3. one coloured section per kind, as cards (6 per slide)
    def cards(key: str, entries: list[tuple[str, str]]) -> None:
        col = PALETTE[key]
        for page in range(0, len(entries), 6):
            sl = slide(PAPER)
            box(sl, 0, 0, 13.333, 1.35, col, shape=MSO_SHAPE.RECTANGLE)
            more = f"  ({page // 6 + 1})" if len(entries) > 6 else ""
            text(sl, 0.6, 0.25, 12, 0.9, TITLES[key] + more, 36, "FFFFFF", True, anchor=MSO_ANCHOR.MIDDLE)
            for i, (head, body) in enumerate(entries[page:page + 6]):
                x, y = 0.6 + (i % 2) * 6.15, 1.7 + (i // 2) * 1.85
                box(sl, x, y, 5.95, 1.65, "FFFFFF", line=col)
                box(sl, x, y, 0.16, 1.65, col, shape=MSO_SHAPE.RECTANGLE)
                box(sl, x + 0.3, y + 0.22, 0.6, 0.6, col, shape=MSO_SHAPE.OVAL)
                text(sl, x + 0.3, y + 0.22, 0.6, 0.6, str(page + i + 1), 18, "FFFFFF", True, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
                text(sl, x + 1.0, y + 0.1, 4.8, 0.55, clip(head, 60), 18, INK, True)
                text(sl, x + 1.0, y + 0.62, 4.8, 1.0, clip(body, 120), 14, "55607A")

    cards("ideas", [((r.get("topic") or "").split(":", 1)[-1].strip(), r.get("summary") or "") for r in sec["ideas"]])
    cards("decisions", [(r.get("decision") or r.get("topic") or "", r.get("summary") or "") for r in sec["decisions"]])
    cards("actions", [(r.get("next_action") or r.get("topic") or "",
                       " | ".join(x for x in (r.get("owner"), ("by " + r["due_date"]) if r.get("due_date") else "", r.get("priority")) if x)) for r in sec["actions"]])
    cards("points", [(r.get("topic") or "", r.get("summary") or "") for r in sec["points"]])

    # 4. the conversation as chat bubbles (who said what)
    dialogue = [t for t in (call.get("dialogue") or []) if t.get("speaker")]
    if dialogue:
        for page in range(0, min(len(dialogue), 18), 6):
            sl = slide("EEF2FF")
            box(sl, 0, 0, 13.333, 1.35, "22D3EE", shape=MSO_SHAPE.RECTANGLE)
            text(sl, 0.6, 0.25, 12, 0.9, "Conversation", 36, "0A1536", True, anchor=MSO_ANCHOR.MIDDLE)
            for i, t in enumerate(dialogue[page:page + 6]):
                mine_turn = t["speaker"] == me
                x, y = (6.0 if mine_turn else 0.6), 1.6 + i * 0.93
                box(sl, x, y, 6.7, 0.82, "2F7DFF" if mine_turn else "8B5CF6")
                text(sl, x + 0.1, y, 6.5, 0.82, f"{t['speaker']}: {clip(t['text'], 110)}", 13, "FFFFFF", False, anchor=MSO_ANCHOR.MIDDLE)

    # 5. closing
    s_end = slide(NAVY)
    box(s_end, 5.2, 1.6, 2.9, 2.9, "2F7DFF", shape=MSO_SHAPE.OVAL)
    box(s_end, 5.75, 2.15, 1.8, 1.8, "22D3EE", shape=MSO_SHAPE.OVAL)
    text(s_end, 1.5, 4.8, 10.3, 1.0, "Thank you", 40, "FFFFFF", True, PP_ALIGN.CENTER)
    text(s_end, 1.5, 5.8, 10.3, 0.6, "Notes by DTEK", 18, "9FD0FF", False, PP_ALIGN.CENTER)

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def phone_digits(phone: str, default_country: str = "91") -> str:
    """Digits for wa.me: a number with + keeps its country code; a plain 10-digit number gets the default country code."""
    raw = (phone or "").strip()
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return ""
    if raw.startswith("+") or raw.startswith("00"):
        return digits[2:] if raw.startswith("00") else digits
    if len(digits) == 10:
        return default_country + digits
    if digits.startswith("0") and len(digits) == 11:
        return default_country + digits[1:]
    return digits


def whatsapp_link(phone: str, text: str, default_country: str = "91") -> str:
    """Opens WhatsApp on the phone with the chat and the message ready; the person taps Send (WhatsApp cannot be sent for you)."""
    digits = phone_digits(phone, default_country)
    base = f"https://wa.me/{digits}" if digits else "https://wa.me/"
    return f"{base}?text={quote(text or '')}"
