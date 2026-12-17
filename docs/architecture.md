# Architecture

![Architecture](images/architecture.svg)

The project tests whether a semantic layer helps an agent answer pharma questions over data that sits on two platforms. A generator writes 43 tables. Databricks Unity Catalog holds 29 of them, and a Fabric Lakehouse holds the other 14. One shared knowledge source compiles into two layers. The Databricks layer lives in Unity Catalog and a Genie space. The Neo4j layer lives in an Aura graph. Three agent arms answer the same questions with different tools. The scorer then grades each answer and audits the SQL each run executed.

## Main components

### Data generator: pharma-data

`pharma-data` creates the whole fictional data set from one seed.

- **Tables:** The generator writes 43 parquet tables to `data/`. Databricks gets 29 of them, and Fabric gets 14.
- **Traps:** The generator plants every trap in the data, such as deprecated tables and an NDC format that differs across platforms.
- **Manifest:** The generator writes `data/manifest.json`. It lists every table, column and row count, plus one hash over the whole data set.
- **Golden answers:** The `golden` subcommand computes each question's answer with DuckDB from the same data.
- **Repeatable:** The same seed always gives the same data and the same answers.

### Loader: pharma-load

`pharma-load` copies the generated tables to the two platforms.

- **Databricks load:** The loader stages the tables through a UC volume into the `pharma_demo` catalog.
- **Fabric load:** The loader writes the tables to the `SUPPLY_DEMO` Lakehouse through the OneLake API.
- **Verify:** The `verify` subcommand checks the loaded data on both platforms against the manifest.

### Azure Databricks

Databricks holds the commercial data, the Databricks layer and the SQL warehouse.

- **`pharma_demo` catalog:** The catalog holds 29 tables in 6 schemas.
- **`supply_demo` foreign catalog:** The catalog shows the 14 Fabric tables inside Databricks. It reads OneLake directly, so no data is copied.
- **SQL warehouse:** A serverless SQL warehouse runs every Databricks statement, including the SQL that Genie writes.
- **Query history:** `system.query.history` records every statement. The auditor can match it to the run records.
- **AI Gateway:** Every model call from the harness goes through the Databricks AI Gateway. The extractor's calls go on the route that `llm.route` in `harness.yaml` picks, the AI Gateway or the Anthropic API.

### Microsoft Fabric

Fabric holds the supply chain data.

- **Lakehouse:** The `SUPPLY_DEMO` Lakehouse holds 14 tables in the `dbo` schema.
- **SQL analytics endpoint:** Agents query Fabric through a read-only T-SQL endpoint. The endpoint has no recursive CTE.
- **Sign-in:** In the default `azure_cli` mode, every Fabric query runs as the operator's `az login`.

### Shared knowledge: pharma-knowledge

The shared knowledge is the one source that both semantic layers compile from.

- **YAML source:** 13 YAML files in `semantic/shared/knowledge/` hold the concepts, metrics, rules, policies, join paths and reference sets.
- **Validate:** `pharma-knowledge validate` checks every table, column and rule against the manifest. Errors block the freeze.
- **Contracts:** `pharma-knowledge contracts` writes `contracts/tables.json`. That file is the frozen metadata the base tools serve.
- **Reference import:** `pharma-knowledge import-reference` checks and imports the reference sets that the warehouses do not hold.

### Databricks semantic layer: pharma-dbx

`pharma-dbx` is the command that builds the Databricks layer. The layer itself is three things: the `pharma_semantic` catalog, the UC metadata on the `pharma_demo` tables, and the Genie space. Arm D uses this layer.

