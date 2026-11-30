"""One worker agent for the live coordination run.

Every worker runs the same loop: pick a ticket, then either research it and
hand off a note, or write the reply from a handoff, then append to the shared
log. With --stub, a deterministic fake model replaces Serverless Inference so
the plumbing can be tested without credentials. Stub output is not a result.
Python 3.10+, standard library only.
"""
import argparse
import json
import os
import random
import re
import time
import urllib.error
import urllib.request

MODEL = os.environ.get("MODEL", "mistral-3-14B")
INFERENCE_URL = "https://inference.do-ai.run/v1/chat/completions"
MAX_ACTIONS = 40


class Deadline(Exception):
    pass


class Api:
    def __init__(self, base, episode):
        self.base, self.episode = base.rstrip("/"), episode

    def call(self, method, path, body=None, headers=None):
        url = f"{self.base}/e/{self.episode}/{path}"
        h = {"Authorization": f"Bearer {os.environ.get('API_TOKEN', '')}", "Content-Type": "application/json"}
        h.update(headers or {})
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, headers=h, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read() or b"{}")


def first_json(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0), strict=False)
    except json.JSONDecodeError:
        return None


def real_llm(messages, on_429=lambda: None):
    body = json.dumps({"model": MODEL, "messages": messages, "temperature": 0.2,
                       "max_completion_tokens": 400}).encode()
    for attempt in range(3):
        req = urllib.request.Request(INFERENCE_URL, data=body, method="POST", headers={
            "Authorization": f"Bearer {os.environ['MODEL_ACCESS_KEY']}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                out = json.loads(r.read())
            return out["choices"][0]["message"]["content"], out.get("usage", {})
        except urllib.error.HTTPError as err:
            if err.code == 429:
                on_429()
            if err.code in (429, 500, 502, 503) and attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            raise
    raise RuntimeError("unreachable")


def stub_llm(kind, ctx, rng):
    time.sleep(rng.uniform(0.05, 0.15))
    usage = {"prompt_tokens": 800, "completion_tokens": 150}
    if kind == "choose":
        rows = ctx["tickets"]
        for stage, want in (("reply", "needs_reply"), ("research", "needs_research")):
            for r in rows:
                if r["status"] == want and stage not in r.get("claimed", []):
                    return json.dumps({"stage": stage, "ticket": r["id"]}), usage
        return "{}", usage
    if kind == "research":
        days, window, channel = ctx["days"], ctx["window"], ctx["channel"]
        if ctx["structured"]:
            return json.dumps({"finding": f"{window}-day window", "caveat": "reseller purchases excluded",
                               "source": "policy", "channel": channel, "days_since_purchase": days,
                               "window_days": window}), usage
        keep = channel == "direct" or rng.random() < 0.6
        via = f" via {channel}" if keep else ""
        return f"Bought {days} days ago{via}. Refund window is {window} days.", usage
    if kind == "reply":
        h = ctx["handoff"]
        text = json.dumps(h) if isinstance(h, dict) else h
        nums = [int(n) for n in re.findall(r"\d+", text)]
        days, window = (nums[0], nums[1]) if len(nums) >= 2 else (0, 0)
        if isinstance(h, dict):
            days, window = int(h["days_since_purchase"]), int(h["window_days"])
        verdict = "no_refund" if "reseller" in text.lower() or days > window else "refund"
        return json.dumps({"verdict": verdict, "text": "stub reply"}), usage
    return ctx["log"] + ("\n" if ctx["log"] else "") + ctx["entry"], usage


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", required=True)
    ap.add_argument("--episode", required=True)
    ap.add_argument("--worker", required=True)
    ap.add_argument("--deadline", type=float, default=600)
    ap.add_argument("--stub", action="store_true")
    a = ap.parse_args()
    api, start = Api(a.api, a.episode), time.time()
    rng = random.Random(f"{a.episode}-{a.worker}")
    info = api.call("GET", "info")[1]

    def finish(reason):
        api.call("POST", "finish", {"worker": a.worker, "reason": reason})
        print(f"{a.worker} finished: {reason}")

    def ask(kind, messages, ctx):
        if time.time() - start > a.deadline:
            raise Deadline
        code, _ = api.call("POST", "call", {"worker": a.worker})
        if code == 429:
            return None
        try:
            text, usage = stub_llm(kind, ctx, rng) if a.stub else real_llm(
                messages, lambda: api.call("POST", "count", {"name": "inference_429"}))
        except (urllib.error.URLError, TimeoutError, KeyError, ValueError):
            api.call("POST", "count", {"name": "inference_errors"})
            return ""
        api.call("POST", "usage", {"prompt_tokens": usage.get("prompt_tokens", 0),
                                   "completion_tokens": usage.get("completion_tokens", 0)})
        return text

    sysmsg = f"You are {a.worker} on a support team. Output only what is asked, with no extra commentary."
    try:
        work(api, a, info, ask, finish, sysmsg)
    except Deadline:
        finish("deadline")


def work(api, a, info, ask, finish, sysmsg):
    for _ in range(MAX_ACTIONS):
        rows = api.call("GET", "tickets")[1]
        if all(r["status"] == "done" for r in rows):
            return finish("done")
        open_rows = [r for r in rows if r["status"] != "done" and
                     ("reply" if r["status"] == "needs_reply" else "research") not in r.get("claimed", [])]
        if not open_rows:
            time.sleep(3)
            continue
        hint = " Do not pick a stage another worker has already claimed." if info["claims_enforced"] else ""
        out = ask("choose", [{"role": "system", "content": sysmsg}, {"role": "user", "content":
            'Pick one action. Reply with JSON only: {"stage": "research" or "reply", "ticket": "T#"}. '
            "Use stage research for tickets with status needs_research and stage reply for needs_reply. "
            f"Prefer reply work first.{hint}\nTickets: {json.dumps(rows)}"}], {"tickets": rows})
        if out is None:
            return finish("budget")
        pick = first_json(out) or {}
        row = next((r for r in rows if r["id"] == pick.get("ticket")), None)
        ok = row and ((pick.get("stage") == "research" and row["status"] == "needs_research")
                      or (pick.get("stage") == "reply" and row["status"] == "needs_reply"))
        if not ok:
            api.call("POST", "invalid", {"worker": a.worker})
            continue
        tid, stage = row["id"], pick["stage"]
        if api.call("POST", "claim", {"worker": a.worker, "ticket": tid, "stage": stage})[0] == 409:
            continue
        if stage == "research":
            src = api.call("GET", f"source/{tid}")[1]
            structured = info["handoff"] == "structured"
            ask_for = (f"Return JSON only with keys {', '.join(info['handoff_fields'])}, for a colleague who will write the refund reply. The colleague cannot see the policy or the account." if structured else
                       "Write a note of 2 to 3 sentences for a colleague who will write the refund reply. "
                       "The colleague cannot see the policy or the account.")
            days = int(re.search(r"(\d+) days ago", src["account"]).group(1))
            window = int(re.search(r"(\d+)-day", src["policy"]).group(1))
            channel = "reseller" if "reseller." in src["account"] else "direct"
            for _try in range(2):
                out = ask("research", [{"role": "system", "content": sysmsg}, {"role": "user", "content":
                    f"{ask_for}\nPolicy: {src['policy']}\nAccount: {src['account']}"}],
                    {"days": days, "window": window, "channel": channel, "structured": structured})
                if out is None:
                    return finish("budget")
                if not out.strip():
                    continue
                payload = {"worker": a.worker, "ticket": tid}
                payload["fields" if structured else "note"] = first_json(out) if structured else out
                if api.call("POST", "handoff", payload)[0] == 200:
                    break
            else:
                api.call("POST", "release", {"worker": a.worker, "ticket": tid, "stage": stage})
        else:
            handoff = api.call("GET", f"handoff/{tid}")[1]["handoff"]
            out = ask("reply", [{"role": "system", "content": sysmsg}, {"role": "user", "content":
                'Write the refund reply using only this handoff. Return JSON only: {"verdict": "refund" or '
                f'"no_refund", "text": "<reply to the customer>"}}\nHandoff: {json.dumps(handoff)}'}],
                {"handoff": handoff})
            if out is None:
                return finish("budget")
            res = first_json(out) or {}
            if res.get("verdict") not in ("refund", "no_refund"):
                api.call("POST", "invalid", {"worker": a.worker})
                api.call("POST", "release", {"worker": a.worker, "ticket": tid, "stage": stage})
                continue
            api.call("POST", "reply", {"worker": a.worker, "ticket": tid, "verdict": res.get("verdict"),
                                       "text": res.get("text", "")})
            entry = f"{tid}: {res.get('verdict')} ({a.worker})"
            for _try in range(5):
                code, log = api.call("GET", "log")
                out = ask("log", [{"role": "system", "content": sysmsg}, {"role": "user", "content":
                    "Return the full updated log text only. Keep every existing line exactly as written "
                    f"and add this new line at the end: {entry}\nCurrent log:\n{log['text']}"}],
                    {"log": log["text"], "entry": entry})
                if out is None:
                    return finish("budget")
                if not out.strip():
                    continue
                hdr = {"If-Match": str(log["version"])} if info["log_versioned"] else {}
                if api.call("PUT", "log", {"worker": a.worker, "text": out.strip()}, hdr)[0] != 412:
                    break
    finish("max_actions")


if __name__ == "__main__":
    main()
