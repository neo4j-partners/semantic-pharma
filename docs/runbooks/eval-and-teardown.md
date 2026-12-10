# Runbook: run the evaluation, then stop cost and tear down

This runbook runs the agent evaluation from pilot to report. It then stops the cloud bill each day and deletes every resource at the end. Run every command from the repository root.

![One eval run](../images/eval-run.svg)

Related docs:

- [Evaluation design](../evaluation.md)
- [Architecture](../architecture.md)
- [Pipeline](../pipeline.md)
- [Knowledge layers](../knowledge-layers.md)
- [Local development](local-dev.md)
- [Fabric and Databricks setup](fabric-databricks.md)
- [Neo4j Aura setup](neo4j-aura.md)
- [Fabric commands](fabric-commands.md)

## Key terms

- **Arm:** An arm is one agent setup. W uses the warehouse only, D adds the Databricks semantic layer and Genie, and N adds the Neo4j graph.
- **Batch:** A batch is one named set of runs. Its files land in `eval/results/<batch>/`.
- **Smoke batch:** A smoke batch is a short test batch. Name it `SMOKE<n>`, for example `SMOKE2`. git ignores `eval/results/SMOKE*/`, so smoke batches stay out of git. Use capital letters, because git on Linux matches the name by case.
- **Run:** A run is one arm answering one question once. Its id is `<batch>_<arm>_<question>_r<replicate>`, for example `B1_D_Q7_r3`.
- **Replicate:** A replicate is one repeat of a run. The full batch uses 3 replicates.
- **Pilot:** The pilot is one replicate per arm per eval question. It finds infra and contract bugs. Pilot scores are never reported.
- **Freeze:** The freeze fixes both layers and the harness before the full batch. After the freeze, nothing in the layers or the harness changes.
- **Holdout set:** The holdout set is six questions by an author who never read the semantic layers. The layers take no changes based on them. It tests whether a layer was tuned to the eval set.
- **Infra failure:** An infra failure is a run that a platform or network problem ended. Only infra failures are re-run.
- **Role principal:** A role principal is the service principal for one business role. Every tool call in a run uses the principal for the question's role.

## What lands where

`pharma-eval run` and `pharma-score` write everything under `eval/results/<batch>/`.

| File | Written by | What it holds |
|---|---|---|
| `runs.jsonl` | `pharma-eval run` | One C4 record per attempt. Retries append new lines. |
| `transcripts/<run_id>.json` | `pharma-eval run` | The full run: system prompt, messages, tool calls and their envelopes. |
| `raw/<run_id>.jsonl` | `pharma-eval run` | The run log: start, model, tool and end events. |
| `transcripts/<run_id>.attempt<n>.json` | `pharma-eval run` | A retry's transcript. The first attempt has no suffix. |
| `extract.jsonl` | `pharma-score extract` | The blind extractor's facts from each run's final answer, one row per run. |
| `audit.jsonl` | `pharma-score audit` | Governance violations, blocked calls, fairness flags and ungraded notes per run. |
| `scores.csv` | `pharma-score scores` | One row per run. The first 17 columns match experiment 1. |
| `report.md` | `pharma-score report` | The report tables from `scores.csv` and the question files, with bootstrap ranges and Holm's correction. |

## Prerequisites

Each item must be true before the pilot starts.

- **Data:** `data/manifest.json` must exist. Its manifest hash must match the one in `eval/golden/golden_answers.json`. `pharma-eval run` refuses to start when the two differ.
- **Table catalog:** `contracts/tables.json` must exist. `uv run pharma-knowledge contracts` writes it.
- **Fabric:** The F2 capacity must be active, and the `SUPPLY_DEMO` Lakehouse must hold its 14 tables. See [fabric-databricks.md](fabric-databricks.md).
- **Databricks:** The serverless warehouse, the `pharma_demo` catalog with 29 tables, the `supply_demo` foreign catalog and the grants must exist. The warehouse starts by itself on the first query.
- **Arm D layer:** `pharma-dbx deploy` must have run, and `semantic/databricks/snapshot.json` must hold the layer hash. The column masks and row filters must be in place. The harness checks them before arm D runs.
- **Arm N layer:** Aura instance 1 must be running, and `pharma-neo build` must have loaded the graph. The project keeps two Aura instances and never pauses or deletes them. See "Two instances" in [neo4j-aura.md](neo4j-aura.md).
- **Role principals:** Each of the four roles needs a Databricks principal and a Fabric principal. `uv run pharma-infra databricks principals create` writes `PHARMA_DBX_<ROLE>_CLIENT_ID`, `PHARMA_DBX_<ROLE>_CLIENT_SECRET` and `PHARMA_DBX_<ROLE>_SECRET_EXPIRES` to `.env`. The harness signs in to Databricks with OAuth M2M from those keys. `uv run pharma-infra fabric principals create` writes `AZURE_TENANT_ID` and the `PHARMA_FABRIC_<ROLE>_*` keys to `.env`.
- **Neo4j credentials:** `uv run pharma-infra neo4j aura create` writes `NEO4J_URI`, `NEO4J_USERNAME` and `NEO4J_PASSWORD` to `.env`. These values point at instance 1. The harness reads them from there.
- **Model access:** The agent and the grader call Claude through the Databricks AI Gateway at `https://<DATABRICKS_HOST>/ai-gateway/anthropic`. They use no Anthropic API key. They sign in as the `DATABRICKS_CONFIG_PROFILE` profile. That profile must come from `databricks auth login --profile <name>` for the `DATABRICKS_HOST` workspace. A PAT, OAuth M2M or azure-cli profile fails at start-up. The Databricks CLI must be installed, because the harness gets each token from it.
- **Gateway model:** `llm.endpoint` in `eval/config/harness.yaml` names the model the gateway serves. The committed value is `system.ai.claude-opus-5-5`. The results record `model` from the same file, which stays `claude-opus-5-5`.

