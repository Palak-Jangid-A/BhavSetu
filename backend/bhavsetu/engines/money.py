"""Rupee formatting. Engines keep full precision; round only when showing a number."""

from __future__ import annotations


def inr(amount: float, decimals: int = 0) -> str:
    """Format a rupee amount with Indian digit grouping, e.g. 134500 -> '₹1,34,500'."""
    negative = amount < 0
    value = round(abs(amount), decimals)
    whole = int(value)
    fraction = ""
    if decimals:
        fraction = f"{value - whole:.{decimals}f}"[1:]
    digits = str(whole)
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups + [tail])
    return f"{'-' if negative else ''}₹{digits}{fraction}"


def r2(amount: float) -> float:
    """Round to paise for comparisons and JSON output."""
    return round(amount + 0.0, 2)
