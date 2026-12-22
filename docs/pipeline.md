# Pipeline

The pipeline turns one random seed into a scored comparison of three agent arms. Each stage writes files that the next stage reads. A gate sits between stages, and the next stage starts only after its gate passes. Every command runs from the repo root with `uv run`.

![Pipeline](images/pipeline.svg)

- **Arm W:** Arm W gives the agent only the warehouse and its base tools.
- **Arm D:** Arm D adds the Databricks semantic layer, Genie and the `supply_demo` foreign catalog over OneLake.
- **Arm N:** Arm N adds the Neo4j Aura knowledge graph.
- **Manifest hash:** The manifest hash names one exact dataset. Every load log, golden answer file and run record carries it, so a mismatch shows that two outputs came from different data.
- **Gates:** B1 used five gates, G1 to G5. The phase go rules are in [benchmark-design.md](benchmark-design.md) section 4.

The system design is in [architecture.md](architecture.md). The two semantic layers are in [knowledge-layers.md](knowledge-layers.md). The scoring method is in [evaluation.md](evaluation.md).

| Stage | Main command | Writes to |
| --- | --- | --- |
| Generate | `pharma-data generate` | `data/`, `eval/golden/` |
| Load and verify | `pharma-load` | Databricks `pharma_demo`, Fabric `SUPPLY_DEMO.dbo`, `data/load-logs/` |
| Compile knowledge | `pharma-knowledge` | `contracts/tables.json`, `semantic/shared/knowledge/reference/` |
| Build layers | `pharma-dbx deploy`, `pharma-neo build` | Databricks UC and Genie, Neo4j Aura |
| Evaluate | `pharma-bench run --plan <plan>` | `eval/results/<phase>/` |
| Score | `pharma-score` | `eval/results/<phase>/scores.csv`, `report.md` |
| Write-up | by hand | `docs/results.md` |

## 1. Generate

```bash
uv run pharma-data generate --seed 42 --out data
uv run pharma-data golden --data data --out eval/golden
uv run pytest tests/pharma_data
```

- **Inputs:** The generator needs only the seed. It draws every table from one seeded numpy generator in a fixed order, so seed 42 always gives the same data.
- **Tables:** The generator writes 43 parquet tables. 29 tables land in `data/databricks/<schema>/<table>.parquet` for the UC catalog `pharma_demo`. 14 tables land in `data/fabric/dbo/<TABLE>.parquet` for Fabric `SUPPLY_DEMO.dbo`.
- **Knowledge files:** The generator writes 6 knowledge files to `data/knowledge/<name>.json`. They are supply_contracts, dc_service_regions, list_prices, lead_times, approved_substitutes and prior_decisions.
- **Manifest:** The generator writes `data/manifest.json`. It records the seed, the as-of date, every table's platform, namespace, path, row count, columns, comment and content hash, and every knowledge file's hash.
- **Hashes:** A table hash covers each column's name, type and values. It ignores the parquet bytes. A knowledge file hash covers the file bytes. The manifest hash is the sha256 of all these hashes, sorted and joined.
- **Current data:** The current manifest has seed 42, as-of date 2026-09-30 and manifest hash `f9650b5a…98f1`.
- **Golden answers:** The golden step runs each eval question as DuckDB SQL over the parquet. It writes `eval/golden/golden_answers.json` with the manifest hash and one answer, check rule and SQL per question. The check rule comes from `eval/questions/questions.yaml`. It also writes `eval/golden/check_rule_changes.md`, which lists each original expected value next to the new one.
- **Key location:** The golden answers live in `eval/golden/`. They never go into `data/`.
- **Gate:** The `tests/pharma_data` suite must pass. It checks the 43 tables, seed 42 determinism, every planted trap, every anchor outcome and the golden answers for Q1 to Q14. The infra smoke tests must also pass before the first load. In B1, these together opened gate G2.

Local setup is in [runbooks/local-dev.md](runbooks/local-dev.md).

## 2. Load and verify

