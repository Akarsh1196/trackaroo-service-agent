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


def main():
    dev = run_and_score("dev/labelled/threads", "dev/labelled/labels", "eval/outputs")
    held = run_and_score("dev/unlabelled/threads", "dev/unlabelled/labels_ours", "eval/outputs_heldout")

    results = {k: round(dev[k], 4) if isinstance(dev[k], float) else dev[k] for k in KEYS}
    results["details"] = {
        "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dev_labelled_60": {k: dev[k] for k in EXTRA},
        "heldout_40_our_labels": {k: held[k] for k in KEYS + EXTRA},
        "note": ("Top-level numbers are from the 60 labelled dev threads, which the prompt was tuned on, "
                 "so they are optimistic. heldout_40_our_labels uses threads the prompt never saw, labelled "
                 "by us before running the agent; expect hidden-set numbers nearer to these."),
    }
    (ROOT / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    (ROOT / "agent/web/results.json").write_text(json.dumps(results, indent=2) + "\n")  # for the landing page
    (ROOT / "eval/history").mkdir(exist_ok=True)
    for name, r in (("final_dev60", dev), ("final_heldout40", held)):
        (ROOT / f"eval/history/{name}.json").write_text(json.dumps(r, indent=2))
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
