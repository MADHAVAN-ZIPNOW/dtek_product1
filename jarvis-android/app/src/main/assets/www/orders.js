// ---------- Orders (waiter mode): the phone listens, orders build up per table, the bill prints on a Bluetooth printer ----------
ICON.orders = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 3h16v18l-3-2-3 2-3-2-3 2-4-2z"/><path d="M8 8h8M8 12h8M8 16h5"/></svg>';

const rupee = (n) => "₹" + Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 0, maximumFractionDigits: 2 });
let ordersBusy = false, lastState = null, autoPrinted = new Set();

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
  await drawOrders();
  pollTimer = setInterval(() => { if (tab === "orders" && !sheetOpen) drawOrders(); }, 1500);
}

async function drawOrders() {
  if (tab !== "orders" || ordersBusy || !$("#shift")) return;
  ordersBusy = true;
  try {
    const [st, sh] = await Promise.all([api("GET", "/api/app/restaurant/state"), native("shiftState")]);
    lastState = st;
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
      ${sh.last ? `<small style="margin-top:6px">Last: ${esc(sh.last)}${sh.lastAt ? " · " + (ago < 60 ? "just now" : Math.round(ago / 60) + " min ago") : ""}</small>` : ""}</div>
    <button class="switch ${sh.on ? "on" : ""}" id="shiftSw" aria-label="Shift"></button></div>`;
  $("#shiftSw").onclick = async () => {
    try {
      if (!sh.on) {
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
      <div class="head"><b>${o.table ? "Table " + o.table : "No table yet"}${lastState.current === o.id ? ' <span class="chip blue">listening here</span>' : ""}</b>${o.bill_requested ? '<span class="bill-req">Bill asked</span>' : ""}<span class="amt">${rupee(o.totals.total)}</span></div>
      ${o.items.map((i) => `<div class="line"><div class="n"><a class="fix" data-fix="${esc(i.name)}">${esc(i.name)} ✎</a>${i.note ? `<small>${esc(i.note)}</small>` : ""}${i.known ? "" : `<small class="warn">Not on the menu: add it to the menu Excel</small>`}</div>
        <div class="qty"><button data-q="-1" data-n="${esc(i.name)}">−</button><span>${i.qty}</span><button data-q="1" data-n="${esc(i.name)}">+</button></div><div style="min-width:64px;text-align:right">${rupee(i.qty * i.price)}</div></div>`).join("") || `<div class="faint" style="padding:8px 0">Nothing ordered yet.</div>`}
      <div class="row" style="margin-top:10px;flex-wrap:wrap"><button class="btn small ${o.bill_requested ? "primary" : "green"}" data-bill="${o.id}">Bill and print</button>
        <button class="btn small ghost" data-name="${o.id}" data-t="${o.table}">Table no.</button><button class="btn small ghost" data-cancel="${o.id}" style="color:#FF8A8E">Cancel</button></div></div>`).join("");
  box.querySelectorAll("[data-q]").forEach((b) => (b.onclick = async () => {
    const id = b.closest(".table").dataset.id, o = lastState.open.find((x) => x.id === id), line = o && o.items.find((i) => i.name === b.dataset.n);
    if (!line) return;
    try { await api("PUT", `/api/app/restaurant/orders/${id}/item`, { name: line.name, qty: Math.max(0, line.qty + Number(b.dataset.q)) }); } catch (e) { toast(e.message); }
    ordersBusy = false; drawOrders();
  }));
  box.querySelectorAll("[data-fix]").forEach((b) => (b.onclick = () => fixSheet(b.closest(".table").dataset.id, b.dataset.fix)));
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
    <div class="setrow"><div class="t"><b>Menu and prices</b><small>${st.menuCount ? st.menuCount + " items. Upload a new Excel to change prices; every bill follows it." : "Not set yet. Use the ready Indian menu (about 250 dishes), or upload your own Excel (columns: Item, Price)."}</small></div><button class="btn small" id="upMenu">Upload</button></div>
    <div class="row" style="padding:0 0 12px;flex-wrap:wrap"><button class="btn small primary" id="editMenu">Edit menu</button><button class="btn small ghost" id="indianMenu">Use the Indian menu</button><button class="btn small ghost" id="sampleMenu">Get the menu Excel</button></div>
    <div class="setrow"><div class="t"><b>Bill printer</b><small>${sh.printerSet ? "Printing to: " + esc(sh.printer) : "No printer chosen. Pair it in Bluetooth settings first, then choose it here."}</small></div><button class="btn small" id="pickPrinter">Choose</button></div>
    <div class="setrow"><div class="t"><b>Print the bill by itself</b><small>When someone says "bill", the bill prints at once.</small></div><button class="switch ${st.profile.auto_print ? "on" : ""}" id="autoSw" aria-label="Print the bill by itself"></button></div>
    <div class="setrow"><div class="t"><b>Restaurant on the bill</b><small>${esc(st.profile.name)} · GST ${st.profile.gst_percent}% · ${st.profile.paper === 32 ? "58 mm" : "80 mm"} paper</small></div><button class="btn small" id="editProfile">Edit</button></div>
    <p class="faint" style="margin-top:8px">Customers' voices are not saved: only the orders are. Please tell your customers the phone listens for orders.</p>`;
  $("#upMenu").onclick = async () => {
    try {
      const r = await native("pickMenu");
      if (r.count >= 0) toast("Menu loaded: " + r.count + " items.");
    } catch (e) { toast(e.message); }
    ordersBusy = false; drawOrders();
  };
  $("#editMenu").onclick = menuSheet;
  $("#indianMenu").onclick = async () => {
    try { const r = await api("POST", "/api/app/restaurant/menu/indian"); toast("Indian menu loaded: " + r.count + " dishes. Edit prices in the Excel and upload it."); } catch (e) { toast(e.message); }
    ordersBusy = false; drawOrders();
  };
  $("#sampleMenu").onclick = () => native("openUrl", { url: cfg.server + "/api/app/restaurant/menu/sample" });  // opens in the browser to save, edit prices, then upload here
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
  return `<div class="billcard"><div class="bc-head"><h3>${esc(r.name)}</h3>${r.tagline ? `<p>${esc(r.tagline)}</p>` : ""}
      <p>${esc([r.address, r.phone ? "Ph " + r.phone : ""].filter(Boolean).join(" · "))}</p>${r.gstin ? `<p>GSTIN ${esc(r.gstin)}</p>` : ""}</div>
    <div class="bc-meta"><div>Bill<b>${esc(b.no)}</b></div><div>Table<b>${b.table || "-"}</b></div><div>${esc(b.date)}<b>${esc(b.time)}</b></div></div>
    <table class="bc-t"><tr><th>Item</th><th class="n">Qty</th><th class="n">Rate</th><th class="n">Amount</th></tr>
      ${b.items.map((i) => `<tr><td>${esc(i.name)}${i.note ? `<small>${esc(i.note)}</small>` : ""}</td><td class="n">${i.qty}</td><td class="n">${Number(i.price).toFixed(2)}</td><td class="n">${Number(i.amount).toFixed(2)}</td></tr>`).join("")}</table>
    <div class="bc-sum"><div><span>Sub total</span><span>${b.subtotal.toFixed(2)}</span></div>
      ${b.gst_percent ? `<div><span>CGST ${b.gst_percent / 2}%</span><span>${b.cgst.toFixed(2)}</span></div><div><span>SGST ${b.gst_percent / 2}%</span><span>${b.sgst.toFixed(2)}</span></div>` : ""}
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
    <input class="input" id="pfPct" placeholder="GST %" inputmode="decimal" value="${esc(p.gst_percent)}" style="margin-top:8px" />
    <input class="input" id="pfFoot" placeholder="Message at the bottom" value="${esc(p.footer)}" style="margin-top:8px" />
    <div class="row" style="margin-top:8px;align-items:center"><span class="grow">Paper width</span><button class="chip ${p.paper === 32 ? "blue" : ""}" data-w="32">58 mm</button><button class="chip ${p.paper !== 32 ? "blue" : ""}" data-w="48">80 mm</button></div>
    <div class="row" style="margin-top:12px"><button class="btn primary" id="pfSave">Save</button></div>`, true);
  let paper = p.paper;
  s.querySelectorAll("[data-w]").forEach((b) => (b.onclick = () => { paper = Number(b.dataset.w); s.querySelectorAll("[data-w]").forEach((x) => x.classList.toggle("blue", x === b)); }));
  $("#pfSave", s).onclick = async () => {
    try {
      await api("PUT", "/api/app/restaurant/profile", { name: $("#pfName", s).value, tagline: $("#pfTag", s).value, address: $("#pfAddr", s).value, phone: $("#pfPhone", s).value,
        gstin: $("#pfGst", s).value, gst_percent: parseFloat($("#pfPct", s).value) || 0, footer: $("#pfFoot", s).value, paper });
      s.__close(); toast("Saved.");
    } catch (e) { toast(e.message); }
    ordersBusy = false; drawOrders();
  };
}

