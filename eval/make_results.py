"""Run the agent on both dev sets, score them, and write results.json.

  1. dev/labelled     (60 threads, official labels)
  2. dev/unlabelled   (40 threads, OUR labels, written before the agent saw them)
  3. POOLED: all 100 scored together -> the top-level numbers in results.json.

Why pooled at the top level: the prompt was tuned on the 60 dev threads (optimistic), and
the 40 held-out ones are few and mostly answered by the fallback model. Together, their model
mix (Qwen until its daily quota ends, then gpt-oss-120b) is close to what a ~200-thread hidden
run with the same free keys will see, so this is our most honest prediction.

Usage (agent on :8000 and mock tools on :8081 must be running):
  python eval/make_results.py            # run the agent on all 100 threads, then score
  python eval/make_results.py --rescore  # only re-score saved outputs (no LLM calls)
"""
import json
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "eval"))
from run_dev import run_threads  # noqa: E402
from score import score  # noqa: E402
from confidence import all_intervals  # noqa: E402

AGENT, TOOLS = "http://localhost:8000/process", "http://localhost:8081"
SETS = {  # name: (threads, labels, outputs)
    "dev_labelled_60": ("dev/labelled/threads", "dev/labelled/labels", "eval/outputs"),
    "heldout_40_our_labels": ("dev/unlabelled/threads", "dev/unlabelled/labels_ours", "eval/outputs_heldout"),
}
KEYS = ["intent_f1", "field_accuracy", "escalation_recall", "avg_llm_calls", "avg_tokens"]
EXTRA = ["n_threads", "escalation_precision", "lead_recall", "lead_precision", "injection_detection_rate",
         "booking_accuracy", "duplicate_tickets", "forbidden_action_violations", "threads_without_ticket",
         "schema_invalid", "errors", "latency_p50_ms", "latency_p95_ms"]
NOTE = ("Top level = all 100 threads pooled (60 official-label dev + 40 held-out with our labels), scored with "
        "eval/score.py. Its model mix is close to what a ~200-thread run on the same free keys will see. "
        "Both parts are optimistic in one way: the prompt was tuned on the 60 dev threads, and the regex safety "
        "nets for injection and ALL-CAPS rage were written after we had read the 40 held-out threads. The "
        "held-out set alone (mostly gpt-oss-120b) is our pessimistic estimate. models_used shows which free "
        "model answered (Qwen first; gpt-oss only after Qwen's daily Groq quota ran out). Duplicate-ticket and "
        "missing-ticket checks need the mock-tools server, so they are taken from the per-set runs. confidence_95 gives "
        "bootstrap 95% ranges (eval/confidence.py): with only 100 threads (14 escalations), a hidden-set score "
        "anywhere inside the pooled range is consistent with our evidence.")


def models_used():
    """Which model answered each live thread (from the agent's /api/stats). Restart the agent first."""
    try:
        live = httpx.get("http://localhost:8000/api/stats", timeout=10).json()["live"]
        return live["models"] if live else {}
    except Exception:
        return "unknown"


def pooled_score():
    """Score all 100 saved outputs as one set (offline: no agent, no LLM)."""
    with tempfile.TemporaryDirectory() as tmp:
        outs, labs = Path(tmp, "outputs"), Path(tmp, "labels")
        outs.mkdir(), labs.mkdir()
        for _, labels, outputs in SETS.values():
            for f in (ROOT / outputs).glob("*.json"):
                shutil.copy(f, outs / f.name)
            for f in (ROOT / labels).glob("*.json"):
                shutil.copy(f, labs / f.name)
        return score(outs, labs, None)


def run_all():
    """Run the agent on both sets (scored against the live mock tools), track the models used."""
    per_set, models, before = {}, {}, {}
    for name, (threads, labels, outputs) in SETS.items():
        run_threads(AGENT, TOOLS, ROOT / threads, ROOT / outputs, reset=True, verbose=True)
        per_set[name] = score(ROOT / outputs, ROOT / labels, TOOLS)  # before the next reset clears tickets
        now = models_used()
        models[name] = ({m: n - before.get(m, 0) for m, n in now.items() if n - before.get(m, 0)}
                        if isinstance(now, dict) else "unknown")
        before = now if isinstance(now, dict) else {}
        per_set[name]["models_used"] = models[name]
        (ROOT / "eval/history").mkdir(exist_ok=True)
        hist = "final_dev60" if name.startswith("dev") else "final_heldout40"
        (ROOT / f"eval/history/{hist}.json").write_text(json.dumps(per_set[name], indent=2))
    return per_set, datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_saved():
    """For --rescore: per-set scores from the last real run (eval/history) and its timestamp."""
    old = json.loads((ROOT / "results.json").read_text())["details"]
    per_set = {}
    for name in SETS:
        hist = "final_dev60" if name.startswith("dev") else "final_heldout40"
        per_set[name] = json.loads((ROOT / f"eval/history/{hist}.json").read_text())
        per_set[name].setdefault("models_used", old.get(name, {}).get("models_used", "unknown"))
    return per_set, old["measured_at"]


def main():
    per_set, measured_at = load_saved() if "--rescore" in sys.argv else run_all()
    pooled = pooled_score()
    for k in ("duplicate_tickets", "forbidden_action_violations", "threads_without_ticket"):
        pooled[k] = sum(per_set[s][k] or 0 for s in SETS)  # server-checked, per set

    models = {}
    for s in SETS:
        if isinstance(per_set[s]["models_used"], dict):
            for m, n in per_set[s]["models_used"].items():
                models[m] = models.get(m, 0) + n

    results = {k: round(pooled[k], 4) for k in KEYS}
    results["details"] = {
        "measured_at": measured_at,
        "pooled_100": {k: pooled[k] for k in EXTRA} | {"models_used": models},
        **{s: {k: per_set[s][k] for k in KEYS + EXTRA} | {"models_used": per_set[s]["models_used"]} for s in SETS},
        "confidence_95": all_intervals()[0],
        # F1 for each intent, so one weak intent can't hide inside the macro average (offline, no LLM)
        "per_intent_f1": {"pooled_100": {k: round(v, 3) for k, v in pooled["per_intent_f1"].items()},
                          **{s: {k: round(v, 3) for k, v in score(ROOT / o, ROOT / l, None)["per_intent_f1"].items()}
                             for s, (_, l, o) in SETS.items()}},
        "note": NOTE,
    }
    text = json.dumps(results, indent=2) + "\n"
    (ROOT / "results.json").write_text(text)
    (ROOT / "agent/web/results.json").write_text(text)  # for the landing page
    print(text)


if __name__ == "__main__":
    main()
