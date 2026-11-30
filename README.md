# Why Multi-Agent Systems Fail in Production: harness and live run

DigitalOcean Community article: link added on publication.

This repository holds the evidence for the article. It has two parts:

1. A scripted harness (`harness/`) that tests four multi-agent coordination failures, each with and without a fix. No model is called. Time is logical ticks, every run is seeded, and the output is identical on every run.
2. A live run (`live-run/`) that puts three DigitalOcean Managed Agents sandbox sessions and a real model on a ticket task, with and without five coordination controls.

## Scripted Results

200 seeded runs per setup, seeds 0 to 199. Full output is in `results/coordination-output.txt`.

| Failure | Measure | Naive | Fixed |
| --- | --- | --- | --- |
| Duplicate work | Extra work, % of ticket count | 98.7 | 0.0 |
| Overwrite | Findings lost, % of all written | 47.3 | 0.0 |
| Waiting forever | Stuck runs, % of runs | 18.0 | 0.0 |
| Talking in circles | Longest run, rounds | 26 | 8 |

## Live Run Results

25 episodes per setup, 6 tickets per episode, seeds 0 to 24, model `mistral-3-14B` on Serverless Inference at temperature 0.2. Source: `results/live-output.txt`.

| Measure | Single | Naive | Rules |
| --- | --- | --- | --- |
| Workers | 1 | 3 | 3 |
| Duplicate research runs | 0 | 287 | 0 |
| Duplicate replies landed | 0 | 297 | 0 |
| Correct verdicts, of 150 | 135 | 134 | 96 |
| Reseller tickets correct, of 81 | 81 | 81 | 60 |
| Log entries lost | 0 | 0 | 0 |
| Model calls per episode | 30.2 | 89.5 | 52.4 |
| Seconds per episode | 79.1 | 78.7 | 89.7 |

Follow-up after matching the structured prompt to the free-text prompt (rules setup only): 143 of 150 correct, 50.3 model calls per episode. A single-worker rerun to check for drift scored 139 of 150. These two results are not significantly different from the single worker's 135 of 150 (Fisher exact p of about 0.12 and 0.47 for 143 against 135 and 139). Read them as matched, not as a win. `METHODS.md` explains why the main run and the follow-up differ and what each one can and cannot show.

## What Is Here

| Path | Contents |
| --- | --- |
| `harness/coordination.py` | Scripted harness, standard library only |
| `live-run/` | Ticket service, worker, runner, analyzer, sandbox spec, `RUNBOOK.md` |
| `live-run/worker.py` | Worker as used in the follow-up and drift checks (matched prompt) |
| `live-run/worker_main_run.py` | Worker as used in the main run. Rebuilt from `worker.py` by reverting the one prompt change. Its SHA-256 matches the hash frozen before the main run |
| `results/` | Expectations written before each run, raw episode logs, analyzer output, terminal output, frozen hashes |
| `results/history/` | Aborted and smoke attempts, kept for the record |
| `diagnostics/` | Post-run analysis scripts and outputs, including the handoff-against-source export |

## Run the Scripted Harness

```bash
cd harness
python3 coordination.py | sed -n '1,9p'
```

Requires Python 3.10 or later. Standard library only.

## Verify the Frozen Main-Run Files

The hash file was written with the diagnostics folder as a sibling of the repository. Inside this repository it is `diagnostics/`, so rewrite that path when checking:

```bash
sed 's#\.\./diagnostics#diagnostics#' results/run1-sha256.txt | sha256sum -c
```

On macOS, use `shasum -a 256 -c` in place of `sha256sum -c`. Every line prints `OK`.

## Rerun the Live Run

Follow `live-run/RUNBOOK.md`. You need a DigitalOcean team with Harness Runtime and Serverless Inference, a small Droplet for the ticket service, and a model access key. Delete the sessions, saved configs, and Droplet afterwards, because sessions are billable.

## Not Published

The session list from the team account used for the run was removed because it names unrelated internal sessions. Model keys and API tokens were read from local files and are not in this repository. The Droplet, sessions, checkpoint, and saved configs from the run have been deleted.
