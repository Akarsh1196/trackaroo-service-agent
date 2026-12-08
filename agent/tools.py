"""Talks to the dealership's mock tool server (customer lookup, slots, tickets).

The tools are slow (1-3 s) and fail with HTTP 503 about 15% of the time,
so every call goes through `_call`, which retries temporary failures.
"""
import os
import time

import httpx

TOOLS_URL = os.getenv("MOCK_TOOLS_URL", "http://localhost:8081").rstrip("/")
RETRY_STATUSES = {429, 500, 502, 503, 504}  # temporary problems: worth retrying
MAX_ATTEMPTS = 5


def _call(method: str, path: str, **kwargs):
    """Make one tool call, retrying temporary failures.

    Returns (status_code, json_body). status_code is None if every attempt failed.
    Waits 0.5s, 1s, 2s, 4s between attempts ("exponential backoff").
    """
    status, body = None, None
    for attempt in range(MAX_ATTEMPTS):
        try:
            r = httpx.request(method, f"{TOOLS_URL}{path}", timeout=10, **kwargs)
            status = r.status_code
            try:
                body = r.json()
            except ValueError:
                body = None
            if status not in RETRY_STATUSES:
                return status, body  # success, or a real answer like 404/409
        except httpx.HTTPError:
            status, body = None, None  # network problem / timeout: retry
        if attempt < MAX_ATTEMPTS - 1:
            time.sleep(0.5 * 2 ** attempt)
    return None, None


def lookup_by_phone(phone: str):
    status, body = _call("GET", "/customer_lookup", params={"phone": phone})
    return body if status == 200 else None


def lookup_by_reg(reg_number: str):
    status, body = _call("GET", "/customer_lookup", params={"reg_number": reg_number})
    return body if status == 200 else None


def check_slot(date: str, window: str):
    """Returns ("ok", slot) or ("closed", reason) or ("error", None)."""
    status, body = _call("GET", "/slot_availability", params={"date": date, "window": window})
    if status == 200:
        return "ok", body
    if status == 404:
        return "closed", (body or {}).get("reason")  # closed_sunday / out_of_range
    return "error", None


def create_ticket(payload: dict):
    """Create exactly one ticket for the thread.

    The Idempotency-Key is the same on every retry, so if the server saved the
    ticket but then replied 503, the retry returns the SAME ticket, not a new one.
    Returns (status_code, body). 409 = slot full.
    """
    key = f"ticket-{payload['thread_id']}"
    return _call("POST", "/create_ticket", json=payload, headers={"Idempotency-Key": key})
