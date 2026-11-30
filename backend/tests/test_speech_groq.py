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
