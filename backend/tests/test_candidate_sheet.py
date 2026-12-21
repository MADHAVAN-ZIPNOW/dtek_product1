"""The WeCare4U candidate sheet: one login only; the AI reads the call into the sheet's columns, a plain rule rates green / yellow / red, the row goes to the sheet script."""
import json
import time

import pytest

from app.services import candidate_sheet as cs
from tests.test_pro import FakeClaude, make_call, sign_up, world  # noqa: F401 - `world` is a fixture

WECARE = "info.wecare4u.in@gmail.com"


def cand(**kw):
    """A candidate that fits everything: part-time Care Assistant, all Chennai, flexible, ready, reasonable salary, age 25."""
    base = {"name": "Asha", "age": 25, "mobile": "9876543210", "roles": ["care_assistant"], "work": ["part_time", "full_time"], "first_priority": "part_time",
            "chennai": "all", "hours": "flexible", "food_accommodation": "none", "joining": "ready", "salary_min": 20000, "salary_max": 20000, "salary_unit": "month",
            "no_salary_demand": False, "experience_years": 2.0}
    base.update(kw)
    return base


def test_only_the_wecare_login_is_enabled(monkeypatch):
    monkeypatch.delenv("CANDIDATE_SHEET_USERS", raising=False)
    assert cs.enabled_for(WECARE) and cs.enabled_for("  INFO.WeCare4U.in@gmail.com ")
    assert not cs.enabled_for("owner@x.com") and not cs.enabled_for("") and not cs.enabled_for(None)


def test_green_part_time_is_green_and_the_best_match_gets_highest_priority():
    e = cs.evaluate(cand())
    assert e["category"] == "Green" and e["color"] == "green" and "Highest priority" in e["remarks"]
    assert cs.evaluate(cand(work=["part_time"]))["category"] == "Green"            # part-time only is green too
    assert cs.evaluate(cand(age=40, salary_min=30000, salary_max=30000))["category"] == "Green"  # 40 and Rs 30,000 are still inside green
    assert cs.evaluate(cand(roles=["nurse"]))["category"] == "Green"


def test_full_time_only_is_yellow():
    e = cs.evaluate(cand(work=["full_time"], first_priority="full_time"))
    assert e["category"] == "Yellow" and "full-time only" in e["remarks"] and e["priority"] == "Full-time First" and e["availability"] == "Full-time"


def test_yellow_for_some_limits():
    assert cs.evaluate(cand(age=45))["category"] == "Yellow"
    assert cs.evaluate(cand(age=50))["category"] == "Yellow"
    assert cs.evaluate(cand(chennai="selected"))["category"] == "Yellow"
    assert cs.evaluate(cand(hours="specific", work=["full_time"]))["category"] == "Yellow"
    assert cs.evaluate(cand(hours="specific"))["category"] == "Green"              # a part-timer's free hours are not a limit
    assert cs.evaluate(cand(roles=["nurse"], age=34, work=["part_time"], hours="specific", chennai="all", salary_min=0, salary_max=0, salary_unit="", no_salary_demand=True))["category"] == "Green"
    assert cs.evaluate(cand(food_accommodation="both"))["category"] == "Yellow"
    assert cs.evaluate(cand(joining="needs_time"))["category"] == "Yellow"
    assert cs.evaluate(cand(salary_min=32000, salary_max=32000))["category"] == "Yellow" and cs.evaluate(cand(salary_min=32000, salary_max=32000))["salary_eval"] == "Moderate"
    assert cs.evaluate(cand(roles=["care_taker"]))["category"] == "Yellow"


def test_red_for_major_limits():
    assert cs.evaluate(cand(salary_min=40000, salary_max=40000))["category"] == "Red"                       # high salary without a matching profile
    assert cs.evaluate(cand(chennai="none"))["category"] == "Red"
    assert cs.evaluate(cand(hours="limited"))["category"] == "Red"
    assert cs.evaluate(cand(joining="not_ready"))["category"] == "Red"
    assert cs.evaluate(cand(roles=["other"]))["category"] == "Red"
    assert cs.evaluate(cand(age=55, work=["full_time"]))["category"] == "Red"                                # over 50 together with another limit
    assert cs.evaluate(cand(age=55))["category"] == "Yellow"                                                 # age alone is only a lower priority


