"""Read-only trace. Runs ONE worker on this machine against ONE new episode and prints every
model call (raw output) and every state-changing API call.

Usage: API_TOKEN=... MODEL_ACCESS_KEY=... python3 trace_run.py PATH_TO_worker.py API_URL SETUP SEED
Creates one new episode on the ticket service. Imports worker.py without modifying it. Never prints keys.
"""
import importlib.util
import json
import os
import sys
import urllib.request

path, api_url, setup, seed = sys.argv[1], sys.argv[2].rstrip("/"), sys.argv[3], int(sys.argv[4])
spec = importlib.util.spec_from_file_location("worker", path)
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)

req = urllib.request.Request(
    f"{api_url}/episodes", method="POST", data=json.dumps({"setup": setup, "seed": seed}).encode(),
    headers={"Authorization": f"Bearer {os.environ['API_TOKEN']}", "Content-Type": "application/json"})
episode = json.loads(urllib.request.urlopen(req, timeout=30).read())["episode"]
print(f"episode {episode} setup={setup} seed={seed}")

n = {"calls": 0}
real_llm = w.real_llm


def traced_llm(messages, on_429=lambda: None):
    n["calls"] += 1
    text, usage = real_llm(messages, on_429)
    head = messages[-1]["content"][:60].replace("\n", " ")
    print(f"--- model call {n['calls']} | prompt starts: {head!r}\n    raw: {text[:500]!r}")
    return text, usage


w.real_llm = traced_llm
real_call = w.Api.call


def traced_call(self, method, path, body=None, headers=None):
    code, out = real_call(self, method, path, body, headers)
    if method != "GET":
        print(f"    api {method} {path} -> {code} {json.dumps(body)[:200] if body is not None else ''}")
    elif path.startswith("handoff"):
        print(f"    api GET {path} -> {code} {json.dumps(out)[:300]}")
    return code, out


w.Api.call = traced_call
sys.argv = ["worker.py", "--api", api_url, "--episode", episode, "--worker", "worker-1"]
w.main()
print("SUMMARY", json.dumps(w.Api(api_url, episode).call("GET", "summary")[1]))
