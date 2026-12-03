"""What a call is worth after it ends: promises, objections, buying signals, appointments, a quote, profession details and a simple score; then the files made
from them (quote, invoice, proposal deck), the one-page client recap, the weekly summary and the CRM export.

The AI steps use a `think(system, user)` function that answers with text (Groq first, Claude as the backup, see CallAgent.think). Nothing here talks to the network itself.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from pptx import Presentation
from pptx.dml.color import RGBColor as PptxColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches as PInches, Pt as PPt

from . import call_files

Think = Callable[[str, str], Awaitable[str]]
FONT = call_files.FONT

TEMPLATES = call_files.PROFESSIONS  # the profession templates (Excel columns, deck colours) live next to the Excel and deck code
LANGUAGES = ("English", "Tamil", "Hindi", "Telugu", "Kannada", "Malayalam", "Bengali", "Marathi", "Gujarati", "Punjabi", "Urdu")
QUOTE_STATES = ("draft", "sent", "accepted", "invoiced", "lost")


def _json(answer: str) -> dict[str, Any]:
    m = re.search(r"\{.*\}", answer or "", re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        data = {}
    return data if isinstance(data, dict) else {}


def _s(v: Any, n: int = 200) -> str:
    return " ".join(str(v or "").split())[:n]


def _num(v: Any) -> float:
    try:
        return max(0.0, min(10_000_000.0, float(re.sub(r"[^\d.]", "", str(v)) or 0)))
    except ValueError:
        return 0.0


def _iso_date(v: Any) -> str:
    try:
        return datetime.strptime(str(v or "")[:10], "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        return ""


# ------------------------------------------------------------------ what the AI finds in a call
INSIGHTS_SYSTEM = "You read phone call transcripts for a small business owner and find what matters. Answer with one JSON object only. Never invent anything that was not said."
INSIGHTS_PROMPT = """This is a phone conversation on {date} (a {weekday}) between the owner ("me", {me}) and {who}. It is speech-to-text, may contain mistakes, and may mix Tamil and English.

Find ONLY what was really said. If nothing fits a key, use an empty list or empty text. Answer ONE JSON object with exactly these keys:
- "promises": [{{"who": "me" or "them", "what": "short sentence", "due": "YYYY-MM-DD or empty"}}]   a promise to do something ("I will send the quote by Friday"). Give a due date only when a day was said or clearly meant; work it out from {date}.
- "objections": [{{"text": "short", "kind": "price" or "timing" or "trust" or "competitor" or "need" or "other"}}]   reasons the other person hesitated ("too expensive", "we will think about it").
- "signals": [{{"text": "short"}}]   buying signals: asks the price, delivery or start date, asks for a quote or proposal, says "let's go", asks about payment.
- "competitors": ["name"]   other companies or options they mentioned.
- "appointments": [{{"title": "short", "date": "YYYY-MM-DD", "time": "HH:MM or empty", "place": "or empty"}}]   a meeting, visit or call that was fixed ("see you Tuesday at 3").
- "quote": {{"needed": true or false, "items": [{{"description": "short", "qty": 1, "price": 0}}], "notes": "short or empty"}}   the work or goods discussed, with the price per unit in rupees as a number ONLY if a price was said (0 when none). needed is true when the other person wants a quote or price.
- "fields": {fields}
- "coaching": ["at most 3 short, kind tips for me on how I handled the call: asking questions, talking less, closing, next step"]
- "interest": "high" or "medium" or "low"   how interested the other person sounded.

LANGUAGE: write text values ONLY in Tamil script and English (the language the people spoke), never Tanglish. English words stay in English letters. Names stay as said. Dates and times stay as digits.