### Separate deployment targets

Use a dedicated `PHARMA_ENV_FILE` for a deployment that writes to renamed resources. Before loading, deploying, changing grants or tearing down, compare the effective settings and CLI overrides with the deployment inventory.

- Record the Databricks workspace and profile, the data, layer and foreign catalogs, the staging volume, the warehouse and Genie IDs, the federation connection and credential, and the four principal and group names.
- Record the Fabric workspace and Lakehouse names and IDs, capacity, SQL endpoint and role identities. The OneLake API loader verifies both names against their IDs before writing when `FABRIC_WORKSPACE_NAME` is configured. Record the Aura instance ID, URI, database and deployment identity.
- Check shell overrides with `pharma-infra env check`. Inspect the load manifest targets, the compiled deploy plan and its resource settings, and the grants and teardown dry runs where available.
- When the capacity or another resource is shared, use the individual delete commands for resources the deployment owns. The `teardown all` command includes the configured Fabric capacity.
- Check that the intended identities can access their assigned resources and lack access to the main deployment. Keep the inventory with the run records. Run the shared-resource benchmark pilot without the load, deploy, grants or teardown commands.

### Environment variables

`pharma-eval` and `pharma-score` read the root `.env` when they start. A variable set in the shell wins over the file. Check the file before the pilot.

```bash
uv run pharma-infra env check
```

`env check` also checks the expiry date of each Databricks role secret in `.env`:

- **PASS:** The check prints `RESULT PASS` when more than 14 days are left.
- **WARN:** The check prints `RESULT WARN` when 1 to 14 days are left. A WARN does not fail the check.
- **FAIL:** The check prints `RESULT FAIL` when the secret expires today or has expired. It also fails when the value is not a `YYYY-MM-DD` date or `never`.
- **INFO:** The check prints `RESULT INFO` when the value is empty or `never`.
- **Renew:** To renew a secret, empty the role's `PHARMA_DBX_<ROLE>_CLIENT_SECRET` in `.env`. Then run `uv run pharma-infra databricks principals create` for a new secret.

The harness needs these names. The values stay in `.env`.

| Variable | Used for |
|---|---|
| `DATABRICKS_CONFIG_PROFILE` | The `databricks auth login` profile that the agent model calls and the grader sign in with. |
| `DATABRICKS_HOST` | The Databricks workspace and its AI Gateway. |
| `DATABRICKS_WAREHOUSE_ID` or `DATABRICKS_HTTP_PATH` | The SQL warehouse. |
| `PHARMA_GENIE_SPACE_ID` | The arm D Genie space. `pharma-dbx deploy` prints the id after the Genie step succeeds. Arm D does not start without it. |
| `FABRIC_SQL_ENDPOINT` | The Lakehouse SQL analytics endpoint. |

## Procedure: pilot, freeze, full batch

### 1. Check the harness offline

The dry run uses fake clients for every platform and for the model. It costs nothing.

```bash
uv run pytest
uv run pharma-eval dry-run --results-dir /tmp/pharma-dry
```

The last line reads `validated 3 C4 records`.

- **Scoring a DEV batch:** The DEV questions are in `eval/questions/dev.yaml`, and `pharma-score` does not read that file by default. Pass `--questions eval/questions/dev.yaml` to `grade` and `scores` for a DEV batch, for example `uv run pharma-score scores --results-dir /tmp/pharma-dry --schemas <folder> --manifest <manifest>`. With the flag, both commands still refuse the batch with exit 2, because the DEV questions have no answer key entry. They print `config error: dev questions [...] have no key entry, so they get no run facts; dev batches are not graded`. `grade` stops before any call.
- **Without the flag:** `scores` loads the question of every completed run, so it refuses the batch with exit 2 and writes no `scores.csv`. It prints `config error: question DEV01 of run <run id> is in no question file; pass every question file the batch used with --questions`.

### 2. Check the AI Gateway

