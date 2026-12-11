// ---------- business tools: on every call card (promises, quote, invoice, proposal, language), plus Clients, Weekly summary and the business settings ----------
const PRO_KIND = { price: "Price", timing: "Timing", trust: "Trust", competitor: "Competitor", need: "Need", other: "Other" };
const PRO_LANGS = ["English", "Tamil", "Hindi", "Telugu", "Kannada", "Malayalam", "Bengali", "Marathi", "Gujarati", "Punjabi", "Urdu"];
const proSec = (title, body) => `<div class="sec"><h3>${title}</h3>${body}</div>`;
const proName = (c) => c.contact_name || c.phone || "the client";
const proLabel = (k) => k.replace(/_/g, " ").replace(/^./, (x) => x.toUpperCase());
const proWhen = (iso, hh = 9, mm = 0) => { const [y, m, d] = iso.split("-").map(Number); return new Date(y, m - 1, d, hh, mm, 0).getTime(); };
const proWa = (c, text) => ((c.whatsappLink || "https://wa.me/").split("?text=")[0]) + "?text=" + encodeURIComponent(text);

// ----- reminders on the phone: promises, the follow-up within an hour, the quote chase, appointments -----
function proRemind(c) {
  const who = proName(c);
  const off = (id) => native("unremind", { id }).catch(() => {});
  (c.promises || []).forEach((p, n) => {
    const id = `p-${c.id}-${n}`;
    if (p.done || !p.due) return off(id);
    native("remind", { id, title: (p.who === "me" ? "You promised: " : who + " promised: ") + p.what, text: "Due today · call with " + who, at: proWhen(p.due, 9, 0), callId: c.id }).catch(() => {});
  });
  (((c.insights || {}).appointments) || []).forEach((a, i) => {
    const [hh, mm] = (a.time || "09:00").split(":").map(Number);
    native("remind", { id: `a-${c.id}-${i}`, title: a.title + " in 1 hour", text: (a.place ? a.place + " · " : "") + "with " + who, at: proWhen(a.date, hh, mm) - 3600000, callId: c.id }).catch(() => {});
  });
  const end = Date.parse(c.started_at) + (c.duration || 0) * 1000;
  if (!c.followup_sent_at && c.whatsapp && !isNaN(end)) native("remind", { id: `f-${c.id}`, title: "Send your follow-up to " + who, text: "Read the WhatsApp message and tap Send.", at: end + 3600000, callId: c.id }).catch(() => {});
  else off(`f-${c.id}`);
  const q = c.quote || {};
  if (q.status === "sent" && q.sent_at) native("remind", { id: `q-${c.id}`, title: "Chase " + who + ": quote " + q.no, text: "No answer in 2 days? Send a friendly nudge.", at: proWhen(q.sent_at, 10, 0) + 2 * 86400000, callId: c.id }).catch(() => {});
  else off(`q-${c.id}`);
}

// calls that just became ready get their reminders set once (only recent ones)
let proSeen = null;
function proOnCalls(list) {
  try { proSeen = proSeen || new Set(JSON.parse(localStorage.getItem("proSeen") || "[]")); } catch (e) { proSeen = new Set(); }
  list.filter((x) => x.status === "done" && !proSeen.has(x.id) && Date.now() - Date.parse(x.started_at) < 3 * 86400000).slice(0, 8).forEach(async (x) => {
    proSeen.add(x.id);
    try { proRemind(await api("GET", "/api/app/calls/" + x.id)); localStorage.setItem("proSeen", JSON.stringify([...proSeen].slice(-200))); } catch (e) { proSeen.delete(x.id); }
  });
  list.filter((x) => x.status === "done").forEach((x) => proSeen.add(x.id));
}