```bash
uv run pharma-load databricks
uv run pharma-load fabric
uv run pharma-load verify --platform all
```

- **Verify settings:** `verify --platform all` needs `FABRIC_SQL_ENDPOINT` and `DATABRICKS_WAREHOUSE_ID`. It reads them from the root `.env`, and a value set in the shell wins.

- **Inputs:** The loaders read `data/manifest.json` and the parquet files it lists. They also need the cloud resources that the `pharma-infra` commands create.
- **Settings:** The Databricks load needs `DATABRICKS_WAREHOUSE_ID` and `PHARMA_STAGING_VOLUME_PATH`. The Fabric load needs `FABRIC_WORKSPACE_ID` and `FABRIC_LAKEHOUSE_ID`.
- **Databricks load:** The loader stages each parquet file into the UC volume with the Files API. It then creates each schema, creates or replaces each table with the manifest types and comments, and inserts the staged rows. A second run gives the same result.
- **Reload warning:** A reload replaces every table, which drops the comments, tags, constraints, masks and row filters that arm D added. Run `uv run pharma-dbx deploy --plan data/semantic/databricks/deploy_plan.json --profile <admin profile> --var WAREHOUSE_ID=<warehouse id> --only metadata` after every reload. The harness refuses to start arm D until the masks and row filters are back.
- **Fabric load:** The loader uploads each file to `Files/staging/` with the OneLake DFS API. It loads each table with the Load Schema Table API and then refreshes the SQL endpoint metadata. A sync failure on any table stops the load.
- **Fabric comments:** The Lakehouse cannot store comments. The loader logs one warning for each table with a manifest comment.
- **Verify:** Verify computes the expected values with DuckDB over the parquet. It then checks every table on each platform. Verify checks the data only.
- **Checks:** `exists` finds the table. `types` compares every column type with the manifest. `row_count` compares the row count. `fingerprint` compares the null count, distinct count, min and max of every column. String columns also count leading zeros and dashes. `extra_tables` fails when a schema holds a table the manifest does not list.
- **Foreign catalog:** Verify checks the `supply_demo` foreign catalog through Databricks. A OneLake foreign catalog has no `information_schema`, so verify reads it with `SHOW TABLES` and `DESCRIBE TABLE`. The `matches_lakehouse` check then compares each foreign fingerprint with the Lakehouse fingerprint.
- **Governed skips:** Verify runs as an admin who sees governed values. A table with a row filter skips `row_count` and `fingerprint`. A masked column drops out of its table's fingerprint. Verify reports these as skipped. Today that covers the `ic_goal` row filter and the `pathpt_lvl.pat_key` mask.
- **Waits:** The Lakehouse endpoint and the foreign catalog can lag a fresh load by minutes. Verify retries their checks every 15 seconds for up to 600 seconds. `--poll-seconds` and `--wait-seconds` change these values.
- **Outputs:** Each command writes a JSON log with the manifest hash to `data/load-logs/`. Verify exits 0 when every check passes, 1 when a check fails and 2 on a config error.
- **Gate:** `pharma-load verify --platform all` must exit 0. The last live run, `verify-20261124T052916Z.json`, had 337 checks, 0 failures and 3 governed skips. In B1, a clean verify plus a clean `pharma-knowledge validate` opened gate G3.

Cloud setup is in [runbooks/fabric-databricks.md](runbooks/fabric-databricks.md).

## 3. Compile knowledge

```bash
uv run pharma-knowledge validate --manifest data/manifest.json
uv run pharma-knowledge contracts --manifest data/manifest.json
uv run pharma-knowledge import-reference --data data
```