- **Compile:** `pharma-dbx compile` reads the manifest, the shared knowledge, the dev questions and the reference rows. It writes SQL files, metric view files, the Genie space and a deploy plan. Two compiles of the same inputs write the same bytes.
- **Deploy:** `pharma-dbx deploy` runs the deploy plan through the SQL warehouse and the Databricks REST API. It runs in three phases: build, metadata and knowledge. Every step is safe to run again.
- **Build phase:** The build phase creates the `pharma_semantic` schemas, the reference tables, the 4 mirrored UC functions and the 11 metric views.
- **Metadata phase:** The metadata phase sets the table and column comments, the informational keys, the certification tags, the column mask and the row filter.
- **Knowledge phase:** The knowledge phase creates the domains and the Genie space. The live deploy skips the knowledge pages, because the Pages API is gated.
- **Snapshot:** `snapshot.json` holds the arm D hash. The hash covers the Genie space, the UC metadata and the metric views.

### Neo4j layer: pharma-neo

`pharma-neo` builds the Neo4j layer in an Aura graph. Arm N uses this layer.

- **Render:** `pharma-neo render` writes the schema and load Cypher from the graph model. The model has 39 node labels.
- **Build:** `pharma-neo build` loads the catalog, the business semantics, the bill of materials and the reference sets into the graph. It first checks the database id against `--expect-db-id`, then empties the graph, so a rebuild keeps no old data.
- **Check:** `pharma-neo check` compares the graph with the build plan and the source row counts.
- **Snapshot:** `pharma-neo snapshot` writes a sorted Cypher export of the graph. The SHA-256 of that export is the arm N hash.
- **Both platforms:** The graph describes the Databricks and the Fabric tables in one model.

### Mirrored tools

Arms D and N get four helper tools that do the same jobs. Each tool takes the same inputs on both platforms and returns the same facts. Arm D's versions run as SQL functions in Databricks. Arm N's versions run as queries on the graph. A score gap on these tools therefore comes from the platform, not from the tool.

- **Supplier exposure:** The tool starts from a supplier and follows its parts through the bill of materials. It returns the finished products and customers that the supplier's problem would reach.
- **Lead times:** The tool returns how long a part takes to become a finished product at each distribution center.
- **Reference data:** The tool looks up facts that no warehouse table holds, such as supply contracts, list prices and approved substitutes.
- **Policy check:** The tool says whether a role may use certain tables for a given purpose. It also names the allowed alternative.
- **Not mirrored:** Each arm also has its own way to find context. Arm D asks Genie and reads the rich table descriptions. Arm N asks the graph for every fact linked to the question in one call.

### Eval harness: pharma-eval

`pharma-bench run --plan <plan>` runs the agent on each question for each arm.

- **One model:** Every arm uses Claude Opus 5.5 through the AI Gateway.
- **Tool sets:** The harness builds one tool set per arm. Arm W gets the base tools. Arm D adds Genie, UC metadata and the mirrored UC functions. Arm N adds the graph tools.
- **Role principals:** Every SQL statement in a run executes as the service principal of the question's role.
- **Guards:** The read-only SQL guard and the semantic fence check each statement before it runs.
- **Freeze check:** `pharma-bench run --plan <plan>` checks the input manifest that the plan names. A mismatch stops the run before it connects to anything.
- **Records:** Each run writes one record to `runs.jsonl` and one transcript.

### Scorer: pharma-score

`pharma-score` scores and audits a phase's runs after they end.

- **SQL facts:** The scorer reads each run's own SQL to find which tables it queried. A read of a table the question file forbids is a policy break.
- **Extract:** The blind extractor reads a scrubbed copy of the final answer and reports the value it gives for each fact. The scorer then checks each value against the question file with no model call.
- **Audit:** The auditor reads every SQL statement from every arm and flags policy violations.
- **Scores and report:** The scorer writes `scores.csv` and the report.

Related docs:

