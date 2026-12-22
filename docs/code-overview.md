# Code overview

This page shows what the code does, how big each part is, and where the hard parts sit. It also proposes a cleaner module layout. The numbers come from branch `replacement/langgraph-mlflow` at commit `8267b0a9`, measured on 2026-12-21. The work to get to the new layout is planned in [next-steps.md](next-steps.md).

## Summary

- **Project:** The project tests whether a semantic layer helps an AI agent answer business questions. It builds fake pharma data, loads it into cloud platforms, builds a semantic layer on each platform, asks AI agents questions, and scores the answers.
- **Size:** The project has 40,824 lines of source code in `src/` and 4,031 in `scripts/`. It has 59,728 lines of tests. That is 1.3 lines of test for every line of code.
- **Biggest package:** `pharma_eval` holds 39% of the source code. It runs the agents and scores them.
- **Structure:** The import rules are clean. Ten import-linter contracts guard the layers, and all ten pass.
- **Complexity:** Most code is simple. 81% of functions score 5 or less on cognitive complexity. Only 77 of 2,385 functions score over 15, the usual limit.
- **Hot spots:** Four areas hold most of the hard code. They are the top-level modules of `pharma_eval`, the `evaluation` package, the data generators, and the Databricks layer compiler. `reporting.py` is the hardest file.
- **Dead code:** The code has very little dead code. About 30 lines have no reference at all. Another 44 names are used only by tests.

## How to read this page

- **SLOC:** Source lines of code. The count skips blank lines, comments and docstrings.
- **Cyclomatic complexity:** The number of paths through a function. Each `if`, loop, `and` or `or` adds one path. The tool `radon` measures it.
- **Cognitive complexity:** A score for how hard a function is to read. Each branch adds 1. Each branch nested inside another branch adds 1 more per level. The tool `complexipy` measures it. A score over 15 means the function needs a refactor.
- **Maintainability index:** A score from 0 to 100 that mixes size and complexity. Higher is easier to maintain. `radon` gives very large files a score of 0.
- **Arm:** One AI agent setup in the benchmark. Arm W sees only the warehouse. Arm K is arm W with the shared business knowledge added to its prompt. Arm D uses the Databricks layer. Arm N uses the Neo4j graph. Arm S uses Snowflake. Arm G uses Genie.
- **Layer:** A group of packages at one level. A package may import from layers below it, never from layers above it.

## What the system does

The project runs in five steps. Steps 1 to 3 each have their own package. Steps 4 and 5 both live in `pharma_eval`.

![System overview](diagrams/system-overview.svg)

- **Step 1, make data:** `pharma_data` builds a fictional eye-care drug company's data from a fixed seed. The same seed always gives the same data. It also computes the right answer to every question with DuckDB.
- **Step 2, load data:** `pharma_load` copies the data files into Databricks and Microsoft Fabric. It then checks that every table arrived whole.
- **Step 3, build layers:** `pharma_semantic` reads one shared knowledge source and builds it two ways. It builds a Databricks layer with metric views and a Genie space. It also builds a Neo4j knowledge graph.
- **Step 4, ask agents:** `pharma_eval` runs each agent arm on the same questions. The agent is built on LangGraph. Every arm uses the same Claude model through the Databricks AI Gateway.
- **Step 5, score and report:** `pharma_eval` also scores the answers. An AI grader compares each answer with the answer key. An audit counts each break of a data policy.
- **Setup and teardown:** `pharma_infra` creates and deletes the cloud resources that the steps use.
- **Settings:** `pharma_settings` reads the `.env` file and profile names. Every other package gets its settings from it.

## The packages

Each package has one job. The number after the name is its size in SLOC.

- **pharma_settings, 353:** This package loads the `.env` file, the Databricks CLI profiles, the four business roles and the resource names.
- **pharma_semantic, 10,998:** This package holds the business knowledge and compiles it for each platform.
  - **shared, 3,356:** The shared part holds the knowledge models, the contracts and the validators. Both platform layers build from it.
  - **databricks, 5,468:** The Databricks part compiles the knowledge into Unity Catalog metric views, table comments, policies and a Genie space. It also deploys them.
  - **neo4j, 2,174:** The Neo4j part builds the knowledge graph and holds the logic of the arm N graph tools.
