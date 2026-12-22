"""FastAPI app: the console API, the simulator, and the WhatsApp webhook.

Run:  uvicorn bhavsetu.agent.app:app --reload   (from the backend/ folder)
"""

from __future__ import annotations

import asyncio
import hmac
import html
import re
import json
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ..engines import JobSpec, inr, loss_guard, should_cost, upi_uri
from .clock import Clock, demo_start
from .config import ROOT, Settings, load_settings
from .llm import MockLLM, ResilientLLM, SarvamLLM
from .munim import Munim
from .personas import PersonaEngine
from .router import Router
from .seed import seed
from .speech import SarvamSTT
from .store import Store
from .models import OutMessage
from .vision import SarvamVision
from .wa_templates import required_templates
from .telegram import TelegramClient, TelegramError, parse_update, verify_secret
from .whatsapp import WhatsAppClient, WhatsAppError, normalize_phone, parse_statuses, parse_webhook, verify_signature

CONSOLE_DIR = ROOT / "console"
MEDIA_DIR = ROOT / "console" / "media"


@dataclass
class World:
    settings: Settings
    store: Store
    clock: Clock
    personas: PersonaEngine
    router: Router
    munim: Munim
    whatsapp: WhatsAppClient | None
    telegram: TelegramClient | None = None


def build_world(settings: Settings | None = None, clock: Clock | None = None, store: Store | None = None) -> World:
    settings = settings or load_settings()
    store = store or Store(settings.db_path)
    clock = clock or Clock(demo_start(settings.demo_today))
    personas = PersonaEngine()
    tracer_holder: dict = {}

    def tracer(agent, action, detail, kind="info", case_id=None, data=None):
        if "munim" in tracer_holder:
            tracer_holder["munim"].trace(agent, action, detail, kind, case_id, data)

    offline = MockLLM()
    if settings.llm_mode == "sarvam":
        vision = SarvamVision(settings.sarvam_api_key, settings.sarvam_base_url)
        primary = SarvamLLM(settings.sarvam_api_key, settings.sarvam_base_url, settings.sarvam_model,
                            settings.sarvam_reasoning_effort, vision=vision)
        llm = ResilientLLM(primary, offline, tracer)
        stt = SarvamSTT(settings.sarvam_api_key, settings.sarvam_base_url, settings.sarvam_stt_model)
    else:
        llm = ResilientLLM(offline, offline, tracer)
        stt = None
    whatsapp = (WhatsAppClient(settings.whatsapp_token, settings.whatsapp_phone_number_id,
                               settings.whatsapp_graph_version) if settings.whatsapp_enabled else None)
    telegram = TelegramClient(settings.telegram_bot_token) if settings.telegram_enabled else None
    router = Router(store, clock, personas, whatsapp, settings.autopilot, settings=settings, tracer=tracer,
                    telegram=telegram)
    munim = Munim(store, llm, router, clock, settings, personas, stt)
    tracer_holder["munim"] = munim
    if not store.contacts("owner"):
        reset_world_data(settings, store, clock, personas)
    else:
        apply_links(settings, store)
    return World(settings, store, clock, personas, router, munim, whatsapp, telegram)


def reset_world_data(settings: Settings, store: Store, clock: Clock, personas: PersonaEngine) -> None:
    clock.reset(demo_start(settings.demo_today))
    seed(store, clock.today())
    personas.reset()
    apply_links(settings, store)
    apply_owner_payee(settings, store)


def apply_owner_payee(settings: Settings, store: Store) -> None:
    """With OWNER_UPI_ID set, buyers' payment pages show the team's real UPI ID, so scanning the QR on stage
    opens a real UPI app with the amount filled in. Bank details stay sample-only."""
    if not settings.owner_upi_id:
        return
    owner = store.contact("owner")
    if not owner:
        return
    payee = {"name": settings.owner_payee_name or owner.profile.get("unit", ""), "upi": settings.owner_upi_id}
    store.upsert_contact(owner.model_copy(update={"profile": {**owner.profile, "payee": payee}}))


def link_map(settings: Settings, store: Store) -> dict[str, dict]:
    """Which contacts are real phones. Sources, later ones winning: BHAVSETU_CONTACTS_FILE,
    BHAVSETU_LINKS ("owner=+9198...;sup_b=+9197..."), and the setup page."""
    links: dict[str, dict] = {}
    if settings.contacts_file and Path(settings.contacts_file).exists():
        for cid, phone in json.loads(Path(settings.contacts_file).read_text()).items():
            links[cid] = {"phone": phone, "whatsapp": True}
    for part in settings.links.replace(",", ";").split(";"):
        if "=" in part:
            cid, phone = (x.strip() for x in part.split("=", 1))
            links[cid] = {"phone": phone, "whatsapp": True}
    for part in settings.telegram_links.replace(",", ";").split(";"):
        if "=" in part:
            cid, chat_id = (x.strip() for x in part.split("=", 1))
            if chat_id:
                links[cid] = {"telegram": chat_id}
    links.update(store.kv_json("links", {}) or {})
    return links


def apply_links(settings: Settings, store: Store) -> None:
    for cid, link in link_map(settings, store).items():
        c = store.contact(cid)
        if not c:
            continue
        if link.get("whatsapp") and link.get("phone"):
            store.upsert_contact(c.model_copy(update={"phone": "+" + normalize_phone(link["phone"]),
                                                      "channel": "whatsapp"}))
        elif link.get("telegram"):
            store.upsert_contact(c.model_copy(update={
                "phone": "", "channel": "telegram",
                "profile": {**c.profile, "telegram_chat_id": str(link["telegram"])}}))
        elif c.channel in ("whatsapp", "telegram"):
            store.upsert_contact(c.model_copy(update={"phone": "", "channel": "sim"}))


# ---------------------------------------------------------------- app

