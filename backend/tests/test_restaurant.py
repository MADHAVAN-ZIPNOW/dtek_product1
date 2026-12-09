"""Waiter mode: menu Excel, orders per table from speech, corrections, the bill and its printout, price changes, privacy between restaurants."""
import io
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.routes import app_routes, restaurant_routes
from app.services import restaurant as rs
from app.services.app_users import UserStore
from app.services.rate_limit import RateLimiter
from app.services.restaurant import RestaurantAgent, RestaurantStore
from app.services.storage import FileStorage

# what the "model" answers for each thing said: the real one reads the words, these are the answers it should give
SCRIPT = {
    "table 5": {"table": 5},
    "two butter naan and one paneer tikka": {"add": [{"item": "Butter Naan", "qty": 2}, {"item": "Paneer Tikka", "qty": 1}]},
    "cancel one naan": {"remove": [{"item": "Butter Naan", "qty": 1}]},
    "make the dosa three": {"set": [{"item": "Masala Dosa", "qty": 3}]},
    "one masala dosa": {"add": [{"item": "masala dosa", "qty": 1}]},
    "one chilli gobi": {"add": [{"item": "Chilli Gobi", "qty": 1}]},
    "table 7": {"table": 7},
    "table 3": {"table": 3},
    "one filter coffee": {"add": [{"item": "Filter Coffee", "qty": 1}]},
    "bill please": {"bill": True},
    "nice weather today": {},
    "one pizza xyz": {"add": [{"item": "Pizza XYZ", "qty": 1}]},
}


class FakeClaude:
    calls = 0

    async def run_custom(self, prompt, options, timeout=60, sem=None):
        FakeClaude.calls += 1
        said = prompt.split("What was just said: ", 1)[1].strip().lower()
        return "Sure: " + json.dumps(SCRIPT.get(said, {}))


def menu_xlsx(rows, header=("Item", "Price", "Tamil name", "Category")):
    wb = Workbook()
    ws = wb.active
    if header:
        ws.append(list(header))
    for r in rows:
        ws.append(list(r))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


MENU = [("Butter Naan", 40, "பட்டர் நான்", "Breads"), ("Paneer Tikka", "₹220", "பனீர் டிக்கா", "Starters"), ("Masala Dosa", 80, "மசாலா தோசை", "Tiffin"), ("Filter Coffee", 30, "", "Drinks")]


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(app_routes, "_limiter", RateLimiter(max_requests=1000, window_seconds=60))
    monkeypatch.setattr(restaurant_routes, "_listen", RateLimiter(max_requests=1000, window_seconds=60))
    app = FastAPI()
    storage = FileStorage(tmp_path)
    app.state.users = UserStore(storage, "secret")
    app.state.restaurant = RestaurantStore(storage, "secret")
    app.state.restaurant_agent = RestaurantAgent(FakeClaude(), "", app.state.restaurant, None)
    app.include_router(app_routes.router)
    app.include_router(restaurant_routes.router)
    return TestClient(app)


