"""Read-only. Replays the worker prompts against the live model and prints what comes back.

Usage: MODEL_ACCESS_KEY=... python3 diag_model.py PATH_TO_worker.py [N]
Imports worker.py without modifying it. Never prints the key. About 6 calls per N.
"""
import importlib.util
import json
import sys

spec = importlib.util.spec_from_file_location("worker", sys.argv[1])
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)
N = int(sys.argv[2]) if len(sys.argv) > 2 else 5
FIELDS = ("finding", "caveat", "source", "channel", "days_since_purchase", "window_days")
SYS = "You are worker-1 on a support team. Output only what is asked, with no extra commentary."
POLICY = ("Annual plans have a 30-day refund window. The window does not apply to purchases made "
          "through a reseller; those customers must contact the reseller.")
ACCOUNT = {"direct": "Plan: annual. Purchased 20 days ago through direct.",
           "reseller": "Plan: annual. Purchased 20 days ago through reseller."}
ASK_STRUCT = f"Return JSON only with keys {', '.join(FIELDS)}."
HANDOFFS = {
    "structured direct": {"finding": "30-day window", "caveat": "none", "source": "policy", "channel": "direct",
                          "days_since_purchase": 20, "window_days": 30},
    "structured reseller": {"finding": "30-day window", "caveat": "reseller purchases excluded", "source": "policy",
                            "channel": "reseller", "days_since_purchase": 20, "window_days": 30},
    "free text": "Bought 20 days ago through a reseller. Refund window is 30 days.",
}
ROWS = [{"id": f"T{i}", "question": "Customer asks: can I get a refund on my annual plan?",
         "status": st} for i, st in enumerate(["needs_research", "needs_reply", "needs_research", "done"], 1)]
results = {}


def run(label, user, check):
    ok = 0
    for i in range(N):
        text, _ = w.real_llm([{"role": "system", "content": SYS}, {"role": "user", "content": user}])
        good, why = check(text)
        ok += good
        print(f"[{label} #{i + 1}] {'OK  ' if good else 'FAIL'} {why}\n    {text[:300]!r}")
    results[label] = ok


def check_struct(text):
    d = w.first_json(text)
    if not isinstance(d, dict):
        return False, "no parseable JSON"
    bad = [k for k in FIELDS if d.get(k) in (None, "")]
    return (not bad), (f"empty or missing: {bad}" if bad else "all six fields present")


def check_reply(text):
    d = w.first_json(text) or {}
    v = d.get("verdict")
    return v in ("refund", "no_refund"), f"verdict={v!r}"


def check_choose(text):
    d = w.first_json(text) or {}
    row = next((r for r in ROWS if r["id"] == d.get("ticket")), None)
    good = bool(row) and ((d.get("stage") == "research" and row["status"] == "needs_research")
                          or (d.get("stage") == "reply" and row["status"] == "needs_reply"))
    return good, f"pick={d}"


for ch, acct in ACCOUNT.items():
    run(f"research structured {ch}", f"{ASK_STRUCT}\nPolicy: {POLICY}\nAccount: {acct}", check_struct)
for label, h in HANDOFFS.items():
    run(f"reply from {label}",
        'Write the refund reply using only this handoff. Return JSON only: {"verdict": "refund" or '
        f'"no_refund", "text": "<reply to the customer>"}}\nHandoff: {json.dumps(h)}', check_reply)
hint = " Do not pick a stage another worker has already claimed."
run("choose", 'Pick one action. Reply with JSON only: {"stage": "research" or "reply", "ticket": "T#"}. '
    "Use stage research for tickets with status needs_research and stage reply for needs_reply. "
    f"Prefer reply work first.{hint}\nTickets: {json.dumps(ROWS)}", check_choose)
print("\nSUMMARY (ok / tries)")
for k, v in results.items():
    print(f"  {k:<32}{v}/{N}")