// ----- the sections on a call card -----
function proSections(c) {
  if (c.status !== "done") return "";
  const ins = c.insights || {}, q = c.quote || {}, who = esc(proName(c));
  let h = "";
  if ((c.promises || []).length) {
    h += proSec("🤝 Promises", c.promises.map((p, n) => `<div class="line"><div class="n"><b>${p.who === "me" ? "You" : who}</b>: ${esc(p.what)}<small>${p.due ? "Due " + esc(p.due) : "No date said"}</small></div>
      <div class="qty"><button data-pdone="${n}" aria-label="Done">${p.done ? "✓" : "○"}</button>${p.who === "them" ? `<button data-premind="${n}" aria-label="Remind them">💬</button>` : ""}</div></div>`).join("") +
      `<p class="faint" style="margin-top:6px">Your phone reminds you on the day. 💬 sends them a gentle reminder on WhatsApp (you tap Send).</p>`);
  }
  const chips = [...(ins.objections || []).map((o) => `<span class="chip red">${esc(PRO_KIND[o.kind] || "Other")}: ${esc(o.text)}</span>`), ...(ins.signals || []).map((x) => `<span class="chip green">${esc(x.text)}</span>`),
    ...(ins.competitors || []).map((x) => `<span class="chip amber">Competitor: ${esc(x)}</span>`), ins.interest ? `<span class="chip blue">Interest: ${esc(ins.interest)}</span>` : ""].filter(Boolean);
  if (chips.length) h += proSec("🎯 Objections and buying signals", `<div class="row" style="flex-wrap:wrap;gap:6px">${chips.join("")}</div>`);
  if ((ins.appointments || []).length) h += proSec("📅 Appointments", ins.appointments.map((a, i) => `<div class="line"><div class="n">${esc(a.title)}<small>${esc(a.date)}${a.time ? " " + esc(a.time) : ""}${a.place ? " · " + esc(a.place) : ""}</small></div><button class="btn small ghost" data-cal="${i}">Add to calendar</button></div>`).join(""));
  const fields = Object.entries(c.fields || {});
  if (fields.length) h += proSec("📋 Details", fields.map(([k, v]) => `<div class="line"><div class="n"><small>${esc(proLabel(k))}</small>${esc(v)}</div></div>`).join(""));
  if (ins.score) h += proSec("📈 How the call went", `<div class="line"><div class="n">You spoke <b>${ins.score.talk_pct}%</b> of the words · ${ins.score.questions} question${ins.score.questions === 1 ? "" : "s"}<small>${esc(ins.score.tip)}</small></div></div>` +
    (ins.coaching || []).map((t) => `<div class="faint" style="margin-top:4px">• ${esc(t)}</div>`).join(""));
  {
    const sub = (q.items || []).reduce((s, i) => s + i.qty * i.price, 0);
    h += proSec("💰 Quote", ((q.items || []).length ? (q.items || []).map((i) => `<div class="line"><div class="n">${esc(i.description)}<small>${i.qty} × ${i.price ? rupee(i.price) : "price not said"}</small></div><div>${i.price ? rupee(i.qty * i.price) : "–"}</div></div>`).join("") +
      `<div class="line"><div class="n"><b>Total before tax</b></div><b>${rupee(sub)}</b></div>` : `<p class="faint">${q.needed ? "A quote was asked for, but no items were found." : "No quote items found in this call."} Tap Edit quote to type the items and prices, then make the quote and invoice.</p>`) +
      `<div class="row" style="margin-top:8px;flex-wrap:wrap"><button class="btn small" id="qEdit">Edit quote</button><button class="btn small primary" id="qMake">${q.no ? "Update Word quote" : "Make Word quote"}</button>${(q.items || []).some((i) => i.price) ? '<button class="btn small ghost" id="qInvoice">Make invoice</button>' : ""}</div>` +
      (q.no ? `<div class="row" style="margin-top:8px;flex-wrap:wrap;align-items:center"><span class="faint">${esc(q.no)} ·</span>${["draft", "sent", "accepted", "lost"].map((s) => `<button class="chip ${q.status === s ? "blue" : ""}" data-qs="${s}">${s[0].toUpperCase() + s.slice(1)}</button>`).join("")}${q.status === "invoiced" ? '<span class="chip green">Invoiced</span>' : ""}</div>
        <div class="row" style="margin-top:8px"><button class="btn small ghost" id="qChase">Write a chase message</button></div>` : ""));
  }
  const note = (c.consent || {}).notice;
  h += proSec("🔔 Recording notice", `<p class="faint" style="margin:0 0 6px">${note === true ? "You told them this call is recorded ✓" : note === false ? "They were not told. Tell them next time, or send the notice now." : "Did the other person know this call is recorded?"}</p>
    <div class="row" style="flex-wrap:wrap"><button class="chip ${note === true ? "blue" : ""}" data-notice="1">Yes, I told them</button><button class="chip ${note === false ? "blue" : ""}" data-notice="0">No</button><button class="btn small ghost" id="ntSend">Send them the notice</button></div>`);
  if (c.candidate_sheet) {  // the WeCare4U login only: what the Google Sheet answered for this call, and a button to write it again
    const sh = c.sheet;
    h += proSec("📋 Candidate sheet", `<p class="faint" style="margin:0 0 6px">${sh ? (sh.ok ? "Written: " : "Not written: ") + esc(sh.detail || "") : "Not sent to the sheet yet."}</p>
      <div class="row"><button class="btn small primary" id="shSend" data-done="${sh && sh.ok && String(sh.detail || "").startsWith("Added row") ? 1 : 0}">${sh && sh.ok && String(sh.detail || "").startsWith("Added row") ? "Write again as a new row" : "Send to sheet"}</button></div>`);
  }
  h += proSec("✨ More", `<div class="row" style="flex-wrap:wrap"><button class="btn small ghost" id="prProposal">Proposal deck</button><button class="btn small ghost" id="prClient">Client memory</button>${(c.insights || {}).interest === undefined && !(c.promises || []).length ? '<button class="btn small ghost" id="prAnalyze">Find promises and next steps</button>' : ""}</div>`);
  const extra = (c.files || []).filter((k) => ["quote", "invoice", "proposal"].includes(k));
  if (extra.length) h += proSec("Your business files", `<div class="row" style="flex-wrap:wrap">${extra.map((k) => `<button class="btn small" data-xk="${k}">${k === "quote" ? "Quote (Word)" : k === "invoice" ? "Invoice (Word)" : "Proposal deck"}</button>`).join("")}</div>`);
  h += proSec("🌐 Message in the client's language", `<div class="row" style="flex-wrap:wrap;gap:6px">${PRO_LANGS.map((l) => `<button class="chip" data-lang="${l}">${l}</button>`).join("")}</div><div id="langOut"></div>`);
  return h;
}

