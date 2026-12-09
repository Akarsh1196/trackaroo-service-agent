"""Backend for the web UI: the landing page (/), the advisor cockpit (/app) and a small JSON API.

Every thread that goes through POST /process is also recorded here (in memory), together
with the evidence behind the ticket, so the advisor can see WHY the agent decided something.
On start we load a demo queue (web/seed.json: real agent outputs from a dev run) so the
cockpit is never empty; demo records are clearly marked as such.
"""
import json
import statistics
import threading
import time
from collections import OrderedDict
from datetime import date, datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from agent import rules

WEB = Path(__file__).parent / "web"
MAX_RECORDS = 500
router = APIRouter()
_lock = threading.Lock()
RECORDS: "OrderedDict[str, dict]" = OrderedDict()


def evidence(thread: dict, ticket: dict) -> list:
    """Exact words from the thread behind the ticket, as [{"field", "text", "kind"}]."""
    customer_text = "\n".join(m["text"] for m in thread["messages"] if m["sender"] == "customer")
    out = [{"field": h["rule"], "text": h["text"], "kind": "risk"} for h in rules.explain(customer_text)]
    for q in ticket["sales_lead"]["evidence"]:
        out.append({"field": "sales lead", "text": q, "kind": "lead"})
    for reg in rules.find_reg_numbers(customer_text):
        out.append({"field": "vehicle", "text": reg, "kind": "fact"})
    model = ticket["vehicle"]["model"]
    if model and model.split()[-1].lower() in customer_text.lower():
        out.append({"field": "vehicle", "text": model.split()[-1], "kind": "fact"})
    slot = ticket.get("requested_slot")
    if slot:
        now = datetime.fromisoformat(thread["now"]).date()
        all_text = "\n".join(m["text"] for m in thread["messages"])
        word = rules.date_evidence(date.fromisoformat(slot["date"]), now, all_text)
        if word:
            out.append({"field": "requested date", "text": word, "kind": "fact"})
    return out


def record(thread, ticket, latency_ms, model, customer_name, demo=False, received_at=None):
    rec = {
        "thread_id": thread["thread_id"],
        "thread": thread,
        "ticket": ticket,
        "evidence": evidence(thread, ticket),
        "latency_ms": latency_ms,
        "model": model,
        "customer_name": customer_name,
        "demo": demo,
        "received_at": received_at or time.time(),
        "status": "handed_over" if ticket["escalation"]["escalate"] else "open",
    }
    with _lock:
        RECORDS.pop(thread["thread_id"], None)
        RECORDS[thread["thread_id"]] = rec
        while len(RECORDS) > MAX_RECORDS:
            RECORDS.popitem(last=False)
    return rec


def load_seed():
    f = WEB / "seed.json"
    if not f.exists():
        return
    base = time.time() - 3600
    for i, s in enumerate(json.loads(f.read_text(encoding="utf-8"))):
        record(s["thread"], s["ticket"], s["latency_ms"], s["model"], s.get("customer_name"),
               demo=True, received_at=base + i * 30)


load_seed()


# ---------- pages ----------

@router.get("/", include_in_schema=False)
def landing():
    return FileResponse(WEB / "landing.html")


@router.get("/app", include_in_schema=False)
def cockpit_page():
    return FileResponse(WEB / "cockpit.html")


# ---------- API used by the cockpit ----------

@router.get("/api/tickets")
def list_tickets():
    with _lock:
        return list(RECORDS.values())


@router.get("/api/stats")
def stats():
    with _lock:
        recs = list(RECORDS.values())
    live = [r for r in recs if not r["demo"]]

    def summary(rs):
        if not rs:
            return None
        u = [r["ticket"]["usage"] for r in rs]
        lat = sorted(r["latency_ms"] for r in rs)
        return {
            "threads": len(rs),
            "avg_llm_calls": round(statistics.mean(x["llm_calls"] for x in u), 2),
            "avg_tokens": round(statistics.mean(x["prompt_tokens"] + x["completion_tokens"] for x in u)),
            "latency_p50_ms": lat[len(lat) // 2],
            "escalations": sum(r["ticket"]["escalation"]["escalate"] for r in rs),
            "leads": sum(r["ticket"]["sales_lead"]["is_lead"] for r in rs),
            "injections_blocked": sum(r["ticket"]["injection_detected"] for r in rs),
            "booked": sum(r["ticket"]["booking"]["status"] == "booked" for r in rs),
            "needs_human": sum(r["ticket"]["needs_human"] for r in rs),
            "models": {m: sum(r["model"] == m for r in rs) for m in {r["model"] for r in rs}},
        }
    return {"all": summary(recs), "live": summary(live)}


@router.post("/api/tickets/{thread_id}/status")
def set_status(thread_id: str, body: dict):
    status = body.get("status")
    if status not in ("open", "handed_over", "resolved"):
        raise HTTPException(400, "status must be open, handed_over or resolved")
    with _lock:
        if thread_id not in RECORDS:
            raise HTTPException(404, "unknown thread")
        RECORDS[thread_id]["status"] = status
        return {"thread_id": thread_id, "status": status}


@router.get("/api/results")
def measured_results():
    """The measured results.json (copied here by eval/make_results.py), for the landing page."""
    f = WEB / "results.json"
    if not f.exists():
        raise HTTPException(404, "not measured yet")
    return json.loads(f.read_text(encoding="utf-8"))


@router.get("/api/samples")
def samples():
    """Example threads the advisor can run live through the agent from the cockpit."""
    f = WEB / "samples.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
