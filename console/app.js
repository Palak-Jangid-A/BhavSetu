/* BhavSetu console: polls the agent state and renders phones, the case board and the trace. */
"use strict";

const S = {
  state: null,
  trace: [],
  traceSince: 0,
  selectedCase: null,
  activeContact: null,
  clicked: {},           // message id -> button id the operator pressed
  samples: [],
  renderKeys: {},
  recording: null,
  v: -1,                 // last state version seen (the server long-polls on it)
  clockBase: null,       // {server, local} so the business clock ticks between updates
};

const $ = (sel, root = document) => root.querySelector(sel);
const el = (tag, attrs = {}, ...kids) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "style") node.style.cssText = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "html") node.innerHTML = v;
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    node.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return node;
};

const inr = (n, d = 0) => "₹" + Number(n).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dayOf = (iso) => { const [y, m, d] = iso.slice(0, 10).split("-").map(Number); return new Date(Date.UTC(y, m - 1, d)); };
const fmtDate = (iso) => { const d = dayOf(iso); return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`; };
const fmtTime = (iso) => iso.slice(11, 16);
const daysBetween = (a, b) => (dayOf(b) - dayOf(a)) / 86400000;

// ngrok's free plan shows a warning page to browser requests unless this header is sent.
const TUNNEL = { "ngrok-skip-browser-warning": "1" };

async function api(path, body, method) {
  const opts = body instanceof FormData
    ? { method: "POST", body, headers: TUNNEL }
    : body !== undefined
      ? { method: method || "POST", headers: { "Content-Type": "application/json", ...TUNNEL }, body: JSON.stringify(body) }
      : { headers: TUNNEL };
  const res = await fetch(path, opts);
  if (!res.ok) {
    let msg = `${res.status}`;
    try { msg = (await res.json()).detail || msg; } catch (_) { /* not JSON */ }
    toast(msg);
    throw new Error(msg);
  }
  return res.json();
}

function toast(text) {
  const t = el("div", { class: "toast", role: "status" }, text);
  document.body.append(t);
  setTimeout(() => t.remove(), 3500);
}

/* ---------------------------------------------------------------- polling */

// Long-poll: the server answers as soon as anything changes, or after 20 seconds.
async function poll() {
  let delay = 60;
  try {
    const s = await api(`/api/state?since=${S.traceSince}&v=${S.v}&wait=20`);
    S.v = s.v;
    S.state = s;
    S.clockBase = { server: Date.parse(s.now), local: Date.now() };
    if (s.trace.length) {
      S.trace.push(...s.trace);
      S.trace = S.trace.slice(-500);
      S.traceSince = s.trace[s.trace.length - 1].id;
      renderTrace(s.trace);
    }
    render();
  } catch (e) {
    $("#clock").textContent = "server not reachable";
    delay = 2000;
  }
  setTimeout(poll, delay);
}

function tickClock() {
  if (!S.clockBase) return;
  const now = new Date(S.clockBase.server + (Date.now() - S.clockBase.local));
  const hh = String(now.getHours()).padStart(2, "0"), mm = String(now.getMinutes()).padStart(2, "0");
  $("#clock").textContent = `${now.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" })}, ${hh}:${mm}`;
}

async function loadSamples() {
  try { S.samples = await api("/api/samples"); } catch (_) { S.samples = []; }
}

/* ---------------------------------------------------------------- render */

function render() {
  const s = S.state;
  if (!s) return;
  tickClock();
  $("#model").textContent = `Language: ${s.llm}`;
  const isLive = (c) => c.channel === "whatsapp" || c.channel === "telegram";
  const live = s.contacts.filter(isLive).length;
  $("#live").hidden = !live;
  $("#live").textContent = `${live} on ${s.contacts.some((c) => c.channel === "telegram") ? "Telegram/WhatsApp" : "WhatsApp"}`;
  $(".sim-banner").textContent = live
    ? `Live mode: ${live} contact${live > 1 ? "s are" : " is"} on real WhatsApp or Telegram. The rest are simulated with sample data.`
    : "Simulation with sample data. Suppliers, buyer and order book are fictional; WhatsApp is simulated unless phones are linked on the setup page.";
  $("#autopilot").checked = s.autopilot;
  $("#quiet-b").checked = !!(s.personas.sup_b && s.personas.sup_b.silent_after_po);
  const owner = s.contacts.find((c) => c.role === "owner");
  if (owner) {
    $("#unit").textContent = `${owner.profile.unit}, ${owner.profile.area}`;
    $("#owner-sub").textContent = owner.channel === "telegram"
      ? "Live on Telegram. Replies go to the chat."
      : owner.channel === "whatsapp"
      ? `Live on WhatsApp ${owner.phone}. Replies go to the phone.`
      : "Chat with BhavSetu, in Kannada";
  }
  const mic = $(".mic");
  const canRecord = s.llm !== "offline parser" && !!navigator.mediaDevices;
  mic.disabled = !canRecord;
  mic.title = canRecord ? "Record a voice note" : "Voice recording needs a Sarvam API key. Use the sample voice note instead.";

  renderChat("owner", $("#owner-chat"));
  renderChips("owner", $("#owner-chips"));
  renderTabs();
  if (S.activeContact) {
    renderChat(S.activeContact, $("#other-chat"));
    renderChips(S.activeContact, $("#other-chips"));
  }
  renderCase();
}

function contactById(id) { return S.state.contacts.find((c) => c.id === id); }

function currentCase() {
  const cases = S.state.cases;
  if (!cases.length) return null;
  return cases.find((c) => c.id === S.selectedCase) || cases[0];
}

/* ---------------- chats ---------------- */

function renderChat(contactId, box) {
  const msgs = S.state.messages.filter((m) => m.contact_id === contactId);
  const gloss = !document.body.classList.contains("no-gloss");
  const key = `${msgs.length}:${msgs.length ? msgs[msgs.length - 1].id : 0}:${msgs.map((m) => m.status || "").join("")}:${JSON.stringify(S.clicked)}:${gloss}:${openCaseKey()}`;
  if (S.renderKeys[box.id] === `${contactId}|${key}`) return;
  const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80 || S.renderKeys[box.id]?.split("|")[0] !== contactId;
  S.renderKeys[box.id] = `${contactId}|${key}`;
  box.replaceChildren();
  if (!msgs.length) {
    box.append(el("p", { class: "empty" }, contactId === "owner"
      ? "Start with the sample voice note below, or type what material the factory needs."
      : "No messages with this contact yet."));
    return;
  }
  const lastWithButtons = [...msgs].reverse().find((m) => m.buttons && m.buttons.length);
  for (const m of msgs) box.append(messageEl(m, m === lastWithButtons));
  if (nearBottom) box.scrollTop = box.scrollHeight;
}

function openCaseKey() {
  return S.state.cases.map((c) => `${c.id}:${c.state}`).join(",");
}

function messageEl(m, buttonsLive) {
  const fromAgent = m.direction === "out";
  const wrap = el("div", { class: `msg ${fromAgent ? "from-agent" : "from-person"}` });
  const p = m.payload || {};
  const bubbleClass = ["bubble"];
  if (m.kind === "summary") bubbleClass.push("summary");
  if (p.type === "quote_blocked" || p.type === "dispatch_alert") bubbleClass.push("blocked");
  const bubble = el("div", { class: bubbleClass.join(" ") });

  if (m.kind === "voice") {
    const bars = Array.from({ length: 22 }, (_, i) => el("i", { style: `height:${6 + Math.round(14 * Math.abs(Math.sin(i * 1.7 + m.id)))}px` }));
    bubble.append(el("div", { class: "voice" }, "▶", el("span", { class: "wave", "aria-hidden": "true" }, bars),
      el("span", { class: "dur" }, `0:0${p.duration || 7}`)));
    bubble.append(el("div", { class: "voice-transcript" }, p.transcript || m.text));
  } else if (m.kind === "image") {
    if (p.slip) bubble.append(slipEl(p.slip));
    else if (p.url) bubble.append(el("img", { class: "photo", src: p.url, alt: p.caption || "Photo from supplier" }));
    if (m.text && m.text !== p.caption) bubble.append(el("div", {}, m.text));
  } else {
    bubble.append(document.createTextNode(m.text));
  }
  if (m.en) bubble.append(el("span", { class: "gloss" }, m.en));
  if (p.po_url) bubble.append(el("div", {}, el("a", { href: p.po_url, target: "_blank", rel: "noopener" }, "Open the purchase order")));
  else if (m.kind === "po" && m.case_id) bubble.append(el("div", {}, el("a", { href: `/api/cases/${m.case_id}/po`, target: "_blank", rel: "noopener" }, "View PO")));
  if (fromAgent && m.status === "failed" && m.error) {
    bubble.append(el("span", { class: "send-error" }, `Not delivered: ${m.error}`));      // visible without hovering
  }
  bubble.append(el("span", { class: "meta" }, fmtTime(m.ts), fromAgent ? deliveryEl(m) : null));
  wrap.append(bubble);

  if (m.buttons && m.buttons.length) {
    const chosen = S.clicked[m.id];
    const row = el("div", { class: "reply-buttons" });
    m.buttons.forEach((b, i) => {
      const primary = i === 0 && /^(approve|send_quote|backup|received)/.test(b.id);
      row.append(el("button", {
        type: "button",
        class: [primary ? "primary" : "", chosen === b.id ? "chosen" : ""].join(" ").trim() || null,
        disabled: !buttonsLive || !!chosen,
        onclick: () => pressButton(m, b),
      }, chosen === b.id ? `✓ ${b.title}` : b.title));
    });
    wrap.append(row);
  }
  return wrap;
}

const DELIVERY = {
  queued: ["🕓", "Held until they reply: more than 24 hours since they last wrote, so a short template was sent first."],
  sent: ["✓", "Sent to WhatsApp"],
  delivered: ["✓✓", "Delivered to the phone"],
  read: ["✓✓", "Read"],
  failed: ["⚠", "Not delivered"],
};

function deliveryEl(m) {
  if (!m.status || !DELIVERY[m.status]) return null;
  const [mark, label] = DELIVERY[m.status];
  const title = m.status === "failed" && m.error ? `${label}: ${m.error}` : label;
  return el("span", { class: `tick-mark ${m.status}`, title, "aria-label": title }, mark);
}

function slipEl(slip) {
  return el("div", { class: "slip", role: "img", "aria-label": `Handwritten rate slip: ${slip.lines.join(", ")}` },
    el("div", { class: "s-head" }, slip.heading),
    el("div", { class: "s-sub" }, slip.sub || ""),
    slip.lines.map((line, i) => el("div", { class: `s-line${i === slip.circle ? " circled" : ""}` }, el("span", {}, line))));
}

async function pressButton(m, b) {
  S.clicked[m.id] = b.id;
  render();
  await api("/api/sim/send", { contact_id: m.contact_id, button_id: b.id, text: b.title });
}

/* ---------------- chips and composers ---------------- */

const QUICK = {
  owner: ["status", "approve", "ruko", "resume", "override: strategic customer, first order"],
  supplier: ["Sorry sir, no stock this week", "Rs 63,000 per ton + GST, freight 3,000, delivery in 10 days"],
  buyer: [],
};

function renderChips(contactId, box) {
  const contact = contactById(contactId);
  if (!contact) return;
  const key = `${contactId}:${S.samples.length}`;
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.replaceChildren();
  for (const s of S.samples.filter((x) => x.contact_id === contactId)) {
    box.append(el("button", { type: "button", onclick: () => api("/api/sim/send", { contact_id: contactId, sample: s.id }) }, s.label));
  }
  for (const text of QUICK[contact.role] || []) {
    box.append(el("button", { type: "button", onclick: () => api("/api/sim/send", { contact_id: contactId, text }) }, text));
  }
}

function renderTabs() {
  const tabs = $("#contact-tabs");
  const others = S.state.contacts.filter((c) => c.role !== "owner")
    .sort((a, b) => (a.role === "buyer") - (b.role === "buyer"));
  if (!S.activeContact || !others.find((c) => c.id === S.activeContact)) S.activeContact = others[0]?.id;
  const kase = S.state.cases.find((c) => c.kind === "purchase");
  const key = others.map((c) => `${c.id}:${c.channel}:${kase?.lines?.[c.id]?.status || ""}`).join(",") + S.activeContact;
  if (tabs.dataset.key === key) return;
  tabs.dataset.key = key;
  tabs.replaceChildren();
  const langName = { kn: "Kannada", ta: "Tamil", hi: "Hindi", te: "Telugu", en: "English" };
  for (const c of others) {
    const st = kase?.lines?.[c.id]?.status;
    const dot = st === "awarded" ? "win" : ["no_response", "declined"].includes(st) ? "silent" : st ? "live" : "";
    tabs.append(el("button", {
      role: "tab", type: "button", "aria-selected": String(c.id === S.activeContact),
      onclick: () => { S.activeContact = c.id; render(); },
    }, el("span", { class: `dot ${dot}` }), c.name.replace(" (purchase)", ""),
      c.channel === "whatsapp" ? el("span", { class: "wa", title: `Real phone ${c.phone}` }, "WhatsApp")
        : c.channel === "telegram" ? el("span", { class: "wa", title: "Real Telegram chat" }, "Telegram") : null,
      el("span", { class: "lang" }, langName[c.lang] || c.lang)));
  }
  const composer = $(".others .composer");
  composer.dataset.contact = S.activeContact;
  const active = contactById(S.activeContact);
  const real = active && (active.channel === "whatsapp" || active.channel === "telegram");
  const input = composer.querySelector("input[type=text]");
  input.disabled = real;
  composer.querySelectorAll("button, label").forEach((b) => { b.toggleAttribute("disabled", real); b.classList.toggle("off", real); });
  input.placeholder = real
    ? `${active.name} is a real phone (${active.phone}). Replies come from WhatsApp.`
    : `Type as ${active ? active.name.replace(" (purchase)", "") : "this contact"}`;
}

function wireComposers() {
  document.querySelectorAll(".composer").forEach((form) => {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = form.querySelector("input[type=text]");
      const text = input.value.trim();
      if (!text) return;
      input.value = "";
      await api("/api/sim/send", { contact_id: form.dataset.contact, text });
    });
  });
  $("#photo-input").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("contact_id", S.activeContact);
    fd.append("file", file);
    e.target.value = "";
    await api("/api/sim/image", fd);
  });
  $(".mic").addEventListener("click", toggleRecording);
}

