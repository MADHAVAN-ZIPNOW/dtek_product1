"""The business side of the phone app (everything under /api/app/pro): business profile and logo, promises, quote, invoice, proposal deck, messages in another
language, client memory, weekly summary and the CRM export. All of it belongs to the signed-in person."""
from __future__ import annotations

import asyncio
import html
import logging
from datetime import datetime

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..services import call_files, insights
from ..services.workspace import CONSENT_VERSION, MAX_LOGO, WorkspaceError
from .app_routes import User, _get

router = APIRouter(prefix="/api/app/pro", tags=["phone-app-business"])
logger = logging.getLogger("pr_assistant.pro")

SHEETS_SCRIPT = '''function doPost(e) {
  var d = JSON.parse(e.postData.contents).call;
  var sh = SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];
  if (sh.getLastRow() === 0) sh.appendRow(["Date", "Time", "Contact", "Phone", "Via", "Title", "Summary", "Promises", "Objections", "Quote"]);
  sh.appendRow([d.date, d.time, d.contact, d.phone, d.via, d.title, d.summary,
    (d.promises || []).map(function (p) { return p.who + ": " + p.what; }).join("; "),
    (d.objections || []).map(function (o) { return o.text; }).join("; "), (d.quote && d.quote.no) || ""]);
  return ContentService.createTextOutput("ok");
}'''


class WorkspaceIn(BaseModel):
    profession: str | None = None
    business_name: str | None = Field(default=None, max_length=200)
    tagline: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=200)
    address: str | None = Field(default=None, max_length=200)
    brand_color: str | None = None
    payment_link: str | None = Field(default=None, max_length=600)
    webhook_url: str | None = Field(default=None, max_length=600)
    gst_percent: float | None = Field(default=None, ge=0, le=40)
    terms: str | None = Field(default=None, max_length=200)
    tax_label: str | None = Field(default=None, max_length=20)
    currency: str | None = Field(default=None, max_length=6)
    date_format: str | None = Field(default=None, max_length=3)


class Done(BaseModel):
    done: bool


class QuoteIn(BaseModel):
    items: list[dict] = Field(max_length=40)
    notes: str = Field(default="", max_length=300)


class State(BaseModel):
    status: str


class Lang(BaseModel):
    language: str = Field(max_length=30)


class Region(BaseModel):
    region: str = Field(max_length=10)


class Notice(BaseModel):
    notice: bool


class Confirm(BaseModel):
    confirm: str = Field(max_length=20)


def _ws(request: Request):
    return request.app.state.workspace


def _store(request: Request):
    return request.app.state.calls.store


async def _run(fn, *args):
    try:
        return await asyncio.to_thread(fn, *args)
    except WorkspaceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc


async def _ai(request: Request, coro):
    try:
        return await coro
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - never the person's words in the log
        logger.warning("business step failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="The assistant could not do that just now. Please try again in a moment.") from exc


def _dial(user: dict) -> str | None:
    from ..services import countries as cc
    c = cc.get(user.get("country", ""))
    return c["dial"] if c else None


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _done_call(call: dict) -> dict:
    if call["status"] != "done":
        raise HTTPException(status_code=409, detail="The call is still being processed.")
    return call


def _add_extra(call: dict, kind: str) -> None:
    extras = list(call.get("extras") or [])
    if kind not in extras:
        extras.append(kind)
    call["extras"] = extras


# ------------------------------------------------------------------ business profile
@router.get("/workspace")
async def get_workspace(request: Request, user: User) -> dict:
    ws = await asyncio.to_thread(_ws(request).get, user["id"])
    return {**ws, "professions": [{"key": k, "label": v["label"], "fields": [{"key": a, "label": b} for a, b in v["fields"]]} for k, v in call_files.PROFESSIONS.items()],
            "languages": list(insights.LANGUAGES), "crm": list(insights.CRM_PRESETS), "sheetsScript": SHEETS_SCRIPT, "consentVersion": CONSENT_VERSION}


@router.put("/workspace")
async def set_workspace(body: WorkspaceIn, request: Request, user: User) -> dict:
    return await _run(_ws(request).set, user["id"], body.model_dump(exclude_none=True))


@router.put("/consent")
async def accept_notice(body: Region, request: Request, user: User) -> dict:
    """The owner confirms they will tell people their calls are recorded (the wording depends on the region). Kept with the date, so there is a record."""
    return await _run(_ws(request).set_consent, user["id"], body.region)


@router.post("/calls/{call_id}/consent", status_code=204)
async def call_notice(call_id: str, body: Notice, request: Request, user: User) -> Response:
    """The owner records whether the other person was told this call is recorded (kept with the time)."""
    call = await _get(request, user, call_id)
    call["consent"] = {"notice": body.notice, "at": datetime.now().isoformat(timespec="seconds")}
    await asyncio.to_thread(_store(request).save, call)
    return Response(status_code=204)


@router.post("/workspace/logo", status_code=201)
async def set_logo(request: Request, user: User, file: UploadFile = File(...)) -> dict:
    data = await file.read(MAX_LOGO + 1)
    await _run(_ws(request).set_logo, user["id"], data)
    return {"logo": True}


@router.get("/workspace/logo")
async def get_logo(request: Request, user: User) -> Response:
    data = await asyncio.to_thread(_ws(request).get_logo, user["id"])
    if data is None:
        raise HTTPException(status_code=404, detail="No logo yet.")
    return Response(content=data, media_type="image/png", headers={"Cache-Control": "private, max-age=60"})


@router.delete("/workspace/logo", status_code=204)
async def delete_logo(request: Request, user: User) -> Response:
    await asyncio.to_thread(_ws(request).delete_logo, user["id"])
    return Response(status_code=204)


@router.post("/workspace/webhook/test")
async def test_webhook(request: Request, user: User) -> dict:
    """Sends a sample call to the owner's webhook so they can see it arrive (for example a new row in their Google Sheet)."""
    sample = {"id": "test", "user": user["id"], "title": "Test from Talkwise", "summary": "This is a test call from the Talkwise app.", "contact_name": "Test Client", "phone": "+910000000000",
              "started_at": datetime.now().isoformat(), "source": "phone", "rows": [], "promises": [{"who": "me", "what": "Send the quote", "due": _today(), "done": False}], "insights": {}}
    return await request.app.state.calls.deliver(sample, "test")


# ------------------------------------------------------------------ what was found in a call
@router.post("/calls/{call_id}/analyze")
async def analyze_again(call_id: str, request: Request, user: User) -> dict:
    """Finds the promises, objections, appointments and quote lines in an older call (or again)."""
    call = _done_call(await _get(request, user, call_id))
    ws = await asyncio.to_thread(_ws(request).get, user["id"])
    agent = request.app.state.calls
    found = await _ai(request, insights.analyze(agent.think, call, ws["profession"]))
    q = found.pop("quote")
    call["promises"], call["fields"], call["insights"] = found.pop("promises"), found.pop("fields"), found
    if (q["needed"] or q["items"]) and not (call.get("quote") or {}).get("no"):
        call["quote"] = {"needed": q["needed"], "items": q["items"], "notes": q["notes"], "status": ""}
    call["profession"] = ws["profession"]
    await asyncio.to_thread(_store(request).save, call)
    return {"promises": call["promises"], "insights": call["insights"], "fields": call["fields"], "quote": call.get("quote") or {}}


@router.get("/followups")
async def followups(request: Request, user: User) -> list[dict]:
    """Every promise not done yet, from all calls: the things to remember (overdue first, then by due date). The Calls screen shows them at the top."""
    today = _today()
    out = []
    for c in await asyncio.to_thread(_store(request).all_calls, user["id"]):
        for n, p in enumerate(c.get("promises") or []):
            if p.get("done"):
                continue
            due = str(p.get("due") or "")[:10]
            out.append({"call_id": c["id"], "n": n, "who": p.get("who", ""), "what": p.get("what", ""), "due": due, "overdue": bool(due) and due < today,
                        "name": c.get("contact_name") or c.get("phone") or "Unknown caller"})
    out.sort(key=lambda x: (x["due"] or "9999", x["name"]))
    return out[:30]


@router.put("/calls/{call_id}/promises/{n}")
async def promise_done(call_id: str, n: int, body: Done, request: Request, user: User) -> dict:
    call = await _get(request, user, call_id)
    promises = call.get("promises") or []
    if not 0 <= n < len(promises):
        raise HTTPException(status_code=404, detail="Promise not found.")
    promises[n]["done"] = body.done
    await asyncio.to_thread(_store(request).save, call)
    return promises[n]


@router.post("/calls/{call_id}/sent", status_code=204)
async def follow_up_sent(call_id: str, request: Request, user: User) -> Response:
    """The owner tapped Send in WhatsApp: the follow-up reminder is no longer needed."""
    call = await _get(request, user, call_id)
    call["followup_sent_at"] = datetime.now().isoformat()
    await asyncio.to_thread(_store(request).save, call)
    return Response(status_code=204)


# ------------------------------------------------------------------ quote, invoice, proposal
async def _make_quote(request: Request, user: dict, call: dict, items: list[dict], notes: str) -> dict:
    wss = _ws(request)
    ws, logo = await asyncio.to_thread(wss.get, user["id"]), await asyncio.to_thread(wss.get_logo, user["id"])
    q = dict(call.get("quote") or {})
    if not q.get("no"):
        q["no"], q["created"] = await asyncio.to_thread(wss.next_number, user["id"], "quote"), _today()
    q.update(items=items, notes=notes, status=q.get("status") or "draft", updated=_today())
    call["quote"] = q
    doc = await asyncio.to_thread(insights.build_quote_docx, call, ws, logo, q["no"], items, notes)
    await asyncio.to_thread(_store(request).save_file, user["id"], call["id"], "quote", doc)
    _add_extra(call, "quote")
    await asyncio.to_thread(_store(request).save, call)
    return {**q, **insights.quote_totals(items, float(ws.get("gst_percent") or 0))}


@router.put("/calls/{call_id}/quote")
async def save_quote(call_id: str, body: QuoteIn, request: Request, user: User) -> dict:
    """The quote lines (from the call, then edited by the owner) become a Word quote with the business logo."""
    call = _done_call(await _get(request, user, call_id))
    items = insights.clean_quote_items(body.items)
    if not items:
        raise HTTPException(status_code=422, detail="Add at least one item to the quote.")
    return await _make_quote(request, user, call, items, body.notes)


@router.post("/calls/{call_id}/quote/status")
async def quote_status(call_id: str, body: State, request: Request, user: User) -> dict:
    call = _done_call(await _get(request, user, call_id))
    q = dict(call.get("quote") or {})
    if body.status not in insights.QUOTE_STATES or not q.get("no"):
        raise HTTPException(status_code=409, detail="Make the quote first." if not q.get("no") else "Unknown status.")
    q["status"], q["updated"] = body.status, _today()
    if body.status == "sent":
        q["sent_at"] = _today()
    call["quote"] = q
    await asyncio.to_thread(_store(request).save, call)
    return q


@router.post("/calls/{call_id}/invoice")
async def make_invoice(call_id: str, request: Request, user: User) -> dict:
    """The quote becomes an invoice (a Word file) without typing anything again, and the quote is marked as invoiced."""
    call = _done_call(await _get(request, user, call_id))
    q = dict(call.get("quote") or {})
    items = [i for i in (q.get("items") or []) if i.get("price")]
    if not items:
        raise HTTPException(status_code=409, detail="Add the prices to the quote first.")
    wss = _ws(request)
    ws, logo = await asyncio.to_thread(wss.get, user["id"]), await asyncio.to_thread(wss.get_logo, user["id"])
    inv = dict(call.get("invoice") or {})
    if not inv.get("no"):
        inv = {"no": await asyncio.to_thread(wss.next_number, user["id"], "invoice"), "created": _today(), "paid": False}
    doc = await asyncio.to_thread(insights.build_invoice_docx, call, ws, logo, inv["no"], q["items"], q.get("notes", ""), q.get("no", ""))
    await asyncio.to_thread(_store(request).save_file, user["id"], call["id"], "invoice", doc)
    call["invoice"], q["status"], q["updated"] = inv, "invoiced", _today()
    call["quote"] = q
    _add_extra(call, "invoice")
    await asyncio.to_thread(_store(request).save, call)
    return {**inv, **insights.quote_totals(q["items"], float(ws.get("gst_percent") or 0))}


@router.post("/calls/{call_id}/invoice/paid")
async def invoice_paid(call_id: str, body: Done, request: Request, user: User) -> dict:
    call = _done_call(await _get(request, user, call_id))
    if not (call.get("invoice") or {}).get("no"):
        raise HTTPException(status_code=409, detail="Make the invoice first.")
    call["invoice"]["paid"] = body.done
    await asyncio.to_thread(_store(request).save, call)
    return call["invoice"]


@router.post("/calls/{call_id}/proposal")
async def make_proposal(call_id: str, request: Request, user: User) -> dict:
    """A branded proposal deck (logo, colours, what we heard, our proposal, timeline, price, next steps) drafted from the call."""
    call = _done_call(await _get(request, user, call_id))
    wss = _ws(request)
    ws, logo = await asyncio.to_thread(wss.get, user["id"]), await asyncio.to_thread(wss.get_logo, user["id"])
    content = await _ai(request, insights.proposal_content(request.app.state.calls.think, call, ws))
    items = insights.clean_quote_items((call.get("quote") or {}).get("items"))
    deck = await asyncio.to_thread(insights.build_proposal_pptx, call, ws, logo, content, items)
    await asyncio.to_thread(_store(request).save_file, user["id"], call["id"], "proposal", deck)
    _add_extra(call, "proposal")
    await asyncio.to_thread(_store(request).save, call)
    return {"headline": content["headline"], "slides": 5 + bool(content["timeline"]) + bool(content["solution"]) + bool(content["deliverables"])}


@router.post("/calls/{call_id}/nudge")
async def nudge(call_id: str, request: Request, user: User) -> dict:
    """A short WhatsApp message chasing the quote (the owner reads it and taps Send)."""
    call = _done_call(await _get(request, user, call_id))
    ws = await asyncio.to_thread(_ws(request).get, user["id"])
    text = await insights.chase_text(request.app.state.calls.think, call, ws)
    return {"text": text, "link": request.app.state.calls.whatsapp({**call, "whatsapp": text}, _dial(user))["link"]}


@router.post("/calls/{call_id}/translate")
async def translate_message(call_id: str, body: Lang, request: Request, user: User) -> dict:
    """The follow-up message and the summary in the client's language. The language is remembered for that client."""
    if body.language not in insights.LANGUAGES:
        raise HTTPException(status_code=422, detail="Choose one of the listed languages.")
    call = _done_call(await _get(request, user, call_id))
    out = await _ai(request, insights.translate(request.app.state.calls.think, call.get("whatsapp", ""), body.language, call.get("summary", "")))
    if not out["message"]:
        raise HTTPException(status_code=502, detail="The translation did not work. Please try again.")
    await asyncio.to_thread(_ws(request).remember_language, user["id"], call_files.contact_key(call), body.language)
    return {**out, "link": request.app.state.calls.whatsapp({**call, "whatsapp": out["message"]}, _dial(user))["link"], "language": body.language}


# ------------------------------------------------------------------ client memory
def _clients(calls: list[dict]) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for c in calls:
        groups.setdefault(call_files.contact_key(c), []).append(c)
    return groups


def _client_head(key: str, group: list[dict]) -> dict:
    name = next((c.get("contact_name") for c in group if c.get("contact_name")), "") or next((c.get("phone") for c in group if c.get("phone")), "") or "Unknown"
    q = next((c["quote"] for c in group if (c.get("quote") or {}).get("status")), {})
    return {"key": key, "name": name, "phone": next((c.get("phone") for c in group if c.get("phone")), ""), "calls": len(group), "last": group[0]["started_at"][:10], "last_title": group[0].get("title", ""),
            "open_promises": sum(1 for c in group for p in c.get("promises") or [] if not p.get("done")), "quote_status": q.get("status", "")}


@router.get("/clients")
async def clients(request: Request, user: User) -> list[dict]:
    groups = _clients(await asyncio.to_thread(_store(request).all_calls, user["id"]))
    return sorted((_client_head(k, g) for k, g in groups.items() if k != "unknown"), key=lambda c: c["last"], reverse=True)


async def _refresh_recap(request: Request, user: dict, key: str, sig: str, name: str, group: list[dict]) -> None:
    try:
        recap = await insights.client_recap(request.app.state.calls.think, name, group)
        await asyncio.to_thread(_store(request).put_recap, user["id"], key, sig, recap)
    except Exception as exc:  # noqa: BLE001
        logger.warning("recap refresh failed: %s", type(exc).__name__)


async def _client_page(request: Request, user: dict, key: str, fast: bool = False) -> dict:
    group = _clients(await asyncio.to_thread(_store(request).all_calls, user["id"])).get(key)
    if not group:
        raise HTTPException(status_code=404, detail="No earlier calls with this person.")
    head = _client_head(key, group)
    sig = f"{len(group)}:{group[0]['id']}:{sum(1 for c in group for p in c.get('promises') or [] if p.get('done'))}:{(group[0].get('quote') or {}).get('status', '')}"
    store = _store(request)
    recap = await asyncio.to_thread(store.get_recap, user["id"], key, sig)
    if recap is None and fast:  # the pop-up when a call rings must not wait for the AI: show the plain recap now, prepare the full one for next time
        recap = insights.plain_recap(group)
        asyncio.create_task(_refresh_recap(request, user, key, sig, head["name"], group))
    elif recap is None:
        try:
            recap = await insights.client_recap(request.app.state.calls.think, head["name"], group)
        except Exception as exc:  # noqa: BLE001 - without the AI the recap is the plain list of calls
            logger.warning("recap failed: %s", type(exc).__name__)
            recap = insights.plain_recap(group)
        else:
            await asyncio.to_thread(store.put_recap, user["id"], key, sig, recap)
    return {**head, "recap": recap, "history": [{"id": c["id"], "date": c["started_at"][:10], "title": c.get("title", ""), "summary": c.get("summary", "")} for c in group[:12]],
            "promises": [{"call": c["id"], "n": i, **p} for c in group for i, p in enumerate(c.get("promises") or []) if not p.get("done")][:12],
            "language": (await asyncio.to_thread(_ws(request).get, user["id"]))["languages"].get(key, "")}


@router.get("/clients/lookup")
async def client_lookup(phone: str, request: Request, user: User, fast: bool = False) -> dict:
    """The recap for whoever has this phone number (used when a call starts; fast=1 never waits for the AI)."""
    key = call_files.contact_key({"phone": phone})
    if key == "unknown":
        raise HTTPException(status_code=404, detail="No earlier calls with this number.")
    return await _client_page(request, user, key, fast)


@router.get("/clients/{key}")
async def client_page(key: str, request: Request, user: User) -> dict:
    return await _client_page(request, user, key)


@router.get("/clients/{key}/export")
async def client_export(key: str, request: Request, user: User) -> Response:
    """Everything kept about one person, as a file they or you can keep."""
    group = _clients(await asyncio.to_thread(_store(request).all_calls, user["id"], True)).get(key)  # full: the export includes the word-for-word text
    if not group:
        raise HTTPException(status_code=404, detail="Nothing is kept about this person.")
    import json as _json
    data = _json.dumps({"calls": [{k: v for k, v in c.items() if k != "user"} for c in group]}, ensure_ascii=False, indent=2).encode("utf-8")
    return Response(content=data, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="Talkwise data - {key}.json"'})


@router.delete("/clients/{key}")
async def client_delete(key: str, request: Request, user: User) -> dict:
    """Deletes everything about one person: their calls, files, Excel and recap. It cannot be undone."""
    n = await asyncio.to_thread(_store(request).delete_client, user["id"], key)
    if not n:
        raise HTTPException(status_code=404, detail="Nothing is kept about this person.")
    return {"deleted_calls": n}


@router.delete("/data")
async def delete_everything(body: Confirm, request: Request, user: User) -> dict:
    """Deletes every call, file, Excel and recap of this account. The owner types DELETE to confirm. It cannot be undone."""
    if body.confirm != "DELETE":
        raise HTTPException(status_code=422, detail="Type DELETE to confirm.")
    return {"deleted_calls": await asyncio.to_thread(_store(request).delete_all, user["id"])}


# ------------------------------------------------------------------ weekly summary and export
@router.get("/weekly")
async def weekly(request: Request, user: User) -> dict:
    w = insights.weekly_summary(await asyncio.to_thread(_store(request).all_calls, user["id"]))
    return {**w, "text": insights.weekly_text(w)}


@router.post("/weekly/email")
async def weekly_email(request: Request, user: User) -> dict:
    mailer = getattr(request.app.state, "mailer", None)
    if mailer is None or not mailer.sender:
        raise HTTPException(status_code=503, detail="E-mail is not set up on the server.")
    w = insights.weekly_summary(await asyncio.to_thread(_store(request).all_calls, user["id"]))
    body = "<pre style=\"font-family:Segoe UI,Arial,sans-serif;font-size:14px;white-space:pre-wrap\">" + html.escape(insights.weekly_text(w)) + "</pre>"
    try:
        await mailer.send_message("Your Talkwise weekly summary", body, [user["email"]])
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)[:200] or "The e-mail could not be sent.") from exc
    return {"sent_to": user["email"]}


@router.get("/export/crm")
async def export_crm(request: Request, user: User, preset: str = "sheets") -> Response:
    """Every call as a CSV in the column names of HubSpot, Zoho or a Google Sheet, to import there."""
    if preset not in insights.CRM_PRESETS:
        raise HTTPException(status_code=422, detail="Choose hubspot, zoho or sheets.")
    data = insights.crm_csv(await asyncio.to_thread(_store(request).all_calls, user["id"]), preset)
    return Response(content=data, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="Talkwise calls - {preset}.csv"'})