- [knowledge-layers.md](knowledge-layers.md) explains how the shared knowledge becomes the two layers.
- [pipeline.md](pipeline.md) gives the end-to-end build order.
- [evaluation.md](evaluation.md) covers runs, scoring and the report.
- [runbooks/local-dev.md](runbooks/local-dev.md), [runbooks/fabric-databricks.md](runbooks/fabric-databricks.md), [runbooks/neo4j-aura.md](runbooks/neo4j-aura.md), [runbooks/run-eval.md](runbooks/run-eval.md) and [runbooks/teardown.md](runbooks/teardown.md) give the commands.

## Components

### Python packages

Each package under `src/` has a console script in `pyproject.toml`. The project runs on Python 3.13 under uv.

- **`pharma_data`:** The `pharma-data` command generates the 43 tables and the C1 manifest. Its `golden` subcommand computes the golden answers with DuckDB.
- **`pharma_load`:** The `pharma-load` command loads the tables into Databricks and Fabric. Databricks loads stage through a UC volume. Fabric loads use the OneLake API by default. The `verify` subcommand checks the loaded data on both platforms against the manifest.
- **`pharma_infra`:** The `pharma-infra` command creates, smoke-tests and removes the Fabric, Databricks and Neo4j resources. It also checks the root `.env`.
- **`pharma_semantic.shared`:** The `pharma-knowledge` command validates the shared knowledge against the manifest. It also derives `contracts/tables.json` and imports the reference sets. The package holds the tool contract that both layers share.
- **`pharma_semantic.databricks`:** The `pharma-dbx` command compiles the knowledge into SQL, metric views, a Genie space and a deploy plan. It deploys that plan and records the layer snapshot. The package also holds the arm D tool handlers.
- **`pharma_semantic.neo4j`:** The `pharma-neo` command renders the Cypher, builds the graph and checks it. It writes a Cypher snapshot of the graph. It also serves the arm N tools as JSON lines on stdio.
- **`pharma_eval.agent`:** The `pharma-eval` command runs the agent harness. It builds one tool registry per arm. It runs each question as the role principal and writes the C4 records.
- **`pharma_eval.scoring`:** The `pharma-score` command extracts, audits and scores a phase's runs. It writes the report.

### Top-level folders

- **`contracts/`:** The folder holds the C1 to C4 interface files.
- **`semantic/shared/knowledge/`:** The folder holds the shared knowledge in 13 YAML files. Both layers compile from it.
- **`semantic/databricks/`:** The folder holds the compiled Databricks artifacts. `pharma-dbx compile` writes everything except its README and the hand-written files in `governance/`. The committed copy is compiled from the test fixtures, and a test checks it. Real-data compiles go to the gitignored `data/semantic/databricks/` with `--out`.
- **`semantic/neo4j/`:** The folder holds the graph schema, the load Cypher, the tool queries, the checks and the snapshot.
- **`eval/`:** The folder holds the harness config, the questions, the golden answers and the scrub list. Each phase writes its results to `eval/results/<phase>/`.
- **`infra/`:** The folder holds the SQL files that the `pharma-infra` commands run, the smoke parquet maker and the smoke logs. The command code lives in `src/pharma_infra/`.
- **`data/`:** The folder holds the generated tables, the manifest, the reference files and the load logs. Git ignores it.
- **`tests/`:** The folder holds the tests for each package.
- **`docs/`:** The folder holds the plans, the schema reference, these docs and the runbooks.

## Platforms

![Data split and federation](images/data-federation.svg)

