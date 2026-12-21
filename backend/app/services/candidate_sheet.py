"""WeCare4U candidate sheet: ONE feature for ONE login (CANDIDATE_SHEET_USERS, default info.wecare4u.in@gmail.com).

After each finished call of that login, one AI step reads the conversation into the columns of the owner's own Google Sheet
("WeCare4U | Recruitment & Candidate Tracking"). Then plain rules (no AI) follow the owner's "Candidate Recruitment Evaluation Criteria" and give the
evaluation columns and the Overall Category: Green (high priority), Yellow (medium), Red (low), Pending Evaluation (details missing) or Pending Confirmation
(needs to talk to family). The Candidate Name cell is coloured green / yellow / red.

The sheet is written by a small Google Apps Script web app that lives inside the sheet (docs/wecare4u_sheet_script.gs). It only fills EMPTY cells of an
existing candidate (found by mobile number), or adds the candidate in the first row under the last one. Nothing already in the sheet is changed (the only exception:
a category the script itself wrote as "Pending ..." is replaced when the details arrive). Another call of the same person adds what was learned before, so the
evaluation uses everything said so far. No other login is affected: for every other login `enabled_for` is False and none of this runs.
"""
from __future__ import annotations

import os
import re
from datetime import datetime
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

from . import call_files
from .insights import _json, _num, _s

Think = Callable[[str, str], Awaitable[str]]

DEFAULT_USERS = "info.wecare4u.in@gmail.com"

# The numbers of the criteria (rupees per month, years). Change them here only.
SALARY_REASONABLE_MAX = 30_000   # up to this is "Reasonable"
SALARY_HIGH_MIN = 35_000         # this or more is "High" (between the two is "Moderate")
AGE_GREEN_MAX = 40               # 40 or below is green
AGE_YELLOW_MAX = 50              # 41 to 50 is yellow; above 50 is lower priority
STRONG_NURSE_YEARS = 3           # a nurse with this much experience may ask a high salary without going red
REQUIRED_ROLES = ("nurse", "care_assistant", "care_taker", "home_assistant")  # home assistant is care work too
FIRST_ROLES = ("nurse", "care_assistant")                                     # the highest-priority roles

COLORS = {"green": "#38761d", "yellow": "#f1c232", "red": "#cc0000"}  # the green is the one the owner already uses in the sheet


def enabled_for(email: str | None) -> bool:
    allowed = {e.strip().lower() for e in (os.getenv("CANDIDATE_SHEET_USERS", DEFAULT_USERS) or "").split(",") if e.strip()}
    return bool(email) and email.strip().lower() in allowed


def sheet_url() -> str:
    return (os.getenv("WECARE_SHEET_URL") or "").strip()


def sheet_token() -> str:
    return (os.getenv("WECARE_SHEET_TOKEN") or "").strip()


def url_ok(url: str) -> bool:
    """Only a Google Apps Script web app address: the server never calls any other address for this feature."""
    u = urlparse(url or "")
    return u.scheme == "https" and (u.hostname or "") in ("script.google.com", "script.googleusercontent.com") and len(url) <= 600


