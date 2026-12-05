"""The business side of the phone app: what a call is worth (promises, objections, appointments, quote), the files made from it, client memory, the weekly summary, CRM export."""
import io
import json
import time
from datetime import datetime, timezone

import httpx
import pytest
from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pptx import Presentation

from app.routes import app_routes, pro_routes
from app.services import call_agent, call_files, insights, speech_groq, workspace as workspace_mod
from app.services.app_users import UserStore
from app.services.call_agent import CallAgent, CallStore
from app.services.rate_limit import RateLimiter
from app.services.storage import FileStorage
from app.services.workspace import WorkspaceStore

FOUND = {
    "promises": [{"who": "me", "what": "Send the quote", "due": "2020-01-01"}, {"who": "them", "what": "Share the site photos", "due": ""}],
    "objections": [{"text": "Too expensive", "kind": "price"}], "signals": [{"text": "Asked for the delivery date"}], "competitors": ["Acme"],
    "appointments": [{"title": "Site visit", "date": "2026-12-08", "time": "15:00", "place": "Chennai"}],
    "quote": {"needed": True, "items": [{"description": "Interior work", "qty": 1, "price": 50000}, {"description": "Painting", "qty": 2, "price": 3000}], "notes": ""},
    "fields": {"property": "2 BHK Anna Nagar", "budget": "80 lakh", "bogus": "ignored"}, "coaching": ["Ask more questions"], "interest": "high"}
ROWS = json.dumps([{"topic": "Send quote", "summary": "Quote needed.", "type": "Action Item", "priority": "High", "decision": "", "next_action": "Send the quote", "owner": "Me", "due_date": "", "status": "", "link": "", "update_of": ""}])


class FakeClaude:
    calls = 0

    async def run_custom(self, prompt, options, timeout=120, sem=None):
        FakeClaude.calls += 1
        if "rows of a discussion log" in prompt:
            return ROWS
        if "Write JSON with exactly these keys" in prompt:
            return json.dumps({"title": "Interior work", "summary": "Ravi wants interiors done.", "whatsapp": "Thanks for the call. I will send the quote."})
        if "Find ONLY what was really said" in prompt:
            return json.dumps(FOUND)
        if "client proposal deck" in prompt:
            return json.dumps({"headline": "Interiors for your flat", "understanding": ["2 BHK flat", "Budget 80 lakh"], "solution": ["Design and build"], "deliverables": ["Modular kitchen"],
                               "timeline": [{"phase": "Design", "when": "2 weeks"}], "assumptions": [], "next_steps": ["Approve the quote"]})
        if "Earlier calls with" in prompt:
            return json.dumps({"headline": "Ravi wants interiors", "history": ["1 Dec: first call"], "open_items": ["Send the quote"], "notes": ["Price sensitive"], "opening": "Hi Ravi, about the quote."})
        if "Translate into" in prompt:
            lang = prompt.split("Translate into ", 1)[1].split(".", 1)[0]
            return json.dumps({"message": f"[{lang}] Thanks for the call.", "summary": f"[{lang}] Summary."})
        if "polite WhatsApp follow-up" in prompt:
            return json.dumps({"message": "Hi Ravi, checking on the quote."})
        return "{}"


