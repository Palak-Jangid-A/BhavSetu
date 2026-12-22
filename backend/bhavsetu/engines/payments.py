"""Payments: what to pay, how, by when, and what a late payer owes.

Rules used (sources in docs/architecture.md):
- UPI: up to ₹1,00,000 per payment for ordinary business payments (NPCI).
- RTGS: ₹2,00,000 and above; NEFT has no minimum or maximum (RBI).
- MSMED Act 2006, Section 15: a buyer must pay a micro or small enterprise by the agreed day,
  which cannot be more than 45 days after acceptance; with no agreement, within 15 days.
- Section 16: a late buyer owes compound interest with monthly rests at three times the
  bank rate notified by RBI.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import date, timedelta

from .money import inr, r2

UPI_LIMIT = 100_000
RTGS_MIN = 200_000
MSME_MAX_DAYS = 45
MSME_DEFAULT_DAYS = 15


@dataclass(frozen=True)
class Payable:
    material: float
    gst: float
    freight: float
    loading: float
    deduction: float
    total: float

    def as_dict(self) -> dict:
        return {k: r2(v) for k, v in asdict(self).items()}

    def lines(self) -> list[tuple[str, float]]:
        out = [("Material", self.material), ("GST on material", self.gst)]
        if self.freight:
            out.append(("Freight", self.freight))
        if self.loading:
            out.append(("Loading", self.loading))
        if self.deduction:
            out.append(("Less: rejected or short material", -self.deduction))
        return out


def po_payable(quantity: float, rate: float, freight: float = 0.0, loading: float = 0.0, *,
               gst_rate: float = 0.18, gst_included: bool = False, deducted_qty: float = 0.0) -> Payable:
    """What the factory owes the supplier for a PO. `deducted_qty` is rejected or short material,
    in the same unit as `quantity`, which is not paid for."""
    if quantity <= 0 or rate < 0:
        raise ValueError("quantity must be positive and rate not negative")
    if not 0 <= deducted_qty <= quantity:
        raise ValueError("deducted quantity must be between 0 and the PO quantity")
    rate_ex = rate / (1 + gst_rate) if gst_included else rate
    material = quantity * rate_ex
    deduction = deducted_qty * rate_ex * (1 + gst_rate)
    gst = material * gst_rate
    total = material + gst + freight + loading - deduction
    return Payable(material, gst, freight, loading, deduction, total)


@dataclass(frozen=True)
class MethodChoice:
    method: str          # upi | neft | rtgs
    reason: str


def choose_method(amount: float, preferred: str | None = None, *, has_upi: bool = False,
                  has_bank: bool = False) -> MethodChoice:
    """Pick a payment rail the amount is allowed on, honouring the payee's preference where the rules allow."""
    preferred = (preferred or "").lower() or None
    if amount <= UPI_LIMIT and has_upi and (preferred in (None, "upi") or not has_bank):
        return MethodChoice("upi", f"{inr(amount)} is within the ₹1 lakh UPI limit, so it can go by UPI.")
    if not has_bank:
        if has_upi:
            return MethodChoice("upi", f"{inr(amount)} is above the ₹1 lakh UPI limit: ask for bank details, or "
                                       f"pay in parts of up to ₹1 lakh.")
        return MethodChoice("neft", "No payment details on file yet: ask the payee for bank details.")
    if preferred == "rtgs" and amount >= RTGS_MIN:
        return MethodChoice("rtgs", f"RTGS, as the payee asked ({inr(amount)} is above the ₹2 lakh RTGS minimum).")
    if preferred == "upi" and amount > UPI_LIMIT:
        return MethodChoice("neft", f"{inr(amount)} is above the ₹1 lakh UPI limit, so NEFT instead of UPI.")
    if preferred == "rtgs":
        return MethodChoice("neft", f"{inr(amount)} is below the ₹2 lakh RTGS minimum, so NEFT instead.")
    return MethodChoice("neft", "NEFT: no amount limit, credited the same day.")


def msme_due_date(accepted_on: date, agreed_days: int | None) -> date:
    """Section 15: agreed day, capped at 45 days; 15 days if nothing was agreed."""
    days = MSME_DEFAULT_DAYS if agreed_days is None else min(int(agreed_days), MSME_MAX_DAYS)
    return accepted_on + timedelta(days=days)


def msme_interest(principal: float, due: date, paid_on: date, bank_rate: float) -> float:
    """Section 16: compound interest with monthly rests at three times RBI's bank rate.
    A part month accrues simple interest for its days (30-day months)."""
    late = (paid_on - due).days
    if late <= 0 or principal <= 0:
        return 0.0
    monthly = 3 * bank_rate / 12
    months, days = divmod(late, 30)
    return principal * (1 + monthly) ** months * (1 + monthly * days / 30) - principal


def advance_split(total: float, advance_pct: float) -> tuple[float, float]:
    """Advance rounded up to the rupee; the balance is the rest."""
    if not 0 <= advance_pct <= 1:
        raise ValueError("advance must be between 0 and 100%")
    advance = float(-(-total * advance_pct // 1))
    return advance, total - advance


def upi_uri(vpa: str, name: str, amount: float, note: str) -> str:
    """The standard UPI deep link that any UPI app opens with the amount filled in."""
    from urllib.parse import quote

    return (f"upi://pay?pa={quote(vpa, safe='@.')}&pn={quote(name)}&am={amount:.2f}&cu=INR"
            f"&tn={quote(note[:50])}")
