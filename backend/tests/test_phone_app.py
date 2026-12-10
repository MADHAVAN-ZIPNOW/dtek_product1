"""The DTEK phone app backend: accounts, a call from recording to files, the WhatsApp message, and privacy between people."""
import io
import json
import time

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.routes import app_routes
from app.services import call_agent, call_files, speech_groq
from app.services.app_users import UserStore
from app.services.call_agent import CallAgent, CallStore
from app.services.rate_limit import RateLimiter
from app.services.storage import FileStorage

ROWS = json.dumps([
    {"topic": "Idea: weekly demo", "summary": "Show progress every Friday.", "type": "Information", "priority": "Medium", "decision": "", "next_action": "", "owner": "", "due_date": "", "status": "", "link": "", "update_of": ""},
    {"topic": "Budget", "summary": "Budget approved.", "type": "Decision", "priority": "High", "decision": "Approved 50k", "next_action": "", "owner": "", "due_date": "", "status": "", "link": "", "update_of": ""},
    {"topic": "Send quote", "summary": "Quote needed.", "type": "Action Item", "priority": "High", "decision": "", "next_action": "Send the quote", "owner": "Ravi", "due_date": "10-Dec-2026", "status": "Not Started", "link": "", "update_of": ""},
])


class FakeClaude:
    async def run_custom(self, prompt, options, timeout=120, sem=None):
        if "rows of a discussion log" in prompt:
            return ROWS
        if "Write JSON with exactly these keys" in prompt:
            return json.dumps({"title": "Quote and budget", "summary": "Budget approved. Ravi sends the quote.",
                               "whatsapp": "Thanks for the call. Budget approved; please send the quote by 10 Dec."})
        return "Hi, thanks! Budget approved, quote by 10 Dec."


@pytest.fixture
def world(tmp_path, monkeypatch):
    async def fake_transcribe(audio, ffmpeg, on_progress=None, names=""):
        return [{"speaker": "", "text": "Let us do a weekly demo. Budget approved. Ravi will send the quote.", "offset": 0}], {"seconds": 10, "unread": 0}

    monkeypatch.setattr(speech_groq, "transcribe_full", fake_transcribe)

    async def fake_convert(src, dst, ffmpeg, clean=False):
        open(dst, "wb").write(b"mp3")  # stands in for ffmpeg: the test recordings are not real audio

    monkeypatch.setattr(call_agent, "extract_audio", fake_convert)
    monkeypatch.setattr(app_routes, "_limiter", RateLimiter(max_requests=1000, window_seconds=60))  # each test starts with a fresh rate limit
    monkeypatch.setattr(call_agent, "find_ffmpeg", lambda *a, **k: "ffmpeg")
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(404)))
    app = FastAPI()
    app.state.users = UserStore(FileStorage(tmp_path), "secret")
    app.state.calls = CallAgent(FakeClaude(), "haiku", CallStore(FileStorage(tmp_path), "secret"), http, "91")
    app.include_router(app_routes.router)
    app.include_router(app_routes.public)

    class Settings:
        meeting_upload_max_mb = 5

    app.dependency_overrides[app_routes.get_settings] = lambda: Settings()
    with TestClient(app) as client:  # kept open so the background work of a call can finish between requests
        yield client, app, []