@pytest.fixture
def world(tmp_path, monkeypatch):
    async def fake_transcribe(audio, ffmpeg, on_progress=None, names=""):
        return [{"speaker": "", "text": "I will send the quote. Share the site photos please. Too expensive.", "offset": 0}], {"seconds": 10, "unread": 0}

    async def fake_convert(src, dst, ffmpeg, clean=False):
        open(dst, "wb").write(b"mp3")

    monkeypatch.setattr(speech_groq, "transcribe_full", fake_transcribe)
    monkeypatch.setattr(speech_groq, "api_key", lambda: "")  # no Groq in tests: the fake Claude answers
    monkeypatch.setattr(call_agent, "extract_audio", fake_convert)
    monkeypatch.setattr(call_agent, "find_ffmpeg", lambda *a, **k: "ffmpeg")
    monkeypatch.setattr(app_routes, "_limiter", RateLimiter(max_requests=1000, window_seconds=60))
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append((str(request.url), json.loads(request.content) if request.content else {}))
        return httpx.Response(200, json={"ok": True})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = FastAPI()
    storage = FileStorage(tmp_path)
    app.state.users = UserStore(storage, "secret")
    app.state.calls = CallAgent(FakeClaude(), "haiku", CallStore(storage, "secret"), http, "91")
    app.state.workspace = WorkspaceStore(storage, "secret")
    app.state.calls.workspace = app.state.workspace

    class Mailer:
        sender = "noreply@x.com"
        out: list = []

        async def send_message(self, subject, body, recipients):
            Mailer.out.append((subject, recipients))

    app.state.mailer = Mailer()
    app.include_router(app_routes.router)
    app.include_router(pro_routes.router)

    class Settings:
        meeting_upload_max_mb = 5

    app.dependency_overrides[app_routes.get_settings] = lambda: Settings()
    monkeypatch.setattr(workspace_mod, "public_https", lambda url: url.startswith("https://hooks.example.com"))
    with TestClient(app) as client:
        yield client, app, sent


def sign_up(client, email="owner@x.com", name="Owner"):
    r = client.post("/api/app/signup", json={"name": name, "email": email, "password": "longenough1"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def make_call(client, h, name="Ravi", phone="+91 98765 43210"):
    r = client.post("/api/app/calls", headers=h, files={"audio": ("c.m4a", io.BytesIO(b"x"), "audio/mp4")},
                    data={"contact_name": name, "phone": phone, "started_at": datetime.now(timezone.utc).isoformat()})
    cid = r.json()["id"]
    for _ in range(200):
        c = client.get(f"/api/app/calls/{cid}", headers=h).json()
        if c["status"] != "processing":
            assert c["status"] == "done", c
            return c
        time.sleep(0.05)
    raise AssertionError("call did not finish")


def png() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 20), (200, 30, 30)).save(buf, "PNG")
    return buf.getvalue()


def test_a_call_now_brings_promises_objections_appointments_a_quote_and_profession_details(world):
    client, _, _ = world
    h = sign_up(client)
    assert client.put("/api/app/pro/workspace", headers=h, json={"profession": "real_estate"}).json()["profession"] == "real_estate"
    c = make_call(client, h)
    assert [(p["who"], p["what"]) for p in c["promises"]] == [("me", "Send the quote"), ("them", "Share the site photos")]
    assert c["insights"]["objections"] == [{"text": "Too expensive", "kind": "price"}] and c["insights"]["competitors"] == ["Acme"] and c["insights"]["interest"] == "high"
    assert c["insights"]["appointments"][0] == {"title": "Site visit", "date": "2026-12-08", "time": "15:00", "place": "Chennai"}
    assert c["fields"] == {"property": "2 BHK Anna Nagar", "budget": "80 lakh"}  # only fields of this profession are kept
    assert [i["description"] for i in c["quote"]["items"]] == ["Interior work", "Painting"] and c["quote"]["needed"] is True
    # the profession's details are a sheet in the person's Excel, and the deck uses that profession's colours
    wb = load_workbook(io.BytesIO(client.get(f"/api/app/calls/{c['id']}/file/xlsx", headers=h).content))
    assert "Real estate" in wb.sheetnames and wb["Real estate"].cell(1, 4).value == "Property or area" and wb["Real estate"].cell(2, 4).value == "2 BHK Anna Nagar"
    assert c["profession"] == "real_estate" and "quote" not in c["files"]


def test_a_general_account_has_no_profession_sheet_and_other_people_see_nothing(world):
    client, _, _ = world
    a, b = sign_up(client, "a@x.com", "Asha"), sign_up(client, "b@x.com", "Bala")
    c = make_call(client, a)
    assert "Real estate" not in load_workbook(io.BytesIO(client.get(f"/api/app/calls/{c['id']}/file/xlsx", headers=a).content)).sheetnames
    for method, path in (("get", "/api/app/pro/clients"), ("get", "/api/app/pro/weekly")):
        assert getattr(client, method)(path, headers=b).json() in ([], {}) or getattr(client, method)(path, headers=b).json()["calls"] == 0
    assert client.put(f"/api/app/pro/calls/{c['id']}/promises/0", headers=b, json={"done": True}).status_code == 404
    assert client.post(f"/api/app/pro/calls/{c['id']}/proposal", headers=b).status_code == 404
    assert client.get("/api/app/pro/workspace").status_code == 401


