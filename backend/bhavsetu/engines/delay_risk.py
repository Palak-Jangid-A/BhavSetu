"""Delay risk: will the material arrive before production must start, and what does a slip cost?

need_by   = customer date - production days - buffer days
slack s   = need_by - promised arrival (days)
delay     = -s + (1 - on_time) * slip            if s < 0  (late even when on time)
          = (1 - on_time) * max(0, slip - s)      if s >= 0
expected delay cost = delay days * cost of one day's delay
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .money import r2


def need_by_date(customer_date: date, production_days: int, buffer_days: int = 1) -> date:
    return customer_date - timedelta(days=production_days + buffer_days)


def expected_delay_days(slack_days: float, on_time: float, slip_days: float) -> float:
    if not 0 <= on_time <= 1:
        raise ValueError("on_time must be between 0 and 1")
    late_share = 1 - on_time
    if slack_days < 0:
        return -slack_days + late_share * slip_days
    return late_share * max(0.0, slip_days - slack_days)


@dataclass(frozen=True)
class DelayRisk:
    need_by: date
    promised: date
    slack_days: int
    misses_deadline: bool
    expected_days: float
    expected_cost: float

    def as_dict(self) -> dict:
        return {
            "need_by": self.need_by.isoformat(),
            "promised": self.promised.isoformat(),
            "slack_days": self.slack_days,
            "misses_deadline": self.misses_deadline,
            "expected_days": r2(self.expected_days),
            "expected_cost": r2(self.expected_cost),
        }


def assess_delay(promised: date, need_by: date, on_time: float, slip_days: float,
                 cost_per_day: float) -> DelayRisk:
    slack = (need_by - promised).days
    days = expected_delay_days(slack, on_time, slip_days)
    return DelayRisk(
        need_by=need_by,
        promised=promised,
        slack_days=slack,
        misses_deadline=slack < 0,
        expected_days=days,
        expected_cost=days * cost_per_day,
    )