# ------------------------------------------------------------------ what the AI reads from the call
SYSTEM = "You fill a recruitment sheet for a home-care staffing company in Chennai from phone calls. Answer with one JSON object only. Never invent anything that was not said."
PROMPT = """This is a phone call on {date} between the recruiter ("me", {me}) and {who}, who is usually a person looking for a job as a nurse, care assistant or care taker
(sometimes it is a patient or a family asking for care). It is speech-to-text, may contain mistakes, and may mix Tamil and English.

Fill ONLY what was really said about the person. Use an empty string, empty list, 0 or null when something was not said. Answer ONE JSON object with exactly these keys:
- "person": "candidate" (looking for work), "patient" (needs care or is asking for a service) or "other"
- "name": the name the OTHER person (not the recruiter) clearly says for themselves, in English letters. If you are not sure it was said, use "". NEVER the recruiter's name ({me}, in any spelling or pronunciation, for example Dhamu / Thamu / Tamo / Thamo), never a name from a greeting, never a family member's name
- "saved_name_ok": the name saved in the phone for the other person is "{who}". true when that is plausibly the OTHER person's own name; false when it is the recruiter's name ({me}, any spelling) or someone else's; null when you cannot tell
- "age": a number, or 0
- "gender": "Female" or "Male" only when it is clear from the conversation, otherwise ""
- "mobile": a phone number if the person says one, otherwise ""
- "qualification": for example "Diploma nurse", "B.Sc. Nursing", "10th", "B.Com", or ""
- "experience": for example "5 years", "No Experience", or ""
- "experience_years": the total experience in years as a number (0 for none), or null when not said
- "salary_text": the salary the CANDIDATE expects or asks for, as she said it, short, for example "25 K", "800/Day", "20 - 25 K", "4000/week", or "". A rate or salary that only the RECRUITER quotes or offers (for example "24-hour duty is 1000 to 1200 a day") is NOT her expectation: leave it "" and the numbers 0 unless she herself asks for that amount. If the amount could be heard two ways (fifteen / fifty, 15 thousand / 50 thousand) or was unclear, leave it "" and 0: a wrong salary is worse than an empty one. Care work pays roughly 10,000 to 30,000 a month, so a single unclear 50,000 for a beginner is almost surely a mishearing of 15,000
- "salary_min": a number in rupees for the unit below, or 0. "salary_max": the same for the top of a range (same as min when one number), or 0
- "salary_unit": "month", "day", "week" or "" (when no amount was said, or the unit is unclear)
- "no_salary_demand": true if the person said they are not bothered about the salary or expect nothing in particular, or if the recruiter told the pay and she simply agreed to it without asking for more
- "roles": a list using only these words for the jobs the person is willing to do: "nurse", "care_assistant", "care_taker", "home_assistant", "other", "patient"
- "work": a list using only "part_time" and "full_time" for the kinds of job they are available for
- "first_priority": "part_time" or "full_time" if they said which they prefer first, otherwise ""
- "chennai": "all" if they will work anywhere in Chennai (or will move to Chennai and work anywhere), "selected" ONLY if they said they can work just in certain areas; where they live or stay is NOT a limit (a person who says "I live in Ayanavaram" and is looking for work in Chennai is "all" unless they say they cannot travel), "none" if they cannot work in Chennai at all, "" if not said
- "hours": "flexible" (any shift or time), "specific" (only certain shifts or hours), "limited" (only a few hours or a very restricted schedule), "" if not said
- "food_accommodation": "food" / "accommodation" / "both" ONLY if the CANDIDATE says she needs or asks for food or a stay from the company. If the recruiter tells the facilities (food and room provided) and she just agrees or says okay, that is NOT a requirement: use "none". "none" also when they manage their own food and stay. "" if it was not talked about
- "joining": "ready" (can join when a job comes), "needs_time" (needs some time to confirm or join), "not_ready" (cannot join or cannot confirm), "pending_family" (must talk to family or husband before confirming), "" if not said
- "location": the place they live now (area or city), or ""
- "district": the district in Tamil Nadu (or state or country when outside), or ""
- "source": where they came to know about the company (for example "Instagram"), only when said, otherwise ""
- "shift": the hours or days they can work, for example "09 PM - 07 PM", "Saturday - Sunday", or ""
- "duty_hours": "12" if the person wants or is available for a 12-hour duty, "24" for a 24-hour (live-in / full day and night) duty, "both" if they said either is fine, "" if not said
- "notes": a DETAILED and COMPLETE written account of everything the CANDIDATE (the other person, the one asking for the job) said, agreed to, accepted, refused or asked, as plain facts about the candidate, in full sentences, as many lines as needed (usually 3 to 8, more if the call was long). It is not a short summary: nothing the candidate said or answered may be left out. The RECRUITER's own words are never written: not his questions, not his offers, conditions, salary or facilities, not his explanations. Where the candidate answered yes / "ஆமா" / ok / no / "இல்ல" to something the recruiter said or asked, read the recruiter's words right before it and write what the CANDIDATE agreed to or refused, in the candidate's voice, never as the recruiter's statement: if the recruiter offers food and a room and the candidate agrees, write "Agrees to the 24-hour duty with food and room provided by the company", never just "food and room provided"; if the recruiter asks "available after 25 December?" and the answer is ஆமா, write "Available after 25 December"; if the answer is no, write that she does not accept it. Never write it as a conversation: no "the recruiter asked", no question and answer pairs, no quotes. NEVER copy the candidate's own sentences or the transcript: rewrite everything as clear, short statements ABOUT her in the third person ("She" / "He", or the name once), one fact per line, in plain words, with none of the filler (hello, sir, ஓகே சார், ம்ம், yes yes, hesitations, repeated words) and no first person ("I", "நான்"). If the candidate asked a question, write it as a point of interest, not as a question: "Asked about the salary and the branch location", "Wants to know whether she must stay in a hostel and whether the pick-up and drop by car is full time". Example of the style wanted: "Applied for the job and called back. Is at home now and is looking for work. Asked about the salary and where the branch is (near Arakkonam, Sholinghur). Asked whether she must stay in a hostel. Agrees to baby care work. Wants the company to tell the salary. Asked whether the car pick-up and drop means full-time work." (in the candidate's language, never longer than needed, never repeating a point). ALWAYS include the days, hours or shift they are free or can work (the sheet has no column for it), and also the dates, family situation, why they left the last job, reasons, conditions, worries, skills, previous work, the questions the candidate asked, what they promised to send or do next. Write it as ONE flowing paragraph of short clear statements in this order: name and age (only when really said), qualification and experience, where she lives, the work she wants and the days or hours she is free, then what she agreed to, refused, asked or promised. Style of the example wanted (Tamil call): "மணிகண்டன், 26 வயது, M.Sc Biotech படித்தவர், ஹாஸ்பிட்டலில் 2 வருடம் அனுபவம். சென்ட்ரல், சென்னை பகுதியில் வசிக்கிறார். part time வேலை, வார இறுதியில் முழு நாள் கிடைக்கிறார். nurse மற்றும் care assistant பணிகளை செய்ய விரும்புகிறார். வேலைக்கு தயாராக உள்ளார், உடனடி சேர்வதற்கு சில நேரம் தேவை." NEVER write quote marks, "yes sir", "okay okay", "see you", hello or goodbye, or that someone "said hello" or "agreed" without saying to WHAT. A name that belongs to a family member (son, daughter, husband) is never her own name. Numbers (age, salary, years, phone): write a number only when it is clear; if it could be heard two ways (15,000 or 50,000, பதினைந்து or ஐம்பது) or the line was unclear, leave that number out instead of guessing. Write only what the candidate said, never what the recruiter offered. LANGUAGE OF THE NOTES: write in the language the CANDIDATE spoke. If she spoke Tamil (the transcript has Tamil script or Tamil words), write the notes in Tamil script, NOT in English, even though these instructions are in English; keep in English only the words she herself said in English (nurse, part time, 24 hours, Chennai, ok). If she spoke English, write English. If she mixed Tamil and English, keep that same mix (Tamil script with the English words as she said them). Do NOT translate and do NOT write the same thing twice in two languages. Only what the candidate really said or confirmed, no guessing. Never write about the audio or call quality (noisy, unclear, could not hear, bad line, poor audio). Use "" if the candidate said nothing beyond the fields above

LANGUAGE: every value is in English letters (names too), numbers as digits, EXCEPT "notes", which follows the language the candidate spoke (see below). Never Tanglish (Tamil written in English letters).

Every value must come from words really in this transcript. A part marked [unclear] was not understood: never fill it in or guess it.

Transcript:
{transcript}
"""


