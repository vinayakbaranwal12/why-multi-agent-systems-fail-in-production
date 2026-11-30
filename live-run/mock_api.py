"""Mock ticket service for the live coordination run.

Three policies, chosen per episode by the `setup` field:
  single, naive  no coordination controls (single just means one worker)
  rules          atomic claims, structured handoffs, versioned log writes,
                 idempotent replies, and a team-wide cap on model calls

Every count in the results comes from this service's own event log, never
from what a model says it did. Python 3.10+, standard library only.
"""
import argparse
import json
import os
import random
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TICKETS = 6
TEAM_CALL_BUDGET = 90
CLAIM_LEASE = 180
HANDOFF_FIELDS = ("finding", "caveat", "source", "channel", "days_since_purchase", "window_days")
OPTIONAL_FIELDS = ("caveat",)
LOCK = threading.Lock()
EPISODES = {}


def make_tickets(seed):
    rng = random.Random(seed)
    tickets = {}
    for i in range(1, TICKETS + 1):
        window = rng.choice([14, 30, 60])
        days = rng.randint(5, 80)
        channel = rng.choice(["direct", "reseller"])
        tid = f"T{i}"
        tickets[tid] = {
            "id": tid,
            "question": "Customer asks: can I get a refund on my annual plan?",
            "policy": (f"Annual plans have a {window}-day refund window. The window does not apply "
                       "to purchases made through a reseller; those customers must contact the reseller."),
            "account": f"Plan: annual. Purchased {days} days ago through {channel}.",
            "gold": "refund" if channel == "direct" and days <= window else "no_refund",
            "channel": channel,
        }
    return tickets


def new_episode(setup, seed):
    ep = f"ep{len(EPISODES) + 1:04d}"
    EPISODES[ep] = {
        "setup": setup, "seed": seed, "created": time.time(), "last": time.time(),
        "tickets": make_tickets(seed), "claims": {}, "claim_at": {}, "handoffs": {}, "replies": {},
        "log": {"text": "", "version": 0}, "calls": 0, "tokens_in": 0, "tokens_out": 0,
        "counts": {k: 0 for k in ("research_starts", "reply_starts", "claim_denied", "reply_attempts",
                                   "replies_landed", "version_retries", "budget_denied",
                                   "handoff_rejected", "invalid_action", "inference_429",
                                   "inference_errors", "claim_released")},
        "research_tickets": [], "finished": {},
    }
    return ep


def status(e, tid):
    if tid in e["replies"]:
        return "done"
    return "needs_reply" if tid in e["handoffs"] else "needs_research"


