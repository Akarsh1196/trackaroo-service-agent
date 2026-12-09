"""Backend for the web UI: the landing page (/), the advisor cockpit (/app) and a small JSON API.

Every thread that goes through POST /process is also recorded here (in memory), together
with the evidence behind the ticket, so the advisor can see WHY the agent decided something.
On start we load a demo queue (web/seed.json: real agent outputs from a dev run) so the
cockpit is never empty; demo records are clearly marked as such.
"""
import csv
import io
import json
import statistics
import threading
import time
from collections import OrderedDict
from datetime import date, datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, Response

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


def _event(rec, what, at=None):
    rec["events"].append({"at": at or time.time(), "what": what})


def record(thread, ticket, latency_ms, model, customer_name, demo=False, received_at=None):
    received_at = received_at or time.time()
    rec = {
        "thread_id": thread["thread_id"],
        "thread": thread,
        "ticket": ticket,
        "evidence": evidence(thread, ticket),
        "latency_ms": latency_ms,
        "model": model,
        "customer_name": customer_name,
        "demo": demo,
        "received_at": received_at,
        "status": "handed_over" if ticket["escalation"]["escalate"] else "open",
        "lead_status": "new" if ticket["sales_lead"]["is_lead"] else None,
        "events": [],
    }
    _event(rec, f"Ticket {ticket['booking']['ticket_id'] or '(not created)'} created by the agent", received_at)
    if ticket["booking"]["status"] == "booked":
        _event(rec, f"Slot {ticket['booking']['slot_id']} booked", received_at)
    if ticket["escalation"]["escalate"]:
        _event(rec, f"Auto-handed to the service manager: {ticket['escalation']['reason'].replace('_', ' ')}", received_at)
    if ticket["injection_detected"]:
        _event(rec, "Prompt injection detected and ignored", received_at)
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

def _landing_numbers() -> tuple[str, str] | None:
    """The proof section as plain HTML, from results.json, so it shows without JavaScript
    (link previews, crawlers, reviewers' fetch tools). The page's script draws the same numbers."""
    try:
        res = json.loads((WEB / "results.json").read_text())
    except (OSError, ValueError):
        return None
    pct = lambda v: f"{round(v * 100)}%"
    cards = [(pct(res["field_accuracy"]), "of ticket fields correct (100 test threads)"),
             (pct(res["escalation_recall"]), "of angry / legal / safety threads escalated"),
             (f"{res['avg_llm_calls']:.1f}", "LLM calls per thread (budget: 3)"),
             (f"{round(res['avg_tokens']):,}", "tokens per thread (budget: 4,000)")]
    html = "".join(f'<div class="num"><b>{b}</b><span>{t}</span></div>' for b, t in cards)
    d = res.get("details", {})
    h, ci = d.get("heldout_40_our_labels"), d.get("confidence_95", {}).get("pooled_100")
    fine = ("Measured with the tool server failing ~15% of calls on purpose; 0 duplicate tickets."
            + (f" On 40 threads we never tuned on: {pct(h['field_accuracy'])} fields correct, "
               f"{pct(h['escalation_recall'])} escalation recall. We show both because the honest number is the second one."
               if h else "")
            + (f" With only 100 test threads, the 95% range for fields correct is "
               f"{pct(ci['field_accuracy'][0])}–{pct(ci['field_accuracy'][1])}." if ci else ""))
    return html, fine


@router.get("/", include_in_schema=False)
def landing():
    page = (WEB / "landing.html").read_text()
    nums = _landing_numbers()
    if nums:
        page = page.replace('<div class="num"><b>—</b><span>Loading measured results…</span></div>', nums[0], 1)
        page = page.replace('Measured with the dealership tool server failing ~15% of calls on purpose.', nums[1], 1)
    return HTMLResponse(page)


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
        rec = RECORDS.get(thread_id)
        if rec is None:
            raise HTTPException(404, "unknown thread")
        if rec["status"] != status:
            rec["status"] = status
            _event(rec, {"open": "Reopened by advisor", "handed_over": "Handed to the service manager by advisor",
                         "resolved": "Resolved by advisor"}[status])
        return {"thread_id": thread_id, "status": status, "events": rec["events"]}


@router.post("/api/tickets/{thread_id}/lead")
def send_lead(thread_id: str):
    """Hand a sales lead (with its evidence) to the sales team."""
    with _lock:
        rec = RECORDS.get(thread_id)
        if rec is None:
            raise HTTPException(404, "unknown thread")
        if not rec["ticket"]["sales_lead"]["is_lead"]:
            raise HTTPException(400, "this ticket has no sales lead")
        if rec["lead_status"] != "sent":
            rec["lead_status"] = "sent"
            _event(rec, f"Lead sent to the sales team: {rec['ticket']['sales_lead']['interest'].replace('_', ' ')}")
        return {"thread_id": thread_id, "lead_status": "sent", "events": rec["events"]}


def _cell(v) -> str:
    """CSV-safe cell: text starting with = + - @ would run as a formula in Excel, so prefix it with '."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


@router.get("/api/leads.csv")
def leads_csv():
    with _lock:
        recs = [r for r in RECORDS.values() if r["ticket"]["sales_lead"]["is_lead"]]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["thread_id", "customer", "customer_id", "vehicle", "reg_number", "interest", "evidence",
                "lead_status", "received_at", "demo"])
    for r in recs:
        t = r["ticket"]
        w.writerow([_cell(x) for x in (r["thread_id"], r["customer_name"], t["customer_id"], t["vehicle"]["model"],
                    t["vehicle"]["reg_number"], t["sales_lead"]["interest"], " | ".join(t["sales_lead"]["evidence"]),
                    r["lead_status"], time.strftime("%Y-%m-%d %H:%M", time.localtime(r["received_at"])), r["demo"])])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="saarthi-leads.csv"'})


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