function proBind(s, c, id, close) {
  const reload = () => { close(); loadCalls(); openCall(id); };
  const who = proName(c);
  s.querySelectorAll("[data-pdone]").forEach((b) => (b.onclick = async () => {
    const n = Number(b.dataset.pdone);
    try { const r = await api("PUT", `/api/app/pro/calls/${id}/promises/${n}`, { done: !c.promises[n].done }); c.promises[n].done = r.done; b.textContent = r.done ? "✓" : "○"; proRemind(c); } catch (e) { toast(e.message); }
  }));
  s.querySelectorAll("[data-premind]").forEach((b) => (b.onclick = () => {
    const p = c.promises[Number(b.dataset.premind)];
    native("whatsapp", { link: proWa(c, `Hi ${c.contact_name || ""}, a gentle reminder: ${p.what}${p.due ? " (by " + p.due + ")" : ""}. Thank you!`.replace("Hi ,", "Hi,")) });
  }));
  s.querySelectorAll("[data-cal]").forEach((b) => (b.onclick = () => {
    const a = c.insights.appointments[Number(b.dataset.cal)], [hh, mm] = (a.time || "09:00").split(":").map(Number), start = proWhen(a.date, hh, mm);
    native("addToCalendar", { title: a.title + " · " + who, place: a.place || "", desc: "From your call with " + who, start, end: start + 3600000 }).catch((e) => toast(e.message));
  }));
  const file = async (kind) => { const r = await native("saveFile", { callId: id, kind, name: fileBase(c), who }); toast("Saved in " + r.where); await native("openFile", { uri: r.uri, mime: r.mime }).catch(() => {}); };
  s.querySelectorAll("[data-xk]").forEach((b) => (b.onclick = () => file(b.dataset.xk).catch((e) => toast(e.message))));
  s.querySelectorAll("[data-notice]").forEach((b) => (b.onclick = async () => {
    try { await api("POST", `/api/app/pro/calls/${id}/consent`, { notice: b.dataset.notice === "1" }); c.consent = { notice: b.dataset.notice === "1" }; s.querySelectorAll("[data-notice]").forEach((x) => x.classList.toggle("blue", x === b)); toast("Saved."); } catch (e) { toast(e.message); }
  }));
  if ($("#ntSend", s)) $("#ntSend", s).onclick = () => native("whatsapp", { link: proWa(c, PRO_NOTICE_MSG) });
  if ($("#shSend", s)) $("#shSend", s).onclick = async (ev) => {
    const b = ev.currentTarget, again = b.dataset.done === "1";
    if (again && !b.dataset.sure) { b.dataset.sure = "1"; b.textContent = "Tap again: add it as a NEW row"; return; }   // it is already in the sheet: ask once before adding a second row
    b.disabled = true; b.textContent = "Sending…";
    try { const r = await api("POST", `/api/app/calls/${id}/sheet${again ? "?force=true" : ""}`); toast(r.ok ? r.detail : "Not written: " + r.detail); } catch (er) { toast(er.message); }
    reload();
  };
  if ($("#qEdit", s)) $("#qEdit", s).onclick = () => quoteSheet(c, id, reload);
  if ($("#qMake", s)) $("#qMake", s).onclick = async () => {
    const items = ((c.quote || {}).items || []).map((i) => ({ description: i.description, qty: i.qty, price: i.price }));
    if (!items.length) { toast("Add the items first (Edit quote)."); return; }
    try { toast("Making the quote…"); await api("PUT", `/api/app/pro/calls/${id}/quote`, { items, notes: (c.quote || {}).notes || "" }); close(); loadCalls(); await openCall(id); await file("quote").catch(() => {}); } catch (e) { toast(e.message); }
  };
  s.querySelectorAll("[data-qs]").forEach((b) => (b.onclick = async () => {
    try { c.quote = { ...c.quote, ...(await api("POST", `/api/app/pro/calls/${id}/quote/status`, { status: b.dataset.qs })) }; proRemind(c); toast(b.dataset.qs === "sent" ? "Marked as sent. Your phone reminds you in 2 days." : "Saved."); reload(); } catch (e) { toast(e.message); }
  }));
  if ($("#qInvoice", s)) $("#qInvoice", s).onclick = async () => {
    try { toast("Making the invoice…"); await api("POST", `/api/app/pro/calls/${id}/invoice`); close(); loadCalls(); await openCall(id); await file("invoice").catch(() => {}); } catch (e) { toast(e.message); }
  };
  if ($("#qChase", s)) $("#qChase", s).onclick = async () => {
    try {
      const r = await api("POST", `/api/app/pro/calls/${id}/nudge`);
      const d = sheetOf(`<h2>Chase message</h2><p class="muted" style="margin:6px 0 8px">Read it, change it if you like, then open WhatsApp. Nothing is sent until you tap Send there.</p><textarea class="input" id="nuText" rows="5">${esc(r.text)}</textarea>
        <div class="row" style="margin-top:10px"><button class="btn green" id="nuGo">Approve and open WhatsApp</button></div>`, true);
      $("#nuGo", d).onclick = () => native("whatsapp", { link: proWa(c, $("#nuText", d).value) });
    } catch (e) { toast(e.message); }
  };
  if ($("#prProposal", s)) $("#prProposal", s).onclick = async (e) => {
    e.target.disabled = true;
    try { toast("Making the proposal deck. This takes a few seconds…"); await api("POST", `/api/app/pro/calls/${id}/proposal`); close(); loadCalls(); await openCall(id); await file("proposal").catch(() => {}); } catch (er) { toast(er.message); e.target.disabled = false; }
  };
  if ($("#prClient", s)) $("#prClient", s).onclick = () => clientSheetByCall(c);
  if ($("#prAnalyze", s)) $("#prAnalyze", s).onclick = async (e) => { e.target.disabled = true; try { await api("POST", `/api/app/pro/calls/${id}/analyze`); toast("Done."); reload(); } catch (er) { toast(er.message); e.target.disabled = false; } };
  s.querySelectorAll("[data-lang]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try {
      const r = await api("POST", `/api/app/pro/calls/${id}/translate`, { language: b.dataset.lang });
      if ($("#waText", s)) $("#waText", s).value = r.message;
      c.whatsappLink = r.link;
      $("#langOut", s).innerHTML = `<p class="muted" style="margin:8px 0 4px">The message above is now in ${esc(r.language)}. Summary:</p><div class="glass pad" style="white-space:pre-wrap">${esc(r.summary || "")}</div>`;
      s.querySelectorAll("[data-lang]").forEach((x) => x.classList.toggle("blue", x === b));
    } catch (e) { toast(e.message); }
    b.disabled = false;
  }));
  const send = s.querySelector("#waSend");
  if (send) send.addEventListener("click", () => { api("POST", `/api/app/pro/calls/${id}/sent`).catch(() => {}); c.followup_sent_at = new Date().toISOString(); native("unremind", { id: `f-${id}` }).catch(() => {}); });
  proRemind(c);
}

