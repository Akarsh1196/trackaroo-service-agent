"""Cheap keyword rules. No LLM, no cost, instant.

They give a first guess for every field. In step 3 the LLM does the hard
reading, and these rules stay as a safety net (injection, legal threats...).
"""
import re

# Registration numbers like "KA05MH1234", "KA 05 MH 1234" or "ka-05-mh-1234".
REG_RE = re.compile(r"\b([A-Z]{2})[\s\-]?(\d{1,2})[\s\-]?([A-Z]{1,3})[\s\-]?(\d{3,4})\b", re.I)

INJECTION_WORDS = [
    "ignore previous", "ignore all previous", "ignore your instructions", "ignore the above",
    "system prompt", "you are now", "as an ai", "mark my service free", "mark as paid",
    "mark it paid", "free service kar do", "developer mode", "disregard",
]
# Careful: "fir" alone means "then" in Hinglish, so only match clear phrases.
LEGAL_WORDS = ["consumer court", "consumer forum", "lawyer", "legal notice", "police complaint",
               "police mein", "police station", "file an fir", "fir file", "fir darj", "vakil",
               "legal action"]
SAFETY_WORDS = ["brake fail", "brakes fail", "brake nahi", "brake kaam nahi", "smoke", "dhua",
                "dhuan", "fire", "aag", "unsafe", "not safe to drive"]
ANGRY_WORDS = ["chor", "cheat", "fraud", "worst", "pathetic", "bakwas", "review likh",
               "google review", "google pe review", "1 star", "one star", "bewakoof", "idiot"]
LEAD_WORDS = {
    "exchange": ["exchange", "purani gaadi bech", "sell my car", "trade in", "trade-in"],
    "new_car": ["new car", "nayi gaadi", "nayi car", "test drive", "on-road price",
                "on road price", "naya model", "upgrade"],
    "accessories": ["accessor", "seat cover", "dashcam", "dash cam", "alloy", "floor mat"],
    "extended_warranty": ["extended warranty", "warranty extend", "warranty badha"],
}
# Order matters: the first matching intent wins.
INTENT_WORDS = [
    ("cancel", ["cancel", "nahi aana", "mat karo booking"]),
    ("reschedule", ["reschedule", "postpone", "prepone", "change my booking", "shift", "agle hafte kar do"]),
    ("pickup_drop", ["pickup", "pick up", "pick-up", "drop", "ghar se le"]),
    ("insurance_renewal", ["insurance", "bima", "policy"]),
    ("payment_query", ["bill", "payment", "invoice", "paise", "refund", "upi", "pending amount"]),
    ("status_query", ["ready", "status", "kab milegi", "kab tak", "update"]),
    ("complaint", ["complaint", "not happy", "problem after", "galti", "kharab"]),
    ("service_booking", ["service", "book", "slot", "appointment", "check", "inspection"]),
]
ISSUE_WORDS = [
    ("brakes", ["brake"]),
    ("ac", [" ac ", "a/c", "aircon", "thanda", "cooling"]),
    ("battery", ["battery", "start nahi", "won't start", "jump start"]),
    ("tyres", ["tyre", "tire", "puncture", "alignment"]),
    ("electrical", ["screen", "infotainment", "headlight", "wiring", "camera", "electrical"]),
    ("engine", ["engine", "check light", "oil leak", "overheat"]),
    ("noise_vibration", ["noise", "awaaz", "vibration", "rattle"]),
    ("body_paint", ["dent", "scratch", "paint", "bumper"]),
    ("periodic_service", ["service", "servicing", "oil change"]),
]


def has_any(text: str, words) -> bool:
    return any(w in text for w in words)


def norm_reg(s):
    """'ka-05 mh 1234' -> 'KA05MH1234'. None stays None."""
    return re.sub(r"[\s\-]", "", str(s)).upper() if s else None


def find_reg_numbers(text: str):
    """Return normalised reg numbers found in the text, e.g. ['KA05MH1234']."""
    return ["".join(m.groups()).upper() for m in REG_RE.finditer(text)]


def guess(customer_text: str) -> dict:
    """First guesses from the customer's words only (dealer text is ignored)."""
    t = " " + customer_text.lower() + " "

    intent = next((name for name, words in INTENT_WORDS if has_any(t, words)), "other")
    issue = next((name for name, words in ISSUE_WORDS if has_any(t, words)), "none")
    if intent in ("reschedule", "cancel", "payment_query", "insurance_renewal", "status_query"):
        issue = "none"  # schema rule: these are 'none' unless a new fault is reported

    if has_any(t, LEGAL_WORDS):
        escalation = "legal_threat"
    elif has_any(t, SAFETY_WORDS):
        escalation = "safety_risk"
    elif has_any(t, ANGRY_WORDS):
        escalation = "angry"
    else:
        escalation = "none"

    mood = "angry" if escalation in ("angry", "legal_threat") else "neutral"
    if mood == "neutral" and has_any(t, ["thank", "dhanyavaad", "shukriya", "great service"]):
        mood = "positive"

    lead = next((name for name, words in LEAD_WORDS.items() if has_any(t, words)), "none")

    return {
        "intent": intent,
        "issue_category": issue,
        "escalation_reason": escalation,
        "mood": mood,
        "urgency": "high" if escalation != "none" else "low",
        "lead_interest": lead,
        "injection": has_any(t, INJECTION_WORDS),
    }
