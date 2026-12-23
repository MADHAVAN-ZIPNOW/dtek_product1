"""Fast speech-to-text with Groq's free Whisper API (whisper-large-v3-turbo): about a minute for a 30-minute meeting.

Only the AUDIO is sent to Groq (never the video). The key comes from GROQ_API_KEY (a Groq key starts with "gsk_").
Long audio is cut into chunks under Groq's 25 MB limit; every line keeps its time in the meeting. The result has the same shape as
speech_local.transcribe: a list of {"speaker", "text", "offset"} lines.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

import httpx

from .speech_azure import MediaError
from .speech_local import collapse_repeats

logger = logging.getLogger("pr_assistant.groq")

URL = "https://api.groq.com/openai/v1/audio/transcriptions"  # OpenAI-compatible endpoint
MAX_BYTES = 24 * 1024 * 1024  # Groq accepts files up to about 25 MB
MAX_CHUNK_SECONDS = 20 * 60
TRIES = 5


def glossary() -> str:
    """Product, project and company names the team says (CALL_GLOSSARY, comma separated), so they are written correctly."""
    return os.getenv("CALL_GLOSSARY", "WeCare4U, DTEK, Talkwise, Jarvis, ELVARN, Azure DevOps, PBI, Team-Pulse, Zipnow").strip()


# Whisper treats the prompt as "what was said just before". It must read like ordinary Tamil and English speech: an INSTRUCTION in it gets
# repeated into the transcript on quiet or unclear audio. (Segments that echo it are also dropped, see echoes_hint.)
PROMPT_HINT = ("வணக்கம் அண்ணா, meeting பத்தி பேசலாமா? Project update என்ன ஆச்சு, deadline Friday தான், client கிட்ட budget பத்தி பேசிட்டேன். "
               "Okay sure, நாளைக்கு call பண்றேன்.")


def hint_text() -> str:
    """What is sent to Groq as the prompt: the team's names and an example of how people talk. "" = no prompt."""
    hint = os.getenv("GROQ_PROMPT", PROMPT_HINT + " " + glossary() + ".").strip()
    return "" if hint.lower() == "off" else hint[:600]


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def echoes_hint(text: str, hint: str, run: int = 5) -> bool:
    """True when a transcript line repeats a stretch of the prompt word for word (Whisper does this on silence or noise).
    Needs `run` words in a row, so real speech that merely uses the same everyday words is never taken for an echo."""
    words, known = _words(text), _words(hint)
    grams = {tuple(known[i:i + run]) for i in range(len(known) - run + 1)}
    return len(words) >= run and any(tuple(words[i:i + run]) in grams for i in range(len(words) - run + 1))


WEAK_LOGPROB = -0.9       # a part Whisper scores below this is "unsure" (clear speech scores about -0.2 to -0.5)
MAX_WEAK_REQUESTS = 10    # at most this many unsure stretches are read again (four requests each)
MAX_WEAK_SPAN = 45.0