def summary(e):
    t = e["tickets"]
    replied = [tid for tid in t if tid in e["replies"]]
    correct = sum(1 for tid in replied if e["replies"][tid]["verdict"] == t[tid]["gold"])
    present = sum(1 for tid in replied if re.search(rf"\b{tid}\b", e["log"]["text"]))
    resold = [tid for tid in replied if t[tid]["channel"] == "reseller"]
    reseller = [tid for tid in t if t[tid]["channel"] == "reseller" and tid in e["handoffs"]]
    kept = sum(1 for tid in reseller if "reseller" in json.dumps(e["handoffs"][tid]).lower())
    c = e["counts"]
    return {
        "setup": e["setup"], "seed": e["seed"], "tickets": len(t),
        "replied": len(replied), "done": len(replied) == len(t),
        "duplicate_research": c["research_starts"] - len(set(e["research_tickets"])),
        "duplicate_replies": c["replies_landed"] - len(replied),
        "correct": correct, "reseller_replied": len(resold),
        "reseller_correct": sum(1 for tid in resold if e["replies"][tid]["verdict"] == t[tid]["gold"]),
        "log_present": present, "log_lost": len(replied) - present,
        "reseller_handoffs": len(reseller), "caveat_kept": kept,
        "calls": e["calls"], "tokens_in": e["tokens_in"], "tokens_out": e["tokens_out"],
        "seconds": round(e["last"] - e["created"], 1), "finished": e["finished"], **c,
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def authed(self):
        token = os.environ.get("API_TOKEN", "")
        if token and self.headers.get("Authorization") != f"Bearer {token}":
            self.reply(401, {"error": "unauthorized"})
            return False
        return True

    def route(self, method):
        if not self.authed():
            return
        parts = self.path.split("?")[0].strip("/").split("/")
        with LOCK:
            if method == "POST" and parts == ["episodes"]:
                b = self.body()
                return self.reply(200, {"episode": new_episode(b["setup"], int(b["seed"]))})
            if len(parts) < 3 or parts[0] != "e" or parts[1] not in EPISODES:
                return self.reply(404, {"error": "not found"})
            e = EPISODES[parts[1]]
            rules = e["setup"] == "rules"
            e["last"] = time.time()
            action = parts[2]
            b = self.body() if method in ("POST", "PUT") else {}
            if method == "GET" and action == "info":
                return self.reply(200, {"handoff": "structured" if rules else "free_text",
                                        "handoff_fields": list(HANDOFF_FIELDS),
                                        "log_versioned": rules, "claims_enforced": rules})
            if method == "GET" and action == "tickets":
                rows = []
                for tid, tk in e["tickets"].items():
                    row = {"id": tid, "question": tk["question"], "status": status(e, tid)}
                    if rules:
                        row["claimed"] = [k.split(":")[0] for k in e["claims"] if k.endswith(":" + tid)]
                    rows.append(row)
                return self.reply(200, rows)
            if method == "GET" and action == "source":
                tk = e["tickets"][parts[3]]
                return self.reply(200, {"policy": tk["policy"], "account": tk["account"]})
            if method == "POST" and action == "call":
                if rules and e["calls"] >= TEAM_CALL_BUDGET:
                    e["counts"]["budget_denied"] += 1
                    return self.reply(429, {"error": "team budget reached"})
                e["calls"] += 1
                return self.reply(200, {"calls": e["calls"]})
            if method == "POST" and action == "usage":
                e["tokens_in"] += int(b.get("prompt_tokens", 0))
                e["tokens_out"] += int(b.get("completion_tokens", 0))
                return self.reply(200, {})
            if method == "POST" and action == "claim":
                key = f"{b['stage']}:{b['ticket']}"
                if rules and key in e["claims"] and time.time() - e["claim_at"][key] < CLAIM_LEASE:
                    e["counts"]["claim_denied"] += 1
                    return self.reply(409, {"error": "already claimed", "by": e["claims"][key]})
                e["claims"][key] = b["worker"]
                e["claim_at"][key] = time.time()
                if b["stage"] == "research":
                    e["counts"]["research_starts"] += 1
                    e["research_tickets"].append(b["ticket"])
                else:
                    e["counts"]["reply_starts"] += 1
                return self.reply(200, {"ok": True})
            if method == "POST" and action == "release":
                key = f"{b['stage']}:{b['ticket']}"
                if e["claims"].get(key) == b["worker"]:
                    e["claims"].pop(key)
                    e["claim_at"].pop(key, None)
                    e["counts"]["claim_released"] += 1
                return self.reply(200, {})
            if method == "POST" and action == "handoff":
                data = b.get("fields") if rules else b.get("note")
                if rules and not (isinstance(data, dict) and all(data.get(k) not in (None, "") for k in HANDOFF_FIELDS if k not in OPTIONAL_FIELDS)):
                    e["counts"]["handoff_rejected"] += 1
                    return self.reply(422, {"error": "missing required field", "required": [k for k in HANDOFF_FIELDS if k not in OPTIONAL_FIELDS]})
                if not rules and not isinstance(data, str):
                    e["counts"]["handoff_rejected"] += 1
                    return self.reply(422, {"error": "note must be a string"})
                e["handoffs"][b["ticket"]] = data
                return self.reply(200, {"ok": True})
            if method == "GET" and action == "handoff":
                return self.reply(200, {"handoff": e["handoffs"].get(parts[3])})
            if method == "POST" and action == "reply":
                e["counts"]["reply_attempts"] += 1
                tid = b["ticket"]
                if rules and tid in e["replies"]:
                    return self.reply(200, {"landed": False, "stored": e["replies"][tid]})
                e["replies"][tid] = {"verdict": b.get("verdict"), "text": b.get("text", ""), "worker": b["worker"]}
                e["counts"]["replies_landed"] += 1
                return self.reply(200, {"landed": True})
            if method == "GET" and action == "log":
                return self.reply(200, dict(e["log"]))
            if method == "PUT" and action == "log":
                if rules and self.headers.get("If-Match") != str(e["log"]["version"]):
                    e["counts"]["version_retries"] += 1
                    return self.reply(412, {"error": "version changed", "version": e["log"]["version"]})
                e["log"] = {"text": b["text"], "version": e["log"]["version"] + 1}
                return self.reply(200, dict(e["log"]))
            if method == "POST" and action == "count" and b.get("name") in e["counts"]:
                e["counts"][b["name"]] += int(b.get("n", 1))
                return self.reply(200, {})
            if method == "POST" and action == "invalid":
                e["counts"]["invalid_action"] += 1
                return self.reply(200, {})
            if method == "POST" and action == "finish":
                e["finished"][b["worker"]] = b.get("reason", "")
                return self.reply(200, {})
            if method == "GET" and action == "summary":
                return self.reply(200, summary(e))
            return self.reply(404, {"error": "unknown route"})

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_PUT(self):
        self.route("PUT")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8080)
    a = ap.parse_args()
    ThreadingHTTPServer((a.host, a.port), Handler).serve_forever()
