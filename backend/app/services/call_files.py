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
from docx.shared import Inches, Pt, RGBColor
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


def drop_contact(master: bytes, key: str) -> bytes | None:
    """The old single Excel had everyone in it: take one person's rows out (used when that person's data is deleted). None when it was not readable."""
    try:
        wb = load_workbook(io.BytesIO(master))
        ws = wb[LOG_SHEET] if LOG_SHEET in wb.sheetnames else wb.active
        for i in range(ws.max_row, 1, -1):
            if contact_key({"contact_name": ws.cell(i, 3).value or "", "phone": str(ws.cell(i, 4).value or "")}) == key:
                ws.delete_rows(i)
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
    except Exception:  # noqa: BLE001
        return None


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


PROFESSIONS: dict[str, dict[str, Any]] = {
    "general": {"label": "General", "fields": [], "palette": ("0A1536", "2F7DFF")},
    "real_estate": {"label": "Real estate", "palette": ("0B3D3A", "D4A017"), "fields": [
        ("property", "Property or area"), ("budget", "Budget"), ("type", "Property type"), ("size", "Size (BHK or sq ft)"), ("timeline", "When they want to move"),
        ("financing", "Loan or cash"), ("next_viewing", "Next viewing")]},
    "recruiting": {"label": "Recruiting", "palette": ("2B1B54", "8B5CF6"), "fields": [
        ("candidate", "Candidate"), ("role", "Role"), ("employer", "Current employer"), ("current_ctc", "Current CTC"), ("expected_ctc", "Expected CTC"),
        ("notice", "Notice period"), ("skills", "Key skills"), ("stage", "Interview stage")]},
    "contracting": {"label": "Contracting", "palette": ("2A2A2A", "FF8A00"), "fields": [
        ("site", "Site or location"), ("scope", "Work needed"), ("measurements", "Measurements"), ("materials", "Materials"), ("quote_amount", "Quote amount"),
        ("start", "Start date"), ("payment", "Payment terms"), ("site_visit", "Site visit")]},
    "consulting": {"label": "Consulting", "palette": ("0A1536", "22D3EE"), "fields": [
        ("need", "Client need"), ("scope", "Scope"), ("deliverables", "Deliverables"), ("fee", "Fee"), ("timeline", "Timeline"), ("decision_maker", "Decision maker"),
        ("next_step", "Next step")]},
}

LOG_SHEET = "Call Log"
LOG_HEADERS = ["Date", "Time", "Contact", "Phone", "Topic", "Discussion", "Type", "Priority", "Decision", "Next action", "Owner", "Due", "Status", "Via"]
LOG_WIDTHS = (12, 8, 22, 16, 34, 60, 14, 10, 34, 34, 16, 14, 14, 16)


ID_COL = 15
CONV_SHEET = "Conversation"
CONV_HEADERS = ["Date", "Time", "Contact", "Via", "Speaker", "Said", "ID", "Clarity"]
CONV_WIDTHS = (12, 8, 22, 16, 22, 100, 4, 9)


CLARITY_LABELS = {"clear": "Clear", "partly": "Partly clear", "noisy": "Very noisy"}
CLARITY_MARKS = {"clear": "✓", "partly": "~", "noisy": "✗"}
NOISY_TEXT = "The call was too noisy to write word for word. Play the recording to check."


def clarity_of(call: dict[str, Any]) -> dict[str, Any]:
    """How much of the call was understood: {"level": clear | partly | noisy, "percent": 0-100}. From the seconds without readable speech and from the parts marked [unclear]."""
    read = call.get("read") or {}
    secs, unread = float(read.get("seconds") or 0), float(read.get("unread") or 0)
    pct = 100.0 * (1 - min(unread, secs) / secs) if secs > 0 else 100.0
    words = unclear = 0
    for t in call.get("dialogue") or []:
        text = str(t.get("text") or "")
        n_unclear = len(re.findall(r"\[unclear\]", text, re.I))
        unclear += n_unclear
        words += len(re.sub(r"\[unclear\]", " ", text, flags=re.I).split())
    if words + unclear:
        pct *= 1 - unclear / (words + unclear)
    pct = max(0, min(100, round(pct)))
    return {"level": "clear" if pct >= 85 else ("partly" if pct >= 50 else "noisy"), "percent": pct}