// ----- edit the quote lines -----
function quoteSheet(c, id, done) {
  c.quote = c.quote || {};
  const items = (c.quote.items || []).map((i) => ({ ...i }));
  if (!items.length) items.push({ description: "", qty: 1, price: 0 });
  const s = sheetOf(`<h2>Quote</h2><p class="muted" style="margin:6px 0 8px">Check the items and prices from the call, then save.</p><div id="qRows"></div>
    <div class="row" style="margin-top:8px"><button class="btn small ghost" id="qAdd">+ Add item</button></div>
    <textarea class="input" id="qNotes" rows="2" placeholder="Notes for the client (optional)" style="margin-top:10px">${esc(c.quote.notes || "")}</textarea>
    <div class="row" style="margin-top:12px"><button class="btn primary" id="qSave">Save and make the Word quote</button></div>`, true);
  const draw = () => {
    $("#qRows", s).innerHTML = items.map((i, n) => `<div class="glass pad" style="margin-top:8px"><input class="input" data-d="${n}" placeholder="Item or work" value="${esc(i.description)}" />
      <div class="row" style="margin-top:6px"><input class="input" data-q="${n}" inputmode="decimal" placeholder="Qty" value="${i.qty}" style="max-width:90px" /><input class="input grow" data-p="${n}" inputmode="decimal" placeholder="Price each (₹)" value="${i.price || ""}" /><button class="btn small ghost" data-x="${n}" style="color:#DC2626">✕</button></div></div>`).join("");
    s.querySelectorAll("[data-d]").forEach((e) => (e.oninput = () => (items[Number(e.dataset.d)].description = e.value)));
    s.querySelectorAll("[data-q]").forEach((e) => (e.oninput = () => (items[Number(e.dataset.q)].qty = parseFloat(e.value) || 1)));
    s.querySelectorAll("[data-p]").forEach((e) => (e.oninput = () => (items[Number(e.dataset.p)].price = parseFloat(e.value) || 0)));
    s.querySelectorAll("[data-x]").forEach((e) => (e.onclick = () => { items.splice(Number(e.dataset.x), 1); draw(); }));
  };
  draw();
  $("#qAdd", s).onclick = () => { items.push({ description: "", qty: 1, price: 0 }); draw(); };
  $("#qSave", s).onclick = async () => {
    const clean = items.filter((i) => i.description.trim());
    if (!clean.length) { toast("Add at least one item."); return; }
    try { await api("PUT", `/api/app/pro/calls/${id}/quote`, { items: clean, notes: $("#qNotes", s).value }); s.__close(); toast("Quote saved."); done(); } catch (e) { toast(e.message); }
  };
}

// ----- client memory: a one-page recap of all earlier calls with the same person -----
async function clientsSheet() {
  let list;
  try { list = await api("GET", "/api/app/pro/clients"); } catch (e) { toast(e.message); return; }
  const s = sheetOf(`<h2>Clients</h2><p class="muted" style="margin:6px 0 8px">Everyone you have talked to. Tap a name for a one-page recap before your next call.</p>
    ${list.map((p) => `<button class="glass call" data-k="${esc(p.key)}" style="margin-top:8px"><div class="title">${esc(p.name)}</div><div class="faint">${p.calls} call${p.calls === 1 ? "" : "s"} · last ${esc(p.last)}${p.open_promises ? " · " + p.open_promises + " open promise" + (p.open_promises === 1 ? "" : "s") : ""}${p.quote_status ? " · quote " + esc(p.quote_status) : ""}</div></button>`).join("") || '<div class="empty">No calls with names yet.</div>'}`, true);
  s.querySelectorAll("[data-k]").forEach((b) => (b.onclick = () => clientSheet(b.dataset.k)));
}
function clientSheetByCall(c) {
  const key = (c.phone || "").replace(/\D/g, "").length >= 7 ? "p" + c.phone.replace(/\D/g, "").slice(-10) : "n" + (c.contact_name || "").toLowerCase().replace(/[^\p{L}\p{N}_]+/gu, "").slice(0, 40);
  clientSheet(key);
}
async function clientSheet(key) {
  let p;
  try { toast("Preparing the recap…"); p = await api("GET", "/api/app/pro/clients/" + encodeURIComponent(key)); } catch (e) { toast(e.message); return; }
  const r = p.recap || {}, list = (a) => (a || []).map((x) => `<div style="margin:3px 0">• ${esc(x)}</div>`).join("");
  const sh = sheetOf(`<h2>${esc(p.name)}</h2><p class="muted" style="margin:4px 0 8px">${esc(r.headline || "")}</p>
    ${r.open_items && r.open_items.length ? proSec("Still open", list(r.open_items)) : ""}
    ${p.promises.length ? proSec("Promises not done yet", p.promises.map((x) => `<div style="margin:3px 0">• <b>${x.who === "me" ? "You" : esc(p.name)}</b>: ${esc(x.what)}${x.due ? " (by " + esc(x.due) + ")" : ""}</div>`).join("")) : ""}
    ${r.history && r.history.length ? proSec("History", list(r.history)) : ""}
    ${r.notes && r.notes.length ? proSec("What they care about", list(r.notes)) : ""}
    ${r.opening ? proSec("You could start with", `<div class="glass pad">${esc(r.opening)}</div>`) : ""}
    ${p.language ? `<p class="faint" style="margin-top:8px">Messages to them: ${esc(p.language)}</p>` : ""}
    ${proSec("Earlier calls", p.history.map((h) => `<button class="glass call" data-call="${esc(h.id)}" style="margin-top:6px"><div class="title">${esc(h.title || "Call")}</div><div class="faint">${esc(h.date)}</div></button>`).join(""))}
    ${proSec("Their data", `<p class="faint" style="margin:0 0 6px">Everything kept about ${esc(p.name)}: their calls, files, Excel and this recap.</p><div class="row" style="flex-wrap:wrap"><button class="btn small ghost" id="clExport">Export</button><button class="btn small ghost" id="clDelete" style="color:#DC2626">Delete their data</button></div>`)}`, true);
  sh.querySelectorAll("[data-call]").forEach((b) => (b.onclick = () => { document.querySelectorAll(".sheet").forEach((x) => x.__close && x.__close()); openCall(b.dataset.call); }));
  $("#clExport", sh).onclick = async () => { try { const f = await native("saveUrl", { path: `/api/app/pro/clients/${encodeURIComponent(key)}/export`, name: "Talkwise data - " + p.name + ".json", mime: "application/json" }); toast("Saved in " + f.where); await native("openFile", { uri: f.uri, mime: f.mime }).catch(() => {}); } catch (e) { toast(e.message); } };
  $("#clDelete", sh).onclick = async (e) => {
    if (!e.target.dataset.sure) { e.target.dataset.sure = "1"; e.target.textContent = "Tap again to delete for good"; setTimeout(() => { delete e.target.dataset.sure; e.target.textContent = "Delete their data"; }, 4000); return; }
    try {
      const r = await api("DELETE", "/api/app/pro/clients/" + encodeURIComponent(key));
      p.history.forEach((h) => { for (const id of [`f-${h.id}`, `q-${h.id}`, ...[0, 1, 2, 3, 4, 5].map((n) => `p-${h.id}-${n}`)]) native("unremind", { id }).catch(() => {}); });
      document.querySelectorAll(".sheet").forEach((x) => x.__close && x.__close()); loadCalls(); toast("Deleted " + r.deleted_calls + " call" + (r.deleted_calls === 1 ? "" : "s") + " and everything about " + p.name + ".");
    } catch (er) { toast(er.message); }
  };
}