- **pharma_load, 2,302:** This package loads parquet data into Databricks and the Fabric Lakehouse and checks each table.
- **pharma_data, 4,801:** This package generates the data tables and the golden answer keys.
- **pharma_eval, 15,952:** This package runs the agents, scores the runs and writes the reports. It is the largest and most complex package. Its parts are listed in [Inside pharma_eval](#inside-pharma_eval).
- **pharma_infra, 6,418:** This package creates, tests, pauses and deletes cloud resources. It covers the Databricks warehouse and grants, the Fabric capacity and app registrations, and the Neo4j Aura instances.
- **scripts, 4,031:** These are the commands an operator runs by hand.
  - **scripts/live:** These 13 Python files take approved live actions, such as deploying a layer or resetting the graph. `guard.py` holds the checks that most of them run first.
  - **scripts/questions:** These scripts check, draw and scan the question sets.
  - **scripts/dev:** These scripts help a developer, such as `changed_checks.py`.
- **semantic/ folder, 8,711 lines:** This folder holds data, not Python. It has the shared knowledge in YAML and the compiled layers in SQL, Cypher and JSON.

### Command-line tools

The project installs 8 commands. Each one starts a package.

| Command | What it does |
|---|---|
| `pharma-data` | Generate the data and the answer keys. |
| `pharma-load` | Load and check the Databricks and Fabric tables. |
| `pharma-knowledge` | Check the shared knowledge and build its contracts. |
| `pharma-dbx` | Compile, deploy and check the Databricks layer. |
| `pharma-neo` | Build, check and reset the Neo4j graph. |
| `pharma-candidate` | Set up and run the LangGraph agent. |
| `pharma-infra` | Create, test, pause and delete cloud resources. |
| `pharma-sf` | Compile, deploy and check the Snowflake layer. |

Commit `8267b0a9` removed `pharma-eval`, `pharma-score` and `pharma-bench`. Eight older docs still mention them. Stage 0 of the [plan](next-steps.md) fixes those docs.

## Layers

Lower layers never import higher layers. This rule keeps the shared parts free of platform code.

![Import layers](diagrams/layers.svg)

- **L0 Settings:** `pharma_settings` imports no other project package and no cloud SDK.
- **L1 Shared knowledge:** `pharma_semantic.shared` imports only settings. It imports no cloud SDK.
- **L2 Platform layers:** The Databricks layer and the Neo4j layer sit side by side. They never import each other, so each arm stays independent.
- **L3 Data loading:** `pharma_load` uses the layers below it.
- **L4 Data and answer keys:** `pharma_data` reuses the type map and the table list from lower layers.
- **L5 Evaluation:** `pharma_eval` uses everything below it. The `eval-layers` contract gives its modules a fixed order.
- **L6 Provisioning:** `pharma_infra` uses load, semantic and settings. It never imports `pharma_eval`.
- **L7 Entry points:** The scripts and the 8 commands may import anything.

Two small issues exist.

- **One real cycle:** `pharma_infra.core.context` and `pharma_infra.core.databricks` import each other. The code works because `context.py` imports inside a function. A future top-level import there would break at start-up.
- **One mixed folder:** The top folder of `pharma_eval` mixes small shared modules with the highest-level orchestration. The contract still orders each module, so no cycle exists. The folder is harder to read because two kinds of code live side by side.

### Most-used modules

These modules have the most importers in `src/` and `scripts/`. A change to one of them touches many files.

| Module | Files that import it |
|---|---:|
| `pharma_settings.resources` | 45 |
| `pharma_semantic.shared.knowledge` | 42 |
| `pharma_semantic.shared.tool_contract` | 40 |
| `pharma_infra.core.context` | 33 |
| `pharma_semantic.shared.manifest` | 26 |

`tool_contract` reaches 91 files when the tests are counted too.

## External services

Each package talks only to the services it needs. Every call to a command-line tool goes through one adapter in `pharma_infra.core`, and a lint rule bans `subprocess` everywhere else.

![Packages and services](diagrams/services.svg)

- **Azure Databricks:** Databricks holds the sales tables, the SQL warehouse, the metric views and Genie. `pharma_semantic.databricks`, `pharma_load`, `pharma_infra` and `pharma_eval` call it.
- **Databricks AI Gateway:** The gateway serves Claude to the agents and the grader. `pharma_eval` calls it through LangChain.
- **Microsoft Fabric:** Fabric holds the 14 supply-chain tables. `pharma_load` writes them and `pharma_infra` creates the capacity.
- **Azure and Entra ID:** `pharma_infra` uses the Azure management APIs and Microsoft Graph to create resources and app registrations.
- **Neo4j Aura:** Aura holds the knowledge graph for arm N. `pharma_semantic.neo4j` builds it and `pharma_infra` creates the instances.
- **Snowflake:** Snowflake holds the arm S data and layer. `pharma_eval.sf` and `pharma_eval.warehouse` call it. Snowflake work is paused.
- **MLflow and LangGraph:** `pharma_eval` stores traces in MLflow and run state in a SQLite checkpoint file.
- **Local only:** `pharma_data` and `pharma_semantic.shared` call no service. They use files and DuckDB.

## Inside pharma_eval

`pharma_eval` holds four jobs in one package. It answers questions, defines the cases, grades the answers and runs the benchmark. The agent is built on LangGraph, and MLflow stores the traces. The picture shows which files belong to which job. Stage 2 of the [plan](next-steps.md#stage-2-split-pharma_eval) turns the four jobs into four subpackages.

![Inside pharma_eval](diagrams/inside-pharma-eval.svg)

- **Top-level modules, 6,390:** The LangGraph graph, the arms, the benchmark runner, the rehearsal and the reporting live here. This is the most complex area in the project.
- **warehouse, 3,559:** This part holds connections, role accounts and the read-only SQL guard. It also holds the two Stage B files, which set up live platforms.
- **evaluation, 2,579:** This part scores runs with MLflow scorers, replays traces and audits history. It has the highest average complexity of any area.
- **tools, 1,773:** This part wraps each arm's tools as LangChain tools.
- **sf, 1,651:** This part compiles and deploys the Snowflake-native layer.

The original agent stack was deleted in `8267b0a9`. Its two folders, `agent/` and `scoring/`, now hold only leftover `__pycache__` files.

## How imports mix across layers today

![Current cross-layer imports](diagrams/current-imports.svg)

### The short version

- **Direction is clean:** Every import between packages points down the layer stack. There is no package-level back-edge. All ten import-linter contracts pass (285 files, 2,017 dependencies).
- **Content is mixed:** The packages do not match their names. Shared vocabulary lives in `pharma_semantic.shared`. Cloud clients live in `pharma_load`. The Snowflake layer lives in `pharma_eval`. Scripts hold orchestration code.
- **Why the linter misses it:** The contracts check which package imports which. They do not check whether a module sits in the right package.

### Package to package imports

Counts are import statements, including ones inside functions and under `TYPE_CHECKING`. Only absolute `pharma_*` imports count. Relative imports exist only inside `pharma_semantic`.

| From | Imports | Import statements |
|---|---|---|
| `pharma_settings` | nothing else | 0 |
| `pharma_semantic` | settings | 21 |
| `pharma_load` | semantic 9, settings 4 | 13 |
| `pharma_data` | semantic 6, load 4 | 10 |
| `pharma_eval` | semantic 77, settings 40, load 9, data 1 | 127 |
| `pharma_infra` | load 29, settings 23, semantic 8 | 60 |
| `scripts/` | semantic 29, infra 23, eval 15, settings 10, load 5, data 4 | 86 |

- **Total:** 317 cross-package import statements. Inside packages: eval 212, semantic 200, infra 111, load 59, data 56, settings 1.
- **Hub:** `pharma_semantic` receives 129 imports from the other packages and scripts. That makes it the real center of the code, not just a layer.
- **Settings is a true leaf:** It imports no other `pharma_*` package and no cloud SDK.

### What is mixed, with examples

**1. Shared vocabulary sits inside `pharma_semantic.shared`**

- `shared/tool_contract.py` (494 lines, 40 importers) defines the `Platform` enum (line 58). It also defines the agent tool schemas, the `ToolResult` envelope (line 475) and `SqlStatement` (line 395).
- It is imported by `pharma_load` (`databricks_loader.py:17`, `fabric_loader.py:28`, `manifest.py:24`, `verify.py:53`, `cli.py:45`). It is imported by `pharma_data` (`spec.py:18`) and `pharma_infra` (`fabric/smoke.py:39`).
- Loaders and the data generator therefore depend on an agent-tool contract, only to learn the platform names.
- `shared/cli_common.py` holds exit codes and `load_settings`. It is imported by `pharma_load/cli.py:44`, `pharma_infra/cli.py:28`, `pharma_eval/sf/cli.py` and `scripts/live/*`. CLI helpers should not live in the semantic package.
- `shared/manifest.py:19-22` defines `DATABRICKS_PREFIX`, `FABRIC_NAMESPACE` and `FEDERATED_CATALOG`. These are deployment names, not semantic knowledge.

**2. `pharma_load` is a cloud client library used by three other packages**

- `pharma_infra` imports `pharma_load` at 29 places: `azure_auth`, `azure_errors`, `fabric_api`, `fabric_items`, `fabric_loader`, `onelake`, `engines`, `report`, `manifest` and more. `pharma_infra/teardown.py:72-78` is one example. `pharma_infra/fabric/load.py:10-11` calls `pharma_load.cli.main` as a function.
- `pharma_data` imports it for helpers that are not loading: `writer.py:18` (`content_hash`) and `spec.py:15-16` (`sqltypes`).
- `pharma_eval/fingerprints.py` imports five `pharma_load` modules to compute table fingerprints.
- The name says "load". The contents say "Azure, Fabric, OneLake and SQL client code plus loaders".

**3. The Snowflake layer is built from Databricks internals and lives in `pharma_eval`**

- `pharma_eval/sf/layer_tables.py:14-17` imports `databricks.uc_metadata`, `databricks.common`, `databricks.context.BuildContext` and `databricks.reference_load`. `sf/compile.py:33`, `sf/layer_functions.py:17`, `sf/deploy.py:30` and `sf/plan.py:17` do the same.
- `pharma_eval/tools/snowflake.py:36` imports `pharma_semantic.databricks.tools as domain`. `pharma_eval/tools/databricks.py:32` imports the same module as `uc`. The Snowflake arm reuses Databricks tool code.
- The compiler for the Snowflake semantic layer is in the eval package. The compilers for Databricks and Neo4j are in `pharma_semantic`.

**4. Agent tools are split across two packages**

- Tool logic is in `pharma_semantic` (`databricks/tools.py`, 1,158 lines, and `neo4j/tool_*.py`). The LangChain wrappers are in `pharma_eval/tools/`.
- `pharma_eval/tools/neo4j.py:33-84` imports eight `pharma_semantic.neo4j.*` modules and many `shared.*` modules.
- `pharma_semantic/neo4j/tools.py` (`NeoTools`, 556 lines) is now used only by `neo4j/cli.py:45` and by tests.

**5. Duplicated helpers**

- **SQL execution:** Four paths do the same job. `pharma_load.engines.SqlEngine` (`query`, `execute`). `pharma_eval.warehouse.sql.SqlBackend` (`execute` with principal and limits). `pharma_infra.core.sql` (`databricks_sql`, `fabric_sql`). A raw `dbsql.connect` in `eval/warehouse/stage_b_azure.py:1002` and `eval/warehouse/demo.py:468`.
- **Databricks client:** `WorkspaceClient(` is built in `infra/core/databricks.py:45,57`, `eval/warehouse/demo.py:408`, `load/cli.py:76`, `semantic/databricks/deploy_live.py:451`, `scripts/live/stage_b_azure.py:105,125` and `scripts/setup_databricks_mcp.py:75`. Host and `Config` code is repeated in `load/engines.py:110` and `infra/core/sql.py:61`.
- **Azure sign-in:** `DefaultAzureCredential` is built in `load/azure_auth.py:59`, `load/engines.py:129` and `infra/fabric/entra.py:226`.
- **Roles and principals:** `eval/warehouse/principals.py` and `infra/core/roles.py` both read `eval/config/principals.yaml`. `pharma_settings.roles.Role` also exists next to a `BENCHMARK_ROLES` tuple in `resources.py:15`.
- **Error classes:** Three classes named `ConfigError` (`semantic/shared/errors.py:6`, `eval/warehouse/config.py:13`, `load/config.py:19`). Two unrelated classes named `InfraError` (`eval/warehouse/errors.py:65` extends `Exception`, `infra/core/context.py:46` extends `RuntimeError`).
- **Manifest types:** `shared/manifest.py` (`load_manifest` at line 159), `load/manifest.py` (`load_manifest` at line 108) and `data/spec.py` each describe the same tables with different classes.
- **SQL quoting:** `_quoted` in `stage_b_snowflake.py:1279` and `stage_b_azure.py:393`, `Dialect.quote` in `load/dialects.py`, and `sql_str` in `shared/reference_sql.py:50`.
- **Repo root:** `Path(__file__).resolve().parents[N]` appears in `settings/__init__.py:24`, `infra/core/context.py:41`, `eval/warehouse/governance.py:37`, `eval/evaluation/extract.py:45`, `data/golden/holdout.py:578`, `semantic/databricks/governance.py:41`, `semantic/databricks/genie_examples.py:23`, `semantic/neo4j/cypher.py:19` and `semantic/shared/knowledge_schema.py:16`.

**6. Platform code leaks into generic modules**

- `pharma_eval/tool_context.py` (`validate_arm`) hard-codes `Platform.DATABRICKS`, `Platform.SNOWFLAKE` and the arm letters.
- `eval/evaluation/audit.py:27,109,451,501` and `replay.py:69,113,506-508` branch on Snowflake or Databricks. There are two history modules (`databricks_history.py`, `snowflake_history.py`).
- `eval/warehouse/errors.py:9-15` imports `databricks.sql`, `snowflake.connector`, `neo4j.exceptions` and `requests` in one module.
- `eval/warehouse/sql_guard.py` holds Databricks and Snowflake rules together.
- `eval/warehouse/stage_b_azure.py` (1,052 lines) and `stage_b_snowflake.py` (1,650 lines) are live provisioning code. They sit in a package that is meant to be the agent's SQL warehouse layer.
- `pharma_settings` holds `databricks_profiles.py`, `neo4j_instance.py` and Databricks and Fabric names in `resources.py`. The lint rule `settings-no-sdks` passes because these files use no SDK, but they are platform knowledge.
- `pharma_eval` has four Snowflake-only files at its root: `snowflake_catalog.py`, `warehouse_names.py`, `fingerprints.py` and `q1_slice.py`.

**7. Cycles**

- **One real cycle:** `pharma_infra.core.context` and `pharma_infra.core.databricks`. `databricks.py:20` imports `context` at the top. `context.py:122`, `:128` and `:134` import `databricks` inside functions. The function-level import hides the cycle from the linter.
- **Two harmless cycles:** `pharma_infra.databricks` with `.federation` (`__init__.py:8` and `federation.py:32`), and `pharma_infra.neo4j` with `.aura` (`__init__.py:8` and `aura.py:35`). Both come from re-exports in `__init__.py`.
- **Lazy imports:** There are 22 `PLC0415` (import inside a function) lines in `src/`. 18 are in `candidate.py` and 4 are in `arms.py`. `candidate.py` imports 15 other eval modules, so it hides much of its fan-out this way.

**8. Scripts reach into internals**

- `scripts/live/deploy_layers.py:76-94` (357 lines) imports from infra, load, semantic and settings. It is orchestration code that lives outside the packages.
- `scripts/live/fresh_genie.py:41-56`, `redeploy_arm_d.py:33-42` and `reset_aura.py:27-38` call `semantic.databricks` and `semantic.neo4j` modules directly.
- `scripts/live/stage_b_azure.py:41-47` and `stage_b_snowflake.py:47-51` import `eval.budget`, `eval.q1_slice` and `eval.warehouse.stage_b_*`.
- `scripts/snowflake_setup.py:41-61` (528 lines) imports nine `pharma_*` modules across `eval`, `infra`, `load` and `settings`.
- `scripts/live/guard.py:30-32` imports `data.spec`, `data.writer` and `shared.manifest`.
- Scripts total 5,728 lines. They import 86 times from the packages, 29 of them from `pharma_semantic`.

## Proposed module layout

![Proposed module layout](diagrams/proposed-modules.svg)

The goal is that each package name tells you what is inside, and that imports only go downward. The proposal keeps the layer idea that already works and moves misplaced code. It keeps the current package names, so most imports in the code and the tests stay the same. The moves do not change logic.

The layout was checked against the code. A script mapped every module at `8267b0a9` to its new home and looked for imports that would point upward. One remains out of the whole tree. `shared/contracts.py` imports `KnowledgeBase`, and splitting that file removes it.

### Target tree

```
src/
  pharma_settings/      env, profiles, names, roles, repo root
  pharma_contracts/     NEW  shared types with no SDKs
  pharma_clients/       NEW  one client per cloud service
    azure/ databricks/ fabric/ neo4j/ snowflake/ sql/
  pharma_semantic/      builds the semantic layer
    shared/             the knowledge model and its checks, nothing else
    databricks/ neo4j/
  pharma_load/          loaders, verification and fingerprints
  pharma_data/          data generators and golden answers
  pharma_eval/          asks, grades and runs, in four parts
    agent/              NEW  graph, arms, prompts, gateway, tools
    cases/              NEW  questions and experiment plans
    scoring/            NEW  extraction, scores, audit, reports
    bench/              NEW  runner, budget, rehearsal, live runs
    sf/                 stays here until Snowflake work resumes
  pharma_infra/         provisioning, teardown and Stage B setup
scripts/                thin wrappers only
```

Layer order, bottom to top: settings, contracts, clients, `semantic/shared`, the platform layers, load, data, agent, cases, scoring, sf, bench, infra.

### What each module is

**`pharma_settings`**
- **What it is:** Configuration that every other package reads.
- **What it does:** It reads `.env` and the Databricks profiles, and it holds resource names and roles. It already exposes `REPO_DIR`.
- **May import:** Nothing from `pharma_*`.
- **Change:** The nine files that work out the repo root for themselves use `REPO_DIR` instead.

**`pharma_contracts` (new)**
- **What it is:** The small set of types that several packages must agree on.
- **What it does:** It defines `Platform`, the tool result envelope, the tool schemas, the table manifest types, the error base, content hashing, SQL type helpers, warehouse names and exit codes. It contains no SDK code.
- **May import:** `pharma_settings` only.
- **Moves in:** `semantic/shared/tool_contract.py`, `errors.py`, `manifest.py`, `contracts.py` and `cli_common.py`. Also `load/content_hash.py`, `load/sqltypes.py`, `load/manifest.py` and `eval/warehouse_names.py`.
- **Splits:** `tool_contract.py` becomes three modules, for the platform, the envelope and the tool schemas. The tool schemas belong here and not with the agent, because the Databricks compiler and the scorers use them too. The path constant in `shared/contracts.py` separates from the code that needs `KnowledgeBase`.

**`pharma_clients` (new)**
- **What it is:** The one place that builds connections to cloud services.
- **What it does:** It has one module per service. `azure` holds sign-in. `databricks` builds the `WorkspaceClient` and the SQL connection. `fabric` holds the Fabric and OneLake API code. `neo4j` and `snowflake` hold their connections. `sql` holds the shared connection factory, the dialects and the SDK error types.
- **May import:** `pharma_settings`, `pharma_contracts`.
- **Moves in from load:** `azure_auth.py`, `azure_errors.py`, `fabric_api.py`, `fabric_items.py`, `onelake.py`, `onelake_table.py`, `engines.py`, `dialects.py`, `config.py` and `report.py`.
- **Moves in from eval:** `warehouse/sql.py`, `warehouse/errors.py`, `warehouse/principals.py` and `warehouse/config.py`.
- **Moves in from semantic:** `neo4j/graph.py`, `neo4j/config.py` and `neo4j/cypher.py`.
- **Stays in infra:** `infra/core/sql.py` and `infra/core/databricks.py` need the infra `Context`. They stay and call client factories that take plain settings.
- **Change:** The eight `WorkspaceClient(` calls in six files become calls to one factory.

**`pharma_semantic`**
- **What it is:** The knowledge model, and the compilers that turn it into a semantic layer on each platform.
- **What it does:** `shared` loads and validates the knowledge, and builds reference SQL. `databricks` builds Unity Catalog views, functions and the Genie space. `neo4j` builds the graph.
- **May import:** `pharma_settings`, `pharma_contracts`, `pharma_clients`.
- **Leaves:** The agent tool logic in `databricks/tools.py`, `neo4j/tools.py` and `neo4j/tool_*.py` moves to `pharma_eval/agent/tools`.
- **Loose end:** One `pharma-neo` command imports `NeoTools`, which only that command and the tests use. The command moves to the agent or goes away when the tool logic moves.

**`pharma_load`**
- **What it is:** The code that copies the data into each platform.
- **What it does:** It loads Databricks, Fabric and OneLake, checks that the loaded tables match the manifest, and computes table fingerprints.
- **May import:** `pharma_settings`, `pharma_contracts`, `pharma_clients`.
- **Moves in:** `eval/fingerprints.py`. `fabric_target.py` stays.

**`pharma_data`**
- **What it is:** The fake pharma data and the golden answers.
- **What it does:** It generates tables from a seed, writes Parquet, and builds question and answer files.
- **May import:** `pharma_settings`, `pharma_contracts`.
- **Change:** It stops importing `pharma_load` and `pharma_semantic`, because the hashing and type helpers now sit in `pharma_contracts`.

**`pharma_eval/agent` (new)**
- **What it is:** The agent that answers a question with the tools of one arm.
- **What it does:** It builds the LangGraph agent, picks the tools and prompt for an arm, calls the model gateway and carries the attempt context. It holds each platform's tools next to their LangChain wrappers.
- **May import:** `pharma_settings`, `pharma_contracts`, `pharma_clients`, `pharma_semantic`.
- **Moves in:** `graph.py`, `arms.py`, `prompts.py`, `gateway.py`, `tool_context.py`, `tools/`, `warehouse/sql_guard.py`, `warehouse/governance.py` and the tool logic from `pharma_semantic`.
- **Renames:** `warehouse/demo.py` moves here under a clearer name. It holds `TableScope`, the check that limits the agent's SQL tool to the four approved tables. That check is a live safety boundary, so its name should say so.

**`pharma_eval/cases` (new)**
- **What it is:** The questions and the experiment plans.
- **What it does:** It loads questions and describes which arm answers which question.
- **May import:** Everything the agent may import, plus the agent itself.
- **Moves in:** `questions.py` and `experiment.py`. They sit above the agent because `experiment.py` uses its `Arm` type. They sit below scoring because the scorers read them.

**`pharma_eval/scoring` (new)**
- **What it is:** The code that grades answers and writes reports.
- **What it does:** It extracts facts from answers, scores them, audits the tool calls, replays history and builds the report tables.
- **May import:** Settings, contracts, clients, `semantic/shared`, `cases`, and the agent's attempt context and SQL guard. It may not import the agent's tools.
- **Moves in:** `evaluation/`, `analysis.py` and `reporting.py`.

**`pharma_eval/bench` (new)**
- **What it is:** The runner that executes a set of questions across arms.
- **What it does:** It tracks the budget, runs the candidate agent, and runs rehearsals and the live Q1 slice.
- **May import:** Everything below it, within the [fairness rules](#fairness-rules).
- **Moves in:** `benchmark.py`, `candidate.py`, `rehearsal.py`, `live_q1.py`, `budget.py` and `q1_slice.py`.
- **Change:** `candidate.py` drops its 18 function-level imports where the new layers make them unnecessary.

**`pharma_infra`**
- **What it is:** The live operations code. It creates, configures and tears down cloud resources.
- **May import:** Everything below it.
- **Moves in:** `eval/warehouse/stage_b_azure.py` and `stage_b_snowflake.py`. The orchestration in the larger scripts follows, one script at a time.
- **Change:** `infra/fabric/load.py` calls the loader API and stops calling `pharma_load.cli.main` as a function.

**`scripts/`**
- **What it is:** Operator and developer helpers.
- **What it does:** Each script parses arguments, calls one function from a package and exits.
- **Change:** A script over about 100 lines is a sign that logic belongs in a package. `snowflake_setup.py`, `deploy_layers.py`, `snowflake_signin.py` and `fresh_genie.py` are the first candidates.

### Fairness rules

The benchmark is only fair if the agent never sees the scorers or the answer keys. Three contracts protect this today. A move must carry each one over, module by module.

- **`candidate-blind`:** Ten named modules may not import analysis, reporting, evaluation or the golden answers. They include the graph, the arms, the tools, `experiment.py`, `benchmark.py` and `live_q1.py`. `bench` sits above `scoring` in the layer order, so the layer order alone would allow such an import. The new contract must list all of `agent`, plus `cases`, `benchmark.py`, `live_q1.py` and `sf`. `candidate.py` and `rehearsal.py` are outside the contract today, because they run the agent and the scorers in one process. They stay outside it, and the contract should say so in a comment.
- **`evaluation-arm-neutral`:** The scorers may not import a platform's semantic layer. Moving the tool logic into the agent takes it out of this contract's reach. A new rule must stop `scoring` from importing `agent/tools`.
- **`arms-independent`:** The Databricks and Neo4j arms may not import each other. The same rule must apply to the platform modules inside `agent/tools`.

### Later, only if it proves useful

- **Top-level packages:** `agent`, `cases`, `scoring` and `bench` can become packages of their own. The subpackages already give the import rules, so this only changes names.
- **Renames:** `pharma_semantic.shared` could become `pharma_knowledge`, and `pharma_infra` could become `pharma_ops`. Each rename touches many files and changes no behavior.
- **Snowflake:** `pharma_eval/sf` and `snowflake_catalog.py` can move to `pharma_semantic/snowflake`, with the pieces they share with Databricks in `pharma_semantic/common`. This waits until Snowflake work resumes.

One idea was dropped. A top-level `cli` package would sit far from the code each command runs, and it would need its own exceptions in the import rules. The `cli.py` files stay in their packages.

### Migration order

- **Step 1, contracts and clients:** Create `pharma_contracts` and `pharma_clients`, and move the shared code into them. This removes most of findings 1, 2 and 5 above.
- **Step 2, split `pharma_eval`:** Create the four subpackages and give each its import rules in the same change.
- **Step 3, split `reporting.py`:** Break up the 1,675-line file as its own change. It holds the three hardest functions in the project, so this step changes code and needs its own review.
- **Step 4, Stage B files:** Move them into `pharma_infra`, which keeps its name.
- **Step 5, Snowflake:** Leave `sf` alone until that work resumes.
- **No re-export shims:** Each group moves in one pass, and every import is updated in the same change. A shim left in `pharma_semantic` for agent code would itself be an upward import. The tests and configuration hold 335 module paths as plain strings, and a rename tool misses those.
- **Gate at each step:** `lint-imports`, `pytest`, `ruff` and `mypy` pass before the next step.

The stages, tasks and sizes are in [next-steps.md](next-steps.md).

## Proposed high-level architecture and interfaces

### Layers and dependency direction

![Proposed architecture](diagrams/proposed-architecture.svg)

- **One rule:** A module may import only from layers below it. The order above gives every package and subpackage its own place, so no two of them import each other.
- **Layer 0, settings and contracts:** This layer holds names, roles, `Platform`, the tool envelope and the tool schemas. It uses no SDK.
- **Layer 1, clients:** This layer builds every cloud connection.
- **Layer 2, semantic:** This layer holds the knowledge model and builds the semantic layer on each platform.
- **Layer 3, load and data:** This layer makes the data and copies it to a platform. The two packages do not import each other.
- **Layer 4, agent:** This layer answers a question. It sees only the tools of its arm.
- **Layer 5, cases, scoring and bench:** This layer defines, grades and runs. The agent cannot import it. Within `bench`, only `candidate.py` and `rehearsal.py` use the scorers.
- **Layer 6, infra and scripts:** This layer holds live operations and entry points. It wires the pieces together.
- **Platforms behind interfaces:** Databricks, Fabric, Snowflake and Neo4j each implement an interface where one fits. Shared code then needs fewer `if platform == ...` branches.

### Key interfaces

![Proposed interfaces](diagrams/proposed-interfaces.svg)

These are sketches, not final signatures. Rules for all interfaces come from the repo's CLAUDE.md: frozen dataclasses for values that stay inside the code, Pydantic where outside data enters, and no `dict[str, Any]` between modules. A failed read raises an error.

An interface is worth adding when two or more implementations already exist and callers branch between them. `SqlBackend`, `GraphStore`, the model factory and `HistorySource` meet that test today. The rest can wait.

**`SqlBackend` (one SQL interface)**

```python
class SqlBackend(Protocol):
    @property
    def platform(self) -> Platform: ...
    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: float,
        *,
        parameters: Mapping[str, SqlValue] | None = None,
    ) -> QueryResult: ...


@dataclass(frozen=True)
class QueryResult:
    columns: tuple[str, ...]
    rows: tuple[tuple[SqlValue, ...], ...]
    truncated: bool
    statement_id: str | None
```

- **Implemented today by:** `eval/warehouse/sql.py` (`DbApiBackend` for Databricks, `SnowflakeBackend`). `load/engines.py` has a similar `SqlEngine` (`query`, `execute`, `dialect`) with `DbApiEngine` and a DuckDB engine. `infra/core/sql.py` has two helper functions.
- **Called by:** `eval/tools/warehouse.py` (`make_run_sql`), `arms.py`, `sf/cli.py`, the loaders (through `SqlEngine`), `stage_b_*` and `infra`.
- **Proposal:** Keep two interfaces, because they do two jobs. `SqlBackend` runs the agent's SQL as one principal with row and time limits. `SqlEngine` runs the loader's SQL with no limits. Both use one connection factory and one `Dialect` for quoting and type names, so one `connect_databricks` remains.

**`GraphStore`**

```python
class GraphStore(Protocol):
    def read(
        self, query: str, params: Mapping[str, GraphValue]
    ) -> tuple[GraphRow, ...]: ...
    def write(self, query: str, params: Mapping[str, GraphValue]) -> None: ...
```

- **Implemented today by:** `Neo4jGraph` in `semantic/neo4j/graph.py` (`connect` at `graph.py:22-64`). The class `Graph(Protocol)` is already there with `read` and `write`.
- **Called by:** `eval/tools/neo4j.py`, `arms.py`, `candidate.py`, `pharma_infra/neo4j`, `scripts/live/reset_aura.py`.
- **Proposal:** Move to `pharma_clients/neo4j`. Return frozen rows, not lists of dicts.

**`ChatModelFactory` (LLM client)**

```python
@dataclass(frozen=True)
class GatewayModelSettings:
    base_url: str
    model: str
    max_output_tokens: int
    timeout_s: float
    reasoning_effort: str | None = None
    forced_tool_choice: bool = False


class ChatModelFactory(Protocol):
    def bind(self, settings: GatewayModelSettings) -> BaseChatModel: ...
```

- **Implemented today by:** `bind_gateway_model(settings, *, auth, http_client) -> ChatOpenAI` and `load_gateway_route` in `eval/gateway.py`. `GatewayModelSettings` is already a frozen dataclass. `GatewayCall` and `GatewayRoute` are Pydantic.
- **Called by:** `candidate.py`, `rehearsal.py`, `live_q1.py`, and `evaluation/extract.py` (it receives the model as an argument).
- **Proposal:** Name the seam. Tests then pass a scripted model without patching.

**`AgentTool` and `ArmToolset` (later)**

```python
class AgentTool(Protocol):
    name: str

    def run(self, call: ToolCall, context: AttemptContext) -> ToolResult: ...


class ArmToolset(Protocol):
    arm: ArmId

    def build(self, context: AttemptContext) -> ArmInputs: ...
```

- **Implemented today by:** LangChain `BaseTool` wrappers in `eval/tools/{databricks,genie,neo4j,snowflake,warehouse}.py`. `ArmInputs` and `build` logic are in `arms.py`. `AttemptContext` is a frozen dataclass in `tool_context.py` (run id, role, arm, question id, principal, and more).
- **Called by:** `graph.build_agent(model, *, inputs, checkpointer, thread_limit, ...)`, then `invoke_candidate(agent, *, question, context)`.
- **Proposal:** Do not add these now. LangChain's `BaseTool` and the existing `compose_arm` function already cover most of the need. Look at them again when an arm on a new platform is added, or when `validate_arm` needs another platform branch.

**`Scorer`**

```python
class Scorer(Protocol):
    name: str

    def score(
        self, extraction: Extraction, facts: Facts, *, policy_break: bool
    ) -> Scores: ...
```

- **Implemented today by:** MLflow `@scorer` functions in `evaluation/scorers.py` (for example `numeric_strict(outputs, expectations) -> int`) and `score(extraction, facts, *, policy_break, ...) -> Scores`. `Scores` is a frozen dataclass. `extract(model, answer, items, *, strategy, revision, ...)` and `audit_attempt(context, evidence, *, expected_call_ids, ...)` produce the inputs.
- **Called by:** `rehearsal.py`, `candidate.py`, `reporting.py` and `analysis.py`. `benchmark.py` does not call a scorer, and `candidate-blind` forbids it.
- **Proposal:** Keep MLflow as an adapter on top of this interface. Add a `HistorySource` interface with two implementations (`DatabricksHistory`, `SnowflakeHistories`) so `audit.py` and `replay.py` stop branching on platform.

**`LayerCompiler`**

```python
class LayerCompiler(Protocol):
    platform: Platform

    def plan(self, knowledge: KnowledgeBase, manifest: Manifest) -> LayerPlan: ...
    def deploy(self, plan: LayerPlan) -> DeployReport: ...
```

- **Implemented today by:** `semantic/databricks/compile.build_plan`, `semantic/neo4j/build.build_plan` and `eval/sf/compile.compile_layer`. The three have different names and shapes.
- **Called by:** `semantic/databricks/cli.py`, `semantic/neo4j/cli.py`, `eval/sf/cli.py` and the scripts under `scripts/live/`.
- **Proposal:** Treat this as a later step. Each compiler takes its own connection when it is built, because Neo4j writes through a graph connection and the other two write through SQL. Giving all three one signature changes logic, so it is a rewrite and not a move. `sf` can move to `semantic/snowflake` without it.

**`Loader`**

```python
class Loader(Protocol):
    platform: Platform

    def load(self, manifest: Manifest) -> LoadReport: ...
```

- **Implemented today by:** `DatabricksLoader` (`load/databricks_loader.py`), and the Fabric and OneLake loaders (`fabric_loader.py`, `onelake*.py`).
- **Called by:** `pharma_load/cli.py`, `pharma_infra/fabric/load.py:50` and `verify.py`.
- **Proposal:** Start from the `FabricLoader` protocol that already exists, and widen it to Databricks. The manifest already says where the files are, so `load` needs no source path. `pharma_infra` then calls the loader and stops calling the CLI `main` function.

### What changes for the reader

- **To add a platform:** Write a client, a SQL backend, a compiler, a loader and the arm's tools. A few shared places still need an edit, such as the `Platform` list, the arm list and the audit rules.
- **To change a scorer:** Edit `pharma_eval/scoring`. The agent cannot see it.
- **To find the code that touches Databricks:** Look in `pharma_clients/databricks` and in the Databricks modules under each package.

## Size

| Area | Python files | SLOC |
|---|---:|---:|
| `src/` | 213 | 40,824 |
| `scripts/` | 29 | 4,031 |
| `tests/` | 269 | 59,728 |
| **Total** | **511** | **104,583** |

The largest files are a good place to start a split.

| File | SLOC |
|---|---:|
| `src/pharma_eval/reporting.py` | 1,487 |
| `src/pharma_eval/warehouse/stage_b_snowflake.py` | 1,233 |
| `src/pharma_semantic/databricks/tools.py` | 844 |
| `src/pharma_eval/candidate.py` | 773 |
| `src/pharma_eval/warehouse/stage_b_azure.py` | 738 |
| `src/pharma_eval/benchmark.py` | 736 |
| `scripts/questions/check_questions.py` | 703 |
| `src/pharma_infra/neo4j/aura.py` | 641 |
| `src/pharma_eval/rehearsal.py` | 543 |
| `src/pharma_infra/teardown.py` | 499 |

## Where the complexity is

The chart shows each area's size and how hard its functions are to read. Darker bars hold harder code. The right column counts functions over the limit of 15.

![Size and complexity by area](diagrams/complexity-by-area.svg)

- **pharma_eval top level:** This area is the largest, and it has the most hard functions. It has 15 functions over 15. `reporting.py` alone holds the three hardest functions in the project.
- **pharma_eval.evaluation:** This area is small but dense. Its average score is 6.19, the highest of any area, and 14 of its 120 functions are over 15.
- **pharma_data generators:** The supply chain and field-force generators build many tables in long functions. `build_supply`, `_build_bom`, `_purchase_orders` and `build_calls` are the hard ones.
- **pharma_semantic.databricks:** The Databricks compiler and deployer has 10 functions over 15. `tools.py` has a maintainability index of 0 because of its size.
- **Simplest areas:** `pharma_load`, `pharma_data.golden` and `pharma_eval.warehouse` average under 2.5 and have no function over 15.
- **Files with a maintainability index of 0:** `reporting.py`, `stage_b_snowflake.py`, `benchmark.py`, `databricks/tools.py` and `check_questions.py` all score 0.

### Lint gap

Ruff's own complexity check has a limit of 10, and ruff still passes. The configuration turns the check off for 14 files, and two more functions carry a `noqa: C901` comment. The hardest functions in the project sit behind these exceptions.

## complexipy results

complexipy measures cognitive complexity. It scores how hard a function is to follow, so nested code scores higher than flat code with the same branches. The run used complexipy 9.0.0 from PyPI through `uvx`. It did not add a dependency or write any file into the repo.

### Score bands

| Score | Meaning | Functions | Share |
|---|---|---:|---:|
| 0 to 5 | Simple | 1,943 | 81.5% |
| 6 to 10 | Moderate | 268 | 11.2% |
| 11 to 15 | Complex | 97 | 4.1% |
| 16 to 25 | High, refactor recommended | 60 | 2.5% |
| 26 to 50 | Very high, refactor strongly recommended | 16 | 0.7% |
| Over 50 | Very high | 1 | 0.0% |

- **Total:** complexipy scanned 2,385 functions in `src/` and `scripts/`. The mean score is 3.16 and the highest is 53.
- **Over the limit:** 77 functions score over 15. That is 3.2% of all functions.
- **Tests:** The tests are flat. Their mean is 0.68, and only 9 of 4,214 test functions score over 15.

### By package

| Package | Functions | Total score | Mean | Max | Over 15 |
|---|---:|---:|---:|---:|---:|
| `src/pharma_eval` | 772 | 3,076 | 3.98 | 53 | 33 |
| `src/pharma_semantic` | 611 | 1,737 | 2.84 | 38 | 21 |
| `src/pharma_infra` | 384 | 1,071 | 2.79 | 27 | 10 |
| `src/pharma_data` | 161 | 466 | 2.89 | 37 | 9 |
| `src/pharma_load` | 192 | 306 | 1.59 | 14 | 0 |
| `scripts/questions` | 67 | 298 | 4.45 | 25 | 2 |
| `scripts/live` | 85 | 237 | 2.79 | 12 | 0 |
| `scripts` top level | 45 | 130 | 2.89 | 22 | 1 |
| `scripts/dev` | 42 | 120 | 2.86 | 15 | 0 |
| `src/pharma_settings` | 26 | 84 | 3.23 | 19 | 1 |

### Top 15 hardest functions

| Score | Function | Location |
|---:|---|---|
| 53 | `_run_report` | `src/pharma_eval/reporting.py:956` |
| 50 | `_layer_use` | `src/pharma_eval/reporting.py:789` |
| 47 | `_release_row` | `src/pharma_eval/reporting.py:1370` |
| 38 | `evaluate_policies` | `src/pharma_semantic/neo4j/tool_policy.py:59` |
| 37 | `_build_bom` | `src/pharma_data/supply_network.py:175` |
| 36 | `_purchase_orders` | `src/pharma_data/supply.py:266` |
| 33 | `compile_metric_views` | `src/pharma_semantic/databricks/metric_views.py:65` |
| 33 | `_Checker.semantic_models` | `src/pharma_semantic/shared/validate.py:140` |
| 32 | `build_calls` | `src/pharma_data/field.py:70` |
| 29 | `_Conversation._read` | `src/pharma_eval/tools/genie.py:146` |
| 27 | `_chain` | `src/pharma_eval/evaluation/replay.py:299` |
| 27 | `score` | `src/pharma_eval/evaluation/scorers.py:60` |
| 27 | `run` | `src/pharma_infra/databricks/grants.py:232` |
| 27 | `table_doc` | `src/pharma_semantic/databricks/uc_metadata.py:96` |
| 26 | `_shipments` | `src/pharma_data/supply_logistics.py:35` |

### Hardest files

| File | Functions | Total score | Over 15 |
|---|---:|---:|---:|
| `src/pharma_eval/reporting.py` | 39 | 455 | 9 |
| `src/pharma_eval/warehouse/stage_b_snowflake.py` | 63 | 211 | 0 |
| `src/pharma_semantic/shared/validate.py` | 23 | 205 | 6 |
| `scripts/questions/check_questions.py` | 37 | 196 | 2 |
| `src/pharma_eval/benchmark.py` | 36 | 173 | 3 |
| `src/pharma_eval/evaluation/audit.py` | 22 | 163 | 2 |

- **reporting.py:** This file is the single biggest hot spot. It holds the top three functions and nine functions over 15. Splitting it would cut the project's worst scores the most.
- **stage_b_snowflake.py:** This file has no single hard function. It is hard because it is long, with 63 functions in one file.
- **validate.py:** This file packs six hard checks into one class. Each check could become its own function.

### complexipy and radon agree

Both tools rank `reporting.py`, the `evaluation` package and the data generators at the top. They differ on a few functions. complexipy ranks `evaluate_policies` fourth because its branches nest deeply. radon ranks it lower because it counts paths, not nesting.

## Dead and unused code

A dead-code scan found very little to remove. The tool `vulture` reported 223 names when it read `src/`, `semantic/` and `scripts/` without the tests. A grep across the whole repo showed that most of them are in use. They are Pydantic validators, dataclass fields, LangChain hooks or names loaded by `getattr` or YAML.

### Safe to delete now

Nothing else in the repo uses these names. Together they are about 30 lines.

- **`ANSWER`:** This constant is in `src/pharma_eval/candidate.py`.
- **`load_auditor_principal`:** This function is in `src/pharma_eval/warehouse/principals.py`.
- **`deployed_snapshot`:** This function and its helper class `_DeployedSnapshot` are in `src/pharma_eval/sf/plan.py`.
- **`DEFAULT_QUESTIONS` and `DEFAULT_GOLDEN`:** These constants are in `src/pharma_semantic/shared/cli_common.py`.
- **`ARM_D_FIXED_TOOLS`:** This constant is in `src/pharma_semantic/shared/tool_contract.py`.
- **`NeoTools._as_of`:** The constructor in `src/pharma_semantic/neo4j/tools.py` sets this attribute, and nothing reads it.

### Keep these for now

- **Names used only by tests:** 44 names have only test callers. Most are in `analysis.py`, `reporting.py`, `rehearsal.py`, `graph.py`, `experiment.py`, `scorers.py` and `stage_b_snowflake.py`. Decide on each one when stage 2 or stage 3 of the [plan](next-steps.md) moves its file. A name that still has no production caller then can go, along with its test.
- **`ARM_N_TOOLS`:** This constant defines a fairness rule that the tests check.
- **Operator and paused scripts:** `regenerate_data.py`, `reload_warehouses.py` and the Snowflake scripts are run by hand. Snowflake work is paused, not removed.

## How the numbers were made

Every tool ran in a throwaway environment through `uvx`. No tool was added to the project. The runs changed no file in the repo except this page and its diagrams.

- **Size and cyclomatic complexity:** `uvx radon raw`, `uvx radon cc` and `uvx radon mi` over `src/` and `scripts/`.
- **Cognitive complexity:** `uvx complexipy src semantic scripts --isolated --output-format json`. complexipy 9.0.0.
- **Import layers:** The project's own `lint-imports` run, plus a script that built the import graph from the code.
- **Import mixing:** A Python `ast` script read every `import` and `from` statement in `src/` and `scripts/`, including ones inside functions. It counted package-to-package edges and found cycles by strongly connected components. File and line examples were checked by hand.
- **Proposed layout:** A second `ast` script gave every module its proposed home and listed each import that would point upward.
- **Dead code:** `uvx vulture src semantic scripts --min-confidence 60`, with and without `tests/`. Each reported name was then searched for across the repo, including docs, YAML, TOML and shell scripts.
- **Diagrams:** A small script drew or updated the SVG files in `docs/diagrams/` from the numbers above. The script is not in the repo.
