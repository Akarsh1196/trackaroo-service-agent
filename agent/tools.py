"""Talks to the dealership's mock tool server (customer lookup, slots, tickets).

Step 2: plain calls. If a call fails we return None and carry on.
(Step 3 adds retries, slot checks and ticket creation.)
"""
import os

import httpx

TOOLS_URL = os.getenv("MOCK_TOOLS_URL", "http://localhost:8081").rstrip("/")


def _get(path: str, params: dict):
    """GET a tool. Returns the JSON body on success (HTTP 200), else None."""
    try:
        r = httpx.get(f"{TOOLS_URL}{path}", params=params, timeout=10)
    except httpx.HTTPError:
        return None
    return r.json() if r.status_code == 200 else None


def lookup_by_phone(phone: str):
    return _get("/customer_lookup", {"phone": phone})


def lookup_by_reg(reg_number: str):
    return _get("/customer_lookup", {"reg_number": reg_number})
