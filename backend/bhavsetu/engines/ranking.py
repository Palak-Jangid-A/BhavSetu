"""Rank supplier options on effective cost = landed cost + expected cost of delay.

A supplier who cannot arrive before the need-by date even when on time is
flagged "misses deadline" and is never recommended while a feasible option exists.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .delay_risk import DelayRisk, assess_delay
from .landed_cost import LandedCost, QuoteTerms, landed_cost
from .money import inr, r2


@dataclass(frozen=True)
class SupplierOption:
    supplier_id: str
    name: str
    terms: QuoteTerms
    promised: date
    on_time: float
    slip_days: float
    estimated_fields: tuple[str, ...] = ()   # e.g. ("freight",) when we filled a gap from the profile
    score: float = 0.0                       # supplier scorecard, 0..100 (breaks ties; never changes rupees)


@dataclass(frozen=True)
class RankedOption:
    option: SupplierOption
    landed: LandedCost
    delay: DelayRisk

    @property
    def effective(self) -> float:
        return self.landed.total + self.delay.expected_cost

    def as_dict(self) -> dict:
        o = self.option
        return {
            "supplier_id": o.supplier_id,
            "name": o.name,
            "rate": r2(o.terms.rate),
            "quantity": o.terms.quantity,
            "credit_days": o.terms.credit_days,
            "landed": self.landed.as_dict(),
            "delay": self.delay.as_dict(),
            "effective": r2(self.effective),
            "estimated_fields": list(o.estimated_fields),
            "score": r2(o.score),
        }


@dataclass
class Ranking:
    need_by: date
    options: list[RankedOption]
    recommended: RankedOption | None
    reason: str
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "need_by": self.need_by.isoformat(),
            "options": [o.as_dict() for o in self.options],
            "recommended": self.recommended.option.supplier_id if self.recommended else None,
            "reason": self.reason,
            "notes": self.notes,
        }


def rank_options(options: list[SupplierOption], need_by: date, cost_per_day: float,
                 cost_of_capital: float = 0.14) -> Ranking:
    ranked = [
        RankedOption(
            option=o,
            landed=landed_cost(o.terms, cost_of_capital),
            delay=assess_delay(o.promised, need_by, o.on_time, o.slip_days, cost_per_day),
        )
        for o in options
    ]
    ranked.sort(key=lambda r: (r.delay.misses_deadline, r.effective, r.landed.total, -r.option.score))
    if not ranked:
        return Ranking(need_by, [], None, "No quotes to compare yet.")

    best = ranked[0]
    notes: list[str] = []
    if best.delay.misses_deadline:
        notes.append("Every supplier misses the need-by date; the least-bad option is shown.")
    reason = _explain(best, ranked, need_by)
    for r in ranked:
        if r.option.estimated_fields:
            notes.append(f"{r.option.name}: {', '.join(r.option.estimated_fields)} estimated from past orders.")
    return Ranking(need_by, ranked, best, reason, notes)


def _pos(name: str) -> str:
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def _explain(best: RankedOption, ranked: list[RankedOption], need_by: date) -> str:
    cheapest = min(ranked, key=lambda r: r.landed.total)
    name = best.option.name
    if cheapest is best:
        return f"{name} is the cheapest on landed cost and can arrive by {need_by:%d %b}."
    gap = best.landed.total - cheapest.landed.total
    if cheapest.delay.misses_deadline:
        late = -cheapest.delay.slack_days
        parts = [f"{cheapest.option.name} is cheapest on paper but arrives {late} day{'s' if late != 1 else ''} "
                 f"after the {need_by:%d %b} need-by date."]
        runner = next((r for r in ranked if r is not best and not r.delay.misses_deadline
                       and r.landed.total < best.landed.total), None)
        if runner:
            parts.append(f"{name} costs {inr(best.landed.total - runner.landed.total)} more than "
                         f"{runner.option.name}, but {_pos(runner.option.name)} delay risk is worth about "
                         f"{inr(runner.delay.expected_cost)} on this order.")
        else:
            parts.append(f"{name} is the best option that arrives in time.")
        return " ".join(parts)
    return (f"{name} costs {inr(gap)} more than {cheapest.option.name}, but "
            f"{_pos(cheapest.option.name)} delay risk is worth about {inr(cheapest.delay.expected_cost)} on this order.")