def clarity_line(call: dict[str, Any]) -> str:
    cl = call.get("clarity") or {}
    return f"Call clarity: {CLARITY_LABELS[cl['level']]} (about {cl.get('percent', 0)}% understood)" if cl.get("level") in CLARITY_LABELS else ""


def turns_of(call: dict[str, Any]) -> list[tuple[str, str]]:
    """The whole conversation as (speaker, words), in order. When the speakers could not be told apart the words are still all there, with no name.
    A very noisy call has no half-broken sentences: one line says so. A turn that is only [unclear] is left out."""
    if (call.get("clarity") or {}).get("level") == "noisy":
        return [("", NOISY_TEXT)]
    dialogue = [(str(t.get("speaker") or ""), str(t.get("text") or "").strip()) for t in (call.get("dialogue") or [])]
    if not any(text for _, text in dialogue):
        dialogue = [("", str(ln.get("text") or "").strip()) for ln in (call.get("lines") or [])]
    return [(sp, text) for sp, text in dialogue if text and text.strip(" .[]").lower() != "unclear"]


def _speaker_kind(call: dict[str, Any], speaker: str) -> str:
    me = (call.get("owner_name") or "Me").strip().lower()
    return "" if not speaker else ("me" if speaker.strip().lower() in (me, "me") else "them")


def remove_call(existing: bytes, call_id: str) -> bytes:
    """Takes one call's rows out of a person's file (used when the call is moved to another person). Rows without that call's id are never touched."""
    wb = load_workbook(io.BytesIO(existing))
    ws = wb[LOG_SHEET] if LOG_SHEET in wb.sheetnames else wb.active
    for i in range(ws.max_row, 1, -1):
        if call_id and ws.cell(i, ID_COL).value == call_id:
            ws.delete_rows(i)
    if CONV_SHEET in wb.sheetnames:
        cs = wb[CONV_SHEET]
        for i in range(cs.max_row, 1, -1):
            if call_id and cs.cell(i, 7).value == call_id:
                cs.delete_rows(i)
    for name in wb.sheetnames:  # the profession sheet: its last column is the call id
        if name in (LOG_SHEET, CONV_SHEET):
            continue
        other = wb[name]
        if other.cell(1, other.max_column).value == "ID":
            for i in range(other.max_row, 1, -1):
                if call_id and other.cell(i, other.max_column).value == call_id:
                    other.delete_rows(i)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def via_text(call: dict[str, Any]) -> str:
    """How the conversation happened, for the Via column."""
    return {"whatsapp": "WhatsApp audio", "shared": "Shared audio"}.get(call.get("source"), "Phone call")


