# Run the evaluation

Two things can be run today: an offline demo and a live check of question Q1. No command runs a benchmark of several arms, scores its answers or writes its report. Run every command from the repository root.

## What has no current procedure

Commit `8267b0a9` removed the earlier harness with its `pharma-eval`, `pharma-bench` and `pharma-score` commands. The old steps are in `git show 9b10972f:docs/runbooks/run-eval.md`. Do not run them.

| Job | What exists today |
| --- | --- |
| Pilot and scored batch | Library code in `src/pharma_eval/` and no command. |
| Plan files and the run freeze | Nothing. `eval/plans/` was removed. |
| Extraction, scores and the report | Library code in `evaluation/`, `analysis.py` and `reporting.py`, and no command. |
| Re-running failed runs | `benchmark.py` has the rule in code. No command calls it on a live plan. |
| Scoring the live Q1 answer | It is scored by hand, with no written steps. |
| Creating the budget ledger | `pharma_eval.budget.initialize` creates it. No command calls that function. |

The design rules for a scored run are in [benchmark-design.md](../benchmark-design.md). The scoring rules are in [evaluation.md](../evaluation.md).

## Run the offline demo

The demo uses a simulated model. It needs no credentials and costs nothing. [local-dev.md](local-dev.md) sets up the Python environment.

1. Run one synthetic arm W question. The output folder must not exist yet.

   ```bash
   timeout 900 uv run pharma-candidate --output-dir <new folder> < /dev/null
   ```

2. To test a pause and a resume, run these three commands on a second new folder. The first pauses after one case, the second finishes and the third scores the stored results again.

   ```bash
   timeout 900 uv run pharma-candidate --output-dir <new folder> --section init < /dev/null
   timeout 900 uv run pharma-candidate --output-dir <same folder> --section resume < /dev/null
   timeout 900 uv run pharma-candidate --output-dir <same folder> --section replay < /dev/null
   ```

Each command exits 0.

## Run the live Q1 check

This check asks question Q1 once on one warehouse, as the MARKET_ACCESS role. It costs money. Each step on a warehouse needs its own release. Keep the real config files under `runs-local/`, which git ignores.

1. Freeze the four tables that Q1 reads, then check the copy. `data/` must exist.

   ```bash
   uv run python -m pharma_eval.q1_slice freeze --data data --out runs-local/q1-live/slice < /dev/null
   uv run python -m pharma_eval.q1_slice verify runs-local/q1-live/slice < /dev/null
   ```

2. Prepare the warehouse. On Azure Databricks, `scripts/live/stage_b_azure.py` has three steps. `reuse` checks the four tables in `pharma_demo`. `reader` creates a service principal that can read only those tables. `access` signs in as that reader and counts the rows. `reuse` and `access` also need the budget ledger.

   ```bash
   timeout 1500 uv run python scripts/live/stage_b_azure.py reuse --host <host> --warehouse-id <id> \
     --slice runs-local/q1-live/slice --operator-profile <profile> \
     --ledger <ledger file> --ledger-id <ledger id> < /dev/null

   timeout 1500 uv run python scripts/live/stage_b_azure.py reader --host <host> --warehouse-id <id> \
     --slice runs-local/q1-live/slice --operator-profile <profile> \
     --secret-file <new file outside any git work tree> < /dev/null

   timeout 1500 uv run python scripts/live/stage_b_azure.py access --host <host> --warehouse-id <id> \
     --slice runs-local/q1-live/slice --operator-profile <profile> \
     --secret-file <same file> \
     --ledger <ledger file> --ledger-id <ledger id> < /dev/null
   ```

   On Snowflake, the steps are in the header of [stage_b_snowflake.py](../../scripts/live/stage_b_snowflake.py). The Snowflake work is paused.

3. Write `runs-local/q1-live/gateway-route.json` by hand. It holds `workspace_host`, `model`, `served_revision`, `max_output_tokens` and `timeout_s`. `timeout_s` may be at most 300 on Databricks and 270 on Snowflake.

4. Copy [q1-live.example.json](../../eval/config/q1-live.example.json) to `runs-local/q1-live/live.json` and fill it in. `prices` must not be null. `reader_application_id` names the reader from step 2.

5. Set the reader's credentials in the shell. The command does not load `.env`. On Databricks, `PHARMA_DBX_MARKET_ACCESS_CLIENT_ID` and `PHARMA_DBX_MARKET_ACCESS_CLIENT_SECRET` hold the reader's id and secret. On Snowflake, set `PHARMA_SF_MARKET_ACCESS_USER` and `PHARMA_SF_MARKET_ACCESS_PRIVATE_KEY_PATH`.

6. Commit or remove every change in the working tree. Then run one warehouse.

   ```bash
   timeout 900 uv run pharma-candidate --live databricks \
     --live-config runs-local/q1-live/live.json \
     --output-dir runs-local/q1-live/store < /dev/null
   ```

| Exit code | Meaning |
| --- | --- |
| 0 | The model answered. The output names the record file and the trace id. |
| 1 | The attempt ended with another status. |
| 2 | The command refused to run, or stopped on an infrastructure failure. |
| 124 | The outer timeout ended the run. Record the failure and any charge. Keep the store as it is and do not retry. |

Each warehouse gets one attempt per `comparison_id`. A second run is refused.

To read the traces, run this command and open the `q1-live-comparison` experiment.

```bash
uv run mlflow ui --backend-store-uri sqlite:///runs-local/q1-live/store/tracking.db --port 5050
```

## Stop the bill

Run the [daily stop checklist](teardown.md#daily-stop-checklist) after the last live step.