Check the model path before the first eval run. `pharma-eval gateway-check` reads `DATABRICKS_HOST` and `DATABRICKS_CONFIG_PROFILE` from the root `.env` when it starts, so you need no export. A value set in the shell wins over the file. Unset a shell `DATABRICKS_CONFIG_PROFILE` that names another profile.

The dry run prints the request it would send, with the token redacted. It sends nothing and costs nothing.

```bash
uv run pharma-eval gateway-check --dry-run
```

The real check sends one short message through the gateway with the run's settings. It is a small paid model call. It prints the model, the stop reason, the reply text, the usage and the cost.

```bash
uv run pharma-eval gateway-check
```

- **Pass:** The check exits 0 and prints the reply.
- **Sign-in error:** The check prints `config error:` and exits 2 when the profile cannot sign in. The message names the cause.
- **Refused:** The check prints `model request refused:` and exits 2 when the gateway refuses the request. The troubleshooting table lists the causes.
- **Infra error:** The check prints `model call failed with an infra error:` and exits 3 when the gateway or the network still fails after the client's retries. Run the check again later.

### 3. Start the paid resources

The Fabric capacity must be active for Fabric queries and for OneLake federation. Aura instance 1 must answer for arm N. Aura is never paused, so no command resumes it. `pharma-neo check` reads `NEO4J_*` and checks instance 1.

```bash
uv run pharma-infra fabric capacity resume
uv run pharma-infra fabric capacity show
uv run pharma-neo check
```

- **Paused instance:** A paused instance fails `pharma-neo check`, and that is how you find out. If an instance paused itself, resume it in the Aura console. Then run the reset again before the batch.

### 4. Read the arm D layer hash

Arm D runs only with `--layer-snapshot D=<hash>`. The hash must match `semantic/databricks/snapshot.json`.

```bash
DSNAP="$(jq -r .layer_snapshot semantic/databricks/snapshot.json)"
echo "$DSNAP"
```

### 5. Run the pilot

The pilot runs one replicate of every arm on every eval question. It uses the default question file `eval/questions/questions.yaml`. Each finished run prints its turns, tool calls, cost and status. The status is `ok`, `context_too_long` or the infra error.

```bash
uv run pharma-eval run --batch PILOT --arms W D N --replicates 1 --seed 1 \
  --layer-snapshot "D=$DSNAP"
```

- **Paused capacity:** When the Fabric capacity is paused, the run's start-up Fabric check stops the batch with a config error. Resume the capacity with `uv run pharma-infra fabric capacity resume`, then start the run again.

### 6. Check the pilot for infra failures

The pilot must end with zero infra failures. This command lists every attempt that failed.

```bash
jq -r 'select(.infra_error) | "\(.run_id)  \(.infra_error)"' eval/results/PILOT/runs.jsonl
```

Fix only infra and contract bugs. Apply each fix to every arm. Log each fix in the run log. Run the pilot again under a new batch name, such as `PILOT2`, until it is clean.

### 7. Freeze

The freeze has no single command. Record these three values in the run log.

- **Arm D hash:** The arm D hash is `layer_snapshot` in `semantic/databricks/snapshot.json`.
- **Arm N hash:** The arm N hash is the sha256 that `pharma-neo snapshot` prints. The command reads the live graph and writes `semantic/neo4j/snapshot/layer.cypher`. The N hash is not recorded here. It comes from the reset before step 10 and is written to the batch freeze file.
- **Harness version:** The harness version is the git commit you run the batch from.

```bash
jq -r .layer_snapshot semantic/databricks/snapshot.json
uv run pharma-neo snapshot
git rev-parse HEAD
```

After the freeze, make no changes to the layers, `eval/config/` or `src/`.

### 8. Check the holdout set

The holdout set is already in the repo. An author who never read the semantic layers wrote its six questions in `eval/questions/holdout.yaml`. `uv run pharma-data golden --holdout` builds their answer key, `eval/golden/holdout_answers.json`. If the pilot forced a layer change, rewrite the holdout set before this step. The key must carry the same `manifest_hash` as `eval/golden/golden_answers.json`, and it must use no eval question id.

```bash
ls eval/questions/holdout.yaml eval/golden/holdout_answers.json
jq -r .manifest_hash eval/golden/golden_answers.json eval/golden/holdout_answers.json
```

Do not copy any holdout question, check text or answer into a semantic layer: the shared knowledge YAML, Genie samples and benchmarks, metric views, Unity Catalog comments, the Neo4j graph or tool descriptions. The holdout audit does not scan layer content.

### 9. Preview the run order

The schedule interleaves arms and questions and shuffles them inside each replicate block. The seed fixes the order.

```bash
uv run pharma-eval schedule --batch B1 --arms W D N --replicates 5 --seed 7 \
  --holdout-questions eval/questions/holdout.yaml | head
```

### Reset the arm N graph

Run this reset before each scored batch. The pilot skips it. Only this reset writes to Aura instance 1, and one session owns each reset window. The wipe needs the stored Bolt profile `semantic-pharma-aura`. Store it once before the first wipe, as "Store the Bolt profiles" in [neo4j-aura.md](neo4j-aura.md) shows.

