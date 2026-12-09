# DECISIONS: full version

The one-page summary is [DECISIONS.md](../DECISIONS.md). This is the long version, with every detail.


## Models and why
**One LLM call per thread** (JSON mode, temperature 0) reads the thread and returns the fields. **Code makes the decisions:**
- urgency is computed from dates;
- every value is checked against the schema enums;
- lead evidence must be an exact quote from the thread;
- the ticket summary is written by code, never copied from the customer.

| Piece | Choice |
|---|---|
| **Main model** | `qwen/qwen3.8-27b` on Groq (free). Best on dev: intent F1 0.963, against 0.850 for `gpt-oss-120b`. |
| **Fallback chain** | `qwen → openai/gpt-oss-120b → openai/gpt-oss-20b → rules only`. A rules-only ticket is marked `needs_human`. |
| **Rules** | Run around the LLM, never instead of it: customer lookup by phone/reg; injection regexes; ALL-CAPS rage or a public-shaming threat ("Facebook/Google pe sabko bataungi", Hindi or English) → escalate; legal *threat phrasing* ("consumer court", "go to court", "legal notice", Hindi too) → `legal_threat` (a bare "lawyer" is only a fallback hint, so "your lawyer friend recommended you" isn't escalated); words match at word starts, so "anchor" isn't "chor" and "misfire"/"aage" aren't fire; and a date check before booking (the LLM's date must be backed by a word in the thread, e.g. "kal", "Monday", "21"). |
| **Cost** | 1.02 LLM calls and 1.9k tokens per thread (target ≤3 calls and ≤4k tokens). |

## Rate limits
- **The maths:** Groq's free tier allows about 200k tokens a day *per model*. A ~200-thread run needs about 400k, so Qwen and then gpt-oss-120b share it. That's the reason for the chain.
- **Pace before 429s:** the agent reads `x-ratelimit-remaining/reset-tokens` and pauses before sending.
- **On a 429:** a short `retry-after` is waited out. A wait over 20s means the day's quota is gone, so it switches to the next model. Waiting is capped at 60s per thread. Failed attempts still count towards calls and tokens.
- **Flaky tools (15% 503s):**
  - backoff of 0.5/1/2/4s (404/409 aren't retried);
  - `Idempotency-Key: ticket-{thread_id}`, so there are no duplicates;
  - a 409 on a filled slot produces one ticket without the slot.
- **Public demo:** POST requests are limited to 10 a minute (`RATE_LIMIT_PER_MIN`, set only in `render.yaml`) so a stranger can't burn the free key. `docker compose up` sets no limit, so a 200-thread grading run there is never refused. Pages are never limited.

## Tried and dropped
| Tried | Result | Why dropped |
|---|---|---|
| Rules only | F1 0.60 | Couldn't handle Hinglish/Hindi, decoys or vague dates; kept only as a safety net. |
| `gpt-oss-120b` as the main model | F1 0.85 | Weaker than Qwen. Its quota also ran out mid-run (F1 fell to 0.74), which led to the chain. |
| Bare `"fir "` as a legal word / bare `सिस्टम` as an injection word | false alarms | "fir" means "then" in Hinglish, and `सिस्टम` matched "music system". |
| Trusting the LLM's date | wrong bookings | An unsupported date now means no booking and `needs_human`. |

## Results and where it still fails
| | **Pooled 100 → `results.json`** | Dev 60 (official labels) | Held-out 40 (my labels) |
|---|---|---|---|
| Intent F1 / field accuracy | **0.892 / 0.959** | 0.948 / 0.974 | 0.801 / 0.937 |
| Escalation recall | **0.857** | 0.889 | 0.800 |
| Model mix | Qwen 44 / gpt-oss-120b 56 | Qwen 43 / 17 | Qwen 1 / 39 |

**Why pooled:** its model mix matches what a 200-thread run on free keys will see. **Dev** is optimistic (I tuned the prompt on it). **Held-out** is the pessimistic case: I labelled it *before* running the agent, but I wrote the injection and caps-rage regexes *after* reading it, so its injection score of 1.0 is optimistic. I expect your measurement to land between pooled and held-out. **95% bootstrap ranges (pooled, [eval/confidence.py](../eval/confidence.py)):** intent F1 0.80–0.95, field accuracy 0.94–0.98, escalation recall 0.63–1.0. The escalation range is wide because there are only 14 escalations. On all 100 threads there were 0 duplicate tickets, 0 forbidden actions and 0 crashes.

**Known failures:**
- **D091 booked the *old* date.** The customer asked to move Thursday → Saturday evening, Saturday was full, and the agent booked Thursday. The date check confirms a date is *mentioned*, not that it is the *new* one.
- Reschedule vs. booking and pickup vs. booking are sometimes confused (D059, D091, D092). Per-intent F1 is in `results.json`: these two are the weakest (pooled: pickup_drop 0.67, reschedule 0.80; the rest 0.89–1.0).
- **Mood** is the most-missed field (it's subjective). It matters when it changes escalation: D051's public-shaming threat (in Hindi script) wasn't escalated in the measured run. **Fixed after that run** with the public-shaming rule above; a test replays the LLM's exact mistake and the ticket now escalates. On the saved outputs that makes escalation recall 13/14 (93%) instead of 12/14 (86%). `results.json` still shows the measured 86% until the next full run, because a free-tier re-run on 10 Dec fell back to the small gpt-oss-20b for 83 of 100 threads and wasn't a fair comparison.
- **Hindi-script safety words are missing** from the rules (D029: car died on the road, steering heavy). The LLM catches it on Qwen/gpt-oss-120b; the small fallback model missed it.
- Quality drops on the fallback model (held-out F1 0.80 is mostly gpt-oss-120b).
- **D055:** a dataset ordering quirk (D052 fills slot S0118E first).
- **Demo limits:** the queue is in memory, there's no login, and the free host sleeps when idle.

## Beyond the brief
- **Cockpit:** SLA timers, a leads board with CSV export, an activity log, and English/Hinglish reply templates (no LLM cost).
- **Landing:** a ₹ ROI calculator built on the owner's own inputs.
- **[MCP server](../saarthi_mcp/):** lets Claude work the queue. Customer text is marked untrusted, and the token-spending tool is off by default.
- **Security:** input validation, CSP, keys and phone numbers redacted from logs, a non-root container, `pip-audit`-clean dependencies.
