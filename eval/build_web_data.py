"""Build the cockpit's demo data from a real dev run.

  agent/web/seed.json    - threads + the agent's actual outputs from eval/outputs (demo queue)
  agent/web/samples.json - a few unlabelled threads the advisor can process live

Usage: python eval/build_web_data.py   (after running eval/run_dev.py)
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "agent" / "web"
SAMPLES = ["D063", "D064", "D070", "D073", "D076", "D086", "D088", "D092", "D094", "D100"]


def main():
    customers = {c["customer_id"]: c["name"] for c in
                 json.loads((ROOT / "mock-tools/data/customers.json").read_text())}
    seed = []
    for f in sorted((ROOT / "eval/outputs").glob("*.json")):
        rec = json.loads(f.read_text())
        out = rec.get("output")
        if rec.get("http_status") != 200 or not isinstance(out, dict):
            continue
        thread = json.loads((ROOT / "dev/labelled/threads" / f.name).read_text())
        seed.append({"thread": thread, "ticket": out, "latency_ms": rec["latency_ms"],
                     "model": "dev run", "customer_name": customers.get(out["customer_id"])})
    WEB.mkdir(exist_ok=True)
    (WEB / "seed.json").write_text(json.dumps(seed, ensure_ascii=False))
    samples = []
    for tid in SAMPLES:
        t = json.loads((ROOT / f"dev/unlabelled/threads/{tid}.json").read_text())
        first = next(m["text"] for m in t["messages"] if m["sender"] == "customer")
        samples.append({"thread": t, "preview": first[:90]})
    (WEB / "samples.json").write_text(json.dumps(samples, ensure_ascii=False))
    print(f"seed: {len(seed)} threads, samples: {len(samples)}")


if __name__ == "__main__":
    main()