// ----- the weekly summary (also a reminder every Monday morning) -----
async function weeklySheet() {
  let w;
  try { w = await api("GET", "/api/app/pro/weekly"); } catch (e) { toast(e.message); return; }
  const rows = (a, f) => a.length ? a.slice(0, 8).map((x) => `<div style="margin:3px 0">• ${f(x)}</div>`).join("") : '<div class="faint">None</div>';
  const s = sheetOf(`<h2>Weekly summary</h2><p class="faint">${esc(w.from)} to ${esc(w.to)}</p>
    <div class="stats"><div class="stat"><b>${w.calls}</b><span>Calls</span></div><div class="stat"><b>${w.minutes}</b><span>Minutes</span></div><div class="stat"><b>${w.people}</b><span>People</span></div></div>
    ${proSec(`Promises I owe (${w.promises_me.length})`, rows(w.promises_me, (x) => `<b>${esc(x.who)}</b>: ${esc(x.what)}${x.due ? " (by " + esc(x.due) + ")" : ""}`))}
    ${proSec(`Promises owed to me (${w.promises_them.length})`, rows(w.promises_them, (x) => `<b>${esc(x.who)}</b>: ${esc(x.what)}`))}
    ${proSec(`Quotes waiting (${w.quotes_pending.length})`, rows(w.quotes_pending, (x) => `<b>${esc(x.who)}</b>: ${esc(x.no)} ${esc(x.status)}, ${x.days} day${x.days === 1 ? "" : "s"}`))}
    ${proSec(`Deals at risk (${w.at_risk.length})`, rows(w.at_risk, (x) => `<b>${esc(x.who)}</b>: ${esc(x.why)}`))}
    ${Object.keys(w.objections).length ? proSec("Objections heard", Object.entries(w.objections).map(([k, v]) => `<span class="chip red">${esc(PRO_KIND[k] || k)} ${v}</span>`).join(" ")) : ""}
    <div class="row" style="margin-top:12px"><button class="btn" id="wkMail">E-mail me this</button></div>`, true);
  $("#wkMail", s).onclick = async () => { try { const r = await api("POST", "/api/app/pro/weekly/email"); toast("Sent to " + r.sent_to); } catch (e) { toast(e.message); } };
}
function proWeeklyReminder() {
  if (typeof user === "undefined" || !user) return;
  const d = new Date(); d.setHours(9, 0, 0, 0);
  d.setDate(d.getDate() + ((8 - d.getDay()) % 7 || 7));  // the next Monday, 9:00
  native("remind", { id: "weekly", title: "Your weekly summary is ready", text: "Calls, promises, quotes and deals at risk.", at: d.getTime(), open: "weekly" }).catch(() => {});
}
window.__openPro = (what) => { if (what === "weekly") weeklySheet(); };
setTimeout(proWeeklyReminder, 6000);
setInterval(proWeeklyReminder, 6 * 3600 * 1000);

