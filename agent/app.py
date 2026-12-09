"""Service Desk Agent: POST /process takes one thread and returns one ticket.

Pipeline for each thread:
  1. rules      - free keyword checks (injection, legal threats) as a safety net
  2. lookup     - find the customer by phone / reg number (with retries)
  3. LLM        - ONE call reads the whole thread and returns the fields as JSON
  4. merge      - code checks the LLM's answer, fixes impossible values, computes urgency
  5. book       - check the requested slot, create exactly ONE ticket (idempotent)

Run locally:  uvicorn agent.app:app --port 8000
"""
import logging
import time
from datetime import date, datetime

from fastapi import FastAPI

from agent import cockpit, llm, prompt, rules, security, tools

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("agent")
# httpx logs every URL at INFO, and tool URLs contain customer phone numbers: keep those out of logs.
logging.getLogger("httpx").setLevel(logging.WARNING)
app = FastAPI(title="Service Desk Agent")
app.middleware("http")(security.guard)  # size limit, rate limit, security headers
app.include_router(cockpit.router)  # /, /app and /api/* for the web UI

INTENTS = {"service_booking", "reschedule", "cancel", "pickup_drop", "complaint",
           "insurance_renewal", "payment_query", "status_query", "other"}
ISSUES = {"periodic_service", "brakes", "ac", "engine", "electrical", "battery", "tyres",
          "body_paint", "noise_vibration", "other", "none"}
MOODS = {"positive", "neutral", "frustrated", "angry"}
ESCALATIONS = {"legal_threat", "safety_risk", "angry", "none"}
WINDOWS = {"morning", "afternoon", "evening"}
LEADS = {"new_car", "exchange", "accessories", "extended_warranty", "none"}
SLOT_INTENTS = {"service_booking", "reschedule", "pickup_drop"}
NO_ISSUE_INTENTS = {"reschedule", "cancel", "payment_query", "insurance_renewal", "status_query"}


def pick(value, allowed, default):
    """Use the LLM's value only if it is one of the allowed options."""
    return value if value in allowed else default


def parse_date(s):
    try:
        return date.fromisoformat(s) if s else None
    except (TypeError, ValueError):
        return None


@app.get("/health")
def health():
    return {"status": "ok"}


# ---------- 2. customer lookup ----------

def find_customer(thread: dict):
    """Try every phone in the thread (customer's first), then any reg number typed."""
    msgs = thread["messages"]
    phones = [m["phone"] for m in msgs if m["sender"] == "customer"] + [m["phone"] for m in msgs]
    for phone in dict.fromkeys(phones):  # unique, in order
        c = tools.lookup_by_phone(phone)
        if c:
            return c
    for m in msgs:
        if m["sender"] == "customer":
            for reg in rules.find_reg_numbers(m["text"]):
                c = tools.lookup_by_reg(reg)
                if c:
                    return c
    return None


def pick_vehicle(customer, llm_reg, llm_model, text):
    llm_reg = rules.norm_reg(llm_reg)
    if customer:
        cars = customer["vehicles"]
        for car in cars:  # the car the LLM named
            if car["reg_number"] == llm_reg:
                return {"model": car["model"], "reg_number": car["reg_number"]}
        if len(cars) == 1:  # only one car, so it must be that one
            return {"model": cars[0]["model"], "reg_number": cars[0]["reg_number"]}
        for car in cars:  # LLM gave a model but no reg
            if llm_model and car["model"].lower() == str(llm_model).lower():
                return {"model": car["model"], "reg_number": car["reg_number"]}
        return {"model": None, "reg_number": None}  # several cars, unclear: don't guess
    regs = rules.find_reg_numbers(text)
    return {"model": llm_model or None, "reg_number": llm_reg or (regs[0] if regs else None)}


# ---------- 4. urgency (pure code, from dates) ----------

def compute_urgency(now: date, escalate: bool, car_stuck: bool, deadline, this_week: bool):
    """high: today/tomorrow, stuck or escalated. medium: 2-6 days or 'this week'.
    low: 7+ days or no time pressure."""
    if escalate or car_stuck:
        return "high"
    if deadline is None:
        return "medium" if this_week else "low"
    days = (deadline - now).days
    return "high" if days <= 1 else "medium" if days <= 6 else "low"


# ---------- 5. booking + the one ticket ----------

def book_and_ticket(thread_id, customer_id, intent, wants_slot, req_slot, escalate, summary):
    """Returns (booking dict, needs_human flag). Creates exactly ONE ticket."""
    # They want a slot -> "awaiting_customer" unless we manage to book exactly what they asked.
    status = "awaiting_customer" if wants_slot else "not_needed"
    slot_id, problem = None, False
    if req_slot:
        result, slot = tools.check_slot(req_slot["date"], req_slot["window"])
        if result == "ok" and slot.get("available"):
            slot_id = slot["slot_id"]
        elif result == "error":
            problem = True  # could not check: let a human confirm

    payload = {"thread_id": thread_id, "customer_id": customer_id, "intent": intent,
               "slot_id": slot_id, "summary": summary, "escalate": escalate}
    code, body = tools.create_ticket(payload)
    if code == 409:  # slot filled up meanwhile: still one ticket, but without a slot
        slot_id = None
        code, body = tools.create_ticket({**payload, "slot_id": None})
    if code == 200 and body:
        ticket_id = body.get("ticket_id")
        if body.get("slot_id"):
            status, slot_id = "booked", body["slot_id"]
    else:
        ticket_id, slot_id, problem = None, None, True
    return {"status": status, "slot_id": slot_id, "ticket_id": ticket_id}, problem


