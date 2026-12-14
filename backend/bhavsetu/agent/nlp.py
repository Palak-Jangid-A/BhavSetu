"""Offline, rule-based reading of owner and supplier messages.

This is the fallback (and the default with no API key). It handles typed and
transcribed WhatsApp messages in English and romanised Kannada, Hindi and Tamil,
plus a few native-script number words. The Sarvam provider replaces it when a
key is set, and falls back to it if a call fails.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta

from .models import OwnerIntent, SupplierReply
from .seed import MATERIALS, ROUTINGS, match_material

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

NUMBER_WORDS = {
    "half": 0.5, "ardha": 0.5, "aadha": 0.5, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "ondu": 1, "ond": 1, "eradu": 2, "yeradu": 2, "mooru": 3, "muru": 3, "nalku": 4, "naalku": 4, "aidu": 5,
    "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5, "onnu": 1, "rendu": 2, "moonu": 3, "naalu": 4,
    "ಒಂದು": 1, "ಎರಡು": 2, "ಮೂರು": 3, "ನಾಲ್ಕು": 4, "ಐದು": 5, "एक": 1, "दो": 2, "तीन": 3, "चार": 4,
    "ஒன்று": 1, "இரண்டு": 2, "மூன்று": 3,
}
TON_WORDS = r"(?:t|ton|tons|tonne|tonnes|mt|ಟನ್|टन|டன்)"

YES = r"\b(yes|ya|yeah|haan|han|ha|ji|sari|houdu|hoon|aamaa|ama|correct|sahi|ok|okay|done|agreed|agree|confirm|confirmed|theek|fine|deal)\b"
NO = r"\b(no|nahi|nahin|illa|beda|not possible|cannot|can't|cant|sorry|final|mudiyadhu|mudiyathu|earliest)\b"


def normalize(text: str) -> str:
    """Lower-case, strip diacritics (ḍ -> d) and convert Indic digits to ASCII."""
    out = []
    for ch in unicodedata.normalize("NFKD", text):
        if unicodedata.combining(ch) and ch.isascii() is False and unicodedata.category(ch) == "Mn" \
                and ord(ch) < 0x0900:
            continue
        if ch.isdigit() and not ch.isascii():
            out.append(str(unicodedata.digit(ch, 0)))
            continue
        out.append(ch)
    return unicodedata.normalize("NFC", "".join(out)).lower()


def _num(s: str) -> float:
    return float(s.replace(",", ""))


AMOUNT = r"(?:₹|rs\.?|inr)?\s*(\d{1,3}(?:,\d{2,3})+|\d+(?:\.\d+)?)\s*(k|lakh|lac)?"


def parse_amount(s: str) -> float | None:
    m = re.search(AMOUNT, s.lower())
    if not m:
        return None
    value = _num(m.group(1))
    if m.group(2) == "k":
        value *= 1000
    elif m.group(2) in ("lakh", "lac"):
        value *= 100000
    return value


# ---------------------------------------------------------------- dates

def _year_for(month: int, day: int, today: date) -> date | None:
    for year in (today.year, today.year + 1):
        try:
            d = date(year, month, day)
        except ValueError:
            return None
        if d >= today - timedelta(days=30):
            return d
    return None


NATIVE_MONTHS = {
    1: ["ಜನವರಿ", "जनवरी", "ஜனவரி"], 2: ["ಫೆಬ್ರವರಿ", "फ़रवरी", "फरवरी", "பிப்ரவரி"], 3: ["ಮಾರ್ಚ್", "मार्च", "மார்ச்"],
    4: ["ಏಪ್ರಿಲ್", "अप्रैल", "ஏப்ரல்"], 5: ["ಮೇ", "मई", "மே"], 6: ["ಜೂನ್", "जून", "ஜூன்"], 7: ["ಜುಲೈ", "जुलाई", "ஜூலை"],
    8: ["ಆಗಸ್ಟ್", "अगस्त", "ஆகஸ்ட்"], 9: ["ಸೆಪ್ಟೆಂಬರ್", "सितंबर", "सितम्बर", "செப்டம்பர்"],
    10: ["ಅಕ್ಟೋಬರ್", "अक्टूबर", "அக்டோபர்"], 11: ["ನವೆಂಬರ್", "नवंबर", "नवम्बर", "நவம்பர்"],
    12: ["ಡಿಸೆಂಬರ್", "दिसंबर", "दिसम्बर", "டிசம்பர்"],
}
WEEKDAYS = {
    0: ["monday", "mon", "somvar", "somavara", "somavaara"], 1: ["tuesday", "tue", "mangalvar", "mangalavara"],
    2: ["wednesday", "wed", "budhvar", "budhavara"], 3: ["thursday", "thu", "thurs", "guruvar", "guruvara"],
    4: ["friday", "fri", "shukravar", "shukravara"], 5: ["saturday", "sat", "shanivar", "shanivara"],
    6: ["sunday", "sun", "ravivar", "bhanuvara"],
}


def _native_month_re() -> tuple[str, dict[str, int]]:
    lookup = {normalize(word): month for month, words in NATIVE_MONTHS.items() for word in words}
    alternation = "|".join(sorted((re.escape(w) for w in lookup), key=len, reverse=True))
    return alternation, lookup


def find_dates(text: str, today: date) -> list[tuple[int, date]]:
    """All dates in the text with their positions."""
    t = normalize(text)
    found: list[tuple[int, date]] = []
    alternation, lookup = _native_month_re()
    for m in re.finditer(rf"(\d{{1,2}})\s*({alternation})|({alternation})\s*(\d{{1,2}})", t):
        day = int(m.group(1) or m.group(4))
        month = lookup[m.group(2) or m.group(3)]
        d = _year_for(month, day, today)
        if d:
            found.append((m.start(), d))
    for m in re.finditer(r"\b(?:next\s+)?(" + "|".join(w for ws in WEEKDAYS.values() for w in ws) + r")\b", t):
        target = next(k for k, ws in WEEKDAYS.items() if m.group(1) in ws)
        ahead = (target - today.weekday()) % 7 or 7
        found.append((m.start(), today + timedelta(days=ahead)))
    for m in re.finditer(r"\b(\d{1,2})(?:st|nd|rd|th)?\s*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*", t):
        d = _year_for(MONTHS[m.group(2)], int(m.group(1)), today)
        if d:
            found.append((m.start(), d))
    for m in re.finditer(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{1,2})\b", t):
        d = _year_for(MONTHS[m.group(1)], int(m.group(2)), today)
        if d and not any(abs(p - m.start()) < 8 for p, _ in found):
            found.append((m.start(), d))
    for m in re.finditer(r"\b(\d{1,2})[/.\-](\d{1,2})(?:[/.\-](\d{2,4}))?\b", t):
        day, month = int(m.group(1)), int(m.group(2))
        if 1 <= month <= 12:
            d = _year_for(month, day, today)
            if d:
                found.append((m.start(), d))
    for m in re.finditer(r"\b(\d{1,2})\s*days?\b", t):
        before, after = t[max(0, m.start() - 12):m.start()], t[m.end():m.end() + 12]
        if re.search(r"credit|udhaar|udhar|kadan|payment", before + after):
            continue                                   # "30 days credit" is a payment term, not a date
        found.append((m.start(), today + timedelta(days=int(m.group(1)))))
    for m in re.finditer(r"\b(?:within|in|one|1)\s+(?:a\s+)?week\b", t):
        found.append((m.start(), today + timedelta(days=7)))
    for m in re.finditer(r"\b(parso|parson|naadidu|nadidu)\b", t):
        found.append((m.start(), today + timedelta(days=2)))
    for m in re.finditer(r"\b(tomorrow|naale|kal|naalai)\b", t):
        found.append((m.start(), today + timedelta(days=1)))
    for m in re.finditer(r"\b(today|ivattu|ivathu|aaj|indru)\b", t):
        found.append((m.start(), today))
    if not found:
        for m in re.finditer(r"\b(\d{1,2})(st|nd|rd|th)\b", t):
            day = int(m.group(1))
            for months_ahead in (0, 1):
                month = (today.month - 1 + months_ahead) % 12 + 1
                year = today.year + (1 if today.month + months_ahead > 12 else 0)
                try:
                    d = date(year, month, day)
                except ValueError:
                    continue
                if d >= today:
                    found.append((m.start(), d))
                    break
    found.sort()
    return found


def first_date(text: str, today: date) -> date | None:
    dates = find_dates(text, today)
    return dates[0][1] if dates else None


# ---------------------------------------------------------------- owner

def parse_owner_text(text: str, today: date, orders: list[dict], buyers: list[str]) -> OwnerIntent:
    t = normalize(text).strip()
    words = re.findall(r"[\w']+", t)
    short = len(words) <= 5

    if re.search(r"\b(stop|ruko|niliso|nillisi|band karo|pause)\b", t):
        return OwnerIntent(intent="stop")
    if re.search(r"\b(resume|continue|chalu|munduvarisi)\b", t):
        return OwnerIntent(intent="resume")
    m = re.search(r"override\s*[:\-]?\s*(.+)", t)
    if m:
        return OwnerIntent(intent="override", reason=m.group(1).strip())
    m = re.search(r"\b(?:send|quote|kalisi|kalsi|bhejo|bhej do)\b[^\d₹]{0,20}(?:₹|rs\.?)?\s*(\d+(?:\.\d+)?)", t) \
        or re.search(r"(?:₹|rs\.?)?\s*(\d+(?:\.\d+)?)\s*(?:rupees|rs)?\s*(?:ge|ko|ku)\s*(?:kalisi|kalsi|bhejo|send|anuppu)", t)
    if m and not re.search(r"\b(enquiry|inquiry)\b", t):
        return OwnerIntent(intent="price", price=float(m.group(1)))

    if re.search(r"\b(enquiry|inquiry|rfq from|buyer wants|order enquiry)\b", t) or \
            re.search(r"\d[\d,]*\s*(?:nos|pcs|pieces|brackets)\b", t):
        return _parse_enquiry(text, t, today, buyers)

    material = match_material(t)
    qty, unit = _quantity(t)
    if material and qty:
        return OwnerIntent(
            intent="purchase", material=material, quantity=qty, unit=unit,
            thickness_mm=_float(r"(\d+(?:\.\d+)?)\s*mm\b", t), order_ref=_order_ref(t, orders),
        )

    if short and re.search(r"\b(received|bandide|bantu|mil gaya|mila|vandhuchu|got it)\b", t):
        return OwnerIntent(intent="received")
    if short and re.search(r"\b(change|badlisi|badlo|maathu|maattu|bere|another|other supplier|dusra|doosra|vera)\b", t):
        return OwnerIntent(intent="change")
    if short and re.search(r"\b(reject|cancel|beda|nahi chahiye|vendam)\b", t):
        return OwnerIntent(intent="reject")
    if short and re.search(YES + r"|\bapprove[d]?\b", t):
        return OwnerIntent(intent="approve")
    if re.search(r"\b(status|update|progress|enaaythu|enaytu|enu\s*aa?y?(?:thu|tu)|kya hua|enna aa?chu)\b", t):
        return OwnerIntent(intent="status")
    if re.search(r"\b(help|sahaya|madad)\b", t):
        return OwnerIntent(intent="help")
    if material and not qty:
        return OwnerIntent(intent="purchase", material=material, order_ref=_order_ref(t, orders),
                           thickness_mm=_float(r"(\d+(?:\.\d+)?)\s*mm\b", t), confidence=0.4)
    return OwnerIntent(intent="unknown", confidence=0.3)


def _float(pattern: str, t: str) -> float | None:
    m = re.search(pattern, t)
    return float(m.group(1)) if m else None


def _quantity(t: str) -> tuple[float | None, str | None]:
    m = re.search(rf"(\d+(?:\.\d+)?)\s*{TON_WORDS}(?![a-z])", t)
    if m:
        return float(m.group(1)), "t"
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*kg\b", t)
    if m:
        return _num(m.group(1)) / 1000, "t"
    for word, value in NUMBER_WORDS.items():
        if re.search(rf"(?<!\w){re.escape(word)}\s*{TON_WORDS}(?!\w)", t):
            return float(value), "t"
    return None, None


def _order_ref(t: str, orders: list[dict]) -> str | None:
    for o in orders:
        if o["customer"].lower() in t or o["ref"].lower() in t or o["customer"].split()[0].lower() in t.split():
            return o["ref"]
    return None


def _parse_enquiry(original: str, t: str, today: date, buyers: list[str]) -> OwnerIntent:
    buyer = next((b for b in buyers if b.lower() in t), None)
    if not buyer:
        m = re.search(r"(?:enquiry|inquiry)\s*(?:from)?\s*[:\-]?\s*([A-Z][\w&.]*(?:\s+[A-Z][\w&.]*)*)", original)
        buyer = m.group(1).strip() if m else None
    pieces = re.search(r"(\d[\d,]*)\s*(?:nos|pcs|pieces|units)?\s*(?:ms\s+)?(?:brackets?|pcs|pieces|nos|units)\b", t)
    part = next((p for p in ROUTINGS if p in t), None)
    finish = None
    for p in ROUTINGS.values():
        for f in p["finishes"]:
            if f in t or f.replace(" ", "") in t.replace(" ", "") or (f == "powder coat" and "powder" in t):
                finish = f
    target = re.search(r"(?:₹|rs\.?)\s*(\d+(?:\.\d+)?)\s*(?:/|per)\s*(?:pc|piece|pcs|nos|no)\b", t) \
        or re.search(r"target[^\d]{0,15}(\d+(?:\.\d+)?)", t)
    need_by = None
    m = re.search(r"(?:need(?:ed)? by|by|delivery|before)\s+(.{0,25})", t)
    if m:
        need_by = first_date(m.group(1), today)
    return OwnerIntent(
        intent="enquiry", buyer=buyer, part=part or "bracket",
        pieces=int(_num(pieces.group(1))) if pieces else None,
        kg_per_piece=_float(r"(\d+(?:\.\d+)?)\s*kg\s*(?:each|per piece|/pc|per pc|a piece)", t),
        thickness_mm=_float(r"(\d+(?:\.\d+)?)\s*mm\b", t), finish=finish,
        need_by=need_by or first_date(t, today), target_price=float(target.group(1)) if target else None,
        material=match_material(t) or (ROUTINGS.get(part or "bracket", {}).get("material")),
    )


# ---------------------------------------------------------------- supplier

FREIGHT_KW = (r"(?:freight|transport|transportation|cartage|delivery charges?|bhada|bhaada|lorry|"
              + "|".join(re.escape(normalize(w)) for w in ("भाड़ा", "भाडा", "ಸಾಗಣೆ", "ಸಾಗಾಟ", "போக்குவரத்து")) + ")")
LOADING_KW = r"(?:loading|unloading|hamali|coolie)"


def parse_supplier_text(text: str, today: date, pending: dict | None = None) -> SupplierReply:
    t = normalize(text)
    kind_ctx = (pending or {}).get("type")
    yes = bool(re.search(YES, t))
    no = bool(re.search(NO, t))

    if kind_ctx == "po":
        if re.search(r"\b(delivered|unloaded|reached|received at|delivery done|mal bandide)\b", t):
            return SupplierReply(kind="delivered", note=text)
        if re.search(r"\b(dispatched|dispatch done|vehicle|loaded|on the way|nikal\s*ga(?:ya|yi|ye)|left|rawana)\b", t):
            return SupplierReply(kind="dispatched", dispatch_date=today, note=text)
        if re.search(r"\b(received|receive|confirm|confirmed|noted|ok)\b", t):
            return SupplierReply(kind="po_ack", delivery_date=_delivery_date(t, today), note=text)
        return SupplierReply(kind="other", note=text)

    rate = _rate(t)
    reply = SupplierReply(kind="other", note=text, rate=rate)
    reply.gst_included = _gst(t)
    reply.freight, reply.freight_free, reply.ex_works = _freight(t)
    reply.loading = _kw_amount(LOADING_KW, t)
    reply.credit_days = _credit(t)
    reply.delivery_date = _delivery_date(t, today)
    reply.dispatch_date = _dispatch_date(t, today)

    if kind_ctx == "counter":
        ask = pending.get("ask_rate")
        ask_date = pending.get("ask_date")
        # "64,000 ok but 10 Dec not possible": the rate and the date each get their own clause
        clauses = [c for c in re.split(r"\bbut\b|[,.;]|\band\b", t) if c.strip()]
        date_clauses = [c for c in clauses if find_dates(c, today) or re.search(r"deliver|dely|date|earlier", c)]
        rate_clauses = [c for c in clauses if c not in date_clauses] or clauses
        rate_text = " ".join(rate_clauses)
        if ask is not None:
            if rate is not None and abs(rate - ask) < 1 and not re.search(r"\b(sorry|not possible|cannot)\b", rate_text) \
                    or (rate is None and yes and not no):
                reply.kind = "accept"
                reply.rate = ask
            elif rate is not None and rate < pending.get("current_rate", float("inf")):
                reply.kind = "counter"
            else:
                reply.kind = "decline"
        if ask_date:
            ask_d = date.fromisoformat(ask_date)
            later = bool(reply.delivery_date and reply.delivery_date > ask_d)
            date_text = " ".join(date_clauses) or t
            d_yes, d_no = bool(re.search(YES, date_text)), bool(re.search(NO, date_text))
            if later or (d_no and not d_yes) or (d_no and re.search(r"not possible|cannot|can't", date_text)):
                reply.date_answer = "no"
            elif d_yes or reply.delivery_date:
                reply.date_answer = "ok"
            if ask is None:
                reply.kind = "date_no" if reply.date_answer == "no" else "date_ok"
        reply.confidence = 0.92
        return reply

    if kind_ctx == "confirm":
        if rate is not None and abs(rate - pending.get("rate", rate)) > 1:
            reply.kind = "quote"
        elif yes and not re.search(r"\b(no|nahi|illa)\b", t):
            reply.kind = "confirm_yes"
        elif no:
            reply.kind = "confirm_no"
        reply.confidence = 0.97
        return reply

    if rate is not None:
        reply.kind = "quote"
        reply.confidence = 0.95
    elif re.search(r"\b(no stock|not available|nahi hai|illa stock|out of stock|cannot supply|"
                   r"stock\s*(?:illa|ille|illai|nahi|nahin|khatam))\b", t):
        reply.kind = "decline"
    return reply


def _rate(t: str) -> float | None:
    per_kg = re.search(r"(?:₹|rs\.?)?\s*(\d{2,3}(?:\.\d+)?)\s*(?:rs|rupees?|rupay|rupaye|rupaiya)?\s*"
                       r"(?:/|per|a)?\s*(?:kg|kilo)\b", t)
    if per_kg and 20 <= float(per_kg.group(1)) <= 400:
        return float(per_kg.group(1)) * 1000
    candidates = []
    for m in re.finditer(r"(?:₹|rs\.?|inr)?\s*(\d{1,3}(?:,\d{2,3})+|\d{4,7}(?:\.\d+)?)\s*(k\b)?", t):
        value = _num(m.group(1)) * (1000 if m.group(2) else 1)
        before = t[max(0, m.start() - 16):m.start()]
        after = t[m.end():m.end() + 14]
        if re.search(FREIGHT_KW + "|" + LOADING_KW, before):
            continue
        if re.match(r"\s*(mm|days?|kg|pcs)", after):
            continue
        per_unit = re.match(rf"\s*(?:/|per|a|-)?\s*{TON_WORDS}|\s*(?:/t\b|pmt|ton-ukku|tonnukku|/-)", after)
        if 10000 <= value <= 500000:
            candidates.append((0 if per_unit else 1, m.start(), value))
    if not candidates:
        m = re.search(r"(\d{2})(?:\.(\d))?\s*k\b", t)
        return float(m.group(1)) * 1000 if m else None
    candidates.sort()
    return candidates[0][2]


def _kw_amount(keyword: str, t: str) -> float | None:
    m = re.search(keyword + r"[^\d₹]{0,12}(?:₹|rs\.?)?\s*(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(k\b)?", t)
    if not m:
        return None
    value = _num(m.group(1)) * (1000 if m.group(2) else 1)
    return plausible_charge(value)


def plausible_charge(value: float | None) -> float | None:
    """Freight or loading for a truckload is at least ₹100; anything less is a misreading
    (e.g. '3k' read as 3), so treat it as unknown and let the supplier profile estimate it."""
    if value is None or value == 0:
        return value
    return value if 100 <= value <= 200_000 else None


def _freight(t: str) -> tuple[float | None, bool, bool]:
    if re.search(r"\b(free delivery|freight free|door delivery free|transport free|delivery free|for destination|"
                 r"freight (?:our side|by us|included|inclusive|paid)|(?:incl(?:uding|usive)?\.?(?: of)?|with)"
                 r"[\w\s&,]{0,12}(?:freight|transport))\b", t):
        return 0.0, True, False
    ex_works = bool(re.search(r"\b(ex[\s\-]?w(?:or)?ks|ex[\s\-]?works|exw|ex[\s\-]?godown|ex[\s\-]?yard)\b", t))
    return _kw_amount(FREIGHT_KW, t), False, ex_works


def _gst(t: str) -> bool | None:
    if re.search(r"(gst\s*(extra|ext|excl|additional|alag)|\+\s*gst|plus gst|excluding gst|without gst)", t):
        return False
    if re.search(r"(incl(?:uding|usive)?\.?\s*(of\s*)?gst|gst\s*incl|with gst|gst included|all inclusive)", t):
        return True
    return None


def _credit(t: str) -> int | None:
    m = re.search(r"(\d{1,3})\s*days?\s*(?:credit|udhaar|udhar|kadan)", t) or \
        re.search(r"credit\s*(?:of\s*)?(\d{1,3})\s*days?", t)
    if m:
        return int(m.group(1))
    if re.search(r"\b(advance|cash|immediate payment|against delivery)\b", t):
        return 0
    return None


def _delivery_date(t: str, today: date) -> date | None:
    for pos, d in find_dates(t, today):
        window = t[max(0, pos - 25):pos + 25]
        if "dispatch" not in window or re.search(r"deliver|dely|reach|supply", window):
            return d
    return None


def _dispatch_date(t: str, today: date) -> date | None:
    for pos, d in find_dates(t, today):
        if "dispatch" in t[max(0, pos - 25):pos + 25]:
            return d
    return None


def material_label(key: str) -> str:
    return MATERIALS.get(key, {}).get("label", key.replace("_", " "))
