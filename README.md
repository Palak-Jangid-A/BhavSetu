# BhavSetu prototype

BhavSetu is a set of AI agents that help a small factory **buy raw material right** and **quote orders without losing money**, working over WhatsApp in the owner's own language.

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

It runs in two modes. In **simulation**, everyone is played by scripted personas, which needs no keys at all. In **live mode**, the people you choose (say the owner and two suppliers) are real phones on WhatsApp, and the rest stay simulated. The setup page at `/setup` walks you through going live, and [`docs/go-live.md`](docs/go-live.md) has the step-by-step guide and a live demo script.

---

## Run it

You need **Python 3.10 or newer**. ffmpeg is optional; it converts and splits real WhatsApp voice notes.

**Windows (PowerShell)**

```powershell
cd bhavsetu-prototype
.\run.ps1
```

**macOS / Linux**

```bash
cd bhavsetu-prototype
./run.sh
```

The script creates a virtual environment, installs the dependencies and starts the server. Open **http://localhost:8000**.

To start it by hand instead:

```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn bhavsetu.agent.app:app --port 8000
```

**Run the tests** (70 tests, under 5 seconds, no network needed; Sarvam and Meta are replaced by mock servers):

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
| **Owner's WhatsApp** (left) | The owner's chat with BhavSetu, with tap-to-reply buttons for Approve, Change and Reject. |
| **Case board** (middle) | The current case. For a purchase, each supplier gets a lane showing rate, landed cost plus delay risk, and a delivery ruler against the need-by date. For a quote, it shows the cost build-up and the Loss Guard scale. Underneath are the suppliers' and buyer's chats. |
| **What the agents are doing** (right) | A live trace of every plan, tool call, engine result, recovery step, guardrail and approval. |

Header controls:

- **+1 hour / +1 day / Next event** move the business clock. *Next event* jumps straight to the next dispatch or delivery.
- **Suppliers reply automatically** turns the scripted supplier personas on or off. Turn it off to type supplier replies yourself.
- **Kaveri goes quiet after PO** makes the chosen supplier stop answering after the purchase order, to show the dispatch watch and the switch to the backup supplier.
- **English gloss** shows or hides the English translation under each message.
- **Reset demo** starts again from a fresh day. Phone links are kept.
- **Setup** opens the setup page. When phones are linked, the header shows how many are on WhatsApp, and each message to a real phone shows ✓ sent, ✓✓ delivered, blue ✓✓ read, 🕓 held, or ⚠ not delivered.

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

You can also type as any party, for example `status`, `ruko` (pause everything), `resume`, or a supplier reply such as `Rs 63,000 per ton + GST, freight 3,000, delivery in 10 days`.

---

## What is real and what is simulated