def test_promises_can_be_ticked_off_and_the_follow_up_marked_sent(world):
    client, _, _ = world
    h = sign_up(client)
    c = make_call(client, h)
    r = client.put(f"/api/app/pro/calls/{c['id']}/promises/0", headers=h, json={"done": True})
    assert r.status_code == 200 and r.json()["done"] is True
    assert client.put(f"/api/app/pro/calls/{c['id']}/promises/9", headers=h, json={"done": True}).status_code == 404
    assert client.post(f"/api/app/pro/calls/{c['id']}/sent", headers=h).status_code == 204
    again = client.get(f"/api/app/calls/{c['id']}", headers=h).json()
    assert again["promises"][0]["done"] is True and again["followup_sent_at"]
    assert [x for x in client.get("/api/app/calls", headers=h).json()][0]["promises_open"] == 1


def test_the_quote_becomes_a_word_file_with_the_logo_then_an_invoice_without_typing_again(world):
    client, _, _ = world
    h = sign_up(client)
    client.put("/api/app/pro/workspace", headers=h, json={"business_name": "Sai Interiors", "gst_percent": 18, "payment_link": "https://pay.example.com/sai", "phone": "98400 11111"})
    assert client.post("/api/app/pro/workspace/logo", headers=h, files={"file": ("l.png", png(), "image/png")}).status_code == 201
    c = make_call(client, h)
    items = c["quote"]["items"]
    assert client.put(f"/api/app/pro/calls/{c['id']}/quote", headers=h, json={"items": []}).status_code == 422
    q = client.put(f"/api/app/pro/calls/{c['id']}/quote", headers=h, json={"items": items, "notes": "Material included."}).json()
    assert q["no"].startswith("Q-") and q["subtotal"] == 56000.0 and q["gst"] == 10080.0 and q["total"] == 66080.0 and q["status"] == "draft"
    doc = Document(io.BytesIO(client.get(f"/api/app/calls/{c['id']}/file/quote", headers=h).content))
    text = "\n".join(p.text for p in doc.paragraphs) + "\n".join(cell.text for t in doc.tables for r in t.rows for cell in r.cells)
    assert "Sai Interiors" in text and "QUOTE" in text and "Interior work" in text and "66,080.00" in text and "https://pay.example.com/sai" in text and "Material included." in text
    assert len(doc.inline_shapes) == 1  # the logo
    assert client.put(f"/api/app/pro/calls/{c['id']}/quote", headers=h, json={"items": items}).json()["no"] == q["no"]  # editing keeps the same number
    assert client.post(f"/api/app/pro/calls/{c['id']}/quote/status", headers=h, json={"status": "sent"}).json()["sent_at"]
    assert client.post(f"/api/app/pro/calls/{c['id']}/quote/status", headers=h, json={"status": "nonsense"}).status_code == 409
    inv = client.post(f"/api/app/pro/calls/{c['id']}/invoice", headers=h).json()
    assert inv["no"].startswith("INV-") and inv["total"] == 66080.0
    invoice = Document(io.BytesIO(client.get(f"/api/app/calls/{c['id']}/file/invoice", headers=h).content))
    assert "INVOICE" in "\n".join(p.text for t in invoice.tables for r in t.rows for cell in r.cells for p in cell.paragraphs)
    again = client.get(f"/api/app/calls/{c['id']}", headers=h).json()
    assert again["quote"]["status"] == "invoiced" and {"quote", "invoice"} <= set(again["files"])
    assert client.post(f"/api/app/pro/calls/{c['id']}/invoice/paid", headers=h, json={"done": True}).json()["paid"] is True


