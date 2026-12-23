import asyncio
from pathlib import Path

import pytest

from app.services import speech_groq
from app.services.speech_azure import MediaError


def test_only_a_groq_key_is_accepted(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("GROK_API_KEY", "xai-not-a-groq-key")
    assert speech_groq.api_key() == "" and not speech_groq.available()
    monkeypatch.setenv("GROK_API_KEY", '"gsk_abc"')  # the common spelling slip still works for a real Groq key
    assert speech_groq.api_key() == "gsk_abc"
    monkeypatch.setenv("GROQ_API_KEY", "gsk_right")
    assert speech_groq.api_key() == "gsk_right"


def test_segments_become_lines_that_keep_their_time():
    segs = [(0.0, 3.0, "Hello everyone."), (3.5, 6.0, "Thanks for joining."), (20.0, 24.0, "Next topic.")]
    lines = speech_groq._lines(segs)
    assert [ln["offset"] for ln in lines] == [0.0, 20.0]
    assert lines[0]["text"] == "Hello everyone. Thanks for joining." and lines[0]["speaker"] == "Speaker"


def test_chunks_continue_the_clock_and_a_bad_key_is_a_clear_error(monkeypatch, tmp_path):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_x")
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"x")
    calls = []

    async def fake_send(http, path, key):
        calls.append(path.name)
        return {"segments": [{"start": 1.0, "end": 2.0, "text": "hi there"}]}

    monkeypatch.setattr(speech_groq, "_send", fake_send)
    lines = asyncio.run(speech_groq.transcribe(str(audio), "ffmpeg"))
    assert calls == ["a.mp3"] and lines[0]["offset"] == 1.0 and lines[0]["text"] == "hi there"

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GROK_API_KEY", raising=False)
    with pytest.raises(MediaError):
        asyncio.run(speech_groq.transcribe(str(audio), "ffmpeg"))


def test_the_prompt_is_a_sample_of_speech_and_lines_that_only_repeat_it_are_dropped(monkeypatch, tmp_path):
    monkeypatch.delenv("GROQ_PROMPT", raising=False)
    hint = speech_groq.hint_text()
    assert "WeCare4U" in hint and "never in" not in hint.lower() and "every English word" not in hint  # no instruction text that could be echoed
    assert speech_groq.echoes_hint("Project update என்ன ஆச்சு, deadline Friday தான், client கிட்ட budget பத்தி பேசிட்டேன்.", hint)
    assert not speech_groq.echoes_hint("நாளைக்கு meeting இருக்கா அண்ணா", hint)
    assert not speech_groq.echoes_hint("okay sure", hint)  # too short to be an echo

    async def fake_send(http, path, key, force_language=""):
        return {"segments": [{"start": 0, "end": 2, "text": "Project update என்ன ஆச்சு, deadline Friday தான், client கிட்ட budget பத்தி பேசிட்டேன்.", "avg_logprob": -0.3},
                             {"start": 2, "end": 4, "text": "நாளைக்கு meeting இருக்கா", "avg_logprob": -0.3}]}

    async def one_part(audio, workdir, ffmpeg):
        return [(Path(audio), 0.0)]

    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setattr(speech_groq, "_send", fake_send)
    monkeypatch.setattr(speech_groq, "_split", one_part)
    f = tmp_path / "a.mp3"
    f.write_bytes(b"x")
    lines = asyncio.run(speech_groq.transcribe(str(f), "ffmpeg"))
    assert [ln["text"] for ln in lines] == ["நாளைக்கு meeting இருக்கா"]  # the echoed prompt is gone, the real speech stays


def test_a_call_heard_as_unsure_english_is_tried_as_tamil_and_the_better_reading_wins(monkeypatch, tmp_path):
    calls = []

    async def fake_send(http, path, key, force_language=""):
        calls.append(force_language)
        if force_language == "ta":
            return {"language": "tamil", "segments": [{"start": 0, "end": 2, "text": "எங்க இருக்க டா", "avg_logprob": -0.4}]}
        return {"language": "english", "segments": [{"start": 0, "end": 2, "text": "Where are you bro", "avg_logprob": -1.1}]}

    async def one_part(audio, workdir, ffmpeg):
        return [(Path(audio), 0.0)]

    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setenv("WHISPER_LANGUAGE", "auto")
    monkeypatch.setattr(speech_groq, "_send", fake_send)
    monkeypatch.setattr(speech_groq, "_split", one_part)
    f = tmp_path / "a.mp3"
    f.write_bytes(b"x")
    assert [ln["text"] for ln in asyncio.run(speech_groq.transcribe(str(f), "ffmpeg"))] == ["எங்க இருக்க டா"] and calls == ["", "ta"]
    # a clear English reading is left alone (no second request)
    calls.clear()

    async def clear_english(http, path, key, force_language=""):
        calls.append(force_language)
        return {"language": "english", "segments": [{"start": 0, "end": 2, "text": "Hello, how are you", "avg_logprob": -0.2}]}

    monkeypatch.setattr(speech_groq, "_send", clear_english)
    assert [ln["text"] for ln in asyncio.run(speech_groq.transcribe(str(f), "ffmpeg"))] == ["Hello, how are you"] and calls == [""]


def test_gaps_are_the_stretches_without_words():
    segs = [(0.0, 5.0, "a"), (6.0, 9.0, "b"), (30.0, 33.0, "c")]
    assert speech_groq.find_gaps(segs, 60.0) == [(9.0, 30.0), (33.0, 60.0)]  # a 1 s pause is not a gap; the long silence and the tail are
    assert speech_groq.find_gaps([(0.0, 59.0, "x")], 60.0) == []
    assert speech_groq.find_gaps([(12.0, 20.0, "x")], 21.0) == [(0.0, 12.0)]  # words missing at the start