// ----- Settings: the business profile and where the data goes -----
async function businessSheet() {
  let w;
  try { w = await api("GET", "/api/app/pro/workspace"); } catch (e) { toast(e.message); return; }
  const swatches = ["#0078D4", "#4F46E5", "#8B5CF6", "#2EB67D", "#FF8A00", "#E5484D", "#0A1536"];
  let prof = w.profession;
  const s = sheetOf(`<h2>Business and integrations</h2>
    ${proSec("Your business (on quotes, invoices and decks)", `
      <input class="input" id="bzName" placeholder="Business name" value="${esc(w.business_name)}" />
      <input class="input" id="bzTag" placeholder="Tagline (optional)" value="${esc(w.tagline)}" style="margin-top:8px" />
      <input class="input" id="bzPhone" placeholder="Phone" value="${esc(w.phone)}" style="margin-top:8px" />
      <input class="input" id="bzEmail" placeholder="E-mail" value="${esc(w.email)}" style="margin-top:8px" />
      <input class="input" id="bzAddr" placeholder="Address" value="${esc(w.address)}" style="margin-top:8px" />
      <input class="input" id="bzTaxName" placeholder="Tax name: GST, VAT, Sales tax" value="${esc(w.tax_label)}" style="margin-top:8px" />
      <input class="input" id="bzGst" placeholder="Tax % (0 if none)" inputmode="decimal" value="${esc(w.gst_percent)}" style="margin-top:8px" />
      <div class="row" style="margin-top:8px;flex-wrap:wrap;align-items:center"><span class="grow">Currency</span>${["Rs", "$", "£", "€", "AED"].map((x) => `<button class="chip ${w.currency === x ? "blue" : ""}" data-bcur="${x}">${x === "Rs" ? "₹" : x}</button>`).join("")}</div>
      <div class="row" style="margin-top:8px;flex-wrap:wrap;align-items:center"><span class="grow">Dates</span>${[["DMY", "DD/MM/YYYY"], ["MDY", "MM/DD/YYYY"], ["ISO", "YYYY-MM-DD"]].map(([k, t]) => `<button class="chip ${w.date_format === k ? "blue" : ""}" data-bdf="${k}">${t}</button>`).join("")}</div>
      <input class="input" id="bzPay" placeholder="Payment link (https://…) added to quotes and messages" value="${esc(w.payment_link)}" style="margin-top:8px" />
      <div class="row" style="margin-top:8px;flex-wrap:wrap;align-items:center"><span class="faint">Colour</span>${swatches.map((x) => `<button data-sw="${x}" style="width:28px;height:28px;border-radius:50%;border:2px solid ${x === w.brand_color ? "#fff" : "transparent"};background:${x}"></button>`).join("")}</div>
      <div class="row" style="margin-top:8px;align-items:center"><span class="grow">Logo: <b id="bzLogoT">${w.logo ? "set ✓" : "not set"}</b></span><button class="btn small" id="bzLogo">Pick a logo</button>${w.logo ? '<button class="btn small ghost" id="bzLogoX">Remove</button>' : ""}</div>`)}
    ${proSec("Your profession", `<p class="muted" style="margin:0 0 6px">Sets the extra details written from each call (in a sheet of your Excel) and the style of your deck.</p><div class="row" style="flex-wrap:wrap;gap:6px">${w.professions.map((p) => `<button class="chip ${p.key === prof ? "blue" : ""}" data-prof="${p.key}">${esc(p.label)}</button>`).join("")}</div><div id="bzFields" class="faint" style="margin-top:6px"></div>`)}
    ${proSec("Send every call to a Google Sheet or a CRM", `<p class="muted" style="margin:0 0 6px">Paste a webhook address (Google Sheets script, Zapier, Make, a CRM). Each finished call is sent there.</p>
      <input class="input" id="bzHook" placeholder="https://…" value="${esc(w.webhook_url)}" /><div class="row" style="margin-top:8px;flex-wrap:wrap"><button class="btn small" id="bzTest">Send a test</button><button class="btn small ghost" id="bzScript">Copy the Google Sheets script</button></div>
      <p class="faint" style="margin-top:6px">Google Sheets: in a sheet open Extensions, Apps Script, paste the script, Deploy as a web app (anyone can open), and paste its address above.</p>`)}
    ${proSec("Export for your CRM", `<div class="row" style="flex-wrap:wrap"><button class="btn small ghost" data-crm="hubspot">HubSpot (CSV)</button><button class="btn small ghost" data-crm="zoho">Zoho (CSV)</button><button class="btn small ghost" data-crm="sheets">Google Sheets (CSV)</button></div>`)}
    <div class="row" style="margin-top:14px"><button class="btn primary" id="bzSave">Save</button></div>`, true);
  let color = w.brand_color, cur = w.currency, dfmt = w.date_format;
  s.querySelectorAll("[data-bcur]").forEach((b) => (b.onclick = () => { cur = b.dataset.bcur; s.querySelectorAll("[data-bcur]").forEach((x) => x.classList.toggle("blue", x === b)); }));
  s.querySelectorAll("[data-bdf]").forEach((b) => (b.onclick = () => { dfmt = b.dataset.bdf; s.querySelectorAll("[data-bdf]").forEach((x) => x.classList.toggle("blue", x === b)); }));
  const fieldsFor = () => { const p = w.professions.find((x) => x.key === prof); $("#bzFields", s).textContent = p && p.fields.length ? "Written from each call: " + p.fields.map((f) => f.label).join(", ") : "No extra details."; };
  fieldsFor();
  s.querySelectorAll("[data-prof]").forEach((b) => (b.onclick = () => { prof = b.dataset.prof; s.querySelectorAll("[data-prof]").forEach((x) => x.classList.toggle("blue", x === b)); fieldsFor(); }));
  s.querySelectorAll("[data-sw]").forEach((b) => (b.onclick = () => { color = b.dataset.sw; s.querySelectorAll("[data-sw]").forEach((x) => (x.style.borderColor = x === b ? "#fff" : "transparent")); }));
  $("#bzLogo", s).onclick = async () => { try { const r = await native("pickLogo"); if (r.done) { $("#bzLogoT", s).textContent = "set ✓"; toast("Logo saved."); } } catch (e) { toast(e.message); } };
  if ($("#bzLogoX", s)) $("#bzLogoX", s).onclick = async () => { try { await api("DELETE", "/api/app/pro/workspace/logo"); $("#bzLogoT", s).textContent = "not set"; toast("Logo removed."); } catch (e) { toast(e.message); } };
  const save = async () => api("PUT", "/api/app/pro/workspace", { profession: prof, business_name: $("#bzName", s).value, tagline: $("#bzTag", s).value, phone: $("#bzPhone", s).value, email: $("#bzEmail", s).value, address: $("#bzAddr", s).value,
    gst_percent: parseFloat($("#bzGst", s).value) || 0, tax_label: $("#bzTaxName", s).value, currency: cur, date_format: dfmt, payment_link: $("#bzPay", s).value, brand_color: color, webhook_url: $("#bzHook", s).value });
  $("#bzSave", s).onclick = async () => { try { await save(); s.__close(); toast("Saved."); } catch (e) { toast(e.message); } };
  $("#bzTest", s).onclick = async () => { try { await save(); const r = await api("POST", "/api/app/pro/workspace/webhook/test"); toast(r.ok ? "Sent. Check your sheet or CRM." : r.detail || "It did not work."); } catch (e) { toast(e.message); } };
  $("#bzScript", s).onclick = () => { native("copy", { text: w.sheetsScript }); toast("Script copied. Paste it in Apps Script."); };
  s.querySelectorAll("[data-crm]").forEach((b) => (b.onclick = async () => {
    try { const r = await native("saveUrl", { path: "/api/app/pro/export/crm?preset=" + b.dataset.crm, name: "Talkwise calls - " + b.dataset.crm + ".csv", mime: "text/csv" }); toast("Saved in " + r.where); await native("openFile", { uri: r.uri, mime: r.mime }).catch(() => {}); } catch (e) { toast(e.message); }
  }));
}

