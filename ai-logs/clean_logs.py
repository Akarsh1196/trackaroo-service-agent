"""Turn a Claude Code session export into a clean, redacted log for the public repo.

Keeps only user/assistant messages (prompts, replies, tool calls, tool results).
Drops app-internal records, injected <system-reminder> context and images.
Redacts: the private email, the live URL, API-key-like strings.
Usage: python clean_logs.py <transcript.jsonl> <out_dir> <private_email> <api_key> [extra terms to remove ...]
(the email and key are passed as arguments so they never appear in this file)
"""
import json
import re
import sys
from pathlib import Path

src, out_dir, email, key = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4]
EXTRA = [t for t in sys.argv[5:] if t]  # e.g. parts of private names, unrelated project names
HOME = str(Path.home())
out_dir.mkdir(parents=True, exist_ok=True)

RULES = [
    (re.compile(r"<system-reminder>.*?</system-reminder>", re.S), "[app context removed]"),
    (re.compile(re.escape(email), re.I), "[private email removed]"),
    # any other real email address (keep GitHub noreply + the Co-Authored-By address)
    (re.compile(r"[A-Za-z0-9._%+\-]+@(?!users\.noreply\.github\.com|anthropic\.com)[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"), "[email removed]"),
    (re.compile(r"https?://[a-z0-9\-]+\.onrender\.com[^\s\"'\\)]*|[a-z0-9\-]+\.onrender\.com"), "[live URL - submitted via the form]"),
    (re.compile(r"dashboard\.render\.com/[^\s\"'\\)]*"), "dashboard.render.com/..."),
    (re.compile(r"\b(gsk|ghp|github_pat|xai)_[A-Za-z0-9_]{10,}|\bsk-[A-Za-z0-9_\-]{20,}|\bAIza[0-9A-Za-z_\-]{20,}"), "[key-like string removed]"),
]


def clean(s: str) -> str:
    if '"sessionId": "local_' in s or '\\"sessionId\\": \\"local_' in s:
        return "[list of the user's other Claude sessions removed]"
    if key and len(key) >= 8:
        s = s.replace(key, "[API KEY REMOVED]")
    for rx, rep in RULES:
        s = rx.sub(rep, s)
    s = s.replace(HOME, "~")  # home folder shows the Mac username
    for term in EXTRA:
        s = re.sub(re.escape(term), "[removed]", s, flags=re.I)
    return s


def walk(v):
    """Clean every string inside a JSON value (dicts, lists) without re-parsing."""
    if isinstance(v, str):
        return clean(v)
    if isinstance(v, dict):
        return {k: walk(x) for k, x in v.items()}
    if isinstance(v, list):
        return [walk(x) for x in v]
    return v


def clean_content(c):
    """Message content is a string or a list of blocks; drop images, clean text everywhere."""
    if isinstance(c, str):
        return clean(c)
    out = []
    for b in c or []:
        if not isinstance(b, dict):
            continue
        t = b.get("type")
        if t == "image":
            out.append({"type": "text", "text": "[screenshot omitted]"})
        elif t == "text":
            out.append({"type": "text", "text": clean(b.get("text", ""))})
        elif t == "thinking":
            continue  # internal reasoning is not part of the log
        elif t == "tool_use":
            out.append({"type": "tool_use", "name": b.get("name"),
                        "input": walk(b.get("input"))})
        elif t == "tool_result":
            out.append({"type": "tool_result", "content": clean_content(b.get("content"))
                        if not isinstance(b.get("content"), str) else clean(b["content"])})
    return out


msgs = []
for line in src.open(encoding="utf-8"):
    d = json.loads(line)
    if d.get("type") not in ("user", "assistant") or not isinstance(d.get("message"), dict):
        continue
    m = d["message"]
    content = clean_content(m.get("content"))
    if not content:
        continue
    msgs.append({"role": m.get("role", d["type"]), "timestamp": d.get("timestamp"), "content": content})

with (out_dir / "session-transcript.jsonl").open("w", encoding="utf-8") as f:
    for m in msgs:
        f.write(json.dumps(m, ensure_ascii=False) + "\n")


# Readable version: full prompts and replies, one line per tool call.
def short(v, n=160):
    v = " ".join(str(v).split())
    return v if len(v) <= n else v[:n] + "…"


md = ["# Claude Code session: Trackaroo Service Desk Agent\n",
      "Readable view of `session-transcript.jsonl`: my prompts and Claude's replies in full; "
      "each tool call shown as one line (tool results are in the JSONL).\n"]
for m in msgs:
    blocks = m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}]
    if m["role"] == "user":
        texts = [b["text"] for b in blocks if b.get("type") == "text"
                 and b["text"].strip() and b["text"].strip() != "[app context removed]"]
        if texts:  # a real prompt, not just a tool result
            md.append(f"\n---\n\n## 🧑 Me  <sub>{(m['timestamp'] or '')[:16]}</sub>\n\n" + "\n\n".join(t.strip() for t in texts) + "\n")
    else:
        for b in blocks:
            if b.get("type") == "text" and b["text"].strip():
                md.append(f"\n**🤖 Claude:**\n\n{b['text'].strip()}\n")
            elif b.get("type") == "tool_use":
                i = b.get("input") or {}
                what = i.get("description") or i.get("command") or i.get("file_path") or i.get("url") or i.get("intro") or ""
                md.append(f"- 🔧 `{b['name']}` {short(what)}")
(out_dir / "session-conversation.md").write_text("\n".join(md) + "\n", encoding="utf-8")
print(len(msgs), "messages kept")
