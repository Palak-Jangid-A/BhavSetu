/* BhavSetu setup page: check Sarvam and WhatsApp, link phones, show the templates to create. */
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const el = (tag, attrs = {}, ...kids) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    node.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return node;
};
const TUNNEL = { "ngrok-skip-browser-warning": "1" };
const LANG = { en: "English", kn: "Kannada", ta: "Tamil", hi: "Hindi", te: "Telugu" };
const ROLE = { owner: "Owner", supplier: "Supplier", buyer: "Buyer" };
let STATUS = null;

async function api(path, body) {
  const opts = body instanceof FormData ? { method: "POST", body, headers: TUNNEL }
    : body !== undefined ? { method: "POST", headers: { "Content-Type": "application/json", ...TUNNEL }, body: JSON.stringify(body) }
      : { headers: TUNNEL };
  const res = await fetch(path, opts);
  if (res.status === 401) { showKeyForm(); throw new Error("admin key needed"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Error ${res.status}`);
  return data;
}

function showKeyForm() {
  $("#key-form").hidden = false;
  $("#steps").hidden = true;
  $("#ready").textContent = "Locked";
  if (new URLSearchParams(location.search).has("wrong")) $("#key-wrong").hidden = false;
}

$("#key-form").addEventListener("submit", (e) => {
  e.preventDefault();
  location.href = "/setup?key=" + encodeURIComponent(e.target.key.value);
});

function result(box, ok, ...content) {
  box.replaceChildren(el("div", { class: ok ? "setup-good" : "setup-bad" }, ...content));
}

function fmtWhen(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return d.toLocaleString("en-IN", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

/* ---------------------------------------------------------------- load */

async function load() {
  try {
    STATUS = await api("/api/setup/status");
  } catch (e) {
    return;
  }
  $("#steps").hidden = false;
  $("#key-form").hidden = true;
  renderSarvam();
  renderWhatsApp();
  renderPhones();
  renderTemplates();
  renderReady();
}

function renderReady() {
  const s = STATUS;
  const linked = s.contacts.filter((c) => c.channel === "whatsapp");
  const ready = s.whatsapp.enabled && s.whatsapp.verified_at && linked.length;
  const pill = $("#ready");
  pill.textContent = ready ? `Live: ${linked.length} phone${linked.length > 1 ? "s" : ""} linked`
    : s.whatsapp.enabled ? "WhatsApp keys set, finish the steps below" : "Simulation only";
  pill.classList.toggle("live", !!ready);
}

/* ---------------------------------------------------------------- Sarvam */

function renderSarvam() {
  const l = STATUS.llm;
  $("#sarvam-status").textContent = l.key_set
    ? `Key found. Using ${l.model} for messages, ${l.stt_model} for voice notes and Sarvam Vision for photos.`
    : "No key yet. Messages are read by the built-in offline parser, and voice recording and photo reading are off. Add SARVAM_API_KEY to the .env file and restart the server.";
  $("#test-sarvam").disabled = !l.key_set;
  $("#test-photo").disabled = !l.key_set;
  $("#test-photo").parentElement.classList.toggle("off", !l.key_set);
}

$("#test-sarvam").addEventListener("click", async (e) => {
  const box = $("#sarvam-result");
  e.target.disabled = true;
  box.textContent = "Asking Sarvam to read a sample supplier reply…";
  try {
    const r = await api("/api/setup/test-sarvam", {});
    const raw = r.raw ? el("details", {}, el("summary", {}, "What Sarvam sent back"), el("pre", {}, r.raw)) : null;
    if (r.ok) {
      result(box, true, `Sarvam read "${r.sample}" correctly in ${(r.ms / 1000).toFixed(1)} s: rate ₹${r.read.rate}/t, freight ₹${r.read.freight ?? "?"}, delivery ${r.read.delivery_date ?? "?"}.`,
        r.usage && r.usage.prompt_tokens ? ` Used ${r.usage.prompt_tokens} + ${r.usage.completion_tokens} tokens.` : "", raw);
    } else if (r.detail) {
      result(box, false, `Sarvam didn't answer properly: ${r.detail}`, raw);
    } else {
      const got = r.read && r.read.rate ? `₹${r.read.rate}/t instead of ₹63,500/t` : "no rate per tonne";
      result(box, false, `Sarvam answered (model ${r.model}, reasoning ${r.reasoning}), but BhavSetu found ${got} in its reply. `
        + "Open the box below to see what it sent, and send that to whoever maintains BhavSetu. "
        + "In conversations, the offline parser fills in a rate Sarvam misses, and the supplier is asked to confirm it.", raw);
    }
  } catch (err) { result(box, false, err.message); }
  e.target.disabled = false;
});

