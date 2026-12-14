"""Hands-free Iyampal: the phone listens for "Hi Talkwise", then talks with the person (answers are short and meant to be spoken aloud).

The phone cuts the sound into pieces of speech and sends each piece here. A piece is read to text (Groq Whisper). Unless the person said "Hi Talkwise" (or is
already in a conversation: 30 seconds after the last answer) the piece is ignored and thrown away. Nothing about ignored speech is kept.
"""
from __future__ import annotations

import os
import re
import time
from typing import Any

import httpx

from . import speech_groq
from .restaurant import RestaurantError

NAME = r"(?:(?:iy|ey|ay|i|ee)[\s.\-]*(?:a|u)?m[\s.\-]*(?:pal|bal|paul|pul|ball)|இயம்பல்|இயம்பால்|இயம்பள்|talk[\s.\-]*wi[sz]e|d[\s.\-]*tech?|d[\s.\-]*tek|dee[\s.\-]*tek|dtek|detec|detek|டி[\s.\-]*டெக்|டீ[\s.\-]*டெக்|டிடெக்)"
GREET = r"(?:hi|hey|hello|ok|okay|hai|hay|ஹாய்|ஹலோ|ஹே|ஓகே)"
WAKE = re.compile(rf"(?<!\w){GREET}[\s,.!\-]*{NAME}(?!\w)|^\W*{NAME}(?!\w)", re.I)
END = re.compile(r"^\W*(?:ok(?:ay)?\W+)?(?:thanks?|thank you|bye|stop|that'?s all|that is all|never ?mind|நன்றி|போதும்|சரி போதும்)\W*$", re.I)
CONVERSATION_SECONDS = 30.0
VOICE_RULES = ("(This answer will be SPOKEN aloud to a person whose phone is in their pocket. Reply in at most 3 short, natural sentences. No markdown, no lists, no links, "
               "no emojis. If they spoke Tamil, answer in Tamil script; if English, in English. If you searched the web, give the answer itself, not where you found it.)")
ENGLISH_ONLY = " The phone has no Tamil voice, so answer in ENGLISH letters only, even if they spoke Tamil."
NOT_SPEECH = {"you", "thank you", "thanks for watching", "bye", "okay", "ok", "uh", "um", "hmm", "yeah", "mm"}


def split_wake(text: str) -> tuple[bool, str]:
    """(said "Hi Iyampal", what was said after it)."""
    m = WAKE.search(text)
    if not m:
        return False, text.strip()
    return True, (text[:m.start()] + " " + text[m.end():]).strip(" ,.!?-")


