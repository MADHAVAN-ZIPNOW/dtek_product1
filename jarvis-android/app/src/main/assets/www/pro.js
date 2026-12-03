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
  if ((q.items || []).length || q.needed) {
    const sub = (q.items || []).reduce((s, i) => s + i.qty * i.price, 0);
    h += proSec("💰 Quote", ((q.items || []).length ? (q.items || []).map((i) => `<div class="line"><div class="n">${esc(i.description)}<small>${i.qty} × ${i.price ? rupee(i.price) : "price not said"}</small></div><div>${i.price ? rupee(i.qty * i.price) : "–"}</div></div>`).join("") +
      `<div class="line"><div class="n"><b>Total before tax</b></div><b>${rupee(sub)}</b></div>` : `<p class="faint">A quote was asked for, but no items were found. Tap Edit quote to add them.</p>`) +
      `<div class="row" style="margin-top:8px;flex-wrap:wrap"><button class="btn small" id="qEdit">Edit quote</button><button class="btn small primary" id="qMake">${q.no ? "Update Word quote" : "Make Word quote"}</button>${(q.items || []).some((i) => i.price) ? '<button class="btn small ghost" id="qInvoice">Make invoice</button>' : ""}</div>` +
      (q.no ? `<div class="row" style="margin-top:8px;flex-wrap:wrap;align-items:center"><span class="faint">${esc(q.no)} ·</span>${["draft", "sent", "accepted", "lost"].map((s) => `<button class="chip ${q.status === s ? "blue" : ""}" data-qs="${s}">${s[0].toUpperCase() + s.slice(1)}</button>`).join("")}${q.status === "invoiced" ? '<span class="chip green">Invoiced</span>' : ""}</div>
        <div class="row" style="margin-top:8px"><button class="btn small ghost" id="qChase">Write a chase message</button></div>` : ""));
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
  if ($("#qEdit", s)) $("#qEdit", s).onclick = () => quoteSheet(c, id, reload);
  if ($("#qMake", s)) $("#qMake", s).onclick = async () => {
    const items = (c.quote.items || []).map((i) => ({ description: i.description, qty: i.qty, price: i.price }));
    if (!items.length) { toast("Add the items first (Edit quote)."); return; }
    try { toast("Making the quote…"); await api("PUT", `/api/app/pro/calls/${id}/quote`, { items, notes: c.quote.notes || "" }); close(); loadCalls(); await openCall(id); await file("quote").catch(() => {}); } catch (e) { toast(e.message); }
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
  const items = (c.quote.items || []).map((i) => ({ ...i }));
  if (!items.length) items.push({ description: "", qty: 1, price: 0 });
  const s = sheetOf(`<h2>Quote</h2><p class="muted" style="margin:6px 0 8px">Check the items and prices from the call, then save.</p><div id="qRows"></div>
    <div class="row" style="margin-top:8px"><button class="btn small ghost" id="qAdd">+ Add item</button></div>
    <textarea class="input" id="qNotes" rows="2" placeholder="Notes for the client (optional)" style="margin-top:10px">${esc(c.quote.notes || "")}</textarea>
    <div class="row" style="margin-top:12px"><button class="btn primary" id="qSave">Save and make the Word quote</button></div>`, true);
  const draw = () => {
    $("#qRows", s).innerHTML = items.map((i, n) => `<div class="glass pad" style="margin-top:8px"><input class="input" data-d="${n}" placeholder="Item or work" value="${esc(i.description)}" />
      <div class="row" style="margin-top:6px"><input class="input" data-q="${n}" inputmode="decimal" placeholder="Qty" value="${i.qty}" style="max-width:90px" /><input class="input grow" data-p="${n}" inputmode="decimal" placeholder="Price each (₹)" value="${i.price || ""}" /><button class="btn small ghost" data-x="${n}" style="color:#FF8A8E">✕</button></div></div>`).join("");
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
  sheetOf(`<h2>${esc(p.name)}</h2><p class="muted" style="margin:4px 0 8px">${esc(r.headline || "")}</p>
    ${r.open_items && r.open_items.length ? proSec("Still open", list(r.open_items)) : ""}
    ${p.promises.length ? proSec("Promises not done yet", p.promises.map((x) => `<div style="margin:3px 0">• <b>${x.who === "me" ? "You" : esc(p.name)}</b>: ${esc(x.what)}${x.due ? " (by " + esc(x.due) + ")" : ""}</div>`).join("")) : ""}
    ${r.history && r.history.length ? proSec("History", list(r.history)) : ""}
    ${r.notes && r.notes.length ? proSec("What they care about", list(r.notes)) : ""}
    ${r.opening ? proSec("You could start with", `<div class="glass pad">${esc(r.opening)}</div>`) : ""}
    ${p.language ? `<p class="faint" style="margin-top:8px">Messages to them: ${esc(p.language)}</p>` : ""}
    ${proSec("Earlier calls", p.history.map((h) => `<button class="glass call" data-call="${esc(h.id)}" style="margin-top:6px"><div class="title">${esc(h.title || "Call")}</div><div class="faint">${esc(h.date)}</div></button>`).join(""))}`, true)
    .querySelectorAll("[data-call]").forEach((b) => (b.onclick = () => { document.querySelectorAll(".sheet").forEach((x) => x.__close && x.__close()); openCall(b.dataset.call); }));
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
  const swatches = ["#0078D4", "#2F7DFF", "#8B5CF6", "#2EB67D", "#FF8A00", "#E5484D", "#0A1536"];
  let prof = w.profession;
  const s = sheetOf(`<h2>Business and integrations</h2>
    ${proSec("Your business (on quotes, invoices and decks)", `
      <input class="input" id="bzName" placeholder="Business name" value="${esc(w.business_name)}" />
      <input class="input" id="bzTag" placeholder="Tagline (optional)" value="${esc(w.tagline)}" style="margin-top:8px" />
      <input class="input" id="bzPhone" placeholder="Phone" value="${esc(w.phone)}" style="margin-top:8px" />
      <input class="input" id="bzEmail" placeholder="E-mail" value="${esc(w.email)}" style="margin-top:8px" />
      <input class="input" id="bzAddr" placeholder="Address" value="${esc(w.address)}" style="margin-top:8px" />
      <input class="input" id="bzGst" placeholder="GST % (0 if none)" inputmode="decimal" value="${esc(w.gst_percent)}" style="margin-top:8px" />
      <input class="input" id="bzPay" placeholder="Payment link (https://…) added to quotes and messages" value="${esc(w.payment_link)}" style="margin-top:8px" />
      <div class="row" style="margin-top:8px;flex-wrap:wrap;align-items:center"><span class="faint">Colour</span>${swatches.map((x) => `<button data-sw="${x}" style="width:28px;height:28px;border-radius:50%;border:2px solid ${x === w.brand_color ? "#fff" : "transparent"};background:${x}"></button>`).join("")}</div>
      <div class="row" style="margin-top:8px;align-items:center"><span class="grow">Logo: <b id="bzLogoT">${w.logo ? "set ✓" : "not set"}</b></span><button class="btn small" id="bzLogo">Pick a logo</button>${w.logo ? '<button class="btn small ghost" id="bzLogoX">Remove</button>' : ""}</div>`)}
    ${proSec("Your profession", `<p class="muted" style="margin:0 0 6px">Sets the extra details written from each call (in a sheet of your Excel) and the style of your deck.</p><div class="row" style="flex-wrap:wrap;gap:6px">${w.professions.map((p) => `<button class="chip ${p.key === prof ? "blue" : ""}" data-prof="${p.key}">${esc(p.label)}</button>`).join("")}</div><div id="bzFields" class="faint" style="margin-top:6px"></div>`)}
    ${proSec("Send every call to a Google Sheet or a CRM", `<p class="muted" style="margin:0 0 6px">Paste a webhook address (Google Sheets script, Zapier, Make, a CRM). Each finished call is sent there.</p>
      <input class="input" id="bzHook" placeholder="https://…" value="${esc(w.webhook_url)}" /><div class="row" style="margin-top:8px;flex-wrap:wrap"><button class="btn small" id="bzTest">Send a test</button><button class="btn small ghost" id="bzScript">Copy the Google Sheets script</button></div>
      <p class="faint" style="margin-top:6px">Google Sheets: in a sheet open Extensions, Apps Script, paste the script, Deploy as a web app (anyone can open), and paste its address above.</p>`)}
    ${proSec("Export for your CRM", `<div class="row" style="flex-wrap:wrap"><button class="btn small ghost" data-crm="hubspot">HubSpot (CSV)</button><button class="btn small ghost" data-crm="zoho">Zoho (CSV)</button><button class="btn small ghost" data-crm="sheets">Google Sheets (CSV)</button></div>`)}
    <div class="row" style="margin-top:14px"><button class="btn primary" id="bzSave">Save</button></div>`, true);
  let color = w.brand_color;
  const fieldsFor = () => { const p = w.professions.find((x) => x.key === prof); $("#bzFields", s).textContent = p && p.fields.length ? "Written from each call: " + p.fields.map((f) => f.label).join(", ") : "No extra details."; };
  fieldsFor();
  s.querySelectorAll("[data-prof]").forEach((b) => (b.onclick = () => { prof = b.dataset.prof; s.querySelectorAll("[data-prof]").forEach((x) => x.classList.toggle("blue", x === b)); fieldsFor(); }));
  s.querySelectorAll("[data-sw]").forEach((b) => (b.onclick = () => { color = b.dataset.sw; s.querySelectorAll("[data-sw]").forEach((x) => (x.style.borderColor = x === b ? "#fff" : "transparent")); }));
  $("#bzLogo", s).onclick = async () => { try { const r = await native("pickLogo"); if (r.done) { $("#bzLogoT", s).textContent = "set ✓"; toast("Logo saved."); } } catch (e) { toast(e.message); } };
  if ($("#bzLogoX", s)) $("#bzLogoX", s).onclick = async () => { try { await api("DELETE", "/api/app/pro/workspace/logo"); $("#bzLogoT", s).textContent = "not set"; toast("Logo removed."); } catch (e) { toast(e.message); } };
  const save = async () => api("PUT", "/api/app/pro/workspace", { profession: prof, business_name: $("#bzName", s).value, tagline: $("#bzTag", s).value, phone: $("#bzPhone", s).value, email: $("#bzEmail", s).value, address: $("#bzAddr", s).value,
    gst_percent: parseFloat($("#bzGst", s).value) || 0, payment_link: $("#bzPay", s).value, brand_color: color, webhook_url: $("#bzHook", s).value });
  $("#bzSave", s).onclick = async () => { try { await save(); s.__close(); toast("Saved."); } catch (e) { toast(e.message); } };
  $("#bzTest", s).onclick = async () => { try { await save(); const r = await api("POST", "/api/app/pro/workspace/webhook/test"); toast(r.ok ? "Sent. Check your sheet or CRM." : r.detail || "It did not work."); } catch (e) { toast(e.message); } };
  $("#bzScript", s).onclick = () => { native("copy", { text: w.sheetsScript }); toast("Script copied. Paste it in Apps Script."); };
  s.querySelectorAll("[data-crm]").forEach((b) => (b.onclick = async () => {
    try { const r = await native("saveUrl", { path: "/api/app/pro/export/crm?preset=" + b.dataset.crm, name: "DTEK calls - " + b.dataset.crm + ".csv", mime: "text/csv" }); toast("Saved in " + r.where); await native("openFile", { uri: r.uri, mime: r.mime }).catch(() => {}); } catch (e) { toast(e.message); }
  }));
}