def _roles_text(roles: list[str]) -> str:
    names = {"nurse": "Nurse", "care_assistant": "Care Ass", "care_taker": "Care Taker", "home_assistant": "Home Assistant", "patient": "Patient"}
    return " / ".join(names[r] for r in ("nurse", "care_assistant", "care_taker", "home_assistant", "patient") if r in roles)


def _work_text(work: list[str]) -> str:
    """The Work Preference column's own wording."""
    if "part_time" in work and "full_time" in work:
        return "Part time and Full time"
    return {"part_time": "Part time", "full_time": "Full time"}.get(work[0], "") if work else ""


def _mobile(v: Any) -> str:
    digits = re.sub(r"\D", "", str(v or ""))
    return digits[-10:] if len(digits) >= 10 else ""


def _pick(raw: dict[str, Any], key: str, allowed: tuple[str, ...]) -> list[str]:
    return [x for x in (raw.get(key) or []) if x in allowed] if isinstance(raw.get(key), list) else []


def _one(raw: dict[str, Any], key: str, allowed: tuple[str, ...]) -> str:
    v = str(raw.get(key) or "").lower()
    return v if v in allowed else ""


def _notes(v: Any) -> str:
    """The remarks: a long Tamil line is not cut in the middle of a sentence (the old 260-character cut left half-written remarks). Over the limit, it ends at the last finished sentence."""
    text = "\n".join(" ".join(x.split()) for x in str(v or "").splitlines() if x.strip())
    if len(text) <= 3000:
        return text
    cut = text[:3000]
    end = max(cut.rfind(". "), cut.rfind("\n"), cut.rfind("। "), cut.rfind("."))
    return (cut[:end + 1] if end > 600 else cut).strip()


