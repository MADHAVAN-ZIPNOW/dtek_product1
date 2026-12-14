/* Iyampal phone app. Runs inside a WebView; everything that touches the phone goes through the Native bridge (see MainActivity.kt). */
"use strict";

// ---------- bridge ----------
const pending = {};
let seq = 0;
window.__cb = (id, ok, json) => {
  const p = pending[id];
  if (!p) return;
  delete pending[id];
  ok ? p.resolve(json ? JSON.parse(json) : {}) : p.reject(new Error(json));
};
const native = (method, args) => new Promise((resolve, reject) => {
  const id = "c" + ++seq;
  pending[id] = { resolve, reject };
  if (!window.Native) { reject(new Error("Open this in the Iyampal app.")); return; }
  window.Native.call(id, method, JSON.stringify(args || {}));
});

// ---------- small helpers ----------
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const app = $("#app");
let cfg = null, user = null, tab = "calls", calls = [], pollTimer = null, sheetOpen = false;

function toast(text) {
  const t = $("#toast");
  t.textContent = text;
  t.classList.add("show");
  clearTimeout(toast.t);
  toast.t = setTimeout(() => t.classList.remove("show"), 3200);
}

function orb(size, state = "idle", id = "") {
  const face = (n) => `<div class="f f${n}">${n <= 2 ? '<img src="dtek-logo.png" alt="" />' : ""}</div>`;
  return `<div class="hero ${size < 70 ? "mini" : ""}" ${id ? `id="${id}"` : ""} data-state="${state}" style="--s:${size}px" role="img" aria-label="Iyampal"><span class="hero-halo"></span><div class="hero-shake"><div class="hero-stage">` +
    `<div class="hero-cube">${[1, 2, 3, 4, 5, 6].map(face).join("")}</div><div class="hero-core"><i></i><i></i><i></i><i></i><i></i><i></i></div>` +
    `<div class="hero-sparks"><i></i><i></i><i></i><i></i><i></i><i></i></div></div></div></div>`;
}
const setOrb = (id, state) => { const o = document.getElementById(id); if (o) o.dataset.state = state; };

const EYE = {
  on: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z"/><circle cx="12" cy="12" r="3"/></svg>',
  off: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M17.9 17.9A10.9 10.9 0 0 1 12 19c-7 0-11-7-11-7a19.8 19.8 0 0 1 5.1-5.9M9.9 4.2A10.7 10.7 0 0 1 12 4c7 0 11 7 11 7a19.9 19.9 0 0 1-3.2 4.2M14.1 14.1a3 3 0 1 1-4.2-4.2"/><path d="M1 1l22 22"/></svg>',
};
const ICON = {
  admin: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20V10M10 20V4M16 20v-8M22 20H2"/></svg>',
  calls: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8.1 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z"/></svg>',
  chat: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12Z"/></svg>',
  settings: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg>',
  files: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h8"/></svg>',
  send: '<svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 2 11 13"/><path d="M22 2 15 22l-4-9-9-4z"/></svg>',
};

// ---------- backend calls (through the phone, so there is no browser security in the way) ----------
async function api(method, path, body) {
  const r = await native("http", { method, path, ...(body !== undefined ? { body: JSON.stringify(body) } : {}) });
  let data = {};
  try { data = r.body ? JSON.parse(r.body) : {}; } catch (e) { data = { detail: r.body }; }
  if (r.status === 401 && cfg && cfg.token && !path.includes("/signin")) { await signOut(true); throw new Error("Please sign in again."); }
  if (r.status === 502 || r.status === 503 || r.status === 504 || (typeof r.body === "string" && r.body.trim().startsWith("<"))) throw new Error("The server is busy or starting up. Please wait a minute and try again.");
  if (r.status < 200 || r.status >= 300) throw new Error(typeof data.detail === "string" ? data.detail.slice(0, 200) : "Something went wrong (" + r.status + ").");
  return data;
}

// ---------- scenes: Iyampal' own animated backgrounds, cross-fading ----------
(function scenes() {
  const stars = $("#stars");
  const rnd = (i, k) => { const x = Math.sin(i * 12.9898 + k * 78.233) * 43758.5453; return x - Math.floor(x); };
  stars.innerHTML = Array.from({ length: 70 }, (_, i) => `<circle cx="${rnd(i, 1) * 100}" cy="${rnd(i, 2) * 100}" r="${0.15 + rnd(i, 3) * 0.35}" fill="#cfe0ff" opacity="${0.4 + rnd(i, 4) * 0.6}"/>`).join("");
  const layers = [...document.querySelectorAll(".scene-layer")];
  let i = 0;
  setInterval(() => { if (document.hidden) return; layers[i].classList.remove("on"); i = (i + 1) % layers.length; layers[i].classList.add("on"); }, 7000);
})();

document.addEventListener("visibilitychange", () => document.documentElement.classList.toggle("paused", document.hidden));  // animations rest while the app is in the background

// ---------- 3D tilt for the sign-in card ----------
function enableTilt(stage) {
  const move = (x, y) => {
    const r = stage.parentElement.getBoundingClientRect();
    const dx = (x - r.width / 2) / (r.width / 2), dy = (y - r.height / 2) / (r.height / 2);
    stage.style.transform = `rotateY(${dx * 9}deg) rotateX(${-dy * 7}deg)`;
  };
  const el = stage.parentElement;
  el.addEventListener("touchmove", (e) => { const t = e.touches[0]; move(t.clientX, t.clientY); }, { passive: true });
  el.addEventListener("touchend", () => { stage.style.transform = ""; });
  window.addEventListener("deviceorientation", (e) => {
    if (e.gamma == null || !document.body.contains(stage)) return;
    stage.style.transform = `rotateY(${Math.max(-12, Math.min(12, e.gamma / 3))}deg) rotateX(${Math.max(-10, Math.min(10, ((e.beta || 45) - 45) / -4))}deg)`;
  });
}

// ---------- sign in / sign up ----------
function renderAuth(mode = "in") {
  app.innerHTML = `<section class="screen auth">
    <div class="cube-scene"><div class="cube c1"><i></i><i></i><i></i><i></i><i></i><i></i></div><div class="cube c2"><i></i><i></i><i></i><i></i><i></i><i></i></div><div class="cube c3"><i></i><i></i><i></i><i></i><i></i><i></i></div></div>
    <div class="stage" id="stage">
      
      <div class="glass card">
        <img class="logo" src="logo-icon.png" alt="Iyampal" width="72" height="72" /><div class="wordmark">Iyampal</div>
        <p class="tagline">Your phone calls, turned into notes, Excel, Word and PowerPoint files, and a WhatsApp message.</p>
        <div class="seg"><button data-m="in" class="${mode === "in" ? "on" : ""}">Sign in</button><button data-m="up" class="${mode === "up" ? "on" : ""}">Create account</button></div>
        <form id="authForm" class="stack" autocomplete="on">
          ${mode === "up" ? `<label class="field">Your name<input class="input" name="name" autocomplete="name" required minlength="2" /></label>` : ""}
          <label class="field">Email<input class="input" name="email" type="email" autocomplete="email" inputmode="email" required /></label>
          <label class="field">Password${mode === "up" ? " (at least 8 characters)" : ""}<div class="pw"><input class="input" id="pwIn" name="password" type="password" autocomplete="${mode === "up" ? "new-password" : "current-password"}" required minlength="8" /><button type="button" class="eye" id="eye" aria-label="Show password">${EYE.on}</button></div></label>
          <div class="err" id="authErr"></div>
          <button class="btn primary" id="authBtn">${mode === "in" ? "Sign in" : "Create my account"}</button>
        </form>
        ${mode === "in" ? `<p style="text-align:center;margin-top:10px"><button class="link" id="forgot" type="button">Forgot password?</button></p>` : ""}
        <p class="faint" style="text-align:center;margin-top:12px">Your calls stay private to your account. <button class="link" id="srv">Server settings</button></p>
      </div>
    </div></section>`;
  enableTilt($("#stage"));
  app.querySelectorAll(".seg button").forEach((b) => (b.onclick = () => renderAuth(b.dataset.m)));
  $("#srv").onclick = serverSheet;
  if ($("#forgot")) $("#forgot").onclick = () => forgotSheet(document.querySelector('#authForm [name="email"]').value.trim());
  $("#eye").onclick = () => {
    const i = $("#pwIn"), show = i.type === "password";
    i.type = show ? "text" : "password";
    $("#eye").innerHTML = show ? EYE.off : EYE.on;
    $("#eye").setAttribute("aria-label", show ? "Hide password" : "Show password");
  };
  app.querySelectorAll(".input").forEach((i) => (i.onfocus = () => setOrb("authOrb", "listening")));
  $("#authForm").onsubmit = async (e) => {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.target));
    $("#authBtn").disabled = true; $("#authErr").textContent = ""; setOrb("authOrb", "thinking");
    try {
      const r = await api("POST", mode === "in" ? "/api/app/signin" : "/api/app/signup", f);
      setOrb("authOrb", "success");
      await native("setSession", { token: r.token, user: JSON.stringify(r.user) });
      cfg.token = r.token; user = r.user;
      setTimeout(() => (mode === "up" || !cfg.watching ? renderSetup(0) : renderHome()), 650);
    } catch (err) {
      setOrb("authOrb", "error"); $("#authErr").textContent = err.message; $("#authBtn").disabled = false;
    }
  };
}

function serverSheet() {
  const s = document.createElement("div");
  s.className = "sheet";
  s.innerHTML = `<div class="panel"><div class="grab"></div><h2>Server address</h2><p class="muted" style="margin:6px 0 12px">The address of the computer that runs Iyampal. Usually you never need to change this.</p>
    <input class="input" id="srvUrl" value="${esc(cfg.server)}" inputmode="url" autocapitalize="off" /><div class="err" id="srvMsg" style="margin:8px 0"></div>
    <div class="row"><button class="btn" id="srvTest">Test</button><button class="btn primary" id="srvSave">Save</button></div></div>`;
  document.body.appendChild(s);
  s.onclick = (e) => { if (e.target === s) s.remove(); };
  $("#srvTest", s).onclick = async () => {
    await native("setServer", { url: $("#srvUrl", s).value });
    try { await api("GET", "/api/app/ping"); $("#srvMsg", s).className = "ok"; $("#srvMsg", s).textContent = "Connected."; } catch (e) { $("#srvMsg", s).className = "err"; $("#srvMsg", s).textContent = e.message; }
  };
  $("#srvSave", s).onclick = async () => { await native("setServer", { url: $("#srvUrl", s).value }); cfg.server = $("#srvUrl", s).value.trim().replace(/\/$/, ""); s.remove(); toast("Saved."); };
}