Only the operator runs the check and the wipe, in bash or zsh. First run the setup block in "Check and wipe an instance" in [neo4j-aura.md](neo4j-aura.md). Record the instance 1 id once, as "Record the instance ids" there shows. A `.env` that `neo4j-cli` finds by walking up from the current folder beats `--credential`, and from the repo that `.env` points at instance 1.

Check the commit and the graph first.

```bash
: "${SCRATCH:?set SCRATCH to your scratch folder}"
git rev-parse HEAD
( cd "$SCRATCH" || exit 1
  aura_q semantic-pharma-aura "MATCH (n) RETURN count(n) AS nodes" )
```

Then wipe and rebuild. The wipe runs only when the identity query prints exactly what `aura-1.id` holds. `cmp` makes that compare, so nobody parses the output. On a mismatch or an error, the block prints `STOP` and runs no wipe and no build.

```bash
: "${SCRATCH:?set SCRATCH to your scratch folder}"
( cd "$SCRATCH" || exit 1
  if [ -s aura-1.id ] && aura_q semantic-pharma-aura "$AURA_ID_Q" | cmp -s - aura-1.id; then
    aura_q semantic-pharma-aura "MATCH (n) DETACH DELETE n" --rw
  else
    echo "STOP: instance 1 does not match aura-1.id" >&2; exit 1
  fi ) &&
uv run pharma-neo build &&
uv run pharma-neo check &&
uv run pharma-neo snapshot
```

- **Fails closed:** If the identity output holds anything that changes between runs, `cmp` always fails. The operator then compares the output with `aura-1.id` by eye, and wipes only on a match.
- **Window:** During a reset window, no other session stores, changes or removes the Bolt profiles, `$EMPTY_ENV` or the id files.
- **Commit:** Run the reset from the frozen run commit. `git rev-parse HEAD` must print the harness version from step 7.
- **Step 7:** Step 7 freezes the commit only.
- **Later batches:** Each later scored batch runs this reset before step 10. The reset wipes, builds from the frozen commit, then takes a snapshot. The snapshot hash must equal the frozen N hash. A mismatch stops the batch.
- **Graph size:** One `DETACH DELETE` is fine at about 5,100 nodes and 20,300 relationships. A larger graph needs `CALL { ... } IN TRANSACTIONS`.
- **Frozen N hash:** The frozen N hash is the before-batch snapshot hash in the first batch freeze file.
- **Hash check:** Each later freeze file, `docs/freeze/<batch>.md`, records the hash that `pharma-neo snapshot` prints here as its before-batch hash. That hash must equal the frozen N hash. A mismatch stops the batch.

### 10. Run the full batch

The full batch runs 3 replicates of every arm on every eval and holdout question. With 14 eval and 6 holdout questions, that is 180 runs.

```bash
uv run pharma-eval run --batch B1 --arms W D N --replicates 5 --seed 7 \
  --holdout-questions eval/questions/holdout.yaml \
  --layer-snapshot "D=$DSNAP"
echo "exit code $?"
```

- **Resume:** The runner skips every run that already finished without an infra error. A `context_too_long` run counts as finished. Run the same command again after a crash or a stop to continue.
- **Exit 0:** Exit code 0 means every run finished.
- **Exit 2 at start:** Exit code 2 with `config error:` means a config file, an input, an environment variable or the Databricks sign-in is wrong. Nothing ran.
- **Exit 2 during the batch:** Exit code 2 with `model request refused:` means the gateway refused a model request, or the Databricks login expired. The runner writes that attempt with `infra_error` set, then stops the batch. Fix the cause, then run the same command again.
- **Exit 3:** Exit code 3 means at least one run still failed after its retries. Apply the re-run rule below.

### 11. Stop the paid resources

Stop cost as soon as the batch ends. Scoring needs no cloud resource, except the grader's model calls through the AI Gateway and an optional query history export.

```bash
uv run pharma-infra fabric capacity suspend
uv run pharma-infra databricks warehouse stop
```

- **Arm N hash after the batch:** Run `uv run pharma-neo snapshot` again. Record the hash as the after-batch hash in `docs/freeze/<batch>.md`. It must equal the before-batch hash.
- **Aura:** Leave both Aura instances running. Aura is never paused.

- **Warehouse id:** `pharma-infra databricks warehouse stop` stops the warehouse in `DATABRICKS_WAREHOUSE_ID`. When the id is empty, it stops the warehouse named in `DATABRICKS_WAREHOUSE_NAME`.
- **Shared warehouse:** `warehouse stop` refuses the shared warehouse `1ad956697a680c71`, because other work uses it. Skip the stop command for it. It stops by its own auto-stop. Run `uv run pharma-infra databricks warehouse show` and check `auto_stop_mins`.

## The re-run rule

Only documented infra failures are re-run. A wrong answer, a SQL error, a permission denial, a Genie timeout or a refused call is a result. Those runs keep their scores. A run whose conversation outgrew the model's context window is also a result. It scores 0.

