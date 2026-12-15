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


def mask_client(addr: str) -> str:
    addr = (addr or "").split(",")[0].strip()
    if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", addr):
        return addr.rsplit(".", 1)[0] + ".x"
    return (addr.split(":")[0] + ":x") if ":" in addr else (addr or "-")


def agent_kind(agent: str) -> str:
    a = (agent or "").lower()
    for key, name in (("okhttp", "Iyampal app"), ("dalvik", "Iyampal app"), ("wv)", "App WebView"), ("edg/", "Edge"), ("chrome", "Chrome"), ("firefox", "Firefox"), ("safari", "Safari"),
                      ("go-http", "Go-http-client"), ("curl", "curl"), ("bot", "bot/tool"), ("python", "bot/tool")):
        if key in a:
            return name
    return "other" if a else "none"


class LogMonitor(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.lines: deque[dict[str, Any]] = deque(maxlen=MAX_LINES)
        self.started = time.time()
        self._lock = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if record.name.startswith(("httpx", "httpcore", "uvicorn.access")):  # requests come from record_request (with status and time taken)
                return
            msg = clean(record.getMessage())
            if record.exc_info and record.exc_info[0] is not None:
                msg += f" [{record.exc_info[0].__name__}]"
            with self._lock:
                self.lines.append({"t": record.created, "level": record.levelname, "logger": record.name, "msg": msg})
        except Exception:  # noqa: BLE001 - a logging helper must never break the server
            pass

    def record_request(self, method: str, path: str, status: int, ms: float, size: int = 0, client: str = "", agent: str = "") -> None:
        """One line per request: method, path without query string, status code, time taken, size, and who (the end of the address hidden, plus the kind of browser).
        The body and the query string are never kept."""
        path = path.split("?")[0]
        if path in ("/api/health", "/api/app/admin/logs", "/monitor", "/api/app/ping"):  # the monitor and the pings must not fill the list
            return
        level = "ERROR" if status >= 500 else ("WARNING" if status >= 400 and status not in (401, 404) else "INFO")
        with self._lock:
            self.lines.append({"t": time.time(), "level": level, "logger": "request", "msg": clean(path), "method": method[:7], "status": int(status), "ms": int(ms),
                               "size": int(size or 0), "who": mask_client(client) + " · " + agent_kind(agent)})

    def snapshot(self, level: str = "", search: str = "", limit: int = 200, since: float = 0.0, hide_requests: bool = False) -> dict[str, Any]:
        with self._lock:
            items = list(self.lines)
        now = time.time()
        day = [x for x in items if now - x["t"] <= 86400 and x["logger"] != "request"]
        counts = {lv: sum(1 for x in day if x["level"] == lv) for lv in ("ERROR", "WARNING", "INFO")}
        topics = []
        for needle, label in TOPICS:
            hit = [x for x in day if needle.lower() in x["msg"].lower()]
            topics.append({"name": label, "lines": len(hit), "problems": sum(1 for x in hit if x["level"] in ("ERROR", "WARNING"))})
        reqs = [x for x in items if x["logger"] == "request" and now - x["t"] <= 86400]
        requests = {"total": len(reqs), "client_errors": sum(1 for x in reqs if 400 <= x["status"] < 500), "server_errors": sum(1 for x in reqs if x["status"] >= 500),
                    "avg_ms": int(sum(x["ms"] for x in reqs) / len(reqs)) if reqs else 0, "slowest_ms": max((x["ms"] for x in reqs), default=0)}
        want = [x for x in items if x["t"] > since and not (hide_requests and x["logger"] == "request")
                and (not level or x["level"] == level.upper()) and (not search or search.lower() in x["msg"].lower())]
        return {"now": now, "uptime_seconds": int(now - self.started), "kept": len(items), "last_24h": counts, "requests": requests, "topics": topics,
                "lines": list(reversed(want[-max(1, min(limit, 500)):]))}


monitor = LogMonitor()


def install() -> LogMonitor:
    root = logging.getLogger()
    if monitor not in root.handlers:
        root.addHandler(monitor)
    return monitor


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Iyampal log monitor</title><style>
*{box-sizing:border-box}[hidden]{display:none!important}html,body{height:100%;overflow:hidden}#app{height:100vh;display:flex;flex-direction:column}#app main{flex:1;min-height:0;width:100%;display:flex;flex-direction:column}#app .wrap{flex:1;min-height:0}#app thead th{position:sticky;top:0;z-index:1}body{margin:0;font-family:Segoe UI,system-ui,sans-serif;background:#f3f2f1;color:#201f1e}
header{background:#fff;border-bottom:1px solid #e1dfdd;padding:12px 16px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
h1{font-size:18px;margin:0;flex:1}main{padding:10px 14px;max-width:1400px;margin:0 auto}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:8px;margin-bottom:8px}
.card{background:#fff;border:1px solid #e1dfdd;border-radius:6px;padding:6px 12px}.card b{display:block;font-size:20px}.card span{font-size:12px;color:#605e5c}
.bad b{color:#a4262c}.warn b{color:#a05a00}.ok b{color:#107c10}
input,select,button{font:inherit;padding:7px 10px;border:1px solid #c8c6c4;border-radius:4px;background:#fff}button{background:#0078d4;color:#fff;border-color:#0078d4;cursor:pointer}
.bar{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px}.bar input{flex:1;min-width:140px}
table{width:100%;border-collapse:collapse;background:#0d1526;color:#e6edf7;border:1px solid #1d2a44;font-size:13px}
td,th{padding:6px 10px;border-bottom:1px solid #1d2a44;text-align:left;vertical-align:top}th{background:#16213a;color:#9fb0cc;font-weight:600}
td.t{white-space:nowrap;color:#9fb0cc}.pill{display:inline-block;min-width:38px;text-align:center;border-radius:10px;padding:1px 8px;font-weight:700;color:#fff}.p2{background:#1a7f37}.p3{background:#0969da}.p4{background:#d97706}.p5{background:#cf222e}td.m{font-family:Consolas,monospace;font-size:12px;word-break:break-all}.ERROR{color:#ff6b6b;font-weight:600}.WARNING{color:#f5b942;font-weight:600}.INFO{color:#9fb0cc}
#login{max-width:340px;margin:60px auto;background:#fff;padding:18px;border:1px solid #e1dfdd;border-radius:6px;display:grid;gap:10px}
.wrap{overflow-x:auto}small{color:#605e5c}
</style></head><body>
<div id="login" hidden><b>Owner sign-in</b><input id="em" placeholder="E-mail" autocomplete="username"><input id="pw" type="password" placeholder="Password" autocomplete="current-password"><button id="go">Sign in</button><small id="err"></small></div>
<div id="app" hidden><header><h1>Iyampal log monitor</h1><small id="up"></small><button id="out">Sign out</button></header><main>
<div class="cards" id="cards"></div>
<div class="cards" id="topics"></div>
<div class="bar"><select id="lv" autocomplete="off"><option value="">All levels</option><option>ERROR</option><option>WARNING</option><option>INFO</option></select>
<input id="q" autocomplete="off" placeholder="Search the lines (for example: Candidate sheet, Gemini, failed)"><button id="re">Reload</button>
<label><input type="checkbox" id="live" checked> <b id="dot" style="color:#107c10">● Live</b> (every second)</label>
<label><input type="checkbox" id="hr"> hide requests</label><button id="clr">Clear screen</button><button id="bot">Jump to latest</button></div>
<div class="wrap" style="overflow:auto;border-radius:6px"><table><thead><tr><th>Time</th><th>Status</th><th>Method</th><th>Path / message</th><th>Took</th><th>Size</th><th>Client</th><th>Level</th><th>Source</th></tr></thead><tbody id="rows"></tbody></table></div>
<p style="margin:6px 0 0"><small>Lines are kept in memory only (the last 2000 since the server started). Phone numbers, e-mail addresses and keys are masked. No call text is logged.</small></p></main></div>
<script>
const $=id=>document.getElementById(id);let tok=localStorage.getItem("mon_tok")||"",timer=null;
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function show(){$("login").hidden=!!tok;$("app").hidden=!tok}
let last=0,rows=[];
const kb=n=>n>=1048576?(n/1048576).toFixed(1)+" MB":n>=1024?(n/1024).toFixed(1)+" KB":n?n+" B":"";
function draw(){$("rows").innerHTML=rows.map(x=>{const r=x.logger==="request",tm=new Date(x.t*1000),hms=tm.toLocaleTimeString([], {hour12:false});
 return '<tr><td class="t">'+hms+'</td><td>'+(r?'<span class="pill p'+String(x.status)[0]+'">'+x.status+'</span>':"")+'</td><td>'+(r?esc(x.method):"")+'</td><td class="m">'+esc(x.msg)+'</td><td>'+(r?x.ms:"")+'</td><td>'+(r?kb(x.size):"")+'</td><td>'+(r?esc(x.who||""):"")+'</td><td class="'+x.level+'">'+(r?"":x.level)+'</td><td>'+(r?"":esc(x.logger))+'</td></tr>'}).join("")||'<tr><td colspan="9">Waiting for the first line... new lines appear at the bottom by themselves.</td></tr>'}
async function load(full){if(!tok)return;if(full){last=0;rows=[]}
 const u="/api/app/admin/logs?level="+encodeURIComponent($("lv").value)+"&search="+encodeURIComponent($("q").value)+"&since="+last+"&hide_requests="+($("hr").checked?1:0);
 let r;try{r=await fetch(u,{headers:{Authorization:"Bearer "+tok}})}catch(e){$("dot").style.color="#a4262c";return}
 if(r.status===401||r.status===403){localStorage.removeItem("mon_tok");tok="";show();$("err").textContent=r.status===403?"This account is not the owner.":"Please sign in again.";return}
 const d=await r.json(),c=d.last_24h,q=d.requests,h=Math.floor(d.uptime_seconds/3600),m=Math.floor(d.uptime_seconds%3600/60);
 $("dot").style.color="#107c10";last=d.now;
 $("up").textContent="Server up "+h+" h "+m+" min";
 $("cards").innerHTML='<div class="card '+(c.ERROR?"bad":"ok")+'"><b>'+c.ERROR+'</b><span>Errors, last 24 h</span></div><div class="card '+(c.WARNING?"warn":"ok")+'"><b>'+c.WARNING+'</b><span>Warnings, last 24 h</span></div><div class="card"><b>'+c.INFO+'</b><span>Info lines, last 24 h</span></div><div class="card"><b>'+q.total+'</b><span>Requests, last 24 h</span></div><div class="card '+(q.server_errors?"bad":"ok")+'"><b>'+q.server_errors+'</b><span>Server errors (5xx)</span></div><div class="card '+(q.client_errors?"warn":"ok")+'"><b>'+q.client_errors+'</b><span>Client errors (4xx)</span></div><div class="card"><b>'+q.avg_ms+' ms</b><span>Average time · slowest '+q.slowest_ms+' ms</span></div>';
 $("topics").innerHTML=d.topics.map(t=>'<div class="card '+(t.problems?"warn":"")+'"><b>'+t.lines+'</b><span>'+esc(t.name)+(t.problems?" · "+t.problems+" problem(s)":"")+'</span></div>').join("");
 if(d.lines.length||full){const w=document.querySelector('.wrap'),stick=full||w.scrollTop+w.clientHeight>=w.scrollHeight-40;rows=rows.concat(d.lines.slice().reverse()).slice(-800);draw();if(stick)w.scrollTop=w.scrollHeight}}
function tick(){clearInterval(timer);$("dot").textContent=$("live").checked?"● Live":"○ Paused";if($("live").checked)timer=setInterval(()=>load(false),1000)}
$("go").onclick=async()=>{$("err").textContent="";const r=await fetch("/api/app/signin",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({email:$("em").value,password:$("pw").value})});
 const d=await r.json().catch(()=>({}));if(!r.ok){$("err").textContent=d.detail||"Could not sign in.";return}tok=d.token;localStorage.setItem("mon_tok",tok);show();load(true);tick()};
$("out").onclick=()=>{localStorage.removeItem("mon_tok");tok="";show()};$("re").onclick=()=>load(true);$("lv").onchange=()=>load(true);$("hr").onchange=()=>load(true);$("live").onchange=tick;$("bot").onclick=()=>{const w=document.querySelector(".wrap");w.scrollTop=w.scrollHeight};$("clr").onclick=()=>{rows=[];draw()};$("q").onkeydown=e=>{if(e.key==="Enter")load(true)};
show();load(true);tick();
</script></body></html>"""