async function toggleRecording() {
  const mic = $(".mic");
  if (S.recording) { S.recording.stop(); return; }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const rec = new MediaRecorder(stream);
    const chunks = [];
    rec.ondataavailable = (e) => chunks.push(e.data);
    rec.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      mic.classList.remove("recording");
      S.recording = null;
      const blob = new Blob(chunks, { type: rec.mimeType || "audio/webm" });
      const fd = new FormData();
      fd.append("contact_id", "owner");
      fd.append("file", blob, "voice.webm");
      toast("Transcribing with Sarvam…");
      await api("/api/sim/voice", fd);
    };
    rec.start();
    S.recording = rec;
    mic.classList.add("recording");
    toast("Recording. Press the mic again to send (max 30 seconds).");
    setTimeout(() => S.recording === rec && rec.stop(), 29000);
  } catch (err) {
    toast("Microphone not available in this browser.");
  }
}

/* ---------------- case board ---------------- */

const LINE_STATUS = {
  invited: ["RFQ sent", ""], reminded: ["Reminded, no reply yet", "bad"], confirming: ["Confirming what we read", ""],
  quoted: ["Quoted", ""], negotiating: ["Negotiating", ""], declined: ["Declined", "bad"],
  no_response: ["No reply, moved on", "bad"], awarded: ["PO issued", "good"], not_selected: ["Not selected", ""],
};