def test_an_invoice_needs_prices_and_a_status_needs_a_quote(world):
    client, _, _ = world
    h = sign_up(client)
    c = make_call(client, h)
    assert client.post(f"/api/app/pro/calls/{c['id']}/quote/status", headers=h, json={"status": "sent"}).status_code == 409  # no quote made yet
    client.put(f"/api/app/pro/calls/{c['id']}/quote", headers=h, json={"items": [{"description": "Survey", "qty": 1, "price": 0}]})
    assert client.post(f"/api/app/pro/calls/{c['id']}/invoice", headers=h).status_code == 409


def test_the_proposal_deck_has_the_logo_the_price_and_the_business_colours(world):
    client, _, _ = world
    h = sign_up(client)
    client.put("/api/app/pro/workspace", headers=h, json={"business_name": "Sai Interiors", "brand_color": "#FF8A00", "profession": "contracting"})
    client.post("/api/app/pro/workspace/logo", headers=h, files={"file": ("l.png", png(), "image/png")})
    c = make_call(client, h)
    r = client.post(f"/api/app/pro/calls/{c['id']}/proposal", headers=h)
    assert r.status_code == 200 and r.json()["headline"] == "Interiors for your flat"
    deck = Presentation(io.BytesIO(client.get(f"/api/app/calls/{c['id']}/file/proposal", headers=h).content))
    words = " ".join(sh.text_frame.text for sl in deck.slides for sh in sl.shapes if sh.has_text_frame)
    assert "Proposal for Ravi" in words and "SAI INTERIORS" in words and "What we heard" in words and "Investment" in words and "Next steps" in words
    assert any(sh.shape_type == 13 for sl in deck.slides for sh in sl.shapes)  # a picture: the logo
    assert "proposal" in client.get(f"/api/app/calls/{c['id']}", headers=h).json()["files"]


def test_the_message_can_be_sent_in_the_clients_language_and_the_choice_is_remembered(world):
    client, _, _ = world
    h = sign_up(client)
    c = make_call(client, h)
    r = client.post(f"/api/app/pro/calls/{c['id']}/translate", headers=h, json={"language": "Hindi"}).json()
    assert r["message"] == "[Hindi] Thanks for the call." and r["summary"].startswith("[Hindi]") and "wa.me/" in r["link"]
    assert client.post(f"/api/app/pro/calls/{c['id']}/translate", headers=h, json={"language": "Klingon"}).status_code == 422
    key = call_files.contact_key(c)
    assert client.get(f"/api/app/pro/clients/{key}", headers=h).json()["language"] == "Hindi"


def test_client_memory_gives_a_one_page_recap_and_finds_the_client_by_phone(world):
    client, _, _ = world
    h = sign_up(client)
    make_call(client, h)
    make_call(client, h, "Ravi Kumar", "098765 43210")  # the same person: the same number
    make_call(client, h, "Mala", "+91 90000 11111")
    people = client.get("/api/app/pro/clients", headers=h).json()
    assert len(people) == 2 and max(p["calls"] for p in people) == 2
    page = client.get("/api/app/pro/clients/lookup?phone=%2B919876543210", headers=h).json()
    assert page["recap"]["headline"] == "Ravi wants interiors" and page["recap"]["open_items"] == ["Send the quote"] and len(page["history"]) == 2 and page["promises"]
    before = FakeClaude.calls
    client.get(f"/api/app/pro/clients/{page['key']}", headers=h)
    assert FakeClaude.calls == before  # the recap is kept until a new call arrives
    assert client.get("/api/app/pro/clients/lookup?phone=12", headers=h).status_code == 404


