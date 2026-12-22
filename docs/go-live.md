# Going live: real WhatsApp phones and Sarvam

By the end of this guide, the owner and two suppliers in the demo will be real phones held by your teammates. BhavSetu will talk to them on WhatsApp while the other suppliers stay simulated. Judges see real messages arrive, in Kannada and Tamil, with voice notes and buttons.

**Time:** about 1½ hours the first time, plus the wait for Meta to approve two message templates (usually minutes, sometimes a day). Do Parts A to F at least two days before the demo.

**You need:** your laptop, 2 to 5 phones with WhatsApp (Meta's test number can message at most 5), a Facebook account, and free accounts at Sarvam and ngrok.

**Suggested roles**

| Phone | Plays | Language |
|---|---|---|
| Teammate 1 | Manjunath, the factory owner | Kannada |
| Teammate 2 | Kaveri Metals (the supplier who should win) | Tamil |
| Teammate 3 | Sri Lakshmi Steels (cheaper but often late) | Kannada |
| Simulated | Ganesh Trading (sends a photo of a slip), Bharat Steel (never replies), Ravi Engineering (buyer) | |

Everything happens on the **setup page** at `/setup`, which checks each step for you.

---

## Part A: Sarvam (10 minutes)

1. Sign up at **dashboard.sarvam.ai** and verify your account. New accounts get ₹100 of free credit, which is enough for hundreds of demo runs.
2. Create an API key.
3. In the project folder, copy `.env.example` to `.env` and set `SARVAM_API_KEY=` to your key.
4. Restart BhavSetu (`run.ps1` or `run.sh`) and open **http://localhost:8000/setup**.
5. Press **Test Sarvam**. You should see the sample reply read correctly in a second or two.
6. Optional: press **Test a photo of a rate slip** and upload a photo of a handwritten quotation. Sarvam Vision reads it in 10 to 30 seconds.

Rough costs: ₹10 per million input tokens and ₹25 per million output tokens for Sarvam 105B, about ₹0.25 per 30-second voice note, and ₹0.50 per photo. Check sarvam.ai for current prices.

## Part B: Meta app and test number (30 minutes)

1. Go to **developers.facebook.com**, log in, open **My Apps → Create app**.
2. Choose the use case **Connect with customers through WhatsApp**. If asked for a business portfolio, create one (for example "BhavSetu demo").
3. In the new app, open **WhatsApp → API Setup**. Copy three values into `.env`:
   - the **temporary access token** (press Generate) → `WHATSAPP_TOKEN`
   - the **Phone number ID** under the test number → `WHATSAPP_PHONE_NUMBER_ID`
   - the **WhatsApp Business Account ID** → `WHATSAPP_BUSINESS_ACCOUNT_ID`
4. Under **To**, add each teammate's phone number (+91 and the 10 digits). WhatsApp sends each one a code to confirm. You can add at most 5.
5. Send the sample **hello_world** message to one phone from that page, to prove the number works.
6. Open **App settings → Basic**, show the **App secret** and copy it → `WHATSAPP_APP_SECRET`.
7. Make up a verify token, such as `peenya-bhavsetu-2026` → `WHATSAPP_VERIFY_TOKEN`.
8. Restart BhavSetu. On `/setup`, step 2 should show ticks, and **Check connection** should show the test number.

The temporary token expires after about a day. Part G replaces it with one that doesn't.

## Part C: Make your laptop reachable from the internet (10 minutes)

Meta has to deliver messages to your laptop, so it needs a public https address.

1. Sign up at **ngrok.com** (free), install it, and run the `ngrok config add-authtoken ...` command it shows you.
2. With BhavSetu running, open a second terminal and run `ngrok http 8000`.
3. Copy the **https** "Forwarding" address. On the free plan you get one fixed address, so it stays the same every time.
4. Put it in `.env` as `PUBLIC_BASE_URL=https://your-name.ngrok-free.app`, so links in WhatsApp messages (like the purchase order) open on phones. Restart.
5. From now on, open the setup page through that address, `https://your-name.ngrok-free.app/setup`, not localhost. The first time, ngrok shows a warning page; press **Visit Site**.

If you'd rather not keep your laptop on, Part H puts BhavSetu on Render instead.

## Part D: Connect the webhook (5 minutes)

1. In the Meta app, open **WhatsApp → Configuration → Webhook → Edit**.
2. Paste the **Callback URL** and **Verify token** exactly as `/setup` shows them, then press **Verify and save**. The setup page will say "Meta verified the webhook".
3. Under **Webhook fields**, press **Manage** and subscribe to **messages**.
4. On `/setup`, press **Check that real messages can arrive**. This makes sure your WhatsApp account is subscribed to the app. It's a common reason real messages never show up even when Meta's Test button works.
5. From a teammate's phone, send "hi" to the test number. It appears on `/setup` under **Recent messages from numbers that aren't linked**.

## Part E: Link the phones (10 minutes)

1. On `/setup`, step 3, enter each teammate's number next to their role and press **Link**. You can also pick their number from the "aren't linked" list.
2. Each linked phone sends **hi** to the test number. That opens WhatsApp's 24-hour window, and the setup page shows "Open until …".
3. Press **Send test** next to each one. The phone should get "BhavSetu is connected to this phone".
4. The console header now says **3 on WhatsApp**. Real contacts get a WhatsApp badge, and you can't type as them in the console, because their replies come from the phone.

To return to full simulation, press **Unlink**.

## Part F: Message templates (10 minutes, then wait for approval)

WhatsApp only allows free-form messages within 24 hours of a person's last message. Outside that window, BhavSetu sends an approved template instead:

- **bhavsetu_rfq** is a full request for quotation, so a supplier can answer straight away.
- **bhavsetu_update** is a short "you have an update, reply to see it". The real message is held and sent the moment the person replies. The console shows held messages with a clock mark.

To create them:

1. Open **WhatsApp Manager → Message templates → Create template** (from business.facebook.com, or from the app's WhatsApp section).
2. Pick category **Utility**, name `bhavsetu_rfq`, language **English**.
3. Paste the body text from `/setup` step 4 (press Copy) and fill in the example values shown there. Submit.
4. Add Kannada, Tamil and Hindi versions to the same template. Have a native speaker read them first.
5. Do the same for `bhavsetu_update`.
6. On `/setup`, press **Check approval**.

Until they're approved, BhavSetu falls back to Meta's `hello_world` test template to prompt a reply. It's clumsy, but nothing gets lost.

## Part G: An access token that doesn't expire (10 minutes, before demo day)

1. Open **business.facebook.com → Settings → Users → System users → Add**. Give it a name and the Admin role.
2. Press **Assign assets**. Give it full control of your **app**, and of your **WhatsApp account**.
3. Press **Generate token**, choose your app, and tick `whatsapp_business_messaging` and `whatsapp_business_management`. Set expiry to **Never** if offered.
4. Copy the token (Meta shows it only once) into `.env` as `WHATSAPP_TOKEN` and restart.

## Part H: A public link on Render (optional, 15 minutes)

This is useful so judges can open the console from their own laptops.

1. Push the project to GitHub.
2. In Render, choose **New → Blueprint** and pick the repository. It reads `render.yaml`.
3. Fill in the keys it asks for. `BHAVSETU_ADMIN_KEY` is generated for you; open `/setup?key=<that value>` once to unlock the setup page.
4. Render's free disk is wiped on every restart, so put phone links in the `BHAVSETU_LINKS` setting, for example `owner=+9198XXXXXXXX;sup_b=+9197XXXXXXXX;sup_a=+9196XXXXXXXX`.

The free plan sleeps after 15 minutes without visitors and takes about a minute to wake up. Open the link a minute before you present. For the live WhatsApp part, the laptop and ngrok are more reliable.

---

## The live demo (about 7 minutes)

**30 minutes before:** every linked phone sends "hi". Press **Reset demo**. Keep **Suppliers reply automatically** on, so the simulated suppliers still answer. Check `/setup` is all green.

Real people get 3 minutes to reply before a reminder, and 2 more minutes before BhavSetu moves on (`LIVE_REPLY_WINDOW_SEC`, `LIVE_GRACE_SEC`). Press **+1 hour** on the console to skip a slow reply.

| # | Who does what | What the audience sees |
|---|---|---|
| 1 | **Owner's phone** sends a Kannada voice note: "Ravi Engineering order-ge eradu ton 2 mm MS sheet beku" (or types it). | The plan appears in the trace; the owner's phone gets a Kannada acknowledgement. |
| 2 | **Kaveri's phone** gets the request in Tamil and replies, by voice note or text: "65,000 per ton, GST extra, transport 3,500, loading 1,000, delivery in 13 days". | Sarvam reads a real Tamil voice note. |
| 3 | **Lakshmi's phone** replies: "63,500 per ton plus GST, freight 3,000, loading 1,000, delivery in 15 days". | The cheaper quote, from a supplier who is often late. |
| 4 | (Simulated) Ganesh sends a slip photo; Bharat stays silent. | Photo reading, a confirmation question, a reminder, and then moving on. |
| 5 | **Kaveri's phone** gets a counter-offer for ₹64,500 and replies "ok 64,500 done". **Lakshmi's phone** is asked for ₹63,000 and an earlier date, and replies "Sorry, 63,500 is final, earlier delivery not possible". | Negotiation within the owner's limits, with no rival prices revealed. |
| 6 | **Owner's phone** gets the recommendation with buttons and taps **Approve**. | Kaveri's phone gets the purchase order with a link; Lakshmi's gets a polite no. |
| 7 | Press **Next event** (twice) until **Kaveri's phone** gets "Has it been dispatched?". Kaveri replies "Dispatched today, vehicle KA 01 AB 1234", then "Delivered". | Dispatch watch. The owner's phone gets **Received**; tapping it asks for the check at the gate, then the payment. |
| 8 | Click **Forward buyer enquiry** in the console (the message is sent as if from the owner's phone), then **Send quote at ₹170**. | The **owner's phone** gets the Loss Guard block in Kannada, with **Send at ₹186**. |

**If anything goes wrong on stage:** press **Unlink** for each phone on `/setup` and run the same story in full simulation. Keep a recorded video as a second fallback.

### Demo-day checklist

- [ ] Phones charged, mobile data on, the test number saved as a contact on each phone
- [ ] Every linked phone sent "hi" in the last few hours
- [ ] Permanent token in `.env` (Part G); `/setup` → Check connection is green
- [ ] ngrok running, with the same address as in Meta's webhook settings
- [ ] Laptop set not to sleep
- [ ] Sarvam credit left (Sarvam dashboard)
- [ ] A recorded video of the full demo, just in case

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Meta won't verify the webhook | The verify token doesn't match `.env`, the server isn't running, or the Callback URL is a localhost address. Copy both values from `/setup` opened through ngrok. |
| Phones' messages don't reach BhavSetu | Not subscribed to **messages** (Part D step 3), or the WhatsApp account isn't subscribed to the app: press **Check that real messages can arrive**. If the number shows under "aren't linked", link it. |
| Error 190 | The access token has expired. Generate a new one, or do Part G. |
| Error 131030 | That number isn't in the test number's allowed list. Add it under API Setup → To. |
| Clock mark next to a message | More than 24 hours since that person wrote. BhavSetu sent a template and will deliver the message when they reply. Ask them to send "hi". |
| Error 132001 | A template isn't approved yet, or not in that language. BhavSetu tries English, then `hello_world`. |
| Error 131026 | The number isn't on WhatsApp, or it blocked the test number. |
| "Could not hear that voice note" | No Sarvam key, or the note is over 30 seconds and ffmpeg isn't installed (the Docker image includes it). |
| A photo isn't read | No Sarvam key, or the photo is unclear. BhavSetu asks the supplier to type the rate instead. |
| The console shows an ngrok warning page | Press **Visit Site** once. |
