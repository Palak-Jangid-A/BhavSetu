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
/* Line icons (24px grid, stroke = currentColor). No emoji anywhere in the console. */
const ICONS = {
  mic: '<path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3z"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/>',
  play: '<path d="M8 5.5v13l10.5-6.5z" fill="currentColor" stroke="none"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  checks: '<path d="M2.5 12.5L7 17l9.5-9.5"/><path d="M11.5 16.5l.5.5 9.5-9.5"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  alert: '<path d="M12 4l9 16H3z"/><path d="M12 10v4.5M12 17.4v.2"/>',
  forward: '<path d="M14 5l6 6-6 6"/><path d="M20 11H10a6 6 0 0 0-6 6v2"/>',
  pen: '<path d="M4 20l4-1 11-11-3-3L5 16z"/><path d="M14 6l3 3"/>',
  star: '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8L3.5 9.7l5.9-.9z" fill="currentColor" stroke="none"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
  telegram: '<path d="M21 4.5L2.8 11.4l5.8 2 2.2 6.3 3.3-3.9 5.1 3.8z"/><path d="M8.6 13.4l9.3-6.6"/>',
  whatsapp: '<path d="M4.3 19.7l1.2-3.9a8 8 0 1 1 2.9 2.8z"/><path d="M9.2 8.8c.2 2.6 2.4 5 5.3 5.7l1.1-1.3 1.8.9-.4 1.6c-3.8.3-7.7-3.3-7.6-7.2l1.6-.5.8 1.8z"/>',
  shield: '<path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/><path d="M9 12l2 2 4-4"/>',
  coins: '<ellipse cx="12" cy="7" rx="7" ry="3"/><path d="M5 7v5c0 1.7 3.1 3 7 3s7-1.3 7-3V7"/><path d="M5 12v5c0 1.7 3.1 3 7 3s7-1.3 7-3v-5"/>',
  scale: '<path d="M12 4v16M6 20h12"/><path d="M5 8h14"/><path d="M5 8l-2.5 6a2.5 2.5 0 0 0 5 0zM19 8l-2.5 6a2.5 2.5 0 0 0 5 0z"/>',
  bank: '<path d="M3 9l9-5 9 5"/><path d="M5 9v8M9.5 9v8M14.5 9v8M19 9v8M3 20h18"/>',
  inbox: '<path d="M4 13l2.5-7h11L20 13v6H4z"/><path d="M4 13h4.5l1 2h5l1-2H20"/>',
};
function icon(name, cls = "") {
  const span = document.createElement("span");
  span.className = `ico ${cls}`.trim();
  span.setAttribute("aria-hidden", "true");
  span.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ""}</svg>`;
  return span;
}
const CHANNEL = { telegram: "Telegram", whatsapp: "WhatsApp" };
const shortName = (c) => c.name.replace(" (purchase)", "").replace(" (owner)", "");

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
  renderLive(s);
  $("#autopilot").checked = s.autopilot;
  $("#quiet-b").checked = !!(s.personas.sup_b && s.personas.sup_b.silent_after_po);
  $("#newbank-b").checked = !!(s.personas.sup_b && s.personas.sup_b.new_bank_details);
  const owner = s.contacts.find((c) => c.role === "owner");
  if (owner) {
    $("#unit").textContent = `${owner.profile.unit}, ${owner.profile.area}`;
    $("#owner-title").textContent = owner.channel === "telegram" ? "Owner's Telegram" : "Owner's WhatsApp";
    const chan = $("#owner-chan");
    chan.hidden = !CHANNEL[owner.channel];
    if (CHANNEL[owner.channel] && chan.dataset.key !== owner.channel) {
      chan.dataset.key = owner.channel;
      chan.replaceChildren(icon(owner.channel), "Live");
      chan.title = `This chat is a real ${CHANNEL[owner.channel]} chat`;
    }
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
  renderValue(s.value || {});
  if ($("#scores").open) renderScores();
}

// Which contacts are on a real phone, by channel: "1 on Telegram", "2 on WhatsApp", with names on hover.
function renderLive(s) {
  const box = $("#live");
  const groups = {};
  for (const c of s.contacts) if (CHANNEL[c.channel]) (groups[c.channel] ||= []).push(shortName(c));
  const key = JSON.stringify(groups);
  const any = Object.keys(groups).length > 0;
  box.hidden = !any;
  if (box.dataset.key !== key) {
    box.dataset.key = key;
    box.replaceChildren(...Object.entries(groups).map(([chan, names]) =>
      el("span", { class: `model live ${chan}`, title: `Live on ${CHANNEL[chan]}: ${names.join(", ")}` },
        icon(chan), `${names.length} on ${CHANNEL[chan]}`)));
  }
  const who = Object.entries(groups).map(([chan, names]) => `${names.join(", ")} on ${CHANNEL[chan]}`).join("; ");
  $(".sim-banner").textContent = any
    ? `Live mode: ${who}. Everyone else is simulated with sample data.`
    : "Simulation with sample data. Suppliers, buyer and order book are fictional; WhatsApp is simulated unless phones are linked on the setup page.";
}

// What BhavSetu has saved or protected so far, in rupees. Only non-zero items show.
function renderValue(v) {
  const box = $("#value");
  const items = [
    ["coins", "negotiated off quotes", v.negotiated],
    ["scale", "loss avoided by Loss Guard", v.loss_avoided],
    ["shield", "payment held: bank details changed", v.fraud_held],
    ["inbox", "collected from buyers", v.collected],
    ["clock", "late-payment interest claimable", v.interest],
  ].filter(([, , n]) => n > 0);
  const key = JSON.stringify(items);
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.hidden = !items.length;
  box.replaceChildren(el("span", { class: "value-title" }, "BhavSetu so far"),
    ...items.map(([ic, label, n]) => el("span", { class: "value-item" }, icon(ic), el("b", {}, inr(n)), ` ${label}`)));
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
    bubble.append(el("div", { class: "voice" }, icon("play", "play"), el("span", { class: "wave", "aria-hidden": "true" }, bars),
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
  if (p.link_url) bubble.append(el("div", { class: "msg-link" }, el("a", { href: p.link_url, target: "_blank", rel: "noopener" }, icon("link"), p.link_label || "Open the link")));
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
      }, chosen === b.id ? [icon("check"), ` ${b.title}`] : b.title));
    });
    wrap.append(row);
  }
  return wrap;
}

const DELIVERY = {
  queued: ["clock", "Held until they reply: more than 24 hours since they last wrote, so a short template was sent first."],
  sent: ["check", "Sent to the phone"],
  delivered: ["checks", "Delivered to the phone"],
  read: ["checks", "Read"],
  failed: ["alert", "Not delivered"],
};

function deliveryEl(m) {
  if (!m.status || !DELIVERY[m.status]) return null;
  const [mark, label] = DELIVERY[m.status];
  const title = m.status === "failed" && m.error ? `${label}: ${m.error}` : label;
  const mk = el("span", { class: `tick-mark ${m.status}`, title, role: "img", "aria-label": title }, icon(mark));
  return mk;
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
  owner: ["status", "approve", "ruko", "resume", "override: strategic customer, first order", "scorecard",
    "paid, UTR HDFCN52026111912345"],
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
    box.append(el("button", { type: "button", class: "sample", onclick: () => api("/api/sim/send", { contact_id: contactId, sample: s.id }) },
      s.icon ? icon(s.icon) : null, s.label));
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
      CHANNEL[c.channel] ? el("span", { class: `wa ${c.channel}`, title: c.channel === "whatsapp" ? `Real phone ${c.phone}` : "Real Telegram chat" },
        icon(c.channel), CHANNEL[c.channel]) : null,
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
    ? `${shortName(active)} is a real ${CHANNEL[active.channel]} chat. Replies come from the phone.`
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
      el("span", { class: "name" }, contact ? contact.name : sid, scoreBadge(sid)),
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

function scoreOf(sid) { return (S.state.scorecards || []).find((c) => c.supplier_id === sid); }

function scoreBadge(sid) {
  const sc = scoreOf(sid);
  if (!sc) return null;
  const weakest = sc.parts.find((p) => p.key === sc.weakest);
  const band = sc.band.toLowerCase().replace(/[^a-z]+/g, "-");
  return el("button", {
    type: "button", class: `score-badge ${band}`, onclick: () => openScores(sid),
    title: `${sc.score.toFixed(0)}/100, ${sc.band}${sc.provisional ? " (few deliveries yet)" : ""}. Weakest: ${weakest.label.toLowerCase()}, ${weakest.evidence}. Click for the full scorecard.`,
    "aria-label": `Rated ${sc.stars} out of 5, ${sc.band}`,
  }, icon("star"), sc.stars.toFixed(1));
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
  const labels = ["Plan", "Ask suppliers", "Read quotes", "Rank", "Negotiate", "Your approval", "PO and dispatch", "Check at gate", "Paid"];
  let doneUpTo = { collecting: 1, negotiating: 4, awaiting_approval: 5, awaiting_dispatch: 6, awaiting_inspection: 7,
    awaiting_payment: 8, closed: 9, rejected: 5 }[c.state] ?? 1;
  if (c.state === "collecting") {
    const replied = Object.values(c.lines).filter((l) => !["invited", "reminded"].includes(l.status)).length;
    if (replied) doneUpTo = 2;
  }
  return el("ol", { class: "steps", "aria-label": "Progress" }, labels.map((t, i) =>
    el("li", { class: i < doneUpTo ? "done" : i === doneUpTo ? "now" : "" }, t)));
}

function poCard(c) {
  const po = c.po;
  const sup = contactById(po.supplier_id);
  const stages = ["awaiting", "acknowledged", "dispatched", "delivered", "received"];
  let at = stages.indexOf(po.dispatch_status);
  if (po.inspection) at = 5;
  if (po.payment?.status === "paid") at = 6;
  const card = el("dl", { class: "po-card" },
    el("dt", {}, "Purchase order"), el("dd", {}, el("a", { href: `/api/cases/${c.id}/po`, target: "_blank", rel: "noopener" }, po.number)),
    el("dt", {}, "Supplier"), el("dd", {}, `${sup ? sup.name : po.supplier_id}, ${po.quantity} t at ${inr(po.rate)}/t`),
    el("dt", {}, "Approved by"), el("dd", {}, `${po.approved_by}, ${fmtDate(po.issued_at)} ${fmtTime(po.issued_at)}`),
    el("dt", {}, "Delivery"), el("dd", {}, `Promised ${fmtDate(po.promised)}`,
      el("ol", { class: "dispatch" }, ["PO sent", "Acknowledged", "Dispatched", "Delivered", "Received", "Checked", "Paid"].map((t, i) =>
        el("li", { class: i <= at ? "done" : "" }, t)))));
  if (po.inspection) {
    const i = po.inspection;
    const bits = [i.late_days ? `${i.late_days} days late` : "on time",
      i.rejected_kg ? `${i.rejected_kg} kg rejected (${i.reason})` : "nothing rejected",
      i.short_t > 0.0005 ? `${i.short_t} t short` : "full quantity",
      i.docs_ok ? "invoice, e-way bill and test certificate received" : "papers missing"];
    card.append(el("dt", {}, "Check at gate"), el("dd", {}, bits.join(", ")));
  }
  const pay = po.payment;
  if (pay && pay.amount) {
    const method = { upi: "UPI", neft: "NEFT", rtgs: "RTGS" }[pay.method] || pay.method;
    const st = { awaiting_approval: "Waiting for your approval", approved: "Approved; waiting for the UTR", on_hold: "On hold",
      held: "Held: bank details changed", paid: `Paid, UTR ${pay.utr}` }[pay.status] || pay.status;
    card.append(el("dt", {}, "Payment"), el("dd", { class: `pay-state ${pay.status}` },
      el("b", {}, inr(pay.amount, 2)), ` by ${method}, due ${fmtDate(pay.due)}. `, st, ". ",
      el("a", { href: `/pay/${pay.token}`, target: "_blank", rel: "noopener" }, "Payment sheet")));
  } else if (pay && pay.status) {
    const label = pay.status === "asked" ? "Asked how they want to be paid" :
      `Agreed: ${({ upi: "UPI", neft: "NEFT", rtgs: "RTGS" })[pay.method] || ""} to ${maskPayee(pay.payee || {})}`;
    card.append(el("dt", {}, "Payment"), el("dd", { class: pay.bank_changed ? "pay-state held" : "" },
      label, pay.bank_changed ? ". Bank details changed: held for your check." : ""));
  }
  return card;
}

function maskPayee(p) {
  if (p.account) return `${p.bank || p.ifsc || ""} A/c ••${p.account.slice(-4)}`.trim();
  if (p.upi) return `UPI ${p.upi}`;
  return "details not on file";
}

function receivableCard(q) {
  const r = q.receivable;
  const st = (s) => ({ requested: "requested", received: "received", open: "open" })[s] || s;
  const rows = [
    ["Order value", `${inr(r.total, 2)} incl. GST (${r.invoice})`],
    ["Advance", [el("b", {}, inr(r.advance)), ` (${Math.round(r.pct * 100)}%) ${st(r.advance_status)}`,
      r.advance_utr ? `, UTR ${r.advance_utr}` : "", " · ",
      el("a", { href: `/pay/${r.tokens.advance}`, target: "_blank", rel: "noopener" }, "payment page")]],
    ["Balance", [el("b", {}, inr(r.balance, 2)), ` due ${fmtDate(r.balance_due)}, ${st(r.balance_status)}`,
      r.balance_utr ? `, UTR ${r.balance_utr}` : "", " · ",
      el("a", { href: `/pay/${r.tokens.balance}`, target: "_blank", rel: "noopener" }, "payment page")]],
  ];
  if (r.reminders.length) rows.push(["Reminders", r.reminders.map((x) => x === "pre" ? "3 days before due" : "overdue notice").join(", ")]);
  if (r.interest > 0) rows.push(["MSMED Act interest", `${inr(r.interest, 2)} (Section 16: 3x RBI bank rate, compounded monthly)`]);
  return el("dl", { class: "po-card receivable" }, rows.flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]));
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
  if (q.receivable) frag.append(receivableCard(q));
  return frag;
}

/* ---------------- scorecards ---------------- */

const PART_SHORT = { delivery: "On time", quality: "Quality", quantity: "Quantity", price: "Price", response: "Replies",
  terms: "Credit", documents: "Papers" };

function openScores(focus) {
  S.focusScore = focus || null;
  renderScores();
  const d = $("#scores");
  if (!d.open) d.showModal();
}

function renderScores() {
  const cards = S.state?.scorecards || [];
  const body = $("#scores-body");
  const key = JSON.stringify(cards) + S.focusScore;
  if (body.dataset.key === key) return;
  body.dataset.key = key;
  if (!cards.length) { body.replaceChildren(el("p", { class: "empty" }, "No suppliers yet.")); return; }
  const parts = cards[0].parts.map((p) => p.key);
  const head = el("tr", {}, el("th", { scope: "col" }, "Supplier"), el("th", { scope: "col" }, "Rating"),
    parts.map((k) => el("th", { scope: "col" }, PART_SHORT[k], el("small", {}, ` ${cards[0].parts.find((p) => p.key === k).weight}`))));
  const rows = cards.map((c) => {
    const band = c.band.toLowerCase().replace(/[^a-z]+/g, "-");
    return el("tr", { class: c.supplier_id === S.focusScore ? "focus" : null },
      el("th", { scope: "row" }, c.name, c.provisional ? el("small", { class: "prov" }, "few deliveries yet") : null),
      el("td", {}, el("span", { class: `score-badge ${band}` }, icon("star"), c.stars.toFixed(1)),
        el("span", { class: "score-num" }, `${c.score.toFixed(0)}/100 · ${c.band}`)),
      c.parts.map((p) => el("td", { class: p.key === c.weakest ? "weak" : null, title: `${p.label}: ${p.evidence} (${p.points} of ${p.weight} points)` },
        el("span", { class: "meter" }, el("i", { style: `width:${Math.round(p.value * 100)}%` })),
        el("span", { class: "meter-num" }, `${Math.round(p.value * 100)}`))));
  });
  body.replaceChildren(el("table", { class: "scores" }, el("thead", {}, head), el("tbody", {}, rows)),
    el("p", { class: "notes" }, "Numbers are out of 100 for each parameter; small numbers under the headings are the weights. The weakest parameter for each supplier is outlined."));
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
  $("#newbank-b").addEventListener("change", (e) => api("/api/sim/persona", { contact_id: "sup_b", new_bank_details: e.target.checked }));
  $("#open-scores").addEventListener("click", () => openScores());
  $("#close-scores").addEventListener("click", () => $("#scores").close());
  $("#scores").addEventListener("click", (e) => { if (e.target === $("#scores")) $("#scores").close(); });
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
