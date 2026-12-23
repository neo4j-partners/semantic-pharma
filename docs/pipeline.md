# Pipeline

The pipeline turns one random seed into data, answer keys and two semantic layers. The evaluation library then compares agent arms on them. Each stage writes files that the next stage reads. A gate sits between stages, and the next stage starts only after its gate passes. Every command runs from the repo root with `uv run`.

- **Arm W:** Arm W gives the agent the warehouse and its base tools.
- **Arm K:** Arm K adds the knowledge files to the prompt as text.
- **Arm D:** Arm D adds the Databricks semantic layer tools.
- **Arm N:** Arm N adds the Neo4j Aura graph tools.
- **Arm G:** Arm G asks Genie only.
- **Manifest hash:** The manifest hash names one exact dataset. Load logs and golden answer files carry it, so a mismatch shows that two outputs came from different data.

The `supply_demo` foreign catalog over OneLake is open to every arm. The system design is in [architecture.md](architecture.md). The two semantic layers are in [knowledge-layers.md](knowledge-layers.md). The scoring method is in [evaluation.md](evaluation.md).

| Stage | Main command | Writes to |
| --- | --- | --- |
| Generate | `pharma-data generate` | `data/`, `eval/golden/` |
| Load and verify | `pharma-load` | Databricks `pharma_demo`, Fabric `SUPPLY_DEMO.dbo`, `data/load-logs/` |
| Compile knowledge | `pharma-knowledge` | `contracts/tables.json`, `semantic/shared/knowledge/reference/` |
| Build layers | `pharma-dbx deploy`, `pharma-neo build` | Databricks UC and Genie, Neo4j Aura |
| Evaluate and score | No command runs the full comparison today | |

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
- **Gate:** The `tests/pharma_data` suite must pass. It checks the 43 tables, seed 42 determinism, every planted trap, every anchor outcome and the golden answers for Q1 to Q14. The infra smoke tests must also pass before the first load.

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
- **Reload warning:** A reload replaces every table, which drops the comments, tags, constraints, masks and row filters that arm D added. Run `uv run pharma-dbx deploy --plan data/semantic/databricks/deploy_plan.json --profile <admin profile> --var WAREHOUSE_ID=<warehouse id> --only metadata` after every reload. The governance preflight refuses a Databricks evaluation run until the masks and row filters are back.
- **Fabric load:** The loader uploads each file to `Files/staging/` with the OneLake DFS API. It loads each table with the Load Schema Table API and then refreshes the SQL endpoint metadata. A sync failure on any table stops the load.
- **Fabric comments:** The Lakehouse cannot store comments. The loader logs one warning for each table with a manifest comment.
- **Verify:** Verify computes the expected values with DuckDB over the parquet. It then checks every table on each platform. Verify checks the data only.
- **Checks:** `exists` finds the table. `types` compares every column type with the manifest. `row_count` compares the row count. `fingerprint` compares the null count, distinct count, min and max of every column. String columns also count leading zeros and dashes. `extra_tables` fails when a schema holds a table the manifest does not list.
- **Foreign catalog:** Verify checks the `supply_demo` foreign catalog through Databricks. A OneLake foreign catalog has no `information_schema`, so verify reads it with `SHOW TABLES` and `DESCRIBE TABLE`. The `matches_lakehouse` check then compares each foreign fingerprint with the Lakehouse fingerprint.
- **Governed skips:** Verify runs as an admin who sees governed values. A table with a row filter skips `row_count` and `fingerprint`. A masked column drops out of its table's fingerprint. Verify reports these as skipped. Today that covers the `ic_goal` row filter and the `pathpt_lvl.pat_key` mask.
- **Waits:** The Lakehouse endpoint and the foreign catalog can lag a fresh load by minutes. Verify retries their checks every 15 seconds for up to 600 seconds. `--poll-seconds` and `--wait-seconds` change these values.
- **Outputs:** Each command writes a JSON log with the manifest hash to `data/load-logs/`. Verify exits 0 when every check passes, 1 when a check fails and 2 on a config error.
- **Gate:** `pharma-load verify --platform all` must exit 0.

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
- **Gate:** `validate` must report no errors. `contracts/tables.json` must exist, because the evaluation code reads table comments from it. The reference sets must be imported before the Neo4j build.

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
- **Compile:** `compile` reads the manifest, the data, the knowledge source and the dev questions. It writes to `data/semantic/databricks/`, which is gitignored. The committed `semantic/databricks/` is compiled from the test fixtures, and a test checks it, so never compile real data into it.
- **Compiled SQL:** The `sql/` folder holds numbered files from `00` to `80`. They create schemas, UC comments, constraints, certification, governance, reference loads, functions, metric views and domain tags.
- **Other compiled files:** The compile also writes 11 metric view YAML files, the Genie space files, the Domains and Pages files, `uc_metadata.json`, `deploy_plan.json`, `compile_report.md` and `snapshot.json`.
- **Genie limits:** The compile report checks the Genie space against its limits.
- **Deploy phases:** `deploy` runs three phases in order. `build` creates schemas, reference tables, functions and metric views. `metadata` applies comments, constraints, certification, governance, tag policies and domain tags. The tag policies run before the domain tags. `knowledge` creates Domains, Pages and the Genie space.
- **Deploy rules:** Deploy is idempotent and never deletes. It stops at the first failed step. `--only` runs one phase. `--governance direct|abac` picks the governance SQL, and `direct` is the default.
- **Snapshot:** `snapshot` prints the arm D layer hash.