def test_a_stretch_that_came_back_empty_is_read_again_and_nothing_is_added_twice(monkeypatch, tmp_path):
    sent = []

    async def fake_send(http, path, key, force_language=""):
        sent.append(path.name)
        if path.name.startswith("gap_"):  # the second look finds speech 20 s into the whole recording (piece starts at 19 s)
            return {"segments": [{"start": 1.0, "end": 4.0, "text": "இது நடுவுல விட்டுப்போன பகுதி", "avg_logprob": -0.4},
                                 {"start": 5.0, "end": 6.0, "text": "முதல் வரி", "avg_logprob": -0.4}]}
        return {"language": "tamil", "segments": [{"start": 0, "end": 10, "text": "முதல் வரி", "avg_logprob": -0.3}, {"start": 40, "end": 50, "text": "கடைசி வரி", "avg_logprob": -0.3}]}

    async def one_part(audio, workdir, ffmpeg):
        return [(Path(audio), 0.0)]

    async def duration(audio, ffmpeg):
        return 50.0

    async def cut(audio, start, end, dst, ffmpeg):
        dst.write_bytes(b"x")
        return True

    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setattr(speech_groq, "_send", fake_send)
    monkeypatch.setattr(speech_groq, "_split", one_part)
    monkeypatch.setattr(speech_groq, "_duration", duration)
    monkeypatch.setattr(speech_groq, "_cut", cut)
    f = tmp_path / "a.mp3"
    f.write_bytes(b"x")
    lines, read = asyncio.run(speech_groq.transcribe_full(str(f), "ffmpeg"))
    text = " | ".join(ln["text"] for ln in lines)
    assert "இது நடுவுல விட்டுப்போன பகுதி" in text and text.count("முதல் வரி") == 1 and "கடைசி வரி" in text  # found the missed part, no repeats
    assert any(n.startswith("gap_") for n in sent) and read["seconds"] == 50 and read["unread"] == 27  # still empty after the second look: reported, not hidden


def test_tamil_heard_as_malayalam_is_read_again_as_tamil_and_the_names_go_in_the_prompt(monkeypatch, tmp_path):
    seen = []

    async def fake_send(http, path, key, force_language="", hint=None):
        seen.append((force_language, hint))
        if force_language == "ta":
            return {"language": "tamil", "segments": [{"start": 0, "end": 5, "text": "மாதவன் சொன்னது சரி", "avg_logprob": -0.3}]}
        return {"language": "malayalam", "segments": [{"start": 0, "end": 5, "text": "garbage", "avg_logprob": -0.4}]}

    async def one_part(audio, workdir, ffmpeg):
        return [(Path(audio), 0.0)]

    async def duration(audio, ffmpeg):
        return 5.0

    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setenv("WHISPER_LANGUAGE", "auto")
    monkeypatch.setattr(speech_groq, "_send", fake_send)
    monkeypatch.setattr(speech_groq, "_split", one_part)
    monkeypatch.setattr(speech_groq, "_duration", duration)
    f = tmp_path / "a.mp3"
    f.write_bytes(b"x")
    lines, _ = asyncio.run(speech_groq.transcribe_full(str(f), "ffmpeg", names="Madhavan, Ravi."))
    assert lines[0]["text"] == "மாதவன் சொன்னது சரி" and ("ta", seen[0][1]) in seen
    assert seen[0][1].endswith("Madhavan, Ravi.")


def test_weak_spans_join_close_unsure_parts_worst_first():
    from app.services.speech_groq import weak_spans
    out = weak_spans([(0.0, 2.0, -1.0), (3.0, 5.0, -1.2), (40.0, 42.0, -2.0)])
    assert out[0][0] == 40.0 and len(out) == 2
    assert out[1][:2] == (0.0, 5.0) and abs(out[1][2] + 1.1) < 1e-9


class _Resp:
    def __init__(self, code, text="", body=None):
        self.status_code, self.text, self._body, self.headers = code, text, body or {}, {}

    def json(self):
        return self._body


def test_a_used_up_daily_limit_switches_to_the_turbo_model_at_once(tmp_path, monkeypatch):
    """Groq's 'requests per day' limit cannot be waited out in minutes: the next model is tried straight away, and the queue is not blocked."""
    import asyncio

    speech_groq._DAY_LIMITED.clear()
    monkeypatch.setenv("GROQ_MODEL", "whisper-large-v3")
    seen = []

    class Http:
        async def post(self, url, headers=None, data=None, files=None, timeout=0):
            seen.append(data["model"])
            if data["model"] == "whisper-large-v3":
                return _Resp(429, 'Rate limit reached ... on requests per day (RPD): Limit 100, Used 100')
            return _Resp(200, body={"text": "ok", "segments": []})

    f = tmp_path / "a.mp3"
    f.write_bytes(b"x")
    out = asyncio.run(speech_groq._send(Http(), f, "key"))
    assert out["text"] == "ok" and seen == ["whisper-large-v3", "whisper-large-v3-turbo"]
    seen.clear()
    asyncio.run(speech_groq._send(Http(), f, "key"))
    assert seen == ["whisper-large-v3-turbo"]  # the used-up model is not asked again for a while
    speech_groq._DAY_LIMITED["whisper-large-v3-turbo"] = 9e12
    with pytest.raises(Exception) as err:
        asyncio.run(speech_groq._send(Http(), f, "key"))
    assert "limit for today" in str(err.value)
    speech_groq._DAY_LIMITED.clear()