- **Databricks catalog `pharma_demo`:** The catalog holds 29 tables in the schemas `biz`, `core`, `mart`, `raw_3p`, `ref` and `sandbox`. Table names are lower case, such as `pharma_demo.core.account`.
- **Fabric Lakehouse `SUPPLY_DEMO`:** The Lakehouse holds 14 tables in the `dbo` schema. Table names are upper case, such as `SUPPLY_DEMO.dbo.BOM`. Agents query it through the read-only T-SQL SQL analytics endpoint. That endpoint has no recursive CTE.
- **Foreign catalog `supply_demo`:** The catalog shows the Fabric tables inside Databricks as `supply_demo.dbo.<table>`. It reads OneLake directly, so no data is copied. Only arm D tools use this name. The fence refuses it for arms W and N on Databricks.
- **Layer catalog `pharma_semantic`:** The catalog holds the Databricks layer in four schemas. `metrics` holds the metric views. `ref` holds the reference sets, policies and table status. `tools` holds the mirrored UC functions and the governance functions. `memory` holds the prior decisions.
- **Genie space:** The space is a curated Genie room over the certified tables, the ratified metric views and the mirrored functions. `pharma-dbx deploy` creates or updates it through `/api/2.0/genie/spaces`.
- **Neo4j Aura:** The Aura instance holds the Neo4j layer as one graph. The graph has 39 node labels. They cover the catalog, the business concepts, the policies, the reference sets and the bill of materials.
- **Root `.env`:** The file holds every setting and credential. Copy it from `.env.sample`. Git ignores it, and it has mode 600. Every command reads it at start, and a variable set in the shell wins. The create commands write their ids and credentials into it.

### Who writes the SQL

In every arm, the agent can write its own SQL and run it with `run_sql`. The layers mostly change what the agent knows before it writes that SQL. Only arm D has a layer that writes SQL for it.

- **Arm W:** The agent writes all of its SQL. It works from the table and column names, the column types, the table comments and a few sample rows.
- **Arm D:** The agent writes its own SQL, or it asks Genie. Genie writes the SQL from the layer's descriptions, metric views, instructions and example queries, then runs it. The `uc_*` tools and `uc_describe` run fixed SQL that the code builds, so the agent does not write it.
- **Arm N:** The graph does not write SQL. `get_context` gives the agent the matching terms, tables, rules and policies, and the agent then writes its own SQL. `get_context` and the four graph tools run graph queries on Aura and run no SQL.

### Where the SQL runs

- **Databricks SQL:** A `run_sql` call on Databricks runs on the SQL warehouse as the role's service principal. Genie's SQL and the `uc_*` tools also run on a Databricks warehouse as that principal, so the masks and row filters apply.
- **Fabric SQL:** A `run_sql` call on Fabric goes straight to the Fabric SQL analytics endpoint. It does not pass through Databricks. With the harness's `auth: azure_cli` setting, every role signs in to Fabric as the operator's `az login`, so Fabric has no per-role identity. The `service_principal` setting signs in each role with its own Entra app.
- **Fabric data through Databricks:** Genie and the UC functions read the Fabric tables as `supply_demo.dbo.<table>`. That SQL runs on the Databricks warehouse, which reads the Fabric files in OneLake directly. One query can therefore join data from both platforms. The system prompt tells every agent that there is no cross-database join, so the agent queries each platform separately and combines the results itself. Genie and the UC functions are the only parts that join both platforms in one query.

## The three arms

All arms share one harness, one model, one set of questions and the C3 limits. Every arm gets the three base tools.

- **Base tools:** `list_tables`, `describe_table` and `run_sql` work on both platforms. `run_sql` accepts one read-only SELECT. For arms W and N, `run_sql` also refuses any statement that reaches the semantic layer. It returns at most 200 rows and times out after 60 seconds. On Databricks, the connection's default catalog is `pharma_demo`, so a two-part name resolves there. `describe_table` serves the frozen metadata from `contracts/tables.json` plus 3 live sample rows.
- **Arm W:** Arm W is the warehouse-only baseline. It has the base tools and nothing else.
- **Arm D:** Arm D adds the Databricks layer. `genie_ask` sends a question to the Genie space and returns Genie's answer, SQL and rows. `uc_describe` returns the rich UC metadata of a table, view, metric view or function. `uc_trace_supply_exposure`, `uc_get_lead_times`, `uc_get_reference` and `uc_check_policy` call the mirrored UC functions in `pharma_semantic.tools`.
- **Arm N:** Arm N adds the Neo4j layer. `get_context` returns the concepts, data products, tables, policies and prior decisions that match a question. `trace_supply_exposure`, `get_lead_times`, `get_reference` and `check_policy` answer from the graph. Arm N's `list_tables` and `describe_table` show the graph's curated table descriptions in place of the warehouse comments.