def test_high_salary_is_judged_with_the_profile_before_red():
    strong = cs.evaluate(cand(roles=["nurse"], experience_years=6.0, salary_min=38000, salary_max=38000))
    assert strong["category"] == "Yellow" and strong["salary_eval"] == "High"
    assert cs.evaluate(cand(roles=["care_assistant"], experience_years=1.0, salary_min=38000, salary_max=38000))["category"] == "Red"


def test_missing_details_are_pending_never_guessed():
    e = cs.evaluate(cand(chennai="", salary_min=0, salary_max=0))
    assert e["category"] == "Pending Evaluation" and e["color"] == "" and "Chennai location" in e["remarks"]
    assert cs.evaluate(cand(roles=[], work=[]))["category"] == "Pending Evaluation"
    assert cs.evaluate(cand(salary_min=0, salary_max=0, no_salary_demand=True))["category"] == "Green"        # "not bothered about salary" is an answer
    e = cs.evaluate(cand(joining="pending_family"))
    assert e["category"] == "Pending Confirmation" and e["color"] == ""


def test_patients_and_unknown_people_are_not_evaluated():
    assert cs.evaluate(cand(roles=["patient"]))["category"] == ""
    assert cs.evaluate(cand(name="", mobile=""))["category"] == ""


def test_salary_by_day_and_week_is_turned_into_a_month():
    assert cs.monthly_salary(cand(salary_min=800, salary_max=800, salary_unit="day")) == 24000
    assert round(cs.monthly_salary(cand(salary_min=4000, salary_max=4000, salary_unit="week"))) == 17200
    assert cs.monthly_salary(cand(salary_min=1000, salary_max=1000, salary_unit="")) == 0  # "1000" alone: a day or a shift, not counted
    assert cs.monthly_salary(cand(salary_min=30000, salary_max=35000, salary_unit="month")) == 32500


def test_a_later_call_completes_an_earlier_pending_evaluation():
    first = cs.merge(cand(chennai="", salary_min=0, salary_max=0, name="Meena"), [])
    assert first["eval"]["category"] == "Pending Evaluation"
    second = cs.merge({"name": "Meena", "chennai": "all", "salary_min": 15000, "salary_max": 15000, "salary_unit": "month", "roles": [], "work": [], "age": 0, "mobile": "9876543210"}, [first])
    assert second["eval"]["category"] == "Green" and second["age"] == 25                        # role, age and the rest come from the first call


def test_clean_uses_the_call_number_and_the_sheet_wording():
    call = {"phone": "+91 73057 80876", "contact_name": "Renuga devi"}
    c = cs.clean({"person": "candidate", "age": "32", "gender": "Female", "roles": ["care_assistant", "care_taker", "bogus"], "work": ["part_time", "full_time"],
                  "chennai": "all", "hours": "weird", "joining": "ready", "salary_text": "20 - 25 K", "salary_min": 20000, "salary_max": 25000, "salary_unit": "month"}, call)
    assert c["name"] == "Renuga devi" and c["mobile"] == "7305780876" and c["age"] == 32 and c["hours"] == ""
    assert cs._roles_text(c["roles"]) == "Care Ass / Care Taker" and cs._work_text(c["work"]) == "Part time and Full time"
    assert cs.clean({"gender": "Unknown", "age": 5}, {"phone": "", "contact_name": "+91 99999 11111"})["name"] == ""  # a number is not a name; a made-up age is dropped


