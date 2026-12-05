// ---------- Orders (waiter mode): the phone listens, orders build up per table, the bill prints on a Bluetooth printer ----------
ICON.orders = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 3h16v18l-3-2-3 2-3-2-3 2-4-2z"/><path d="M8 8h8M8 12h8M8 16h5"/></svg>';

let curSym = "₹";
const symOf = (c) => (!c || c === "Rs" ? "₹" : c);
const rupee = (n) => curSym + Number(n || 0).toLocaleString(curSym === "₹" ? "en-IN" : undefined, { minimumFractionDigits: 0, maximumFractionDigits: 2 });
let ordersBusy = false, ordersSig = "", lastState = null, autoPrinted = new Set(), menuPromptShown = false;

async function renderOrders() {
  const c = $("#content");
  c.style.cssText = "";
  c.innerHTML = `<div class="glass pad" id="shift"></div><div id="tables"></div>
    <div class="glass pad" style="margin-top:12px"><b>Type an order</b><small class="faint" style="display:block;margin:2px 0 8px">The same as saying it. Example: table 5, two butter naan</small>
      <form id="typeForm" class="row"><input class="input grow" id="typeText" placeholder="table 5, two butter naan" autocomplete="off" /><button class="btn small primary" type="submit">Send</button></form></div>
    <div class="glass pad" id="setup" style="margin-top:12px"></div><div class="glass pad" id="today" style="margin-top:12px"></div>`;
  $("#typeForm").onsubmit = async (e) => {
    e.preventDefault();
    const t = $("#typeText").value.trim();
    if (!t) return;
    $("#typeText").value = "";
    try { const r = await api("POST", "/api/app/restaurant/say", { text: t }); toast(r.changes.length ? r.changes.join(", ") : "Nothing to add from that."); lastState = r.state; drawTables(); } catch (err) { toast(err.message); }
  };
  menuPromptShown = false;
  ordersSig = "";
  await drawOrders();
  if (lastState && !lastState.menuCount) menuPrompt();  // no menu yet: ask for one straight away
  let tick = 0;
  pollTimer = setInterval(() => { if (document.hidden || tab !== "orders" || sheetOpen) return; tick++; if ((lastState && lastState.heard && lastState.heard.some((x) => x.status === "working")) || tick % 2 === 0) drawOrders(); }, 1000);  // every 2 s, every second while a spoken order is being read; the screen is only redrawn when something changed
}

