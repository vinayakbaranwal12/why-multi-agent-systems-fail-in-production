"""Read-only. Exports every episode held in the ticket service's memory, one row per ticket,
and prints a short error analysis. Run this BEFORE the service is restarted or the Droplet is removed.

Usage: python3 export_episodes.py HOST_FILE TOKEN_FILE OUT_JSONL [PORT]
Reads the IP and token from the two files. Prints no secrets. Verdicts come from the shared log,
because the service has no route that returns stored replies; the script checks that proxy against
the service's own per-episode correct counts.
"""
import collections
import json
import re
import sys
import urllib.error
import urllib.request

host = open(sys.argv[1]).read().strip()
token = open(sys.argv[2]).read().strip()
out = sys.argv[3]
base = f"http://{host}:{sys.argv[4] if len(sys.argv) > 4 else 8080}"
min_ep = int(sys.argv[5]) if len(sys.argv) > 5 else 1


def get(path):
    req = urllib.request.Request(f"{base}/{path}", headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


rows, proxy = [], collections.defaultdict(lambda: [0, 0])
for n in range(min_ep, 400):
    ep = f"ep{n:04d}"
    try:
        s = get(f"e/{ep}/summary")
    except urllib.error.HTTPError:
        break
    if s["calls"] == 0:
        continue
    seen = collections.defaultdict(list)
    for line in get(f"e/{ep}/log")["text"].splitlines():
        m = re.search(r"\b(T\d+):\s*(no_refund|refund)\b", line)
        if m:
            seen[m.group(1)].append(m.group(2))
    ok = 0
    for t in get(f"e/{ep}/tickets"):
        tid = t["id"]
        src = get(f"e/{ep}/source/{tid}")
        days = int(re.search(r"(\d+) days ago", src["account"]).group(1))
        window = int(re.search(r"(\d+)-day", src["policy"]).group(1))
        channel = "reseller" if "reseller." in src["account"] else "direct"
        gold = "refund" if channel == "direct" and days <= window else "no_refund"
        verdict = seen[tid][-1] if seen[tid] else None
        ok += verdict == gold
        rows.append({"episode": ep, "setup": s["setup"], "seed": s["seed"], "ticket": tid, "channel": channel,
                     "days": days, "window": window, "gold": gold, "verdict": verdict,
                     "verdicts_in_log": len(seen[tid]), "handoff": get(f"e/{ep}/handoff/{tid}")["handoff"]})
    proxy[s["setup"]][0] += ok == s["correct"]
    proxy[s["setup"]][1] += 1

with open(out, "w") as f:
    for r in rows:
        f.write(json.dumps(r) + "\n")
print(f"{len(rows)} ticket rows from {sum(v[1] for v in proxy.values())} episodes written to {out}")
print("proxy check (episodes where log-derived correct equals the service's own count):",
      {k: f"{v[0]}/{v[1]}" for k, v in proxy.items()})


def rate(sel):
    sel = list(sel)
    return f"{sum(r['verdict'] == r['gold'] for r in sel)}/{len(sel)}"


print("\ncorrect by setup and channel (log-derived)")
for setup in ("single", "naive", "rules"):
    rs = [r for r in rows if r["setup"] == setup]
    print(f"  {setup:<7} all {rate(rs):<8} direct {rate(r for r in rs if r['channel'] == 'direct'):<8} "
          f"reseller {rate(r for r in rs if r['channel'] == 'reseller')}")

print("\nrules arm: structured handoff fields against the source")
rr = [r for r in rows if r["setup"] == "rules" and isinstance(r["handoff"], dict)]


def num(v):
    try:
        return int(str(v).strip().split()[0])
    except (ValueError, IndexError):
        return None


for r in rr:
    h = r["handoff"]
    r["days_ok"] = num(h.get("days_since_purchase")) == r["days"]
    r["window_ok"] = num(h.get("window_days")) == r["window"]
    r["channel_ok"] = ("reseller" in str(h.get("channel", "")).lower()) == (r["channel"] == "reseller")
    f = str(h.get("finding", ""))
    r["finding_says_eligible"] = bool(re.search(r"\beligible\b", f, re.I)) and not re.search(
        r"not eligible|ineligible|not qualif|outside|exceed|expired|past|no refund|denied|cannot", f, re.I)
good = [r for r in rr if r["days_ok"] and r["window_ok"]]
bad = [r for r in rr if not (r["days_ok"] and r["window_ok"])]
print(f"  tickets with a handoff: {len(rr)}")
print(f"  days correct: {sum(r['days_ok'] for r in rr)}, window correct: {sum(r['window_ok'] for r in rr)}, "
      f"channel correct: {sum(r['channel_ok'] for r in rr)}")
print(f"  both numbers correct: {len(good)}  verdict correct among them: {rate(good)}")
print(f"  a number wrong:       {len(bad)}  verdict correct among them: {rate(bad)}")
print(f"  finding says eligible (heuristic) while gold is no_refund: "
      f"{sum(r['finding_says_eligible'] and r['gold'] == 'no_refund' for r in rr)}")
print(f"  window_days equal to 0: {sum(num(r['handoff'].get('window_days')) == 0 for r in rr)}, "
      f"caveat null or empty: {sum(r['handoff'].get('caveat') in (None, '') for r in rr)}")

print("\nfree-text arms: does the note contain the true numbers (digits only)?")
for setup in ("single", "naive"):
    ft = [r for r in rows if r["setup"] == setup and isinstance(r["handoff"], str)]
    for r in ft:
        r["has_days"] = str(r["days"]) in r["handoff"]
        r["has_window"] = str(r["window"]) in r["handoff"]
    both = [r for r in ft if r["has_days"] and r["has_window"]]
    print(f"  {setup:<7} notes {len(ft)}, with both true numbers {len(both)}, verdict correct among them {rate(both)}, "
          f"among the rest {rate(r for r in ft if r not in both)}")


def show(label, sel, k):
    print(f"\n{label}")
    for r in list(sel)[:k]:
        h = r["handoff"] if isinstance(r["handoff"], str) else json.dumps(r["handoff"])
        print(f"  {r['episode']} {r['ticket']} {r['channel']} days={r['days']} window={r['window']} "
              f"gold={r['gold']} verdict={r['verdict']}\n    {h[:380]}")


show("sample: wrong rules verdicts", (r for r in rows if r["setup"] == "rules" and r["verdict"] != r["gold"]), 8)
show("sample: right rules verdicts", (r for r in rows if r["setup"] == "rules" and r["verdict"] == r["gold"]), 3)
show("sample: free-text notes, single, wrong", (r for r in rows if r["setup"] == "single" and r["verdict"] != r["gold"]), 3)
show("sample: free-text notes, single, right", (r for r in rows if r["setup"] == "single" and r["verdict"] == r["gold"]), 4)
