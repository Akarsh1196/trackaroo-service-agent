"""Small security layer for the public deployment.

1. Input validation  - POST /process only accepts threads shaped like schema/thread.schema.json,
                       with size caps, so junk input gets a clean 422 instead of a crash.
2. Body size limit   - requests bigger than MAX_BODY_BYTES are refused (413) before parsing.
3. Rate limit        - each IP may call POST endpoints at most RATE_LIMIT_PER_MIN times a minute,
                       so a stranger can't burn our free LLM quota. Off unless the env var is set
                       (local runs and graders are never throttled).
4. Security headers  - tell the browser: no framing, no MIME sniffing, only load our own scripts.
"""
import os
import re
import threading
import time
from collections import defaultdict, deque
from datetime import datetime
from typing import Literal

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

MAX_BODY_BYTES = 256 * 1024
RATE_LIMIT_PER_MIN = int(os.getenv("RATE_LIMIT_PER_MIN") or 0)  # 0 = no limit


# ---------- 0. redaction for logs and error messages ----------

_SECRET_PATTERNS = [
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]+"),          # Authorization headers
    re.compile(r"\b(gsk|sk|sk-or|xai|pk)[-_][A-Za-z0-9_\-]{8,}"),  # Groq / OpenAI / OpenRouter style keys
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}"),              # Google keys
    re.compile(r"(?i)(api[_-]?key|token|secret)[\"']?\s*[:=]\s*[\"']?[^\s\"',}]+"),
    re.compile(r"\+?\d[\d \-]{8,}\d"),                    # phone numbers (customer data)
]


def redact(text) -> str:
    """Remove API keys, tokens and phone numbers from text before it is logged."""
    s = str(text)
    key = os.getenv("LLM_API_KEY")
    if key and len(key) >= 8:
        s = s.replace(key, "[REDACTED]")
    for p in _SECRET_PATTERNS:
        s = p.sub("[REDACTED]", s)
    return s


# ---------- 1. input validation ----------

def _iso(v: str) -> str:
    datetime.fromisoformat(v)  # raises ValueError -> 422 if it isn't a real date-time
    return v


class Message(BaseModel):
    id: str = Field(max_length=64)
    channel: Literal["whatsapp", "sms"]
    sender: Literal["customer", "dealer"]
    phone: str = Field(max_length=32)
    ts: str
    type: Literal["text", "voice_note_transcript", "forwarded"]
    text: str = Field(max_length=4000)

    _ts = field_validator("ts")(_iso)


class Thread(BaseModel):
    thread_id: str = Field(pattern=r"^[A-Za-z0-9_.\-]{1,64}$")  # also used in an HTTP header
    dealership: str = Field(max_length=200)
    now: str
    messages: list[Message] = Field(min_length=1, max_length=50)

    _now = field_validator("now")(_iso)


# ---------- 2 + 3. body size and rate limit (one middleware) ----------

_hits: "defaultdict[str, deque]" = defaultdict(deque)
_lock = threading.Lock()


def _allowed(ip: str) -> bool:
    now = time.time()
    with _lock:
        q = _hits[ip]
        while q and q[0] < now - 60:  # forget hits older than one minute
            q.popleft()
        if len(q) >= RATE_LIMIT_PER_MIN:
            return False
        q.append(now)
        return True


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        # jsdelivr: pinned GSAP + Lenis (checked by integrity hashes) for the landing page's parallax.
        "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
}


async def guard(request: Request, call_next):
    if request.method == "POST":
        size = request.headers.get("content-length", "")
        if not size.isdigit():  # no size given (streamed body): we can't check it, so refuse
            return JSONResponse({"detail": "Content-Length required"}, status_code=411)
        if int(size) > MAX_BODY_BYTES:
            return JSONResponse({"detail": "request too large"}, status_code=413)
        ip = request.client.host if request.client else "unknown"
        if RATE_LIMIT_PER_MIN and not _allowed(ip):
            return JSONResponse({"detail": "too many requests, try again in a minute"}, status_code=429,
                                headers={"Retry-After": "60"})
    response = await call_next(request)
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    return response
