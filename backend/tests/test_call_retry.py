"""A call that fails (or is cut off by a restart) while the server still has its recording is made again by the server itself, up to 3 tries; then the recording is deleted."""
import asyncio

from app.services import call_agent
from app.services.call_agent import CallAgent, CallStore
from app.services.storage import FileStorage


def make(tmp_path, fail):
    store = CallStore(FileStorage(tmp_path / "s"), "secret")
    agent = CallAgent(None, "m", store, None)

    async def boom(call, path):
        if fail():
            raise RuntimeError("Groq did not answer")
        call["status"], call["stage"] = "done", "Done"

    agent._process = boom
    call = {"id": "0123456789abcdef", "user": "u1", "status": "processing", "stage": "", "error": ""}
    store.save(call)
    return store, agent, call


def run(agent, call, tmp_path):
    work = tmp_path / "w"
    work.mkdir(exist_ok=True)
    (work / "call.bin").write_bytes(b"x")
    asyncio.run(agent.process(call, str(work / "call.bin")))


def test_a_failed_call_with_its_recording_tries_again_then_gives_up(tmp_path):
    store, agent, call = make(tmp_path, lambda: True)
    assert store.keep_audio("u1", call["id"], b"audio")
    run(agent, call, tmp_path)
    assert call["status"] == "processing" and call["tries"] == 1 and call["id"] in agent.retry_due and store.has_audio("u1", call["id"])
    run(agent, call, tmp_path)
    assert call["status"] == "processing" and call["tries"] == 2
    run(agent, call, tmp_path)
    assert call["status"] == "failed" and "Groq did not answer" in call["error"] and not store.has_audio("u1", call["id"])  # the 3rd failure ends it and deletes the recording


def test_a_call_without_a_kept_recording_fails_at_once_as_before(tmp_path):
    store, agent, call = make(tmp_path, lambda: True)
    run(agent, call, tmp_path)
    assert call["status"] == "failed" and not agent.retry_due


def test_a_good_second_try_finishes_and_deletes_the_recording(tmp_path):
    state = {"n": 0}

    def fail():
        state["n"] += 1
        return state["n"] == 1

    store, agent, call = make(tmp_path, fail)
    store.keep_audio("u1", call["id"], b"audio")
    run(agent, call, tmp_path)
    assert call["status"] == "processing"
    run(agent, call, tmp_path)
    assert call["status"] == "done" and not store.has_audio("u1", call["id"])


def test_a_restart_keeps_calls_that_have_a_recording_and_fails_the_rest(tmp_path):
    store, agent, call = make(tmp_path, lambda: False)
    store.keep_audio("u1", call["id"], b"audio")
    other = {"id": "fedcba9876543210", "user": "u1", "status": "processing", "stage": "", "error": ""}
    store.save(other)
    assert store.recover_interrupted() == 2
    assert store.to_retry == [("u1", call["id"])]
    assert store.get("u1", call["id"])["status"] == "processing" and store.get("u1", other["id"])["status"] == "failed"
