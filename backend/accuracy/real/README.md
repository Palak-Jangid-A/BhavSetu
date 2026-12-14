# Real recordings and photos

Put real voice notes and photos here, then list each one in `manifest.csv`.
The three example rows point to files that don't exist yet; replace them with your own.

**How to collect them (about an hour with three or four people):**

1. Ask suppliers or friends to send a WhatsApp voice note quoting a price the way they normally would,
   in Kannada, Tamil, Hindi or a mix. Save each one (WhatsApp → share → save as file). OGG, MP3, M4A and WAV all work.
2. Photograph a few handwritten rate slips or printed quotations.
3. For each file, write down what it really says in the `expect_*` columns. Fill `transcript` too if you can;
   it lets the report measure transcription accuracy separately from understanding.
4. Get permission from everyone whose voice you record, and don't commit the files to a public repository.

**Columns:** `from` is `owner` or `supplier`. `kind` is `voice`, `photo` or `text` (for `text`, put the message in
`transcript`). Dates are `YYYY-MM-DD`. Leave a cell empty if that field doesn't apply.

Then run, from the `backend` folder (Sarvam key in `.env`):

```bash
python -m accuracy.run --set real --llm sarvam
```

Each voice note costs about ₹0.25 to transcribe and each photo about ₹0.50 to read.
