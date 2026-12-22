"""End-to-end agent tests on the demo world, with a frozen clock and the offline parser."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from bhavsetu.agent.app import build_world
from bhavsetu.agent.clock import FakeClock
from bhavsetu.agent.config import Settings
from bhavsetu.agent.store import Store

START = datetime(2026, 10, 30, 10, 0)
OWNER_VOICE = {"transcript": "Ravi Engineering order-ge eraḍu ton 2 mm MS sheet bēku", "lang": "kn"}


@pytest.fixture
def w():
    settings = Settings(llm="mock", db_path=":memory:", demo_today="2026-10-30", reply_window_sec=15, grace_sec=15)
    return build_world(settings, FakeClock(START), Store(":memory:"))


def run(w, seconds: int, step: int = 1) -> None:
    for _ in range(0, seconds, step):
        w.clock.advance(timedelta(seconds=step))
        w.munim.tick()


def run_days(w, days: int) -> None:
    for _ in range(days):
        w.clock.advance(timedelta(days=1))
        w.munim.tick()
        run(w, 10)


def last_to(w, contact_id: str) -> dict:
    return [m for m in w.store.messages(contact_id) if m["direction"] == "out"][-1]


def purchase_case(w):
    return w.store.cases(kind="purchase")[0]


def start_purchase(w):
    w.munim.inbound("owner", "", "voice", dict(OWNER_VOICE))
    run(w, 60)
    return purchase_case(w)


def test_purchase_recommends_reliable_supplier_not_cheapest(w):
    case = start_purchase(w)
    assert case.need_by == date(2026, 11, 14)
    assert case.state == "awaiting_approval"
    assert case.recommended_id == "sup_b"
    ids = [o["supplier_id"] for o in case.ranking["options"]]
    assert ids == ["sup_b", "sup_a", "sup_c"]
    b, a, c = case.ranking["options"]
    assert b["rate"] == 64500 and b["landed"]["total"] == 133500 and b["delay"]["expected_cost"] == 0
    assert a["landed"]["total"] == 131000 and a["delay"]["expected_cost"] == 9600
    assert c["delay"]["misses_deadline"] is True
    assert case.lines["sup_d"].status == "no_response"
    assert case.lines["sup_c"].quote.source == "image"
    assert case.saved_vs_first_quote == 1000
    approval = last_to(w, "owner")
    assert [btn["id"] for btn in approval["buttons"]][0] == f"approve:{case.id}"
    assert "Kaveri Metals" in approval["text"] and "₹1,33,500" in approval["text"]


def test_agent_trace_shows_recovery_steps(w):
    case = start_purchase(w)
    actions = [t["action"] for t in w.store.trace(case_id=case.id, limit=500)]
    assert "plan" in actions
    assert any(a.startswith("confirm before using") for a in actions)      # low-confidence photo
    assert any(a.startswith("reminder") for a in actions)                   # silent supplier
    assert any(a.startswith("moving on without") for a in actions)
    assert any(a.startswith("negotiate") for a in actions)
    assert any(a == "waiting for owner approval" for a in actions)
    assert len(w.store.checkpoints(case.id)) > 5


def test_rfqs_go_out_in_supplier_languages(w):
    start_purchase(w)
    assert "ನಮಸ್ಕಾರ" in w.store.messages("sup_a")[0]["text"]        # Kannada
    assert "வணக்கம்" in w.store.messages("sup_b")[0]["text"]          # Tamil
    assert "नमस्ते" in w.store.messages("sup_c")[0]["text"]           # Hindi
    rival_prices = ("62,400", "63,500")
    counter_to_b = [m["text"] for m in w.store.messages("sup_b") if m["payload"].get("type") == "counter"][0]
    assert not any(p in counter_to_b for p in rival_prices)           # never reveals a rival's price


def test_nothing_is_ordered_without_approval(w):
    start_purchase(w)
    run(w, 120)
    assert all(m["payload"].get("type") != "po" for m in w.store.messages())
    assert purchase_case(w).state == "awaiting_approval"


def test_approve_po_dispatch_delivery_and_scorecard(w):
    case = start_purchase(w)
    w.munim.inbound("owner", "Approve Kaveri", "button", button_id=f"approve:{case.id}")
    case = purchase_case(w)
    assert case.state == "awaiting_dispatch" and case.po.supplier_id == "sup_b" and case.po.rate == 64500
    assert last_to(w, "sup_b")["payload"]["type"] == "po"
    assert last_to(w, "sup_a")["payload"]["type"] == "not_selected"
    run(w, 10)
    assert purchase_case(w).po.dispatch_status == "acknowledged"
    run_days(w, 12)                                                    # to 11 Nov: dispatch day
    assert purchase_case(w).po.dispatch_status == "dispatched"
    run_days(w, 1)                                                     # 12 Nov: delivery
    assert purchase_case(w).po.dispatch_status == "delivered"
    check = last_to(w, "owner")
    assert check["buttons"][0]["id"] == f"received:{case.id}"
    w.munim.inbound("owner", "Received", "button", button_id=f"received:{case.id}")
    assert purchase_case(w).state == "awaiting_inspection"
    assert [b["id"] for b in last_to(w, "owner")["buttons"]][0] == f"qc_ok:{case.id}"
    w.munim.inbound("owner", "All good", "button", button_id=f"qc_ok:{case.id}")
    sup_b = w.store.contact("sup_b").profile
    assert sup_b["deliveries"] == 21 and sup_b["on_time"] == 19 and sup_b["docs_ok"] == 21
    case = purchase_case(w)
    assert case.state == "awaiting_payment"
    pay = case.po.payment
    assert pay["amount"] == 156720 and pay["method"] == "neft"            # 1,29,000 + 18% GST + 3,500 + 1,000
    assert pay["payee"]["account"] == "000012345678" and not pay["bank_changed"]
    w.munim.inbound("owner", "", "button", button_id=f"pay_ok:{case.id}")
    link = last_to(w, "owner")
    assert link["payload"]["link_url"] == f"/pay/{pay['token']}"
    w.munim.inbound("owner", "paid, UTR HDFCN52026111912345")
    case = purchase_case(w)
    assert case.state == "closed" and case.po.payment["utr"] == "HDFCN52026111912345"
    remittance = last_to(w, "sup_b")
    assert remittance["payload"]["type"] == "remittance" and "HDFCN52026111912345" in remittance["text"]


def test_dispatch_watch_alerts_owner_and_switches_to_backup(w):
    w.personas.personas["sup_b"].silent_after_po = True
    case = start_purchase(w)
    w.munim.inbound("owner", "", "button", button_id=f"approve:{case.id}")
    run_days(w, 12)
    w.clock.advance(timedelta(hours=5))                                # 11 Nov, 15:xx
    w.munim.tick()
    assert any(m["payload"].get("type") == "dispatch_ping" for m in w.store.messages("sup_b"))
    run_days(w, 1)                                                     # 12 Nov: due date, still silent
    w.clock.advance(timedelta(hours=1))
    w.munim.tick()
    alert = last_to(w, "owner")
    assert alert["payload"]["type"] == "dispatch_alert"
    assert alert["buttons"][0]["id"] == f"backup:{case.id}"
    w.munim.inbound("owner", "", "button", button_id=f"backup:{case.id}")
    case = purchase_case(w)
    assert case.po.supplier_id == "sup_a" and case.state == "awaiting_dispatch"


def test_loss_guard_blocks_then_override(w):
    case = start_purchase(w)
    w.munim.inbound("owner", "", "button", button_id=f"approve:{case.id}")
    w.munim.inbound("owner", "Enquiry from Ravi Engineering: 500 MS brackets, 1.2 kg each, 2 mm, powder coated, "
                             "need by 24 Nov, their target ₹170 per piece.")
    q = w.store.cases(kind="quote")[0]
    assert q.material_rate_per_kg == pytest.approx(66.75)            # landed price from the PO just placed
    assert q.cost["total"] == pytest.approx(85978.65, abs=0.01)
    assert q.verdict["status"] == "block"
    assert q.proposed_price == 193
    w.munim.inbound("owner", "send at 170")
    q = w.store.cases(kind="quote")[0]
    assert q.state == "blocked"
    blocked = last_to(w, "owner")
    assert "₹979" in blocked["text"] and "loses ₹979" in blocked["en"]    # Kannada to the owner, English gloss
    assert not [m for m in w.store.messages("buyer_ravi") if m["direction"] == "out"]
    w.munim.inbound("owner", "override: strategic customer, first order")
    q = w.store.cases(kind="quote")[0]
    assert q.state == "sent" and q.override_reason.startswith("strategic")
    assert "₹170 per piece" in last_to(w, "buyer_ravi")["text"]
    w.munim.inbound("buyer_ravi", "OK, rate accepted. PO will follow today.")
    assert w.store.cases(kind="quote")[0].state == "won"


def test_quote_button_sends_at_proposed_price(w):
    w.munim.inbound("owner", "Enquiry from Ravi Engineering: 500 MS brackets, 1.2 kg each, powder coated, target ₹170 per piece")
    q = w.store.cases(kind="quote")[0]
    w.munim.inbound("owner", "", "button", button_id=f"send_quote:{q.id}:{q.proposed_price:g}")
    q = w.store.cases(kind="quote")[0]
    assert q.state == "sent" and q.price == q.proposed_price


def test_stop_freezes_everything(w):
    w.munim.inbound("owner", "", "voice", dict(OWNER_VOICE))
    run(w, 2)
    w.munim.inbound("owner", "ruko")
    sent_before = len([m for m in w.store.messages() if m["direction"] == "out"])
    run(w, 90)
    sent_after = len([m for m in w.store.messages() if m["direction"] == "out"])
    assert sent_after == sent_before
    assert purchase_case(w).frozen
    w.munim.inbound("owner", "resume")
    assert not purchase_case(w).frozen


def test_unknown_owner_message_gets_help(w):
    w.munim.inbound("owner", "hmm what can you do")
    assert last_to(w, "owner")["payload"]["type"] == "help"


def test_next_event_skips_to_dispatch_then_delivery(w):
    case = start_purchase(w)
    w.munim.inbound("owner", "", "button", button_id=f"approve:{case.id}")
    run(w, 10)
    first = w.munim.next_event_at()
    assert first == datetime(2026, 11, 11, 10, 0)                       # dispatch day, one day before 12 Nov
    w.clock.advance(first - w.clock.now())
    w.munim.tick()
    run(w, 10)
    assert purchase_case(w).po.dispatch_status == "dispatched"
    second = w.munim.next_event_at()
    assert second == datetime(2026, 11, 12, 10, 0)
    w.clock.advance(second - w.clock.now())
    w.munim.tick()
    run(w, 10)
    assert purchase_case(w).po.dispatch_status == "delivered"
    assert w.munim.next_event_at() is None                              # waiting for the owner now


def test_parser_reads_k_amounts_and_rejects_tiny_charges():
    from bhavsetu.agent.nlp import parse_supplier_text
    r = parse_supplier_text("Sir 64,250 + gst. transport 3k. 7 days", date(2026, 12, 1))
    assert r.rate == 64250 and r.freight == 3000 and r.delivery_date == date(2026, 12, 8)
    assert parse_supplier_text("Rate 63000, freight 3", date(2026, 12, 1)).freight is None
