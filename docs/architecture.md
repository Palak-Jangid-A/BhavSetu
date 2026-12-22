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
collecting ──► negotiating ──► awaiting_approval ──► awaiting_dispatch ──► awaiting_inspection ──► awaiting_payment ──► closed
     │                               │    ▲                 │                       │                        │
     │                               ▼    │ change          └─► backup supplier     └─ scorecard updated     └─ held if bank
     └── widen RFQ to backup      rejected                      (owner's tap)          deductions noted          details changed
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
10. **Agree how to pay.** When the supplier acknowledges the PO, Kharid confirms the amount and terms and asks how they want to be paid. Their bank or UPI details are compared with the ones on file.
11. **Check at the gate.** When the owner confirms receipt, he taps All good, Some rejected (then the kg and why) or Short quantity (then what arrived). Rejected or short material is deducted from the payment and the supplier is told.
12. **Learn.** The supplier's record (on time, kg rejected, short deliveries, papers) is updated, and so is their scorecard, which every later RFQ and ranking sees.
13. **Pay.** The engines work out the amount and the rail; the owner taps Approve payment, gets a payment sheet, pays from his own bank app and sends the UTR. The supplier gets a remittance advice.

## A sale after the quote is accepted

1. **Advance.** A proforma invoice for the advance (30% by default) goes to the buyer with a payment page. Under ₹1 lakh it shows a UPI QR; above, bank details.
2. **Balance due date.** Delivery date plus the agreed days, capped at 45 (MSMED Act, Section 15).
3. **Reminders.** Three days before the due date, a polite reminder. A week after it, an overdue notice with the interest owed so far under Section 16. The owner sees both.
4. **Money in.** A UTR from the buyer (in chat or on the payment page) records the payment and tells the owner.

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
| Supplier scorecard | Σ weight × part, out of 100: on time 25, quality accepted 25 (0 at 10% rejected), full quantity 10, price vs lowest quote 15 (0 at 5% above), replies to RFQs 10, credit and flexibility 5, papers complete 10. Pulled toward 60 with few deliveries: (n·raw + 3·60)/(n + 3). Stars = score / 20. |
| Amount payable | q·p + GST on material + freight + loading − (rejected + short) × p × (1 + GST) |
| Payment rail | UPI up to ₹1,00,000 a payment; NEFT otherwise (no limit); RTGS only if the payee asks and it is ₹2,00,000 or more |
| Buyer's due date | delivery + agreed days, at most 45; 15 if nothing was agreed (MSMED Act s.15) |
| Late-payment interest | P × (1 + 3·bank rate/12)^months × (1 + 3·bank rate/12 × days/30) − P (MSMED Act s.16; monthly rests) |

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
| Supplier sends new bank details | Holds the payment, warns the owner, and waits for a phone check (a common payment fraud) |
| Material rejected or short | Deducts it from the payment and tells the supplier |
| Amount above the UPI limit | Pays by NEFT instead, and says why |
| Buyer pays late | Reminder before the due date; overdue notice with MSMED Act interest a week after |

## Human approval points

- Placing a purchase order: owner taps **Approve** (or picks another supplier).
- Switching to the backup supplier: owner taps **Order from backup**.
- Sending a quote: owner taps **Send**. A quote below cost is blocked and needs `override: <reason>`. A quote below the minimum margin needs a second confirmation.
- Confirming receipt: owner taps **Received**, then checks the material at the gate, which updates the scorecard.
- Paying a supplier: owner taps **Approve payment**; BhavSetu only prepares the payment sheet. Money moves only from the owner's own bank or UPI app.
- Changed bank details: the payment is held until the owner taps **Verified by phone** or **Use old details**.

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

## Rules and where they come from

| Rule | Source |
|---|---|
| UPI: ₹1 lakh per payment for ordinary payments; higher limits only for specific categories | NPCI, as summarised by [ClearTax](https://cleartax.in/s/upi-transaction-limit) |
| RTGS minimum ₹2 lakh; NEFT has no limit | RBI payment system rules |
| Pay a micro or small enterprise within the agreed days, at most 45; 15 days if nothing was agreed | MSMED Act 2006, Section 15 |
| Late payment: compound interest with monthly rests at three times RBI's bank rate | MSMED Act 2006, Section 16 |
| RBI bank rate 6.25% from 5 December 2026 | [RBI press release, 4 December 2026](https://www.rbi.org.in/scripts/FS_PressRelease.aspx?fn=2752&prid=64116) |

The bank rate is a setting (`rbi_bank_rate` in the owner policy in `seed.py`). Update it when RBI changes it.