async function drawOrders() {
  if (tab !== "orders" || ordersBusy || !$("#shift")) return;
  ordersBusy = true;
  try {
    const [st, sh] = await Promise.all([api("GET", "/api/app/restaurant/state"), native("shiftState")]);
    const sig = JSON.stringify([st, sh, Math.floor(Date.now() / 60000)]);
    if (sig === ordersSig && $("#tables").firstChild) { ordersBusy = false; return; }  // nothing changed: leave the screen alone (no flicker, no lost taps, no wasted work)
    ordersSig = sig;
    lastState = st;
    curSym = symOf(st.profile.currency);
    drawShift(sh);
    drawTables();
    drawSetup(st, sh);
    drawToday(st);
    autoPrint(st);
  } catch (e) { if ($("#tables")) $("#tables").innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
  ordersBusy = false;
}

function drawShift(sh) {
  const ago = sh.lastAt ? Math.round((Date.now() - sh.lastAt) / 1000) : 0;
  $("#shift").innerHTML = `<div class="shift"><div class="t"><b>${sh.on ? '<span class="pulse"></span>Listening for orders' : "Waiter mode is off"}</b>
      <small>${sh.on ? "Keep the phone in your pocket, even locked. Say <b>table 5</b>, then the order. Say <b>bill</b> when they finish." : "Tap Start shift. The phone then listens for table numbers and orders."}</small>
      ${sh.last ? `<small style="margin-top:6px">Last: ${esc(sh.last)}${sh.lastAt ? " · " + (ago < 60 ? "just now" : Math.round(ago / 60) + " min ago") : ""}</small>` : ""}
      ${heardList()}</div>
    <button class="switch ${sh.on ? "on" : ""}" id="shiftSw" aria-label="Shift"></button></div>`;
  $("#shiftSw").onclick = async () => {
    try {
      if (!sh.on) {
        if (lastState && !lastState.menuCount) { menuPrompt(); return; }  // the app needs a menu to know the dishes and prices
        const p = await native("restPerms");
        if (!p.mic) { toast("The microphone must be allowed."); return; }
        await native("shiftStart");
        toast("Shift started. The phone is listening.");
      } else { await native("shiftStop"); toast("Shift ended."); }
    } catch (e) { toast(e.message); }
    drawOrders();
  };
}

function drawTables() {
  const box = $("#tables");
  if (!box || !lastState) return;
  const open = lastState.open;
  if (!open.length) { box.innerHTML = `<div class="glass empty" style="margin-top:12px"><p><b>No open tables.</b></p><p>Say "table 5" and then the order. Each table gets its own bill.</p></div>`; return; }
  box.innerHTML = open.map((o) => `<div class="glass pad table" data-id="${o.id}">
      <div class="head"><b>${o.table ? "Table " + o.table : "New order"}${lastState.current === o.id ? ' <span class="chip blue">listening here</span>' : ""}</b>${o.bill_requested ? '<span class="bill-req">Bill asked</span>' : ""}<span class="amt">${rupee(o.totals.total)}</span></div>
      ${o.items.map((i) => `<div class="line"><div class="n"><a class="fix" data-fix="${esc(i.name)}">${esc(i.name)} ✎</a>${i.note ? `<small>${esc(i.note)}</small>` : ""}${i.known ? "" : `<small class="warn">Not on the menu: add it to the menu Excel</small>`}</div>
        <div class="qty"><button data-q="-1" data-n="${esc(i.name)}">−</button><span>${i.qty}</span><button data-q="1" data-n="${esc(i.name)}">+</button></div><div style="min-width:64px;text-align:right">${rupee(i.qty * i.price)}</div></div>`).join("") || `<div class="faint" style="padding:8px 0">Nothing ordered yet.</div>`}
      <div class="row" style="margin-top:10px;flex-wrap:wrap"><button class="btn small" data-kot="${o.id}">Kitchen slip</button><button class="btn small ${o.bill_requested ? "primary" : "green"}" data-bill="${o.id}">Bill and print</button>
        <button class="btn small ${o.table ? "ghost" : "primary"}" data-name="${o.id}" data-t="${o.table}">${o.table ? "Change table" : "Set table (optional)"}</button><button class="btn small ghost" data-cancel="${o.id}" style="color:#DC2626">Cancel</button></div></div>`).join("");
  box.querySelectorAll("[data-q]").forEach((b) => (b.onclick = async () => {
    const id = b.closest(".table").dataset.id, o = lastState.open.find((x) => x.id === id), line = o && o.items.find((i) => i.name === b.dataset.n);
    if (!line) return;
    try { await api("PUT", `/api/app/restaurant/orders/${id}/item`, { name: line.name, qty: Math.max(0, line.qty + Number(b.dataset.q)) }); } catch (e) { toast(e.message); }
    ordersBusy = false; drawOrders();
  }));
  box.querySelectorAll("[data-fix]").forEach((b) => (b.onclick = () => fixSheet(b.closest(".table").dataset.id, b.dataset.fix)));
  box.querySelectorAll("[data-kot]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try { const out = await api("POST", `/api/app/restaurant/orders/${b.dataset.kot}/kot`); await native("printBill", { lines: out.lines }); toast("Sent to the kitchen: " + out.kot.items.map((i) => i.qty + " " + i.name).join(", ")); } catch (e) { toast(e.message); }
    b.disabled = false;
  }));
  box.querySelectorAll("[data-bill]").forEach((b) => (b.onclick = () => billSheet(b.dataset.bill)));
  box.querySelectorAll("[data-name]").forEach((b) => (b.onclick = () => {
    const s = sheetOf(`<h2>Table number</h2><input class="input" id="tbNo" inputmode="numeric" maxlength="3" placeholder="5" value="${b.dataset.t !== "0" ? esc(b.dataset.t) : ""}" style="margin-top:10px;font-size:22px;text-align:center" />
      <div class="row" style="margin-top:12px"><button class="btn primary" id="tbOk">Save</button></div>`);
    $("#tbOk", s).onclick = async () => {
      const n = parseInt($("#tbNo", s).value, 10);
      if (!n) { toast("Type the table number."); return; }
      try { await api("PUT", `/api/app/restaurant/orders/${b.dataset.name}/table`, { table: n }); s.__close(); } catch (e) { toast(e.message); }
      ordersBusy = false; drawOrders();
    };
  }));
  box.querySelectorAll("[data-cancel]").forEach((b) => (b.onclick = async () => {
    if (!b.dataset.sure) { b.dataset.sure = "1"; b.textContent = "Tap again to cancel"; setTimeout(() => { delete b.dataset.sure; b.textContent = "Cancel"; }, 3000); return; }  // two taps: no accidental cancel
    try { await api("DELETE", `/api/app/restaurant/orders/${b.dataset.cancel}`); } catch (e) { toast(e.message); }
    ordersBusy = false; drawOrders();
  }));
}