def _tidy(ws, id_col: int) -> None:
    """Puts the rows of a sheet in the order they happened (date, time; rows of one conversation stay together and in order) and shades each conversation
    in alternating light bands, so conversations are easy to tell apart. Only the order and the shading change, never a value."""
    last = ws.max_row
    if last < 3:
        return
    rows = [[ws.cell(i, c).value for c in range(1, id_col + 1)] for i in range(2, last + 1)]
    order = sorted(range(len(rows)), key=lambda k: (str(rows[k][0] or ""), str(rows[k][1] or "")))  # stable: equal times keep their order
    band, prev = 0, None
    for pos, k in enumerate(order):
        row = rows[k]
        cid = row[id_col - 1] or f"row{k}"
        if prev is not None and cid != prev:
            band ^= 1
        prev = cid
        fill = PatternFill("solid", fgColor="EEF4FB") if band else PatternFill(fill_type=None)
        for c in range(1, id_col + 1):
            cell = ws.cell(pos + 2, c, row[c - 1])
            cell.fill = fill
            cell.alignment, cell.font = Alignment(wrap_text=True, vertical="top"), Font(name=FONT, bold=cell.font.bold if ws.title == CONV_SHEET and c == 5 else False)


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
        for i in range(2, ws.max_row + 1):  # rows made before the column existed were all phone calls
            if ws.cell(i, 1).value:
                ws.cell(i, len(LOG_HEADERS), "Phone call").font = Font(name=FONT)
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
    turns = turns_of(call)
    if turns:  # every word of the conversation, one row per turn, on its own sheet of the same file
        if CONV_SHEET in wb.sheetnames:
            cs = wb[CONV_SHEET]
        else:
            cs = wb.create_sheet(CONV_SHEET)
            cs.append(CONV_HEADERS)
            for c in cs[1]:
                c.font, c.fill = Font(bold=True, color="FFFFFF", name=FONT), PatternFill("solid", fgColor=BLUE)
                c.alignment = Alignment(vertical="center", wrap_text=True)
            for col, width in zip("ABCDEFGH", CONV_WIDTHS):
                cs.column_dimensions[col].width = width
            cs.column_dimensions["G"].hidden = True
            cs.freeze_panes = "A2"
        tint = {"me": "E6F1FD", "them": "F1ECFD", "": "F3F3F3"}
        for speaker, words in turns:
            cs.append([date, clock, contact or phone, via_text(call), speaker or "(not told apart)", words, call.get("id") or "", CLARITY_MARKS.get((call.get("clarity") or {}).get("level"), "")])
            fill = PatternFill("solid", fgColor=tint[_speaker_kind(call, speaker)])
            for c in cs[cs.max_row]:
                c.alignment, c.font, c.fill = Alignment(wrap_text=True, vertical="top"), Font(name=FONT, bold=(c.column == 5)), fill
    _tidy(ws, ID_COL)
    if CONV_SHEET in wb.sheetnames:
        _tidy(wb[CONV_SHEET], 7)
    prof = PROFESSIONS.get(call.get("profession") or "general")
    if prof and prof["fields"] and call.get("fields"):  # the details this profession cares about, one row per call, on their own sheet
        names = [label for _, label in prof["fields"]]
        if prof["label"] in wb.sheetnames:
            ps = wb[prof["label"]]
        else:
            ps = wb.create_sheet(prof["label"])
            ps.append(["Date", "Time", "Contact", *names, "ID"])
            for c in ps[1]:
                c.font, c.fill = Font(bold=True, color="FFFFFF", name=FONT), PatternFill("solid", fgColor=BLUE)
                c.alignment = Alignment(vertical="center", wrap_text=True)
            for i in range(1, len(names) + 4):
                ps.column_dimensions[ps.cell(1, i).column_letter].width = 16 if i > 3 else (12 if i == 1 else 10 if i == 2 else 22)
            ps.column_dimensions[ps.cell(1, len(names) + 4).column_letter].hidden = True
            ps.freeze_panes = "A2"
        ps.append([date, clock, contact or phone, *[call["fields"].get(k, "") for k, _ in prof["fields"]], call.get("id") or ""])
        for c in ps[ps.max_row]:
            c.alignment, c.font = Alignment(wrap_text=True, vertical="top"), Font(name=FONT)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _style(doc: Document) -> None:
    st = doc.styles["Normal"]
    st.font.name, st.font.size = FONT, Pt(11)