- **Inputs:** The shared knowledge source lives in `semantic/shared/knowledge/`. It holds the domain model, policies, business rules, join paths, table status and reference set specs as YAML. The commands also read the manifest and `data/knowledge/`.
- **Validate:** `validate` checks every table and column name in the knowledge source against the manifest. Any error blocks the freeze.
- **Contracts:** `contracts` validates first and then writes `contracts/tables.json`. The file holds the frozen table comments from `warehouse_metadata.yaml`. Column comments are null to match the original warehouse. The file also holds a governance block that the base tools never return.
- **Reference sets:** `import-reference` checks each knowledge file's hash against the manifest and its rows against `reference_sets.yaml`. It writes `semantic/shared/knowledge/reference/<name>.json` and `index.json`. `pharma-neo build` reads these files.
- **Gate:** `validate` must report no errors. `contracts/tables.json` must exist, because `pharma-bench run` refuses to start without it. The reference sets must be imported before the Neo4j build.

## 4. Build layers

Arm D builds on Databricks.

```bash
uv run pharma-dbx compile --manifest data/manifest.json --data data \
  --out data/semantic/databricks
uv run pharma-dbx deploy --plan data/semantic/databricks/deploy_plan.json --dry-run
uv run pharma-dbx deploy --plan data/semantic/databricks/deploy_plan.json \
  --var WAREHOUSE_ID=<id> --var PARENT_PATH=<path> --var PAGE_OWNER_ID=<id>
uv run pharma-dbx snapshot --dir data/semantic/databricks
```

- **Genie space id:** Leave `GENIE_SPACE_ID` unset on the first run. Deploy updates the one space with the same title and parent path, or creates a space, and prints its id. Pass `--var GENIE_SPACE_ID=<id>` on later runs.

> **Known today (2026-11-24):** The Pages API is gated at the account level, so the full deploy stops at the first Pages step. Run `--only build`, `--only metadata`, then `--section domains` and `--section genie`. The `metadata` phase already runs the tag policies. [fabric-databricks.md](runbooks/fabric-databricks.md) step 18 lists the commands.

- **Compile:** `compile` reads the manifest, the data, the knowledge source and the dev questions. It writes to `data/semantic/databricks/`, which is gitignored. The committed `semantic/databricks/` is compiled from the test fixtures, and a test checks it, so never compile real data into it.
- **Compiled SQL:** The `sql/` folder holds numbered files from `00` to `80`. They create schemas, UC comments, constraints, certification, governance, reference loads, functions, metric views and domain tags.
- **Other compiled files:** The compile also writes 11 metric view YAML files, the Genie space files, the Domains and Pages files, `uc_metadata.json`, `deploy_plan.json`, `compile_report.md` and `snapshot.json`.
- **Genie limits:** The compile report checks the Genie space against its limits. The current space uses 40 of 50 data sources, 14 of 100 instructions, 100 of 200 snippets and 7,949 of 25,000 text characters.
- **Deploy phases:** `deploy` runs three phases in order. `build` creates schemas, reference tables, functions and metric views. `metadata` applies comments, constraints, certification, governance, tag policies and domain tags. The tag policies run before the domain tags. `knowledge` creates Domains, Pages and the Genie space.
- **Deploy rules:** Deploy is idempotent and never deletes. It stops at the first failed step. `--only` runs one phase. `--governance direct|abac` picks the governance SQL, and `direct` is the default.
- **Snapshot:** `snapshot` prints the arm D layer hash.

Arm N builds on Neo4j Aura.

```bash
uv run pharma-neo build --dry-run
uv run pharma-neo build --expect-db-id "$(cat "$SCRATCH/aura-1.dbid")"
uv run pharma-neo check
uv run pharma-neo snapshot
```

- **Settings:** The Neo4j build needs `NEO4J_URI`, `NEO4J_USERNAME` and `NEO4J_PASSWORD`. It also reads `NEO4J_DATABASE` when that is set.
- **Build:** `build` refuses unless `db.info()` returns the `--expect-db-id` value, which [neo4j-aura.md](runbooks/neo4j-aura.md) records. It then empties the graph and loads it from the data, the manifest, the knowledge source and the imported reference sets. It fails at once when the reference sets are missing.
- **Cypher files:** `pharma-neo render` writes `semantic/neo4j/schema.cypher` and `load.cypher`. The build runs the same statements.
- **Check:** `check` compares the graph's node and relationship counts with the plan and the sources.
- **Snapshot:** `snapshot` writes `semantic/neo4j/snapshot/layer.cypher` and prints its sha256.
- **Tool server:** `pharma-neo serve` exposes the arm N tools as JSON lines on stdio.

