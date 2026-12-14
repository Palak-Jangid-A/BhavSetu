"""Telegram channel tests. No network: all HTTP goes to a mock transport."""

from __future__ import annotations

import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from bhavsetu.agent.models import Button, OutMessage
from bhavsetu.agent.telegram import TelegramClient, parse_update, verify_secret

OWNER_CHAT = "555000111"


class FakeTelegram:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        body = json.loads(request.content) if request.content else {}
        self.calls.append((method, body))
        if method == "getMe":
            return httpx.Response(200, json={"ok": True, "result": {"username": "bhavsetu_demo_bot"}})
        if method == "getWebhookInfo":
            return httpx.Response(200, json={"ok": True, "result": {"url": "https://x.ngrok-free.app/webhook/telegram",
                                                                     "pending_update_count": 0}})
        if method == "sendMessage":
            return httpx.Response(200, json={"ok": True, "result": {"message_id": len(self.calls)}})
        return httpx.Response(200, json={"ok": True, "result": True})

    def client(self) -> TelegramClient:
        return TelegramClient("TOKEN", client=httpx.Client(transport=httpx.MockTransport(self.handler)))

    def sent(self) -> list[dict]:
        return [b for m, b in self.calls if m == "sendMessage"]


def text_update(chat_id: str, text: str, update_id: int = 1) -> dict:
    return {"update_id": update_id, "message": {"message_id": 1, "chat": {"id": int(chat_id), "type": "private"},
                                                "from": {"first_name": "Manjunath"}, "text": text}}


