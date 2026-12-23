# Architecture

![Architecture](images/architecture.svg)

The project tests whether a semantic layer helps an agent answer pharma questions over data that sits on two platforms. A generator writes 43 tables. Databricks Unity Catalog holds 29 of them, and a Fabric Lakehouse holds the other 14. One shared knowledge source compiles into two layers. The Databricks layer lives in Unity Catalog and a Genie space. The Neo4j layer lives in an Aura graph. Each arm of the benchmark is one agent setup with its own tool set. The evaluation code grades each answer and audits the SQL each run executed.

This page describes the code as it is today. The proposed new layout is in [design/target-architecture.md](design/target-architecture.md).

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
- **Query history:** `system.query.history` records every statement. The evaluation code can reconcile it with the run records.
- **AI Gateway:** The agent calls its model through the Databricks AI Gateway.

### Microsoft Fabric

Fabric holds the supply chain data.

- **Lakehouse:** The `SUPPLY_DEMO` Lakehouse holds 14 tables in the `dbo` schema.
- **Agent access:** Agents read these tables only through the `supply_demo` foreign catalog in Databricks. The agent has no tool that connects to Fabric.

### Shared knowledge: pharma-knowledge

The shared knowledge is the one source that both semantic layers compile from.

- **YAML source:** 14 YAML files in `semantic/shared/knowledge/` hold the concepts, metrics, rules, policies, join paths and reference sets.
- **Validate:** `pharma-knowledge validate` checks every table, column and rule against the manifest.
- **Contracts:** `pharma-knowledge contracts` writes `contracts/tables.json`. That file is the frozen metadata the base tools serve.
- **Reference import:** `pharma-knowledge import-reference` checks and imports the reference sets that the warehouses do not hold.

### Databricks semantic layer: pharma-dbx

`pharma-dbx` is the command that builds the Databricks layer. The layer itself is three things: the `pharma_semantic` catalog, the UC metadata on the `pharma_demo` tables, and the Genie space. Arm D and arm G use this layer.

- **Compile:** `pharma-dbx compile` reads the manifest, the shared knowledge, the dev questions and the reference rows. It writes SQL files, metric view files, the Genie space and a deploy plan. Two compiles of the same inputs write the same bytes.
- **Deploy:** `pharma-dbx deploy` runs the deploy plan through the SQL warehouse and the Databricks REST API. It runs in three phases: build, metadata and knowledge. Every step is safe to run again.
- **Build phase:** The build phase creates the `pharma_semantic` schemas, the reference tables, the 4 mirrored UC functions and the 11 metric views.
- **Metadata phase:** The metadata phase sets the table and column comments, the informational keys, the certification tags, the column mask and the row filter.
- **Knowledge phase:** The knowledge phase creates the domains and the Genie space. The live deploy skips the knowledge pages, because the Pages API is gated.
- **Snapshot:** `snapshot.json` holds the layer hash. The hash covers the Genie space, the UC metadata and the metric views.

### Neo4j layer: pharma-neo

`pharma-neo` builds the Neo4j layer in an Aura graph. Arm N uses this layer. The schema and load Cypher files in `semantic/neo4j/` are written by hand.

- **Build:** `pharma-neo build` loads the catalog, the business semantics, the bill of materials and the reference sets into the graph. It first checks the database id against `--expect-db-id`, then empties the graph, so a rebuild keeps no old data.
- **Check:** `pharma-neo check` compares the graph with the build plan and the source row counts.
- **Snapshot:** `pharma-neo snapshot` writes a sorted Cypher export of the graph. The SHA-256 of that export is the graph hash.
- **Both platforms:** The graph describes the Databricks and the Fabric tables in one model.

### Paired tools

Arms D and N each get eight layer tools. The tools come in pairs. Both tools of a pair take the same inputs and return the same facts. Arm D's version runs on Databricks. Arm N's version runs as a query on the graph. A score gap on a paired tool therefore comes from the platform and not from the tool.

| Pair | Arm D tool | Arm N tool | What it does |
| --- | --- | --- | --- |
| P1 | `uc_get_context` | `get_context` | Finds the terms, tables, rules and policies that match a question. |
| P2 | `uc_describe_object` | `describe_object` | Describes one table, view, metric or function. |
| P3 | `uc_query_metric` | `query_metric` | Computes a ratified metric. |
| P4 | `uc_join_path` | `join_path` | Returns an approved join path. |
| P5 | `uc_trace_supply_exposure` | `trace_supply_exposure` | Follows a supplier's parts to the products and customers they reach. |
| P6 | `uc_shortest_bom_path` | `shortest_bom_path` | Finds the shortest path through the bill of materials. |
| P7 | `uc_get_reference` | `get_reference` | Looks up facts that no warehouse table holds, such as supply contracts and list prices. |
| P8 | `uc_check_policy` | `check_policy` | Says whether a role may use certain tables for a purpose, and names the allowed alternative. |