def _shade(cell, fill: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    pr.append(shd)


def _length(seconds: int) -> str:
    seconds = int(seconds or 0)
    return f"{seconds // 60} min {seconds % 60:02d} s" if seconds >= 60 else (f"{seconds} s" if seconds else "")


def _conversation_docx(doc: Document, call: dict[str, Any]) -> None:
    """Every turn of the conversation in a two-column table: who, and what they said. Rows are tinted per person."""
    turns = turns_of(call)
    if (call.get("clarity") or {}).get("level") == "noisy":
        doc.add_heading("Conversation", 1)
        doc.add_paragraph(NOISY_TEXT).runs[0].italic = True
        return
    doc.add_heading(f"Conversation ({len(turns)} turns)" if turns else "Conversation", 1)
    if not turns:
        doc.add_paragraph("No speech could be read from this recording.").runs[0].italic = True
        return
    if not any(sp for sp, _ in turns):
        note = "The speakers could not be told apart, so the words are shown in order."
    else:
        note = "Who said what is worked out from the words, because the recording is a single channel. A few turns may be attributed to the wrong person."
    doc.add_paragraph(note).runs[0].italic = True
    table = doc.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    table.autofit = False
    tint = {"me": "E6F1FD", "them": "F1ECFD", "": "F3F3F3"}
    for sp, words in turns:
        a, b = table.add_row().cells
        a.width, b.width = Inches(1.45), Inches(5.35)
        a.text, b.text = "", ""
        ra = a.paragraphs[0].add_run(sp or "-")
        ra.bold, ra.font.name = True, FONT
        rb = b.paragraphs[0].add_run(words)
        rb.font.name = FONT
        fill = tint[_speaker_kind(call, sp)]
        _shade(a, fill)
        _shade(b, fill)


def build_docx(call: dict[str, Any]) -> bytes:
    doc = Document()
    _style(doc)
    h = doc.add_heading(_title(call), 0)
    for r in h.runs:
        r.font.name, r.font.color.rgb = FONT, RGBColor(0x00, 0x78, 0xD4)
    date_text, clock_text = when_text(call)
    facts = [("With", _who(call)), ("Date", date_text), ("Time", clock_text), ("Via", via_text(call)), ("Direction", call.get("direction") or ""), ("Length", _length(call.get("duration")))]
    facts = [(k, v) for k, v in facts if v]
    meta = doc.add_table(rows=2, cols=len(facts))
    meta.style = "Table Grid"
    for i, (k, v) in enumerate(facts):
        top, bottom = meta.rows[0].cells[i], meta.rows[1].cells[i]
        top.text, bottom.text = "", ""
        r = top.paragraphs[0].add_run(k)
        r.bold, r.font.color.rgb, r.font.size, r.font.name = True, RGBColor(0xFF, 0xFF, 0xFF), Pt(9), FONT
        _shade(top, BLUE)
        bottom.paragraphs[0].add_run(v).font.name = FONT
    line = clarity_line(call)
    if line:
        cp = doc.add_paragraph()
        cr = cp.add_run(line)
        cr.bold, cr.font.name = True, FONT
        cr.font.color.rgb = {"clear": RGBColor(0x38, 0x76, 0x1D), "partly": RGBColor(0xB4, 0x5F, 0x06), "noisy": RGBColor(0xCC, 0x00, 0x00)}[call["clarity"]["level"]]
    doc.add_heading("Summary", 1)
    doc.add_paragraph(call.get("summary") or "")
    me, them = call.get("owner_name") or "Me", call.get("contact_name") or call.get("phone") or "The other person"
    doc.add_paragraph(f"Between {me} and {them}.").runs[0].italic = True
    _conversation_docx(doc, call)  # the conversation comes right after the summary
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
    navy, accent = PROFESSIONS.get(call.get("profession") or "general", PROFESSIONS["general"])["palette"]  # a deck style per profession

    # 1. title: dark, with coloured circles
    s1 = slide(navy)
    for (x, y, d, col) in ((9.6, -1.2, 5.2, accent), (11.2, 3.6, 3.6, "8B5CF6"), (-1.0, 5.2, 3.2, "22D3EE"), (7.8, 5.6, 1.6, "FF5AA2")):
        box(s1, x, y, d, d, col, shape=MSO_SHAPE.OVAL)
    box(s1, 0.8, 2.2, 0.18, 2.3, "22D3EE", radius=0.5)
    text(s1, 1.2, 2.0, 9.5, 1.7, clip(_title(call), 70), 44, "FFFFFF", True, anchor=MSO_ANCHOR.MIDDLE)
    text(s1, 1.2, 3.8, 9.5, 0.7, f"{me}  and  {them}", 24, "9FD0FF")
    text(s1, 1.2, 4.5, 9.5, 0.6, date, 18, "C8D4F0")
    if clarity_line(call):
        text(s1, 1.2, 5.1, 9.5, 0.6, clarity_line(call), 16, {"clear": "9BE08A", "partly": "FFD27A", "noisy": "FF9B9B"}[call["clarity"]["level"]], True)

    # 2. summary: counts as coloured chips
    s2 = slide(PAPER)
    box(s2, 0, 0, 13.333, 1.35, accent, shape=MSO_SHAPE.RECTANGLE)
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

    # 4. the whole conversation as chat bubbles (who said what), as many slides as it needs
    turns = turns_of(call)
    if turns:
        per_line = 74  # characters that fit on one line of a bubble
        pieces: list[tuple[str, str]] = []
        for sp, words in turns:  # a very long turn is cut at word ends so it can run over to the next slide
            words = " ".join(words.split())
            while len(words) > 520:
                cut = words.rfind(" ", 0, 520)
                cut = cut if cut > 200 else 520
                pieces.append((sp, words[:cut]))
                words = words[cut:].strip()
            pieces.append((sp, words))
        pages: list[list[tuple[str, str, float]]] = [[]]
        used = 0.0
        for sp, words in pieces:
            lines = max(1, -(-len(words) // per_line))
            h = 0.5 + 0.23 * lines
            if used + h > 5.55 and pages[-1]:
                pages.append([])
                used = 0.0
            pages[-1].append((sp, words, h))
            used += h + 0.1
        for n, page in enumerate(pages[:30], 1):
            sl = slide("EEF2FF")
            box(sl, 0, 0, 13.333, 1.2, "22D3EE", shape=MSO_SHAPE.RECTANGLE)
            text(sl, 0.6, 0.15, 12, 0.9, "Conversation" + (f"  ({n}/{len(pages)})" if len(pages) > 1 else ""), 34, "0A1536", True, anchor=MSO_ANCHOR.MIDDLE)
            y = 1.4
            for sp, words, h in page:
                kind = _speaker_kind(call, sp)
                x, w, fill = (6.2, 6.5, "2F7DFF") if kind == "me" else (0.6, 6.5, "8B5CF6") if kind == "them" else (0.6, 12.1, "5B6B8C")
                box(sl, x, y, w, h, fill)
                tb = sl.shapes.add_textbox(Inches(x + 0.1), Inches(y), Inches(w - 0.2), Inches(h))
                tf = tb.text_frame
                tf.word_wrap = True
                tf.vertical_anchor = MSO_ANCHOR.MIDDLE
                p = tf.paragraphs[0]
                if sp:
                    r1 = p.add_run()
                    r1.text = sp + "  "
                    r1.font.name, r1.font.size, r1.font.bold = FONT, PPt(12), True
                    r1.font.color.rgb = _rgb("DCEBFF")
                r2 = p.add_run()
                r2.text = words
                r2.font.name, r2.font.size = FONT, PPt(14)
                r2.font.color.rgb = _rgb("FFFFFF")
                y += h + 0.1
        if len(pages) > 30:
            sl = slide("EEF2FF")
            text(sl, 0.6, 3.0, 12, 1.2, "The rest of the conversation is in the Word file.", 28, INK, True, PP_ALIGN.CENTER)

    # 5. closing
    s_end = slide(navy)
    box(s_end, 5.2, 1.6, 2.9, 2.9, "2F7DFF", shape=MSO_SHAPE.OVAL)
    box(s_end, 5.75, 2.15, 1.8, 1.8, "22D3EE", shape=MSO_SHAPE.OVAL)
    text(s_end, 1.5, 4.8, 10.3, 1.0, "Thank you", 40, "FFFFFF", True, PP_ALIGN.CENTER)
    text(s_end, 1.5, 5.8, 10.3, 0.6, "Notes by Talkwise", 18, "9FD0FF", False, PP_ALIGN.CENTER)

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