function drawSetup(st, sh) {
  $("#setup").innerHTML = `<b>Setup</b>
    <div class="setrow"><div class="t"><b>Menu and prices</b><small>${menuLine(st)}</small></div></div>
    <div class="row" style="padding:0 0 12px;flex-wrap:wrap"><button class="btn small primary" id="indianMenu">Use the Indian menu</button><button class="btn small" id="upMenu">Upload</button></div>
    <div class="setrow"><div class="t"><b>Bill printer</b><small>${sh.printerSet ? "Printing to: " + esc(sh.printer) : "No printer chosen. Pair it in Bluetooth settings first, then choose it here."}</small></div><button class="btn small" id="pickPrinter">Choose</button></div>
    <div class="setrow"><div class="t"><b>Print the bill by itself</b><small>When someone says "bill", the bill prints at once.</small></div><button class="switch ${st.profile.auto_print ? "on" : ""}" id="autoSw" aria-label="Print the bill by itself"></button></div>
    <div class="setrow"><div class="t"><b>Restaurant on the bill</b><small>${esc(st.profile.name)} · ${esc(st.profile.tax_label || "GST")} ${st.profile.gst_percent}% · ${st.profile.paper === 32 ? "58 mm" : "80 mm"} paper</small></div><button class="btn small" id="editProfile">Edit</button></div>
    <p class="faint" style="margin-top:8px">Customers' voices are not saved: only the orders are. Please tell your customers the phone listens for orders.</p>`;
  $("#upMenu").onclick = uploadSheet;
  $("#indianMenu").onclick = useIndianMenu;
  $("#pickPrinter").onclick = printerSheet;
  $("#autoSw").onclick = async () => { try { await api("PUT", "/api/app/restaurant/profile", { auto_print: !st.profile.auto_print }); } catch (e) { toast(e.message); } ordersBusy = false; drawOrders(); };
  $("#editProfile").onclick = () => profileSheet(st.profile);
}

function drawToday(st) {
  const t = st.today;
  $("#today").innerHTML = `<b>Today</b><div class="stats"><div class="stat"><b>${t.bills}</b><span>Bills</span></div><div class="stat"><b>${rupee(t.total)}</b><span>Sales</span></div></div>
    ${t.recent.map((r) => `<div class="setrow"><div class="t"><b>${esc(r.no)}</b><small>${r.table ? "Table " + r.table : "No table"} · ${esc(r.time)}</small></div><b>${rupee(r.total)}</b><button class="btn small ghost" data-re="${r.id}">Reprint</button></div>`).join("")}`;
  $("#today").querySelectorAll("[data-re]").forEach((b) => (b.onclick = () => billSheet(b.dataset.re, true)));
}