// ---------- setup: permissions, call recorder, where to keep files ----------
const BRANDS = {
  samsung: ["Open the <b>Phone</b> app", "Tap <b>⋮</b> (three dots), then <b>Settings</b>", "Tap <b>Record calls</b>", "Turn on <b>Auto record calls</b> and choose <b>All calls</b>"],
  xiaomi: ["Open the <b>Phone</b> app", "Tap <b>⋮</b> or the menu, then <b>Settings</b>", "Tap <b>Call recording</b>", "Turn on <b>Record calls automatically</b> and choose <b>All numbers</b>"],
  oppo: ["Open the <b>Phone</b> app", "Tap <b>⋮</b> or the settings icon", "Tap <b>Call recording</b>", "Turn on <b>Auto-record calls</b> for all numbers"],
  vivo: ["Open the <b>Phone</b> app", "Tap <b>⋮</b> or the settings icon, then <b>Settings</b>", "Tap <b>Call recording</b>", "Turn on automatic recording for all calls"],
  google: ["Open the <b>Phone</b> app", "Tap <b>⋮</b>, then <b>Settings</b>", "Tap <b>Call Recording</b> (if you see it)", "Turn on <b>Always record</b> for the numbers you want. If your phone has no Call Recording, use speakerphone (see below)."],
  iphone: ["Your iPhone needs <b>iOS 18.1 or newer</b> (Settings, General, Software Update). Older iPhones cannot record calls.", "During a call, tap the <b>Record</b> button on the call screen", "Both people hear a short notice that the call is being recorded. Tap the button again, or hang up, to stop", "Open the <b>Notes</b> app, find the call in the <b>Call Recordings</b> folder, tap <b>Share</b>, then <b>Save to Files</b>", "Open Iyampal and tap <b>Add a recording</b>, then pick that file"],
  other: ["Open the <b>Phone</b> app", "Open its <b>Settings</b> (usually <b>⋮</b> at the top)", "Look for <b>Call recording</b> or <b>Record calls</b>", "Turn on automatic recording for all calls"],
};
function brandKey(b) {
  b = (b || "").toLowerCase();
  if (b.includes("samsung")) return "samsung";
  if (/xiaomi|redmi|poco/.test(b)) return "xiaomi";
  if (/oppo|realme|oneplus/.test(b)) return "oppo";
  if (/vivo|iqoo/.test(b)) return "vivo";
  if (/google/.test(b)) return "google";
  if (/iphone|ipad/.test(b)) return "iphone";
  return "other";
}

