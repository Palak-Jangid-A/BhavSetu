"""Live-mode tests: WhatsApp 24-hour window, templates, receipts, webhook processing,
Sarvam Vision, setup API and the console long-poll. No network: all HTTP goes to mock transports."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from bhavsetu.agent.clock import FakeClock
from bhavsetu.agent.config import Settings
from bhavsetu.agent.models import Button, Contact, OutMessage
from bhavsetu.agent.personas import PersonaEngine
from bhavsetu.agent.router import Router
from bhavsetu.agent.store import Store
from bhavsetu.agent.vision import SarvamVision, blocks_to_text
from bhavsetu.agent.whatsapp import WhatsAppClient, normalize_phone

REAL_NOW = datetime(2026, 12, 1, 9, 0)


class FakeMeta:
    """Stands in for graph.facebook.com. `approved` lists (template, language) pairs that exist."""

    def __init__(self, approved=(("bhavsetu_rfq", "kn"), ("bhavsetu_update", "en"), ("hello_world", "en_US")),
                 closed_window=False):
        self.approved = set(approved)
        self.closed_window = closed_window
        self.sent: list[dict] = []
        self.n = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"display_phone_number": "+1 555 0100", "verified_name": "Test"})
        body = json.loads(request.content)
        if body.get("status") == "read":
            return httpx.Response(200, json={"success": True})
        if body["type"] == "template":
            key = (body["template"]["name"], body["template"]["language"]["code"])
            if key not in self.approved:
                return httpx.Response(404, json={"error": {"code": 132001, "message": "Template name does not exist"}})
        elif self.closed_window:
            return httpx.Response(400, json={"error": {"code": 131047, "message": "Re-engagement message"}})
        self.sent.append(body)
        self.n += 1
        return httpx.Response(200, json={"messages": [{"id": f"wamid.{self.n}"}]})

    def client(self) -> WhatsAppClient:
        return WhatsAppClient("t", "123", client=httpx.Client(transport=httpx.MockTransport(self.handler)))


@pytest.fixture
def setup():
    store = Store(":memory:")
    clock = FakeClock(datetime(2026, 11, 30, 10, 0))
    meta = FakeMeta()
    now = {"t": REAL_NOW}
    events = []
    router = Router(store, clock, PersonaEngine(), meta.client(), settings=Settings(),
                    tracer=lambda *a, **k: events.append(a), now=lambda: now["t"])
    sup = Contact(id="sup_b", role="supplier", name="Kaveri Metals", phone="+919876543210", lang="kn",
                  channel="whatsapp")
    store.upsert_contact(sup)
    return store, router, meta, sup, now, events


def rfq(case_id=None) -> OutMessage:
    return OutMessage(contact_id="sup_b", text="RFQ text", case_id=case_id, payload={
        "type": "rfq", "facts": {"name": "Kaveri Metals", "unit": "Sri Manjunatha Fabricators", "qty": "2",
                                 "material": "MS sheet 2 mm", "need_by": "12 Dec"}})


def test_inside_window_sends_free_form_and_tracks_receipts(setup):
    store, router, meta, sup, now, _ = setup
    router.on_inbound(sup)                                   # they wrote, window opens
    mid = router.send(OutMessage(contact_id="sup_b", text="Hello"), sup)
    assert meta.sent[-1]["type"] == "text" and store.message(mid)["status"] == "sent"
    router.on_status({"wa_id": "wamid.1", "status": "read"})
    router.on_status({"wa_id": "wamid.1", "status": "delivered"})      # late receipt can't move it back
    assert store.message(mid)["status"] == "read"


def test_rfq_outside_window_goes_as_template_in_supplier_language(setup):
    store, router, meta, sup, _, _ = setup
    mid = router.send(rfq(), sup)
    t = meta.sent[-1]["template"]
    assert t["name"] == "bhavsetu_rfq" and t["language"]["code"] == "kn"
    assert [p["text"] for p in t["components"][0]["parameters"]] == [
        "Kaveri Metals", "Sri Manjunatha Fabricators", "2 MS sheet 2 mm", "12 Dec"]
    assert store.message(mid)["status"] == "sent"


def test_template_language_falls_back_to_english(setup):
    store, router, meta, sup, _, _ = setup
    meta.approved = {("bhavsetu_rfq", "en")}
    router.send(rfq(), sup)
    assert meta.sent[-1]["template"]["language"]["code"] == "en"


def test_other_messages_are_held_until_the_person_replies(setup):
    store, router, meta, sup, now, _ = setup
    a = router.send(OutMessage(contact_id="sup_b", text="PO attached", payload={"type": "po", "po_number": "BS-PO-1"}), sup)
    b = router.send(OutMessage(contact_id="sup_b", text="Second note", payload={"type": "plain"}), sup)
    nudges = [m for m in meta.sent if m["type"] == "template"]
    assert len(nudges) == 1 and nudges[0]["template"]["name"] == "bhavsetu_update"
    assert nudges[0]["template"]["components"][0]["parameters"][0]["text"] == "PO BS-PO-1"
    assert store.message(a)["status"] == store.message(b)["status"] == "queued"
    now["t"] += timedelta(minutes=5)
    assert router.on_inbound(sup) == 2                        # their "hi" releases both, in order
    assert [m["text"]["body"] for m in meta.sent[-2:]] == ["PO attached", "Second note"]
    assert store.message(a)["status"] == "sent"
    assert Router.is_greeting("Hi!") and not Router.is_greeting("63500 per ton")


def test_closed_window_error_switches_to_template(setup):
    store, router, meta, sup, _, events = setup
    router.on_inbound(sup)
    meta.closed_window = True                                  # Meta says the window is closed after all
    router.send(rfq(), sup)
    assert meta.sent[-1]["type"] == "template"
    assert any("chat window closed" in e[1] for e in events)


def test_hello_world_is_the_last_resort_on_the_test_number(setup):
    store, router, meta, sup, _, _ = setup
    meta.approved = {("hello_world", "en_US")}
    mid = router.send(OutMessage(contact_id="sup_b", text="Dispatch today?", payload={"type": "dispatch_ping"}), sup)
    assert meta.sent[-1]["template"]["name"] == "hello_world"
    assert store.message(mid)["status"] == "queued"


def test_window_expires_after_24_hours(setup):
    store, router, meta, sup, now, _ = setup
    router.on_inbound(sup)
    now["t"] += timedelta(hours=23)
    assert router.window_open(sup)
    now["t"] += timedelta(hours=1)
    assert not router.window_open(sup)


def test_long_text_with_buttons_is_split():
    client = WhatsAppClient("t", "1")
    msg = OutMessage(contact_id="owner", text="x" * 1500, buttons=[Button(id="approve:1", title="Approve")])
    payloads = client.payloads_for("9876543210", msg)
    assert [p["type"] for p in payloads] == ["text", "interactive"]
    assert payloads[0]["to"] == "919876543210"
    assert normalize_phone("098765 43210") == "919876543210"


def test_po_link_becomes_a_full_link_on_the_phone(setup):
    store, router, meta, sup, _, _ = setup
    store.kv_set("public_base_url", "https://bhavsetu.ngrok-free.app")
    router.on_inbound(sup)
    router.send(OutMessage(contact_id="sup_b", text="PO BS-PO-0001", payload={"po_url": "/api/cases/PUR-1/po"}), sup)
    assert meta.sent[-1]["text"]["body"].endswith("https://bhavsetu.ngrok-free.app/api/cases/PUR-1/po")


# ---------------------------------------------------------------- Sarvam Vision

def test_sarvam_vision_reads_a_slip():
    calls = []

    def handler(request: httpx.Request):
        calls.append((request.method, request.url.path))
        assert request.headers["api-subscription-key"] == "sk"
        if request.url.path.endswith("/parse"):
            assert b'name="content_type"' in request.content
            return httpx.Response(201, json={"job_id": "J1", "status": "pending"})
        if request.url.path.endswith("/status"):
            state = "running" if sum(1 for c in calls if c[1].endswith("/status")) < 2 else "completed"
            return httpx.Response(200, json={"job_id": "J1", "status": state})
        return httpx.Response(200, json={"pages": [{"page_number": 1, "blocks": [
            {"block_id": "p1-b2", "text": "62,400 / T  ex-wks", "reading_order": 2},
            {"block_id": "p1-b1", "text": "MS 2mm sheet", "reading_order": 1}]}]})

    vision = SarvamVision("sk", client=httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda s: None)
    assert vision.read(b"jpeg", "image/jpeg", "hi") == "MS 2mm sheet\n62,400 / T  ex-wks"
    assert [c[1] for c in calls] == ["/doc-ai/v1/job/parse", "/doc-ai/v1/job/J1/status",
                                     "/doc-ai/v1/job/J1/status", "/doc-ai/v1/job/J1/results"]
    assert blocks_to_text({"markdown": "rate 63000"}) == "rate 63000"


# ---------------------------------------------------------------- app: webhook, setup, long-poll

@pytest.fixture
def live_api(tmp_path, monkeypatch):
    monkeypatch.setenv("BHAVSETU_DB", str(tmp_path / "live.db"))
    monkeypatch.setenv("BHAVSETU_LLM", "mock")
    monkeypatch.setenv("WHATSAPP_TOKEN", "t")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123")
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "v")
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "")
    monkeypatch.setenv("BHAVSETU_ADMIN_KEY", "secret")
    from bhavsetu.agent import app as app_module
    meta = FakeMeta()
    with TestClient(app_module.app) as client:
        w = app_module.world
        w.whatsapp = w.router.whatsapp = meta.client()
        yield client, w, meta


def inbound(phone, text, wa_id):
    return {"entry": [{"changes": [{"value": {"messages": [
        {"from": phone, "id": wa_id, "type": "text", "text": {"body": text}}]}}]}]}


def test_setup_needs_the_admin_key(live_api):
    client, _, _ = live_api
    assert client.get("/api/setup/status").status_code == 401
    ok = client.get("/api/setup/status", headers={"x-admin-key": "secret"})
    assert ok.status_code == 200 and ok.json()["whatsapp"]["enabled"]
    assert client.get("/setup?key=secret", follow_redirects=False).cookies.get("bs_admin") == "secret"


def test_linked_supplier_quotes_over_whatsapp(live_api):
    client, w, meta = live_api
    admin = {"x-admin-key": "secret"}
    client.post("/api/demo/reset")
    r = client.post("/api/setup/link", json={"contact_id": "sup_a", "phone": "+91 98765 43210"}, headers=admin)
    assert r.json()["channel"] == "whatsapp"
    client.post("/webhook/whatsapp", json=inbound("919876543210", "hi", "wamid.in1"))       # opens the window
    client.post("/api/sim/send", json={"contact_id": "owner", "sample": "owner_voice"})
    rfq_to_a = [m for m in meta.sent if m.get("to") == "919876543210" and m["type"] == "text"]
    assert rfq_to_a, "the RFQ went to the real phone"
    reply = inbound("919876543210", "Rs 63,500 per ton + GST, freight 3,000, loading 1,000, delivery 14 Dec", "wamid.in2")
    client.post("/webhook/whatsapp", json=reply)
    client.post("/webhook/whatsapp", json=reply)                                  # Meta retry: ignored
    case = w.store.cases(kind="purchase")[0]
    assert case.lines["sup_a"].quote.rate == 63500
    assert len([m for m in w.store.messages("sup_a") if m["direction"] == "in"]) == 2      # hi + one quote
    state = client.get("/api/state").json()
    a = next(c for c in state["contacts"] if c["id"] == "sup_a")
    assert a["channel"] == "whatsapp" and a["phone"] == "•••• 3210"               # numbers are masked
    # a delivery receipt for the RFQ
    client.post("/webhook/whatsapp", json={"entry": [{"changes": [{"value": {"statuses": [
        {"id": "wamid.1", "status": "delivered", "recipient_id": "919876543210"}]}}]}]})
    first = next(m for m in w.store.messages("sup_a") if m["direction"] == "out")
    assert first["status"] in ("delivered", "read")


def test_unknown_numbers_are_listed_for_linking(live_api):
    client, w, _ = live_api
    client.post("/webhook/whatsapp", json=inbound("919999988888", "hello", "wamid.x"))
    status = client.get("/api/setup/status", headers={"x-admin-key": "secret"}).json()
    assert status["unknown"][-1]["phone"] == "919999988888"


def test_live_suppliers_get_minutes_to_reply(live_api):
    client, w, _ = live_api
    client.post("/api/demo/reset")
    client.post("/api/setup/link", json={"contact_id": "sup_d", "phone": "9876500000"}, headers={"x-admin-key": "secret"})
    client.post("/api/sim/send", json={"contact_id": "owner", "sample": "owner_voice"})
    case = w.store.cases(kind="purchase")[0]
    assert w.munim._waits(case)[0] == timedelta(seconds=180)


def test_state_long_poll_returns_on_change(live_api):
    client, w, _ = live_api
    v = client.get("/api/state").json()["v"]
    same = client.get(f"/api/state?v={v}&wait=0.3").json()
    assert same["v"] == v
    w.munim.trace("Test", "ping", "x")
    assert client.get(f"/api/state?v={v}&wait=5").json()["v"] > v


def test_a_broken_connection_fails_once_instead_of_trying_every_template(setup):
    store, router, meta, sup, _, events = setup

    def down(request):
        raise httpx.ConnectError("no route to host")

    router.whatsapp = WhatsAppClient("t", "1", client=httpx.Client(transport=httpx.MockTransport(down)))
    mid = router.send(OutMessage(contact_id="sup_b", text="Hello", payload={"type": "plain"}), sup)
    assert store.message(mid)["status"] == "failed"
    assert sum(1 for e in events if "failed" in e[1]) == 1


def test_accuracy_kit_runs_offline():
    from accuracy.run import report, run_typed
    from bhavsetu.agent.llm import MockLLM
    sections = run_typed(MockLLM())
    assert [t for t, _ in sections][0] == "Supplier replies (typed)"
    assert sections[0][1]["full"] == sections[0][1]["n"]           # the tuned set stays fully right
    assert "held out" in report(sections, "mock")


def test_subscription_check_always_resubscribes_and_lists_apps():
    calls = []

    def handler(request: httpx.Request):
        calls.append(request.method)
        if request.method == "GET":
            data = [] if calls.count("GET") == 1 else [{"whatsapp_business_api_data": {"name": "BhavSetu", "id": "9"}}]
            return httpx.Response(200, json={"data": data})
        return httpx.Response(200, json={"success": True})

    client = WhatsAppClient("t", "1", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert client.ensure_subscribed("WABA1") == ([], True, ["BhavSetu"]) and calls == ["GET", "POST", "GET"]


def test_privacy_page_is_public(live_api):
    client, _, _ = live_api
    page = client.get("/privacy")
    assert page.status_code == 200 and "Deleting your data" in page.text


def button(phone, button_id, wa_id):
    return {"entry": [{"changes": [{"value": {"messages": [
        {"from": phone, "id": wa_id, "type": "interactive",
         "interactive": {"type": "button_reply", "button_reply": {"id": button_id, "title": "x"}}}]}}]}]}


def test_the_live_demo_script_end_to_end(live_api):
    """docs/go-live.md, steps 1-7, with the owner, Lakshmi and Kaveri on (fake) WhatsApp."""
    client, w, meta = live_api
    admin = {"x-admin-key": "secret"}
    owner, lakshmi, kaveri = "919876500001", "919876500002", "919876500003"
    client.post("/api/demo/reset")
    for cid, phone in (("owner", owner), ("sup_a", lakshmi), ("sup_b", kaveri)):
        assert client.post("/api/setup/link", json={"contact_id": cid, "phone": phone}, headers=admin).json()["ok"]
    for i, phone in enumerate((owner, lakshmi, kaveri)):
        client.post("/webhook/whatsapp", json=inbound(phone, "hi", f"hi{i}"))
    to = lambda phone: [m for m in meta.sent if m.get("to") == phone]          # noqa: E731
    body = lambda m: m.get("text", {}).get("body") or m.get("interactive", {}).get("body", {}).get("text", "")  # noqa: E731

    # 1-3: the owner asks; both real suppliers quote by text
    client.post("/webhook/whatsapp", json=inbound(owner, "Ravi Engineering order-ge eradu ton 2 mm MS sheet beku", "o1"))
    assert to(kaveri) and to(lakshmi), "RFQs reached both real phones"
    client.post("/webhook/whatsapp", json=inbound(
        kaveri, "65,000 per ton, GST extra, transport 3,500, loading 1,000, delivery in 13 days", "k1"))
    client.post("/webhook/whatsapp", json=inbound(
        lakshmi, "63,500 per ton plus GST, freight 3,000, loading 1,000, delivery in 15 days", "l1"))
    # 4: simulated Ganesh and Bharat play out as the business clock moves on
    for _ in range(8):
        client.post("/api/clock/advance", json={"hours": 1})
        if w.store.cases(kind="purchase")[0].state != "collecting":
            break
    case = w.store.cases(kind="purchase")[0]
    assert case.state == "negotiating", case.state
    # 5: counter-offers on the real phones
    assert "64,500" in body(to(kaveri)[-1])
    client.post("/webhook/whatsapp", json=inbound(kaveri, "ok 64,500 done", "k2"))
    client.post("/webhook/whatsapp", json=inbound(
        lakshmi, "Sorry, 63,500 is final, earlier delivery not possible", "l2"))
    for _ in range(3):
        if w.store.cases(kind="purchase")[0].state == "awaiting_approval":
            break
        client.post("/api/clock/advance", json={"hours": 1})
    case = w.store.cases(kind="purchase")[0]
    assert case.state == "awaiting_approval" and case.ranking["recommended"] == "sup_b"
    approval = [m for m in to(owner) if m["type"] == "interactive"][-1]
    assert approval["interactive"]["action"]["buttons"][0]["reply"]["id"] == f"approve:{case.id}"
    # 6: the owner taps Approve on the phone
    client.post("/webhook/whatsapp", json=button(owner, f"approve:{case.id}", "o2"))
    assert "BS-PO-" in body(to(kaveri)[-1])
    # 7: dispatch watch, then delivery and receipt
    for _ in range(3):
        client.post("/api/clock/next")
        if w.store.cases(kind="purchase")[0].po.dispatch_pinged:
            break
    assert w.store.cases(kind="purchase")[0].po.dispatch_pinged
    client.post("/webhook/whatsapp", json=inbound(kaveri, "Dispatched today, vehicle KA 01 AB 1234", "k3"))
    client.post("/webhook/whatsapp", json=inbound(kaveri, "Delivered", "k4"))
    assert w.store.cases(kind="purchase")[0].po.dispatch_status == "delivered"
    client.post("/webhook/whatsapp", json=button(owner, f"received:{case.id}", "o3"))
    assert w.store.load_case(case.id).state == "awaiting_inspection"
    # 8: the check at the gate, then the payment with its UTR
    client.post("/webhook/whatsapp", json=button(owner, f"qc_ok:{case.id}", "o4"))
    assert w.store.load_case(case.id).state == "awaiting_payment"
    client.post("/webhook/whatsapp", json=button(owner, f"pay_ok:{case.id}", "o5"))
    client.post("/webhook/whatsapp", json=inbound(owner, "Paid. UTR HDFCN52026111912345", "o6"))
    assert w.store.load_case(case.id).state == "closed"
    assert "HDFCN52026111912345" in body(to(kaveri)[-1])



def test_a_hi_before_linking_still_opens_the_window(live_api):
    client, w, _ = live_api
    client.post("/webhook/whatsapp", json=inbound("919812300000", "hi", "early-hi"))
    client.post("/api/setup/link", json={"contact_id": "sup_e", "phone": "+91 98123 00000"},
                headers={"x-admin-key": "secret"})
    status = client.get("/api/setup/status", headers={"x-admin-key": "secret"}).json()
    assert next(c for c in status["contacts"] if c["id"] == "sup_e")["window_open"]