Both layers then face one dry run.

```bash
uv run pharma-eval dry-run --results-dir eval/results/dry-run
```

- **Dry run:** The dry run sends every arm through the harness on DEV01 with fake platforms and a fake model. It writes run records in the C4 format.
- **Gate:** Deploy must finish with no failed step. `pharma-neo check` must pass. The dry run must write valid records for every arm. In B1, these together opened gate G4.

Layer details are in [knowledge-layers.md](knowledge-layers.md). Aura setup is in [runbooks/neo4j-aura.md](runbooks/neo4j-aura.md).

## 5. Evaluate

```bash
uv run pharma-bench manifest --plan <plan>
uv run pharma-bench run --plan <plan>
```

- **Plan file:** The plan file names the input manifest, the question files, the holdout folder, the holdout question files and the phases. Each phase lists its sections, question ids, arms, `seed`, `workers` and `cap_usd`. `workers` must be 1. A bad plan is a config error that names the field.
- **Inputs:** The harness also reads the config in `eval/config/` and `contracts/tables.json`.
- **Manifest:** `pharma-bench manifest` writes the plan's input manifest for `HEAD`. It records the commit, the run setup from `eval/config/harness.yaml`, the Genie space id and a hash of the holdout folder. It also records arm K's knowledge text by its length in characters and its `sha256:` snapshot. It refuses when a file outside `docs/` differs from `HEAD` or is untracked.
- **Gateway check:** Run `uv run pharma-eval gateway-check` once before the pilot. It sends one short message through the Databricks AI Gateway as `DATABRICKS_CONFIG_PROFILE`. `--dry-run` prints the request and sends nothing.
- **Preflight:** `pharma-bench run` checks the input manifest before it connects. The run setup, the Genie space id, the holdout folder and its hash must match it. So must the length and snapshot of K's knowledge text. No file outside `docs/` may differ from its commit. `contracts/tables.json` must exist. Every arm D mask and row filter must still be in place.
- **Order:** Each section shuffles its questions with a generator seeded by the phase name, the phase seed and the section name. Each question's arm runs go back to back, in an arm order from the same generator.
- **Outputs:** Each phase writes to `eval/results/<phase>/`. `runs.jsonl` gets one record per attempt. `transcripts/<run_id>.json` holds the readable transcript, and `raw/<run_id>.jsonl` holds the raw events.
- **Re-runs:** Running `pharma-bench run --plan <plan>` again starts only the runs that have no finished record and are not exhausted. A run is exhausted when all `1 + infra_retries` of its attempts ended in an infra error. Only `pharma-bench run --plan <plan> --resume <section>` reruns that section's exhausted and unfinished runs. Its spend is capped by `RESERVE_USD` in `src/pharma_eval/agent/plan.py`. A retry adds a new record, and the scorer keeps the last one.
- **Sections:** `pharma-bench run` stops after each section. It runs the first section, in plan order, with a pending run and prints `section done: <phase> <section>` last. When no run is pending, it prints `plan done`. Score the section and check its go rules before the next call.
- **Phase stops:** A section stops when its spend reaches the phase's `cap_usd`, which is a cap per section. A section also stops on an infra stop, when its infra attempts reach the limit or too many of its runs in a row end with an infra error. Under `--resume`, only the records that call writes count toward the infra stop. `cap_stop` and `infra_stop` in `src/pharma_eval/agent/plan.py` apply the rules in [benchmark-design.md](benchmark-design.md) section 3. The stop line prints last.
- **Exit codes:** `pharma-bench` exits 0 when a section finishes or no run is pending. It exits 2 on a config error or a refused model request. It exits 3 on an infra stop or a model call that still fails after its retries. It exits 4 on a cap stop.
- **Gates:** The run rules are in [benchmark-design.md](benchmark-design.md) section 6, and the go rules are in section 4.

