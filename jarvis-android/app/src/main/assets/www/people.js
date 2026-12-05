// ---------- People: connect with a one-time code, see where they are (steps, km, area), chat, send photos and videos, call ----------
ICON.people = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="9" cy="8" r="3.2"/><path d="M3 20c.4-3.6 3-5.5 6-5.5s5.6 1.9 6 5.5"/><circle cx="17" cy="9" r="2.4"/><path d="M17 14c2.3.1 3.8 1.6 4 4"/></svg>';

const hm = (min) => (min >= 60 ? Math.floor(min / 60) + " h " + (min % 60) + " min" : min + " min");
const ago = (ts) => {
  const s = Math.max(0, Date.now() / 1000 - ts);
  return s < 60 ? "just now" : s < 3600 ? Math.round(s / 60) + " min ago" : s < 86400 ? Math.round(s / 3600) + " h ago" : when(new Date(ts * 1000).toISOString());
};

function sheetOf(html, wide) {
  const s = document.createElement("div");
  s.className = "sheet";
  s.innerHTML = `<div class="panel${wide ? " tall" : ""}"><div class="grab"></div>${html}</div>`;
  document.body.appendChild(s);
  sheetOpen = true;
  s.__timers = [];
  const close = () => { s.__timers.forEach(clearInterval); s.remove(); sheetOpen = !!document.querySelector(".sheet"); if (tab === "people") drawPeople(); };
  s.__close = close;
  s.onclick = (e) => { if (e.target === s) close(); };
  return s;
}

async function renderPeople() {
  const c = $("#content");
  c.style.cssText = "";
  c.innerHTML = `<div class="glass pad" id="mine"></div><div id="plist"></div><button class="btn primary" id="connect" style="margin-top:12px;width:100%">+ Connect with someone</button>`;
  $("#connect").onclick = connectSheet;
  await drawPeople();
  pollTimer = setInterval(() => { if (!document.hidden && tab === "people" && !sheetOpen) drawPeople(); }, 2000);
}

