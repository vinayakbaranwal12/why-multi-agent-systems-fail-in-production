# Methods

## Scripted Scenarios

| Failure | Naive setup | Fixed setup | Parameters |
| --- | --- | --- | --- |
| Duplicate work | Each worker picks the first open ticket, waits 1 to 3 ticks, then marks it | The worker claims the ticket in the step that picks it | 3 workers (1 in the single-agent arm), 20 tickets, 1 to 3 ticks of thinking, 2 to 4 ticks of work |
| Overwrite | Each agent reads the record, waits 1 to 3 ticks, and writes the whole record back | A write fails if the version changed, and the agent reads again | 3 agents, 1 record, starts drawn from ticks 0 to 3 |
| Waiting forever | Each agent waits on a random peer with probability 0.4, no timeout | A timeout and a coordinator break any cycle | WAIT_PROB = 0.4 |
| Talking in circles | A reviewer accepts each round with probability 0.25, no cap | The team stops at 8 rounds and escalates | ACCEPT_PROB = 0.25, ROUND_CAP = 8 |

A deadlock is a cycle in the wait-for graph of the three agents. The single-agent arm uses one worker with the same claim and thinking steps. "Ticks until the team stops" is the end time of the last execution, including duplicates. The round-cap sweep reuses seeds 0 to 199 with caps of 2, 4, 8, and 16. The cap of 8 was chosen before any run.

### Scripted run notes

- Python 3.10.12 on Linux, November 19, 2026.
- The first version of the overwrite scenario started all three agents on tick 0. Every run lost exactly 2 of 3 findings (66.7%) by construction. The start tick was changed to a seeded draw from 0 to 3. No other parameter was changed after any result was seen.
- Rerunning the harness produces byte-identical output.

### Scripted limits

- No model. Handoff loss and spreading errors are not simulated.
- Logical ticks, not wall-clock time.
- Claims have no expiry. The timeout never fires on slow but correct work.
- Each fix is tested alone against its own failure.

## Live Run Design

The live run uses a mock ticket service on a Droplet and three Harness Runtime sandbox sessions (`harness: none`, size `mars-1vcpu-1gb`). Each worker is `live-run/worker.py`, which calls `https://inference.do-ai.run/v1/chat/completions` directly. Counts come from the ticket service's own event log, not from the console, because model calls go from the sandbox to Serverless Inference without passing through the session.

Task: 6 support tickets per episode. For each ticket a worker claims the research stage, reads a policy and an account note, writes a handoff, then claims the reply stage and returns a verdict. The answer key is computed from the seed: refund if the purchase channel is direct and days since purchase are at most the refund window, otherwise no_refund.

| Setup | Workers | Controls |
| --- | --- | --- |
| single | 1 | None. Free-text handoff note |
| naive | 3 | None. Free-text handoff note |
| rules | 3 | Atomic claims with a 180 second lease (409 on conflict), structured handoffs validated by the service (422), versioned log writes with `If-Match` (412), idempotent replies, and a team cap of 90 model calls per episode (429) |

25 episodes per setup, seeds 0 to 24, so 150 tickets per setup. Model `mistral-3-14B` (Ministral 3 14B Instruct), temperature 0.2, `max_completion_tokens` 400, at most 40 actions per worker. Seeds fix the ticket sets, not model output, so the setups are not paired runs.

## Pre-Registration

Before each run I wrote expectations to a text file and hashed it (`results/expectations*.txt` and the matching `.sha256`). The hash stays on my machine and was not timestamped by a third party, so it shows ordering only to the extent you trust the file times. Scoring rules and kit hashes are in the same files. The main-run result files are frozen in `results/run1-sha256.txt`, and the first drift attempt in `results/drift-attempt1-sha256.txt`.

## Run History

1. Aborted attempt 1 (`results/history/aborted-attempt-1-llama`): the kit named `llama3.3-70b-instruct`, which is not available on Serverless Inference. The run stopped at the model check.
2. Smoke test v2 (`results/history/smoke-v2`) on `mistral-3-14B`: the rules team could not finish the two direct tickets because the handoff schema required a non-empty `caveat` and the model returns null for a direct purchase. Replies with raw line breaks failed strict JSON parsing. Not part of the results.
3. Kit v3 made `caveat` optional on the service and parsed model JSON with `strict=False`. Smoke test v3 passed (`results/smoke-v3*`).
4. Main run (November 19, 2026, ending 23:10 IST): single, naive, rules, 25 episodes each. Expectations: `results/expectations.txt`. Results: `results/live-output.txt`, `results/live-episodes.jsonl`.
5. Follow-up (started 00:27 IST, about 80 minutes after the main run): rules setup only, with the structured prompt extended by the same purpose sentence the free-text prompt already had. Nothing else changed. Expectations and the decision rule were written first: `results/expectations-followup.txt`. Results: `results/*rules-matched*`. This follow-up was added after seeing the main result, so it is post hoc.
6. Drift check (11:24 IST on November 20): single worker rerun to see whether model behavior changed between the main run and the follow-up. The first attempt ran 24 of 25 episodes because the runner lost its network for seed 23. The worker made no model calls for that seed. Seed 23 was rerun alone and merged into a copy of the output. Both attempts are kept. Results: `results/*single-repeat*`, `results/drift-rerun-note.txt`.

## Why the Main Run and the Follow-Up Differ

In the main run the free-text prompt told the researcher that a colleague would write the refund reply and could not see the policy. The structured prompt only listed the field names. The comparison therefore changed more than the handoff format. `diagnostics/export_episodes.py` and `diagnostics/export-analysis.txt` compare each rules handoff with its source: the purchase age was copied correctly 150 of 150 times, the `finding` field said eligible on 91 tickets whose answer was no_refund, and the responder followed the finding. After the prompt change, those fell to 17 and the rules setup scored 143 of 150.

`live-run/worker_main_run.py` reproduces the main-run prompt. It was rebuilt by reverting that one line in `worker.py`, and its SHA-256 matches the worker hash frozen in `results/expectations.txt`.

## Cost

Estimated from token totals at $0.20 per million input tokens and $0.20 per million output tokens, the listed price for Ministral 3 14B Instruct when the run was done. This is an estimate, not an invoice. Main run: single $0.035, naive $0.101, rules $0.075. Follow-up: $0.073.

## Live Run Notes

- The ticket service used plain HTTP with a bearer token on an open port, with mock data, a fresh token, and a Droplet destroyed afterwards.
- The rules setup enables five controls together, so the run cannot say which one did the work.
- Rate-limit responses and failed inference calls are counted per setup. The main run and follow-up had none. The drift-check single run had 54 failed inference calls out of about 827 (6.5%), above the 5% limit in expectation 8, so treat it as affected. The failures hit seeds 4 to 9 from inside the sandboxes, and the cause is unknown. That run also logged 5 duplicate research runs and 2 lost log entries after failed calls, where the main-run single arm had none. The data is unchanged.
- Idle sessions pause after the one hour idle timeout. The console Insights token counter reads 0 in and 0 out for these sessions.

## Known Limits

- One model, one task, 25 episodes per setup. Waiting forever, talking in circles, and a checker were not tested live.
- Differences of a few tickets between single and the follow-up are within noise.
- Model behavior can change between days. The drift check found no evidence of it, but one rerun cannot rule it out.
- An AI assistant helped write the harness and live kit, and an AI coding agent ran the commands at my direction. Figures were recomputed from the raw files, and that check was not blind.
