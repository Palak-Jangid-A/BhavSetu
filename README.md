# BhavSetu prototype

BhavSetu is a set of AI agents that help a small factory **buy raw material right** and **quote orders without losing money**, working over Telegram in the owner's own language. The agents sit behind one message router, so the same logic also runs on WhatsApp once a verified business number is available (see [WhatsApp status](#whatsapp-status)).

The problem statement is Tech4Bharat 2026, Manufacturing & Industry, 4.1: *Small factories overpay for raw material and quote orders at a loss.*

The owner sends one Kannada voice note: "Need 2 tonnes of 2 mm MS sheet for the Ravi Engineering order." BhavSetu then:

1. Plans the purchase and works out the need-by date from the customer's due date.
2. Sends requests for quotation (RFQs) to four suppliers, each in their own language (Kannada, Tamil, Hindi, English).
3. Reads the replies, whether typed, a Tamil voice note, or a photo of a handwritten rate slip. When a reading is uncertain, it asks the supplier to confirm rather than guess.
4. Reminds the supplier who doesn't answer, then moves on without them.
5. Ranks the quotes on **landed cost plus the expected cost of a late delivery**, so it recommends the option that is best for the factory, not just the cheapest.
6. Negotiates within limits the owner set. It never reveals one supplier's price to another.
7. Asks the owner to approve. **Nothing is ordered without the owner's tap.**
8. Sends the purchase order and watches the dispatch. If the supplier goes quiet, it alerts the owner and offers the backup supplier.
9. Updates the supplier's on-time scorecard when the material arrives.

Then the owner forwards a buyer's enquiry for 500 brackets at ₹170 each. BhavSetu prices the job from the material it just bought and **blocks the quote, because ₹170 loses ₹979**. It also shows the lowest safe price. The owner can still override, with a reason that is logged.

Every rupee is computed by deterministic, unit-tested engines. The language model only reads and writes language, and a guardrail rejects any rewrite that changes a number.

It runs in two modes. In **simulation**, everyone is played by scripted personas, which needs no keys at all. In **live mode**, the people you choose (say the owner and two suppliers) are real phones on Telegram, and the rest stay simulated. [`docs/telegram.md`](docs/telegram.md) has the step-by-step guide.

---

## The agents

| Agent | Job |
|---|---|
| **Munim** | The coordinator. Receives every message, works out who sent it and what it means, routes it to the right case, and runs the timers (reminders, dispatch watch). |
| **Kharid** | The buyer. Runs a purchase from the owner's request to received goods. |
| **Lagat** | The margin guard. Prices a buyer's enquiry and runs Loss Guard before anything is sent. |

Sarvam 105B (language), Saaras (voice) and Vision (photos) are tools the agents call, not agents themselves. The money engines are plain Python functions.

---

## Run it

You need **Python 3.10 or newer**. ffmpeg is optional; it converts and splits real voice notes.

**Windows (PowerShell)**

