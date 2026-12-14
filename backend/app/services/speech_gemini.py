"""Gemini listens to a whole recorded call and writes it as a conversation (who said what). Used only for the WeCare4U candidate-sheet login:
its calls mix Tamil and English, and the names, qualifications and numbers must be right. Any failure returns None and the normal path (Groq + Claude) is used."""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

MAX_BYTES = 14 * 1024 * 1024  # inline audio limit (the request must stay under 20 MB); longer calls use the normal path

PROMPT = """This is a recorded phone call between a recruiter of WeCare4U (a home-care staffing company in Chennai) and another person, usually someone looking for work as a nurse, care assistant or care taker (sometimes a patient's family). The recruiter is "{me}"; the other person is "{them}" (the saved contact name; the person may say a different name for themselves).
They speak Tamil, English or a mix.

Write the whole call as a conversation, in the order spoken, exactly as said:
- Tamil words in Tamil script. English words (job, nurse, care assistant, care taker, salary, part time, full time, qualifications such as B.Sc Nursing, GNM, ANM, DGNM) in English letters. Never Tamil written in English letters.
- Numbers (age, years, salary, phone numbers, dates) as digits.
- There may be loud background noise: traffic, a TV, music, a crowd, other people talking nearby. Write ONLY the two people on this call. Never write words from background voices, TV or music.
- If a word or a stretch cannot be made out clearly, write [unclear] there. Never guess to fill a gap.
- Keep EVERY short answer, even a single word such as yes, ok, ஆமா, இல்ல, சரி, no, and the numbers and dates in it: the other person's short replies to the recruiter's questions often carry the facts (for example the recruiter asks 'available after 25 December?' and the answer is only 'ஆமா'). Never drop a short reply.
- Write a name only as it is really said; if it is unclear, leave the name out. Never invent or guess a word, a name or a number. Skip what you cannot hear clearly.
- The recruiter is the one who greets from WeCare4U and asks the questions; the other person answers.

Answer with ONE JSON array only: [{{"speaker": "recruiter", "text": "..."}}, {{"speaker": "other", "text": "..."}}, ...]"""


async def dialogue(http: httpx.AsyncClient, mp3_path: str, me: str, them: str, other_chars: int = 0) -> list[dict[str, str]] | None:
    """The call as [{"speaker": name, "text": ...}], or None when Gemini could not be used.
    other_chars = how many characters the other listener (Groq) heard: a Gemini text far longer than that is more likely invented than better, so it is not used."""
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key or os.getenv("CANDIDATE_STT", "").strip().lower() == "groq":
        return None
    try:
        audio = Path(mp3_path).read_bytes()
    except OSError:
        return None
    if not audio or len(audio) > MAX_BYTES:
        return None
    model = os.getenv("CANDIDATE_GEMINI_MODEL", "gemini-3.5-flash").strip() or "gemini-3.5-flash"
    backup = os.getenv("CANDIDATE_GEMINI_FALLBACK", "gemini-3.5-flash-lite").strip()
    body: dict[str, Any] = {"contents": [{"parts": [{"text": PROMPT.format(me=me or "Recruiter", them=them or "the other person")},
                                                    {"inline_data": {"mime_type": "audio/mpeg", "data": base64.b64encode(audio).decode()}}]}],
                            "generationConfig": {"temperature": 0, "maxOutputTokens": 16000, "responseMimeType": "application/json"}}
    # 429 (too many requests / quota) and 503 (busy) are common on Gemini's free plan: wait and try again, then try the backup model (it has its own limit).
    plan = [(model, 0), (model, 12), (backup, 0)] if backup and backup != model else [(model, 0), (model, 12), (model, 30)]
    res = None
    for name, wait in plan:
        if wait:
            await asyncio.sleep(wait)
        try:
            res = await http.post(f"https://generativelanguage.googleapis.com/v1beta/models/{name}:generateContent", headers={"x-goog-api-key": key}, json=body, timeout=240)
        except (httpx.TimeoutException, httpx.TransportError):
            res = None
            continue
        if res.status_code == 200:
            break
        logger.warning("Gemini call transcript (%s) answered HTTP %s", name, res.status_code)
        if res.status_code not in (429, 500, 502, 503, 504):
            return None
    if res is None or res.status_code != 200:
        return None
    try:
        text = "".join(p.get("text", "") for p in res.json()["candidates"][0]["content"]["parts"])
        m = re.search(r"\[.*\]", text, re.S)
        turns = json.loads(m.group(0)) if m else []
    except (KeyError, IndexError, ValueError, TypeError):
        return None
    out: list[dict[str, str]] = []
    for t in turns if isinstance(turns, list) else []:
        words = str((t or {}).get("text") or "").strip()
        if words:
            out.append({"speaker": (me or "Recruiter") if str(t.get("speaker", "")).lower().startswith("rec") else (them or "Other"), "text": words})
    total = sum(len(x["text"]) for x in out)
    heard = sum(len(re.sub(r"\[unclear\]", "", x["text"], flags=re.I).strip()) for x in out)  # what Gemini really understood
    if total < 20 or (other_chars >= 200 and (total > 2.5 * other_chars or heard < 0.5 * other_chars)):
        # far more words than the other listener (Groq) heard: probably invented. Far fewer: Gemini lost the call (noise), so Groq's reading is used.
        logger.warning("Gemini transcript was not used (%s characters, %s understood, against %s).", total, heard, other_chars)
        return None
    return out
