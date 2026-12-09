# AI logs

I built this with **Claude Code** (desktop app), in one long session that I directed step by step.

| File | What it is |
|---|---|
| `session-conversation.md` | **Start here.** My prompts and Claude's replies in full, each tool call as one line. |
| `session-transcript.jsonl` | The full conversation: every tool call with its input and result. |
| `clean_logs.py` | The script that made both files from the app's session export. |

## How I directed the AI
- I set the **order of the steps** up front (mock tools → basic agent → LLM + booking + retries → scoring → UI → deploy → results), with rules: free models only, never commit keys, report real scores, commit after each step.
- I asked for a **security check before deploying**, and for proof that logs and traces don't leak keys or customer data.
- I asked for the **eval numbers** before deploying, chose **deploy first, then measure**, and told it **not to put the live URL in the repo**, to protect the free LLM quota.
- I asked for a **strict self-grade against the rubric** and for ideas beyond the brief, then chose which to build: honest pooled results, cockpit upgrades (SLA, leads board, replies), an ROI calculator, and an MCP server (my own idea).

## What was removed before committing
The export was cleaned by `clean_logs.py`, then scanned again:
- the LLM API key (it never appeared, but the script checks), and any key-like strings;
- my private email and other real email addresses (GitHub noreply addresses are kept);
- the live URL (it is submitted through the form only);
- app-injected context blocks, internal app records, screenshots and the model's private reasoning;
- the list of my unrelated Claude sessions and the names of other projects;
- my Mac username (home folder paths are shown as `~`).

The session grew long and was compacted once. All turns are still in the log, plus the automatic summary at that point (a message starting "This session is being continued…").