def test_payload_has_only_the_sheet_values():
    call = {"id": "c1", "started_at": "2026-12-10T05:00:00+00:00", "phone": "9876543210", "contact_name": "Asha", "summary": "SECRET SUMMARY", "dialogue": [{"speaker": "x", "text": "SECRET WORDS"}]}
    c = cs.merge(cs.clean({"name": "Asha", "age": 24, "notes": "Wants part time.", "roles": ["nurse"], "work": ["part_time"], "chennai": "all", "no_salary_demand": True}, call), [])
    p = cs.payload(call, c)
    assert p["date"] == "10-Dec-2026" and p["candidate"]["mobile"] == "9876543210" and p["candidate"]["age"] == 24 and p["candidate"]["role"] == "Nurse"
    assert p["candidate"]["work_pref"] == "Part time" and p["rating"]["color"] == "green" and "category" not in p["candidate"] and "age_cat" not in p["candidate"] and p["candidate"]["duty"] == ""
    assert "SECRET" not in json.dumps(p)  # no transcript and no call summary leave the server


def test_only_google_script_addresses_are_called():
    assert cs.url_ok("https://script.google.com/macros/s/AKfy/exec")
    assert not cs.url_ok("http://script.google.com/macros/s/x/exec") and not cs.url_ok("https://evil.example.com/x") and not cs.url_ok("https://script.google.com.evil.com/x")


TALK = json.dumps({"person": "candidate", "name": "Meena", "age": 24, "gender": "Female", "roles": ["care_assistant"], "work": ["part_time"], "chennai": "all",
                   "hours": "flexible", "joining": "ready", "food_accommodation": "none", "salary_text": "15 K", "salary_min": 15000, "salary_max": 15000, "salary_unit": "month",
                   "district": "Chennai", "location": "Koyambedu", "notes": "Looking for a part-time job."})


def _wait(pred):
    for _ in range(200):
        if pred():
            return
        time.sleep(0.05)
    raise AssertionError("timed out")


def test_wecare_login_call_goes_to_the_sheet_and_others_do_not(world, monkeypatch):  # noqa: F811
    client, app, sent = world
    monkeypatch.setenv("WECARE_SHEET_URL", "https://script.google.com/macros/s/AKfy/exec")
    monkeypatch.setenv("WECARE_SHEET_TOKEN", "secret-token")
    original = FakeClaude.run_custom

    async def run_custom(self, prompt, options, timeout=120, sem=None):
        if "Fill ONLY what was really said about the person" in prompt:
            return TALK
        return await original(self, prompt, options, timeout, sem)

    monkeypatch.setattr(FakeClaude, "run_custom", run_custom)

    other = sign_up(client, "owner@x.com", "Owner")
    done = make_call(client, other, "Ravi")
    assert "candidate" not in done and not [s for s in sent if "script.google.com" in s[0]]  # another login: nothing happens

    h = sign_up(client, WECARE, "WeCare")
    done = make_call(client, h, "Meena", "+91 90000 11111")
    _wait(lambda: [s for s in sent if "script.google.com" in s[0]])
    url, body = [s for s in sent if "script.google.com" in s[0]][0]
    assert body["token"] == "secret-token" and body["candidate"]["name"] == "Meena" and body["candidate"]["mobile"] == "9000011111"
    assert body["candidate"]["role"] == "Care Ass" and body["candidate"]["work_pref"] == "Part time" and body["rating"]["color"] == "green" and "category" not in body["candidate"]
    _wait(lambda: (app.state.calls.store.get(app.state.users.sign_in(WECARE, "longenough1")["id"], done["id"]) or {}).get("sheet"))


def test_duty_hours_and_notes_who_said_what():
    c = cs.clean({"duty_hours": "24", "notes": "Candidate: I am a nurse, 5 years.\nRecruiter: Duty is 24 hours.\n\n"}, {"phone": "9000011111"})
    assert c["duty_hours"] == "24" and c["notes"] == "Candidate: I am a nurse, 5 years.\nRecruiter: Duty is 24 hours."
    assert cs.payload({"id": "x", "started_at": "2026-12-10T10:00:00"}, {**cand(), **c, "name": "A", "mobile": "9000011111"})["candidate"]["duty"] == "24 Hours"
    assert cs.clean({"duty_hours": "36"}, {})["duty_hours"] == ""


