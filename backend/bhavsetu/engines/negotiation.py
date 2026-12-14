"""Negotiation policy: what the agent may ask for. The LLM only words the message.

Rules the agent cannot break:
- never ask above the owner's ceiling
- never invent a competing offer or reveal a rival's price (enforced in messaging)
- stop after max_rounds; walk away if still above the ceiling
"""

from __future__ import annotations

from dataclasses import dataclass
from math import floor


@dataclass(frozen=True)
class NegotiationPolicy:
    ceiling_rate: float          # never pay above this per unit
    target_rate: float           # happy to accept at or below this
    max_rounds: int = 3
    step_pct: float = 0.01       # size of each counter, as a share of the quoted rate
    round_to: int = 500          # counters are round numbers

    def __post_init__(self) -> None:
        if self.target_rate > self.ceiling_rate:
            raise ValueError("target rate cannot be above the ceiling")


@dataclass(frozen=True)
class CounterDecision:
    action: str                  # "accept" | "counter" | "walk"
    ask_rate: float | None
    reason: str


def next_counter(quoted_rate: float, round_no: int, policy: NegotiationPolicy) -> CounterDecision:
    if quoted_rate <= policy.target_rate:
        return CounterDecision("accept", quoted_rate, "At or below the owner's target rate.")
    if round_no >= policy.max_rounds:
        if quoted_rate <= policy.ceiling_rate:
            return CounterDecision("accept", quoted_rate, "Round limit reached; within the ceiling.")
        return CounterDecision("walk", None, "Round limit reached and still above the ceiling.")

    step = max(policy.round_to, floor(quoted_rate * policy.step_pct / policy.round_to) * policy.round_to)
    ask = max(policy.target_rate, min(policy.ceiling_rate, quoted_rate - step))
    assert_within_policy(ask, policy)
    return CounterDecision("counter", ask, f"Ask {ask:.0f} (quoted {quoted_rate:.0f}, step {step}).")


def assert_within_policy(ask_rate: float, policy: NegotiationPolicy) -> None:
    """Hard guardrail: raises if any code path tries to offer above the ceiling."""
    if ask_rate > policy.ceiling_rate:
        raise ValueError(f"ask {ask_rate} exceeds owner ceiling {policy.ceiling_rate}")