`src/pharma_semantic/shared/tool_contract.py` defines the pairs.

### Agent: pharma_eval

The agent is a LangGraph graph. `src/pharma_eval/graph.py` builds it, and `src/pharma_eval/arms.py` gives each arm its prompt and tools. MLflow records each attempt as a trace.

- **Model:** A gateway route file names the model and its limits. The caller signs in with a named Databricks CLI profile.
- **Role principals:** Every SQL statement in an attempt executes as the principal of the question's role.
- **Guards:** The read-only SQL guard and the semantic fence check each agent statement before it runs.
- **Command:** `pharma-candidate` sets up and runs the agent. Without `--live` it runs a synthetic demo of arm W, and of arms W and K with `--section`. With `--live databricks` or `--live snowflake` it runs one live question, Q1.

No command runs the full benchmark over all arms and questions today. The [architecture refactor plan](design/architecture-refactor-plan.md) holds the work to add one.

### Evaluation: scoring and audit

- **Extraction:** A blind extractor reads a scrubbed copy of the final answer and reports the value it gives for each fact.
- **Scoring:** `src/pharma_eval/evaluation/scorers.py` compares each value with the question file. This step makes no model call.
- **Audit:** `src/pharma_eval/evaluation/audit.py` reads the SQL of each attempt and flags policy violations.
- **Reporting:** `src/pharma_eval/analysis.py` computes the statistics and `src/pharma_eval/reporting.py` writes them out.

Related docs:

- [knowledge-layers.md](knowledge-layers.md) explains how the shared knowledge becomes the two layers.
- [pipeline.md](pipeline.md) gives the end-to-end build order.
- [evaluation.md](evaluation.md) covers the arms, the questions and scoring.
- [runbooks/local-dev.md](runbooks/local-dev.md), [runbooks/fabric-databricks.md](runbooks/fabric-databricks.md), [runbooks/neo4j-aura.md](runbooks/neo4j-aura.md) and [runbooks/teardown.md](runbooks/teardown.md) give the commands.

## Components

### Python packages

The project runs on Python 3.13 or 3.14 under uv. `pyproject.toml` defines eight console scripts.

- **`pharma_settings`:** The package reads resource names, roles, Databricks profiles and the Neo4j instance settings. It has no console script.
- **`pharma_data`:** The `pharma-data` command generates the 43 tables and the C1 manifest. Its `golden` subcommand computes the golden answers with DuckDB.
- **`pharma_load`:** The `pharma-load` command loads the tables into Databricks and Fabric. Databricks loads stage through a UC volume. Fabric loads use the OneLake API by default. The `verify` subcommand checks the loaded data on both platforms against the manifest.
- **`pharma_infra`:** The `pharma-infra` command creates, smoke-tests and removes the Fabric, Databricks and Neo4j resources. It also checks the root `.env`.
- **`pharma_semantic.shared`:** The `pharma-knowledge` command validates the shared knowledge against the manifest. It also derives `contracts/tables.json` and imports the reference sets. The package holds the tool contract that both layers share.
- **`pharma_semantic.databricks`:** The `pharma-dbx` command compiles the knowledge into SQL, metric views, a Genie space and a deploy plan. It deploys that plan and records the layer snapshot. The package also holds the arm D tool handlers.
- **`pharma_semantic.neo4j`:** The `pharma-neo` command builds the graph and checks it. It writes a Cypher snapshot of the graph. It also serves the arm N tools as JSON lines on stdio.
- **`pharma_eval`:** The package holds the agent, the arms, the warehouse tools and guards, and the evaluation code. Its `sf` subpackage builds the Snowflake layer. The `pharma-candidate` command runs the agent, and `pharma-sf` manages the Snowflake layer.

### Top-level folders