world: World | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global world
    world = build_world()
    stop = asyncio.Event()

    async def ticker():
        while not stop.is_set():
            try:
                await run_in_threadpool(world.munim.tick)
            except Exception as exc:  # noqa: BLE001 - keep ticking
                world.munim.trace("Munim", "tick error", str(exc)[:200], "recovery")
            await asyncio.sleep(0.5)

    task = asyncio.create_task(ticker())
    yield
    stop.set()
    task.cancel()


app = FastAPI(title="BhavSetu", version="0.2.0", lifespan=lifespan)
if CONSOLE_DIR.exists():
    app.mount("/console", StaticFiles(directory=CONSOLE_DIR, html=True), name="console")
if MEDIA_DIR.exists():
    app.mount("/media", StaticFiles(directory=MEDIA_DIR), name="media")


def W() -> World:
    if world is None:
        raise HTTPException(503, "starting up")
    return world


@app.get("/", response_class=HTMLResponse)
def index():
    page = CONSOLE_DIR / "index.html"
    if not page.exists():
        return HTMLResponse("<h1>BhavSetu API is running</h1><p>Console files not found.</p>")
    return FileResponse(page)


@app.get("/api/health")
def health():
    w = W()
    return {"ok": True, "llm": w.munim.llm.name, "whatsapp": bool(w.whatsapp), "telegram": bool(w.telegram), "now": w.clock.now().isoformat()}


def _mask(phone: str) -> str:
    digits = "".join(ch for ch in phone if ch.isdigit())
    return f"•••• {digits[-4:]}" if digits else ""


@app.get("/api/state")
async def state(since: int = 0, v: int = -1, wait: float = 0):
    """Long-poll: with v (the last version seen) and wait, the call returns as soon as anything changes."""
    w = W()
    deadline = time.monotonic() + max(0.0, min(wait, 25.0))
    while w.store.version == v and time.monotonic() < deadline:
        await asyncio.sleep(0.15)
    version = w.store.version
    snap = await run_in_threadpool(w.munim.snapshot, since)
    for c in snap["contacts"]:
        live = c["channel"] == "whatsapp"
        c["phone"] = _mask(c["phone"]) if live else ""
        if live:
            c["window_until"] = w.router.window_until(w.store.contact(c["id"]))
    snap["v"] = version
    return snap


class SimSend(BaseModel):
    contact_id: str
    text: str = ""
    kind: str = "text"
    sample: str | None = None
    button_id: str | None = None


@app.post("/api/sim/send")
async def sim_send(body: SimSend):
    w = W()
    media: dict = {}
    text, kind = body.text, body.kind
    if body.sample:
        sample = next((s for s in samples(w) if s["id"] == body.sample), None)
        if not sample:
            raise HTTPException(404, "unknown sample")
        kind, text, media = sample["kind"], sample.get("text", ""), dict(sample.get("media", {}))
        if sample.get("en"):
            media["en"] = sample["en"]
    if body.button_id:
        kind = "button"
    if not text and not media and not body.button_id:
        raise HTTPException(400, "empty message")
    await run_in_threadpool(w.munim.inbound, body.contact_id, text, kind, media, body.button_id)
    return {"ok": True}


@app.post("/api/sim/voice")
async def sim_voice(contact_id: str = Form(...), file: UploadFile = File(...), transcript: str = Form("")):
    w = W()
    data = await file.read()
    if not transcript and not w.munim.stt:
        raise HTTPException(400, "Speech-to-text needs SARVAM_API_KEY. Type the message instead.")
    media = {"bytes": data, "filename": file.filename or "voice.webm", "mime": file.content_type or "audio/webm"}
    if transcript:
        media["transcript"] = transcript
    await run_in_threadpool(w.munim.inbound, contact_id, "", "voice", media, None)
    return {"ok": True}


@app.post("/api/sim/image")
async def sim_image(contact_id: str = Form(...), file: UploadFile = File(...), caption: str = Form("")):
    w = W()
    data = await file.read()
    name = f"upload-{datetime.now():%H%M%S}-{(file.filename or 'photo.jpg').replace('/', '_')}"
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    (MEDIA_DIR / name).write_bytes(data)
    media = {"bytes": data, "mime": file.content_type or "image/jpeg", "url": f"/media/{name}", "caption": caption}
    await run_in_threadpool(w.munim.inbound, contact_id, caption, "image", media, None)
    return {"ok": True}


class Toggle(BaseModel):
    on: bool


@app.post("/api/sim/autopilot")
def autopilot(body: Toggle):
    W().router.autopilot = body.on
    return {"autopilot": body.on}


class PersonaToggle(BaseModel):
    contact_id: str
    silent_after_po: bool | None = None
    new_bank_details: bool | None = None


@app.post("/api/sim/persona")
def persona(body: PersonaToggle):
    p = W().personas.personas.get(body.contact_id)
    if not p:
        raise HTTPException(404, "no such persona")
    if body.silent_after_po is not None:
        p.silent_after_po = body.silent_after_po
    if body.new_bank_details is not None:
        p.new_bank_details = body.new_bank_details
    return {"ok": True}


class Advance(BaseModel):
    hours: float = 0
    days: float = 0


@app.post("/api/clock/advance")
async def advance(body: Advance):
    w = W()
    w.clock.advance(timedelta(hours=body.hours, days=body.days))
    w.munim.trace("Munim", "time skip", f"business clock moved to {w.clock.now():%d %b %H:%M}", "info")
    await run_in_threadpool(w.munim.tick)
    return {"now": w.clock.now().isoformat(timespec="seconds")}


@app.post("/api/clock/next")
async def skip_to_next_event():
    w = W()
    target = w.munim.next_event_at()
    if target is None:
        return {"now": w.clock.now().isoformat(timespec="seconds"), "skipped": False,
                "detail": "Nothing is scheduled. The agents are waiting for a reply or your decision."}
    w.clock.advance(target - w.clock.now())
    w.munim.trace("Munim", "time skip", f"business clock moved to the next event, {w.clock.now():%d %b %H:%M}", "info")
    await run_in_threadpool(w.munim.tick)
    return {"now": w.clock.now().isoformat(timespec="seconds"), "skipped": True}