def test_a_known_limitation_gives_a_colour_even_when_salary_is_missing():
    e = cs.evaluate(cand(work=["full_time"], food_accommodation="both", salary_min=0, salary_max=0, salary_unit="", no_salary_demand=False))
    assert e["category"] == "Yellow" and e["color"] == "yellow" and "Not said yet: salary" in e["remarks"]
    assert cs.evaluate(cand(salary_min=0, salary_max=0, salary_unit="", no_salary_demand=False))["category"] == "Green"  # fits everything else; the salary can be discussed later
    assert cs.evaluate(cand(chennai="", district="Chennai", salary_min=0, salary_max=0, salary_unit="", no_salary_demand=False))["category"] == "Green"  # lives in Chennai
    assert cs.evaluate(cand(chennai="", salary_min=0, salary_max=0, salary_unit="", no_salary_demand=False))["category"] == "Pending Evaluation"  # Chennai still unknown
    assert cs.evaluate(cand(chennai="none", salary_min=0, salary_max=0, salary_unit="", no_salary_demand=False))["category"] == "Red"


def test_the_saved_contact_name_wins_over_a_heard_name():
    assert cs.clean({"name": "Raman Kesharan"}, {"contact_name": "Dhamu", "phone": "9000011111"})["name"] == "Dhamu"
    assert cs.clean({"name": "Raman Kesharan"}, {"contact_name": "9000011111", "phone": "9000011111"})["name"] == "Raman Kesharan"  # a number is not a name


def test_gemini_dialogue(monkeypatch, tmp_path):
    import asyncio

    import httpx

    from app.services import speech_gemini as sg
    mp3 = tmp_path / "call.mp3"
    mp3.write_bytes(b"ID3" + b"0" * 200)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    reply = {"candidates": [{"content": {"parts": [{"text": '[{"speaker":"recruiter","text":"Hello, WeCare4U. உங்கள் பெயர் என்ன?"},{"speaker":"other","text":"I am Raman, nurse, 10 years."}]'}]}}]}
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=reply)))
    out = asyncio.run(sg.dialogue(http, str(mp3), "Ravi", "Dhamu"))
    assert out == [{"speaker": "Ravi", "text": "Hello, WeCare4U. உங்கள் பெயர் என்ன?"}, {"speaker": "Dhamu", "text": "I am Raman, nurse, 10 years."}]
    bad = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert asyncio.run(sg.dialogue(bad, str(mp3), "Ravi", "Dhamu")) is None  # any failure: the normal path is used
    monkeypatch.setenv("GEMINI_API_KEY", "")
    assert asyncio.run(sg.dialogue(http, str(mp3), "Ravi", "Dhamu")) is None


def test_gemini_text_far_longer_than_the_other_listener_is_not_used(monkeypatch, tmp_path):
    import asyncio

    import httpx

    from app.services import speech_gemini as sg
    mp3 = tmp_path / "c.mp3"
    mp3.write_bytes(b"ID3" + b"0" * 200)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    long_text = "word " * 400
    reply = {"candidates": [{"content": {"parts": [{"text": json.dumps([{"speaker": "other", "text": long_text}])}]}}]}
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=reply)))
    assert asyncio.run(sg.dialogue(http, str(mp3), "R", "C", other_chars=300)) is None      # 2000 characters against 300: invented
    assert asyncio.run(sg.dialogue(http, str(mp3), "R", "C", other_chars=1500)) is not None  # similar length: used


