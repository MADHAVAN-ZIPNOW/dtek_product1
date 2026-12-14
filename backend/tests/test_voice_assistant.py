import asyncio

from app.services.voice_assistant import VoiceAssistant, split_wake


class FakeCalls:
    def __init__(self): self.asked = []
    async def chat(self, user, message, history):
        self.asked.append((message, history))
        return "**It is sunny.** Twenty five degrees."


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def make(texts):
    calls = FakeCalls()
    va = VoiceAssistant(calls, None)
    it = iter(texts)
    async def stt(wav): return next(it)
    va.stt = stt
    return va, calls


def test_ignores_talk_until_wake_phrase_then_keeps_the_conversation():
    va, calls = make(["we should order lunch", "Hi DTEK", "what is the weather", "and tomorrow", "okay thanks", "random talk"])
    u = {"id": "u", "name": "Ravi"}
    assert run(va.handle(u, b"x"))["reply"] == ""            # not for DTEK
    assert run(va.handle(u, b"x"))["reply"].startswith("Yes")  # woke up
    r = run(va.handle(u, b"x"))                                # a question inside the conversation
    assert r["reply"] == "It is sunny. Twenty five degrees." and "SPOKEN" in calls.asked[0][0]
    assert run(va.handle(u, b"x"))["awake"] is True            # a follow-up needs no wake phrase
    assert run(va.handle(u, b"x"))["reply"] == "Okay."         # the person ends it
    assert run(va.handle(u, b"x"))["reply"] == ""              # asleep again
    assert [t["role"] for t in va.turns_since("u", 0)][:2] == ["assistant", "user"]


def test_wake_in_one_sentence():
    assert split_wake("Hey DTEK, search the latest news") == (True, "search the latest news")


def test_fast_answer_is_used_first_and_claude_is_the_backup():
    calls = FakeCalls()
    va = VoiceAssistant(calls, None)
    async def stt(wav): return "Hi DTEK, who won the match"
    async def fast(user, message, history, tamil): return "India won by five wickets."
    va.stt, va.fast_answer = stt, fast
    r = run(va.handle({"id": "u", "name": "Ravi"}, b"x", forced=True))
    assert r["reply"] == "India won by five wickets." and calls.asked == []
    async def nofast(user, message, history, tamil): return None
    va.fast_answer = nofast
    r = run(va.handle({"id": "u", "name": "Ravi"}, b"x", forced=True))
    assert "sunny" in r["reply"] and "ENGLISH" not in calls.asked[0][0]
    va.stt = stt
    run(va.handle({"id": "u", "name": "Ravi"}, b"x", forced=True, tamil=False))
    assert "ENGLISH" in calls.asked[1][0]


def test_account_can_be_deleted_with_the_password():
    import pytest
    from app.services.app_users import AccountError, UserStore

    class Mem:
        def __init__(self): self.d = {}
        def get(self, k): return self.d.get(k)
        def put(self, k, v): self.d[k] = v

    users = UserStore(Mem(), "secret")
    u = users.sign_up("Ravi Kumar", "ravi@example.com", "longpassword1")
    with pytest.raises(AccountError):
        users.delete_account(u["id"], "wrongpassword")
    users.delete_account(u["id"], "longpassword1")
    assert users.get(u["id"]) is None
    with pytest.raises(AccountError):
        users.sign_in("ravi@example.com", "longpassword1")


def test_password_reset_with_an_emailed_code():
    import pytest
    from app.services.app_users import AccountError, UserStore

    class Mem:
        def __init__(self): self.d = {}
        def get(self, k): return self.d.get(k)
        def put(self, k, v): self.d[k] = v

    users = UserStore(Mem(), "secret")
    u = users.sign_up("Ravi Kumar", "ravi@example.com", "longpassword1")
    assert users.start_reset("nobody@example.com") is None
    _, code = users.start_reset("RAVI@example.com")
    with pytest.raises(AccountError):
        users.finish_reset("ravi@example.com", "000000" if code != "000000" else "111111", "newpassword9")
    with pytest.raises(AccountError):
        users.finish_reset("ravi@example.com", code, "short")
    users.finish_reset("ravi@example.com", code, "newpassword9")
    assert users.sign_in("ravi@example.com", "newpassword9")["id"] == u["id"]
    with pytest.raises(AccountError):
        users.sign_in("ravi@example.com", "longpassword1")
    with pytest.raises(AccountError):  # the code works once
        users.finish_reset("ravi@example.com", code, "another12345")


def test_iyampal_wake_word_and_old_names_both_work():
    assert split_wake("Hi Iyampal, what is the time") == (True, "what is the time")
    assert split_wake("hey iyambal search news") == (True, "search news")
    assert split_wake("Hi Talkwise what time") == (True, "what time")
    assert split_wake("I am palatable food")[0] is False