function renderCase() {
  const select = $("#case-select");
  const cases = S.state.cases;
  const opts = cases.map((c) => `${c.id}|${c.state}`).join(",");
  if (select.dataset.key !== opts) {
    select.dataset.key = opts;
    select.replaceChildren(...cases.map((c) => el("option", { value: c.id, selected: c.id === currentCase()?.id },
      `${c.id} · ${c.kind === "purchase" ? `${c.quantity} t ${c.material_label}` : `quote, ${c.pieces} ${c.part}s`} · ${c.state.replaceAll("_", " ")}`)));
  }
  const view = $("#case-view");
  const kase = currentCase();
  const key = kase ? JSON.stringify(kase) : "none";
  if (view.dataset.key === key) return;
  view.dataset.key = key;
  view.replaceChildren();
  if (!kase) {
    view.append(el("p", { class: "empty", style: "margin:40px auto" },
      "No case yet. Send the owner's sample voice note to start a purchase."));
    return;
  }
  view.append(kase.kind === "purchase" ? purchaseView(kase) : quoteView(kase));
}

function purchaseView(c) {
  const frag = document.createDocumentFragment();
  const o = c.order || {};
  frag.append(el("div", { class: "case-title" }, `${c.quantity} t ${c.material_label}`));
  frag.append(el("p", { class: "case-sub", html:
    `For the ${o.customer || "stock"} order${o.ref ? ` (${o.ref})` : ""}, due ${fmtDate(o.due)}. Needed by <b>${fmtDate(c.need_by)}</b>. A day late costs ${inr(o.cost_per_day)}.${c.frozen ? " <b>Paused by owner.</b>" : ""}` }));
  frag.append(stepsEl(c));

  const ranking = c.ranking;
  const opt = (sid) => ranking?.options?.find((x) => x.supplier_id === sid);
  const sids = Object.keys(c.lines);
  if (ranking) sids.sort((a, b) => (opt(a) ? ranking.options.indexOf(opt(a)) : 99) - (opt(b) ? ranking.options.indexOf(opt(b)) : 99));

  const promisedDates = sids.map((s) => c.lines[s].quote?.promised).filter(Boolean);
  const all = [c.need_by, o.due, ...promisedDates].filter(Boolean).sort();
  const lo = addDays(all[0], -4);
  const hi = all[all.length - 1];
  const span = Math.max(1, daysBetween(lo, hi) + 2);
  const x = (iso) => Math.min(100, Math.max(0, (daysBetween(lo, iso) / span) * 100));

  const effs = ranking ? ranking.options.map((r) => r.effective) : [];
  const lands = ranking ? ranking.options.map((r) => r.landed.total) : [];
  const maxEff = Math.max(...effs, 1);
  const minLand = Math.min(...lands, maxEff);
  const base = Math.max(0, Math.floor((minLand - (maxEff - minLand) * 0.6) / 1000) * 1000);
  const w = (v) => ((v - base) / Math.max(1, maxEff - base)) * 100;

  const lanes = el("div", { class: "lanes", role: "table", "aria-label": "Supplier comparison" });
  lanes.append(
    el("div", { class: "h", role: "columnheader" }, "Supplier"),
    el("div", { class: "h", role: "columnheader", style: "text-align:right" }, "Rate per t"),
    el("div", { class: "h viz", role: "columnheader" }, ranking ? `Landed + delay risk, axis from ${inr(base)}` : "Landed + delay risk"),
    el("div", { class: "h viz", role: "columnheader" },
      el("div", { class: "ruler-head" },
        el("span", { class: "need-label", style: `left:${x(c.need_by)}%` }, `Need by ${fmtDate(c.need_by)}`),
        o.due ? el("span", { class: "due-label", style: `left:${x(o.due)}%;${x(o.due) > 70 ? "transform:translateX(calc(-100% - 4px))" : ""}` },
          `Due ${fmtDate(o.due)}`) : null)),
  );

  sids.forEach((sid, idx) => {
    const line = c.lines[sid];
    const contact = contactById(sid);
    const r = opt(sid);
    const pick = ranking && ranking.recommended === sid;
    const rowCls = pick ? "row-pick" : "";
    const [label, tone] = LINE_STATUS[line.status] || [line.status, ""];
    const extra = r?.delay?.misses_deadline ? ", misses the date" : pick ? ", recommended" : "";
    const q = line.quote;

    lanes.append(el("div", { class: `${rowCls} ${pick ? "first" : ""}`, role: "cell" },
      el("span", { class: "name" }, contact ? contact.name : sid),
      el("span", { class: `status ${r?.delay?.misses_deadline ? "bad" : tone}` }, label + extra)));
    lanes.append(el("div", { class: `rate ${rowCls}`, role: "cell" },
      q ? [q.first_rate !== q.rate ? el("s", {}, inr(q.first_rate)) : null, inr(q.rate)] : "–"));

    const costCell = el("div", { class: `viz ${rowCls}`, role: "cell" });
    if (r) {
      costCell.append(el("div", { class: "costbar", title: `Landed ${inr(r.landed.total)}, delay risk ${inr(r.delay.expected_cost)}` },
        el("span", { class: "landed", style: `width:${w(r.landed.total)}%` }),
        el("span", { class: "risk", style: `width:${Math.max(0, w(r.effective) - w(r.landed.total))}%` })));
      costCell.append(r.delay.expected_cost > 0
        ? el("div", { class: "cost-num" }, inr(r.landed.total),
            el("span", { class: "risk-txt" }, ` + ${inr(r.delay.expected_cost)} risk`), " = ", el("b", {}, inr(r.effective)))
        : el("div", { class: "cost-num" }, el("b", {}, inr(r.effective)), ", no delay risk"));
    } else {
      costCell.append(el("span", { class: "status" }, q ? "Waiting for the ranking" : ""));
    }
    lanes.append(costCell);

    const rulerCell = el("div", { class: `viz ${rowCls}`, role: "cell" });
    const ruler = el("div", { class: "ruler" }, el("span", { class: "track" }));
    if (o.due) ruler.append(el("span", { class: "due", style: `left:${x(o.due)}%` }));
    ruler.append(el("span", { class: "need", style: `left:${x(c.need_by)}%` }));
    if (q) {
      const rel = contact ? reliability(contact.profile) : { onTime: 1, slip: 0 };
      if (rel.onTime < 1 && rel.slip > 0) {
        const end = addDays(q.promised, rel.slip);
        ruler.append(el("span", { class: "spread", title: `Late ${Math.round((1 - rel.onTime) * 100)}% of the time, by about ${rel.slip} days`,
          style: `left:${x(q.promised)}%;width:${Math.max(1, x(end) - x(q.promised))}%;opacity:${0.25 + (1 - rel.onTime)}` }));
      }
      const late = daysBetween(c.need_by, q.promised) > 0;
      ruler.append(el("span", { class: `pin ${late ? "late" : ""}`, style: `left:${x(q.promised)}%`, title: `Promised ${fmtDate(q.promised)}` }));
      ruler.append(el("span", { class: "pin-label", style: `left:${x(q.promised)}%` }, fmtDate(q.promised)));
    }
    rulerCell.append(ruler);
    lanes.append(rulerCell);
  });
  frag.append(lanes);

  if (ranking?.reason) frag.append(el("p", { class: "reason" }, ranking.reason,
    c.saved_vs_first_quote > 0 ? ` Negotiation saved ${inr(c.saved_vs_first_quote)}.` : ""));
  if (ranking?.notes?.length) frag.append(el("p", { class: "notes" }, ranking.notes.join(" ")));
  if (c.po) frag.append(poCard(c));
  return frag;
}

