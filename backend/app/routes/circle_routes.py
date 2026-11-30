"""The "People" part of the phone app (everything under /api/app/circle): connect with an e-mail OTP, share live location, chat, send photos and
videos, start voice or video calls. Real-time is done by the phone asking every few seconds (works on the free server plan, no open connections)."""
from __future__ import annotations

import asyncio
import html
import json
import os
import secrets
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from ..services.circle import CircleError
from ..services.rate_limit import RateLimiter
from .app_routes import User

router = APIRouter(prefix="/api/app/circle", tags=["phone-app-people"])
public = APIRouter(tags=["phone-app-people"])  # the map page: no sign-in, it holds no personal data (the phone sends the points to it)
_invites = RateLimiter(max_requests=8, window_seconds=3600)  # codes e-mailed per person per hour
_codes = RateLimiter(max_requests=30, window_seconds=600)
_talk = RateLimiter(max_requests=90, window_seconds=60)
MAX_MEDIA = 25 * 1024 * 1024
CALL_BASE = os.getenv("CALL_ROOM_BASE", "https://meet.ffmuc.net").rstrip("/")  # free Jitsi: no account, no key


class Invite(BaseModel):
    email: str = Field(max_length=120)


class Accept(BaseModel):
    code: str = Field(max_length=12)


class Share(BaseModel):
    on: bool


class Where(BaseModel):
    lat: float
    lon: float
    accuracy: float = Field(default=50, ge=0, le=100000)
    steps: int = Field(default=0, ge=0, le=1_000_000)
    screen_min: int = Field(default=0, ge=0, le=1440)  # minutes the phone screen was on today (Android usage access), 0 when not allowed
    day: str = Field(default="", max_length=10)  # the phone's own date, so "today" means today where the person is


