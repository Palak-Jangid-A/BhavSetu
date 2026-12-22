"""Outbound message router.

Every message is stored, so the console shows it. Contacts linked to WhatsApp also
get it on their phone; simulated contacts get a scripted reply from their persona.

WhatsApp only allows free-form messages within 24 hours of the person's last message
(real time, not the demo's business clock). Outside that window the router:

1. sends a request for quotation as the approved `bhavsetu_rfq` template, so the
   supplier can answer straight away; or
2. for anything else, holds the message ("queued"), sends the short `bhavsetu_update`
   template, and delivers the held messages as soon as the person replies;
3. on Meta's test number, falls back to the pre-approved `hello_world` template if
   neither template is approved yet.

Delivery receipts from the webhook move each message to sent, delivered, read or failed.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable

from . import wa_templates as T
from .clock import Clock
from .config import Settings
from .models import Contact, OutMessage
from .personas import PersonaEngine
from .store import Store
from .telegram import TelegramClient
from .whatsapp import (REENGAGEMENT, TEMPLATE_MISSING, TEMPLATE_PARAMS, WhatsAppClient, WhatsAppError)

WINDOW = timedelta(hours=24) - timedelta(minutes=10)      # a little margin before Meta's cut-off
REOPEN_COOLDOWN = timedelta(minutes=30)                     # one nudge per contact is enough
GREETINGS = {"hi", "hii", "hello", "hey", "ok", "okay", "namaste", "namaskara", "namaskar", "vanakkam",
             "ನಮಸ್ಕಾರ", "नमस्ते", "வணக்கம்", "👍", "🙏"}

Tracer = Callable[..., None]


class _Stop(Exception):
    """WhatsApp itself is failing (expired token, no network): don't try more templates."""