function reliability(profile) {
  const n = Math.max(1, profile.deliveries || 0);
  return { onTime: (profile.on_time ?? n) / n, slip: profile.late_slip_days || 0 };
}

function addDays(iso, n) {
  const d = dayOf(iso);
  d.setUTCDate(d.getUTCDate() + Math.round(n));
  return d.toISOString().slice(0, 10);
}

function stepsEl(c) {
  const labels = ["Plan", "Ask suppliers", "Read quotes", "Rank", "Negotiate", "Your approval", "PO and dispatch", "Received"];
  const po = c.po?.dispatch_status;
  let doneUpTo = { collecting: 1, negotiating: 4, awaiting_approval: 5, awaiting_dispatch: 6, closed: 8, rejected: 5 }[c.state] ?? 1;
  if (c.state === "collecting") {
    const replied = Object.values(c.lines).filter((l) => !["invited", "reminded"].includes(l.status)).length;
    if (replied) doneUpTo = 2;
  }
  if (po === "received") doneUpTo = 8;
  return el("ol", { class: "steps", "aria-label": "Progress" }, labels.map((t, i) =>
    el("li", { class: i < doneUpTo ? "done" : i === doneUpTo ? "now" : "" }, t)));
}

function poCard(c) {
  const po = c.po;
  const sup = contactById(po.supplier_id);
  const stages = ["awaiting", "acknowledged", "dispatched", "delivered", "received"];
  const at = stages.indexOf(po.dispatch_status);
  return el("dl", { class: "po-card" },
    el("dt", {}, "Purchase order"), el("dd", {}, el("a", { href: `/api/cases/${c.id}/po`, target: "_blank", rel: "noopener" }, po.number)),
    el("dt", {}, "Supplier"), el("dd", {}, `${sup ? sup.name : po.supplier_id}, ${po.quantity} t at ${inr(po.rate)}/t`),
    el("dt", {}, "Approved by"), el("dd", {}, `${po.approved_by}, ${fmtDate(po.issued_at)} ${fmtTime(po.issued_at)}`),
    el("dt", {}, "Delivery"), el("dd", {}, `Promised ${fmtDate(po.promised)}`,
      el("ol", { class: "dispatch" }, ["PO sent", "Acknowledged", "Dispatched", "Delivered", "Received"].map((t, i) =>
        el("li", { class: i <= at ? "done" : "" }, t)))));
}