def _skeleton(word: str) -> str:
    """A name by its sound, so Dhamu, Thamu, Tamo and Thamo all become "tm": letters only, th/dh/bh/kh/gh/ph as one sound, no vowels."""
    w = re.sub(r"[^a-z]", "", word.lower())
    for a, b in (("dh", "d"), ("th", "t"), ("bh", "b"), ("kh", "k"), ("gh", "g"), ("ph", "p")):
        w = w.replace(a, b)
    w = w.replace("d", "t").replace("z", "s").replace("w", "v")
    return re.sub(r"[aeiouy]", "", w)


def is_recruiter_name(name: str, call: dict[str, Any]) -> bool:
    """True when this name is the recruiter's own (the phone's owner, or a name in CANDIDATE_RECRUITER_NAMES), in any spelling."""
    words = re.split(r"[\s,.]+", f"{call.get('owner_name') or ''} {os.getenv('CANDIDATE_RECRUITER_NAMES', '')}")
    mine = {_skeleton(w) for w in words if len(w) >= 3}
    mine.discard("")
    return any(len(_skeleton(w)) >= 2 and _skeleton(w) in mine for w in re.split(r"[\s,.]+", name or "") if len(w) >= 3)


def clean(raw: dict[str, Any], call: dict[str, Any]) -> dict[str, Any]:
    """Whatever the AI returned, made safe. The mobile is the number the call was made with when there is one."""
    roles = _pick(raw, "roles", ("nurse", "care_assistant", "care_taker", "home_assistant", "other", "patient"))
    person = str(raw.get("person") or "").lower()
    if person == "patient" and "patient" not in roles:
        roles.append("patient")
    try:
        age = int(_num(raw.get("age")))
    except (TypeError, ValueError):
        age = 0
    saved = _s(call.get("contact_name"), 60)  # the name saved in the phone is the real one: it wins over any name the AI heard (names are often misheard)
    if saved and (raw.get("saved_name_ok") is False or is_recruiter_name(saved, call)):
        saved = ""  # unless it is the recruiter's own name (an uploaded recording is often saved under the owner's name) or the AI saw it is not the candidate
    heard = _s(raw.get("name"), 60)
    if heard and is_recruiter_name(heard, call):
        heard = ""  # the recruiter is never the candidate
    name = saved if saved and not re.fullmatch(r"[\d\s+()-]+", saved) else heard
    years = raw.get("experience_years")
    cand = {
        "name": name, "age": age if 14 <= age <= 80 else 0, "gender": raw.get("gender") if raw.get("gender") in ("Female", "Male") else "",
        "mobile": _mobile(call.get("phone")) or _mobile(raw.get("mobile")), "qualification": _s(raw.get("qualification"), 80), "experience": _s(raw.get("experience"), 40),
        "experience_years": None if years is None or str(years).strip() == "" else min(60.0, _num(years)),
        "salary_text": _s(raw.get("salary_text"), 40), "salary_min": _num(raw.get("salary_min")), "salary_max": _num(raw.get("salary_max")),
        "salary_unit": _one(raw, "salary_unit", ("month", "day", "week")), "no_salary_demand": bool(raw.get("no_salary_demand")),
        "roles": roles, "work": _pick(raw, "work", ("part_time", "full_time")), "first_priority": _one(raw, "first_priority", ("part_time", "full_time")),
        "chennai": _one(raw, "chennai", ("all", "selected", "none")), "hours": _one(raw, "hours", ("flexible", "specific", "limited")),
        "food_accommodation": _one(raw, "food_accommodation", ("none", "food", "accommodation", "both")),
        "joining": _one(raw, "joining", ("ready", "needs_time", "not_ready", "pending_family")),
        "location": _s(raw.get("location"), 60), "district": _s(raw.get("district"), 40), "source": _s(raw.get("source"), 30), "shift": _s(raw.get("shift"), 60),
        "duty_hours": _one(raw, "duty_hours", ("12", "24", "both")),
        "notes": _notes(raw.get("notes")),
    }
    return cand


