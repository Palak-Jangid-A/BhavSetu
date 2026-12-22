"""WhatsApp Business Cloud API: send messages and templates, verify and parse the webhook.

Off until WHATSAPP_TOKEN and WHATSAPP_PHONE_NUMBER_ID are set.

Meta's rule: a business may send free-form messages only within 24 hours of the
person's last message. Outside that window only an approved template can be sent.
The Router (router.py) tracks the window per contact and picks free-form or template.
"""

from __future__ import annotations

import hashlib
import hmac
import re

import httpx

from .models import OutMessage

# Error codes the router reacts to (see Meta's error code reference)
REENGAGEMENT = 131047          # more than 24 hours since the person last wrote: send a template
NOT_ALLOWED_RECIPIENT = 131030 # test number: recipient not in the allowed list (max 5)
TEMPLATE_MISSING = 132001      # template name or language doesn't exist / not approved
TEMPLATE_PARAMS = 132000       # parameter count mismatch
TOKEN_EXPIRED = 190

INTERACTIVE_BODY_MAX = 1024
TEXT_MAX = 4096


class WhatsAppError(RuntimeError):
    def __init__(self, status: int, code: int | None, title: str, details: str = ""):
        self.status, self.code, self.title, self.details = status, code, title, details
        super().__init__(f"WhatsApp {status} · {code}: {title}" + (f" ({details})" if details else ""))


def normalize_phone(phone: str) -> str:
    """Digits only, with India's country code added to a bare 10-digit mobile number."""
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        digits = "91" + digits
    return digits


def template_param(value: str, limit: int = 120) -> str:
    """Template parameters may not contain new lines, tabs or more than four spaces in a row."""
    value = re.sub(r"[\r\n\t]+", " ", str(value))
    value = re.sub(r" {4,}", "   ", value).strip()
    return value[:limit] or "-"


class WhatsAppClient:
    def __init__(self, token: str, phone_number_id: str, version: str = "v24.0",
                 client: httpx.Client | None = None):
        self.base = f"https://graph.facebook.com/{version}"
        self.phone_number_id = phone_number_id
        self.headers = {"Authorization": f"Bearer {token}"}
        self.client = client or httpx.Client(timeout=20)

    # ---------- building payloads ----------
    def payloads_for(self, to: str, msg: OutMessage, text: str | None = None) -> list[dict]:
        """One message, or two when the text is too long to sit above reply buttons."""
        to = normalize_phone(to)
        text = msg.text if text is None else text
        if not msg.buttons:
            return [{"messaging_product": "whatsapp", "to": to, "type": "text",
                     "text": {"body": text[:TEXT_MAX], "preview_url": False}}]
        if len(text) <= INTERACTIVE_BODY_MAX:
            return [self._interactive(to, text, msg)]
        prompt = msg.payload.get("choose_prompt") or "Choose one"
        return [{"messaging_product": "whatsapp", "to": to, "type": "text",
                 "text": {"body": text[:TEXT_MAX], "preview_url": False}},
                self._interactive(to, prompt, msg)]

    def payload_for(self, to: str, msg: OutMessage) -> dict:
        return self.payloads_for(to, msg)[-1]

    @staticmethod
    def _interactive(to: str, body: str, msg: OutMessage) -> dict:
        return {
            "messaging_product": "whatsapp", "to": to, "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": body[:INTERACTIVE_BODY_MAX]},
                "action": {"buttons": [
                    {"type": "reply", "reply": {"id": b.id[:256], "title": b.title[:20]}}
                    for b in msg.buttons[:3]
                ]},
            },
        }

    @staticmethod
    def template_payload(to: str, name: str, lang: str, params: list[str]) -> dict:
        template: dict = {"name": name, "language": {"code": lang}}
        if params:
            template["components"] = [{"type": "body", "parameters": [
                {"type": "text", "text": template_param(p)} for p in params]}]
        return {"messaging_product": "whatsapp", "to": normalize_phone(to), "type": "template",
                "template": template}

    # ---------- sending ----------
    def post(self, payload: dict) -> str:
        r = self.client.post(f"{self.base}/{self.phone_number_id}/messages", headers=self.headers, json=payload)
        if r.status_code >= 400:
            raise _error(r)
        data = r.json()
        return (data.get("messages") or [{}])[0].get("id", "")

    def send(self, to: str, msg: OutMessage, text: str | None = None) -> list[str]:
        return [self.post(p) for p in self.payloads_for(to, msg, text)]

    def send_template(self, to: str, name: str, lang: str, params: list[str]) -> str:
        return self.post(self.template_payload(to, name, lang, params))

    # ---------- account checks (setup page) ----------
    def phone_info(self) -> dict:
        r = self.client.get(f"{self.base}/{self.phone_number_id}", headers=self.headers,
                            params={"fields": "display_phone_number,verified_name,quality_rating"})
        if r.status_code >= 400:
            raise _error(r)
        return r.json()

    def templates(self, waba_id: str) -> list[dict]:
        r = self.client.get(f"{self.base}/{waba_id}/message_templates", headers=self.headers,
                            params={"fields": "name,status,language,category", "limit": 200})
        if r.status_code >= 400:
            raise _error(r)
        return r.json().get("data", [])

    def ensure_subscribed(self, waba_id: str) -> tuple[list[str], bool, list[str]]:
        """Real messages reach only the app subscribed to the WhatsApp account, so (re)subscribe ours.
        Subscribing again is harmless. Returns (apps before, success, apps after)."""
        url = f"{self.base}/{waba_id}/subscribed_apps"

        def names() -> list[str]:
            r = self.client.get(url, headers=self.headers)
            if r.status_code >= 400:
                raise _error(r)
            out = []
            for app in r.json().get("data", []):
                info = app.get("whatsapp_business_api_data") or app
                out.append(str(info.get("name") or info.get("id") or "unnamed app"))
            return out

        before = names()
        r = self.client.post(url, headers=self.headers)
        if r.status_code >= 400:
            raise _error(r)
        return before, bool(r.json().get("success")), names()

    def download_media(self, media_id: str) -> tuple[bytes, str]:
        meta = self.client.get(f"{self.base}/{media_id}", headers=self.headers)
        if meta.status_code >= 400:
            raise _error(meta)
        info = meta.json()
        blob = self.client.get(info["url"], headers=self.headers)
        blob.raise_for_status()
        return blob.content, info.get("mime_type", "application/octet-stream")


