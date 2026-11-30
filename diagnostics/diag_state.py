"""Read-only. Shows, for the rules episode on the ticket service, which tickets never got a handoff.

Usage: python3 diag_state.py HOST_FILE TOKEN_FILE
Reads the Droplet IP and API token from the two files and prints no secrets.
"""
import json
import sys
import urllib.error
import urllib.request

host = open(sys.argv[1]).read().strip()
token = open(sys.argv[2]).read().strip()
base = f"http://{host}:8080"


def get(path):
    req = urllib.request.Request(f"{base}/{path}", headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


for n in range(1, 10):
    ep = f"ep{n:04d}"
    try:
        s = get(f"e/{ep}/summary")
    except urllib.error.HTTPError:
        break
    print(f"{ep} setup={s['setup']} seed={s['seed']} replied={s['replied']}/{s['tickets']} calls={s['calls']} "
          f"handoff_rejected={s['handoff_rejected']} claim_released={s['claim_released']} invalid={s['invalid_action']}")
    if s["setup"] != "rules":
        continue
    for t in get(f"e/{ep}/tickets"):
        acct = get(f"e/{ep}/source/{t['id']}")["account"]
        h = get(f"e/{ep}/handoff/{t['id']}")["handoff"]
        print(f"  {t['id']} status={t['status']} claimed={t.get('claimed')} | {acct} | handoff={json.dumps(h)}")
