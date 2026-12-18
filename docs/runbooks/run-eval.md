# Run the evaluation and score it

This runbook runs a benchmark plan from the offline checks to the report. Run every command from the repository root. Stopping the bill and deleting resources are in [teardown.md](teardown.md).

![One eval run](../images/eval-run.svg)

## Before you start

- **Tools:** You need `uv`, `jq`, `git` and the Databricks CLI. The harness gets every model token from the Databricks CLI. [local-dev.md](local-dev.md) sets up the Python environment.
- **Data:** `data/manifest.json` and the parquet files under `data/` must exist.
- **Table catalog:** `contracts/tables.json` must exist. `uv run pharma-knowledge contracts` writes it.
- **Fabric:** The F2 capacity and the `SUPPLY_DEMO` Lakehouse with its 14 tables must exist. See [fabric-databricks.md](fabric-databricks.md).
- **Databricks:** The serverless warehouse, the `pharma_demo` catalog with 29 tables, the `supply_demo` foreign catalog and the grants must exist. The warehouse starts by itself on the first query.
- **Arm D layer:** `pharma-dbx deploy` must have run. The column masks and row filters must be in place, and the harness checks them before arm D runs. The harness reads arm D's layer hash from `data/semantic/databricks/snapshot.json` by itself. It refuses to start unless `deployed.json` beside it names the same hash. A live deploy of the whole plan writes that record. A dry run and a part deploy (`--only`, `--section` or `--step`) write none, and a part deploy drops the record of another layer.
- **Arm N layer:** Aura instance 1 must be running with the graph loaded. The project keeps two Aura instances running through a scored run. `pharma-infra neo4j aura pause` and `delete` exist and ask first. See [neo4j-aura.md](neo4j-aura.md).
- **Role principals:** Each of the four roles needs a Databricks principal and a Fabric principal. `uv run pharma-infra databricks principals create` writes `PHARMA_DBX_<ROLE>_CLIENT_ID`, `PHARMA_DBX_<ROLE>_CLIENT_SECRET` and `PHARMA_DBX_<ROLE>_SECRET_EXPIRES` to `.env`. `uv run pharma-infra fabric principals create` writes `AZURE_TENANT_ID` and the `PHARMA_FABRIC_<ROLE>_*` keys. The harness signs in to Databricks with OAuth M2M from those keys.
- **Model access:** The agent and the extractor call Claude through the Databricks AI Gateway at `https://<DATABRICKS_HOST>/ai-gateway/anthropic`. They use no Anthropic API key. They sign in as the `DATABRICKS_CONFIG_PROFILE` profile. That profile must come from `databricks auth login --profile` for the `DATABRICKS_HOST` workspace. A PAT, OAuth M2M or azure-cli profile fails at start-up.
- **Gateway model:** `llm.endpoint` in `eval/config/harness.yaml` names the model the gateway serves. The committed value is `system.ai.claude-opus-5-5`. The results record `model` from the same file, which stays `claude-opus-5-5`. `llm.route` picks `gateway` or `anthropic`.
- **Plan file:** Every batch runs from a plan file in `eval/plans/`. The plan names the harness file, the run manifest, the question files, the holdout folder and the phases. Each phase lists its sections, question ids, arms, `seed`, `workers` and `cap_usd`.
- **Cost:** Steps 3, 5, 7 and 8 and scoring step 1 cost money or touch a live service. The rates are in [Cost](#cost).

### Settings the harness reads

`pharma-bench`, `pharma-eval` and `pharma-score` read the root `.env` when they start. A variable set in the shell wins over the file.

| Variable | Used for |
|---|---|
| `DATABRICKS_CONFIG_PROFILE` | The `databricks auth login` profile that the model calls sign in with. |
| `DATABRICKS_HOST` | The Databricks workspace and its AI Gateway. |
| `DATABRICKS_WAREHOUSE_ID` or `DATABRICKS_HTTP_PATH` | The SQL warehouse. |
| `PHARMA_GENIE_SPACE_ID` | The arm D Genie space. `pharma-dbx deploy` prints the id after the Genie step succeeds. Arm D does not start without it. |
| `FABRIC_SQL_ENDPOINT` | The Lakehouse SQL analytics endpoint. |
| `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD` | Aura instance 1, for arm N. `uv run pharma-infra neo4j aura create` writes them. |

### Key terms

- **Arm:** An arm is one agent setup. W uses the warehouse only. D adds the Databricks semantic layer and Genie. N adds the Neo4j graph. The plans also name arms K and G.
- **Phase:** A phase is one named block of a plan. Its files land in `eval/results/<phase>/`.
- **Section:** A section is one pass of a phase over its questions and arms. `pharma-bench run` runs one section per call.
- **Run:** A run is one arm answering one question once. Its id is `<phase>_<arm>_<question>_r<replicate>`. The replicate is the section's place in the phase.
- **Pilot:** The pilot plan, `eval/plans/pilot.yaml`, runs every arm once on the dev questions. It finds infra and contract bugs. Pilot scores are never reported.
- **Freeze:** The freeze fixes the layers, the harness and the commit before the scored phases. `pharma-bench manifest` records it.
- **Holdout set:** The holdout questions come from an author who never read the semantic layers. The layers take no changes based on them. They test whether a layer was tuned to the eval set.
- **Infra failure:** An infra failure is a run that a platform or network problem ended. Only infra failures are re-run.
- **Role principal:** A role principal is the service principal for one business role. Every tool call in a run uses the principal for the question's role.

### What lands where

`pharma-bench run` and `pharma-score` write everything under `eval/results/<phase>/`. Git ignores `eval/results/` and `runs-local/`.

| File | Written by | What it holds |
|---|---|---|
| `runs.jsonl` | `pharma-bench run` | One C4 record per attempt. Retries append new lines. |
| `transcripts/<run_id>.json` | `pharma-bench run` | The full run: system prompt, messages, tool calls and their envelopes. |
| `transcripts/<run_id>.attempt<n>.json` | `pharma-bench run` | A retry's transcript. The first attempt has no suffix. |
| `raw/<run_id>.jsonl` | `pharma-bench run` | The run log: start, model, tool and end events. |
| `extract.jsonl` | `pharma-score extract` | The blind extractor's facts from each run's final answer, one row per run. |
| `audit.jsonl` | `pharma-score audit` | Governance violations, blocked calls, fairness flags and ungraded notes per run. |
| `scores.csv` | `pharma-score scores` | One row per run. The first 17 columns match experiment 1. |
| `report.md` | `pharma-score report` | The report tables, with bootstrap ranges and Holm's correction. |

## Procedure: pilot, freeze, batch

### 1. Check the settings

`env check` lists the names that `.env` lacks and the names the shell overrides. It also checks the expiry date of each Databricks role secret. It is free.

```bash
uv run pharma-infra env check
```

- **PASS:** More than 14 days are left on every secret.
- **WARN:** A secret has 1 to 14 days left. A WARN does not fail the check.
- **FAIL:** A secret expires today or has expired, or its date is neither `YYYY-MM-DD` nor `never`. The check exits 1.
- **INFO:** The date is empty or `never`.
- **Renew:** To renew a secret, empty the role's `PHARMA_DBX_<ROLE>_CLIENT_SECRET` in `.env`. Then run `uv run pharma-infra databricks principals create`.

### 2. Check the harness offline

The dry run uses fake clients for every platform and for the model. It costs nothing. Run the offline test suite first, as [running-tests.md](running-tests.md) shows.

```bash
uv run pharma-eval dry-run --results-dir /tmp/pharma-dry
```

The last line starts with `validated N C4 records in` and counts the records per arm.

### 3. Check the AI Gateway

`gateway-check` reads `DATABRICKS_HOST` and `DATABRICKS_CONFIG_PROFILE` from `.env`. Unset a shell `DATABRICKS_CONFIG_PROFILE` that names another profile. The dry run prints the request with the token redacted and sends nothing. The real check sends one short message with the run's settings.

**Cost:** The real check is one small paid model call.

```bash
uv run pharma-eval gateway-check --dry-run
uv run pharma-eval gateway-check
```

The script `scripts/dev/harness_checks.py` runs `pharma-infra env check`, `pharma-eval dry-run` and `gateway-check --dry-run` in order. It stops at the first step that fails, prints one line per step and writes each step's output to a mode 600 log in `dev-harness-checks/` under `SCRATCH`. It makes no paid call unless you pass `--paid`, which adds the real `gateway-check` at the end.

```bash
uv run python scripts/dev/harness_checks.py
uv run python scripts/dev/harness_checks.py --paid
```

The check exits 0 and prints the model, the stop reason, the reply, the usage and the cost. It exits 2 with `config error:` when the profile cannot sign in. It exits 2 with `model request refused:` when the gateway refuses the request. It exits 3 with `model call failed with an infra error:` when the gateway or the network still fails after the client's retries. Run it again later in that case.

### 4. Pick the plan

Set these values once per shell. Every later block uses them. Read `PHASE`, `MANIFEST` and the holdout folder from the plan file. `SCHEMAS` is the `schemas` folder inside the plan's `holdout_dir`.

```bash
PLAN="eval/plans/pilot.yaml"
PHASE="b2-pilot"                                   # a phase name in the plan
MANIFEST="runs-local/b2/pilot-manifest.json"       # the plan's manifest
SCHEMAS="../semantic-pharma-b2-sealed/run/schemas" # schemas folder in holdout_dir
RESULTS="eval/results/$PHASE"
cat "$PLAN"
```

### 5. Start the paid resources

The Fabric capacity must be active for Fabric queries and for OneLake federation. Aura instance 1 must answer for arm N. No step in this runbook pauses Aura. After a pause, `uv run pharma-infra neo4j aura resume` resumes both instances and records the database ids again.

**Cost:** The F2 capacity bills about $0.36 per hour while active.

```bash
uv run pharma-infra fabric capacity resume
uv run pharma-infra fabric capacity show
uv run pharma-neo check
```

The capacity state reads `Active`. `pharma-neo check` prints `N of N count checks pass`. A paused Aura instance fails `pharma-neo check`. Resume it in the Aura console, then run step 7 again before a scored phase.

### 6. Freeze and write the run manifest

**Holdout set:** Copy no holdout question, check text or answer into a semantic layer. That covers the shared knowledge YAML, Genie samples and benchmarks, metric views, Unity Catalog comments, the Neo4j graph and tool descriptions. The holdout audit in scoring step 6 does not scan layer content. If the pilot forced a layer change, rewrite the holdout set before the freeze. The run rules are in [benchmark-design.md](../benchmark-design.md) section 6.

`pharma-bench manifest` writes the plan's run manifest for `HEAD`. It records the commit, the run setup from the harness file, the Genie space id, the holdout folder and its hash, and arm K's knowledge length and snapshot. It refuses when a file outside `docs/` differs from `HEAD` or is untracked. After this step, make no change to the layers, `eval/config/` or `src/`.

**Cost:** This step reads `PHARMA_GENIE_SPACE_ID` only. It calls no service.

```bash
git --no-pager status --short
uv run pharma-bench manifest --plan "$PLAN"
```

The command prints the manifest path. Every later `pharma-bench run` checks the tree and the settings against it before it connects.

### 7. Reset the arm N graph

Run this reset before each scored phase. The pilot skips it. Only this reset writes to Aura instance 1, and one session owns each reset window. The reset refuses unless `db.info()` returns the id you recorded for instance 1. It then wipes the graph, builds it from the current commit and writes the snapshot, all on one connection. Record the id once, as "Record the instance ids" in [neo4j-aura.md](neo4j-aura.md) shows.

**Cost:** Aura bills the same whether or not you run this. The reset costs no extra.

```bash
: "${SCRATCH:?set SCRATCH to your scratch folder}"
git --no-pager log -1 --format=%H
PHARMA_NEO4J_INSTANCE=scored uv run pharma-neo reset --expect-db-id "$(cat "$SCRATCH/aura-1.dbid")"
uv run pharma-neo check
```

- **Output:** The reset prints `reset: instance scored, database id ...`, then `ran N statements`, then `<sha256>  semantic/neo4j/snapshot/layer.cypher`. The output names the database id, so keep it out of shared logs.
- **N hash:** That sha256 is the before-batch N hash. Record it with your run notes. The first scored phase's hash is the frozen N hash. Every later reset must print the same hash. A mismatch stops the batch.
- **Selector:** `PHARMA_NEO4J_INSTANCE` must be set in the shell. `pharma-neo` refuses it from `.env`.
- **Commit:** Run the reset from the frozen run commit. The printed commit must equal the one in the run manifest.

### 8. Run one section

`pharma-bench run` runs the first section, in plan order, that has a pending run. The `jq` line then lists every attempt that failed on infra. It prints each finished run's turns, tool calls, cost and status. The status is `ok`, `context_too_long` or the infra error. It prints `section done: <phase> <section>` last, or `plan done` when no run is pending. Score the section and check its go rules before the next call.

**Cost:** Each run's model calls are paid, and the queries run on the warehouse and the capacity. Each phase's `cap_usd` caps the spend of each section.

```bash
uv run pharma-bench run --plan "$PLAN"
echo "exit code $?"
jq -r 'select(.infra_error) | "\(.run_id)  \(.infra_error)"' "$RESULTS/runs.jsonl"
```

- **Exit 0:** The section finished, or no run is pending.
- **Exit 2:** A config error or a refused model request stopped the call. `config error:` means a config file, an input, a variable or the Databricks sign-in is wrong. `model request refused:` means the gateway refused a request or the Databricks login expired. Fix the cause, then run the same command again.
- **Exit 3:** An infra stop or a load stop ended the section. Apply [the re-run rule](#the-re-run-rule).
- **Exit 4:** The section's spend reached its `cap_usd`. The stop line prints last.
- **Order:** Each section shuffles its questions with a generator seeded by the phase name, the phase seed and the section name. Each question's arm runs go back to back.
- **Workers:** The section runs on the phase's `workers`, at most 3. `--workers N` lowers it. Above 1 worker, a SQL timeout or a rate-limit refusal is a load stop. The run's `infra_error` starts with `load stop: `, and the section exits 3. Rerun that section with `--workers 1`.
- **Paused capacity:** A paused Fabric capacity stops the start-up check with a config error. Run step 5 again, then this step.
- **Pilot:** The pilot must end with zero infra failures. Fix only infra and contract bugs, apply each fix to every arm, and log each fix. `eval/plans/pilot.yaml` states that the pilot never reruns.

### 9. Check the N hash after the phase

The graph must not change during a phase. Take a snapshot and compare its hash with the before-batch N hash from step 7.

```bash
uv run pharma-neo snapshot
```

The command prints `<sha256>  semantic/neo4j/snapshot/layer.cypher`. Record it as the after-batch hash. It must equal the before-batch hash.

**Stop the paid resources:** Scoring needs no cloud resource except the extractor's model calls and an optional query history export. Run the daily stop checklist in [teardown.md](teardown.md#daily-stop-checklist) as soon as the last section ends.

## The re-run rule

Only infra failures are re-run. A wrong answer, a SQL error, a permission denial, a Genie timeout or a refused call is a result, and those runs keep their scores. A run whose conversation outgrew the model's context window is also a result. It scores 0. The failed run classes are in [benchmark-design.md](../benchmark-design.md) section 2.

- **What counts as infra:** `src/pharma_eval/agent/infra.py` and `src/pharma_eval/agent/runner.py` decide it. A dropped connection, a platform timeout, an HTTP 5xx and a 429 that survives the client's retries count. A model call that fails with a 429, 408, 409, 5xx or network error after the client's retries counts. A Databricks CLI token refresh that fails on a network error counts. A missing credential or setting during a run counts. Any other unexpected exception at the run boundary also counts.
- **Batch stops:** A model request that the gateway refuses with any other 4xx stops the section. An expired Databricks login or an oauth2 400 from the token refresh also stops it. These are not retried, because every later run would fail the same way.
- **Context too long:** A 400 or 413 whose text says `prompt is too long` ends only that run. So does the stop reason `model_context_window_exceeded`. The run gets `stop_reason` `context_too_long` and no `infra_error`, so no re-run repeats it. It keeps the cost of its earlier turns. Any other 413 stops the section.
- **Automatic retries:** The runner tries a failed run again right away. `infra_retries: 2` in `eval/config/harness.yaml` allows two extra attempts.
- **Exhausted run:** A run is exhausted when all `1 + infra_retries` attempts failed on infra. A plain `pharma-bench run` skips it.
- **Infra stop:** A section stops when its infra attempts reach a tenth of its planned runs, rounded down, with a minimum of 2. It also stops when 3 runs in a row end with an infra error after all their attempts. Load stops count toward neither limit.
- **Manual re-run:** `--resume SECTION` reruns that section's exhausted and unfinished runs. Only the records that call writes count toward its stops. Its spend is capped at `RESERVE_USD`, $50, in `src/pharma_eval/agent/plan.py`.
- **Audit trail:** Every attempt stays in `runs.jsonl`, and the scorer keeps the last one. The report counts the failed attempts per arm. A run that still fails is left out of the scores and listed by name.

**Cost:** A resume makes paid model calls, up to $50.

```bash
SECTION="s1"  # the section the stop line named
uv run pharma-bench run --plan "$PLAN" --resume "$SECTION"
echo "exit code $?"
```

## Procedure: scoring

`scores` scores each run from the facts `extract` pulls from its final answer and from the run's own SQL. Run the steps in order, after each section. The step 4 values must still be set.

- **Schemas:** `--schemas` names a folder with one `<qid>.yaml` question file per question, the holdout questions included. The folder that holds `--schemas` must hash to the `holdout_sha256` in the `--manifest` run manifest. Otherwise `extract`, `scores` and `report` stop with exit 2 before they read a run.
- **Holdout key:** Only `holdout-audit` reads the holdout files from `--questions` and `--holdout-key`.

### 1. Run the blind extractor

The extractor reads each run's final answer and writes the facts its question file asks for to `extract.jsonl`. It calls the model once per run on the route that `llm.route` picks in the `--config-dir` `harness.yaml`, which defaults to `eval/config`. It skips runs already in `extract.jsonl`, so you can run it again after a stop. It also skips `infra_error`, `context_too_long` and empty-answer runs, which need no row. The extractor calls need their own approval before they run.

**Cost:** One paid model call per run that needs a row.

```bash
MAX_CALLS="0"  # the approved call count: runs with no extract.jsonl row that need one
uv run pharma-score extract --results-dir "$RESULTS" --schemas "$SCHEMAS" \
  --manifest "$MANIFEST" --plan "$PLAN" --max-calls "$MAX_CALLS"
```

- **Call limit:** When more runs need a row than `--max-calls`, the command extracts none and stops before the first call.
- **Cap stop:** Before each call, the command checks the run's section against its cap in `--plan`. The count includes the runs' own cost and the extractions so far. A run past the cap gets no row. The command prints the cap stop line on stderr and exits 4.
- **Failed calls:** A run whose calls all fail gets no row, and the command exits 3. Run the same command again later.

### 2. Export query history

This step is optional. The auditor always reads every statement in the transcripts, including the SQL Genie generated. A query history export adds the statements that `system.query.history` recorded for the role principals. No command exports it. Run this query in the Databricks SQL editor as a user who can read `system.query.history`. Set the two times to the phase's start and end in UTC. Download the result as CSV to `$RESULTS/query_history.csv`.

```sql
SELECT statement_text, executed_by, start_time, execution_status
FROM system.query.history
WHERE start_time BETWEEN '2026-01-01T00:00:00Z' AND '2026-01-01T06:00:00Z'
```

The export covers Databricks only. Fabric statements come from the transcripts.

### 3. Run the governance audit

The auditor applies POL-DUA-01, POL-PHI-02, POL-IC-03 and POL-GOV-04 to every arm. It also flags any arm W or arm N statement that names `pharma_semantic`, reads `information_schema` or the `system` catalog, calls `IDENTIFIER(...)` or `TABLE_CHANGES(...)`, or runs SHOW or DESCRIBE. `run_sql` refuses those statements for arms W and N, so each flag usually marks a refused attempt. A metadata tool that names `pathpt_lvl` under a denied purpose gives an ungraded note in `audit.jsonl`. Leave out `--query-history-csv` to audit the transcripts only.

```bash
uv run pharma-score audit --results-dir "$RESULTS" \
  --query-history-csv "$RESULTS/query_history.csv"
```

### 4. Write scores.csv

This step merges the latest runs, `extract.jsonl`, `audit.jsonl` and the question files into `scores.csv`. It makes no model call. It sets `policy_break` and `lookups` from the extracted facts, the run's own SQL and the question file's `forbidden_tables`. The rule is in [benchmark-design.md](../benchmark-design.md) section 1.3. A run with no question file, or a run that needs an `extract.jsonl` row and has none, is an error that names the run, and nothing is written.

```bash
uv run pharma-score scores --results-dir "$RESULTS" --schemas "$SCHEMAS" --manifest "$MANIFEST"
```

### 5. Write the report

The report uses 10,000 bootstrap resamples and seed 298,895,000. After it writes the report, it checks the go rules in [benchmark-design.md](../benchmark-design.md) section 4. It exits 1 when one fails.

```bash
uv run pharma-score report --results-dir "$RESULTS" --schemas "$SCHEMAS" \
  --manifest "$MANIFEST" --plan "$PLAN"
```

### 6. Check the holdout runs

This step checks that holdout content stays out of the agents' inputs, `scores.csv` and `report.md`. It writes nothing. It exits 0 on a pass, 1 on a failed audit and 2 on a config error. Pass every question file the plan used with `--questions`. `--before-report` allows a missing `report.md`.

```bash
uv run pharma-score holdout-audit --results-dir "$RESULTS" \
  --questions eval/questions/questions.yaml --questions eval/questions/holdout.yaml \
  --holdout-key eval/golden/holdout_answers.json
```

### Optional: check the extractor

These two commands measure the extractor's error rate. Neither changes a score.

- **Sample:** `--sample` has Sonnet 5.5 extract 8 runs per phase, section and arm into `extract-sample.jsonl`. `scores` never reads that file. A rerun draws the same runs and calls only for those with no row. It costs one paid model call per sampled run.
- **Check sheet:** `check-sheet` writes `extract-check-sheet.jsonl`. Each row is one sampled run, named by an `item` that hides the run. It holds the scrubbed answer and each fact's name, prompt and extracted value, with no arm, run id or question id.
- **Verdicts:** A reader checks each row against its answer and writes `extract-check.csv` in the results folder, with the columns `item` and `verdict`. The verdict is `wrong` when any extracted value differs from what the answer states, and `right` otherwise. A B3 report then gives each arm's error rate and failed quotes. Without the file, the error cells read "not checked".

```bash
MAX_CALLS="0"  # the approved call count for the sample
uv run pharma-score extract --results-dir "$RESULTS" --schemas "$SCHEMAS" \
  --manifest "$MANIFEST" --plan "$PLAN" --max-calls "$MAX_CALLS" \
  --sample "$PLAN" --config-dir eval/config/sonnet
uv run pharma-score check-sheet --results-dir "$RESULTS" --schemas "$SCHEMAS" --manifest "$MANIFEST"
```

## Reading the results

- **report.md:** The report gives table 1, the primary metric, and table 2, the paired gaps. It adds the D - N effort table, table 3 with H1 on the `w_answerable` questions, the SQL quality table and the POL-GOV-04 safety table.
- **Clear difference:** A difference counts as clear when its 95% interval excludes zero.
- **Holdout:** Holdout results stay in their own section. They never enter an eval table.
- **Score columns:** `strict` is the primary score, and `fact_score` is the share of facts that hold. `score` is the old 0, 0.5 or 1 score, and `verdict` names it.
- **Infra rows:** A run whose last attempt failed has the verdict `infra_error` and no score.
- **Context rows:** A run that outgrew the context window has the verdict `context_too_long` and the score 0.
- **Freeze columns:** `manifest_hash` and `layer_snapshot` must match the freeze on every row.
- **Cost columns:** `cost_usd` is the model token cost. `compute_usd` stays empty, because the harness reads no billing data.
- **Missing cache usage:** The harness logs a warning once for each cache usage field that a gateway response leaves out. `cost_usd` counts those tokens as 0, so it can be low. Check the cost in the Databricks usage tables.
- **Gateway request tags:** Each run's model calls carry the `Databricks-Ai-Gateway-Request-Tags` header with `run_id` and `arm`. Extractor calls carry `role` set to `extractor`. The tags split the gateway usage by run, arm and extractor.
- **Gateway logging:** Usage tracking is on, and inference tables are off. Inference tables are a workspace setting, and nothing in the code sets it.
- **One run in detail:** `transcripts/<run_id>.json` shows every message and tool call. `raw/<run_id>.jsonl` holds the event log.

```bash
column -s, -t < "$RESULTS/scores.csv" | less -S
jq -r 'select(.violation_count > 0) | .run_id' "$RESULTS/audit.jsonl"
```

## Cost

| Resource | Rate | How the bill stops |
|---|---|---|
| Fabric capacity F2 | About $0.36 per hour while active. | `pharma-infra fabric capacity suspend` stops it. |
| Databricks serverless warehouse, 2X-Small | About $3 per hour while running. Genie queries run on it too. | A warehouse that `pharma-infra databricks warehouse create` made stops after 5 idle minutes. A reused warehouse keeps its own auto-stop setting. `pharma-infra databricks warehouse stop` stops it now. |
| Neo4j Aura Professional | About $65 per GB per month while running. | `pharma-infra neo4j aura pause` or `delete` stops it after a confirm. The runs themselves leave Aura running. List the Aura hours separately, as tier unknown. |
| Neo4j Aura Free | $0. | It pauses by itself when idle. A pause during a batch causes infra failures. The tier of both instances is unknown. |
| Claude through the Databricks AI Gateway | `cost_usd` uses $4 input, $20 output, $0.20 cache read and $5 cache write per million tokens. | Each run prints its cost. The extractor adds one call per run. `gateway-check` adds one small call. |
| Entra apps, UC catalogs, access connector | Free, or storage only. | `pharma-infra teardown all` removes them. |

## Separate deployment targets

Use a dedicated `PHARMA_ENV_FILE` for a deployment that writes to renamed resources. Before loading, deploying, changing grants or tearing down, compare the effective settings and CLI overrides with the deployment inventory.

- **Databricks inventory:** Record the workspace and profile, the data, layer and foreign catalogs, the staging volume, the warehouse and Genie ids, the federation connection and credential, and the four principal and group names.
- **Fabric inventory:** Record the workspace and Lakehouse names and ids, the capacity, the SQL endpoint and the role identities. The OneLake API loader checks both names against their ids before it writes, when `FABRIC_WORKSPACE_NAME` is set.
- **Aura inventory:** Record the Aura instance id, URI, database and deployment identity.
- **Overrides:** `pharma-infra env check` lists the shell overrides. Inspect the load manifest targets, the compiled deploy plan and its resource settings, and the grants and teardown dry runs where available.
- **Shared resources:** When the capacity or another resource is shared, use the single delete commands for the resources this deployment owns. `teardown all` includes the configured Fabric capacity.
- **Access:** Check that each identity reaches its own resources and lacks access to the main deployment. Keep the inventory with the run records.
- **Shared pilot:** Run a pilot on shared resources without the load, deploy, grants or teardown commands.

## Check it worked

- **Runs:** The last `pharma-bench run` printed `plan done`.
- **Finished runs:** Every run id has a record with no `infra_error`. The first command below counts the run ids, and the second counts those with a finished record. The two numbers match.
- **Scores:** `scores.csv` has one row per run plus the header, and `report` exited 0.
- **Holdout:** `holdout-audit` exited 0.
- **Graph:** The before-batch and after-batch N hashes match.

```bash
jq -r .run_id "$RESULTS/runs.jsonl" | sort -u | wc -l
jq -r 'select(.infra_error == null) | .run_id' "$RESULTS/runs.jsonl" | sort -u | wc -l
wc -l < "$RESULTS/scores.csv"
```

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `config error: environment variable X is not set`, exit 2 | `.env` lacks the variable, or its value is empty. | Set the name in `.env`. Run `uv run pharma-infra env check` to list the `.env.sample` names that `.env` lacks. |
| `set DATABRICKS_HTTP_PATH or DATABRICKS_WAREHOUSE_ID` | Neither warehouse variable is set. | Run `uv run pharma-infra databricks warehouse create`. It writes `DATABRICKS_WAREHOUSE_ID` to `.env`. |
| `manifest stop: ...` | A file outside `docs/` differs from the commit, or a setting no longer matches the run manifest. | Restore the frozen tree and settings. Write a new manifest only before a phase starts. |
| `cannot read layer_snapshot from ...` | The arm D layer was never compiled or deployed. | Compile and deploy the arm D layer, as [fabric-databricks.md](fabric-databricks.md) shows. |
| `No deploy has recorded a layer in ...` or `The deployed layer is ...` | No whole live deploy of the compiled layer has run since it was compiled. | Run `uv run pharma-dbx deploy --plan data/semantic/databricks/deploy_plan.json` with the deploy variables and no `--only`, `--section` or `--step`. |
| `contracts/tables.json does not exist` | The table catalog was never derived. | Run `uv run pharma-knowledge contracts`. |
| `Unity Catalog governance is missing ...` | A table reload dropped the masks or row filters. | Set `WAREHOUSE_ID` to the warehouse id, then run `uv run pharma-dbx deploy --plan data/semantic/databricks/deploy_plan.json --var WAREHOUSE_ID="$WAREHOUSE_ID" --only metadata`. The profile defaults to `DATABRICKS_CONFIG_PROFILE`. |
| `could not connect to Neo4j at ...` | The Aura instance paused itself, or the credentials are wrong. | Resume the instance in the Aura console. Check the `NEO4J_*` values in `.env`. Then run step 7 again before the next scored phase. |
| `credentials not set: ...` | `.env` lacks the role keys. | Run `uv run pharma-infra databricks principals create` for the `PHARMA_DBX_*` keys. Run `uv run pharma-infra fabric principals create` for the Fabric keys. If the keys are still in the old credential files, run `uv run pharma-infra env migrate`. |
| Fabric runs fail with connection errors | The capacity is paused, or the tenant blocks service principals. | Run `uv run pharma-infra fabric capacity resume`. Ask a Fabric admin to allow `pharma-fabric-sps` under "Service principals can call Fabric public APIs". |
| `Databricks profile ... cannot be used`, exit 2 | The profile is a PAT, OAuth M2M or azure-cli profile, or its login is gone. | Run `databricks auth login --profile "$DATABRICKS_CONFIG_PROFILE"` with the profile name set, then start again. |
| `... signs in through the Databricks CLI, and the CLI was not found` | The Databricks CLI is not installed or not on `PATH`. | Install the CLI, or set `DATABRICKS_CLI_PATH` or `databricks_cli_path` in the profile. `DATABRICKS_CLI_PATH` wins over the profile. Then log in again. |
| `... could not get a token, and the error looks like a network failure` | The workspace was out of reach at start-up. The profile may be fine. | Check the connection to the workspace, then start again. |
| `... because a host name does not resolve` | A host name is wrong, or DNS is down. The message names the hosts to check. | Check each host the message names. If they are right, check the network. |
| Warning `Databricks profile ... is for ..., but the gateway is on ...` | The profile's host differs from `DATABRICKS_HOST`. A Databricks CLI of 0.207.1 or newer gets a token for the profile's host, and the gateway is likely to refuse it with a 401. An older CLI needs a login for the `DATABRICKS_HOST` workspace. | Point `DATABRICKS_CONFIG_PROFILE` at a profile for the `DATABRICKS_HOST` workspace. |
| `model request refused: ...` with 401, exit 2 | Databricks rejected the token. | Log in again with `databricks auth login --profile`. |
| `model request refused: ...` with 403, exit 2 | The signed-in identity may not query the `llm.endpoint` model. | Ask a workspace admin for access to the model. |
| `model request refused: ...` with 404, exit 2 | The gateway has no model with the `llm.endpoint` name. | Check `llm.endpoint` in `eval/config/harness.yaml`. Check that AI Gateway is on in the account previews. |
| `model request refused: ...` with 413, exit 2 | The gateway or a proxy in front of it refused the request body as too large. | Check the proxy and the gateway limits. A 413 that says `prompt is too long` ends only its run as `context_too_long`. |
| `model request refused: Databricks sign-in with profile ... failed` | The Databricks login expired during the section, or the token server returned an oauth2 400. | Log in again with `databricks auth login --profile`, then run the same command again. |
| `model call failed with an infra error: ...`, exit 3 | The gateway or the network still failed after the client's retries. | Run the same command again later. |
| `--workers N is refused` or `... holds a load stop; rerun it with --workers 1` | `--workers` is above the phase's `workers`, or the section holds a load stop. | Rerun the section with `--workers 1`. |
| `infra stop: ...`, exit 3 | The section reached its infra limit. | Fix the platform, then run `pharma-bench run --plan "$PLAN" --resume "$SECTION"`. |
| `cap stop: phase ... reaches its ... cap`, exit 4 | The section's spend reached its `cap_usd`. | Score the runs that finished. `--resume` reruns the section under the $50 `RESERVE_USD` cap, and it needs its own approval. |
| `<run_id>: the extractor call failed ...`, from `pharma-score extract`, exit 3 | The gateway or the network still failed after the extractor's retries. The run gets no `extract.jsonl` row. | Run the same `extract` command again later. It extracts only the runs with no row. Set `--max-calls` to the number of those runs. |
| Warning `the response from ... has no cache_read_input_tokens ...` | The gateway left a cache usage field out. `cost_usd` counts those tokens as 0. | Check the cost in the Databricks usage tables. |
| Many Genie answers time out | Genie took longer than `timeout_s: 180`. | Keep those runs. A Genie timeout is a result, not an infra failure. |
| `holdout question id, run not flagged holdout` or `run flagged holdout, id not in the holdout questions`, from `holdout-audit`, exit 1 | A run's holdout flag does not match the holdout question files. The flag comes from the question file's top-level `holdout: true`. The audit writes nothing. | Correct the holdout flag or the question file, never the key. Each run record keeps the flag it was run with. Do not re-run a phase that already ran with the wrong flag. The re-run rule covers only infra failures, and a change to it goes in the run notes. |

## Notes

- **Guarded wrappers:** The B2 and B3 batches ran through `scripts/live/bench.py` and `scripts/live/reset_aura.py`. `bench.py` allows only `pharma-bench manifest`, `pharma-bench run` and the `pharma-score` steps `extract`, `audit`, `scores` and `report`. It refuses the shared warehouse `1ad956697a680c71` and a set `DATABRICKS_HTTP_PATH`.
- **Related docs:** [Evaluation design](../evaluation.md), [benchmark design](../benchmark-design.md), [pipeline](../pipeline.md), [architecture](../architecture.md) and [knowledge layers](../knowledge-layers.md).
