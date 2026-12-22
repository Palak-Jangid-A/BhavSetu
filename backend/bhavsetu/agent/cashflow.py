"""After the deal: the check at the gate, the supplier scorecard, paying the supplier and getting paid.

Mixed into Munim. The same rule holds as everywhere else: engines compute every rupee,
the owner taps before money moves, and anything unusual (new bank details, a late buyer)
is shown to the owner with the reason.

Purchase, after the goods arrive:
    received -> awaiting_inspection -> (scorecard updated) -> awaiting_payment -> closed (UTR recorded)

Sale, after the buyer accepts:
    advance request with a payment page -> advance received -> balance due 45 days after delivery
    -> reminder 3 days before -> overdue notice with MSMED Act interest -> balance received
"""

from __future__ import annotations

import re
import secrets
from datetime import date, datetime, timedelta

from ..engines import (
    advance_split, choose_method, inr, msme_due_date, msme_interest, po_payable, record_counter, record_delivery,
    record_price, record_rfq, score_supplier,
)
from .messages import render
from .models import Button, Contact, OutMessage, PurchaseCase, QuoteCase, RfqLine

METHOD = {"upi": "UPI", "neft": "NEFT", "rtgs": "RTGS"}
GST_RATE = 0.18

VPA_RE = re.compile(r"\b([a-z0-9][a-z0-9.\-_]{1,60}@[a-z][a-z0-9]{1,30})\b", re.I)
IFSC_RE = re.compile(r"\b([A-Z]{4}0[A-Z0-9]{6})\b")
ACCOUNT_RE = re.compile(r"(?:a/?c|acc(?:ount)?|account)\.?\s*(?:no\.?|number|#)?\s*[:\-]?\s*(\d[\d ]{7,20}\d)", re.I)
UTR_RE = re.compile(r"\b(?:utr|ref(?:erence)?(?:\s*no\.?)?|txn(?:\s*id)?|transaction\s*id)\b\s*[:#\-]?\s*([A-Z0-9]{10,22})",
                    re.I)
BARE_UTR_RE = re.compile(r"\b([A-Z]{4}[A-Z0-9]{8,18}|\d{12})\b")
PAID_WORDS = re.compile(r"\b(paid|transferred|sent|done|credited|pay kiya|kattide|kattidini|anuppiten)\b", re.I)
DOC_WORDS = re.compile(r"\b(invoice|bill|e-?way|test certificate|mtc|certificate)\b", re.I)


def _d(day: date) -> str:
    return f"{day.day} {day:%b}"


def mask_payee(payee: dict) -> str:
    """Bank and the last four digits only; never the full account number in a chat."""
    if payee.get("account"):
        bank = payee.get("bank") or payee.get("ifsc", "")[:4]
        return f"{bank} A/c ••{payee['account'][-4:]}".strip()
    if payee.get("upi"):
        return f"UPI {payee['upi']}"
    return "details not on file yet"


def parse_payee(text: str) -> dict | None:
    """Read payment details from a supplier's message. Returns None if there are none."""
    out: dict = {}
    vpa = VPA_RE.search(text)
    if vpa:
        out["upi"] = vpa.group(1).lower()
    ifsc = IFSC_RE.search(text.upper())
    account = ACCOUNT_RE.search(text)
    if account:
        out["account"] = re.sub(r"\D", "", account.group(1))
    elif ifsc:
        bare = re.search(r"\b(\d{9,18})\b", text)
        if bare:
            out["account"] = bare.group(1)
    if ifsc:
        out["ifsc"] = ifsc.group(1)
    bank = re.search(r"\b([A-Z][\w&]*(?:\s+[A-Z][\w&]*)?\s+Bank(?:,?\s+[A-Z][a-z]+)?)", text)
    if bank:
        out["bank"] = bank.group(1)
    low = text.lower()
    if re.search(r"\brtgs\b", low):
        out["preferred"] = "rtgs"
    elif re.search(r"\b(neft|bank transfer|imps)\b", low):
        out["preferred"] = "neft"
    elif re.search(r"\b(upi|gpay|google pay|phonepe|paytm|bhim)\b", low):
        out["preferred"] = "upi"
    if not ({"upi", "account"} & out.keys()) and "preferred" not in out:
        return None
    return out


