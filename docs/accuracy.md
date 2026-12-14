# Reading accuracy

How well BhavSetu turns owner and supplier messages into the fields its engines need: rate, freight, loading, GST, credit days, delivery date, quantity and intent. A field counts as right only if it matches exactly (numbers within ₹0.50, dates to the day). A message counts as right only if every expected field is right.

Run it yourself from `backend/`: `python -m accuracy.run` (offline parser) or `python -m accuracy.run --llm sarvam`.

## Results so far (offline parser, 29 Nov 2026)

| Test set | Messages | Fully right |
|---|---|---|
| Supplier replies, typed (tuning set) | 32 | 32 (100%) |
| Owner requests, typed (tuning set) | 18 | 18 (100%) |
| **Supplier replies, typed, held out** | 15 | **10 (67%)** |
| **Owner requests, typed, held out** | 8 | **7 (88%)** |

**How to read this honestly:**

- All four sets were written by the team, covering English, Hinglish, romanised Kannada and Tamil, and native Kannada, Hindi and Tamil script.
- The offline parser started at 20 of 32 and 15 of 18 on the tuning sets. It was then improved using those two sets only: native-script month names and freight words, weekdays, "parso", "within a week", "stock illa", clause-aware counter-offer replies, and per-kilo rates written as "rupay kilo". So 100% there means nothing on its own.
- The held-out sets were written **before** those changes and never used for tuning. They show how the parser copes with phrasing it hasn't seen. Before the changes it got 7 of 15 and 7 of 8.
- The first held-out run after the changes scored 9 of 15. It also exposed a real bug: "transport 3k" was read as ₹3 freight. That was fixed, and a sanity check now ignores any freight or loading under ₹100, so the supplier's usual charge is estimated instead. With the fix, the held-out score is 10 of 15. Strictly, that one point came from looking at the held-out set.
- The remaining held-out misses are native-script per-kilo rates, native words for "free" and "tomorrow", "no material" as a decline, and "wrong, it is …" as a correction. This is why Sarvam 105B is the primary reader, with the rule-based parser as a fallback.

## Sarvam 105B, first run (10 Dec 2026)

Sarvam on its own, with reasoning off and the first version of the prompt:

| Test set | Fully right | Rate | Freight | Delivery date | Reply type / intent |
|---|---|---|---|---|---|
| Supplier replies (tuning) | 16 of 32 | 22 of 22 | 11 of 11 | 12 of 16 | 24 of 32 |
| Owner requests (tuning) | 13 of 18 | – | – | – | 13 of 18 |
| Supplier replies (held out) | 8 of 15 | 10 of 10 | 3 of 3 | 5 of 8 | 11 of 15 |
| Owner requests (held out) | 8 of 8 | – | – | – | 8 of 8 |

Sarvam read **every rate and freight amount right**, including native-script messages the offline parser misses. Its misses were in three places:

- the type of reply (for example "yes, that's right" after a confirmation question);
- working out relative dates ("10 days", "Friday", "parso");
- the factory's own short commands ("ruko", "enu aaytu?").

What changed after that run:

1. The prompt now defines every reply type and intent, with code-mixed examples, and gives today's weekday.
2. Sarvam copies the delivery words as written, and code works out the date.
3. Short owner commands go to the rules, which is instant and free.
4. Any gap Sarvam leaves (a missing rate, date, reply type or freight flag) is filled by the rules. A rate filled this way is always confirmed with the supplier.

These changes were made knowing the first run's failure categories on all four sets, so the held-out sets are no longer fully unseen for the prompt. `--llm sarvam` measures this combined reader (what the app runs); `--llm sarvam-raw` measures Sarvam alone.

## Sarvam 105B after the changes (10 Dec 2026)

| Test set | Offline rules | Sarvam alone | **Sarvam + rules (what the app runs)** |
|---|---|---|---|
| Supplier replies (tuning) | 32 of 32 | 30 of 32 | **31 of 32** |
| Owner requests (tuning) | 18 of 18 | 17 of 18 | **18 of 18** |
| Supplier replies (held out) | 10 of 15 | 14 of 15 | **14 of 15** |
| Owner requests (held out) | 7 of 8 | 7 of 8 | **8 of 8** |

- On the held-out messages, the app now reads **22 of 23 fully right**, against 17 of 23 for the rules alone.
- **Every rate was read right** in every set: 32 of 32 with Sarvam alone and with the combined reader.
- Sarvam alone missed two things the rules caught. It put the price from "send at 186" into the wrong field, and it read "transport 3k" as ₹3. The ₹3 is rejected by the sanity check and the rules supply ₹3,000.
- Sarvam runs at a low temperature but isn't fully deterministic, so a rerun can differ by a message or so.

The caveat above still applies: these are messages the team wrote, and the prompt was improved knowing which kinds of messages failed. Real recordings are the honest test.

## Still to measure

1. **Real recordings:** 20 to 30 voice notes and slip photos from actual suppliers and owners, listed in `backend/accuracy/real/manifest.csv`. This is the number to quote to judges. The report also gives a transcription error rate when reference transcripts are filled in.

Every reading that drives money is also checked downstream. Photo readings are always confirmed with the supplier, low-confidence readings trigger a confirmation question, rates outside ₹1,000–₹50,00,000 per tonne are rejected, and the owner approves every order.
