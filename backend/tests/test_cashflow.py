"""After the deal: the check at the gate, the scorecard, paying the supplier and getting paid."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from bhavsetu.agent import app as app_module
from bhavsetu.agent.app import build_world
from bhavsetu.agent.cashflow import find_utr, parse_payee
from bhavsetu.agent.clock import FakeClock
from bhavsetu.agent.config import Settings
from bhavsetu.agent.seed import SUPPLIERS
from bhavsetu.agent.store import Store
from bhavsetu.engines import (advance_split, choose_method, msme_due_date, msme_interest, po_payable, record_delivery,
                              score_supplier)

START = datetime(2026, 10, 30, 10, 0)
OWNER_VOICE = {"transcript": "Ravi Engineering order-ge eraḍu ton 2 mm MS sheet bēku", "lang": "kn"}
ENQUIRY = ("Enquiry from Ravi Engineering: 500 MS brackets, 1.2 kg each, 2 mm, powder coated, "
           "need by 24 Nov, their target ₹170 per piece.")


@pytest.fixture
def w():
    settings = Settings(llm="mock", db_path=":memory:", demo_today="2026-10-30", reply_window_sec=15, grace_sec=15)
    return build_world(settings, FakeClock(START), Store(":memory:"))


def run(w, seconds: int) -> None:
    for _ in range(seconds):
        w.clock.advance(timedelta(seconds=1))
        w.munim.tick()


def next_event(w) -> None:
    w.clock.advance(w.munim.next_event_at() - w.clock.now())
    w.munim.tick()
    run(w, 12)


def last_to(w, contact_id: str) -> dict:
    return [m for m in w.store.messages(contact_id) if m["direction"] == "out"][-1]


def case_of(w):
    return w.store.cases(kind="purchase")[0]


def to_the_gate(w):
    """Owner's voice note → quotes → approval → PO → dispatch → delivery → received."""
    w.munim.inbound("owner", "", "voice", dict(OWNER_VOICE))
    run(w, 60)
    case = case_of(w)
    w.munim.inbound("owner", "", "button", button_id=f"approve:{case.id}")
    run(w, 15)
    next_event(w)
    next_event(w)
    w.munim.inbound("owner", "", "button", button_id=f"received:{case.id}")
    return case_of(w)


# ---------------------------------------------------------------- engines

def test_scorecard_ranks_the_demo_suppliers_from_their_records():
    cards = {c.id: score_supplier(c.id, c.profile) for c in SUPPLIERS}
    assert cards["sup_b"].band == "Preferred" and cards["sup_b"].stars == 4.3
    assert max(cards.values(), key=lambda c: c.score).supplier_id == "sup_b"
    assert cards["sup_a"].weakest() == "delivery"                   # late 40% of the time
    assert cards["sup_d"].weakest() == "response"                   # answers 4 of 10 RFQs
    assert cards["sup_c"].provisional and not cards["sup_b"].provisional
    assert sum(p["weight"] for p in cards["sup_b"].as_dict()["parts"]) == 100


def test_a_bad_delivery_lowers_the_score():
    p = SUPPLIERS[1].profile
    good = score_supplier("x", record_delivery(p, on_time=True, late_days=0, received_t=2, rejected_kg=0,
                                               short=False, docs_ok=True))
    bad = score_supplier("x", record_delivery(p, on_time=False, late_days=3, received_t=2, rejected_kg=300,
                                              short=True, docs_ok=False))
    assert good.score > score_supplier("x", p).score > bad.score


def test_po_payable_and_deductions():
    full = po_payable(2, 64500, 3500, 1000)
    assert full.total == pytest.approx(156720)
    less = po_payable(2, 64500, 3500, 1000, deducted_qty=0.12)
    assert full.total - less.total == pytest.approx(0.12 * 64500 * 1.18)
    with pytest.raises(ValueError):
        po_payable(2, 64500, deducted_qty=3)


def test_payment_method_follows_the_rail_limits():
    assert choose_method(156720, "upi", has_upi=True, has_bank=True).method == "neft"     # above ₹1 lakh
    assert choose_method(32922, None, has_upi=True, has_bank=True).method == "upi"
    assert choose_method(250000, "rtgs", has_bank=True).method == "rtgs"
    assert choose_method(150000, "rtgs", has_bank=True).method == "neft"                  # below ₹2 lakh
    assert "parts" in choose_method(150000, None, has_upi=True).reason


def test_msmed_act_due_date_and_interest():
    assert msme_due_date(date(2026, 11, 10), 60) == date(2026, 12, 25)                    # capped at 45 days
    assert msme_due_date(date(2026, 11, 10), None) == date(2026, 11, 25)                  # 15 days if nothing agreed
    assert msme_interest(100000, date(2026, 12, 1), date(2026, 12, 1), 0.0625) == 0
    # 3 x 6.25% = 18.75% a year, monthly rests: one month on ₹1 lakh = ₹1,562.50
    assert msme_interest(100000, date(2026, 12, 1), date(2026, 12, 31), 0.0625) == pytest.approx(1562.5)
    two = msme_interest(100000, date(2026, 12, 1), date(2027, 1, 30), 0.0625)
    assert two == pytest.approx(100000 * (1 + 0.1875 / 12) ** 2 - 100000)
    assert advance_split(109740, 0.30) == (32922.0, pytest.approx(76818))


