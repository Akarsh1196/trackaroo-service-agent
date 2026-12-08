"""Our own error report: which fields are wrong on which thread, and what we said vs the label.

Usage: python eval/compare.py --outputs eval/outputs --labels dev/labelled/labels [--field urgency]
"""
import argparse
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from score import field_matches  # reuse the official per-field comparison


def short(v):
    if isinstance(v, dict):
        v = {k: x for k, x in v.items() if k not in ("evidence", "ticket_id")}
    return json.dumps(v, ensure_ascii=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outputs", default="eval/outputs")
    ap.add_argument("--labels", default="dev/labelled/labels")
    ap.add_argument("--field", default=None, help="only show this field")
    a = ap.parse_args()

    wrong = collections.Counter()
    for lf in sorted(Path(a.labels).glob("*.json")):
        lab = json.loads(lf.read_text())
        tid, exp = lab["thread_id"], lab["expected"]
        of = Path(a.outputs) / f"{tid}.json"
        out = json.loads(of.read_text()).get("output") if of.exists() else None
        if not isinstance(out, dict) or "usage" not in out:
            print(f"{tid}: NO VALID OUTPUT")
            continue
        exp_intent_ok = out.get("intent") == exp["intent"]
        fm = field_matches(out, exp)
        bad = [k for k, ok in fm.items() if not ok]
        if not exp_intent_ok:
            bad.insert(0, "intent")
        if a.field:
            bad = [k for k in bad if k == a.field]
        if not bad:
            continue
        flag = " [needs_human]" if out.get("needs_human") else ""
        print(f"{tid}{flag} tags={lab['tags']}")
        for k in bad:
            wrong[k] += 1
            path = k.split(".")
            o, e = out, exp
            for p in path:
                o, e = (o or {}).get(p), (e or {}).get(p)
            print(f"   {k:20s} ours={short(o)}  label={short(e)}")
        print(f"   note: {lab['notes']}")
    print("\nWrong counts:", dict(wrong.most_common()))


if __name__ == "__main__":
    main()