def test_the_weekly_summary_counts_promises_quotes_and_deals_at_risk_and_can_be_e_mailed(world):
    client, _, _ = world
    h = sign_up(client)
    c = make_call(client, h)
    client.put(f"/api/app/pro/calls/{c['id']}/quote", headers=h, json={"items": c["quote"]["items"]})
    w = client.get("/api/app/pro/weekly", headers=h).json()
    assert w["calls"] == 1 and len(w["promises_me"]) == 1 and len(w["promises_them"]) == 1 and w["overdue"][0]["what"] == "Send the quote"
    assert w["quotes_pending"][0]["status"] == "draft" and w["objections"] == {"price": 1}
    assert any("price is too high" in r["why"] for r in w["at_risk"])  # a price objection and no accepted quote
    assert "Weekly summary" in w["text"] and "Deals at risk" in w["text"]
    client.post(f"/api/app/pro/calls/{c['id']}/quote/status", headers=h, json={"status": "accepted"})
    assert not [r for r in client.get("/api/app/pro/weekly", headers=h).json()["at_risk"] if "price" in r["why"]]
    assert client.post("/api/app/pro/weekly/email", headers=h).json()["sent_to"] == "owner@x.com"


def test_crm_files_use_the_column_names_of_hubspot_zoho_and_google_sheets(world):
    client, _, _ = world
    h = sign_up(client)
    make_call(client, h, "Ravi Kumar")
    for preset, first in (("hubspot", "First Name"), ("zoho", "First Name"), ("sheets", "Date")):
        r = client.get(f"/api/app/pro/export/crm?preset={preset}", headers=h)
        assert r.status_code == 200 and r.content.startswith(b"\xef\xbb\xbf") and r.text.lstrip("﻿").splitlines()[0].split(",")[0] == first
    rows = client.get("/api/app/pro/export/crm?preset=hubspot", headers=h).text.lstrip("﻿").splitlines()
    assert "Ravi" in rows[1] and "Kumar" in rows[1] and "Send the quote" in rows[1]
    assert client.get("/api/app/pro/export/crm?preset=oracle", headers=h).status_code == 422


def test_a_finished_call_goes_to_the_owners_webhook_and_only_to_a_safe_address(world):
    client, _, sent = world
    h = sign_up(client)
    assert client.put("/api/app/pro/workspace", headers=h, json={"webhook_url": "http://hooks.example.com/x"}).status_code == 422  # https only
    client.put("/api/app/pro/workspace", headers=h, json={"webhook_url": "https://hooks.example.com/sheet"})
    c = make_call(client, h)
    for _ in range(100):
        if any(u.startswith("https://hooks.example.com") for u, _ in sent):
            break
        time.sleep(0.05)
    hook = [(u, b) for u, b in sent if u.startswith("https://hooks.example.com")]
    assert hook and hook[0][1]["event"] == "call.done" and hook[0][1]["call"]["contact"] == "Ravi" and hook[0][1]["call"]["promises"][0]["what"] == "Send the quote"
    assert client.post("/api/app/pro/workspace/webhook/test", headers=h).json()["ok"] is True
    client.put("/api/app/pro/workspace", headers=h, json={"webhook_url": "https://10.0.0.5/internal"})  # an address inside a network is never called
    assert client.post("/api/app/pro/workspace/webhook/test", headers=h).json()["ok"] is False
    assert "sheetsScript" in client.get("/api/app/pro/workspace", headers=h).json()


def test_business_profile_checks_what_it_is_given(world):
    client, _, _ = world
    h = sign_up(client)
    assert client.put("/api/app/pro/workspace", headers=h, json={"brand_color": "red"}).status_code == 422
    assert client.put("/api/app/pro/workspace", headers=h, json={"profession": "astrology"}).status_code == 422
    assert client.put("/api/app/pro/workspace", headers=h, json={"payment_link": "javascript:alert(1)"}).status_code == 422
    assert client.post("/api/app/pro/workspace/logo", headers=h, files={"file": ("x.png", b"not a picture", "image/png")}).status_code == 415
    assert client.get("/api/app/pro/workspace/logo", headers=h).status_code == 404
    client.post("/api/app/pro/workspace/logo", headers=h, files={"file": ("l.png", png(), "image/png")})
    assert client.get("/api/app/pro/workspace/logo", headers=h).content[:4] == b"\x89PNG" and client.get("/api/app/pro/workspace", headers=h).json()["logo"] is True
    assert client.delete("/api/app/pro/workspace/logo", headers=h).status_code == 204 and client.get("/api/app/pro/workspace", headers=h).json()["logo"] is False


