"""The "People" part of the phone app (everything under /api/app/circle): connect with an e-mail OTP, share live location, chat, send photos and
videos, start voice or video calls. Real-time is done by the phone asking every few seconds (works on the free server plan, no open connections)."""
from __future__ import annotations

import asyncio
import html
import json
import os
import secrets
import time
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
    page = (f"<p>Hi,</p><p><b>{html.escape(user['name'])}</b> wants to connect with you in the Talkwise app, to share location, chat and call.</p>"
            f"<p>Your one-time code: <b style=\"font-size:22px;letter-spacing:3px\">{code}</b></p>"
            "<p>Open Talkwise, sign in with this e-mail address, go to People and type the code. It works for 15 minutes. "
            "If you do not know this person, ignore this e-mail: nothing is shared until you enter the code.</p>")
    try:
        await mailer.send_message("Your Talkwise connection code", page, [link["b_email"]])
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


# ----- calls: our own voice/video (WebRTC). The server only passes the "ring" and the connection notes between the two phones; the sound and picture go phone to phone. -----
CALLS: dict[str, dict] = {}  # link id -> the current call (kept in memory: a call only lasts minutes)
RING_SECONDS = 45


class Signal(BaseModel):
    cid: str = Field(max_length=40)
    data: str = Field(max_length=20000)


def _fresh(link_id: str) -> dict | None:
    c = CALLS.get(link_id)
    if c and c["state"] == "ringing" and time.time() - c["t"] > RING_SECONDS:
        c["state"] = "missed"
    return c


def _role(c: dict, user: dict) -> str:
    return "caller" if c["caller"] == user["id"] else "callee"


def _view(c: dict, user: dict) -> dict:
    return {"cid": c["cid"], "state": c["state"], "mode": c["mode"], "role": _role(c, user), "name": c["name"]}


async def _mycall(request: Request, user: User, link_id: str, cid: str = "") -> dict:
    await _do(_store(request).get_link, user, link_id)  # only the two people on this link
    c = _fresh(link_id)
    if not c or (cid and c["cid"] != cid):
        raise HTTPException(status_code=404, detail="That call is over.")
    return c


@router.post("/{link_id}/call", status_code=201)
async def call(link_id: str, body: CallMode, request: Request, user: User) -> dict:
    """Starts a voice or video call: the other person's phone rings with your name."""
    mode = "voice" if body.mode == "voice" else "video"
    await _do(_store(request).add_message, user, link_id, "call", f"{user['name']} called ({mode})", "", {"mode": mode})
    c = {"cid": secrets.token_hex(8), "caller": user["id"], "name": user["name"], "mode": mode, "state": "ringing", "t": time.time(), "q": {"caller": [], "callee": []}}
    CALLS[link_id] = c
    return _view(c, user)


@router.get("/incoming-call")
async def incoming(request: Request, user: User) -> dict:
    """Is someone calling me right now? The app asks every few seconds."""
    store = _store(request)
    for link_id in list(CALLS):
        c = _fresh(link_id)
        if not c or c["state"] != "ringing" or c["caller"] == user["id"]:
            continue
        try:
            await asyncio.to_thread(store.get_link, user, link_id)
        except CircleError:
            continue
        return {"ringing": True, "link": link_id, **_view(c, user)}
    return {"ringing": False}


@router.get("/{link_id}/call")
async def call_state(link_id: str, request: Request, user: User) -> dict:
    return _view(await _mycall(request, user, link_id), user)


@router.post("/{link_id}/call/{action}")
async def call_action(link_id: str, action: str, request: Request, user: User) -> dict:
    c = await _mycall(request, user, link_id)
    if action == "accept" and _role(c, user) == "callee" and c["state"] == "ringing":
        c["state"] = "active"
    elif action in ("decline", "end"):
        if c["state"] in ("ringing", "active"):
            c["state"] = "declined" if action == "decline" and c["state"] == "ringing" else "ended"
    elif action != "accept":
        raise HTTPException(status_code=404, detail="Not found.")
    return _view(c, user)


@router.post("/{link_id}/call/signal/send", status_code=204)
async def signal_send(link_id: str, body: Signal, request: Request, user: User) -> Response:
    c = await _mycall(request, user, link_id, body.cid)
    other = "callee" if _role(c, user) == "caller" else "caller"
    if len(c["q"][other]) < 400:
        c["q"][other].append(body.data)
    return Response(status_code=204)


@router.get("/{link_id}/call/signal/read")
async def signal_read(link_id: str, cid: str, request: Request, user: User, after: int = 0) -> dict:
    c = await _mycall(request, user, link_id, cid)
    q = c["q"][_role(c, user)]
    return {"state": c["state"], "items": q[after:], "next": len(q)}