def test_reading_payment_details_and_utrs():
    d = parse_payee("NEFT is fine sir. Same account: Kaveri Metals, Demo Bank Hosur, A/c 000012345678, IFSC DEMO0001234.")
    assert d == {"account": "000012345678", "ifsc": "DEMO0001234", "bank": "Demo Bank Hosur", "preferred": "neft"}
    assert parse_payee("UPI pls sir: srilakshmisteels@demo")["upi"] == "srilakshmisteels@demo"
    assert parse_payee("Dispatched today, vehicle KA 01 AB 1234") is None
    assert find_utr("paid, UTR HDFCN52026111912345") == "HDFCN52026111912345"
    assert find_utr("Advance paid by UPI. UTR 433912345678.") == "433912345678"
    assert find_utr("paid today 433912345678") == "433912345678"
    assert find_utr("status") is None


# ---------------------------------------------------------------- the check at the gate

def test_supplier_is_asked_how_to_be_paid_and_details_match_records(w):
    w.munim.inbound("owner", "", "voice", dict(OWNER_VOICE))
    run(w, 60)
    case = case_of(w)
    w.munim.inbound("owner", "", "button", button_id=f"approve:{case.id}")
    run(w, 15)
    asks = [m for m in w.store.messages("sup_b") if m["payload"].get("type") == "payment_ask"]
    assert asks and "₹1,56,720" in asks[0]["text"] and "NEFT" in asks[0]["text"]
    pay = case_of(w).po.payment
    assert pay["status"] == "agreed" and pay["method"] == "neft" and not pay["bank_changed"]
    assert last_to(w, "sup_b")["payload"]["type"] == "payment_noted"


def test_rejected_material_is_deducted_and_the_supplier_told(w):
    case = to_the_gate(w)
    w.munim.inbound("owner", "", "button", button_id=f"qc_reject:{case.id}")
    assert last_to(w, "owner")["payload"]["type"] == "ask_reject_kg"
    before = score_supplier("sup_b", w.store.contact("sup_b").profile).score
    w.munim.inbound("owner", "120 kg, rusted edges")
    case = case_of(w)
    assert case.state == "awaiting_payment"
    assert case.po.inspection["rejected_kg"] == 120 and case.po.inspection["reason"] == "rusted edges"
    assert case.po.payment["amount"] == pytest.approx(156720 - 0.12 * 64500 * 1.18)
    note = [m for m in w.store.messages("sup_b") if m["payload"].get("type") == "rejection_note"][0]
    assert "120" in note["text"] and "₹9,133" in note["text"]
    profile = w.store.contact("sup_b").profile
    assert profile["rejected_kg"] == 340 and profile["deliveries"] == 21
    assert score_supplier("sup_b", profile).score < before + 0.5


def test_short_supply_pays_only_for_what_arrived(w):
    case = to_the_gate(w)
    w.munim.inbound("owner", "", "button", button_id=f"qc_short:{case.id}")
    w.munim.inbound("owner", "1.9 t")
    case = case_of(w)
    assert case.po.inspection["short_t"] == pytest.approx(0.1)
    assert case.po.payment["amount"] == pytest.approx(156720 - 0.1 * 64500 * 1.18)
    assert any(m["payload"].get("type") == "short_note" for m in w.store.messages("sup_b"))
    assert w.store.contact("sup_b").profile["short_deliveries"] == 1


def test_changed_bank_details_hold_the_payment(w):
    w.personas.personas["sup_b"].new_bank_details = True
    case = to_the_gate(w)
    alert = [m for m in w.store.messages("owner") if m["payload"].get("type") == "payment_hold_bank"]
    assert alert and "••7766" in alert[0]["en"] and "••5678" in alert[0]["en"]
    w.munim.inbound("owner", "", "button", button_id=f"qc_ok:{case.id}")
    case = case_of(w)
    assert case.po.payment["status"] == "held"
    w.munim.inbound("owner", "", "button", button_id=f"pay_ok:{case.id}")       # can't approve while held
    assert case_of(w).po.payment["status"] == "held"
    w.munim.inbound("owner", "", "button", button_id=f"bank_old:{case.id}")
    case = case_of(w)
    assert case.po.payment["status"] == "awaiting_approval"
    assert case.po.payment["payee"]["account"] == "000012345678"              # the account on file
    assert w.munim.value_summary()["fraud_held"] == pytest.approx(156720)