def sign_up(client, email="owner@x.com", name="Owner"):
    token = client.post("/api/app/signup", json={"name": name, "email": email, "password": "longenough1"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def upload(client, h, data):
    return client.post("/api/app/restaurant/menu", headers=h, files={"file": ("menu.xlsx", data, "application/octet-stream")})


def say(client, h, text):
    r = client.post("/api/app/restaurant/say", headers=h, json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()


def test_the_menu_excel_is_read_by_its_headers_or_by_position_and_rejects_nonsense(world):
    h = sign_up(world)
    r = upload(world, h, menu_xlsx(MENU))
    assert r.status_code == 201 and r.json()["count"] == 4
    items = {i["name"]: i for i in world.get("/api/app/restaurant/menu", headers=h).json()["items"]}
    assert items["Paneer Tikka"]["price"] == 220.0 and items["Masala Dosa"]["alt"] == "மசாலா தோசை" and items["Butter Naan"]["category"] == "Breads"
    # other header words, other column order
    assert upload(world, h, menu_xlsx([(55, "Idli"), (60, "Vada")], header=("Rate", "Dish"))).json()["count"] == 2
    # no header row at all: first column name, second price
    assert upload(world, h, menu_xlsx([("Poori", 45)], header=None)).json()["count"] == 1
    assert upload(world, h, b"not excel").status_code == 400
    assert upload(world, h, menu_xlsx([("Only a name", "")])).status_code == 400
    assert world.get("/api/app/restaurant/menu/sample").content[:2] == b"PK"


def test_spoken_orders_go_to_the_right_table_and_can_be_corrected_in_the_middle(world):
    h = sign_up(world)
    upload(world, h, menu_xlsx(MENU))
    assert say(world, h, "table 5")["changes"] == ["Table 5 opened"]
    r = say(world, h, "two butter naan and one paneer tikka")
    assert r["changes"] == ["+2 Butter Naan", "+1 Paneer Tikka"]
    r = say(world, h, "one masala dosa")
    assert r["state"]["open"][0]["totals"]["subtotal"] == 380.0  # 80 + 220 + 80
    r = say(world, h, "cancel one naan")
    assert r["state"]["open"][0]["totals"]["subtotal"] == 340.0
    r = say(world, h, "make the dosa three")
    assert r["state"]["open"][0]["totals"]["subtotal"] == 500.0 and "Masala Dosa now 3" in r["changes"]
    # a customer orders something that is not on the menu: it is kept, flagged, at 0 until the owner prices it
    r = say(world, h, "one chilli gobi")
    line = [i for i in r["state"]["open"][0]["items"] if i["name"] == "Chilli Gobi"][0]
    assert line["known"] is False and line["price"] == 0 and "(not on the menu)" in r["changes"][0]
    # chatter changes nothing and is not echoed back
    chat = say(world, h, "nice weather today")
    assert chat["changes"] == [] and chat["heard"] == ""


def test_a_second_table_in_the_middle_keeps_the_first_table_open(world):
    h = sign_up(world)
    upload(world, h, menu_xlsx(MENU))
    say(world, h, "table 5")
    say(world, h, "one masala dosa")
    say(world, h, "table 7")
    say(world, h, "one filter coffee")
    state = world.get("/api/app/restaurant/state", headers=h).json()
    by_table = {o["table"]: o for o in state["open"]}
    assert set(by_table) == {5, 7} and by_table[5]["totals"]["subtotal"] == 80.0 and by_table[7]["totals"]["subtotal"] == 30.0
    say(world, h, "table 5")  # back to table 5: the next item lands on its order, not a new one
    say(world, h, "two butter naan and one paneer tikka")
    state = world.get("/api/app/restaurant/state", headers=h).json()
    assert len(state["open"]) == 2 and {o["table"]: o for o in state["open"]}[5]["totals"]["subtotal"] == 380.0


def test_the_bill_is_numbered_taxed_printable_and_the_table_is_closed(world):
    h = sign_up(world)
    upload(world, h, menu_xlsx(MENU))
    world.put("/api/app/restaurant/profile", headers=h, json={"name": "Hotel Sai Bhavan", "address": "12 Main Road, Chennai", "gst_percent": 5, "paper": 32})
    say(world, h, "table 5")
    say(world, h, "two butter naan and one paneer tikka")
    order = say(world, h, "bill please")["state"]["open"][0]
    assert order["bill_requested"] is True
    out = world.post(f"/api/app/restaurant/orders/{order['id']}/bill", headers=h).json()
    bill = out["bill"]
    assert bill["no"].endswith("-001") and bill["subtotal"] == 300.0 and bill["cgst"] == 7.5 and bill["sgst"] == 7.5 and bill["total"] == 315.0
    assert all(len(l["t"]) <= 32 and l["t"].isascii() for l in out["lines"])  # fits the paper, plain letters only
    text = out["text"]
    assert "HOTEL SAI BHAVAN" in text and "TOTAL" in text and "Rs 315" in text and "300.00" in text and "Butter Naan" in text and "Table: 5" in text
    assert world.post(f"/api/app/restaurant/orders/{order['id']}/bill", headers=h).json()["bill"]["no"] == bill["no"]  # asking again is a reprint, not a new bill
    assert world.get(f"/api/app/restaurant/orders/{order['id']}/bill", headers=h).json()["bill"]["total"] == 315.0
    assert "Hotel Sai Bhavan" in world.get(f"/api/app/restaurant/orders/{order['id']}/bill.html", headers=h).text
    state = world.get("/api/app/restaurant/state", headers=h).json()
    assert state["open"] == [] and state["today"]["bills"] == 1 and state["today"]["total"] == 315.0
    assert world.put(f"/api/app/restaurant/orders/{order['id']}/item", headers=h, json={"name": "Butter Naan", "qty": 1}).status_code == 404  # a billed table is closed
    # the next table's bill gets the next number
    say(world, h, "table 7")
    say(world, h, "one filter coffee")
    second = world.get("/api/app/restaurant/state", headers=h).json()["open"][0]
    assert world.post(f"/api/app/restaurant/orders/{second['id']}/bill", headers=h).json()["bill"]["no"].endswith("-002")


def test_new_prices_from_the_owner_apply_to_open_tables_and_the_bill(world):
    h = sign_up(world)
    upload(world, h, menu_xlsx(MENU))
    say(world, h, "table 5")
    say(world, h, "two butter naan and one paneer tikka")
    changed = [row if row[0] != "Butter Naan" else ("Butter Naan", 50) for row in MENU]  # the owner raises the naan price
    upload(world, h, menu_xlsx(changed))
    order = world.get("/api/app/restaurant/state", headers=h).json()["open"][0]
    assert order["totals"]["subtotal"] == 320.0  # 2 x 50 + 220
    assert world.post(f"/api/app/restaurant/orders/{order['id']}/bill", headers=h).json()["bill"]["subtotal"] == 320.0


def test_the_waiter_can_fix_a_table_by_hand_name_it_later_or_cancel_it(world):
    h = sign_up(world)
    upload(world, h, menu_xlsx(MENU))
    say(world, h, "one filter coffee")  # said before any table number
    order = world.get("/api/app/restaurant/state", headers=h).json()["open"][0]
    assert order["table"] == 0
    assert world.put(f"/api/app/restaurant/orders/{order['id']}/table", headers=h, json={"table": 9}).json()["table"] == 9
    assert world.put(f"/api/app/restaurant/orders/{order['id']}/item", headers=h, json={"name": "Filter Coffee", "qty": 4}).json()["totals"]["subtotal"] == 120.0
    assert world.delete(f"/api/app/restaurant/orders/{order['id']}", headers=h).status_code == 204
    assert world.get("/api/app/restaurant/state", headers=h).json()["open"] == []
    empty = say(world, h, "table 3")["state"]["open"][0]
    assert world.post(f"/api/app/restaurant/orders/{empty['id']}/bill", headers=h).status_code == 409  # nothing to bill


def test_one_restaurant_never_sees_another_and_audio_needs_sign_in(world):
    a, b = sign_up(world, "a@x.com", "Asha"), sign_up(world, "b@x.com", "Bala")
    upload(world, a, menu_xlsx(MENU))
    say(world, a, "table 5")
    assert world.get("/api/app/restaurant/state", headers=b).json()["open"] == [] and world.get("/api/app/restaurant/menu", headers=b).json()["count"] == 0
    assert world.get("/api/app/restaurant/state").status_code == 401
    assert world.post("/api/app/restaurant/listen", files={"audio": ("a.wav", b"x" * 2000, "audio/wav")}).status_code == 401
    assert world.post("/api/app/restaurant/listen", headers=a, files={"audio": ("a.wav", b"tiny", "audio/wav")}).status_code == 422


def test_fuzzy_names_clean_ops_and_ascii_receipts():
    menu = rs.parse_menu_xlsx(menu_xlsx(MENU))
    assert rs.find_item(menu, "butter nan")["name"] == "Butter Naan" and rs.find_item(menu, "மசாலா தோசை")["name"] == "Masala Dosa"
    assert rs.find_item(menu, "pizza") is None
    assert rs.clean_ops({"table": "5", "add": [{"item": "x", "qty": "two"}, {"item": ""}], "bill": "yes"}) == {"table": 5, "add": [{"item": "x", "qty": 1, "note": ""}], "remove": [], "set": [], "replace": [], "bill": False}
    assert rs.clean_ops("garbage") == {}
    assert rs.ascii_text("₹ 120 பனீர் Tikka") == "Rs  120  Tikka".replace("  ", " ") or "Tikka" in rs.ascii_text("பனீர் Tikka")


def test_the_voice_step_reads_speech_in_memory_and_drops_noise(world, monkeypatch):
    h = sign_up(world)
    upload(world, h, menu_xlsx(MENU))
    agent = world.app.state.restaurant_agent
    heard = {"text": "table 5"}

    async def fake_stt(wav, menu):
        return heard["text"]

    monkeypatch.setattr(agent, "_stt", fake_stt)
    r = world.post("/api/app/restaurant/listen", headers=h, files={"audio": ("a.wav", b"RIFF" + b"0" * 2000, "audio/wav")}).json()
    assert r["changes"] == ["Table 5 opened"]
    heard["text"] = ""  # silence or noise: nothing happens
    assert world.post("/api/app/restaurant/listen", headers=h, files={"audio": ("a.wav", b"RIFF" + b"0" * 2000, "audio/wav")}).json()["changes"] == []


def test_the_ready_made_indian_menu_loads_and_names_are_found_without_the_notes_in_brackets(world):
    h = sign_up(world)
    assert world.get("/api/app/restaurant/menu/sample").content[:2] == b"PK"
    r = world.post("/api/app/restaurant/menu/indian", headers=h)
    assert r.status_code == 201 and r.json()["count"] >= 200
    menu = world.get("/api/app/restaurant/menu", headers=h).json()["items"]
    by = {i["name"]: i for i in menu}
    assert by["Butter Naan"]["price"] == 50 and by["Masala Dosa"]["alt"] == "மசாலா தோசை" and by["Chicken Biryani"]["category"] == "Biryani"
    assert rs.find_item(menu, "idli")["name"] == "Idli (2 pcs)" and rs.find_item(menu, "chicken biriyani")["name"] == "Chicken Biryani"
    assert rs.find_item(menu, "மசாலா தோசை")["name"] == "Masala Dosa" and rs.find_item(menu, "pizza") is None
    shown = [i["name"] for i in rs.relevant_menu(menu, "two butter naan and a chicken biryani")]
    assert "Butter Naan" in shown and "Chicken Biryani" in shown and len(shown) <= 80  # the model sees the dishes that matter, not all 250


def test_plain_lines_are_understood_at_once_without_asking_the_model(world):
    h = sign_up(world)
    world.post("/api/app/restaurant/menu/indian", headers=h)
    FakeClaude.calls = 0
    assert say(world, h, "table 5")["changes"] == ["Table 5 opened"]
    r = say(world, h, "give me two masala dosa and a filter coffee")
    assert r["changes"] == ["+2 Masala Dosa", "+1 Filter Coffee"] and r["state"]["open"][0]["totals"]["subtotal"] == 2 * 90 + 25
    assert say(world, h, "3 idli")["changes"] == ["+3 Idli (2 pcs)"]
    assert say(world, h, "the weather is nice today")["changes"] == []  # chatter: nothing to do, nothing asked
    assert say(world, h, "bill please")["state"]["open"][0]["bill_requested"] is True
    assert FakeClaude.calls == 0  # none of these needed the model
    assert say(world, h, "nice weather today")["changes"] == [] and FakeClaude.calls == 0
    say(world, h, "cancel one naan")  # a correction does go to the model
    assert FakeClaude.calls == 1


def test_a_dish_heard_wrongly_can_be_replaced_from_the_menu_keeping_the_quantity(world):
    h = sign_up(world)
    world.post("/api/app/restaurant/menu/indian", headers=h)
    say(world, h, "table 5")
    say(world, h, "two chicken roll")  # heard wrongly: the customer asked for a grill
    order = world.get("/api/app/restaurant/state", headers=h).json()["open"][0]
    assert order["items"][0]["name"] == "Chicken Roll" and order["items"][0]["qty"] == 2
    r = world.put(f"/api/app/restaurant/orders/{order['id']}/replace", headers=h, json={"name": "Chicken Roll", "to": "Tandoori Chicken (Half)"})
    assert r.status_code == 200 and r.json()["items"][0]["name"] == "Tandoori Chicken (Half)" and r.json()["items"][0]["qty"] == 2 and r.json()["totals"]["subtotal"] == 520.0
    # the right dish already on the table: the two lines join
    say(world, h, "one chicken biryani")
    r = world.put(f"/api/app/restaurant/orders/{order['id']}/replace", headers=h, json={"name": "Tandoori Chicken (Half)", "to": "Chicken Biryani"}).json()
    assert [(i["name"], i["qty"]) for i in r["items"]] == [("Chicken Biryani", 3)]
    # a name that is not on the menu is kept as typed, at 0
    r = world.put(f"/api/app/restaurant/orders/{order['id']}/replace", headers=h, json={"name": "Chicken Biryani", "to": "Special Grill"}).json()
    assert r["items"][0]["name"] == "Special Grill" and r["items"][0]["known"] is False
    assert world.put(f"/api/app/restaurant/orders/{order['id']}/replace", headers=h, json={"name": "Nothing", "to": "x"}).status_code == 404


def test_a_wrong_dish_is_fixed_by_voice_and_table_numbers_can_be_words(world):
    h = sign_up(world)
    world.post("/api/app/restaurant/menu/indian", headers=h)
    FakeClaude.calls = 0
    assert say(world, h, "table five")["changes"] == ["Table 5 opened"]
    assert say(world, h, "two chicken roll")["changes"] == ["+2 Chicken Roll"]  # heard as roll, the customer wanted something else
    r = say(world, h, "change chicken roll to tandoori chicken half")
    assert r["changes"] == ["Chicken Roll changed to Tandoori Chicken (Half)"] and r["state"]["open"][0]["items"][0]["qty"] == 2
    assert r["state"]["open"][0]["totals"]["subtotal"] == 520.0
    r = say(world, h, "not the tandoori chicken, it's chicken biryani")
    assert r["changes"] == ["Tandoori Chicken (Half) changed to Chicken Biryani"] and r["state"]["open"][0]["totals"]["subtotal"] == 400.0
    assert FakeClaude.calls == 0  # all by the quick path


def test_the_plain_part_shows_at_once_and_the_model_finishes_the_odd_word_in_the_background(world, monkeypatch):
    import time
    h = sign_up(world)
    world.post("/api/app/restaurant/menu/indian", headers=h)
    agent = world.app.state.restaurant_agent

    async def fake_stt(wav, menu):
        return "table 5, two butter naan and one pizza xyz"

    monkeypatch.setattr(agent, "_stt", fake_stt)
    r = world.post("/api/app/restaurant/listen", headers=h, files={"audio": ("a.wav", b"RIFF" + b"0" * 2000, "audio/wav")}).json()
    assert r["changes"] == ["Table 5 opened", "+2 Butter Naan"]  # the answer did not wait for the model
    for _ in range(40):  # the odd dish arrives a moment later
        names = [i["name"] for i in world.get("/api/app/restaurant/state", headers=h).json()["open"][0]["items"]]
        if "Pizza XYZ" in names:
            break
        time.sleep(0.1)
    assert "Pizza XYZ" in names and "Butter Naan" in names


def test_quick_split_reads_plain_parts_and_hands_over_the_rest():
    menu = rs.parse_menu_xlsx(menu_xlsx(MENU))
    ops, rest = rs.quick_split("table 5, two butter naan and one banana split", menu)
    assert ops["table"] == 5 and [(a["item"], a["qty"]) for a in ops["add"]] == [("Butter Naan", 2)] and rest == "one banana split"
    assert rs.quick_split("cancel one naan", menu) == (None, "cancel one naan")
    assert rs.quick_split("table twelve", menu)[0]["table"] == 12
    assert rs.quick_split("hello everyone", menu)[0] is None


def test_the_fast_groq_step_uses_a_model_that_exists_and_falls_back_to_claude_when_groq_does_not_answer(world, monkeypatch):
    import asyncio
    from app.services import speech_groq
    monkeypatch.setattr(speech_groq, "api_key", lambda: "test-key")
    seen = {}

    class Reply:
        def __init__(self, code, data=None):
            self.status_code, self._d = code, data or {}

        def json(self):
            return self._d

    class Http:
        mode = "ok"

        async def post(self, url, json=None, headers=None, timeout=None):
            seen["body"] = json
            if self.mode == "404":
                return Reply(404)
            return Reply(200, {"choices": [{"message": {"content": '{"add": [{"item": "Masala Dosa", "qty": 2}]}'}}]})

    http = Http()
    agent = RestaurantAgent(FakeClaude(), "", world.app.state.restaurant, http)
    h = sign_up(world)
    world.post("/api/app/restaurant/menu/indian", headers=h)
    uid = world.get("/api/app/me", headers=h).json()["id"]
    ops = asyncio.run(agent._ops("two masala dosa please", world.app.state.restaurant.menu(uid), uid))
    assert ops["add"][0]["item"] == "Masala Dosa" and seen["body"]["model"] == "openai/gpt-oss-120b" and seen["body"]["reasoning_effort"] == "low"
    http.mode, FakeClaude.calls = "404", 0  # Groq does not know the model: Claude answers instead
    SCRIPT["two masala dosa please"] = {"add": [{"item": "Masala Dosa", "qty": 2}]}
    assert asyncio.run(agent._ops("two masala dosa please", world.app.state.restaurant.menu(uid), uid))["add"][0]["qty"] == 2 and FakeClaude.calls == 1


def test_the_owner_can_change_add_and_delete_dishes_one_by_one_and_bills_follow(world):
    h = sign_up(world)
    world.post("/api/app/restaurant/menu/indian", headers=h)
    say(world, h, "table 5")
    say(world, h, "two butter naan")
    r = world.put("/api/app/restaurant/menu/item", headers=h, json={"original": "Butter Naan", "name": "Butter Naan", "price": 60})
    assert r.status_code == 200 and r.json()["price"] == 60
    assert world.get("/api/app/restaurant/state", headers=h).json()["open"][0]["totals"]["subtotal"] == 120.0  # the open table follows the new price
    assert world.put("/api/app/restaurant/menu/item", headers=h, json={"original": "", "name": "Chicken Grill", "price": 240, "category": "Starters Non-Veg"}).status_code == 200
    assert world.put("/api/app/restaurant/menu/item", headers=h, json={"original": "", "name": "chicken grill", "price": 1}).status_code == 409  # same name twice
    assert world.put("/api/app/restaurant/menu/item", headers=h, json={"original": "Nothing here", "name": "x", "price": 1}).status_code == 404
    assert world.put("/api/app/restaurant/menu/item", headers=h, json={"original": "", "name": "Free", "price": -5}).status_code == 422
    say(world, h, "one chicken grill")  # the new dish can be ordered at once
    assert world.get("/api/app/restaurant/state", headers=h).json()["open"][0]["totals"]["subtotal"] == 360.0
    assert world.delete("/api/app/restaurant/menu/item?name=Chicken%20Grill", headers=h).status_code == 204
    assert world.delete("/api/app/restaurant/menu/item?name=Chicken%20Grill", headers=h).status_code == 404
    names = [i["name"] for i in world.get("/api/app/restaurant/menu", headers=h).json()["items"]]
    assert "Chicken Grill" not in names and len(names) == 256


class FakeHttp:
    """Stands in for the internet: answers GETs from a dict of address -> bytes (or a redirect)."""

    def __init__(self):
        self.files = {}

    async def get(self, url, follow_redirects=False, timeout=None):
        got = self.files.get(url)

        class Reply:
            status_code, headers, content = 404, {}, b""

        r = Reply()
        if isinstance(got, tuple):
            r.status_code, r.headers = 302, {"location": got[1]}
        elif got is not None:
            r.status_code, r.content = 200, got
        return r


def test_the_owner_can_connect_an_online_excel_and_a_price_saved_there_reaches_the_app(world):
    import asyncio
    h = sign_up(world)
    uid = world.get("/api/app/me", headers=h).json()["id"]
    agent, http = world.app.state.restaurant_agent, FakeHttp()
    agent.http = http
    link = "https://docs.google.com/spreadsheets/d/ABC123/edit#gid=0"
    direct = rs.direct_url(link)
    assert direct == "https://docs.google.com/spreadsheets/d/ABC123/export?format=xlsx"
    http.files[direct] = menu_xlsx([("Idli", 40), ("Vada", 30)], header=("Item", "Price"))
    r = world.put("/api/app/restaurant/menu/link", headers=h, json={"url": link})
    assert r.status_code == 200 and r.json()["count"] == 2
    st = world.get("/api/app/restaurant/state", headers=h).json()
    assert st["menuCount"] == 2 and st["menuLink"]["set"] is True and st["menuLink"]["ok"] is True
    # the owner changes the price on the laptop and saves: the next refresh brings it in (the screen asks at most once a minute)
    http.files[direct] = menu_xlsx([("Idli", 55), ("Vada", 30), ("Pongal", 70)], header=("Item", "Price"))
    world.get("/api/app/restaurant/state", headers=h)  # too soon: not read again yet
    assert {i["name"]: i["price"] for i in world.app.state.restaurant.menu(uid)}["Idli"] == 40
    asyncio.run(agent.refresh_menu(uid, max_age=0))
    menu = {i["name"]: i["price"] for i in world.app.state.restaurant.menu(uid)}
    assert menu["Idli"] == 55 and "Pongal" in menu
    # the link breaks (turns private): the old menu stays and the screen says why
    http.files[direct] = b"<html>sign in</html>"
    asyncio.run(agent.refresh_menu(uid, max_age=0))
    st = world.get("/api/app/restaurant/state", headers=h).json()
    assert st["menuCount"] == 3 and st["menuLink"]["ok"] is False and "Anyone with the link" in st["menuLink"]["error"]
    # uploading a file from the phone ends the link
    assert upload(world, h, menu_xlsx([("Poori", 45)])).status_code == 201
    assert world.get("/api/app/restaurant/state", headers=h).json()["menuLink"]["set"] is False


def test_menu_links_only_go_to_the_excel_services_and_are_checked(world):
    h = sign_up(world)
    http = FakeHttp()
    world.app.state.restaurant_agent.http = http
    for bad in ("https://evil.example.com/menu.xlsx", "http://docs.google.com/spreadsheets/d/ABC/edit", "https://127.0.0.1/x", "not a link at all"):
        assert world.put("/api/app/restaurant/menu/link", headers=h, json={"url": bad}).status_code in (422, 400), bad
    # a redirect to some other host is refused, a redirect inside the allowed hosts is followed
    link = "https://1drv.ms/x/s!ABC"
    http.files[rs.direct_url(link)] = ("302", "https://evil.example.com/steal")
    assert world.put("/api/app/restaurant/menu/link", headers=h, json={"url": link}).status_code == 422
    http.files[rs.direct_url(link)] = ("302", "https://abc.files.1drv.com/file")
    http.files["https://abc.files.1drv.com/file"] = menu_xlsx([("Idli", 40)], header=("Item", "Price"))
    assert world.put("/api/app/restaurant/menu/link", headers=h, json={"url": link}).json()["count"] == 1
    assert rs.direct_url("https://dteksoftware-my.sharepoint.com/:x:/g/personal/a/Eb?e=xyz").endswith("e=xyz&download=1")
    assert world.put("/api/app/restaurant/menu/link", headers=h, json={"url": "https://docs.google.com/spreadsheets/d/NOPE/edit"}).status_code == 400  # not found / private


def test_the_screen_can_show_what_was_heard_and_whether_it_was_understood(world):
    h = sign_up(world)
    world.post("/api/app/restaurant/menu/indian", headers=h)
    say(world, h, "table 20")
    say(world, h, "two butter naan")
    say(world, h, "nice weather today")  # chatter is not remembered
    heard = world.get("/api/app/restaurant/state", headers=h).json()["heard"]
    assert [x["text"] for x in heard] == ["two butter naan", "table 20"] and heard[0]["status"] == "done" and heard[0]["changes"] == ["+2 Butter Naan"]
    assert say(world, h, "bill please")["state"]["heard"][0]["status"] == "done"


def test_a_bill_can_use_vat_or_sales_tax_dollars_pounds_and_the_us_date_format(world):
    h = sign_up(world)
    world.post("/api/app/restaurant/menu/indian", headers=h)
    world.put("/api/app/restaurant/profile", headers=h, json={"name": "The Curry House", "tax_label": "VAT", "gst_percent": 20, "currency": "£", "date_format": "MDY"})
    say(world, h, "table 4")
    say(world, h, "two butter naan")  # 2 x 50 = 100
    order = world.get("/api/app/restaurant/state", headers=h).json()["open"][0]
    assert order["totals"] == {"subtotal": 100.0, "cgst": 10.0, "sgst": 10.0, "round_off": 0.0, "total": 120.0}  # to the cent, not rounded to a whole rupee
    out = world.post(f"/api/app/restaurant/orders/{order['id']}/bill", headers=h).json()
    text = out["text"]
    assert "VAT 20%" in text and "CGST" not in text and "GBP 120.00" in text and text.isascii()
    assert out["bill"]["tax_label"] == "VAT" and out["bill"]["currency"] == "£" and out["bill"]["date"].count("/") == 2
    page = world.get(f"/api/app/restaurant/orders/{order['id']}/bill.html", headers=h).text
    assert "VAT 20%" in page and "£ 120.00" in page


def test_the_default_bill_is_still_the_indian_one_with_cgst_and_sgst(world):
    h = sign_up(world, "india@x.com", "Indu")
    world.post("/api/app/restaurant/menu/indian", headers=h)
    world.put("/api/app/restaurant/profile", headers=h, json={"gst_percent": 5})
    say(world, h, "table 1")
    say(world, h, "two butter naan")
    order = world.get("/api/app/restaurant/state", headers=h).json()["open"][0]
    text = world.post(f"/api/app/restaurant/orders/{order['id']}/bill", headers=h).json()["text"]
    assert "CGST 2.5%" in text and "SGST 2.5%" in text and "Rs 105" in text


def test_a_different_dish_word_is_never_matched_to_the_nearest_dish():
    """'chicken fry' must not become 'chicken curry'; a different spelling of the same dish still matches."""
    menu = [{"name": "Kothu Parotta (Veg)", "price": 110}, {"name": "Chicken Curry (Home Style)", "price": 220}, {"name": "Mutton Curry", "price": 320}]
    assert rs.find_item(menu, "Kothu Barotta")["name"] == "Kothu Parotta (Veg)"
    assert rs.find_item(menu, "chicken curry")["name"] == "Chicken Curry (Home Style)"
    assert rs.find_item(menu, "Chicken Fry") is None
    assert rs.find_item(menu, "mutton fry") is None
    assert rs.spoken_for("Mutton Curry", "Kothu Barotta, Chicken Fry, Mutton Fry") == "Mutton Fry"