```powershell
cd bhavsetu-prototype
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

**macOS / Linux**

```bash
cd bhavsetu-prototype
./run.sh
```

The script creates a virtual environment, installs the dependencies and starts the server. Open **http://localhost:8000**. Leave that window running; the server stops when you close it or press `Ctrl+C`.

To start it by hand instead:

```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn bhavsetu.agent.app:app --port 8000
```

**Run the tests** (88 tests, a few seconds, no network needed; Sarvam, Telegram and Meta are replaced by mock servers):

```bash
cd backend
pip install pytest
python -m pytest -q
```

---

## The console

The console has three columns.

| Column | What it shows |
|---|---|
| **Owner's chat** (left) | The owner's chat with BhavSetu, with tap-to-reply buttons for Approve, Change and Reject. When the owner is linked to a real Telegram chat, replies go to that phone too. |
| **Case board** (middle) | The current case. For a purchase, each supplier gets a lane showing rate, landed cost plus delay risk, and a delivery ruler against the need-by date. For a quote, it shows the cost build-up and the Loss Guard scale. Underneath are the suppliers' and buyer's chats. |
| **What the agents are doing** (right) | A live trace of every plan, tool call, engine result, recovery step, guardrail and approval, with filters for plan, language, engines, recovery, guardrail and approval. |

Header controls:

- **+1 hour / +1 day / Next event** move the business clock. *Next event* jumps straight to the next dispatch or delivery.
- **Suppliers reply automatically** turns the scripted supplier personas on or off. Turn it off to type supplier replies yourself.
- **Kaveri goes quiet after PO** makes the chosen supplier stop answering after the purchase order, to show the dispatch watch and the switch to the backup supplier.
- **English gloss** shows or hides the English translation under each message.
- **Language: Sarvam 105B** shows which reader is active (or the offline parser when no key is set).
- **Reset demo** starts again from a fresh day. Telegram links are kept.
- **Setup** opens the setup page (admin only; it shows account details, so keep it off screen when presenting).
- When contacts are linked to real chats, the header shows how many are live, and each message to a real chat shows ✓ sent or ⚠ not delivered.

---

## Demo script (about 4 minutes)

| # | Do this | What to point out |
|---|---|---|
| 1 | Click **🎤 Owner voice note (Kannada)**. | The plan appears in the trace. Need-by is the customer due date minus production days minus buffer. |
| 2 | Watch the supplier tabs fill up (about 30 s). | Each RFQ is in the supplier's language. Kaveri replies with a Tamil voice note and Ganesh with a photo of a handwritten slip. The photo was read at 0.82 confidence, below 0.9, so BhavSetu asks Ganesh to confirm. Bharat never answers: it gets one reminder and the agent moves on with three quotes. |
| 3 | Look at the case board. | Ganesh is cheapest on paper but arrives after the need-by date. Lakshmi is cheaper than Kaveri but late 40% of the time, which is worth about ₹9,600 of risk on this order. Kaveri is countered from ₹65,000 down to ₹64,500 and accepts. Lakshmi refuses an earlier date. |
| 4 | Tap **Approve Kaveri** in the owner's chat. | The PO goes out (open it from the link). The two suppliers not chosen get a polite "not this time". |
| 5 | Click **Next event** twice. | Dispatch, then delivery. Tap **Received ✓**. The scorecard updates: Kaveri is now on time 19 of 21. |
| 6 | Click **📨 Forward buyer enquiry**. | The quote is priced from the landed material cost of the PO just placed (₹66.75/kg), not a guess. The proposed price is ₹193. |
| 7 | Click **✍️ Send quote at ₹170**. | **Loss Guard blocks it.** ₹170 loses ₹979, and the lowest safe price is ₹185.71. Type `override: strategic customer, first order` to send anyway (the reason is logged), or tap **Send at ₹186**. |
| 8 | Optional: reset, tick **Kaveri goes quiet after PO**, and repeat steps 1, 4 and 5. | On dispatch day the agent pings Kaveri. At noon on the promised day it alerts the owner and offers **Order from backup**. |

You can also type as any party, for example `status`, `ruko` (pause everything), `resume`, or a supplier reply such as `Rs 63,000 per ton + GST, freight 3,000, delivery in 10 days`. If you send `ruko` or `stop` during rehearsal, send `resume` (or press **Reset demo**) before the real run.

---

## Go live on Telegram

Telegram is free and needs no business verification. A bot can message anyone who has pressed **Start**, at any time, so there is no 24-hour window and no message templates. The full guide is [`docs/telegram.md`](docs/telegram.md). In short:

1. **Create the bot.** In Telegram, message **@BotFather**, send `/newbot`, and copy the token. Keep it private. If it leaks, send `/revoke` to BotFather.
2. **Fill in `.env`** (copy `.env.example` first):

   ```
   TELEGRAM_BOT_TOKEN=<token from BotFather>
   TELEGRAM_LINK_CODE=<any password you choose>
   PUBLIC_BASE_URL=https://<your-ngrok-address>
   SARVAM_API_KEY=<your Sarvam key>
   ```

3. **Start BhavSetu from a new terminal**, then start a tunnel in a second window: `ngrok http 8000`. Copy the `https://...` address from the `Forwarding` line. It must point to `localhost:8000`. Put it in `PUBLIC_BASE_URL` and restart BhavSetu if you changed it.
4. **Connect the webhook.** In a third PowerShell window, with your real ngrok address:

   ```powershell
   $u = "https://<your-ngrok-address>"
   Invoke-RestMethod -Method Post "$u/api/setup/telegram-connect"
   ```

   Add `-Headers @{"x-admin-key"="<your key>"}` if you set `BHAVSETU_ADMIN_KEY`. You should see `ok : True` and your bot's username.
5. **Link a chat to a contact.** In Telegram, open your bot, press **Start**, then send `/link owner <your TELEGRAM_LINK_CODE>`. Send `help` and expect a Kannada reply.

Each person needs their own Telegram account, and one chat can be one contact. Contact ids to link:

