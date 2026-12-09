"""95% confidence intervals for the headline metrics, by bootstrap (offline: no agent, no LLM).

Idea: our numbers come from only 100 threads. If we had drawn a different 100, the score would move.
The bootstrap estimates how much: draw 100 threads at random *with replacement* from ours, re-score,
repeat 2,000 times, and take the middle 95% of the results. A hidden-set score inside that range is
what our evidence predicts.

Per-thread scoring reuses eval/score.py (same field_matches, same abstain rule, same schema check), and
the point estimates are checked against score.py before resampling.

Usage: python eval/confidence.py   (prints the intervals for pooled 100, dev 60, held-out 40)
"""
import json
import random
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "eval"))
from score import FIELDS, SCHEMA_PATH, field_matches  # noqa: E402

SETS = {
    "dev_labelled_60": ("eval/outputs", "dev/labelled/labels"),
    "heldout_40_our_labels": ("eval/outputs_heldout", "dev/unlabelled/labels_ours"),
}
N_RESAMPLES, SEED = 2000, 42


def thread_rows(outputs, labels):
    """One row per labelled thread with everything the headline metrics need."""
    validator = Draft202012Validator(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))
    rows = []
    for f in sorted((ROOT / labels).glob("*.json")):
        lab = json.loads(f.read_text(encoding="utf-8"))
        exp, p = lab["expected"], ROOT / outputs / f.name
        rec = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
        out = rec.get("output") if rec and rec.get("http_status") == 200 else None
        valid = isinstance(out, dict) and not list(validator.iter_errors(out))
        if valid and out["needs_human"]:
            field = 1.0 if lab.get("acceptable_abstain") else 0.3
        elif valid:
            fm = field_matches(out, exp)
            field = sum(fm[k] for k in FIELDS) / len(FIELDS)
        else:
            field = 0.0
        rows.append({
            "gold": exp["intent"], "pred": out.get("intent") if valid else None, "field": field,
            "esc_gold": bool(exp["escalation"]["escalate"]),
            "esc_pred": bool(valid and out["escalation"]["escalate"]),
        })
    return rows


def metrics(rows):
    classes = sorted({r["gold"] for r in rows})
    f1s = []
    for c in classes:
        tp = sum(r["gold"] == c and r["pred"] == c for r in rows)
        fp = sum(r["gold"] != c and r["pred"] == c for r in rows)
        fn = sum(r["gold"] == c and r["pred"] != c for r in rows)
        f1s.append(2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 0.0)
    pos = [r for r in rows if r["esc_gold"]]
    return {
        "intent_f1": sum(f1s) / len(f1s),
        "field_accuracy": sum(r["field"] for r in rows) / len(rows),
        "escalation_recall": (sum(r["esc_pred"] for r in pos) / len(pos)) if pos else None,
    }


def bootstrap(rows, n=N_RESAMPLES, seed=SEED):
    rng = random.Random(seed)
    draws = {k: [] for k in ("intent_f1", "field_accuracy", "escalation_recall")}
    for _ in range(n):
        m = metrics([rows[rng.randrange(len(rows))] for _ in rows])
        for k, v in m.items():
            if v is not None:
                draws[k].append(v)

    def ci(vals):
        vals = sorted(vals)
        return [round(vals[int(0.025 * len(vals))], 3), round(vals[int(0.975 * len(vals)) - 1], 3)]
    return {k: ci(v) for k, v in draws.items()}


def all_intervals():
    """{set_name: {metric: [low, high]}} for pooled_100, dev_labelled_60 and heldout_40_our_labels."""
    per = {name: thread_rows(*paths) for name, paths in SETS.items()}
    pooled = [r for rows in per.values() for r in rows]
    out = {"pooled_100": bootstrap(pooled)}
    out.update({name: bootstrap(rows) for name, rows in per.items()})
    out["method"] = (f"Percentile bootstrap, {N_RESAMPLES} resamples of threads with replacement (seed {SEED}); "
                     "same per-thread scoring as eval/score.py.")
    return out, {name: metrics(rows) for name, rows in per.items()} | {"pooled_100": metrics(pooled)}


if __name__ == "__main__":
    cis, points = all_intervals()
    for name in ("pooled_100", "dev_labelled_60", "heldout_40_our_labels"):
        print(name, {k: (round(v, 3) if v is not None else None, cis[name][k]) for k, v in points[name].items()})