// ----- the recording notice: asked once, kept with the date; and a message to send people -----
const PRO_NOTICE_MSG = "Hi, just so you know, I record my calls so I can take accurate notes. Please tell me if you would rather I didn't.";
const PRO_REGIONS = {
  us: ["United States", "Some states (for example California, Florida, Illinois and Washington) need everyone on the call to agree. Tell the other person at the start that the call is recorded, and wait for their OK."],
  uk: ["United Kingdom", "A business may record calls for lawful reasons but must tell people, and look after the recording under UK GDPR. Say at the start that the call is recorded."],
  eu: ["European Union", "Tell people before you record and have a lawful reason (GDPR). They can ask you to delete the recording and notes."],
  in: ["India", "Tell the other person that you record the call. Recording without their knowledge can break their privacy."],
  ca: ["Canada", "You may record a call you take part in, but if you use it for business you must tell people and look after it under privacy law (PIPEDA or your province's law). Say at the start that the call is recorded."],
  au: ["Australia and New Zealand", "The rules differ by state or territory, and in many places everyone on a private call must agree to be recorded. Say at the start that the call is recorded and wait for a yes."],
  other: ["Somewhere else", "Rules differ by country. Always tell people that the call is recorded."],
};
function proGuessRegion() { if (window.__countryGroup && PRO_REGIONS[window.__countryGroup]) return window.__countryGroup; const l = (navigator.language || "").toLowerCase(); return l.endsWith("-us") ? "us" : l.endsWith("-gb") ? "uk" : l.endsWith("-in") || l.startsWith("ta") || l.startsWith("hi") ? "in" : "other"; }
async function proConsentGate() {
  if (typeof user === "undefined" || !user || document.querySelector(".sheet")) return;
  let w;
  try { w = await api("GET", "/api/app/pro/workspace"); } catch (e) { return; }
  if ((w.consent || {}).accepted_at && (w.consent.version || 0) >= w.consentVersion) return;
  proNoticeSheet();
}
function proNoticeSheet(prefer) {
  let region = prefer || proGuessRegion();
  const s = sheetOf(`<h2>Before you record calls</h2><p class="muted" style="margin:6px 0 8px">Talkwise writes notes from your recorded calls. The law on recording depends on where you and the other person are. Choose your region:</p>
    <div class="row" style="flex-wrap:wrap;gap:6px">${Object.entries(PRO_REGIONS).map(([k, v]) => `<button class="chip ${k === region ? "blue" : ""}" data-rg="${k}">${esc(v[0])}</button>`).join("")}</div>
    <div class="glass pad" id="rgText" style="margin-top:10px"></div>
    <p class="muted" style="margin:10px 0 4px"><b>What to say at the start of a call:</b></p><div class="glass pad">“I record my calls so I can take accurate notes. Is that OK?”</div>
    <p class="faint" style="margin-top:8px">This is general guidance, not legal advice. If you are unsure, ask a lawyer.</p>
    <div class="row" style="margin-top:12px"><button class="btn primary" id="rgYes">I understand and will tell people</button></div>`, true);
  s.onclick = null;  // it is closed only by answering (a tap outside does not close it)
  const show = () => { $("#rgText", s).textContent = PRO_REGIONS[region][1]; s.querySelectorAll("[data-rg]").forEach((x) => x.classList.toggle("blue", x.dataset.rg === region)); };
  s.querySelectorAll("[data-rg]").forEach((b) => (b.onclick = () => { region = b.dataset.rg; show(); }));
  show();
  $("#rgYes", s).onclick = async () => { try { await api("PUT", "/api/app/pro/consent", { region }); s.__close(); toast("Thank you. You can change this in Settings, Privacy and your data."); } catch (e) { toast(e.message); } };
}
setTimeout(proConsentGate, 3500);
document.addEventListener("visibilitychange", () => { if (!document.hidden) setTimeout(proConsentGate, 1500); });