function renderSetup(step) {
  if (cfg && cfg.web && step !== 0 && step !== 2) return renderHome();  // browser version: only the welcome and the call-recording help
  const total = 6;
  const dots = `<div class="steps">${Array.from({ length: total }, (_, i) => `<i class="${i <= step ? "on" : ""}"></i>`).join("")}</div>`;
  const head = (title, sub) => `<div style="text-align:center">${orb(80, step === 5 ? "success" : "idle", "setOrb")}</div>${dots}<h2 style="text-align:center">${title}</h2><p class="muted" style="text-align:center;line-height:1.5">${sub}</p>`;
  let body = "";
  if (step === 0) {
    body = `${head("Welcome, " + esc((user && user.name || "").split(" ")[0]), "Iyampal listens to your phone calls for you: it writes what was said, finds the ideas, decisions and tasks, makes your files and prepares a WhatsApp message.")}
      <div class="glass pad stack"><div class="item">🔒 Your calls are private to your account.</div><div class="item">🎙️ Iyampal only reads the recordings your phone's own call recorder saves. It never listens in live.</div><div class="item">📁 You choose where your Excel, Word and PowerPoint files are kept.</div></div>
      <div class="notice">Please tell the people you speak with that calls may be recorded. Many places require their consent.</div>
      <button class="btn primary" id="next">Let's set it up</button>`;
  } else if (step === 1) {
    body = `${head("Allow what Iyampal needs", "Android will ask you for each one. You can change them later in Settings.")}
      <div class="glass pad" id="permList"></div>
      <button class="btn primary" id="allow">Allow permissions</button><button class="btn ghost" id="next">Continue</button>`;
  } else if (step === 2) {
    const k = brandKey(cfg.brand);
    body = `${head("Turn on call recording", cfg.web ? "Iyampal cannot switch recording on for you: only your phone's Phone app can. On an iPhone you record each call yourself, then add the recording to Iyampal." : "Your phone records the call. Iyampal then picks the recording up by itself. Android only lets the Phone app switch this on, so it takes one minute, once.")}
      <div class="glass pad"><b>Steps on your ${esc(cfg.brand || "phone")}</b><ol class="how">${BRANDS[k].map((s) => `<li>${s}</li>`).join("")}</ol></div>
      ${cfg.web ? "" : `<button class="btn" id="openRec">Open my phone's call settings</button>`}
      <div class="notice">No call recorder on your phone? Put important calls on <b>speakerphone</b> and Iyampal can add the recording from the Calls screen. The sound is not as clear.</div>
      <button class="btn primary" id="next">I turned it on</button><button class="btn ghost" id="skip">Skip for now</button>`;
  } else if (step === 3) {
    const hint = { samsung: "Call", xiaomi: "MIUI / sound_recorder / call_rec", oppo: "Music / Recordings / Call Recordings", vivo: "Record / Call", google: "Recordings", other: "Recordings" }[brandKey(cfg.brand)];
    body = `${head("Where does your phone save call recordings?", "Every phone keeps them in its own folder. Pick that folder and Iyampal looks at it every few seconds, so each new call is sent for notes as soon as it ends.")}
      <div class="glass pad stack"><div id="recName" class="muted">${cfg.recFolder ? "Folder: <b>" + esc(cfg.recFolder) + "</b>" : "No folder chosen yet."}</div>
        <button class="btn" id="pickRec">Choose the call recordings folder</button></div>
      <div class="notice">On a ${esc(cfg.brand || "phone")} it is usually <b>${esc(hint)}</b>. Not sure? Open your file manager, go to Audio, tap a call recording and look at its folder. Choose that folder, then tap <b>Use this folder</b>.</div>
      <button class="btn primary" id="next">${cfg.recFolder ? "Continue" : "Skip for now"}</button>`;
  } else if (step === 4) {
    body = `${head("Where should your files go?", "Pick a folder in Google Drive, OneDrive, Dropbox or on your phone. Use the account you want. Iyampal puts every call's Excel, Word and PowerPoint there.")}
      <div class="glass pad stack"><div id="folderName" class="muted">${cfg.folder ? "Folder: <b>" + esc(cfg.folder) + "</b>" : "No folder chosen yet. Files go to Downloads/DTEK."}</div>
        <button class="btn" id="pick">Choose a folder or account</button></div>
      <button class="btn primary" id="next">Continue</button>`;
  } else {
    body = `${head("Keep Iyampal running", "Phones stop apps in the background to save battery. If Iyampal is stopped, new calls are not picked up by themselves. Do these 2 things once.")}
      <div class="glass pad stack">
        <div><b>1. Auto-launch</b><div class="faint">Turn the switch ON for Iyampal, so the phone starts it again if it was closed.</div></div><button class="btn" id="auto">Open auto-launch settings</button>
        <div><b>2. Lock Iyampal in recent apps</b><div class="faint">Open the recent-apps screen, press and hold the Iyampal card (or tap its icon), and choose Lock. Then clearing apps will not close Iyampal.</div></div>
      </div>
      <button class="btn green" id="finish">Start taking my call notes</button>`;
  }
  app.innerHTML = `<section class="screen setup">${body}</section>`;
  const next = $("#next");
  if (next) next.onclick = () => (cfg.web ? (step === 0 ? renderSetup(2) : renderHome()) : renderSetup(step + 1));
  if (step === 1) {
    const draw = (p) => {
      const rows = [["audio", "Audio files", "to find your call recordings"], ["callLog", "Call log", "to know who each call was with"], ["notifications", "Notifications", "to tell you when notes are ready"]];
      $("#permList").innerHTML = rows.map(([k, t, why]) => `<div class="perm"><span class="dot ${p[k] ? "yes" : "no"}">${p[k] ? "✓" : "!"}</span><div><b>${t}</b><div class="faint">${why}</div></div></div>`).join("");
    };
    native("perms").then(draw);
    $("#allow").onclick = async () => { $("#allow").disabled = true; draw(await native("requestPerms")); $("#allow").disabled = false; };
  }
  if (step === 2) {
    if ($("#openRec")) $("#openRec").onclick = () => native("openRecorderSettings");
    $("#skip").onclick = () => (cfg.web ? renderHome() : renderSetup(3));
  }
  if (step === 3) {
    $("#pickRec").onclick = async () => {
      try { const r = await native("pickRecFolder"); cfg.recFolder = r.folder; $("#recName").innerHTML = r.folder ? "Folder: <b>" + esc(r.folder) + "</b>" : "No folder chosen yet."; $("#next").textContent = r.folder ? "Continue" : "Skip for now"; } catch (e) { toast(e.message); }
    };
  }
  if (step === 5) {
    $("#auto").onclick = () => native("openAutoStart").catch((e) => toast(e.message));
    $("#finish").onclick = async () => {
      $("#finish").disabled = true;
      try { await native("setWatching", { on: true }); cfg.watching = true; } catch (e) { toast("Could not switch on call notes: " + e.message); $("#finish").disabled = false; return; }
      renderHome();
    };
  }
  if (step === 4) {
    $("#pick").onclick = async () => { const r = await native("pickFolder"); cfg.folder = r.folder; $("#folderName").innerHTML = r.folder ? "Folder: <b>" + esc(r.folder) + "</b>" : "No folder chosen."; };
  }
}

// ---------- home ----------
// the side bar: each screen is named for what it does
const TABS = [["calls", "Call Notes", "Phone calls and WhatsApp audio, written up"], ["files", "Documents", "Excel, Word and PowerPoint"], ["orders", "Waiter Orders", "Voice orders, tables and bills"],
  ["people", "Connections", "Chat and share with people"], ["chat", "Assistant", "Ask anything, search the web"], ["settings", "Settings", "Account, WhatsApp, updates"], ["admin", "Admin", "Users, downloads and usage"]];
const tabName = (k) => (TABS.find((x) => x[0] === k) || [0, ""])[1];
function drawer(open) {
  const d = $("#drawer");
  if (d) d.classList.toggle("open", open);
}
function renderHome() {
  setTimeout(() => { if (window.askWhatsApp) askWhatsApp(); }, 1200);  // once after each sign-in: offer to pick up WhatsApp voice messages automatically
  const items = TABS.filter(([k]) => !(cfg.web && (k === "people" || k === "orders")) && (k !== "admin" || (user && user.is_admin)));
  app.innerHTML = `<section class="screen">
    <div class="top"><button class="burger" id="burger" aria-label="Menu"><i></i><i></i><i></i></button><div class="grow"><b id="tabTitle"></b><div class="faint" id="subline"></div></div><span class="pill" id="watchPill"></span></div>
    <div class="content" id="content"></div>
    <div class="drawer" id="drawer"><div class="scrim" id="scrim"></div>
      <aside class="side"><div class="sidehead"><div class="mini">${orb(44, "idle", "miniOrb")}</div><div class="grow"><b>Hi ${esc((user && user.name || "").split(" ")[0])}</b><div class="faint">Iyampal</div></div></div>
        <nav class="sidenav">${items.map(([k, t, d]) => `<button data-t="${k}">${ICON[k]}<span class="lbl"><b>${t}</b><small>${d}</small></span></button>`).join("")}</nav></aside></div></section>`;
  app.querySelectorAll(".sidenav button").forEach((b) => (b.onclick = () => { drawer(false); if (b.dataset.t !== tab || !$("#content").firstChild) showTab(b.dataset.t); }));
  $("#burger").onclick = () => drawer(true);
  $("#scrim").onclick = () => drawer(false);
  updatePill();
  if (window.__updAvail) updBanner(window.__updAvail);
  api("GET", "/api/app/me").then(async (u) => { user = u; addAdminTab(); const c = await applyCountry(u.country); window.__countryName = c ? c.name : ""; if (!u.country) setTimeout(() => { if (!document.querySelector(".sheet")) countrySheet(true); }, 600); }).catch(() => {});
  $("#watchPill").onclick = async () => { if (!cfg.watching) { try { await native("setWatching", { on: true }); cfg.watching = true; updatePill(); toast("Call notes are on."); } catch (e) { toast(e.message); } } };
  showTab(tab);
}
function updatePill() {
  const p = $("#watchPill");
  if (!p) return;
  p.className = "pill " + (cfg.watching ? "live" : "off");
  p.textContent = cfg.web ? "Web version" : cfg.watching ? "● Listening for calls" : "Notes are off";
}
function showTab(t) {
  tab = t;
  app.querySelectorAll(".sidenav button").forEach((b) => b.classList.toggle("on", b.dataset.t === t));
  const tt = $("#tabTitle"); if (tt) tt.textContent = tabName(t);
  const sl = $("#subline"); if (sl) sl.textContent = "";
  clearInterval(pollTimer);
  ({ calls: renderCalls, files: renderFiles, orders: renderOrders, people: renderPeople, chat: renderChat, settings: renderSettings, admin: renderAdmin })[t]();
}

// ----- calls -----
// File name for a call's Word and PowerPoint: date, time, who, title (the Excel is one fixed file, so it ignores this)
const durText = (n) => { n = Math.round(Number(n) || 0); if (n <= 0) return ""; if (n < 60) return n + " s"; if (n < 3600) return Math.floor(n / 60) + " min" + (n % 60 ? " " + String(n % 60).padStart(2, "0") + " s" : ""); return Math.floor(n / 3600) + " h " + String(Math.floor((n % 3600) / 60)).padStart(2, "0") + " min"; };
const clarityChip = (c) => { const k = c && c.level; if (k !== "partly" && k !== "noisy") return ""; return `<span class="chip ${k === "noisy" ? "red" : "amber"}" style="margin-left:6px">${k === "noisy" ? "Very noisy" : "Partly clear"}${c.percent != null ? " · " + c.percent + "%" : ""}</span>`; };
const fileBase = (x) => { const d = new Date(x.started_at), p = (n) => String(n).padStart(2, "0"); const t = isNaN(d) ? (x.started_at || "").slice(0, 10) : `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}${p(d.getMinutes())}`; return `${t} ${x.contact_name || x.phone || "Call"} - ${x.title || "Call"}`; };
const when = (iso) => { try { return new Date(iso).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }); } catch (e) { return iso || ""; } };
async function renderCalls() {
  const c = $("#content");
  c.innerHTML = `<div class="row" style="margin:6px 0 12px;flex-wrap:wrap"><button class="btn small" id="sync">Check now</button><button class="btn small ghost" id="proClients">Clients</button><button class="btn small ghost" id="proWeekly">Weekly</button><button class="btn small ghost" id="manual">Add a recording</button><button class="btn small ghost" id="clearFailed" style="display:none;color:#DC2626">Clear failed</button></div>
    <input class="input" id="callSearch" type="search" placeholder="Search calls: a name, number or word" autocomplete="off" style="margin-bottom:14px" value="${esc(window.__q || "")}" /><div id="followups"></div><div id="callList"></div>`;
  let qTimer; $("#callSearch").oninput = (e) => { window.__q = e.target.value.trim().toLowerCase(); clearTimeout(qTimer); qTimer = setTimeout(loadCalls, 200); };
  $("#proClients").onclick = () => window.clientsSheet && clientsSheet();
  $("#proWeekly").onclick = () => window.weeklySheet && weeklySheet();
  if (cfg.web) $("#sync").style.display = "none";  // a browser cannot look for recordings by itself
  $("#clearFailed").onclick = async () => {
    const bad = calls.filter((x) => x.status === "failed");
    if (!bad.length || !confirm("Remove " + bad.length + " failed call" + (bad.length === 1 ? "" : "s") + " from your list?")) return;
    for (const b of bad) { try { await api("DELETE", "/api/app/calls/" + b.id); } catch (e) { /* already gone */ } }
    loadCalls();
  };
  $("#sync").onclick = async () => { $("#sync").disabled = true; try { const r = await native("syncNow"); toast(r.message); } catch (e) { toast(e.message); } $("#sync").disabled = false; loadCalls(); };
  $("#manual").onclick = async () => {
    if (cfg.web) { try { const r = await native("pickRecording", {}); if (r.id) { toast("Sent. Your notes will be ready in a minute."); loadCalls(); } } catch (e) { toast(e.message); } return; }
    try {
      const picked = await native("pickRecordings", {});
      const files = picked.files || [];
      if (!files.length) return;
      let ok = 0;
      for (let i = 0; i < files.length; i++) {
        toast("Uploading " + (i + 1) + " of " + files.length + "…");
        try { const r = await native("uploadPicked", { uri: files[i].uri, name: files[i].name }); if (r.id) { ok++; loadCalls(); } else toast("Could not send " + files[i].name + " now. The app will try again by itself."); } catch (e) { toast(e.message); }
      }
      toast(ok === files.length ? "Sent " + ok + (ok === 1 ? " recording" : " recordings") + ". Your notes are being made." : "Sent " + ok + " of " + files.length + ". The rest will be sent by themselves.");
      loadCalls();
    } catch (e) { toast(e.message); }
  };
  if (!calls.length) { try { calls = JSON.parse(localStorage.getItem("callsCache") || "[]"); } catch (e) { calls = []; } if (calls.length) { window.__callsSig = ""; drawCalls(); } }  // the last list shows at once; the fresh one replaces it when the server answers
  await loadCalls();
  loadFollowups();
  let pollN = 0; pollTimer = setInterval(() => { if (!document.hidden && !sheetOpen && tab === "calls") { loadCalls(); if (++pollN % 3 === 0) loadFollowups(); } }, 6000);  // new calls and WhatsApp voice messages show up on their own
}
// the promises still open, from every call: what to remember today
async function loadFollowups() {
  const box = $("#followups");
  if (!box) return;
  let list = [];
  try { list = await api("GET", "/api/app/pro/followups"); } catch (e) { return; }
  const sig = JSON.stringify(list) + (window.__fuAll ? "|all" : "");
  if (sig === window.__fuSig) return;
  window.__fuSig = sig;
  if (!list.length) { box.innerHTML = ""; return; }
  const today = new Date().toISOString().slice(0, 10);
  box.innerHTML = `<div class="glass pad fu"><b>To remember</b><small class="faint" style="display:block;margin:2px 0 6px">What you promised or must do, from your calls</small>
    ${(window.__fuAll ? list : list.slice(0, 6)).map((f) => `<div class="fuRow"><button class="fuTick" data-c="${f.call_id}" data-n="${f.n}" aria-label="Done"></button><div class="t"><span>${esc(f.what)}</span><small>${esc(f.name)}${f.due ? " · " + (f.overdue ? '<b class="late">overdue ' : "<b>") + (f.due === today ? "today" : esc(f.due)) + "</b>" : ""}</small></div></div>`).join("")}
    ${list.length > 6 ? `<button class="fuMore" type="button" style="background:none;border:0;padding:6px 0 0;color:#0a84ff;font-size:13px">${window.__fuAll ? "Show less" : "Show " + (list.length - 6) + " more"}</button>` : ""}</div>`;
  const more = box.querySelector(".fuMore");
  if (more) more.onclick = () => { window.__fuAll = !window.__fuAll; window.__fuSig = ""; loadFollowups(); };
  box.querySelectorAll(".fuTick").forEach((b) => (b.onclick = async () => {
    b.classList.add("done");
    try { await api("PUT", `/api/app/pro/calls/${b.dataset.c}/promises/${b.dataset.n}`, { done: true }); } catch (e) { toast(e.message); b.classList.remove("done"); return; }
    window.__fuSig = ""; loadFollowups();
  }));
}
async function loadCalls() {
  try { calls = await api("GET", "/api/app/calls"); if (window.proOnCalls) proOnCalls(calls); } catch (e) { const l = $("#callList"); if (l && !calls.length) l.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  try { localStorage.setItem("callsCache", JSON.stringify(calls.slice(0, 40))); } catch (e) { /* storage full: skip */ }
  drawCalls();
}
function drawCalls() {
  const l = $("#callList");
  if (!l) return;
  const cf = $("#clearFailed"); if (cf) cf.style.display = calls.some((x) => x.status === "failed") ? "" : "none";
  const q = window.__q || "";
  const shown = q ? calls.filter((x) => [x.title, x.summary, x.contact_name, x.phone].some((v) => (v || "").toLowerCase().includes(q))) : calls;
  const sig = q + JSON.stringify(calls.map((x) => [x.id, x.status, x.stage, x.title, x.contact_name, x.phone, x.promises_open, x.quote_status, x.started_at, x.duration, x.clarity && x.clarity.level]));
  if (sig === window.__callsSig && l.childElementCount) return;  // nothing changed since the last look: do not redraw the list (saves battery and avoids flicker)
  window.__callsSig = sig;
  const sub = $("#subline");
  if (sub) sub.textContent = calls.length ? calls.length + " call" + (calls.length === 1 ? "" : "s") + " noted" : "Ready for your first call";
  if (calls.length && !shown.length) { l.innerHTML = `<div class="glass empty"><p><b>No call matches “${esc(q)}”.</b></p><p>Try a name, a number or a word from the summary.</p></div>`; return; }
  if (!calls.length) { l.innerHTML = `<div class="glass empty">${orb(72, "idle")}<p style="margin-top:12px"><b>No calls yet.</b></p><p>${cfg.web ? "Tap <b>Add a recording</b> and pick a call recording from your Files or Voice Memos." : "Make or take a call with call recording on. Iyampal picks the recording up as soon as it is saved,"} Your notes, files and WhatsApp message appear here a minute or two later.</p><button class="btn small" id="trouble" style="margin-top:12px">Not showing? Troubleshoot</button></div>`;
    const tb = $("#trouble"); if (tb && cfg.web) tb.remove(); else if (tb) tb.onclick = troubleshoot; return; }
  const unnamed = calls.filter((x) => x.status === "done" && !x.contact_name && !x.phone);
  l.innerHTML = (unnamed.length && !q ? `<button class="glass call needname" data-need="${unnamed[0].id}"><div class="title">${unnamed.length} message${unnamed.length === 1 ? "" : "s"} need${unnamed.length === 1 ? "s" : ""} a name</div><div class="sub">Tap to say who ${unnamed.length === 1 ? "it was" : "they were"} with. It then goes into that person's Excel.</div></button>` : "") + shown.map((c) => {
    const who = esc(c.contact_name || c.phone || "Unknown caller");
    const cnt = c.counts || {};
    const body = c.status === "processing" ? `<div class="sub"><span class="spin"></span>${esc(c.stage || "Working")}</div>`
      : c.status === "failed" ? `<div class="sub" style="color:#DC2626">${esc(c.error || "Could not be processed")}</div>`
      : `<div class="sub">${esc((c.summary || "").slice(0, 110))}</div><div class="row" style="margin-top:8px;flex-wrap:wrap"><span class="chip blue">💡 ${cnt.ideas || 0}</span><span class="chip green">✔ ${cnt.decisions || 0}</span><span class="chip amber">☑ ${cnt.actions || 0}</span></div>`;
    return `<button class="glass call" data-id="${c.id}"><div class="title">${esc(c.title || (c.status === "processing" ? (c.label ? "Notes for " + c.label : "Making your notes…") : "Phone call"))}</div><div class="faint">${who} · ${when(c.started_at)}${durText(c.duration) ? " · ⏱ " + durText(c.duration) : ""}${clarityChip(c.clarity)}</div>${body}</button>`;
  }).join("");
  l.querySelectorAll(".call[data-id]").forEach((b) => (b.onclick = () => openCall(b.dataset.id)));
  l.querySelectorAll("[data-need]").forEach((b) => (b.onclick = () => openCall(b.dataset.need)));
}