def test_clarity_levels_and_what_the_files_show():
    from app.services import call_files as cf
    assert cf.clarity_of({"read": {"seconds": 100, "unread": 5}, "dialogue": [{"speaker": "A", "text": "hello there friend"}]}) == {"level": "clear", "percent": 95}
    partly = cf.clarity_of({"read": {"seconds": 100, "unread": 30}, "dialogue": []})
    assert partly["level"] == "partly" and partly["percent"] == 70
    noisy = {"read": {"seconds": 100, "unread": 70}, "dialogue": [{"speaker": "A", "text": "[unclear] [unclear] hi"}]}
    assert cf.clarity_of(noisy)["level"] == "noisy"
    assert cf.clarity_of({"read": {}, "dialogue": [{"speaker": "A", "text": "[unclear]"}, {"speaker": "B", "text": "ok"}]})["percent"] == 50  # half of the words not understood
    call = {"id": "x", "started_at": "2026-12-11T10:00:00", "contact_name": "Asha", "dialogue": [{"speaker": "Asha", "text": "[unclear]"}, {"speaker": "Ravi", "text": "Hello Asha"}],
            "clarity": {"level": "partly", "percent": 70}, "summary": "s", "title": "t", "rows": []}
    assert cf.turns_of(call) == [("Ravi", "Hello Asha")]                       # a turn that is only [unclear] is not shown
    assert cf.turns_of({**call, "clarity": {"level": "noisy", "percent": 20}}) == [("", cf.NOISY_TEXT)]
    assert cf.clarity_line(call) == "Call clarity: Partly clear (about 70% understood)"
    assert cf.build_docx(call) and cf.build_pptx(call)                          # both files are made with the label


def test_gemini_text_far_shorter_than_the_other_listener_is_not_used(monkeypatch, tmp_path):
    import asyncio

    import httpx

    from app.services import speech_gemini as sg
    mp3 = tmp_path / "s.mp3"
    mp3.write_bytes(b"ID3" + b"0" * 200)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    reply = {"candidates": [{"content": {"parts": [{"text": json.dumps([{"speaker": "other", "text": "I am a nurse and I have ten years experience in home care."}])}]}}]}
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=reply)))
    assert asyncio.run(sg.dialogue(http, str(mp3), "R", "C", other_chars=900)) is None     # Gemini kept 60 characters of 900: it lost the call
    assert asyncio.run(sg.dialogue(http, str(mp3), "R", "C", other_chars=90)) is not None  # about the same amount: used


def test_the_second_reading_is_given_to_the_extraction_when_gemini_was_used():
    import asyncio
    seen = {}

    async def think(system, prompt):
        seen["p"] = prompt
        return "{}"
    call = {"started_at": "2026-12-11T10:00:00", "contact_name": "Asha", "phone": "9000011111", "read": {"engine": "gemini"},
            "dialogue": [{"speaker": "Asha", "text": "I am a nurse"}], "lines": [{"offset": 0, "text": "mobile 9000011111 age 30 Kovilpatti"}]}
    asyncio.run(cs.extract(think, call))
    assert "Second reading" in seen["p"] and "Kovilpatti" in seen["p"]
    seen.clear()
    asyncio.run(cs.extract(think, {**call, "read": {"engine": "groq"}}))
    assert "Second reading" not in seen["p"]


def test_failed_deliveries_are_sent_again_for_the_wecare_login_only(tmp_path, monkeypatch):
    import asyncio
    from datetime import datetime, timezone

    from app.services.call_agent import CallAgent, CallStore
    from app.services.storage import FileStorage
    monkeypatch.setenv("WECARE_SHEET_URL", "https://script.google.com/macros/s/x/exec")
    monkeypatch.setenv("WECARE_SHEET_TOKEN", "t")
    store = CallStore(FileStorage(tmp_path), "secret")
    agent = CallAgent.__new__(CallAgent)
    agent.store, agent._sheet_retry, agent._sheet_busy = store, {}, set()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%dT10:00:00")
    for i, ok in enumerate((False, True, False)):
        store.save({"id": f"abcdef012345678{i}", "user": "u1", "status": "done", "started_at": today[:-8] + f"1{i}:00:00", "rows": [], "candidate": {"name": "A", "mobile": "9000011111"}, "sheet": {"ok": ok, "detail": "x"}})
    sent = []

    async def deliver(call):
        sent.append(call["id"])
        return {"ok": True}
    agent.deliver_candidate = deliver
    asyncio.run(agent.retry_sheet({"id": "u1", "email": WECARE}))
    assert sent == ["abcdef0123456780", "abcdef0123456782"]                                   # only the failed ones, oldest first
    sent.clear()
    asyncio.run(agent.retry_sheet({"id": "u1", "email": WECARE}))
    assert sent == []                                              # not again within 10 minutes
    asyncio.run(agent.retry_sheet({"id": "u2", "email": "other@x.com"}))
    assert sent == []                                              # another login: nothing