def _error(r: httpx.Response) -> WhatsAppError:
    try:
        err = r.json().get("error", {})
    except ValueError:
        err = {}
    details = (err.get("error_data") or {}).get("details", "")
    return WhatsAppError(r.status_code, err.get("code"), err.get("message") or r.text[:200], details)


def verify_signature(app_secret: str, raw_body: bytes, header: str | None) -> bool:
    """Check Meta's X-Hub-Signature-256 header. Skipped only when no app secret is configured."""
    if not app_secret:
        return True
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])


def parse_webhook(body: dict) -> list[dict]:
    """Flatten a webhook payload into inbound events: {from, id, kind, text, media_id, mime, button_id}."""
    events = []
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            for m in change.get("value", {}).get("messages", []) or []:
                kind = m.get("type")
                ev = {"from": m.get("from", ""), "id": m.get("id"), "kind": "text", "text": "",
                      "media_id": None, "mime": None, "button_id": None}
                if kind == "text":
                    ev["text"] = m.get("text", {}).get("body", "")
                elif kind == "audio":
                    ev.update(kind="voice", media_id=m["audio"]["id"], mime=m["audio"].get("mime_type"))
                elif kind == "image":
                    ev.update(kind="image", media_id=m["image"]["id"], mime=m["image"].get("mime_type"),
                              text=m["image"].get("caption", ""))
                elif kind == "document" and str(m.get("document", {}).get("mime_type", "")).startswith("image/"):
                    ev.update(kind="image", media_id=m["document"]["id"], mime=m["document"].get("mime_type"),
                              text=m["document"].get("caption", ""))
                elif kind == "interactive":
                    reply = m.get("interactive", {}).get("button_reply") or m.get("interactive", {}).get("list_reply") or {}
                    ev.update(kind="button", button_id=reply.get("id"), text=reply.get("title", ""))
                elif kind == "button":
                    ev.update(kind="button", button_id=m.get("button", {}).get("payload"),
                              text=m.get("button", {}).get("text", ""))
                else:
                    ev["text"] = f"[unsupported {kind} message]"
                events.append(ev)
    return events


def parse_statuses(body: dict) -> list[dict]:
    """Delivery receipts: {wa_id, status, recipient, error_code, error}."""
    out = []
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            for st in change.get("value", {}).get("statuses", []) or []:
                errors = st.get("errors") or []
                first = errors[0] if errors else {}
                detail = (first.get("error_data") or {}).get("details") or first.get("message") or ""
                out.append({"wa_id": st.get("id", ""), "status": st.get("status", ""),
                            "recipient": st.get("recipient_id", ""), "error_code": first.get("code"),
                            "error": (first.get("title") or "") + (f": {detail}" if detail else "")})
    return out