async function openCall(id) {
  let c;
  try { c = await api("GET", "/api/app/calls/" + id); } catch (e) { toast(e.message); return; }
  sheetOpen = true;
  const list = (items, fmt) => items.length ? items.map(fmt).join("") : `<div class="item faint">Nothing here.</div>`;
  const s = document.createElement("div");
  s.className = "sheet";
  const sec = c.sections || {};
  s.innerHTML = `<div class="panel"><div class="grab"></div>
    <h2>${esc(c.title || "Phone call")}</h2><p class="faint">${esc(c.contact_name || c.phone || "Unknown caller")} · ${when(c.started_at)}${durText(c.duration) ? " · ⏱ " + durText(c.duration) : ""}${clarityChip(c.clarity)}</p>
    ${c.status === "failed" ? `<p class="err">${esc(c.error)}</p>` : c.status === "processing" ? `<p class="muted"><span class="spin"></span>${esc(c.stage)}</p>` : `
    <p style="margin-top:10px;line-height:1.5;white-space:pre-line">${esc(c.summary)}</p>
    ${(!c.contact_name && !c.phone) || (c.candidate_sheet && !c.phone) ? `<div class="sec"><h3>Who was this with?</h3>
      <input class="input" id="whoName" list="whoList" placeholder="Name" value="${esc(c.contact_name || "")}" autocomplete="off" />
      <input class="input" id="whoPhone" type="tel" inputmode="tel" placeholder="Mobile number (it goes into the sheet)" autocomplete="off" style="margin-top:8px" /><datalist id="whoList">${[...new Set(calls.map((x) => x.contact_name).filter(Boolean))].map((n) => `<option value="${esc(n)}">`).join("")}</datalist>
      ${(c.suggest || []).length ? `<div class="row" style="flex-wrap:wrap;gap:6px;margin-top:10px">${c.suggest.map((p, i) => `<button class="chip blue" data-sug="${i}">${esc(p.name)}</button>`).join("")}</div><small class="faint" style="display:block;margin-top:4px">Tap a name if it is right.</small>` : ""}
      <button class="btn" id="whoSave" style="margin-top:8px">Save</button><p class="faint" style="margin-top:6px">WhatsApp does not say who a voice message was with. Saving moves it into that person's Excel.</p></div>` : ""}
    ${window.proSections ? proSections(c) : ""}
    <div class="sec"><h3>Your files</h3><div class="files">
      <button class="file x" data-k="xlsx"><b>X</b><span>Excel</span></button><button class="file w" data-k="docx"><b>W</b><span>Word</span></button><button class="file p" data-k="pptx"><b>P</b><span>PowerPoint</span></button></div>
      <p class="faint" id="fileNote" style="margin-top:6px">Tap a file to save it (Excel is one file for each person, kept up to date)${cfg.folder ? " in " + esc(cfg.folder) : " in Downloads/DTEK"} and open it.</p></div>
    <div class="sec"><h3>WhatsApp message</h3>
      <textarea class="input" id="waText" rows="5">${esc(c.whatsapp || "")}</textarea>
      <div class="tones"><button class="btn small ghost" data-tone="friendly">Friendly</button><button class="btn small ghost" data-tone="formal">Formal</button><button class="btn small ghost" data-tone="short">Short</button></div>
      <button class="btn green" id="waSend">Open WhatsApp${c.phone ? " for " + esc(c.contact_name || c.phone) : ""}</button>
      ${c.phone ? "" : `<p class="faint" style="margin-top:6px">No number was found for this call, so WhatsApp will ask who to send to.</p>`}</div>
    <div class="sec"><h3>💡 Ideas</h3>${list(sec.ideas || [], (r) => `<div class="item">${esc((r.topic || "").replace(/^(Idea|யோசனை):\s*/i, ""))}<small>${esc(r.summary)}</small></div>`)}</div>
    <div class="sec"><h3>✔ Decisions</h3>${list(sec.decisions || [], (r) => `<div class="item">${esc(r.decision || r.summary)}<small>${esc(r.topic)}</small></div>`)}</div>
    <div class="sec"><h3>☑ Action items</h3>${list(sec.actions || [], (r) => `<div class="item">${esc(r.next_action || r.topic)}<small>${esc([r.owner, r.due_date, r.priority].filter(Boolean).join(" · "))}</small></div>`)}</div>
    <div class="sec"><h3>Important points</h3>${list(sec.points || [], (r) => `<div class="item">${esc(r.topic)}<small>${esc(r.summary)}</small></div>`)}</div>
    <div class="sec"><button class="btn ghost" id="del" style="color:#DC2626">Delete this call</button></div>`}
    </div>`;
  document.body.appendChild(s);
  const close = () => { s.remove(); sheetOpen = false; };
  s.onclick = (e) => { if (e.target === s) close(); };
  s.__close = close;
  if (c.status !== "done") return;
  if (window.proBind) proBind(s, c, id, close);
  s.querySelectorAll("[data-sug]").forEach((b) => (b.onclick = async () => {
    const p = c.suggest[Number(b.dataset.sug)];
    b.disabled = true;
    try { await api("POST", `/api/app/calls/${id}/contact`, { contact_name: p.name, phone: p.phone || "" }); toast("Saved. It is now in " + p.name + "'s Excel."); close(); loadCalls(); openCall(id); } catch (e) { toast(e.message); b.disabled = false; }
  }));
  if ($("#whoSave", s)) $("#whoSave", s).onclick = async () => {
    const name = $("#whoName", s).value.trim(), phone = ($("#whoPhone", s) ? $("#whoPhone", s).value : "").replace(/[^\d+]/g, "");
    if (!name && !phone) { toast("Type a name or a mobile number."); return; }
    if (phone && phone.replace(/\D/g, "").length < 10) { toast("The mobile number needs 10 digits."); return; }
    try { await api("POST", `/api/app/calls/${id}/contact`, { contact_name: name || phone, phone }); toast(phone && c.candidate_sheet ? "Saved. Now tap Send to sheet." : "Saved. It is now in " + (name || phone) + "'s Excel."); close(); loadCalls(); openCall(id); } catch (e) { toast(e.message); }
  };
  s.querySelectorAll(".file").forEach((b) => (b.onclick = async () => {
    b.style.opacity = ".5";
    try {
      const r = await native("saveFile", { callId: id, kind: b.dataset.k, name: fileBase(c), who: c.contact_name || c.phone || "" });
      $("#fileNote", s).innerHTML = "Saved in <b>" + esc(r.where) + "</b>.";
      await native("openFile", { uri: r.uri, mime: r.mime }).catch(() => {});
    } catch (e) { toast(e.message); }
    b.style.opacity = "";
  }));
  s.querySelectorAll("[data-tone]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try { const r = await api("POST", "/api/app/calls/" + id + "/whatsapp", { tone: b.dataset.tone }); $("#waText", s).value = r.text; c.whatsappLink = r.link; } catch (e) { toast(e.message); }
    b.disabled = false;
  }));
  $("#waSend", s).onclick = () => native("whatsapp", { link: (c.whatsappLink || "https://wa.me/").split("?text=")[0] + "?text=" + encodeURIComponent($("#waText", s).value) });
  $("#del", s).onclick = async () => { if (!confirm("Delete this call and its files from your account?")) return; try { await api("DELETE", "/api/app/calls/" + id); close(); loadCalls(); } catch (e) { toast(e.message); } };
}