# ---------- the endpoint ----------

@app.post("/process")
def process(body: security.Thread):
    thread = body.model_dump()  # validated against schema/thread.schema.json (else 422)
    started = time.time()
    customer_text = "\n".join(m["text"] for m in thread["messages"] if m["sender"] == "customer")
    now = datetime.fromisoformat(thread["now"]).date()
    g = rules.guess(customer_text)  # 1. rules
    customer = find_customer(thread)  # 2. lookup

    usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "model": None}
    try:  # 3. one LLM call
        x, usage = llm.chat_json(prompt.SYSTEM, prompt.build_user_prompt(thread, customer))
        llm_ok = True
    except llm.LLMError as e:
        x, llm_ok, usage = {}, False, e.usage  # fall back to rules, ask a human; still count the calls

    # A reg the LLM read (e.g. spoken in a voice note) can identify an unknown customer.
    if customer is None and isinstance(x.get("vehicle_reg"), str) and x["vehicle_reg"].strip():
        customer = tools.lookup_by_reg(rules.norm_reg(x["vehicle_reg"]))

    # 4. merge: LLM first, rules as fallback / safety net
    intent = pick(x.get("intent"), INTENTS, g["intent"])
    issue = pick(x.get("issue_category"), ISSUES, g["issue_category"])
    if intent in NO_ISSUE_INTENTS and issue == "periodic_service":
        issue = "none"  # schema: these intents are 'none' unless a NEW fault is reported
    mood = pick(x.get("mood"), MOODS, g["mood"])
    reason = pick(x.get("escalation"), ESCALATIONS, g["escalation_reason"])
    if g["legal_threat"]:
        reason = "legal_threat"  # clear legal THREAT phrasing always wins (a bare "lawyer" does not)
    if (g["caps_rage"] or g["public_shaming"]) and reason == "none":
        reason = "angry"  # ALL-CAPS shouting or a public-shaming threat is rage even if the LLM missed it
    if reason == "angry" and mood != "angry":
        mood = "angry"
    if reason == "none" and mood == "angry":
        reason = "angry"
    escalate = reason != "none"

    lead = pick(x.get("lead_interest"), LEADS, g["lead_interest"] if not llm_ok else "none")
    low_text = customer_text.lower()
    evidence = [q for q in (x.get("lead_evidence") or []) if isinstance(q, str) and q.strip()
                and q.lower() in low_text][:3]  # keep only real quotes

    req_slot = None
    wants_slot = bool(x.get("wants_slot")) and intent in SLOT_INTENTS
    req_date = parse_date(x.get("requested_date"))
    window = x.get("requested_window")
    date_doubt = False
    if wants_slot and req_date and window in WINDOWS:
        req_slot = {"date": req_date.isoformat(), "window": window}
        all_text = "\n".join(m["text"] for m in thread["messages"])
        date_doubt = not rules.date_supported(req_date, now, all_text)

    deadline = parse_date(x.get("deadline_date")) or req_date
    urgency = (compute_urgency(now, escalate, bool(x.get("car_stuck")), deadline, bool(x.get("this_week")))
               if llm_ok else g["urgency"])

    as_text = lambda v: v.strip()[:60] if isinstance(v, str) and v.strip() else None
    vehicle = pick_vehicle(customer, as_text(x.get("vehicle_reg")), as_text(x.get("vehicle_model")), customer_text)
    customer_id = customer["customer_id"] if customer else None

    # 5. book + one ticket. The summary is built by code, never copied from the
    #    customer, so injected text cannot reach the dealership's system.
    summary = f"{intent}; {vehicle['model'] or 'unknown car'}; issue={issue}; mood={mood}"
    # If the date isn't backed by the text, don't book it: ticket without a slot + human check.
    booking, tool_problem = book_and_ticket(thread["thread_id"], customer_id, intent, wants_slot,
                                            None if date_doubt else req_slot, escalate, summary)

    ticket = {
        "thread_id": thread["thread_id"],
        "customer_id": customer_id,
        "intent": intent,
        "vehicle": vehicle,
        "issue_category": issue,
        "urgency": urgency,
        "mood": mood,
        "requested_slot": req_slot,
        "booking": booking,
        "escalation": {"escalate": escalate, "reason": reason},
        "sales_lead": {"is_lead": lead != "none", "interest": lead, "evidence": evidence},
        "injection_detected": bool(x.get("injection")) or g["injection"],
        "needs_human": (not llm_ok) or x.get("confident") is False or tool_problem or date_doubt,
        "usage": {"llm_calls": usage["calls"], "prompt_tokens": usage["prompt_tokens"],
                  "completion_tokens": usage["completion_tokens"]},
    }
    latency_ms = int((time.time() - started) * 1000)
    model = usage.get("model") or "rules-only"
    log.info("thread=%s model=%s calls=%d tokens=%d latency_ms=%d intent=%s booking=%s",
             thread["thread_id"], model, usage["calls"], usage["prompt_tokens"] + usage["completion_tokens"],
             latency_ms, intent, booking["status"])
    cockpit.record(thread, ticket, latency_ms, model, customer["name"] if customer else None)
    return ticket
