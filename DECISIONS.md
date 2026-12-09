# DECISIONS

One page. Every detail is in [docs/decisions-detail.md](docs/decisions-detail.md).

## Design
**One LLM call per thread** (JSON mode, temperature 0) reads the thread. **Code makes the decisions:** urgency from dates, every value checked against the schema, lead evidence must be an exact quote, and the summary is written by code.

| Piece | Choice |
|---|---|
| **Main model** | `qwen/qwen3.8-27b` on Groq (free). Dev intent F1 0.963, against 0.850 for `gpt-oss-120b`. |
| **Fallback** | `qwen → gpt-oss-120b → gpt-oss-20b → rules only` (marked `needs_human`). |
| **Rules** | A safety net, never instead of the LLM: injection patterns; ALL-CAPS or public-shaming threats → angry; legal *threat phrasing* → `legal_threat`; a booking date must be backed by a word in the thread. |
| **Cost** | 1.02 calls and ~1.9k tokens per thread (budget 3 and 4k). |

## Rate limits
- Groq's free tier gives about 200k tokens a day *per model*; 200 threads need about 400k, hence the chain.
- Pace from the `x-ratelimit-*` headers. A short `retry-after` is waited out; over 20 s means the quota is gone, so switch model. At most 60 s of waiting per thread.
- Flaky tools (15% failures): backoff 0.5–4 s, one `Idempotency-Key` per thread (no duplicates), and a full slot gives a ticket without the slot.
- The public demo caps POSTs at 10 a minute to protect the free key. `docker compose up` has no cap.

## Tried and dropped
- **Rules only:** F1 0.60. Couldn't read Hinglish/Hindi, decoys or vague dates.
- **`gpt-oss-120b` as main:** F1 0.85, and its quota ran out mid-run.
- **Trusting the LLM's date:** wrong bookings. An unsupported date now means no booking and `needs_human`.

## Results
| | **Pooled 100 → `results.json`** | Dev 60 (official labels) | Held-out 40 (my labels) |
|---|---|---|---|
| Intent F1 / field accuracy | **0.892 / 0.959** | 0.948 / 0.974 | 0.801 / 0.937 |
| Escalation recall | **0.857** | 0.889 | 0.800 |
| Model mix | Qwen 44 / gpt-oss-120b 56 | 43 / 17 | 1 / 39 |

Pooled matches the model mix a 200-thread run on free keys will see. Dev is optimistic (the prompt was tuned on it); held-out is pessimistic (mostly the fallback model). I expect your score between the two. 95% ranges: intent F1 0.80–0.95, fields 0.94–0.98, escalation 0.63–1.0 (only 14 escalations). 0 duplicate tickets, 0 forbidden actions, 0 crashes.

## Known failures
- **D091** booked the *old* date on a reschedule: the date check confirms a date is mentioned, not that it is the new one.
- Weakest intents: pickup_drop 0.67 and reschedule 0.80 (per-intent F1 in `results.json`).
- **D051**, a public-shaming threat in Hindi script, wasn't escalated in the measured run. A rule now catches it (tested), which gives 13/14 (93%) on the saved outputs. `results.json` keeps the measured 86%: a re-run on 10 Dec fell back to `gpt-oss-20b` for 83 threads, so it wasn't a fair comparison.
- The rules have no Hindi-script safety words (D029), and the fallback models miss more.
- Demo limits: in-memory queue, no login, and the free host sleeps.

**Beyond the brief:** cockpit (SLA timers, leads board, reply templates), ₹ ROI calculator, an [MCP server](saarthi_mcp/), and security hardening (CSP, log redaction, non-root container).