// the bill as a card on the screen (the same bill goes to the Bluetooth printer as plain lines)
function billCard(b) {
  const r = b.restaurant;
  curSym = symOf(b.currency);
  const tax = b.gst_percent ? ((b.tax_label || "GST").toUpperCase() === "GST"
    ? `<div><span>CGST ${b.gst_percent / 2}%</span><span>${b.cgst.toFixed(2)}</span></div><div><span>SGST ${b.gst_percent / 2}%</span><span>${b.sgst.toFixed(2)}</span></div>`
    : `<div><span>${esc(b.tax_label)} ${b.gst_percent}%</span><span>${(b.cgst + b.sgst).toFixed(2)}</span></div>`) : "";
  return `<div class="billcard"><div class="bc-head"><h3>${esc(r.name)}</h3>${r.tagline ? `<p class="tg">${esc(r.tagline)}</p>` : ""}
      ${[r.address, r.phone ? "Ph " + r.phone : ""].filter(Boolean).length ? `<p>${esc([r.address, r.phone ? "Ph " + r.phone : ""].filter(Boolean).join(" · "))}</p>` : ""}${r.gstin ? `<p>GSTIN ${esc(r.gstin)}</p>` : ""}</div>
    <div class="bc-meta"><div><span>Bill</span><b>${esc(b.no)}</b></div><div><span>Table</span><b>${b.table || "-"}</b></div><div><span>${esc(b.date)}</span><b>${esc(b.time)}</b></div></div>
    <div class="bc-items">${b.items.map((i) => `<div class="bc-it"><div class="q">${i.qty}×</div><div class="nm"><b>${esc(i.name)}</b>${i.note ? `<small>${esc(i.note)}</small>` : ""}<small>${rupee(i.price)} each</small></div><div class="am">${Number(i.amount).toFixed(2)}</div></div>`).join("")}</div>
    <div class="bc-sum"><div><span>Sub total</span><span>${b.subtotal.toFixed(2)}</span></div>${tax}
      ${b.round_off ? `<div><span>Round off</span><span>${b.round_off > 0 ? "+" : ""}${b.round_off.toFixed(2)}</span></div>` : ""}</div>
    <div class="bc-total"><span>TOTAL</span><span>${rupee(b.total)}</span></div><div class="bc-foot">${esc(r.footer || "Thank you! Please visit again.")}</div></div>`;
}

// the bill: made once, shown on screen, printed on the Bluetooth printer
async function billSheet(id, reprint) {
  let out;
  try { out = await api(reprint ? "GET" : "POST", `/api/app/restaurant/orders/${id}/bill`); } catch (e) { toast(e.message); return; }
  const s = sheetOf(`${billCard(out.bill)}
    <div class="row" style="margin-top:12px"><button class="btn primary" id="prt">Print</button><button class="btn ghost" id="cls">Close</button></div>`, true);
  const print = async () => { try { await native("printBill", { lines: out.lines }); toast("Printed."); } catch (e) { toast(e.message); } };
  $("#prt", s).onclick = print;
  $("#cls", s).onclick = () => s.__close();
  if (!reprint) { autoPrinted.add(id); print(); }  // the bill prints as soon as it is made; the screen shows it too
  ordersBusy = false;
}

