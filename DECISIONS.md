# DECISIONS

## Models and why
**One LLM call per thread** (JSON mode, temperature 0) reads the whole thread and returns the fields. Code does the rest: urgency comes from dates, every value is checked against the schema enums, lead evidence must be an exact quote, and the ticket summary is written by code, never copied from customer text.

- **Main model: `qwen/qwen3.8-27b` on Groq (free).** It scored best on the dev set: intent F1 0.963 against 0.850 for `gpt-oss-120b`, at about 2k tokens per thread.
- **Fallback chain:** `qwen → openai/gpt-oss-120b → openai/gpt-oss-20b → rules only`. When every model fails, a rules-only ticket is marked `needs_human`.
- **Rules run before and after the LLM, never instead of it:**
  - customer lookup by phone or reg number;
  - safety nets that don't depend on the model: injection regexes, ALL-CAPS rage → escalate, legal words → `legal_threat`;
  - a date check before booking: the LLM's date must be backed by a word in the thread ("kal", "Monday", "21").
- **Result (`results.json`):** about 1.02 calls and 1.9k tokens per thread, against a target of ≤3 calls and 4k tokens.

## Rate limits
- **Groq free tier limits:** about 8k tokens per minute and 200k tokens per day *per model*. A 60-thread run costs about 125k tokens. Your 200-thread hidden set costs about 400k tokens, which is more than one model's daily limit. That's why the chain exists: Qwen and gpt-oss-120b together cover about 200 threads.
- **Per-minute limit:** the agent reads `x-ratelimit-remaining-tokens` and `x-ratelimit-reset-tokens` and pauses *before* sending, instead of collecting 429s.
- **On a 429:** it reads `retry-after` (or "try again in Xs"). A short wait is waited out. A long wait (over 20s) means the daily quota is gone, so that model is skipped and the next model in the chain is used. The total wait per thread is capped at 60s.
- **Every attempt is counted**, including failed ones, so the call and token numbers are honest.
- **Mock tools (15% failures):**
  - retries with backoff of 0.5, 1, 2 and 4s, up to 5 attempts; a 404 or 409 counts as a real answer and isn't retried;
  - `create_ticket` sends `Idempotency-Key: ticket-{thread_id}`, so a retry after a "failed" call that actually saved the ticket never creates a duplicate;
  - on a 409 (slot just filled), it makes one ticket without a slot.
- **Public site:** the live deployment has an opt-in limit of 10 requests per minute (`RATE_LIMIT_PER_MIN`) so strangers can't drain the quota.

## Tried and dropped
| Tried | Result | Why dropped |
|---|---|---|
| Rules only | intent F1 0.60 | Couldn't handle Hinglish/Hindi, decoys or vague dates; kept only as a safety net. |
| `gpt-oss-120b` as the main model | F1 0.85–0.86 | Weaker than Qwen. It also ran out of its daily quota mid-run (F1 fell to 0.74), which is why I built the chain. |
| Bare `"fir "` as a legal keyword | false alarms | In Hinglish it means "then". |
| Bare `सिस्टम` as an injection word | false alarm | Caught "music system". |
| Trusting the LLM's date | wrong bookings | It sometimes misread dates; now an unsupported date means no booking and `needs_human`. |

## Results and where it still fails
| | **Pooled 100 → `results.json`** | Dev 60 (official labels) | Held-out 40 (my labels) |
|---|---|---|---|
| Intent F1 / field accuracy | **0.892 / 0.959** | 0.948 / 0.974 | 0.801 / 0.937 |
| Escalation recall | **0.857** | 0.889 | 0.800 |
| Model mix | Qwen 44, gpt-oss-120b 56 | Qwen 43, gpt-oss-120b 17 | gpt-oss-120b 39, Qwen 1 |

The top-level `results.json` uses all 100 threads pooled, because its model mix is close to what a 200-thread run on the same free keys will see (Qwen until its quota ends, then gpt-oss-120b). The dev column is optimistic (tuned on), and the held-out column is the pessimistic case. I expect your measurement to land between them.

0 duplicate tickets, 0 forbidden actions and 0 crashes on all 100 threads.

**Honesty notes:**
- The prompt was tuned on the dev set, so expect the hidden set to score nearer the held-out column.
- I labelled the held-out threads *before* running the agent. But I wrote the injection and caps-rage regexes *after* reading them, so the held-out injection score (1.0) is optimistic.

**Known failures:**
- **Booking the old date (D091).** "Thursday is booked, can you make it Saturday evening?" → Saturday is full → the agent booked *Thursday*. The date check confirms a date is mentioned, not that it is the *new* one.
- **Reschedule vs. booking, and pickup vs. booking** are sometimes confused (D059, D091, D092).
- **Mood** is the most common wrong field (neutral vs. frustrated vs. positive). It's subjective, and it only matters when it changes escalation: D051's threat to shame the dealer publicly was missed, so it wasn't escalated.
- **Weaker fallback model:** when Qwen's quota is gone, quality drops (held-out F1 0.80 is mostly gpt-oss-120b).
- **D055** is a dataset ordering quirk: an earlier thread (D052) fills slot S0118E first, so the agent correctly finds it full.
- **Cockpit limits:**
  - the store is in memory, so it resets on restart;
  - there is no login, so anyone with the URL can change ticket status;
  - the free host sleeps when idle.
