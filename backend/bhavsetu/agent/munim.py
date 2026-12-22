"""Munim: the orchestrator.

Receives every inbound message, works out which case and step it belongs to,
runs the Kharid (buying) and Lagat (quoting) flows, enforces the owner's
limits, and checkpoints each case after every step. tick() handles time:
reminders, giving up on silent suppliers, dispatch watch and simulated replies.
"""

from __future__ import annotations

import math
import re
import threading
from datetime import date, datetime, timedelta

from ..engines import (
    JobSpec, NegotiationPolicy, QuoteTerms, SupplierOption, assert_within_policy, inr, loss_guard,
    need_by_date, next_counter, rank_options, should_cost,
)
from .cashflow import CashflowMixin, find_utr, parse_payee
from .clock import Clock
from .config import Settings
from .llm import ResilientLLM
from .messages import render
from .models import (
    Button, Contact, OutMessage, OwnerIntent, PurchaseCase, PurchaseOrder, Quote, QuoteCase, RfqLine,
    SupplierReply, TraceEvent,
)
from .nlp import YES, material_label, normalize
from .personas import PersonaEngine
from .router import Router
from .seed import MATERIALS, OWNER_POLICY, ROUTINGS, supplier_reliability
from .speech import SarvamSTT
from .store import Store

OPEN_PURCHASE = ("collecting", "negotiating", "awaiting_approval", "awaiting_dispatch", "awaiting_inspection",
                 "awaiting_payment")
OPEN_QUOTE = ("awaiting_approval", "blocked", "sent")


def _d(day: date) -> str:
    return f"{day.day} {day:%b}"


def _qty(q: float) -> str:
    return f"{q:g}"