async function drawPeople() {
  if (tab !== "people" || !$("#mine")) return;
  let st, list;
  try { [st, list] = await Promise.all([native("peopleState"), api("GET", "/api/app/circle")]); } catch (e) { $("#plist").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  $("#mine").innerHTML = `<div class="setrow"><div class="t"><b>Share my location</b><small>Only with people you connected with. You can pause any person.</small></div><button class="switch ${st.sharing ? "on" : ""}" id="shareSw" aria-label="Share my location"></button></div>
    <div class="stats"><div class="stat"><b>${st.perms.steps ? st.steps.toLocaleString() : "–"}</b><span>Steps today</span></div><div class="stat"><b>${st.perms.screen ? hm(st.screen) : "–"}</b><span>Phone time today</span></div></div>
    ${st.perms.location ? "" : `<p class="faint" style="margin-top:8px">Location is not allowed yet. Switch sharing on to allow it.</p>`}
    ${st.perms.steps ? "" : `<button class="btn small ghost" id="allowSteps" style="margin-top:8px">Allow step counting</button>`}
    ${st.perms.screen ? "" : `<button class="btn small ghost" id="allowScreen" style="margin-top:8px">Allow phone-time (usage access)</button>`}`;
  $("#shareSw").onclick = async () => {
    try {
      let on = !st.sharing;
      if (on) { const p = await native("peoplePerms"); if (!p.perms.location) { toast("Location is needed to share it."); return; } }
      await native("setSharing", { on });
      toast(on ? "Sharing is on." : "Sharing is off.");
    } catch (e) { toast(e.message); }
    drawPeople();
  };
  if ($("#allowSteps")) $("#allowSteps").onclick = async () => { await native("peoplePerms"); drawPeople(); };
  if ($("#allowScreen")) $("#allowScreen").onclick = async () => { toast("Find Talkwise in the list and allow usage access, then come back."); await native("openUsageAccess"); };
  $("#plist").innerHTML = list.length ? list.map((l) => {
    const who = esc(l.name || l.email);
    if (l.status === "pending" && l.direction === "received") return `<div class="glass call" style="margin-top:10px"><div class="title">${who} wants to connect</div><div class="faint">A code was sent to your e-mail.</div><button class="btn small primary" data-code="${l.id}" data-n="${esc(l.name || "")}" style="margin-top:8px">Enter the code</button></div>`;
    if (l.status === "pending") return `<div class="glass call" style="margin-top:10px"><div class="title">${esc(l.email)}</div><div class="faint">Waiting for them to enter the code we e-mailed.</div><div class="row" style="margin-top:8px"><button class="btn small ghost" data-resend="${esc(l.email)}">Send a new code</button><button class="btn small ghost" data-end="${l.id}">Cancel</button></div></div>`;
    return `<button class="glass call" data-open="${l.id}" data-n="${who}" style="margin-top:10px"><div class="title">${who}</div><div class="faint">${l.theyShare ? "● Sharing their location with you" : "Location paused"}${l.iShare ? "" : " · You paused yours"}</div></button>`;
  }).join("") : `<div class="glass empty" style="margin-top:10px"><p><b>Nobody yet.</b></p><p>Tap Connect, type their e-mail, and they enter the code we send. Then you can see where they are, chat and call.</p></div>`;
  $("#plist").querySelectorAll("[data-open]").forEach((b) => (b.onclick = () => personSheet(b.dataset.open, b.dataset.n)));
  $("#plist").querySelectorAll("[data-code]").forEach((b) => (b.onclick = () => codeSheet(b.dataset.code, b.dataset.n)));
  $("#plist").querySelectorAll("[data-resend]").forEach((b) => (b.onclick = () => invite(b.dataset.resend)));
  $("#plist").querySelectorAll("[data-end]").forEach((b) => (b.onclick = async () => { try { await api("DELETE", "/api/app/circle/" + b.dataset.end); } catch (e) { toast(e.message); } drawPeople(); }));
}

async function invite(email) {
  try { await api("POST", "/api/app/circle/invite", { email }); toast("Code sent to " + email); return true; } catch (e) { toast(e.message); return false; }
}

function connectSheet() {
  const s = sheetOf(`<h2>Connect with someone</h2><p class="muted" style="margin:6px 0 12px">Type their e-mail. We send them a one-time code. They sign in to Talkwise with that e-mail and type the code, and only then are you connected.</p>
    <input class="input" id="pEmail" type="email" placeholder="their e-mail" autocapitalize="off" /><div class="row" style="margin-top:12px"><button class="btn primary" id="pSend">Send code</button></div>`);
  $("#pSend", s).onclick = async () => {
    const b = $("#pSend", s); b.disabled = true;
    if (await invite($("#pEmail", s).value.trim())) s.__close(); else b.disabled = false;
  };
}

function codeSheet(id, name) {
  const s = sheetOf(`<h2>Enter the code</h2><p class="muted" style="margin:6px 0 12px">${esc(name || "Someone")} asked to connect. Type the 6-digit code from the e-mail we sent you.</p>
    <input class="input" id="pCode" inputmode="numeric" maxlength="6" placeholder="000000" style="letter-spacing:6px;font-size:22px;text-align:center" /><div class="row" style="margin-top:12px"><button class="btn primary" id="pOk">Connect</button></div>`);
  $("#pOk", s).onclick = async () => {
    const b = $("#pOk", s); b.disabled = true;
    try { await api("POST", `/api/app/circle/${id}/accept`, { code: $("#pCode", s).value }); toast("Connected."); s.__close(); } catch (e) { toast(e.message); b.disabled = false; }
  };
}

// ----- one person: map + numbers, and chat -----
function personSheet(id, name) {
  const s = sheetOf(`<div class="row" style="align-items:center"><h2 class="grow" style="margin:0">${esc(name)}</h2>
      <button class="btn small ghost" id="vCall" aria-label="Voice call">📞</button><button class="btn small ghost" id="vVideo" aria-label="Video call">🎥</button><button class="btn small ghost" id="vX" aria-label="Close">✕</button></div>
    <div class="row" style="margin:10px 0"><button class="chip blue" id="tMap">Where</button><button class="chip" id="tChat">Chat</button></div><div id="pBody"></div>`, true);
  $("#vX", s).onclick = () => s.__close();
  let view = "map";
  const show = (v) => {
    view = v;
    s.__timers.forEach(clearInterval); s.__timers = [];
    $("#tMap", s).classList.toggle("blue", v === "map"); $("#tChat", s).classList.toggle("blue", v === "chat");
    (v === "map" ? mapView : chatView)(s, id, name);
  };
  $("#tMap", s).onclick = () => show("map");
  $("#tChat", s).onclick = () => show("chat");
  const startCall = async (mode) => {
    try {
      const r = await api("POST", `/api/app/circle/${id}/call`, { mode });
      await native("startCall", { url: callUrl(id, r, name), mode });
      if (view === "chat") chatView(s, id, name);
    } catch (e) { toast(e.message); }
  };
  $("#vCall", s).onclick = () => startCall("voice");
  $("#vVideo", s).onclick = () => startCall("video");
  show("map");
}

function mapView(s, id, name) {
  $("#pBody", s).innerHTML = `<iframe id="pMap" class="mapframe" title="Map" referrerpolicy="no-referrer"></iframe>
    <div id="pInfo"></div>
    <div class="row" style="margin-top:10px;flex-wrap:wrap"><button class="btn small ghost" id="pPause">Pause my location for ${esc(name)}</button><button class="btn small ghost" id="pEnd" style="color:#DC2626">Disconnect</button></div>`;
  const frame = $("#pMap", s);
  let last = null, mineOn = true;
  let shown = "";
  // Google Maps itself, in this place (no key needed), moved to where the person is now
  const push = () => {
    if (!last || !last.known) return;
    const at = last.lat.toFixed(5) + "," + last.lon.toFixed(5);
    if (at !== shown) { shown = at; frame.src = "https://maps.google.com/maps?q=" + at + "&z=16&output=embed"; }
  };
  const load = async () => {
    try {
      const [loc, links] = await Promise.all([api("GET", `/api/app/circle/${id}/location`), api("GET", "/api/app/circle")]);
      const me = links.find((l) => l.id === id);
      if (me) { mineOn = me.iShare; $("#pPause", s).textContent = mineOn ? `Pause my location for ${name}` : `Share my location with ${name} again`; }
      last = loc;
      if (!loc.sharing) { $("#pInfo", s).innerHTML = `<div class="glass pad" style="margin-top:10px"><b>${esc(name)} has paused sharing.</b></div>`; return; }
      if (!loc.known) { $("#pInfo", s).innerHTML = `<div class="glass pad" style="margin-top:10px">Waiting for ${esc(name)}'s first location. Their phone sends it every few seconds while the app has sharing on.</div>`; return; }
      $("#pInfo", s).innerHTML = `<div class="stats" style="margin-top:10px"><div class="stat"><b>${loc.steps.toLocaleString()}</b><span>Steps today</span></div><div class="stat"><b>${loc.km.toFixed(1)} km</b><span>Covered today</span></div><div class="stat"><b>${loc.screenMinutes ? hm(loc.screenMinutes) : "–"}</b><span>Phone time</span></div></div>
        <p class="faint" style="margin-top:6px">Updated ${ago(loc.updated)} · accuracy about ${Math.round(loc.accuracy)} m · ${loc.trail.length} points on the map today</p>`;
      push();
    } catch (e) { $("#pInfo", s).innerHTML = `<div class="err" style="margin-top:10px">${esc(e.message)}</div>`; }
  };
  $("#pPause", s).onclick = async () => { try { await api("PUT", `/api/app/circle/${id}/share`, { on: !mineOn }); toast(mineOn ? "Paused." : "Sharing again."); } catch (e) { toast(e.message); } load(); };
  $("#pEnd", s).onclick = async () => { if (!confirm("Disconnect from " + name + "? The chat is deleted for both of you.")) return; try { await api("DELETE", `/api/app/circle/${id}`); s.__close(); } catch (e) { toast(e.message); } };
  load();
  s.__timers.push(setInterval(load, 3000));
}

function chatView(s, id, name) {
  $("#pBody", s).innerHTML = `<div class="pmsgs" id="pMsgs"></div>
    <form class="chatbar" id="pForm"><button class="btn small ghost" type="button" id="pAttach" aria-label="Send a photo or video">📷</button><textarea class="input" id="pText" rows="1" placeholder="Message"></textarea><button class="send" type="submit" aria-label="Send">${ICON.send}</button></form>`;
  const box = $("#pMsgs", s);
  let lastN = 0;
  const add = (m) => {
    lastN = Math.max(lastN, m.n);
    const el = document.createElement("div");
    el.className = "bubble " + (m.mine ? "me" : "ai");
    const t = new Date(m.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    if (m.kind === "text") el.innerHTML = esc(m.text);
    else if (m.kind === "call") el.innerHTML = `📞 ${esc(m.text)}`;
    else el.innerHTML = `<span class="faint">Loading ${m.kind}…</span>`;
    el.insertAdjacentHTML("beforeend", `<small class="when">${t}</small>`);
    box.appendChild(el);
    if (m.kind === "image" || m.kind === "video") {
      native("mediaFile", { path: `/api/app/circle/${id}/media/${m.media}`, kind: m.kind }).then((r) => {
        const media = m.kind === "image" ? `<img src="${esc(r.uri)}" class="pmedia" alt="" />` : `<video src="${esc(r.uri)}" class="pmedia" controls playsinline></video>`;
        el.innerHTML = media + (m.text ? `<div>${esc(m.text)}</div>` : "") + `<small class="when">${t}</small>`;
        box.scrollTop = box.scrollHeight;
      }).catch(() => { el.innerHTML = `<span class="faint">Could not load this ${m.kind}.</span>`; });
    }
  };
  const poll = async () => {
    try {
      const fresh = await api("GET", `/api/app/circle/${id}/messages?after=${lastN}`);
      if (fresh.length) { const bottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60 || lastN === 0; fresh.forEach(add); if (bottom) box.scrollTop = box.scrollHeight; }
      else if (lastN === 0) box.innerHTML = `<div class="empty"><p>Say hello to ${esc(name)}.</p></div>`;
    } catch (e) { /* try again in a moment */ }
  };
  poll();
  s.__timers.push(setInterval(poll, 4000));
  $("#pForm", s).onsubmit = async (e) => {
    e.preventDefault();
    const input = $("#pText", s), text = input.value.trim();
    if (!text) return;
    input.value = "";
    try { await api("POST", `/api/app/circle/${id}/messages`, { text }); if (lastN === 0) box.innerHTML = ""; poll(); } catch (err) { toast(err.message); input.value = text; }
  };
  $("#pAttach", s).onclick = async () => {
    const b = $("#pAttach", s); b.disabled = true;
    try { const r = await native("pickMedia", { linkId: id, caption: $("#pText", s).value.trim() }); if (r.sent) { $("#pText", s).value = ""; if (lastN === 0) box.innerHTML = ""; poll(); } } catch (err) { toast(err.message); }
    b.disabled = false;
  };
}

// ----- calls: our own screen (no outside website); the other phone rings with the caller's name -----
function callUrl(link, c, name) {
  return cfg.server + "/call-ui#" + new URLSearchParams({ t: cfg.token, l: link, c: c.cid, r: c.role, m: c.mode, n: name || "" }).toString();
}

let ringing = "", ringBox = null;
function stopRing() { if (ringBox) { ringBox.remove(); ringBox = null; } native("ring", { on: false }).catch(() => {}); }

async function watchIncoming() {
  if (!user || !cfg || !cfg.token) return;
  let r;
  try { r = await api("GET", "/api/app/circle/incoming-call"); } catch (e) { return; }
  if (!r.ringing) { ringing = ""; if (ringBox) stopRing(); return; }
  if (ringBox || ringing === r.cid) return;
  ringing = r.cid;
  ringBox = document.createElement("div");
  ringBox.style.cssText = "position:fixed;inset:0;z-index:99;background:#05060Af2;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;color:#fff;text-align:center";
  ringBox.innerHTML = `<div style="width:96px;height:96px;border-radius:48px;background:#10A37F;display:flex;align-items:center;justify-content:center;font-size:42px;font-weight:700">${esc((r.name || "?").charAt(0).toUpperCase())}</div>
    <div style="font-size:26px;font-weight:700">${esc(r.name)}</div><div style="opacity:.8">is calling you · ${r.mode === "voice" ? "voice" : "video"} call</div>
    <div style="display:flex;gap:40px;margin-top:26px"><button id="rNo" style="width:70px;height:70px;border-radius:35px;border:0;background:#E5484D;color:#fff;font-size:28px">✕</button><button id="rYes" style="width:70px;height:70px;border-radius:35px;border:0;background:#2EB67D;color:#fff;font-size:28px">📞</button></div>
    <div style="opacity:.6;font-size:13px">Decline &nbsp;·&nbsp; Answer</div>`;
  document.body.appendChild(ringBox);
  native("ring", { on: true }).catch(() => {});
  document.getElementById("rNo").onclick = async () => { stopRing(); try { await api("POST", `/api/app/circle/${r.link}/call/decline`); } catch (e) {} };
  document.getElementById("rYes").onclick = async () => {
    stopRing();
    try { const c = await api("POST", `/api/app/circle/${r.link}/call/accept`); await native("startCall", { url: callUrl(r.link, c, r.name), mode: c.mode }); } catch (e) { toast(e.message); }
  };
}
setInterval(() => { if (!document.hidden && typeof user !== "undefined" && user) watchIncoming(); }, 4000);  // not while the app is in the background

// ----- once after each sign-in: offer automatic pick-up of WhatsApp voice messages (it can also be switched on later in Settings) -----
async function askWhatsApp() {
  if (!user || (cfg && cfg.web) || document.querySelector(".sheet")) return;
  try { if (localStorage.getItem("waAsked") === user.id) return; } catch (e) { /* storage unavailable: ask */ }
  let r;
  try { r = await native("waAuto"); } catch (e) { return; }
  if (r.on) return;
  try { localStorage.setItem("waAsked", user.id); } catch (e) { /* ignore */ }
  const s = sheetOf(`<h2>WhatsApp voice messages</h2>
    <p class="muted" style="margin:6px 0 12px">Let Talkwise pick up the voice messages you send and receive on WhatsApp, and make notes, Word, PowerPoint and Excel rows for them, like it does for phone calls.</p>
    <p class="muted" style="margin:0 0 12px">On the next screen switch on <b>Allow access to manage all files</b> for Talkwise, then come back. Only voice messages from then on are used. You can change this any time in Settings.</p>
    <div class="row"><button class="btn primary" id="waYes">Allow</button><button class="btn ghost" id="waNo">Not now</button></div>`);
  $("#waNo", s).onclick = () => s.__close();
  $("#waYes", s).onclick = async () => { s.__close(); try { await native("openAllFiles"); } catch (e) { toast(e.message); } };
}