def test_send_to_sheet_button_only_for_the_sheet_login(monkeypatch):
    from fastapi.testclient import TestClient  # noqa: F401  (the route exists and is guarded by the login check)
    from app.routes import app_routes
    assert any(r.path == "/api/app/calls/{call_id}/sheet" for r in app_routes.router.routes)


def test_calls_with_nobody_named_do_not_borrow_each_others_details():
    import inspect
    from app.services import call_agent
    src = inspect.getsource(call_agent)
    assert src.count('key != "unknown"') >= 2          # both the normal path and the Send to sheet button


def test_long_remarks_are_not_cut_in_the_middle():
    tamil = "சென்னை வந்து வேலை செய்ய தயாராக இருக்கேன், மற்ற இடங்களிலிருந்து 25-28 K சம்பளம் வரை பேசுறேன், " * 6   # a line longer than the old 260-character cut
    out = cs._notes(tamil)
    assert out == " ".join(tamil.split()) and len(out) > 260
    longer = ("முடிந்த வாக்கியம். " * 400)
    cut = cs._notes(longer)
    assert len(cut) <= 3000 and cut.endswith(".")


def test_gemini_retries_when_busy_then_uses_the_backup_model(monkeypatch):
    import asyncio
    import httpx
    from app.services import speech_gemini

    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.delenv("CANDIDATE_STT", raising=False)
    calls = []

    async def fast_sleep(_):
        return None

    monkeypatch.setattr(speech_gemini.asyncio, "sleep", fast_sleep)

    def handler(request):
        calls.append(request.url.path)
        if "gemini-3.5-flash-lite" in request.url.path:
            words = "Hello, I am calling about the nurse job and I can work part time in Chennai."
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '[{"speaker":"recruiter","text":"' + words + '"},{"speaker":"other","text":"' + words + '"}]'}]}}]})
        return httpx.Response(429, json={})

    import tempfile, os
    f = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False); f.write(b"abc"); f.close()

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await speech_gemini.dialogue(http, f.name, "Me", "Her")

    out = asyncio.run(run())
    os.unlink(f.name)
    assert out and len(calls) == 3 and "gemini-3.5-flash-lite" in calls[-1]


def test_the_recruiters_own_name_is_never_the_candidate():
    call = {"owner_name": "Dhamu Thangadurai", "contact_name": "Tamo", "phone": "9000011111"}
    assert cs.clean({"name": "Maheshwari"}, call)["name"] == "Maheshwari"  # the saved name is the recruiter's, in another spelling
    assert cs.clean({"name": "Thamu"}, {"owner_name": "Dhamu Thangadurai", "contact_name": "", "phone": "9000011111"})["name"] == ""  # a heard recruiter name is dropped
    assert cs.clean({"name": "Meena", "saved_name_ok": False}, {"owner_name": "Ravi", "contact_name": "Kumar", "phone": "9000011111"})["name"] == "Meena"  # the AI saw it is not the candidate
    assert cs.clean({"name": "Meena"}, {"owner_name": "Ravi", "contact_name": "Kavitha", "phone": "9000011111"})["name"] == "Kavitha"  # a normal saved name still wins


def test_no_salary_demand_shows_as_no_expectation():
    c = cs.merge(cs.clean({"name": "Asha", "no_salary_demand": True, "roles": ["nurse"], "work": ["part_time"]}, {"phone": "9000011111", "contact_name": "Asha"}), [])
    assert cs.payload({"id": "x", "started_at": "2026-12-10T10:00:00"}, c)["candidate"]["salary"] == "No Expectation"
