"""FastAPI application entry point for the Meetings Agent (Teams meetings -> transcript -> Excel and Azure DevOps work items)."""
from __future__ import annotations

import asyncio
import logging
import time
import os
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Annotated, Any, AsyncIterator

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .auth.dependencies import get_current_session
from .auth.microsoft_auth import MicrosoftAuth
from .azure_devops.client import AzureDevOpsError
from .claude.claude_code_service import ClaudeCodeService
from .config import Settings, get_settings
from .routes import pro_routes, restaurant_routes, circle_routes, app_routes, auth_routes, az_routes, azure_routes, claude_routes, meeting_routes, web_phone
from .services.rate_limit import RateLimiter
from .services.session_store import PendingFlowStore, SessionStore
from .services.app_users import UserStore
from .services.call_agent import CallAgent, CallStore
from .services.circle import CircleStore
from .services.restaurant import RestaurantAgent, RestaurantStore
from .services.workspace import WorkspaceStore
from .services.storage import make_storage
from .services.claude_switcher import AccountSwitcher
from .services.claude_pool import ClaudePool
from .services.claude_usage import ClaudeUsage, LimitsCache
from .services.graph_mailer import Mailer
from .services.meeting_agent import MeetingAgent
from .services.meeting_auto import AutoProcessor
from .services.meeting_store import MeetingStore
from .services import speech_local

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("pr_assistant")
from .services import log_monitor
log_monitor.install()  # keeps the last log lines in memory for the owner's /monitor page

# Claude Code gets 60 seconds to start by default. On a busy PC that is not enough ("Control request timeout: initialize"), so give it 5 minutes.
os.environ.setdefault("CLAUDE_CODE_STREAM_CLOSE_TIMEOUT", "300000")