// ----- files -----
async function fileAction(callId, kind, name, share) {
  const r = await native("saveFile", { callId, kind, name, who: name });
  await native(share ? "shareFile" : "openFile", { uri: r.uri, mime: r.mime });
  return r;
}
async function renderFiles() {
  const c = $("#content");
  c.style.cssText = "";
  c.innerHTML = `<div class="glass pad" style="margin:6px 0 12px"><div class="setrow"><div class="t"><b>Your files are kept in</b><small>${cfg.folder ? esc(cfg.folder) + " / DTEK" : "Downloads / DTEK on this phone"}</small></div><button class="btn small" id="openFolder">Open folder</button></div></div><div id="fileList"></div>`;
  $("#openFolder").onclick = () => native("openFolder").catch((e) => toast(e.message));
  let list;
  try { list = (await api("GET", "/api/app/calls")).filter((x) => x.status === "done"); } catch (e) { $("#fileList").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  if (!list.length) { $("#fileList").innerHTML = `<div class="glass empty"><p><b>No files yet.</b></p><p>After a call is noted, its Excel, Word and PowerPoint files are listed here.</p></div>`; return; }
  const KINDS = [["xlsx", "Excel", "x", "X", "Every call with this person, in one sheet"], ["docx", "Word", "w", "W", "The notes as a document"], ["pptx", "PowerPoint", "p", "P", "The notes as slides"]];
  $("#fileList").innerHTML = list.map((x) => `<div class="glass pad doc"><div class="title">${esc(x.title || "Phone call")}</div><div class="faint">${esc(x.contact_name || x.phone || "Unknown caller")} · ${when(x.started_at)}</div>
    ${KINDS.map(([k, t, cl, L, d]) => `<div class="frow"><div class="fbadge ${cl}">${L}</div><div class="fmeta"><b>${t}</b><small>${d}</small></div>
      <div class="fact"><button class="btn small primary" data-a="share" data-id="${x.id}" data-k="${k}" data-n="${esc(fileBase(x))}">Share</button><button class="btn small" data-a="open" data-id="${x.id}" data-k="${k}" data-n="${esc(fileBase(x))}">Open</button></div></div>`).join("")}</div>`).join("");
  $("#fileList").querySelectorAll("button[data-a]").forEach((b) => (b.onclick = async () => {
    const label = b.textContent;
    b.disabled = true; b.textContent = "…";
    try { const r = await fileAction(b.dataset.id, b.dataset.k, b.dataset.n, b.dataset.a === "share"); if (b.dataset.a === "open") toast("Saved in " + r.where); } catch (e) { toast(e.message); }
    b.disabled = false; b.textContent = label;
  }));
}

// ----- chat -----
let chat = [];
const chatKey = () => "chat:" + (user ? user.id : "x");
function renderChat() {
  try { chat = JSON.parse(localStorage.getItem(chatKey()) || "[]"); } catch (e) { chat = []; }
  const c = $("#content");
  c.style.cssText = "padding:0;display:flex;flex-direction:column";
  c.innerHTML = `<div class="chat">${cfg.web ? "" : '<div class="glass pad hf" id="hf"></div>'}<div class="msgs" id="msgs"></div><div class="suggest" id="sugg"></div>
    <form class="composer" id="chatForm"><textarea class="input" id="chatIn" rows="1" placeholder="Ask anything, search the web, or ask about your calls"></textarea><button class="send" aria-label="Send">${ICON.send}</button></form></div>`;
  const draw = () => {
    const m = $("#msgs");
    if (!m) return;
    m.innerHTML = chat.length ? chat.map((x) => `<div class="bubble ${x.role === "user" ? "me" : "ai"}">${fmt(x.text)}</div>`).join("") : `<div class="empty">${orb(76, "idle")}<p style="margin-top:12px"><b>Ask me anything.</b></p><p>I can search the web, and I remember what was said in your calls.</p></div>`;
    m.scrollTop = m.scrollHeight;
    $("#sugg").innerHTML = chat.length ? "" : ["What did I agree on my last call?", "What are my open tasks?", "Search the latest tech news"].map((s) => `<button class="chip" type="button">${esc(s)}</button>`).join("");
    $("#sugg").querySelectorAll(".chip").forEach((b) => (b.onclick = () => { $("#chatIn").value = b.textContent; $("#chatForm").requestSubmit(); }));
  };
  const fmt = (t) => esc(t).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(https?:\/\/[^\s<)]+)/g, '<a href="$1" data-ext="$1">$1</a>');
  draw();
  // hands-free: "Hi Talkwise", then talk. The phone listens even when it is locked and answers aloud; what was said shows here too.
  let lastVoice = 0;
  const drawHf = async () => {
    const box = $("#hf");
    if (!box) return;
    let st; try { st = await native("assistState"); } catch (e) { return; }
    const sig = JSON.stringify(st);
    if (sig === box.__sig) return;
    box.__sig = sig;
    box.innerHTML = `<div class="shift"><div class="t"><b>${st.on ? '<span class="pulse"></span>Hands-free is on' : "Hands-free"}</b>
      <small>${st.on ? "Say <b>Hi Talkwise</b> and ask anything, even with the phone locked. It answers aloud." : "Turn on, then say <b>Hi Talkwise</b>. Works with the phone locked in your pocket."}</small>
      ${st.on ? `<small>${st.wake === "ready" ? "✔ “Hi Talkwise” is recognised on this phone: nothing is sent until you say it." : st.wake === "downloading" ? "Getting the “Hi Talkwise” listener (about 40 MB, once)…" : st.wake === "failed" ? "The on-device listener could not be downloaded (needs internet once). The server listens instead." : ""}</small>` : ""}
      ${st.on && st.last ? `<small style="white-space:pre-line;margin-top:8px">${esc(st.last)}</small>` : ""}
      ${st.on && !st.tamil ? `<small class="warn">This phone has no Tamil voice, so Iyampal answers in English.</small><button class="btn small" id="hfTts" style="margin-top:8px">Install the Tamil voice</button>` : ""}
      <small style="margin-top:6px">Stops by itself when the battery is low or after 10 hours.</small></div><button class="switch ${st.on ? "on" : ""}" id="hfSw" aria-label="Hands-free"></button></div>`;
    if ($("#hfTts", box)) $("#hfTts", box).onclick = () => native("ttsSetup").catch((e) => toast(e.message));
    $("#hfSw", box).onclick = async () => {
      try {
        if (!st.on) {
          if (st.shift) { toast("Waiter mode is using the microphone. End the shift first."); return; }
          const p = await native("restPerms"); if (!p.mic) { toast("The microphone must be allowed."); return; }
          await native("assistStart"); toast("Say “Hi Talkwise”.");
        } else { await native("assistStop"); toast("Hands-free is off."); }
      } catch (e) { toast(e.message); }
      box.__sig = ""; drawHf();
    };
  };
  const pullVoice = async () => {
    if (document.hidden || tab !== "chat") return;
    drawHf();
    try {
      const turns = await api("GET", "/api/app/assistant/turns?after=" + lastVoice);
      if (!turns.length) return;
      for (const t of turns) { lastVoice = Math.max(lastVoice, t.id); chat.push({ role: t.role === "assistant" ? "assistant" : "user", text: t.text }); }
      try { localStorage.setItem(chatKey(), JSON.stringify(chat.slice(-60))); } catch (e2) { /* storage full */ }
      draw();
    } catch (e) { /* the next look tries again */ }
  };
  if (!cfg.web) { api("GET", "/api/app/assistant/turns?after=0").then((t) => { lastVoice = t.reduce((m, x) => Math.max(m, x.id), 0); pullVoice(); }).catch(() => pullVoice()); pollTimer = setInterval(pullVoice, 2500); }
  $("#msgs").addEventListener("click", (e) => { const a = e.target.closest("a[data-ext]"); if (a) { e.preventDefault(); native("openUrl", { url: a.dataset.ext }); } });
  $("#chatIn").addEventListener("focus", () => setTimeout(() => { const f = $("#chatForm"); if (f) f.scrollIntoView({ block: "end" }); }, 350));  // keep the box in view when the keyboard opens
  $("#chatIn").addEventListener("input", (e) => { e.target.style.height = "auto"; e.target.style.height = Math.min(120, e.target.scrollHeight) + "px"; });
  $("#chatForm").onsubmit = async (e) => {
    e.preventDefault();
    const input = $("#chatIn"), text = input.value.trim();
    if (!text) return;
    input.value = ""; input.style.height = "auto";
    const history = chat.slice(-8).map((x) => ({ role: x.role, text: x.text }));
    chat.push({ role: "user", text });
    draw();
    const m = $("#msgs"); m.insertAdjacentHTML("beforeend", `<div class="bubble ai typing" id="typing"><i></i><i></i><i></i></div>`); m.scrollTop = m.scrollHeight;
    setOrb("miniOrb", "thinking");
    try {
      const r = await api("POST", "/api/app/chat", { message: text, history });
      chat.push({ role: "assistant", text: r.answer || "…" }); setOrb("miniOrb", "success");
    } catch (err) { chat.push({ role: "assistant", text: "Sorry: " + err.message }); setOrb("miniOrb", "error"); }
    setTimeout(() => setOrb("miniOrb", "idle"), 1400);
    try { localStorage.setItem(chatKey(), JSON.stringify(chat.slice(-60))); } catch (e2) { /* storage full */ }
    if (tab === "chat") draw();
  };
}

