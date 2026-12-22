# BhavSetu handoff: where the live WhatsApp setup stands

Written 13 Dec 2026, describing the state on 10 Dec. Update anything that has changed since.

> **22 Dec update:** supplier scorecards, payments (terms, check at the gate, payment sheet, UTR, fraud guard), buyer advance and MSMED Act reminders, and icons in place of emojis were added for the final. See [`whats-new.md`](whats-new.md). Tests now: 104 pass.

## What BhavSetu is

BhavSetu is our Tech4Bharat 2026 prototype for problem 4.1: small factories overpay for raw material and quote orders at a loss. AI agents on WhatsApp ask suppliers for quotes in their own language, pick the best supplier on landed cost plus delivery risk, negotiate within the owner's limits, and block loss-making quotes. Python/FastAPI backend, Sarvam AI for language, WhatsApp Cloud API, and a web console. The code is in `bhavsetu-prototype.zip`. Start with `README.md`, then `docs/go-live.md`.

**Run it on Windows:** in the project folder, run `powershell -ExecutionPolicy Bypass -File .\run.ps1`, then open http://localhost:8000. The setup page is at `/setup`. Tests: `cd backend` then `.\.venv\Scripts\python -m pytest -q` (77 pass).

## What works (checked 10 Dec)

- **Sarvam:** the key works, and the setup page's *Test Sarvam* reads a quote correctly in about 3.5 s. On held-out test messages, the app reads 22 of 23 messages fully right and every rate correctly (see `docs/accuracy.md`).
- **Tunnel:** ngrok, free plan, with a fixed address. Run it as `ngrok http 8000`.
- **Meta app "BhavSetu":** created with the "Connect with customers through WhatsApp" use case.
  - The webhook is verified and the `messages` field is subscribed.
  - The app is published (Live), using the `/privacy` page BhavSetu serves.
  - The WhatsApp account is subscribed to the BhavSetu app.
- **Receiving real WhatsApp messages works.** A "help" sent from the owner's phone arrived (`POST /webhook/whatsapp 200` in ngrok), was linked to *Manjunath (owner)* on `/setup`, was understood, and BhavSetu wrote the right Kannada reply.

## Where we're stuck

**BhavSetu can't send anything on WhatsApp.** Every reply fails with error **131031, "Business Account locked: Business account has been locked."**

Meta's Business Support Home (business.facebook.com/business-support-home) shows the **Test Messaging Account** as **Account restricted, duration permanent**: *"Before you can begin messaging, you will need to verify your business."* The restrictions are:
- can't start conversations;
- can't respond to messages;
- can't add phone numbers.

This is Meta's rule for this business portfolio, not a bug in BhavSetu. Asking for a review won't lift it; only business verification does.

## Options (agreed order)

1. **Teammate's own Meta account (try first).** Use an established Facebook account and complete the business portfolio details. Before doing anything else, check Business Support Home for the same restriction. If the account is clear, follow the checklist below.
2. **Mentor's verified business.** Ask Mr Lakshmeesh whether a registered business he works with could host the test app and add us as developers. Only with their agreement.
3. **Verify our own business.** This needs documents for a registered business in its legal name (e.g. GST or company registration). It takes days. Never use documents of a business we don't represent.
4. **Telegram fallback for the live demo** (not built yet). It's free and needs no verification. WhatsApp stays the production channel.

## Checklist for a new Meta account

1. On developers.facebook.com, create an app with the **Connect with customers through WhatsApp** use case.
2. Go to **Use cases → Customize → Step 1. Try it out**:
   - press **Generate token**;
   - copy the **Phone Number ID** and the **Messaging account ID** (that's the business account ID);
   - add each phone under **Recipient** (each one confirms a code).
3. **Check Business Support Home for "Account restricted" now**, before going further.
4. Copy `.env.example` to `.env` and fill in these values:

   ```
   WHATSAPP_TOKEN
   WHATSAPP_PHONE_NUMBER_ID
   WHATSAPP_BUSINESS_ACCOUNT_ID
   WHATSAPP_APP_SECRET            (App settings → Basic)
   WHATSAPP_VERIFY_TOKEN          (any password)
   WHATSAPP_GRAPH_VERSION=v25.0
   PUBLIC_BASE_URL=https://<your-ngrok-address>
   SARVAM_API_KEY
   SARVAM_REASONING_EFFORT=none
   ```

5. Start BhavSetu **from a new terminal**, then run `ngrok http 8000` in a second one.
6. Open `https://<ngrok-address>/setup` and press **Check connection**.
7. Set up the webhook in Meta under **Use cases → Customize → Configuration** (or **Webhooks**):
   - paste the Callback URL and verify token from `/setup`;
   - press **Verify and save**;
   - subscribe to **messages**.
8. On `/setup`, press **Check that real messages can arrive**. This step is essential: it subscribes our app to the WhatsApp account. Without it, messages go to Meta's own "WA DevX Webhook Events 1P App" instead.
9. In **App settings → Basic**, fill in:
   - **Privacy Policy URL** and **User data deletion**: `https://<ngrok-address>/privacy`;
   - a **category**;
   - the **App icon**: `bhavsetu-app-icon-1024.png`.

   Then go to **Publish → Go live**; the button is at the bottom right of the page.
10. Send **hi** from your phone. ngrok should show `POST /webhook/whatsapp 200`. Link the number on `/setup`, send **help**, and expect a Kannada reply.

## Problems we already hit, and the fixes

| Symptom | Fix |
|---|---|
| `run.ps1` "is not digitally signed" | Run `Unblock-File .\run.ps1`, or use `powershell -ExecutionPolicy Bypass -File .\run.ps1` |
| "No module named uvicorn" | The install was half-finished. Delete `backend\.venv` and run `run.ps1` again |
| `.\.venv\Scripts\python` not found | Run it from inside the `backend` folder |
| A `.env` change is ignored | VS Code terminals keep old copies of `.env` values. Open a new terminal. If a value is still wrong, check `$env:NAME` |
| ngrok shows `-> localhost:8080` | It must be `ngrok http 8000` |
| Phone messages don't reach BhavSetu, but Meta's Test button works | The app isn't subscribed to the WhatsApp account (press the `/setup` button), or the app is still in Development mode (publish it) |
| Error 131030 | That phone isn't in the test number's Recipient list |
| Error 131031 | The business account is restricted; see "Where we're stuck" |
| Error 190 | The access token expired. Generate a new one, or make a permanent system-user token (`docs/go-live.md`, Part G) |

## Keep secrets out of chats and documents

Never paste the contents of `.env`, the access token, the app secret or the Sarvam key into a chat, a document or a screenshot. Each teammate uses their own tokens.

## Starting a new Claude chat

Attach `bhavsetu-prototype.zip` and this file, then paste:

> I'm continuing work on BhavSetu, our Tech4Bharat hackathon prototype. The attached handoff explains what works and where we're stuck: Meta restricted our WhatsApp test account (error 131031, business verification required). I'm on Windows with VS Code. Help me with [option 1: setting up my own Meta account / option 4: adding a Telegram channel / …], step by step, checking each step before the next.