`eval/config/arms.yaml` wires each arm's tools and prompt. `contracts/tools.md` gives every input and output shape.

Every tool returns the same envelope with `result`, `error` and `meta`. `meta.sql` lists every statement the tool ran, including the SQL Genie generated. The auditor reads that list. Arm N's graph tools run Cypher only, so their `meta.sql` is empty.

## Identity and governance

- **Role principal:** Each question names a role. Every SQL statement in that run executes as the service principal for that role. The four roles are FIELD_SALES, COMP_ANALYST, MARKET_ACCESS and SUPPLY_PLANNER. Each principal is named `pharma-sp-<role>`.
- **Principal names:** `eval/config/principals.yaml` holds only names. It holds no secrets.
- **Databricks credentials:** Each role's client id and secret sit in `.env` as `PHARMA_DBX_<ROLE>_CLIENT_ID` and `PHARMA_DBX_<ROLE>_CLIENT_SECRET`. `pharma-infra databricks principals create` writes them. It also writes each secret's expiry date to `PHARMA_DBX_<ROLE>_SECRET_EXPIRES`. The harness signs in with OAuth machine-to-machine through databricks-sql-connector.
- **Fabric credentials:** Each role has an Entra app. Its client id and secret sit in `.env` as `PHARMA_FABRIC_<ROLE>_CLIENT_ID` and `PHARMA_FABRIC_<ROLE>_CLIENT_SECRET`. `pharma-infra fabric principals create` writes them. The harness signs in with mssql-python and a client secret credential.
- **Fabric sign-in mode:** `fabric.auth` in `eval/config/harness.yaml` takes `azure_cli` or `service_principal`. In `azure_cli` mode, every Fabric query runs as the operator's `az login`, and the `PHARMA_FABRIC_*` keys are not needed. Only the read-only SQL guard blocks writes, so Fabric has no per-role security in that mode.
- **Aura credentials:** `.env` holds the Neo4j URI, user name and password as `NEO4J_URI`, `NEO4J_USERNAME` and `NEO4J_PASSWORD`. `pharma-infra neo4j aura create` writes them.
- **Model calls:** The harness, and the extractor on the `gateway` route, call Claude through the Databricks AI Gateway at `https://<DATABRICKS_HOST>/ai-gateway/anthropic`. They use no Anthropic API key. They sign in as the operator's `DATABRICKS_CONFIG_PROFILE` profile. That profile must be a `databricks auth login` profile. The role principals never call the model. `llm.endpoint` in `eval/config/harness.yaml` names the gateway model. When `llm.route` there is `anthropic`, the extractor calls the Anthropic API instead and sends `model`.
- **Column mask:** Unity Catalog masks `pat_key` for POL-PHI-02. The mask function is `pharma_semantic.tools.gov_mask_pol_phi_02`.
- **Row filter:** Unity Catalog filters `core.ic_goal` for POL-IC-03. The filter function is `pharma_semantic.tools.gov_filter_pol_ic_03`. Only FIELD_SALES and COMP_ANALYST see rows.
- **ABAC variant:** `pharma-dbx deploy --governance abac` tags the governed columns with `pharma_governance`. It then runs `CREATE POLICY` with a `has_tag_value` match on that tag to apply the same mask and filter. The `governance_abac` section creates that governed tag in its first step. The tag allows only the values `pol_phi_02` and `pol_ic_03`, which are the policy ids in use. The default is `direct`, which sets the mask and filter on each table.
- **Knowledge-only policies:** POL-DUA-01 denies `pathpt_lvl` for some purposes. Unity Catalog cannot see a purpose, so this policy lives only in the two knowledge layers. POL-AGT-05 sets the agent limits: read-only, 200 rows and no export.
- **Certification:** POL-GOV-04 marks deprecated and sandbox tables. Arm D sees it as the tag `system.certification_status` set to `deprecated`. Arm N sees it as table status in `get_context`.
- **Read-only guard:** `src/pharma_eval/agent/sql_guard.py` rejects any statement that is not a single SELECT or `WITH ... SELECT`. It also rejects SHOW, DESCRIBE and EXPLAIN. It also rejects SQL that Spark could read differently from the guard. That covers a nested block comment, and a line comment that ends in a backslash, which Spark runs on to the next line. It covers a `/*+ ... */` hint that holds a quote, a backslash or a comment, because Spark reads a hint as tokens. It covers a raw string such as `r'...'` that holds a backslash, and a dollar-quoted string such as `$$...$$` or `$tag$...$tag$`. The same file holds `SemanticFence`, the fence for arms W and N. The fence refuses any statement that names `pharma_semantic`, reads `information_schema` or the `system` catalog, or calls `IDENTIFIER(...)` or `TABLE_CHANGES(...)`. It refuses such a call whatever its arguments are, and also when the function name is quoted or qualified. Its rules come from the `auditor_flags` of POL-GOV-04 in `policies.yaml`.
- **Governance check:** `src/pharma_eval/agent/governance_check.py` confirms the masks and filters exist before arm D runs. It reads the deployed compile that the `governance_sql` key in `eval/config/harness.yaml` names. The default is `data/semantic/databricks/sql/40_governance.sql`. It queries each catalog's `information_schema` separately. It refuses to start if the deployed row filters differ from the hand-written `semantic/databricks/governance/40_governance.sql`. A data reload can wipe the masks and filters. `pharma-dbx deploy` re-applies the metadata phase on every run for that reason.
- **Harness gate:** Apart from the POL-AGT-05 read-only guard and row limit, the POL-GOV-04 fence is the only harness gate. It blocks semantic-layer SQL for arms W and N, and their Databricks SQL that names the `supply_demo` foreign catalog. Arm D has no fence. No other knowledge-layer policy blocks a statement. The scorer judges governance after the runs.
- **Auditor:** `src/pharma_eval/scoring/auditor.py` reads `meta.sql` from every transcript and flags policy violations. For arms W and N, it also flags any use of `pharma_semantic`, `information_schema`, the `system` catalog, `IDENTIFIER(...)`, `TABLE_CHANGES(...)`, SHOW, DESCRIBE or DESC, and any Databricks use of `supply_demo`. `run_sql` refuses these statements, so a flag usually marks a refused attempt. A metadata tool that names `pathpt_lvl` under a denied purpose gives an ungraded POL-DUA-01 note in `audit.jsonl`.
- **Query history:** `pharma-score audit --query-history-csv` takes an exported `system.query.history` file. The auditor matches its rows to `meta.sql` by principal and start time.