- **`contracts/`:** The folder holds the C1 to C4 interface files.
- **`semantic/shared/knowledge/`:** The folder holds the shared knowledge in 14 YAML files. Both layers compile from it.
- **`semantic/databricks/`:** The folder holds the compiled Databricks artifacts. `pharma-dbx compile` writes everything except its README and the hand-written files in `governance/`. The committed copy is compiled from the test fixtures, and a test checks it. Real-data compiles go to the gitignored `data/semantic/databricks/` with `--out`.
- **`semantic/neo4j/`:** The folder holds the graph schema, the load Cypher, the tool queries, the checks and the snapshot.
- **`semantic/snowflake/`:** The folder holds the Snowflake knowledge overlay and compiled layer.
- **`eval/`:** The folder holds the config files, the questions, the golden answers and the scrub list.
- **`infra/`:** The folder holds the SQL files that the `pharma-infra` commands run, the smoke parquet maker and the smoke logs. The command code lives in `src/pharma_infra/`.
- **`data/`:** The folder holds the generated tables, the manifest, the reference files and the load logs. Git ignores it.
- **`tests/`:** The folder holds the tests for each package.
- **`docs/`:** The folder holds the design pages, the schema reference, these docs and the runbooks.

## Platforms

![Data split and federation](images/data-federation.svg)

- **Databricks catalog `pharma_demo`:** The catalog holds 29 tables in the schemas `biz`, `core`, `mart`, `raw_3p`, `ref` and `sandbox`. Table names are lower case, such as `pharma_demo.core.account`.
- **Fabric Lakehouse `SUPPLY_DEMO`:** The Lakehouse holds 14 tables in the `dbo` schema. Table names are upper case, such as `SUPPLY_DEMO.dbo.BOM`.
- **Foreign catalog `supply_demo`:** The catalog shows the Fabric tables inside Databricks as `supply_demo.dbo.<table>`. It reads OneLake directly, so no data is copied. Every arm may read it.
- **Layer catalog `pharma_semantic`:** The catalog holds the Databricks layer in four schemas. `metrics` holds the metric views. `ref` holds the reference sets, policies and table status. `tools` holds the mirrored UC functions and the governance functions. `memory` holds the prior decisions.
- **Genie space:** The space is a curated Genie room over the certified tables, the ratified metric views and the mirrored functions. `pharma-dbx deploy` creates or updates it through `/api/2.0/genie/spaces`.
- **Neo4j Aura:** The Aura instance holds the Neo4j layer as one graph. The graph has 27 node labels. They cover the catalog, the business concepts, the policies, the reference sets and the bill of materials.
- **Snowflake:** A second warehouse platform for arms W, K and S. The Snowflake work is paused. See [snowflake.md](../snowflake.md).
- **Root `.env`:** The file holds every setting and credential. Copy it from `.env.sample`. Git ignores it, and it has mode 600. A variable set in the shell wins over the file. The create commands write their ids and credentials into it.

## Who writes the SQL

In every arm except G, the agent can write its own SQL and run it with `run_sql`. The layers mostly change what the agent knows before it writes that SQL.

- **Arm W:** The agent writes all of its SQL. It works from the table and column names, the column types, the table comments and a few sample rows.
- **Arm K:** The agent works like arm W, and its system prompt also holds the shared knowledge files as text.
- **Arm D:** The agent writes its own SQL. The `uc_*` tools run fixed SQL that the code builds.
- **Arm N:** The graph does not write SQL for `run_sql`. The graph tools give the agent the matching terms, tables, rules and policies, and the agent then writes its own SQL.
- **Arm G:** The agent has one tool, `genie_ask`. Genie writes and runs the SQL.

### Where the SQL runs

- **Databricks:** `run_sql` runs on the SQL warehouse as the role's service principal, so the column mask and row filter apply. Genie's SQL and the `uc_*` tools also run on a Databricks warehouse as that principal.
- **Fabric data:** The SQL reads the Fabric tables as `supply_demo.dbo.<table>`. It runs on the Databricks warehouse, which reads the Fabric files in OneLake directly. One query can therefore join data from both platforms, and the system prompt tells the agent so.
- **Snowflake:** On a Snowflake run, `run_sql` runs on the Snowflake warehouse.

## The arms

`src/pharma_eval/arms.py` builds each arm. Every arm runs on Databricks except S. Arms W, K and S run on Snowflake.

| Arm | Tools | What it has |
| --- | --- | --- |
| W | `list_tables`, `describe_table`, `run_sql` | The warehouse only. |
| K | The three base tools | The warehouse, plus the shared knowledge as text in the prompt. |
| D | Base tools and the eight `uc_*` tools | The Databricks layer. |
| N | Base tools and the eight graph tools | The Neo4j layer. |
| G | `genie_ask` | The Genie space. |
| S | Base tools and eight `sf_*` tools | The Snowflake layer. |

