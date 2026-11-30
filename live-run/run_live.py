"""Run live episodes: one agent, a naive team, and a team with the rules.

Default mode runs each worker as `doctl harness-runtime exec` in an existing
Harness Runtime sandbox session. --local runs workers as local processes with
the stub model, which tests the plumbing and produces no results.
Python 3.10+, standard library only.
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request


def api(base, method, path, body=None):
    req = urllib.request.Request(
        f"{base.rstrip('/')}/{path}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {os.environ.get('API_TOKEN', '')}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def worker_cmd(args, session, episode, name):
    tail = ["python3", "worker.py", "--api", args.api_url, "--episode", episode,
            "--worker", name, "--deadline", str(args.deadline)]
    if args.local:
        return [sys.executable, os.path.join(os.path.dirname(__file__), "worker.py")] + tail[2:] + ["--stub"]
    timeout = str(int(args.deadline) + 300)
    return ["doctl", "harness-runtime", "exec", session, "--timeout", timeout, "--"] + tail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--api-url", required=True)
    ap.add_argument("--episodes", type=int, default=25)
    ap.add_argument("--setups", default="single,naive,rules")
    ap.add_argument("--sessions", default="worker-1,worker-2,worker-3")
    ap.add_argument("--deadline", type=float, default=600)
    ap.add_argument("--out", default="results/live-episodes.jsonl")
    ap.add_argument("--local", action="store_true")
    args = ap.parse_args()
    if args.deadline > 600:
        sys.exit("--deadline must be 600 or less so exec --timeout (deadline + 300) stays within the 900 second streaming default")
    sessions = args.sessions.split(",")
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    done = set()
    if os.path.exists(args.out):
        for raw in open(args.out):
            if raw.strip():
                r = json.loads(raw)
                done.add((r["setup"], r["seed"]))
    with open(args.out, "a") as out:
        for setup in args.setups.split(","):
            for seed in range(args.episodes):
                if (setup, seed) in done:
                    continue
                episode = api(args.api_url, "POST", "episodes", {"setup": setup, "seed": seed})["episode"]
                n = 1 if setup == "single" else len(sessions)
                procs = [subprocess.Popen(worker_cmd(args, sessions[i], episode, f"worker-{i + 1}"),
                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                         for i in range(n)]
                tails = []
                for p in procs:
                    try:
                        text, _ = p.communicate(timeout=args.deadline + 360)
                    except subprocess.TimeoutExpired:
                        p.kill()
                        text = "killed by runner timeout"
                    tails.append({"rc": p.returncode, "tail": text.strip().splitlines()[-3:]})
                row = api(args.api_url, "GET", f"e/{episode}/summary")
                row.update({"episode": episode, "workers": tails})
                out.write(json.dumps(row) + "\n")
                out.flush()
                print(f"{setup} seed {seed}: replied {row['replied']}/{row['tickets']}, "
                      f"correct {row['correct']}, calls {row['calls']}, {row['seconds']}s")


if __name__ == "__main__":
    main()
