"""Demo world: one Peenya fabrication unit, its suppliers, a buyer and an order book.

All names are fictional. Dates are relative to the demo day so the story works
on any date: the Ravi Engineering order is due 21 days out, needs 5 production
days and a 1-day buffer, so material is needed by day 15.
"""

from __future__ import annotations

from datetime import date, timedelta

from .models import Contact
from .store import Store

MATERIALS = {
    "ms_sheet": {
        "label": "MS sheet", "unit": "t", "benchmark_per_t": 63000,
        "aliases": ["ms sheet", "mild steel sheet", "ms plate", "m.s. sheet", "ms sheets", "sheet",
                    "ಎಂಎಸ್ ಶೀಟ್", "ಶೀಟ್", "एमएस शीट", "शीट", "எம்எஸ் ஷீட்", "ஷீட்"],
        "policy": {"ceiling_rate": 65000, "target_rate": 63000, "max_rounds": 3},
    },
    "hr_coil": {
        "label": "HR coil", "unit": "t", "benchmark_per_t": 61500,
        "aliases": ["hr coil", "hrc", "hot rolled coil", "hot rolled", "ಎಚ್ಆರ್ ಕಾಯಿಲ್", "एचआर कॉइल", "எச்ஆர் காயில்"],
        "policy": {"ceiling_rate": 63500, "target_rate": 61000, "max_rounds": 3},
    },
    "pp_granules": {
        "label": "PP granules", "unit": "t", "benchmark_per_t": 98000,
        "aliases": ["pp granules", "polypropylene", "pp"],
        "policy": {"ceiling_rate": 101000, "target_rate": 96000, "max_rounds": 3},
    },
}

ROUTINGS = {
    "bracket": {
        "material": "ms_sheet", "machine_hours_per_100": 4, "labour_hours_per_100": 8,
        "machine_rate": 900, "labour_rate": 150, "scrap_pct": 0.08, "production_days": 5,
        "packing_delivery_per_1000": 4000, "finishes": {"powder coat": 12, "zinc plating": 9, "paint": 7},
    },
}

OWNER_POLICY = {
    "cost_of_capital": 0.14, "itc_claimable": True, "quote_margin": 0.12, "min_margin": 0.08,
    "overhead_pct": 0.12, "default_buffer_days": 1, "material_lead_days": 5,
    # Getting paid: 30% advance with the buyer's PO, balance within 45 days of delivery (MSMED Act, s.15).
    "advance_pct": 0.30, "buyer_credit_days": 45,
    # RBI bank rate from 5 Dec 2026 (RBI press release, 4 Dec 2026). Late-payment interest under
    # MSMED Act s.16 is three times this, compounded monthly.
    "rbi_bank_rate": 0.0625,
    # Scorecard: suppliers below this score are flagged and need the owner's explicit OK.
    "min_supplier_score": 50,
}

