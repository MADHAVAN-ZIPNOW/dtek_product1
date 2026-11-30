"""Claude control for admins: which person's Claude account the whole app uses (Meetings and Jarvis), auto-switch at the limit,
the model each feature runs on, which AI answers Jarvis, and live usage. Everything here is admin-only (ADMIN_EMAILS)."""
from __future__ import annotations

import asyncio
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, StringConstraints

from ..auth.dependencies import get_current_session, require_same_origin
from ..config import Settings, get_settings
from ..services.claude_usage import FEATURES
from ..services.session_store import Session

router = APIRouter(prefix="/api/claude", tags=["claude-control"])


def is_admin(session: Session, settings: Settings) -> bool:
    who = {(session.user.email or "").lower(), (session.user.name or "").lower()}
    return bool(who & set(settings.admin_users))


def _admin(session: Session, settings: Settings) -> None:
    if not is_admin(session, settings):
        raise HTTPException(status_code=403, detail="Only an admin can do this.")


class ActiveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] | None = None


class AutoBody(BaseModel):
    enabled: bool


class FeatureModelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feature: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    model: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] | None = None


class ProviderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["claude", "groq", "gemini"]


@router.get("/me")
async def me(session: Annotated[Session, Depends(get_current_session)], settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    """Is this person an admin (so the Claude tab is shown)?"""
    return {"isAdmin": is_admin(session, settings)}


def _extras(request: Request, settings: Settings) -> dict:
    u, sw = request.app.state.claude_usage, request.app.state.switcher
    return {
        "active": u.active, "autoSwitch": u.auto_switch, "switchPercent": sw.percent, "switchLog": u.switch_log[-5:],
        "mailTo": sw.notify_to if sw.mailer else [], "features": list(FEATURES), "featureModels": dict(u.models),
        "defaultModels": {"Meetings": settings.meeting_agent_model, "Jarvis": settings.jarvis_claude_model, "Phone Calls": settings.meeting_agent_model},
        "models": [{"id": i, "label": label} for i, label, _ in settings.claude_models],
        "jarvisProvider": u.jarvis_provider, "jarvisProviders": request.app.state.jarvis_providers,
    }


@router.get("/usage")
async def usage(request: Request, session: Annotated[Session, Depends(get_current_session)], settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    _admin(session, settings)
    u, tokens = request.app.state.claude_usage, dict(settings.shared_claude_tokens)
    accounts = [a for a in u.summary("30d", None)["accounts"] if a["name"] in tokens]
    limits = await asyncio.gather(*(request.app.state.claude_limits.get(request.app.state.http, a["name"], tokens[a["name"]]) for a in accounts))
    for a, lim in zip(accounts, limits):
        a["limits"] = lim
    return {"isAdmin": True, "accounts": accounts, **_extras(request, settings)}


@router.get("/dashboard")
async def dashboard(
    request: Request,
    session: Annotated[Session, Depends(get_current_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    range: str = "24h",
    account: str = "all",
) -> dict:
    """Live numbers (admins only): the calls this app made (Meetings, Jarvis) plus each plan's real 5-hour and weekly limits."""
    _admin(session, settings)
    u, tokens = request.app.state.claude_usage, dict(settings.shared_claude_tokens)
    data = u.summary(range, None if account == "all" else account)
    pool = [a for a in data["accounts"] if a["name"] in tokens]
    limits = await asyncio.gather(*(request.app.state.claude_limits.get(request.app.state.http, a["name"], tokens[a["name"]]) for a in pool))
    for a, lim in zip(pool, limits):
        a["limits"] = lim
        w5 = ((lim or {}).get("fiveHour") or {}).get("usedPercent", 0)
        w7 = ((lim or {}).get("sevenDay") or {}).get("usedPercent", 0)
        w, err = max(w5, w7), a["errorRate"]
        a["status"] = "Critical" if (w >= 90 or err > 5 or a["rateLimited15m"] >= 3) else "Warning" if (w >= 70 or err > 2 or a["rateLimited15m"] > 0) else "Healthy"
        a["health"] = max(5, round(100 - w * 0.6 - min(30, err * 3) - min(20, a["rateLimited15m"] * 5)))
    data["accounts"] = pool
    data.update({k: v for k, v in _extras(request, settings).items() if k != "features"})  # "features" here is the per-feature numbers, not the names
    return data


@router.put("/active", status_code=204, dependencies=[Depends(require_same_origin)])
async def set_active(request: Request, body: ActiveBody, session: Annotated[Session, Depends(get_current_session)], settings: Annotated[Settings, Depends(get_settings)]) -> Response:
    """Use one person's Claude account for the whole app (null = stop sharing)."""
    _admin(session, settings)
    if body.account and body.account not in {label for label, _ in settings.shared_claude_tokens}:
        raise HTTPException(status_code=422, detail="Unknown Claude account.")
    usage = request.app.state.claude_usage
    before = usage.active
    usage.set_active(body.account or None)
    await request.app.state.switcher.chosen_by_admin(before, usage.active, session.user.name or session.user.email or "an admin")
    return Response(status_code=204)


@router.put("/auto", status_code=204, dependencies=[Depends(require_same_origin)])
async def set_auto(request: Request, body: AutoBody, session: Annotated[Session, Depends(get_current_session)], settings: Annotated[Settings, Depends(get_settings)]) -> Response:
    """Turn automatic switching (at the limit) on or off."""
    _admin(session, settings)
    request.app.state.claude_usage.auto_switch = body.enabled
    request.app.state.claude_usage.save()
    if body.enabled:
        await request.app.state.switcher.check(force=True)
    return Response(status_code=204)


@router.put("/feature-model", status_code=204, dependencies=[Depends(require_same_origin)])
async def set_feature_model(request: Request, body: FeatureModelBody, session: Annotated[Session, Depends(get_current_session)], settings: Annotated[Settings, Depends(get_settings)]) -> Response:
    """Choose which Claude model one feature uses (null = that feature's own default)."""
    _admin(session, settings)
    if body.feature not in FEATURES:
        raise HTTPException(status_code=422, detail="Unknown feature.")
    if body.model and body.model not in {i for i, _, _ in settings.claude_models}:
        raise HTTPException(status_code=422, detail="That Claude model is not available.")
    models = request.app.state.claude_usage.models
    if body.model:
        models[body.feature] = body.model
    else:
        models.pop(body.feature, None)
    request.app.state.claude_usage.save()
    return Response(status_code=204)


@router.put("/jarvis-provider", status_code=204, dependencies=[Depends(require_same_origin)])
async def set_jarvis_provider(request: Request, body: ProviderBody, session: Annotated[Session, Depends(get_current_session)], settings: Annotated[Settings, Depends(get_settings)]) -> Response:
    """Choose which AI answers Jarvis: Claude (the account in use), Groq or Gemini (their own keys)."""
    _admin(session, settings)
    if body.provider not in request.app.state.jarvis_providers:
        raise HTTPException(status_code=422, detail=f"{body.provider.title()} is not set up on this server (its key or token is missing).")
    request.app.state.claude_usage.jarvis_provider = body.provider
    request.app.state.claude_usage.save()
    return Response(status_code=204)
