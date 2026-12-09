"""One small client for every allowed free provider, with rate-limit handling.

Groq, Gemini, OpenRouter and Ollama all speak the same "OpenAI-compatible"
chat format, so only the base URL changes. Provider, model and key come from
environment variables (never from code).

Free tiers have TWO kinds of limits:
  - per MINUTE (e.g. 8,000 tokens/min): short waits fix it -> we pace ourselves.
  - per DAY (e.g. 200,000 tokens/day per model): waiting won't help -> we switch
    to the next model in the fallback chain. Each model has its own daily quota.
"""
import json
import logging
import os
import re
import threading
import time

import httpx

from agent.security import redact

log = logging.getLogger("agent.llm")

BASE_URLS = {
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "openrouter": "https://openrouter.ai/api/v1",
    "ollama": "http://localhost:11434/v1",
}
DEFAULT_MODEL = {"groq": "qwen/qwen3.8-27b", "gemini": "gemini-2.5-flash",
                 "openrouter": "openai/gpt-oss-120b:free", "ollama": "llama3.1"}
# Measured on the 60 dev threads: qwen3.8-27b > gpt-oss-120b > gpt-oss-20b.
DEFAULT_FALLBACKS = {"groq": "openai/gpt-oss-120b,openai/gpt-oss-20b"}
MAX_WAIT_S = 60       # total time we will spend waiting per thread (budget is 120 s)
LONG_WAIT_S = 20      # a 429 asking us to wait longer than this = quota gone, switch model
SAFETY_TOKENS = 2500  # roughly one thread's worth of tokens


class LLMError(Exception):
    """Raised when we give up. Carries the usage so failed attempts are still counted."""

    def __init__(self, msg, usage):
        super().__init__(msg)
        self.usage = usage


def settings():
    provider = (os.getenv("LLM_PROVIDER") or "groq").lower()
    model = os.getenv("LLM_MODEL") or DEFAULT_MODEL.get(provider, "")
    fallbacks = os.getenv("LLM_FALLBACK_MODELS") or DEFAULT_FALLBACKS.get(provider, "")
    chain = [model] + [m.strip() for m in fallbacks.split(",") if m.strip() and m.strip() != model]
    base = os.getenv("LLM_BASE_URL") or BASE_URLS.get(provider, BASE_URLS["groq"])
    return provider, chain, base, os.getenv("LLM_API_KEY", "")


# ---------- shared state (one agent process serves many threads) ----------
_lock = threading.Lock()
_pause_until: dict[str, float] = {}    # model -> don't call before this time (per-minute pacing)
_skip_until: dict[str, float] = {}     # model -> daily quota gone, skip until this time


def _parse_seconds(v) -> float:
    """Groq writes times like '7.66s', '2m31.2s' or '450ms'."""
    total = 0.0
    for num, unit in re.findall(r"([\d.]+)(ms|m|s)", v or ""):
        total += float(num) * {"ms": 0.001, "m": 60, "s": 1}[unit]
    return total


def _note_limits(model: str, r: httpx.Response):
    """After every reply: if this minute's tokens are nearly used up, pause until reset."""
    try:
        left = int(r.headers.get("x-ratelimit-remaining-tokens", "999999"))
    except ValueError:
        return
    if left < SAFETY_TOKENS:
        until = time.time() + _parse_seconds(r.headers.get("x-ratelimit-reset-tokens"))
        with _lock:
            _pause_until[model] = max(_pause_until.get(model, 0), until)


def _wait_429(r: httpx.Response) -> float:
    """How long a 429 asks us to wait (header first, then the message text)."""
    try:
        return float(r.headers["retry-after"])
    except (KeyError, ValueError):
        m = re.search(r"try again in ([\dhms.]+)", r.text)
        return _parse_seconds(m.group(1)) if m else 5.0


def chat_json(system: str, user: str, max_tokens: int = 1500) -> tuple[dict, dict]:
    """Send one chat request and parse the JSON reply.

    Returns (parsed_json, usage). usage counts EVERY request we sent, including
    failed ones, so what we report is honest. Raises LLMError if all models fail.
    """
    provider, chain, base, key = settings()
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "model": None}
    waited, err = 0.0, "no model available"

    for model in chain:
        if _skip_until.get(model, 0) > time.time():
            continue  # this model's daily quota is used up
        body = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        if "gpt-oss" in model:
            body["reasoning_effort"] = "low"  # fewer hidden "thinking" tokens

        for attempt in range(3):
            pause = _pause_until.get(model, 0) - time.time()
            if pause > 0:  # pace ourselves instead of collecting a 429
                pause = min(pause, MAX_WAIT_S - waited)
                if pause > 0:
                    time.sleep(pause)
                    waited += pause
            usage["calls"] += 1
            try:
                r = httpx.post(f"{base}/chat/completions", json=body, headers=headers, timeout=45)
            except httpx.HTTPError as e:
                err = redact(f"{model}: {e}")
                log.warning("LLM network error: %s", err)
                continue
            _note_limits(model, r)

            if r.status_code == 200:
                data = r.json()
                u = data.get("usage") or {}
                usage["prompt_tokens"] += u.get("prompt_tokens", 0)
                usage["completion_tokens"] += u.get("completion_tokens", 0)
                text = data["choices"][0]["message"].get("content") or ""
                try:
                    usage["model"] = model
                    return json.loads(text), usage
                except json.JSONDecodeError:
                    err = f"{model}: invalid JSON"
                    log.warning(err)
                    continue  # ask again

            err = redact(f"{model}: HTTP {r.status_code}: {r.text[:150]}")
            log.warning("LLM call failed: %s", err)
            if r.status_code == 429:
                wait = _wait_429(r)
                if wait > LONG_WAIT_S or waited + wait > MAX_WAIT_S:
                    with _lock:  # quota gone for a while: skip this model, try the next
                        _skip_until[model] = time.time() + wait
                    break
                time.sleep(wait)
                waited += wait
            elif r.status_code in (500, 502, 503, 504):
                time.sleep(1.0 * 2 ** attempt)
                waited += 1.0 * 2 ** attempt
            else:
                break  # e.g. 400/404 model not found: try the next model
    raise LLMError(err, usage)