# Historical delivery record drives each supplier's on-time share and typical slip.
SUPPLIERS = [
    Contact(id="sup_a", role="supplier", name="Sri Lakshmi Steels", phone="+919800000001", lang="kn",
            profile={"area": "Peenya", "materials": ["ms_sheet", "hr_coil"], "transit_days": 1,
                     "freight_estimate": 3000, "loading_estimate": 1000,
                     "deliveries": 10, "on_time": 6, "late_slip_days": 4, "approved": True,
                     "received_t": 22, "rejected_kg": 660, "short_deliveries": 1, "docs_ok": 7,
                     "rfqs_asked": 14, "rfqs_answered": 13, "avg_reply_hours": 3, "price_gap_pct": 0.004,
                     "credit_days_avg": 0, "counters_total": 4, "counters_accepted": 1,
                     "payee": {"name": "Sri Lakshmi Steels", "upi": "srilakshmisteels@demo"}}),
    Contact(id="sup_b", role="supplier", name="Kaveri Metals", phone="+919800000002", lang="ta",
            profile={"area": "Hosur", "materials": ["ms_sheet"], "transit_days": 1,
                     "freight_estimate": 3500, "loading_estimate": 1000,
                     "deliveries": 20, "on_time": 18, "late_slip_days": 2, "approved": True,
                     "received_t": 44, "rejected_kg": 220, "short_deliveries": 0, "docs_ok": 20,
                     "rfqs_asked": 22, "rfqs_answered": 21, "avg_reply_hours": 1.5, "price_gap_pct": 0.012,
                     "credit_days_avg": 7, "counters_total": 6, "counters_accepted": 5,
                     "payee": {"name": "Kaveri Metals", "bank": "Demo Bank, Hosur", "account": "000012345678",
                               "ifsc": "DEMO0001234", "verified": True}}),
    Contact(id="sup_c", role="supplier", name="Ganesh Trading Co", phone="+919800000003", lang="hi",
            profile={"area": "Yeshwanthpur", "materials": ["ms_sheet", "pp_granules"], "transit_days": 1,
                     "freight_estimate": 4000, "loading_estimate": 1000,
                     "deliveries": 4, "on_time": 4, "late_slip_days": 0, "approved": True,
                     "received_t": 8, "rejected_kg": 0, "short_deliveries": 1, "docs_ok": 2,
                     "rfqs_asked": 9, "rfqs_answered": 7, "avg_reply_hours": 6, "price_gap_pct": 0.0,
                     "credit_days_avg": 0, "counters_total": 2, "counters_accepted": 0}),
    Contact(id="sup_d", role="supplier", name="Bharat Steel Traders", phone="+919800000004", lang="en",
            profile={"area": "Dasarahalli", "materials": ["ms_sheet", "hr_coil"], "transit_days": 1,
                     "freight_estimate": 2500, "loading_estimate": 800,
                     "deliveries": 6, "on_time": 5, "late_slip_days": 3, "approved": True,
                     "received_t": 12, "rejected_kg": 120, "short_deliveries": 0, "docs_ok": 5,
                     "rfqs_asked": 10, "rfqs_answered": 4, "avg_reply_hours": 20, "price_gap_pct": 0.02,
                     "credit_days_avg": 15, "counters_total": 2, "counters_accepted": 1}),
    Contact(id="sup_e", role="supplier", name="Shree Balaji Metals", phone="+919800000005", lang="kn",
            profile={"area": "Tumakuru Road", "materials": ["ms_sheet"], "transit_days": 2,
                     "freight_estimate": 4500, "loading_estimate": 1000,
                     "deliveries": 3, "on_time": 2, "late_slip_days": 3, "approved": True, "backup": True,
                     "received_t": 6, "rejected_kg": 60, "short_deliveries": 0, "docs_ok": 3,
                     "rfqs_asked": 5, "rfqs_answered": 5, "avg_reply_hours": 4, "price_gap_pct": 0.025,
                     "credit_days_avg": 0, "counters_total": 1, "counters_accepted": 1}),
]

OWNER = Contact(
    id="owner", role="owner", name="Manjunath (owner)", phone="+919800000000", lang="kn",
    profile={"unit": "Sri Manjunatha Fabricators", "area": "Peenya Phase 2", "policy": OWNER_POLICY,
             # Where buyers pay this factory. Sample details; set OWNER_UPI_ID etc. in .env for a real demo.
             "payee": {"name": "Sri Manjunatha Fabricators", "upi": "manjunathafab@demo", "bank": "Demo Bank, Peenya",
                       "account": "000098765432", "ifsc": "DEMO0005678", "sample": True}},
)

BUYERS = [
    Contact(id="buyer_ravi", role="buyer", name="Ravi Engineering (purchase)", phone="+919800000010",
            lang="en", profile={"company": "Ravi Engineering", "payment_days": 60}),
]


def order_book(today: date) -> list[dict]:
    return [{
        "ref": "RAVI-0412", "customer": "Ravi Engineering", "item": "MS brackets",
        "due": (today + timedelta(days=21)).isoformat(), "production_days": 5, "buffer_days": 1,
        "penalty_per_day": 3000, "idle_cost_per_day": 3000,
    }]


def seed(store: Store, today: date) -> None:
    store.wipe()
    for c in [OWNER, *SUPPLIERS, *BUYERS]:
        profile = dict(c.profile)
        if c.role == "owner":
            profile["orders"] = order_book(today)
        store.upsert_contact(c.model_copy(update={"profile": profile}))


def supplier_reliability(profile: dict) -> tuple[float, float]:
    """On-time share and typical slip (days) from the supplier's delivery record."""
    deliveries = max(1, int(profile.get("deliveries", 0)))
    on_time = int(profile.get("on_time", deliveries)) / deliveries
    return on_time, float(profile.get("late_slip_days", 0))


def match_material(text: str) -> str | None:
    import re

    low = text.lower()
    best, best_len = None, 0
    for key, m in MATERIALS.items():
        for alias in m["aliases"]:
            if re.search(rf"(?<![a-z]){re.escape(alias)}(?![a-z])", low) and len(alias) > best_len:
                best, best_len = key, len(alias)
    return best
