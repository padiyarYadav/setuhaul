"use strict";
// SetuHaul Exceptions UI. Plain JS, no build. All server and driver text is inserted with textContent / text nodes, never as HTML.
var FOOT = "Assistant suggestions are not bookings. Capacity is decided by the system and the warehouse.";
var S = { token: null, role: null, timers: [] };

// The page policy forbids inline style attributes, so the few spacing tweaks are named classes in styles.css.
var STY = { "flex:1": "flex1", "gap:2px": "gap2", "margin:0": "m0", "background:var(--pc);color:var(--opc)": "pcbg", "flex-wrap:wrap": "wrap",
  "color:var(--bad);font-weight:700": "lapsed", "gap:16px": "gap16", "color:var(--primary)": "prim" };
function h(tag, attrs) {
  var el = document.createElement(tag), extra = [];
  for (var k in (attrs || {})) {
    var v = attrs[k];
    if (v === null || v === undefined || v === false) continue;
    if (k === "style") { if (v) { if (!STY[v]) throw new Error("unmapped style " + v); extra.push(STY[v]); } }
    else if (k === "class") el.className = v;
    else if (k.slice(0, 2) === "on") el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  if (extra.length) el.className = (el.className ? el.className + " " : "") + extra.join(" ");
  for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
  return el;
}
function add(el, c) {
  if (c === null || c === undefined || c === false) return;
  if (Array.isArray(c)) c.forEach(function (x) { add(el, x); });
  else el.appendChild(c.nodeType ? c : document.createTextNode(String(c)));
}
function mount(node) { clearTimers(); var a = document.getElementById("app"); a.textContent = ""; a.appendChild(node); }
function clearTimers() { S.timers.forEach(clearInterval); S.timers = []; }
function every(ms, fn) { S.timers.push(setInterval(fn, ms)); }
function hhmm(iso) { return iso ? String(iso).slice(11, 16) : ""; }
function nowIst() { return new Date().toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata" }) + " IST"; }
function uuid() { return (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2); }
var toastTimer = null;
function toast(t) { var e = document.getElementById("toast"); e.textContent = t; e.classList.remove("hidden"); clearTimeout(toastTimer); toastTimer = setTimeout(function () { e.classList.add("hidden"); }, 3500); }
function store(k, v) { try { if (v === null) sessionStorage.removeItem(k); else sessionStorage.setItem(k, v); } catch (e) {} }
function load(k) { try { return sessionStorage.getItem(k); } catch (e) { return null; } }

function api(method, path, body) {
  var opts = { method: method, headers: { "Content-Type": "application/json" } };
  if (S.token) opts.headers.Authorization = "Bearer " + S.token;
  if (body !== undefined) opts.body = JSON.stringify(body);
  return fetch(path, opts).then(function (r) {
    return r.json().catch(function () { return {}; }).then(function (j) { return { status: r.status, body: j }; });
  }).then(function (res) {
    if (res.status === 401 && S.token) { signOut(); throw new Error("expired"); }
    return res;
  });
}
function signOut() { S.token = null; S.role = null; store("tok", null); store("role", null); showLogin(); }

function confirmDialog(title, body, field) {
  return new Promise(function (resolve) {
    var d = document.getElementById("dlg");
    document.getElementById("dlg-title").textContent = title;
    document.getElementById("dlg-body").textContent = body;
    var f = document.getElementById("dlg-field"); f.textContent = ""; var input = null;
    if (field) { input = h("input", { maxlength: field.max, placeholder: field.label, "aria-label": field.label }); f.appendChild(input); }
    function done(ok) { d.close(); resolve(ok ? { ok: true, value: input ? input.value : "" } : { ok: false }); }
    document.getElementById("dlg-ok").onclick = function (e) { e.preventDefault(); done(true); };
    document.getElementById("dlg-cancel").onclick = function () { done(false); };
    d.showModal();
  });
}

function footer() { return h("div", { class: "footer" }, FOOT); }
function topbar(label, extra) {
  return h("header", { class: "top" },
    h("div", { class: "row" }, h("span", { class: "logo" }, "S"), h("div", {}, h("h1", {}, "SetuHaul Exceptions"), h("span", { class: "role" }, label))),
    h("div", { class: "row" }, extra, h("button", { class: "btn ghost sm", onclick: signOut }, "Sign out")));
}

// ---------------------------------------------------------------- login
function showLogin(msg, kind) {
  var tab = "driver";
  var box = h("div", { class: "login" });
  function draw() {
    box.textContent = "";
    var tabs = h("div", { class: "tabs", role: "tablist" }, ["driver", "warehouse", "ops"].map(function (t) {
      return h("button", { class: "tab" + (t === tab ? " on" : ""), role: "tab", onclick: function () { tab = t; msg = null; draw(); } }, t[0].toUpperCase() + t.slice(1));
    }));
    var err = h("div", { class: "err hidden", role: "alert" });
    var form = h("form", { class: "col", onsubmit: submit });
    if (tab === "driver") form.append(h("div", {}, h("label", { for: "ph" }, "Phone number"), h("input", { id: "ph", type: "tel", autocomplete: "tel", required: true, placeholder: "+91 98765 43210" })),
      h("div", {}, h("label", { for: "cd" }, "6-digit code"), h("input", { id: "cd", inputmode: "numeric", maxlength: 6, minlength: 6, required: true, autocomplete: "one-time-code" })),
      h("p", { class: "muted small" }, "Your code comes from your carrier."));
    else form.append(h("div", {}, h("label", { for: "sec" }, "Access secret"), h("input", { id: "sec", type: "password", required: true, autocomplete: "current-password" })));
    var btn = h("button", { class: "btn primary", type: "submit" }, "Sign in");
    form.append(btn);
    box.append(h("div", { class: "row" }, h("span", { class: "logo" }, "S"), h("h1", {}, "SetuHaul Exceptions")), tabs, err, form, footer());
    if (msg) { err.textContent = msg; err.classList.remove("hidden"); }
    function submit(e) {
      e.preventDefault(); btn.disabled = true;
      var p = tab === "driver"
        ? api("POST", "/auth/login", { phone: document.getElementById("ph").value, code: document.getElementById("cd").value })
        : api("POST", "/auth/operator-login", { role: tab, secret: document.getElementById("sec").value });
      p.then(function (r) {
        btn.disabled = false;
        if (r.status === 200) { S.token = r.body.token; S.role = r.body.role; store("tok", S.token); store("role", S.role); route(); return; }
        msg = r.status === 429 ? "Too many attempts. Try again in 15 minutes." : r.status === 401 ? "Those details are not right." : r.status === 403 ? "You have no trip in progress. Ask your carrier to start your trip." : "Sign-in is not available right now.";
        draw();
      }).catch(function () { btn.disabled = false; msg = "Cannot reach the service. Check your connection."; draw(); });
    }
  }
  draw(); mount(box);
}
function route() { if (S.role === "driver") showChat(); else if (S.role === "warehouse") showWarehouse(); else if (S.role === "ops") showOps("handoffs"); else showLogin(); }

// ---------------------------------------------------------------- driver chat
function showChat() {
  var msgs = h("div", { class: "msgs" }), strip = h("div", {}), safety = h("div", {});
  var sending = false, latestCards = [], hold = null, tick = null;
  var input = h("input", { maxlength: 2000, placeholder: "Type your update...", "aria-label": "Message", autocomplete: "off" });
  var sendBtn = h("button", { class: "btn primary", type: "submit" }, "Send");
  function scroll() { msgs.scrollTop = msgs.scrollHeight; }
  function bubble(who, text, cards) {
    var w = h("div", { class: "msg " + (who === "me" ? "me-w" : "bot-w") });
    if (text) w.append(h("div", { class: "bub " + who }, text));
    if (cards) cards.forEach(function (c) { w.append(c); });
    w.append(h("span", { class: "mono muted small" }, nowIst()));
    msgs.append(w); scroll(); return w;
  }
  function drawStrip() {
    strip.textContent = ""; strip.className = ""; if (tick) { clearInterval(tick); tick = null; }
    if (!hold) return;
    strip.className = "strip s-" + hold.state;
    var label = { HELD: "Held for you (not a booking yet)", REQUESTED: "Sent to warehouse, waiting. Not confirmed yet", CONFIRMED: "Confirmed", CHANGED: "This option changed" }[hold.state];
    var timer = h("span", { class: "mono" }), timed = hold.seconds_left !== null && hold.seconds_left !== undefined && (hold.state === "HELD" || hold.state === "REQUESTED");
    strip.append(h("div", { class: "row between" }, h("strong", {}, label), timed ? timer : null));
    if (hold.dock) strip.append(h("div", { class: "small" }, "Dock " + hold.dock + ", " + hold.start + " to " + hold.end + " IST"));
    if (hold.state === "CHANGED") strip.append(h("div", { class: "small" }, "The slot you held is no longer available. New options are above."));
    if (hold.state === "HELD") strip.append(h("div", { class: "row" },
      h("button", { class: "btn ok flex1", onclick: function () { send("Yes, confirm it"); } }, "Yes, confirm"),
      h("button", { class: "btn flex1", onclick: function () { send("Cancel the hold"); } }, "No, cancel")));
    if (timed) {
      var left = hold.seconds_left, t0 = Date.now();
      var paint = function () { var s = Math.max(0, left - Math.floor((Date.now() - t0) / 1000)); timer.textContent = String(Math.floor(s / 60)).padStart(2, "0") + ":" + String(s % 60).padStart(2, "0"); };
      paint(); tick = setInterval(paint, 1000); S.timers.push(tick);
    }
  }
  function cardsFor(opts) {
    var made = opts.map(function (o) {
      return h("button", { class: "opt", type: "button", onclick: function () { send("Option " + o.number); } },
        h("div", { class: "col gap2" }, h("strong", {}, o.number + ". Dock " + o.dock), h("span", { class: "mono muted" }, o.start + " to " + o.end + " IST")), h("strong", { class: "prim" }, "Select"));
    });
    return made.concat([h("p", { class: "muted small m0" }, "These are suggestions. Nothing is reserved until you choose.")]);
  }
  function onReply(r) {
    var opts = Array.isArray(r.options) ? r.options : [];
    if (opts.length || r.hold) latestCards.forEach(function (b) { b.disabled = true; });   // old cards stay usable on a turn that changes nothing (e.g. a status question)
    var cards = opts.length ? cardsFor(opts) : null;
    var w = bubble("bot", r.reply, cards);
    if (cards) latestCards = cards.filter(function (c) { return c.tagName === "BUTTON"; });
    if (/\b112\b/.test(r.reply)) { safety.textContent = ""; safety.className = "safety"; safety.append(h("strong", {}, "If anyone is hurt or in danger, call 112 now."), h("a", { href: "tel:112" }, "Call 112")); }
    var prev = hold;
    hold = r.hold || null;
    if (!hold && prev && prev.state === "HELD" && opts.length) hold = { state: "CHANGED" };   // the held slot is gone and new options came back
    if (/escalat|a person will|someone will (contact|follow|call)/i.test(r.reply))   // cosmetic only
      w.insertBefore(h("span", { class: "badge pcbg" }, "A person will contact you"), w.lastChild);
    drawStrip();
  }
  function send(text, id) {
    if (sending || !text.trim()) return;
    sending = true; sendBtn.disabled = true; var mid = id || uuid();
    bubble("me", text);
    var typing = h("div", { class: "typing" }, "Assistant is typing..."); msgs.append(typing); scroll();
    api("POST", "/chat", { message: text, external_message_id: mid }).then(function (r) {
      typing.remove();
      if (r.status === 200) onReply(r.body);
      else if (r.status === 403) bubble("bot", "This account cannot use the chat. Please sign in again as a driver.");
      else bubble("bot", r.status === 429 ? "Please wait a moment before sending again." : "The assistant is not available right now. Try again shortly.");
    }).catch(function (e) {
      typing.remove();
      if (e.message === "expired") return;
      // the first attempt may have reached the server: resend with the SAME message id so it cannot be processed twice
      bubble("bot", "Cannot reach the service. Check your connection.", [h("button", { class: "btn sm", type: "button", onclick: function (ev) { ev.target.remove(); send(text, mid); } }, "Retry sending")]);
    })
      .then(function () { sending = false; sendBtn.disabled = false; input.focus(); });
  }
  var quick = h("div", { class: "quick" }, ["I'm running late", "My truck broke down", "What is my appointment status?"].map(function (q) { return h("button", { class: "chip", type: "button", onclick: function () { send(q); } }, q); }));
  msgs.append(h("div", { class: "col" }, h("p", { class: "muted", style: "margin:0" }, "Tell me what happened and when you can arrive."), quick));
  var form = h("form", { class: "composer", onsubmit: function (e) { e.preventDefault(); var v = input.value; input.value = ""; send(v); } }, input, sendBtn);
  mount(h("div", { class: "chat" }, topbar("Driver"), safety, msgs, strip, form, footer()));
}

// ---------------------------------------------------------------- warehouse queue
var REASONS = { SLOT_PASSED: "That slot has already passed.", NOT_PENDING: "Already handled.", NOT_FOUND: "That request no longer exists.", SLOT_TAKEN: "The slot is no longer free." };
function showWarehouse() {
  var canAct = S.role === "warehouse";
  var body = h("div", {}), count = h("span", { class: "badge b-MEDIUM" });
  var stale = h("span", { class: "muted small" });
  function load() {
    api("GET", "/warehouse/requests").then(function (r) {
      stale.textContent = "Updated " + nowIst();
      body.textContent = "";
      if (r.status !== 200) { body.append(h("div", { class: "err" }, "Could not load requests. ", h("button", { class: "btn sm", onclick: load }, "Retry"))); return; }
      var rows = r.body.requests || []; count.textContent = rows.length + " waiting";
      if (!rows.length) { body.append(h("div", { class: "empty card" }, "No requests waiting.")); return; }
      var tb = h("tbody", {});
      rows.forEach(function (q) {
        var act = canAct ? h("div", { class: "row" },
          h("button", { class: "btn ok sm", onclick: function () { act1(q, "confirm"); } }, "Confirm"),
          h("button", { class: "btn sm", onclick: function () { act1(q, "reject"); } }, "Reject")) : h("span", { class: "muted small" }, "Read-only");
        tb.append(h("tr", {}, h("td", { class: "mono" }, q.shipment_id), h("td", { class: "mono" }, q.slot, (q.tentative_times && q.tentative_times.length > 1) ? h("div", { class: "muted small" }, "Times offered: " + q.tentative_times.join("  ")) : null),
          h("td", {}, h("span", { class: "badge b-" + q.priority }, q.priority)),
          h("td", {}, h("div", { class: "row", style: "flex-wrap:wrap" }, q.perishable ? h("span", { class: "tag" }, "Perishable") : null, q.replaces_existing ? h("span", { class: "tag" }, "Replaces existing booking") : null, q.system_proposal ? h("span", { class: "tag", title: "Proposed by the system for your approval; the confirmed booking is unchanged until you approve" }, "System proposal") : null)),
          h("td", { class: "mono" }, hhmm(q.requested_at)),
          h("td", { class: "mono", style: q.lapsed ? "color:var(--bad);font-weight:700" : "" }, q.lapsed ? "Lapsed" : "Expires " + hhmm(q.expires_at)), h("td", {}, act)));
      });
      body.append(h("table", {}, h("thead", {}, h("tr", {}, ["Shipment", "Slot", "Priority", "Flags", "Requested at", "Time left", "Actions"].map(function (c) { return h("th", { scope: "col" }, c); }))), tb));
    }).catch(function (e) { if (e.message !== "expired") stale.textContent = "Offline since " + stale.textContent.replace("Updated ", "") + ". Retrying."; });
  }
  function act1(q, kind) {
    var rej = kind === "reject";
    confirmDialog(rej ? "Reject this request?" : "Confirm this slot?", q.shipment_id + " · " + q.slot,
      rej ? { label: "Reason (max 200)", max: 200 } : { label: "Reference (optional, max 60)", max: 60 }).then(function (d) {
      if (!d.ok) return;
      api("POST", "/warehouse/requests/" + encodeURIComponent(q.appointment_id) + "/" + kind, rej ? { reason: d.value } : { ref: d.value || null }).then(function (r) {
        if (r.status === 200 && r.body.ok) toast(r.body.replayed ? "Already done." : (rej ? "Rejected. Driver will be told." : "Confirmed. Driver will be told."));
        else toast(REASONS[r.body.reason] || (r.status === 403 ? "Not allowed for your role." : "Could not complete: " + (r.body.reason || r.body.detail || "error")));
        load();
      }).catch(function (e) { if (e.message !== "expired") toast("Could not reach the service. Nothing was changed on screen; refresh to check."); });
    });
  }
  var extra = [h("span", { class: "dot", title: "Auto-refresh" }), h("span", { class: "muted small" }, "Auto-refresh 15s"), stale, h("button", { class: "btn ghost sm", onclick: function () { load(); toast("Refreshed at " + nowIst()); } }, "Refresh")];
  var nav = S.role === "ops" ? opsTabs("warehouse") : null;
  mount(h("div", {}, topbar("Role: " + (S.role === "ops" ? "Ops (read-only)" : "Warehouse"), extra), h("main", { class: "wide col", style: "gap:16px" }, nav,
    h("div", { class: "row between" }, h("div", {}, h("h2", {}, "Warehouse dock requests"), h("p", { class: "muted small", style: "margin:0" }, "All times 24h IST (Asia/Kolkata). Confirm or reject before expiry.")), count), body), footer()));
  load(); every(15000, load);
}
function opsTabs(on) {
  return h("div", { class: "tabs" }, [["handoffs", "Hand-offs"], ["warehouse", "Warehouse queue"]].map(function (t) {
    return h("button", { class: "tab" + (t[0] === on ? " on" : ""), onclick: function () { t[0] === "handoffs" ? showOps("handoffs") : showWarehouse(); } }, t[1]);
  }));
}

// ---------------------------------------------------------------- ops hand-offs
function showOps() {
  var list = h("div", { class: "col" }), panel = h("div", {}), count = h("span", { class: "muted small" }), chips = h("div", { class: "row", style: "flex-wrap:wrap" });
  var items = [], filter = "All", selected = null;
  var staleOps = h("span", { class: "muted small" });
  var FILTERS = ["All", "CRITICAL", "HIGH", "SAFETY", "NO_SLOT", "PENALTY_DISPUTE"];
  function ago(iso) { var t = Date.parse(iso); if (isNaN(t)) return hhmm(iso); var m = Math.max(0, Math.round((Date.now() - t) / 60000)); return m > 600 ? hhmm(iso) + " IST" : m + "m ago · " + hhmm(iso); }
  function drawChips() { chips.textContent = ""; FILTERS.forEach(function (f) { chips.append(h("button", { class: "chip" + (f === filter ? " on" : ""), onclick: function () { filter = f; drawChips(); drawList(); } }, f)); }); }
  function drawList() {
    list.textContent = "";
    var rows = items.filter(function (x) { return filter === "All" || x.severity === filter || x.reason === filter; });
    count.textContent = rows.length + " open";
    if (!rows.length) { list.append(h("div", { class: "empty card" }, "No hand-offs waiting.")); return; }
    rows.forEach(function (x) {
      list.append(h("button", { class: "hrow" + (x.handoff_id === selected ? " sel" : ""), onclick: function () { selected = x.handoff_id; drawList(); detail(x.handoff_id); } },
        h("div", { class: "row between" }, h("div", { class: "row" }, h("span", { class: "badge b-" + x.severity }, x.severity), h("span", { class: "tag" }, x.reason)), h("span", { class: "mono muted small" }, ago(x.reported_at))),
        h("div", { class: "row between" }, h("span", { class: "mono" }, x.shipment_id || "no shipment"), h("span", { class: "mono muted small" }, x.driver_id + " · " + (x.driver_phone || ""))),
        h("p", { class: "muted small", style: "margin:0" }, String(x.summary || "").slice(0, 140))));
    });
  }
  function load() {
    api("GET", "/ops/handoffs").then(function (r) {
      staleOps.textContent = "Updated " + nowIst();
      if (r.status !== 200) { list.textContent = ""; list.append(h("div", { class: "err" }, "Could not load hand-offs. ", h("button", { class: "btn sm", onclick: load }, "Retry"))); return; }
      items = r.body.handoffs || []; drawList();
    }).catch(function (e) { if (e.message !== "expired") staleOps.textContent = "Offline. Showing the last list. Retrying."; });
  }
  function kv(obj) {
    var dl = h("dl", { class: "kv" });
    Object.keys(obj).forEach(function (k) {
      var v = obj[k];
      dl.append(h("dt", {}, k.replace(/_/g, " ")), h("dd", {}, v !== null && typeof v === "object" ? h("pre", {}, JSON.stringify(v, null, 2)) : String(v)));
    });
    return dl;
  }
  function detail(id) {
    panel.textContent = ""; panel.append(h("div", { class: "empty card" }, "Loading..."));
    api("GET", "/ops/handoffs/" + encodeURIComponent(id)).then(function (r) {
      panel.textContent = "";
      if (r.status === 404) { panel.append(h("div", { class: "err" }, "Case no longer exists.")); selected = null; load(); return; }
      if (r.status !== 200) { panel.append(h("div", { class: "err" }, "Could not load this case.")); return; }
      var d = r.body, rec = d.record;
      var note = h("textarea", { maxlength: 300, rows: 3, placeholder: "Message to the driver", "aria-label": "Message to the driver" }), cnt = h("span", { class: "muted small" }, "0 / 300");
      note.addEventListener("input", function () { cnt.textContent = note.value.length + " / 300"; });
      var btn = h("button", { class: "btn primary", onclick: function () {
        if (!note.value.trim()) { toast("Write a message to the driver first."); return; }
        btn.disabled = true;
        api("POST", "/ops/handoffs/" + encodeURIComponent(id) + "/resolve", { note: note.value }).then(function (x) {
          btn.disabled = false;
          if (x.status === 200 && x.body.ok) { toast(x.body.replayed ? "Already resolved." : "Closed. Driver will be told at their next message."); selected = null; panel.textContent = ""; load(); }
          else toast(x.body.reason === "NOT_ESCALATED" ? "Already closed." : "Could not resolve this case.");
        }).catch(function (e) { btn.disabled = false; if (e.message !== "expired") toast("Could not reach the service. Not resolved."); });
      } }, "Resolve and notify driver");
      var sections = h("div", { class: "col" });
      if (rec && typeof rec === "object") sections.append(kv(rec)); else sections.append(h("p", { class: "muted" }, "No hand-off record found."));
      panel.append(h("div", { class: "card col", style: "gap:16px" },
        h("div", { class: "row between" }, h("div", { class: "row" }, h("span", { class: "badge b-" + d.severity }, d.severity), h("span", { class: "tag" }, d.reason)), h("span", { class: "mono" }, d.shipment_id || "")),
        h("div", { class: "row" }, h("span", { class: "mono" }, d.driver_id), d.driver_phone ? h("span", { class: "mono muted", title: "Masked: last 4 digits only" }, d.driver_phone) : null),
        h("p", { style: "margin:0" }, d.summary), h("h3", {}, "Hand-off record"), sections,
        h("details", {}, h("summary", {}, "Raw record"), h("pre", {}, JSON.stringify(rec, null, 2))),
        h("div", {}, h("label", {}, "Message to the driver"), note, cnt), h("div", { class: "row end" }, btn)));
    });
  }
  var extra = [h("span", { class: "dot", title: "Auto-refresh" }), h("span", { class: "muted small" }, "Auto-refresh 15s"), staleOps];
  mount(h("div", {}, topbar("Role: Ops", extra), h("main", { class: "wide col", style: "gap:16px" }, opsTabs("handoffs"),
    h("div", { class: "split" }, h("section", { class: "col" }, h("div", { class: "row between" }, h("h2", {}, "Ops hand-offs"), count), h("button", { class: "btn ghost sm", onclick: function () { api("POST", "/ops/reconcile").then(function (r) { toast(r.status === 200 ? "Bad-data sweep done: " + (r.body.actions || []).length + " action(s)." : "Sweep failed."); load(); }); } }, "Run bad-data sweep"), h("button", { class: "btn ghost sm", onclick: function () { api("POST", "/ops/ladder").then(function (r) { toast(r.status === 200 ? "Escalation ladder done: " + (r.body.actions || []).length + " action(s)." : "Ladder failed."); load(); }); } }, "Run escalation ladder"), chips, list), h("section", {}, panel))), footer()));
  drawChips(); load(); every(15000, load);
}

// ---------------------------------------------------------------- start
S.token = load("tok"); S.role = load("role");
if (S.token && S.role) route(); else showLogin();