// "bill" was said and auto print is on: finish the table and print without a tap
async function autoPrint(st) {
  if (document.querySelector(".sheet")) return;
  const o = st.open.find((x) => x.bill_requested && x.items.length && !autoPrinted.has(x.id));
  if (!o) return;
  autoPrinted.add(o.id);
  if (!st.profile.auto_print) {  // the bill was asked for by voice: say so on the screen, and let the waiter finish it with one tap
    const s = sheetOf(`<h2>${o.table ? "Table " + o.table : "A table"} asked for the bill</h2><p class="muted" style="margin:6px 0 4px">${o.items.length} item${o.items.length === 1 ? "" : "s"} · ${rupee(o.totals.total)}</p>
      <div class="row" style="margin-top:12px"><button class="btn primary" id="askYes">Bill and print</button><button class="btn ghost" id="askNo">Not yet</button></div>`);
    $("#askYes", s).onclick = () => { s.__close(); billSheet(o.id); };
    $("#askNo", s).onclick = () => s.__close();
    native("ring", { on: false }).catch(() => {});
    return;
  }
  try {
    const out = await api("POST", `/api/app/restaurant/orders/${o.id}/bill`);
    await native("printBill", { lines: out.lines });
    toast(`${out.bill.no} printed (${o.table ? "Table " + o.table : "no table"}).`);
  } catch (e) { toast(e.message); }
}

async function printerSheet() {
  let p;
  try { p = await native("printers"); if (!p.allowed) { await native("restPerms"); p = await native("printers"); } } catch (e) { toast(e.message); return; }
  const s = sheetOf(`<h2>Choose the printer</h2><p class="muted" style="margin:6px 0 10px">Switch the printer on and pair it in the phone's Bluetooth settings (usually PIN 0000 or 1234). Then pick it here.</p>
    ${p.devices.length ? p.devices.map((d) => `<button class="glass call" data-a="${esc(d.address)}" data-n="${esc(d.name)}" style="margin-top:8px"><div class="title">${esc(d.name)}</div><div class="faint">${esc(d.address)}</div></button>`).join("") : `<div class="empty">No paired Bluetooth devices yet.</div>`}
    <div class="row" style="margin-top:12px"><button class="btn small" id="btSet">Open Bluetooth settings</button></div>`, true);
  $("#btSet", s).onclick = () => native("openBluetooth");
  s.querySelectorAll("[data-a]").forEach((b) => (b.onclick = async () => {
    await native("setPrinter", { name: b.dataset.n, address: b.dataset.a });
    s.__close();
    toast("Printer chosen. Press Print on a bill to test.");
    ordersBusy = false; drawOrders();
  }));
}

function profileSheet(p) {
  const s = sheetOf(`<h2>Restaurant on the bill</h2>
    <input class="input" id="pfName" placeholder="Restaurant name" value="${esc(p.name)}" style="margin-top:10px" />
    <input class="input" id="pfTag" placeholder="Tagline (optional)" value="${esc(p.tagline)}" style="margin-top:8px" />
    <input class="input" id="pfAddr" placeholder="Address" value="${esc(p.address)}" style="margin-top:8px" />
    <input class="input" id="pfPhone" placeholder="Phone" value="${esc(p.phone)}" style="margin-top:8px" />
    <input class="input" id="pfGst" placeholder="GSTIN (optional)" value="${esc(p.gstin)}" style="margin-top:8px" />
    <input class="input" id="pfTaxName" placeholder="Tax name: GST, VAT, Sales tax" value="${esc(p.tax_label)}" style="margin-top:8px" />
    <input class="input" id="pfPct" placeholder="Tax %" inputmode="decimal" value="${esc(p.gst_percent)}" style="margin-top:8px" />
    <div class="row" style="margin-top:8px;align-items:center;flex-wrap:wrap"><span class="grow">Currency</span>${["Rs", "$", "£", "€"].map((x) => `<button class="chip ${p.currency === x ? "blue" : ""}" data-cur="${x}">${x === "Rs" ? "₹" : x}</button>`).join("")}</div>
    <div class="row" style="margin-top:8px;align-items:center;flex-wrap:wrap"><span class="grow">Date</span>${[["DMY", "DD/MM/YYYY"], ["MDY", "MM/DD/YYYY"], ["ISO", "YYYY-MM-DD"]].map(([k, t]) => `<button class="chip ${p.date_format === k ? "blue" : ""}" data-df="${k}">${t}</button>`).join("")}</div>
    <input class="input" id="pfFoot" placeholder="Message at the bottom" value="${esc(p.footer)}" style="margin-top:8px" />
    <div class="row" style="margin-top:8px;align-items:center"><span class="grow">Paper width</span><button class="chip ${p.paper === 32 ? "blue" : ""}" data-w="32">58 mm</button><button class="chip ${p.paper !== 32 ? "blue" : ""}" data-w="48">80 mm</button></div>
    <div class="row" style="margin-top:12px"><button class="btn primary" id="pfSave">Save</button></div>`, true);
  let paper = p.paper, currency = p.currency || "Rs", dateFormat = p.date_format || "DMY";
  s.querySelectorAll("[data-cur]").forEach((b) => (b.onclick = () => { currency = b.dataset.cur; s.querySelectorAll("[data-cur]").forEach((x) => x.classList.toggle("blue", x === b)); }));
  s.querySelectorAll("[data-df]").forEach((b) => (b.onclick = () => { dateFormat = b.dataset.df; s.querySelectorAll("[data-df]").forEach((x) => x.classList.toggle("blue", x === b)); }));
  s.querySelectorAll("[data-w]").forEach((b) => (b.onclick = () => { paper = Number(b.dataset.w); s.querySelectorAll("[data-w]").forEach((x) => x.classList.toggle("blue", x === b)); }));
  $("#pfSave", s).onclick = async () => {
    try {
      await api("PUT", "/api/app/restaurant/profile", { name: $("#pfName", s).value, tagline: $("#pfTag", s).value, address: $("#pfAddr", s).value, phone: $("#pfPhone", s).value,
        gstin: $("#pfGst", s).value, gst_percent: parseFloat($("#pfPct", s).value) || 0, footer: $("#pfFoot", s).value, paper, tax_label: $("#pfTaxName", s).value, currency, date_format: dateFormat });
      s.__close(); toast("Saved.");
    } catch (e) { toast(e.message); }
    ordersBusy = false; drawOrders();
  };
}

