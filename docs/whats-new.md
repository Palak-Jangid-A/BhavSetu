# What's new for the final (22 December 2026)

These changes answer the online jury's questions. Every demo number stays the same: ₹13,300, ₹9,600, ₹1,33,500, ₹979 and ₹185.71 all still come out of the same engines. Tests: 104 passing (88 before).

## 1. Supplier ratings (jury: "how are you reviewing suppliers?")

Each supplier has a scorecard out of 100 (shown as stars out of 5), built from seven parameters that BhavSetu records itself:

| Parameter | Weight | Comes from |
|---|---|---|
| On-time delivery | 25 | every delivery against its promised date |
| Quality accepted | 25 | kg rejected at the gate (0 points at 10% rejected) |
| Full quantity | 10 | short deliveries |
| Price vs lowest quote | 15 | how far their quote was above the lowest in each RFQ |
| Replies to RFQs | 10 | share of RFQs answered, and how fast |
| Credit and flexibility | 5 | credit days offered, counter-offers accepted |
| Papers complete | 10 | GST invoice, e-way bill and mill test certificate with the goods |

- A supplier with fewer than 5 deliveries is pulled toward 60, so one lucky order can't make them "preferred". Ganesh shows as "few deliveries yet".
- The rating updates after every RFQ, negotiation and delivery. The owner checks the material at the gate with one tap: All good, Some rejected, or Short quantity.
- Where it shows: a star badge on each supplier lane, **Supplier scorecards** on the case board, the owner's approval message, and the owner command `scorecard`.
- How it is used: it decides who is trusted (bands: Preferred, Approved, On watch, Needs your OK), it breaks ties, and a supplier below the owner's minimum is flagged before approval. The rupee ranking still decides who is cheapest overall, which is why the demo numbers didn't change.

**If judges ask why quality isn't in the rupee cost:** "Delivery risk is already in rupees. Quality and paperwork are in the scorecard because a rejection's cost depends on the job; next we'll price rework per job, the way we priced delay."

## 2. Payments (jury: "payment discussion, method, payment link")

**Paying the supplier**
1. When the supplier acknowledges the PO, BhavSetu confirms the amount (₹1,56,720 incl. GST) and terms, and asks how they want to be paid. Kaveri replies NEFT to the account on file.
2. After the check at the gate, rejected or short material is deducted and the supplier is told.
3. The engine picks the rail by the real rules: UPI only up to ₹1 lakh a payment, RTGS only from ₹2 lakh, otherwise NEFT. It says why.
4. The owner taps **Approve payment** and gets a **payment sheet** (bank details with copy buttons, or a UPI QR when UPI is allowed).
5. The owner pays from his own bank app and sends the UTR (or types it on the sheet). The supplier gets a remittance advice with the UTR.

**Fraud guard.** If the supplier sends bank details that don't match the ones on file, BhavSetu warns the owner at once and holds the payment until he taps **Verified by phone** or **Use old details**. Changing bank details is a common payment fraud. Show it with **Demo scenarios → Kaveri sends new bank details**.

**Getting paid by the buyer**
1. When the buyer accepts, a 30% advance request goes out with a payment page and UPI QR (₹33,630 at ₹190, or ₹32,922 at ₹186).
2. The balance is due 45 days after delivery. The MSMED Act caps a buyer's credit to a micro or small unit at 45 days (Section 15).
3. Three days before the due date, a polite reminder goes out. A week late, an overdue notice states the interest owed under Section 16: three times RBI's bank rate (6.25% since 5 Dec 2026), compounded monthly. In the demo that is ₹280 on ₹76,818.
4. A UTR from the buyer records the payment and tells the owner.

**BhavSetu never moves money.** That is a design choice: the owner pays from his own bank. It keeps BhavSetu out of payment licensing, and owners trust it more. If judges ask, Razorpay or Cashfree payment links can be added later.

## 3. No emojis

Every emoji in the console, the bot's messages and the story page is now an inline SVG icon or plain text: the mic, camera, voice play, delivery marks, chosen buttons, sample chips and the story page's checks.

## 4. Palak's "1 on Telegram/WhatsApp"

The header now counts each channel separately, for example "2 on Telegram" and "1 on WhatsApp". Hover to see who. The banner names who is on which channel, the owner panel says "Owner's Telegram" with a Live badge when linked, and supplier tabs show a Telegram or WhatsApp badge.

## 5. Other additions

- **BhavSetu so far** strip on the case board: rupees negotiated, loss avoided by Loss Guard, payment held on changed bank details, money collected, late-payment interest claimable.
- `OWNER_UPI_ID` in `.env`: put the team's own UPI ID there before the final. Scanning the buyer's QR on stage then opens Google Pay or PhonePe with ₹32,922 filled in. Nobody has to pay; just show it and go back.
- On Telegram, payment links appear as full links only when `PUBLIC_BASE_URL` is set (ngrok or Render).

## Before the 27th

- [ ] Pull this version, run `python -m pytest -q` in `backend` (expect 104 passed), then run the demo script in the README once.
- [ ] Set `OWNER_UPI_ID` and `PUBLIC_BASE_URL`, then try the payment sheet link from the owner's Telegram.
- [ ] Rehearse steps 5, 6 and 9 of the demo script: they are new.
- [ ] Ask a native speaker to read the new Kannada, Tamil and Hindi lines (payment, rejection, short supply).