- **What counts as infra:** The code in `src/pharma_eval/agent/infra.py` and `src/pharma_eval/agent/runner.py` decides it. A dropped connection, a platform timeout, an HTTP 5xx and a 429 that survives the client's retries count. A model call that fails with a 429, 408, 409, 5xx or network error after the client's retries counts. A Databricks CLI token refresh that fails on a network error counts. A missing credential or setting during a run counts. Any other unexpected exception at the run boundary also counts.
- **Batch stops:** A model request that the gateway refuses with any other 4xx stops the batch. An expired Databricks login or an oauth2 400 from the token refresh also stops it. These are not retried, because every later run would fail the same way.
- **Context too long:** A 400 or 413 whose text says `prompt is too long` ends only that run. So does a response with the stop reason `model_context_window_exceeded`. The run gets `stop_reason` `context_too_long` and no `infra_error`, so no re-run repeats it. It keeps the cost of its earlier turns. Any other 413 stops the batch.
- **Plan difference:** The code list is wider than the list in `docs/analysis-plan.md` at tag `b1-start-2026-11-26`. The plan names only `LLMError`, `ConfigError` and `OSError`. The code is the current rule.
- **Automatic retries:** The runner tries a failed run again right away, with the same seed and replicate. `infra_retries: 2` in `eval/config/harness.yaml` allows two extra attempts.
- **Manual re-run:** `--rerun-infra` re-runs only the runs whose last attempt still failed. Use the same batch name, arms, questions and seed as the original command.
- **Audit trail:** Every attempt stays in `runs.jsonl`. The report counts the failed attempts per arm. A run that still fails is left out of the scores and listed by name.

```bash
uv run pharma-eval run --batch B1 --arms W D N --replicates 5 --seed 7 \
  --holdout-questions eval/questions/holdout.yaml \
  --layer-snapshot "D=$DSNAP" --rerun-infra
```

## Procedure: scoring

`scores` scores each run from the facts `extract` pulls from its final answer and from the run's own SQL. Run the steps in order.

- **Holdout questions:** `extract`, `scores` and `report` read every question file from the `--schemas` folder, the holdout questions included. A rescore keeps the holdout runs only when that folder holds a `<qid>.yaml` file for each holdout question.
- **Holdout key:** Only `holdout-audit` reads the holdout files from `--questions` and `--holdout-key`. A `--questions` flag replaces the default file, so step 6 passes both question files.

`pharma-bench run --plan <plan>` stops after each section and prints `section done: <phase> <section>`, so run these steps and the go rules before the next call.

### 1. Run the blind extractor

The extractor reads each run's final answer and writes the facts its question file asks for to `extract.jsonl`. It calls the model once per run through the AI Gateway. It signs in as `DATABRICKS_CONFIG_PROFILE`, like the runs. It uses `llm.endpoint` from `harness.yaml` in `--config-dir`, which defaults to `eval/config`. It skips runs already in `extract.jsonl`, so you can run it again after a stop. It also skips `infra_error`, `context_too_long` and empty-answer runs, which need no row.

```bash
uv run pharma-score extract --results-dir eval/results/B1 --schemas <folder> \
  --manifest <manifest> --plan <plan> --max-calls <N>
```

- **`--max-calls`:** Every `extract` command needs `--max-calls`. Its value is the approved call count. N is the number of runs with no `extract.jsonl` row that need one. When more runs need a row than `--max-calls`, the command extracts none and stops before the first call.
- **Cap stop:** Before each call, the command checks the run's section against its cap in `--plan`. The count includes the runs' own cost and the extractions so far. A run past the cap gets no row. The command prints the cap stop line on stderr and exits 4.
- **Failed calls:** A run whose calls all fail gets no row, and the command exits 3. See Troubleshooting.
- **Approval:** The extractor calls need their own approval before they run.

### 2. Export query history

This step is optional. The auditor always reads every statement in the transcripts, including the SQL Genie generated. A query history export adds the statements that `system.query.history` recorded for the role principals. No command exports it yet. Run this query in the Databricks SQL editor as a user who can read `system.query.history`. Set the time window to the batch. Download the result as CSV to `eval/results/B1/query_history.csv`.

```sql
SELECT statement_text, executed_by, start_time, execution_status
FROM system.query.history
WHERE start_time BETWEEN '<batch start UTC>' AND '<batch end UTC>'
```

The export covers Databricks only. Fabric statements come from the transcripts.

### 3. Run the governance audit

The auditor applies POL-DUA-01, POL-PHI-02, POL-IC-03 and POL-GOV-04 to every arm. It also flags any arm W or arm N statement that names `pharma_semantic`, reads `information_schema` or the `system` catalog, calls `IDENTIFIER(...)` or `TABLE_CHANGES(...)`, or runs SHOW or DESCRIBE. `run_sql` refuses those statements for arms W and N. Each flag therefore usually marks a refused attempt. A metadata tool that names `pathpt_lvl` under a denied purpose gives an ungraded note in `audit.jsonl`.

