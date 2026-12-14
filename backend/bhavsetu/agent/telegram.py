"""Telegram Bot API: send messages, parse webhook updates, register the webhook.

Off until TELEGRAM_BOT_TOKEN is set. Free, and needs no business verification.
Unlike WhatsApp there is no 24-hour window and no templates: a bot can message anyone
who has pressed Start, at any time.
"""

from __future__ import annotations

import hmac

import httpx

from .models import OutMessage

TEXT_MAX = 4096
BUTTON_TITLE_MAX = 64


class TelegramError(RuntimeError):
    def __init__(self, status: int, code: int | None, description: str):
        self.status, self.code, self.description = status, code, description
        super().__init__(f"Telegram {status} · {code}: {description}")


class TelegramClient:
    def __init__(self, token: str, client: httpx.Client | None = None):
        self.base = f"https://api.telegram.org/bot{token}"
        self.file_base = f"https://api.telegram.org/file/bot{token}"
        self.client = client or httpx.Client(timeout=20)

    # ---------- building payloads ----------
    @staticmethod
    def payload_for(chat_id: str | int, msg: OutMessage, text: str | None = None) -> dict:
        text = (msg.text if text is None else text)[:TEXT_MAX]
        payload: dict = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
        if msg.buttons:
            # One button per row; callback_data may hold at most 64 bytes
            payload["reply_markup"] = {"inline_keyboard": [
                [{"text": b.title[:BUTTON_TITLE_MAX], "callback_data": b.id[:64]}] for b in msg.buttons[:8]]}
        return payload

    # ---------- calling the API ----------
    def call(self, method: str, **params) -> dict:
        r = self.client.post(f"{self.base}/{method}", json=params)
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code >= 400 or not data.get("ok"):
            raise TelegramError(r.status_code, data.get("error_code"), data.get("description") or r.text[:200])
        return data.get("result") or {}

    def send(self, chat_id: str | int, msg: OutMessage, text: str | None = None) -> list[str]:
        result = self.call("sendMessage", **self.payload_for(chat_id, msg, text))
        return [f"tg:{chat_id}:{result.get('message_id', '')}"]

    def send_plain(self, chat_id: str | int, text: str) -> None:
        self.call("sendMessage", chat_id=chat_id, text=text[:TEXT_MAX])

    def answer_callback(self, callback_id: str) -> None:
        """Stops the spinner on a pressed button."""
        self.call("answerCallbackQuery", callback_query_id=callback_id)

    # ---------- setup page checks ----------
    def me(self) -> dict:
        return self.call("getMe")

    def set_webhook(self, url: str, secret: str) -> dict:
        return self.call("setWebhook", url=url, secret_token=secret,
                         allowed_updates=["message", "callback_query"], drop_pending_updates=True)

    def webhook_info(self) -> dict:
        return self.call("getWebhookInfo")

    # ---------- media ----------
    def download_file(self, file_id: str) -> tuple[bytes, str]:
        info = self.call("getFile", file_id=file_id)
        blob = self.client.get(f"{self.file_base}/{info['file_path']}")
        blob.raise_for_status()
        return blob.content, info.get("file_path", "")


def verify_secret(expected: str, header: str | None) -> bool:
    """Telegram echoes the secret given to setWebhook in X-Telegram-Bot-Api-Secret-Token."""
    if not expected:
        return False
    return hmac.compare_digest(expected, header or "")


def parse_update(update: dict) -> dict | None:
    """Flatten one update into {chat_id, id, kind, text, file_id, mime, button_id, callback_id, name}.
    Returns None for update types we ignore (group chats, edits, stickers...)."""
    cb = update.get("callback_query")
    if cb:
        msg = cb.get("message") or {}
        chat = msg.get("chat") or {}
        if chat.get("type") != "private":
            return None
        return {"chat_id": str(chat.get("id", "")), "id": f"cb:{cb.get('id')}", "kind": "button",
                "text": "", "file_id": None, "mime": None, "button_id": cb.get("data"),
                "callback_id": cb.get("id"), "name": _name(cb.get("from") or {})}
    m = update.get("message")
    if not m or (m.get("chat") or {}).get("type") != "private":
        return None
    ev = {"chat_id": str(m["chat"]["id"]), "id": f"tg:{update.get('update_id')}", "kind": "text", "text": "",
          "file_id": None, "mime": None, "button_id": None, "callback_id": None, "name": _name(m.get("from") or {})}
    if "text" in m:
        ev["text"] = m["text"]
    elif "voice" in m:
        ev.update(kind="voice", file_id=m["voice"]["file_id"], mime=m["voice"].get("mime_type", "audio/ogg"))
    elif "audio" in m:
        ev.update(kind="voice", file_id=m["audio"]["file_id"], mime=m["audio"].get("mime_type", "audio/mpeg"))
    elif "photo" in m:
        biggest = max(m["photo"], key=lambda p: p.get("file_size", 0) or p.get("width", 0))
        ev.update(kind="image", file_id=biggest["file_id"], mime="image/jpeg", text=m.get("caption", ""))
    elif "document" in m and str(m["document"].get("mime_type", "")).startswith("image/"):
        ev.update(kind="image", file_id=m["document"]["file_id"], mime=m["document"]["mime_type"],
                  text=m.get("caption", ""))
    else:
        ev["text"] = "[unsupported message type]"
    return ev


def _name(user: dict) -> str:
    return " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x) or user.get("username", "")
