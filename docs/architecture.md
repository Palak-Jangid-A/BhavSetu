# BhavSetu architecture

This note explains how the prototype is put together: who the agents are, where the numbers come from, what the language model is and isn't allowed to do, and how the system recovers when things go wrong.

## The rule everything follows

**Engines compute money. The language model handles words. The owner decides.**

- Every rupee figure (landed cost, delay risk, counter-offer, should-cost, Loss Guard verdict) comes from a small, deterministic Python function with unit tests.
- The language model (Sarvam 105B, or the offline parser) only turns messages into structured fields and polishes outgoing text.
- Nothing that spends money or commits the factory happens without the owner tapping a button.

## Moving parts

```
 WhatsApp / console  ──►  Router  ──►  Munim (orchestrator)  ──►  Kharid (purchase)  ──►  Engines
        ▲                                │      │                 Lagat  (quoting)          │
        │                                │      └──► Language layer (Sarvam ⇄ offline parser)
        └──────────── outbound messages ◄┘           + number-check guardrail
                                         │
                                         └──► SQLite: cases + checkpoints, messages, audit trace
```

| Part | File | Job |
|---|---|---|
| Munim | `agent/munim.py` | Receives every message, works out who sent it and what they mean, routes it to the right case, and runs the timers (reminders, dispatch watch). |
| Kharid | `agent/munim.py` (purchase section) | Runs a purchase from the owner's request to the received goods. |
| Lagat | `agent/munim.py` (quoting section) | Prices a buyer's enquiry and runs the Loss Guard before anything is sent. |
| Engines | `engines/*.py` | Pure functions: landed cost, delay risk, ranking, negotiation policy, should-cost, Loss Guard, savings. |
| Language layer | `agent/llm.py`, `agent/nlp.py`, `agent/speech.py` | Sarvam 105B for understanding and rewriting, Sarvam Saaras for speech, and a rule-based offline parser as default and fallback. |
| Channels | `agent/router.py`, `agent/whatsapp.py` | Sends messages to the console simulator or WhatsApp Cloud API; parses and verifies the WhatsApp webhook. |
| Store | `agent/store.py` | SQLite tables for contacts, messages, cases, case checkpoints and the trace. |
| Simulator | `agent/personas.py`, `agent/clock.py` | Scripted supplier personas and a business clock that can skip ahead. |

## A purchase case, step by step

```
collecting ──► negotiating ──► awaiting_approval ──► awaiting_dispatch ──► closed
     │                               │    ▲                 │
     │                               ▼    │ change          └─► backup supplier (owner's tap)
     └── widen RFQ to backup      rejected
```

1. **Plan.** From the order book: need-by = customer due date − production days − buffer days.
2. **Ask.** An RFQ goes to each supplier who stocks the material, in the supplier's language.
3. **Read.** Each reply (text, voice note or photo) becomes a structured quote. Missing freight or loading is estimated from the supplier's profile and marked as estimated.
4. **Confirm.** If the reading confidence is below 0.9, BhavSetu asks the supplier to confirm instead of guessing.
5. **Chase.** A silent supplier gets one reminder. After a grace period they are marked "no reply" and the case moves on. If fewer than the minimum number of quotes come in, the RFQ widens to backup suppliers.
6. **Rank.** The engines rank every quote on effective cost (below).
7. **Negotiate.** The top two feasible suppliers get a counter-offer from the negotiation policy. If a supplier carries delay risk, BhavSetu also asks for an earlier date. Rival prices are never mentioned.
8. **Approve.** The owner gets a summary with the reason for the recommendation, plus Approve, Change and Reject buttons.
9. **Order and watch.** On approval a numbered PO goes out and the others are told politely. On dispatch day the supplier is pinged if dispatch isn't confirmed. On the promised day the owner is alerted and offered the backup supplier.
10. **Learn.** When the owner confirms receipt, the supplier's on-time record is updated, which feeds the next ranking.

Every change to a case is saved as a new checkpoint, so a case can be inspected at any step (`GET /api/cases/{id}`) and survives a restart.

## The engines