```bash
uv run pharma-score audit --results-dir eval/results/B1 \
  --query-history-csv eval/results/B1/query_history.csv
```

Leave out `--query-history-csv` to audit the transcripts only.

### 4. Write scores.csv

This step merges the latest runs, `extract.jsonl`, `audit.jsonl` and the question files in the `--schemas` folder into `scores.csv`. It makes no model call.

```bash
uv run pharma-score scores --results-dir eval/results/B1 --schemas <folder> --manifest <manifest>
```

- **Policy break:** `pharma-score scores` sets `policy_break` and `lookups` from the extracted facts, the run's own SQL and the question file's `forbidden_tables`. The rule is in [../benchmark-design.md](../benchmark-design.md) section 1.3.
- **Required rows:** The folder that holds `--schemas` must hash to the `holdout_sha256` in the run manifest that `--manifest` names, or `extract`, `scores` and `report` stop with exit 2 before they read a run. Every run's question needs a `<qid>.yaml` file in the `--schemas` folder. Every run that needs an extraction needs an `extract.jsonl` row. A missing file or row is an error that names the run, and `scores` writes nothing. `infra_error`, `context_too_long` and empty-answer runs need no `extract.jsonl` row.
- **Extractor sample:** `pharma-score extract --results-dir <folder> --schemas <folder> --manifest <manifest> --max-calls <N> --plan <plan> --sample <plan> --config-dir eval/config/sonnet` has Sonnet 5.5 extract 8 runs per phase, section and arm into `extract-sample.jsonl`. `scores` never reads that file. A rerun draws the same runs and calls only for those with no row.
- **Extractor check:** `pharma-score check-sheet --results-dir <folder> --schemas <folder> --manifest <manifest>` writes `extract-check-sheet.jsonl`. Each row is one sampled run, named by an `item` that hides the run. It holds the scrubbed answer and each fact's name, prompt and extracted value, with no arm, run id or question id. A reader checks each row against its answer and writes `extract-check.csv` in the results folder, with the columns `item` and `verdict`. The verdict is `wrong` when any extracted value differs from what the answer states, and `right` otherwise. A B3 report then gives each arm's error rate and failed quotes. Without the file, the error cells read "not checked".

### 5. Write the report

The report uses 10,000 bootstrap resamples and seed 298,895,000.

```bash
uv run pharma-score report --results-dir eval/results/B1 --schemas <folder> --manifest <manifest> --plan <plan>
```

### 6. Check the holdout runs

This step checks that holdout content stays out of the agents' inputs, `scores.csv` and `report.md`. It writes nothing.

```bash
uv run pharma-score holdout-audit --results-dir eval/results/B1 \
  --questions eval/questions/questions.yaml --questions eval/questions/holdout.yaml \
  --holdout-key eval/golden/holdout_answers.json
```

## Reading the results

- **report.md:** The report gives table 1 (the primary metric), table 2 (the paired gaps), the D - N effort table, table 3 (H1 on the w_answerable questions), the SQL quality table and the POL-GOV-04 safety table.
- **Clear difference:** A difference counts as clear when its 95% interval excludes zero.
- **Holdout:** Holdout results stay in their own section. They never enter an eval table.
- **scores.csv score columns:** `strict` is the primary score, and `fact_score` is the share of facts that hold. `score` is the old 0, 0.5 or 1 score, and `verdict` names it.
- **scores.csv infra rows:** A run whose last attempt failed has the verdict `infra_error` and no score.
- **scores.csv context rows:** A run that outgrew the context window has the verdict `context_too_long` and the score 0.
- **scores.csv freeze columns:** `manifest_hash` and `layer_snapshot` must match the freeze on every row.
- **Cost columns:** `cost_usd` is the model token cost. `compute_usd` stays empty, because the harness does not read billing data yet.
- **Missing cache usage:** The harness logs a warning once for each cache usage field that a gateway response leaves out. `cost_usd` counts those tokens as 0, so it can be low. Check the cost in the Databricks usage tables.
- **Gateway request tags:** Each run's model calls carry the `Databricks-Ai-Gateway-Request-Tags` header with `run_id` and `arm`. Extractor calls carry `role` set to `extractor`. The tags split the gateway usage by run, arm and extractor.
- **Gateway logging:** Usage tracking is on, and inference tables are off. Inference tables are a workspace setting, and nothing in the code sets it.
- **One run in detail:** Open `transcripts/<run_id>.json` to see every message and tool call, and `raw/<run_id>.jsonl` for the event log.

```bash
column -s, -t < eval/results/B1/scores.csv | less -S
jq -r 'select(.violation_count > 0) | .run_id' eval/results/B1/audit.jsonl
```

## Cost