// ----- settings -----
function renderWebSettings() {
  const c = $("#content");
  c.style.cssText = "";
  c.innerHTML = `<div class="glass pad" style="margin-bottom:12px"><div class="setrow"><div class="t"><b>${esc(user && user.name)}</b><small>${esc(user && user.email)}</small></div><button class="btn small ghost" id="out">Sign out</button></div></div>
    <div class="glass pad" style="margin-bottom:12px"><b>About the web version</b>
      <p class="faint" style="margin:8px 0;line-height:1.5">A browser cannot see your phone's call recordings, so add each call yourself: tap <b>Add a recording</b> on the Calls tab and pick the file (Files, or Voice Memos). Everything else works the same: notes, Excel, Word, PowerPoint, the WhatsApp message and the chat. Your account is the same as in the Android app.</p>
      <button class="btn" id="recHelp" style="margin:6px 0">How to record my calls</button>
      <button class="btn" id="webBiz" style="margin:6px 0">Business and integrations</button>
      <button class="btn" id="webPrivacy" style="margin:6px 0">Privacy and your data</button>
      <button class="btn" id="ctBtn" style="margin:6px 0">Country and recording advice</button>
      <button class="btn ghost" id="delAcct" style="margin:6px 0;color:#DC2626">Delete my account</button>
      <p class="faint" style="margin:8px 0;line-height:1.5"><b>On an iPhone:</b> tap the Share button in Safari, then <b>Add to Home Screen</b>, so it opens like an app.</p></div>
    <p class="faint" style="text-align:center;margin:14px 0">Iyampal web · Only the recordings you add are used. Nothing is sent without your account.</p>`;
  $("#out").onclick = () => signOut(false);
  $("#recHelp").onclick = () => renderSetup(2);
  $("#webBiz").onclick = () => window.businessSheet && businessSheet();
  $("#webPrivacy").onclick = () => window.privacySheet && privacySheet();
  if ($("#ctBtn")) $("#ctBtn").onclick = () => countrySheet(false);
  $("#delAcct").onclick = deleteAccountSheet;
}
async function renderSettings() {
  if (cfg.web) return renderWebSettings();
  const c = $("#content");
  c.style.cssText = "";
  const p = await native("perms");
  c.innerHTML = `<div class="glass pad" style="margin-bottom:12px"><div class="setrow"><div class="t"><b>${esc(user && user.name)}</b><small>${esc(user && user.email)}</small></div><button class="btn small ghost" id="out">Sign out</button></div></div>
    <div class="glass pad" style="margin-bottom:12px">
      <div class="setrow"><div class="t"><b>Take notes of my calls</b><small>Iyampal picks up each call recording and makes your notes.</small></div><button class="switch ${cfg.watching ? "on" : ""}" id="tWatch" aria-label="Take notes of my calls"></button></div>
      <div class="setrow"><div class="t"><b>Save files automatically</b><small>Excel, Word and PowerPoint go to your folder when notes are ready.</small></div><button class="switch ${cfg.autoSave ? "on" : ""}" id="tAuto" aria-label="Save files automatically"></button></div>
      <div class="setrow"><div class="t"><b>Where my files go</b><small id="fol">${cfg.folder ? esc(cfg.folder) : "Downloads/DTEK"}</small></div><button class="btn small" id="pick">Change</button></div>
      <div class="setrow"><div class="t"><b>Call recordings folder</b><small id="recf">${cfg.recFolder ? esc(cfg.recFolder) : "Not chosen (Iyampal also looks for call recordings on its own)"}</small></div><button class="btn small" id="pickRec2">Change</button></div>
      <div class="setrow"><div class="t"><b>WhatsApp voice messages: automatic</b><small id="waAutoT">Checking…</small></div><button class="btn small" id="waAutoB">Allow</button></div>
      <div class="setrow"><div class="t"><b>WhatsApp voice messages: who they are from</b><small id="waNameT">Checking…</small></div><button class="btn small" id="waNameB">Allow</button></div>
      <div class="setrow"><div class="t"><b>WhatsApp voice messages you send</b><small id="waChatT">Checking…</small></div><button class="btn small" id="waChatB">Allow</button></div>
      <div class="setrow"><div class="t"><b>WhatsApp voice messages: choose the folder yourself</b><small id="waf">${cfg.waFolder ? "Folder: " + esc(cfg.waFolder) + " · new voice messages (sent and received) get notes" : "Not set. Tap Choose, open Android › media › com.whatsapp › WhatsApp › Media › WhatsApp Voice Notes, then Use this folder."}</small></div><button class="btn small" id="pickWa">Choose</button></div>
      <div class="setrow"><div class="t"><b>Pick up recordings instantly</b><small>Reacts the moment a recording is saved and checks every 3 seconds. Shows a small notification and uses a little more battery.</small></div><button class="switch ${cfg.recWatch ? "on" : ""}" id="tRec" aria-label="Watch the recordings folder closely"></button></div>
      <div class="setrow"><div class="t"><b>Privacy and your data</b><small>Where your data is kept, the recording notice, export and delete.</small></div><button class="btn small" id="proPrivacy">Open</button></div>
      <div class="setrow"><div class="t"><b>Country</b><small>${esc(window.__countryName || (user && user.country) || "Not chosen yet")}: money, tax, dates, phone code and recording advice.</small></div><button class="btn small" id="ctBtn">Change</button></div>
      <div class="setrow"><div class="t"><b>Delete my account</b><small>Removes your login and everything kept about you: calls, files, Excel and orders. This cannot be undone.</small></div><button class="btn small ghost" id="delAcct" style="color:#DC2626">Delete</button></div>
      <div class="setrow"><div class="t"><b>Recap when a call starts</b><small>A small card over the call screen with what is still open with that person.</small></div><button class="btn small" id="proRecap">Set up</button></div>
      <div class="setrow"><div class="t"><b>Business and integrations</b><small>Logo, profession, GST, payment link, Google Sheets, HubSpot, Zoho.</small></div><button class="btn small" id="proBiz">Open</button></div>
      <div class="setrow"><div class="t"><b>Troubleshoot</b><small>See why a call is not showing up.</small></div><button class="btn small" id="trb">Open</button></div>
      <div class="setrow"><div class="t"><b>Call recorder help</b><small>Steps to turn on your phone's automatic call recording.</small></div><button class="btn small" id="rec">Show</button></div>
    </div>
    <div class="glass pad" style="margin-bottom:12px"><b>Permissions</b>${[["audio", "Audio files"], ["callLog", "Call log"], ["notifications", "Notifications"]].map(([k, t]) => `<div class="perm"><span class="dot ${p[k] ? "yes" : "no"}">${p[k] ? "✓" : "!"}</span><div class="grow">${t}</div></div>`).join("")}
      <button class="btn" id="perm" style="margin-top:8px">Allow missing permissions</button><button class="btn" id="keep" style="margin-top:8px">Keep Iyampal running (auto-launch, lock)</button></div>
    <div class="glass pad"><div class="setrow"><div class="t"><b>Server</b><small>${esc(cfg.server)}</small></div><button class="btn small" id="srv2">Change</button></div></div>
    <div class="glass pad" style="margin-bottom:12px"><div class="setrow"><div class="t"><b>App version</b><small id="ver">Iyampal</small></div><button class="btn small" id="upd">Check for update</button></div></div>
    <p class="faint" style="text-align:center;margin:14px 0">Iyampal 1.0 · Only call recordings are read. Nothing is sent without your account.</p>`;
  $("#out").onclick = () => signOut(false);
  $("#tWatch").onclick = async (e) => { cfg.watching = !cfg.watching; await native("setWatching", { on: cfg.watching }); e.target.classList.toggle("on", cfg.watching); updatePill(); };
  $("#tAuto").onclick = async (e) => { cfg.autoSave = !cfg.autoSave; await native("setAutoSave", { on: cfg.autoSave }); e.target.classList.toggle("on", cfg.autoSave); };
  $("#pick").onclick = async () => { const r = await native("pickFolder"); cfg.folder = r.folder; $("#fol").textContent = r.folder || "Downloads/DTEK"; };
  $("#rec").onclick = () => renderSetup(2);
  $("#trb").onclick = troubleshoot;
  $("#pickRec2").onclick = async () => { try { const r = await native("pickRecFolder"); cfg.recFolder = r.folder; $("#recf").textContent = r.folder || "Not chosen"; } catch (e) { toast(e.message); } };
  const waState = async () => { try { const r = await native("waAuto"); $("#waAutoT").textContent = r.on ? "On. Every new WhatsApp voice message you send or get is picked up and gets notes." : "Off. Tap Allow, switch on 'Allow access to manage all files' for Iyampal, then come back."; $("#waAutoB").textContent = r.on ? "On" : "Allow"; $("#waAutoB").disabled = r.on; } catch (e) { $("#waAutoT").textContent = e.message; } };
  waState();
  $("#waAutoB").onclick = async () => { await native("openAllFiles"); toast("Switch it on for Iyampal, then come back."); };
  const waNameState = async () => { try { const r = await native("waNames"); $("#waNameT").textContent = r.on ? "On. A voice message you receive goes into the Excel of the name you saved in WhatsApp. Ones you send yourself ask you to choose the person." : "Off, so voice messages land in 'Unknown'. Tap Allow, switch on Iyampal under notification access, then come back. Only the chat name and time of WhatsApp voice messages are read, never the text."; $("#waNameB").textContent = r.on ? "On" : "Allow"; $("#waNameB").disabled = r.on; } catch (e) { $("#waNameT").textContent = e.message; } };
  const waChatState = async () => { try { const r = await native("waNames"); $("#waChatT").textContent = r.chat ? "On. A voice message you send goes into the Excel of the chat that is open." : "Off, so voice messages you send need you to pick the person. Tap Allow, open Installed apps (or Downloaded apps), switch on Iyampal. Iyampal reads only the name of the open WhatsApp chat."; $("#waChatB").textContent = r.chat ? "On" : "Allow"; $("#waChatB").disabled = r.chat; } catch (e) { $("#waChatT").textContent = e.message; } };
  waChatState();
  $("#waChatB").onclick = async () => { await native("openAccessibility"); toast("Switch Iyampal on, then come back."); };
  waNameState();
  $("#waNameB").onclick = async () => { await native("openNotifAccess"); toast("Switch Iyampal on, then come back."); };
  window.__resumeWa = () => { waState(); waNameState(); waChatState(); };
  $("#pickWa").onclick = async () => { try { const r = await native("pickWaFolder"); cfg.waFolder = r.folder; $("#waf").textContent = r.folder ? "Folder: " + r.folder + " · new voice messages (sent and received) get notes" : "Not set."; if (r.folder) toast("WhatsApp voice messages will get notes from now on."); } catch (e) { toast(e.message); } };
  $("#tRec").onclick = async (e) => { cfg.recWatch = !cfg.recWatch; await native("setRecWatch", { on: cfg.recWatch }); e.target.classList.toggle("on", cfg.recWatch); };
  if ($("#keep")) $("#keep").onclick = () => renderSetup(5);
  $("#proBiz").onclick = () => window.businessSheet && businessSheet();
  $("#proPrivacy").onclick = () => window.privacySheet && privacySheet();
  if ($("#ctBtn")) $("#ctBtn").onclick = () => countrySheet(false);
  $("#delAcct").onclick = deleteAccountSheet;
  $("#proRecap").onclick = () => window.recapSheet && recapSheet();
  $("#perm").onclick = async () => { await native("requestPerms"); renderSettings(); };
  $("#srv2").onclick = serverSheet;
  const showVer = (u) => { const v = $("#ver"); if (v) v.textContent = "Version " + u.current + (u.available ? " (new version " + u.versionName + " ready)" : " (newest)"); };
  if (window.__verInfo && Date.now() - window.__verAt < 5 * 60 * 1000) showVer(window.__verInfo);   // opening Settings again does not ask the server again
  else native("checkUpdate").then((u) => { if (u && u.current) { window.__verInfo = u; window.__verAt = Date.now(); } showVer(u); }).catch(() => {});
  $("#upd").onclick = () => checkUpdate(true);
}

// ----- forgot password: a code by e-mail, then a new password -----
function forgotSheet(email0) {
  const s = sheetOf(`<h2>Reset your password</h2>
    <div id="fp1"><p class="muted" style="margin:6px 0 10px;line-height:1.5">Type your e-mail. We send a 6-digit code to it.</p>
      <input class="input" id="fpMail" type="email" inputmode="email" autocomplete="email" placeholder="you@example.com" value="${esc(email0 || "")}" />
      <div class="row" style="margin-top:12px"><button class="btn primary" id="fpSend">Send the code</button></div></div>
    <div id="fp2" style="display:none"><p class="muted" style="margin:6px 0 10px;line-height:1.5">If there is an account with that e-mail, a code is on its way. It works for 15 minutes.</p>
      <input class="input" id="fpCode" inputmode="numeric" maxlength="8" autocomplete="one-time-code" placeholder="6-digit code" />
      <input class="input" id="fpPw" type="password" autocomplete="new-password" placeholder="New password (at least 8 characters)" style="margin-top:8px" />
      <div class="row" style="margin-top:12px"><button class="btn primary" id="fpSave">Change my password</button></div></div>`);
  $("#fpSend", s).onclick = async () => {
    const email = $("#fpMail", s).value.trim();
    if (!email) { toast("Type your e-mail."); return; }
    $("#fpSend", s).disabled = true;
    try { await api("POST", "/api/app/password/forgot", { email }); $("#fp1", s).style.display = "none"; $("#fp2", s).style.display = ""; }
    catch (e) { toast(e.message); $("#fpSend", s).disabled = false; }
  };
  $("#fpSave", s).onclick = async () => {
    const email = $("#fpMail", s).value.trim(), code = $("#fpCode", s).value.trim(), pw = $("#fpPw", s).value;
    if (!code || pw.length < 8) { toast("Type the code and a new password of at least 8 characters."); return; }
    $("#fpSave", s).disabled = true;
    try { await api("POST", "/api/app/password/reset", { email, code, new_password: pw }); s.__close(); toast("Password changed. Sign in with the new one."); const m = document.querySelector('#authForm [name="email"]'); if (m) m.value = email; }
    catch (e) { toast(e.message); $("#fpSave", s).disabled = false; }
  };
}

