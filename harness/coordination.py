"""Scripted coordination test: four multi-agent failures, naive vs fixed.

No model is called. Agents are scripted, time is logical ticks, and every run is
seeded, so the output is identical on every machine. Python 3.10+, stdlib only.
"""
import heapq
import random

RUNS = 200
TICKETS = 20
WORKERS = 3
EDITORS = 3
WAIT_PROB = 0.4
ACCEPT_PROB = 0.25
ROUND_CAP = 8


def duplicate_work(seed, atomic_claim, workers=WORKERS):
    """Workers drain a ticket queue. Count tickets worked more than once."""
    rng = random.Random(seed)
    state = ["open"] * TICKETS
    executions = [0] * TICKETS
    stop = 0
    events = [(w, w, "pick", None) for w in range(workers)]
    heapq.heapify(events)
    while events:
        t, w, phase, ticket = heapq.heappop(events)
        if phase == "pick":
            ticket = next((i for i, s in enumerate(state) if s == "open"), None)
            if ticket is None:
                continue
            think = rng.randint(1, 3)
            if atomic_claim:
                state[ticket] = "claimed"
                heapq.heappush(events, (t + think, w, "work", ticket))
            else:
                heapq.heappush(events, (t + think, w, "mark", ticket))
        elif phase == "mark":
            state[ticket] = "claimed"
            heapq.heappush(events, (t, w, "work", ticket))
        else:
            executions[ticket] += 1
            duration = rng.randint(2, 4)
            stop = max(stop, t + duration)
            heapq.heappush(events, (t + duration, w, "pick", None))
    return sum(e - 1 for e in executions if e > 1), stop, sum(1 for e in executions if e > 1)


def overwrite(seed, version_check):
    """Three agents each append one finding to one shared record."""
    rng = random.Random(seed)
    record = {"version": 0, "findings": []}
    retries = 0
    events = [(rng.randint(0, 3), e, "read", None) for e in range(EDITORS)]
    heapq.heapify(events)
    while events:
        t, e, phase, held = heapq.heappop(events)
        if phase == "read":
            snapshot = (record["version"], list(record["findings"]))
            heapq.heappush(events, (t + rng.randint(1, 3), e, "write", snapshot))
        else:
            version, findings = held
            if version_check and version != record["version"]:
                retries += 1
                heapq.heappush(events, (t, e, "read", None))
                continue
            record["findings"] = findings + [f"finding-{e}"]
            record["version"] += 1
    return EDITORS - len(record["findings"]), retries


def has_cycle(waits):
    for start in waits:
        seen, node = set(), start
        while node in waits and node not in seen:
            seen.add(node)
            node = waits[node]
            if node == start:
                return True
    return False


def waiting(seed, timeout):
    """Each of three agents may wait on a peer's output. A cycle is a deadlock."""
    rng = random.Random(seed)
    waits = {}
    for a in range(3):
        if rng.random() < WAIT_PROB:
            waits[a] = rng.choice([p for p in range(3) if p != a])
    stuck = has_cycle(waits)
    if stuck and timeout:
        return False
    return stuck


def circles(seed, capped, cap=ROUND_CAP):
    """A planner and a reviewer hand work back and forth until the reviewer accepts."""
    rng = random.Random(seed)
    rounds = 0
    while True:
        rounds += 1
        if rng.random() < ACCEPT_PROB:
            return rounds, False
        if capped and rounds >= cap:
            return rounds, True


def pct(part, whole):
    return f"{100 * part / whole:.1f}"


def main():
    dup_n = [duplicate_work(s, False) for s in range(RUNS)]
    dup_f = [duplicate_work(s, True) for s in range(RUNS)]
    ow_n = [overwrite(s, False) for s in range(RUNS)]
    ow_f = [overwrite(s, True) for s in range(RUNS)]
    wt_n = [waiting(s, False) for s in range(RUNS)]
    wt_f = [waiting(s, True) for s in range(RUNS)]
    ci_n = [circles(s, False) for s in range(RUNS)]
    ci_f = [circles(s, True) for s in range(RUNS)]

    print(f"runs per scenario = {RUNS}, seeds 0 to {RUNS - 1}")
    print(f"{'failure':<26}{'measure':<34}{'naive':>8}{'fixed':>8}")
    print(f"{'duplicate work':<26}{'duplicate executions, mean per run':<34}"
          f"{sum(r[0] for r in dup_n) / RUNS:>8.2f}{sum(r[0] for r in dup_f) / RUNS:>8.2f}")
    print(f"{'duplicate work':<26}{'extra work, % of ticket count':<34}"
          f"{pct(sum(r[0] for r in dup_n), RUNS * TICKETS):>8}{pct(sum(r[0] for r in dup_f), RUNS * TICKETS):>8}")
    print(f"{'overwrite':<26}{'findings lost, % of all written':<34}"
          f"{pct(sum(l for l, _ in ow_n), RUNS * EDITORS):>8}"
          f"{pct(sum(l for l, _ in ow_f), RUNS * EDITORS):>8}")
    print(f"{'waiting forever':<26}{'stuck runs, % of runs':<34}"
          f"{pct(sum(wt_n), RUNS):>8}{pct(sum(wt_f), RUNS):>8}")
    print(f"{'talking in circles':<26}{'mean rounds per run':<34}"
          f"{sum(r for r, _ in ci_n) / RUNS:>8.2f}{sum(r for r, _ in ci_f) / RUNS:>8.2f}")
    print(f"{'talking in circles':<26}{'longest run, rounds':<34}"
          f"{max(r for r, _ in ci_n):>8}{max(r for r, _ in ci_f):>8}")
    print(f"{'talking in circles':<26}{'runs escalated at the cap':<34}"
          f"{0:>8}{sum(e for _, e in ci_f):>8}")

    single = [duplicate_work(s, True, workers=1) for s in range(RUNS)]
    print()
    print(f"{'measure':<42}{'single':>8}{'naive':>8}{'fixed':>8}")
    print(f"{'ticks until the team stops, mean per run':<42}"
          f"{sum(r[1] for r in single) / RUNS:>8.1f}"
          f"{sum(r[1] for r in dup_n) / RUNS:>8.1f}"
          f"{sum(r[1] for r in dup_f) / RUNS:>8.1f}")
    print(f"{'tickets run more than once, % of tickets':<42}"
          f"{pct(sum(r[2] for r in single), RUNS * TICKETS):>8}"
          f"{pct(sum(r[2] for r in dup_n), RUNS * TICKETS):>8}"
          f"{pct(sum(r[2] for r in dup_f), RUNS * TICKETS):>8}")
    print(f"{'version-check retries, per 100 records':<42}"
          f"{'n/a':>8}{100 * sum(r for _, r in ow_n) / RUNS:>8.0f}"
          f"{100 * sum(r for _, r in ow_f) / RUNS:>8.0f}")
    print()
    print(f"{'round cap':<12}{'mean rounds':>12}{'longest':>9}{'escalated':>11}")
    for cap in (2, 4, 8, 16):
        rows = [circles(s, True, cap) for s in range(RUNS)]
        print(f"{cap:<12}{sum(r for r, _ in rows) / RUNS:>12.2f}"
              f"{max(r for r, _ in rows):>9}{sum(e for _, e in rows):>11}")


if __name__ == "__main__":
    main()