def test_the_score_and_the_pure_helpers():
    call = {"owner_name": "Me", "dialogue": [{"speaker": "Me", "text": "Hello, how can I help you today? " * 3}, {"speaker": "Ravi", "text": "I want a quote for the work " * 6}]}
    s = insights.call_score(call)
    assert s["questions"] == 3 and 0 < s["talk_pct"] < 100 and s["tip"]
    assert insights.call_score({"owner_name": "Me", "dialogue": [{"speaker": "", "text": "short"}]}) is None
    assert insights.quote_totals([{"qty": 2, "price": 100}], 18) == {"subtotal": 200.0, "gst": 36.0, "total": 236.0}
    clean = insights.clean_insights({"promises": [{"who": "them", "what": "x", "due": "not a date"}], "appointments": [{"title": "t", "date": "bad"}], "quote": {"items": [{"description": "a", "qty": "2", "price": "Rs 1,200"}]}}, "general")
    assert clean["promises"][0]["due"] == "" and clean["appointments"] == [] and clean["quote"]["items"] == [{"description": "a", "qty": 2.0, "price": 1200.0}] and clean["quote"]["needed"] is True
    assert workspace_mod.public_https("http://example.com") is False


def test_tax_label_currency_and_date_format_follow_the_owner_for_us_and_uk_customers(world):
    client, _, _ = world
    h = sign_up(client)
    client.put("/api/app/pro/workspace", headers=h, json={"business_name": "Smith Joinery", "tax_label": "VAT", "gst_percent": 20, "currency": "£", "date_format": "MDY"})
    c = make_call(client, h)
    q = client.put(f"/api/app/pro/calls/{c['id']}/quote", headers=h, json={"items": c["quote"]["items"]}).json()
    assert q["total"] == 67200.0
    doc = Document(io.BytesIO(client.get(f"/api/app/calls/{c['id']}/file/quote", headers=h).content))
    text = "\n".join(p.text for p in doc.paragraphs) + "\n".join(cell.text for t in doc.tables for r in t.rows for cell in r.cells)
    assert "VAT 20%" in text and "GST" not in text and "£67,200.00" in text and "£56,000.00" in text
    assert insights.fmt_date(call_files.when_text(c)[0], "MDY") in text  # 12/03/2026 for the US
    assert client.put("/api/app/pro/workspace", headers=h, json={"date_format": "YMD"}).status_code == 422
    assert client.get("/api/app/pro/workspace", headers=h).json()["tax_label"] == "VAT"


def test_money_and_dates_are_written_the_way_each_country_expects():
    assert insights.money(125000, "Rs") == "Rs 1,25,000.00" and insights.money(999.5, "Rs") == "Rs 999.50"  # Indian digit grouping
    assert insights.money(1250.5, "$") == "$1,250.50" and insights.money(1250.5, "£") == "£1,250.50" and insights.money(1250.5, "€") == "€1,250.50"
    assert insights.money(1250.5, "AED") == "AED 1,250.50"
    assert insights.fmt_date("2026-12-03", "DMY") == "03/12/2026" and insights.fmt_date("2026-12-03", "MDY") == "12/03/2026" and insights.fmt_date("2026-12-03", "ISO") == "2026-12-03"
    assert insights.fmt_date("not a date", "DMY") == "not a date"


def test_the_recording_notice_is_kept_with_a_date_per_account_and_per_call_and_can_be_required(world, monkeypatch):
    client, _, _ = world
    h = sign_up(client)
    assert client.put("/api/app/pro/consent", headers=h, json={"region": "mars"}).status_code == 422
    assert client.get("/api/app/pro/workspace", headers=h).json()["consent"] == {}
    monkeypatch.setenv("CONSENT_REQUIRED", "1")  # switched on for the public launch
    r = client.post("/api/app/calls", headers=h, files={"audio": ("c.m4a", io.BytesIO(b"x"), "audio/mp4")}, data={"contact_name": "Ravi"})
    assert r.status_code == 403 and "recording notice" in r.json()["detail"]
    c = client.put("/api/app/pro/consent", headers=h, json={"region": "us"}).json()
    assert c["region"] == "us" and c["accepted_at"] and c["version"] == 1
    assert client.get("/api/app/pro/workspace", headers=h).json()["consent"]["region"] == "us"
    call = make_call(client, h)  # allowed now
    assert client.post(f"/api/app/pro/calls/{call['id']}/consent", headers=h, json={"notice": True}).status_code == 204
    assert client.get(f"/api/app/calls/{call['id']}", headers=h).json()["consent"]["notice"] is True
    assert "given" in client.get("/api/app/pro/export/crm?preset=sheets", headers=h).text


