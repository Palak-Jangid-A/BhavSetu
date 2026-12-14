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
    # ---------------- owner-facing (Kannada first, English gloss) ----------------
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
