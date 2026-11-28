"""Jarvis inside the Meetings Agent: forwards /api/jarvis/* to the Jarvis Memory backend that runs next to this one.

Jarvis is a separate, unmodified app (see /jarvis_memory). It keeps its own sign-in (the owner key sent as X-Owner-Key) and its own database.
This module only passes requests through, so both apps share one address and one browser window. The Meetings sign-in cookie is NOT
forwarded to Jarvis, and Jarvis' answers are returned unchanged.
"""
from __future__ import annotations

import os

import httpx
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

router = APIRouter(prefix="/api/jarvis", tags=["jarvis"])

# Headers that belong to one connection only, plus the Meetings cookie and origin (Jarvis must never see those).
_DROP_REQUEST = {"host", "connection", "content-length", "transfer-encoding", "keep-alive", "upgrade", "te", "trailer",
                 "proxy-authorization", "proxy-authenticate", "cookie", "origin", "referer", "accept-encoding"}
_DROP_RESPONSE = {"connection", "content-length", "transfer-encoding", "keep-alive", "content-encoding", "te", "trailer", "upgrade",
                  "proxy-authenticate", "proxy-authorization", "set-cookie"}


def jarvis_url() -> str:
    return (os.getenv("JARVIS_URL") or "http://127.0.0.1:8010").rstrip("/")


@router.api_route("/{path:path}", methods=["GET", "POST", "PATCH", "PUT", "DELETE", "HEAD"])
async def forward(path: str, request: Request) -> Response:
    http: httpx.AsyncClient = request.app.state.http
    headers = {k: v for k, v in request.headers.items() if k.lower() not in _DROP_REQUEST}
    try:
        res = await http.request(
            request.method, f"{jarvis_url()}/api/jarvis/{path}", params=request.query_params, headers=headers,
            content=await request.body(), timeout=httpx.Timeout(120.0, connect=5.0),
        )
    except httpx.HTTPError:
        return JSONResponse(
            {"detail": "Jarvis is not running or cannot be reached. Start the Jarvis service (see the README) and try again."}, status_code=503
        )
    out = {k: v for k, v in res.headers.items() if k.lower() not in _DROP_RESPONSE}
    return Response(content=res.content, status_code=res.status_code, headers=out)
