"""Should-cost and Loss Guard for a job quote.

Cost build-up: material (with scrap) + machine + labour + outside processing
+ overhead % on those + packing and delivery + finance cost of the buyer's
payment days. Loss Guard blocks a quote below cost and warns below the minimum margin.
"""

from __future__ import annotations

from dataclasses import dataclass

from .money import inr, r2


@dataclass(frozen=True)
class JobSpec:
    quantity: int
    net_kg_per_piece: float
    scrap_pct: float
    material_rate_per_kg: float
    machine_hours: float
    machine_rate: float
    labour_hours: float
    labour_rate: float
    outside_per_piece: float = 0.0
    overhead_pct: float = 0.12
    packing_delivery: float = 0.0
    payment_days: int = 0
    cost_of_capital: float = 0.14
    min_margin: float = 0.08


@dataclass(frozen=True)
class CostBuildUp:
    material_kg: float
    material: float
    machine: float
    labour: float
    outside: float
    overhead: float
    packing_delivery: float
    finance: float
    total: float
    per_piece: float
    min_safe_price: float

    def lines(self) -> list[tuple[str, float]]:
        return [
            (f"Material {self.material_kg:.0f} kg incl. scrap", self.material),
            ("Machine time", self.machine),
            ("Labour", self.labour),
            ("Outside processing", self.outside),
            ("Overhead", self.overhead),
            ("Packing and delivery", self.packing_delivery),
            ("Finance cost of payment days", self.finance),
        ]

    def as_dict(self) -> dict:
        d = {k: r2(v) for k, v in self.__dict__.items()}
        d["lines"] = [{"label": label, "amount": r2(v)} for label, v in self.lines()]
        return d


def should_cost(job: JobSpec) -> CostBuildUp:
    if job.quantity <= 0:
        raise ValueError("quantity must be positive")
    material_kg = job.quantity * job.net_kg_per_piece * (1 + job.scrap_pct)
    material = material_kg * job.material_rate_per_kg
    machine = job.machine_hours * job.machine_rate
    labour = job.labour_hours * job.labour_rate
    outside = job.quantity * job.outside_per_piece
    overhead = job.overhead_pct * (material + machine + labour + outside)
    before_finance = material + machine + labour + outside + overhead + job.packing_delivery
    finance = before_finance * job.cost_of_capital * job.payment_days / 365
    total = before_finance + finance
    return CostBuildUp(
        material_kg=material_kg, material=material, machine=machine, labour=labour,
        outside=outside, overhead=overhead, packing_delivery=job.packing_delivery,
        finance=finance, total=total, per_piece=total / job.quantity,
        min_safe_price=total * (1 + job.min_margin) / job.quantity,
    )


@dataclass(frozen=True)
class LossGuardVerdict:
    status: str                  # "block" | "warn" | "ok"
    price_per_piece: float
    revenue: float
    profit: float
    margin: float
    min_safe_price: float
    message: str

    def as_dict(self) -> dict:
        return {
            "status": self.status, "price_per_piece": r2(self.price_per_piece),
            "revenue": r2(self.revenue), "profit": r2(self.profit), "margin": round(self.margin, 4),
            "min_safe_price": r2(self.min_safe_price), "message": self.message,
        }


def loss_guard(job: JobSpec, price_per_piece: float, cost: CostBuildUp | None = None) -> LossGuardVerdict:
    cost = cost or should_cost(job)
    revenue = price_per_piece * job.quantity
    profit = revenue - cost.total
    margin = profit / cost.total
    floor_price = f"{inr(cost.min_safe_price, 2)} per piece"
    if profit < 0:
        status = "block"
        message = (f"This quote loses {inr(-profit)}. Minimum safe price at "
                   f"{job.min_margin:.0%} margin: {floor_price}.")
    elif margin < job.min_margin:
        status = "warn"
        message = (f"Profit is only {inr(profit)} ({margin:.1%}), below your {job.min_margin:.0%} minimum. "
                   f"Safe price: {floor_price}.")
    else:
        status = "ok"
        message = f"Profit {inr(profit)} ({margin:.1%})."
    return LossGuardVerdict(status, price_per_piece, revenue, profit, margin, cost.min_safe_price, message)