@pytest.fixture
def tg_api(tmp_path, monkeypatch):
    monkeypatch.setenv("BHAVSETU_DB", str(tmp_path / "tg.db"))
    monkeypatch.setenv("BHAVSETU_LLM", "mock")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "TOKEN")
    monkeypatch.setenv("TELEGRAM_LINK_CODE", "letmein")
    monkeypatch.setenv("BHAVSETU_ADMIN_KEY", "secret")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://x.ngrok-free.app")
    for k in ("WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "TELEGRAM_WEBHOOK_SECRET", "BHAVSETU_TELEGRAM_LINKS"):
        monkeypatch.delenv(k, raising=False)
    from bhavsetu.agent import app as app_module
    fake = FakeTelegram()
    with TestClient(app_module.app) as client:
        w = app_module.world
        w.telegram = w.router.telegram = fake.client()
        yield client, w, fake


def post(client, w, update):
    from bhavsetu.agent.app import telegram_secret
    return client.post("/webhook/telegram", json=update,
                       headers={"X-Telegram-Bot-Api-Secret-Token": telegram_secret(w)})


def wait_for(cond, seconds=3.0):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


# ---------------------------------------------------------------- unit

def test_parse_text_voice_photo_and_button():
    assert parse_update(text_update(OWNER_CHAT, "hi"))["text"] == "hi"
    voice = {"update_id": 2, "message": {"chat": {"id": 1, "type": "private"}, "voice": {"file_id": "F1"}}}
    assert parse_update(voice)["kind"] == "voice" and parse_update(voice)["mime"] == "audio/ogg"
    photo = {"update_id": 3, "message": {"chat": {"id": 1, "type": "private"}, "caption": "rate card",
                                         "photo": [{"file_id": "S", "file_size": 10}, {"file_id": "L", "file_size": 99}]}}
    ev = parse_update(photo)
    assert ev["kind"] == "image" and ev["file_id"] == "L" and ev["text"] == "rate card"
    cb = {"update_id": 4, "callback_query": {"id": "c1", "data": "approve",
                                              "message": {"chat": {"id": 1, "type": "private"}}}}
    ev = parse_update(cb)
    assert ev["kind"] == "button" and ev["button_id"] == "approve" and ev["callback_id"] == "c1"


def test_group_chats_are_ignored():
    group = {"update_id": 5, "message": {"chat": {"id": -100, "type": "group"}, "text": "hi"}}
    assert parse_update(group) is None


def test_buttons_become_an_inline_keyboard():
    msg = OutMessage(contact_id="owner", text="Approve?", buttons=[Button(id="approve", title="Approve"),
                                                                   Button(id="reject", title="Reject")])
    payload = TelegramClient.payload_for(123, msg)
    rows = payload["reply_markup"]["inline_keyboard"]
    assert [r[0]["callback_data"] for r in rows] == ["approve", "reject"]


def test_secret_check():
    assert verify_secret("s3", "s3")
    assert not verify_secret("s3", "wrong") and not verify_secret("s3", None) and not verify_secret("", "")


# ---------------------------------------------------------------- app level

def test_webhook_rejects_a_wrong_secret(tg_api):
    client, w, _ = tg_api
    r = client.post("/webhook/telegram", json=text_update(OWNER_CHAT, "hi"),
                    headers={"X-Telegram-Bot-Api-Secret-Token": "nope"})
    assert r.status_code == 401


def test_unlinked_chat_is_told_its_id(tg_api):
    client, w, fake = tg_api
    assert post(client, w, text_update(OWNER_CHAT, "hello")).status_code == 200
    assert wait_for(lambda: fake.sent())
    assert OWNER_CHAT in fake.sent()[-1]["text"]


def test_link_then_message_flows_and_replies_on_telegram(tg_api):
    client, w, fake = tg_api
    post(client, w, text_update(OWNER_CHAT, "/link owner wrongcode", 1))
    assert wait_for(lambda: fake.sent())
    assert w.store.contact("owner").channel == "sim"                       # wrong code: not linked

    post(client, w, text_update(OWNER_CHAT, "/link owner letmein", 2))
    assert wait_for(lambda: w.store.contact("owner").channel == "telegram")
    assert w.store.contact_by_telegram(OWNER_CHAT).id == "owner"

    before = len(fake.sent())
    post(client, w, text_update(OWNER_CHAT, "help", 3))
    assert wait_for(lambda: len(fake.sent()) > before)
    assert fake.sent()[-1]["chat_id"] == OWNER_CHAT                          # BhavSetu answered in the chat
    msgs = w.store.messages("owner")
    assert any(m["direction"] == "in" and m["text"] == "help" for m in msgs)
    assert any(m["direction"] == "out" and m["status"] == "sent" for m in msgs)


def test_slash_command_works_like_plain_text(tg_api):
    client, w, fake = tg_api
    post(client, w, text_update(OWNER_CHAT, "/link owner letmein", 1))
    assert wait_for(lambda: w.store.contact("owner").channel == "telegram")
    before = len(fake.sent())
    post(client, w, text_update(OWNER_CHAT, "/help", 2))
    assert wait_for(lambda: len(fake.sent()) > before)
    assert any(m["direction"] == "in" and m["text"] == "help" for m in w.store.messages("owner"))


def test_duplicate_update_is_handled_once(tg_api):
    client, w, fake = tg_api
    post(client, w, text_update(OWNER_CHAT, "/link owner letmein", 1))
    assert wait_for(lambda: w.store.contact("owner").channel == "telegram")
    post(client, w, text_update(OWNER_CHAT, "help", 7))
    assert wait_for(lambda: any(m["text"] == "help" for m in w.store.messages("owner")))
    n = len(w.store.messages("owner"))
    post(client, w, text_update(OWNER_CHAT, "help", 7))                      # Telegram retried the same update
    time.sleep(0.4)
    assert len(w.store.messages("owner")) == n


def test_setup_connect_sets_the_webhook(tg_api):
    client, w, fake = tg_api
    r = client.post("/api/setup/telegram-connect", headers={"x-admin-key": "secret"}).json()
    assert r["ok"] and r["bot"] == "bhavsetu_demo_bot"
    set_hook = next(b for m, b in fake.calls if m == "setWebhook")
    assert set_hook["url"] == "https://x.ngrok-free.app/webhook/telegram" and set_hook["secret_token"]


def test_setup_connect_needs_an_https_address(tg_api, monkeypatch):
    client, w, _ = tg_api
    w.settings.public_base_url = ""
    w.store.kv_set("public_base_url", None)
    r = client.post("/api/setup/telegram-connect", headers={"x-admin-key": "secret"}).json()
    assert not r["ok"] and "https" in r["detail"]