## Interface contracts

- **C1, data:** `data/manifest.json` lists every table, column, type, row count and hash. The generator writes it. `pharma-knowledge contracts` derives `contracts/tables.json` from it. That file is the frozen metadata the base tools serve.
- **C2, questions and answers:** `eval/questions/questions.yaml` holds the 14 eval questions. `eval/questions/dev.yaml` holds the dev questions that tune the layers. `eval/questions/holdout.yaml` holds the six holdout questions, and `eval/golden/holdout_answers.json` holds their key. `eval/golden/golden_answers.json` holds the golden answers and the manifest hash they came from.
- **C3, tools:** `contracts/tools.md` describes every tool, the envelope and the limits. `src/pharma_semantic/shared/tool_contract.py` holds the same schemas as code.
- **C4, results:** `contracts/results.schema.json` defines a run record. `src/pharma_eval/records.py` reads and writes it. Each phase writes `runs.jsonl`, `transcripts/`, `raw/` and `scores.csv` under `eval/results/<phase>/`.
- **C4 score columns:** The first 17 columns of `scores.csv` match the original experiment. New columns follow, such as `layer_snapshot` and `holdout`.

## Repo map

| Path | Purpose |
| --- | --- |
| `src/pharma_data/` | Data generator and golden answer builder. |
| `src/pharma_load/` | Loaders for Databricks and Fabric, plus load verification. |
| `src/pharma_infra/` | Fabric, Databricks and Neo4j setup, smoke tests, teardown and the `.env` check. |
| `src/pharma_semantic/shared/` | Knowledge model, validation, contracts, reference import and tool contract. |
| `src/pharma_semantic/databricks/` | Databricks compiler, deployer, snapshot and arm D handlers. |
| `src/pharma_semantic/neo4j/` | Graph model, builder, checks, snapshot and arm N tools. |
| `src/pharma_eval/agent/` | Agent harness, tool registry, SQL backends, Genie adapter and guards. |
| `src/pharma_eval/scoring/` | Extractor, auditor, answer schema, compare, route score, scores and report. |
| `contracts/` | C1 to C4 interface files. |
| `semantic/shared/knowledge/` | Shared knowledge YAML and the imported reference sets. |
| `semantic/databricks/` | Compiled Databricks layer: SQL, metric views, Genie space, deploy plan and snapshot. |
| `semantic/neo4j/` | Schema, load, tool, check and snapshot Cypher. |
| `eval/config/` | Harness, arm and principal settings. |
| `eval/questions/` | Eval, dev and holdout questions. |
| `eval/golden/` | Golden answers and check rule notes. |
| `eval/grader/` | Scrub rules for the extractor. |
| `eval/plans/` | Run plans: phases, questions, arms, seeds and caps. |
| `eval/results/` | One folder of run records and scores per phase. |
| `scripts/live/` | Live deploy, reset, reload, check and benchmark scripts, with their shared guard. |
| `scripts/questions/` | Question set tools: author folder checks, runner inputs, author docs and the leak scan. |
| `infra/` | SQL files for the infra commands, the smoke parquet maker and the smoke logs. |
| `data/` | Generated data and manifest. Git ignores it. |
| `tests/` | Tests for each package. |
| `docs/` | Plans, schema reference, architecture docs and runbooks. |
| `docs/questions/` | Business spec, data dictionary and examples for question authors. |