// ----- admin: for the owner of the app only (the server checks it too) -----
function addAdminTab() {
  const nav = document.querySelector(".sidenav");
  if (!nav || !user || !user.is_admin || nav.querySelector('[data-t="admin"]')) return;
  const t = TABS.find((x) => x[0] === "admin");
  nav.insertAdjacentHTML("beforeend", `<button data-t="admin">${ICON.admin}<span class="lbl"><b>${t[1]}</b><small>${t[2]}</small></span></button>`);
  const b = nav.querySelector('[data-t="admin"]');
  b.onclick = () => { drawer(false); showTab("admin"); };
}
async function renderAdmin() {
  const c = $("#content");
  c.style.cssText = "";
  c.innerHTML = `<div id="adm"><div class="empty">Loading…</div></div>`;
  let d;
  try { d = await api("GET", "/api/app/admin/stats"); } catch (e) { $("#adm").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  const card = (n, label, sub) => `<div class="stat"><b>${n}</b><span>${label}</span>${sub ? `<small class="faint" style="display:block;margin-top:2px">${sub}</small>` : ""}</div>`;
  const max = Math.max(1, ...d.series.map((x) => Math.max(x.downloads, x.signups)));
  const vers = Object.entries(d.downloads.versions).sort((a, b) => b[1] - a[1]);
  const ctry = Object.entries(d.countries).sort((a, b) => b[1] - a[1]);
  $("#adm").innerHTML = `
    <div class="glass pad"><b>People</b><div class="stats" style="flex-wrap:wrap">${card(d.users.total, "Signed up", "+" + d.users.today + " today")}${card(d.users.active_today, "Active today")}${card(d.users.active7, "Active 7 days")}${card(d.users.last30, "New in 30 days")}</div></div>
    <div class="glass pad"><b>Downloads</b><div class="stats" style="flex-wrap:wrap">${card(d.downloads.total, "Downloads", "+" + d.downloads.today + " today")}${card(d.downloads.last7, "Last 7 days")}${card(d.downloads.last30, "Last 30 days")}${card(d.downloads.updates, "App updates")}</div>
      ${vers.length ? `<div style="margin-top:12px">${vers.map(([v, n]) => `<div class="setrow" style="padding:8px 0"><div class="t"><b>Version ${esc(v)}</b></div><b>${n}</b></div>`).join("")}</div>` : ""}</div>
    <div class="glass pad"><b>Last 14 days</b><div class="bars">${d.series.map((x) => `<div class="bar" title="${x.day}: ${x.downloads} downloads, ${x.signups} sign-ups"><i style="height:${Math.round((x.downloads / max) * 100)}%"></i><i class="b2" style="height:${Math.round((x.signups / max) * 100)}%"></i><span>${x.day.slice(8)}</span></div>`).join("")}</div>
      <small class="faint"><span class="dotk"></span> downloads <span class="dotk b2"></span> sign-ups</small></div>
    <div class="glass pad"><b>Use</b><div class="stats">${card(d.calls.total, "Calls noted")}${card(ctry.length, "Countries")}</div>
      ${ctry.slice(0, 8).map(([k, n]) => `<div class="setrow" style="padding:8px 0"><div class="t"><b>${esc(k)}</b></div><b>${n}</b></div>`).join("")}</div>
    <div class="glass pad"><b>Newest people</b>${d.recent.map((r) => `<div class="setrow" style="padding:8px 0"><div class="t"><b>${esc(r.name)}</b><small>${esc(r.country || "country not chosen")}</small></div><small class="faint">${esc(r.when)}</small></div>`).join("") || '<div class="faint">Nobody yet.</div>'}</div>
    <p class="faint" style="margin:12px 4px">Only counts are kept. Downloads are counted when the app file is fetched from the install page; updates inside the app are counted separately. Play Store installs are not included.</p>`;
}

// ----- country: money, tax, date style, phone code and the call-recording guidance follow it -----
let countryList = null;
async function loadCountries() {
  if (countryList) return countryList;
  try { countryList = await api("GET", "/api/app/countries"); try { localStorage.setItem("countries", JSON.stringify(countryList)); } catch (e) { /* full */ } }
  catch (e) { try { countryList = JSON.parse(localStorage.getItem("countries") || "null"); } catch (e2) { countryList = null; } }
  return countryList;
}
async function applyCountry(code) {
  const l = await loadCountries();
  const c = l && l.countries.find((x) => x.code === code);
  window.__countryGroup = c ? c.group : "other";
  return c;
}
async function countrySheet(first) {
  const l = await loadCountries();
  if (!l) { toast("Could not load the countries. Check your connection."); return; }
  const s = sheetOf(`<h2>${first ? "Where are you?" : "Your country"}</h2><p class="muted" style="margin:6px 0 12px;line-height:1.5">This sets the money, tax and date style on your bills, the phone code for WhatsApp links, and the call-recording advice. You can change it any time.</p>
    <input class="input" id="ctQ" type="search" placeholder="Search a country" autocomplete="off" /><div id="ctList" style="margin-top:12px;max-height:48vh;overflow-y:auto"></div>
    ${first ? `<p class="faint" style="margin-top:8px">Not in the list? Pick the nearest and change the tax and currency yourself in Waiter Orders → Restaurant on the bill.</p>` : ""}`, true);
  if (first) s.onclick = null;
  const draw = () => {
    const q = $("#ctQ", s).value.trim().toLowerCase();
    $("#ctList", s).innerHTML = l.countries.filter((c) => !q || c.name.toLowerCase().includes(q) || c.code.toLowerCase() === q).map((c) =>
      `<button class="glass call" data-c="${c.code}" style="margin-bottom:8px;padding:12px 16px"><div class="title">${esc(c.name)}${user && user.country === c.code ? " ✓" : ""}</div><div class="faint">${esc(c.currency)} · ${esc(c.tax_label)}${c.tax_rate ? " " + c.tax_rate + "%" : ""} · +${c.dial}</div></button>`).join("") || `<div class="empty">No country matches.</div>`;
    s.querySelectorAll("[data-c]").forEach((b) => (b.onclick = async () => {
      b.disabled = true;
      try {
        const r = await api("PUT", "/api/app/country", { code: b.dataset.c, apply_to_bills: true });
        user = r.user; window.__countryGroup = r.country.group; ordersSig = "";
        s.__close(); toast("Country set: " + r.country.name + ".");
        if (tab === "settings") renderSettings();
      } catch (e) { toast(e.message); b.disabled = false; }
    }));
  };
  $("#ctQ", s).oninput = draw;
  draw();
}

// delete the account for good: the password is asked again, then the login and all data are removed
function deleteAccountSheet() {
  const s = sheetOf(`<h2>Delete your account?</h2><p class="muted" style="margin:8px 0 12px;line-height:1.5">Your login and everything kept about you will be removed for good: calls, notes, Excel, Word and PowerPoint files, and restaurant orders. This cannot be undone.</p>
    <label class="field">Type your password to confirm<input class="input" id="dpw" type="password" autocomplete="current-password" /></label>
    <div class="row" style="margin-top:14px"><button class="btn" id="dgo" style="background:#B3363A;border-color:transparent">Delete everything</button><button class="btn ghost" id="dno">Keep my account</button></div>`);
  $("#dno", s).onclick = () => s.__close();
  $("#dgo", s).onclick = async () => {
    const pw = $("#dpw", s).value;
    if (!pw) { toast("Type your password."); return; }
    $("#dgo", s).disabled = true;
    try { await api("POST", "/api/app/account/delete", { password: pw }); s.__close(); toast("Your account was deleted."); await signOut(true); }
    catch (e) { toast(e.message); $("#dgo", s).disabled = false; }
  };
}
async function signOut(silent) {
  await native("signOut");
  try { localStorage.removeItem("waAsked"); } catch (e) { /* ask again at the next sign-in */ }
  cfg.token = ""; user = null; calls = []; try { localStorage.removeItem("callsCache"); } catch (e) { } clearInterval(pollTimer);
  if (!silent) toast("Signed out.");
  renderAuth("in");
}

// ---------- troubleshoot: shows what the phone has and what Iyampal can see ----------
async function troubleshoot() {
  let d;
  try { d = await native("diagnose"); } catch (e) { toast(e.message); return; }
  const ago = (t) => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? "just now" : m < 90 ? m + " min ago" : m < 2880 ? Math.round(m / 60) + " h ago" : Math.round(m / 1440) + " days ago"; };
  const tips = [];
  if (!d.hasAudioPermission) tips.push("Iyampal is not allowed to see audio files. Open Settings, then Allow missing permissions.");
  if (!d.watching) tips.push("Call notes are switched off. Turn them on in Settings.");
  if (d.hasAudioPermission && d.files.length === 0) tips.push("Your phone has no audio files at all, so its call recorder is probably not saving anything. Turn on automatic call recording in the Phone app (Settings, step 3).");
  const newCall = d.files.filter((f) => f.newer && f.call).length;
  const newOther = d.files.filter((f) => f.newer && !f.call).length;
  if (d.files.length && !newCall && newOther) tips.push("Your phone saved a new recording, but its name or folder does not look like a call recording. Turn on \"Treat every new voice recording as a call\" below, then make another call.");
  if (d.files.length && !d.files.some((f) => f.newer)) tips.push("No audio file has been saved since you started. Make a call, wait for it to end, then press Check now. If nothing appears, your call recorder is not switched on.");
  if (d.callsSinceStart === 0 && d.hasCallLog) tips.push("Iyampal sees no calls since you started. Make a test call of 20 seconds or more.");
  const wa = d.wa || {};
  if (!wa.allowed) tips.push("WhatsApp voice messages: Iyampal is not allowed to see WhatsApp's folder yet. In Settings tap Allow under 'WhatsApp voice messages: automatic' and switch on 'manage all files'.");
  else if (!wa.count) tips.push(wa.whatsappMedia ? "WhatsApp voice messages: allowed, but no voice message file was found in WhatsApp's folders. Send a voice message, then press Check now." : "WhatsApp voice messages: allowed, but this phone has no WhatsApp media folder where Iyampal looks. Send me the report below.");
  else if (!(wa.newest || []).some((f) => f.newer)) tips.push("WhatsApp voice messages: only voice messages from after you allowed it are used. Send a new one, wait 10 seconds, then press Check now.");
  if (!tips.length && d.pending) tips.push("Your notes are being made. This takes a minute or two.");
  if (!tips.length) tips.push("Everything looks fine. If a call was recorded, press Check now.");
  const waAge = (s) => (s < 90 ? s + " s" : s < 5400 ? Math.round(s / 60) + " min" : Math.round(s / 3600) + " h") + " ago";
  const waLines = (wa.checked || []).map((p) => `${p.found ? "found" : "missing"}: ${p.path}`).join("\n") + "\n" + (wa.newest || []).map((f) => `${f.name} ${f.size}B ${waAge(f.age)} sent=${f.sent} new=${f.newer} uploaded=${f.uploaded}`).join("\n");
  const report = `WhatsApp: allowed=${wa.allowed} files=${wa.count} baselineSet=${!!wa.baseline}\n${waLines}\n` + `Iyampal ${cfg.brand} ${cfg.model} Android ${d.sdk}\nwatching=${d.watching} allAudio=${d.allAudio} audioPerm=${d.hasAudioPermission} callLog=${d.hasCallLog}\nuploaded=${d.uploaded} pending=${d.pending} callsSinceStart=${d.callsSinceStart}\nlast check: ${d.lastRun}\n` + d.files.map((f) => `${f.path}/${f.name} ${f.size}B ${ago(f.added)} call=${f.call} new=${f.newer}`).join("\n");
  const s = document.createElement("div");
  s.className = "sheet";
  s.innerHTML = `<div class="panel"><div class="grab"></div><h2>Why is nothing showing?</h2>
    <div class="stack" style="margin-top:10px">${tips.map((t) => `<div class="notice">${esc(t)}</div>`).join("")}</div>
    <div class="sec"><h3>What Iyampal sees</h3>
      <div class="item">Permissions<small>${d.hasAudioPermission ? "✓" : "✗"} audio files · ${d.hasCallLog ? "✓" : "✗"} call log</small></div>
      <div class="item">Notes are ${d.watching ? "on" : "off"}<small>Last check: ${esc(d.lastRun || "not yet")}</small></div>
      <div class="item">Calls since you started: ${d.callsSinceStart}<small>Recordings sent: ${d.uploaded} · being made: ${d.pending}</small></div></div>
    <div class="sec"><h3>WhatsApp voice messages</h3>
      <div class="item">${wa.allowed ? "✓ allowed" : "✗ not allowed"} · ${wa.count || 0} voice message file${wa.count === 1 ? "" : "s"} found<small>${(wa.checked || []).filter((p) => p.found).length} of ${(wa.checked || []).length} WhatsApp folders exist on this phone</small></div>
      ${(wa.newest || []).map((f) => `<div class="item">${esc(f.name)}<small>${waAge(f.age)} · ${f.sent ? "sent" : "received"} · ${f.uploaded ? "✓ sent for notes" : f.newer ? "waiting to be sent" : "older than when you allowed it"}</small></div>`).join("")}</div>
    <div class="sec"><h3>Newest audio on your phone</h3>${d.files.length ? d.files.map((f) => `<div class="item">${esc(f.name)}<small>${esc(f.path)} · ${ago(f.added)} · ${f.call ? "✓ matches a call" : "not matched to a call"}${f.newer ? "" : " · older than your start"}</small></div>`).join("") : `<div class="item faint">None.</div>`}</div>
    <div class="sec"><div class="setrow"><div class="t"><b>Treat every new voice recording as a call</b><small>Use this if your recorder saves under an unusual name. It will also send other voice recordings you make.</small></div><button class="switch ${d.allAudio ? "on" : ""}" id="tAll" aria-label="Treat every new recording as a call"></button></div></div>
    <div class="row" style="margin-top:12px"><button class="btn" id="dgSync">Check now</button><button class="btn ghost" id="dgCopy">Copy report</button></div></div>`;
  document.body.appendChild(s);
  s.onclick = (e) => { if (e.target === s) s.remove(); };
  $("#tAll", s).onclick = async (e) => { const on = !e.target.classList.contains("on"); await native("setAllAudio", { on }); e.target.classList.toggle("on", on); };
  $("#dgSync", s).onclick = async () => { try { const r = await native("syncNow"); toast(r.message); } catch (e) { toast(e.message); } s.remove(); loadCalls(); setTimeout(loadCalls, 4000); setTimeout(loadCalls, 10000); };
  $("#dgCopy", s).onclick = () => { native("copy", { text: report }); toast("Report copied. Paste it to send it."); };
}