| Id | Who | Language |
|---|---|---|
| `owner` | Manjunath (owner) | Kannada |
| `sup_a` | Sri Lakshmi Steels | Kannada |
| `sup_b` | Kaveri Metals | Tamil |
| `sup_c` | Ganesh Trading Co | Hindi |
| `sup_d` | Bharat Steel Traders | English |
| `sup_e` | Shree Balaji Metals (backup) | Kannada |
| `buyer_ravi` | Ravi Engineering (purchase) | English |

Anything not linked stays simulated. You can also link chats without typing `/link`, using `BHAVSETU_TELEGRAM_LINKS` (see Settings).

**Troubleshooting**

| Symptom | Fix |
|---|---|
| `localhost refused to connect` | BhavSetu is not running. Start `run.ps1` and leave that window open. |
| `502 Bad Gateway` from ngrok | BhavSetu stopped, or ngrok points to the wrong port. It must be `ngrok http 8000`. |
| "needs a public https address" | Set `PUBLIC_BASE_URL`, or open `/setup` once through the ngrok address. |
| `401` on `/webhook/telegram` | Run the connect command again. |
| ngrok address changed | Update `PUBLIC_BASE_URL`, restart BhavSetu in a new terminal, run the connect command again. |
| A `.env` change is ignored | Terminals keep old values. Open a new terminal. |
| Bot says "No contact called ..." | Use one of the ids in the table above. |

---

## What is real and what is simulated

