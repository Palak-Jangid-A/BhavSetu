"""Landed cost: what one supplier's quote really costs the unit.

Landed = q*p + freight + loading + (GST if input credit cannot be claimed)
         - value of credit days at the unit's cost of capital

`p` is the rate before GST. A rate quoted "GST included" is converted first.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict

from .money import r2


@dataclass(frozen=True)
class QuoteTerms:
    quantity: float              # in the pricing unit, e.g. tonnes
    rate: float                  # rupees per unit as quoted
    freight: float = 0.0
    loading: float = 0.0
    credit_days: int = 0
    gst_rate: float = 0.18
    gst_included: bool = False   # True if `rate` already contains GST
    itc_claimable: bool = True   # can the unit claim input tax credit?


@dataclass(frozen=True)
class LandedCost:
    rate_ex_gst: float
    material: float
    freight: float
    loading: float
    gst_cost: float
    credit_benefit: float
    total: float
    per_unit: float

    def as_dict(self) -> dict:
        return {k: r2(v) for k, v in asdict(self).items()}


def landed_cost(terms: QuoteTerms, cost_of_capital: float = 0.14) -> LandedCost:
    if terms.quantity <= 0:
        raise ValueError("quantity must be positive")
    if terms.rate < 0 or terms.freight < 0 or terms.loading < 0 or terms.credit_days < 0:
        raise ValueError("rate, freight, loading and credit days cannot be negative")

    rate_ex = terms.rate / (1 + terms.gst_rate) if terms.gst_included else terms.rate
    material = terms.quantity * rate_ex
    gst_cost = 0.0 if terms.itc_claimable else material * terms.gst_rate
    credit_benefit = material * cost_of_capital * terms.credit_days / 365
    total = material + terms.freight + terms.loading + gst_cost - credit_benefit
    return LandedCost(
        rate_ex_gst=rate_ex,
        material=material,
        freight=terms.freight,
        loading=terms.loading,
        gst_cost=gst_cost,
        credit_benefit=credit_benefit,
        total=total,
        per_unit=total / terms.quantity,
    )