# ------------------------------------------------------------------ the criteria
def monthly_salary(c: dict[str, Any]) -> float:
    """The expected salary as rupees per month (the middle of a range), or 0 when it is not known. Day x 30, week x 4.3; an amount with no unit counts only when it
    is clearly monthly (5,000 or more), because "1000" alone could be a day or a shift."""
    lo, hi = c.get("salary_min") or 0.0, c.get("salary_max") or 0.0
    mid = (lo + hi) / 2 if lo and hi else (lo or hi)
    if not mid:
        return 0.0
    unit = c.get("salary_unit") or ("month" if mid >= 5000 else "")
    return {"month": mid, "day": mid * 30, "week": mid * 4.3}.get(unit, 0.0)


def salary_evaluation(c: dict[str, Any]) -> str:
    salary = monthly_salary(c)
    if not salary:
        return "Reasonable" if c.get("no_salary_demand") else ""
    return "Reasonable" if salary <= SALARY_REASONABLE_MAX else ("Moderate" if salary < SALARY_HIGH_MIN else "High")


def age_category(age: int) -> str:
    if not age:
        return ""
    return "40 or below" if age <= AGE_GREEN_MAX else ("41 - 50" if age <= AGE_YELLOW_MAX else "Above 50")


def availability_text(work: list[str]) -> str:
    if "part_time" in work and "full_time" in work:
        return "Both"
    return {"part_time": "Part-time", "full_time": "Full-time"}.get(work[0], "") if work else ""


def priority_text(c: dict[str, Any]) -> str:
    work = c.get("work") or []
    first = c.get("first_priority") or ("part_time" if work == ["part_time"] else "full_time" if work == ["full_time"] else "")
    return {"part_time": "Part-time First", "full_time": "Full-time First"}.get(first, "")


LABELS = {
    "chennai": {"all": "All Areas", "selected": "Selected Areas", "none": "Not Available"},
    "hours": {"flexible": "Flexible", "specific": "Specific Shifts", "limited": "Very Limited"},
    "food": {"none": "Not Required", "food": "Food Required", "accommodation": "Accommodation Required", "both": "Food & Accommodation Required"},
    "joining": {"ready": "Ready to Join", "needs_time": "Needs Time", "not_ready": "Not Ready", "pending_family": "Pending Confirmation"},
}