| Part | In this prototype |
|---|---|
| Cost, ranking, delay-risk, negotiation and Loss Guard engines | **Real.** Deterministic Python with unit tests. The test vectors in `shared/vectors.json` can be reused by the website. |
| Agent orchestration (plan, act, remember, recover, ask for approval) | **Real.** A checkpointed state machine in SQLite. Every step is saved, so a case survives a restart. |
| Understanding messages | **Offline rule-based parser as fallback.** **Sarvam 105B** is the primary reader when a key is set, with automatic fallback to the parser. |
| Voice notes | Demo voice notes carry a stored transcript. With a Sarvam key, real voice notes (from Telegram or the console mic) are transcribed by **Sarvam Saaras v4**. Notes over 30 seconds are split first. |
| Photos of rate slips | The demo slip carries a stored transcription. Real photos go to **Sarvam Vision** (Sarvam's Document AI), because Sarvam 105B reads text only. Photo readings are always confirmed with the supplier. |
| Telegram | **Real when you link chats.** Text, voice notes, photos and inline buttons work through the Telegram Bot API. Covered by automated tests against a mock Telegram API, and run live with the owner's phone. Supplier and buyer phones have not been tested live. |
| WhatsApp | **Built, not live.** See [WhatsApp status](#whatsapp-status). |
| Suppliers, buyer, order book, prices | **Fictional sample data.** Simulated supplier replies come from scripted personas. |
| Kannada, Tamil and Hindi message templates | Written for the demo. **They should be reviewed by native speakers before a pilot.** |
| Reading accuracy | Measured with the kit in `backend/accuracy`. On the held-out messages (written by the team), Sarvam plus the rules reads **22 of 23 fully right** and every rate right; the rules alone read 17 of 23. Real recordings are still to be measured. See [`docs/accuracy.md`](docs/accuracy.md). |

---

## WhatsApp status

BhavSetu also has a full WhatsApp Cloud API channel: interactive buttons, delivery receipts, the 24-hour window rule with two message templates, held messages, media download, signature check and duplicate-webhook protection. It was tested end to end against a fake Meta server, and **receiving real WhatsApp messages worked** on Meta's test number.

**Sending is blocked.** Meta restricted our test business account (error 131031, "Business account has been locked"), and the only way to lift it is business verification, which needs documents for a registered business. That is why the live channel for the demo is Telegram. Switching back to WhatsApp is configuration, not a rewrite: set the `WHATSAPP_*` values and link phones on `/setup`. [`docs/go-live.md`](docs/go-live.md) has the guide and [`docs/handoff.md`](docs/handoff.md) records where the setup stood.

---

## Turn on Sarvam (optional)

Sarvam 105B is **not free**, but it is cheap. At the time of writing it costs about ₹10 per million input tokens and ₹25 per million output tokens, speech-to-text about ₹0.49 a minute, and Document AI ₹0.50 a page. New accounts get ₹100 of free credit. Check the current prices on sarvam.ai before relying on these figures. One full demo run costs well under ₹2.

1. Create an API key at sarvam.ai.
2. Copy `.env.example` to `.env` in the project root and set `SARVAM_API_KEY=...`.
3. Restart the server. The header shows **Language: Sarvam 105B**, and `/setup` has a **Test Sarvam** button.

If Sarvam is slow, rate-limited or down, each call retries once and then falls back to the offline parser. The fallback shows in the trace.

---

## Measure reading accuracy

```bash
cd backend
python -m accuracy.run                    # typed sets, offline parser
python -m accuracy.run --llm sarvam       # the same sets through Sarvam 105B
python -m accuracy.run --set real --llm sarvam   # your own voice notes and photos
```

Each run writes `accuracy/report.md` with per-field accuracy and every miss. The typed sets were written by the team. The offline parser was tuned on two of them; the two held-out sets never were, though the Sarvam prompt was improved knowing which kinds of messages failed. For real numbers, record suppliers' actual voice notes and slips (see `accuracy/real/README.md`).

---

## Project layout

```
bhavsetu-prototype/
├── backend/
│   ├── bhavsetu/engines/   landed cost, delay risk, ranking, negotiation, should-cost + Loss Guard, savings
│   ├── bhavsetu/agent/     Munim (orchestrator), language layer, Sarvam (chat, speech, vision),
│   │                       Telegram and WhatsApp channels, router, simulator, FastAPI app
│   ├── accuracy/           reading-accuracy kit: typed test sets, real-recordings manifest, report
│   └── tests/              engine, flow, adapter, Telegram, live WhatsApp and API tests
├── console/                the web console and the setup page (plain HTML, CSS and JavaScript)
├── shared/vectors.json     test vectors shared with the website
├── docs/                   architecture, Telegram guide, go-live (WhatsApp) guide, accuracy results
├── Dockerfile, render.yaml container and Render deployment
└── run.sh, run.ps1         one-command start
```

See [`docs/architecture.md`](docs/architecture.md) for how the agents, engines and guardrails fit together.

---

## Keep secrets out of the repository

Never commit `.env`, the Telegram bot token, the Sarvam key, the Meta token or app secret, or the database (`*.db`). They are listed in `.gitignore`; check with `git status` before every push. If a secret was ever committed, treat it as leaked: send `/revoke` to BotFather for the Telegram token, and create new keys for Sarvam and Meta.

---

## Settings

All settings are environment variables, or lines in `.env`. See `.env.example` for the full list.

| Variable | Default | Meaning |
|---|---|---|
| `BHAVSETU_LLM` | `auto` | `auto` uses Sarvam if a key is set, otherwise the offline parser. `mock` forces offline. `sarvam` forces Sarvam. |
| `SARVAM_API_KEY` | (empty) | Your Sarvam key. |
| `BHAVSETU_DEMO_TODAY` | today | Pins the demo date, e.g. `2026-12-01`. |
| `RFQ_REPLY_WINDOW_SEC` / `RFQ_GRACE_SEC` | 15 / 15 | How long to wait before reminding a silent simulated supplier, and before moving on. Seconds, so the demo runs fast. |
| `LIVE_REPLY_WINDOW_SEC` / `LIVE_GRACE_SEC` | 180 / 120 | The same waits when a real supplier on Telegram or WhatsApp is involved. |
| `TELEGRAM_BOT_TOKEN` | (empty) | Token from @BotFather. Turns on the Telegram channel. |
| `TELEGRAM_LINK_CODE` | (empty) | A password. People send `/link <id> <code>` to connect their chat to a contact. |
| `BHAVSETU_TELEGRAM_LINKS` | (empty) | Link chats yourself, e.g. `owner=123456789;sup_b=987654321` (Telegram chat ids). |
| `TELEGRAM_WEBHOOK_SECRET` | made for you | Optional. If empty, a secret is generated and kept in the database. |
| `PUBLIC_BASE_URL` | learned | The server's public https address. Telegram needs it to deliver messages, and links in messages use it. |
| `BHAVSETU_ADMIN_KEY` | (empty) | Protects `/setup` and the connect call. Set it whenever the server is on the internet. |
| `MIN_QUOTES` | 3 | How many quotes are needed before ranking. |
| `AUTOPILOT` | true | Whether the scripted suppliers reply on their own. |
| `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_BUSINESS_ACCOUNT_ID` | (empty) | Optional. Turn on real WhatsApp (needs a verified business). See the go-live guide. |
| `WHATSAPP_TEMPLATE_RFQ` / `WHATSAPP_TEMPLATE_UPDATE` | `bhavsetu_rfq` / `bhavsetu_update` | WhatsApp template names, if you create them under other names. |
| `BHAVSETU_LINKS` | (empty) | WhatsApp phone links, e.g. `owner=+9198...;sup_b=+9197...`. |
