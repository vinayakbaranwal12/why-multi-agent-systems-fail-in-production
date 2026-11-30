"""Summarize results/live-episodes.jsonl by setup. Counts come from the API's own log."""
import json
import sys

path = sys.argv[1] if len(sys.argv) > 1 else "results/live-episodes.jsonl"
rows = [json.loads(line) for line in open(path)]
setups = [s for s in ("single", "naive", "rules") if any(r["setup"] == s for r in rows)]


def per(setup):
    return [r for r in rows if r["setup"] == setup]


def total(setup, key):
    return sum(r[key] for r in per(setup))


def line(label, fn):
    print(f"{label:<44}" + "".join(f"{fn(s):>10}" for s in setups))


print(f"{'episodes per setup':<44}" + "".join(f"{len(per(s)):>10}" for s in setups))
print(f"{'measure':<44}" + "".join(f"{s:>10}" for s in setups))
line("episodes finished (all tickets replied)", lambda s: sum(r["done"] for r in per(s)))
line("episodes with a duplicate research", lambda s: sum(r["duplicate_research"] > 0 for r in per(s)))
line("duplicate research runs, total", lambda s: total(s, "duplicate_research"))
line("duplicate replies landed, total", lambda s: total(s, "duplicate_replies"))
line("log entries lost, total", lambda s: total(s, "log_lost"))
line("episodes that lost a log entry", lambda s: sum(r["log_lost"] > 0 for r in per(s)))
line("version retries, total", lambda s: total(s, "version_retries"))
line("claim denials, total", lambda s: total(s, "claim_denied"))
line("handoffs rejected, total", lambda s: total(s, "handoff_rejected"))
line("reseller handoffs keeping the caveat", lambda s: f"{total(s, 'caveat_kept')}/{total(s, 'reseller_handoffs')}")
line("correct verdicts / tickets", lambda s: f"{total(s, 'correct')}/{total(s, 'tickets')}")
line("reseller tickets correct / replied", lambda s: f"{total(s, 'reseller_correct')}/{total(s, 'reseller_replied')}")
line("claims released after a failure, total", lambda s: total(s, "claim_released"))
line("episodes stopped by team budget", lambda s: sum(r["budget_denied"] > 0 for r in per(s)))
line("inference 429 responses, total", lambda s: total(s, "inference_429"))
line("inference calls that failed, total", lambda s: total(s, "inference_errors"))
line("invalid actions, total", lambda s: total(s, "invalid_action"))
line("worker runs that exited nonzero", lambda s: sum(w["rc"] != 0 for r in per(s) for w in r["workers"]))
for reason in ("done", "budget", "deadline", "max_actions"):
    line(f"workers that stopped: {reason}", lambda s, why=reason: sum(v == why for r in per(s) for v in r["finished"].values()))
line("model calls, mean per episode", lambda s: f"{total(s, 'calls') / len(per(s)):.1f}")
line("tokens in, total", lambda s: total(s, "tokens_in"))
line("tokens out, total", lambda s: total(s, "tokens_out"))
line("seconds per episode, mean", lambda s: f"{total(s, 'seconds') / len(per(s)):.1f}")
