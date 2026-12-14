"""Sarvam, WhatsApp and HTTP API tests. No network: HTTP calls go to mock transports."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

from bhavsetu.agent.llm import MockLLM, ResilientLLM, SarvamLLM, numbers_preserved
from bhavsetu.agent.models import Button, OutMessage
from bhavsetu.agent.whatsapp import WhatsAppClient, parse_webhook, verify_signature

TODAY = date(2026, 10, 30)
ORDERS = [{"ref": "RAVI-0412", "customer": "Ravi Engineering", "due": "2026-11-20"}]


def sarvam_with(handler) -> SarvamLLM:
    return SarvamLLM("sk_test", client=httpx.Client(transport=httpx.MockTransport(handler)))


def reply(content: dict, usage=None) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(content)}}],
                                     "usage": usage or {"prompt_tokens": 300, "completion_tokens": 40}})


def test_sarvam_owner_parse_sends_schema_and_key():
    seen = {}

    def handler(request: httpx.Request):
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        return reply({"intent": "purchase", "material": "ms_sheet", "quantity": 2, "unit": "t",
                      "order_ref": "Ravi Engineering", "thickness_mm": 2, "confidence": 0.93})

    intent = sarvam_with(handler).parse_owner("Ravi order-ge eradu ton 2mm MS sheet beku", TODAY, ORDERS, [])
    assert seen["headers"]["api-subscription-key"] == "sk_test"
    assert seen["body"]["model"] == "sarvam-105b"
    assert seen["body"]["response_format"]["type"] == "json_schema"
    assert intent.intent == "purchase" and intent.quantity == 2
    assert intent.order_ref == "RAVI-0412"                       # mapped from customer name to order ref


def test_sarvam_supplier_parse_handles_code_fence_and_rejects_bad_rate():
    good = sarvam_with(lambda r: httpx.Response(200, json={"choices": [{"message": {"content":
        "```json\n{\"kind\": \"quote\", \"rate_per_ton\": 65000, \"confidence\": 0.94}\n```"}}]}))
    assert good.parse_supplier("ton-ukku 65,000", TODAY, None).rate == 65000
    per_kg = sarvam_with(lambda r: reply({"kind": "quote", "rate_per_ton": 65, "confidence": 0.9}))
    assert per_kg.parse_supplier("65 per kg", TODAY, None).rate == 65000     # unconverted per-kg rate
    bad = sarvam_with(lambda r: reply({"kind": "quote", "rate_per_ton": 5, "confidence": 0.9}))
    with pytest.raises(Exception):
        bad.parse_supplier("5", TODAY, None)


def test_resilient_llm_falls_back_and_traces():
    events = []
    failing = sarvam_with(lambda r: httpx.Response(503, text="overloaded"))
    llm = ResilientLLM(failing, MockLLM(), lambda *a, **k: events.append(a))
    reply_ = llm.parse_supplier("Rs 63,500 per ton + GST, delivery 14 Nov", TODAY, None)
    assert reply_.rate == 63500
    assert any(e[1] == "fallback to offline parser" for e in events)


def test_rewrite_guardrail_rejects_changed_numbers():
    events = []
    changed = sarvam_with(lambda r: reply({"text": "ಟನ್‌ಗೆ ₹63,500 ಆಗುತ್ತದೆಯೇ?"}))
    llm = ResilientLLM(changed, MockLLM(), lambda *a, **k: events.append(a))
    original = "ಟನ್‌ಗೆ ₹63,000 ಆಗುತ್ತದೆಯೇ?"
    assert llm.rewrite(original, "kn", "supplier") == original
    assert any(e[1] == "number check failed" for e in events)
    assert numbers_preserved("₹1,34,500 by 12 Nov", "12 Nov ತನಕ ₹134500")


def test_whatsapp_payloads_and_webhook():
    client = WhatsAppClient("t", "123")
    text = client.payload_for("+91 98000 00002", OutMessage(contact_id="x", text="hello"))
    assert text["to"] == "919800000002" and text["type"] == "text"
    buttons = client.payload_for("919800000000", OutMessage(contact_id="x", text="Approve?", buttons=[
        Button(id="approve:PUR-0001", title="Approve Kaveri Metals now")]))
    assert buttons["interactive"]["action"]["buttons"][0]["reply"]["title"] == "Approve Kaveri Metal"[:20]
    body = {"entry": [{"changes": [{"value": {"messages": [
        {"from": "919800000000", "id": "m1", "type": "text", "text": {"body": "status"}},
        {"from": "919800000002", "id": "m2", "type": "audio", "audio": {"id": "A1", "mime_type": "audio/ogg"}},
        {"from": "919800000000", "id": "m3", "type": "interactive",
         "interactive": {"type": "button_reply", "button_reply": {"id": "approve:PUR-0001", "title": "Approve"}}},
    ]}}]}]}
    events = parse_webhook(body)
    assert [e["kind"] for e in events] == ["text", "voice", "button"]
    assert events[2]["button_id"] == "approve:PUR-0001"


def test_whatsapp_signature():
    raw = b'{"a":1}'
    sig = "sha256=" + hmac.new(b"secret", raw, hashlib.sha256).hexdigest()
    assert verify_signature("secret", raw, sig)
    assert not verify_signature("secret", raw, "sha256=bad")
    assert verify_signature("", raw, None)


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("BHAVSETU_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("BHAVSETU_LLM", "mock")
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "verify-me")
    monkeypatch.setenv("WHATSAPP_TOKEN", "")
    from bhavsetu.agent import app as app_module
    with TestClient(app_module.app) as client:
        yield client


def test_api_end_to_end(api):
    assert api.get("/api/health").json()["llm"] == "offline parser"
    assert api.post("/api/demo/reset").json()["ok"]
    samples = api.get("/api/samples").json()
    assert {s["id"] for s in samples} >= {"owner_voice", "buyer_enquiry"}
    assert api.post("/api/sim/send", json={"contact_id": "owner", "sample": "owner_voice"}).json()["ok"]
    api.post("/api/clock/advance", json={"hours": 1})
    state = api.get("/api/state").json()
    assert any(m["contact_id"] == "sup_b" for m in state["messages"])
    assert state["cases"][0]["id"].startswith("PUR-")
    assert api.get("/").status_code == 200


def test_api_webhook_verify(api):
    ok = api.get("/webhook/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me",
                                              "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    assert api.get("/webhook/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "no"}).status_code == 403


def test_api_loss_guard_endpoint(api):
    job = {"quantity": 500, "net_kg_per_piece": 1.2, "scrap_pct": 0.08, "material_rate_per_kg": 70,
           "machine_hours": 20, "machine_rate": 900, "labour_hours": 40, "labour_rate": 150,
           "outside_per_piece": 12, "overhead_pct": 0.12, "packing_delivery": 2000, "payment_days": 60}
    out = api.post("/api/engines/loss-guard", json={"job": job, "price_per_piece": 170}).json()
    assert out["verdict"]["status"] == "block" and out["cost"]["total"] == 88391.66


@pytest.mark.parametrize("content", [
    {"kind": "quote", "rate": 63500, "freight": "3,000", "delivery_date": "12 Dec", "confidence": 0.9},
    {"supplier_reply": {"kind": "quote", "rate_per_tonne": "₹63,500/-", "transport_charges": 3000}},
    {"Kind": "Quotation", "Price per ton": 63500, "Freight": 3000, "gst_extra": True},
])
def test_sarvam_replies_in_other_shapes_are_still_understood(content):
    r = sarvam_with(lambda req: reply(content)).parse_supplier(
        "Rs 63,500 per ton + GST, freight 3,000, delivery 12 Dec", TODAY, None)
    assert r.kind == "quote" and r.rate == 63500 and r.freight == 3000


def test_sarvam_request_uses_strict_schema_and_turns_reasoning_off():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return reply({"kind": "quote", "rate_per_ton": 63500, "confidence": 0.95})

    llm = SarvamLLM("sk", reasoning_effort="none", client=httpx.Client(transport=httpx.MockTransport(handler)))
    llm.parse_supplier("63500", TODAY, None)
    js = seen["response_format"]["json_schema"]
    assert js["strict"] is True and js["schema"]["additionalProperties"] is False
    assert set(js["schema"]["required"]) == set(js["schema"]["properties"])
    assert "reasoning_effort" in seen and seen["reasoning_effort"] is None        # sent as null = off
    assert '"rate_per_ton": 63500' in llm.last_raw


def test_sarvam_falls_back_to_json_mode_if_schema_is_rejected():
    modes = []

    def handler(request):
        body = json.loads(request.content)
        modes.append(body["response_format"]["type"])
        if body["response_format"]["type"] == "json_schema":
            return httpx.Response(400, json={"error": "unsupported schema"})
        assert "rate_per_ton" in body["messages"][0]["content"]
        return reply({"kind": "quote", "rate_per_ton": 64000, "confidence": 0.9})

    assert sarvam_with(handler).parse_supplier("64000", TODAY, None).rate == 64000
    assert modes == ["json_schema", "json_object"]


def test_echoed_schema_is_an_error_not_an_empty_answer():
    echo = {"type": "object", "properties": {"kind": {"type": "string"}}}
    with pytest.raises(Exception):
        sarvam_with(lambda r: reply(echo)).parse_supplier("63500", TODAY, None)


def test_offline_parser_fills_a_rate_sarvam_missed():
    events = []
    missing = sarvam_with(lambda r: reply({"kind": "quote", "rate_per_ton": None, "freight": 3000, "confidence": 0.95}))
    llm = ResilientLLM(missing, MockLLM(), lambda *a, **k: events.append(a))
    r = llm.parse_supplier("Rs 63,500 per ton + GST, freight 3,000, delivery 12 Dec", TODAY, None)
    assert r.rate == 63500 and r.confidence <= 0.85                     # filled, and will be confirmed
    assert any(e[1] == "filled gaps from offline parser" for e in events)


def test_setup_page_sarvam_check_shows_what_sarvam_sent(tmp_path, monkeypatch):
    monkeypatch.setenv("BHAVSETU_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("BHAVSETU_LLM", "sarvam")
    monkeypatch.setenv("SARVAM_API_KEY", "sk_test")
    from bhavsetu.agent import app as app_module
    with TestClient(app_module.app) as client:
        primary = app_module.world.munim.llm.primary
        primary.client = httpx.Client(transport=httpx.MockTransport(
            lambda r: reply({"kind": "quote", "rate": 63500, "freight": 3000, "delivery_date": "2026-12-12"})))
        out = client.post("/api/setup/test-sarvam").json()
        assert out["ok"] and out["read"]["rate"] == 63500 and '"rate": 63500' in out["raw"]


def test_relative_delivery_words_are_worked_out_by_code_not_the_model():
    wrong_date = {"kind": "quote", "rate_per_ton": 63500, "delivery_text": "10 days", "delivery_date": "2026-11-10"}
    r = sarvam_with(lambda req: reply(wrong_date)).parse_supplier("63500/T, dely 10 days", TODAY, None)
    assert r.delivery_date == date(2026, 11, 9)                       # TODAY + 10, not the model's guess
    native = {"kind": "quote", "rate_per_ton": 63000, "delivery_text": "ನಾಳೆ", "delivery_date": "2026-10-31"}
    assert sarvam_with(lambda req: reply(native)).parse_supplier("x", TODAY, None).delivery_date == date(2026, 10, 31)


def test_stray_date_kinds_become_accept_or_counter_with_a_date_answer():
    ctx = {"type": "counter", "ask_rate": 64000, "ask_date": "2026-11-10"}
    r = sarvam_with(lambda req: reply({"kind": "date_no", "rate_per_ton": 64000})).parse_supplier("x", TODAY, ctx)
    assert r.kind == "accept" and r.date_answer == "no"


def test_short_owner_commands_skip_the_model():
    calls = []

    def handler(request):
        calls.append(1)
        return reply({"intent": "unknown", "confidence": 0.5})

    llm = ResilientLLM(sarvam_with(handler), MockLLM(), lambda *a, **k: None)
    assert llm.parse_owner("ruko", TODAY, ORDERS, []).intent == "stop" and not calls
    assert llm.parse_owner("Material bandide", TODAY, ORDERS, []).intent == "received"
    assert llm.parse_owner("Ravi order-ge eradu ton 2 mm MS sheet beku", TODAY, ORDERS, []).intent == "purchase"
    assert calls                                                     # the purchase went to the model


def test_rules_back_up_the_model_on_reply_kind_and_freight_flags():
    vague = {"kind": "other", "rate_per_ton": 63000, "freight_free": False, "confidence": 0.9}
    llm = ResilientLLM(sarvam_with(lambda r: reply(vague)), MockLLM(), lambda *a, **k: None)
    r = llm.parse_supplier("Can do 63k if 2 ton confirmed today. Freight our side.", TODAY, None)
    assert r.kind == "quote" and r.freight_free is True


def test_dotenv_later_lines_win_and_a_bom_is_ignored(tmp_path, monkeypatch):
    from bhavsetu.agent import config
    env = tmp_path / ".env"
    env.write_text("\ufeffPUBLIC_BASE_URL=https://your-name.ngrok-free.app\nPUBLIC_BASE_URL=https://real.ngrok-free.dev\n",
                   encoding="utf-8")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    config._load_dotenv()
    import os
    assert os.environ["PUBLIC_BASE_URL"] == "https://real.ngrok-free.dev"
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
