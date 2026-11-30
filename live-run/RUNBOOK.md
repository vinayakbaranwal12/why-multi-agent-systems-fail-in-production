# Live Run Runbook

This runs the coordination test on real Harness Runtime sessions and a real model. Nothing here has been run against a DigitalOcean account yet. The plumbing was tested locally with a stub model (`--local`), and stub output is not a result.

## What the run measures

One agent, a naive team of three, and a team of three with the rules, 25 episodes each. The seeds fix the ticket set, not what the model says, so the setups use the same 25 ticket sets but are not paired runs. Each episode is 6 support tickets. Each worker is a Harness Runtime sandbox session running `worker.py`, which calls Serverless Inference. A mock ticket service on a Droplet is the ground truth: every count comes from its own event log, not from what a model says it did.

| Setup | Workers | Service policy |
| --- | --- | --- |
| single | 1 | no controls |
| naive | 3 | no controls |
| rules | 3 | atomic claims (409), structured handoffs (422), versioned log writes (412), idempotent replies, cap of 90 model calls per episode (429) |

The live run covers duplicate work, overwriting, and handoff loss with a real model. It does not cover waiting forever or talking in circles. Those stay in the scripted test. The rules arm turns on five controls at once, so the run cannot say which control did the work. The article says so in "What This Test Did Not Show".

## Before you start

Write down what you expect, with the time, in `results/expectations.txt`. Do this before the first episode. The article reports whether each expectation held. Suggested items: whether the naive team duplicates research, whether it loses log entries, how often free-text handoffs drop the reseller caveat, and whether the single agent is more or less correct than the team.

Also write the scoring rules in that file, so nobody adjusts them after seeing numbers. They are already fixed in the code, and the file should say so:

- A verdict is correct when it equals the answer key: `refund` if the purchase channel is direct and the days since purchase are at most the refund window, otherwise `no_refund`. The service computes the key from the seed.
- A handoff keeps the caveat when the lowercased handoff text contains the word `reseller`. It is counted only for tickets bought through a reseller.
- A duplicate research run is an accepted research claim beyond the first for a ticket. In the rules arm, a claim released after a failed handoff, or expired after 180 seconds, can be claimed again, and that retry also counts as a duplicate, so read the rules column next to `claims released after a failure`. A duplicate reply is a landed reply beyond the first. A lost log entry is a replied ticket whose `T#` does not appear anywhere in the final log.
- A reply whose verdict is not `refund` or `no_refund` is not posted. It counts as an invalid action and the ticket goes back to the queue.
- Record the model ID, temperature (0.2), and `max_completion_tokens` (400) from `worker.py`, then freeze the kit and record the hashes in the same file:

```bash
shasum -a 256 live-run/mock_api.py live-run/worker.py live-run/run_live.py live-run/analyze.py live-run/sandbox.yaml >> results/expectations.txt
```

You need `doctl` authenticated to the Vinayak Test VMs team, a Harness Runtime balance large enough for the whole run, a Serverless Inference model access key, and a Droplet for the ticket service. Confirm the model ID in `sandbox.yaml` appears in the output of the models endpoint for your key. Change `MODEL` if it does not.

## 1. Start the ticket service

Adjust the host and key names to your setup. The service holds only mock data and is protected by a bearer token, but remove the Droplet when you finish.

```bash
export API_HOST="<droplet-ip>"
export API_TOKEN="$(openssl rand -hex 16)"
scp live-run/mock_api.py root@"$API_HOST":/root/mock_api.py
ssh root@"$API_HOST" "API_TOKEN=$API_TOKEN nohup python3 /root/mock_api.py --port 8080 > /root/api.log 2>&1 < /dev/null & echo \$! > /root/api.pid"
```

Open inbound port 8080 on the Droplet's firewall. The service uses plain HTTP, so the bearer token travels in cleartext and the port is open to anyone who finds it. That is acceptable for mock data, a fresh token, and a Droplet you destroy afterwards. Check the service from your laptop:

```bash
curl -s -X POST -H "Authorization: Bearer $API_TOKEN" -H "Content-Type: application/json" \
  -d '{"setup": "single", "seed": 0}' "http://$API_HOST:8080/episodes"
```

