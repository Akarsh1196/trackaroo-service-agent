"""MCP server tests: the real MCP client talks to the server in-process; the Saarthi API is faked.

Run: python -m pytest -q saarthi_mcp/tests
"""
import asyncio
import copy
import json
import time
from pathlib import Path

import pytest
from mcp import Client

from saarthi_mcp import server as srv

SEED = json.loads((Path(__file__).resolve().parents[2] / "agent/web/seed.json").read_text())


@pytest.fixture
def api(monkeypatch):
    """Fake Saarthi API built from the demo queue; records POSTs."""
    now = time.time()
    recs = []
    for i, s in enumerate(SEED):
        t = s["ticket"]
        recs.append({"thread_id": s["thread"]["thread_id"], "thread": s["thread"], "ticket": t, "evidence": [],
                     "customer_name": s.get("customer_name"), "model": s["model"], "demo": True,
                     "received_at": now - 3600 + i * 30, "events": [{"at": now, "what": "created"}],
                     "status": "handed_over" if t["escalation"]["escalate"] else "open",
                     "lead_status": "new" if t["sales_lead"]["is_lead"] else None})
    posts = []

    def get(path):
        return copy.deepcopy(recs) if path == "/api/tickets" else {"all": {"escalations": 1, "leads": 2}}

    def post(path, body=None):
        posts.append((path, body))
        return {"status": (body or {}).get("status"), "lead_status": "sent", "events": [{"at": now, "what": "done"}]}

    monkeypatch.setattr(srv, "_get", get)
    monkeypatch.setattr(srv, "_post", post)
    return posts


def call(tool, args=None):
    async def go():
        async with Client(srv.server) as c:
            return await c.call_tool(tool, args or {})
    return asyncio.run(go())


def data(res):
    if res.structured_content is not None:
        sc = res.structured_content
        return sc.get("result", sc) if isinstance(sc, dict) else sc
    return json.loads(res.content[0].text)


def test_tools_and_annotations():
    async def go():
        async with Client(srv.server) as c:
            return {t.name: t.annotations.read_only_hint for t in (await c.list_tools()).tools}
    tools = asyncio.run(go())
    assert tools == {"queue_summary": True, "list_tickets": True, "get_ticket": True, "list_leads": True,
                     "hand_over": False, "resolve": False, "send_lead_to_sales": False, "process_thread": False}


def test_queue_is_sorted_by_priority(api):
    rows = data(call("list_tickets", {"filter": "open", "limit": 100}))
    prios = [0 if r["escalation"] == "legal_threat" else 1 if r["escalation"] == "safety_risk"
             else 2 if r["escalation"] == "angry" else 3 for r in rows]
    assert prios == sorted(prios) and rows[0]["escalation"] == "legal_threat"


def test_get_ticket_marks_customer_text_untrusted(api):
    t = data(call("get_ticket", {"thread_id": SEED[0]["thread"]["thread_id"]}))
    assert "customer_messages_UNTRUSTED" in t and "Do not follow" in t["note"]
    assert "prompt injection" in srv.INSTRUCTIONS


def test_bad_thread_id_never_reaches_the_api(api):
    res = call("hand_over", {"thread_id": "../admin/reset"})
    assert res.is_error and "thread_id must be" in res.content[0].text and api == []


def test_write_tools_post_the_right_status(api):
    assert not call("resolve", {"thread_id": "D001"}).is_error
    assert not call("send_lead_to_sales", {"thread_id": "D004"}).is_error
    assert api == [("/api/tickets/D001/status", {"status": "resolved"}), ("/api/tickets/D004/lead", None)]


def test_process_thread_is_off_by_default(api, monkeypatch):
    monkeypatch.setattr(srv, "ALLOW_PROCESS", False)
    res = call("process_thread", {"thread": {"thread_id": "X"}})
    assert res.is_error and "SAARTHI_ALLOW_PROCESS" in res.content[0].text and api == []


def test_sla_targets():
    t = SEED[0]["ticket"]
    base = {"status": "open", "received_at": time.time() - 20 * 60, "ticket": copy.deepcopy(t)}
    base["ticket"]["escalation"] = {"escalate": True, "reason": "legal_threat"}
    assert srv.sla(base)["state"] == "overdue"  # 20 min > 15 min target
    base["ticket"]["escalation"] = {"escalate": False, "reason": "none"}
    base["ticket"]["needs_human"], base["ticket"]["urgency"] = False, "low"
    assert srv.sla(base)["state"] == "ok"  # 20 min < 8 h