class VoiceAssistant:
    def __init__(self, calls_agent: Any, http: httpx.AsyncClient) -> None:
        self.calls, self.http = calls_agent, http
        self._awake: dict[str, float] = {}
        self._turns: dict[str, list[dict[str, Any]]] = {}  # in memory: the last few spoken turns, so the Assistant screen can show the conversation
        self._n = 0

    async def stt(self, wav: bytes) -> str:
        key = speech_groq.api_key()
        if not key:
            raise RestaurantError("GROQ_API_KEY is not set on the server, so voice cannot be read.", 503)
        data = {"model": speech_groq.model(), "response_format": "verbose_json", "temperature": "0", "prompt": "Hi Iyampal. Hey Iyampal. Hello Iyampal. Hi Talkwise. Hi DTEK. வணக்கம் Iyampal. இயம்பல்."}
        lang = os.getenv("VOICE_LANGUAGE", "").strip()
        if lang:
            data["language"] = lang
        last = ""
        for attempt in range(3):
            try:
                res = await self.http.post(speech_groq.URL, headers={"Authorization": f"Bearer {key}"}, data=data, files={"file": ("voice.wav", wav, "audio/wav")}, timeout=60)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last = str(exc)
            else:
                if res.status_code == 200:
                    result = res.json()
                    segs = [s for s in result.get("segments") or [] if s.get("no_speech_prob", 0) <= 0.6 and s.get("avg_logprob", 0) >= -1.4]
                    text = " ".join(s.get("text", "").strip() for s in segs).strip() if result.get("segments") else str(result.get("text") or "").strip()
                    if speech_groq.echoes_hint(text, data["prompt"], run=4) or re.sub(r"\W+", " ", text.lower()).strip() in NOT_SPEECH:
                        return ""
                    return text
                last = f"HTTP {res.status_code}"
                if res.status_code in (401, 403):
                    raise RestaurantError("Groq refused the API key.", 503)
                if res.status_code < 500 and res.status_code != 429:
                    raise RestaurantError("The audio could not be read.", 422)
            import asyncio
            await asyncio.sleep(1.5 * (attempt + 1))
        raise RestaurantError("Speech reading is busy. " + last, 503)

    def _note(self, user_id: str, role: str, text: str) -> None:
        self._n += 1
        log = self._turns.setdefault(user_id, [])
        log.append({"id": self._n, "role": role, "text": text[:1500]})
        del log[:-20]

    def turns_since(self, user_id: str, after: int) -> list[dict[str, Any]]:
        return [t for t in self._turns.get(user_id, []) if t["id"] > after]

    async def fast_answer(self, user: dict, message: str, history: list[dict[str, str]], tamil: bool) -> str | None:
        """A quick answer from Groq's "compound" model (it searches the web by itself): a few seconds instead of ten or more. None = not available, ask Claude."""
        key = speech_groq.api_key()
        if not key or self.http is None or os.getenv("VOICE_FAST", "on").strip().lower() == "off":
            return None
        try:
            notes = self.calls._notes(user["id"], message)
        except Exception:  # noqa: BLE001
            notes = ""
        system = (f"You are Iyampal, the voice assistant on {user['name']}'s phone. You can search the web for anything current. " + VOICE_RULES + (ENGLISH_ONLY if not tamil else "")
                  + (f"\nWhat was said in their own phone calls (use it only when they ask about their calls): {notes[:4000]}" if notes else ""))
        msgs = [{"role": "system", "content": system}] + [{"role": "assistant" if h["role"] == "assistant" else "user", "content": h["text"][:600]} for h in history[-4:]] + [{"role": "user", "content": message}]
        try:
            res = await self.http.post("https://api.groq.com/openai/v1/chat/completions", json={"model": os.getenv("VOICE_MODEL", "groq/compound-mini"), "messages": msgs, "temperature": 0.3},
                                       headers={"Authorization": f"Bearer {key}"}, timeout=18)
            if res.status_code == 200:
                out = str(res.json()["choices"][0]["message"]["content"] or "").strip()
                return out or None
        except Exception:  # noqa: BLE001 - Claude answers instead
            return None
        return None

    async def handle(self, user: dict, wav: bytes, forced: bool = False, tamil: bool = True) -> dict[str, Any]:
        """One piece of speech in; {"heard", "reply", "awake"} out. reply "" means: say nothing (it was not for Talkwise).
        forced: the phone already heard "Hi Talkwise" on the device. tamil: the phone can speak Tamil (if not, the answer is in English)."""
        uid = user["id"]
        text = await self.stt(wav)
        if not text:
            return {"heard": "", "reply": "", "awake": time.time() < self._awake.get(uid, 0)}
        woke, rest = split_wake(text)
        in_chat = time.time() < self._awake.get(uid, 0) or (forced and not woke)  # forced and no wake words heard: a follow-up inside a running conversation
        if not woke and not in_chat:
            return {"heard": "", "reply": "", "awake": False}  # ordinary talk nearby: ignored, not kept
        if END.match(rest) and in_chat and not woke:
            self._awake[uid] = 0.0
            self._note(uid, "user", text)
            self._note(uid, "assistant", "Okay.")
            return {"heard": text, "reply": "Okay.", "awake": False}
        if len(re.sub(r"\W+", "", rest)) < 2:  # just "Hi Talkwise"
            self._awake[uid] = time.time() + CONVERSATION_SECONDS
            reply = "Yes, I'm listening."
            self._note(uid, "assistant", reply)
            return {"heard": text, "reply": reply, "awake": True}
        history = [{"role": t["role"], "text": t["text"]} for t in self._turns.get(uid, [])[-6:]]
        self._note(uid, "user", rest)
        try:
            reply = await self.fast_answer(user, rest, history, tamil)
            if not reply:
                reply = await self.calls.chat(user, rest + "\n\n" + VOICE_RULES + ("" if tamil else ENGLISH_ONLY), history)
        except Exception:  # noqa: BLE001 - the reason stays in the server log; the person hears a short apology
            reply = "Sorry, I could not answer that just now. Please ask again."
        reply = re.sub(r"[*_#`>]+", "", reply).strip() or "Sorry, I have no answer for that."
        self._note(uid, "assistant", reply)
        self._awake[uid] = time.time() + CONVERSATION_SECONDS
        return {"heard": text, "reply": reply[:900], "awake": True}