@app.post("/api/demo/reset")
def reset():
    w = W()
    with w.munim.lock:
        reset_world_data(w.settings, w.store, w.clock, w.personas)
        w.munim.trace("Munim", "demo reset", f"fresh demo world for {w.clock.today():%d %b %Y}", "info")
    return {"ok": True}


def samples(w: World) -> list[dict]:
    today = w.clock.today()
    enquiry_by = today + timedelta(days=25)
    return [
        {"id": "owner_voice", "contact_id": "owner", "label": "Owner voice note (Kannada)", "icon": "mic", "kind": "voice",
         "media": {"transcript": "Ravi Engineering order-ge eraḍu ton 2 mm MS sheet bēku", "lang": "kn",
                   "duration": 6},
         "en": "Need 2 tonnes of 2 mm MS sheet for the Ravi Engineering order."},
        {"id": "buyer_enquiry", "contact_id": "owner", "label": "Forward buyer enquiry", "icon": "forward", "kind": "text",
         "text": (f"Enquiry from Ravi Engineering: 500 MS brackets, 1.2 kg each, 2 mm, powder coated, "
                  f"need by {enquiry_by.day} {enquiry_by:%b}, their target ₹170 per piece.")},
        {"id": "owner_send_170", "contact_id": "owner", "label": "Send quote at ₹170", "icon": "pen", "kind": "text",
         "text": "send at 170"},
        {"id": "buyer_accept", "contact_id": "buyer_ravi", "label": "Buyer accepts", "icon": "check", "kind": "text",
         "text": "OK, rate accepted. PO will follow today."},
    ]


@app.get("/api/samples")
def list_samples():
    return samples(W())


@app.get("/api/cases/{case_id}")
def get_case(case_id: str):
    w = W()
    case = w.store.load_case(case_id)
    if not case:
        raise HTTPException(404)
    return {"case": case.model_dump(mode="json"), "checkpoints": w.store.checkpoints(case_id),
            "trace": w.store.trace(case_id=case_id, limit=500)}


@app.get("/api/cases/{case_id}/po", response_class=HTMLResponse)
def po_page(case_id: str):
    w = W()
    case = w.store.load_case(case_id)
    if not case or getattr(case, "po", None) is None:
        raise HTTPException(404, "no PO for this case")
    po = case.po
    owner = w.store.contacts("owner")[0]
    sup = w.store.contact(po.supplier_id)
    amount = po.quantity * po.rate
    return f"""<!doctype html><meta charset="utf-8"><title>{po.number}</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:720px;margin:40px auto;padding:0 16px;color:#1d2433}}
table{{width:100%;border-collapse:collapse;margin:16px 0}}td,th{{border:1px solid #ccd;padding:8px;text-align:left}}
.muted{{color:#667}}</style>
<h1>Purchase Order {po.number}</h1>
<p><b>{owner.profile.get('unit')}</b>, {owner.profile.get('area')}<br>
<span class="muted">Issued {po.issued_at:%d %b %Y %H:%M} · approved by {po.approved_by} via BhavSetu</span></p>
<p>To: <b>{sup.name}</b>, {sup.profile.get('area', '')}</p>
<table><tr><th>Item</th><th>Qty</th><th>Rate</th><th>Amount</th></tr>
<tr><td>{case.material_label}</td><td>{po.quantity:g} {po.unit}</td><td>{inr(po.rate)}/{po.unit}</td><td>{inr(amount)}</td></tr></table>
<p>GST extra as applicable. Delivery by <b>{po.promised:%d %b %Y}</b> at our Peenya works.
Ref: {case.order.get('customer')} order {case.order.get('ref') or ''}.</p>
<p class="muted">Generated by BhavSetu prototype (simulation with sample data).</p>"""


@app.get("/api/scorecards")
def scorecards():
    return W().munim.scorecards()


def _payee_rows(payee: dict) -> list[tuple[str, str]]:
    rows = [("Pay to", payee.get("name", ""))]
    if payee.get("account"):
        rows += [("Account number", payee["account"]), ("IFSC", payee.get("ifsc", "")), ("Bank", payee.get("bank", ""))]
    if payee.get("upi"):
        rows.append(("UPI ID", payee["upi"]))
    return [(k, v) for k, v in rows if v]


