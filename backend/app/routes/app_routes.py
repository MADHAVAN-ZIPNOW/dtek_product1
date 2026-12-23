"""The API the Iyampal phone app talks to (everything under /api/app).

Sign up / sign in give the phone a signed token; no owner key is ever typed or sent by the phone. Each person only ever sees their own
calls. Uploading a recording starts the work in the background; the phone checks the call's status and then downloads the files.
"""
from __future__ import annotations

import asyncio
import hashlib
import html
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel, Field

from ..config import Settings, get_settings
from ..services import call_files, candidate_sheet, doc_files, log_monitor
from ..services.app_users import AccountError
from ..services.call_agent import EXTRA_KINDS, FILE_KINDS, TONES
from ..services.rate_limit import RateLimiter

router = APIRouter(prefix="/api/app", tags=["phone-app"])
public = APIRouter(tags=["phone-app-download"])  # the download link and the install page: open to anyone, no sign-in
DOWNLOADS = Path(os.getenv("DOWNLOADS_DIR") or Path(__file__).resolve().parents[3] / "downloads")
_limiter = RateLimiter(max_requests=12, window_seconds=60)  # sign-in / sign-up attempts per address
_limiter_chat = RateLimiter(max_requests=20, window_seconds=60)  # chat messages per person
_limiter_voice = RateLimiter(max_requests=40, window_seconds=60)  # pieces of speech per person (hands-free mode)


def looks_like_audio(head: bytes) -> bool:
    """The first bytes of the common audio containers: MP4/M4A/3GP, MP3, WAV, Ogg/Opus, AMR, FLAC, WebM, AAC."""
    return (head[4:8] == b"ftyp" or head[:3] == b"ID3" or head[:4] in (b"RIFF", b"OggS", b"fLaC", b"\x1aE\xdf\xa3") or head[:5] == b"#!AMR"
            or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0))


AUDIO_TYPES = (".m4a", ".mp3", ".aac", ".wav", ".amr", ".ogg", ".opus", ".3gp", ".mp4", ".flac", ".webm")