def test_one_clients_data_can_be_exported_and_deleted_and_nobody_elses_is_touched(world):
    client, app, _ = world
    h = sign_up(client)
    make_call(client, h, "Ravi", "+91 98765 43210")
    ravi2 = make_call(client, h, "Ravi", "+91 98765 43210")
    mala = make_call(client, h, "Mala", "+91 90000 11111")
    key = call_files.contact_key(ravi2)
    client.get(f"/api/app/pro/clients/{key}", headers=h)  # makes the recap
    exported = client.get(f"/api/app/pro/clients/{key}/export", headers=h)
    assert exported.status_code == 200 and len(json.loads(exported.content)["calls"]) == 2 and b'"user"' not in exported.content
    assert client.delete(f"/api/app/pro/clients/{key}", headers=h).json()["deleted_calls"] == 2
    assert client.delete(f"/api/app/pro/clients/{key}", headers=h).status_code == 404  # nothing left
    assert client.get(f"/api/app/calls/{ravi2['id']}", headers=h).status_code == 404 and client.get(f"/api/app/pro/clients/{key}", headers=h).status_code == 404
    assert [p["name"] for p in client.get("/api/app/pro/clients", headers=h).json()] == ["Mala"]
    ws = load_workbook(io.BytesIO(client.get(f"/api/app/calls/{mala['id']}/file/xlsx", headers=h).content))["Call Log"]
    assert all(ws.cell(r, 3).value == "Mala" for r in range(2, ws.max_row + 1))  # Mala's own Excel is untouched
    uid = client.get("/api/app/me", headers=h).json()["id"]
    store = app.state.calls.store
    assert not [k for k in store._storage.keys(store._prefix(uid)) if f"log/{key}" in k or f"recap-{key}" in k]
    # everything: needs the word DELETE
    assert client.request("DELETE", "/api/app/pro/data", headers=h, json={"confirm": "yes"}).status_code == 422
    assert client.request("DELETE", "/api/app/pro/data", headers=h, json={"confirm": "DELETE"}).json()["deleted_calls"] == 1
    assert client.get("/api/app/calls", headers=h).json() == [] and store._storage.keys(store._prefix(uid)) == []


def test_a_person_is_dropped_from_the_old_shared_excel():
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Call Log"
    ws.append(call_files.LOG_HEADERS)
    ws.append(["2026-11-01", "10:00", "Ravi", "+919876543210", "Topic"])
    ws.append(["2026-11-02", "11:00", "Mala", "+919000011111", "Other"])
    buf = io.BytesIO()
    wb.save(buf)
    out = load_workbook(io.BytesIO(call_files.drop_contact(buf.getvalue(), call_files.contact_key({"phone": "9876543210"}))))["Call Log"]
    assert out.max_row == 2 and out.cell(2, 3).value == "Mala"


def test_the_quick_recap_for_a_ringing_call_never_waits_for_the_ai_and_is_ready_next_time(world):
    client, _, _ = world
    h = sign_up(client)
    make_call(client, h)
    first = client.get("/api/app/pro/clients/lookup?phone=%2B919876543210&fast=1", headers=h).json()
    assert first["recap"]["headline"] == "1 earlier call"  # plain, at once
    for _ in range(60):  # the full recap is prepared in the background
        again = client.get("/api/app/pro/clients/lookup?phone=%2B919876543210&fast=1", headers=h).json()
        if again["recap"]["headline"] == "Ravi wants interiors":
            break
        time.sleep(0.05)
    assert again["recap"]["headline"] == "Ravi wants interiors" and again["recap"]["opening"]