def sign_up(client, email="a@x.com", name="Asha"):
    r = client.post("/api/app/signup", json={"name": name, "email": email, "password": "longenough1"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def wait_done(client, headers, call_id):
    for _ in range(200):
        c = client.get(f"/api/app/calls/{call_id}", headers=headers).json()
        if c["status"] != "processing":
            return c
        time.sleep(0.05)
    raise AssertionError("call did not finish")


def audio(name="call.m4a", data=b"fake-audio"):
    return {"audio": (name, io.BytesIO(data), "audio/mp4")}


def test_sign_up_sign_in_and_wrong_password(world):
    client, _, _ = world
    sign_up(client)
    assert client.post("/api/app/signup", json={"name": "Asha", "email": "A@x.com", "password": "longenough1"}).status_code == 409
    ok = client.post("/api/app/signin", json={"email": "A@X.com", "password": "longenough1"})
    assert ok.status_code == 200 and ok.json()["user"]["name"] == "Asha" and "hash" not in ok.text
    assert client.post("/api/app/signin", json={"email": "a@x.com", "password": "wrong-password"}).status_code == 401
    assert client.post("/api/app/signup", json={"name": "Bala", "email": "b@x.com", "password": "short"}).status_code == 422


def test_calls_need_a_valid_token(world):
    client, _, _ = world
    assert client.get("/api/app/calls").status_code == 401
    assert client.get("/api/app/calls", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_tokens_expire_and_cannot_be_forged(tmp_path):
    store = UserStore(FileStorage(tmp_path), "secret")
    user = store.sign_up("Asha", "a@x.com", "longenough1")
    token = store.issue(user["id"])
    assert store.verify(token)["id"] == user["id"]
    assert store.verify(token[:-2] + ("11" if token[-2:] == "00" else "00")) is None  # always a different ending
    assert UserStore(FileStorage(tmp_path), "other-secret").verify(token) is None
    uid, _, sig = token.split(".")
    assert store.verify(f"{uid}.1.{sig}") is None


def test_a_call_becomes_notes_files_and_a_whatsapp_message(world):
    client, _, _ = world
    h = sign_up(client)
    r = client.post("/api/app/calls", headers=h, files=audio(),
                    data={"contact_name": "Ravi", "phone": "98765 43210", "direction": "incoming", "duration": "120", "started_at": "2026-11-28T10:00:00"})
    assert r.status_code == 202
    call = wait_done(client, h, r.json()["id"])
    assert call["status"] == "done", call
    assert call["title"] == "Quote and budget" and len(call["sections"]["ideas"]) == 1 and len(call["sections"]["actions"]) == 1
    assert call["whatsappLink"].startswith("https://wa.me/919876543210?text=") and set(call["files"]) == {"xlsx", "docx", "pptx"}
    xlsx = client.get(f"/api/app/calls/{call['id']}/file/xlsx", headers=h)
    ws = load_workbook(io.BytesIO(xlsx.content))["Call Log"]
    assert [c.value for c in ws[1]][:5] == ["Date", "Time", "Contact", "Phone", "Topic"] and ws.max_row == 4
    assert [c.value for c in ws[2]][:3] == ["2026-11-28", "15:30", "Ravi"]  # 10:00 UTC is 15:30 in India
    assert client.get(f"/api/app/calls/{call['id']}/file/docx", headers=h).content[:2] == b"PK"
    assert client.get(f"/api/app/calls/{call['id']}/file/pptx", headers=h).content[:2] == b"PK"


def test_the_server_keeps_only_the_notes_never_the_word_powerpoint_or_excel_files(world):
    client, _, _ = world
    h = sign_up(client)
    r = client.post("/api/app/calls", headers=h, files=audio(), data={"contact_name": "Ravi", "phone": "98765 43210", "started_at": "2026-11-28T10:00:00"})
    call = wait_done(client, h, r.json()["id"])
    keys = client.app.state.calls.store._storage.keys("calls/")
    assert keys and all(k.endswith(".json.enc") for k in keys), keys  # the notes only: no .docx, .pptx or .xlsx is saved
    for kind in ("xlsx", "docx", "pptx"):  # and every file is still made, when the phone asks for it
        assert client.get(f"/api/app/calls/{call['id']}/file/{kind}", headers=h).content[:2] == b"PK"
    assert [k for k in client.app.state.calls.store._storage.keys("calls/") if not k.endswith(".json.enc")] == []  # asking for them saved nothing


def test_every_call_adds_rows_to_the_same_excel_but_gets_its_own_word_and_powerpoint(world):
    client, _, _ = world
    h = sign_up(client)
    ids = []
    for who in ("Ravi", "Ravi"):  # even the same person calling twice
        r = client.post("/api/app/calls", headers=h, files=audio(), data={"contact_name": who, "started_at": "2026-11-28T10:00:00"})
        ids.append(r.json()["id"])
        wait_done(client, h, r.json()["id"])
    first, second = (client.get(f"/api/app/calls/{i}/file/xlsx", headers=h) for i in ids)
    assert first.content == second.content  # asked from either call, it is the same single file
    assert load_workbook(io.BytesIO(second.content))["Call Log"].max_row == 7  # header + 3 rows per call, nothing overwritten
    assert load_workbook(io.BytesIO(second.content)).sheetnames[0] == "Call Log"  # plus a Conversation sheet in the same file
    for i in ids:  # each call still has its own Word and PowerPoint
        assert client.get(f"/api/app/calls/{i}/file/docx", headers=h).content[:2] == b"PK"
        assert client.get(f"/api/app/calls/{i}/file/pptx", headers=h).content[:2] == b"PK"


def test_a_whatsapp_voice_message_goes_into_the_same_excel_with_via_and_date(world):
    client, _, _ = world
    h = sign_up(client)
    first = client.post("/api/app/calls", headers=h, files=audio(), data={"contact_name": "Ravi", "started_at": "2026-11-28T10:00:00"}).json()["id"]
    wait_done(client, h, first)
    second = client.post("/api/app/calls", headers=h, files=audio("voice.opus", b"x"), data={"source": "whatsapp", "direction": "received", "contact_name": "Ravi", "started_at": "2026-11-29T08:00:00"}).json()["id"]
    done = wait_done(client, h, second)
    assert done["source"] == "whatsapp"
    ws = load_workbook(io.BytesIO(client.get(f"/api/app/calls/{second}/file/xlsx", headers=h).content))["Call Log"]
    assert ws.cell(1, 14).value == "Via" and ws.cell(1, 1).value == "Date"
    vias = [ws.cell(r, 14).value for r in range(2, ws.max_row + 1)]
    assert "Phone call" in vias and "WhatsApp audio" in vias and ws.max_row == 7  # both in the one file: header + 3 rows each
    assert [ws.cell(r, 1).value for r in range(2, ws.max_row + 1)][-1] == "2026-11-29"


def test_an_old_excel_without_the_via_column_gets_it_added_and_keeps_its_rows():
    from app.services import call_files
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Call Log"
    ws.append(call_files.LOG_HEADERS[:-1])
    ws.append(["2026-11-01", "10:00", "Old", "", "Old topic"])
    buf = io.BytesIO()
    wb.save(buf)
    out = load_workbook(io.BytesIO(call_files.append_to_log(buf.getvalue(), {"contact_name": "New", "source": "whatsapp", "started_at": "2026-11-30T05:00:00+00:00", "title": "T", "summary": "S"})))["Call Log"]
    assert out.cell(1, 14).value == "Via" and out.cell(2, 5).value == "Old topic" and out.cell(3, 14).value == "WhatsApp audio"


def test_people_never_see_each_others_calls(world):
    client, _, _ = world
    a, b = sign_up(client, "a@x.com", "Asha"), sign_up(client, "b@x.com", "Bala")
    cid = client.post("/api/app/calls", headers=a, files=audio("c.m4a", b"x")).json()["id"]
    wait_done(client, a, cid)
    assert client.get("/api/app/calls", headers=b).json() == []
    for path in (f"/api/app/calls/{cid}", f"/api/app/calls/{cid}/file/xlsx", f"/api/app/calls/{cid}/whatsapp"):
        assert client.get(path, headers=b).status_code == 404
    assert client.delete(f"/api/app/calls/{cid}", headers=b).status_code == 404
    assert len(client.get("/api/app/calls", headers=a).json()) == 1


def test_whatsapp_tone_and_delete(world):
    client, _, _ = world
    h = sign_up(client)
    cid = client.post("/api/app/calls", headers=h, files=audio("c.m4a", b"x"), data={"phone": "+44 7700 900123"}).json()["id"]
    wait_done(client, h, cid)
    r = client.post(f"/api/app/calls/{cid}/whatsapp", headers=h, json={"tone": "formal"})
    assert r.status_code == 200 and r.json()["text"].startswith("Hi, thanks") and "wa.me/447700900123" in r.json()["link"]
    assert client.post(f"/api/app/calls/{cid}/whatsapp", headers=h, json={"tone": "rude"}).status_code == 422
    assert client.delete(f"/api/app/calls/{cid}", headers=h).status_code == 204
    assert client.get(f"/api/app/calls/{cid}", headers=h).status_code == 404


def test_bad_uploads_are_refused(world):
    client, _, _ = world
    h = sign_up(client)
    assert client.post("/api/app/calls", headers=h, files={"audio": ("evil.exe", io.BytesIO(b"MZ-not-audio"), "application/octet-stream")}).status_code == 422
    assert client.post("/api/app/calls", headers=h, files=audio("c.m4a", b"")).status_code == 422
    assert client.post("/api/app/calls", headers=h, files=audio("c.m4a", b"x" * (6 * 1024 * 1024))).status_code == 413


def test_a_failed_transcription_is_shown_with_the_reason(world, monkeypatch):
    client, _, _ = world

    async def silent(audio_path, ffmpeg, on_progress=None, names=""):
        return [], {"seconds": 0, "unread": 0}

    monkeypatch.setattr(speech_groq, "transcribe_full", silent)
    h = sign_up(client)
    cid = client.post("/api/app/calls", headers=h, files=audio("c.m4a", b"x")).json()["id"]
    c = wait_done(client, h, cid)
    assert c["status"] == "failed" and "No speech" in c["error"]


def test_phone_numbers_become_whatsapp_numbers():
    assert call_files.phone_digits("98765 43210") == "919876543210"
    assert call_files.phone_digits("09876543210") == "919876543210"
    assert call_files.phone_digits("+1 (415) 555-0100") == "14155550100"
    assert call_files.phone_digits("0044 7700 900123") == "447700900123"
    assert call_files.whatsapp_link("", "hi there").startswith("https://wa.me/?text=hi%20there")


def test_chat_uses_only_my_calls_and_can_search_the_web(world):
    client, app, _ = world
    a, b = sign_up(client, "a@x.com", "Asha"), sign_up(client, "b@x.com", "Bala")
    cid = client.post("/api/app/calls", headers=a, files=audio("c.m4a", b"x"), data={"contact_name": "Ravi"}).json()["id"]
    wait_done(client, a, cid)
    seen = {}

    async def spy(prompt, options, timeout=120, sem=None):
        seen.update(prompt=prompt, system=options.system_prompt, tools=options.allowed_tools)
        return "Ravi will send the quote."

    app.state.calls.claude.run_custom = spy
    r = client.post("/api/app/chat", headers=a, json={"message": "What did Ravi agree about the quote?", "history": [{"role": "user", "text": "hi"}]})
    assert r.status_code == 200 and r.json()["answer"] == "Ravi will send the quote."
    assert "Ravi" in seen["system"] and "Quote and budget" in seen["system"] and "Ravi will send the quote" in seen["system"]  # notes + what was said
    assert seen["tools"] == ["WebSearch", "WebFetch"] and "untrusted" in seen["system"]
    client.post("/api/app/chat", headers=b, json={"message": "What did Ravi agree?"})
    assert "Quote and budget" not in seen["system"] and "(no calls yet)" in seen["system"]  # Bala never sees Asha's calls
    assert client.post("/api/app/chat", json={"message": "hi"}).status_code == 401


def test_app_update_check_download_and_install_page(world, tmp_path, monkeypatch):
    client, _, _ = world
    (tmp_path / "version.json").write_text('{"versionCode": 7, "versionName": "1.2.0", "notes": "Faster", "mandatory": false}')
    (tmp_path / "DTEK.apk").write_bytes(b"PK-fake-apk")
    (tmp_path / "dtek-logo.png").write_bytes(b"png")
    monkeypatch.setattr(app_routes, "DOWNLOADS", tmp_path)
    v = client.get("/api/app/version").json()  # open to the phone before anyone signs in
    assert v["available"] is True and v["versionCode"] == 7 and v["versionName"] == "1.2.0" and v["url"].endswith("/download/DTEK.apk?src=app")
    assert client.get("/download/DTEK.apk").content == b"PK-fake-apk"
    assert client.get("/download/DTEK.apk").headers["content-type"] == "application/vnd.android.package-archive"
    page = client.get("/get")
    assert page.status_code == 200 and "Download for Android" in page.text and "1.2.0" in page.text
    (tmp_path / "DTEK.apk").unlink()
    assert client.get("/api/app/version").json()["available"] is False  # nothing published: the app offers no update
    assert client.get("/download/DTEK.apk").status_code == 404


def test_recordings_with_odd_names_are_accepted_by_type_or_content(world):
    client, _, _ = world
    h = sign_up(client)
    # a name that is only a date with dots (no real extension), declared as audio
    r = client.post("/api/app/calls", headers=h, files={"audio": ("call.2026_17-45", io.BytesIO(b"fake"), "audio/mp4")})
    assert r.status_code == 202
    # no name, no type, but the bytes are an MP4/M4A container
    r = client.post("/api/app/calls", headers=h, files={"audio": ("rec", io.BytesIO(b"\x00\x00\x00\x18ftypM4A " + b"x" * 20), "application/octet-stream")})
    assert r.status_code == 202
    # and a file that is not audio at all is still refused, with the reason
    bad = client.post("/api/app/calls", headers=h, files={"audio": ("notes.txt", io.BytesIO(b"hello world"), "text/plain")})
    assert bad.status_code == 422 and "not an audio recording" in bad.json()["detail"]


def test_the_recording_is_converted_to_mp3_before_groq_sees_it(world, monkeypatch):
    """Groq refused raw phone recordings ('file must be one of ...'). Whatever the phone saved, Groq gets an .mp3."""
    client, _, _ = world
    seen = {}

    async def fake_extract(src, dst, ffmpeg, clean=False):
        seen["src"], seen["dst"] = src, dst
        open(dst, "wb").write(b"mp3")

    async def spy_transcribe(audio_path, ffmpeg, on_progress=None, names=""):
        seen["to_groq"] = audio_path
        return [{"speaker": "", "text": "hello there", "offset": 0}], {"seconds": 3, "unread": 0}

    monkeypatch.setattr(call_agent, "extract_audio", fake_extract)
    monkeypatch.setattr(speech_groq, "transcribe_full", spy_transcribe)
    h = sign_up(client)
    cid = client.post("/api/app/calls", headers=h, files=audio("Call recording 12.05.amr", b"fake-amr")).json()["id"]
    wait_done(client, h, cid)
    assert seen["to_groq"].endswith("call.mp3") and seen["dst"] == seen["to_groq"] and not seen["src"].endswith(".mp3")


def test_calls_interrupted_by_a_restart_are_marked_failed_not_left_spinning(world):
    _, app, _ = world
    call = app.state.calls.new_call({"id": "user1"}, {"contact_name": "Ravi"})  # saved as "processing"; its work then died with the server
    assert app.state.calls.store.recover_interrupted() == 1
    saved = app.state.calls.store.get("user1", call["id"])
    assert saved["status"] == "failed" and "restarted" in saved["error"]
    assert app.state.calls.store.recover_interrupted() == 0  # nothing left to fix


def test_listing_many_calls_uses_one_storage_read():
    """The server froze when every call cost a database round trip; listing must read them all in one go."""
    import tempfile
    from pathlib import Path
    from app.services.storage import FileStorage

    class Counting(FileStorage):
        gets = items_calls = 0

        def get(self, key):
            Counting.gets += 1
            return super().get(key)

        def items(self, prefix, suffix=""):
            Counting.items_calls += 1
            return super().items(prefix, suffix)

    store = CallStore(Counting(tempfile.mkdtemp()), "secret")
    agent = CallAgent(None, "haiku", store, None)
    for i in range(6):
        agent.new_call({"id": "u"}, {"contact_name": f"P{i}"})
    Counting.gets = 0
    assert len(store.list("u")) == 6 and Counting.items_calls == 1


def test_the_powerpoint_is_colourful_and_has_the_conversation(world):
    from pptx import Presentation

    call = {"title": "Quote and budget", "summary": "Budget approved.", "contact_name": "Ravi", "owner_name": "Madhavan", "started_at": "2026-11-28T10:00:00",
            "rows": json.loads(ROWS), "dialogue": [{"speaker": "Madhavan", "text": "Shall we do a weekly demo?"}, {"speaker": "Ravi", "text": "Yes, budget approved."}]}
    deck = Presentation(io.BytesIO(call_files.build_pptx(call)))
    assert len(deck.slides) >= 6  # title, summary, ideas, decisions, actions, conversation, closing
    fills = {str(sh.fill.fore_color.rgb) for sl in deck.slides for sh in sl.shapes if sh.shape_type == 1 and sh.fill.type == 1}
    assert {"8B5CF6", "2FBF55", "FF8A00", "2F7DFF"} <= fills  # a different colour for ideas, decisions, actions and key points
    words = " ".join(sh.text_frame.text for sl in deck.slides for sh in sl.shapes if sh.has_text_frame)
    assert "Quote and budget" in words and "Send the quote" in words and "Ravi  Yes, budget approved." in words  # the speaker, then what they said


def test_the_word_file_names_who_said_what(world):
    from docx import Document

    call = {"title": "T", "summary": "S", "contact_name": "Ravi", "owner_name": "Madhavan", "started_at": "2026-11-28T10:00:00", "rows": [],
            "dialogue": [{"speaker": "Madhavan", "text": "Hello Ravi"}, {"speaker": "Ravi", "text": "Hello"}]}
    doc = Document(io.BytesIO(call_files.build_docx(call)))
    assert "Between Madhavan and Ravi" in "\n".join(p.text for p in doc.paragraphs)
    rows = [[c.text for c in r.cells] for t in doc.tables for r in t.rows]
    assert ["Madhavan", "Hello Ravi"] in rows and ["Ravi", "Hello"] in rows  # the conversation table: who, then what was said


def test_the_conversation_step_keeps_english_words_english_and_names_the_speakers(world):
    client, app, _ = world
    seen = {}

    async def spy(prompt, options, timeout=120, sem=None):
        seen["prompt"] = prompt
        return json.dumps([{"speaker": "me", "text": "நாளைக்கு meeting இருக்கா?"}, {"speaker": "them", "text": "ஆமா, deadline முடிஞ்சுது"}])

    app.state.calls.claude.run_custom = spy
    import asyncio

    call = app.state.calls.new_call({"id": "u9", "name": "Madhavan"}, {"contact_name": "Ravi"})
    turns = asyncio.run(app.state.calls._dialogue(call, "Madhavan", "Ravi", [{"text": "நாளைக்கு மீட்டிங் இருக்கா ஆமா டெட்லைன் முடிஞ்சுது"}]))
    assert [t["speaker"] for t in turns] == ["Madhavan", "Ravi"]  # "me" and "them" become the real names
    assert "meeting, deadline, okay" in seen["prompt"] and "Never turn an English word into Tamil letters" in seen["prompt"]
    assert "மீட்டிங்" in seen["prompt"]  # the rule shows Claude what to turn back into English


def test_a_speaker_split_that_drops_words_keeps_what_was_said(world):
    client, app, _ = world
    said = "நாளைக்கு meeting இருக்கா, அப்புறம் budget பத்தியும் பேசணும், deadline இந்த வாரம் Friday தான், client கிட்ட சொல்லிடுங்க"

    async def lazy(prompt, options, timeout=120, sem=None):  # Claude shortens the text: words are lost
        return json.dumps([{"speaker": "me", "text": "meeting இருக்கா"}])

    app.state.calls.claude.run_custom = lazy
    import asyncio

    call = app.state.calls.new_call({"id": "u10", "name": "Madhavan"}, {"contact_name": "Ravi"})
    turns = asyncio.run(app.state.calls._dialogue(call, "Madhavan", "Ravi", [{"text": said}]))
    assert "".join(t["text"] for t in turns) == said  # nothing was lost; the part simply has no names

    from docx import Document

    doc = Document(io.BytesIO(call_files.build_docx(
        {"title": "T", "summary": "S", "contact_name": "Ravi", "owner_name": "M", "started_at": "2026-11-28T10:00:00", "rows": [],
         "dialogue": [{"speaker": "M", "text": "Hi"}, {"speaker": "", "text": said}]})))
    rows = [[c.text for c in r.cells] for t in doc.tables for r in t.rows]
    assert ["-", said] in rows  # a turn without a name keeps every word, with a dash instead of a name


def test_each_person_gets_their_own_excel_and_the_same_person_never_gets_a_second_one(world):
    client, _, _ = world
    h = sign_up(client)
    ids = {}
    for who, phone in (("Appa", "+91 96260 51422"), ("Akka", ""), ("Appa 💙", "096260 51422")):  # the third is Appa again: same number, other spelling
        r = client.post("/api/app/calls", headers=h, files=audio(), data={"contact_name": who, "phone": phone, "started_at": "2026-11-28T10:00:00"}).json()["id"]
        wait_done(client, h, r)
        ids[who] = r

    def sheet(cid):
        r = client.get(f"/api/app/calls/{cid}/file/xlsx", headers=h)
        return load_workbook(io.BytesIO(r.content))["Call Log"], r.headers["content-disposition"]

    appa, name = sheet(ids["Appa"])
    akka, akka_name = sheet(ids["Akka"])
    assert "Appa" in name and "Akka" in akka_name
    assert appa.max_row == 7 and akka.max_row == 4  # Appa: header + 2 calls x 3 rows; Akka: header + 1 call
    assert {appa.cell(r, 3).value for r in range(2, appa.max_row + 1)} == {"Appa", "Appa 💙"} or all("Appa" in str(appa.cell(r, 3).value) for r in range(2, appa.max_row + 1))
    assert all(akka.cell(r, 3).value == "Akka" for r in range(2, akka.max_row + 1))


def test_a_person_starts_with_their_rows_from_the_old_single_file():
    from app.services import call_files
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Call Log"
    ws.append(call_files.LOG_HEADERS[:-1])
    ws.append(["2026-11-01", "10:00", "Appa", "+919626051422", "Old topic"])
    ws.append(["2026-11-02", "11:00", "Akka", "+919943056350", "Other person"])
    buf = io.BytesIO()
    wb.save(buf)
    seeded = call_files.seed_from_master(buf.getvalue(), {"contact_name": "Appa", "phone": "9626051422"})
    out = load_workbook(io.BytesIO(seeded))["Call Log"]
    assert out.max_row == 2 and out.cell(2, 5).value == "Old topic"  # only Appa's row came over
    assert call_files.seed_from_master(buf.getvalue(), {"contact_name": "Someone new"}) is None


def test_saying_who_a_whatsapp_voice_message_was_with_moves_it_to_that_persons_excel(world):
    client, _, _ = world
    h = sign_up(client)
    known = client.post("/api/app/calls", headers=h, files=audio(), data={"contact_name": "Appa", "started_at": "2026-11-28T10:00:00"}).json()["id"]
    wait_done(client, h, known)
    note = client.post("/api/app/calls", headers=h, files=audio("v.opus", b"x"), data={"source": "whatsapp", "started_at": "2026-11-29T08:00:00"}).json()["id"]
    wait_done(client, h, note)

    def sheet(cid):
        r = client.get(f"/api/app/calls/{cid}/file/xlsx", headers=h)
        return load_workbook(io.BytesIO(r.content))["Call Log"], r.headers["content-disposition"]

    unknown, name = sheet(note)
    assert "Unknown contact" in name and unknown.max_row == 4
    assert client.post(f"/api/app/calls/{note}/contact", headers=h, json={"contact_name": ""}).status_code == 422
    assert client.post(f"/api/app/calls/{note}/contact", headers=h, json={"contact_name": "Appa"}).status_code == 200
    appa, name = sheet(note)
    assert "Appa" in name and appa.max_row == 7  # Appa's call (3 rows) + the voice message (3 rows) + header
    assert "WhatsApp audio" in {appa.cell(r, 14).value for r in range(2, appa.max_row + 1)}
    assert appa.cell(1, 15).value == "ID" and appa.column_dimensions["O"].hidden
    assert client.get("/api/app/calls", headers=h).json()[0]["contact_name"] in ("Appa",)


def _talk(n=40):
    return [{"speaker": "Madhavan" if i % 2 == 0 else "Appa", "text": f"Turn {i}: " + "this is what was said in the call, word for word. " * (1 + i % 4)} for i in range(n)]


def test_word_powerpoint_and_excel_all_carry_the_whole_conversation_with_who_said_what():
    from app.services import call_files
    from docx import Document
    from pptx import Presentation
    call = {"id": "abc", "owner_name": "Madhavan", "contact_name": "Appa", "phone": "+919626051422", "started_at": "2026-11-30T14:30:00+00:00", "duration": 125,
            "title": "Alarm system", "summary": "S", "rows": [], "dialogue": _talk(), "lines": [{"text": "x"}]}
    doc = Document(io.BytesIO(call_files.build_docx(call)))
    text = " ".join(c.text for t in doc.tables for r in t.rows for c in r.cells)
    assert "Turn 0:" in text and "Turn 39:" in text and "Madhavan" in text and "Appa" in text  # every turn, with the speaker
    assert any(p.text.startswith("Conversation (40 turns)") for p in doc.paragraphs)
    deck = Presentation(io.BytesIO(call_files.build_pptx(call)))
    words = " ".join(sh.text_frame.text for sl in deck.slides for sh in sl.shapes if sh.has_text_frame)
    assert "Turn 0:" in words and "Turn 39:" in words and len(deck.slides) > 5  # all turns, spread over several slides
    wb = load_workbook(io.BytesIO(call_files.append_to_log(None, call)))
    cs = wb["Conversation"]
    assert cs.max_row == 41 and cs.cell(2, 5).value == "Madhavan" and cs.cell(3, 5).value == "Appa" and "Turn 39:" in cs.cell(41, 6).value
    assert wb["Call Log"].max_row == 2
    assert load_workbook(io.BytesIO(call_files.remove_call(call_files.append_to_log(None, call), "abc")))["Conversation"].max_row == 1  # a moved call takes its conversation along


def test_a_call_whose_speakers_could_not_be_told_apart_still_shows_every_word():
    from app.services import call_files
    from docx import Document
    call = {"id": "z", "owner_name": "Me", "started_at": "2026-11-30T14:30:00+00:00", "title": "T", "summary": "S", "rows": [],
            "dialogue": [{"speaker": "", "text": "first part"}, {"speaker": "", "text": "second part"}], "lines": []}
    doc = Document(io.BytesIO(call_files.build_docx(call)))
    assert "second part" in " ".join(c.text for t in doc.tables for r in t.rows for c in r.cells)
    assert load_workbook(io.BytesIO(call_files.append_to_log(None, call)))["Conversation"].max_row == 3




def test_audio_shared_to_the_app_is_processed_and_labelled_shared_audio(world):
    client, _, _ = world
    h = sign_up(client)
    cid = client.post("/api/app/calls", headers=h, files=audio("share.opus", b"x"), data={"source": "shared", "contact_name": "Ravi", "started_at": "2026-11-29T08:00:00"}).json()["id"]
    done = wait_done(client, h, cid)
    assert done["source"] == "shared"
    ws = load_workbook(io.BytesIO(client.get(f"/api/app/calls/{cid}/file/xlsx", headers=h).content))["Call Log"]
    assert "Shared audio" in {ws.cell(r, 14).value for r in range(2, ws.max_row + 1)}
    odd = client.post("/api/app/calls", headers=h, files=audio("a.m4a", b"x"), data={"source": "nonsense"}).json()["id"]
    assert wait_done(client, h, odd)["source"] == "phone"  # anything unknown counts as a phone call


def test_a_voice_message_with_only_a_name_joins_the_excel_that_person_already_has(world):
    client, _, _ = world
    h = sign_up(client)
    call = client.post("/api/app/calls", headers=h, files=audio(), data={"contact_name": "Appa", "phone": "+91 96260 51422", "started_at": "2026-11-28T10:00:00"}).json()["id"]
    wait_done(client, h, call)
    shared = client.post("/api/app/calls", headers=h, files=audio("v.opus", b"x"), data={"source": "whatsapp", "contact_name": "Appa", "started_at": "2026-11-29T08:00:00"}).json()["id"]
    done = wait_done(client, h, shared)
    assert done["phone"] == "+91 96260 51422"  # the number of the Appa the owner already talked to
    one = client.get(f"/api/app/calls/{call}/file/xlsx", headers=h).content
    two = client.get(f"/api/app/calls/{shared}/file/xlsx", headers=h).content
    assert one == two and load_workbook(io.BytesIO(one))["Call Log"].max_row == 7  # one file for Appa: the call and the voice message

    unknown = client.post("/api/app/calls", headers=h, files=audio("w.opus", b"x"), data={"source": "whatsapp", "started_at": "2026-11-30T08:00:00"}).json()["id"]
    wait_done(client, h, unknown)
    assert client.post(f"/api/app/calls/{unknown}/contact", headers=h, json={"contact_name": "appa"}).status_code == 200  # set later, other capitals
    final = load_workbook(io.BytesIO(client.get(f"/api/app/calls/{unknown}/file/xlsx", headers=h).content))["Call Log"]
    assert final.max_row == 10  # it moved into Appa's file as well


def test_one_persons_excel_is_in_time_order_with_each_conversation_shaded_and_nothing_lost():
    import io as _io
    from openpyxl import load_workbook as _lw
    from app.services import call_files as cf

    def call(cid, when, via_source, topic):
        return {"id": cid, "contact_name": "Ravi", "phone": "9876543210", "started_at": when, "source": via_source,
                "rows": [{"topic": topic + " 1", "summary": "a"}, {"topic": topic + " 2", "summary": "b"}], "dialogue": [{"speaker": "Ravi", "text": topic + " words"}]}

    data = cf.append_to_log(None, call("late", "2026-12-05T10:00:00+00:00", "whatsapp", "late"))
    data = cf.append_to_log(data, call("early", "2026-12-04T10:00:00+00:00", "phone", "early"))  # finished later, happened earlier
    wb = _lw(_io.BytesIO(data))
    ws = wb["Call Log"]
    assert [ws.cell(i, 5).value for i in range(2, 6)] == ["early 1", "early 2", "late 1", "late 2"]
    assert [ws.cell(i, 14).value for i in range(2, 6)] == ["Phone call", "Phone call", "WhatsApp audio", "WhatsApp audio"]
    assert ws.cell(2, 5).fill.fill_type is None and ws.cell(4, 5).fill.fill_type == "solid"  # the next conversation has its own shade
    assert [wb["Conversation"].cell(i, 6).value for i in (2, 3)] == ["early words", "late words"]


def test_only_the_candidate_sheet_login_is_offered_its_own_version(world, tmp_path, monkeypatch):
    client, _, _ = world
    (tmp_path / "version.json").write_text('{"versionCode": 50, "versionName": "1.0.49"}')
    (tmp_path / "version-wecare.json").write_text('{"versionCode": 51, "versionName": "1.0.50"}')
    (tmp_path / "DTEK.apk").write_bytes(b"public")
    (tmp_path / "DTEK-wecare.apk").write_bytes(b"special")
    monkeypatch.setattr(app_routes, "DOWNLOADS", tmp_path)
    monkeypatch.setenv("CANDIDATE_SHEET_USERS", "wecare@x.com")
    other, wecare = sign_up(client, "o@x.com"), sign_up(client, "wecare@x.com", "We")
    assert client.get("/api/app/version").json()["versionName"] == "1.0.49"
    assert client.get("/api/app/version", headers=other).json()["versionName"] == "1.0.49"
    v = client.get("/api/app/version", headers=wecare).json()
    assert v["versionName"] == "1.0.50" and v["available"] is True and v["url"].endswith("/download/DTEK-wecare.apk")
    assert client.get("/download/DTEK.apk").content == b"public"