> **Known on 2026-11-24:** The Pages API was gated at the account level, so the full deploy stopped at the first Pages step. The workaround is to run `--only build`, `--only metadata`, then `--section domains` and `--section genie`. [fabric-databricks.md](runbooks/fabric-databricks.md) step 18 lists the commands.

Arm N builds on Neo4j Aura.

```bash
uv run pharma-neo build --dry-run
uv run pharma-neo build --expect-db-id "$(cat "$SCRATCH/aura-1.dbid")"
uv run pharma-neo check
uv run pharma-neo snapshot
```

- **Settings:** The Neo4j build needs `NEO4J_URI`, `NEO4J_USERNAME` and `NEO4J_PASSWORD`. It also reads `NEO4J_DATABASE` when that is set.
- **Build:** `build` refuses unless `db.info()` returns the `--expect-db-id` value, which [neo4j-aura.md](runbooks/neo4j-aura.md) records. It then empties the graph and loads it from the data, the manifest, the knowledge source and the imported reference sets. It fails at once when the reference sets are missing.
- **Cypher files:** `semantic/neo4j/schema.cypher` and `load.cypher` are written by hand. The build runs them.
- **Check:** `check` compares the graph's node and relationship counts with the plan and the sources.
- **Snapshot:** `snapshot` writes `semantic/neo4j/snapshot/layer.cypher` and prints its sha256.
- **Tool server:** `pharma-neo serve` exposes the arm N tools as JSON lines on stdio.

**Gate:** Deploy must finish with no failed step, and `pharma-neo check` must pass.

Layer details are in [knowledge-layers.md](knowledge-layers.md). Aura setup is in [runbooks/neo4j-aura.md](runbooks/neo4j-aura.md).

## 5. Evaluate and score

The `pharma_eval` package holds the experiment schema, the LangGraph agent, the extractor, the scorers, the policy audit and the statistics. No console script runs the full multi-arm comparison today. `pharma-candidate` runs two smaller things.

```bash
uv run pharma-candidate --output-dir <new folder> < /dev/null
uv run pharma-candidate --output-dir <new folder> --live databricks --live-config <config.json>
```

- **Offline demo:** The first command runs one synthetic arm W question with a simulated model and no credentials.
- **Live question:** The second command runs the Q1 leg on one warehouse. `eval/config/q1-live.example.json` shows the config.

The steps are in [runbooks/run-eval.md](runbooks/run-eval.md). The scoring and audit rules are in [evaluation.md](evaluation.md). The run rules are in [benchmark-design.md](benchmark-design.md).

After the work is done, suspend the Fabric capacity and stop the warehouse. Teardown is in [runbooks/teardown.md](runbooks/teardown.md).

## Earlier benchmark phases

Phases P0, P1, MB1 and B1 ran in November 2026 on an earlier harness. Commit `8267b0a9` removed that harness and its `pharma-eval`, `pharma-bench` and `pharma-score` commands. The run logs and plans are kept outside this repository.
