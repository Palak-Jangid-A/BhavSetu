"""Message templates in English, Kannada, Hindi and Tamil.

Templates are the safe default: every number comes from the engines. When the
Sarvam provider is on, it may rewrite a message, but the guardrail in llm.py
rejects any rewrite that drops or changes a number and falls back to these.
"""

from __future__ import annotations

TEMPLATES: dict[str, dict[str, str]] = {
    # ---------------- supplier-facing ----------------
    "rfq": {
        "en": "Hello {name}. BhavSetu (AI assistant) writing for {unit}. We need {qty} t of {material}, "
              "to arrive by {need_by}. Please share rate per ton, GST, freight, loading, credit days and delivery date.",
        "kn": "ನಮಸ್ಕಾರ {name}. {unit} ಪರವಾಗಿ BhavSetu (AI ಸಹಾಯಕ) ಬರೆಯುತ್ತಿದೆ. {qty} ಟನ್ {material} ಬೇಕು, "
              "{need_by} ಒಳಗೆ ತಲುಪಬೇಕು. ದಯವಿಟ್ಟು ಟನ್‌ಗೆ ದರ, GST, ಸಾಗಣೆ, ಲೋಡಿಂಗ್, ಸಾಲದ ದಿನಗಳು ಮತ್ತು ಡೆಲಿವರಿ ದಿನಾಂಕ ತಿಳಿಸಿ.",
        "hi": "नमस्ते {name} जी। {unit} की ओर से BhavSetu (AI सहायक) लिख रहा है। हमें {qty} टन {material} चाहिए, "
              "{need_by} तक पहुँचना है। कृपया प्रति टन रेट, GST, भाड़ा, लोडिंग, क्रेडिट दिन और डिलीवरी तारीख बताइए।",
        "ta": "வணக்கம் {name}. {unit} சார்பாக BhavSetu (AI உதவியாளர்) எழுதுகிறது. {qty} டன் {material} தேவை, "
              "{need_by} க்குள் வர வேண்டும். டன்னுக்கு விலை, GST, போக்குவரத்து, லோடிங், கடன் நாட்கள், டெலிவரி தேதி தெரிவிக்கவும்.",
    },
    "reminder": {
        "en": "Hello {name}, we have not received your rate for {material} yet. Can you send it today?",
        "kn": "ನಮಸ್ಕಾರ {name}, {material} ದರ ಇನ್ನೂ ಬಂದಿಲ್ಲ. ಇವತ್ತು ಕಳುಹಿಸಬಹುದೇ?",
        "hi": "नमस्ते {name} जी, {material} का रेट अभी तक नहीं मिला। क्या आज भेज सकते हैं?",
        "ta": "வணக்கம் {name}, {material} விலை இன்னும் வரவில்லை. இன்று அனுப்ப முடியுமா?",
    },
    "confirm": {
        "en": "Please confirm: {rate} per ton, {freight_txt}, GST {gst_txt}, delivery {delivery}?",
        "kn": "ದಯವಿಟ್ಟು ದೃಢಪಡಿಸಿ: ಟನ್‌ಗೆ {rate}, {freight_txt}, GST {gst_txt}, ಡೆಲಿವರಿ {delivery}?",
        "hi": "कृपया पुष्टि करें: {rate} प्रति टन, {freight_txt}, GST {gst_txt}, डिलीवरी {delivery}?",
        "ta": "உறுதிப்படுத்தவும்: டன்னுக்கு {rate}, {freight_txt}, GST {gst_txt}, டெலிவரி {delivery}?",
    },
    "ask_missing": {
        "en": "Thank you {name}. Please also share the rate per ton and delivery date.",
        "kn": "ಧನ್ಯವಾದ {name}. ದಯವಿಟ್ಟು ಟನ್‌ಗೆ ದರ ಮತ್ತು ಡೆಲಿವರಿ ದಿನಾಂಕ ಕೂಡ ತಿಳಿಸಿ.",
        "hi": "धन्यवाद {name} जी। कृपया प्रति टन रेट और डिलीवरी तारीख भी बताइए।",
        "ta": "நன்றி {name}. டன்னுக்கு விலையும் டெலிவரி தேதியும் தெரிவிக்கவும்.",
    },
    "counter": {
        "en": "Thank you {name}. Can you do {ask} per ton for {qty} t?",
        "kn": "ಧನ್ಯವಾದ {name}. {qty} ಟನ್ ಆರ್ಡರ್ — ಟನ್‌ಗೆ {ask} ಆಗುತ್ತದೆಯೇ?",
        "hi": "धन्यवाद {name} जी। {qty} टन के लिए क्या {ask} प्रति टन हो सकता है?",
        "ta": "நன்றி {name}. {qty} டன் ஆர்டர் — டன்னுக்கு {ask} க்கு முடியுமா?",
    },
    "date_request": {
        "en": "Can you deliver by {ask_date}?",
        "kn": "{ask_date} ಒಳಗೆ ಡೆಲಿವರಿ ಸಾಧ್ಯವೇ?",
        "hi": "क्या {ask_date} तक डिलीवरी हो सकती है?",
        "ta": "{ask_date} க்குள் டெலிவரி செய்ய முடியுமா?",
    },
    "po": {
        "en": "PO {po}: {qty} t {material} at {rate} per ton, delivery by {delivery}. Please confirm.",
        "kn": "PO {po}: {qty} ಟನ್ {material}, ಟನ್‌ಗೆ {rate}, ಡೆಲಿವರಿ {delivery}. ದಯವಿಟ್ಟು ದೃಢಪಡಿಸಿ.",
        "hi": "PO {po}: {qty} टन {material}, {rate} प्रति टन, डिलीवरी {delivery}। कृपया पुष्टि करें।",
        "ta": "PO {po}: {qty} டன் {material}, டன்னுக்கு {rate}, டெலிவரி {delivery}. தயவுசெய்து உறுதிப்படுத்தவும்.",
    },
    "not_selected": {
        "en": "Thank you {name}. We have gone with another supplier this time; we will ask you again next time.",
        "kn": "ಧನ್ಯವಾದ {name}. ಈ ಬಾರಿ ಬೇರೆ ಸಪ್ಲೈಯರ್ ಆಯ್ಕೆ ಮಾಡಿದ್ದೇವೆ; ಮುಂದಿನ ಬಾರಿ ಖಂಡಿತ ಕೇಳುತ್ತೇವೆ.",
        "hi": "धन्यवाद {name} जी। इस बार दूसरा सप्लायर चुना गया है; अगली बार ज़रूर पूछेंगे।",
        "ta": "நன்றி {name}. இந்த முறை வேறு சப்ளையரைத் தேர்ந்தெடுத்தோம்; அடுத்த முறை கண்டிப்பாக கேட்கிறோம்.",
    },
    "dispatch_ping": {
        "en": "Hello {name}, has PO {po} been dispatched? Please send the vehicle number.",
        "kn": "ನಮಸ್ಕಾರ {name}, PO {po} ಡಿಸ್ಪ್ಯಾಚ್ ಆಯಿತೇ? ವಾಹನ ಸಂಖ್ಯೆ ಕಳುಹಿಸಿ.",
        "hi": "नमस्ते {name} जी, PO {po} डिस्पैच हुआ क्या? गाड़ी नंबर भेज दीजिए।",
        "ta": "வணக்கம் {name}, PO {po} டிஸ்பாட்ச் ஆனதா? வாகன எண் அனுப்பவும்.",
    },
    "payment_ask": {
        "en": "Thank you {name}. For PO {po}, {amount} (incl. GST) will be paid {when}. How would you like "
              "to be paid: bank transfer (NEFT/RTGS) or UPI? Please confirm your account details.",
        "kn": "ಧನ್ಯವಾದ {name}. PO {po} ಗೆ {amount} (GST ಸೇರಿ) ಪಾವತಿ {when}. ಪಾವತಿ ಹೇಗೆ ಬೇಕು: ಬ್ಯಾಂಕ್ "
              "ವರ್ಗಾವಣೆ (NEFT/RTGS) ಅಥವಾ UPI? ದಯವಿಟ್ಟು ಖಾತೆ ವಿವರ ದೃಢಪಡಿಸಿ.",
        "hi": "धन्यवाद {name} जी। PO {po} के लिए {amount} (GST सहित) का भुगतान {when} होगा। भुगतान कैसे "
              "चाहिए: बैंक ट्रांसफर (NEFT/RTGS) या UPI? कृपया खाते का विवरण पुष्टि करें।",
        "ta": "நன்றி {name}. PO {po} க்கு {amount} (GST உட்பட) பணம் {when} செலுத்தப்படும். எப்படி "
              "வேண்டும்: வங்கி பரிமாற்றம் (NEFT/RTGS) அல்லது UPI? கணக்கு விவரங்களை உறுதிப்படுத்தவும்.",
    },
    "when_delivery": {
        "en": "on delivery, after our quality check",
        "kn": "ಡೆಲಿವರಿ ಮತ್ತು ಗುಣಮಟ್ಟ ಪರಿಶೀಲನೆಯ ನಂತರ",
        "hi": "डिलीवरी और क्वालिटी जाँच के बाद",
        "ta": "டெலிவரி மற்றும் தர சோதனைக்குப் பிறகு",
    },
    "when_credit": {
        "en": "within {days} days of delivery",
        "kn": "ಡೆಲಿವರಿಯಿಂದ {days} ದಿನಗಳ ಒಳಗೆ",
        "hi": "डिलीवरी के {days} दिनों के भीतर",
        "ta": "டெலிவரியிலிருந்து {days} நாட்களுக்குள்",
    },
    "payment_noted": {
        "en": "Noted, {name}: payment by {method} to {payee}. You will get the UTR when it is paid.",
        "kn": "ಸರಿ {name}: {payee} ಗೆ {method} ಮೂಲಕ ಪಾವತಿ. ಪಾವತಿಯಾದಾಗ UTR ಕಳುಹಿಸುತ್ತೇವೆ.",
        "hi": "ठीक है {name} जी: {payee} को {method} से भुगतान। भुगतान होते ही UTR भेजेंगे।",
        "ta": "சரி {name}: {payee} க்கு {method} மூலம் பணம். செலுத்தியதும் UTR அனுப்புவோம்.",
    },
    "remittance": {
        "en": "Payment sent for PO {po}: {amount} by {method}, UTR {utr}. Thank you, {name}.",
        "kn": "PO {po} ಪಾವತಿ ಮಾಡಲಾಗಿದೆ: {method} ಮೂಲಕ {amount}, UTR {utr}. ಧನ್ಯವಾದ {name}.",
        "hi": "PO {po} का भुगतान हो गया: {method} से {amount}, UTR {utr}। धन्यवाद {name} जी।",
        "ta": "PO {po} க்கு பணம் அனுப்பப்பட்டது: {method} மூலம் {amount}, UTR {utr}. நன்றி {name}.",
    },
    "rejection_note": {
        "en": "Hello {name}. From PO {po}, {kg} kg was rejected at our gate ({reason}). We will deduct {amount} "
              "from the payment unless you replace it. Please confirm.",
        "kn": "ನಮಸ್ಕಾರ {name}. PO {po} ನಿಂದ {kg} ಕೆಜಿ ಮಾಲು ತಿರಸ್ಕರಿಸಲಾಗಿದೆ ({reason}). ಬದಲಿ ಕೊಡದಿದ್ದರೆ ಪಾವತಿಯಿಂದ "
              "{amount} ಕಡಿತ ಮಾಡುತ್ತೇವೆ. ದಯವಿಟ್ಟು ದೃಢಪಡಿಸಿ.",
        "hi": "नमस्ते {name} जी। PO {po} में से {kg} किलो माल रिजेक्ट हुआ ({reason})। बदले में माल न मिला तो भुगतान से "
              "{amount} काटेंगे। कृपया पुष्टि करें।",
        "ta": "வணக்கம் {name}. PO {po} இல் {kg} கிலோ நிராகரிக்கப்பட்டது ({reason}). மாற்றித் தராவிட்டால் பணத்திலிருந்து "
              "{amount} கழிக்கப்படும். உறுதிப்படுத்தவும்.",
    },
    "short_note": {
        "en": "Hello {name}. PO {po}: we received {got} t against {qty} t, so we will pay for {got} t "
              "({amount} less). Please confirm.",
        "kn": "ನಮಸ್ಕಾರ {name}. PO {po}: {qty} ಟನ್ ಬದಲು {got} ಟನ್ ಬಂದಿದೆ; {got} ಟನ್‌ಗೆ ಮಾತ್ರ ಪಾವತಿ ({amount} ಕಡಿಮೆ). "
              "ದಯವಿಟ್ಟು ದೃಢಪಡಿಸಿ.",
        "hi": "नमस्ते {name} जी। PO {po}: {qty} टन की जगह {got} टन मिला, इसलिए {got} टन का ही भुगतान होगा ({amount} कम)। "
              "कृपया पुष्टि करें।",
        "ta": "வணக்கம் {name}. PO {po}: {qty} டன்னுக்கு பதில் {got} டன் வந்தது; {got} டன்னுக்கு மட்டும் பணம் "
              "({amount} குறைவு). உறுதிப்படுத்தவும்.",
    },
    # ---------------- owner-facing (Kannada first, English gloss) ----------------
    "inspect": {
        "en": "Please check the {material} from {name} at the gate. Is the quality OK and is the full {qty} t there?",
        "kn": "{name} ಅವರ {material} ಅನ್ನು ಗೇಟ್‌ನಲ್ಲಿ ಪರಿಶೀಲಿಸಿ. ಗುಣಮಟ್ಟ ಸರಿಯಿದೆಯೇ, ಪೂರ್ತಿ {qty} ಟನ್ ಬಂದಿದೆಯೇ?",
    },
    "ask_reject_kg": {
        "en": "How many kg were rejected, and why? For example: 120 kg, rusted edges.",
        "kn": "ಎಷ್ಟು ಕೆಜಿ ತಿರಸ್ಕರಿಸಿದಿರಿ, ಯಾಕೆ? ಉದಾ: 120 kg, ತುಕ್ಕು ಹಿಡಿದ ಅಂಚು.",
    },
    "ask_short_qty": {
        "en": "How much did you receive? For example: 1.9 t.",
        "kn": "ಎಷ್ಟು ಬಂದಿದೆ? ಉದಾ: 1.9 t.",
    },
    "score_update": {
        "en": "Rating for {name}: {before} → {after} out of 100 ({stars} of 5, {band}). {why}",
        "kn": "{name} ರೇಟಿಂಗ್: {before} → {after} / 100 ({stars}/5, {band}). {why}",
    },
    "payment_approval": {
        "en": "Pay {name} {amount} for PO {po}, due {due}. Method: {method}, {payee}. Approve the payment?",
        "kn": "PO {po} ಗೆ {name} ಅವರಿಗೆ {amount} ಪಾವತಿ, {due} ಒಳಗೆ. ವಿಧಾನ: {method}, {payee}. ಪಾವತಿಗೆ ಅನುಮೋದನೆ?",
    },
    "payment_link": {
        "en": "Payment sheet for {name}: {amount} by {method}. Open it, pay from your bank app, then send me the "
              "UTR (or enter it on the sheet).",
        "kn": "{name} ಪಾವತಿ ಹಾಳೆ: {method} ಮೂಲಕ {amount}. ತೆರೆದು ಬ್ಯಾಂಕ್ ಆ್ಯಪ್‌ನಿಂದ ಪಾವತಿಸಿ, ನಂತರ UTR ಕಳುಹಿಸಿ.",
    },
    "payment_hold_bank": {
        "en": "Careful: {name} has sent NEW bank details ({new}) that don't match the ones on file ({old}). "
              "This is how payment fraud happens. Call {name} on the number you already have before paying.",
        "kn": "ಎಚ್ಚರ: {name} ಹೊಸ ಬ್ಯಾಂಕ್ ವಿವರ ({new}) ಕಳುಹಿಸಿದ್ದಾರೆ, ದಾಖಲೆಯಲ್ಲಿರುವುದಕ್ಕೆ ({old}) ಹೊಂದುತ್ತಿಲ್ಲ. "
              "ಪಾವತಿ ವಂಚನೆ ಹೀಗೆಯೇ ಆಗುತ್ತದೆ. ಪಾವತಿಸುವ ಮೊದಲು ನಿಮ್ಮ ಬಳಿ ಇರುವ ನಂಬರ್‌ಗೆ ಕರೆ ಮಾಡಿ ಖಚಿತಪಡಿಸಿ.",
    },
    "payment_done": {
        "en": "Recorded: {amount} paid to {name}, UTR {utr}. Remittance advice sent. PO {po} is closed.",
        "kn": "ದಾಖಲಾಯಿತು: {name} ಅವರಿಗೆ {amount} ಪಾವತಿ, UTR {utr}. ರಸೀದಿ ಕಳುಹಿಸಲಾಗಿದೆ. PO {po} ಮುಗಿದಿದೆ.",
    },
    "won_advance": {
        "en": "{buyer} accepted at {price}/pc. I've sent them a {pct} advance request of {advance} with a payment "
              "link. The balance of {balance} is due by {due}, 45 days after delivery.",
        "kn": "{buyer} ಪೀಸ್‌ಗೆ {price} ಒಪ್ಪಿದ್ದಾರೆ. {pct} ಮುಂಗಡ {advance} ಗೆ ಪಾವತಿ ಲಿಂಕ್ ಕಳುಹಿಸಿದ್ದೇನೆ. ಬಾಕಿ {balance} "
              "{due} ಒಳಗೆ ಬರಬೇಕು (ಡೆಲಿವರಿಯಿಂದ 45 ದಿನ).",
    },
    "money_in": {
        "en": "{amount} received from {buyer} ({what}), UTR {utr}.",
        "kn": "{buyer} ಅವರಿಂದ {amount} ಬಂದಿದೆ ({what}), UTR {utr}.",
    },
    "overdue_owner": {
        "en": "{buyer} is {days} days late on {amount}. Under the MSMED Act they owe interest of {interest} so far. "
              "I've sent them a polite reminder.",
        "kn": "{buyer} {amount} ಪಾವತಿಯಲ್ಲಿ {days} ದಿನ ತಡ. MSMED ಕಾಯ್ದೆಯಂತೆ ಇಲ್ಲಿಯವರೆಗೆ {interest} ಬಡ್ಡಿ ಆಗಿದೆ. "
              "ವಿನಯದ ನೆನಪೋಲೆ ಕಳುಹಿಸಿದ್ದೇನೆ.",
    },

    "ack_purchase": {
        "en": "OK sir. {qty} t of {material} for the {customer} order. Needed by {need_by} "
              "(order due {due}). I have asked {n} suppliers for rates.",
        "kn": "ಸರಿ ಸರ್. {customer} ಆರ್ಡರ್‌ಗೆ {qty} ಟನ್ {material}. {need_by} ಒಳಗೆ ಬೇಕು (ಆರ್ಡರ್ {due}). "
              "{n} ಸಪ್ಲೈಯರ್‌ಗಳಿಗೆ ದರ ಕೇಳಿದ್ದೇನೆ.",
    },
    "approval": {
        "en": "{n} quotes in. Recommended: {name} at {rate}/t, landed total {landed}, arrives by {arrives}. Approve?",
        "kn": "{n} ದರಗಳು ಬಂದಿವೆ. ಶಿಫಾರಸು: {name}, ಟನ್‌ಗೆ {rate}, ಒಟ್ಟು {landed}, {arrives} ಒಳಗೆ ತಲುಪುತ್ತದೆ. ಅನುಮೋದಿಸಲೇ?",
    },
    "po_sent": {
        "en": "PO {po} sent to {name}: {qty} t at {rate}/t, delivery {delivery}. I will watch the dispatch.",
        "kn": "PO {po} {name} ಅವರಿಗೆ ಕಳುಹಿಸಿದ್ದೇನೆ: {qty} ಟನ್, ಟನ್‌ಗೆ {rate}, ಡೆಲಿವರಿ {delivery}. ಡಿಸ್ಪ್ಯಾಚ್ ಮೇಲೆ ಗಮನ ಇಡುತ್ತೇನೆ.",
    },
    "dispatch_alert": {
        "en": "Alert: {name} has not confirmed dispatch of PO {po} (due {delivery}). Backup: {backup}.",
        "kn": "ಎಚ್ಚರಿಕೆ: {name} ಇನ್ನೂ PO {po} ಡಿಸ್ಪ್ಯಾಚ್ ದೃಢಪಡಿಸಿಲ್ಲ ({delivery}). ಬ್ಯಾಕಪ್: {backup}.",
    },
    "delivered_check": {
        "en": "{name} says the {material} has been delivered. Did you receive {qty} t?",
        "kn": "{name} ಹೇಳುತ್ತಾರೆ {material} ತಲುಪಿದೆ. {qty} ಟನ್ ಸಿಕ್ಕಿತೇ?",
    },
    "closed": {
        "en": "Done. {name} delivered {when}. Scorecard updated: {score}.",
        "kn": "ಮುಗಿಯಿತು. {name} {when} ಡೆಲಿವರಿ ಮಾಡಿದರು. ಸ್ಕೋರ್‌ಕಾರ್ಡ್ ಅಪ್‌ಡೇಟ್: {score}.",
    },
    "quote_draft": {
        "en": "Quote ready for {buyer}: {pieces} {part} at {price}/pc, total {total}, delivery {delivery}. "
              "Cost {cost}/pc.",
        "kn": "{buyer} ಗೆ ಕೋಟ್ ಸಿದ್ಧ: {pieces} {part}, ಪೀಸ್‌ಗೆ {price}, ಒಟ್ಟು {total}, ಡೆಲಿವರಿ {delivery}. "
              "ಖರ್ಚು ಪೀಸ್‌ಗೆ {cost}.",
    },
    "quote_blocked": {
        "en": "Blocked. At {price}/pc this quote loses {loss}. Minimum safe price at {margin} margin: {safe} "
              "per piece. Say 'override: <reason>' to send anyway.",
        "kn": "ತಡೆಹಿಡಿದಿದ್ದೇನೆ. ಪೀಸ್‌ಗೆ {price} ದರದಲ್ಲಿ ಈ ಕೋಟ್‌ನಿಂದ {loss} ನಷ್ಟವಾಗುತ್ತದೆ. {margin} ಲಾಭಾಂಶದೊಂದಿಗೆ "
              "ಕನಿಷ್ಠ ಸುರಕ್ಷಿತ ಬೆಲೆ: ಪೀಸ್‌ಗೆ {safe}. ಆದರೂ ಕಳುಹಿಸಬೇಕಾದರೆ 'override: <ಕಾರಣ>' ಎಂದು ಹೇಳಿ.",
    },
    "quote_sent": {
        "en": "Quote sent to {buyer}: {price}/pc for {pieces} pcs, valid 7 days.",
        "kn": "{buyer} ಗೆ ಕೋಟ್ ಕಳುಹಿಸಿದ್ದೇನೆ: ಪೀಸ್‌ಗೆ {price}, {pieces} ಪೀಸ್, 7 ದಿನ ಮಾನ್ಯ.",
    },
    "frozen": {
        "en": "Stopped. All open work is paused. Say 'resume' to continue.",
        "kn": "ನಿಲ್ಲಿಸಿದ್ದೇನೆ. ಎಲ್ಲಾ ಕೆಲಸ ತಡೆಹಿಡಿಯಲಾಗಿದೆ. ಮುಂದುವರಿಸಲು 'resume' ಎಂದು ಹೇಳಿ.",
    },
    "resumed": {
        "en": "Resumed. Picking up where we left off.",
        "kn": "ಮುಂದುವರಿಸುತ್ತಿದ್ದೇನೆ.",
    },
    "help": {
        "en": "Tell me what you need, e.g. '2 ton 2 mm MS sheet for Ravi order', or forward a buyer enquiry. "
              "Say 'status' for open work, 'stop' to pause everything.",
        "kn": "ಏನು ಬೇಕು ಹೇಳಿ, ಉದಾ: 'Ravi order-ge 2 ton 2 mm MS sheet', ಅಥವಾ ಬೈಯರ್ ಎನ್‌ಕ್ವೈರಿ ಫಾರ್ವರ್ಡ್ ಮಾಡಿ. "
              "'status' - ನಡೆಯುತ್ತಿರುವ ಕೆಲಸ, 'stop' - ಎಲ್ಲಾ ನಿಲ್ಲಿಸಲು.",
    },
    "clarify_qty": {
        "en": "How much {material} do you need, and for which order?",
        "kn": "ಎಷ್ಟು {material} ಬೇಕು, ಯಾವ ಆರ್ಡರ್‌ಗೆ?",
    },
}


def render(intent: str, lang: str, **facts) -> tuple[str, str]:
    """Return (text in `lang`, English gloss). Falls back to English if a language is missing."""
    table = TEMPLATES[intent]
    en = table["en"].format(**facts)
    native = table.get(lang)
    if not native or lang == "en":
        return en, en
    return native.format(**facts), en