function quoteView(q) {
  const frag = document.createDocumentFragment();
  const buyer = contactById(q.buyer_id);
  const company = buyer ? buyer.profile.company || buyer.name : q.buyer_id;
  frag.append(el("div", { class: "case-title" }, `${q.pieces} ${q.part}s for ${company}`));
  frag.append(el("p", { class: "case-sub" }, `${q.kg_per_piece} kg each, ${q.finish || "no finish"}. Material priced from the ${q.material_rate_source}.`));
  const states = { awaiting_approval: "Waiting for your approval", blocked: "Blocked by Loss Guard", sent: "Sent to the buyer", won: "Buyer accepted", cancelled: "Cancelled" };
  frag.append(el("p", { class: "case-sub", style: "margin-top:6px" }, el("b", {}, states[q.state] || q.state),
    q.override_reason ? ` (owner override: ${q.override_reason})` : ""));

  const cost = q.cost;
  if (q.verdict) frag.append(el("div", { class: `verdict ${q.verdict.status}` }, q.verdict.message));
  const pts = [cost.per_piece, cost.min_safe_price, q.proposed_price, q.price, q.buyer_target_price].filter((v) => v);
  const lo = Math.min(...pts) * 0.95, hi = Math.max(...pts) * 1.04;
  const X = (v) => ((v - lo) / (hi - lo)) * 100;
  const scale = el("div", { class: "guard-scale", "aria-label": "Price against cost" },
    el("span", { class: "band loss", style: `left:0;width:${X(cost.per_piece)}%` }),
    el("span", { class: "band thin", style: `left:${X(cost.per_piece)}%;width:${X(cost.min_safe_price) - X(cost.per_piece)}%` }),
    el("span", { class: "band safe", style: `left:${X(cost.min_safe_price)}%;width:${100 - X(cost.min_safe_price)}%` }),
    el("span", { class: "tick", style: `left:${X(cost.per_piece)}%` }, el("span", {}, `Cost ${inr(cost.per_piece, 2)}`)),
    el("span", { class: "tick bottom", style: `left:${X(cost.min_safe_price)}%` }, el("span", {}, `Safe ${inr(cost.min_safe_price, 2)}`)),
    el("span", { class: "tick", style: `left:${X(q.proposed_price)}%` }, el("span", {}, `Proposed ${inr(q.proposed_price)}`)));
  if (q.buyer_target_price) scale.append(el("span", { class: "tick price bottom", style: `left:${X(q.buyer_target_price)}%` },
    el("span", {}, `Buyer ${inr(q.buyer_target_price)}`)));
  if (q.price !== q.proposed_price && q.price !== q.buyer_target_price) scale.append(el("span", { class: "tick price", style: `left:${X(q.price)}%` },
    el("span", {}, `Chosen ${inr(q.price)}`)));
  frag.append(scale);
  const table = el("table", { class: "costlines" }, el("tbody", {},
    cost.lines.map((l) => el("tr", {}, el("td", {}, l.label), el("td", {}, inr(l.amount)))),
    el("tr", { class: "total" }, el("td", {}, `Cost for ${q.pieces} pcs`), el("td", {}, `${inr(cost.total)} (${inr(cost.per_piece, 2)}/pc)`))));
  frag.append(table);

  frag.append(el("p", { class: "notes" }, `Delivery promised: ${fmtDate(q.delivery_date)}. Quote valid 7 days, with a material price clause.`));
  return frag;
}