_global_limiter = RateLimiter(max_requests=240, window_seconds=60)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    if missing := settings.missing_auth_config():
        logger.warning("Missing configuration: %s (sign-in will not work until set in .env)", ", ".join(missing))
    def _msal_app() -> Any:  # an empty MSAL app: a saved Microsoft sign-in is loaded into it after a restart
        import msal

        return msal.ConfidentialClientApplication(
            settings.client_id, client_credential=settings.client_secret, authority=settings.authority, token_cache=msal.SerializableTokenCache(),
        )

    app.state.sessions = SessionStore(
        settings.session_ttl_seconds, settings.session_dir, settings.session_secret, None if settings.missing_auth_config() else _msal_app,
    )
    app.state.flows = PendingFlowStore()
    app.state.auth = MicrosoftAuth(settings, app.state.sessions, app.state.flows)
    app.state.claude = ClaudeCodeService(settings.local_repo_path)
    app.state.settings = settings
    # --- Claude control (admins): which person's account the app uses, the 90% auto-switch, models and usage ---
    app.state.claude_limits = LimitsCache()
    app.state.claude_usage = ClaudeUsage(
        [label for label, _ in settings.shared_claude_tokens], settings.default_claude_account, dict(settings.shared_claude_tokens),
        running=lambda: app.state.claude.inflight,
    )
    app.state.claude.model_override = app.state.claude_usage.models.get
    app.state.az_pending = {}  # pending az code sign-ins: id -> (started, private az folder)
    app.state.http = httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, connect=10.0), limits=httpx.Limits(max_connections=20)
    )
    notify_to = list(dict.fromkeys(a.lower() for a in [*settings.claude_notify_to, *settings.admin_users]))
    claude_mailer = None
    if settings.radar_mail_from and settings.tenant_id and settings.client_id and settings.client_secret:
        claude_mailer = Mailer(settings.tenant_id, settings.client_id, settings.client_secret, settings.radar_mail_from, notify_to, app.state.http)
    app.state.mailer = claude_mailer  # also e-mails the one-time codes for connecting people in the phone app
    app.state.switcher = AccountSwitcher(
        app.state.claude_usage, app.state.claude_limits, app.state.http, dict(settings.shared_claude_tokens), claude_mailer, notify_to,
        settings.claude_switch_percent,
    )
    switch_task = asyncio.create_task(app.state.switcher.run_forever()) if settings.shared_claude_tokens else None

    def _on_claude_event(ev: dict) -> None:
        app.state.claude_usage.record_event(ev)
        err = (ev.get("error") or "").lower()
        if not ev.get("ok") and ("429" in err or "limit" in err) and app.state.claude_usage.active:
            asyncio.get_running_loop().create_task(app.state.switcher.check(force=True))  # a refused call: look at the limits right now

    app.state.claude.on_event = _on_claude_event
    # Team Pulse owns the Claude accounts and their rotation: follow its account every minute and report every call to its Claude Monitor (Apps tab).
    app.state.pool = ClaudePool(app.state.http)
    app.state.pool.start(app.state.claude_usage)
    # --- the DTEK phone app: accounts and phone calls (recording -> text -> notes -> Excel/Word/PPT -> WhatsApp message) ---
    call_dir = Path(os.getenv("CALL_DIR") or Path(settings.meeting_dir).parent / "calls")
    storage = make_storage(call_dir, os.getenv("DATABASE_URL", ""))
    logger.info("Phone app accounts and calls are kept in: %s", storage.kind)
    app.state.claude_usage.attach(storage)  # the admin's choices and the usage counters survive restarts and deploys
    app.state.users = UserStore(storage, settings.session_secret)
    app.state.circle = CircleStore(storage, settings.session_secret)
    app.state.workspace = WorkspaceStore(storage, settings.session_secret)  # business profile: logo, profession, payment link, webhook
    app.state.restaurant = RestaurantStore(storage, settings.session_secret)  # the waiter's side: menu, tables, orders, bills
    app.state.restaurant_agent = RestaurantAgent(app.state.claude, settings.meeting_agent_model, app.state.restaurant, app.state.http)
    app.state.calls = CallAgent(
        app.state.claude, settings.meeting_agent_model, CallStore(storage, settings.session_secret), app.state.http,
        os.getenv("DEFAULT_COUNTRY_CODE", "91") or "91",
    )
    app.state.calls.workspace = app.state.workspace  # the calls use the business profile (profession, logo, webhook)
    from .services.stats import AppStats
    app.state.stats = AppStats(storage)  # how many people and downloads: counts only
    from .services.voice_assistant import VoiceAssistant
    app.state.voice = VoiceAssistant(app.state.calls, app.state.http)  # hands-free: "Hi DTEK"
    try:
        app.state.calls.store.prune(settings.meeting_retention_days)
        fixed = app.state.calls.store.recover_interrupted()
        if fixed:
            logger.info("Marked %d call(s) that were interrupted by the restart as failed", fixed)
    except Exception:  # noqa: BLE001 - never stop the server because of housekeeping
        logger.exception("Could not tidy the saved calls at start")
    retry_task = asyncio.create_task(app.state.calls.retry_loop())  # failed or restart-cut calls that still have their recording are made again by themselves
    app.state.meetings = None
    app.state.auto = None
    auto_task: asyncio.Task[None] | None = None
    if settings.meeting_agent_enabled:
        store = None
        if os.getenv("SESSION_SECRET", "").strip():  # the saved files are encrypted with it, so it must stay the same between restarts
            store = MeetingStore(settings.meeting_dir, settings.session_secret, settings.meeting_retention_days)
        else:
            logger.warning("SESSION_SECRET is not set: meetings are NOT saved (they could not be read again after a restart).")
        app.state.meetings = MeetingAgent(app.state.claude, settings.meeting_agent_model, store=store)
        if settings.auth_mode == "msal":  # reading Teams needs the Microsoft sign-in
            app.state.auto = AutoProcessor(app.state.meetings, app.state.auth, app.state.sessions, app.state.http, settings)
            auto_task = asyncio.create_task(app.state.auto.run_forever())
    whisper_task: asyncio.Task[None] | None = None
    if settings.meeting_agent_enabled and settings.whisper_model and speech_local.available():
        whisper_task = asyncio.create_task(speech_local.warm(settings.whisper_model))
    try:
        yield
    finally:
        retry_task.cancel()
        if switch_task:
            switch_task.cancel()
        await app.state.pool.stop()
        if whisper_task:
            whisper_task.cancel()
        if app.state.meetings is not None:
            app.state.meetings.flush_now()  # save anything not yet written
        if auto_task:
            auto_task.cancel()
        await app.state.http.aclose()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Meetings Agent", version="0.1.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)  # the API map is not public

    app.add_middleware(
        GZipMiddleware, minimum_size=1024, compresslevel=3,  # lists and call details are text: three to ten times smaller; level 3 keeps the small server fast
        exclude_content_types=("application/zip", "application/gzip", "application/octet-stream", "application/vnd.android.package-archive", "application/vnd.openxmlformats-officedocument.*",
                               "audio/*", "image/*", "video/*", "text/event-stream"),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.frontend_url],
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    @app.middleware("http")
    async def global_rate_limit(request: Request, call_next):  # type: ignore[no-untyped-def]
        client = request.client.host if request.client else "unknown"
        began = time.perf_counter()
        if not _global_limiter.check(client):
            log_monitor.monitor.record_request(request.method, request.url.path, 429, 0, 0, request.headers.get('x-forwarded-for') or client, request.headers.get('user-agent', ''))
            return JSONResponse({"detail": "Too many requests. Please slow down."}, status_code=429)
        try:
            response = await call_next(request)
        except Exception:
            log_monitor.monitor.record_request(request.method, request.url.path, 500, (time.perf_counter() - began) * 1000, 0, request.headers.get('x-forwarded-for') or client, request.headers.get('user-agent', ''))
            raise
        log_monitor.monitor.record_request(request.method, request.url.path, response.status_code, (time.perf_counter() - began) * 1000, int(response.headers.get('content-length') or 0), request.headers.get('x-forwarded-for') or client, request.headers.get('user-agent', ''))
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "microphone=(self), camera=(self), geolocation=(self), payment=()")
        return response

    @app.exception_handler(AzureDevOpsError)
    async def ado_error_handler(_: Request, exc: AzureDevOpsError) -> JSONResponse:
        return JSONResponse({"detail": exc.message}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        custom = [e["msg"].removeprefix("Value error, ") for e in errors if e["type"] == "value_error"]
        if custom:  # messages we wrote ourselves are safe and more useful than a field list
            return JSONResponse({"detail": f"Invalid request: {custom[0]}."}, status_code=422)
        fields = sorted({".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][0]) for e in errors})
        return JSONResponse({"detail": f"Invalid request: check {', '.join(fields)}."}, status_code=422)

    @app.exception_handler(Exception)
    async def unhandled_handler(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error")
        return JSONResponse({"detail": "Internal server error."}, status_code=500)

    @app.get("/api/health")
    async def health(settings: Annotated[Settings, Depends(get_settings)]) -> dict[str, object]:
        return {
            "status": "ok",
            "authMode": settings.auth_mode,
            "authConfigured": not settings.missing_auth_config(),
            "repoConfigured": bool(settings.local_repo_path),
        }

    app.include_router(auth_routes.router)
    app.include_router(azure_routes.router, dependencies=[Depends(get_current_session)])
    app.include_router(az_routes.router)
    app.include_router(meeting_routes.router)
    app.include_router(app_routes.public)  # /get (install page) and /download/DTEK.apk
    app.include_router(web_phone.public)  # /m/: DTEK in a browser (iPhone), the same screens as the Android app
    app.include_router(circle_routes.public)  # /people-map
    app.include_router(pro_routes.router)  # promises, quotes, invoices, proposals, client memory, weekly summary, CRM export
    app.include_router(restaurant_routes.router)  # waiter mode: voice orders per table, menu Excel, bill
    app.include_router(circle_routes.router)  # the phone app's People: OTP connect, location, chat, media, calls
    app.include_router(app_routes.router)  # the phone app: sign up / sign in, calls, files, WhatsApp message
    app.include_router(claude_routes.router)
    _mount_frontend(app)
    return app


def _mount_frontend(app: FastAPI) -> None:
    """If a built UI exists (Docker image / `npm run build`), serve it from the same origin as the API."""
    dist = Path(os.getenv("STATIC_DIR") or Path(__file__).resolve().parents[2] / "frontend" / "dist")
    index = dist / "index.html"
    if not index.is_file():
        return
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str) -> FileResponse:
        if full_path.startswith(("api/", "auth/")):
            raise HTTPException(status_code=404, detail="Not found.")
        candidate = (dist / full_path).resolve()
        if full_path and candidate.is_file() and dist.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index)


app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=get_settings().backend_port)