Transcript:
{transcript}
"""


def fields_hint(profession: str) -> str:
    fields = TEMPLATES.get(profession, TEMPLATES["general"])["fields"]
    if not fields:
        return "{}"
    return "{" + ", ".join(f'"{k}": "{label}, or empty"' for k, label in fields) + "}"


def clean_insights(raw: dict[str, Any], profession: str) -> dict[str, Any]:
    """Whatever the AI returned, made safe: right types, short strings, valid dates."""
    out: dict[str, Any] = {"promises": [], "objections": [], "signals": [], "competitors": [], "appointments": [], "fields": {}, "coaching": [], "interest": ""}
    for p in (raw.get("promises") or [])[:12]:
        if isinstance(p, dict) and _s(p.get("what")):
            out["promises"].append({"who": "them" if str(p.get("who")).lower() == "them" else "me", "what": _s(p["what"], 160), "due": _iso_date(p.get("due")), "done": False})
    for o in (raw.get("objections") or [])[:8]:
        if isinstance(o, dict) and _s(o.get("text")):
            kind = str(o.get("kind") or "other").lower()
            out["objections"].append({"text": _s(o["text"], 160), "kind": kind if kind in ("price", "timing", "trust", "competitor", "need") else "other"})
    out["signals"] = [{"text": _s(x.get("text") if isinstance(x, dict) else x, 160)} for x in (raw.get("signals") or [])[:8] if _s(x.get("text") if isinstance(x, dict) else x)]
    out["competitors"] = [_s(x, 60) for x in (raw.get("competitors") or [])[:6] if _s(x, 60)]
    for a in (raw.get("appointments") or [])[:4]:
        if isinstance(a, dict) and _iso_date(a.get("date")):
            t = _s(a.get("time"), 5)
            out["appointments"].append({"title": _s(a.get("title"), 100) or "Meeting", "date": _iso_date(a["date"]), "time": t if re.fullmatch(r"\d{2}:\d{2}", t) else "", "place": _s(a.get("place"), 100)})
    allowed = {k for k, _ in TEMPLATES.get(profession, TEMPLATES["general"])["fields"]}
    out["fields"] = {k: _s(v, 160) for k, v in (raw.get("fields") or {}).items() if k in allowed and _s(v)} if isinstance(raw.get("fields"), dict) else {}
    out["coaching"] = [_s(x, 200) for x in (raw.get("coaching") or [])[:3] if _s(x, 200)]
    out["interest"] = str(raw.get("interest") or "").lower() if str(raw.get("interest") or "").lower() in ("high", "medium", "low") else ""
    q = raw.get("quote") if isinstance(raw.get("quote"), dict) else {}
    items = [{"description": _s(i.get("description"), 120), "qty": max(1.0, min(100000.0, _num(i.get("qty")) or 1.0)), "price": _num(i.get("price"))}
             for i in (q.get("items") or [])[:25] if isinstance(i, dict) and _s(i.get("description"))]
    out["quote"] = {"needed": bool(q.get("needed")) or bool(items), "items": items, "notes": _s(q.get("notes"), 300)}
    return out


def call_score(call: dict[str, Any]) -> dict[str, Any] | None:
    """A plain score from who spoke how much (needs the speakers told apart): the share of words I spoke, my questions, my longest stretch."""
    me = (call.get("owner_name") or "Me").strip().lower()
    mine, theirs, questions, longest = 0, 0, 0, 0
    for t in call.get("dialogue") or []:
        sp = (t.get("speaker") or "").strip().lower()
        text = str(t.get("text") or "")
        words = len(text.split())
        if not sp:
            continue
        if sp in (me, "me"):
            mine += words
            questions += text.count("?")
            longest = max(longest, words)
        else:
            theirs += words
    if mine + theirs < 20:
        return None
    pct = round(100 * mine / (mine + theirs))
    tip = "Good balance." if 30 <= pct <= 55 else ("You spoke a lot: ask more and listen." if pct > 55 else "You spoke little: guide the call and ask for the next step.")
    return {"talk_pct": pct, "questions": questions, "longest_words": longest, "tip": tip}


async def analyze(think: Think, call: dict[str, Any], profession: str) -> dict[str, Any]:
    d = call["started_at"][:10]
    try:
        weekday = datetime.strptime(d, "%Y-%m-%d").strftime("%A")
    except ValueError:
        weekday = ""
    transcript = "\n".join(f"{t['speaker']}: {t['text']}" if t.get("speaker") else str(t.get("text", "")) for t in (call.get("dialogue") or call.get("lines") or []))[:40000]
    prompt = INSIGHTS_PROMPT.format(date=d, weekday=weekday, me=call.get("owner_name") or "Me", who=call.get("contact_name") or call.get("phone") or "the other person",
                                    fields=fields_hint(profession), transcript=transcript)
    out = clean_insights(_json(await think(INSIGHTS_SYSTEM, prompt)), profession)
    out["score"] = call_score(call)
    return out


# ------------------------------------------------------------------ quote and invoice
def money(v: float, currency: str = "Rs") -> str:
    """$1,250.00, £1,250.00, €1,250.00; for rupees Rs 1,25,000.00 with Indian digit grouping; any other code as "AED 1,250.00"."""
    cur = (currency or "Rs").strip()
    if cur in ("Rs", "₹", "INR"):
        whole, dec = f"{v:.2f}".split(".")
        if len(whole) > 3:
            whole = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", whole[:-3]) + "," + whole[-3:]
        return f"{cur} {whole}.{dec}"
    return f"{cur}{v:,.2f}" if cur in ("$", "£", "€", "¥") else f"{cur} {v:,.2f}"


def fmt_date(iso: str, style: str = "DMY") -> str:
    """2026-12-03 as 03/12/2026 (UK, India), 12/03/2026 (US) or 2026-12-03."""
    try:
        d = datetime.strptime(iso[:10], "%Y-%m-%d")
    except ValueError:
        return iso
    return d.strftime({"MDY": "%m/%d/%Y", "ISO": "%Y-%m-%d"}.get(style, "%d/%m/%Y"))


def quote_totals(items: list[dict[str, Any]], gst_percent: float) -> dict[str, float]:
    sub = round(sum(float(i["qty"]) * float(i["price"]) for i in items), 2)
    gst = round(sub * gst_percent / 100, 2)
    return {"subtotal": sub, "gst": gst, "total": round(sub + gst, 2)}


def clean_quote_items(items: Any) -> list[dict[str, Any]]:
    out = []
    for i in (items or [])[:40]:
        if isinstance(i, dict) and _s(i.get("description")):
            out.append({"description": _s(i["description"], 120), "qty": max(0.01, min(100000.0, _num(i.get("qty")) or 1.0)), "price": _num(i.get("price"))})
    return out


def _hex_rgb(h: str) -> RGBColor:
    h = h.lstrip("#")
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _shade(cell, fill: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill.lstrip("#"))
    cell._tc.get_or_add_tcPr().append(shd)


def _paper(kind: str, call: dict[str, Any], ws: dict[str, Any], logo: bytes | None, number: str, items: list[dict[str, Any]], notes: str = "", due_text: str = "") -> bytes:
    """A quote or an invoice as a Word document: logo and business on top, who it is for, the items, the totals, terms and the payment link."""
    doc = Document()
    doc.styles["Normal"].font.name, doc.styles["Normal"].font.size = FONT, Pt(10.5)
    brand = ws.get("brand_color") or "#0078D4"
    head = doc.add_table(rows=1, cols=2)
    left, right = head.rows[0].cells
    if logo:
        left.paragraphs[0].add_run().add_picture(io.BytesIO(logo), height=Inches(0.8))
    biz = left.add_paragraph()
    r = biz.add_run(ws.get("business_name") or "Your business")
    r.bold, r.font.size, r.font.color.rgb = True, Pt(15), _hex_rgb(brand)
    for line in (ws.get("tagline"), ws.get("address"), ("Phone " + ws["phone"]) if ws.get("phone") else "", ws.get("email")):
        if line:
            p = left.add_paragraph(str(line))
            p.runs[0].font.size = Pt(9)
    title = right.paragraphs[0]
    title.alignment = 2
    t = title.add_run(kind.upper())
    t.bold, t.font.size, t.font.color.rgb = True, Pt(26), _hex_rgb(brand)
    d = fmt_date(call_files.when_text(call)[0] or datetime.now().strftime("%Y-%m-%d"), ws.get("date_format") or "DMY")
    for k, v in (("No.", number), ("Date", d), (due_text.split(":")[0] if due_text else "", due_text.split(":", 1)[1].strip() if ":" in due_text else "")):
        if k and v:
            p = right.add_paragraph(f"{k}: {v}")
            p.alignment = 2
    doc.add_paragraph()
    who = doc.add_paragraph()
    who.add_run("Prepared for\n").font.size = Pt(9)
    w = who.add_run(call.get("contact_name") or call.get("phone") or "Customer")
    w.bold, w.font.size = True, Pt(13)
    if call.get("contact_name") and call.get("phone"):
        who.add_run("\n" + call["phone"])
    table = doc.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    for c, text in zip(table.rows[0].cells, ("#", "Description", "Qty", "Rate", "Amount")):
        c.text = ""
        run = c.paragraphs[0].add_run(text)
        run.bold, run.font.color.rgb = True, RGBColor(255, 255, 255)
        _shade(c, brand)
    cur = ws.get("currency") or "Rs"
    for n, i in enumerate(items, 1):
        cells = table.add_row().cells
        vals = (str(n), i["description"], f"{i['qty']:g}", money(i["price"], cur) if i["price"] else "To be confirmed", money(i["qty"] * i["price"], cur) if i["price"] else "-")
        for c, v in zip(cells, vals):
            c.text = v
        for c in cells[2:]:
            c.paragraphs[0].alignment = 2
    tot = quote_totals(items, float(ws.get("gst_percent") or 0))
    doc.add_paragraph()
    tax_name = f"{ws.get('tax_label') or 'Tax'} {ws.get('gst_percent', 0):g}%"
    for label, val, bold in (("Sub total", tot["subtotal"], False), (tax_name, tot["gst"], False), ("Total", tot["total"], True)):
        if label == tax_name and not ws.get("gst_percent"):
            continue
        p = doc.add_paragraph()
        p.alignment = 2
        run = p.add_run(f"{label}:  {money(val, cur)}")
        run.bold = bold
        run.font.size = Pt(14 if bold else 10.5)
    if notes:
        doc.add_paragraph().add_run("Notes\n").bold = True
        doc.add_paragraph(notes)
    if ws.get("terms"):
        p = doc.add_paragraph()
        p.add_run("Terms: ").bold = True
        p.add_run(ws["terms"])
    if ws.get("payment_link"):
        p = doc.add_paragraph()
        p.add_run("Pay or accept online: ").bold = True
        p.add_run(ws["payment_link"])
    thanks = doc.add_paragraph("Thank you for your business.")
    thanks.runs[0].italic = True
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_quote_docx(call: dict[str, Any], ws: dict[str, Any], logo: bytes | None, number: str, items: list[dict[str, Any]], notes: str = "") -> bytes:
    return _paper("Quote", call, ws, logo, number, items, notes, "Valid for: 15 days")


def build_invoice_docx(call: dict[str, Any], ws: dict[str, Any], logo: bytes | None, number: str, items: list[dict[str, Any]], notes: str = "", quote_no: str = "") -> bytes:
    return _paper("Invoice", call, ws, logo, number, items, (f"Against quote {quote_no}. " if quote_no else "") + notes, "Payment due: on receipt")


# ------------------------------------------------------------------ the proposal deck, with the owner's logo and colours
PROPOSAL_SYSTEM = "You write short, clear client proposals for a small business owner from a phone call. Answer with one JSON object only. Use only facts from the call."
PROPOSAL_PROMPT = """Write the text for a client proposal deck, from this call between the owner ({me}, business: {business}) and {who}.
Answer ONE JSON object with exactly these keys:
- "headline": one line for the cover (what we will do for them)
- "understanding": 3 to 4 short bullets: what the client needs, in their own words
- "solution": 3 to 5 short bullets: what we propose
- "deliverables": 3 to 6 short bullets: what they get
- "timeline": [{{"phase": "short", "when": "short, only if a time was discussed, else empty"}}]  (2 to 4 phases)
- "assumptions": up to 3 short bullets (only if needed)
- "next_steps": 2 to 4 short bullets
Write in the language of the call (Tamil script or English, never Tanglish). Do not invent prices or dates.

