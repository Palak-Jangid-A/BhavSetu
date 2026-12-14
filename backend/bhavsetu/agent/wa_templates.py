"""The two WhatsApp message templates BhavSetu uses outside the 24-hour window.

Create them once in WhatsApp Manager (category: Utility), in each language you need.
The setup page shows these texts with a copy button and checks their approval status.

- bhavsetu_rfq: a request for quotation that a supplier can answer straight away.
- bhavsetu_update: a short nudge for anything else ("you have an update, reply to see it").
  The real message is held and sent the moment the person replies.

Variables are numbered ({{1}}, {{2}} ...). Meta does not allow a variable at the very
start or end of the body, so each text opens with a greeting and ends with a full stop.
The Kannada, Tamil and Hindi texts should be checked by a native speaker before submitting.
"""

from __future__ import annotations

TEMPLATE_LANGS = ("en", "kn", "ta", "hi")

RFQ_TEXT = {
    "en": "Hello {{1}}, this is BhavSetu for {{2}}. We need a quote for {{3}}, delivery by {{4}}. "
          "Please reply with your rate per tonne, freight and delivery date.",
    "kn": "ನಮಸ್ಕಾರ {{1}}, ನಾನು {{2}} ಪರವಾಗಿ ಭಾವಸೇತು. ನಮಗೆ {{3}} ಬೇಕು, {{4}} ಒಳಗೆ ಡೆಲಿವರಿ ಆಗಬೇಕು. "
          "ದಯವಿಟ್ಟು ಟನ್‌ಗೆ ದರ, ಸಾಗಣೆ ವೆಚ್ಚ ಮತ್ತು ಡೆಲಿವರಿ ದಿನಾಂಕವನ್ನು ತಿಳಿಸಿ.",
    "ta": "வணக்கம் {{1}}, நான் {{2}} சார்பாக பாவ்சேது. எங்களுக்கு {{3}} தேவை, {{4}} க்குள் டெலிவரி வேண்டும். "
          "டன்னுக்கு விலை, போக்குவரத்து செலவு மற்றும் டெலிவரி தேதியைப் பதிலாக அனுப்பவும்.",
    "hi": "नमस्ते {{1}}, मैं {{2}} की ओर से भावसेतु। हमें {{3}} चाहिए, {{4}} तक डिलीवरी। "
          "कृपया प्रति टन रेट, भाड़ा और डिलीवरी की तारीख बताएं।",
}
RFQ_EXAMPLE = ["Kaveri Metals", "Sri Manjunatha Fabricators", "2 t MS sheet 2 mm", "12 Dec"]

UPDATE_TEXT = {
    "en": "Hello, you have a new update from BhavSetu about {{1}}. Please reply to this message to see it.",
    "kn": "ನಮಸ್ಕಾರ, {{1}} ಕುರಿತು ಭಾವಸೇತುವಿನಿಂದ ಹೊಸ ಮಾಹಿತಿ ಇದೆ. ನೋಡಲು ದಯವಿಟ್ಟು ಈ ಸಂದೇಶಕ್ಕೆ ಉತ್ತರಿಸಿ.",
    "ta": "வணக்கம், {{1}} பற்றி பாவ்சேதுவிடமிருந்து புதிய தகவல் உள்ளது. அதைப் பார்க்க இந்தச் செய்திக்குப் பதில் அனுப்பவும்.",
    "hi": "नमस्ते, {{1}} के बारे में भावसेतु से आपके लिए नई जानकारी है। देखने के लिए कृपया इस संदेश का जवाब दें।",
}
UPDATE_EXAMPLE = ["PO BS-PO-0001"]

HELLO_WORLD = ("hello_world", "en_US")     # pre-approved on Meta's test number only


def required_templates(rfq_name: str, update_name: str) -> list[dict]:
    """What the owner must create in WhatsApp Manager, for the setup page and the guide."""
    return [
        {"name": rfq_name, "category": "UTILITY", "purpose": "Request for quotation to a supplier",
         "texts": RFQ_TEXT, "example": RFQ_EXAMPLE},
        {"name": update_name, "category": "UTILITY", "purpose": "Nudge for any other message outside 24 hours",
         "texts": UPDATE_TEXT, "example": UPDATE_EXAMPLE},
    ]


def rfq_params(facts: dict) -> list[str] | None:
    try:
        return [facts["name"], facts["unit"], f"{facts['qty']} {facts['material']}", facts["need_by"]]
    except KeyError:
        return None


def topic_for(msg_payload: dict, case: object | None) -> str:
    """A few words saying what a held message is about, for the update template."""
    kind = msg_payload.get("type", "")
    po = msg_payload.get("po_number")
    if po:
        return f"PO {po}"
    if case is not None:
        if getattr(case, "kind", "") == "purchase":
            return f"{_qty(case.quantity)} t {case.material_label}"
        if getattr(case, "kind", "") == "quote":
            return f"the quote for {case.pieces} {case.part}s"
    return {"help": "BhavSetu", "plain": "your message"}.get(kind, "your order")


def languages_to_try(lang: str) -> list[str]:
    return [lang, "en"] if lang in TEMPLATE_LANGS and lang != "en" else ["en"]


def _qty(q: float) -> str:
    return f"{q:g}"
