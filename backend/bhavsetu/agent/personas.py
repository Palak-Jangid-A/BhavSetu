"""Scripted supplier personas for the simulator ("autopilot").

They react to what BhavSetu sends them, after a short delay, the way the field
interviews suggest real traders do: one types a rate, one sends a Tamil voice
note, one sends a photo of a handwritten slip, one never answers.
Dates are relative to the day the RFQ goes out.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .models import OutMessage
from ..engines import inr


@dataclass
class Scheduled:
    due: datetime
    contact_id: str
    text: str
    kind: str = "text"                     # text | voice | image
    media: dict = field(default_factory=dict)
    en: str | None = None


@dataclass
class Persona:
    contact_id: str
    rate: float | None                      # opening rate per tonne (None = silent)
    floor: float                            # lowest rate they will accept
    delivery_days: int                      # promised delivery, days after the RFQ
    style: str                              # text | voice | image
    delay_sec: float
    date_flexible: bool = False
    silent_after_po: bool = False
    new_bank_details: bool = False          # sends a different account for payment (to show the fraud guard)


PERSONAS: dict[str, Persona] = {
    "sup_a": Persona("sup_a", 63500, 63500, 15, "text", 3.0),
    "sup_b": Persona("sup_b", 65000, 64500, 13, "voice", 5.0),
    "sup_c": Persona("sup_c", 62400, 62400, 18, "image", 7.0),
    "sup_d": Persona("sup_d", None, 0, 0, "text", 0.0),
    "sup_e": Persona("sup_e", 64000, 63800, 16, "text", 4.0),
}

def _d(day: date) -> str:
    return f"{day.day} {day:%b}"


class PersonaEngine:
    def __init__(self) -> None:
        self.queue: list[Scheduled] = []
        self.sent: set[tuple] = set()
        self.personas = {k: Persona(**v.__dict__) for k, v in PERSONAS.items()}

    def reset(self) -> None:
        self.queue.clear()
        self.sent.clear()
        self.personas = {k: Persona(**v.__dict__) for k, v in PERSONAS.items()}

    def schedule(self, item: Scheduled) -> None:
        self.queue.append(item)

    def due(self, now: datetime) -> list[Scheduled]:
        ready = [s for s in self.queue if s.due <= now]
        self.queue = [s for s in self.queue if s.due > now]
        return sorted(ready, key=lambda s: s.due)

    # ---------- reactions to outbound messages ----------
    def on_outbound(self, msg: OutMessage, now: datetime) -> None:
        if msg.contact_id.startswith("buyer"):
            self._buyer(msg, now)
            return
        p = self.personas.get(msg.contact_id)
        if not p or p.rate is None:
            return
        t = msg.payload.get("type")
        today = now.date()
        at = now + timedelta(seconds=p.delay_sec)
        if t in ("rfq", "reminder"):
            if (msg.case_id, p.contact_id, "quote") in self.sent:
                return
            self.sent.add((msg.case_id, p.contact_id, "quote"))
            self.schedule(self._quote(p, today, at))
        elif t == "confirm":
            self.schedule(Scheduled(at - timedelta(seconds=p.delay_sec / 2), p.contact_id,
                                    "Haan ji, sahi hai. GST extra.", en="Yes, that's right. GST extra."))
        elif t == "counter":
            self.schedule(self._counter_reply(p, msg.payload, at))
        elif t == "po":
            if p.silent_after_po:
                return
            delivery = msg.payload.get("delivery", "")
            self.schedule(Scheduled(at, p.contact_id, f"PO received sir. Delivery {delivery} confirmed."))
        elif t == "payment_ask":
            self.schedule(Scheduled(at, p.contact_id, self._payment_details(p), en=None))
        elif t == "dispatch_ping" and not p.silent_after_po:
            self.schedule(Scheduled(at, p.contact_id, "Sorry sir, dispatched today. Vehicle KA 02 MN 7781."))

    def _quote(self, p: Persona, today: date, at: datetime) -> Scheduled:
        delivery = today + timedelta(days=p.delivery_days)
        rate = inr(p.rate)[1:]
        if p.contact_id == "sup_a":
            text = (f"Namaskara sir. 2mm MS sheet Rs {rate} per ton + GST. Freight 3,000, loading 1,000. "
                    f"Delivery {_d(delivery)}.")
            return Scheduled(at, p.contact_id, text, en=text)
        if p.contact_id == "sup_b":
            transcript = (f"Vanakkam sir, 2 mm MS sheet ton-ukku {rate}, GST extra. Transport 3,500, loading 1,000. "
                          f"Delivery {_d(delivery)} anuppurom.")
            gloss = (f"Hello sir, 2 mm MS sheet {rate} per ton, GST extra. Transport 3,500, loading 1,000. "
                     f"We will deliver on {_d(delivery)}.")
            return Scheduled(at, p.contact_id, transcript, kind="voice",
                             media={"transcript": transcript, "lang": "ta", "duration": 9}, en=gloss)
        if p.contact_id == "sup_c":
            lines = ["To: Manjunatha Fab.", "MS 2mm sheet", f"{rate} / T", "ex-wks", f"dely {delivery.day}/{delivery.month}"]
            ocr = f"MS 2mm - {rate}/T - ex-wks - dely {delivery.day}/{delivery.month}"
            return Scheduled(at, p.contact_id, "", kind="image",
                             media={"slip": {"heading": "Ganesh Trading Co.", "sub": "Iron & steel merchants, Yeshwanthpur",
                                             "lines": lines, "circle": 2},
                                    "ocr_text": ocr, "ocr_confidence": 0.82, "caption": "rate slip"},
                             en=f"Photo of a handwritten slip: {ocr}")
        text = f"Sir, MS sheet 2mm {rate} per ton + GST, freight 4,500, loading 1,000, delivery {_d(delivery)}."
        return Scheduled(at, p.contact_id, text, en=text)

    @staticmethod
    def _payment_details(p: Persona) -> str:
        if p.contact_id == "sup_b":
            if p.new_bank_details:
                return ("Sir, please pay to our new account: Kaveri Metals, Demo Bank Chennai, A/c 000099887766, "
                        "IFSC DEMO0009911. NEFT.")
            return "NEFT is fine sir. Same account: Kaveri Metals, Demo Bank Hosur, A/c 000012345678, IFSC DEMO0001234."
        if p.contact_id == "sup_a":
            return "UPI pls sir: srilakshmisteels@demo"
        return "NEFT sir. A/c 000011112222, IFSC DEMO0003333."

    def _buyer(self, msg: OutMessage, now: datetime) -> None:
        """The buyer pays the advance soon after the request, and the balance only after the overdue notice."""
        t = msg.payload.get("type")
        if t == "advance_request" and (msg.case_id, "advance") not in self.sent:
            self.sent.add((msg.case_id, "advance"))
            self.schedule(Scheduled(now + timedelta(seconds=6), msg.contact_id,
                                    "Advance paid by UPI. UTR 433912345678."))
        elif t == "overdue_notice" and (msg.case_id, "balance") not in self.sent:
            self.sent.add((msg.case_id, "balance"))
            self.schedule(Scheduled(now + timedelta(seconds=8), msg.contact_id,
                                    "Sorry for the delay. Balance paid today by NEFT, UTR SBINR52026123456."))

    def _counter_reply(self, p: Persona, payload: dict, at: datetime) -> Scheduled:
        ask = payload.get("ask_rate")
        ask_date = payload.get("ask_date_text")
        parts = []
        if ask is not None:
            if ask >= p.floor:
                parts.append(f"Ok sir, {inr(ask)[1:]} final. Done.")
            else:
                parts.append(f"Sorry sir, {inr(p.floor)[1:]} is final rate.")
        if ask_date:
            if p.date_flexible:
                parts.append(f"{ask_date} ok.")
            else:
                parts.append("Earlier delivery not possible.")
        text = " ".join(parts) or "Ok sir."
        return Scheduled(at, p.contact_id, text)

    # ---------- day-based events after a PO ----------
    def on_day(self, case_id: str, supplier_id: str, po_status: str, promised: date, transit_days: int,
               now: datetime) -> None:
        p = self.personas.get(supplier_id)
        if not p or p.rate is None or p.silent_after_po:
            return
        today = now.date()
        dispatch_day = promised - timedelta(days=transit_days)
        if po_status in ("awaiting", "acknowledged") and today >= dispatch_day \
                and (case_id, "dispatched") not in self.sent:
            self.sent.add((case_id, "dispatched"))
            self.schedule(Scheduled(now + timedelta(seconds=3), supplier_id,
                                    "Dispatched today sir. Vehicle TN 70 AB 4521, reaching tomorrow."))
        elif po_status == "dispatched" and today >= promised and (case_id, "delivered") not in self.sent:
            self.sent.add((case_id, "delivered"))
            self.schedule(Scheduled(now + timedelta(seconds=3), supplier_id,
                                    "Delivered sir. 2 ton unloaded at your gate. Invoice, e-way bill and test "
                                    "certificate given to your supervisor."))
