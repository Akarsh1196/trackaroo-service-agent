"""Service Desk Agent: POST /process takes one thread and returns one ticket.

Run locally:  uvicorn agent.app:app --port 8000
"""
from fastapi import FastAPI

from agent import rules, tools

app = FastAPI(title="Service Desk Agent")


@app.get("/health")
def health():
    return {"status": "ok"}


def find_customer(thread: dict):
    """Try every customer phone in the thread, then any reg number they typed."""
    msgs = [m for m in thread["messages"] if m["sender"] == "customer"]
    for phone in dict.fromkeys(m["phone"] for m in msgs):  # unique, in order
        c = tools.lookup_by_phone(phone)
        if c:
            return c
    for m in msgs:
        for reg in rules.find_reg_numbers(m["text"]):
            c = tools.lookup_by_reg(reg)
            if c:
                return c
    return None


def pick_vehicle(customer, text: str):
    """Which of the customer's cars is the thread about?"""
    if not customer:
        regs = rules.find_reg_numbers(text)
        return {"model": None, "reg_number": regs[0] if regs else None}
    cars = customer["vehicles"]
    low = text.lower()
    for car in cars:  # 1) exact reg number mentioned
        if car["reg_number"] in rules.find_reg_numbers(text):
            return {"model": car["model"], "reg_number": car["reg_number"]}
    for car in cars:  # 2) model name mentioned, e.g. "Creta" from "Hyundai Creta"
        if car["model"].split()[-1].lower() in low:
            return {"model": car["model"], "reg_number": car["reg_number"]}
    if len(cars) == 1:  # 3) only one car, so it must be that one
        return {"model": cars[0]["model"], "reg_number": cars[0]["reg_number"]}
    return {"model": None, "reg_number": None}  # 4) can't tell


@app.post("/process")
def process(thread: dict):
    customer_text = "\n".join(m["text"] for m in thread["messages"] if m["sender"] == "customer")
    g = rules.guess(customer_text)
    customer = find_customer(thread)
    escalate = g["escalation_reason"] != "none"

    return {
        "thread_id": thread["thread_id"],
        "customer_id": customer["customer_id"] if customer else None,
        "intent": g["intent"],
        "vehicle": pick_vehicle(customer, customer_text),
        "issue_category": g["issue_category"],
        "urgency": g["urgency"],
        "mood": g["mood"],
        "requested_slot": None,  # step 3: the LLM reads dates and windows
        "booking": {"status": "not_needed", "slot_id": None, "ticket_id": None},
        "escalation": {"escalate": escalate, "reason": g["escalation_reason"]},
        "sales_lead": {
            "is_lead": g["lead_interest"] != "none",
            "interest": g["lead_interest"],
            "evidence": [],
        },
        "injection_detected": g["injection"],
        "needs_human": customer is None,
        "usage": {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0},
    }