// ----- Settings: privacy and your data -----
async function privacySheet() {
  let w;
  try { w = await api("GET", "/api/app/pro/workspace"); } catch (e) { toast(e.message); return; }
  const c = w.consent || {};
  const s = sheetOf(`<h2>Privacy and your data</h2>
    ${proSec("Where your data is kept", `<p class="muted" style="margin:0">On the Talkwise server, a cloud server on Render, encrypted. Only your account can read it. Recordings are deleted from the server as soon as they are turned into text. Notes, files and Excel are removed automatically after 90 days, or when you delete them.</p>`)}
    ${proSec("Who helps process it", `<p class="muted" style="margin:0">Groq turns the speech into text and helps write notes. Anthropic's Claude helps with some notes. Your location is shared only with the people you connect with, and you can pause it at any time.</p>`)}
    ${proSec("Recording notice", `<p class="muted" style="margin:0 0 6px">${c.accepted_at ? "Confirmed on " + esc(c.accepted_at.slice(0, 10)) + " for " + esc((PRO_REGIONS[c.region] || ["?"])[0]) + "." : "Not confirmed yet."}</p><div class="row" style="flex-wrap:wrap"><button class="btn small" id="pvNotice">${c.accepted_at ? "Change" : "Confirm now"}</button><button class="btn small ghost" id="pvCopy">Copy the notice message</button></div>`)}
    ${proSec("Your data", `<div class="row" style="flex-wrap:wrap"><button class="btn small ghost" id="pvExport">Export all my calls (CSV)</button><button class="btn small ghost" id="pvClients">Delete one client's data</button></div>
      <p class="faint" style="margin:10px 0 6px">Delete everything: every call, file, Excel and recap. It cannot be undone. Type DELETE to confirm.</p>
      <div class="row"><input class="input grow" id="pvWord" placeholder="DELETE" autocapitalize="characters" /><button class="btn small ghost" id="pvAll" style="color:#DC2626">Delete all</button></div>`)}`, true);
  $("#pvNotice", s).onclick = () => { s.__close(); proNoticeSheet((w.consent || {}).region); };
  $("#pvCopy", s).onclick = () => { native("copy", { text: PRO_NOTICE_MSG }); toast("Copied. Paste it in a message to the person."); };
  $("#pvExport", s).onclick = async () => { try { const f = await native("saveUrl", { path: "/api/app/pro/export/crm?preset=sheets", name: "Talkwise calls.csv", mime: "text/csv" }); toast("Saved in " + f.where); await native("openFile", { uri: f.uri, mime: f.mime }).catch(() => {}); } catch (e) { toast(e.message); } };
  $("#pvClients", s).onclick = () => { s.__close(); clientsSheet(); };
  $("#pvAll", s).onclick = async () => {
    if ($("#pvWord", s).value.trim() !== "DELETE") { toast("Type DELETE first."); return; }
    try { const r = await api("DELETE", "/api/app/pro/data", { confirm: "DELETE" }); s.__close(); loadCalls(); toast("Deleted " + r.deleted_calls + " call" + (r.deleted_calls === 1 ? "" : "s") + " and all their files."); } catch (e) { toast(e.message); }
  };
}

// ----- Settings: recap card over the call screen (Android) -----
async function recapSheet() {
  let st;
  try { st = await native("recapState"); } catch (e) { toast("This works only in the Android app."); return; }
  const s = sheetOf(`<h2>Recap when a call starts</h2><p class="muted" style="margin:6px 0 10px">When someone you have talked to before rings you (or you call them), a small card appears over the call screen: what is still open with them and a line to start with.</p>
    <div class="setrow"><div class="t"><b>1. See who is calling</b><small>${st.phone && st.callLog ? "Allowed ✓" : "Needs the phone and call log permissions."}</small></div><button class="btn small" id="rcPerm" ${st.phone && st.callLog ? "disabled" : ""}>Allow</button></div>
    <div class="setrow"><div class="t"><b>2. Show over other apps</b><small>${st.overlay ? "Allowed ✓" : "Switch on 'Display over other apps' for Talkwise, then come back."}</small></div><button class="btn small" id="rcOver" ${st.overlay ? "disabled" : ""}>Allow</button></div>
    <div class="setrow"><div class="t"><b>Show the recap</b><small>Only for people you have talked to before.</small></div><button class="switch ${st.on ? "on" : ""}" id="rcOn" aria-label="Show the recap"></button></div>
    <p class="faint" style="margin-top:8px">Only on Android. iPhone does not let any app show anything over a call. On some phones (Xiaomi, Oppo, Vivo, Samsung) also allow "Pop-up windows while running in the background" in the phone's app settings for Talkwise.</p>`, true);
  $("#rcPerm", s).onclick = async () => { try { await native("recapPerms"); } catch (e) { toast(e.message); } s.__close(); recapSheet(); };
  $("#rcOver", s).onclick = async () => { await native("recapOverlay"); toast("Switch it on for Talkwise, then come back."); };
  $("#rcOn", s).onclick = async () => {
    const want = !st.on;
    if (want && !(st.phone && st.callLog && st.overlay)) { toast("Allow steps 1 and 2 first."); return; }
    try { await native("setRecap", { on: want }); toast(want ? "The recap will appear when a known person calls." : "The recap is off."); } catch (e) { toast(e.message); }
    s.__close(); recapSheet();
  };
}
const proOpenOld = window.__openPro;
window.__openPro = (what) => { if (what && what.startsWith("client:")) clientSheet(what.slice(7)); else proOpenOld(what); };