Call summary: {summary}
What was found in the call: {facts}
Transcript:
{transcript}
"""


def clean_proposal(raw: dict[str, Any], call: dict[str, Any]) -> dict[str, Any]:
    def bullets(k: str, n: int) -> list[str]:
        return [_s(x, 180) for x in (raw.get(k) or [])[:n] if _s(x, 180)]

    return {"headline": _s(raw.get("headline"), 160) or call.get("title") or "Proposal", "understanding": bullets("understanding", 4) or [call.get("summary", "")[:180]],
            "solution": bullets("solution", 5), "deliverables": bullets("deliverables", 6),
            "timeline": [{"phase": _s(t.get("phase"), 80), "when": _s(t.get("when"), 60)} for t in (raw.get("timeline") or [])[:4] if isinstance(t, dict) and _s(t.get("phase"), 80)],
            "assumptions": bullets("assumptions", 3), "next_steps": bullets("next_steps", 4) or ["Confirm the quote", "Agree the start date"]}


async def proposal_content(think: Think, call: dict[str, Any], ws: dict[str, Any]) -> dict[str, Any]:
    facts = json.dumps({k: (call.get("insights") or {}).get(k) for k in ("promises", "objections", "signals", "appointments")}, ensure_ascii=False)[:1500]
    transcript = "\n".join(f"{t['speaker']}: {t['text']}" if t.get("speaker") else str(t.get("text", "")) for t in (call.get("dialogue") or call.get("lines") or []))[:30000]
    prompt = PROPOSAL_PROMPT.format(me=call.get("owner_name") or "me", business=ws.get("business_name") or "my business", who=call.get("contact_name") or call.get("phone") or "the client",
                                    summary=call.get("summary", ""), facts=facts, transcript=transcript)
    return clean_proposal(_json(await think(PROPOSAL_SYSTEM, prompt)), call)


def build_proposal_pptx(call: dict[str, Any], ws: dict[str, Any], logo: bytes | None, content: dict[str, Any], items: list[dict[str, Any]]) -> bytes:
    brand = (ws.get("brand_color") or "#0078D4").lstrip("#")
    dark = TEMPLATES.get(ws.get("profession"), TEMPLATES["general"])["palette"][0]
    prs = Presentation()
    prs.slide_width, prs.slide_height = PInches(13.333), PInches(7.5)
    blank = prs.slide_layouts[6]
    rgb = lambda h: PptxColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))  # noqa: E731

    def slide(bg: str):
        sl = prs.slides.add_slide(blank)
        sl.background.fill.solid()
        sl.background.fill.fore_color.rgb = rgb(bg)
        return sl

    def rect(sl, x, y, w, h, fill, shape=MSO_SHAPE.RECTANGLE):
        sh = sl.shapes.add_shape(shape, PInches(x), PInches(y), PInches(w), PInches(h))
        sh.fill.solid()
        sh.fill.fore_color.rgb = rgb(fill)
        sh.line.fill.background()
        sh.shadow.inherit = False
        return sh

    def text(sl, x, y, w, h, value, size=18, color="1B2440", bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP):
        tb = sl.shapes.add_textbox(PInches(x), PInches(y), PInches(w), PInches(h))
        tf = tb.text_frame
        tf.word_wrap, tf.vertical_anchor = True, anchor
        p = tf.paragraphs[0]
        p.alignment = align
        r = p.add_run()
        r.text = value
        r.font.name, r.font.size, r.font.bold = FONT, PPt(size), bold
        r.font.color.rgb = rgb(color)

    def bullets_slide(title: str, points: list[str]):
        sl = slide("F7F9FC")
        rect(sl, 0, 0, 13.333, 1.25, brand)
        text(sl, 0.7, 0.2, 11.5, 0.9, title, 34, "FFFFFF", True, anchor=MSO_ANCHOR.MIDDLE)
        for i, pt in enumerate(points[:6]):
            y = 1.7 + i * 0.85
            rect(sl, 0.8, y + 0.12, 0.28, 0.28, brand, MSO_SHAPE.OVAL)
            text(sl, 1.3, y, 11, 0.8, pt, 20, "1B2440")
        if logo:
            sl.shapes.add_picture(io.BytesIO(logo), PInches(11.9), PInches(6.5), height=PInches(0.7))

    who = call.get("contact_name") or call.get("phone") or "you"
    cover = slide(dark)
    rect(cover, 0, 0, 0.35, 7.5, brand)
    if logo:
        cover.shapes.add_picture(io.BytesIO(logo), PInches(0.9), PInches(0.7), height=PInches(1.1))
    text(cover, 0.9, 2.3, 11.5, 0.6, (ws.get("business_name") or "").upper(), 18, brand, True)
    text(cover, 0.9, 2.9, 11.5, 1.6, f"Proposal for {who}", 46, "FFFFFF", True)
    text(cover, 0.9, 4.5, 11.5, 1.0, content["headline"], 22, "C8D4F0")
    text(cover, 0.9, 6.4, 11.5, 0.5, " · ".join(x for x in (fmt_date(call_files.when_text(call)[0], ws.get("date_format") or "DMY"), ws.get("phone"), ws.get("email")) if x), 14, "9FB0D0")
    bullets_slide("What we heard", content["understanding"])
    if content["solution"]:
        bullets_slide("Our proposal", content["solution"])
    if content["deliverables"]:
        bullets_slide("What you get", content["deliverables"])
    if content["timeline"]:
        sl = slide("F7F9FC")
        rect(sl, 0, 0, 13.333, 1.25, brand)
        text(sl, 0.7, 0.2, 11.5, 0.9, "Timeline", 34, "FFFFFF", True, anchor=MSO_ANCHOR.MIDDLE)
        n = len(content["timeline"])
        for i, t in enumerate(content["timeline"]):
            x = 0.8 + i * (11.7 / n)
            rect(sl, x, 3.1, 11.0 / n, 0.12, brand)
            rect(sl, x, 2.95, 0.42, 0.42, brand, MSO_SHAPE.OVAL)
            text(sl, x, 3.6, 11.0 / n, 1.0, t["phase"], 20, "1B2440", True)
            text(sl, x, 4.4, 11.0 / n, 0.8, t["when"], 16, "55607A")
    sl = slide("F7F9FC")
    rect(sl, 0, 0, 13.333, 1.25, brand)
    text(sl, 0.7, 0.2, 11.5, 0.9, "Investment", 34, "FFFFFF", True, anchor=MSO_ANCHOR.MIDDLE)
    cur = ws.get("currency") or "Rs"
    priced = [i for i in items if i["price"]]
    if priced:
        tot = quote_totals(items, float(ws.get("gst_percent") or 0))
        rows = len(items) + 1 + (2 if ws.get("gst_percent") else 1)
        tbl = sl.shapes.add_table(rows, 3, PInches(0.9), PInches(1.7), PInches(11.5), PInches(0.5 * rows)).table
        for c, h in enumerate(("Item", "Qty", "Amount")):
            tbl.cell(0, c).text = h
        for r, i in enumerate(items, 1):
            tbl.cell(r, 0).text, tbl.cell(r, 1).text = i["description"], f"{i['qty']:g}"
            tbl.cell(r, 2).text = money(i["qty"] * i["price"], cur) if i["price"] else "To be confirmed"
        r = len(items) + 1
        if ws.get("gst_percent"):
            tbl.cell(r, 0).text, tbl.cell(r, 2).text = f"{ws.get('tax_label') or 'Tax'} {ws['gst_percent']:g}%", money(tot["gst"], cur)
            r += 1
        tbl.cell(r, 0).text, tbl.cell(r, 2).text = "Total", money(tot["total"], cur)
        for row in tbl.rows:
            for cell in row.cells:
                for p in cell.text_frame.paragraphs:
                    for run in p.runs:
                        run.font.name, run.font.size = FONT, PPt(16)
    else:
        text(sl, 0.9, 2.4, 11.5, 1.2, "The price will be confirmed in the quote.", 26, "1B2440", True)
    if ws.get("payment_link"):
        text(sl, 0.9, 6.5, 11.5, 0.5, "Pay or accept online: " + ws["payment_link"], 14, "55607A")
    bullets_slide("Next steps", content["next_steps"] + [f"Assumption: {a}" for a in content["assumptions"]])
    end = slide(dark)
    rect(end, 0, 0, 0.35, 7.5, brand)
    if logo:
        end.shapes.add_picture(io.BytesIO(logo), PInches(5.9), PInches(1.4), height=PInches(1.3))
    text(end, 1.5, 3.2, 10.3, 1.0, "Thank you", 48, "FFFFFF", True, PP_ALIGN.CENTER)
    text(end, 1.5, 4.4, 10.3, 0.6, ws.get("business_name") or "", 22, brand, True, PP_ALIGN.CENTER)
    text(end, 1.5, 5.1, 10.3, 0.6, " · ".join(x for x in (ws.get("phone"), ws.get("email")) if x), 16, "C8D4F0", False, PP_ALIGN.CENTER)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ other AI steps: client recap, message in another language, chasing text
RECAP_SYSTEM = "You prepare a one-page briefing about a client for a small business owner, from their earlier calls. Answer with one JSON object only. Use only the facts given."
RECAP_PROMPT = """Earlier calls with {who} (newest first):
{calls}

