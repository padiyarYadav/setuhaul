"use strict";
// SetuHaul Exceptions UI. Plain JS, no build. All server and driver text is inserted with textContent / text nodes, never as HTML.
var FOOT = "Assistant suggestions are not bookings. Capacity is decided by the system and the warehouse.";
var S = { token: null, role: null, timers: [], next: [] };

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
// Timers started while a screen is being BUILT (every(...)) are held in S.next and adopted by the mount() that shows that screen; mount() clears only the previous screen's timers.
// (Before this, mount() cleared the new screen's own timers too, so no screen ever polled.)
function mount(node) { clearTimers(); S.timers = S.next; S.next = []; var a = document.getElementById("app"); a.textContent = ""; a.appendChild(node); }
function clearTimers() { S.timers.forEach(clearInterval); S.timers = []; }
function every(ms, fn) { S.next.push(setInterval(fn, ms)); }
function hhmm(iso) { return iso ? String(iso).slice(11, 16) : ""; }
function nowIst() { return new Date().toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata" }) + " IST"; }
function uuid() { return (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2); }
var toastTimer = null;
function toast(t, ms) { var e = document.getElementById("toast"); e.textContent = t; e.classList.remove("hidden"); clearTimeout(toastTimer); toastTimer = setTimeout(function () { e.classList.add("hidden"); }, ms || 3500); }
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
    var tabs = h("div", { class: "tabs", role: "tablist" }, ["driver", "staff"].map(function (t) {
      return h("button", { class: "tab" + (t === tab ? " on" : ""), role: "tab", onclick: function () { tab = t; msg = null; draw(); } }, t[0].toUpperCase() + t.slice(1));
    }));
    var err = h("div", { class: "err hidden", role: "alert" });
    var form = h("form", { class: "col", onsubmit: submit });
    if (tab === "driver") form.append(h("div", {}, h("label", { for: "ph" }, "Phone number"), h("input", { id: "ph", type: "tel", autocomplete: "tel", required: true, placeholder: "+91 98765 43210" })),
      h("div", {}, h("label", { for: "cd" }, "6-digit code"), h("input", { id: "cd", inputmode: "numeric", maxlength: 6, minlength: 6, required: true, autocomplete: "one-time-code" })),
      h("button", { class: "btn ghost", type: "button", id: "sendcode", onclick: sendCode }, "Send code"),
      h("p", { class: "muted small", id: "codehint" }, "We text a 6-digit code to the number on file."));
    else form.append(h("div", {}, h("label", { for: "un" }, "Username"), h("input", { id: "un", required: true, autocomplete: "username", maxlength: 40 })),
      h("div", {}, h("label", { for: "sec" }, "Password"), h("input", { id: "sec", type: "password", required: true, autocomplete: "current-password" })));
    var btn = h("button", { class: "btn primary", type: "submit" }, "Sign in");
    form.append(btn);
    box.append(h("div", { class: "row" }, h("span", { class: "logo" }, "S"), h("h1", {}, "SetuHaul Exceptions")), tabs, err, form, footer());
    if (msg) { err.textContent = msg; err.classList.remove("hidden"); }
    function sendCode() {   // DEMO: the server returns the code instead of texting it; show it as the "SMS" toast right here
      var ph = document.getElementById("ph").value, b = document.getElementById("sendcode");
      if (ph.replace(/\D/g, "").length < 7) { toast("Enter your phone number first."); return; }
      b.disabled = true;
      api("POST", "/auth/request-code", { phone: ph }).then(function (r) {
        b.disabled = false;
        if (r.status === 200) { toast("SMS from SetuHaul: your code is " + r.body.demo_code + " (demo, valid " + r.body.valid_minutes + " min)", 15000); document.getElementById("cd").focus(); }
        else if (r.status === 429) toast("Too many requests. Wait a minute and try again.");
        else document.getElementById("codehint").textContent = "Your code comes from your carrier.";
      }).catch(function () { b.disabled = false; toast("Cannot reach the service."); });
    }
    function submit(e) {
      e.preventDefault(); btn.disabled = true;
      var p = tab === "driver"
        ? api("POST", "/auth/login", { phone: document.getElementById("ph").value, code: document.getElementById("cd").value })
        : api("POST", "/auth/staff-login", { username: document.getElementById("un").value, password: document.getElementById("sec").value });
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
function route() { if (S.role === "driver") showChat(); else if (S.role === "warehouse") showWarehouse(); else if (S.role === "ops" || S.role === "admin") showOps("handoffs"); else showLogin(); }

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
  // The screen follows the database, not only the replies: a poll every 2 s picks up the warehouse's answer or an expired hold without the driver typing.
  var shownNotices = {};
  function holdKey(x) { return x ? x.state + "|" + x.dock + "|" + x.start : "none"; }
  function poll() {
    if (sending) return;
    api("GET", "/driver/state").then(function (r) {
      if (r.status === 403) { clearTimers(); return; }      // the trip ended or the role changed: stop asking (a 401 already signs out in api())
      if (r.status !== 200 || sending) return;
      var fresh = (r.body.notices || []).filter(function (n) { return !shownNotices[n.id]; });
      fresh.forEach(function (n) { shownNotices[n.id] = true; bubble("bot", (n.sender === "WAREHOUSE" ? "Warehouse: " : n.sender === "OPERATIONS" ? "Operations: " : "") + n.text); });
      if (fresh.length) api("POST", "/driver/notices/ack", { ids: fresh.map(function (n) { return n.id; }) }).catch(function () { /* shown already; the id guard stops a repeat */ });
      var now = r.body.hold || null;
      if (holdKey(now) === holdKey(hold)) { if (now && hold) { hold = now; drawStrip(); } return; }
      var was = hold ? hold.state : null;
      if (fresh.length) { /* the notice above already told the driver */ }
      else if (now && now.state === "CONFIRMED" && was === "REQUESTED") bubble("bot", "The warehouse has CONFIRMED your slot: Dock " + now.dock + ", " + now.start + " to " + now.end + " IST.");
      else if (!now && (was === "REQUESTED" || was === "HELD")) bubble("bot", "Your " + (was === "HELD" ? "hold" : "request") + " is no longer active (it expired or the warehouse could not accept it). Ask me for new options.");
      hold = now; drawStrip();
    }).catch(function () { /* offline: the next poll tries again */ });
  }
  every(2000, poll);
  var quick = h("div", { class: "quick" }, ["I'm running late", "My truck broke down", "What is my appointment status?"].map(function (q) { return h("button", { class: "chip", type: "button", onclick: function () { send(q); } }, q); }));
  msgs.append(h("div", { class: "col" }, h("p", { class: "muted", style: "margin:0" }, "Tell me what happened and when you can arrive."), quick));
  var form = h("form", { class: "composer", onsubmit: function (e) { e.preventDefault(); var v = input.value; input.value = ""; send(v); } }, input, sendBtn);
  mount(h("div", { class: "chat" }, topbar("Driver"), safety, msgs, strip, form, footer()));
}

// ---------------------------------------------------------------- warehouse queue
var REASONS = { SLOT_PASSED: "That slot has already passed.", NOT_PENDING: "Already handled.", NOT_FOUND: "That request no longer exists.", SLOT_TAKEN: "The slot is no longer free." };
function showWarehouse() {
  var canAct = S.role === "warehouse" || S.role === "admin";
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
  var nav = (S.role === "ops" || S.role === "admin") ? opsTabs("warehouse") : null;
  mount(h("div", {}, topbar("Role: " + (S.role === "ops" ? "Ops (read-only)" : S.role === "admin" ? "Admin" : "Warehouse"), extra), h("main", { class: "wide col", style: "gap:16px" }, nav,
    h("div", { class: "row between" }, h("div", {}, h("h2", {}, "Warehouse dock requests"), h("p", { class: "muted small", style: "margin:0" }, "All times 24h IST (Asia/Kolkata). Confirm or reject before expiry.")), count), body), footer()));
  load(); every(15000, load);
}
function opsTabs(on) {
  var tabs = [["handoffs", "Hand-offs"], ["warehouse", "Warehouse queue"], ["fleet", "Fleet map"]];
  if (S.role === "admin") tabs.push(["data", "Data"]);
  return h("div", { class: "tabs" }, tabs.map(function (t) {
    return h("button", { class: "tab" + (t[0] === on ? " on" : ""), onclick: function () { t[0] === "handoffs" ? showOps("handoffs") : t[0] === "warehouse" ? showWarehouse() : t[0] === "data" ? showData() : showFleet(); } }, t[1]);
  }));
}

// ---------------------------------------------------------------- admin data screen (CMS)
function showData(selected) {
  var side = h("div", { class: "col" }), main = h("div", { class: "col" }), charts = h("div", { class: "col" }), audit = h("div", { class: "col" });
  var cur = { table: selected || "appointments", q: "", page: 1 };
  function guard(r) { if (r.status === 403) { toast("Admin only."); return false; } return true; }
  function loadOverview() {
    api("GET", "/admin/overview").then(function (r) {
      if (!guard(r)) return;
      side.textContent = ""; charts.textContent = "";
      side.append(h("h3", {}, "Tables and views"));
      r.body.tables.forEach(function (t) {
        side.append(h("button", { class: "chip" + (t.name === cur.table ? " on" : ""), onclick: function () { cur.table = t.name; cur.q = ""; cur.page = 1; loadOverview(); loadTable(); } },
          t.name + " · " + t.rows + (t.kind === "view" ? " (view)" : "")));
      });
      Object.keys(r.body.breakdowns).forEach(function (label) {
        var rows = r.body.breakdowns[label], total = rows.reduce(function (a, x) { return a + x.n; }, 0);
        charts.append(h("div", { class: "card col" }, h("strong", {}, label), rows.map(function (x) {
          return h("div", { class: "row" }, h("span", { class: "mono small" }, x.key + " · " + x.n), h("meter", { value: x.n, min: 0, max: total || 1 }));
        })));
      });
    }).catch(function (e) { if (e.message !== "expired") toast("Cannot reach the service."); });
  }
  function loadTable() {
    api("GET", "/admin/tables/" + cur.table + "?page=" + cur.page + "&q=" + encodeURIComponent(cur.q)).then(function (r) {
      if (!guard(r)) return;
      var d = r.body; main.textContent = "";
      if (r.status !== 200) { main.append(h("p", { class: "muted" }, "Could not load this table.")); return; }
      var search = h("input", { type: "search", placeholder: "Search this table", value: cur.q, "aria-label": "Search" });
      search.addEventListener("keydown", function (e) { if (e.key === "Enter") { cur.q = search.value; cur.page = 1; loadTable(); } });
      var ro = d.editable.length ? "Editable columns: " + d.editable.join(", ") + " (each edit is logged)" : "Read-only: this data changes only through the booking rules.";
      main.append(h("div", { class: "row between" }, h("h3", {}, d.table + " (" + d.total + (d.capped ? "+" : "") + ")"), h("span", { class: "muted small" }, ro)), search);
      var head = h("tr", {}, d.columns.map(function (c) { return h("th", {}, c + (d.editable.indexOf(c) >= 0 ? " ✎" : "")); }));
      var body = d.rows.map(function (row) {
        var key = d.key ? row[d.columns.indexOf(d.key)] : null;
        return h("tr", {}, row.map(function (v, i) {
          var col = d.columns[i], td = h("td", { class: "mono small" }, v === null ? "∅" : String(v));
          if (key !== null && d.editable.indexOf(col) >= 0) {
            td.classList.add("editable"); td.title = "Click to edit";
            td.addEventListener("click", function () { editCell(td, d.table, key, col, v); });
          }
          return td;
        }));
      });
      main.append(h("div", { class: "scroll" }, h("table", {}, h("thead", {}, head), h("tbody", {}, body))));
      main.append(h("div", { class: "row between" },
        h("button", { class: "btn ghost sm", disabled: d.page <= 1, onclick: function () { cur.page--; loadTable(); } }, "Previous"),
        h("span", { class: "muted small" }, "Page " + d.page + " of " + d.pages),
        h("button", { class: "btn ghost sm", disabled: d.page >= d.pages, onclick: function () { cur.page++; loadTable(); } }, "Next")));
    }).catch(function (e) { if (e.message !== "expired") toast("Cannot reach the service."); });
  }
  function editCell(td, table, key, col, old) {
    var inp = h("input", { value: old === null ? "" : String(old), "aria-label": "New value for " + col, maxlength: 80 });
    var save = h("button", { class: "btn primary sm", onclick: function () {
      save.disabled = true;
      api("PATCH", "/admin/tables/" + table + "/rows/" + encodeURIComponent(key), { column: col, old: old === null ? null : String(old), new: inp.value }).then(function (r) {
        if (r.status === 200) { toast("Saved. Logged in the audit list."); loadTable(); loadAudit(); }
        else if (r.status === 409) { toast("Someone changed this row. Reloaded; try again."); loadTable(); }
        else { save.disabled = false; toast(r.status === 422 ? "That value is not valid for this field." : "Not allowed."); }
      }).catch(function (e) { save.disabled = false; if (e.message !== "expired") toast("Cannot reach the service. Nothing changed."); });
    } }, "Save");
    td.textContent = ""; td.append(inp, h("div", { class: "row" }, save, h("button", { class: "btn ghost sm", onclick: loadTable }, "Cancel")));
    inp.focus();
  }
  function loadAudit() {
    api("GET", "/admin/audit").then(function (r) {
      if (r.status !== 200) return;
      audit.textContent = ""; audit.append(h("h3", {}, "Recent edits"));
      if (!r.body.entries.length) audit.append(h("p", { class: "muted small" }, "No edits yet."));
      r.body.entries.slice(0, 10).forEach(function (e) { audit.append(h("div", { class: "mono small" }, e.at.slice(0, 19).replace("T", " ") + " · " + e.who + " · " + e.table + "." + e.column + " " + e.key + ": " + e.old + " → " + e.new)); });
    });
  }
  var staffBox = h("div", { class: "card col" });
  function loadStaff() {
    api("GET", "/admin/staff").then(function (r) {
      if (r.status !== 200) return;
      staffBox.textContent = ""; staffBox.append(h("h3", {}, "Staff logins"), h("p", { class: "muted small" }, "Default admin: " + r.body.default_admin + " (from the server environment, always works, not listed here). Passwords are stored only as hashes."));
      r.body.users.forEach(function (u) {
        var pw = h("input", { type: "password", placeholder: "New password (12+)", "aria-label": "New password for " + u.username, autocomplete: "new-password" });
        function patch(body, ok) { api("PATCH", "/admin/staff/" + encodeURIComponent(u.username), body).then(function (x) { if (x.status === 200) { toast(ok); loadStaff(); loadAudit(); } else toast(x.body.detail || "Not allowed."); }); }
        staffBox.append(h("div", { class: "row between wrap" }, h("span", { class: "mono small" }, u.username + " · " + u.role + (u.active ? "" : " · DISABLED") + (u.last_login_at ? " · last login " + u.last_login_at.slice(0, 16).replace("T", " ") : " · never logged in")),
          h("div", { class: "row" }, pw, h("button", { class: "btn ghost sm", onclick: function () { if (pw.value.length < 12) { toast("Type a new password of 12+ characters first."); return; } patch({ password: pw.value }, "Password reset."); } }, "Reset password"),
            h("button", { class: "btn ghost sm", onclick: function () { patch({ active: !u.active }, u.active ? "Disabled. Their current session ends within 8 hours." : "Enabled."); } }, u.active ? "Disable" : "Enable"))));
      });
      if (!r.body.users.length) staffBox.append(h("p", { class: "muted small" }, "No staff logins yet."));
      var un = h("input", { placeholder: "Username", "aria-label": "New username", maxlength: 40, autocomplete: "off" });
      var role = h("select", { "aria-label": "Role" }, ["warehouse", "ops", "admin"].map(function (x) { return h("option", { value: x }, x); }));
      var pass = h("input", { type: "password", placeholder: "Password (12+)", "aria-label": "Initial password", autocomplete: "new-password" });
      staffBox.append(h("div", { class: "row wrap" }, un, role, pass, h("button", { class: "btn primary sm", onclick: function () {
        api("POST", "/admin/staff", { username: un.value, role: role.value, password: pass.value }).then(function (x) {
          if (x.status === 200) { toast("Created " + un.value + ". Tell them the password in person."); loadStaff(); loadAudit(); } else toast(x.body.detail || "Could not create.");
        });
      } }, "Add user")));
    });
  }
  mount(h("div", {}, topbar("Role: Admin · Data", null), h("main", { class: "wide col" }, opsTabs("data"), h("div", { class: "split" }, h("section", { class: "col" }, side, charts), h("section", { class: "col" }, staffBox, main, audit)), footer())));
  loadOverview(); loadTable(); loadAudit(); loadStaff();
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
  mount(h("div", {}, topbar("Role: " + (S.role === "admin" ? "Admin" : "Ops"), extra), h("main", { class: "wide col", style: "gap:16px" }, opsTabs("handoffs"),
    h("div", { class: "split" }, h("section", { class: "col" }, h("div", { class: "row between" }, h("h2", {}, "Ops hand-offs"), count), h("button", { class: "btn ghost sm", onclick: function () { api("POST", "/ops/reconcile").then(function (r) { toast(r.status === 200 ? "Bad-data sweep done: " + (r.body.actions || []).length + " action(s)." : "Sweep failed."); load(); }); } }, "Run bad-data sweep"), h("button", { class: "btn ghost sm", onclick: function () { api("POST", "/ops/ladder").then(function (r) { toast(r.status === 200 ? "Escalation ladder done: " + (r.body.actions || []).length + " action(s)." : "Ladder failed."); load(); }); } }, "Run escalation ladder"), chips, list), h("section", {}, panel))), footer()));
  drawChips(); load(); every(15000, load);
}


// ---------------------------------------------------------------- ops: fleet map (positions are SIMULATED unless a driver shared one)
function showFleet() {
  var st = { data: null, chip: "all", fac: "all", sel: null, map: null, pins: null, mode: "tiles", tileOk: 0, tileErr: 0, fitted: false, leafletTried: false };
  var mapBox = h("div", { class: "fl-map", role: "application", "aria-label": "Fleet map" }), canvas = h("canvas", { class: "fl-canvas hidden", width: 900, height: 420, "aria-label": "Schematic fleet map (tiles unavailable)" });
  var note = h("div", { class: "fl-note hidden", role: "status" });
  var tiles = h("div", { class: "fl-tiles" }), badge = h("span", { class: "tag fl-sim hidden" }, "Simulated positions"), clock = h("span", { class: "mono muted small" });
  var list = h("div", { class: "fl-list" }), detail = h("div", { class: "card col fl-detail" }), shown = h("span", { class: "mono muted small" });
  var facSel = h("select", { "aria-label": "Filter by facility", onchange: function () { st.fac = facSel.value; draw(); } }, h("option", { value: "all" }, "All facilities"));
  var chips = h("div", { class: "row wrap" });
  function cls(d) { return d.mismatch ? "bad" : d.late ? "late" : "ok"; }
  function hh(iso) { return iso ? hhmm(iso) + " IST" : "-"; }
  function visible() {
    return (st.data ? st.data.drivers : []).filter(function (d) {
      return (st.chip === "all" || (st.chip === "late" && d.late && !d.mismatch) || (st.chip === "mismatch" && d.mismatch)) && (st.fac === "all" || d.facility_id === st.fac);
    });
  }
  function tile(label, v, c) { return h("div", { class: "fl-tile" }, h("span", { class: "muted small" }, label), h("span", { class: "fl-num " + (c || "") }, String(v))); }
  function drawChips() {
    chips.textContent = "";
    [["all", "All"], ["late", "Late"], ["mismatch", "Mismatch"]].forEach(function (c) {
      chips.append(h("button", { class: "chip" + (st.chip === c[0] ? " on" : ""), onclick: function () { st.chip = c[0]; draw(); } }, c[1]));
    });
  }
  function drawDetail() {
    detail.textContent = "";
    var d = st.data && st.data.drivers.filter(function (x) { return x.shipment_id === st.sel; })[0];
    if (!d) { detail.append(h("p", { class: "muted small m0" }, "Select a vehicle on the map or in the list.")); return; }
    detail.append(h("div", { class: "row between wrap" }, h("div", { class: "row" }, h("span", { class: "mono" }, d.shipment_id), h("span", { class: "mono muted small" }, d.driver_id + " · " + d.driver_phone)),
      h("span", { class: "role" }, "Target: " + d.facility_name)),
      h("div", { class: "fl-kv" },
        kv("Last position time", d.recorded_at ? hh(d.recorded_at) + (d.stale ? " (stale)" : "") : "no position yet"), kv("Source", d.source || "-"),
        kv("Distance to the facility", d.distance_km === null ? "-" : d.distance_km + " km (straight line)"), kv("Speed assumption", d.speed_kmh + " km/h"),
        kv("Arrives at gate (position)", hh(d.arrival_position)), kv("Arrives at gate (declared)", hh(d.arrival_declared)),
        kv("Done unloading (position)", hh(d.eta_position)), kv("Done unloading (declared)", hh(d.eta_declared)), kv("Gap", d.gap_min === null ? "-" : (d.gap_min > 0 ? "+" : "") + d.gap_min + " min"),
        kv("Confidence", d.confidence || "-"), kv("Buffers", "Gate " + d.buffers.gate_entry_min + " min, unload " + d.buffers.unload_min + " min"), kv("Next shipment", d.next_shipment || "none scheduled")));
  }
  function kv(k, v) { return h("div", { class: "fl-cell" }, h("span", { class: "muted small" }, k), h("span", { class: "mono small" }, v)); }
  function drawList() {
    list.textContent = "";
    var rows = visible();
    shown.textContent = rows.length + " shown";
    if (!rows.length) {
      list.append(h("div", { class: "empty" }, h("p", { class: "m0" }, st.data && st.data.drivers.length ? "No active vehicles match this filter." : "No driver has a trip in progress."),
        h("button", { class: "btn sm", onclick: function () { st.chip = "all"; st.fac = "all"; facSel.value = "all"; draw(); } }, "Reset filters")));
      return;
    }
    rows.forEach(function (d) {
      list.append(h("button", { class: "hrow" + (d.shipment_id === st.sel ? " sel" : ""), onclick: function () { st.sel = d.shipment_id; draw(); } },
        h("div", { class: "row between" }, h("div", { class: "row" }, h("span", { class: "mono" }, d.shipment_id), h("span", { class: "tag" }, d.status)),
          d.mismatch ? h("span", { class: "badge b-CRITICAL" }, "mismatch") : d.late ? h("span", { class: "badge b-MEDIUM" }, "late") : null),
        h("div", { class: "row between mono muted small" }, h("span", {}, d.driver_id + " · " + d.driver_phone), h("span", {}, d.distance_km === null ? "no position yet" : d.distance_km + " km")),
        d.has_position ? h("div", { class: "row between mono small" }, h("span", {}, "Arrives " + hhmm(d.arrival_position) + " by position · " + hhmm(d.arrival_declared) + " declared"),
          h("span", { class: "badge " + (d.confidence === "HIGH" ? "b-OK" : "b-LOW") }, d.confidence)) : h("div", { class: "mono muted small" }, "Waiting for a first position")));
    });
  }
  // ---- the map: Leaflet when its vendored files and the tiles work, a plain canvas schematic otherwise
  function pinFor(d) { return L.marker([d.position.lat, d.position.lon], { title: d.shipment_id, icon: L.divIcon({ className: "fl-pin fl-" + cls(d) + (d.shipment_id === st.sel ? " fl-sel" : ""), iconSize: [16, 16] }) })
    .on("click", function () { st.sel = d.shipment_id; draw(); }); }
  function drawLeaflet() {
    if (!st.map || !st.data) return;
    if (st.pins) st.pins.clearLayers(); else st.pins = L.layerGroup().addTo(st.map);
    st.data.facilities.forEach(function (f) {
      var tip = document.createElement("span"); tip.textContent = f.name;
      L.marker([f.lat, f.lon], { title: f.name, icon: L.divIcon({ className: "fl-fac", iconSize: [16, 16] }) }).bindTooltip(tip, { permanent: false }).addTo(st.pins);
    });
    visible().forEach(function (d) { if (d.position) pinFor(d).addTo(st.pins); });
    st.map.invalidateSize();
    if (!st.fitted) { var pts = st.data.facilities.map(function (f) { return [f.lat, f.lon]; }).concat(st.data.drivers.filter(function (d) { return d.position; }).map(function (d) { return [d.position.lat, d.position.lon]; })); if (pts.length) { st.map.fitBounds(pts, { padding: [30, 30], maxZoom: 9 }); st.fitted = true; } }
  }
  function drawCanvas() {
    var g = canvas.getContext("2d"), W = canvas.width, H = canvas.height; g.clearRect(0, 0, W, H); g.fillStyle = "#f8fafc"; g.fillRect(0, 0, W, H);
    if (!st.data) return;
    var pts = st.data.facilities.map(function (f) { return { lat: f.lat, lon: f.lon }; }).concat(st.data.drivers.filter(function (d) { return d.position; }).map(function (d) { return d.position; }));
    if (!pts.length) return;
    var la = pts.map(function (p) { return p.lat; }), lo = pts.map(function (p) { return p.lon; }), minLa = Math.min.apply(null, la), maxLa = Math.max.apply(null, la), minLo = Math.min.apply(null, lo), maxLo = Math.max.apply(null, lo);
    var k = Math.cos(((minLa + maxLa) / 2) * Math.PI / 180), spanX = Math.max((maxLo - minLo) * k, 0.2), spanY = Math.max(maxLa - minLa, 0.2), sc_ = Math.min((W - 80) / spanX, (H - 60) / spanY);
    function px(p) { return [40 + ((p.lon - minLo) * k) * sc_, H - 30 - (p.lat - minLa) * sc_]; }
    g.strokeStyle = "#cbd5e1"; for (var i = 0; i <= 6; i++) { g.beginPath(); g.moveTo(i * W / 6, 0); g.lineTo(i * W / 6, H); g.stroke(); } for (var j = 0; j <= 4; j++) { g.beginPath(); g.moveTo(0, j * H / 4); g.lineTo(W, j * H / 4); g.stroke(); }
    canvas._hit = [];
    g.font = "12px sans-serif";
    st.data.facilities.forEach(function (f) { var q = px(f); g.fillStyle = "#1d4ed8"; g.fillRect(q[0] - 7, q[1] - 7, 14, 14); g.fillStyle = "#111827"; g.fillText(f.name, q[0] + 10, q[1] + 4); });
    visible().forEach(function (d) {
      if (!d.position) return; var q = px(d.position); g.beginPath(); g.arc(q[0], q[1], d.shipment_id === st.sel ? 9 : 7, 0, 7);
      g.fillStyle = d.mismatch ? "#b91c1c" : d.late ? "#b45309" : "#15803d"; g.fill(); if (d.shipment_id === st.sel) { g.lineWidth = 3; g.strokeStyle = "#1d4ed8"; g.stroke(); }
      g.fillStyle = "#111827"; g.fillText(d.shipment_id, q[0] + 10, q[1] - 6); canvas._hit.push({ x: q[0], y: q[1], id: d.shipment_id });
    });
  }
  canvas.addEventListener("click", function (e) {
    var r = canvas.getBoundingClientRect(), x = (e.clientX - r.left) * canvas.width / r.width, y = (e.clientY - r.top) * canvas.height / r.height;
    (canvas._hit || []).forEach(function (hit) { if (Math.abs(hit.x - x) < 12 && Math.abs(hit.y - y) < 12) { st.sel = hit.id; draw(); } });
  });
  function toCanvas(why) {
    st.mode = "canvas"; mapBox.classList.add("hidden"); canvas.classList.remove("hidden"); note.classList.remove("hidden");
    note.textContent = why + " Showing a plain schematic with the same positions (no street map).";
    drawCanvas();
  }
  function startLeaflet() {
    if (st.leafletTried) return; st.leafletTried = true;
    function ok() {
      if (st.mode !== "tiles") return;
      st.map = L.map(mapBox, { attributionControl: true }).setView([27.5, 76.5], 6);
      var t = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "&copy; <a href=\"https://www.openstreetmap.org/copyright\">OpenStreetMap</a> contributors" }).addTo(st.map);
      t.on("tileload", function () { st.tileOk++; });
      t.on("tileerror", function () { st.tileErr++; if (st.tileErr >= 4 && st.tileOk === 0 && st.mode === "tiles") toCanvas("The map tiles could not be loaded."); });
      drawLeaflet();
    }
    if (window.L) return ok();
    var css = document.createElement("link"); css.rel = "stylesheet"; css.href = "/app/static/vendor/leaflet/leaflet.css"; document.head.appendChild(css);
    var sc2 = document.createElement("script"); sc2.src = "/app/static/vendor/leaflet/leaflet.js";
    sc2.addEventListener("load", ok); sc2.addEventListener("error", function () { toCanvas("The street-map library is not installed."); });
    document.head.appendChild(sc2);
  }
  function draw() {
    var d = st.data;
    tiles.textContent = "";
    if (d) {
      tiles.append(tile("Drivers tracked", d.stats.tracked), tile("On time", d.stats.on_time, "ok"), tile("Late (not mismatch)", d.stats.late, "late"), tile("Position mismatch", d.stats.mismatch, "bad"));
      badge.classList.toggle("hidden", !d.simulated); clock.textContent = hhmm(d.now) + " IST (demo clock)";
      if (facSel.options.length === 1) d.facilities.forEach(function (f) { facSel.append(h("option", { value: f.facility_id }, f.name)); });
    }
    drawChips(); drawList(); drawDetail();
    if (st.mode === "canvas") drawCanvas(); else drawLeaflet();
  }
  function load() {
    api("GET", "/ops/fleet").then(function (r) {
      if (r.status !== 200) { list.textContent = ""; list.append(h("div", { class: "err" }, "Could not load the fleet. ", h("button", { class: "btn sm", onclick: load }, "Retry"))); return; }
      st.data = r.body; startLeaflet(); draw();
    }).catch(function (e) { if (e.message !== "expired") toast("Cannot reach the service. Showing the last data."); });
  }
  var extra = [h("span", { class: "dot", title: "Auto-refresh" }), h("span", { class: "muted small" }, "Auto-refresh 15s")];
  mount(h("div", {}, topbar("Role: " + (S.role === "admin" ? "Admin" : "Ops"), extra), h("main", { class: "wide col fl-main" }, opsTabs("fleet"),
    h("div", { class: "row between wrap" }, tiles, h("div", { class: "row fl-badge" }, badge, clock)),
    h("div", { class: "fl-grid" },
      h("section", { class: "col" },
        h("div", { class: "card fl-mapcard" }, h("div", { class: "row between wrap fl-legend" }, h("strong", {}, "Map"), h("div", { class: "row wrap small" },
          h("span", { class: "fl-key fl-ok" }, "On time"), h("span", { class: "fl-key fl-late" }, "Late"), h("span", { class: "fl-key fl-bad" }, "Mismatch"), h("span", { class: "fl-key fl-facility" }, "Facility"))),
          mapBox, canvas, note, h("div", { class: "muted small fl-credit" }, "Positions are simulated for the demo (straight lines, an average speed); the map is a street map only when the tiles load.")),
        detail),
      h("aside", { class: "card col" }, h("div", { class: "row between" }, h("h2", {}, "Tracked vehicles"), shown), chips, h("label", {}, "Facility", facSel), list))), footer()));
  load(); every(15000, load);
}

// ---------------------------------------------------------------- start
S.token = load("tok"); S.role = load("role");
if (S.token && S.role) route(); else showLogin();