// the dish was heard wrongly ("roll" instead of "grill"): pick the right one from the menu, the quantity stays
let menuCache = null;
async function fixSheet(orderId, name) {
  try { menuCache = (await api("GET", "/api/app/restaurant/menu")).items; } catch (e) { toast(e.message); return; }  // always the newest menu
  const s = sheetOf(`<h2>Change "${esc(name)}"</h2><p class="muted" style="margin:6px 0 10px">Type part of the right dish and tap it.</p>
    <input class="input" id="fxQ" placeholder="Search the menu" autocomplete="off" /><div id="fxList"></div>
    <div class="row" style="margin-top:10px"><button class="btn small ghost" id="fxOwn">Use what I typed</button></div>`, true);
  const choose = async (to) => {
    try { await api("PUT", `/api/app/restaurant/orders/${orderId}/replace`, { name, to }); s.__close(); toast("Changed."); } catch (e) { toast(e.message); }
    ordersBusy = false; drawOrders();
  };
  const show = () => {
    const q = $("#fxQ", s).value.trim().toLowerCase();
    const hits = (q ? menuCache.filter((i) => (i.name + " " + (i.alt || "")).toLowerCase().includes(q)) : menuCache).slice(0, 14);
    $("#fxList", s).innerHTML = hits.map((i, n) => `<button class="glass call" data-n="${n}" style="margin-top:8px"><div class="title">${esc(i.name)}</div><div class="faint">${rupee(i.price)}${i.category ? " · " + esc(i.category) : ""}</div></button>`).join("") || `<div class="empty">No dish like that on the menu.</div>`;
    s.querySelectorAll("[data-n]").forEach((b) => (b.onclick = () => choose(hits[Number(b.dataset.n)].name)));
  };
  $("#fxQ", s).oninput = show;
  $("#fxOwn", s).onclick = () => { const t = $("#fxQ", s).value.trim(); if (t) choose(t); else toast("Type the dish first."); };
  show();
}