$("#test-photo").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const box = $("#sarvam-result");
  box.textContent = "Sending the photo to Sarvam Vision. This can take 10 to 30 seconds…";
  const fd = new FormData();
  fd.append("file", file);
  fd.append("lang", "en");
  e.target.value = "";
  try {
    const r = await api("/api/setup/test-photo", fd);
    if (!r.ok) return result(box, false, r.detail);
    result(box, true, `Read in ${(r.ms / 1000).toFixed(1)} s. Text found:`, el("pre", {}, r.text),
      `Understood as: rate ${r.read.rate ? "₹" + r.read.rate + "/t" : "not found"}, delivery ${r.read.delivery_date || "not found"}.`);
  } catch (err) { result(box, false, err.message); }
});

/* ---------------------------------------------------------------- WhatsApp */

function renderWhatsApp() {
  const w = STATUS.whatsapp;
  const items = [
    [w.token_set, "WHATSAPP_TOKEN", "access token from API Setup (a temporary one lasts about a day)"],
    [w.phone_number_id_set, "WHATSAPP_PHONE_NUMBER_ID", "the Phone number ID shown under the test number"],
    [w.verify_token_set, "WHATSAPP_VERIFY_TOKEN", "any password you choose; paste the same one in Meta's webhook form"],
    [w.app_secret_set, "WHATSAPP_APP_SECRET", "App settings → Basic → App secret (lets BhavSetu reject fake webhooks)"],
    [w.waba_id_set, "WHATSAPP_BUSINESS_ACCOUNT_ID", "optional, only to check template approval from this page"],
  ];
  $("#wa-checklist").replaceChildren(...items.map(([ok, name, help]) =>
    el("li", { class: ok ? "done" : "" }, el("code", {}, name), " ", el("span", {}, help))));
  $("#test-wa").disabled = !w.enabled;
  $("#subscribe").disabled = !w.enabled || !w.waba_id_set;
  $("#subscribe").title = w.waba_id_set ? "" : "Needs WHATSAPP_BUSINESS_ACCOUNT_ID";
  $("#webhook-url").textContent = STATUS.webhook_url;
  $("#verify-token").textContent = w.verify_token || "(set WHATSAPP_VERIFY_TOKEN first)";
  $("#local-note").hidden = !STATUS.is_local || !!STATUS.public_url;
  $("#mismatch-note").hidden = !STATUS.url_mismatch;
  $("#mismatch-note").textContent = `PUBLIC_BASE_URL is set to ${STATUS.public_url}, but you opened this page at ${STATUS.this_url}. `
    + "If your ngrok address changed, update PUBLIC_BASE_URL in .env (and remove any older PUBLIC_BASE_URL line), then restart BhavSetu.";
  $("#webhook-status").textContent = w.verified_at
    ? `Meta verified the webhook on ${fmtWhen(w.verified_at)}.` + (w.last_webhook ? ` Last event from Meta: ${fmtWhen(w.last_webhook)}.` : "")
    : "Meta hasn't verified the webhook yet. Paste the two values above into App dashboard → WhatsApp → Configuration → Webhook, press Verify and save, then subscribe to the messages field.";
}

$("#test-wa").addEventListener("click", async (e) => {
  const box = $("#wa-result");
  e.target.disabled = true;
  try {
    const r = await api("/api/setup/test-whatsapp", {});
    if (r.ok) result(box, true, `Connected to ${r.info.display_phone_number} (${r.info.verified_name || "unnamed"}).`,
      r.info.quality_rating ? ` Quality rating: ${r.info.quality_rating}.` : "");
    else result(box, false, r.detail);
  } catch (err) { result(box, false, err.message); }
  e.target.disabled = false;
});

$("#subscribe").addEventListener("click", async (e) => {
  const box = $("#subscribe-result");
  e.target.disabled = true;
  try {
    const r = await api("/api/setup/subscribe", {});
    result(box, r.ok, r.detail);
  } catch (err) { result(box, false, err.message); }
  e.target.disabled = false;
});

document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-copy]");
  if (!btn) return;
  const text = $("#" + btn.dataset.copy).textContent;
  navigator.clipboard.writeText(text).then(() => { btn.textContent = "Copied"; setTimeout(() => (btn.textContent = "Copy"), 1500); },
    () => { btn.textContent = "Select and copy"; });
});

/* ---------------------------------------------------------------- phones */