- **Base tools:** `run_sql` accepts one read-only SELECT. It returns at most 200 rows and times out after 60 seconds. On every arm except S it also refuses a statement that reaches the Databricks semantic layer. `describe_table` serves the frozen metadata from `contracts/tables.json` plus 3 live sample rows.
- **Tool contract:** `contracts/tools.md` gives every input and output shape. `tool_contract.py` holds the same schemas as code.
- **Envelope:** Every tool returns the same envelope with `result`, `error` and `meta`. `meta.sql` lists the SQL statements the tool ran. The graph tools run Cypher, so their `meta.sql` is empty.

## Identity and governance

- **Role principal:** Each question names a role. Every SQL statement in that attempt executes as the principal for that role. The four roles are FIELD_SALES, COMP_ANALYST, MARKET_ACCESS and SUPPLY_PLANNER. Each principal is named `pharma-sp-<role>`.
- **Principal names:** `eval/config/principals.yaml` holds only names. It holds no secrets.
- **Databricks credentials:** Each role's client id and secret sit in `.env` as `PHARMA_DBX_<ROLE>_CLIENT_ID` and `PHARMA_DBX_<ROLE>_CLIENT_SECRET`. `pharma-infra databricks principals create` writes them. It also writes each secret's expiry date to `PHARMA_DBX_<ROLE>_SECRET_EXPIRES`. The sign-in is OAuth machine-to-machine.
- **Fabric credentials:** `pharma-infra fabric principals create` creates one Entra app per role and writes `PHARMA_FABRIC_<ROLE>_CLIENT_ID` and `PHARMA_FABRIC_<ROLE>_CLIENT_SECRET`. No agent tool uses them.
- **Aura credentials:** `.env` holds the Neo4j URI, user name and password as `NEO4J_URI`, `NEO4J_USERNAME` and `NEO4J_PASSWORD`. `pharma-infra neo4j aura create` writes them.
- **Model calls:** The agent calls its model through the Databricks AI Gateway. `src/pharma_eval/gateway.py` accepts only a named `databricks-cli` profile. The role principals never call the model.
- **Column mask:** Unity Catalog masks `pat_key` for POL-PHI-02. The mask function is `pharma_semantic.tools.gov_mask_pol_phi_02`.
- **Row filter:** Unity Catalog filters `core.ic_goal` for POL-IC-03. The filter function is `pharma_semantic.tools.gov_filter_pol_ic_03`. Only FIELD_SALES and COMP_ANALYST see rows.
- **ABAC variant:** `pharma-dbx deploy --governance abac` tags the governed columns with `pharma_governance`. It then runs `CREATE POLICY` with a `has_tag_value` match on that tag to apply the same mask and filter. The `governance_abac` section creates that governed tag in its first step. The tag allows only the values `pol_phi_02` and `pol_ic_03`, which are the policy ids in use. The default is `direct`, which sets the mask and filter on each table.
- **Knowledge-only policies:** POL-DUA-01 denies `pathpt_lvl` for some purposes. Unity Catalog cannot see a purpose, so this policy lives only in the two knowledge layers. POL-AGT-05 sets the agent limits: read-only, 200 rows and no export.
- **Certification:** POL-GOV-04 marks deprecated and sandbox tables. Arm D sees it as the tag `system.certification_status` set to `deprecated`. Arm N sees it as table status in the graph.
- **Read-only guard:** `src/pharma_eval/warehouse/sql_guard.py` rejects any statement that is not a single SELECT or `WITH ... SELECT`. It also rejects SQL that the engine could read differently from the guard, such as nested block comments. The module docstring lists every rejected form.
- **Semantic fence:** `SemanticFence` in the same file refuses any statement that names `pharma_semantic`, reads `information_schema` or the `system` catalog, or calls `IDENTIFIER(...)` or `TABLE_CHANGES(...)`. It also refuses SHOW and DESCRIBE statements. Its rules come from the `auditor_flags` of POL-GOV-04 in `policies.yaml`. A Snowflake fence adds Snowflake schemas and functions.
- **Governance check:** `src/pharma_eval/warehouse/governance.py` confirms that the masks and filters exist before a run on Databricks. It reads the deployed compile at the path its caller passes. It refuses to start if a mask or filter is gone, or if the deployed row filters differ from the hand-written `semantic/databricks/governance/40_governance.sql`. A data reload can wipe them. `pharma-dbx deploy` re-applies the metadata phase on every run for that reason.
- **Auditor:** The audit checks POL-PHI-02, POL-DUA-01, POL-IC-03 and POL-GOV-04. For arms W, N and K it also flags a statement the semantic fence covers. It can reconcile the statements with Databricks or Snowflake query history.

