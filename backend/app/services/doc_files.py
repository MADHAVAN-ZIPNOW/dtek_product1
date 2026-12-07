"""Word, PowerPoint and Excel files are made when the phone asks for them and are never kept on the server.

Only the small facts needed to make them again are stored with the call (quote lines and number, invoice number, the proposal text). The phone
saves the file in its own folder; the server only does the work (the process), so the database holds accounts and notes, not documents."""
from __future__ import annotations

from typing import Any

from . import call_files, insights


def build(kind: str, call: dict[str, Any], ws: dict[str, Any] | None, logo: bytes | None) -> bytes | None:
    """The file of this kind for this call, or None when it cannot be made (for example an invoice that was never made)."""
    if kind == "docx":
        return call_files.build_docx(call)
    if kind == "pptx":
        return call_files.build_pptx(call)
    ws = ws or {}
    q = call.get("quote") or {}
    if kind == "quote" and q.get("no"):
        return insights.build_quote_docx(call, ws, logo, q["no"], q.get("items") or [], q.get("notes", ""))
    inv = call.get("invoice") or {}
    if kind == "invoice" and inv.get("no"):
        return insights.build_invoice_docx(call, ws, logo, inv["no"], q.get("items") or [], q.get("notes", ""), q.get("no", ""))
    if kind == "proposal" and call.get("proposal"):
        return insights.build_proposal_pptx(call, ws, logo, call["proposal"], insights.clean_quote_items(q.get("items")))
    return None