@app.get("/pay/{token}", response_class=HTMLResponse)
def pay_page(token: str):
    """A payment sheet: who to pay, how much, by which rail, with a UPI QR when UPI is allowed.
    It never moves money itself: the payer pays from their own bank app and enters the UTR."""
    w = W()
    info = w.munim.find_payment(token)
    if not info:
        raise HTTPException(404, "no such payment")
    import segno

    e = html.escape
    payee = info["payee"]
    method = {"upi": "UPI", "neft": "NEFT", "rtgs": "RTGS"}[info["method"]]
    paid = info["status"] == "paid"
    qr = ""
    if info["method"] == "upi" and payee.get("upi") and not paid:
        uri = upi_uri(payee["upi"], payee.get("name", ""), info["amount"], info["ref"])
        qr = (f'<div class="qr">{segno.make(uri, error="m").svg_inline(scale=5, border=2, dark="#0B1320")}'
              f'<a class="btn" href="{e(uri)}">Open in a UPI app</a>'
              f'<p class="muted">Scan with any UPI app. The amount and reference fill in by themselves.</p></div>')
    rows = "".join(
        f'<tr><th>{e(k)}</th><td><span class="v">{e(v)}</span>'
        f'<button type="button" class="copy" data-copy="{e(v)}">Copy</button></td></tr>' for k, v in _payee_rows(payee))
    lines = "".join(f"<tr><th>{e(str(k))}</th><td>{e(inr(v, 2))}</td></tr>" for k, v in info["lines"])
    due = (f'<p class="muted">Due {date.fromisoformat(info["due"]):%-d %b %Y}</p>' if info.get("due") else "")
    interest = (f'<p class="warn">MSMED Act interest for late payment so far: {e(inr(info["interest"], 2))}</p>'
                if info.get("interest") else "")
    sample = ('<p class="note">Sample payment details for the demo. No real account is shown here.</p>'
              if payee.get("sample") or "demo" in (payee.get("upi", "") + payee.get("ifsc", "")).lower() else "")
    if paid:
        action = f'<p class="done">Paid. UTR {e(info.get("utr") or "")}</p>'
    elif not info.get("approved"):
        action = '<p class="warn">Waiting for the owner to approve this payment in the chat.</p>'
    else:
        action = (f'<form id="paid" class="paid"><label for="utr">Paid? Enter the UTR or reference number from '
                  f'your bank app</label><div><input id="utr" name="utr" required pattern="[A-Za-z0-9]{{10,22}}" '
                  f'autocomplete="off" placeholder="e.g. HDFCN52026111912345"><button class="btn" type="submit">'
                  f'Record payment</button></div><p class="muted" id="msg" role="status"></p></form>')
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{e(info['title'])} · {e(info['ref'])}</title>
<link rel="stylesheet" href="/console/tokens.css"><style>
body{{max-width:520px;margin:0 auto;padding:20px 16px 40px}}
.card{{background:var(--sheet);border:1px solid var(--rule);border-radius:var(--radius-panel);padding:20px;box-shadow:var(--shadow-sm)}}
h1{{font-size:20px}} .amount{{font-size:38px;font-weight:750;font-stretch:112%;letter-spacing:-.02em;margin:6px 0 0}}
.muted{{color:var(--mill);font-size:13px;margin:4px 0}} table{{width:100%;border-collapse:collapse;margin:14px 0}}
th{{text-align:left;font-weight:500;color:var(--mill);padding:7px 8px 7px 0;width:38%;vertical-align:top}}
td{{padding:7px 0;border-bottom:1px solid var(--rule-soft)}} td .v{{font-family:var(--font-mono);font-size:13.5px}}
.copy{{float:right;font:inherit;font-size:12px;border:1px solid var(--rule);background:var(--galv);border-radius:var(--radius-xs);padding:2px 8px;cursor:pointer}}
.method{{display:inline-block;background:var(--steel-soft);color:var(--steel);border-radius:var(--radius-pill);padding:2px 10px;font-weight:600;font-size:13px}}
.qr{{text-align:center;margin:16px 0}} .qr svg{{width:220px;height:220px}}
.btn{{display:inline-block;background:var(--steel);color:#fff;border:0;border-radius:var(--radius-sm);padding:10px 16px;font:inherit;font-weight:600;text-decoration:none;cursor:pointer}}
.paid label{{display:block;font-weight:600;margin:14px 0 6px}} .paid div{{display:flex;gap:8px}}
.paid input{{flex:1;min-width:0;font:inherit;font-family:var(--font-mono);padding:9px 10px;border:1px solid var(--rule);border-radius:var(--radius-sm)}}
.done{{background:var(--moss-soft);color:var(--moss);padding:10px 12px;border-radius:var(--radius-sm);font-weight:600}}
.warn{{background:var(--marker-soft);color:#92400E;padding:10px 12px;border-radius:var(--radius-sm)}}
.note{{font-size:12.5px;color:var(--mill);border-top:1px dashed var(--rule);padding-top:10px;margin-top:16px}}
</style></head><body><main class="card">
<p class="muted">{e(info['payer'])} · ref {e(info['ref'])}</p>
<h1>{e(info['title'])}</h1><p class="amount">{e(inr(info['amount'], 2))}</p>{due}
<p><span class="method">{e(method)}</span></p><p class="muted">{e(info['reason'])}</p>
{qr}<table>{rows}</table><table>{lines}</table>{interest}{action}{sample}
<p class="note">BhavSetu does not move money. Pay from your own bank or UPI app; the UTR is recorded and sent to the other party.</p>
</main><script>
document.querySelectorAll(".copy").forEach(b=>b.addEventListener("click",async()=>{{try{{await navigator.clipboard.writeText(b.dataset.copy);b.textContent="Copied"}}catch(_){{b.textContent="Select and copy"}}}}));
const f=document.getElementById("paid");
if(f)f.addEventListener("submit",async ev=>{{ev.preventDefault();const m=document.getElementById("msg");
const r=await fetch(location.pathname.replace("/pay/","/api/pay/")+"/paid",{{method:"POST",headers:{{"Content-Type":"application/json","ngrok-skip-browser-warning":"1"}},body:JSON.stringify({{utr:document.getElementById("utr").value.trim()}})}});
if(r.ok){{location.reload()}}else{{m.textContent="Could not record that. Check the UTR, and that the payment was approved."}}}});
</script></body></html>"""


class PaidIn(BaseModel):
    utr: str


@app.post("/api/pay/{token}/paid")
async def pay_recorded(token: str, body: PaidIn):
    utr = body.utr.strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{10,22}", utr):
        raise HTTPException(400, "A UTR is 10 to 22 letters and digits.")
    ok = await run_in_threadpool(W().munim.mark_paid_by_token, token, utr)
    if not ok:
        raise HTTPException(409, "This payment is not waiting for a UTR.")
    return {"ok": True}


class LossGuardIn(BaseModel):
    job: dict
    price_per_piece: float


@app.post("/api/engines/loss-guard")
def api_loss_guard(body: LossGuardIn):
    job = JobSpec(**body.job)
    cost = should_cost(job)
    return {"cost": cost.as_dict(), "verdict": loss_guard(job, body.price_per_piece, cost).as_dict()}


# ---------------------------------------------------------------- WhatsApp webhook

@app.get("/webhook/whatsapp", response_class=PlainTextResponse)
def wa_verify(request: Request):
    q = request.query_params
    w = W()
    if q.get("hub.mode") == "subscribe" and q.get("hub.verify_token") == w.settings.whatsapp_verify_token \
            and w.settings.whatsapp_verify_token:
        learn_base_url(request)
        w.store.kv_set("wa_verified_at", datetime.now().isoformat(timespec="seconds"))
        w.munim.trace("Channel", "webhook verified", "Meta can now deliver WhatsApp messages here", "tool")
        return q.get("hub.challenge", "")
    raise HTTPException(403, "verification failed")


@app.post("/webhook/whatsapp")
async def wa_inbound(request: Request, background: BackgroundTasks):
    """Acknowledge at once (Meta retries slow webhooks), then process in the background."""
    w = W()
    raw = await request.body()
    if not verify_signature(w.settings.whatsapp_app_secret, raw, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(401, "bad signature")
    body = json.loads(raw or b"{}")
    w.store.kv_set("wa_last_webhook", datetime.now().isoformat(timespec="seconds"))
    learn_base_url(request)
    background.add_task(process_webhook, w, body)
    return JSONResponse({"ok": True})


MEDIA_EXT = {"audio/ogg": ".ogg", "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/aac": ".aac",
             "audio/amr": ".amr", "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}


def process_webhook(w: World, body: dict) -> None:
    for receipt in parse_statuses(body):
        w.router.on_status(receipt)
    for ev in parse_webhook(body):
        if ev["id"] and not w.store.mark_seen(ev["id"]):
            continue                                            # Meta sent this one before
        contact = w.store.contact_by_phone(ev["from"])
        if not contact or contact.channel != "whatsapp":
            _remember_unknown(w, ev)
            continue
        if w.whatsapp and ev["id"]:
            try:
                w.whatsapp.post({"messaging_product": "whatsapp", "status": "read", "message_id": ev["id"]})
            except Exception:  # noqa: BLE001 - blue ticks are a courtesy
                pass
        held = w.router.on_inbound(contact)
        if held and ev["kind"] == "text" and w.router.is_greeting(ev["text"]):
            w.munim.record_only(contact.id, ev["text"], "reopened the chat; held messages delivered")
            continue
        media: dict = {}
        if ev["media_id"] and w.whatsapp:
            try:
                data, mime = w.whatsapp.download_media(ev["media_id"])
                mime = (mime or ev["mime"] or "").split(";")[0].strip()
                ext = MEDIA_EXT.get(mime, ".bin")
                media = {"bytes": data, "mime": mime, "filename": f"{ev['media_id']}{ext}"}
                if ev["kind"] == "image":
                    name = f"wa-{ev['media_id']}{ext}"
                    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
                    (MEDIA_DIR / name).write_bytes(data)
                    media["url"] = f"/media/{name}"
                    media["caption"] = ev["text"]
            except Exception as exc:  # noqa: BLE001
                w.munim.trace("Channel", "media download failed", str(exc)[:160], "recovery")
        try:
            w.munim.inbound(contact.id, ev["text"], ev["kind"], media, ev["button_id"])
        except Exception as exc:  # noqa: BLE001 - one bad message must not stop the others
            w.munim.trace("Munim", "could not handle message", f"{contact.name}: {exc}"[:200], "recovery")


def _remember_unknown(w: World, ev: dict) -> None:
    # Their message opened WhatsApp's 24-hour window even though the number isn't linked yet; remember it,
    # so that linking the number a minute later doesn't show the window as closed.
    w.store.kv_set(f"wa_in_phone:{normalize_phone(ev['from'])}", datetime.now().isoformat())
    seen = w.store.kv_json("wa_unknown", []) or []
    seen = [x for x in seen if x["phone"] != ev["from"]][-7:]
    seen.append({"phone": ev["from"], "text": (ev["text"] or ev["kind"])[:60],
                 "at": datetime.now().isoformat(timespec="minutes")})
    w.store.kv_set("wa_unknown", json.dumps(seen))
    w.munim.trace("Channel", "message from an unlinked number", f"•••• {ev['from'][-4:]} · link it on /setup", "info")


def learn_base_url(request: Request) -> str:
    """Remember the public address (ngrok, Render) so links sent to phones work."""
    base = request_base_url(request)
    host = base.split("://", 1)[-1]
    if not host.startswith(("localhost", "127.", "0.0.0.0", "testserver")):
        w = W()
        if w.store.kv_get("public_base_url") != base:
            w.store.kv_set("public_base_url", base)
    return base


def request_base_url(request: Request) -> str:
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host.split(',')[0].strip()}"


# ---------------------------------------------------------------- Telegram webhook

def telegram_secret(w: World) -> str:
    """The secret Telegram echoes back on each call. From .env, else made once and kept in the database."""
    if w.settings.telegram_webhook_secret:
        return w.settings.telegram_webhook_secret
    secret = w.store.kv_get("tg_secret")
    if not secret:
        secret = secrets.token_urlsafe(24)
        w.store.kv_set("tg_secret", secret)
    return secret


@app.post("/webhook/telegram")
async def tg_inbound(request: Request, background: BackgroundTasks):
    w = W()
    if not w.telegram:
        raise HTTPException(503, "Telegram is not configured")
    if not verify_secret(telegram_secret(w), request.headers.get("X-Telegram-Bot-Api-Secret-Token")):
        raise HTTPException(401, "bad secret")
    update = await request.json()
    w.store.kv_set("tg_last_webhook", datetime.now().isoformat(timespec="seconds"))
    learn_base_url(request)
    background.add_task(process_telegram, w, update)
    return JSONResponse({"ok": True})


def process_telegram(w: World, update: dict) -> None:
    ev = parse_update(update)
    if not ev:
        return
    if ev["callback_id"]:
        try:
            w.telegram.answer_callback(ev["callback_id"])
        except Exception:  # noqa: BLE001 - only stops the button's spinner
            pass
    if not w.store.mark_seen(ev["id"]):
        return                                                  # Telegram sent this one before
    chat_id = ev["chat_id"]
    contact = w.store.contact_by_telegram(chat_id)
    text = (ev["text"] or "").strip()

    if text.startswith("/"):
        command, _, rest = text[1:].partition(" ")
        command = command.split("@")[0].lower()
        if command == "link":
            _telegram_link(w, chat_id, rest.split())
            return
        if command == "start":
            _telegram_reply(w, chat_id, (f"BhavSetu is connected to this chat ({contact.name}). Send 'help' to begin."
                                        if contact else _telegram_unlinked_text(w, chat_id)))
            return
        text = (command + (" " + rest if rest else "")).strip()   # "/help" works like "help"
    if not contact:
        w.store.kv_set("wa_unknown_tg", json.dumps(
            ([x for x in (w.store.kv_json("wa_unknown_tg", []) or []) if x["chat_id"] != chat_id][-7:])
            + [{"chat_id": chat_id, "name": ev["name"], "at": datetime.now().isoformat(timespec="minutes")}]))
        w.munim.trace("Channel", "Telegram message from an unlinked chat", f"•••• {chat_id[-4:]} · link it", "info")
        _telegram_reply(w, chat_id, _telegram_unlinked_text(w, chat_id))
        return

    media: dict = {}
    if ev["file_id"]:
        try:
            data, path = w.telegram.download_file(ev["file_id"])
            mime = ev["mime"] or "application/octet-stream"
            ext = MEDIA_EXT.get(mime, Path(path).suffix or ".bin")
            media = {"bytes": data, "mime": mime, "filename": f"tg-{ev['file_id'][-12:]}{ext}"}
            if ev["kind"] == "image":
                name = f"tg-{ev['file_id'][-12:]}{ext}"
                MEDIA_DIR.mkdir(parents=True, exist_ok=True)
                (MEDIA_DIR / name).write_bytes(data)
                media["url"] = f"/media/{name}"
                media["caption"] = ev["text"]
        except Exception as exc:  # noqa: BLE001
            w.munim.trace("Channel", "Telegram media download failed", str(exc)[:160], "recovery")
    try:
        w.munim.inbound(contact.id, text if ev["kind"] != "button" else "", ev["kind"], media, ev["button_id"])
    except Exception as exc:  # noqa: BLE001 - one bad message must not stop the others
        w.munim.trace("Munim", "could not handle message", f"{contact.name}: {exc}"[:200], "recovery")


def _telegram_reply(w: World, chat_id: str, text: str) -> None:
    try:
        w.telegram.send_plain(chat_id, text)
    except Exception as exc:  # noqa: BLE001
        w.munim.trace("Channel", "Telegram reply failed", str(exc)[:160], "recovery")


def _telegram_unlinked_text(w: World, chat_id: str) -> str:
    how = ("Send:  /link <who> <code>   (for example  /link owner <code>)  using the code from the BhavSetu admin."
           if w.settings.telegram_link_code else
           f"Ask the BhavSetu admin to add this to BHAVSETU_TELEGRAM_LINKS:  <who>={chat_id}")
    return f"Hi, I'm BhavSetu. I don't know this chat yet.\nYour Telegram ID is {chat_id}.\n{how}"


def _telegram_link(w: World, chat_id: str, args: list[str]) -> None:
    """/link <contact_id> <code>: a person links their own Telegram chat to a BhavSetu contact."""
    code = w.settings.telegram_link_code
    if not code:
        _telegram_reply(w, chat_id, "Self-linking is off. Ask the admin to link this chat: " + chat_id)
        return
    if len(args) != 2 or not hmac.compare_digest(args[1], code):
        _telegram_reply(w, chat_id, "That didn't work. Send:  /link <who> <code>   (for example  /link owner <code>)")
        return
    contact = w.store.contact(args[0])
    if not contact:
        names = ", ".join(c.id for c in w.store.contacts())
        _telegram_reply(w, chat_id, f"No contact called '{args[0]}'. Choose one of: {names}")
        return
    with w.munim.lock:
        links = w.store.kv_json("links", {}) or {}
        for cid, link in list(links.items()):                    # one chat, one contact
            if str(link.get("telegram", "")) == chat_id:
                del links[cid]
        links[contact.id] = {"telegram": chat_id}
        w.store.kv_set("links", json.dumps(links))
        apply_links(w.settings, w.store)
    w.munim.trace("Channel", f"linked · {contact.name}", f"now on Telegram •••• {chat_id[-4:]}", "info")
    _telegram_reply(w, chat_id, f"Linked: this chat is now {contact.name}. Send 'help' to begin.")


@app.post("/api/setup/telegram-connect")
async def setup_telegram_connect(request: Request):
    """Check the bot token and point Telegram's webhook at this server's public https address."""
    require_admin(request)
    w = W()
    if not w.telegram:
        return {"ok": False, "detail": "Set TELEGRAM_BOT_TOKEN in .env and restart the server."}
    public = w.settings.public_base_url or w.store.kv_get("public_base_url") or ""
    if not public.startswith("https://"):
        return {"ok": False, "detail": "Telegram needs a public https address. Start ngrok, then open /setup through "
                                       "the ngrok address (or set PUBLIC_BASE_URL)."}
    try:
        me = await run_in_threadpool(w.telegram.me)
        await run_in_threadpool(w.telegram.set_webhook, public + "/webhook/telegram", telegram_secret(w))
        info = await run_in_threadpool(w.telegram.webhook_info)
    except TelegramError as exc:
        hint = " The bot token is wrong or was revoked; copy it again from BotFather." if exc.code in (401, 404) else ""
        return {"ok": False, "detail": str(exc)[:300] + hint}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detail": str(exc)[:300]}
    w.store.kv_set("tg_webhook_set_at", datetime.now().isoformat(timespec="seconds"))
    return {"ok": True, "bot": me.get("username"), "webhook": info.get("url"),
            "pending": info.get("pending_update_count", 0), "last_error": info.get("last_error_message")}


# ---------------------------------------------------------------- setup page

def require_admin(request: Request) -> None:
    key = W().settings.admin_key
    if not key:
        return
    given = request.headers.get("x-admin-key") or request.cookies.get("bs_admin") or ""
    if not hmac.compare_digest(given, key):
        raise HTTPException(401, "Enter the admin key to use the setup page.")


@app.get("/setup", response_class=HTMLResponse)
def setup_page(request: Request, key: str = ""):
    w = W()
    if key:
        if not w.settings.admin_key or not hmac.compare_digest(key, w.settings.admin_key):
            return RedirectResponse("/setup?wrong=1", status_code=303)
        resp = RedirectResponse("/setup", status_code=303)
        resp.set_cookie("bs_admin", key, httponly=True, samesite="lax", max_age=7 * 86400)
        return resp
    learn_base_url(request)
    return FileResponse(CONSOLE_DIR / "setup.html")


@app.get("/api/setup/status")
def setup_status(request: Request):
    require_admin(request)
    w = W()
    s = w.settings
    base = request_base_url(request)
    public = s.public_base_url or w.store.kv_get("public_base_url") or ""
    contacts = []
    for c in w.store.contacts():
        contacts.append({"id": c.id, "role": c.role, "name": c.name, "lang": c.lang, "channel": c.channel,
                         "phone": c.phone if c.channel == "whatsapp" else "",
                         "telegram_linked": c.channel == "telegram",
                         "window_until": w.router.window_until(c) if c.channel == "whatsapp" else None,
                         "window_open": w.router.window_open(c) if c.channel == "whatsapp" else False})
    return {
        "llm": {"mode": s.llm_mode, "name": w.munim.llm.name, "key_set": bool(s.sarvam_api_key),
                "model": s.sarvam_model, "stt_model": s.sarvam_stt_model, "speech": bool(w.munim.stt)},
        "whatsapp": {"enabled": bool(w.whatsapp), "token_set": bool(s.whatsapp_token),
                     "phone_number_id_set": bool(s.whatsapp_phone_number_id),
                     "verify_token_set": bool(s.whatsapp_verify_token), "verify_token": s.whatsapp_verify_token,
                     "app_secret_set": bool(s.whatsapp_app_secret), "waba_id_set": bool(s.whatsapp_business_account_id),
                     "graph_version": s.whatsapp_graph_version,
                     "verified_at": w.store.kv_get("wa_verified_at"), "last_webhook": w.store.kv_get("wa_last_webhook")},
        "telegram": {"enabled": bool(w.telegram), "token_set": bool(s.telegram_bot_token),
                     "link_code_set": bool(s.telegram_link_code),
                     "webhook_set_at": w.store.kv_get("tg_webhook_set_at"),
                     "last_webhook": w.store.kv_get("tg_last_webhook")},
        "this_url": base, "public_url": public,
        "webhook_url": (public or base) + "/webhook/whatsapp",
        "is_local": base.split("://", 1)[-1].startswith(("localhost", "127.")),
        "url_mismatch": bool(public) and not base.split("://", 1)[-1].startswith(("localhost", "127."))
                        and public.rstrip("/") != base.rstrip("/"),
        "admin_protected": bool(s.admin_key),
        "live_waits": [s.live_reply_window_sec, s.live_grace_sec],
        "contacts": contacts,
        "unknown": w.store.kv_json("wa_unknown", []) or [],
        "templates": required_templates(s.whatsapp_template_rfq, s.whatsapp_template_update),
    }


@app.post("/api/setup/test-sarvam")
async def setup_test_sarvam(request: Request):
    require_admin(request)
    w = W()
    primary = w.munim.llm.primary
    if w.settings.llm_mode != "sarvam":
        return {"ok": False, "detail": "No Sarvam key is set. Add SARVAM_API_KEY to .env and restart the server."}
    sample = "Rs 63,500 per ton + GST, freight 3,000, loading 1,000, delivery 12 Dec"
    started = time.monotonic()
    try:
        reply = await run_in_threadpool(primary.parse_supplier, sample, w.clock.today(), None)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detail": str(exc)[:300], "raw": getattr(primary, "last_raw", "")[:800]}
    ms = int((time.monotonic() - started) * 1000)
    return {"ok": reply.rate == 63500, "ms": ms, "sample": sample, "usage": getattr(primary, "last_usage", {}),
            "model": w.settings.sarvam_model, "reasoning": w.settings.sarvam_reasoning_effort or "none",
            "raw": getattr(primary, "last_raw", "")[:800],
            "read": reply.model_dump(mode="json", exclude_none=True, exclude={"note"})}


@app.post("/api/setup/test-photo")
async def setup_test_photo(request: Request, file: UploadFile = File(...), lang: str = Form("en")):
    require_admin(request)
    w = W()
    vision = getattr(w.munim.llm.primary, "vision", None)
    if not vision:
        return {"ok": False, "detail": "Photo reading needs a Sarvam key (it uses Sarvam Vision)."}
    data = await file.read()
    started = time.monotonic()
    try:
        text = await run_in_threadpool(vision.read, data, file.content_type or "image/jpeg", lang)
        reply = await run_in_threadpool(w.munim.llm.parse_supplier, text, w.clock.today(), None)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detail": str(exc)[:300]}
    return {"ok": True, "ms": int((time.monotonic() - started) * 1000), "text": text,
            "read": reply.model_dump(mode="json", exclude_none=True, exclude={"note"})}


@app.post("/api/setup/test-whatsapp")
async def setup_test_whatsapp(request: Request):
    require_admin(request)
    w = W()
    if not w.whatsapp:
        return {"ok": False, "detail": "Set WHATSAPP_TOKEN and WHATSAPP_PHONE_NUMBER_ID in .env and restart."}
    try:
        info = await run_in_threadpool(w.whatsapp.phone_info)
    except WhatsAppError as exc:
        hint = " The access token has expired; make a new one in Meta's API Setup page." if exc.code == 190 else ""
        return {"ok": False, "detail": str(exc)[:300] + hint}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detail": str(exc)[:300]}
    return {"ok": True, "info": info}


@app.post("/api/setup/templates")
async def setup_templates(request: Request):
    require_admin(request)
    w = W()
    if not w.whatsapp or not w.settings.whatsapp_business_account_id:
        return {"ok": False, "detail": "Set WHATSAPP_BUSINESS_ACCOUNT_ID in .env to check template approval."}
    try:
        items = await run_in_threadpool(w.whatsapp.templates, w.settings.whatsapp_business_account_id)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detail": str(exc)[:300]}
    return {"ok": True, "templates": [{k: t.get(k) for k in ("name", "language", "status", "category")} for t in items]}


@app.post("/api/setup/subscribe")
async def setup_subscribe(request: Request):
    require_admin(request)
    w = W()
    if not w.whatsapp or not w.settings.whatsapp_business_account_id:
        return {"ok": False, "detail": "Set WHATSAPP_BUSINESS_ACCOUNT_ID in .env to check this."}
    try:
        before, ok, after = await run_in_threadpool(w.whatsapp.ensure_subscribed,
                                                    w.settings.whatsapp_business_account_id)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detail": str(exc)[:300]}
    listed = ", ".join(after) or "none"
    detail = (f"Subscribed your app to the WhatsApp account (apps subscribed now: {listed}). "
              "If phones' messages still don't arrive, switch the Meta app to Live mode (see the note below)."
              if ok else f"Meta didn't confirm the subscription. Apps subscribed now: {listed}.")
    return {"ok": ok, "detail": detail, "before": before, "after": after}


@app.get("/privacy", response_class=HTMLResponse)
def privacy_page():
    """A plain privacy notice, so the Meta app can be switched to Live mode (Meta asks for a privacy policy URL)."""
    contact = W().settings.contact_email or "the BhavSetu team"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>BhavSetu privacy notice</title>
<style>body{{font:16px/1.6 system-ui,sans-serif;max-width:720px;margin:40px auto;padding:0 16px;color:#1b2a35}}
h1{{font-size:26px}}h2{{font-size:18px;margin-top:28px}}</style></head><body>
<h1>BhavSetu privacy notice</h1>
<p>BhavSetu is a prototype built for the Tech4Bharat 2026 hackathon. It helps a small factory ask suppliers for quotes
and price orders over WhatsApp. It is used only by the team that built it and the people they invite to test it.</p>
<h2>What we collect</h2>
<p>The WhatsApp messages, voice notes and photos that test participants send to the BhavSetu number, their phone
numbers, and the replies BhavSetu sends.</p>
<h2>How we use it</h2>
<p>Only to run the demonstration: to understand the messages, compare quotes and reply. Messages are processed by
Meta (WhatsApp) to deliver them and by Sarvam AI to understand text, speech and photos. We don't sell or share the
data with anyone else, and we don't use it for advertising.</p>
<h2>Where it is kept</h2>
<p>In a database on the team's own computer or demo server, for the duration of the hackathon.</p>
<h2>Deleting your data</h2>
<p>Ask {contact} to delete your messages and phone number, and we will do so within 7 days. The demo data is also
deleted when the hackathon ends.</p>
</body></html>"""


class LinkBody(BaseModel):
    contact_id: str
    phone: str = ""
    whatsapp: bool = True
    telegram_chat_id: str = ""


@app.post("/api/setup/link")
def setup_link(body: LinkBody, request: Request):
    require_admin(request)
    w = W()
    if not w.store.contact(body.contact_id):
        raise HTTPException(404, "no such contact")
    phone = normalize_phone(body.phone)
    if body.telegram_chat_id:
        links = w.store.kv_json("links", {}) or {}
        links[body.contact_id] = {"telegram": body.telegram_chat_id.strip()}
        w.store.kv_set("links", json.dumps(links))
        with w.munim.lock:
            apply_links(w.settings, w.store)
        return {"ok": True, "channel": w.store.contact(body.contact_id).channel}
    if body.whatsapp and len(phone) < 11:
        raise HTTPException(400, "Enter the full mobile number, e.g. +91 98765 43210.")
    links = w.store.kv_json("links", {}) or {}
    links[body.contact_id] = {"phone": phone, "whatsapp": body.whatsapp and bool(phone)}
    w.store.kv_set("links", json.dumps(links))
    with w.munim.lock:
        apply_links(w.settings, w.store)
    c = w.store.contact(body.contact_id)
    opened = w.store.kv_get(f"wa_in_phone:{phone}") if phone else None
    if c.channel == "whatsapp" and opened and not w.store.kv_get(f"wa_in:{c.id}"):
        w.store.kv_set(f"wa_in:{c.id}", opened)
    w.munim.trace("Channel", f"{'linked' if c.channel == 'whatsapp' else 'unlinked'} · {c.name}",
                  f"now {'on WhatsApp ' + _mask(c.phone) if c.channel == 'whatsapp' else 'simulated'}", "info")
    return {"ok": True, "channel": c.channel}


class TestMessage(BaseModel):
    contact_id: str


@app.post("/api/setup/test-message")
async def setup_test_message(body: TestMessage, request: Request):
    require_admin(request)
    w = W()
    c = w.store.contact(body.contact_id)
    if not c or c.channel != "whatsapp":
        raise HTTPException(400, "Link this contact to a phone first.")
    msg = OutMessage(contact_id=c.id, text="BhavSetu is connected to this phone. Reply 'hi' to keep the chat open.",
                     payload={"type": "plain"})
    mid = await run_in_threadpool(w.router.send, msg, c)
    return {"ok": True, "message": w.store.message(mid)}