CALL_PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Talkwise call</title><style>
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;height:100%;color:#fff;font-family:"Segoe UI",system-ui,sans-serif;overflow:hidden;background:#0A1124}
body{background:radial-gradient(120% 80% at 50% 15%,#16306b 0%,#0A1124 62%,#05070F 100%)}
#remote{position:fixed;inset:0;width:100%;height:100%;object-fit:cover;background:#05070F;opacity:0;pointer-events:none;transition:opacity .4s}
#remote.on{opacity:1}
#local{position:fixed;right:16px;top:calc(16px + env(safe-area-inset-top));width:104px;height:150px;object-fit:cover;border-radius:18px;background:#0b1226;border:1.5px solid #ffffff40;z-index:3;transform:scaleX(-1);box-shadow:0 8px 24px #0008}
#who{position:fixed;left:0;right:0;top:0;bottom:150px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;z-index:2;pointer-events:none;text-shadow:0 2px 14px #000a}
#who.video{justify-content:flex-start;padding-top:calc(60px + env(safe-area-inset-top));align-items:flex-start;padding-left:20px}
#avwrap{position:relative;width:132px;height:132px;display:flex;align-items:center;justify-content:center;margin-bottom:10px}
#avwrap i{position:absolute;inset:0;border-radius:50%;border:2px solid #4c9bff;opacity:0;animation:ring 2.4s ease-out infinite}
#avwrap i:nth-child(2){animation-delay:.8s}#avwrap i:nth-child(3){animation-delay:1.6s}
#av{position:relative;width:104px;height:104px;border-radius:50%;background:linear-gradient(145deg,#4c9bff,#1f5fe0);display:flex;align-items:center;justify-content:center;font-size:44px;font-weight:700;box-shadow:0 10px 30px #1f5fe055}
@keyframes ring{0%{transform:scale(.8);opacity:.7}100%{transform:scale(1.5);opacity:0}}
.live #avwrap i{animation:none}
#nm{font-size:27px;font-weight:700;letter-spacing:.2px}#st{font-size:16px;opacity:.8}
#who.video #avwrap{display:none}#who.video #nm{font-size:22px}#who.video #st{font-size:14px}
#bar{position:fixed;left:0;right:0;bottom:0;padding:18px 20px calc(30px + env(safe-area-inset-bottom));display:flex;justify-content:center;align-items:flex-start;gap:30px;z-index:4;background:linear-gradient(transparent,#000b 70%)}
.k{display:flex;flex-direction:column;align-items:center;gap:8px;font-size:12px;opacity:.95}
.b{width:68px;height:68px;border-radius:50%;border:0;background:#ffffff24;color:#fff;display:flex;align-items:center;justify-content:center;backdrop-filter:blur(8px);transition:background .15s,transform .1s}
.b:active{transform:scale(.94)}.b svg{width:30px;height:30px}
.b.off{background:#fff;color:#0A1124}.b.end{background:#E5484D;box-shadow:0 8px 22px #e5484d66}
.b .x{display:none}.b.off .x{display:block}
</style></head><body>
<video id="remote" autoplay playsinline></video><video id="local" autoplay playsinline muted></video>
<div id="who"><div id="avwrap"><i></i><i></i><i></i><div id="av"></div></div><div id="nm"></div><div id="st">Calling…</div></div>
<div id="bar">
<div class="k"><button class="b" id="mic" aria-label="Mute"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="2.5" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3.5"/><path class="x" d="M3 3l18 18"/></svg></button><span>Mute</span></div>
<div class="k" id="camk"><button class="b" id="cam" aria-label="Camera"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2.5" y="6" width="13" height="12" rx="2.5"/><path d="M15.5 10.5l6-3.5v10l-6-3.5"/><path class="x" d="M3 3l18 18"/></svg></button><span>Camera</span></div>
<div class="k"><button class="b end" id="end" aria-label="End the call"><svg viewBox="0 0 24 24" fill="currentColor" style="transform:rotate(135deg)"><path d="M6.6 10.8a15.1 15.1 0 0 0 6.6 6.6l2.2-2.2a1 1 0 0 1 1-.25 11.4 11.4 0 0 0 3.6.57 1 1 0 0 1 1 1V20a1 1 0 0 1-1 1A17 17 0 0 1 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1c0 1.25.2 2.45.57 3.6a1 1 0 0 1-.25 1z"/></svg></button><span>End</span></div>
</div>
<script>
var P = new URLSearchParams(location.hash.slice(1));
var TOKEN = P.get("t"), LINK = P.get("l"), CID = P.get("c"), ROLE = P.get("r"), VIDEO = P.get("m") !== "voice", NAME = P.get("n") || "";
var base = "/api/app/circle/" + LINK + "/call";
var pc, local, after = 0, over = false, queued = [], haveRemote = false, started = 0, timer;
document.getElementById("nm").textContent = NAME; document.getElementById("av").textContent = (NAME || "?").charAt(0).toUpperCase();
function st(t){ document.getElementById("st").textContent = t; }
function api(method, path, body){
  return fetch(path, {method: method, headers: {"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"}, body: body ? JSON.stringify(body) : undefined})
    .then(function(r){ return r.status === 204 ? {} : r.json().then(function(j){ if(!r.ok) throw new Error(j.detail||"error"); return j; }); });
}
function send(o){ return api("POST", base + "/signal/send", {cid: CID, data: JSON.stringify(o)}).catch(function(){}); }
function leave(why){
  if (over) return; over = true; clearInterval(timer);
  st(why || "Call ended");
  try { local && local.getTracks().forEach(function(t){ t.stop(); }); pc && pc.close(); } catch(e){}
  setTimeout(function(){ if (window.CallHost) CallHost.finish(); else history.back(); }, 900);
}
function hang(){ api("POST", base + "/end").catch(function(){}); leave("Call ended"); }
document.getElementById("end").onclick = hang;
document.getElementById("mic").onclick = function(e){ var t = local && local.getAudioTracks()[0]; if(t){ t.enabled = !t.enabled; e.currentTarget.classList.toggle("off", !t.enabled); } };
document.getElementById("cam").onclick = function(e){ var t = local && local.getVideoTracks()[0]; if(t){ t.enabled = !t.enabled; e.currentTarget.classList.toggle("off", !t.enabled); } };
if (!VIDEO) { document.getElementById("camk").style.display = "none"; document.getElementById("local").style.display = "none"; }

function connect(){
  pc = new RTCPeerConnection({iceServers: [
    {urls: "stun:stun.l.google.com:19302"}, {urls: "stun:stun1.l.google.com:19302"},
    {urls: ["turn:openrelay.metered.ca:80", "turn:openrelay.metered.ca:443", "turn:openrelay.metered.ca:443?transport=tcp"], username: "openrelayproject", credential: "openrelayproject"}]});
  local.getTracks().forEach(function(t){ pc.addTrack(t, local); });
  pc.ontrack = function(e){ var v = document.getElementById("remote"); if (v.srcObject !== e.streams[0]) v.srcObject = e.streams[0]; if (e.track.kind === "video") { v.classList.add("on"); document.getElementById("who").classList.add("video"); } var p = v.play && v.play(); if (p && p.catch) p.catch(function(){}); };
  pc.onicecandidate = function(e){ if (e.candidate) send({c: e.candidate}); };
  pc.onconnectionstatechange = function(){
    if (pc.connectionState === "connected") { started = Date.now(); document.body.classList.add("live"); st("Connected"); }
    if (pc.connectionState === "failed") { st("Connection lost. Trying again…"); try { pc.restartIce(); } catch(e){} }
  };
}
function apply(o){
  if (o.d) {
    return pc.setRemoteDescription(o.d).then(function(){
      haveRemote = true; var q = queued; queued = []; q.forEach(function(c){ pc.addIceCandidate(c).catch(function(){}); });
      if (o.d.type === "offer") return pc.createAnswer().then(function(a){ return pc.setLocalDescription(a).then(function(){ return send({d: pc.localDescription}); }); });
    });
  }
  if (o.c) { if (haveRemote) return pc.addIceCandidate(o.c).catch(function(){}); queued.push(o.c); }
}
var busy = false;
function poll(){
  if (over || busy) return; busy = true;
  api("GET", base + "/signal/read?cid=" + CID + "&after=" + after).then(function(r){
    after = r.next;
    if (r.state === "declined") return leave("Declined");
    if (r.state === "missed") return leave("No answer");
    if (r.state === "ended") return leave("Call ended");
    if (ROLE === "caller" && r.state === "active" && !pc.__offered) {
      pc.__offered = true; st("Connecting…");
      pc.createOffer().then(function(o){ return pc.setLocalDescription(o).then(function(){ return send({d: pc.localDescription}); }); });
    } else if (ROLE === "caller" && r.state === "ringing") st("Ringing…");
    var chain = Promise.resolve();
    r.items.forEach(function(x){ chain = chain.then(function(){ return apply(JSON.parse(x)); }); });
    return chain;
  }).catch(function(e){ if (/over/.test(String(e.message))) leave("Call ended"); }).then(function(){ busy = false; });
}
if (ROLE === "callee") st("Connecting…");
navigator.mediaDevices.getUserMedia({audio: true, video: VIDEO ? {facingMode: "user"} : false}).then(function(s){
  local = s; document.getElementById("local").srcObject = s; connect();
  timer = setInterval(poll, 700); poll();
  setInterval(function(){ if (started && !over) { var sec = Math.round((Date.now() - started) / 1000); st(("0" + Math.floor(sec / 60)).slice(-2) + ":" + ("0" + sec % 60).slice(-2)); } }, 1000);
}).catch(function(){ st("Allow the microphone" + (VIDEO ? " and camera" : "") + " for Talkwise, then call again."); setTimeout(hang, 2500); });
</script></body></html>"""


@public.get("/call-ui", response_class=HTMLResponse)
async def call_ui() -> HTMLResponse:
    """Talkwise's own call screen (WebRTC). It holds no data; the phone passes the sign-in in the part of the address after the #, which is never sent to a server."""
    return HTMLResponse(CALL_PAGE, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "Permissions-Policy": "camera=(self), microphone=(self)"})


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
