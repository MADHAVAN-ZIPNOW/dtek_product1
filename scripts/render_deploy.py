"""Deploy helper for the Render service "jarvis-calls" (this project's live site). Uses RENDER_API_KEY from the project's .env.

    python scripts/render_deploy.py status            what is deployed now and whether a deploy is running
    python scripts/render_deploy.py version           the app version the live site reports (/api/app/version)
    python scripts/render_deploy.py deploy            start a new deploy of the latest commit on main
    python scripts/render_deploy.py wait              wait until the running deploy is live (or failed), up to 15 minutes
    python scripts/render_deploy.py cancel            cancel a deploy that is in progress
    python scripts/render_deploy.py envkeys           the NAMES of the environment variables that are set (never the values)
    python scripts/render_deploy.py setenv NAME       set one variable; the value is read from standard input, never from the command line
    python scripts/render_deploy.py logs [WORDS...]   the latest log lines, optionally only those containing one of WORDS

Normal flow: commit, `git push origin main` (Render deploys by itself), then `wait`, then `version`.
Never print the API key or any variable's value.
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.request
from pathlib import Path

SERVICE = "jarvis-calls"
SITE = "https://jarvis-calls-e6lp.onrender.com"  # new Render account since 2026-12-11 (the old one was suspended for bandwidth)
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def _key() -> str:
    m = re.search(r"^RENDER_API_KEY2\s*=\s*(.+)$", ENV_FILE.read_text(encoding="utf8"), re.M)  # note: the line may have spaces around "="
    if not m:
        sys.exit("RENDER_API_KEY2 is not in .env")
    return m.group(1).strip().strip("\"'")


def call(path: str, method: str = "GET", body: dict | None = None):
    req = urllib.request.Request(
        "https://api.render.com/v1" + path, method=method, data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Bearer " + _key(), "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else {}


def service() -> dict:
    return next(s["service"] for s in call("/services?limit=50") if s["service"]["name"] == SERVICE)


def latest(sid: str) -> dict:
    return call(f"/services/{sid}/deploys?limit=1")[0]["deploy"]


def line(d: dict) -> str:
    return f"{d['id']}  {d['status']}  {d['commit']['message'].splitlines()[0][:70]}"


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    svc = service()
    sid = svc["id"]
    if cmd == "status":
        print(line(latest(sid)))
    elif cmd == "version":
        print(urllib.request.urlopen(SITE + "/api/app/version", timeout=30).read().decode()[:200])
    elif cmd == "deploy":
        print("started:", call(f"/services/{sid}/deploys", "POST", {}).get("id"))
    elif cmd == "cancel":
        d = latest(sid)
        print(call(f"/services/{sid}/deploys/{d['id']}/cancel", "POST").get("status"))
    elif cmd == "wait":
        end = time.time() + 900
        while time.time() < end:
            d = latest(sid)
            if d["status"] in ("live", "build_failed", "update_failed", "canceled", "deactivated"):
                print(line(d))
                return
            time.sleep(20)
        print("still running after 15 minutes:", line(latest(sid)))
    elif cmd == "envkeys":
        print(", ".join(sorted(e["envVar"]["key"] for e in call(f"/services/{sid}/env-vars?limit=100"))))
    elif cmd == "setenv":
        name = sys.argv[2]
        value = sys.stdin.read().strip()
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", name) or not value:
            sys.exit("usage: echo VALUE | python scripts/render_deploy.py setenv NAME")
        call(f"/services/{sid}/env-vars/{name}", "PUT", {"value": value})
        print(f"{name} set (a deploy is needed for it to take effect: run `deploy`)")
    elif cmd == "logs":
        words = [w.lower() for w in sys.argv[2:]]
        rows = call(f"/logs?ownerId={svc['ownerId']}&resource={sid}&limit=200&direction=backward").get("logs", [])
        for row in reversed(rows):
            msg = row["message"]
            if not words or any(w in msg.lower() for w in words):
                print(row["timestamp"][11:19], re.sub(r"postgres\S+", "<db>", msg)[:220])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