Answer ONE JSON object with exactly these keys:
- "headline": one line: who they are to me and where things stand
- "history": 3 to 6 short bullets, oldest to newest, with dates
- "open_items": short bullets of what is still open (promises, quotes, questions)
- "notes": up to 4 short bullets: what they care about, objections, preferences
- "opening": one sentence I could say to start the next call
Write in the language of the calls (Tamil script or English, never Tanglish)."""
TRANSLATE_SYSTEM = "You translate short business messages. Answer with one JSON object only."
CHASE_SYSTEM = "You write a short, polite WhatsApp message. Answer with one JSON object only."


def _call_line(c: dict[str, Any]) -> str:
    ins = c.get("insights") or {}
    prom = "; ".join(f"{'I' if p['who'] == 'me' else 'they'} promised: {p['what']}{' by ' + p['due'] if p.get('due') else ''}{' (done)' if p.get('done') else ''}" for p in c.get("promises") or [])
    obj = "; ".join(o["text"] for o in ins.get("objections") or [])
    q = c.get("quote") or {}
    return (f"- {c['started_at'][:10]}: {c.get('title', '')}. {c.get('summary', '')}" + (f" Promises: {prom}." if prom else "") + (f" Objections: {obj}." if obj else "")
            + (f" Quote {q.get('no', '')} is {q.get('status')}." if q.get("status") else ""))


def plain_recap(calls: list[dict[str, Any]]) -> dict[str, Any]:
    """Used when no AI answers: the recap is simply the earlier calls' own summaries."""
    return {"headline": f"{len(calls)} earlier call{'s' if len(calls) != 1 else ''}", "history": [f"{c['started_at'][:10]}: {c.get('title', '')}" for c in reversed(calls[:6])],
            "open_items": [f"{p['what']}" for c in calls for p in c.get("promises") or [] if not p.get("done")][:6], "notes": [], "opening": ""}


