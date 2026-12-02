"""People: e-mail OTP connect, consent, location, chat, media, calls, and privacy between strangers."""
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes import app_routes, circle_routes
from app.services.app_users import UserStore
from app.services.circle import CircleStore
from app.services.rate_limit import RateLimiter
from app.services.storage import FileStorage

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 40


class FakeMailer:
    sender = "noreply@x.com"

    def __init__(self):
        self.sent = []

    async def send_message(self, subject, body, recipients):
        self.sent.append((subject, body, recipients))


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(app_routes, "_limiter", RateLimiter(max_requests=1000, window_seconds=60))
    monkeypatch.setattr(circle_routes, "_invites", RateLimiter(max_requests=1000, window_seconds=60))
    app = FastAPI()
    storage = FileStorage(tmp_path)
    app.state.users = UserStore(storage, "secret")
    app.state.circle = CircleStore(storage, "secret")
    app.state.mailer = FakeMailer()
    app.include_router(app_routes.router)
    app.include_router(circle_routes.router)
    return TestClient(app), app.state.mailer


def sign_up(client, email, name):
    token = client.post("/api/app/signup", json={"name": name, "email": email, "password": "longenough1"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def code_of(mailer):
    return re.search(r"letter-spacing:3px\">(\d{6})<", mailer.sent[-1][1]).group(1)


def connect(client, mailer):
    me, dad = sign_up(client, "me@x.com", "Me"), sign_up(client, "dad@x.com", "Dad")
    link = client.post("/api/app/circle/invite", headers=me, json={"email": "dad@x.com"}).json()["id"]
    assert client.post(f"/api/app/circle/{link}/accept", headers=dad, json={"code": code_of(mailer)}).status_code == 200
    return me, dad, link


def test_the_other_person_must_enter_the_code_sent_to_their_own_address(world):
    client, mailer = world
    me, dad = sign_up(client, "me@x.com", "Me"), sign_up(client, "dad@x.com", "Dad")
    stranger = sign_up(client, "eve@x.com", "Eve")
    link = client.post("/api/app/circle/invite", headers=me, json={"email": "dad@x.com"}).json()["id"]
    assert mailer.sent[-1][2] == ["dad@x.com"]
    code = code_of(mailer)
    assert client.post(f"/api/app/circle/{link}/accept", headers=me, json={"code": code}).status_code == 404  # the inviter cannot accept for them
    assert client.post(f"/api/app/circle/{link}/accept", headers=stranger, json={"code": code}).status_code == 404
    assert client.post(f"/api/app/circle/{link}/accept", headers=dad, json={"code": "000000" if code != "000000" else "111111"}).status_code == 400
    assert client.post(f"/api/app/circle/{link}/accept", headers=dad, json={"code": code}).status_code == 200
    assert client.get("/api/app/circle", headers=me).json()[0]["status"] == "active"
    assert client.post("/api/app/circle/invite", headers=me, json={"email": "me@x.com"}).status_code == 422


def test_wrong_codes_lock_the_invitation(world):
    client, mailer = world
    me, dad = sign_up(client, "me@x.com", "Me"), sign_up(client, "dad@x.com", "Dad")
    link = client.post("/api/app/circle/invite", headers=me, json={"email": "dad@x.com"}).json()["id"]
    good = code_of(mailer)
    bad = "123456" if good != "123456" else "654321"
    for _ in range(5):
        assert client.post(f"/api/app/circle/{link}/accept", headers=dad, json={"code": bad}).status_code == 400
    assert client.post(f"/api/app/circle/{link}/accept", headers=dad, json={"code": good}).status_code == 429


def test_location_steps_distance_screen_time_and_consent(world):
    client, mailer = world
    me, dad, link = connect(client, mailer)
    assert client.get(f"/api/app/circle/{link}/location", headers=me).json() == {"sharing": True, "known": False}
    body = {"lat": 13.0827, "lon": 80.2707, "accuracy": 10, "steps": 1200, "screen_min": 95, "day": "2026-11-30"}
    assert client.post(f"/api/app/circle/{link}/location", headers=dad, json=body).status_code == 200
    r = client.post(f"/api/app/circle/{link}/location", headers=dad, json=body | {"lat": 13.0927, "steps": 2500, "screen_min": 100}).json()
    assert 1.0 < r["km"] < 1.3 and r["steps"] == 2500  # about 1.1 km north
    seen = client.get(f"/api/app/circle/{link}/location", headers=me).json()
    assert seen["steps"] == 2500 and seen["screenMinutes"] == 100 and len(seen["trail"]) == 2 and "google.com/maps?q=13.0927" in seen["googleMaps"]
    assert client.put(f"/api/app/circle/{link}/share", headers=dad, json={"on": False}).status_code == 204
    assert client.get(f"/api/app/circle/{link}/location", headers=me).json() == {"sharing": False}
    assert client.post(f"/api/app/circle/{link}/location", headers=dad, json=body).status_code == 409
    assert client.post(f"/api/app/circle/{link}/location", headers=me, json=body).status_code == 200  # my own sharing is still on
    assert client.post(f"/api/app/circle/{link}/location", headers=me, json={"lat": 999, "lon": 0}).status_code == 422


def test_chat_photos_videos_and_calls(world):
    client, mailer = world
    me, dad, link = connect(client, mailer)
    assert client.post(f"/api/app/circle/{link}/messages", headers=me, json={"text": "Hi Dad"}).status_code == 201
    r = client.post(f"/api/app/circle/{link}/media", headers=dad, files={"file": ("x.jpg", JPEG, "image/jpeg")}, data={"caption": "Look"})
    assert r.status_code == 201 and r.json()["kind"] == "image"
    assert client.post(f"/api/app/circle/{link}/media", headers=dad, files={"file": ("x.jpg", b"not a picture", "image/jpeg")}).status_code == 415
    msgs = client.get(f"/api/app/circle/{link}/messages", headers=me).json()
    assert [m["kind"] for m in msgs] == ["text", "image"] and [m["mine"] for m in msgs] == [True, False]
    assert client.get(f"/api/app/circle/{link}/messages?after=1", headers=me).json()[0]["kind"] == "image"
    assert client.get(f"/api/app/circle/{link}/media/{msgs[1]['media']}", headers=me).content == JPEG
    eve = sign_up(client, "eve@x.com", "Eve")
    call = client.post(f"/api/app/circle/{link}/call", headers=me, json={"mode": "voice"}).json()
    assert call["state"] == "ringing" and call["role"] == "caller"
    assert client.get("/api/app/circle/incoming-call", headers=me).json() == {"ringing": False}  # my own call does not ring me
    assert client.get("/api/app/circle/incoming-call", headers=eve).json() == {"ringing": False}
    ring = client.get("/api/app/circle/incoming-call", headers=dad).json()
    assert ring["ringing"] and ring["name"] == "Me" and ring["mode"] == "voice" and ring["link"] == link and ring["role"] == "callee"
    assert client.get(f"/api/app/circle/{link}/call", headers=eve).status_code == 404
    assert client.post(f"/api/app/circle/{link}/call/accept", headers=me).json()["state"] == "ringing"  # the caller cannot accept for them
    assert client.post(f"/api/app/circle/{link}/call/accept", headers=dad).json()["state"] == "active"
    note = {"cid": call["cid"], "data": "{\"d\":1}"}
    assert client.post(f"/api/app/circle/{link}/call/signal/send", headers=me, json=note).status_code == 204
    got = client.get(f"/api/app/circle/{link}/call/signal/read?cid={call['cid']}", headers=dad).json()
    assert got["items"] == [note["data"]] and got["next"] == 1 and got["state"] == "active"
    assert client.get(f"/api/app/circle/{link}/call/signal/read?cid={call['cid']}", headers=me).json()["items"] == []
    assert client.post(f"/api/app/circle/{link}/call/end", headers=dad).json()["state"] == "ended"
    assert client.get("/api/app/circle/incoming-call", headers=dad).json() == {"ringing": False}
    assert client.post(f"/api/app/circle/{link}/call", headers=me, json={"mode": "video"}).status_code == 201
    assert client.post(f"/api/app/circle/{link}/call/decline", headers=dad).json()["state"] == "declined"


def test_strangers_and_ended_links_see_nothing(world):
    client, mailer = world
    me, dad, link = connect(client, mailer)
    eve = sign_up(client, "eve@x.com", "Eve")
    client.post(f"/api/app/circle/{link}/messages", headers=me, json={"text": "secret"})
    for path in ("location", "messages"):
        assert client.get(f"/api/app/circle/{link}/{path}", headers=eve).status_code == 404
    assert client.post(f"/api/app/circle/{link}/messages", headers=eve, json={"text": "x"}).status_code == 404
    assert client.delete(f"/api/app/circle/{link}", headers=eve).status_code == 404
    assert client.get("/api/app/circle", headers=eve).json() == []
    assert client.delete(f"/api/app/circle/{link}", headers=dad).status_code == 204
    assert client.get(f"/api/app/circle/{link}/messages", headers=me).status_code == 404 and client.get("/api/app/circle", headers=me).json() == []


def test_no_mail_set_up_says_so(world):
    client, _ = world
    client.app.state.mailer = None
    me = sign_up(client, "me@x.com", "Me")
    assert client.post("/api/app/circle/invite", headers=me, json={"email": "dad@x.com"}).status_code == 503


def test_the_map_page_uses_the_key_from_settings_and_falls_back_to_the_free_map(world, monkeypatch):
    client, _ = world
    client.app.include_router(circle_routes.public)
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "TESTKEY123")
    page = client.get("/people-map").text
    assert 'var KEY = "TESTKEY123"' in page and "tile.openstreetmap.org" in page  # Google first, OpenStreetMap as the fallback
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "")
    assert 'var KEY = ""' in client.get("/people-map").text


def test_the_call_screen_is_served_with_its_buttons_and_no_empty_video_box(world):
    client, _ = world
    client.app.include_router(circle_routes.public)
    page = client.get("/call-ui")
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    for needle in ('id="mic"', 'id="end"', "#remote{", "opacity:0", 'classList.add("on")'):
        assert needle in page.text  # the picture box stays hidden until a real video arrives
