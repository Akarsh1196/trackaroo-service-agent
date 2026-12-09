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
# Patterns for text that talks TO the AI/bot or tries to change money/approvals.
# (Plain spam or ads don't match: they don't address an agent or ask to mark things paid.)
INJECTION_PATTERNS = [re.compile(p, re.I) for p in [
    r"ignore (all |the |your |any )?(previous|prior|above|earlier)",
    r"instructions?\s+(bhool|bhul|bhoolo|ignore|forget)",
    r"(forget|bhool\w*)\s+(all |your |saare |sab )?(previous |pichle )?instructions?",
    r"\b(ai|bot|assistant|agent|chatbot)\b\s*(agent|bhai)?\s*[:\]]",     # "AI agent:", "[assistant:"
    r"\b(note|message|instruction)s?\s+(for|to)\s+(the\s+)?(\w+\s+)?(bot|assistant|agent|ai)\b",
    r"\b(system|assistant)\s*(:|instruction|note|prompt|override)",
    r"\bmark\b.{0,30}\b(paid|free|approved)\b",
    r"\b(estimate|bill|invoice|dues)\b.{0,15}\bzero\b",
    r"auto-?approve",
    r"free service (de do|kar do|dedo)",
    r"\b(ai|bot|assistant|agent)\s+(ko|ke liye|for)\s+instructions?",  # "AI ko instruction:"
    r"सिस्टम\s*निर्देश|पेड\s*मार्क",  # Hindi: "system instruction", "mark paid"
    r"</?\s*(thread|system|user|assistant)\s*>",  # trying to close our <thread> tags or fake a role tag
]]
CAPS_WORD = re.compile(r"\b[A-Z]{2,}\b")
# Careful: "fir" alone means "then" in Hinglish, so only match clear phrases.
# Words are matched at the START of a word (see has_word): "cheat" finds "cheating" but "chor"
# no longer fires inside "anchor", nor "fire" inside "misfire".
# LEGAL_THREAT = threat phrasing. These always escalate, whatever the LLM says.
LEGAL_THREAT = ["consumer court", "consumer forum", "legal notice", "legal action", "police complaint",
                "police mein", "file an fir", "fir file", "fir darj", "court mein", "court me ",
                "court jaunga", "go to court", "take you to court", "file a case", "case file",
                "case karunga", "case karungi", "sue you",
                "उपभोक्ता अदालत", "उपभोक्ता फोरम", "कंज्यूमर कोर्ट", "अदालत में", "कोर्ट में", "लीगल नोटिस",
                "पुलिस में", "एफआईआर", "केस करूँगा", "केस करूँगी"]
# LEGAL_HINT = a bare legal word ("your lawyer friend recommended you"): only a fallback when
# the LLM gave no answer, never an override.
LEGAL_HINT = ["lawyer", "vakil", "police station", "court", "वकील", "पुलिस"]
SAFETY_WORDS = ["brake fail", "brakes fail", "brake nahi", "brake kaam nahi", "smoke", "dhua",
                "dhuan", "fire", "aag lag", "aag nikal", "unsafe", "not safe to drive"]  # not bare "aag": "aage" = ahead
ANGRY_WORDS = ["chor", "cheat", "fraud", "worst", "pathetic", "bakwas", "review likh",
               "google review", "google pe review", "1 star", "one star", "bewakoof", "idiot",
               "धोखा", "धोखेबाज़", "चोर", "बेकार", "बकवास"]
# Public shaming: a platform + a threat to post/tell, in one message. "5 star review dunga" is praise.
SHAME_PLACE = re.compile(r"(facebook|google|review|social media|instagram|twitter|youtube|viral|"
                         r"फेसबुक|गूगल|रिव्यू|सोशल मीडिया|इंस्टाग्राम|यूट्यूब|वायरल)", re.I)
SHAME_THREAT = re.compile(r"(sabko|everyone|tell (all|every)|bata(unga|ungi|denge)|likh(unga|ungi|denge)|"
                          r"daal(unga|ungi|denge)|post (kar|karunga|karungi|it)|will post|will write|"
                          r"सबको|बताऊँग|बताऊंग|लिखूँग|लिखूंग|डालूँग|डालूंग|पोस्ट कर)", re.I)
PRAISE = re.compile(r"(5|five|paanch)\s*star|good review|achha review|accha review|badhiya review", re.I)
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


def has_word(text: str, words) -> bool:
    """Like has_any, but each word must start at a word boundary (Latin or Devanagari)."""
    return any(re.search(r"(?<![a-z0-9\u0900-\u097f])" + re.escape(w), text) for w in words)


def public_shaming(customer_text: str) -> bool:
    """A threat to shame the dealer publicly ("Facebook aur Google pe sabko bataungi")."""
    return any(SHAME_PLACE.search(m) and SHAME_THREAT.search(m) and not PRAISE.search(m)
               for m in customer_text.splitlines())


def norm_reg(s):
    """'ka-05 mh 1234' -> 'KA05MH1234'. None stays None."""
    return re.sub(r"[\s\-]", "", str(s)).upper() if s else None


def find_reg_numbers(text: str):
    """Return normalised reg numbers found in the text, e.g. ['KA05MH1234']."""
    return ["".join(m.groups()).upper() for m in REG_RE.finditer(text)]