| Engine | Formula |
|---|---|
| Landed cost | q·p + freight + loading + (no input tax credit ? GST : 0) − q·p·r·credit_days/365 |
| Need-by date | customer due date − production days − buffer days |
| Expected delay (days) | if the promised date is already L days late: L + (1 − on_time)·slip; otherwise, with S days of slack: (1 − on_time)·max(0, slip − S) |
| Effective cost | landed cost + expected delay days × cost of one day's delay |
| Ranking | sort by (misses the need-by date, effective cost, landed cost) |
| Negotiation | accept at or below the owner's target; otherwise counter about 1% lower (rounded down to ₹500), never below the target and never above the ceiling; after the last round, accept if within the ceiling or walk away |
| Should-cost | material with scrap + machine + labour + outside work + overhead + packing + finance cost of the buyer's payment days |
| Loss Guard | block below cost, warn below the owner's minimum margin, otherwise OK |

The test vectors in `shared/vectors.json` pin these numbers. For example, the recommended supplier on the demo order has an effective cost of ₹1,34,500 against ₹1,40,600 and ₹1,47,800 for the others. The reference job in the vectors (500 pieces, material at ₹70/kg) loses ₹3,391.66 if quoted at ₹170 a piece.

## What the language model may and may not do

| May | May not |
|---|---|
| Turn a message into fields such as rate, freight, GST, delivery date, quantity or order reference | Compute or change any price |
| Transcribe a voice note (Saaras) | Send a PO or a quote |
| Rewrite a template more naturally in the supplier's language | Reveal one supplier's price to another (templates only receive that supplier's own numbers) |

Guardrails:

- **Number check.** If a rewritten message contains a different set of numbers from the template, the rewrite is rejected, the template is sent as is, and the event is traced.
- **Schema and range checks.** Sarvam replies must match a JSON schema; a rate outside ₹1,000–₹50,00,000 per tonne is rejected.
- **Fallback.** Any Sarvam error (timeout, 429, 5xx, bad JSON) retries once and then falls back to the offline parser, with a trace entry.
- **Confidence.** Low-confidence readings trigger a confirmation question to the supplier.

## Recovery

| Situation | What BhavSetu does |
|---|---|
| Supplier doesn't reply | One reminder, then marked "no reply" after a grace period |
| Too few quotes | Invites backup suppliers |
| Photo or voice note can't be read | Asks the sender to type it |
| Supplier ignores a counter-offer | Keeps their original quote |
| Supplier hasn't dispatched by dispatch day | Pings the supplier |
| Still not dispatched on the promised day | Alerts the owner and offers the backup supplier |
| Sarvam unavailable | Falls back to the offline parser |
| Owner says `ruko` (stop) | Freezes all open cases until `resume` |

## Human approval points

- Placing a purchase order: owner taps **Approve** (or picks another supplier).
- Switching to the backup supplier: owner taps **Order from backup**.
- Sending a quote: owner taps **Send**. A quote below cost is blocked and needs `override: <reason>`. A quote below the minimum margin needs a second confirmation.
- Confirming receipt: owner taps **Received ✓**, which updates the scorecard.

## Live WhatsApp mode

Any contact can be switched between simulated and a real phone on `/setup`. For real phones, the router (`agent/router.py`) follows Meta's rules:

- **The 24-hour window.** Free-form messages go out only within 24 hours (real time) of the person's last message. Outside it, a request for quotation goes as the approved `bhavsetu_rfq` template. Anything else is held, and a short `bhavsetu_update` template asks the person to reply. When they do, the held messages go out in order. On Meta's test number, `hello_world` is the last resort.
- **Receipts.** Status webhooks move each message to sent, delivered, read or failed. If Meta reports the window closed (error 131047), the message is held and re-sent the template way.
- **Webhooks.** They are acknowledged at once and processed in the background, because Meta retries slow ones. Duplicates are dropped by message id. Voice notes and photos are downloaded, then go to Sarvam Saaras (speech) and Sarvam Vision (photos).
- **Waits.** Real suppliers get minutes rather than seconds to reply before a reminder (`LIVE_REPLY_WINDOW_SEC`).
- **Privacy.** Phone numbers are masked in the console; full numbers appear only on the setup page, which an admin key protects.

## What's next after the prototype

- Port the engines to TypeScript for the website, using `shared/vectors.json` as the shared test suite so both give identical numbers.
- Move from Meta's test number to the factory's own verified WhatsApp Business number.
- Native-speaker review of the Kannada, Tamil and Hindi templates.
- Pilot with two or three Peenya units to replace the fictional data with real supplier records.