class Text(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class CallMode(BaseModel):
    mode: str = "video"


def _store(request: Request):
    return request.app.state.circle


async def _do(fn, *args):
    try:
        return await asyncio.to_thread(fn, *args)
    except CircleError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc


def _look(head: bytes) -> str:
    if head[:3] == b"\xff\xd8\xff" or head[:8] == b"\x89PNG\r\n\x1a\n" or head[:4] == b"GIF8" or (head[:4] == b"RIFF" and head[8:12] == b"WEBP"):
        return "image"
    if head[4:8] == b"ftyp" or head[:4] == b"\x1aE\xdf\xa3":
        return "video"
    return ""


@router.get("")
async def mine(request: Request, user: User) -> list[dict]:
    return await _do(_store(request).links_for, user)


@router.post("/invite", status_code=201)
async def invite(body: Invite, request: Request, user: User) -> dict:
    """E-mails a one-time code to the other person. They type it in their own app to accept."""
    mailer = getattr(request.app.state, "mailer", None)
    if mailer is None or not mailer.sender:
        raise HTTPException(status_code=503, detail="E-mail is not set up on the server, so codes cannot be sent yet.")
    if not _invites.check(user["id"]):
        raise HTTPException(status_code=429, detail="You sent many codes. Try again in an hour.")
    link, code = await _do(_store(request).invite, user, body.email)
    page = (f"<p>Hi,</p><p><b>{html.escape(user['name'])}</b> wants to connect with you in the DTEK app, to share location, chat and call.</p>"
            f"<p>Your one-time code: <b style=\"font-size:22px;letter-spacing:3px\">{code}</b></p>"
            "<p>Open DTEK, sign in with this e-mail address, go to People and type the code. It works for 15 minutes. "
            "If you do not know this person, ignore this e-mail: nothing is shared until you enter the code.</p>")
    try:
        await mailer.send_message("Your DTEK connection code", page, [link["b_email"]])
    except Exception as exc:  # noqa: BLE001 - the reason (for example a missing admin approval) is useful to the person sending
        raise HTTPException(status_code=502, detail=str(exc)[:300] or "The e-mail could not be sent.") from exc
    return {"id": link["id"], "email": link["b_email"], "status": "pending"}


@router.post("/{link_id}/accept")
async def accept(link_id: str, body: Accept, request: Request, user: User) -> dict:
    if not _codes.check(user["id"]):
        raise HTTPException(status_code=429, detail="Too many tries. Wait a few minutes.")
    link = await _do(_store(request).accept, user, link_id, body.code)
    return {"id": link["id"], "status": "active", "name": link["a_name"]}


@router.delete("/{link_id}", status_code=204)
async def end(link_id: str, request: Request, user: User) -> Response:
    store = _store(request)
    await _do(store.end, user, link_id)
    await asyncio.to_thread(store.delete_media, link_id)
    return Response(status_code=204)


@router.put("/{link_id}/share", status_code=204)
async def share(link_id: str, body: Share, request: Request, user: User) -> Response:
    """Pause or resume sharing YOUR location with this person."""
    await _do(_store(request).set_share, user, link_id, body.on)
    return Response(status_code=204)


@router.post("/{link_id}/location")
async def send_location(link_id: str, body: Where, request: Request, user: User) -> dict:
    store = _store(request)
    link = await _do(store.get_link, user, link_id)
    if link["status"] != "active" or not link["share"].get(user["id"]):
        raise HTTPException(status_code=409, detail="Sharing is off for this person.")
    return await _do(store.post_location, user, body.lat, body.lon, body.accuracy, body.steps, body.day, body.screen_min)


@router.get("/{link_id}/location")
async def their_location(link_id: str, request: Request, user: User) -> dict:
    return await _do(_store(request).read_location, user, link_id)


@router.get("/{link_id}/messages")
async def messages(link_id: str, request: Request, user: User, after: int = 0) -> list[dict]:
    return await _do(_store(request).messages, user, link_id, after)


@router.post("/{link_id}/messages", status_code=201)
async def say(link_id: str, body: Text, request: Request, user: User) -> dict:
    if not _talk.check(user["id"]):
        raise HTTPException(status_code=429, detail="Slow down a little.")
    return await _do(_store(request).add_message, user, link_id, "text", body.text)


@router.post("/{link_id}/media", status_code=201)
async def send_media(link_id: str, request: Request, user: User, file: UploadFile = File(...), caption: Annotated[str, Form()] = "") -> dict:
    """A photo or a video for the chat. Checked by what the file really is, not by its name; limited to 25 MB."""
    if not _talk.check(user["id"]):
        raise HTTPException(status_code=429, detail="Slow down a little.")
    store = _store(request)
    await _do(store.get_link, user, link_id)
    data = await file.read(MAX_MEDIA + 1)
    if len(data) > MAX_MEDIA:
        raise HTTPException(status_code=413, detail="That file is too big (25 MB at most).")
    kind = _look(data[:16])
    if not kind:
        raise HTTPException(status_code=415, detail="Only photos and videos can be sent.")
    media_id = secrets.token_hex(8)
    await asyncio.to_thread(store.put_media, link_id, media_id, data)
    return await _do(store.add_message, user, link_id, kind, caption[:500], media_id, {"size": len(data)})


@router.get("/{link_id}/media/{media_id}")
async def media(link_id: str, media_id: str, request: Request, user: User) -> Response:
    data = await _do(_store(request).get_media, user, link_id, media_id)
    if data is None:
        raise HTTPException(status_code=404, detail="Not found.")
    head = data[:16]
    mime = ("image/jpeg" if head[:3] == b"\xff\xd8\xff" else "image/png" if head[:4] == b"\x89PNG" else "image/webp" if head[:4] == b"RIFF"
            else "image/gif" if head[:4] == b"GIF8" else "video/webm" if head[:4] == b"\x1aE\xdf\xa3" else "video/mp4")
    return Response(content=data, media_type=mime, headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"})


@router.post("/{link_id}/call", status_code=201)
async def call(link_id: str, body: CallMode, request: Request, user: User) -> dict:
    """Starts a voice or video call: a private room that only the two people get the address of, sent to the chat so the other person can tap it."""
    mode = "voice" if body.mode == "voice" else "video"
    room = "dtek-" + secrets.token_urlsafe(16)
    url = f"{CALL_BASE}/{room}#config.prejoinPageEnabled=false&config.disableDeepLinking=true" + ("&config.startWithVideoMuted=true" if mode == "voice" else "")
    msg = await _do(_store(request).add_message, user, link_id, "call", f"{user['name']} started a {mode} call", "", {"url": url, "mode": mode})
    return {"url": url, "mode": mode, "message": msg}


MAP_PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>html,body,#m{height:100%;margin:0;background:#0b0f1d}#note{position:fixed;left:8px;bottom:8px;font:11px sans-serif;color:#fff;background:#0009;padding:3px 7px;border-radius:8px;display:none}</style>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"></head><body><div id="m"></div><div id="note"></div>
<script>
var KEY = __KEY__, map = null, kind = "", marker = null, line = null, pending = null, fell = false;
function note(t){ var n=document.getElementById("note"); n.textContent=t; n.style.display=t?"block":"none"; }
function osm(){
  if (fell) return; fell = true; kind = "osm";
  var s = document.createElement("script"); s.src = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js";
  s.onload = function(){ map = L.map("m").setView([20, 0], 2);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {maxZoom: 19, attribution: "OpenStreetMap"}).addTo(map);
    if (pending) draw(pending); };
  document.head.appendChild(s);
}
window.gm_authFailure = function(){ note("Google Maps refused the key, showing the free map"); document.getElementById("m").innerHTML = ""; osm(); };
window.initG = function(){ kind = "google"; map = new google.maps.Map(document.getElementById("m"), {center: {lat: 20, lng: 0}, zoom: 2, streetViewControl: false, mapTypeControl: false});
  if (pending) draw(pending); };
if (KEY) { var g = document.createElement("script"); g.src = "https://maps.googleapis.com/maps/api/js?key=" + encodeURIComponent(KEY) + "&callback=initG"; g.onerror = osm; document.head.appendChild(g); } else { osm(); }
function draw(d){
  pending = d; if (!map) return;
  var pts = (d.trail || []).map(function(p){ return [p[1], p[2]]; });
  var here = [d.lat, d.lon];
  if (kind === "google") {
    if (marker) marker.setMap(null); if (line) line.setMap(null);
    marker = new google.maps.Marker({position: {lat: here[0], lng: here[1]}, map: map, title: d.name || ""});
    line = new google.maps.Polyline({path: pts.map(function(p){return {lat:p[0], lng:p[1]};}), strokeColor: "#2f7dff", strokeWeight: 5, map: map});
    var b = new google.maps.LatLngBounds(); pts.concat([here]).forEach(function(p){ b.extend({lat:p[0], lng:p[1]}); });
    if (pts.length > 1) map.fitBounds(b, 40); else { map.setCenter({lat: here[0], lng: here[1]}); map.setZoom(16); }
  } else {
    if (marker) map.removeLayer(marker); if (line) map.removeLayer(line);
    marker = L.marker(here).addTo(map); line = L.polyline(pts, {color: "#2f7dff", weight: 5}).addTo(map);
    if (pts.length > 1) map.fitBounds(L.latLngBounds(pts.concat([here])).pad(0.2)); else map.setView(here, 16);
  }
}
window.addEventListener("message", function(e){ if (e.data && e.data.type === "draw") draw(e.data); });
</script></body></html>"""


@public.get("/people-map", include_in_schema=False)
async def people_map() -> HTMLResponse:
    """The map shown inside the phone app. Google Maps with the configured key (served from here, so the key can be limited to this address in
    Google Cloud); if there is no key or Google refuses it, the free OpenStreetMap map is used instead."""
    page = MAP_PAGE.replace("__KEY__", json.dumps(os.getenv("GOOGLE_MAPS_API_KEY", "").strip()))
    return HTMLResponse(page, headers={"Cache-Control": "no-store", "Referrer-Policy": "origin"})