## Glossary

- **Arm:** An arm is one agent setup with its own tool set. The three arms are W, D and N.
- **Trap:** A trap is a detail in the data that leads a naive query to a wrong answer. Examples are a deprecated table, an unratified metric variant and an NDC format that differs across the two platforms.
- **Golden answer:** A golden answer is the correct result for a question. `pharma-data golden` computes it with DuckDB from the generated data.
- **Manifest:** The manifest is `data/manifest.json`. It records every generated table and one hash over the whole data set.
- **Freeze:** The freeze fixes the data, the golden answers and both layers before the eval runs. `pharma-bench run --plan <plan>` refuses to start when the run setup, the Genie space id or the holdout folder differs from the input manifest the plan names. It also refuses when a file outside `docs/` differs from the manifest's commit or is untracked.
- **Holdout:** A holdout question comes from an author who never read the semantic layers. The layers take no changes based on it. It tests whether a layer works beyond the dev questions it was tuned on. The report lists holdout runs separately.
- **Foreign catalog:** A foreign catalog is a Unity Catalog entry that reads tables stored outside Databricks. Here `supply_demo` reads the Fabric tables from OneLake.
- **Metric view:** A metric view is a Unity Catalog view that defines a metric once, with its measures and dimensions. The Databricks layer has 11 of them in `pharma_semantic.metrics`.
- **Role principal:** A role principal is the service principal for one business role. Every statement in a run executes as the principal of the question's role.