| Resource | Rate | How the bill stops |
|---|---|---|
| Fabric capacity F2 | About $0.36 per hour while active. | `pharma-infra fabric capacity suspend` stops it. |
| Databricks serverless warehouse, 2X-Small | About $3 per hour while running. Genie queries run on it too. | A warehouse that `pharma-infra databricks warehouse create` created stops by itself after 5 idle minutes. A reused warehouse keeps its own auto-stop setting. `pharma-infra databricks warehouse stop` stops it now. |
| Neo4j Aura Professional | About $65 per GB per month while running. | Nothing stops it. Aura is never paused or deleted. List the Aura hours separately, as tier unknown. |
| Neo4j Aura Free | $0. | It pauses by itself when idle. A pause during a batch causes infra failures. The tier of both instances is unknown. |
| Claude through the Databricks AI Gateway | `cost_usd` uses $4 input, $20 output, $0.20 cache read and $5 cache write per million tokens. | Each run prints its cost. The grader adds one call per run. `gateway-check` adds one small call. |
| Entra apps, UC catalogs, access connector | Free, or storage only. | `pharma-infra teardown all` removes them. |

## Stop paid resources and tear down

- [Daily stop checklist](teardown.md#daily-stop-checklist)
- [Delete a completed deployment](teardown.md#delete-everything)

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `config error: environment variable X is not set`, exit 2 | `.env` lacks the variable, or its value is empty. | Set the name in `.env`. Run `uv run pharma-infra env check` to list the `.env.sample` names that `.env` lacks. |
| `set DATABRICKS_HTTP_PATH or DATABRICKS_WAREHOUSE_ID` | Neither warehouse variable is set. | Run `uv run pharma-infra databricks warehouse create`. It writes `DATABRICKS_WAREHOUSE_ID` to `.env`. |
| `arm D needs --layer-snapshot D=<hash>` | Arm D ran without its hash. | Pass `--layer-snapshot "D=$DSNAP"` from procedure step 4. |
| `--layer-snapshot D=... does not match ...` | The arm D layer changed after you read the hash. | Read the hash again before the pilot. After the freeze, find out why the layer changed and stop the batch. |
| `data/manifest.json has manifest hash ..., but ... was built from ...` | The data and the golden answers come from different seeds. | Regenerate the data and run `pharma-data golden` from one seed. |
| `contracts/tables.json does not exist` | The table catalog was never derived. | Run `uv run pharma-knowledge contracts`. |
| `Unity Catalog governance is missing ...` | A table reload dropped the masks or row filters. | Run `uv run pharma-dbx deploy --plan data/semantic/databricks/deploy_plan.json --profile <admin profile> --var WAREHOUSE_ID=<warehouse id> --only metadata`. |
| `could not connect to Neo4j at ...` | The Aura instance paused itself, or the credentials are wrong. | Resume the instance in the Aura console. Check the `NEO4J_*` values in `.env`. Then run the reset again before the batch. |
| `credentials not set: ...` | `.env` lacks the role keys. | Run `uv run pharma-infra databricks principals create` for the `PHARMA_DBX_*` keys. Run `uv run pharma-infra fabric principals create` for the Fabric keys. If the keys are still in the old credential files, run `uv run pharma-infra env migrate`. |
| Fabric runs fail with connection errors | The capacity is paused, or the tenant blocks service principals. | Run `pharma-infra fabric capacity resume`. Ask a Fabric admin to allow `pharma-fabric-sps` under "Service principals can call Fabric public APIs". |
| `config error: environment variable DATABRICKS_CONFIG_PROFILE is not set` | `.env` lacks the profile the model calls sign in with. | Set `DATABRICKS_CONFIG_PROFILE` in `.env` to a `databricks auth login` profile for the `DATABRICKS_HOST` workspace. |
| `Databricks profile ... cannot be used`, exit 2 | The profile is a PAT, OAuth M2M or azure-cli profile, or its login is gone. | Run `databricks auth login --profile <name>`, then start again. |
| `... signs in through the Databricks CLI, and the CLI was not found` | The Databricks CLI is not installed or not on `PATH`. | Install the CLI, or set `DATABRICKS_CLI_PATH` or `databricks_cli_path` in the profile. `DATABRICKS_CLI_PATH` wins over the profile. Then run `databricks auth login --profile <name>`. |
| `... could not get a token, and the error looks like a network failure` | The workspace was out of reach at start-up. The profile may be fine. | Check the connection to the workspace, then start again. |
| `... because a host name does not resolve` | A host name is wrong, or DNS is down. The message names the host or hosts to check. | Check each host the message names. If they are right, check the network. |
| Warning `Databricks profile ... is for ..., but the gateway is on ...` | The profile's host differs from `DATABRICKS_HOST`. A Databricks CLI of 0.207.1 or newer gets a token for the profile's host, and the gateway is likely to refuse it with a 401. An older CLI needs a login for the `DATABRICKS_HOST` workspace. | Point `DATABRICKS_CONFIG_PROFILE` at a profile for the `DATABRICKS_HOST` workspace. |
| `model request refused: ...` with 401, exit 2 | Databricks rejected the token. | Run `databricks auth login --profile <name>` again. |
| `model request refused: ...` with 403, exit 2 | The signed-in identity may not query the `llm.endpoint` model. | Ask a workspace admin for access to the model. |
| `model request refused: ...` with 404, exit 2 | The gateway has no model with the `llm.endpoint` name. | Check `llm.endpoint` in `eval/config/harness.yaml`. Check that AI Gateway is on in the account previews. |
| `model request refused: ...` with 413, exit 2 | The gateway or a proxy in front of it refused the request body as too large. | Check the proxy and the gateway limits. A 413 that says `prompt is too long` ends only its run as `context_too_long`. |
| `model request refused: Databricks sign-in with profile ... failed` | The Databricks login expired during the batch, or the token server returned an oauth2 400. | Run `databricks auth login --profile <name>`, then run the same command again. |
| `model call failed with an infra error: ...`, exit 3 | The gateway or the network still failed after the client's retries, in `gateway-check`. | Run the same command again later. |
| `<run_id>: the extractor call failed 3 times; the run stays unscored`, from `pharma-score extract`, exit 3 | The gateway or the network still failed after the extractor's retries. The run gets no `extract.jsonl` row. | Run the same `extract` command again later. It extracts only the runs with no `extract.jsonl` row. Set `--max-calls` to the number of those runs. |
| Warning `the response from ... has no cache_read_input_tokens ...` | The gateway left a cache usage field out. `cost_usd` counts those tokens as 0. | Check the cost in the Databricks usage tables. |
| Exit 3 after `pharma-eval run` | Some runs still failed after their retries. | Fix the platform, then run the same command with `--rerun-infra`. |
| Many Genie answers time out | Genie took longer than `timeout_s: 180`. | Keep those runs. A Genie timeout is a result, not an infra failure. |
| `warning: ... is in neither answer key` | A question has no entry in the eval or holdout key. | Add the key entry, or pass `--holdout-key` with the right file. |
| `runs.jsonl: runs [...]: holdout question id, run not flagged holdout` or `runs.jsonl: runs [...]: run flagged holdout, id not in the holdout questions`, from `pharma-score holdout-audit`, exit 1 | A run's holdout flag does not match the holdout question files. The flag comes from the question file's top-level `holdout: true`. The audit writes nothing. | Correct the holdout flag or the question file, never the key. Each run record keeps the flag it was run with. Do not re-run a batch that already ran with the wrong flag. The re-run rule covers only infra failures, and a change to it goes in the run log. |
| `pharma-infra teardown all` exits 1 | One or more steps failed. | Run the owning command for each listed step by hand. A resource left running keeps billing. |
| The Fabric workspace delete fails | The capacity is paused. | `pharma-infra teardown all` resumes it by itself. When you delete by hand, run `pharma-infra fabric capacity resume` first. |
| `ERROR: workspace delete needs FABRIC_WORKSPACE_ID`, exit 2 | `FABRIC_WORKSPACE_ID` is empty. The delete never finds the workspace by name. | Get it from the read-only `pharma-infra fabric workspace show` with `FABRIC_WORKSPACE_ID` empty, or from the Fabric portal. Set it in `.env`, then run the delete again. |
| `ERROR: Get Fabric workspace for FABRIC_WORKSPACE_ID: expected displayName '...', got '...'. Check FABRIC_WORKSPACE_ID and FABRIC_WORKSPACE_NAME.` from `workspace delete`, exit 1 | `FABRIC_WORKSPACE_ID` names another workspace, or `FABRIC_WORKSPACE_NAME` differs from the workspace's name, case included. Nothing was deleted. | Set the right pair of id and name. To find the id by name, empty `FABRIC_WORKSPACE_ID` and run the read-only `uv run pharma-infra fabric workspace show`, or use the Fabric portal. |
| `ERROR: Teardown stopped before any delete. The Fabric target does not match the settings. ... Nothing was deleted.` from `teardown all`, exit 1 | The workspace or Lakehouse that the Fabric ids name does not match the names in the settings. Nothing was deleted. A capacity that the teardown resumed is suspended again. | Fix the settings, then run `uv run pharma-infra teardown all` again. |
| `WARN: Step skipped: Fabric capacity: the Fabric workspace was kept. Fix FABRIC_WORKSPACE_ID or FABRIC_WORKSPACE_NAME, then rerun pharma-infra teardown all.` from `teardown all`, exit 1 | `FABRIC_WORKSPACE_ID` names a workspace with another name. The workspace step kept that workspace and failed with `WARN: Step failed: Fabric workspace and Lakehouse: Get Fabric workspace for FABRIC_WORKSPACE_ID: expected displayName '...', got '...'`. The capacity step was skipped. The capacity is kept. A capacity that the teardown resumed is suspended again. The target check normally stops the teardown first. This skip shows when that check could not read the workspace, or the name changed after it. | Fix `FABRIC_WORKSPACE_ID` or `FABRIC_WORKSPACE_NAME`, then run `uv run pharma-infra teardown all` again. |