The response is `{"episode": "ep0001"}`. The service keeps episodes in memory, so you restart it before the real run (step 4) to keep the smoke episodes out of the data.

## 2. Create the worker sessions

Put the two secrets in files outside the repository, so they are not in your shell history or the YAML:

```bash
mkdir -p ~/.secrets
printf '%s' "$API_TOKEN" > ~/.secrets/coordination-api-token
printf '%s' "<your-model-access-key>" > ~/.secrets/coordination-model-key
```

`sandbox.yaml` holds a placeholder for each secret, and `--secret NAME=@path` overrides it. Preview the resolved manifest first. The dry run prints it with secret values redacted and creates nothing:

```bash
sed "s/^name: .*/name: worker-1/" live-run/sandbox.yaml > /tmp/worker-1.yaml
doctl harness-runtime create --spec /tmp/worker-1.yaml --dry-run \
  --secret API_TOKEN=@"$HOME/.secrets/coordination-api-token" \
  --secret MODEL_ACCESS_KEY=@"$HOME/.secrets/coordination-model-key"
```

Then create the sessions and upload the worker. `--resume-on-topoff` asks for an automatic resume after a low-balance pause. The CLI reference limits it to a session whose last run was unfinished, which a sandbox with no harness may not have, so also check your balance before starting with `doctl harness-runtime balance`:

```bash
for i in 1 2 3; do
  sed "s/^name: .*/name: worker-$i/" live-run/sandbox.yaml > "/tmp/worker-$i.yaml"
  doctl harness-runtime create --spec "/tmp/worker-$i.yaml" --resume-on-topoff \
    --secret API_TOKEN=@"$HOME/.secrets/coordination-api-token" \
    --secret MODEL_ACCESS_KEY=@"$HOME/.secrets/coordination-model-key"
  doctl harness-runtime upload "worker-$i" --local-file live-run/worker.py --workspace-path worker.py
done
doctl harness-runtime list
```

The secrets reach the sandbox as environment variables. The CLI reference says a config created from a manifest keeps its captured values server-side, so the API token and model key persist until you delete the saved configs in step 7. Save the `create` output for each session, because the article should report the real output.

## 3. Smoke test

Run one episode per setup before the full run, and read the output:

```bash
python3 live-run/run_live.py --api-url "http://$API_HOST:8080" --episodes 1 --out results/smoke.jsonl
python3 live-run/analyze.py results/smoke.jsonl
```

Look for: `invalid_action` counts (the model returned unusable JSON), episodes that did not finish, and any worker line that ends in an exception. Check the `inference_429` and `inference_errors` counts too, and confirm the sandboxes can reach the Droplet on port 8080, because the docs do not mention ports. Time one episode and multiply by 75 to plan the full run. If a worker fails, keep the error text. A failed run you fixed belongs in the article as real friction.

Delete `results/smoke.jsonl` so it is not mixed with the real data.

## 4. Restart the service, checkpoint, then run

Restart the ticket service so no smoke episode is in its memory. Copy any JSONL you want to keep first. The restart uses a pid file because `pkill -f mock_api.py` over `ssh` matches its own shell, whose command line contains the same text, and kills it before the new service starts:

```bash
ssh root@"$API_HOST" "kill \$(cat /root/api.pid)"
ssh root@"$API_HOST" "API_TOKEN=$API_TOKEN nohup python3 /root/mock_api.py --port 8080 > /root/api.log 2>&1 < /dev/null & echo \$! > /root/api.pid"
```

Confirm the service is back by rerunning the step 1 check. Any episode ID is fine, because the runner records only the episodes it creates:

```bash
curl -s -X POST -H "Authorization: Bearer $API_TOKEN" -H "Content-Type: application/json" \
  -d '{"setup": "single", "seed": 0}' "http://$API_HOST:8080/episodes"
```

Take a checkpoint of one worker before the full run. It gives you a console screenshot and supports the checkpoint row in the article.

```bash
doctl harness-runtime checkpoint create worker-1 --label before-live-run
doctl harness-runtime checkpoint list worker-1
```