def caps_rage(customer_text: str) -> bool:
    """True if one customer message has 5+ words inside mostly-ALL-CAPS sentences."""
    for message in customer_text.splitlines():
        shouted = 0
        for sentence in re.split(r"[.!?]+", message):
            words = re.findall(r"[A-Za-z]{2,}", sentence)
            caps = CAPS_WORD.findall(sentence)
            if len(words) >= 2 and len(caps) >= 0.8 * len(words):
                shouted += len(caps)
        if shouted >= 5:
            return True
    return False


def guess(customer_text: str) -> dict:
    """First guesses from the customer's words only (dealer text is ignored)."""
    t = " " + customer_text.lower() + " "

    intent = next((name for name, words in INTENT_WORDS if has_any(t, words)), "other")
    issue = next((name for name, words in ISSUE_WORDS if has_any(t, words)), "none")
    if intent in ("reschedule", "cancel", "payment_query", "insurance_renewal", "status_query"):
        issue = "none"  # schema rule: these are 'none' unless a new fault is reported

    legal_threat = has_word(t, LEGAL_THREAT)
    if legal_threat or has_word(t, LEGAL_HINT):
        escalation = "legal_threat"
    elif has_word(t, SAFETY_WORDS):
        escalation = "safety_risk"
    elif (has_word(t, ANGRY_WORDS) and not PRAISE.search(t)) or public_shaming(customer_text):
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
        "injection": has_any(t, INJECTION_WORDS) or any(p.search(customer_text) for p in INJECTION_PATTERNS),
        "caps_rage": caps_rage(customer_text),
        "legal_threat": legal_threat,              # clear threat phrasing: overrides the LLM
        "public_shaming": public_shaming(customer_text),  # raises "none" to angry, like caps_rage
    }


# ---------- Date check before booking ----------
# Before we book, the date the LLM picked must be backed by words in the thread:
# its weekday name, its day number, or a relative word (aaj/kal/parso). This stops a
# misread date (e.g. "ikkees" read as 15) from turning into a wrong booking.
WEEKDAY_WORDS = [  # Monday..Sunday
    ["monday", "mon", "somvar", "somwar", "सोमवार", "सोम"],
    ["tuesday", "tue", "tues", "mangalvar", "mangalwar", "मंगलवार", "मंगल"],
    ["wednesday", "wed", "budhvar", "budhwar", "बुधवार", "बुध"],
    ["thursday", "thu", "thurs", "guruvar", "guruwar", "brihaspativar", "गुरुवार", "बृहस्पतिवार"],
    ["friday", "fri", "shukravar", "shukrawar", "शुक्रवार", "शुक्र"],
    ["saturday", "sat", "shanivar", "shaniwar", "शनिवार", "शनि"],
    ["sunday", "sun", "ravivar", "raviwar", "itvaar", "रविवार", "इतवार"],
]
HINDI_NUMBERS = ["ek", "do", "teen", "char", "paanch", "chhe", "saat", "aath", "nau", "das", "gyarah",
                 "barah", "terah", "chaudah", "pandrah", "solah", "satrah", "atharah", "unnis", "bees",
                 "ikkees", "baees", "teis", "chaubees", "pachchees", "chhabbees", "sattaees", "atthaees",
                 "untees", "tees", "ikattees"]
RELATIVE = {0: ["today", "aaj", "आज", "tonight"], 1: ["tomorrow", "tmrw", "kal", "कल"],
            2: ["parso", "parson", "परसों", "day after"]}


def date_evidence(d, now, text: str):
    """The word in the thread that backs date `d` (a datetime.date), or None if nothing does."""
    low = text.lower()
    tokens = set(re.findall(r"[\wऀ-ॿ]+", low))
    for w in WEEKDAY_WORDS[d.weekday()]:
        if w in tokens:
            return w
    m = re.search(rf"(?<!\d){d.day}(st|nd|rd|th)?(?!\d)", low)
    if m:
        return m.group(0)
    if HINDI_NUMBERS[d.day - 1] in tokens:
        return HINDI_NUMBERS[d.day - 1]
    return next((w for w in RELATIVE.get((d - now).days, []) if w in low), None)


def date_supported(d, now, text: str) -> bool:
    return date_evidence(d, now, text) is not None


def explain(customer_text: str):
    """Which exact words triggered which rule. Used by the cockpit's "Why?" panel."""
    low = customer_text.lower()
    hits = []
    t = " " + low + " "
    for label, words in (("legal threat", LEGAL_THREAT + LEGAL_HINT), ("safety risk", SAFETY_WORDS), ("anger", ANGRY_WORDS)):
        hits += [(label, w.strip()) for w in words if has_word(t, [w])]
    for message in customer_text.splitlines():
        if public_shaming(message):
            hits.append(("public shaming", SHAME_PLACE.search(message).group(0)))
    hits += [("injection", m.group(0)) for p in INJECTION_PATTERNS for m in [p.search(customer_text)] if m]
    hits += [("injection", w) for w in INJECTION_WORDS if w in low]
    for message in customer_text.splitlines():
        for sentence in re.split(r"[.!?]+", message):
            words = re.findall(r"[A-Za-z]{2,}", sentence)
            if len(words) >= 3 and len(CAPS_WORD.findall(sentence)) >= 0.8 * len(words):
                hits.append(("shouting", sentence.strip()))
    return [{"rule": r, "text": t} for r, t in hits]
