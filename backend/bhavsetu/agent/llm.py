"""Language understanding: the offline parser (mock) and Sarvam 105B.

The LLM reads and writes language. It never computes money: numbers it extracts
are validated and every rupee shown to anyone comes from the engines.

ResilientLLM wraps Sarvam with the offline parser as a fallback, so a network
or quota failure never stops a purchase; the fallback is logged in the trace.
"""

from __future__ import annotations

import json
import re
import time
from datetime import date
from typing import Callable, Protocol

import httpx

from .models import OwnerIntent, SupplierReply
from .nlp import first_date, parse_owner_text, parse_supplier_text, plausible_charge
from .seed import MATERIALS, match_material
from .vision import PHOTO_CONFIDENCE, SarvamVision

Tracer = Callable[..., None]

LANG_NAMES = {"en": "English", "kn": "Kannada", "hi": "Hindi", "ta": "Tamil", "te": "Telugu"}


class LLMError(RuntimeError):
    pass


class LLM(Protocol):
    name: str

    def parse_owner(self, text: str, today: date, orders: list[dict], buyers: list[str]) -> OwnerIntent: ...
    def parse_supplier(self, text: str, today: date, pending: dict | None) -> SupplierReply: ...
    def read_image(self, media: dict) -> tuple[str, float]: ...
    def rewrite(self, text: str, lang: str, audience: str) -> str | None: ...


# ---------------------------------------------------------------- offline

class MockLLM:
    """Deterministic rule-based reader. Works with no network and no key."""

    name = "offline parser"

    def parse_owner(self, text, today, orders, buyers):
        return parse_owner_text(text, today, orders, buyers)

    def parse_supplier(self, text, today, pending):
        return parse_supplier_text(text, today, pending)

    def read_image(self, media):
        if media.get("ocr_text"):
            return media["ocr_text"], float(media.get("ocr_confidence", 0.8))
        raise LLMError("no vision model configured and no sample transcription for this image")

    def rewrite(self, text, lang, audience):
        return None                      # templates are already in the right language


# ---------------------------------------------------------------- Sarvam

def _nullable(t: str) -> dict:
    return {"type": [t, "null"]}


OWNER_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": ["purchase", "enquiry", "approve", "reject", "change", "price",
                                               "override", "status", "stop", "resume", "received", "help", "unknown"]},
        "material": _nullable("string"), "thickness_mm": _nullable("number"), "quantity": _nullable("number"),
        "unit": _nullable("string"), "order_ref": _nullable("string"), "buyer": _nullable("string"),
        "part": _nullable("string"), "pieces": _nullable("integer"), "kg_per_piece": _nullable("number"),
        "finish": _nullable("string"), "need_by": _nullable("string"), "target_price": _nullable("number"),
        "price": _nullable("number"), "reason": _nullable("string"), "confidence": {"type": "number"},
    },
    "required": ["intent", "confidence"],
}

SUPPLIER_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["quote", "accept", "decline", "counter", "confirm_yes", "confirm_no",
                                             "po_ack", "dispatched", "delivered", "other"]},
        "rate_per_ton": _nullable("number"), "gst_included": _nullable("boolean"), "freight": _nullable("number"),
        "freight_free": {"type": "boolean"}, "ex_works": {"type": "boolean"}, "loading": _nullable("number"),
        "credit_days": _nullable("integer"), "delivery_text": _nullable("string"), "delivery_date": _nullable("string"),
        "dispatch_date": _nullable("string"), "date_answer": {"type": ["string", "null"], "enum": ["ok", "no", None]},
        "confidence": {"type": "number"},
    },
    "required": ["kind", "confidence"],
}