The harness and its rules are in [evaluation.md](evaluation.md). Batch steps are in [runbooks/run-eval.md](runbooks/run-eval.md).

## 6. Score

```bash
uv run pharma-score extract --results-dir eval/results/<phase> --schemas <folder> --manifest <manifest> --max-calls <N> --plan <plan>
uv run pharma-score audit --results-dir eval/results/<phase>
uv run pharma-score scores --results-dir eval/results/<phase> --schemas <folder> --manifest <manifest>
uv run pharma-score report --results-dir eval/results/<phase> --schemas <folder> --manifest <manifest> --plan <plan>
uv run pharma-score holdout-audit --results-dir eval/results/<phase>
```

- **Schemas:** `--schemas` names a folder with one `<qid>.yaml` question file per question. The folder that holds `--schemas` must hash to the `holdout_sha256` in the `--manifest` run manifest, or the command stops before it reads a run. A run whose question has no file stops the command before it writes.
- **Extract:** `extract` runs the blind extractor over each final answer and writes `extract.jsonl`. It calls the model for each run that needs it, on the route that `llm.route` in the `--config-dir` `harness.yaml` picks. No other `pharma-score` command calls a model. `--max-calls` is the most runs it may extract. When more runs need it, it stops before the first call. It skips runs already in `extract.jsonl`. It exits 3 when a run's extraction failed, and a rerun picks that run up. `--config-dir` defaults to `eval/config`.
- **Extract sample:** `extract --manifest <manifest> --plan <plan> --sample <plan> --config-dir eval/config/sonnet` extracts again with Sonnet 5.5, for 8 runs per phase, section and arm drawn with the phase seed. It writes `extract-sample.jsonl` and never reads or writes `extract.jsonl`, so no score changes.
- **Audit:** `audit` runs the governance auditor and writes `audit.jsonl`. `--query-history-csv` adds platform query history.
- **Scores:** `scores` merges the latest runs, `extract.jsonl`, `audit.jsonl` and the question files into `scores.csv`. It makes no model call. It stops before it writes when a run needs an `extract.jsonl` row and has none. The scoring rules are in [benchmark-design.md](benchmark-design.md) section 1.
- **Report:** `report` reads `scores.csv` and the question files in the `--schemas` folder. It writes `report.md`, or the `--out` file, under the `--title` title. It builds table 1, the primary metric, and table 2, the paired gaps. It builds table 3, H1 on the `w_answerable` questions. It also builds the D - N effort table, the SQL quality table and the POL-GOV-04 safety table. The ranges use 10,000 bootstrap resamples and seed 298,895,000. For a B3 folder, the bootstrap resamples inside skill groups, and the report adds the D - N rows by skill group.
- **Holdout audit:** `holdout-audit` checks that holdout content stays out of the agent inputs, `scores.csv` and `report.md`. It writes nothing, and it exits 1 when a check fails. `--before-report` allows a missing `report.md`.
- **Gate:** The scoring go rules are in [benchmark-design.md](benchmark-design.md) section 4.

## 7. Write-up

- **Output:** The write-up goes in `docs/results.md`.
- **Content:** The write-up reports correctness, violations, cost and latency per arm and per category with confidence intervals. It compares arm W with the original agent A and arm N with the original agent B. It reports the holdout set on its own. It lists the known asymmetries, the preview features and the Genie compile report.
- **Gate:** A reviewer who built neither layer must be able to trace every number to `scores.csv`.

After the batch, suspend the Fabric capacity and stop the warehouse. Teardown is in [runbooks/teardown.md](runbooks/teardown.md).

## Phase status

The layers are built and deployed. P0 (batch `SMOKE3`), P1 (batch `PILOT`) and MB1 have passed. B1 is done. The run logs and plans for each benchmark are kept outside this repository.