def evaluate(c: dict[str, Any]) -> dict[str, Any]:
    """The evaluation columns and the Overall Category, by the owner's criteria. `color` is "" unless the category is Green, Yellow or Red.
    Pending Confirmation: the person must talk to family first. Pending Evaluation: the details that decide the category (job role, part-time or full-time,
    Chennai location, salary) were not said yet; nothing is assumed. A patient or a family asking for care is not evaluated."""
    roles, age, work = c.get("roles") or [], c.get("age") or 0, c.get("work") or []
    out = {"age_cat": age_category(age), "availability": availability_text(work), "priority": priority_text(c), "salary_eval": salary_evaluation(c),
           "chennai": LABELS["chennai"].get(c.get("chennai"), ""), "hours": LABELS["hours"].get(c.get("hours"), ""),
           "food": LABELS["food"].get(c.get("food_accommodation"), ""), "joining": LABELS["joining"].get(c.get("joining"), ""),
           "category": "", "color": "", "remarks": ""}
    if "patient" in roles or not (c.get("name") or c.get("mobile")):
        if "patient" in roles:
            out["remarks"] = "Patient or care enquiry, not a candidate. Not evaluated."
        return out

    if c.get("joining") == "pending_family":
        out["category"], out["remarks"] = "Pending Confirmation", "Needs to discuss with family before confirming."
        return out
    missing = [label for label, ok in (("job role", bool(roles)), ("part-time / full-time", bool(work)), ("Chennai location", bool(c.get("chennai")) or "chennai" in str(c.get("district") or "").lower())) if not ok]
    salary_unsaid = not out["salary_eval"]  # a salary not asked yet does not hold back a candidate who fits everything else (the salary can be talked about later)

    salary = monthly_salary(c)
    years = c.get("experience_years")
    strong = "nurse" in roles and years is not None and years >= STRONG_NURSE_YEARS
    red: list[str] = []
    yellow: list[str] = []
    good: list[str] = []
    if not any(r in REQUIRED_ROLES for r in roles):
        red.append("not interested in Care Assistant, Nurse or Care Taker work")
    elif any(r in FIRST_ROLES for r in roles):
        good.append("available for " + " / ".join(n for r, n in (("nurse", "Nurse"), ("care_assistant", "Care Assistant")) if r in roles))
    else:
        yellow.append("only Care Taker work")
    if c.get("chennai") == "none":
        red.append("cannot work in Chennai")
    elif c.get("chennai") == "selected":
        yellow.append("only selected areas of Chennai")
    elif c.get("chennai") == "all":
        good.append("all areas of Chennai")
    if c.get("hours") == "limited":
        red.append("very limited hours")
    elif c.get("hours") == "specific" and "part_time" not in work:  # a part-timer naming the hours they are free is just part-time work, not a restriction
        yellow.append("only specific shifts")
    elif c.get("hours") == "flexible":
        good.append("flexible hours")
    if c.get("joining") == "not_ready":
        red.append("not ready to join")
    elif c.get("joining") == "needs_time":
        yellow.append("needs time to join")
    elif c.get("joining") == "ready":
        good.append("ready to join")
    if not roles:
        good = [g for g in good if not g.startswith("available for")]
        red = [r for r in red if not r.startswith("not interested")]
    if out["salary_eval"] == "High":
        (yellow if strong else red).append(f"high salary (about Rs {int(salary):,}/month)" + (", but a strong nurse profile" if strong else " without matching experience"))
    elif out["salary_eval"] == "Moderate":
        yellow.append(f"salary a little high (about Rs {int(salary):,}/month)")
    elif out["salary_eval"] == "Reasonable":
        good.append("salary reasonable" + (f" (about Rs {int(salary):,}/month)" if salary else ""))
    if c.get("food_accommodation") in ("food", "accommodation", "both"):
        yellow.append(out["food"].lower() + " from the company")
    elif c.get("food_accommodation") == "none":
        good.append("manages own food and stay")
    if work == ["full_time"]:
        yellow.append("full-time only")
    elif work:
        good.append("part-time available" + (" and full-time" if "full_time" in work else ""))
    if age > AGE_YELLOW_MAX:  # age alone is only a lower priority: red only together with another limitation
        (red if (yellow or red) else yellow).append(f"age {age}")
    elif age > AGE_GREEN_MAX:
        yellow.append(f"age {age}")
    elif age:
        good.append(f"age {age}")

    # A limitation that was really said already makes it Yellow or Red, whatever is still missing (a missing detail can only make it better, never worse than what is known).
    # Green needs everything confirmed: while a deciding detail is missing, the person stays "Pending Evaluation".
    if not red and not yellow and missing:
        out["category"], out["remarks"] = "Pending Evaluation", "Details needed before a category: " + ", ".join(missing) + "."
        return out
    category = "Red" if red else ("Yellow" if yellow else "Green")
    out["category"], out["color"] = category, category.lower()
    reasons = {"Red": red + yellow, "Yellow": yellow, "Green": good}[category]
    unsaid = missing + (["salary"] if salary_unsaid else [])
    note = category + ": " + "; ".join(reasons) + "." + (" Not said yet: " + ", ".join(unsaid) + "." if unsaid and category != "Green" else "")
    if category == "Green" and "part_time" in work and any(r in FIRST_ROLES for r in roles) and c.get("chennai") == "all":
        note += " Highest priority: part-time Nurse / Care Assistant across Chennai."
    out["remarks"] = note
    return out