Run all 75 episodes. The run takes hours and is driven from your laptop, so run it under `tmux`, or prefix the command with `caffeinate -i` on macOS, so a sleep does not look like a stall. A new `tmux` window may not carry your exported variables, so set them again inside it. The runner appends one JSON line per episode and skips any setup and seed already in the output file, so to resume after a stop, run the same command again:

```bash
export API_HOST="<droplet-ip>"
export API_TOKEN="$(cat ~/.secrets/coordination-api-token)"
python3 live-run/run_live.py --api-url "http://$API_HOST:8080" --episodes 25 --out results/live-episodes.jsonl
```

Do not change `mock_api.py`, `worker.py`, or the prompts after the first full episode. If you must change one, rerun every episode and say so in the article.

## 5. Summarize

```bash
python3 live-run/analyze.py results/live-episodes.jsonl | tee results/live-output.txt
```

Compute spend from the token totals and the listed price for your model on the [Serverless Inference pricing page](https://docs.digitalocean.com/products/inference/details/pricing/), with the date. Cross-check against the balance change in the console.

## 6. Screenshots

Take real console screenshots, cropped to the relevant area, with no keys or tokens visible. Upload each to DO Spaces and write alt text that states what it shows.

| File | Where | What it should show |
| --- | --- | --- |
| `why-multi-agent-sessions-tab.png` | Managed Agents, Harness Runtime, Sessions tab | `worker-1`, `worker-2`, and `worker-3` listed as ready, before the run |
| `why-multi-agent-sessions-running.png` | Same tab | The same sessions during a naive episode |
| `why-multi-agent-checkpoint.png` | The `worker-1` session, checkpoints | The `before-live-run` checkpoint |
| `why-multi-agent-insights.png` | `...` menu on a session, View insights | Session concurrency or lifecycle charts, only what appears |

The Insights menu path is the one in the [monitor sessions page](https://docs.digitalocean.com/products/managed-agents/agent-harness-runtime/how-to/monitor-sessions/). If the screen differs, take the screenshot from wherever the session charts appear. Signals analyzes conversations, and a session with no harness has none, so do not expect a Signals tab to show this run. If the Insights token chart is empty, say so in the article instead of leaving it out. The model calls go straight to Serverless Inference.

## 7. Clean up

```bash
for i in 1 2 3; do doctl harness-runtime remove "worker-$i"; done
doctl harness-runtime config list
```

Delete the three saved configs with `doctl harness-runtime config delete <config-id>`. Destroy the Droplet and its firewall rule, and revoke the model access key you created for the run.

## 8. Send back

Send the editor agent these files so the article can be updated: `results/expectations.txt`, `results/live-episodes.jsonl`, `results/live-output.txt`, the saved `create` outputs, the screenshots with their Spaces URLs, and any error text you hit. Do not edit the article by hand until the numbers are in.

## Known risks

- `doctl harness-runtime exec` has its own `--timeout`. With the default of 0, the server limit is 4 minutes for the buffered path and 15 minutes when streaming. `run_live.py` passes `--timeout` as the worker deadline plus 300 seconds and refuses a deadline above 600. The worker checks its deadline before every model call, and one call with retries can take up to about 280 seconds, so the margin covers the last call and a long episode ends as a worker deadline, not as a 504 that looks like an agent failure. The `--deadline` flag belongs to `worker.py`, after the `--`.
- Serverless Inference may return 429 under three parallel workers more often than under one. `worker.py` retries a call up to three times and reports every 429 and every failed call to the service. `analyze.py` prints both per setup, so report them next to the results, because rate limits fall unevenly on the setups and can make the teams look worse for reasons unrelated to coordination.
- A model that does not return clean JSON produces `invalid_action` counts. They count as wasted calls, which is the point of measuring a live model.
- The mock service keeps state in memory. Restarting it clears all episodes, so copy the JSONL before you restart.
- In the rules arm, a worker that sees every open stage already claimed waits 3 seconds and polls again without a model call. The naive arm cannot see claims, so its workers pick work that others already hold, which shows up as duplicate research. The rules arm caps spend at 90 model calls per episode, and every worker stops after 40 actions.