def test_payment_page_records_the_utr(w, monkeypatch):
    case = to_the_gate(w)
    w.munim.inbound("owner", "", "button", button_id=f"qc_ok:{case.id}")
    token = case_of(w).po.payment["token"]
    monkeypatch.setattr(app_module, "world", w)
    client = TestClient(app_module.app)
    page = client.get(f"/pay/{token}")
    assert page.status_code == 200 and "Waiting for the owner to approve" in page.text
    assert client.post(f"/api/pay/{token}/paid", json={"utr": "HDFCN52026111912345"}).status_code == 409
    w.munim.inbound("owner", "", "button", button_id=f"pay_ok:{case.id}")
    page = client.get(f"/pay/{token}")
    assert "000012345678" in page.text and "NEFT" in page.text and "<svg" not in page.text   # no QR above ₹1 lakh
    assert client.post(f"/api/pay/{token}/paid", json={"utr": "bad"}).status_code == 400
    assert client.post(f"/api/pay/{token}/paid", json={"utr": "HDFCN52026111912345"}).json()["ok"]
    assert case_of(w).state == "closed"
    assert client.get("/pay/not-a-token").status_code == 404


# ---------------------------------------------------------------- getting paid

def test_buyer_advance_reminders_and_msmed_interest(w, monkeypatch):
    w.munim.inbound("owner", ENQUIRY)
    q = w.store.cases(kind="quote")[0]
    w.munim.inbound("owner", "", "button", button_id=f"send_quote:{q.id}:186")
    assert "45 days of delivery" in last_to(w, "buyer_ravi")["text"]
    w.munim.inbound("buyer_ravi", "OK, rate accepted. PO will follow today.")
    q = w.store.cases(kind="quote")[0]
    r = q.receivable
    assert q.state == "won" and r["total"] == pytest.approx(109740) and r["advance"] == 32922
    req = last_to(w, "buyer_ravi")
    assert req["payload"]["type"] == "advance_request" and req["payload"]["link_url"].startswith("/pay/")

    monkeypatch.setattr(app_module, "world", w)
    page = TestClient(app_module.app).get(req["payload"]["link_url"])
    assert page.status_code == 200 and "<svg" in page.text and "upi://pay?pa=manjunathafab@demo" in page.text

    run(w, 10)                                                       # the buyer pays the advance
    r = w.store.cases(kind="quote")[0].receivable
    assert r["advance_status"] == "received" and r["advance_utr"] == "433912345678"
    assert last_to(w, "owner")["payload"]["type"] == "money_in"

    due = date.fromisoformat(r["balance_due"])
    assert due == q.delivery_date + timedelta(days=45)
    next_event(w)                                                     # 3 days before: polite reminder
    assert last_to(w, "buyer_ravi")["payload"]["type"] == "balance_reminder"
    w.clock.advance(w.munim.next_event_at() - w.clock.now())          # a week late: notice with interest
    w.munim.tick()
    notice = last_to(w, "buyer_ravi")
    assert notice["payload"]["type"] == "overdue_notice" and "Section 16" in notice["text"]
    interest = w.store.cases(kind="quote")[0].receivable["interest"]
    assert interest == pytest.approx(msme_interest(76818, due, due + timedelta(days=7), 0.0625), abs=0.01)
    run(w, 12)                                                        # the buyer pays the balance
    r = w.store.cases(kind="quote")[0].receivable
    assert r["balance_status"] == "received" and r["received"] == pytest.approx(109740)
    assert w.munim.value_summary()["collected"] == pytest.approx(109740)


def test_loss_avoided_counts_only_when_a_safe_price_went_out(w):
    w.munim.inbound("owner", "", "voice", dict(OWNER_VOICE))
    run(w, 60)
    w.munim.inbound("owner", "", "button", button_id=f"approve:{case_of(w).id}")   # material priced from this PO
    w.munim.inbound("owner", ENQUIRY)
    w.munim.inbound("owner", "send at 170")
    q = w.store.cases(kind="quote")[0]
    assert q.state == "blocked" and q.loss_avoided > 0
    assert q.loss_avoided == pytest.approx(979, abs=1)
    w.munim.inbound("owner", "override: strategic customer")
    assert w.store.cases(kind="quote")[0].loss_avoided == 0


def test_owner_can_ask_for_the_scorecard(w):
    w.munim.inbound("owner", "supplier rating")
    text = last_to(w, "owner")["text"]
    assert text.startswith("Supplier ratings") and text.index("Kaveri Metals") < text.index("Sri Lakshmi")


def test_reset_forgets_per_case_notes(w):
    w.store.kv_set("owner_pending", "qc_reject|PUR-0001")
    w.store.kv_set("priced:PUR-0001", "1")
    w.store.kv_set("public_base_url", "https://example.org")
    w.store.wipe()
    assert w.store.kv_get("owner_pending") is None and w.store.kv_get("priced:PUR-0001") is None
    assert w.store.kv_get("public_base_url") == "https://example.org"          # settings survive


def test_owner_upi_id_replaces_the_sample_payee():
    from bhavsetu.agent.app import apply_owner_payee
    settings = Settings(llm="mock", db_path=":memory:", demo_today="2026-10-30", owner_upi_id="team@okaxis",
                        owner_payee_name="Team Trinity")
    world = build_world(settings, FakeClock(START), Store(":memory:"))
    apply_owner_payee(settings, world.store)
    assert world.store.contact("owner").profile["payee"] == {"name": "Team Trinity", "upi": "team@okaxis"}