def merge(cand: dict[str, Any], earlier: list[dict[str, Any]]) -> dict[str, Any]:
    """Fills what this call did not say from earlier calls with the same person (newest first), then evaluates again, so the category uses everything known."""
    out = dict(cand)
    for old in earlier:
        for k, v in old.items():
            if k in ("eval", "rating"):
                continue
            if out.get(k) in ("", 0, 0.0, None, [], False) and v not in ("", 0, 0.0, None, [], False):
                out[k] = v
    out["role_text"] = _roles_text(out.get("roles") or [])
    out["eval"] = evaluate(out)
    return out


async def extract(think: Think, call: dict[str, Any]) -> dict[str, Any] | None:
    """The candidate (sheet columns + evaluation) for this call, or None when the call had no conversation to read."""
    transcript = "\n".join(f"{t['speaker']}: {t['text']}" if t.get("speaker") else t["text"] for t in call.get("dialogue") or [] if t.get("text"))
    if not transcript.strip():
        return None
    date, _ = call_files.when_text(call)
    weekday = datetime.strptime(date, "%Y-%m-%d").strftime("%A") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) else ""
    text = transcript[:14000]
    if (call.get("read") or {}).get("engine") == "gemini":  # a second listener heard the same call: it may have caught details the first one lost in the noise
        groq = " ".join(str(ln.get("text") or "") for ln in call.get("lines") or []).strip()
        if groq:
            text += ("\n\nSecond reading of the same call, by another listener (it makes more mistakes): use it ONLY to fill details the first reading missed; "
                     "for names and numbers prefer the first reading:\n" + groq[:7000])
    prompt = PROMPT.format(date=f"{date} ({weekday})", me=call.get("owner_name") or "Me", who=call.get("contact_name") or call.get("phone") or "the other person", transcript=text)
    cand = clean(_json(await think(SYSTEM, prompt)), call)
    cand["role_text"] = _roles_text(cand["roles"])
    cand["eval"] = evaluate(cand)
    return cand


DUTY_TEXT = {"12": "12 Hours", "24": "24 Hours", "both": "12 / 24 Hours"}


def payload(call: dict[str, Any], cand: dict[str, Any]) -> dict[str, Any]:
    """What the Apps Script receives: the sheet columns, one new column (duty hours) and the colour with its reason. No transcript, no call summary.
    The evaluation columns of 1.0.50 are gone: the category only shows as the colour of the name cell (the reason is its cell note)."""
    dt = call_files.local_dt(call)
    ev = cand.get("eval") or evaluate(cand)
    return {"callId": call.get("id", ""), "date": dt.strftime("%d-%b-%Y") if dt else "", "candidate": {
        "name": cand["name"], "age": cand["age"] or "", "mobile": cand["mobile"], "qualification": cand["qualification"], "experience": cand["experience"],
        "salary": cand["salary_text"] or ("No Expectation" if cand.get("no_salary_demand") else ""), "role": cand.get("role_text", ""), "location": cand["location"], "district": cand["district"], "source": cand["source"],
        "work_pref": _work_text(cand.get("work") or []), "notes": cand["notes"], "shift": cand["shift"], "gender": cand["gender"],
        "duty": DUTY_TEXT.get(cand.get("duty_hours") or "", "")},
        "rating": {"color": ev["color"], "reasons": [ev["remarks"]] if ev["remarks"] else []}}