class SarvamLLM:
    """Sarvam 105B over the Chat Completions API with JSON-schema structured output."""

    name = "Sarvam 105B"

    def __init__(self, api_key: str, base_url: str = "https://api.sarvam.ai", model: str = "sarvam-105b",
                 reasoning_effort: str | None = "low", client: httpx.Client | None = None, timeout: float = 45.0,
                 vision: "SarvamVision | None" = None):
        if not api_key:
            raise LLMError("SARVAM_API_KEY is not set")
        self.model = model
        self.reasoning_effort = None if reasoning_effort in ("", "none", "off", None) else reasoning_effort
        self.last_raw = ""
        self.url = base_url.rstrip("/") + "/v1/chat/completions"
        self.client = client or httpx.Client(timeout=timeout)
        self.headers = {"api-subscription-key": api_key, "Content-Type": "application/json"}
        self.last_usage: dict = {}
        self.vision = vision

    def _chat(self, messages: list[dict], schema: dict, name: str) -> dict:
        """One structured call. Strict JSON schema first; if Sarvam rejects the schema, JSON mode with the
        field list in the prompt. The raw reply is kept in last_raw so the setup page can show it."""
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": 2048,
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": name, "strict": True, "schema": _strict(schema)}},
            # Sarvam turns reasoning on unless reasoning_effort is sent, as null to turn it off
            "reasoning_effort": self.reasoning_effort,
        }
        last_error = None
        for attempt in range(3):
            try:
                r = self.client.post(self.url, headers=self.headers, json=body)
                if r.status_code in (429, 500, 502, 503) and attempt == 0:
                    time.sleep(1.0)
                    continue
                if r.status_code == 400 and body["response_format"]["type"] == "json_schema":
                    body = {**body, "response_format": {"type": "json_object"},
                            "messages": _with_field_list(messages, schema)}
                    last_error = LLMError(f"schema rejected: {r.text[:120]}")
                    continue
                if r.status_code >= 400:
                    raise LLMError(f"Sarvam {r.status_code}: {r.text[:200]}")
                data = r.json()
                self.last_usage = data.get("usage") or {}
                choice = data["choices"][0]
                content = choice["message"].get("content") or ""
                self.last_raw = content
                if not content.strip() and choice.get("finish_reason") == "length":
                    raise LLMError("Sarvam ran out of tokens while thinking; set SARVAM_REASONING_EFFORT=none")
                return _json_from(content)
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                last_error = exc
        raise LLMError(f"Sarvam call failed: {last_error}")

    def parse_owner(self, text, today, orders, buyers):
        system = (
            "You read WhatsApp messages from the owner of a small Indian factory to BhavSetu, the factory's "
            "purchase and quoting assistant. Messages may be typed or transcribed speech in Kannada, Hindi, Tamil, "
            "Telugu or English, often code-mixed and in Latin script. Return JSON only. "
            "Never invent a number that is not in the message. "
            f"Today is {today:%A}, {today.isoformat()}. Material keys: {', '.join(MATERIALS)}. "
            f"Open orders: {json.dumps([{k: o[k] for k in ('ref', 'customer', 'due')} for o in orders])}. "
            f"Known buyers: {', '.join(buyers)}. Intents: "
            "purchase = the owner needs raw material (set material key, quantity in tonnes with unit 't', "
            "order_ref to the matching order ref; 'beku', 'chahiye', 'venum', 'kavali' mean 'need'). "
            "enquiry = the owner forwards a buyer's request for a quote (set buyer, part, pieces, kg_per_piece, "
            "finish, need_by as YYYY-MM-DD, target_price per piece). "
            "price = the owner says at what price to send the quote ('send at 186', 'quote 190 kalsi'). "
            "override = the owner insists on sending a blocked quote, with a reason ('override: ...'). "
            "approve = go ahead with the recommendation ('ok', 'haan', 'go ahead', 'approve', 'sari'). "
            "reject = cancel this purchase ('cancel', 'beda', 'nahi chahiye'). "
            "change = choose a different supplier ('bere supplier', 'dusra', 'another one'). "
            "status = asks how things stand ('status', 'update', 'enu aaytu', 'kya hua', 'enna aachu'). "
            "stop = pause everything ('ruko', 'stop', 'nillisi', 'niruthu'). resume = continue after a pause. "
            "received = the material has arrived ('bandide', 'aa gaya', 'vandhuduchu', 'received'). "
            "help = asks what BhavSetu can do. unknown = anything else."
        )
        system += (' Example: {"intent": "purchase", "material": "ms_sheet", "thickness_mm": 2, "quantity": 2, '
                   '"unit": "t", "order_ref": "RAVI-0412", "confidence": 0.95}')
        out = self._chat([{"role": "system", "content": system}, {"role": "user", "content": text}],
                         OWNER_SCHEMA, "owner_intent")
        out = coerce_owner(out, today)
        intent = OwnerIntent.model_validate(out)
        if intent.order_ref and not any(o["ref"] == intent.order_ref for o in orders):
            match = next((o["ref"] for o in orders if o["customer"].lower() in intent.order_ref.lower()), None)
            intent.order_ref = match
        return intent

    def parse_supplier(self, text, today, pending):
        asked = {
            None: "We sent a request for quotation.",
            "confirm": f"We asked the supplier to confirm what we read from their message: {json.dumps(pending)}.",
            "counter": f"We asked for a better price and/or an earlier date: {json.dumps(pending)}.",
            "po": "We sent a purchase order and are waiting for acknowledgement, dispatch or delivery.",
        }[(pending or {}).get("type")]
        system = (
            "You read a raw-material supplier's WhatsApp reply to a small Indian factory. It may be typed, "
            "transcribed speech or text read from a photo, in any Indian language or code-mixed. Return JSON only. "
            f"Context: {asked} Today is {today:%A}, {today.isoformat()}. "
            "kind: quote = gives a price for our request; decline = cannot supply (no stock, 'illa', 'nahi'); "
            "accept = agrees to the price we asked for; counter = offers a different price or holds their old "
            "price; confirm_yes = says what we read is right; confirm_no = says it is wrong (put the corrected "
            "rate in rate_per_ton); po_ack = acknowledges our purchase order; dispatched = material has left or "
            "is loaded (vehicle number, 'gaadi nikal gayi'); delivered = material has reached us; other = anything "
            "else (greetings, 'call me'). Use accept/counter only when we asked for a better price, confirm_* only "
            "when we asked them to confirm, po_ack/dispatched/delivered only after a purchase order. "
            "date_answer: only when we asked for an earlier date: 'ok' if they agree to that date, 'no' if not; "
            "judge it separately from the price ('64,000 ok but 10 Dec not possible' = accept, date_answer no). "
            "rate_per_ton in rupees per tonne (convert a per-kg rate x1000; 'k' means thousand). "
            "gst_included: true only if the price includes GST ('incl GST', 'all inclusive'); false for '+ GST', "
            "'GST extra', 'GST alag'. freight_free: true if the supplier pays transport ('free delivery', 'freight "
            "our side', 'including freight'). ex_works: true for 'ex works', 'ex-godown', 'ex-wks' (we arrange "
            "transport). delivery_text: the delivery words exactly as written ('10 days', 'Friday', 'parso', "
            "'12th', 'within a week'); delivery_date: that date as YYYY-MM-DD. "
            "Set confidence below 0.9 if the rate, GST or freight is ambiguous. "
            "Never invent values that are not in the message. Use exactly these field names. Example for "
            "'Rs 63,500 per ton + GST, freight 3,000, delivery 12 Dec': "
            '{"kind": "quote", "rate_per_ton": 63500, "gst_included": false, "freight": 3000, '
            '"freight_free": false, "ex_works": false, "loading": null, "credit_days": null, '
            f'"delivery_text": "12 Dec", "delivery_date": "{today.year}-12-12", "dispatch_date": null, '
            '"date_answer": null, "confidence": 0.95}'
        )
        out = self._chat([{"role": "system", "content": system}, {"role": "user", "content": text}],
                         SUPPLIER_SCHEMA, "supplier_reply")
        out = coerce_supplier(out, today, pending)
        reply = SupplierReply.model_validate(out)
        if reply.rate is not None and not 1000 <= reply.rate <= 5_000_000:
            raise LLMError(f"implausible rate {reply.rate}")
        reply.freight = plausible_charge(reply.freight)
        reply.loading = plausible_charge(reply.loading)
        return reply

    def read_image(self, media):
        """Sarvam 105B reads text only; photos go to Sarvam Vision (Document AI)."""
        if media.get("ocr_text") and not media.get("bytes"):        # demo slip with a stored transcription
            return media["ocr_text"], float(media.get("ocr_confidence", 0.8))
        raw = media.get("bytes")
        if not raw:
            raise LLMError("no image bytes")
        if not self.vision:
            raise LLMError("photo reading needs Sarvam Vision")
        text = self.vision.read(raw, media.get("mime", "image/jpeg"), media.get("lang"))
        self.last_usage = {"vision_pages": 1}
        return text, PHOTO_CONFIDENCE

    def rewrite(self, text, lang, audience):
        system = (f"Rewrite this WhatsApp message to a {audience} in natural, polite {LANG_NAMES.get(lang, lang)}, "
                  "as an Indian trader would write it. Keep every number, date, PO number and rupee amount exactly. "
                  "Do not add any new facts, prices or promises. Return JSON with field text.")
        out = self._chat([{"role": "system", "content": system}, {"role": "user", "content": text}],
                         {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
                         "rewrite")
        return str(out["text"])


def _strict(schema: dict) -> dict:
    """Strict structured output wants every property listed as required and no extra properties;
    optional fields are already nullable."""
    return {**schema, "required": list(schema["properties"]), "additionalProperties": False}


def _with_field_list(messages: list[dict], schema: dict) -> list[dict]:
    fields = ", ".join(schema["properties"])
    extra = f" Reply with one JSON object with exactly these fields: {fields}."
    return [{**messages[0], "content": messages[0]["content"] + extra}, *messages[1:]]


RATE_KEYS = ("rate_per_ton", "rate_per_tonne", "rate_per_mt", "price_per_ton", "price_per_tonne", "rate",
             "price", "base_rate", "rate_per_t")
KG_RATE_KEYS = ("rate_per_kg", "price_per_kg")
ALIASES = {
    "freight": ("freight", "freight_charges", "freight_amount", "transport", "transport_charges", "transportation"),
    "loading": ("loading", "loading_charges", "loading_amount"),
    "gst_included": ("gst_included", "gst_inclusive", "includes_gst", "inclusive_of_gst"),
    "credit_days": ("credit_days", "credit", "credit_period", "payment_days"),
    "delivery_date": ("delivery_date", "delivery", "delivery_by", "expected_delivery"),
    "dispatch_date": ("dispatch_date", "dispatch"),
}
SUPPLIER_KINDS = {"quote", "accept", "decline", "counter", "confirm_yes", "confirm_no", "date_ok", "date_no",
                  "po_ack", "dispatched", "delivered", "other"}


def _flatten(out) -> dict:
    """Accept {"supplier_reply": {...}} as well as {...}; refuse an echoed schema."""
    if not isinstance(out, dict):
        raise LLMError("Sarvam did not return a JSON object")
    if out.get("type") == "object" and isinstance(out.get("properties"), dict):
        raise LLMError("Sarvam returned the schema instead of an answer")
    if len(out) == 1 and isinstance(next(iter(out.values())), dict):
        out = next(iter(out.values()))
    return {str(k).strip().lower().replace(" ", "_").replace("-", "_"): v for k, v in out.items()}


def to_number(value) -> float | None:
    """63500, "63,500", "₹63,500/-", "63.5k" -> a number; anything else -> None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(k\b)?", str(value).lower())
    if not m:
        return None
    number = float(m.group(1).replace(",", ""))
    return number * 1000 if m.group(2) else number


def _first_number(out: dict, keys) -> float | None:
    for k in keys:
        n = to_number(out.get(k))
        if n is not None:
            return n
    return None


def _iso_date(value, today):
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        found = first_date(str(value), today)
        return found.isoformat() if found else None


def coerce_supplier(out, today, pending) -> dict:
    """Map what the model returned onto SupplierReply, whatever it called the fields."""
    out = _flatten(out)
    rate = _first_number(out, RATE_KEYS)
    if rate is None:
        per_kg = _first_number(out, KG_RATE_KEYS)
        rate = per_kg * 1000 if per_kg is not None else None
    if rate is not None and 20 <= rate <= 400:            # a per-kg rate that wasn't converted
        rate *= 1000
    clean: dict = {"rate": rate}
    for field, keys in ALIASES.items():
        clean[field] = next((out[k] for k in keys if out.get(k) is not None), None)
    for field in ("freight", "loading"):
        clean[field] = to_number(clean[field])
    if clean["credit_days"] is not None:
        days = to_number(clean["credit_days"])
        clean["credit_days"] = int(days) if days is not None else None
    if clean["gst_included"] is None and out.get("gst_extra") is not None:
        clean["gst_included"] = not bool(out["gst_extra"])
    if isinstance(clean["gst_included"], str):
        clean["gst_included"] = clean["gst_included"].strip().lower() in ("true", "yes", "included", "inclusive")
    for field in ("delivery_date", "dispatch_date"):
        clean[field] = _iso_date(clean[field], today)
    if out.get("delivery_text"):                 # relative dates ('10 days', 'Friday') are worked out by code
        resolved = first_date(str(out["delivery_text"]), today)
        if resolved:
            clean["delivery_date"] = resolved.isoformat()
    kind = str(out.get("kind") or "").strip().lower()
    if kind in ("date_ok", "date_no"):
        out.setdefault("date_answer", "ok" if kind == "date_ok" else "no")
        ask = (pending or {}).get("ask_rate")
        kind = "accept" if rate is None or (ask and abs(rate - ask) < 1) else "counter"
    kind = {"quotation": "quote", "rate": "quote", "offer": "quote"}.get(kind, kind)
    if kind not in SUPPLIER_KINDS:
        kind = "quote" if rate is not None and not pending else "other"
    clean["kind"] = kind
    clean["freight_free"] = bool(out.get("freight_free"))
    clean["ex_works"] = bool(out.get("ex_works"))
    clean["date_answer"] = out.get("date_answer") if out.get("date_answer") in ("ok", "no") else None
    conf = to_number(out.get("confidence"))
    clean["confidence"] = min(1.0, conf) if conf is not None else 0.85
    return {k: v for k, v in clean.items() if v is not None}


def coerce_owner(out, today) -> dict:
    out = _flatten(out)
    for field in ("quantity", "thickness_mm", "kg_per_piece", "target_price", "price"):
        if field in out:
            out[field] = to_number(out[field])
    if out.get("pieces") is not None:
        n = to_number(out["pieces"])
        out["pieces"] = int(n) if n is not None else None
    if out.get("need_by"):
        out["need_by"] = _iso_date(out["need_by"], today)
    material = out.get("material")
    if material and material not in MATERIALS:
        out["material"] = match_material(str(material))
    intent = str(out.get("intent") or "unknown").strip().lower()
    out["intent"] = intent if intent in OWNER_SCHEMA["properties"]["intent"]["enum"] else "unknown"
    return {k: v for k, v in out.items() if v is not None}


def _json_from(content: str) -> dict:
    content = content.strip()
    fence = re.search(r"```(?:json)?\s*(.+?)```", content, re.S)
    if fence:
        content = fence.group(1)
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("no JSON object in reply")
    return json.loads(content[start:end + 1])


# ---------------------------------------------------------------- guardrail + fallback

_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numbers_in(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUM.findall(text)}


def numbers_preserved(original: str, rewritten: str) -> bool:
    """Every number in the template must survive the rewrite, and no new number may appear."""
    a, b = numbers_in(original), numbers_in(rewritten)
    return a == b


class ResilientLLM:
    def __init__(self, primary: LLM, fallback: LLM, tracer: Tracer):
        self.primary, self.fallback, self.tracer = primary, fallback, tracer
        self.name = primary.name

    def _call(self, method: str, *args, case_id=None):
        try:
            result = getattr(self.primary, method)(*args)
            usage = getattr(self.primary, "last_usage", {}) or {}
            if self.primary is not self.fallback:
                self.tracer("LLM", f"{self.primary.name} · {method}", _usage_text(usage), "llm",
                            case_id=case_id, data={"usage": usage})
            return result
        except Exception as exc:  # noqa: BLE001 - any failure falls back
            if self.primary is self.fallback:
                raise
            self.tracer("LLM", "fallback to offline parser", f"{self.primary.name} failed: {exc}"[:180],
                        "recovery", case_id=case_id)
            return getattr(self.fallback, method)(*args)

    COMMANDS = {"stop", "resume", "status", "approve", "reject", "change", "received", "help", "price", "override"}

    def parse_owner(self, *args, case_id=None):
        """Short commands ('ruko', 'status', 'approve') are recognised by rules, instantly and for free;
        anything longer goes to the language model, with the rules as a backstop."""
        if self.primary is self.fallback:
            return self._call("parse_owner", *args, case_id=case_id)
        try:
            rules = self.fallback.parse_owner(*args)
        except Exception:  # noqa: BLE001
            rules = None
        text = str(args[0]) if args else ""
        if rules and rules.intent in self.COMMANDS and len(text.split()) <= 8:
            self.tracer("LLM", "command recognised by rules", rules.intent, "llm", case_id=case_id)
            return rules
        intent = self._call("parse_owner", *args, case_id=case_id)
        if intent.intent in ("unknown", "help") and rules and rules.intent not in ("unknown", "help"):
            self.tracer("Guard", "used the rules' reading", f"model said {intent.intent}, rules said {rules.intent}",
                        "guard", case_id=case_id)
            return rules
        return intent

    def parse_supplier(self, *args, case_id=None):
        reply = self._call("parse_supplier", *args, case_id=case_id)
        if self.primary is self.fallback:
            return reply
        try:
            backup = self.fallback.parse_supplier(*args)
        except Exception:  # noqa: BLE001
            return reply
        filled = []
        for field in ("rate", "freight", "loading", "credit_days", "delivery_date", "gst_included", "date_answer"):
            if getattr(reply, field) is None and getattr(backup, field) is not None:
                setattr(reply, field, getattr(backup, field))
                filled.append(field)
        for flag in ("freight_free", "ex_works"):            # clear phrases the rules know for certain
            if getattr(backup, flag) and not getattr(reply, flag):
                setattr(reply, flag, True)
                filled.append(flag)
        if reply.kind == "other" and backup.kind != "other":
            reply.kind = backup.kind
            filled.append("kind")
        if filled:
            pending = args[2] if len(args) > 2 else None
            if reply.kind == "other" and reply.rate is not None and not pending:
                reply.kind = "quote"
            if "rate" in filled:
                reply.confidence = min(reply.confidence, 0.85)      # confirm a rate the model missed
            self.tracer("Guard", "filled gaps from offline parser", ", ".join(filled), "guard", case_id=case_id)
        return reply

    def read_image(self, media, case_id=None):
        return self._call("read_image", media, case_id=case_id)

    def rewrite(self, text: str, lang: str, audience: str, case_id=None) -> str:
        if self.primary is self.fallback:
            return text
        try:
            out = self.primary.rewrite(text, lang, audience)
        except Exception as exc:  # noqa: BLE001
            self.tracer("Guard", "kept template", f"rewrite failed: {exc}"[:160], "guard", case_id=case_id)
            return text
        if out and numbers_preserved(text, out):
            return out
        self.tracer("Guard", "number check failed", "LLM rewrite changed a number; sent the template instead",
                    "guard", case_id=case_id)
        return text


def _usage_text(usage: dict) -> str:
    if not usage:
        return "ok"
    if "vision_pages" in usage:
        return f"Sarvam Vision · {usage['vision_pages']} page"
    return f"{usage.get('prompt_tokens', 0)} in / {usage.get('completion_tokens', 0)} out tokens"