function renderPhones() {
  const box = $("#phones");
  box.replaceChildren(el("div", { class: "ph-h", role: "columnheader" }, "Contact"),
    el("div", { class: "ph-h", role: "columnheader" }, "Mobile number"),
    el("div", { class: "ph-h", role: "columnheader" }, "Chat window"),
    el("div", { class: "ph-h", role: "columnheader" }, ""));
  for (const c of STATUS.contacts) {
    const live = c.channel === "whatsapp";
    const input = el("input", { type: "tel", value: c.phone || "", placeholder: "+91 98765 43210", "aria-label": `Mobile number for ${c.name}` });
    const save = el("button", { type: "button", class: "primary-btn" }, live ? "Update" : "Link");
    save.addEventListener("click", () => link(c, input.value, true, save));
    const actions = el("div", { class: "ph-actions", role: "cell" }, save);
    if (live) {
      actions.append(el("button", { type: "button", onclick: (e) => testMessage(c, e.target) }, "Send test"),
        el("button", { type: "button", class: "link-btn", onclick: (e) => link(c, "", false, e.target) }, "Unlink"));
    }
    const chat = !live ? el("span", { class: "muted" }, "Simulated")
      : c.window_open ? el("span", { class: "setup-good-text" }, `Open until ${fmtWhen(c.window_until)}`)
        : el("span", { class: "setup-warn-text" }, "Closed. Ask them to send hi.");
    box.append(
      el("div", { class: "ph-who", role: "cell" }, el("b", {}, c.name), el("span", {}, `${ROLE[c.role]} · ${LANG[c.lang] || c.lang}`)),
      el("div", { role: "cell" }, input),
      el("div", { role: "cell" }, chat),
      actions);
  }
  const unknown = STATUS.unknown || [];
  const ub = $("#unknown");
  ub.replaceChildren();
  if (unknown.length) {
    ub.append(el("h3", {}, "Recent messages from numbers that aren't linked"),
      el("ul", { class: "unknown" }, unknown.slice().reverse().map((u) => {
        const pick = el("select", { "aria-label": `Link +${u.phone} to` },
          el("option", { value: "" }, "Link to…"), STATUS.contacts.map((c) => el("option", { value: c.id }, c.name)));
        pick.addEventListener("change", () => {
          const c = STATUS.contacts.find((x) => x.id === pick.value);
          if (c) link(c, "+" + u.phone, true, pick);
        });
        return el("li", {}, el("code", {}, "+" + u.phone), ` said “${u.text}” on ${fmtWhen(u.at)} `, pick);
      })));
  }
}

async function link(contact, phone, whatsapp, btn) {
  btn.disabled = true;
  try {
    await api("/api/setup/link", { contact_id: contact.id, phone, whatsapp });
    await load();
  } catch (err) {
    alertBox(err.message);
    btn.disabled = false;
  }
}

async function testMessage(contact, btn) {
  btn.disabled = true;
  btn.textContent = "Sending…";
  try {
    const r = await api("/api/setup/test-message", { contact_id: contact.id });
    const st = r.message?.status;
    btn.textContent = st === "sent" ? "Sent ✓" : st === "queued" ? "Template sent, waiting for hi" : "Not sent";
    if (st === "failed") alertBox(r.message.error || "WhatsApp did not accept the message.");
  } catch (err) {
    btn.textContent = "Send test";
    alertBox(err.message);
  }
  setTimeout(() => { btn.disabled = false; btn.textContent = "Send test"; }, 4000);
}

function alertBox(text) {
  const t = el("div", { class: "toast", role: "status" }, text);
  document.body.append(t);
  setTimeout(() => t.remove(), 6000);
}

/* ---------------------------------------------------------------- templates */

function renderTemplates() {
  const box = $("#templates");
  box.replaceChildren(...STATUS.templates.map((t, ti) => {
    const langs = Object.keys(t.texts);
    const body = el("div", { class: "tpl-body" });
    const tabs = el("div", { class: "tabs", role: "tablist" });
    const show = (lang) => {
      tabs.querySelectorAll("button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.lang === lang)));
      const id = `tpl-${ti}-${lang}`;
      body.replaceChildren(el("pre", { id, lang }, t.texts[lang]),
        el("button", { type: "button", class: "copy", "data-copy": id }, "Copy"));
    };
    langs.forEach((lang) => tabs.append(el("button", { type: "button", role: "tab", "data-lang": lang, onclick: () => show(lang) }, LANG[lang])));
    show(langs[0]);
    return el("section", { class: "tpl" },
      el("h3", {}, el("code", {}, t.name), ` · ${t.purpose}`),
      el("p", { class: "muted" }, `Category: Utility. Example values: ${t.example.map((x, i) => `{{${i + 1}}} = ${x}`).join(", ")}.`),
      tabs, body);
  }));
}

$("#check-templates").addEventListener("click", async (e) => {
  const box = $("#templates-result");
  e.target.disabled = true;
  try {
    const r = await api("/api/setup/templates", {});
    if (!r.ok) { result(box, false, r.detail); }
    else {
      const wanted = STATUS.templates.map((t) => t.name);
      const rows = r.templates.filter((t) => wanted.includes(t.name) || t.name === "hello_world");
      box.replaceChildren(rows.length
        ? el("table", { class: "costlines" }, el("tbody", {}, rows.map((t) =>
          el("tr", {}, el("td", {}, `${t.name} (${t.language})`), el("td", { class: t.status === "APPROVED" ? "setup-good-text" : "setup-warn-text" }, t.status)))))
        : el("div", { class: "setup-bad" }, "None of the BhavSetu templates exist yet. Create them in WhatsApp Manager."));
    }
  } catch (err) { result(box, false, err.message); }
  e.target.disabled = false;
});

load();
