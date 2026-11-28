"""Excel, Word and PowerPoint files for one phone call, and the WhatsApp link.

The rows are the same discussion-log rows the Meetings Agent writes for a meeting (topic, discussion, type, priority, decision, next action,
owner, due date, status), so a call and a meeting read the same way. Text is Tamil script and English (set by the extraction prompt).
"""
from __future__ import annotations

import io
import re
from typing import Any
from urllib.parse import quote

from docx import Document
from docx.shared import Pt, RGBColor
from openpyxl import Workbook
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


def build_xlsx(call: dict[str, Any]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Discussion Log"
    ws.append([h for _, h in HEADERS])
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF", name=FONT), PatternFill("solid", fgColor=BLUE)
        c.alignment = Alignment(vertical="center", wrap_text=True)
    date = (call.get("started_at") or "")[:10]
    for r in call.get("rows") or []:
        ws.append([date if k == "date" else r.get(k, "") for k, _ in HEADERS])
    for col, width in zip("ABCDEFGHIJ", (12, 34, 60, 14, 10, 34, 34, 16, 14, 14)):
        ws.column_dimensions[col].width = width
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment, c.font = Alignment(wrap_text=True, vertical="top"), Font(name=FONT)
    ws.freeze_panes = "A2"
    info = wb.create_sheet("Call")
    for k, v in (("Title", _title(call)), ("With", _who(call)), ("Date", call.get("started_at", "")), ("Direction", call.get("direction", "")),
                 ("Length (s)", call.get("duration", "")), ("Summary", call.get("summary", ""))):
        info.append([k, v])
    info.column_dimensions["A"].width, info.column_dimensions["B"].width = 14, 100
    tr = wb.create_sheet("Transcript")
    tr.append(["Time (s)", "Text"])
    for ln in call.get("lines") or []:
        tr.append([round(float(ln.get("offset") or 0)), ln.get("text", "")])
    tr.column_dimensions["B"].width = 120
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
    meta = doc.add_paragraph(f"With: {_who(call)}    Date: {(call.get('started_at') or '')[:16].replace('T', ' ')}    "
                             f"Direction: {call.get('direction', '')}")
    meta.runs[0].italic = True
    doc.add_heading("Summary", 1)
    doc.add_paragraph(call.get("summary") or "")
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
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_pptx(call: dict[str, Any]) -> bytes:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)

    def slide(title: str, lines: list[str], layout: int = 1) -> None:
        s = prs.slides.add_slide(prs.slide_layouts[layout])
        s.shapes.title.text = title
        for r in s.shapes.title.text_frame.paragraphs[0].runs:
            r.font.name, r.font.size, r.font.color.rgb = FONT, PPt(34), PptxColor(0x00, 0x78, 0xD4)
        if layout == 1 and len(s.placeholders) > 1:
            body = s.placeholders[1].text_frame
            body.clear()
            for i, line in enumerate(lines[:7] or [""]):
                p = body.paragraphs[0] if i == 0 else body.add_paragraph()
                p.text = line[:260]
                for r in p.runs:
                    r.font.name, r.font.size = FONT, PPt(20)

    s = prs.slides.add_slide(prs.slide_layouts[0])
    s.shapes.title.text = _title(call)
    s.placeholders[1].text = f"{_who(call)}  ·  {(call.get('started_at') or '')[:10]}"
    for ph in (s.shapes.title, s.placeholders[1]):
        for r in ph.text_frame.paragraphs[0].runs:
            r.font.name = FONT
    slide("Summary", [call.get("summary") or ""])
    sec = sections(call.get("rows") or [])
    if sec["ideas"]:
        slide("Ideas", [(r.get("topic") or "").split(":", 1)[-1].strip() + " - " + (r.get("summary") or "") for r in sec["ideas"]])
    if sec["decisions"]:
        slide("Decisions", [r.get("decision") or r.get("summary") or "" for r in sec["decisions"]])
    if sec["actions"]:
        slide("Action items", [f"{r.get('next_action') or r.get('topic')}" + (f"  ({r['owner']})" if r.get("owner") else "") +
                               (f"  by {r['due_date']}" if r.get("due_date") else "") for r in sec["actions"]])
    if sec["points"]:
        slide("Important points", [(r.get("topic") or "") + ": " + (r.get("summary") or "") for r in sec["points"]])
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