async def client_recap(think: Think, who: str, calls: list[dict[str, Any]]) -> dict[str, Any]:
    prompt = RECAP_PROMPT.format(who=who, calls="\n".join(_call_line(c) for c in calls[:12]))
    raw = _json(await think(RECAP_SYSTEM, prompt))

    def lst(k: str, n: int) -> list[str]:
        return [_s(x, 220) for x in (raw.get(k) or [])[:n] if _s(x, 220)]

    out = {"headline": _s(raw.get("headline"), 200), "history": lst("history", 6), "open_items": lst("open_items", 8), "notes": lst("notes", 4), "opening": _s(raw.get("opening"), 220)}
    return out if out["headline"] or out["history"] else plain_recap(calls)


async def translate(think: Think, text: str, language: str, summary: str = "") -> dict[str, str]:
    prompt = (f"Translate into {language}. Keep names, numbers, dates and links exactly. Same friendly, short tone. Plain text.\n"
              f'Answer JSON: {{"message": "...", "summary": "..."}} (summary only if given, else empty).\n\nMessage:\n{text}\n\nSummary:\n{summary}')
    raw = _json(await think(TRANSLATE_SYSTEM, prompt))
    return {"message": _s(raw.get("message"), 1500) if raw.get("message") else "", "summary": _s(raw.get("summary"), 2200) if raw.get("summary") else ""}


