"""Run the agent on both dev sets, score them, and write results.json.

  1. dev/labelled     (60 threads, official labels)  -> the numbers in results.json
  2. dev/unlabelled   (40 threads, OUR labels, written before the agent saw them)
     -> a held-out check: the prompt was never tuned on these, so this is closer to
        what the hidden test set will show.

Usage (agent on :8000 and mock tools on :8081 must be running):
  python eval/make_results.py
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "eval"))
from run_dev import run_threads  # noqa: E402
from score import score  # noqa: E402

AGENT, TOOLS = "http://localhost:8000/process", "http://localhost:8081"
KEYS = ["intent_f1", "field_accuracy", "escalation_recall", "avg_llm_calls", "avg_tokens"]
EXTRA = ["n_threads", "escalation_precision", "lead_recall", "lead_precision", "injection_detection_rate",
         "booking_accuracy", "duplicate_tickets", "forbidden_action_violations", "threads_without_ticket",
         "schema_invalid", "errors", "latency_p50_ms", "latency_p95_ms"]


def run_and_score(threads, labels, out):
    run_threads(AGENT, TOOLS, ROOT / threads, ROOT / out, reset=True, verbose=True)
    return score(ROOT / out, ROOT / labels, TOOLS)  # score before the next reset clears tickets


def models_used():
    """Which model answered each live thread (from the agent's /api/stats). Restart the agent first."""
    try:
        live = httpx.get("http://localhost:8000/api/stats", timeout=10).json()["live"]
        return live["models"] if live else {}
    except Exception:
        return "unknown"


def main():
    dev = run_and_score("dev/labelled/threads", "dev/labelled/labels", "eval/outputs")
    dev_models = models_used()
    held = run_and_score("dev/unlabelled/threads", "dev/unlabelled/labels_ours", "eval/outputs_heldout")
    all_models = models_used()
    held_models = ({m: n - dev_models.get(m, 0) for m, n in all_models.items() if n - dev_models.get(m, 0)}
                   if isinstance(all_models, dict) and isinstance(dev_models, dict) else "unknown")

    results = {k: round(dev[k], 4) if isinstance(dev[k], float) else dev[k] for k in KEYS}
    results["details"] = {
        "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dev_labelled_60": {k: dev[k] for k in EXTRA} | {"models_used": dev_models},
        "heldout_40_our_labels": {k: held[k] for k in KEYS + EXTRA} | {"models_used": held_models},
        "note": ("Top-level numbers are from the 60 labelled dev threads, which the prompt was tuned on, "
                 "so they are optimistic. heldout_40_our_labels uses threads the prompt never saw, labelled "
                 "by us before running the agent; expect hidden-set numbers nearer to these. Caveat: the regex safety nets for injection and "
                 "ALL-CAPS rage were written after we had read the held-out threads, so held-out injection "
                 "and escalation numbers are optimistic too. models_used shows which free model answered "
                 "(Qwen first; gpt-oss models only when Qwen's daily Groq quota ran out); rules-only = no LLM answer."),
    }
    (ROOT / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    (ROOT / "agent/web/results.json").write_text(json.dumps(results, indent=2) + "\n")  # for the landing page
    (ROOT / "eval/history").mkdir(exist_ok=True)
    for name, r in (("final_dev60", dev), ("final_heldout40", held)):
        (ROOT / f"eval/history/{name}.json").write_text(json.dumps(r, indent=2))
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