function menuLine(st) {
  const l = st.menuLink || {};
  if (l.set) return l.ok ? `Linked to your Excel online (${st.menuCount} dishes). Change a price there and save: it shows here within a minute.` : `Your online Excel link has a problem: ${esc(l.error || "it could not be read")}. The last menu is still in use.`;
  return st.menuCount ? `${st.menuCount} dishes.` : "No menu yet.";
}

// what the phone understood from the last few things said (kept only in memory, only order talk)
function heardList() {
  const h = (lastState && lastState.heard) || [];
  if (!h.length) return "";
  return `<div class="heard">${h.slice(0, 3).map((x) => {
    const cls = x.status === "working" ? "work" : x.changes.length ? "ok" : "bad";
    const what = x.status === "working" ? "reading it…" : x.changes.length ? esc(x.changes.join(", ")) : x.status === "failed" ? "could not be understood: say it again" : "not understood: say it again, or type it";
    return `<div class="hrow ${cls}"><span class="q">“${esc(x.text)}”</span><b>${what}</b></div>`;
  }).join("")}</div>`;
}

async function useIndianMenu() {
  try { const r = await api("POST", "/api/app/restaurant/menu/indian"); toast("Indian menu loaded: " + r.count + " dishes."); } catch (e) { toast(e.message); }
  document.querySelectorAll(".sheet").forEach((x) => x.__close && x.__close());
  ordersBusy = false; drawOrders();
}

// Upload: a file from the phone, or (best) the link of the owner's Excel online, so a price changed and saved on the laptop reaches the app by itself
function uploadSheet() {
  const s = sheetOf(`<h2>Upload your menu Excel</h2>
    <p class="muted" style="margin:6px 0 10px">The Excel needs two columns: <b>Item</b> and <b>Price</b>.</p>
    <b>Best: keep it online</b><p class="muted" style="margin:4px 0 8px">Save your Excel in OneDrive, SharePoint or Google Sheets, choose Share, "Anyone with the link can view", and paste the link here. Change a price on your laptop and save: the app takes it within a minute.</p>
    <input class="input" id="ulLink" placeholder="Paste the Excel link" autocapitalize="off" autocomplete="off" />
    <div class="row" style="margin-top:8px"><button class="btn primary" id="ulConnect">Connect</button></div>
    <p class="muted" style="margin:14px 0 8px"><b>Or</b> pick an Excel file from this phone (changing a price later means uploading again).</p>
    <div class="row"><button class="btn" id="ulFile">Pick a file</button></div>`, true);
  $("#ulConnect", s).onclick = async () => {
    const url = $("#ulLink", s).value.trim();
    if (!url) { toast("Paste the link first."); return; }
    const b = $("#ulConnect", s); b.disabled = true;
    try { const r = await api("PUT", "/api/app/restaurant/menu/link", { url }); toast("Connected: " + r.count + " dishes."); s.__close(); } catch (e) { toast(e.message); b.disabled = false; }
    ordersBusy = false; drawOrders();
  };
  $("#ulFile", s).onclick = async () => {
    try { const r = await native("pickMenu"); if (r.count >= 0) { toast("Menu loaded: " + r.count + " dishes."); s.__close(); } } catch (e) { toast(e.message); }
    ordersBusy = false; drawOrders();
  };
}

// no menu yet: the app cannot know the dishes or prices, so it asks for one first
function menuPrompt() {
  if (menuPromptShown || document.querySelector(".sheet")) return;
  menuPromptShown = true;
  const s = sheetOf(`<h2>Load your menu first</h2>
    <p class="muted" style="margin:6px 0 12px">Orders need a menu, so the app knows the dishes and the prices. To try it now, tap <b>Use the Indian menu</b>. To use your own prices, tap <b>Upload</b> and give your Excel.</p>
    <div class="row"><button class="btn primary" id="mpIndian">Use the Indian menu</button></div>
    <div class="row" style="margin-top:8px"><button class="btn" id="mpUpload">Upload</button></div>`);
  $("#mpIndian", s).onclick = useIndianMenu;
  $("#mpUpload", s).onclick = () => { s.__close(); uploadSheet(); };
}