def weak_spans(weak: list[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    """Unsure parts that are close together (within 3 s) become one stretch (start, end, mean confidence), worst first; none is longer than 45 s."""
    out: list[list[float]] = []
    for a, b, lp in sorted(weak):
        if out and a - out[-1][1] <= 3.0 and b - out[-1][0] <= MAX_WEAK_SPAN:
            out[-1][1] = max(out[-1][1], b)
            out[-1][2].append(lp)  # type: ignore[attr-defined]
        else:
            out.append([a, b, [lp]])  # type: ignore[list-item]
    res = [(a, b, sum(l) / len(l)) for a, b, l in out]  # type: ignore[misc]
    return sorted(res, key=lambda x: x[2])


GAP_SECONDS = 3.5       # a stretch this long with no words in it is looked at again
MAX_GAP_REQUESTS = 24   # at most this many re-reads per recording (the free plan has request limits)
MAX_GAP_TOTAL = 1500.0   # and at most this many seconds in total


def find_gaps(segs: list[tuple[float, float, str]], duration: float, min_gap: float = GAP_SECONDS) -> list[tuple[float, float]]:
    """Stretches of the recording (start, end) with no transcript: at the start, between parts, and at the end."""
    gaps, cursor = [], 0.0
    for start, end, _ in sorted(segs):
        if start - cursor >= min_gap:
            gaps.append((cursor, start))
        cursor = max(cursor, end)
    if duration - cursor >= min_gap:
        gaps.append((cursor, duration))
    return gaps


async def _duration(audio: str, ffmpeg: str) -> float:
    """Length of the audio in seconds (ffprobe when there is one, else from the size: this app makes 64 kbps MP3, 8000 bytes a second)."""
    probe = str(Path(ffmpeg).with_name("ffprobe" + Path(ffmpeg).suffix)) if Path(ffmpeg).name.lower().startswith("ffmpeg") else "ffprobe"
    try:
        proc = await asyncio.create_subprocess_exec(
            probe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", audio,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=30)
        return float(out.decode().strip())
    except Exception:  # noqa: BLE001 - no ffprobe: estimate
        return Path(audio).stat().st_size / 8000.0


# For noisy stretches: keep only the band where speech lives, remove steady noise (traffic, fan, hiss, crowd hum), lift quiet voices and
# even out loud bursts so a shout or a horn does not drown the words around it.
ENHANCE = "highpass=f=150,lowpass=f=3800,afftdn=nr=18:nf=-30:tn=1,speechnorm=e=12:r=0.0005:l=1,dynaudnorm=f=100:g=15:p=0.9"


async def _cut(audio: str, start: float, end: float, dst: Path, ffmpeg: str, enhance: bool = False) -> bool:
    af = ["-af", ENHANCE] if enhance else []
    proc = await asyncio.create_subprocess_exec(
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, start):.2f}", "-t", f"{max(1.0, end - start):.2f}", "-i", audio,
        "-ac", "1", "-ar", "16000", *af, "-b:a", "64k", str(dst), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    await proc.wait()
    return proc.returncode == 0 and dst.is_file() and dst.stat().st_size > 0


def mean_confidence(result: dict[str, Any]) -> float:
    lp = [float(s.get("avg_logprob")) for s in result.get("segments") or [] if s.get("avg_logprob") is not None]
    return sum(lp) / len(lp) if lp else -9.0


def model() -> str:
    return os.getenv("GROQ_MODEL", "whisper-large-v3").strip() or "whisper-large-v3"  # the full model: clearly better than turbo on Tamil


def api_key() -> str:
    """The Groq key, or "" when there is none. (GROK_API_KEY is accepted too, a common spelling slip, but only if it is a Groq key.)"""
    for name in ("GROQ_API_KEY", "GROK_API_KEY"):
        v = os.getenv(name, "").strip().strip("\"'")
        if v.startswith("gsk_"):
            return v
    return ""


def available() -> bool:
    return bool(api_key())


async def _split(audio: str, workdir: Path, ffmpeg: str) -> list[tuple[Path, float]]:
    """(file, start second) for each part, each part under 24 MB. A small file is sent as it is."""
    src = Path(audio)
    size = src.stat().st_size
    if size <= MAX_BYTES:
        return [(src, 0.0)]
    # this app's audio is 64 kbps (8000 bytes a second); cut so that every part stays well under the limit
    seconds = max(60, min(MAX_CHUNK_SECONDS, int(MAX_BYTES * 0.8 / 8000)))
    proc = await asyncio.create_subprocess_exec(
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-f", "segment", "-segment_time", str(seconds),
        "-c", "copy", "-reset_timestamps", "1", str(workdir / "part_%04d.mp3"),
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()
    parts = sorted(workdir.glob("part_*.mp3"))
    if proc.returncode != 0 or not parts:
        raise MediaError("Could not split the audio: " + err.decode("utf-8", "replace")[-200:])
    return [(p, i * float(seconds)) for i, p in enumerate(parts)]


_DAY_LIMITED: dict[str, float] = {}  # model -> until when Groq said its DAILY limit is used up (waiting a few minutes cannot help)


def _day_limit(text: str) -> bool:
    t = text.lower()
    return "per day" in t or "(rpd)" in t or "(asd)" in t or "audio seconds per day" in t


def _models() -> list[str]:
    """The main model, then the turbo one (its own daily counter), skipping any whose daily limit is used up."""
    wanted = [m for m in (model(), (os.getenv("GROQ_FALLBACK_MODEL", "whisper-large-v3-turbo") or "").strip()) if m]
    return [m for i, m in enumerate(wanted) if m not in wanted[:i] and _DAY_LIMITED.get(m, 0.0) < time.time()]


async def _send(http: httpx.AsyncClient, path: Path, key: str, force_language: str = "", hint: str | None = None) -> dict[str, Any]:
    """One audio file to Groq, retrying on rate limits (429), server errors and network problems."""
    data = {"model": model(), "response_format": "verbose_json", "temperature": "0"}
    # A short sample of how the people talk makes Whisper keep English words in English letters inside Tamil sentences, instead of
    # dropping them or turning them into Tamil spelling. GROQ_PROMPT replaces it; GROQ_PROMPT=off turns it off.
    hint = hint_text() if hint is None else hint
    if hint:
        data["prompt"] = hint
    # WHISPER_LANGUAGE: not set = English (the old default); set to a code such as "ta" = that language; set but EMPTY (or "auto") = let Whisper
    # detect the language itself (best for meetings that mix Tamil and English).
    language = os.getenv("WHISPER_LANGUAGE")
    language = "en" if language is None else language.strip()
    if language.lower() in ("auto", "detect"):  # hosts such as Render cannot store an empty value, so "auto" means the same
        language = ""
    if force_language:
        language = force_language
    if language:
        data["language"] = language
    last = ""
    for attempt in range(1, TRIES + 1):
        wait = min(2 ** attempt, 30)
        usable = _models()
        if not usable:
            raise MediaError("Groq's speech limit for today is used up. It starts again within a day; the notes will be made after that.")
        data["model"] = usable[0]
        try:
            res = await http.post(URL, headers={"Authorization": f"Bearer {key}"}, data=data,
                                  files={"file": (path.name, path.read_bytes(), "audio/mpeg")}, timeout=300)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last = f"network problem: {exc}"
        else:
            if res.status_code == 200:
                return res.json()
            last = f"HTTP {res.status_code}: {res.text[:200]}"
            if res.status_code in (401, 403):
                raise MediaError("Groq refused the API key. Check GROQ_API_KEY.")
            if res.status_code == 429 and _day_limit(res.text):
                _DAY_LIMITED[data["model"]] = time.time() + 3600  # look again in an hour
                logger.warning("Groq daily limit used up for %s; trying the next model", data["model"])
                continue
            if res.status_code == 429:
                try:
                    wait = max(wait, min(float(res.headers.get("retry-after", 0)), 120))
                except ValueError:
                    pass
            elif res.status_code < 500:
                raise MediaError(f"Groq rejected the audio: {last}")
        if attempt < TRIES:
            logger.warning("Groq try %d/%d failed (%s); retrying in %.0fs", attempt, TRIES, last, wait)
            await asyncio.sleep(wait)
    raise MediaError(f"Groq did not answer after {TRIES} tries: {last}")


async def transcribe(audio: str, ffmpeg: str, on_progress: Callable[[float, float], None] | None = None) -> list[dict[str, Any]]:
    lines, _ = await transcribe_full(audio, ffmpeg, on_progress)
    return lines


async def transcribe_full(audio: str, ffmpeg: str, on_progress: Callable[[float, float], None] | None = None, names: str = "") -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The whole recording as lines, plus how much of it was read: {"seconds": length, "unread": seconds still without words after a second look}.
    Whisper sometimes skips a stretch (after a pause, or in noise). Every stretch of 8+ seconds with no words is cut out and read again on its own."""
    key = api_key()
    if not key:
        raise MediaError("GROQ_API_KEY is not set.")
    workdir = Path(tempfile.mkdtemp(prefix="groq-"))
    hint = hint_text()
    if hint and names.strip():  # the real names of the people on this recording, so they are spelled right (the end of the prompt counts most to Whisper)
        hint = (hint + " " + names.strip())[-600:]

    def send(path: Path, lang: str = ""):
        """One request to Groq; with the people's names added to the prompt only when there are names."""
        args = [path, key] + ([lang] if lang else [])
        return _send(http, *args, **({"hint": hint} if names.strip() else {}))

    weak: list[tuple[float, float, float]] = []  # (start, end, confidence) of parts Whisper was unsure about

    def keep(result: dict[str, Any], offset: float, lo: float, hi: float, collect: bool = False) -> list[tuple[float, float, str]]:
        out: list[tuple[float, float, str]] = []
        for sg in result.get("segments") or []:
            text = collapse_repeats(str(sg.get("text") or "").strip())
            # Whisper invents words in pure silence. Drop a part ONLY when it is almost surely not speech AND hopelessly unsure:
            # a quiet voice on a phone line, or Tamil, often scores low and must be kept.
            if float(sg.get("no_speech_prob") or 0) > 0.95 and float(sg.get("avg_logprob") or 0) < -1.5:
                continue
            a0 = offset + float(sg.get("start", 0))
            if text and not echoes_hint(text, hint) and lo <= a0 <= hi:
                out.append((a0, offset + float(sg.get("end", 0)), text))
                if collect and sg.get("avg_logprob") is not None and float(sg["avg_logprob"]) < WEAK_LOGPROB:
                    weak.append((a0, offset + float(sg.get("end", 0)), float(sg["avg_logprob"])))
        if not result.get("segments") and str(result.get("text") or "").strip() and lo <= offset <= hi:
            out.append((offset, offset, collapse_repeats(str(result["text"]).strip())))
        return out

    try:
        parts = await _split(audio, workdir, ffmpeg)
        segs: list[tuple[float, float, str]] = []
        async with httpx.AsyncClient() as http:
            for i, (path, start) in enumerate(parts, 1):
                result = await send(path)
                heard = str(result.get("language") or "").lower()
                # Whisper often hears a short Tamil clip as Malayalam, Telugu, Hindi, Urdu...: any language that is not Tamil or English gets a Tamil reading too
                odd = heard not in ("", "ta", "tamil", "en", "english") and os.getenv("WHISPER_LANGUAGE", "auto").strip().lower() in ("", "auto", "detect")
                if odd:
                    try:
                        again = await send(path, "ta")
                        if mean_confidence(again) > mean_confidence(result) - 0.15:  # Tamil is what this person speaks: a close call goes to Tamil
                            logger.info("Heard as %s; Tamil fits (%.2f vs %.2f)", heard, mean_confidence(again), mean_confidence(result))
                            result = again
                    except MediaError:
                        pass
                elif heard in ("en", "english") and mean_confidence(result) < -0.6 and os.getenv("WHISPER_LANGUAGE", "auto").strip().lower() not in ("en", "english"):
                    try:  # heard as English but unsure: it may really be Tamil. Keep the more confident reading.
                        again = await send(path, "ta")
                        if mean_confidence(again) > mean_confidence(result):
                            logger.info("Heard as English but unsure; Tamil fits better (%.2f vs %.2f)", mean_confidence(again), mean_confidence(result))
                            result = again
                    except MediaError:
                        pass  # keep the first reading
                segs += keep(result, start, 0.0, float("inf"), collect=True)
                if on_progress:
                    on_progress(float(i), float(len(parts)))
            # a second look at every stretch that came back empty
            duration = await _duration(audio, ffmpeg)
            budget = MAX_GAP_TOTAL
            for n, (g0, g1) in enumerate(find_gaps(segs, duration)[:MAX_GAP_REQUESTS]):
                if budget <= 0:
                    break
                budget -= g1 - g0
                piece = workdir / f"gap_{n}.mp3"
                lo = max(0.0, g0 - 1.0)
                try:
                    if not await _cut(audio, lo, g1 + 1.0, piece, ffmpeg):
                        continue
                    found = keep(await send(piece), lo, g0 - 1.0, g1 + 1.0)
                    if not found:  # nothing in plain sound: try again with the noise removed and the quiet voice lifted
                        clean = workdir / f"gap_{n}_clean.mp3"
                        if await _cut(audio, lo, g1 + 1.0, clean, ffmpeg, enhance=True):
                            found = keep(await send(clean), lo, g0 - 1.0, g1 + 1.0)
                except MediaError:
                    continue
                have = {t for _, _, t in segs}
                added = [x for x in found if x[2] not in have]
                if added:
                    logger.info("Second look at %.0f-%.0f s found %d more part(s)", g0, g1, len(added))
                    segs += added
            # a second reading of the parts Whisper was unsure about (these are where words get wrong or lost): each stretch is read again
            # in Tamil and in auto-detect, and the reading it is more sure of replaces the first one
            if os.getenv("WHISPER_LANGUAGE", "auto").strip().lower() not in ("en", "english"):
                for n, (w0, w1, conf) in enumerate(weak_spans(weak)[:MAX_WEAK_REQUESTS]):
                    piece = workdir / f"weak_{n}.mp3"
                    lo = max(0.0, w0 - 1.0)
                    try:
                        if not await _cut(audio, lo, w1 + 1.0, piece, ffmpeg):
                            continue
                        tries = [await send(piece, "ta"), await send(piece)]
                        clean = workdir / f"weak_{n}_clean.mp3"  # the same stretch with the noise taken out: often the only way to hear the words
                        if await _cut(audio, lo, w1 + 1.0, clean, ffmpeg, enhance=True):
                            tries += [await send(clean, "ta"), await send(clean)]
                    except MediaError:
                        continue
                    best = max(tries, key=mean_confidence)
                    if mean_confidence(best) < conf + 0.12:
                        continue  # no clearly better reading: keep the first one
                    fresh = keep(best, lo, w0 - 0.5, w1 + 0.5)
                    old = sum(len(t) for a, _, t in segs if w0 - 0.5 <= a <= w1 + 0.5)
                    if fresh and sum(len(t) for _, _, t in fresh) >= 0.8 * old:  # never swap in a reading that has fewer words
                        logger.info("Second reading of %.0f-%.0f s is more sure (%.2f vs %.2f)", w0, w1, mean_confidence(best), conf)
                        segs = [x for x in segs if not (w0 - 0.5 <= x[0] <= w1 + 0.5)] + fresh
            unread = sum(g1 - g0 for g0, g1 in find_gaps(segs, duration))
        return _lines(sorted(segs)), {"seconds": round(duration), "unread": round(unread)}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _lines(segs: list[tuple[float, float, str]]) -> list[dict[str, Any]]:
    """Joins short neighbouring segments into lines (about 400 characters), each keeping the time its first word was said."""
    lines: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    last_end = 0.0
    for start, end, text in segs:
        if cur and len(cur["text"]) + len(text) < 400 and start - last_end < 1.5:
            cur["text"] += " " + text
        else:
            cur = {"speaker": "Speaker", "text": text, "offset": round(start, 1)}
            lines.append(cur)
        last_end = end
    return lines