| Part | In this prototype |
|---|---|
| Cost, ranking, delay-risk, negotiation and Loss Guard engines | **Real.** Deterministic Python with 22 unit tests. The test vectors in `shared/vectors.json` can be reused by the website. |
| Agent orchestration (plan, act, remember, recover, ask for approval) | **Real.** A checkpointed state machine in SQLite. Every step is saved, so a case survives a restart. |
| Understanding messages | **Offline rule-based parser by default**, which needs no key or network. **Sarvam 105B** is used when a key is set, with automatic fallback to the parser. |
| Voice notes | Demo voice notes carry a stored transcript. With a Sarvam key, real voice notes (from WhatsApp or the console mic) are transcribed by **Sarvam Saaras v4**. Notes over 30 seconds are split first. |
| Photos of rate slips | The demo slip carries a stored transcription. Real photos go to **Sarvam Vision** (Sarvam's Document AI), because Sarvam 105B reads text only. Photo readings are always confirmed with the supplier. |
| WhatsApp | **Simulated by default; real when you link phones.** Built on the WhatsApp Cloud API: interactive buttons, delivery receipts, the 24-hour window rule with two message templates, held messages, media download, signature check and duplicate-webhook protection. Tested end to end against a fake Meta server; it has not yet been run against Meta's live service. |
| Suppliers, buyer, order book, prices | **Fictional sample data.** Simulated supplier replies come from scripted personas. |
| Kannada, Tamil and Hindi message templates | Written for the demo. **They should be reviewed by native speakers before a pilot.** |
| Reading accuracy | Measured with the kit in `backend/accuracy` (see below). The offline parser reads 10 of 15 unseen typed supplier replies fully right; Sarvam's accuracy needs a run with your key and real recordings. |

---

## Turn on Sarvam (optional)

Sarvam 105B is **not free**, but it is cheap. At the time of writing it costs about ₹10 per million input tokens and ₹25 per million output tokens, speech-to-text about ₹0.49 a minute, and Document AI ₹0.50 a page. New accounts get ₹100 of free credit. Check the current prices on sarvam.ai before relying on these figures. One full demo run costs well under ₹2.

1. Create an API key at sarvam.ai.
2. Copy `.env.example` to `.env` in the project root and set `SARVAM_API_KEY=...`.
3. Restart the server. The header shows **Language: Sarvam 105B**, and `/setup` has a **Test Sarvam** button.

If Sarvam is slow, rate-limited or down, each call retries once and then falls back to the offline parser. The fallback shows in the trace.

---

## Go live on WhatsApp

Follow [`docs/go-live.md`](docs/go-live.md). In short:

1. Create a Meta developer app with the WhatsApp use case, and put its token, phone number ID, app secret and a verify token of your choice in `.env`.
2. Make the server reachable over https: `ngrok http 8000` on your laptop, or deploy with the `Dockerfile` / `render.yaml` included.
3. Open `/setup` through that address and paste the webhook URL and verify token into Meta's dashboard.
4. Link teammates' phones to roles on `/setup`, and have each phone send "hi".
5. Create the two message templates shown on `/setup`, for messages outside WhatsApp's 24-hour window.

The setup page checks each step: Sarvam, the WhatsApp connection, the webhook, the account subscription, each phone's 24-hour window, and template approval. Set `BHAVSETU_ADMIN_KEY` before putting the server on the internet.

---

## Measure reading accuracy

```bash
cd backend
python -m accuracy.run                    # typed sets, offline parser
python -m accuracy.run --llm sarvam       # the same sets through Sarvam 105B
python -m accuracy.run --set real --llm sarvam   # your own voice notes and photos
```

Each run writes `accuracy/report.md` with per-field accuracy and every miss. The typed sets were written by the team. The offline parser was tuned on two of them; the two held-out sets never were. For real numbers, record suppliers' actual voice notes and slips (see `accuracy/real/README.md`). [`docs/accuracy.md`](docs/accuracy.md) has the current results.

---

## Project layout

```
bhavsetu-prototype/
├── backend/
│   ├── bhavsetu/engines/   landed cost, delay risk, ranking, negotiation, should-cost + Loss Guard, savings
│   ├── bhavsetu/agent/     Munim (orchestrator), language layer, Sarvam (chat, speech, vision),
│   │                       WhatsApp (router, templates), simulator, FastAPI app
│   ├── accuracy/           reading-accuracy kit: typed test sets, real-recordings manifest, report
│   └── tests/              engine, flow, adapter, live WhatsApp and API tests
├── console/                the web console and the setup page (plain HTML, CSS and JavaScript)
├── shared/vectors.json     test vectors shared with the website
├── docs/                   architecture, go-live guide, accuracy results
├── Dockerfile, render.yaml container and Render deployment
└── run.sh, run.ps1         one-command start
```

See [`docs/architecture.md`](docs/architecture.md) for how the agents, engines and guardrails fit together.

---

## Settings

All settings are environment variables, or lines in `.env`. See `.env.example` for the full list.

| Variable | Default | Meaning |
|---|---|---|
| `BHAVSETU_LLM` | `auto` | `auto` uses Sarvam if a key is set, otherwise the offline parser. `mock` forces offline. `sarvam` forces Sarvam. |
| `SARVAM_API_KEY` | (empty) | Your Sarvam key. |
| `BHAVSETU_DEMO_TODAY` | today | Pins the demo date, e.g. `2026-12-01`. |
| `RFQ_REPLY_WINDOW_SEC` / `RFQ_GRACE_SEC` | 15 / 15 | How long to wait before reminding a silent simulated supplier, and before moving on. Seconds, so the demo runs fast. |
| `LIVE_REPLY_WINDOW_SEC` / `LIVE_GRACE_SEC` | 180 / 120 | The same waits when a real supplier on WhatsApp is involved. |
| `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET` | (empty) | Turn on real WhatsApp. See the go-live guide. |
| `WHATSAPP_BUSINESS_ACCOUNT_ID` | (empty) | Lets `/setup` check template approval and the account subscription. |
| `WHATSAPP_TEMPLATE_RFQ` / `WHATSAPP_TEMPLATE_UPDATE` | `bhavsetu_rfq` / `bhavsetu_update` | Template names, if you create them under other names. |
| `BHAVSETU_LINKS` | (empty) | Phone links as one setting, e.g. `owner=+9198...;sup_b=+9197...`. Useful on hosts whose disk resets. |
| `PUBLIC_BASE_URL` | learned | The server's public https address, so links in WhatsApp messages open on phones. |
| `BHAVSETU_ADMIN_KEY` | (empty) | Protects `/setup`. Set it whenever the server is on the internet. |
| `MIN_QUOTES` | 3 | How many quotes are needed before ranking. |
| `AUTOPILOT` | true | Whether the scripted suppliers reply on their own. |