class SignUp(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str = Field(max_length=120)
    password: str = Field(min_length=8, max_length=200)


class SignIn(BaseModel):
    email: str = Field(max_length=120)
    password: str = Field(max_length=200)


class ChatTurn(BaseModel):
    role: str = Field(max_length=12)
    text: str = Field(max_length=4000)


class Chat(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)


class Contact(BaseModel):
    contact_name: str = Field(min_length=1, max_length=80)
    phone: str = Field(default="", max_length=30)


class Tone(BaseModel):
    tone: str = "friendly"


async def current_user(request: Request) -> dict:
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    user = await asyncio.to_thread(request.app.state.users.verify, token) if token else None
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in again.")
    stats = getattr(request.app.state, "stats", None)
    if stats is not None:
        stats.seen(user["id"])
    return user


User = Annotated[dict, Depends(current_user)]


def _guard(request: Request) -> None:
    if not _limiter.check(request.client.host if request.client else "unknown"):
        raise HTTPException(status_code=429, detail="Too many attempts. Wait a minute and try again.")


def _dial(user: dict) -> str | None:
    """The phone code of the person's country, for WhatsApp links to numbers saved without a country code."""
    from ..services import countries as cc
    c = cc.get(user.get("country", ""))
    return c["dial"] if c else None


async def _account(request: Request, action) -> dict:
    _guard(request)
    try:
        user = await asyncio.to_thread(action)
    except AccountError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    return {"token": request.app.state.users.issue(user["id"]), "user": user}


@router.get("/ping")
async def ping() -> dict:
    """The phone calls this first, to check it can reach the server."""
    return {"ok": True, "app": "dtek"}


@router.post("/signup")
async def sign_up(body: SignUp, request: Request) -> dict:
    return await _account(request, lambda: request.app.state.users.sign_up(body.name, body.email, body.password))


@router.post("/signin")
async def sign_in(body: SignIn, request: Request) -> dict:
    return await _account(request, lambda: request.app.state.users.sign_in(body.email, body.password))


class ForgotIn(BaseModel):
    email: str = Field(max_length=120)


class ResetIn(BaseModel):
    email: str = Field(max_length=120)
    code: str = Field(min_length=4, max_length=10)
    new_password: str = Field(min_length=8, max_length=200)


@router.post("/password/forgot")
async def password_forgot(body: ForgotIn, request: Request) -> dict:
    """E-mails a 6-digit code. The answer is the same whether or not the address has an account, so nobody can use this to find out who is signed up."""
    _guard(request)
    mailer = getattr(request.app.state, "mailer", None)
    if mailer is None or not mailer.sender:
        raise HTTPException(status_code=503, detail="E-mail is not set up on the server yet, so a code cannot be sent. Please contact support.")
    found = await asyncio.to_thread(request.app.state.users.start_reset, body.email)
    if found:
        user, code = found
        page = (f"<p>Hi {html.escape(user['name'].split()[0])},</p><p>Your code to choose a new password:</p>"
                f"<p><b style=\"font-size:24px;letter-spacing:4px\">{code}</b></p><p>It works for 15 minutes. If you did not ask for this, ignore this e-mail: your password has not changed.</p>")
        try:
            await mailer.send_message("Your password code", page, [body.email.strip()])
        except Exception as exc:  # noqa: BLE001 - the reason goes to the log, not to a stranger
            import logging
            logging.getLogger("uvicorn.error").warning("password e-mail failed: %s", type(exc).__name__)
    return {"ok": True}


@router.post("/password/reset")
async def password_reset(body: ResetIn, request: Request) -> dict:
    _guard(request)
    try:
        await asyncio.to_thread(request.app.state.users.finish_reset, body.email, body.code, body.new_password)
    except AccountError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    return {"ok": True}


class ForgotIn(BaseModel):
    email: str = Field(max_length=120)


class ResetIn(BaseModel):
    email: str = Field(max_length=120)
    code: str = Field(min_length=4, max_length=12)
    new_password: str = Field(min_length=8, max_length=200)


@router.post("/password/forgot")
async def password_forgot(body: ForgotIn, request: Request) -> dict:
    """Sends a 6-digit code to the e-mail if there is an account with it. The answer is the same either way (nobody can use this to find out who has an account)."""
    _guard(request)
    mailer = getattr(request.app.state, "mailer", None)
    if mailer is None or not mailer.sender:
        raise HTTPException(status_code=503, detail="E-mail is not set up on the server yet, so a code cannot be sent. Please contact support.")
    found = await asyncio.to_thread(request.app.state.users.start_reset, body.email)
    if found:
        user, code = found
        page = (f"<p>Hi {html.escape(user['name'].split()[0])},</p><p>Your password reset code: <b style=\"font-size:22px;letter-spacing:3px\">{code}</b></p>"
                "<p>It works for 15 minutes. If you did not ask for this, ignore this e-mail: your password has not changed.</p>")
        try:
            await mailer.send_message("Your password reset code", page, [user["email"]])
        except Exception as exc:  # noqa: BLE001 - the reason stays in the server log
            import logging
            logging.getLogger("uvicorn.error").warning("reset e-mail failed: %s", type(exc).__name__)
            raise HTTPException(status_code=502, detail="The e-mail could not be sent just now. Try again in a minute.") from exc
    return {"ok": True}


@router.post("/password/reset")
async def password_reset(body: ResetIn, request: Request) -> dict:
    _guard(request)
    try:
        await asyncio.to_thread(request.app.state.users.finish_reset, body.email, body.code, body.new_password)
    except AccountError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    return {"ok": True}


class CountryIn(BaseModel):
    code: str = Field(min_length=2, max_length=2)
    apply_to_bills: bool = True


@router.get("/countries")
async def countries() -> dict:
    """The countries a person can choose, with their money, tax, date style and the call-recording guidance."""
    from ..services import countries as cc
    return {"countries": cc.all_countries(), "guidance": cc.GROUPS}


@router.put("/country")
async def set_country(body: CountryIn, request: Request, user: User) -> dict:
    """The person's country: it sets the phone code for WhatsApp links and (when asked) the money, tax and date style on the restaurant bills."""
    from ..services import countries as cc
    c = cc.get(body.code)
    if c is None:
        raise HTTPException(status_code=422, detail="That country is not in the list.")
    me = await asyncio.to_thread(request.app.state.users.set_country, user["id"], c["code"])
    if body.apply_to_bills:
        await asyncio.to_thread(request.app.state.restaurant.set_profile, user["id"], {"currency": c["currency"], "tax_label": c["tax_label"], "gst_percent": c["tax_rate"], "date_format": c["date_format"]})
    return {"user": me, "country": c}


class DeleteAccount(BaseModel):
    password: str


@router.post("/account/delete")
async def delete_account(body: DeleteAccount, request: Request, user: User) -> dict:
    """Deletes the account for good: the login, every call, file and Excel, and the restaurant data. The password is asked again to confirm."""
    if not _limiter.check(user["id"]):
        raise HTTPException(status_code=429, detail="Too many tries. Wait a minute.")
    try:
        await asyncio.to_thread(request.app.state.users.delete_account, user["id"], body.password)
    except AccountError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    deleted = await asyncio.to_thread(request.app.state.calls.store.delete_all, user["id"])
    await asyncio.to_thread(request.app.state.restaurant.delete_all, user["id"])
    return {"deleted": True, "deleted_calls": deleted}


def _is_admin(user: dict, settings: Settings) -> bool:
    admins = set(getattr(settings, "admin_users", ()))
    return bool({(user.get("email") or "").lower(), (user.get("name") or "").lower()} & admins)  # the same rule as the Claude tab: an e-mail or the account name


@router.get("/me")
async def me(user: User, settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    return {**user, "is_admin": _is_admin(user, settings)}


@router.get("/admin/stats")
async def admin_stats(request: Request, user: User, settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    """For the owner of the app (the e-mails in ADMIN_EMAILS): how many people use it and how many downloaded it. Counts only."""
    if not _is_admin(user, settings):
        raise HTTPException(status_code=403, detail="Only the owner of the app can see this.")
    users = await asyncio.to_thread(request.app.state.users._load, True)
    calls = await asyncio.to_thread(lambda: sum(1 for k in request.app.state.calls.store._storage.keys("calls/") if k.endswith(".json.enc")))
    return await asyncio.to_thread(request.app.state.stats.snapshot, users, calls)


@router.get("/admin/logs")
async def admin_logs(user: User, settings: Annotated[Settings, Depends(get_settings)], level: str = "", search: str = "", limit: int = 200, since: float = 0.0, hide_requests: int = 0) -> dict:
    """For the owner (ADMIN_EMAILS): the last server log lines kept in memory (numbers, e-mail addresses and keys masked), with counts for the last 24 hours."""
    if not _is_admin(user, settings):
        raise HTTPException(status_code=403, detail="Only the owner of the app can see this.")
    return log_monitor.monitor.snapshot(level[:8], search[:80], limit, since, bool(hide_requests))


@public.get("/monitor", response_class=HTMLResponse, include_in_schema=False)
async def monitor_page() -> HTMLResponse:
    """The log monitor page. It holds no data itself: it signs the owner in and reads /api/app/admin/logs."""
    return HTMLResponse(log_monitor.PAGE, headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex", "X-Frame-Options": "DENY"})


@router.post("/calls", status_code=202)
async def upload_call(
    request: Request,
    user: User,
    settings: Annotated[Settings, Depends(get_settings)],
    audio: UploadFile = File(...),
    contact_name: str = Form(""),
    phone: str = Form(""),
    direction: str = Form(""),
    duration: int = Form(0),
    started_at: str = Form(""),
    source: str = Form(""),  # "whatsapp" for a WhatsApp voice message; anything else is a phone call
    label: str = Form(""),   # the recording's file name, shown on the card while it is processed
) -> dict:
    """The phone sends one recorded call. Returns at once; the text, notes, files and WhatsApp message are made in the background."""
    ext = Path(audio.filename or "").suffix.lower()
    ctype = (audio.content_type or "").lower()
    agent = request.app.state.calls
    ws = getattr(request.app.state, "workspace", None)
    if os.getenv("CONSENT_REQUIRED", "0") == "1" and ws is not None and not await asyncio.to_thread(ws.consent_ok, user["id"]):
        raise HTTPException(status_code=403, detail="Please accept the recording notice in the Iyampal app first (Settings, Privacy and your data).")
    workdir = Path(tempfile.mkdtemp(prefix="call-"))
    path, size, cap = workdir / "call.bin", 0, settings.meeting_upload_max_mb * 1024 * 1024
    digest = hashlib.sha256()
    try:
        with path.open("wb") as out:
            first = True
            while chunk := await audio.read(1024 * 1024):
                if first:
                    first = False
                    # Phones name recordings in all sorts of ways (dates with dots, no extension, odd types). Accept it if the name, the
                    # declared type OR the first bytes say audio: ffmpeg works out the real format from the content, never from the name.
                    if ext not in AUDIO_TYPES and not ctype.startswith(("audio/", "video/")) and not looks_like_audio(chunk):
                        raise HTTPException(status_code=422, detail=f"That is not an audio recording ({ext or ctype or 'unknown type'}).")
                size += len(chunk)
                if size > cap:
                    raise HTTPException(status_code=413, detail="That recording is too large.")
                out.write(chunk)
                digest.update(chunk)
        if size == 0:
            raise HTTPException(status_code=422, detail="The recording is empty.")
    except BaseException:
        shutil.rmtree(workdir, ignore_errors=True)
        raise
    sha = digest.hexdigest()
    for same in await asyncio.to_thread(agent.store.list, user["id"]):
        if same.get("audio_sha") == sha and same.get("status") == "processing":
            shutil.rmtree(workdir, ignore_errors=True)  # this exact recording is already being made into notes: never twice, so no double rows in the sheet
            return {"id": same["id"], "status": same["status"]}
    call = await asyncio.to_thread(agent.new_call, user, {"contact_name": contact_name, "phone": phone, "direction": direction, "duration": duration, "started_at": started_at, "source": source, "label": label})
    call["audio_sha"] = sha
    await asyncio.to_thread(agent.store.save, call)
    if call.get("candidate_sheet") or os.getenv("KEEP_AUDIO_FOR_RETRY", "") == "all":
        # the recording is kept (encrypted) only until the notes are made, so a failed or cut-off call is made again by the server itself; then it is deleted
        try:
            await asyncio.to_thread(lambda: agent.store.keep_audio(user["id"], call["id"], path.read_bytes()))
        except Exception:  # noqa: BLE001 - no retry copy: the call is still processed normally
            pass
    asyncio.create_task(agent.process(call, str(path)))
    return {"id": call["id"], "status": call["status"]}


@router.get("/calls")
async def list_calls(request: Request, user: User) -> list[dict]:
    if candidate_sheet.enabled_for(user.get("email")):  # the WeCare4U login: anything that could not be written to the sheet earlier is sent again (in the background)
        asyncio.create_task(request.app.state.calls.retry_sheet(user))
    return await asyncio.to_thread(request.app.state.calls.store.list, user["id"])


async def _get(request: Request, user: dict, call_id: str) -> dict:
    call = await asyncio.to_thread(request.app.state.calls.store.get, user["id"], call_id)
    if call is None:
        raise HTTPException(status_code=404, detail="Call not found.")
    return call


@router.post("/chat")
async def chat(body: Chat, request: Request, user: User) -> dict:
    """Talk to Iyampal Assistant: ask anything, search the web, or ask about your own past calls. Only this person's calls are ever used."""
    if not _limiter_chat.check(user["id"]):
        raise HTTPException(status_code=429, detail="Slow down a little and try again in a minute.")
    try:
        answer = await request.app.state.calls.chat(user, body.message, [t.model_dump() for t in body.history])
    except Exception as exc:  # noqa: BLE001 - a clear message for the phone, details stay in the server log
        import logging
        logging.getLogger("uvicorn.error").warning("chat failed: %s: %s", type(exc).__name__, str(exc)[:300].replace(user["name"], "-"))  # the reason, never the person's words
        raise HTTPException(status_code=502, detail="Iyampal Assistant could not answer just now. Please try again.") from exc
    return {"answer": answer}


@router.post("/assistant/listen")
async def assistant_listen(request: Request, user: User, audio: UploadFile = File(...), forced: int = 0, tamil: int = 1) -> dict:
    """Hands-free Iyampal: one piece of speech from the phone. Answers only after "Hi Iyampal" (or inside a running conversation); other speech is dropped."""
    if not _limiter_voice.check(user["id"]):
        raise HTTPException(status_code=429, detail="Slow down a little.")
    data = await audio.read(3_000_001)
    if len(data) > 3_000_000 or len(data) < 800:
        raise HTTPException(status_code=422, detail="That audio piece is too long or empty.")
    from ..services.restaurant import RestaurantError
    try:
        return await request.app.state.voice.handle(user, data, bool(forced), bool(tamil))
    except RestaurantError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc


@router.get("/assistant/turns")
async def assistant_turns(request: Request, user: User, after: int = 0) -> list[dict]:
    """The spoken conversation so far (newest after `after`), so the Assistant screen shows what was said and answered."""
    return request.app.state.voice.turns_since(user["id"], after)


@router.get("/calls/{call_id}")
async def get_call(call_id: str, request: Request, user: User) -> dict:
    call = await _get(request, user, call_id)
    agent = request.app.state.calls
    return {**{k: v for k, v in call.items() if k != "user"}, "sections": call_sections(call), "whatsappLink": agent.whatsapp(call, _dial(user))["link"],
            "files": [k for k in FILE_KINDS if call["status"] == "done" and (k in ("xlsx", "docx", "pptx") or k in (call.get("extras") or []))]}


def call_sections(call: dict) -> dict:
    from ..services.call_files import sections

    return sections(call.get("rows") or [])


@router.get("/calls/{call_id}/file/{kind}")
async def download(call_id: str, kind: str, request: Request, user: User) -> Response:
    if kind not in FILE_KINDS:
        raise HTTPException(status_code=404, detail="Unknown file.")
    call = await _get(request, user, call_id)
    store = request.app.state.calls.store
    if kind == "xlsx":  # one Excel per person the owner talks to, with every call or voice message with that person as rows
        data, name = await asyncio.to_thread(store.get_log, user["id"], call), f"DTEK Call Log - {call_files.contact_label(call)}.xlsx"
    else:
        name = f"call-{call_id[:6]}.{EXTRA_KINDS.get(kind, kind)}"
        data = await asyncio.to_thread(store.get_file, user["id"], call_id, kind)  # a file saved by an older version, if it is still there
        if data is None and call["status"] == "done":  # nothing is kept on the server: the file is made now from the call
            wss = getattr(request.app.state, "workspace", None)
            ws, logo = (await asyncio.to_thread(wss.get, user["id"]), await asyncio.to_thread(wss.get_logo, user["id"])) if wss else ({}, None)
            data = await asyncio.to_thread(doc_files.build, kind, call, ws, logo)
    if data is None:
        raise HTTPException(status_code=404, detail="The file is not ready yet.")
    return Response(content=data, media_type=FILE_KINDS[kind], headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/calls/{call_id}/sheet")
async def send_to_sheet(call_id: str, request: Request, user: User, force: bool = False) -> dict:
    """The WeCare4U login only: writes this call to the candidate Google Sheet again (the "Send to sheet" button) and says what the sheet answered."""
    if not candidate_sheet.enabled_for(user.get("email")):
        raise HTTPException(status_code=404, detail="Not available.")
    call = await _get(request, user, call_id)
    if call["status"] != "done":
        raise HTTPException(status_code=409, detail="Wait until the notes are ready.")
    result = await request.app.state.calls.resend_sheet(call, force)
    return {"ok": bool(result.get("ok")), "detail": result.get("detail", "")}


@router.post("/calls/{call_id}/contact")
async def set_contact(call_id: str, body: Contact, request: Request, user: User) -> dict:
    """Says who a call was with (WhatsApp voice messages do not say). Moves the call's rows to that person's Excel."""
    call = await _get(request, user, call_id)
    if call["status"] != "done":
        raise HTTPException(status_code=409, detail="Wait until the notes are ready.")
    call = await asyncio.to_thread(request.app.state.calls.store.set_contact, user["id"], call, body.contact_name, body.phone)
    return {"contact_name": call["contact_name"], "phone": call["phone"]}


@router.get("/calls/{call_id}/whatsapp")
async def whatsapp(call_id: str, request: Request, user: User) -> dict:
    return request.app.state.calls.whatsapp(await _get(request, user, call_id), _dial(user))


@router.post("/calls/{call_id}/whatsapp")
async def reword_whatsapp(call_id: str, body: Tone, request: Request, user: User) -> dict:
    """The same message in another tone (friendly, formal or short)."""
    if body.tone not in TONES:
        raise HTTPException(status_code=422, detail="Choose friendly, formal or short.")
    call = await _get(request, user, call_id)
    if call["status"] != "done":
        raise HTTPException(status_code=409, detail="The call is still being processed.")
    agent = request.app.state.calls
    await agent.reword(call, body.tone)
    return agent.whatsapp(call, _dial(user))


@router.delete("/calls/{call_id}", status_code=204)
async def delete_call(call_id: str, request: Request, user: User) -> Response:
    if not await asyncio.to_thread(request.app.state.calls.store.delete, user["id"], call_id):
        raise HTTPException(status_code=404, detail="Call not found.")
    return Response(status_code=204)


# ---------- app updates: the phone asks "is there a newer version?" and downloads it from here ----------
def _version(name: str = "version.json") -> dict:
    try:
        v = json.loads((DOWNLOADS / name).read_text(encoding="utf8"))
    except (OSError, ValueError):
        v = {}
    return {"versionCode": int(v.get("versionCode", 0)), "versionName": str(v.get("versionName", "")), "notes": str(v.get("notes", "")),
            "mandatory": bool(v.get("mandatory", False))}


@router.get("/version")
async def latest_version(request: Request) -> dict:
    """The newest app version available. The app compares versionCode with its own and offers the update.
    A version made for one login only (version-wecare.json + DTEK-wecare.apk, the WeCare4U candidate sheet) is offered to that login alone; everyone else sees the normal version."""
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    user = await asyncio.to_thread(request.app.state.users.verify, token) if token else None
    base = str(request.base_url).rstrip("/")
    if user and candidate_sheet.enabled_for(user.get("email")) and (DOWNLOADS / "DTEK-wecare.apk").is_file():
        v = _version("version-wecare.json")
        if v["versionCode"] > 0:
            v["url"] = base + "/download/DTEK-wecare.apk"
            v["available"] = True
            return v
    v = _version()
    v["url"] = base + "/download/DTEK.apk?src=app"  # the app's own update: counted as an update, not a new download
    v["available"] = (DOWNLOADS / "DTEK.apk").is_file() and v["versionCode"] > 0
    return v


@public.get("/download/DTEK-wecare.apk", include_in_schema=False)
async def download_wecare_apk() -> FileResponse:
    """The login-only version. It is not linked anywhere; only /api/app/version offers it, and only to that login."""
    f = DOWNLOADS / "DTEK-wecare.apk"
    if not f.is_file():
        raise HTTPException(status_code=404, detail="Not published.")
    return FileResponse(f, media_type="application/vnd.android.package-archive", filename="DTEK.apk")


@public.get("/download/DTEK.apk")
async def download_apk(request: Request, src: str = "") -> FileResponse:
    f = DOWNLOADS / "DTEK.apk"
    if not f.is_file():
        raise HTTPException(status_code=404, detail="The app is not published yet.")
    rng = request.headers.get("range", "")
    stats = getattr(request.app.state, "stats", None)
    if stats is not None and (not rng or rng.startswith("bytes=0-")):  # count a download once, not every resumed piece
        await asyncio.to_thread(stats.download, _version()["versionName"], src == "app")
    return FileResponse(f, media_type="application/vnd.android.package-archive", filename="DTEK.apk")


@public.get("/download/dtek-logo.png", include_in_schema=False)
async def download_logo() -> FileResponse:
    f = DOWNLOADS / "dtek-logo.png"
    if not f.is_file():
        raise HTTPException(status_code=404, detail="Not found.")
    return FileResponse(f, media_type="image/png")


GET_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Download Iyampal for Android</title>
<meta name="description" content="Iyampal turns your phone calls into clear notes, promises, a follow-up message, and Word, Excel and PowerPoint files. Tamil and English.">
<meta property="og:title" content="Iyampal: call notes for your business"><meta property="og:description" content="Every call written clearly: summary, promises, follow-up message, Word, Excel and PowerPoint. Tamil and English. Download for Android.">
<meta property="og:image" content="{base}/download/dtek-logo.png"><meta property="og:type" content="website"><meta name="theme-color" content="#05060A">
<style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;background:radial-gradient(900px 600px at 50% 0%,#0a1536,#05060A 70%);color:#EAF0FF;font-family:"Segoe UI",system-ui,Roboto,sans-serif;padding:24px 14px}
.wrap{max-width:460px;margin:0 auto}.card{padding:24px 20px;border-radius:22px;background:rgba(255,255,255,.06);border:1px solid rgba(140,170,255,.25);box-shadow:0 10px 30px rgba(0,0,0,.45);margin-bottom:14px}
.hero{text-align:center}.hero img{width:120px;filter:drop-shadow(0 0 14px rgba(47,125,255,.55))}h1{font-size:26px;margin:8px 0 4px}h2{font-size:17px;margin:0 0 10px}
p{color:#A9B6D8;line-height:1.55;margin:6px 0}small{color:#8591B6}
a.btn,button.btn{display:block;width:100%;margin:14px 0 0;padding:15px;border-radius:14px;color:#fff;font:700 16px inherit;font-family:inherit;text-align:center;text-decoration:none;border:0;cursor:pointer;background:linear-gradient(135deg,#2F7DFF,#8B5CF6);box-shadow:0 0 24px rgba(47,125,255,.4)}
a.btn.alt,button.btn.alt{background:#1B2547;border:1px solid #2F7DFF;box-shadow:none}
.meta{display:flex;gap:8px;justify-content:center;flex-wrap:wrap;margin-top:10px}.chip{padding:4px 12px;border-radius:20px;background:rgba(47,125,255,.15);border:1px solid rgba(140,170,255,.3);font-size:13px;color:#cfe0ff}
ul,ol{color:#A9B6D8;line-height:1.7;padding-left:20px;margin:0}li b{color:#EAF0FF}
.note{white-space:pre-line;color:#cfe0ff}
</style></head><body><div class="wrap">
<div class="card hero"><img src="/download/dtek-logo.png" alt="Iyampal logo"><h1>Iyampal</h1><p>Your phone calls become clear notes, promises, a follow-up message and Word, Excel and PowerPoint files. Tamil and English.</p>
<div class="meta"><span class="chip">Android</span>{chips}</div>
<a class="btn" id="dl" href="/download/DTEK.apk">Download for Android</a>
<a class="btn alt" href="/m/">iPhone or computer: open in the browser</a>
<button class="btn alt" id="share" type="button">Share this link</button></div>
{whatsnew}
<div class="card"><h2>What you get</h2><ul>
<li><b>Every call written clearly:</b> a short summary with every point, number and date.</li>
<li><b>Promises and reminders:</b> what you and they promised, with due dates.</li>
<li><b>Follow-up message:</b> a WhatsApp message is written; you tap Send.</li>
<li><b>Files in one tap:</b> Word, Excel and PowerPoint, plus a quote and an invoice.</li>
<li><b>Client memory:</b> a one-page recap of each person you talk to.</li></ul></div>
<div class="card"><h2>How to install</h2><ol><li>Tap Download and open the file.</li><li>If Android asks, allow installing from this source.</li>
<li>If Google Play Protect warns you, tap More details, then Install anyway.</li><li>Open Iyampal and create your account.</li></ol></div>
<div class="card"><h2>Updates</h2><p>You do not need to come back to this page. When a new version is ready, the app shows an <b>Update now</b> pop-up by itself. Already installed? Open the app, then Settings, then Check for update.</p>
<small>On an iPhone you add each call recording yourself, because the browser cannot see them. Tap Share, then Add to Home Screen.</small></div>
</div><script>
document.getElementById("share").onclick=async()=>{const d={title:"Iyampal for Android",text:"Download Iyampal: call notes for your business",url:location.origin+"/get"};
 try{if(navigator.share){await navigator.share(d)}else{await navigator.clipboard.writeText(d.url);document.getElementById("share").textContent="Link copied"}}catch(e){}};
</script></body></html>"""


@public.get("/get", response_class=HTMLResponse, include_in_schema=False)
async def get_page(request: Request) -> HTMLResponse:
    """The page to share for installing the Android app. It shows the current version, the size and what is new; the in-app update pop-up downloads the same file."""
    v = _version()
    f = DOWNLOADS / "DTEK.apk"
    chips = ""
    if v["versionName"]:
        chips += f'<span class="chip">Version {html.escape(str(v["versionName"]))}</span>'
    if f.is_file():
        chips += f'<span class="chip">{f.stat().st_size / 1048576:.0f} MB</span>'
    notes = html.escape(str(v.get("notes") or "")).strip()
    whatsnew = f'<div class="card"><h2>What is new</h2><p class="note">{notes}</p></div>' if notes else ""
    base = str(request.base_url).rstrip("/")
    return HTMLResponse(GET_PAGE.replace("{chips}", chips).replace("{whatsnew}", whatsnew).replace("{base}", base),
                        headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})