// ---------- app updates: a pop-up when a newer version is available ----------
let updateShown = false, lastUpdateCheck = 0;
window.__updateResult = (msg) => { const e = document.getElementById("updErr"); if (e) e.textContent = msg; const g = document.getElementById("updGo"); if (g) g.disabled = false; const p = document.getElementById("updProg"); if (p) p.style.display = "none"; };
window.__updateProgress = (pct) => { const b = document.getElementById("updBar"); if (b) b.style.width = pct + "%"; const t = document.getElementById("updPct"); if (t) t.textContent = pct + "%"; };
let updRetries = 0;
function retryUpdate() { if (updRetries < 5) { updRetries++; setTimeout(() => checkUpdate(false), 15000 * updRetries); } }  // the free server may be waking up: try again soon
// a bar under the top of the screen that stays until the app is updated (the pop-up can be missed or put off)
function updBanner(u) {
  let b = $("#updBanner");
  if (!u) { if (b) b.remove(); return; }
  if (!b) { const top = document.querySelector(".top"); if (!top) return; top.insertAdjacentHTML("afterend", `<button class="updbar" id="updBanner"></button>`); b = $("#updBanner"); }
  b.innerHTML = `New version ${esc(u.versionName)} is ready · <b>Update now</b>`;
  b.onclick = () => showUpdateSheet(u);
}
async function checkUpdate(manual) {
  if (updateShown || (!manual && Date.now() - lastUpdateCheck < 5 * 60 * 1000)) return;
  let u;
  try { u = await native("checkUpdate"); } catch (e) { if (manual) toast(e.message); retryUpdate(); return; }
  if (u.ok === false) { if (manual) toast("Could not reach the server. Try again in a moment."); retryUpdate(); return; }
  lastUpdateCheck = Date.now(); updRetries = 0;
  window.__updAvail = u.available ? u : null;
  if (!u.available) { updBanner(null); if (manual) toast("You have the newest version (" + u.current + ")."); return; }
  updBanner(u);
  let snooze = 0;
  try { snooze = Number(localStorage.getItem("updSnooze") || 0); } catch (e) { /* storage blocked */ }
  if (manual || u.mandatory || Date.now() >= snooze) showUpdateSheet(u);  // the pop-up; "Later" quiets it for an hour, the bar stays
}
function showUpdateSheet(u) {
  if (updateShown) return;
  updateShown = true;
  const s = document.createElement("div");
  s.className = "sheet";
  s.innerHTML = `<div class="panel"><div class="grab"></div><div style="text-align:center">${orb(80, "success")}</div>
    <h2 style="text-align:center;margin-top:8px">A new version is ready</h2><p class="muted" style="text-align:center;margin:6px 0">Iyampal ${esc(u.versionName)}</p>
    <p class="muted" style="text-align:center;margin:0">You have ${esc(u.current)} &rarr; new ${esc(u.versionName)}</p>
    ${u.notes ? `<p style="text-align:center;line-height:1.5">${esc(u.notes)}</p>` : ""}
    <div id="updProg" style="display:none;margin:12px 0"><div style="height:8px;border-radius:8px;background:rgba(20,24,40,.12);overflow:hidden"><div id="updBar" style="height:100%;width:0;background:#4F46E5"></div></div><p class="muted" style="text-align:center;margin:6px 0">Downloading <span id="updPct">0%</span></p></div>
    <p class="err" id="updErr" style="text-align:center"></p>
    <button class="btn primary" id="updGo" style="margin-top:12px">Update now</button>
    ${u.mandatory ? "" : `<button class="btn ghost" id="updLater" style="margin-top:6px">Later</button>`}</div>`;
  document.body.appendChild(s);
  const close = () => { s.remove(); updateShown = false; };
  const later = () => { try { localStorage.setItem("updSnooze", String(Date.now() + 6 * 3600 * 1000)); } catch (e) { /* storage blocked */ } close(); };  // Later = ask again in 6 hours
  if (!u.mandatory) { s.onclick = (e) => { if (e.target === s) later(); }; $("#updLater", s).onclick = later; }
  $("#updGo", s).onclick = async () => {
    $("#updErr", s).textContent = ""; $("#updGo", s).disabled = true; $("#updProg", s).style.display = "block";
    let r;
    try { r = await native("installUpdate", { url: u.url }); } catch (e) { $("#updProg", s).style.display = "none"; $("#updGo", s).disabled = false; $("#updErr", s).textContent = e.message; return; }
    $("#updProg", s).style.display = "none"; $("#updGo", s).disabled = false;
    if (r.result === "permission") { $("#updErr", s).textContent = "Allow Iyampal to install updates in the screen that opened, come back and tap Update again."; $("#updGo", s).textContent = "Update"; return; }
    $("#updErr", s).textContent = "Tap Install in the box that opened. If Google Play Protect warns you, tap More details, then Install anyway.";
    $("#updGo", s).textContent = "Update again";
  };
}

// anything that fails without a handler is shown instead of leaving a screen frozen
window.addEventListener("unhandledrejection", (e) => { toast((e.reason && e.reason.message) || "Something went wrong."); });

// ---------- start ----------
window.__back = () => {
  const s = document.querySelector(".sheet");
  if (s) { (s.__close || (() => s.remove()))(); sheetOpen = false; return true; }
  const d = document.getElementById("drawer");
  if (d && d.classList.contains("open")) { drawer(false); return true; }  // back closes the side bar first
  if (user && tab !== "calls") { showTab("calls"); return true; }
  return false;
};
// swipe in from the left edge to open the side bar, swipe it left to close
(function () {
  let x0 = null, y0 = 0;
  document.addEventListener("touchstart", (e) => { const t = e.touches[0]; x0 = t.clientX; y0 = t.clientY; }, { passive: true });
  document.addEventListener("touchend", (e) => {
    if (x0 === null || !user || !document.getElementById("drawer")) { x0 = null; return; }
    const t = e.changedTouches[0], dx = t.clientX - x0, dy = Math.abs(t.clientY - y0), open = document.getElementById("drawer").classList.contains("open");
    if (!open && x0 < 24 && dx > 70 && dy < 60 && !document.querySelector(".sheet")) drawer(true);
    else if (open && dx < -70 && dy < 60) drawer(false);
    x0 = null;
  }, { passive: true });
})();
window.__resume = () => { if (user && tab === "calls") loadCalls(); checkUpdate(false); if (window.watchIncoming) watchIncoming(); if (window.__resumeWa && document.getElementById('waAutoT')) window.__resumeWa(); };
window.__openCall = (id) => { if (user) { showTab("calls"); openCall(id); } };

window.__showUpdate = () => { if (window.__updAvail) showUpdateSheet(window.__updAvail); else checkUpdate(true); };
(async function init() {
  // what the server said last time (kept by the phone, also refreshed by a background check every ~15 minutes): shown at once, with no waiting for the network
  native("updateCached").then((u) => {
    if (!u || !u.available) return;
    window.__updAvail = u; updBanner(u);
    let snooze = 0; try { snooze = Number(localStorage.getItem("updSnooze") || 0); } catch (e) { /* storage blocked */ }
    if (u.mandatory || Date.now() >= snooze) showUpdateSheet(u);
  }).catch(() => {});
  setTimeout(() => checkUpdate(false), 1200);  // as soon as the app is open (also on the sign-in screen)
  try { cfg = await native("config"); } catch (e) { app.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  try { user = cfg.user ? JSON.parse(cfg.user) : null; } catch (e) { user = null; }
  if (!cfg.token || !user) return renderAuth("in");
  if (!cfg.watching && !cfg.perms.audio) return renderSetup(1);
  renderHome();
  if (cfg.web) document.addEventListener("visibilitychange", () => { if (!document.hidden) window.__resume(); });
  if (cfg.launchCallId) openCall(cfg.launchCallId);
  setTimeout(() => checkUpdate(false), 2500);
})();