## Interface contracts

- **C1, data:** `data/manifest.json` lists every table, column, type, row count and hash. The generator writes it. `pharma-knowledge contracts` derives `contracts/tables.json` from it. That file is the frozen metadata the base tools serve.
- **C2, questions and answers:** `eval/questions/questions.yaml` holds the 14 eval questions. `eval/questions/dev.yaml` holds the dev questions that tune the layers. `eval/questions/holdout.yaml` holds the six holdout questions, and `eval/golden/holdout_answers.json` holds their key. `eval/golden/golden_answers.json` holds the golden answers and the manifest hash they came from.
- **C3, tools:** `contracts/tools.md` describes every tool, the envelope and the limits. `src/pharma_semantic/shared/tool_contract.py` holds the same schemas as code.
- **C4, results:** `contracts/results.schema.json` defines the run record of the earlier harness. No current code reads it.

## Repo map

| Path | Purpose |
| --- | --- |
| `src/pharma_settings/` | Resource names, roles and profile settings. |
| `src/pharma_data/` | Data generator and golden answer builder. |
| `src/pharma_load/` | Loaders for Databricks and Fabric, plus load verification. |
| `src/pharma_infra/` | Fabric, Databricks and Neo4j setup, smoke tests, teardown and the `.env` check. |
| `src/pharma_semantic/shared/` | Knowledge model, validation, contracts, reference import and tool contract. |
| `src/pharma_semantic/databricks/` | Databricks compiler, deployer, snapshot and arm D handlers. |
| `src/pharma_semantic/neo4j/` | Graph model, builder, checks, snapshot and arm N tools. |
| `src/pharma_eval/` | Agent, arms, benchmark scheduler, analysis and reporting. |
| `src/pharma_eval/tools/` | Warehouse, Databricks, Neo4j, Genie and Snowflake tools. |
| `src/pharma_eval/warehouse/` | SQL backends, principals, guards and the governance check. |
| `src/pharma_eval/evaluation/` | Extraction, scoring, audit, replay and query history. |
| `src/pharma_eval/sf/` | Snowflake layer catalog, compile, deploy and preflight. |
| `contracts/` | C1 to C4 interface files. |
| `semantic/` | Shared knowledge and the three layer folders. |
| `eval/config/` | Principal, metric view, table and live run settings. |
| `eval/questions/` | Eval, dev and holdout questions. |
| `eval/golden/` | Golden answers and check rule notes. |
| `eval/grader/` | Scrub rules for the extractor. |
| `eval/results/` | Result files kept from earlier runs. |
| `scripts/live/` | Live deploy, reset, reload and check scripts, with their shared guard. |
| `scripts/dev/` | Developer scripts, such as the changed-file checks and the preflight. |
| `scripts/questions/` | Question set tools. |
| `infra/` | SQL files for the infra commands, the smoke parquet maker and the smoke logs. |
| `data/` | Generated data and manifest. Git ignores it. |
| `tests/` | Tests for each package. |
| `docs/` | Design pages, schema reference, architecture docs and runbooks. |
| `docs/questions/` | Business spec, data dictionary and examples for question authors. |

## Glossary

- **Arm:** An arm is one agent setup with its own tool set. The arms are W, K, D, N, G and S.
- **Trap:** A trap is a detail in the data that leads a naive query to a wrong answer. Examples are a deprecated table, an unratified metric variant and an NDC format that differs across the two platforms.
- **Golden answer:** A golden answer is the correct result for a question. `pharma-data golden` computes it with DuckDB from the generated data.
- **Manifest:** The word names two files. The data manifest is `data/manifest.json`, which records every generated table and one hash over the whole data set. The run manifest in `src/pharma_eval/experiment.py` pins the code commit, data, prompts, tools, model and layers of a run.
- **Holdout:** A holdout question comes from an author who never read the semantic layers. The layers take no changes based on it. It tests whether a layer works beyond the dev questions it was tuned on.
- **Foreign catalog:** A foreign catalog is a Unity Catalog entry that reads tables stored outside Databricks. Here `supply_demo` reads the Fabric tables from OneLake.
- **Metric view:** A metric view is a Unity Catalog view that defines a metric once, with its measures and dimensions. The Databricks layer has 11 of them in `pharma_semantic.metrics`.
- **Role principal:** A role principal is the service principal for one business role. Every statement in an attempt executes as the principal of the question's role.