def find_utr(text: str) -> str | None:
    m = UTR_RE.search(text)
    if m:
        return m.group(1).upper()
    if PAID_WORDS.search(text):
        m = BARE_UTR_RE.search(text.upper())
        if m:
            return m.group(1)
    return None


def _kg(text: str) -> float | None:
    t = text.lower().replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(kg|kgs|kilo)", t)
    if m:
        return float(m.group(1))
    m = re.search(r"(\d+(?:\.\d+)?)\s*(t|ton|tons|tonne)\b", t)
    if m:
        return float(m.group(1)) * 1000
    m = re.search(r"(\d+(?:\.\d+)?)", t)
    return float(m.group(1)) if m else None


def _tonnes(text: str) -> float | None:
    t = text.lower().replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(kg|kgs|kilo)", t)
    if m:
        return float(m.group(1)) / 1000
    m = re.search(r"(\d+(?:\.\d+)?)", t)
    return float(m.group(1)) if m else None


class CashflowMixin:
    # ================================================================ scorecard
    def scorecards(self) -> list[dict]:
        out = []
        for s in self.store.contacts("supplier"):
            card = score_supplier(s.id, s.profile).as_dict()
            card["name"] = s.name
            out.append(card)
        return sorted(out, key=lambda c: -c["score"])

    def supplier_score(self, supplier_id: str) -> float:
        c = self.store.contact(supplier_id)
        return score_supplier(supplier_id, c.profile).score if c else 0.0

    def _update_profile(self, supplier_id: str, fn, **kwargs) -> None:
        c = self.store.contact(supplier_id)
        if c:
            self.store.upsert_contact(c.model_copy(update={"profile": fn(c.profile, **kwargs)}))

    def _score_rfq(self, case: PurchaseCase, line: RfqLine, answered: bool) -> None:
        """Count each RFQ once per supplier per case toward their responsiveness."""
        if line.scored:
            return
        line.scored = True
        hours = None
        if answered and line.invited_at:
            hours = max(0.05, (self.clock.now() - line.invited_at).total_seconds() / 3600)
        self._update_profile(line.supplier_id, record_rfq, answered=answered, reply_hours=hours)

    def _score_prices(self, case: PurchaseCase) -> None:
        if self.store.kv_get(f"priced:{case.id}") or not case.ranking:
            return
        self.store.kv_set(f"priced:{case.id}", "1")
        rates = [o["rate"] for o in case.ranking["options"]]
        low = min(rates)
        for o in case.ranking["options"]:
            self._update_profile(o["supplier_id"], record_price, gap_pct=(o["rate"] - low) / low if low else 0.0)

    def _score_counter(self, supplier_id: str, accepted: bool) -> None:
        self._update_profile(supplier_id, record_counter, accepted=accepted)

    def _scorecard_text(self) -> str:
        lines = []
        for c in self.scorecards():
            weakest = next(p for p in c["parts"] if p["key"] == c["weakest"])
            lines.append(f"{c['name']}: {c['stars']}/5 · {c['band']}"
                         f"{' (few orders yet)' if c['provisional'] else ''} · weakest: {weakest['label'].lower()}"
                         f" ({weakest['evidence']})")
        return "Supplier ratings, from your own records:\n" + "\n".join(lines)

    # ================================================================ payment terms with the supplier
    def _ask_payment_terms(self, case: PurchaseCase, line: RfqLine, sup: Contact) -> None:
        po = case.po
        if po.payment:
            return
        q = line.quote
        payable = po_payable(po.quantity, po.rate, q.freight, q.loading, gst_included=q.gst_included)
        when, when_en = (render("when_credit", sup.lang, days=q.credit_days) if q.credit_days
                         else render("when_delivery", sup.lang))
        po.payment = {"status": "asked", "terms_days": q.credit_days, "expected": round(payable.total, 2),
                      "token": secrets.token_urlsafe(9)}
        line.pending = {"type": "payment_details"}
        self.trace("Kharid", f"payment terms · {sup.name}",
                   f"{inr(payable.total)} incl. GST, {when_en}; asked how they want to be paid", "tool", case.id)
        self.send(sup.id, "payment_ask", {"name": sup.name, "po": po.number, "amount": inr(payable.total),
                                          "when": when}, case_id=case.id, extra_en=None)

    def _on_payee(self, case: PurchaseCase, line: RfqLine, sup: Contact, details: dict) -> None:
        po = case.po
        on_file = dict(sup.profile.get("payee") or {})
        changed = bool(on_file.get("account") and details.get("account")
                       and (details["account"] != on_file["account"]
                            or (details.get("ifsc") and details["ifsc"] != on_file.get("ifsc"))))
        payee = {**on_file, **{k: v for k, v in details.items() if k != "preferred"}}
        payee.setdefault("name", sup.name)
        if changed:
            payee["verified"] = False
        elif not on_file.get("account") and not on_file.get("upi"):
            payee["verified"] = False                       # first time we see this payee: confirm once
        po.payment = {**(po.payment or {}), "status": "agreed", "payee": payee,
                      "preferred": details.get("preferred"), "bank_changed": changed,
                      "old_payee": on_file if changed else None}
        line.pending = None
        choice = choose_method(po.payment.get("expected", 0), details.get("preferred"),
                               has_upi=bool(payee.get("upi")), has_bank=bool(payee.get("account")))
        po.payment["method"] = choice.method
        self.trace("Kharid", f"payment details · {sup.name}",
                   f"{METHOD[choice.method]} to {mask_payee(payee)} · {choice.reason}", "tool", case.id)
        if changed:
            self.trace("Guard", "bank details changed",
                       f"{sup.name}: {mask_payee(on_file)} → {mask_payee(payee)}; payment held until the owner "
                       "confirms by phone", "guard", case.id)
            self.send(self.owner().id, "payment_hold_bank",
                      {"name": sup.name, "new": mask_payee(payee), "old": mask_payee(on_file)},
                      case_id=case.id, kind="buttons",
                      buttons=[Button(id=f"bank_ok:{case.id}", title="Verified by phone"),
                               Button(id=f"bank_old:{case.id}", title="Use old details")],
                      payload={"type": "payment_hold_bank"})
            return
        if not on_file.get("account") and not on_file.get("upi"):
            self._update_profile(sup.id, lambda p: {**p, "payee": payee})     # first payee on file, not yet verified
        self.send(sup.id, "payment_noted", {"name": sup.name, "method": METHOD[choice.method],
                                            "payee": mask_payee(payee)}, case_id=case.id)

    def _bank_decision(self, case: PurchaseCase, owner: Contact, verified: bool) -> None:
        pay = (case.po.payment or {}) if case.po else {}
        if not pay.get("bank_changed"):
            return
        sup = self.store.contact(case.po.supplier_id)
        if verified:
            pay["payee"]["verified"] = True
            self._update_profile(sup.id, lambda p: {**p, "payee": pay["payee"]})
            self.trace("Guard", "new bank details confirmed", f"owner verified {sup.name} by phone", "approval", case.id)
            self._reply_plain(owner, f"OK. {sup.name}'s new account {mask_payee(pay['payee'])} is now on file.", case.id)
        else:
            pay["payee"] = pay.get("old_payee") or pay["payee"]
            self.trace("Guard", "kept old bank details", f"{sup.name} will be paid to {mask_payee(pay['payee'])}",
                       "approval", case.id)
            self._reply_plain(owner, f"OK. {sup.name} will be paid to the account on file, "
                                     f"{mask_payee(pay['payee'])}.", case.id)
        pay["bank_changed"] = False
        pay["bank_resolved"] = "verified" if verified else "kept_old"
        if pay.get("status") == "held":
            pay["status"] = "agreed"
            self.save(case)
            self._payment_due(case)
            return
        self.save(case)

    # ================================================================ the check at the gate
    def _start_inspection(self, case: PurchaseCase, owner: Contact) -> None:
        po = case.po
        po.dispatch_status = "received"
        po.delivered_on = po.delivered_on or self.clock.today()
        case.state = "awaiting_inspection"
        sup = self.store.contact(po.supplier_id)
        self.trace("Munim", "goods received", f"asking the owner to check {case.material_label} at the gate",
                   "approval", case.id)
        self.save(case)
        self.send(owner.id, "inspect", {"material": case.material_label, "name": sup.name, "qty": f"{po.quantity:g}"},
                  case_id=case.id, kind="buttons",
                  buttons=[Button(id=f"qc_ok:{case.id}", title="All good"),
                           Button(id=f"qc_reject:{case.id}", title="Some rejected"),
                           Button(id=f"qc_short:{case.id}", title="Short quantity")])

    def _ask_owner(self, owner: Contact, kind: str, case_id: str, template: str) -> None:
        self.store.kv_set("owner_pending", f"{kind}|{case_id}")
        self.send(owner.id, template, {}, case_id=case_id)

    def _owner_pending_reply(self, owner: Contact, text: str) -> bool:
        pending = self.store.kv_get("owner_pending")
        if not pending:
            return False
        kind, case_id = pending.split("|", 1)
        case = self.store.load_case(case_id)
        if not isinstance(case, PurchaseCase) or case.state != "awaiting_inspection":
            self.store.kv_set("owner_pending", None)
            return False
        if kind == "qc_reject":
            kg = _kg(text)
            if kg is None:
                self.send(owner.id, "ask_reject_kg", {}, case_id=case.id)
                return True
            kg = min(kg, case.po.quantity * 1000)
            reason = re.sub(r"^[\s\d.,]*(kg|kgs|kilo|t|ton|tons)?\s*[,:\-]?\s*", "", text.strip(), flags=re.I) or "quality"
            self.store.kv_set("owner_pending", None)
            self._finish_inspection(case, owner, received_t=case.po.quantity, rejected_kg=kg, reason=reason[:60])
            return True
        if kind == "qc_short":
            got = _tonnes(text)
            if got is None or got <= 0:
                self.send(owner.id, "ask_short_qty", {}, case_id=case.id)
                return True
            self.store.kv_set("owner_pending", None)
            self._finish_inspection(case, owner, received_t=min(got, case.po.quantity), rejected_kg=0, reason=None)
            return True
        return False

    def _finish_inspection(self, case: PurchaseCase, owner: Contact, *, received_t: float, rejected_kg: float,
                           reason: str | None) -> None:
        po = case.po
        sup = self.store.contact(po.supplier_id)
        delivered = po.delivered_on or self.clock.today()
        late_days = max(0, (delivered - po.promised).days)
        before = score_supplier(sup.id, sup.profile)
        short_t = round(po.quantity - received_t, 3)
        self._update_profile(sup.id, record_delivery, on_time=late_days == 0, late_days=late_days,
                             received_t=received_t, rejected_kg=rejected_kg, short=short_t > 0.0005,
                             docs_ok=po.docs_ok)
        after = score_supplier(sup.id, self.store.contact(sup.id).profile)
        po.inspection = {"received_t": received_t, "rejected_kg": rejected_kg, "short_t": short_t,
                         "reason": reason, "docs_ok": po.docs_ok, "late_days": late_days,
                         "checked_on": self.clock.today().isoformat()}
        q = case.lines[sup.id].quote
        rate_ex = q.rate / (1 + GST_RATE) if q.gst_included else q.rate
        if rejected_kg:
            amount = rejected_kg / 1000 * rate_ex * (1 + GST_RATE)
            self.send(sup.id, "rejection_note", {"name": sup.name, "po": po.number, "kg": f"{rejected_kg:g}",
                                                 "reason": reason or "quality", "amount": inr(amount)},
                      case_id=case.id)
        if short_t > 0.0005:
            amount = short_t * rate_ex * (1 + GST_RATE)
            self.send(sup.id, "short_note", {"name": sup.name, "po": po.number, "got": f"{received_t:g}",
                                             "qty": f"{po.quantity:g}", "amount": inr(amount)}, case_id=case.id)
        why = [f"{'on time' if late_days == 0 else f'{late_days} days late'}",
               f"{rejected_kg:g} kg rejected" if rejected_kg else "nothing rejected",
               f"{short_t:g} t short" if short_t > 0.0005 else "full quantity",
               "papers complete" if po.docs_ok else "papers missing"]
        self.trace("Engines", f"scorecard · {sup.name}",
                   f"{before.score:.1f} → {after.score:.1f} / 100 ({after.band}) · " + ", ".join(why), "engine",
                   case.id, data={"before": before.as_dict(), "after": after.as_dict()})
        self.send(owner.id, "score_update", {"name": sup.name, "before": f"{before.score:.1f}",
                                             "after": f"{after.score:.1f}", "stars": f"{after.stars:.1f}",
                                             "band": after.band, "why": "This delivery: " + ", ".join(why) + "."},
                  case_id=case.id)
        self._payment_due(case)

    # ================================================================ paying the supplier
    def _payment_due(self, case: PurchaseCase) -> None:
        po = case.po
        sup = self.store.contact(po.supplier_id)
        q = case.lines[sup.id].quote
        insp = po.inspection or {}
        deducted = insp.get("short_t", 0) + insp.get("rejected_kg", 0) / 1000
        payable = po_payable(po.quantity, po.rate, q.freight, q.loading, gst_included=q.gst_included,
                             deducted_qty=min(po.quantity, max(0.0, deducted)))
        pay = dict(po.payment or {"token": secrets.token_urlsafe(9)})
        payee = pay.get("payee") or dict(sup.profile.get("payee") or {"name": sup.name})
        choice = choose_method(payable.total, pay.get("preferred"), has_upi=bool(payee.get("upi")),
                               has_bank=bool(payee.get("account")))
        due = (po.delivered_on or self.clock.today()) + timedelta(days=q.credit_days)
        pay.update({"amount": round(payable.total, 2), "lines": [[k, round(v, 2)] for k, v in payable.lines()],
                    "due": due.isoformat(), "method": choice.method, "method_reason": choice.reason,
                    "payee": payee, "terms_days": q.credit_days})
        pay.setdefault("token", secrets.token_urlsafe(9))
        case.state = "awaiting_payment"
        owner = self.owner()
        if pay.get("bank_changed"):
            pay["status"] = "held"
            po.payment = pay
            self.save(case)
            self.trace("Guard", "payment held", f"{sup.name}'s bank details changed and are not yet confirmed",
                       "guard", case.id)
            self._reply_plain(owner, f"Payment of {inr(payable.total)} to {sup.name} is on hold until you confirm "
                                     "their new bank details (tap a button on my earlier message).", case.id)
            return
        pay["status"] = "awaiting_approval"
        po.payment = pay
        self.save(case)
        verified = "matches your records" if payee.get("verified", True) else "new payee, check once"
        self.trace("Engines", "payment due", f"{inr(payable.total)} by {METHOD[choice.method]} on {_d(due)} · "
                   f"{choice.reason}", "engine", case.id, data=payable.as_dict())
        extra = "\n".join(f"{k}: {inr(v)}" for k, v in payable.lines()) + f"\n{choice.reason}"
        self.send(owner.id, "payment_approval",
                  {"name": sup.name, "amount": inr(payable.total), "po": po.number, "due": _d(due),
                   "method": METHOD[choice.method], "payee": f"{mask_payee(payee)} ({verified})"},
                  case_id=case.id, kind="buttons", extra=extra,
                  buttons=[Button(id=f"pay_ok:{case.id}", title="Approve payment"),
                           Button(id=f"pay_hold:{case.id}", title="Not yet")])

    def _approve_payment(self, case: PurchaseCase, owner: Contact) -> None:
        pay = (case.po.payment or {}) if case.po else {}
        if case.state != "awaiting_payment" or pay.get("status") not in ("awaiting_approval", "on_hold"):
            self._reply_plain(owner, f"No payment is waiting for approval on {case.id}.", case.id)
            return
        sup = self.store.contact(case.po.supplier_id)
        pay["status"] = "approved"
        pay["approved_at"] = self.clock.now().isoformat(timespec="seconds")
        self.save(case)
        self.trace("Munim", "owner approved payment", f"{inr(pay['amount'])} to {sup.name}; payment sheet sent",
                   "approval", case.id)
        url = f"/pay/{pay['token']}"
        self.send(owner.id, "payment_link", {"name": sup.name, "amount": inr(pay["amount"]),
                                             "method": METHOD[pay["method"]]},
                  case_id=case.id, payload={"link_url": url, "link_label": "Open the payment sheet"})

    def _hold_payment(self, case: PurchaseCase, owner: Contact) -> None:
        pay = case.po.payment or {}
        pay["status"] = "on_hold"
        self.save(case)
        self.router.send(OutMessage(contact_id=owner.id, text="OK, not paying yet. Tap when you are ready.",
                                    kind="buttons", case_id=case.id, payload={"type": "plain"},
                                    buttons=[Button(id=f"pay_ok:{case.id}", title="Approve payment")]), owner)

    def record_supplier_payment(self, case: PurchaseCase, utr: str, by: str = "owner") -> bool:
        pay = (case.po.payment or {}) if case.po else {}
        if case.state != "awaiting_payment" or pay.get("status") == "paid" or pay.get("status") == "held":
            return False
        sup = self.store.contact(case.po.supplier_id)
        pay.update({"status": "paid", "utr": utr, "paid_on": self.clock.today().isoformat(), "recorded_by": by})
        case.state = "closed"
        if pay.get("payee") and not pay.get("bank_changed"):
            paid_to = {**pay["payee"], "verified": True}
            self._update_profile(sup.id, lambda p: {**p, "payee": paid_to})
        self.save(case)
        self.trace("Munim", "payment recorded", f"{inr(pay['amount'])} to {sup.name}, UTR {utr} ({by})", "approval",
                   case.id)
        self.send(sup.id, "remittance", {"po": case.po.number, "amount": inr(pay["amount"]),
                                         "method": METHOD[pay["method"]], "utr": utr, "name": sup.name},
                  case_id=case.id)
        self.send(self.owner().id, "payment_done", {"amount": inr(pay["amount"]), "name": sup.name, "utr": utr,
                                                    "po": case.po.number}, case_id=case.id)
        return True

    def _owner_utr(self, owner: Contact, text: str) -> bool:
        utr = find_utr(text)
        if not utr:
            return False
        for case in self.store.cases(kind="purchase", open_only=True):
            if case.state == "awaiting_payment" and (case.po.payment or {}).get("status") in (
                    "approved", "awaiting_approval", "on_hold"):
                return self.record_supplier_payment(case, utr, by="owner chat")
        self._reply_plain(owner, "I don't have a payment waiting for a UTR right now.")
        return True

    # ================================================================ getting paid by the buyer
    def _quote_payment_terms(self) -> str:
        pol = self.policy()
        return (f"Payment: {pol['advance_pct']:.0%} advance with your PO, balance within "
                f"{min(int(pol['buyer_credit_days']), 45)} days of delivery (MSMED Act, Section 15).")

    def _open_receivable(self, case: QuoteCase) -> None:
        pol = self.policy()
        buyer = self.store.contact(case.buyer_id)
        company = buyer.profile.get("company", buyer.name)
        total = case.price * case.pieces * (1 + GST_RATE)
        advance, balance = advance_split(total, float(pol["advance_pct"]))
        due = msme_due_date(case.delivery_date, int(pol["buyer_credit_days"]))
        n = self.store.next_number("invoice")
        case.receivable = {
            "total": round(total, 2), "advance": advance, "balance": round(balance, 2), "pct": pol["advance_pct"],
            "pi": f"BS-PI-{n:04d}", "invoice": f"BS-INV-{n:04d}", "delivery": case.delivery_date.isoformat(),
            "balance_due": due.isoformat(), "advance_status": "requested", "balance_status": "open",
            "tokens": {"advance": secrets.token_urlsafe(9), "balance": secrets.token_urlsafe(9)},
            "reminders": [], "interest": 0.0, "received": 0.0,
        }
        self.save(case)
        r = case.receivable
        url = f"/pay/{r['tokens']['advance']}"
        self.trace("Engines", "receivable", f"{inr(total)} incl. GST · advance {inr(advance)} now · balance "
                   f"{inr(balance)} due {_d(due)} (45 days after delivery, MSMED Act s.15)", "engine", case.id)
        text = (f"Thank you for your order. Proforma invoice {r['pi']}: {pol['advance_pct']:.0%} advance of "
                f"{inr(advance)} on {inr(total)} (incl. GST). Pay by UPI or bank transfer on the payment page.")
        self.router.send(OutMessage(contact_id=buyer.id, text=text, case_id=case.id,
                                    payload={"type": "advance_request", "link_url": url,
                                             "link_label": "Open the payment page"}), buyer)
        self.send(self.owner().id, "won_advance",
                  {"buyer": company, "price": inr(case.price), "pct": f"{pol['advance_pct']:.0%}", "advance": inr(advance),
                   "balance": inr(balance), "due": _d(due)}, case_id=case.id)

    def record_buyer_payment(self, case: QuoteCase, utr: str, by: str = "buyer") -> bool:
        r = case.receivable
        if not r:
            return False
        buyer = self.store.contact(case.buyer_id)
        company = buyer.profile.get("company", buyer.name)
        today = self.clock.today()
        if r["advance_status"] != "received":
            r.update({"advance_status": "received", "advance_utr": utr, "advance_on": today.isoformat()})
            amount, what = r["advance"], f"{r['pct']:.0%} advance on {r['pi']}"
        elif r["balance_status"] != "received":
            due = date.fromisoformat(r["balance_due"])
            interest = msme_interest(r["balance"], due, today, float(self.policy()["rbi_bank_rate"]))
            r.update({"balance_status": "received", "balance_utr": utr, "balance_on": today.isoformat(),
                      "interest": round(interest, 2)})
            amount, what = r["balance"], f"balance on {r['invoice']}"
            if interest > 0:
                what += f"; {(today - due).days} days late, MSMED Act interest due {inr(interest)}"
        else:
            return False
        r["received"] = round(r.get("received", 0) + amount, 2)
        self.save(case)
        self.trace("Lagat", "money in", f"{inr(amount)} from {company} · {what} · UTR {utr} ({by})", "info", case.id)
        self.router.send(OutMessage(contact_id=buyer.id, text=f"Received {inr(amount)}, UTR {utr}. Thank you.",
                                    case_id=case.id, payload={"type": "payment_thanks"}), buyer)
        self.send(self.owner().id, "money_in", {"amount": inr(amount), "buyer": company, "what": what, "utr": utr},
                  case_id=case.id)
        return True

    def _receivable_watch(self, case: QuoteCase, now: datetime) -> bool:
        r = case.receivable
        if not r or r["balance_status"] == "received":
            return False
        today = now.date()
        due = date.fromisoformat(r["balance_due"])
        buyer = self.store.contact(case.buyer_id)
        company = buyer.profile.get("company", buyer.name)
        url = f"/pay/{r['tokens']['balance']}"
        changed = False
        if "pre" not in r["reminders"] and today >= due - timedelta(days=3):
            r["reminders"].append("pre")
            changed = True
            self.trace("Lagat", f"reminder · {company}", f"balance {inr(r['balance'])} due {_d(due)}", "recovery",
                       case.id)
            self.router.send(OutMessage(
                contact_id=buyer.id, case_id=case.id,
                text=f"Reminder: invoice {r['invoice']} for {inr(r['balance'])} is due on {_d(due)}. "
                     "You can pay on the payment page.",
                payload={"type": "balance_reminder", "link_url": url, "link_label": "Open the payment page"}), buyer)
        if "overdue" not in r["reminders"] and today >= due + timedelta(days=7):
            r["reminders"].append("overdue")
            changed = True
            days = (today - due).days
            interest = msme_interest(r["balance"], due, today, float(self.policy()["rbi_bank_rate"]))
            r["interest"] = round(interest, 2)
            rate = 3 * float(self.policy()["rbi_bank_rate"])
            self.trace("Engines", "MSMED Act interest",
                       f"{inr(r['balance'])} × {rate:.2%} a year, compounded monthly, for {days} days = {inr(interest)}",
                       "engine", case.id)
            self.router.send(OutMessage(
                contact_id=buyer.id, case_id=case.id,
                text=(f"Invoice {r['invoice']} for {inr(r['balance'])} was due on {_d(due)}, {days} days ago. Under "
                      f"Section 16 of the MSMED Act, interest of {inr(interest)} has accrued so far. Please pay on "
                      "the payment page."),
                payload={"type": "overdue_notice", "link_url": url, "link_label": "Open the payment page"}), buyer)
            self.send(self.owner().id, "overdue_owner", {"buyer": company, "days": days, "amount": inr(r["balance"]),
                                                         "interest": inr(interest)}, case_id=case.id)
        if changed:
            self.save(case)
        return changed

    def receivable_moments(self) -> list[datetime]:
        out = []
        for case in self.store.cases(kind="quote"):
            r = case.receivable
            if not r or r["balance_status"] == "received":
                continue
            due = date.fromisoformat(r["balance_due"])
            if "pre" not in r["reminders"]:
                out.append(datetime.combine(due - timedelta(days=3), datetime.min.time()) + timedelta(hours=10))
            elif "overdue" not in r["reminders"]:
                out.append(datetime.combine(due + timedelta(days=7), datetime.min.time()) + timedelta(hours=10))
        return out

    # ================================================================ payment pages
    def find_payment(self, token: str) -> dict | None:
        """Everything the payment page needs, looked up by its unguessable token."""
        owner = self.owner()
        for case in self.store.cases():
            if isinstance(case, PurchaseCase) and case.po and (case.po.payment or {}).get("token") == token:
                pay = case.po.payment
                if "amount" not in pay:
                    return None
                sup = self.store.contact(case.po.supplier_id)
                return {"kind": "supplier", "case": case, "title": f"Pay {sup.name}", "amount": pay["amount"],
                        "payer": owner.profile.get("unit"), "payee": pay["payee"], "method": pay["method"],
                        "reason": pay.get("method_reason", ""), "ref": case.po.number, "lines": pay.get("lines", []),
                        "due": pay.get("due"), "status": "paid" if pay.get("status") == "paid" else pay.get("status"),
                        "utr": pay.get("utr"), "approved": pay.get("status") in ("approved", "paid")}
            if isinstance(case, QuoteCase) and case.receivable:
                r = case.receivable
                for part in ("advance", "balance"):
                    if r["tokens"][part] != token:
                        continue
                    amount = r[part]
                    payee = dict(owner.profile.get("payee") or {})
                    choice = choose_method(amount, "upi", has_upi=bool(payee.get("upi")),
                                           has_bank=bool(payee.get("account")))
                    buyer = self.store.contact(case.buyer_id)
                    ref = r["pi"] if part == "advance" else r["invoice"]
                    status = r[f"{part}_status"]
                    return {"kind": part, "case": case, "title": f"Pay {payee.get('name', owner.profile.get('unit'))}",
                            "amount": amount, "payer": buyer.profile.get("company", buyer.name), "payee": payee,
                            "method": choice.method, "reason": choice.reason, "ref": ref,
                            "lines": [[f"{r['pct']:.0%} advance on {inr(r['total'])}" if part == "advance"
                                       else f"Balance on {inr(r['total'])}", amount]],
                            "due": None if part == "advance" else r["balance_due"],
                            "status": "paid" if status == "received" else status,
                            "utr": r.get(f"{part}_utr"), "approved": True,
                            "interest": r.get("interest") if part == "balance" else 0}
        return None

    def mark_paid_by_token(self, token: str, utr: str) -> bool:
        with self.lock:
            info = self.find_payment(token)
            if not info or info["status"] == "paid":
                return False
            case = info["case"]
            if info["kind"] == "supplier":
                if not info["approved"]:
                    return False
                return self.record_supplier_payment(case, utr, by="payment page")
            r = case.receivable
            if info["kind"] == "balance" and r["advance_status"] != "received":
                r["advance_status"] = "received"            # a balance paid first also settles the advance order
            return self.record_buyer_payment(case, utr, by="payment page")

    # ================================================================ the value BhavSetu added
    def value_summary(self) -> dict:
        negotiated = loss_avoided = held = interest = collected = paid_out = 0.0
        for case in self.store.cases():
            if isinstance(case, PurchaseCase) and case.po:
                negotiated += case.saved_vs_first_quote
                pay = case.po.payment or {}
                if pay.get("bank_resolved") == "kept_old" or pay.get("status") == "held":
                    held += pay.get("amount") or pay.get("expected") or 0
                if pay.get("status") == "paid":
                    paid_out += pay.get("amount", 0)
            elif isinstance(case, QuoteCase):
                if case.state in ("sent", "won"):
                    loss_avoided += case.loss_avoided
                if case.receivable:
                    interest += case.receivable.get("interest", 0)
                    collected += case.receivable.get("received", 0)
        return {"negotiated": round(negotiated, 2), "loss_avoided": round(loss_avoided, 2),
                "fraud_held": round(held, 2), "interest": round(interest, 2), "collected": round(collected, 2),
                "paid_out": round(paid_out, 2)}