/* ---------------- trace ---------------- */

function renderTrace(items) {
  const list = $("#trace");
  const nearBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 120;
  for (const t of items) {
    if (t.action === "checkpoint") continue;
    const li = el("li", { class: `k-${t.kind} fresh` },
      el("time", { datetime: t.ts }, t.ts.slice(11, 19)),
      el("div", {}, el("span", { class: "who" }, t.agent), el("span", { class: "what" }, t.action),
        el("span", { class: "detail" }, t.detail),
        t.kind === "plan" && t.data?.steps ? el("ol", { class: "steps-inline" }, t.data.steps.map((s) => el("li", {}, s))) : null));
    list.append(li);
    setTimeout(() => li.classList.remove("fresh"), 1700);
  }
  while (list.children.length > 400) list.firstChild.remove();
  if (nearBottom) list.scrollTop = list.scrollHeight;
}

/* ---------------- controls ---------------- */

function wireControls() {
  document.querySelectorAll("[data-skip]").forEach((b) =>
    b.addEventListener("click", () => api("/api/clock/advance", JSON.parse(b.dataset.skip))));
  $("#next-event").addEventListener("click", async () => {
    const r = await api("/api/clock/next", {});
    if (!r.skipped) toast(r.detail);
  });
  $("#autopilot").addEventListener("change", (e) => api("/api/sim/autopilot", { on: e.target.checked }));
  $("#quiet-b").addEventListener("change", (e) => api("/api/sim/persona", { contact_id: "sup_b", silent_after_po: e.target.checked }));
  $("#gloss").addEventListener("change", (e) => { document.body.classList.toggle("no-gloss", !e.target.checked); render(); });
  $("#case-select").addEventListener("change", (e) => { S.selectedCase = e.target.value; render(); });
  $("#reset").addEventListener("click", async () => {
    if (!confirm("Start the demo again from a fresh day? All cases and messages will be cleared.")) return;
    await api("/api/demo/reset", {});
    S.trace = []; S.clicked = {}; S.selectedCase = null; S.renderKeys = {};
    $("#trace").replaceChildren();
    document.querySelectorAll("[data-key]").forEach((n) => delete n.dataset.key);
    await loadSamples();
  });
}

wireControls();
wireComposers();
setInterval(tickClock, 1000);
loadSamples().then(poll);
