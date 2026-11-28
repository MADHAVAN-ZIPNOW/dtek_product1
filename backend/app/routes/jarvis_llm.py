"""The AI behind Jarvis. Jarvis (unchanged) sends OpenAI-style chat requests to JM_LLM_BASE_URL; that address points here.

An admin chooses who answers (Claude control tab): Claude with the account in use, or Groq, or Gemini. Claude answers go through the same
Claude service as the Meetings, so they count in the usage dashboard (feature "Jarvis"), follow the admin's account choice and the 90% auto-switch,
and use the model the admin picked for Jarvis. If Claude fails, Jarvis' own backup logic (Gemini) still applies, because we answer with a normal error.

Only callers that know the Groq key (the Jarvis process on this server) may use this endpoint.
"""
from __future__ import annotations

import hmac
import os
import time
import uuid
from typing import Any

import httpx
from claude_agent_sdk import ClaudeAgentOptions
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from ..claude.claude_code_service import ClaudeCodeError

router = APIRouter(prefix="/internal/llm/v1", include_in_schema=False)

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": {"message": message, "type": "jarvis_llm"}}, status_code=status)


def providers_available(settings: Any) -> list[str]:
    out = []
    if settings.shared_claude_tokens or os.getenv("CLAUDE_CODE_OAUTH_TOKEN"):
        out.append("claude")
    if os.getenv("GROQ_API_KEY"):
        out.append("groq")
    if os.getenv("GEMINI_API_KEY"):
        out.append("gemini")
    return out


def _text(content: Any) -> str:
    if isinstance(content, list):  # OpenAI "content parts"
        return "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return str(content or "")


@router.post("/chat/completions")
async def chat_completions(request: Request) -> Response:
    key = os.getenv("GROQ_API_KEY", "")
    sent = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not key or not hmac.compare_digest(sent.encode(), key.encode()):
        return _error(401, "Not allowed.")
    try:
        payload = await request.json()
    except ValueError:
        return _error(400, "Invalid request.")
    provider = request.app.state.claude_usage.jarvis_provider
    http: httpx.AsyncClient = request.app.state.http

    if provider == "groq":
        res = await http.post(GROQ_URL, json=payload, headers={"Authorization": f"Bearer {key}"}, timeout=120)
        return Response(content=res.content, status_code=res.status_code, media_type="application/json")

    if provider == "gemini":
        gkey = os.getenv("GEMINI_API_KEY", "")
        if not gkey:
            return _error(503, "Gemini is not set up (GEMINI_API_KEY is missing).")
        base = (os.getenv("GEMINI_BASE_URL") or "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")
        body = {**payload, "model": os.getenv("GEMINI_MODEL") or "gemini-flash-lite-latest"}
        res = await http.post(base + "/chat/completions", json=body, headers={"Authorization": f"Bearer {gkey}"}, timeout=120)
        return Response(content=res.content, status_code=res.status_code, media_type="application/json")

    # --- Claude ---
    messages = payload.get("messages") or []
    system = "\n\n".join(_text(m.get("content")) for m in messages if m.get("role") == "system")
    convo = [m for m in messages if m.get("role") != "system"]
    if len(convo) == 1:
        prompt = _text(convo[0].get("content"))
    else:
        prompt = "\n\n".join(f"{'Assistant' if m.get('role') == 'assistant' else 'User'}: {_text(m.get('content'))}" for m in convo)
    if (payload.get("response_format") or {}).get("type") == "json_object":
        system += "\n\nReply with ONE valid JSON object only. No code fences, no text before or after it."
    settings = request.app.state.settings
    options = ClaudeAgentOptions(
        model=settings.jarvis_claude_model, system_prompt=system.strip() or None, tools=[], allowed_tools=[], max_turns=3,
        setting_sources=[], env={"ANTHROPIC_API_KEY": "", "ANTHROPIC_AUTH_TOKEN": ""},
    )
    started = time.time()
    try:
        answer = await request.app.state.claude.run_custom(prompt, options, timeout=120)
    except ClaudeCodeError as exc:
        return _error(502, str(exc))
    # Claude sometimes wraps JSON in a fence; Jarvis expects the bare object
    answer = answer.strip()
    if answer.startswith("```"):
        answer = answer.strip("`").removeprefix("json").strip()
    return JSONResponse({
        "id": "chatcmpl-" + uuid.uuid4().hex[:24], "object": "chat.completion", "created": int(started), "model": "claude",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": answer}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    })