// the dish was heard wrongly ("roll" instead of "grill"): pick the right one from the menu, the quantity stays
let menuCache = null;
async function fixSheet(orderId, name) {
  if (!menuCache) { try { menuCache = (await api("GET", "/api/app/restaurant/menu")).items; } catch (e) { toast(e.message); return; } }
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

// Edit menu: search every dish, change its price or name, add a dish, delete a dish. Open tables and new bills follow the new price at once.
async function menuSheet() {
  let items;
  try { items = (await api("GET", "/api/app/restaurant/menu")).items; } catch (e) { toast(e.message); return; }
  const s = sheetOf(`<div class="row" style="align-items:center"><h2 class="grow" style="margin:0">Menu (<span id="mnCount">${items.length}</span> dishes)</h2><button class="btn small primary" id="mnAdd">+ Add dish</button></div>
    <input class="input" id="mnQ" placeholder="Search the menu" autocomplete="off" style="margin-top:10px" /><div id="mnList"></div>`, true);
  const show = () => {
    const q = $("#mnQ", s).value.trim().toLowerCase();
    const hits = (q ? items.filter((i) => (i.name + " " + (i.alt || "") + " " + (i.category || "")).toLowerCase().includes(q)) : items).slice(0, 60);
    $("#mnCount", s).textContent = items.length;
    $("#mnList", s).innerHTML = hits.map((i, n) => `<button class="glass call" data-n="${n}" style="margin-top:8px;display:flex;align-items:center;gap:10px"><div style="flex:1;min-width:0;text-align:left"><div class="title">${esc(i.name)}</div><div class="faint">${esc([i.category, i.alt].filter(Boolean).join(" · "))}</div></div><b>${rupee(i.price)}</b></button>`).join("") || `<div class="empty">No dish like that.</div>`;
    s.querySelectorAll("[data-n]").forEach((b) => (b.onclick = () => dishForm(hits[Number(b.dataset.n)])));
  };
  const dishForm = (dish) => {
    const d = sheetOf(`<h2>${dish ? "Change dish" : "Add a dish"}</h2>
      <input class="input" id="dsName" placeholder="Dish name" value="${esc(dish ? dish.name : "")}" style="margin-top:10px" />
      <input class="input" id="dsPrice" placeholder="Price (₹)" inputmode="decimal" value="${dish ? esc(dish.price) : ""}" style="margin-top:8px" />
      <input class="input" id="dsAlt" placeholder="Second name, e.g. Tamil (optional)" value="${esc(dish ? dish.alt || "" : "")}" style="margin-top:8px" />
      <input class="input" id="dsCat" placeholder="Category (optional)" value="${esc(dish ? dish.category || "" : "")}" style="margin-top:8px" />
      <div class="row" style="margin-top:12px"><button class="btn primary" id="dsSave">Save</button>${dish ? '<button class="btn ghost" id="dsDel" style="color:#FF8A8E">Delete</button>' : ""}</div>`, true);
    const done = async () => { items = (await api("GET", "/api/app/restaurant/menu")).items; d.__close(); show(); ordersBusy = false; drawOrders(); };
    $("#dsSave", d).onclick = async () => {
      const price = parseFloat($("#dsPrice", d).value);
      if (isNaN(price)) { toast("Type the price."); return; }
      try {
        await api("PUT", "/api/app/restaurant/menu/item", { original: dish ? dish.name : "", name: $("#dsName", d).value, price, alt: $("#dsAlt", d).value, category: $("#dsCat", d).value });
        menuCache = null; toast("Saved. Bills use the new price now."); await done();
      } catch (e) { toast(e.message); }
    };
    if (dish) $("#dsDel", d).onclick = async (e) => {
      if (!e.target.dataset.sure) { e.target.dataset.sure = "1"; e.target.textContent = "Tap again to delete"; setTimeout(() => { delete e.target.dataset.sure; e.target.textContent = "Delete"; }, 3000); return; }
      try { await api("DELETE", "/api/app/restaurant/menu/item?name=" + encodeURIComponent(dish.name)); menuCache = null; toast("Deleted."); await done(); } catch (er) { toast(er.message); }
    };
  };
  $("#mnQ", s).oninput = show;
  $("#mnAdd", s).onclick = () => dishForm(null);
  show();
}