async def chase_text(think: Think, call: dict[str, Any], ws: dict[str, Any]) -> str:
    q = call.get("quote") or {}
    cur = ws.get("currency") or "Rs"
    tot = quote_totals(q.get("items") or [], float(ws.get("gst_percent") or 0))["total"] if q.get("items") else 0
    fallback = (f"Hi {call.get('contact_name') or ''}, just checking if you had a chance to look at the quote{(' ' + q['no']) if q.get('no') else ''}"
                f"{(' (' + money(tot, cur) + ')') if tot else ''}. Happy to answer any questions." + (f" You can accept or pay here: {ws['payment_link']}" if ws.get("payment_link") else "")).replace("Hi ,", "Hi,")
    prompt = (f'Write a short, polite WhatsApp follow-up from me to {call.get("contact_name") or "the client"} about the quote I sent. Mention the quote number {q.get("no", "")} and the total '
              f'{money(tot, cur) if tot else "(unknown)"}. Do not pressure. At most 3 lines, in the language of the call ({call.get("summary", "")[:200]}). '
              + (f'End with this link on its own line: {ws["payment_link"]}. ' if ws.get("payment_link") else "") + 'Answer JSON: {"message": "..."}')
    try:
        msg = _s(_json(await think(CHASE_SYSTEM, prompt)).get("message"), 700)
    except Exception:  # noqa: BLE001
        msg = ""
    return msg or fallback


