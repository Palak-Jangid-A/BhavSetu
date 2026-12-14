# Telegram channel (fallback while WhatsApp is blocked)

Same agents, same Sarvam language logic. Only the send/receive layer differs. Telegram has no 24-hour window
and no templates, so nothing is ever "held": a message goes out as soon as the person has pressed **Start**.

## Setup (Windows, about 10 minutes)

1. **Bot.** In Telegram, message **@BotFather** → `/newbot` → copy the token. Keep it private.
2. **`.env`** (copy `.env.example` first). Fill in:
   ```
   TELEGRAM_BOT_TOKEN=<token>
   TELEGRAM_LINK_CODE=<any password>
   PUBLIC_BASE_URL=https://<your-ngrok-address>
   SARVAM_API_KEY=<your key>
   ```
   WhatsApp values can stay empty.
3. Start BhavSetu **from a new terminal**, then `ngrok http 8000` in a second one.
4. Open `https://<ngrok-address>/setup` and press the connect call (below), or run in PowerShell:
   ```
   Invoke-RestMethod -Method Post https://<ngrok-address>/api/setup/telegram-connect
   ```
   (add `-Headers @{"x-admin-key"="<key>"}` if you set `BHAVSETU_ADMIN_KEY`). You should get `ok: True` and your bot's username.
5. In Telegram open your bot, press **Start**. It replies with your Telegram ID and how to link.
6. Send `/link owner <TELEGRAM_LINK_CODE>`. Expect "Linked: this chat is now Manjunath (owner)".
7. Send `help`. BhavSetu answers in Kannada.

For a supplier on Telegram, that person presses Start in the same bot and sends `/link sup_b <code>`
(ids: see `seed.py`). Anything not linked stays simulated.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `telegram-connect` says "needs a public https address" | Open `/setup` through the ngrok address once, or set `PUBLIC_BASE_URL` |
| 401 on `/webhook/telegram` in ngrok | The webhook was set with an old secret. Run the connect call again |
| "No contact called ..." | Use an id from the list the bot shows |
| Bot silent after a restart of ngrok | The free address changed. Update `PUBLIC_BASE_URL`, run the connect call again |
| Token leaked | `/revoke` in BotFather, update `.env`, restart |