class Router:
    def __init__(self, store: Store, clock: Clock, personas: PersonaEngine,
                 whatsapp: WhatsAppClient | None = None, autopilot: bool = True,
                 settings: Settings | None = None, tracer: Tracer | None = None,
                 now: Callable[[], datetime] = datetime.now, telegram: TelegramClient | None = None):
        self.store, self.clock, self.personas, self.whatsapp = store, clock, personas, whatsapp
        self.telegram = telegram
        self.autopilot = autopilot
        self.settings = settings or Settings()
        self.trace = tracer or (lambda *a, **k: None)
        self.real_now = now                      # Meta's 24-hour window runs on real time

    # ================================================================ outbound
    def send(self, msg: OutMessage, contact: Contact) -> int:
        mid = self.store.add_out(self.clock.now(), msg)
        if contact.channel == "whatsapp" and contact.phone:
            self._deliver(mid, msg, contact)
        elif contact.channel == "telegram":
            self._deliver_telegram(mid, msg, contact)
        elif contact.channel == "sim" and self.autopilot:
            self.personas.on_outbound(msg, self.clock.now())
        return mid

    def _deliver_telegram(self, mid: int, msg: OutMessage, contact: Contact) -> None:
        """Telegram has no 24-hour window and no templates: a bot can write to anyone who pressed Start."""
        chat_id = contact.profile.get("telegram_chat_id")
        if not self.telegram or not chat_id:
            self.store.set_delivery(mid, "failed", error="Telegram is not configured on the server")
            self.trace("Channel", f"not sent · {contact.name}", "Telegram bot token is missing; see README",
                       "recovery", msg.case_id)
            return
        try:
            self.telegram.send(chat_id, msg, self._text_with_links(msg))
            self.store.set_delivery(mid, "sent")
        except Exception as exc:  # noqa: BLE001 - network trouble must not stop the case
            self.store.set_delivery(mid, "failed", error=str(exc)[:300])
            self.trace("Channel", f"Telegram send failed · {contact.name}", str(exc)[:180], "recovery", msg.case_id)

    def _deliver(self, mid: int, msg: OutMessage, contact: Contact) -> None:
        if not self.whatsapp:
            self.store.set_delivery(mid, "failed", error="WhatsApp is not configured on the server")
            self.trace("Channel", f"not sent · {contact.name}", "WhatsApp keys are missing; see /setup",
                       "recovery", msg.case_id)
            return
        if self.window_open(contact):
            try:
                ids = self.whatsapp.send(contact.phone, msg, self._text_with_links(msg))
                self.store.set_delivery(mid, "sent", wa_ids=ids)
                return
            except WhatsAppError as exc:
                if exc.code != REENGAGEMENT:
                    self._failed(mid, msg, contact, exc)
                    return
                self.trace("Channel", f"chat window closed · {contact.name}",
                           "more than 24 hours since they last wrote; using a template", "recovery", msg.case_id)
            except Exception as exc:  # noqa: BLE001 - network trouble must not stop the case
                self._failed(mid, msg, contact, exc)
                return
        self._outside_window(mid, msg, contact)

    def _outside_window(self, mid: int, msg: OutMessage, contact: Contact) -> None:
        try:
            self._template_or_hold(mid, msg, contact)
        except _Stop as exc:
            self._failed(mid, msg, contact, exc)

    def _template_or_hold(self, mid: int, msg: OutMessage, contact: Contact) -> None:
        facts = msg.payload.get("facts") or {}
        if msg.payload.get("type") == "rfq":
            params = T.rfq_params(facts)
            if params:
                for lang in T.languages_to_try(contact.lang):
                    wa_id = self._try_template(contact, self.settings.whatsapp_template_rfq, lang, params)
                    if wa_id:
                        self.store.set_delivery(mid, "sent", wa_ids=[wa_id])
                        self.trace("Channel", f"RFQ as template · {contact.name}",
                                   f"{self.settings.whatsapp_template_rfq} ({lang}); they can reply straight away",
                                   "tool", msg.case_id)
                        return
        self.store.set_delivery(mid, "queued")
        self._reopen(contact, msg)

    def _reopen(self, contact: Contact, msg: OutMessage) -> None:
        """Send one nudge template so the person replies and the held messages can go out."""
        last = self.store.kv_get(f"wa_reopen:{contact.id}")
        if last and self.real_now() - datetime.fromisoformat(last) < REOPEN_COOLDOWN:
            return
        case = self.store.load_case(msg.case_id) if msg.case_id else None
        topic = T.topic_for(msg.payload, case)
        for lang in T.languages_to_try(contact.lang):
            if self._try_template(contact, self.settings.whatsapp_template_update, lang, [topic]):
                self._reopened(contact, f"{self.settings.whatsapp_template_update} ({lang})", msg.case_id)
                return
        if self.settings.whatsapp_hello_world_fallback:
            name, lang = T.HELLO_WORLD
            if self._try_template(contact, name, lang, []):
                self._reopened(contact, "hello_world (Meta test template)", msg.case_id)
                return
        self.trace("Channel", f"cannot reach {contact.name}",
                   "no approved template yet; ask them to send 'hi' to the BhavSetu number", "recovery", msg.case_id)

    def _reopened(self, contact: Contact, how: str, case_id: str | None) -> None:
        self.store.kv_set(f"wa_reopen:{contact.id}", self.real_now().isoformat())
        self.trace("Channel", f"held until they reply · {contact.name}",
                   f"outside the 24-hour window; sent {how}", "recovery", case_id)

    def _try_template(self, contact: Contact, name: str, lang: str, params: list[str]) -> str | None:
        """Send one template. Returns its id, None if this template isn't approved (try the next one),
        or raises _Stop when WhatsApp itself is failing (token, network), so the chain stops at once."""
        try:
            return self.whatsapp.send_template(contact.phone, name, lang, params) or "template"
        except WhatsAppError as exc:
            if exc.code in (TEMPLATE_MISSING, TEMPLATE_PARAMS):
                return None
            raise _Stop(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise _Stop(str(exc)) from exc

    def _failed(self, mid: int, msg: OutMessage, contact: Contact, exc: Exception) -> None:
        self.store.set_delivery(mid, "failed", error=str(exc)[:300])
        self.trace("Channel", f"WhatsApp send failed · {contact.name}", str(exc)[:180], "recovery", msg.case_id)

    def _text_with_links(self, msg: OutMessage) -> str:
        """Relative links (the PO page, a payment page) become full links on a phone."""
        base = self.public_base_url()
        text = msg.text
        for key in ("po_url", "link_url"):
            url = msg.payload.get(key)
            if url and base and url.startswith("/"):
                text = f"{text}\n\n{base}{url}"
        return text

    def public_base_url(self) -> str:
        return self.settings.public_base_url or (self.store.kv_get("public_base_url") or "")

    # ================================================================ inbound / receipts
    def window_open(self, contact: Contact) -> bool:
        last = self.store.kv_get(f"wa_in:{contact.id}")
        return bool(last) and self.real_now() - datetime.fromisoformat(last) < WINDOW

    def window_until(self, contact: Contact) -> str | None:
        last = self.store.kv_get(f"wa_in:{contact.id}")
        return (datetime.fromisoformat(last) + timedelta(hours=24)).isoformat(timespec="minutes") if last else None

    def on_inbound(self, contact: Contact) -> int:
        """A real person wrote: the 24-hour window is open again. Send anything we were holding."""
        self.store.kv_set(f"wa_in:{contact.id}", self.real_now().isoformat())
        self.store.kv_set(f"wa_reopen:{contact.id}", None)
        held = self.store.queued(contact.id)
        for m in held:
            msg = OutMessage(contact_id=m["contact_id"], text=m["text"], en=m["en"],
                             kind=m["kind"] if m["kind"] in ("text", "buttons", "po", "quote", "summary") else "text",
                             buttons=m["buttons"], payload=m["payload"], case_id=m["case_id"])
            try:
                ids = self.whatsapp.send(contact.phone, msg, self._text_with_links(msg)) if self.whatsapp else []
                self.store.set_delivery(m["id"], "sent", wa_ids=ids)
            except Exception as exc:  # noqa: BLE001
                self._failed(m["id"], msg, contact, exc)
        if held:
            self.trace("Channel", f"chat reopened · {contact.name}", f"sent {len(held)} held message(s)", "tool")
        return len(held)

    def on_status(self, receipt: dict) -> None:
        msg = self.store.message_for_wa(receipt["wa_id"])
        if not msg:
            return
        status = receipt["status"]
        if status == "failed":
            contact = self.store.contact(msg["contact_id"])
            if receipt.get("error_code") == REENGAGEMENT and contact:
                self.store.set_delivery(msg["id"], "queued", error=receipt.get("error"))
                try:
                    self._reopen(contact, OutMessage(contact_id=contact.id, text=msg["text"], payload=msg["payload"],
                                                     case_id=msg["case_id"]))
                except _Stop as exc:
                    self.trace("Channel", f"cannot reach {contact.name}", str(exc)[:180], "recovery", msg["case_id"])
                return
            self.store.set_delivery(msg["id"], "failed", error=receipt.get("error") or "not delivered")
            self.trace("Channel", f"not delivered · {contact.name if contact else msg['contact_id']}",
                       (receipt.get("error") or "")[:180], "recovery", msg["case_id"])
        elif status in ("sent", "delivered", "read"):
            self.store.set_delivery(msg["id"], status)

    @staticmethod
    def is_greeting(text: str) -> bool:
        return text.strip().lower().strip("!. ") in GREETINGS