# ------------------------------------------------------------------ the weekly summary and the CRM export
def weekly_summary(calls: list[dict[str, Any]], now: datetime | None = None) -> dict[str, Any]:
    """The last 7 days at a glance: calls, promises outstanding, quotes waiting, deals at risk. Plain counting, no AI."""
    now = now or datetime.now()
    since = (now - timedelta(days=7)).strftime("%Y-%m-%d")
    today = now.strftime("%Y-%m-%d")
    week = [c for c in calls if c.get("status") == "done" and (c.get("started_at") or "")[:10] >= since]
    mins = round(sum(int(c.get("duration") or 0) for c in week) / 60)
    people = {call_files.contact_key(c) for c in week}
    open_me, open_them, overdue = [], [], []
    for c in calls:
        if c.get("status") != "done":
            continue
        for p in c.get("promises") or []:
            if p.get("done"):
                continue
            row = {"call": c["id"], "who": c.get("contact_name") or c.get("phone") or "Unknown", "what": p["what"], "due": p.get("due", "")}
            (open_me if p["who"] == "me" else open_them).append(row)
            if p.get("due") and p["due"] < today:
                overdue.append(row | {"by": p["who"]})
    pending, risk = [], []
    for c in calls:
        q = c.get("quote") or {}
        if c.get("status") != "done" or q.get("status") not in ("draft", "sent"):
            continue
        age = (now - datetime.strptime(q.get("sent_at") or q.get("created") or today, "%Y-%m-%d")).days if (q.get("sent_at") or q.get("created")) else 0
        row = {"call": c["id"], "who": c.get("contact_name") or c.get("phone") or "Unknown", "no": q.get("no", ""), "status": q["status"], "days": age}
        pending.append(row)
        if (q["status"] == "sent" and age >= 3) or (q["status"] == "draft" and age >= 2):
            risk.append(row | {"why": f"Quote {q.get('no', '')} {'sent' if q['status'] == 'sent' else 'not sent yet'} {age} days ago, no answer"})
    for c in week:
        kinds = {o["kind"] for o in (c.get("insights") or {}).get("objections") or []}
        if "price" in kinds and (c.get("quote") or {}).get("status") not in ("accepted", "invoiced"):
            risk.append({"call": c["id"], "who": c.get("contact_name") or c.get("phone") or "Unknown", "why": "Said the price is too high and has not accepted a quote"})
    objections: dict[str, int] = {}
    for c in week:
        for o in (c.get("insights") or {}).get("objections") or []:
            objections[o["kind"]] = objections.get(o["kind"], 0) + 1
    return {"from": since, "to": today, "calls": len(week), "minutes": mins, "people": len(people), "whatsapp": sum(1 for c in week if c.get("source") == "whatsapp"),
            "promises_me": open_me[:20], "promises_them": open_them[:20], "overdue": overdue[:20], "quotes_pending": pending[:20], "at_risk": risk[:20],
            "objections": objections, "accepted": sum(1 for c in calls if (c.get("quote") or {}).get("status") in ("accepted", "invoiced") and ((c.get("quote") or {}).get("updated") or "") >= since)}


