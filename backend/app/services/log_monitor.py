"""A small log monitor: keeps the last log lines of the server in memory (no files, no database) so the owner can see errors and what the call
processing is doing, on one dashboard page. Nothing here stores call text: every message is shortened and phone numbers and e-mail addresses are masked.
The lines are lost when the server restarts (use `render_deploy.py logs` for older ones)."""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from typing import Any

MAX_LINES = 2000
_PHONE = re.compile(r"\+?\d[\d\s\-]{7,}\d")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_SECRET = re.compile(r"(gsk_|AIza|AQ\.|sk-|ghp_|Bearer\s)[A-Za-z0-9_\-.]{8,}")

# short names shown on the dashboard for the lines the owner cares about
TOPICS = (("Candidate sheet", "WeCare4U sheet"), ("Gemini", "Gemini"), ("Groq", "Groq"), ("Noise clean-up", "Noise clean-up"),
          ("Insights", "Insights"), ("Candidate step", "Candidate step"), ("call", "Calls"))


def clean(text: str) -> str:
    text = _SECRET.sub(r"\1***", text)
    text = _EMAIL.sub("<email>", text)
    text = _PHONE.sub("<number>", text)
    return " ".join(text.split())[:400]


class LogMonitor(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.lines: deque[dict[str, Any]] = deque(maxlen=MAX_LINES)
        self.started = time.time()
        self._lock = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if record.name.startswith(("uvicorn.access", "httpx", "httpcore")):  # one line per request would push the real events out
                return
            msg = clean(record.getMessage())
            if record.exc_info and record.exc_info[0] is not None:
                msg += f" [{record.exc_info[0].__name__}]"
            with self._lock:
                self.lines.append({"t": record.created, "level": record.levelname, "logger": record.name, "msg": msg})
        except Exception:  # noqa: BLE001 - a logging helper must never break the server
            pass

    def snapshot(self, level: str = "", search: str = "", limit: int = 200) -> dict[str, Any]:
        with self._lock:
            items = list(self.lines)
        now = time.time()
        day = [x for x in items if now - x["t"] <= 86400]
        counts = {lv: sum(1 for x in day if x["level"] == lv) for lv in ("ERROR", "WARNING", "INFO")}
        topics = []
        for needle, label in TOPICS:
            hit = [x for x in day if needle.lower() in x["msg"].lower()]
            topics.append({"name": label, "lines": len(hit), "problems": sum(1 for x in hit if x["level"] in ("ERROR", "WARNING"))})
        want = [x for x in items if (not level or x["level"] == level.upper()) and (not search or search.lower() in x["msg"].lower())]
        return {"uptime_seconds": int(now - self.started), "kept": len(items), "last_24h": counts, "topics": topics,
                "lines": list(reversed(want[-max(1, min(limit, 500)):]))}


monitor = LogMonitor()


def install() -> LogMonitor:
    root = logging.getLogger()
    if monitor not in root.handlers:
        root.addHandler(monitor)
    return monitor


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Iyampal log monitor</title><style>
*{box-sizing:border-box}body{margin:0;font-family:Segoe UI,system-ui,sans-serif;background:#f3f2f1;color:#201f1e}
header{background:#fff;border-bottom:1px solid #e1dfdd;padding:12px 16px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
h1{font-size:18px;margin:0;flex:1}main{padding:14px;max-width:1100px;margin:0 auto}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px;margin-bottom:12px}
.card{background:#fff;border:1px solid #e1dfdd;border-radius:6px;padding:10px 12px}.card b{display:block;font-size:22px}.card span{font-size:12px;color:#605e5c}
.bad b{color:#a4262c}.warn b{color:#a05a00}.ok b{color:#107c10}
input,select,button{font:inherit;padding:7px 10px;border:1px solid #c8c6c4;border-radius:4px;background:#fff}button{background:#0078d4;color:#fff;border-color:#0078d4;cursor:pointer}
.bar{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px}.bar input{flex:1;min-width:140px}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e1dfdd;font-size:13px}
td,th{padding:6px 8px;border-bottom:1px solid #edebe9;text-align:left;vertical-align:top}th{background:#faf9f8}
td.t{white-space:nowrap;color:#605e5c}.ERROR{color:#a4262c;font-weight:600}.WARNING{color:#a05a00;font-weight:600}.INFO{color:#605e5c}
#login{max-width:340px;margin:60px auto;background:#fff;padding:18px;border:1px solid #e1dfdd;border-radius:6px;display:grid;gap:10px}
.wrap{overflow-x:auto}small{color:#605e5c}
</style></head><body>
<div id="login" hidden><b>Owner sign-in</b><input id="em" placeholder="E-mail" autocomplete="username"><input id="pw" type="password" placeholder="Password" autocomplete="current-password"><button id="go">Sign in</button><small id="err"></small></div>
<div id="app" hidden><header><h1>Iyampal log monitor</h1><small id="up"></small><button id="out">Sign out</button></header><main>
<div class="cards" id="cards"></div>
<div class="cards" id="topics"></div>
<div class="bar"><select id="lv"><option value="">All levels</option><option>ERROR</option><option>WARNING</option><option>INFO</option></select>
<input id="q" placeholder="Search the lines (for example: Candidate sheet, Gemini, failed)"><button id="re">Refresh</button><label><input type="checkbox" id="auto" checked> auto (15 s)</label></div>
<div class="wrap"><table><thead><tr><th>Time</th><th>Level</th><th>Source</th><th>Message</th></tr></thead><tbody id="rows"></tbody></table></div>
<p><small>Lines are kept in memory only (the last 2000 since the server started). Phone numbers, e-mail addresses and keys are masked. No call text is logged.</small></p></main></div>
<script>
const $=id=>document.getElementById(id);let tok=sessionStorage.getItem("mon_tok")||"",timer=null;
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function show(){$("login").hidden=!!tok;$("app").hidden=!tok}
async function load(){if(!tok)return;
 const u="/api/app/admin/logs?level="+encodeURIComponent($("lv").value)+"&search="+encodeURIComponent($("q").value);
 const r=await fetch(u,{headers:{Authorization:"Bearer "+tok}});
 if(r.status===401||r.status===403){sessionStorage.removeItem("mon_tok");tok="";show();$("err").textContent=r.status===403?"This account is not the owner.":"Please sign in again.";return}
 const d=await r.json(),c=d.last_24h,h=Math.floor(d.uptime_seconds/3600),m=Math.floor(d.uptime_seconds%3600/60);
 $("up").textContent="Server up "+h+" h "+m+" min";
 $("cards").innerHTML='<div class="card '+(c.ERROR?"bad":"ok")+'"><b>'+c.ERROR+'</b><span>Errors, last 24 h</span></div><div class="card '+(c.WARNING?"warn":"ok")+'"><b>'+c.WARNING+'</b><span>Warnings, last 24 h</span></div><div class="card"><b>'+c.INFO+'</b><span>Info lines, last 24 h</span></div><div class="card"><b>'+d.kept+'</b><span>Lines kept</span></div>';
 $("topics").innerHTML=d.topics.map(t=>'<div class="card '+(t.problems?"warn":"")+'"><b>'+t.lines+'</b><span>'+esc(t.name)+(t.problems?" · "+t.problems+" problem(s)":"")+'</span></div>').join("");
 $("rows").innerHTML=d.lines.map(x=>'<tr><td class="t">'+new Date(x.t*1000).toLocaleString()+'</td><td class="'+x.level+'">'+x.level+'</td><td>'+esc(x.logger)+'</td><td>'+esc(x.msg)+'</td></tr>').join("")||'<tr><td colspan="4">No lines.</td></tr>'}
function tick(){clearInterval(timer);if($("auto").checked)timer=setInterval(load,15000)}
$("go").onclick=async()=>{$("err").textContent="";const r=await fetch("/api/app/signin",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({email:$("em").value,password:$("pw").value})});
 const d=await r.json().catch(()=>({}));if(!r.ok){$("err").textContent=d.detail||"Could not sign in.";return}tok=d.token;sessionStorage.setItem("mon_tok",tok);show();load();tick()};
$("out").onclick=()=>{sessionStorage.removeItem("mon_tok");tok="";show()};$("re").onclick=load;$("lv").onchange=load;$("auto").onchange=tick;$("q").onkeydown=e=>{if(e.key==="Enter")load()};
show();load();tick();
</script></body></html>"""
