"""Supplier scorecard: a rating out of 100 (and out of 5) from the supplier's actual record.

Seven parameters, in the spirit of the quality-cost-delivery-service (QCDS) vendor
rating that ISO 9001 shops use. Every one comes from records BhavSetu keeps itself:
RFQs, quotes, deliveries and the owner's check at the gate.

| Parameter     | Weight | 1.0 means                               | 0 means                     |
|---------------|--------|-----------------------------------------|-----------------------------|
| delivery      | 25     | every delivery on or before the date    | never on time               |
| quality       | 25     | nothing rejected at the gate            | 10% or more rejected        |
| quantity      | 10     | always the full quantity                | always short                |
| price         | 15     | always the lowest quote                 | 5% or more above the lowest |
| response      | 10     | answers every RFQ within 2 hours        | never answers               |
| terms         | 5      | 30+ days credit and open to negotiation | cash only, never moves      |
| documents     | 10     | GST invoice, e-way bill and mill test   | papers never complete       |
|               |        | certificate with every delivery         |                             |

A supplier with few deliveries is pulled toward a neutral 60 so one lucky order
can't make them "preferred": score = (n x raw + 3 x 60) / (n + 3).
"""

from __future__ import annotations

from dataclasses import dataclass

WEIGHTS = {"delivery": 25, "quality": 25, "quantity": 10, "price": 15, "response": 10, "terms": 5, "documents": 10}
LABELS = {
    "delivery": "On-time delivery", "quality": "Quality accepted", "quantity": "Full quantity",
    "price": "Price vs lowest quote", "response": "Replies to RFQs", "terms": "Credit and flexibility",
    "documents": "Papers complete",
}
PRIOR_SCORE = 60.0
PRIOR_WEIGHT = 3          # deliveries' worth of "neutral" evidence
BANDS = ((80, "Preferred"), (65, "Approved"), (50, "On watch"), (0, "Needs your OK"))


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


@dataclass(frozen=True)
class Scorecard:
    supplier_id: str
    parts: dict[str, float]        # each 0..1
    evidence: dict[str, str]       # plain-language basis for each part
    raw: float                     # 0..100 before the small-sample pull
    score: float                   # 0..100
    deliveries: int
    provisional: bool

    @property
    def stars(self) -> float:
        return round(self.score / 20, 1)

    @property
    def band(self) -> str:
        return next(label for floor, label in BANDS if self.score >= floor)

    def weakest(self) -> str:
        """The parameter that costs the most points."""
        return max(self.parts, key=lambda k: (1 - self.parts[k]) * WEIGHTS[k])

    def as_dict(self) -> dict:
        return {
            "supplier_id": self.supplier_id, "score": round(self.score, 1), "raw": round(self.raw, 1),
            "stars": self.stars, "band": self.band, "deliveries": self.deliveries, "provisional": self.provisional,
            "parts": [{"key": k, "label": LABELS[k], "weight": WEIGHTS[k], "value": round(v, 3),
                       "points": round(v * WEIGHTS[k], 1), "evidence": self.evidence[k]} for k, v in self.parts.items()],
            "weakest": self.weakest(),
        }