def weekly_text(w: dict[str, Any]) -> str:
    lines = [f"Weekly summary ({w['from']} to {w['to']})", "", f"Calls: {w['calls']}  ·  {w['minutes']} minutes  ·  {w['people']} people  ·  {w['whatsapp']} WhatsApp audios", ""]

    def block(title: str, rows: list[dict[str, Any]], fmt) -> None:
        lines.append(f"{title}: {len(rows)}")
        lines.extend("  - " + fmt(r) for r in rows[:8])
        lines.append("")

    block("Promises I still owe", w["promises_me"], lambda r: f"{r['who']}: {r['what']}" + (f" (due {r['due']})" if r["due"] else ""))
    block("Promises others owe me", w["promises_them"], lambda r: f"{r['who']}: {r['what']}" + (f" (due {r['due']})" if r["due"] else ""))
    block("Quotes waiting", w["quotes_pending"], lambda r: f"{r['who']}: {r['no']} {r['status']} {r['days']} days")
    block("Deals at risk", w["at_risk"], lambda r: f"{r['who']}: {r['why']}")
    if w["objections"]:
        lines.append("Objections heard: " + ", ".join(f"{k} {v}" for k, v in w["objections"].items()))
    return "\n".join(lines).strip()


CRM_PRESETS = {
    "hubspot": ["First Name", "Last Name", "Phone Number", "Call Date", "Call Title", "Call Notes", "Next Step", "Quote Status", "Lifecycle Stage"],
    "zoho": ["First Name", "Last Name", "Phone", "Description", "Last Activity Time", "Lead Status", "Subject", "Next Step"],
    "sheets": ["Date", "Time", "Contact", "Phone", "Via", "Title", "Summary", "My promises", "Their promises", "Objections", "Buying signals", "Quote", "Quote status", "Recording notice"],
}


def crm_csv(calls: list[dict[str, Any]], preset: str) -> bytes:
    """One row per call for a CRM import (HubSpot, Zoho) or for a Google Sheet: columns named the way each one expects."""
    cols = CRM_PRESETS[preset]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(cols)
    for c in calls:
        if c.get("status") != "done":
            continue
        name = (c.get("contact_name") or "").strip()
        first, _, last = name.partition(" ")
        date, clock = call_files.when_text(c)
        ins = c.get("insights") or {}
        mine = "; ".join(p["what"] + (f" (by {p['due']})" if p.get("due") else "") for p in c.get("promises") or [] if p["who"] == "me")
        theirs = "; ".join(p["what"] + (f" (by {p['due']})" if p.get("due") else "") for p in c.get("promises") or [] if p["who"] == "them")
        q = c.get("quote") or {}
        nxt = (mine or theirs)[:200]
        stage = {"accepted": "customer", "invoiced": "customer", "sent": "opportunity", "draft": "opportunity", "lost": "other"}.get(q.get("status"), "lead")
        notes = (c.get("summary") or "")[:1900]
        values = {
            "First Name": first or name or c.get("phone", ""), "Last Name": last, "Phone Number": c.get("phone", ""), "Phone": c.get("phone", ""), "Call Date": date,
            "Call Title": c.get("title", ""), "Call Notes": notes, "Next Step": nxt, "Quote Status": q.get("status", ""), "Lifecycle Stage": stage, "Description": notes,
            "Last Activity Time": f"{date} {clock}".strip(), "Lead Status": "Contacted" if stage in ("lead", "opportunity") else "Qualified", "Subject": c.get("title", ""),
            "Date": date, "Time": clock, "Contact": name, "Via": call_files.via_text(c), "Title": c.get("title", ""), "Summary": notes, "My promises": mine, "Their promises": theirs,
            "Objections": "; ".join(o["text"] for o in ins.get("objections") or []), "Buying signals": "; ".join(s["text"] for s in ins.get("signals") or []),
            "Quote": q.get("no", ""), "Quote status": q.get("status", ""),
            "Recording notice": {True: "given", False: "not given"}.get((c.get("consent") or {}).get("notice"), "not recorded"),
        }
        w.writerow([values.get(col, "") for col in cols])
    return ("﻿" + out.getvalue()).encode("utf-8")  # a byte-order mark so Excel opens Tamil text correctly


def webhook_payload(call: dict[str, Any], ws: dict[str, Any], event: str = "call.done") -> dict[str, Any]:
    date, clock = call_files.when_text(call)
    ins = call.get("insights") or {}
    return {"event": event, "business": ws.get("business_name", ""), "call": {
        "id": call["id"], "date": date, "time": clock, "via": call_files.via_text(call), "contact": call.get("contact_name", ""), "phone": call.get("phone", ""),
        "title": call.get("title", ""), "summary": call.get("summary", ""), "whatsapp_message": call.get("whatsapp", ""),
        "promises": call.get("promises") or [], "objections": ins.get("objections") or [], "signals": ins.get("signals") or [], "appointments": ins.get("appointments") or [],
        "quote": call.get("quote") or {}, "fields": call.get("fields") or {}, "recording_notice": (call.get("consent") or {}).get("notice"), "rows": call.get("rows") or []}}