class Munim(CashflowMixin):
    def __init__(self, store: Store, llm: ResilientLLM, router: Router, clock: Clock, settings: Settings,
                 personas: PersonaEngine, stt: SarvamSTT | None = None):
        self.store, self.llm, self.router, self.clock = store, llm, router, clock
        self.settings, self.personas, self.stt = settings, personas, stt
        self.lock = threading.RLock()

    # ================================================================ helpers
    def trace(self, agent: str, action: str, detail: str, kind: str = "info", case_id: str | None = None,
              data: dict | None = None) -> None:
        self.store.add_trace(TraceEvent(ts=self.clock.now(), case_id=case_id, agent=agent, action=action,
                                        detail=detail, kind=kind, data=data or {}))

    def owner(self) -> Contact:
        owner = self.store.contacts("owner")
        if not owner:
            raise RuntimeError("no owner configured; run a demo reset")
        return owner[0]

    def policy(self) -> dict:
        return {**OWNER_POLICY, **self.owner().profile.get("policy", {})}

    def save(self, case: PurchaseCase | QuoteCase) -> None:
        version = self.store.save_case(case, self.clock.now())
        self.trace("Munim", "checkpoint", f"{case.id} v{version} · {case.state}", "info", case.id)

    def send(self, contact_id: str, intent: str, facts: dict, *, case_id: str | None, kind: str = "text",
             buttons: list[Button] | None = None, payload: dict | None = None, extra: str = "",
             extra_en: str | None = None, sep: str = "\n\n") -> None:
        contact = self.store.contact(contact_id)
        text, en = render(intent, contact.lang, **facts)
        if extra:
            text = f"{text}{sep}{extra}"
            en = f"{en}{sep}{extra_en if extra_en is not None else extra}"
        if contact.role == "supplier" and contact.lang != "en":
            text = self.llm.rewrite(text, contact.lang, "raw-material supplier", case_id=case_id)
        msg = OutMessage(contact_id=contact_id, text=text, en=en if en != text else None, kind=kind,
                         buttons=buttons or [],
                         payload={"type": intent, "facts": {k: str(v) for k, v in facts.items()}, **(payload or {})},
                         case_id=case_id)
        self.router.send(msg, contact)
        self.trace("Channel", f"{intent} → {contact.name}", (en or text).split("\n")[0][:140], "message", case_id)

    # ================================================================ inbound
    def inbound(self, contact_id: str, text: str = "", kind: str = "text", media: dict | None = None,
                button_id: str | None = None) -> None:
        with self.lock:
            contact = self.store.contact(contact_id)
            if not contact:
                self.trace("Munim", "unknown sender", contact_id, "info")
                return
            media = media or {}
            shown = text or media.get("transcript") or media.get("caption") or ""
            gloss = media.get("en")
            self.store.add_message(self.clock.now(), contact_id, "in", kind if kind != "button" else "text",
                                   shown, en=gloss if gloss and gloss != shown else None,
                                   payload={k: v for k, v in media.items() if k != "bytes"}, case_id=None)
            understood, confidence = self._understand(contact, text, kind, media)
            if understood is None and not button_id:
                return
            if contact.role == "owner":
                self._on_owner(contact, understood or "", button_id)
            elif contact.role == "supplier":
                self._on_supplier(contact, understood or "", kind, confidence)
            else:
                self._on_buyer(contact, understood or "")

    def _understand(self, contact: Contact, text: str, kind: str, media: dict) -> tuple[str | None, float]:
        if kind == "voice":
            if media.get("transcript"):
                self.trace("Speech", f"transcribe · {contact.name}",
                           f"{media.get('lang', contact.lang)} voice note → “{media['transcript'][:90]}”", "tool")
                return media["transcript"], 0.93
            if media.get("bytes") and self.stt:
                try:
                    transcript, lang = self.stt.transcribe(media["bytes"], media.get("filename", "voice.ogg"),
                                                           media.get("mime", "audio/ogg"), contact.lang)
                    self.trace("Speech", f"Sarvam Saaras · {contact.name}", f"{lang} → “{transcript[:90]}”", "tool")
                    return transcript, 0.9
                except Exception as exc:  # noqa: BLE001
                    self.trace("Speech", "transcription failed", str(exc)[:160], "recovery")
            self._reply_plain(contact, "Sorry, I could not hear that voice note. Please type it, or send a "
                                       "shorter one (under 30 seconds).")
            return None, 0.0
        if kind == "image":
            try:
                reading, conf = self.llm.read_image({**media, "lang": media.get("lang", contact.lang)})
                self.trace("Vision", f"read photo · {contact.name}", f"“{reading[:90]}” · confidence {conf:.2f}",
                           "tool", data={"confidence": conf})
                return (f"{text} {reading}".strip()), conf
            except Exception as exc:  # noqa: BLE001
                self.trace("Vision", "could not read photo", str(exc)[:160], "recovery")
                self._reply_plain(contact, "Thank you. I could not read the photo; please type the rate and delivery date.")
                return None, 0.0
        return text, 1.0

    def _reply_plain(self, contact: Contact, text: str, case_id: str | None = None) -> None:
        self.router.send(OutMessage(contact_id=contact.id, text=text, case_id=case_id,
                                    payload={"type": "plain"}), contact)

    # ================================================================ owner
    def _on_owner(self, owner: Contact, text: str, button_id: str | None) -> None:
        if button_id:
            self._owner_button(owner, button_id)
            return
        if self._owner_pending_reply(owner, text):
            return
        if find_utr(text) and self._owner_utr(owner, text):
            return
        if re.search(r"\b(scorecards?|ratings?|rating card|supplier scores?)\b", normalize(text)):
            self._reply_plain(owner, self._scorecard_text())
            return
        today = self.clock.today()
        orders = owner.profile.get("orders", [])
        buyers = [b.profile.get("company", b.name) for b in self.store.contacts("buyer")]
        intent = self.llm.parse_owner(text, today, orders, buyers)
        self.trace("Munim", "understand owner", self._intent_text(intent), "llm",
                   data=intent.model_dump(mode="json", exclude_none=True))

        handlers = {
            "purchase": self.kharid_start, "enquiry": self.lagat_start, "approve": self._owner_approve,
            "reject": self._owner_reject, "change": self._owner_change, "price": self.lagat_set_price,
            "override": self.lagat_override, "stop": self._stop, "resume": self._resume,
            "received": self._owner_received, "status": self._status,
        }
        handler = handlers.get(intent.intent)
        if handler:
            handler(owner, intent, text)
        else:
            self.send(owner.id, "help", {}, case_id=None)

    @staticmethod
    def _intent_text(i: OwnerIntent) -> str:
        keys = ("material", "thickness_mm", "quantity", "unit", "order_ref", "buyer", "pieces", "kg_per_piece",
                "finish", "target_price", "price", "reason")
        fields = ", ".join(f"{k}={getattr(i, k)}" for k in keys if getattr(i, k) not in (None, ""))
        return f"intent={i.intent}" + (f" · {fields}" if fields else "")

    def _owner_button(self, owner: Contact, button_id: str) -> None:
        parts = button_id.split(":")
        action, case_id = parts[0], parts[1] if len(parts) > 1 else None
        case = self.store.load_case(case_id) if case_id else None
        if not case:
            self.trace("Munim", "button for unknown case", button_id, "info")
            return
        if action == "approve" and isinstance(case, PurchaseCase):
            self._approve(case, None, owner)
        elif action == "pick" and isinstance(case, PurchaseCase):
            self._approve(case, parts[2], owner)
        elif action == "change" and isinstance(case, PurchaseCase):
            self._offer_alternatives(case, owner)
        elif action == "reject":
            self._reject_case(case, owner)
        elif action == "received" and isinstance(case, PurchaseCase):
            self._close_received(case, owner)
        elif action == "backup" and isinstance(case, PurchaseCase):
            self._switch_to_backup(case, owner)
        elif action == "wait" and isinstance(case, PurchaseCase):
            self.trace("Munim", "owner chose to wait", case.id, "approval", case.id)
        elif action == "send_quote" and isinstance(case, QuoteCase):
            if case.state not in ("awaiting_approval", "blocked"):
                self._reply_plain(owner, f"{case.id} is already {case.state}.", case.id)
                return
            if len(parts) > 2:
                case.price = float(parts[2])
                case.override_reason = None
            self._quote_send_checked(case, owner, confirmed=len(parts) > 3 and parts[3] == "ok")
        elif action == "cancel_quote" and isinstance(case, QuoteCase):
            self._reject_case(case, owner)
        elif action == "qc_ok" and isinstance(case, PurchaseCase) and case.state == "awaiting_inspection":
            self.store.kv_set("owner_pending", None)
            self._finish_inspection(case, owner, received_t=case.po.quantity, rejected_kg=0, reason=None)
        elif action == "qc_reject" and isinstance(case, PurchaseCase) and case.state == "awaiting_inspection":
            self._ask_owner(owner, "qc_reject", case.id, "ask_reject_kg")
        elif action == "qc_short" and isinstance(case, PurchaseCase) and case.state == "awaiting_inspection":
            self._ask_owner(owner, "qc_short", case.id, "ask_short_qty")
        elif action == "pay_ok" and isinstance(case, PurchaseCase):
            self._approve_payment(case, owner)
        elif action == "pay_hold" and isinstance(case, PurchaseCase):
            self._hold_payment(case, owner)
        elif action in ("bank_ok", "bank_old") and isinstance(case, PurchaseCase):
            self._bank_decision(case, owner, verified=action == "bank_ok")

    def _latest_awaiting(self) -> PurchaseCase | QuoteCase | None:
        for case in self.store.cases(open_only=True):
            if case.state in ("awaiting_approval", "blocked"):
                return case
        return None

    def _owner_approve(self, owner, intent, text):
        case = self._latest_awaiting()
        if isinstance(case, PurchaseCase):
            self._approve(case, None, owner)
        elif isinstance(case, QuoteCase):
            self._quote_send_checked(case, owner)
        else:
            self._reply_plain(owner, "Nothing is waiting for your approval right now.")

    def _owner_reject(self, owner, intent, text):
        case = self._latest_awaiting()
        if case:
            self._reject_case(case, owner)

    def _owner_change(self, owner, intent, text):
        case = self._latest_awaiting()
        if isinstance(case, PurchaseCase):
            self._offer_alternatives(case, owner)
        elif isinstance(case, QuoteCase):
            self._reply_plain(owner, "Tell me the price to send, e.g. 'send at 190'.", case.id)

    def _stop(self, owner, intent, text):
        for case in self.store.cases(open_only=True):
            case.frozen = True
            self.save(case)
        self.trace("Guard", "owner said stop", "all open cases frozen; no messages will go out", "guard")
        self.send(owner.id, "frozen", {}, case_id=None)

    def _resume(self, owner, intent, text):
        for case in self.store.cases(open_only=True):
            case.frozen = False
            self.save(case)
        self.trace("Guard", "owner resumed", "cases unfrozen", "guard")
        self.send(owner.id, "resumed", {}, case_id=None)
        for case in self.store.cases(kind="purchase", open_only=True):
            self._advance(case)

    def _status(self, owner, intent, text):
        lines = []
        for case in self.store.cases(open_only=True)[:5]:
            if isinstance(case, PurchaseCase):
                lines.append(f"{case.id}: {_qty(case.quantity)} t {case.material_label} · {case.state.replace('_', ' ')}")
            else:
                lines.append(f"{case.id}: quote {case.pieces} {case.part} · {case.state.replace('_', ' ')}")
        self._reply_plain(owner, "Open work:\n" + ("\n".join(lines) if lines else "nothing open."))

    def _reject_case(self, case, owner):
        case.state = "rejected" if isinstance(case, PurchaseCase) else "cancelled"
        self.save(case)
        self.trace("Munim", "owner rejected", f"{case.id} closed without action", "approval", case.id)
        self._reply_plain(owner, f"OK, {case.id} closed. Nothing was ordered or sent.", case.id)

    # ================================================================ Kharid: buying
    def kharid_start(self, owner: Contact, intent: OwnerIntent, text: str) -> None:
        if not intent.material or not intent.quantity:
            label = material_label(intent.material) if intent.material else "material"
            self.send(owner.id, "clarify_qty", {"material": label}, case_id=None)
            return
        today = self.clock.today()
        now = self.clock.now()
        orders = owner.profile.get("orders", [])
        order = next((o for o in orders if o["ref"] == intent.order_ref), None)
        if order:
            due = date.fromisoformat(order["due"])
            production, buffer = int(order["production_days"]), int(order.get("buffer_days", 1))
            cost_per_day = float(order.get("penalty_per_day", 0)) + float(order.get("idle_cost_per_day", 0))
            customer = order["customer"]
        else:
            due, production, buffer, cost_per_day, customer = today + timedelta(days=10), 0, 1, 3000.0, "stock"
        need_by = need_by_date(due, production, buffer)
        material = intent.material
        label = material_label(material)
        if intent.thickness_mm:
            label = f"{intent.thickness_mm:g} mm {label}"

        case = PurchaseCase(
            id=f"PUR-{self.store.next_number('purchase'):04d}", created_at=now, owner_text=text,
            material=material, material_label=label, quantity=float(intent.quantity), need_by=need_by,
            order={"ref": order["ref"] if order else None, "customer": customer, "due": due.isoformat(),
                   "production_days": production, "buffer_days": buffer, "cost_per_day": cost_per_day},
            policy=dict(MATERIALS[material]["policy"]),
        )
        suppliers = [s for s in self.store.contacts("supplier")
                     if material in s.profile.get("materials", []) and s.profile.get("approved")
                     and not s.profile.get("backup")]
        case.plan = [
            f"Work back from the {customer} due date ({_d(due)}) to the date material is needed",
            f"Send RFQs to {len(suppliers)} approved suppliers, each in their language",
            "Read replies (text, voice, photo); confirm anything unclear",
            "Rank on landed cost + delay risk against the need-by date",
            "Negotiate price and dates inside your ceiling",
            "Ask you to approve; nothing is ordered without your tap",
            "Send the PO and watch dispatch until delivery",
        ]
        self.trace("Munim", "plan", f"{len(case.plan)} steps for {_qty(case.quantity)} t {label}", "plan", case.id,
                   data={"steps": case.plan})
        self.trace("Engines", "need-by date",
                   f"due {_d(due)} − {production} production − {buffer} buffer → need by {_d(need_by)}"
                   f" · one day late costs {inr(cost_per_day)}", "engine", case.id)
        self.trace("Guard", "owner limits", f"ceiling {inr(case.policy['ceiling_rate'])}/t · target "
                   f"{inr(case.policy['target_rate'])}/t · max {case.policy['max_rounds']} rounds · "
                   "never reveal a rival's price", "guard", case.id)

        for s in suppliers:
            case.lines[s.id] = RfqLine(supplier_id=s.id, invited_at=now, last_sent_at=now)
        self.save(case)
        for s in suppliers:
            self._send_rfq(case, s)
        self.send(owner.id, "ack_purchase",
                  {"qty": _qty(case.quantity), "material": label, "customer": customer, "need_by": _d(need_by),
                   "due": _d(due), "n": len(suppliers)}, case_id=case.id)

    def _send_rfq(self, case: PurchaseCase, s: Contact) -> None:
        unit = self.owner().profile.get("unit", "our unit")
        self.send(s.id, "rfq", {"name": s.name, "unit": unit, "qty": _qty(case.quantity),
                                "material": case.material_label, "need_by": _d(case.need_by)},
                  case_id=case.id, payload={"need_by": case.need_by.isoformat(), "qty": case.quantity})

    def _find_line(self, supplier_id: str) -> tuple[PurchaseCase | None, RfqLine | None]:
        for case in self.store.cases(kind="purchase", open_only=True):
            line = case.lines.get(supplier_id)
            if line and line.status not in ("declined", "not_selected"):
                if line.status == "no_response" and case.state != "collecting":
                    continue
                return case, line
        return None, None

    def _on_supplier(self, sup: Contact, text: str, kind: str, confidence: float) -> None:
        case, line = self._find_line(sup.id)
        if not case:
            self.trace("Munim", f"message from {sup.name}", "no open purchase for this supplier; stored only", "info")
            return
        if case.frozen:
            self.trace("Guard", "case frozen", f"stored reply from {sup.name}; no action", "guard", case.id)
            return
        if line.status == "awarded" and (line.pending or {}).get("type") == "payment_details":
            details = parse_payee(text)
            if details:
                line.raw_replies.append(text)
                self._on_payee(case, line, sup, details)
                self.save(case)
                return
        if line.status in ("invited", "reminded", "no_response"):
            self._score_rfq(case, line, answered=True)
        pending = line.pending
        if line.status == "awarded":
            pending = {"type": "po"}
        reply = self.llm.parse_supplier(text, self.clock.today(), pending, case_id=case.id)
        reply.confidence = min(reply.confidence, confidence)
        line.raw_replies.append(text)
        self.trace("Kharid", f"read reply · {sup.name}", self._reply_text(reply), "llm", case.id,
                   data=reply.model_dump(mode="json", exclude_none=True, exclude={"note"}))
        source = {"voice": "voice", "image": "image"}.get(kind, "text")

        if line.status == "awarded":
            self._po_followup(case, line, sup, reply)
        elif line.status == "confirming":
            self._on_confirm(case, line, sup, reply, source)
        elif line.status == "negotiating":
            self._on_negotiation_reply(case, line, sup, reply)
        elif line.status in ("invited", "reminded", "no_response"):
            self._on_quote(case, line, sup, reply, source)
        elif line.status == "quoted" and reply.kind == "quote" and reply.rate:
            self._on_quote(case, line, sup, reply, source)
        self.save(case)
        self._advance(case)

    @staticmethod
    def _reply_text(r: SupplierReply) -> str:
        bits = [r.kind]
        if r.rate:
            bits.append(f"{inr(r.rate)}/t")
        if r.gst_included is not None:
            bits.append("GST incl." if r.gst_included else "GST extra")
        if r.freight_free:
            bits.append("free delivery")
        elif r.freight is not None:
            bits.append(f"freight {inr(r.freight)}")
        elif r.ex_works:
            bits.append("ex-works")
        if r.loading is not None:
            bits.append(f"loading {inr(r.loading)}")
        if r.credit_days is not None:
            bits.append(f"{r.credit_days} days credit")
        if r.delivery_date:
            bits.append(f"delivery {_d(r.delivery_date)}")
        if r.date_answer:
            bits.append(f"date {r.date_answer}")
        bits.append(f"confidence {r.confidence:.2f}")
        return " · ".join(bits)

    def _build_quote(self, sup: Contact, reply: SupplierReply, source: str) -> Quote | None:
        p = sup.profile
        estimated = []
        if reply.freight is not None:
            freight = reply.freight
        elif reply.freight_free:
            freight = 0.0
        else:
            freight = float(p.get("freight_estimate", 0))
            estimated.append("freight")
        if reply.loading is not None:
            loading = reply.loading
        else:
            loading = float(p.get("loading_estimate", 0))
            estimated.append("loading")
        promised = reply.delivery_date
        if not promised and reply.dispatch_date:
            promised = reply.dispatch_date + timedelta(days=int(p.get("transit_days", 1)))
        if not promised or not reply.rate:
            return None
        if reply.gst_included is None:
            estimated.append("GST assumed extra")
        return Quote(rate=reply.rate, first_rate=reply.rate, gst_included=bool(reply.gst_included),
                     freight=freight, loading=loading, credit_days=reply.credit_days or 0, promised=promised,
                     estimated_fields=estimated, confidence=reply.confidence, source=source)

    def _on_quote(self, case, line, sup, reply, source):
        if reply.kind == "decline":
            line.status = "declined"
            self.trace("Kharid", f"{sup.name} declined", "no stock / not interested", "info", case.id)
            return
        if reply.kind != "quote":
            self.send(sup.id, "ask_missing", {"name": sup.name}, case_id=case.id, payload={"ask": "missing"})
            return
        quote = self._build_quote(sup, reply, source)
        if not quote:
            self.trace("Kharid", f"incomplete quote · {sup.name}", "rate or delivery date missing; asked again",
                       "recovery", case.id)
            self.send(sup.id, "ask_missing", {"name": sup.name}, case_id=case.id, payload={"ask": "missing"})
            return
        line.quote = quote
        if reply.confidence < 0.9:
            freight_txt = ("ex-works (freight extra)" if reply.ex_works else
                           "free delivery" if reply.freight_free else f"freight {inr(quote.freight)}")
            line.status = "confirming"
            line.pending = {"type": "confirm", "rate": quote.rate}
            line.last_sent_at = self.clock.now()
            self.trace("Kharid", f"confirm before using · {sup.name}",
                       f"confidence {reply.confidence:.2f} is below 0.90; asking the supplier instead of guessing",
                       "recovery", case.id)
            self.send(sup.id, "confirm", {"rate": inr(quote.rate), "freight_txt": freight_txt,
                                          "gst_txt": "included" if quote.gst_included else "extra",
                                          "delivery": _d(quote.promised)},
                      case_id=case.id, payload={"rate": quote.rate})
            return
        line.status = "quoted"
        line.pending = None
        if quote.estimated_fields:
            self.trace("Kharid", f"filled gaps · {sup.name}",
                       f"{', '.join(quote.estimated_fields)} from past orders", "tool", case.id)

    def _on_confirm(self, case, line, sup, reply, source):
        if reply.kind == "quote" and reply.rate:
            line.status = "invited"
            self._on_quote(case, line, sup, reply.model_copy(update={"confidence": 1.0}), source)
            return
        if reply.kind == "confirm_yes" and line.quote:
            line.quote.confidence = 1.0
            if reply.gst_included is not None:
                line.quote.gst_included = reply.gst_included
                line.quote.estimated_fields = [f for f in line.quote.estimated_fields if not f.startswith("GST")]
            line.status = "quoted"
            line.pending = None
            self.trace("Kharid", f"{sup.name} confirmed", f"{inr(line.quote.rate)}/t confirmed", "tool", case.id)
            return
        line.status = "invited"
        line.pending = None
        self.send(sup.id, "ask_missing", {"name": sup.name}, case_id=case.id, payload={"ask": "missing"})

    def _on_negotiation_reply(self, case, line, sup, reply):
        pending = line.pending or {}
        q = line.quote
        before = q.rate
        if reply.kind == "accept" and pending.get("ask_rate"):
            q.rate = float(pending["ask_rate"])
        elif reply.kind == "counter" and reply.rate and reply.rate < q.rate:
            q.rate = reply.rate
        if pending.get("ask_date") and reply.date_answer == "ok":
            q.promised = date.fromisoformat(pending["ask_date"])
        self._score_counter(sup.id, accepted=reply.kind in ("accept", "counter") and q.rate < before
                            or reply.date_answer == "ok")
        saved = (before - q.rate) * case.quantity
        detail = (f"{inr(before)} → {inr(q.rate)}/t, saves {inr(saved)}" if saved > 0 else f"held at {inr(q.rate)}/t")
        if pending.get("ask_date"):
            detail += f" · earlier date {'agreed' if reply.date_answer == 'ok' else 'declined'}"
        self.trace("Kharid", f"negotiation · {sup.name}", detail, "tool", case.id)
        line.status = "quoted"
        line.pending = None

    # ---------- progress ----------
    def _advance(self, case: PurchaseCase) -> None:
        if case.frozen:
            return
        lines = list(case.lines.values())
        if case.state == "collecting":
            waiting = [l for l in lines if l.status in ("invited", "confirming")]
            reminded = [l for l in lines if l.status == "reminded"]
            quoted = [l for l in lines if l.status == "quoted"]
            if waiting:
                return
            if reminded and len(quoted) < self.settings.min_quotes:
                return
            for l in reminded:
                l.status = "no_response"
                self._score_rfq(case, l, answered=False)
                name = self.store.contact(l.supplier_id).name
                self.trace("Kharid", f"moving on without {name}",
                           f"{len(quoted)} quotes in; reminded supplier still silent", "recovery", case.id)
            if not quoted:
                self.trace("Kharid", "no quotes", "every supplier declined or stayed silent", "recovery", case.id)
                self._reply_plain(self.owner(), f"No supplier quoted for {case.material_label}. "
                                                "Shall I ask more suppliers? Reply 'status' any time.", case.id)
                case.state = "rejected"
                self.save(case)
                return
            self._rank(case)
            self._start_negotiation(case)
            self.save(case)
        elif case.state == "negotiating":
            if any(l.status == "negotiating" for l in lines):
                return
            self._rank(case, final=True)
            self._request_approval(case)
            self.save(case)

    def _options(self, case: PurchaseCase) -> list[SupplierOption]:
        policy = self.policy()
        options = []
        for sid, line in case.lines.items():
            if line.status not in ("quoted", "negotiating", "awarded") or not line.quote:
                continue
            sup = self.store.contact(sid)
            on_time, slip = supplier_reliability(sup.profile)
            q = line.quote
            terms = QuoteTerms(quantity=case.quantity, rate=q.rate, freight=q.freight, loading=q.loading,
                               credit_days=q.credit_days, gst_included=q.gst_included,
                               itc_claimable=bool(policy.get("itc_claimable", True)))
            options.append(SupplierOption(sid, sup.name, terms, q.promised, on_time, slip, tuple(q.estimated_fields),
                                          score=self.supplier_score(sid)))
        return options

    def _rank(self, case: PurchaseCase, final: bool = False):
        ranking = rank_options(self._options(case), case.need_by, case.order["cost_per_day"],
                               self.policy()["cost_of_capital"])
        case.ranking = ranking.as_dict()
        case.recommended_id = ranking.recommended.option.supplier_id if ranking.recommended else None
        for r in ranking.options:
            flag = " · MISSES DEADLINE" if r.delay.misses_deadline else ""
            self.trace("Engines", f"{'final' if final else 'first'} ranking · {r.option.name}",
                       f"landed {inr(r.landed.total)} + delay risk {inr(r.delay.expected_cost)} = "
                       f"{inr(r.effective)} · arrives {_d(r.delay.promised)}{flag}", "engine", case.id,
                       data=r.as_dict())
        self.trace("Engines", "recommendation", ranking.reason, "engine", case.id)
        return ranking

    def _start_negotiation(self, case: PurchaseCase) -> None:
        policy = NegotiationPolicy(ceiling_rate=case.policy["ceiling_rate"], target_rate=case.policy["target_rate"],
                                   max_rounds=case.policy["max_rounds"])
        feasible = [o for o in case.ranking["options"] if not o["delay"]["misses_deadline"]][:2]
        now = self.clock.now()
        asked = 0
        for opt in feasible:
            line = case.lines[opt["supplier_id"]]
            sup = self.store.contact(opt["supplier_id"])
            decision = next_counter(line.quote.rate, line.rounds, policy)
            ask_rate = decision.ask_rate if decision.action == "counter" else None
            ask_date = None
            if opt["delay"]["expected_cost"] > 0:
                candidate = case.need_by - timedelta(days=2)
                if candidate < line.quote.promised:
                    ask_date = max(self.clock.today() + timedelta(days=1), candidate)
            if decision.action == "walk":
                self.trace("Guard", f"walk away · {sup.name}", decision.reason, "guard", case.id)
            if ask_rate is None and ask_date is None:
                continue
            if ask_rate is not None:
                assert_within_policy(ask_rate, policy)
            extra, extra_en = "", None
            facts = {"name": sup.name, "ask": inr(ask_rate) if ask_rate else inr(line.quote.rate),
                     "qty": _qty(case.quantity)}
            if ask_date:
                d_txt, d_en = render("date_request", sup.lang, ask_date=_d(ask_date))
                extra, extra_en = d_txt, d_en
            intent = "counter" if ask_rate is not None else "date_request"
            if intent == "counter":
                self.send(sup.id, "counter", facts, case_id=case.id, extra=extra, extra_en=extra_en, sep=" ",
                          payload={"ask_rate": ask_rate, "ask_date_text": _d(ask_date) if ask_date else None})
            else:
                self.send(sup.id, "date_request", {"ask_date": _d(ask_date)}, case_id=case.id,
                          payload={"ask_rate": None, "ask_date_text": _d(ask_date)})
            line.status = "negotiating"
            line.pending = {"type": "counter", "ask_rate": ask_rate, "current_rate": line.quote.rate,
                            "ask_date": ask_date.isoformat() if ask_date else None}
            line.rounds += 1
            line.last_sent_at = now
            asked += 1
            why = []
            if ask_rate is not None:
                why.append(f"ask {inr(ask_rate)}/t (quoted {inr(line.quote.rate)})")
            if ask_date:
                why.append(f"ask delivery by {_d(ask_date)} to cut delay risk")
            self.trace("Kharid", f"negotiate · {sup.name}", "; ".join(why), "tool", case.id)
        case.state = "negotiating"
        case.negotiation_started_at = now
        if not asked:
            self._rank(case, final=True)
            self._request_approval(case)

    def _request_approval(self, case: PurchaseCase) -> None:
        owner = self.owner()
        ranking = case.ranking
        if not ranking or not ranking["recommended"]:
            return
        best = next(o for o in ranking["options"] if o["supplier_id"] == ranking["recommended"])
        line = case.lines[best["supplier_id"]]
        case.saved_vs_first_quote = (line.quote.first_rate - line.quote.rate) * case.quantity
        self._score_prices(case)
        table = "\n".join(
            f"{i}. {o['name']}{' (recommended)' if o['supplier_id'] == best['supplier_id'] else ''}: "
            f"{inr(o['rate'])}/t · landed {inr(o['landed']['total'])} · delay risk {inr(o['delay']['expected_cost'])} · "
            f"arrives {_d(date.fromisoformat(o['delay']['promised']))}"
            f"{' · misses deadline' if o['delay']['misses_deadline'] else ''} · rated {o.get('score', 0) / 20:.1f}/5"
            for i, o in enumerate(ranking["options"], 1))
        extra = ranking["reason"]
        if case.saved_vs_first_quote > 0:
            extra += f" Negotiated {inr(case.saved_vs_first_quote)} off the first quote."
        if best["rate"] > case.policy["ceiling_rate"]:
            extra += f" Note: above your ceiling of {inr(case.policy['ceiling_rate'])}/t."
        if best.get("score", 100) < self.policy().get("min_supplier_score", 50):
            extra += f" Note: {best['name']} is rated below your minimum; check before approving."
        extra += "\n\n" + table
        short = best["name"].split()[0]
        self.send(owner.id, "approval",
                  {"n": len(ranking["options"]), "name": best["name"], "rate": inr(best["rate"]),
                   "landed": inr(best["landed"]["total"]),
                   "arrives": _d(date.fromisoformat(best["delay"]["promised"]))},
                  case_id=case.id, kind="summary", extra=extra,
                  buttons=[Button(id=f"approve:{case.id}", title=f"Approve {short}"[:20]),
                           Button(id=f"change:{case.id}", title="Change"),
                           Button(id=f"reject:{case.id}", title="Reject")],
                  payload={"ranking": ranking, "case_id": case.id})
        case.state = "awaiting_approval"
        self.trace("Munim", "waiting for owner approval", f"recommend {best['name']} · nothing is ordered "
                   "until the owner taps Approve", "approval", case.id)

    def _offer_alternatives(self, case: PurchaseCase, owner: Contact) -> None:
        if not case.ranking:
            return
        options = [o for o in case.ranking["options"] if o["supplier_id"] != case.recommended_id][:3]
        if not options:
            self._reply_plain(owner, "There is no other quote to choose.", case.id)
            return
        buttons = [Button(id=f"pick:{case.id}:{o['supplier_id']}",
                          title=f"{o['name'].split()[0]} {inr(o['rate'])[1:]}"[:20]) for o in options]
        self.router.send(OutMessage(contact_id=owner.id, text="Which supplier instead?", kind="buttons",
                                    buttons=buttons, case_id=case.id, payload={"type": "pick"}), owner)

    def _approve(self, case: PurchaseCase, supplier_id: str | None, owner: Contact) -> None:
        if case.state != "awaiting_approval":
            self._reply_plain(owner, f"{case.id} is not waiting for approval ({case.state.replace('_', ' ')}).", case.id)
            return
        sid = supplier_id or case.recommended_id
        option = next((o for o in case.ranking["options"] if o["supplier_id"] == sid), None)
        if not option:
            return
        if option["rate"] > case.policy["ceiling_rate"]:
            self.trace("Guard", "approved above ceiling", f"owner approved {inr(option['rate'])}/t explicitly",
                       "guard", case.id)
        sup = self.store.contact(sid)
        now = self.clock.now()
        line = case.lines[sid]
        case.po = PurchaseOrder(
            number=f"BS-PO-{self.store.next_number('po'):04d}", supplier_id=sid, quantity=case.quantity,
            unit=case.unit, rate=line.quote.rate, landed_total=option["landed"]["total"],
            promised=line.quote.promised, issued_at=now, approved_by=owner.name)
        line.status = "awarded"
        line.pending = None
        case.state = "awaiting_dispatch"
        self.trace("Munim", "owner approved", f"{sup.name} at {inr(line.quote.rate)}/t · PO {case.po.number}",
                   "approval", case.id)
        self.save(case)
        po = case.po
        self.send(sid, "po", {"po": po.number, "qty": _qty(po.quantity), "material": case.material_label,
                              "rate": inr(po.rate), "delivery": _d(po.promised)},
                  case_id=case.id, kind="po",
                  payload={"po": po.number, "po_number": po.number, "delivery": _d(po.promised),
                           "total": po.quantity * po.rate, "po_url": f"/api/cases/{case.id}/po"})
        for other_id, other in case.lines.items():
            if other_id != sid and other.status == "quoted":
                other.status = "not_selected"
                self.send(other_id, "not_selected", {"name": self.store.contact(other_id).name}, case_id=case.id)
        self.send(owner.id, "po_sent", {"po": po.number, "name": sup.name, "qty": _qty(po.quantity),
                                        "rate": inr(po.rate), "delivery": _d(po.promised)},
                  case_id=case.id, payload={"po_url": f"/api/cases/{case.id}/po", "po_number": po.number})
        self.save(case)

    def _po_followup(self, case: PurchaseCase, line: RfqLine, sup: Contact, reply: SupplierReply) -> None:
        po = case.po
        if reply.kind == "po_ack":
            if po.dispatch_status == "awaiting":
                po.dispatch_status = "acknowledged"
            self.trace("Kharid", f"PO acknowledged · {sup.name}", f"delivery {_d(po.promised)} confirmed", "tool",
                       case.id)
            self._ask_payment_terms(case, line, sup)
        elif reply.kind == "dispatched":
            po.dispatch_status = "dispatched"
            self.trace("Kharid", f"dispatched · {sup.name}", (reply.note or "")[:120], "tool", case.id)
            self._reply_plain(self.owner(), f"{sup.name} has dispatched PO {po.number}. {reply.note or ''}".strip(),
                              case.id)
        elif reply.kind == "delivered":
            po.dispatch_status = "delivered"
            po.delivered_on = self.clock.today()
            po.docs_ok = po.docs_ok or bool(re.search(r"\b(invoice|bill|e-?way|certificate|mtc)\b", reply.note or "", re.I))
            self.trace("Kharid", f"delivered · {sup.name}", f"on {_d(po.delivered_on)}; asking owner to confirm",
                       "approval", case.id)
            self.send(self.owner().id, "delivered_check",
                      {"name": sup.name, "material": case.material_label, "qty": _qty(po.quantity)},
                      case_id=case.id, kind="buttons",
                      buttons=[Button(id=f"received:{case.id}", title="Received"),
                               Button(id=f"wait:{case.id}", title="Not yet")])

    def _owner_received(self, owner, intent, text):
        for case in self.store.cases(kind="purchase", open_only=True):
            if case.state == "awaiting_dispatch":
                self._close_received(case, owner)
                return
        self._reply_plain(owner, "No delivery is pending.")

    def _close_received(self, case: PurchaseCase, owner: Contact) -> None:
        """Goods are at the gate: the owner checks them, the scorecard learns, then the payment is due."""
        if not case.po or case.state != "awaiting_dispatch":
            return
        self._start_inspection(case, owner)

    def _switch_to_backup(self, case: PurchaseCase, owner: Contact) -> None:
        if case.state != "awaiting_dispatch" or not case.po:
            return
        old = case.po
        backup = next((o for o in case.ranking["options"]
                       if o["supplier_id"] != old.supplier_id and not o["delay"]["misses_deadline"]), None)
        if not backup:
            self._reply_plain(owner, "No backup supplier can meet the date.", case.id)
            return
        old_sup = self.store.contact(old.supplier_id)
        self._reply_plain(old_sup, f"PO {old.number} is cancelled as dispatch was not confirmed. Sorry for the trouble.",
                          case.id)
        case.lines[old.supplier_id].status = "not_selected"
        bl = case.lines[backup["supplier_id"]]
        bl.status = "quoted"
        case.state = "awaiting_approval"
        case.recommended_id = backup["supplier_id"]
        self.trace("Kharid", "switch to backup", f"{old_sup.name} silent → {backup['name']} (owner approved)",
                   "recovery", case.id)
        self._approve(case, backup["supplier_id"], owner)

    # ================================================================ tick: time-based recovery
    def tick(self) -> None:
        with self.lock:
            now = self.clock.now()
            for case in self.store.cases(kind="purchase", open_only=True):
                if case.frozen:
                    continue
                window, grace = self._waits(case)
                changed = False
                if case.state == "collecting":
                    changed |= self._collect_timeouts(case, now, window, grace)
                elif case.state == "negotiating":
                    for sid, line in case.lines.items():
                        if line.status == "negotiating" and line.last_sent_at and now - line.last_sent_at >= window + grace:
                            line.status = "quoted"
                            line.pending = None
                            changed = True
                            self.trace("Kharid", f"no answer to counter · {self.store.contact(sid).name}",
                                       f"kept original {inr(line.quote.rate)}/t", "recovery", case.id)
                elif case.state == "awaiting_dispatch" and case.po:
                    changed |= self._dispatch_watch(case, now)
                if changed:
                    self.save(case)
                    self._advance(case)
            for qcase in self.store.cases(kind="quote"):
                if qcase.receivable and not qcase.frozen:
                    self._receivable_watch(qcase, now)
            for item in self.personas.due(now):
                media = dict(item.media)
                if item.en:
                    media["en"] = item.en
                self.inbound(item.contact_id, item.text, item.kind, media)

    def _waits(self, case: PurchaseCase) -> tuple[timedelta, timedelta]:
        """Real people on WhatsApp get minutes to reply; simulated suppliers get seconds."""
        live = any((c := self.store.contact(sid)) and c.channel in ("whatsapp", "telegram") for sid in case.lines)
        if live:
            return (timedelta(seconds=self.settings.live_reply_window_sec),
                    timedelta(seconds=self.settings.live_grace_sec))
        return timedelta(seconds=self.settings.reply_window_sec), timedelta(seconds=self.settings.grace_sec)

    def record_only(self, contact_id: str, text: str, note: str) -> None:
        """Store an inbound message without acting on it (e.g. a 'hi' that only reopened the chat)."""
        with self.lock:
            contact = self.store.contact(contact_id)
            self.store.add_message(self.clock.now(), contact_id, "in", "text", text)
            self.trace("Channel", f"message from {contact.name if contact else contact_id}", note, "info")

    def next_event_at(self) -> datetime | None:
        """The next moment something is due to happen on its own (for the demo's time skip)."""
        now = self.clock.now()

        def at(day: date, hour: int) -> datetime:
            return datetime.combine(day, datetime.min.time()) + timedelta(hours=hour)

        moments: list[datetime] = []
        for case in self.store.cases(kind="purchase", open_only=True):
            if case.state != "awaiting_dispatch" or not case.po or case.frozen:
                continue
            po = case.po
            transit = int(self.store.contact(po.supplier_id).profile.get("transit_days", 1))
            dispatch_day = po.promised - timedelta(days=transit)
            if po.dispatch_status in ("awaiting", "acknowledged"):
                moments.append(at(dispatch_day, 10))
                if not po.dispatch_pinged:
                    moments.append(at(dispatch_day, 14) + timedelta(minutes=5))
                if not po.owner_alerted:
                    moments.append(at(po.promised, 12) + timedelta(minutes=5))
            elif po.dispatch_status == "dispatched":
                moments.append(at(po.promised, 10))
            elif po.dispatch_status == "delivered":
                pass                                  # waiting for the owner to confirm receipt
        moments.extend(self.receivable_moments())
        future = [m for m in moments if m > now]
        return min(future) if future else None

    def _collect_timeouts(self, case: PurchaseCase, now: datetime, window: timedelta, grace: timedelta) -> bool:
        changed = False
        for sid, line in case.lines.items():
            sup = self.store.contact(sid)
            if line.status == "invited" and now - line.invited_at >= window:
                line.status = "reminded"
                line.reminded_at = now
                changed = True
                self.trace("Kharid", f"reminder · {sup.name}", "no reply yet; sent one polite reminder", "recovery",
                           case.id)
                self.send(sid, "reminder", {"name": sup.name, "material": case.material_label}, case_id=case.id)
            elif line.status == "reminded" and line.reminded_at and now - line.reminded_at >= grace:
                line.status = "no_response"
                self._score_rfq(case, line, answered=False)
                changed = True
                self.trace("Kharid", f"no response · {sup.name}", "silent after reminder; moving on", "recovery",
                           case.id)
            elif line.status == "confirming" and line.last_sent_at and now - line.last_sent_at >= window + grace:
                line.status = "quoted"
                line.quote.estimated_fields.append("unconfirmed")
                changed = True
                self.trace("Kharid", f"unconfirmed quote · {sup.name}", "no confirmation; kept, flagged unconfirmed",
                           "recovery", case.id)
        live = [l for l in case.lines.values() if l.status not in ("declined", "no_response")]
        if changed and len(live) < self.settings.min_quotes:
            invited = set(case.lines)
            backups = [s for s in self.store.contacts("supplier")
                       if s.id not in invited and case.material in s.profile.get("materials", [])
                       and s.profile.get("approved")]
            for s in backups[: self.settings.min_quotes - len(live)]:
                case.lines[s.id] = RfqLine(supplier_id=s.id, invited_at=now, last_sent_at=now)
                self.trace("Kharid", "widen RFQ", f"fewer than {self.settings.min_quotes} live quotes; "
                           f"invited backup {s.name}", "recovery", case.id)
                self._send_rfq(case, s)
        return changed

    def _dispatch_watch(self, case: PurchaseCase, now: datetime) -> bool:
        po = case.po
        sup = self.store.contact(po.supplier_id)
        transit = int(sup.profile.get("transit_days", 1))
        if sup.channel == "sim":
            self.personas.on_day(case.id, sup.id, po.dispatch_status, po.promised, transit, now)
        dispatch_day = po.promised - timedelta(days=transit)
        changed = False
        if po.dispatch_status in ("awaiting", "acknowledged"):
            if not po.dispatch_pinged and now >= datetime.combine(dispatch_day, datetime.min.time()) + timedelta(hours=14):
                po.dispatch_pinged = True
                changed = True
                self.trace("Kharid", f"dispatch watch · {sup.name}", f"dispatch due {_d(dispatch_day)} not confirmed;"
                           " asked the supplier", "recovery", case.id)
                self.send(sup.id, "dispatch_ping", {"name": sup.name, "po": po.number}, case_id=case.id)
            if not po.owner_alerted and now >= datetime.combine(po.promised, datetime.min.time()) + timedelta(hours=12):
                po.owner_alerted = True
                changed = True
                backup = next((o for o in (case.ranking or {}).get("options", [])
                               if o["supplier_id"] != po.supplier_id), None)
                backup_txt = (f"{backup['name']} at {inr(backup['rate'])}/t" if backup else "none quoted")
                self.trace("Kharid", "alert owner", f"{sup.name} has not dispatched; backup {backup_txt}", "recovery",
                           case.id)
                buttons = [Button(id=f"wait:{case.id}", title="Wait")]
                if backup:
                    buttons.insert(0, Button(id=f"backup:{case.id}", title="Order from backup"))
                self.send(self.owner().id, "dispatch_alert",
                          {"name": sup.name, "po": po.number, "delivery": _d(po.promised), "backup": backup_txt},
                          case_id=case.id, kind="buttons", buttons=buttons)
        return changed

    # ================================================================ Lagat: quoting
    def _material_rate(self, material: str) -> tuple[float, str]:
        for case in self.store.cases(kind="purchase"):
            if case.material == material and case.po:
                rate = case.po.landed_total / (case.po.quantity * 1000)
                sup = self.store.contact(case.po.supplier_id)
                return rate, f"landed price on {case.po.number} ({sup.name}): {inr(rate, 2)}/kg"
        m = MATERIALS.get(material, {})
        rate = m.get("benchmark_per_t", 60000) / 1000 * 1.03
        return rate, f"benchmark {inr(m.get('benchmark_per_t', 60000))}/t + 3% freight and handling"

    def lagat_start(self, owner: Contact, intent: OwnerIntent, text: str) -> None:
        if not intent.pieces or not intent.kg_per_piece:
            self._reply_plain(owner, "For the quote I need the number of pieces and weight per piece "
                                     "(e.g. 500 brackets, 1.2 kg each).")
            return
        today = self.clock.today()
        buyer = self._buyer_contact(intent.buyer)
        part = intent.part if intent.part in ROUTINGS else "bracket"
        routing = ROUTINGS[part]
        material = routing["material"]
        pol = self.policy()
        rate, source = self._material_rate(material)
        finish_cost = routing["finishes"].get(intent.finish or "", 0.0)
        pieces = int(intent.pieces)
        job = JobSpec(
            quantity=pieces, net_kg_per_piece=float(intent.kg_per_piece), scrap_pct=routing["scrap_pct"],
            material_rate_per_kg=rate, machine_hours=pieces / 100 * routing["machine_hours_per_100"],
            machine_rate=routing["machine_rate"], labour_hours=pieces / 100 * routing["labour_hours_per_100"],
            labour_rate=routing["labour_rate"], outside_per_piece=finish_cost, overhead_pct=pol["overhead_pct"],
            packing_delivery=pieces / 1000 * routing["packing_delivery_per_1000"],
            payment_days=int(buyer.profile.get("payment_days", 45)), cost_of_capital=pol["cost_of_capital"],
            min_margin=pol["min_margin"],
        )
        cost = should_cost(job)
        proposed = float(math.ceil(cost.total * (1 + pol["quote_margin"]) / pieces))
        delivery = today + timedelta(days=int(pol["material_lead_days"]) + routing["production_days"]
                                     + int(pol["default_buffer_days"]))
        case = QuoteCase(
            id=f"QTE-{self.store.next_number('quote'):04d}", created_at=self.clock.now(), buyer_id=buyer.id,
            enquiry_text=text, part=part, pieces=pieces, kg_per_piece=float(intent.kg_per_piece),
            finish=intent.finish, material=material, material_rate_per_kg=rate, material_rate_source=source,
            job=job.__dict__, cost=cost.as_dict(), proposed_price=proposed, price=proposed,
            buyer_target_price=intent.target_price, delivery_date=delivery,
        )
        self.trace("Lagat", "plan", "read enquiry → material price → should-cost → Loss Guard → owner approval",
                   "plan", case.id)
        self.trace("Lagat", "material price", source, "tool", case.id)
        self.trace("Engines", "should-cost", f"{pieces} pcs · {inr(cost.total)} total · {inr(cost.per_piece, 2)}/pc"
                   f" · min safe {inr(cost.min_safe_price, 2)}/pc", "engine", case.id, data=cost.as_dict())
        extra_lines = [f"{label}: {inr(amount)}" for label, amount in cost.lines()]
        notes = []
        if intent.target_price:
            verdict = loss_guard(job, intent.target_price, cost)
            case.verdict = verdict.as_dict()
            self.trace("Guard", f"Loss Guard on buyer target {inr(intent.target_price)}/pc",
                       f"{verdict.status.upper()} · {verdict.message}", "guard", case.id)
            notes.append(f"Buyer's target {inr(intent.target_price)}/pc: {verdict.message}")
        if intent.need_by and intent.need_by < delivery:
            notes.append(f"Buyer wants it by {_d(intent.need_by)}; earliest safe delivery is {_d(delivery)}.")
        extra = "\n".join(extra_lines + ([""] + notes if notes else []))
        self.save(case)
        self.send(owner.id, "quote_draft",
                  {"buyer": buyer.profile.get("company", buyer.name), "pieces": pieces, "part": f"{part}s",
                   "price": inr(proposed), "total": inr(proposed * pieces), "delivery": _d(delivery),
                   "cost": inr(cost.per_piece, 2)},
                  case_id=case.id, kind="summary", extra=extra,
                  buttons=[Button(id=f"send_quote:{case.id}:{proposed:g}", title=f"Send at {inr(proposed)}"[:20]),
                           Button(id=f"cancel_quote:{case.id}", title="Cancel")],
                  payload={"cost": cost.as_dict(), "verdict": case.verdict, "case_id": case.id})

    def _buyer_contact(self, name: str | None) -> Contact:
        buyers = self.store.contacts("buyer")
        if name:
            for b in buyers:
                if name.lower() in b.profile.get("company", b.name).lower():
                    return b
            slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:20]
            c = Contact(id=f"buyer_{slug}", role="buyer", name=name, lang="en",
                        profile={"company": name, "payment_days": 45})
            self.store.upsert_contact(c)
            return c
        return buyers[0]

    def _latest_quote(self) -> QuoteCase | None:
        for case in self.store.cases(kind="quote", open_only=True):
            if case.state in ("awaiting_approval", "blocked"):
                return case
        return None

    def lagat_set_price(self, owner: Contact, intent: OwnerIntent, text: str) -> None:
        case = self._latest_quote()
        if not case or intent.price is None:
            self._reply_plain(owner, "No quote is waiting. Forward a buyer enquiry first.")
            return
        case.price = float(intent.price)
        case.override_reason = None
        self.save(case)
        self._quote_send_checked(case, owner)

    def _quote_send_checked(self, case: QuoteCase, owner: Contact, confirmed: bool = False) -> None:
        job = JobSpec(**case.job)
        verdict = loss_guard(job, case.price)
        case.verdict = verdict.as_dict()
        self.trace("Guard", f"Loss Guard at {inr(case.price)}/pc", f"{verdict.status.upper()} · {verdict.message}",
                   "guard", case.id, data=verdict.as_dict())
        safe = float(math.ceil(verdict.min_safe_price))
        if verdict.status == "block" and not case.override_reason:
            case.state = "blocked"
            case.loss_avoided = max(case.loss_avoided, -verdict.profit)
            self.save(case)
            self.send(owner.id, "quote_blocked",
                      {"price": inr(case.price), "loss": inr(-verdict.profit), "safe": inr(verdict.min_safe_price, 2),
                       "margin": f"{job.min_margin:.0%}"}, case_id=case.id, kind="buttons",
                      buttons=[Button(id=f"send_quote:{case.id}:{safe:g}", title=f"Send at {inr(safe)}"[:20]),
                               Button(id=f"cancel_quote:{case.id}", title="Cancel quote")],
                      payload={"verdict": verdict.as_dict()})
            return
        if verdict.status == "warn" and not confirmed and not case.override_reason:
            case.state = "awaiting_approval"
            self.save(case)
            self.router.send(OutMessage(
                contact_id=owner.id, text=f"{verdict.message} Send anyway?", kind="buttons", case_id=case.id,
                buttons=[Button(id=f"send_quote:{case.id}:{case.price:g}:ok", title=f"Yes, {inr(case.price)}"[:20]),
                         Button(id=f"send_quote:{case.id}:{safe:g}", title=f"Send at {inr(safe)}"[:20])],
                payload={"type": "warn", "verdict": verdict.as_dict()}), owner)
            return
        self._send_quote(case, owner)

    def lagat_override(self, owner: Contact, intent: OwnerIntent, text: str) -> None:
        case = self._latest_quote()
        if not case or case.state != "blocked":
            self._reply_plain(owner, "There is no blocked quote to override.")
            return
        case.override_reason = intent.reason or "owner override"
        case.loss_avoided = 0.0
        self.trace("Guard", "owner override", f"sending below cost at {inr(case.price)}/pc · reason: "
                   f"{case.override_reason}", "guard", case.id)
        self._send_quote(case, owner)

    def _send_quote(self, case: QuoteCase, owner: Contact) -> None:
        buyer = self.store.contact(case.buyer_id)
        unit = owner.profile.get("unit", "our unit")
        valid = self.clock.today() + timedelta(days=7)
        text = (f"Quotation from {unit}\n"
                f"{case.pieces} × {case.part} ({case.kg_per_piece:g} kg, {case.finish or 'as drawn'})\n"
                f"Price: {inr(case.price)} per piece, total {inr(case.price * case.pieces)} + GST 18%\n"
                f"Delivery: {_d(case.delivery_date)} · Valid till {_d(valid)}\n"
                f"{self._quote_payment_terms()}\n"
                f"Material clause: if the MS sheet price moves more than 3% before your PO, the rate adjusts in "
                f"proportion to the material share.")
        self.router.send(OutMessage(contact_id=buyer.id, text=text, kind="quote", case_id=case.id,
                                    payload={"type": "quote", "price": case.price, "pieces": case.pieces}), buyer)
        self.trace("Channel", f"quote → {buyer.name}", f"{inr(case.price)}/pc × {case.pieces}", "message", case.id)
        case.state = "sent"
        self.save(case)
        self.send(owner.id, "quote_sent", {"buyer": buyer.profile.get("company", buyer.name),
                                           "price": inr(case.price), "pieces": case.pieces}, case_id=case.id)

    # ================================================================ buyer
    def _on_buyer(self, buyer: Contact, text: str) -> None:
        company = buyer.profile.get("company", buyer.name)
        utr = find_utr(text)
        if utr:
            open_rec = next((c for c in self.store.cases(kind="quote") if c.buyer_id == buyer.id and c.receivable
                             and c.receivable["balance_status"] != "received"), None)
            if open_rec and self.record_buyer_payment(open_rec, utr):
                return
        case = next((c for c in self.store.cases(kind="quote", open_only=True)
                     if c.buyer_id == buyer.id and c.state == "sent"), None)
        if not case:
            self.trace("Munim", f"message from {buyer.name}", "stored; no open quote", "info")
            return
        t = normalize(text)
        if re.search(YES, t) or re.search(r"\b(po|purchase order|go ahead|accepted)\b", t):
            case.state = "won"
            self.save(case)
            self.trace("Lagat", "quote accepted", f"{buyer.name}: “{text[:80]}”", "info", case.id)
            self._open_receivable(case)
        else:
            self._reply_plain(self.owner(), f"{company} replied: “{text}”", case.id)

    # ================================================================ views
    def snapshot(self, since_trace: int = 0) -> dict:
        with self.lock:
            cases = self.store.cases()
            return {
                "now": self.clock.now().isoformat(timespec="seconds"),
                "llm": self.llm.name, "autopilot": self.router.autopilot,
                "whatsapp": bool(self.router.whatsapp),
                "contacts": [c.model_dump(mode="json") for c in self.store.contacts()],
                "messages": self.store.messages(limit=600),
                "cases": [c.model_dump(mode="json") for c in cases[:12]],
                "trace": self.store.trace(since_id=since_trace, limit=400),
                "personas": {k: {"silent_after_po": p.silent_after_po, "new_bank_details": p.new_bank_details}
                             for k, p in self.personas.personas.items()},
                "scorecards": self.scorecards(),
                "value": self.value_summary(),
            }