def score_supplier(supplier_id: str, p: dict) -> Scorecard:
    deliveries = int(p.get("deliveries", 0))
    n = max(1, deliveries)
    on_time = int(p.get("on_time", deliveries))
    received_t = float(p.get("received_t", 0))
    rejected_kg = float(p.get("rejected_kg", 0))
    short = int(p.get("short_deliveries", 0))
    docs_ok = int(p.get("docs_ok", deliveries))
    asked = int(p.get("rfqs_asked", 0))
    answered = int(p.get("rfqs_answered", 0))
    reply_h = float(p.get("avg_reply_hours", 4))
    gap = float(p.get("price_gap_pct", 0.0))
    credit = float(p.get("credit_days_avg", 0))
    c_total = int(p.get("counters_total", 0))
    c_ok = int(p.get("counters_accepted", 0))

    rejection = rejected_kg / (received_t * 1000) if received_t > 0 else 0.0
    answer_rate = answered / asked if asked else 1.0
    speed = 1.0 if reply_h <= 2 else max(0.5, 1 - (reply_h - 2) / 22)
    flexibility = c_ok / c_total if c_total else 0.5

    parts = {
        "delivery": _clamp(on_time / n),
        "quality": _clamp(1 - rejection * 10),
        "quantity": _clamp(1 - short / n),
        "price": _clamp(1 - gap / 0.05),
        "response": _clamp(answer_rate * speed),
        "terms": _clamp(0.5 * min(credit, 30) / 30 + 0.5 * flexibility),
        "documents": _clamp(docs_ok / n),
    }
    evidence = {
        "delivery": f"{on_time} of {deliveries} on time",
        "quality": f"{rejection:.1%} rejected at the gate ({rejected_kg:g} kg of {received_t:g} t)",
        "quantity": f"{short} short deliver{'y' if short == 1 else 'ies'} in {deliveries}",
        "price": f"on average {gap:.1%} above the lowest quote",
        "response": f"answered {answered} of {asked} RFQs, in about {reply_h:g} h" if asked else "no RFQs yet",
        "terms": f"{credit:g} days credit; accepted {c_ok} of {c_total} counter-offers",
        "documents": f"papers complete on {docs_ok} of {deliveries} deliveries",
    }
    raw = sum(parts[k] * w for k, w in WEIGHTS.items())
    score = (deliveries * raw + PRIOR_WEIGHT * PRIOR_SCORE) / (deliveries + PRIOR_WEIGHT)
    return Scorecard(supplier_id, parts, evidence, raw, score, deliveries, deliveries < 5)


def record_delivery(p: dict, *, on_time: bool, late_days: int, received_t: float, rejected_kg: float,
                    short: bool, docs_ok: bool) -> dict:
    """Return the supplier profile updated with one delivery and the owner's check at the gate."""
    p = dict(p)
    p["deliveries"] = int(p.get("deliveries", 0)) + 1
    if on_time:
        p["on_time"] = int(p.get("on_time", 0)) + 1
    else:
        late_count = max(1, p["deliveries"] - int(p.get("on_time", 0)))
        p["late_slip_days"] = round((float(p.get("late_slip_days", 0)) * (late_count - 1) + late_days) / late_count, 2)
    p["received_t"] = round(float(p.get("received_t", 0)) + received_t, 3)
    p["rejected_kg"] = round(float(p.get("rejected_kg", 0)) + rejected_kg, 1)
    p["short_deliveries"] = int(p.get("short_deliveries", 0)) + (1 if short else 0)
    p["docs_ok"] = int(p.get("docs_ok", 0)) + (1 if docs_ok else 0)
    return p


def record_rfq(p: dict, *, answered: bool, reply_hours: float | None = None) -> dict:
    p = dict(p)
    p["rfqs_asked"] = int(p.get("rfqs_asked", 0)) + 1
    if answered:
        n = int(p.get("rfqs_answered", 0))
        p["rfqs_answered"] = n + 1
        if reply_hours is not None:
            p["avg_reply_hours"] = round((float(p.get("avg_reply_hours", reply_hours)) * n + reply_hours) / (n + 1), 2)
    return p


def record_price(p: dict, gap_pct: float) -> dict:
    """Running average of how far this supplier's quote was above the lowest one in the same RFQ."""
    p = dict(p)
    n = int(p.get("price_samples", p.get("rfqs_answered", 0)))   # the seed average stands for past answered RFQs
    p["price_gap_pct"] = round((float(p.get("price_gap_pct", gap_pct)) * n + gap_pct) / (n + 1), 4)
    p["price_samples"] = n + 1
    return p


def record_counter(p: dict, accepted: bool) -> dict:
    p = dict(p)
    p["counters_total"] = int(p.get("counters_total", 0)) + 1
    if accepted:
        p["counters_accepted"] = int(p.get("counters_accepted", 0)) + 1
    return p
