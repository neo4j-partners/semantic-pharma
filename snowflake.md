# Proposal: run the benchmark on Snowflake or Databricks

## Status

**Update, 2026-12-19:** Ryan paused the Snowflake work. Agents first clean up the existing Snowflake code, and then no Snowflake step runs until Ryan sets new priorities. Ryan also ruled that the agent's tool is the only scope boundary. The SQL tool limits the agent to SELECT on the tables it is given, through `TableScope`, `sql_guard` and `SemanticFence`. No run audits the grants a Snowflake role or user holds, and no step proves that a role can reach nothing else. The ruling is recorded with [Q16](replacement-project/next-assignements/questions/more-questions.md#q16-the-step-h-audit-refused-303-extra-rows-the-snowflake-reader-can-reach-through-public-approve-them). The rest of this file is the plan as of 2026-12-16.

Status as of 2026-12-16. Rounds 1 and 2 are built and on `main`. The account that `SNOWFLAKE_ACCOUNT` names in `.env` is Standard Edition, which has no masking or row access policies. Step 9.0a replaced them with secure views. The setup script and the tool check are on `main` too. The data load, deploy, preflight and arm S tool run passed on live Snowflake on 2026-12-16. Round 3 has not started.

| Round | Scope | Done | Remaining | Size left | Time left |
|---|---|---|---|---|---|
| 1 | W and K on Snowflake | SF-001 to SF-014 and the offline gate. The data load and keys, steps 0.1 and 0.5 | Step 0.6, access check by hand. Step 5.5 was skipped | S, operator steps only | About 15 minutes of operator time |
| 2 | Snowflake semantic layer and arm S | SF-031, SF-015 to SF-019, SF-024 and SF-034. Live steps 9.1 and 9.2 | Steps 9.3 and 9.4, and the rest of step 6.0 | S to M, a script for step 9.3 | About 1 hour of agent time, 2 operator hours |
| 3 | Arm N on Snowflake, first four-arm pilot | Nothing | [docs/plans/snowflake-round-three.md](docs/plans/snowflake-round-three.md) tracks it | XL, about 1,450 lines. Phases 10 and 11, plus SF-035, SF-036 and SF-037 | 1 to 1.25 working days of agent time, 0.5 operator day, paid |
| 4 | Retire the mapping, federate Fabric | Nothing | Phases 12 to 14: retire the name map, federate the supply tables, final live check and pilot | L, about 600 lines | 1.5 working days of agent time, 1.25 operator days, paid |
| 5 | Databricks graph and the docs | Nothing | Phases 15 and 16: mapping-only Databricks graph, tool contract, two architecture pages, other docs, Snowflake runbook | XL, about 1,610 lines, mostly prose | 2.5 to 3.5 working days of agent time, 0.25 operator day, paid |
| **All** | | The code of Rounds 1 and 2, and arm S live | The rest of Rounds 1 and 2, and Rounds 3 to 5 | **XL, about 4,000 lines** | **About 5 to 6.5 working days of agent time, about 2.5 operator days** |

- **Scale:** S is under 150 changed lines. M is 150 to 450. L is 450 to 900. XL is over 900.
- **Parallel work:** The times assume agents build in parallel. The section "How agents, integrators and the reviewer work together" says how.
- **Not counted:** The times leave out user approvals, the Entra consent for federation and pilot run times.
- **Live steps:** Snowflake access no longer blocks any live step. Steps 9.3 and 9.4 can run today.
- **Release to `main`:** The pull request from `next` into `main` is the user's call.
- **Round 3:** [docs/plans/snowflake-round-three.md](docs/plans/snowflake-round-three.md) holds the task tracker. The step details and "Build agent guide for Round 3" stay in this file.
- **Updating this table:** The integrator that owns a wave updates the Done and Remaining columns when the wave merges and its gate is green.

## Overview

This proposal adds Snowflake as a second warehouse for the benchmark. One setting picks the warehouse for a whole run: `WAREHOUSE_SOURCE=snowflake` or `WAREHOUSE_SOURCE=databricks`. Databricks stays the default, so every current run works with no change.

Round 1 is built and merged. It runs the plain warehouse arms W and K on Snowflake, with data loaded by hand. This revision changes the plan from Round 2 on:

- **Semantic layer first:** Round 2 builds a Snowflake semantic layer, the Snowflake equivalent of the Databricks arm D layer. A new arm S uses it.
- **Arm N second:** Round 3 builds arm N on Snowflake. Its Neo4j graph describes the Snowflake data.
- **Native, not mapped:** New work uses Snowflake names, Snowflake SQL and a catalog read from the live database. It does not translate from Databricks names or SQL.
- **Mapping, not SQL, in the graph:** The Snowflake graph holds the semantic mapping only. That means business meaning, Snowflake tables and columns, join keys, rules and policies. It holds no SQL text, and the model writes the SQL.
- **Snowflake data first, Fabric last:** The layer starts on the 29 commercial tables, with the supply tables as a loaded copy in Snowflake. Round 4 retires the Round 1 name map and then federates the supply tables from Fabric. The end state reads Fabric through Snowflake, with no copy.
- **Databricks graph and docs:** Round 5 gives the Databricks graph the same mapping-only design. It then updates the tool contract, the two architecture pages and the other docs, and adds a Snowflake runbook.
- **Size and time:** Rounds 2 to 5 are sized XL, about 5,400 changed lines and 8.5 to 12.5 working days of agent time. About 1,200 of the lines are prose. The "Size and time estimates" section has the detail.

The questions, the golden answers and the scoring stay the same on both warehouses. The golden answers come from DuckDB, so they do not depend on the warehouse. Only the place where the agent's SQL runs changes.

The Snowflake data is loaded by hand with the scripts in `infra/snowflake/`. The harness only reads that data. It never creates or loads tables in Snowflake.

Each arm declares which warehouses it supports. An arm that has no Snowflake version is left out of a Snowflake run, and the run says so up front.

Model calls keep going through the Databricks AI Gateway on both warehouses. The Genie arm G is dropped from the Snowflake plan, and nothing replaces it. Arm S has no Genie or Cortex Analyst tool either, because arm D has none on Databricks.

## Key terms

- **Warehouse source:** The warehouse source is the platform where the agent's SQL runs for a run. The `WAREHOUSE_SOURCE` environment variable sets it.
- **Arm:** An arm is one agent setup in the benchmark. Each arm has its own prompt and tools. The arms are W, K, N, D, G and the new S.
- **Base tools:** The base tools are `list_tables`, `describe_table` and `run_sql`. Every arm except G gets them.
- **SQL backend:** A SQL backend is the code that connects to a warehouse and runs one statement as one role. Today the only real backend is Databricks.
- **Role principal:** A role principal is the login the agent uses for one business role, such as FIELD_SALES. The role decides which tables the agent may read.
- **Table catalog:** The table catalog is the frozen list of tables, columns and comments that `list_tables` and `describe_table` return.
- **Certified query:** A certified query is a fixed, reviewed SQL file, such as `semantic/shared/certified/shortest_bom_path.sql`. Arm S compiles it into a SQL function. The Snowflake graph does not store it.
- **Semantic mapping:** The mapping says what each business term means and which tables and columns hold it. It also says how tables join and which rules apply. It contains no SQL statement.
- **Metric spec:** A metric spec is the stored SQL source for one business metric. Arm N's `query_metric` tool builds its SQL from it.
- **Name map:** The name map turns a Databricks table name into its Snowflake name. For example, `pharma_demo.core.product` becomes `PHARMA_BENCH.CORE.PRODUCT`. Committed files write the database as `NEO4J_FIELD_SEMANTIC_PHARMA`, and readers swap in `SNOWFLAKE_DATABASE` at load. Round 1 uses it. New work does not, and Phase 12 removes it.
- **Native:** Native work names objects the way Snowflake shows them and writes SQL in the Snowflake dialect. It starts from the live Snowflake database, not from a Databricks name or query.
- **Snowflake semantic layer:** The layer is a set of Snowflake objects that carry business meaning: semantic views for the metrics, SQL functions for the shared tools, comments, tags and governance controls. It is the Snowflake equivalent of the Databricks layer for arm D.
- **Semantic view:** A semantic view is a Snowflake object that defines a metric once, with its measures and dimensions. It plays the role of a Databricks metric view.
- **Arm S:** Arm S is the arm that uses the Snowflake semantic layer. It is the equivalent of arm D.
- **Federation:** Federation means Snowflake reads the Fabric tables in place, through OneLake, with no copy.

## Key requirements

- **One switch:** The `WAREHOUSE_SOURCE` variable picks the warehouse for the whole run. A missing value means `databricks`. A value other than `snowflake` or `databricks` stops the run with exit code 2.
- **No change to Databricks runs:** A Databricks run must give the same tools, prompts and SQL as today. The existing tests must pass with no edits. A task may change an existing test only where its `allowed_paths` lists the file and its Goal says what to change. Such a change keeps every Databricks assertion the test makes today. No other test changes. This requirement covers Rounds 1 to 4.
- **The Round 5 exception:** Phase 15 changes arm N on Databricks. SF-025 and SF-026 may change or remove tests and pins that cover arm N's graph build, its three removed tools and the edited knowledge files, where `allowed_paths` lists them. Arms W, K, D and G keep the same tools, prompts and SQL.
- **Native Snowflake from Round 2:** New knowledge files, catalogs, SQL and layer objects use Snowflake names and Snowflake SQL. No new code passes through the name map or through `sqlglot` translation.
- **Layer before arm N:** The Snowflake semantic layer is built, deployed and checked before the first paid run. Arm N builds from the same shared knowledge and does not call the layer's objects.
- **Snowflake data before Fabric:** The layer and both arms work on Snowflake data alone until Phase 13 federates the supply tables from Fabric.
- **Graph holds mapping, not SQL:** The Neo4j graph for Snowflake stores no SQL text and no rows. The model writes the SQL from the mapping. A test fails the build if a graph property comes from a SQL field.
- **Same questions and answers:** Both warehouses use the same question set and the same golden answers. The scoring rules stay the same. Step 3.6 changes scoring code only so it can read Snowflake SQL.
- **Data load:** `scripts/snowflake_setup.py prepare` loads Snowflake from the files under `data/`. It runs `infra/snowflake/snowflake_load.sql` and `infra/snowflake/snowflake_supply_load.sql`. The harness checks row counts against the data manifest before a paid run and stops if they differ.
- **Read-only access:** The agent connects to Snowflake as one read-only role per benchmark role. The read-only SQL guard checks every statement in the Snowflake dialect before it runs.
- **Arms declare platforms:** Each arm in `eval/config/arms.yaml` lists the warehouses it supports. A Snowflake run refuses an arm that does not list `snowflake`.
- **Clear records:** Every run record stores its warehouse source. The report never mixes Snowflake and Databricks results in one number.
- **Model calls stay on Databricks:** The agent's model calls go through the Databricks AI Gateway, as they do today. A Snowflake run still needs the operator's Databricks sign-in for the gateway.
- **Same failure rules:** A Snowflake network or server failure counts as an infrastructure failure, the same as on Databricks. A bad SQL statement stays an error the model sees.
- **Tests first, no live calls in tests:** Every Snowflake test uses a fake backend or a recorded fixture. Live checks run only after the offline checks pass.
- **New dependency needs approval:** The Snowflake driver, `snowflake-connector-python`, is a new dependency. The user must approve it before Phase 2 starts.

## Which arms run where

| Arm | What it is | Databricks | Snowflake |
|---|---|---|---|
| W | Warehouse tables only | Yes | Yes, in this plan |
| K | Warehouse tables plus the shared knowledge text | Yes | Yes, in this plan |
| N | Neo4j knowledge layer. The model writes SQL from the mapping and runs it on the warehouse. | Yes | Yes, in Round 3, with a mapping-only graph |
| D | Databricks semantic layer: metric views and Unity Catalog functions | Yes | No. It is Databricks only. |
| S | Snowflake semantic layer: semantic views and SQL functions | No | Yes, in Round 2. It is the Snowflake equivalent of D. |
| G | Databricks Genie | Yes | No. The Snowflake plan drops it. |

- **Why W and K move easily:** W and K use only the base tools. They need a Snowflake backend, a Snowflake table catalog and a prompt that names the Snowflake SQL dialect.
- **Why N moves with some work:** The Neo4j graph holds no warehouse rows. On Snowflake it also holds no SQL. It holds the mapping from business meaning to Snowflake tables and columns, and the model writes the SQL. The mapping needs Snowflake names, so Round 3 builds it from the native knowledge with no translation.
- **Why D stays on Databricks:** D depends on Unity Catalog metric views and functions. Arm S is its Snowflake equivalent, built in Round 2 from Snowflake semantic views and SQL functions.
- **Why S is a separate arm:** S and D use different platform objects, so they are separate arms. They share the tool contract, so each S tool has a D partner and an N partner.
- **Why G is dropped:** G depends on the Genie service. The plan builds no Snowflake replacement for it, and Cortex Analyst is out of scope.

## What is comparable

Snowflake and Databricks runs are meant to be compared. Model calls go through the Databricks AI Gateway on both, so the model is a constant. The parts below are the same or different.

**Same on both platforms**
- **Model:** Both use Claude Opus 5.5 through the same gateway.
- **Questions and answers:** Both use the same question set and answer keys.
- **Scoring and report:** The scoring, the AI grader and the report are the same code.
- **Tool contract:** Arms S and D expose eight paired tools with the same inputs and outputs. A test checks that each pair gives equal results. Arm N shares five of them: get context, describe object, join path, get reference and check policy.
- **Arms W, K and N:** They run on both platforms with the same prompts and guards. Only the SQL dialect and the table names differ.

**Different, by design**
- **Arm D and arm S:** They are equivalents, not copies. D uses Unity Catalog functions and metric views. S uses Snowflake semantic views and SQL functions. A score gap between them includes platform effects as well as layer effects.
- **Arm G:** Genie has no Snowflake counterpart, and the plan builds no Cortex Analyst arm. Databricks runs five arms and Snowflake runs four.
- **Arm N:** Arm N holds mapping and no SQL, so the model writes the SQL for metrics and for the supply and bill-of-materials traces. Arms S and D run SQL stored in the warehouse. The comparison tests an executable layer against a mapping layer.
- **Governance:** Both platforms mask `PAT_KEY` and filter `IC_GOAL` rows. The mechanism differs. Databricks uses a mask and a row filter. Snowflake uses two secure views, because the account is Standard Edition. Step 6.0 checks that the views behave the same inside a function.
- **Audit source:** Databricks reads its own query history. Snowflake reads Snowflake query history.

**Limits on a like-for-like comparison**
- **Supply tables:** Until Phase 13, the 14 supply tables are a loaded copy in Snowflake. After federation, Snowflake reads them from Fabric. Query speed, and so run time and credit cost, can change.
- **Databricks gateway:** Model calls go through the Databricks AI Gateway on both platforms. A Snowflake-only customer needs a Databricks workspace to run the benchmark. The reports count gateway errors apart from warehouse errors.
- **Databricks arm N:** The Databricks graph today stores each metric's source query, its measure expression and the certified query text. Arm N runs them through `query_metric`, `trace_supply_exposure` and `shortest_bom_path`. Until Phase 15 gives the Databricks graph the same change, arm N is not like for like across the two platforms.
- **Neo4j graph:** The graph describes one warehouse at a time. Arm N on Snowflake and arm N on Databricks cannot share the Aura instance at the same time. They run one after the other, with the reset step between.

## Approach

The harness already has a clean split between the tools and the warehouse. Every SQL call goes through one `SqlBackend` protocol in `src/pharma_eval/agent/sql_backends.py`. The plan adds a second backend behind that protocol and picks it with the new setting.

The nine steps below are the Round 1 approach, and they are built. Steps 4 to 6 map names and translate SQL. Rounds 2 to 4 replace that with a native approach. The knowledge files, the catalog and the layer use Snowflake names and Snowflake SQL, written by hand or compiled from the shared knowledge. The Round 1 mapping stays in place until Phase 12 retires it.

1. **Add the setting:** Read `WAREHOUSE_SOURCE` once at start-up into a typed value. Add `SNOWFLAKE` to the `Platform` enum in `src/pharma_semantic/shared/tool_contract.py`.
2. **Add the backend:** Write `snowflake_backend()` next to `databricks_backend()`. It reuses the existing `DbApiBackend` class, because the Snowflake driver follows the same DB-API standard. Each role signs in with its own key pair from `.env`.
3. **Classify errors:** Teach `src/pharma_eval/agent/infra.py` the Snowflake driver's network and server errors. This keeps one rule for what ends a run.
4. **Map names:** Build one name map from Databricks names to Snowflake names. The Snowflake tables sit in one database, `PHARMA_BENCH`. The supply tables sit in its `SUPPLY` schema as a loaded copy, so the first phases need no federation to Fabric. Phase 13 adds federation later.
5. **Freeze a Snowflake catalog:** Build the Snowflake table catalog from the Databricks one through the name map, so the comments stay the same. `list_tables` and `describe_table` read the catalog that matches the run's warehouse. The preflight checks it against the live database.
6. **Translate arm N's SQL:** Use `sqlglot`, which the project already uses, to turn each metric spec from Databricks SQL into Snowflake SQL. Write the two recursive certified queries by hand, because they use Databricks-only functions such as `POSEXPLODE` and `MIN_BY` over a `STRUCT`. Check every result against the DuckDB golden answers.
7. **Filter arms:** Add a `platforms:` list to each arm in `arms.yaml`. The harness drops or refuses arms that do not support the chosen warehouse.
8. **Adjust prompts:** Name the SQL dialect in the W, K and N prompts from the setting. The knowledge text for K shows Snowflake table names on a Snowflake run.
9. **Grant roles by hand:** Add `infra/snowflake/snowflake_roles.sql`. It creates one read-only role and one key-pair user per benchmark role, with the same table access as `infra/databricks/sql/grants_pharma.sql`. The operator runs it in Snowsight, like the load scripts.

## Phased implementation plan

The work runs in five rounds. Round 1 is the MVP and is built. Round 2 builds the Snowflake semantic layer and arm S. Round 3 builds arm N on Snowflake. Round 4 retires the Round 1 mapping and federates the supply tables from Fabric. Round 5 gives the Databricks graph the same mapping-only design and updates the docs.

Sizes use changed lines, including tests. The project rule caps one change at about 400 lines, so each phase below is one review round unless marked otherwise.

### Round 1: MVP

- **MVP scope:** The MVP runs arms W and K on Snowflake with the loaded data. Model calls go through the Databricks AI Gateway.
- **Size:** The MVP is about 1,760 changed lines across twelve sandwright tasks, plus the manual Snowflake setup and a paid pilot.
- **Why this cut:** W and K use only the base tools. They prove the connection, the roles, the read-only guard, the table catalog and the scoring end to end. They need no SQL translation.
- **Left out of the MVP:** Arm N, the Snowflake layer and federation wait for Rounds 2 to 4. Arm D and arm G stay on Databricks.

| Phase | Name | Size | Depends on | Can run in parallel with |
|---|---|---|---|---|
| 0 | Manual Snowflake setup | Small, about 110 lines of SQL and tests, plus 20 lines of settings already done | Nothing | Every other phase |
| 1 | Setting, platform and arm filter | Medium, about 260 lines, two tasks | Nothing | Phase 0 |
| 2 | Snowflake SQL backend and query history | Large, about 435 lines, three tasks | Phase 1, driver approval | Phases 3 and 4 |
| 3 | Table catalog, name map, guard and scoring | Large, about 450 lines, four tasks | Phase 1 | Phases 2 and 4 |
| 4 | Prompts and knowledge text for W and K | Medium, about 240 lines | SF-007 and SF-008 from Phase 3 to start, Phase 3 to merge | Phase 2 |
| 5 | Live checks and the MVP pilot | Medium, about 260 lines of code and a short report; paid run | Phases 0 to 4 | Nothing |

#### How to read the steps

- **Step:** A step is one unit of work. Its number shows its phase, so step 2.3 belongs to Phase 2.
- **Task:** Agent steps are grouped into sandwright tasks SF-001 to SF-012. Each agent step names its task. Operator steps stay outside sandwright.
- **Owner:** The owner is either an agent, which writes code or SQL, or the operator, who runs things by hand.
- **Size:** The size counts changed lines, tests included. Operator steps give a time instead.
- **Done when:** This line is the acceptance rule. Each agent step writes a failing test for it before the code, as `CLAUDE.md` requires.

#### Phase 0: Manual Snowflake setup

- **Goal:** The goal is a loaded, read-only Snowflake database the harness can reach, with the same access rules as Databricks.
- **How to build it:** An agent writes the scripts in task SF-003. The settings names are already in `.env.sample`. The operator runs the scripts by hand.
- **Account edition:** The account is Standard Edition, checked on 2026-12-16. It refuses `SHOW ROW ACCESS POLICIES` and `SHOW MATERIALIZED VIEWS` as unsupported features. Step 9.0a replaces the two Enterprise policies with secure views.

**Step 0.1: Load the data.** Owner: operator. Size: about 30 minutes. Status: done on 2026-12-16 by `scripts/snowflake_setup.py prepare`, as part of step 0.5. All 43 tables loaded into `PHARMA_BENCH`. The tables in `NEO4J_FIELD_SEMANTIC_PHARMA` belong to another user, so that database is neither read nor changed.
- **Work:** `scripts/snowflake_setup.py prepare` creates `PHARMA_BENCH`, uploads the 43 parquet files to its two stages and runs `snowflake_load.sql` and `snowflake_supply_load.sql`. It stops if `PHARMA_BENCH` exists and it did not make it.
- **Done when:** The preflight in the same run accepts every table's row count and fingerprint.

**Step 0.2: Write the roles script.** Owner: agent, task SF-003. Size: about 60 lines of SQL. Status: done.
- **Work:** The agent writes `infra/snowflake/snowflake_roles.sql`. It creates the four roles FIELD_SALES, COMP_ANALYST, MARKET_ACCESS and SUPPLY_PLANNER. It also creates `PHARMA_LAYER_READER` for arm S, granted only to the service user.
- **Grants:** Each role gets read access to the data schemas BIZ, CORE, MART, RAW_3P, REF, SANDBOX and SUPPLY. No role gets access to STAGING or VG.
- **Other objects:** The script creates an X-Small virtual warehouse with a short auto-suspend. It creates one shared service user that holds all four roles, as the user decided. It creates an auditor role and an auditor user that can read the service users' query history.
- **Done when:** The grants match `infra/databricks/sql/grants_pharma.sql` for the data tables. The service user has no default secondary roles, so each session runs as one persona. Only arm S turns on a second role, the layer reader.

**Step 0.3: Write the governance script.** Owner: agent, task SF-003. Size: about 50 lines of SQL and tests. Status: done, replaced by step 9.0a. The lines below describe the Enterprise script.
- **Work:** The agent writes `infra/snowflake/snowflake_governance.sql`. It mirrors the two controls in `semantic/databricks/governance/40_governance.sql`.
- **Mask:** A masking policy shows `***MASKED***` for `RAW_3P.PATHPT_LVL.PAT_KEY` to every role. This enforces POL-PHI-02.
- **Row filter:** A row access policy lets only FIELD_SALES and COMP_ANALYST read rows of `CORE.IC_GOAL`. This enforces POL-IC-03.
- **Done when:** Each policy's comment names its policy id, and every statement is safe to run again. A test checks that the script names the same roles, table and column as `40_governance.sql`. The auditor reads the Databricks file, so this test keeps the two files in step.

**Step 0.4: Add the settings.** Owner: maintainer, outside sandwright. Size: about 20 lines. Status: done in commit 7415322d.
- **Work:** The maintainer adds the new names to `.env.sample` by hand, because sandwright tasks cannot edit `.env` files. They are `WAREHOUSE_SOURCE`, `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_WAREHOUSE`, `SNOWFLAKE_DATABASE`, and `PHARMA_SF_<ROLE>_USER` and `PHARMA_SF_<ROLE>_PRIVATE_KEY_PATH` for FIELD_SALES, COMP_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER and AUDITOR. With one shared user, the four role entries hold the same user and key path.
- **Done when:** Each name has a one-line comment, and no value is filled in.

**Step 0.5: Run the setup and make the keys.** Owner: operator. Size: about 30 minutes. Status: done on 2026-12-16. The preflight accepted 43 row counts, 43 fingerprints, the mask, the row filter and the closed base tables. The semantic layer was not deployed at that point. Step 9.1 deployed and checked it the same day.
- **Work:** The operator runs `uv run scripts/snowflake_setup.py prepare`. It loads the data, runs the roles, governance and deploy role scripts, makes a key pair for each service user, sets each public key and fills in `.env`. It then runs the preflight, freezes the native catalog and compiles the layer. The operator reviews the deploy plan and runs the `deploy` stage.
- **Account-wide objects:** The warehouse `PHARMA_BENCH_WH`, the eight `PHARMA_*` and persona roles and the three service users are shared by the whole account. A separate database does not isolate them.
- **Done when:** Each role and the auditor can sign in with their key from the command line.

**Step 0.6: Check access by hand.** Owner: operator. Size: about 15 minutes. Status: not started.
- **Work:** The operator signs in as each role and runs five checks.
- **Done when:** `PAT_KEY` shows as masked for every role. MARKET_ACCESS and SUPPLY_PLANNER see no `IC_GOAL` rows. FIELD_SALES and COMP_ANALYST see all of them. No role can read the two base tables in `GOVERNANCE`. No role can create or change a table.

#### Phase 1: Setting, platform and arm filter

- **Goal:** The goal is a harness that knows which warehouse it targets and which arms may run there.
- **How to build it:** Task SF-001 goes first. It fixes the shared types that Phases 2 to 4 build on, so it merges before they start. Task SF-002 follows it.

**Step 1.1: Read the setting.** Owner: agent, task SF-001. Size: about 60 lines. Status: done.
- **Work:** The agent adds a `WarehouseSource` value with `databricks` and `snowflake`. It is read once from `WAREHOUSE_SOURCE` in `src/pharma_eval/agent/config.py`.
- **Done when:** A missing value gives `databricks`. A bad value raises a config error. The CLI then exits 2 with a message that names the variable and the allowed values.

**Step 1.2: Add the platform value.** Owner: agent, task SF-001. Size: about 30 lines. Status: done.
- **Work:** The agent adds `SNOWFLAKE` to `Platform` in `src/pharma_semantic/shared/tool_contract.py`. Tool records and executed statements use the new value.
- **Kept out:** The value stays out of `CATALOGS` in `src/pharma_eval/scoring/route.py`, because the crossing rule counts those entries. It also stays out of `for_platform` in `pharma_load`, which describes where the source data lives.
- **Generated files:** `contracts/results.schema.json` and `contracts/tools.md` list the platforms. `contracts/` is a protected path for sandwright, so the maintainer updated both files ahead of the task in commit 7415322d. Both already list `snowflake`.
- **Done when:** mypy passes. Every place that branches on `Platform` handles the new value or raises.

**Step 1.3: Declare platforms per arm.** Owner: agent, task SF-002. Size: about 70 lines. Status: done.
- **Work:** The agent adds a required `platforms:` list to each arm in `eval/config/arms.yaml`. `load_arms_config` reads it. W and K list both warehouses. N, D and G list only `databricks`.
- **Done when:** A missing or unknown platform in `arms.yaml` fails the config load with a clear error.

**Step 1.4: Filter arms at run start.** Owner: agent, task SF-002. Size: about 50 lines. Status: done.
- **Work:** The agent makes the run check every asked arm against the warehouse source before the first model call.
- **Done when:** A Snowflake run that asks for N, D or G exits 2 and names the arm and the warehouse. A Databricks run is unchanged.

**Step 1.5: Stamp the warehouse on every record.** Owner: agent, task SF-002. Size: about 50 lines. Status: done.
- **Work:** The agent adds the warehouse source to the run manifest and to each run record, in the field `warehouse_source`. Scoring reads it.
- **Schema:** `contracts/results.schema.json` allows no extra fields, and sandwright tasks cannot edit `contracts/`. The maintainer adds the optional field `warehouse_source` with the values `databricks` and `snowflake` before SF-002 runs.
- **Arm key:** The `platforms:` key is required. SF-002 may add `platforms: [databricks]` to the inline arm YAML in two existing tests, and change nothing else in them.
- **Done when:** Old records with no stamp read as `databricks`. A scoring report refuses to put Snowflake and Databricks records in one number.

#### Phase 2: Snowflake SQL backend and query history

- **Goal:** The goal is a backend that runs one statement on Snowflake as one role, and an auditor that can read Snowflake's query history.
- **How to build it:** Task SF-004 adds the driver, the sign-ins and the environment check. Tasks SF-005 and SF-006 then run at the same time. The driver dependency must be approved first.
- **Moved to Round 2:** Server-side parameter binding moves to step 8.2. The base tools never pass parameters. Only the layer tools bind values.

**Step 2.1: Add the driver.** Owner: agent, task SF-004. Size: about 5 lines, plus the lock file. Status: done.
- **Work:** The agent adds `snowflake-connector-python` to `pyproject.toml` and updates `uv.lock`.
- **Done when:** The user has approved the dependency. `uv run pytest` passes with it installed.

**Step 2.2: Add Snowflake sign-in per role and for the auditor.** Owner: agent, task SF-004. Size: about 70 lines. Status: done.
- **Work:** The agent adds a `snowflake:` block per role to `eval/config/principals.yaml`. The block holds the `.env` names of the role's user and key path, and the role name written out, such as `role: FIELD_SALES`. A role name is not a secret. The agent adds the same block for the auditor, whose role is `PHARMA_AUDITOR`. A Pydantic model reads each block.
- **Done when:** An unset key path raises one error. The error lists every missing name and never shows a value.

**Step 2.3: Check the right environment.** Owner: agent, task SF-004. Size: about 50 lines. Status: done.
- **Work:** `needed_env` in `config.py` loops over the `Service` enum and reads only the Databricks block. The agent adds a Snowflake service. A Snowflake run then needs the Snowflake names from step 2.2. A Databricks run needs the Databricks warehouse names. Both need the AI Gateway profile.
- **Done when:** `needed_env` and `require_environment` return and report the Snowflake names, shown by unit tests. SF-012 makes the run command use them, so a Snowflake run with an unset name stops before any paid call. The message lists every unset name.

**Step 2.4: Build the backend.** Owner: agent, task SF-005. Size: about 110 lines. Status: done.
- **Work:** The agent writes `snowflake_backend()` next to `databricks_backend()` in `src/pharma_eval/agent/sql_backends.py`. It reuses `DbApiBackend`. Each connection opens with the role's user, key, role, warehouse and database. It sets `STATEMENT_TIMEOUT_IN_SECONDS`.
- **Parameters:** The backend raises an error if a caller passes parameters. Round 1 needs none.
- **Numbers:** Snowflake returns many computed numbers as `Decimal`, such as averages and divisions. The run loop writes unknown types as text with `json.dumps(..., default=str)`, so the model would see `"12.5"` as a string. Databricks decimals reach the model as text today, and that stays. The Snowflake backend turns a `Decimal` into a float. `plain_value` stays the same, so Databricks runs do not change.
- **Done when:** A fake connection shows the role and timeout are set. Rows stop at the row limit, and the truncation flag is right. A `Decimal` reaches the model as a number.

**Step 2.5: Classify Snowflake errors.** Owner: agent, task SF-005. Size: about 70 lines. Status: done.
- **Work:** The agent teaches `src/pharma_eval/agent/infra.py` the Snowflake driver's network errors, sign-in server errors and 429 or 5xx errors. A statement timeout becomes a `SqlTimeoutError`.
- **Done when:** Recorded driver errors show three things. A dropped connection ends the run as an infrastructure failure. A timeout reaches the model as a timeout. A bad column reaches the model as a SQL error.

**Step 2.6: Read Snowflake query history for the auditor.** Owner: agent, task SF-006. Size: about 130 lines. Status: done.
- **Work:** The agent adds a Snowflake `QueryHistorySource` next to the Databricks one in `src/pharma_eval/scoring/audit_history.py`. It signs in as the auditor from step 2.2. It reads `INFORMATION_SCHEMA.QUERY_HISTORY_BY_USER`, which has no delay.
- **Limits:** This function covers only the last 7 days and returns at most 10,000 rows per call. It has no statement id to page on, so the reader pages by time window. The audit must run within 7 days of the run.
- **Matching:** With one user per role, the reader matches each statement to its user. With one shared user, it matches on the role name instead.
- **Done when:** A recorded fixture shows each statement matched to its role. A time window that returns the row limit raises an error, so the audit cannot undercount.

#### Phase 3: Table catalog, name map, guard and scoring

- **Goal:** The goal is correct base tools and correct scoring on Snowflake.
- **How to build it:** Task SF-007 builds the name map and catalog first, because Phase 4 and the scoring step need them. Phase 12 later retires the map. Tasks SF-008 and SF-010 follow it. Task SF-009 has no dependency and can start at once.

**Step 3.1: Build the name map.** Owner: agent, task SF-007. Size: about 80 lines. Status: done.
- **Work:** The agent writes one module that maps Databricks names to Snowflake names and back. The map starts from the physical names after `ResourceNames.physical`, so environment renames still work.
- **Mapping:** `pharma_demo.<schema>.<table>` becomes `<database>.<SCHEMA>.<TABLE>`. `supply_demo.dbo.<table>` becomes `<database>.SUPPLY.<TABLE>`. Two-part names such as `core.ic_goal` map too. The database name comes from `SNOWFLAKE_DATABASE`.
- **Done when:** Every table in `contracts/tables.json` maps to exactly one Snowflake table and back. An unknown name raises an error.

**Step 3.2: Build the Snowflake table catalog.** Owner: agent, task SF-007. Size: about 100 lines. Status: done.
- **Work:** The agent writes a build command that makes `eval/config/tables.snowflake.json` from `contracts/tables.json`. It uses the name map and a type map. The comments stay word for word the same, so arms see the same text on both warehouses.
- **Location:** The file sits in `eval/config/`, because sandwright tasks cannot write to `contracts/`. A box can then run the fresh-build test itself.
- **Done when:** The committed file matches a fresh build. Every column has a Snowflake type.

**Step 3.3: Pick the catalog and stamp the platform.** Owner: agent, task SF-008. Size: about 90 lines. Status: done.
- **Work:** The harness config already has a `table_catalog` setting. The agent points it at the Snowflake file on a Snowflake run, but only when the harness names `contracts/tables.json`. Any other value is used as written. The database part of each name is swapped at load when `SNOWFLAKE_DATABASE` differs from the committed `NEO4J_FIELD_SEMANTIC_PHARMA`. SF-008 proves this with a fake Snowflake backend. The base tools in `src/pharma_eval/agent/base_tools.py` stamp the run's platform instead of the fixed `Platform.DATABRICKS`. A Snowflake set of base tool descriptions in `src/pharma_semantic/shared/tool_contract.py` replaces the Databricks catalog text on a Snowflake run.
- **Done when:** On a Snowflake run, `list_tables` returns Snowflake names in lower case, which Snowflake accepts unquoted. `describe_table` samples rows through the Snowflake backend. Every tool record shows `snowflake`. The tool descriptions hold no Databricks catalog text, and the Databricks descriptions do not change.

**Step 3.4: Prove the read-only guard on Snowflake.** Owner: agent, task SF-009. Size: about 50 lines. Status: done.
- **Already covered:** `src/pharma_eval/agent/sql_guard.py` allows only `SELECT` or `WITH` as the first word. It already forbids `USE`, `SET`, `CALL`, `EXECUTE`, `COPY`, `PUT`, `INTO` and `ALTER`, and it rejects `$$` strings.
- **Work:** The agent adds tests that prove each Snowflake write form is rejected. The agent then closes the gaps that can hide inside a `SELECT`. These are stage reads such as `FROM @stage`, `SYSTEM$` functions, `GET_DDL` and `RESULT_SCAN`.
- **Done when:** A test rejects each form, and every current guard test still passes.

**Step 3.5: Set the fence for Snowflake.** Owner: agent, task SF-008. Size: about 30 lines. Status: done.
- **Work:** The agent makes the semantic fence refuse the STAGING and VG schemas and the `SNOWFLAKE` system database on a Snowflake run. The role grants already block STAGING and VG, so the fence is a second guard there.
- **Where:** `semantic_fence` takes a `platform` argument that defaults to Databricks. On Snowflake it adds these entries and keeps the POL-GOV-04 entries. `policies.yaml` does not change.
- **Done when:** `run_sql` refuses a statement that reads any of them and records the refusal.

**Step 3.6: Score and audit Snowflake SQL.** Owner: agent, task SF-010. Size: about 100 lines. Status: done.
- **Problem:** Route scoring in `src/pharma_eval/scoring/route.py` keys on Databricks names, so every Snowflake run would score a route recall of 0. The auditor parses SQL with only the `databricks` and `tsql` dialects in `compare.py`. Snowflake-only SQL would then read as touching no tables and pass the audit unchecked.
- **Work:** The agent maps Snowflake names back through the name map before route scoring and auditing. The agent adds the `snowflake` dialect to the parser.
- **Auditor checks:** `auditor.py` runs its Databricks checks only when a statement's platform is `databricks` or empty. The agent makes a `snowflake` statement go through the same checks after its names are mapped back.
- **Crossing:** On Snowflake every table sits in one database, so the "did not cross" label has no meaning. A run whose record has warehouse source `snowflake` gets the crossing label `not applicable`, even with no agent SQL. Table 5 shows that column only when a row has the label. The `unknown` label for missing Genie SQL is checked first.
- **Unknown names:** A name the map does not know stays as written, in lower case. The auditor still checks it by schema and table name.
- **Done when:** A recorded Snowflake run scores the same route recall and audit result as the same statements in Databricks names. Snowflake-only SQL that reads `CORE.IC_GOAL` as an excluded role, or a SANDBOX table, gives the POL-IC-03 or POL-GOV-04 violation. Snowflake SQL that reads `INFORMATION_SCHEMA` gives a fence flag.

#### Phase 4: Prompts and knowledge text for W and K

- **Goal:** The goal is prompts that tell the model the right SQL dialect, table names and platform facts.
- **How to build it:** Task SF-011 builds it. It touches the prompt code and the platform lines in five knowledge files. It starts when SF-007 merges, because it renders names through the map.

**Step 4.1: Write the Snowflake platform text.** Owner: agent, task SF-011. Size: about 50 lines. Status: done.
- **Work:** The agent adds a Snowflake version of the "Data platforms" block in `src/pharma_eval/agent/prompts.py`. It names one Snowflake database and tells the model to write Snowflake SQL. It shows the full name form `<database>.schema.table`, in lower case as `list_tables` shows it, and says the supply tables sit in the SUPPLY schema.
- **Done when:** The Snowflake text says the same things as the Databricks text, in the same order, apart from the platform facts.

**Step 4.2: Render names through the map.** Owner: agent, task SF-011. Size: about 40 lines. Status: done.
- **Work:** On a Snowflake run, `system_prompt` and `knowledge_text` render names through `ResourceNames.physical` first and then the name map, which starts from physical names.
- **Done when:** The K knowledge text names each table by its Snowflake name.

**Step 4.3: Fix the platform facts in K's knowledge text.** Owner: agent, task SF-011. Size: about 90 lines. Status: done.
- **Problem:** `knowledge_text` serves the values in every file in `semantic/shared/knowledge`. YAML comments are dropped. Five files describe Databricks and Fabric in their values.
- **Files:** `platforms.yaml` describes Unity Catalog and the Fabric foreign catalog. `domain.yaml` line 30 says where each platform stores the NDC. `join_paths.yaml` lists platforms per path and says Fabric has no recursive CTEs. `semantic_model.yaml` names Databricks and Fabric in its model descriptions. `metric_specs.yaml` holds SQL on the foreign catalog, which the name map renders.
- **Work:** The user chose option (a). The agent adds a Snowflake version of only these platform lines, as overlay files in `semantic/shared/knowledge/snowflake/`. The five base files do not change, so the Databricks K text stays the same byte for byte.
- **Recursive walks:** The Snowflake text says that recursive CTEs work on Snowflake. This is a true platform fact, so it replaces the Fabric limit.
- **Kept as written:** The key names in `reference_sets.yaml` and the file `reference/prior_decisions.json` stay the same, because they are historical records.
- **Done when:** The Snowflake K text describes only Snowflake. It differs from the Databricks K text only in the lines the decision lists.

**Step 4.4: Lock both prompts with tests.** Owner: agent, task SF-011. Size: about 60 lines. Status: done.
- **Work:** The agent adds snapshot tests for the W and K prompts on both warehouses.
- **Done when:** The Databricks prompts match today's text byte for byte. The Snowflake prompts hold no `pharma_demo`, `supply_demo`, Unity Catalog or foreign catalog text.

#### Phase 5: Live checks and the MVP pilot

- **Goal:** The goal is proof that W and K work end to end on Snowflake before any large batch.
- **How to build it:** Task SF-012 builds the preflight with recorded fixtures. One operator runs the live steps after Phases 0 to 4 merge. Every paid step needs the user's go.

**Step 5.1: Build the Snowflake preflight and wire the run.** Owner: agent, task SF-012. Size: about 210 lines. Status: done.
- **Wiring:** `open_runner` and `run_needs` in `cli.py` open one Snowflake backend per run, with one connection per role, and ask for the Snowflake names on a Snowflake run. `cmd_manifest` in `bench.py` freezes a Snowflake manifest with an empty Genie space id. No earlier task does this, so SF-012 does it last.
- **Work:** The agent adds the command `pharma-eval snowflake-preflight`. It signs in as each role and as the auditor, and checks `CURRENT_ROLE()`. It compares row counts with `data/manifest.json`, leaving out the VG views. It checks the mask and the row filter from step 0.3 by behaviour, with SELECT only, as the hand checks in step 0.6 do.
- **Done when:** A recorded fixture passes. A changed row count or a missing policy stops the preflight with exit 2. A Snowflake run with a fake connection opens one connection per role, uses the Snowflake catalog, and stops before any paid call when a Snowflake name is unset.

**Step 5.2: Check the catalog against the live database.** Owner: agent, task SF-012. Size: about 50 lines. Status: done.
- **Work:** The agent adds a check to the preflight. It compares `eval/config/tables.snowflake.json` with the live `INFORMATION_SCHEMA.COLUMNS`.
- **Done when:** A missing table, a missing column or a changed type stops the preflight and names it.

**Step 5.2a: Pin the Snowflake runtime inputs.** Owner: agent, task SF-013. Size: about 40 lines. Status: done.
- **Work:** The agent adds a test pin that hashes the Snowflake knowledge overlays and `eval/config/tables.snowflake.json`, the way `RUNTIME_LAYER` pins `eval/config`. K's `layer_snapshot` already hashes the Snowflake knowledge text on each record, but the pilot needs a fixed pin before it starts.
- **Done when:** The pin test passes on the merged files, and a change to any covered file makes it fail.

**Step 5.2b: Wire the Snowflake query history into the audit.** Owner: agent, task SF-014. Size: about 150 lines. Status: done.
- **Work:** The agent connects SF-006's `SnowflakeQueryHistory` to the audit. On a Snowflake run, the audit asks for history by the run's Snowflake role, stamps history statements with the `snowflake` platform, and reads history through the auditor's own sign-in. A history read gets its full 10,000 rows, while agent queries keep `ROW_LIMIT`.
- **Done when:** A recorded Snowflake audit matches every statement to its role, and the 10,000-row test passes on the real backend class with a fake connection.

**Step 5.3: Run the offline gate.** Owner: operator, outside sandwright. Size: about 20 minutes. Status: done. The full gate and CI passed on the Round 2 tip, which holds all of Round 1.
- **Work:** The operator runs `uv run pytest`, `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` once on the Round 1 tip.
- **Done when:** All four pass.

**Step 5.4: Run the preflight live.** Owner: operator. Size: about 10 minutes. Status: done on 2026-12-16 as part of step 9.1.
- **Work:** The operator runs the preflight with `WAREHOUSE_SOURCE=snowflake`.
- **Done when:** Every role passes every check.

**Step 5.5: Run the MVP pilot.** Owner: operator. Size: about 1 hour; paid. Status: skipped by the user on 2026-12-11. W and K run in the Phase 11 pilot with arms S and N.
- **Work:** The operator runs a few questions on W and K on Snowflake, then scores and audits them. The user gives the go and the dollar cap first.
- **Done when:** Every run finishes or stops with a clear reason. Scoring works, and the audit matches every statement to its role.

**Step 5.6: Write the pilot report.** Owner: agent, outside sandwright. Size: about 80 lines of notes. Status: moved to step 11.2.
- **Work:** The agent writes a short report. It covers model cost, Snowflake credits, audit results and any problems found. It puts the scores next to the same questions' Databricks results.
- **Done when:** The report ends with a clear go or no-go for the next round.

#### Sandwright tasks for Round 1

| Task | Steps | Size | Depends on | Notes |
|---|---|---|---|---|
| SF-001 | 1.1, 1.2 | about 90 lines | Nothing | Sensitive path. `contracts/` is already updated. |
| SF-002 | 1.3, 1.4, 1.5 | about 170 lines | SF-001 | `eval/config/arms.yaml` is a sensitive path. |
| SF-003 | 0.2, 0.3 | about 110 lines | Nothing | One shared user. Step 9.0a replaces the governance script. |
| SF-004 | 2.1, 2.2, 2.3 | about 125 lines | SF-002 | `pyproject.toml`, `uv.lock` and `principals.yaml` are sensitive paths. |
| SF-005 | 2.4, 2.5 | about 180 lines | SF-004 | Backend and error rules. Fixtures in `tests/fixtures/snowflake/backend/`. |
| SF-006 | 2.6 | about 130 lines | SF-004 | Query history reader. Fixtures in `tests/fixtures/snowflake/history/`. |
| SF-007 | 3.1, 3.2 | about 180 lines | SF-001 | Name map and Snowflake catalog. |
| SF-008 | 3.3, 3.5 | about 120 lines | SF-007, SF-002 | Uses a fake backend. `tool_contract.py` is a sensitive path. |
| SF-009 | 3.4 | about 50 lines | Nothing | Guard tests and gaps. |
| SF-010 | 3.6 | about 100 lines | SF-007, SF-002 | Scoring and audit on Snowflake. |
| SF-011 | 4.1 to 4.4 | about 240 lines | SF-007, SF-008 | Prompts and K text, option (a). `semantic/` is a sensitive path. |
| SF-012 | 5.1, 5.2 | about 260 lines | SF-002, SF-003, SF-004, SF-005, SF-007, SF-008 | Wires Snowflake into the run. Recorded fixtures only, in `tests/fixtures/snowflake/preflight/`. |
| SF-013 | 5.2a | about 40 lines | SF-012 | Runtime pin for the Snowflake inputs. Must merge before the pilot. |
| SF-014 | 5.2b | about 150 lines | SF-006, SF-012 | Snowflake query history wired into the audit. Must merge before the pilot. |

- **Wave 1:** SF-001, SF-003 and SF-009 run at once.
- **Wave 2:** SF-002 and SF-007 start after SF-001 merges.
- **Wave 3:** SF-004 starts after SF-002 merges, because both change `config.py`. SF-008, SF-010 and SF-011 start after SF-007 merges.
- **Wave 4:** SF-005 and SF-006 start after SF-004 merges.
- **Wave 5:** SF-012 runs after SF-004, SF-005 and SF-008 merge.
- **Wave 6:** SF-013 and SF-014 run after SF-012 merges. SF-014 also needs SF-006.
- **Status:** SF-001 to SF-014 are done and on `main`.

### Round 2: Snowflake semantic layer and arm S

- **Round 2 scope:** Round 2 builds the Snowflake semantic layer and the new arm S that uses it. The layer covers the 29 commercial tables and the loaded supply copy. It is the Snowflake equivalent of the Databricks arm D layer.
- **What native means:** Every new file names objects as `DATABASE.SCHEMA.TABLE`, the way Snowflake shows them. The layer's SQL is Snowflake SQL. Nothing new passes through the Round 1 name map or through `sqlglot` translation.
- **Same source as arm N:** The layer and the Neo4j graph both build from the shared knowledge. They do not depend on each other. The next section explains why.
- **Size:** About 2,110 changed lines across four phases, sized L. Arm S has no Genie or Cortex Analyst tool, because arm D has none either. On Databricks, Genie belongs to arm G.
- **Live runs in Round 2:** Round 2 has no paid model run. Its live steps use Snowflake credits only. The first paid pilot is Phase 11.

| Phase | Name | Size | Depends on | Can run in parallel with |
|---|---|---|---|---|
| 6 | Native knowledge and catalog | L, about 590 lines | Round 1 merged, live check 6.0 for its decisions, which is partly done | Nothing |
| 7 | Layer compiler and deployer | L, about 800 lines, two tasks | Step 6.1 | Phase 10, the arm N code |
| 8 | Arm S tools and wiring | M, about 400 lines | Step 7.1 | Step 7.2, Phase 10 |
| 9 | Deploy the layer and run live checks | L, about 620 lines plus operator time | Phases 7 and 8 | Nothing |

#### Why N does not call the layer's objects

- **Different roles:** Arm D calls Unity Catalog functions, and arm S calls Snowflake functions. Arm N reads the mapping from its graph, and the model writes the SQL. All three start from the same shared knowledge.
- **Why the split matters:** If arm N called the Snowflake layer's functions, a score gap between S and N would no longer measure the layer. Both arms would run the same objects.
- **What N maps to:** The graph holds Snowflake table and column nodes, so it does map to the data. It does not map to the layer's functions or views.

#### Why the graph holds no SQL

- **Purpose of the graph:** The graph is a semantic mapping layer. Its job is to give the model the meaning and the structure it needs to write SQL. Stored SQL turns the graph into a query library.
- **What the Databricks graph does today:** It stores each metric's source query, measure expression and filter. It also stores the text of both certified queries. Arm N's metric and supply tools run that text. Phase 15 changes it the same way.
- **What the Snowflake graph holds instead:** A metric node holds its meaning, the source tables and columns, the grain, the filters and the column behind each dimension. The supply and bill-of-materials nodes hold the edge tables and columns, the direction, the current-row rule, the depth limit and the stop rule. The model writes the recursive SQL from them.
- **No method hint:** The graph holds facts about the data and no recipe for the two supply questions. A prose recipe would be a worked answer to two questions, and it would not generalize. A real semantic layer describes the data, and the analyst or model writes the SQL.
- **Where the SQL lives:** The SQL stays in the shared knowledge files, because arm S compiles its views and functions from it. The graph builder never reads those fields.
- **How a test keeps it true:** One test lists every property the graph build writes and fails if one comes from a SQL field. A second test uses `sqlglot`, which the project already uses, to check that each metric's mapped tables and columns match the ones the layer's SQL reads.

#### Phase 6: Native knowledge and catalog

- **Goal:** The goal is one set of knowledge files and one table catalog written in Snowflake terms. Both the layer and the graph build from them.
- **How to build it:** Step 6.0 is a live check. Steps 6.1 and 6.2 are agent tasks that use recorded fixtures.

**Step 6.0: Check what the account supports.** Owner: operator with an agent. Size: S, about 1 hour. Status: partly done. The edition is Standard, and the account already holds semantic views. Step 0.5 is done, so nothing blocks the other checks. Task R3-13 in the Round 3 tracker records what the live runs showed.
- **Work:** The operator confirms three things on the live account. First, `CREATE SEMANTIC VIEW` works, and a read-only role can query the view. Second, a SQL table function can run a recursive CTE. Third, the two secure views from step 9.0a still see the calling role inside a function and inside a semantic view.
- **Done when:** Each check has a one-line result in the task file of SF-015. If the second or third check fails, Phase 7 changes, and the plan goes back to the user before any code starts.

**Step 6.0a: Record the shared Snowflake fixtures.** Owner: agent, task SF-031. Size: S, about 120 lines. Status: done.
- **Work:** The agent writes the fixtures that more than one task needs, in `tests/fixtures/snowflake/shared/`. They are `INFORMATION_SCHEMA.COLUMNS` rows for the 29 commercial tables, query history rows, and `SHOW` output for semantic views and functions. With no Snowflake access, the agent writes them by hand from Snowflake's documented formats and marks each file UNTESTED.
- **Done when:** Every fixture loads through a typed model, and each file carries the UNTESTED mark. A test lists every fixture still marked UNTESTED. Step 9.1 confirms or replaces each one.

**Step 6.1: Write the native knowledge files.** Owner: agent, task SF-015. Size: M, about 320 lines. Status: done.
- **Work:** The agent writes the five platform files in full for Snowflake, with Snowflake names. It writes the 11 metric specs, 10 ratified and one unratified, and the two certified queries, trace supply exposure and shortest BOM path, in Snowflake SQL for the layer. Each one also gets structured mapping fields for the graph, written by hand, so no parser has to read the SQL. A dimension names its column and, where it is derived, its period, month or quarter. The files live in `semantic/snowflake/knowledge/`. The neutral shared files stay as they are, so the Databricks text does not change. K serves every key of a knowledge file except those in `_HIDDEN_KEYS` in `src/pharma_eval/agent/prompts.py`. The agent adds the new mapping keys to that list, so K never sees them on either platform, also after Phase 12 switches K to the native files.
- **Done when:** Each native query parses in the Snowflake dialect and reads only tables in the catalog. Each metric and trace has its mapping fields, and they name only tables and columns in the catalog. The knowledge validator passes against the manifest. A test shows that no mapping key appears in K's knowledge text, and the Databricks K text is byte-identical to before the task. The live proof against the golden answers is step 9.3.

**Step 6.2: Build the catalog from the live database.** Owner: agent, task SF-016. Size: S, about 150 lines. Status: done.
- **Work:** The agent adds the command `pharma-sf catalog`. It reads `INFORMATION_SCHEMA.COLUMNS` and the comments from the live database. It freezes the result in `eval/config/tables.snowflake.native.json` with a hash, because Round 1 uses `tables.snowflake.json` until Phase 12. The native file does not exist until the operator runs step 9.1, so the tests of SF-017 and SF-020 build a catalog from the fixtures.
- **Comments:** A column comment may be empty, as in the Round 1 catalog, because `contracts/tables.json` has none. A table comment that `contracts/tables.json` has and the live table lacks raises an error. The task also adds the 7 missing table comments to `infra/snowflake/snowflake_load.sql` and fixes the `ACCOUNT` comment, so all 14 match the contract word for word, with a test.
- **Round 1 file stays:** The Round 1 catalog stays in use until Phase 12. Step 9.4 compares the two and lists every difference. It compares names without regard to case and lists the case difference once, because Snowflake shows upper case and the Round 1 names are lower case.
- **Done when:** A recorded fixture freezes to the same bytes twice. A missing table comment that the contract has raises an error.

#### Phase 7: Layer compiler and deployer

- **Goal:** The goal is a command that builds the Snowflake layer from the native knowledge and deploys it. The command is `pharma-sf`.
- **How to build it:** Task SF-017 builds the compile step. Task SF-018 builds the deploy step after it.

**Step 7.1: Compile the layer.** Owner: agent, task SF-017. Size: L, about 500 lines. Status: done.
- **Work:** The compile reads the manifest and the native knowledge. It writes SQL files into a new schema, `PHARMA_SEMANTIC`, in the same database. The files cover these objects.
  - **Semantic views:** One semantic view defines each ratified metric. The unratified metric is compiled but kept out of the tool pair, as on Databricks.
  - **Functions:** SQL table functions serve the shared tool pairs, such as trace supply exposure, shortest BOM path, get reference and check policy.
  - **Reference tables:** The reference sets and the prior decisions load into tables.
  - **Metadata:** Table and column comments and certification tags mark deprecated and sandbox tables.
- **Plan:** The compile also writes a deploy plan. Two compiles of the same inputs write the same bytes.
- **Done when:** A test checks the byte-identical recompile. Every table and column the SQL names exists in the catalog. The committed copy comes from the test fixtures, and a test checks it.

**Step 7.2: Deploy the layer.** Owner: agent, task SF-018. Size: M, about 300 lines. Status: done.
- **Work:** The deploy runs the plan through the Snowflake backend in three phases: build, metadata and governance. Every step is safe to run again. The governance phase holds the layer's grants. Step 9.0a removed the statements that attached the two policies. The deploy writes `snapshot.json`, which holds the arm S hash over the views, function bodies, comments, tags and policies.
- **Deploy role:** The deploy needs an owner role and a user. A new script, `infra/snowflake/snowflake_deploy_role.sql`, creates the role and user, and `.env.sample` gains two names. It is a separate file because tests forbid a fifth role and write grants in `snowflake_roles.sql`. `eval/config/principals.yaml` also gains a `deployer` entry, a top-level key like `auditor`, so it does not become a benchmark role. A test shows that no arm or run path can get the deployer principal, because an owner can change data and unset the policies. The role takes ownership of the data tables, because only an owner can set table comments. The ownership grant uses `COPY CURRENT GRANTS`, or every arm loses its `SELECT` grants. Task SF-018 writes the script, the `principals.yaml` entry and a test that the script is safe to run again and holds no account-level grant. The maintainer adds the two `.env.sample` names, and the operator runs the script by hand.
- **Done when:** A fake connection shows each phase runs in order and a second run changes nothing. The snapshot hash is stable.

#### Phase 8: Arm S tools and wiring

- **Goal:** The goal is arm S, with the base tools plus eight tools that call the layer.
- **How to build it:** Task SF-019 builds it. It starts when step 7.1 merges, because it needs the function names. The maintainer first updates `contracts/tools.md` and `contracts/results.schema.json` for arm S, as in Round 1.

**Step 8.1: Write the eight arm S tools.** Owner: agent, task SF-019. Size: M, about 250 lines. Status: done.
- **Work:** Each `sf_` tool matches one contract pair, such as `sf_query_metric` for `query_metric`. It runs as the question's role and returns the standard envelope. `meta.sql` lists every statement.
- **Done when:** A fake connection shows each handler calls the right function with the right role. Each tool's input schema equals its arm N partner.

**Step 8.2: Bind values on the server.** Owner: agent, task SF-019. Size: S, about 80 lines. Status: done.
- **Work:** The Snowflake backend binds values server side. The tools pass inputs as parameters, and no value goes into the SQL text. Arm N has no stored SQL to bind, so only the layer tools use this code.
- **Done when:** A test sends a backslash, a quote and a value that looks like a marker. Each value reaches the backend only as a parameter.

**Step 8.3: Add the arm, the prompt and the fence.** Owner: agent, task SF-019. Size: S, about 70 lines. Status: done.
- **Work:** The agent adds arm S to `arms.yaml` with `platforms: [snowflake]`. Its prompt names Snowflake SQL and the eight tools. The fence refuses the `PHARMA_SEMANTIC` schema for arms W, K and N. The auditor flags the same use.
- **Done when:** A test shows arms W, K and N cannot read the schema, and arm S can.

**Step 8.4: Score arm S routes.** Owner: agent, task SF-019. Size: S, about 120 lines. Status: done.
- **Work:** Route scoring counts a metric view read as a read of its source tables, counts the tables a layer function reads and counts `sf_` tools as layer use. Databricks scores and pins do not change. The reports handle arm S where they handle arm D: context precision, the note that an object was described and the layer use table.
- **Done when:** A test scores an arm S metric statement and a path function call as arm D's partners score.

#### Phase 9: Deploy the layer and run live checks

- **Goal:** The goal is proof that the layer works on live Snowflake before any model call.
- **How to build it:** One operator runs these steps after the offline gate passes. The user approves the live deploy.

**Step 9.0: Add table fingerprints to the preflight.** Owner: agent, task SF-024. Size: M, about 220 lines. Status: done.
- **Work:** A row count cannot catch changed values. A new module, `src/pharma_eval/fingerprints.py`, writes `data/fingerprints.json` from the parquet files with DuckDB, with the manifest hash. For each table it holds the sum of each numeric column, the minimum and maximum of each date column and the distinct count of each key column. A key column is every `STRING`, `INT` and `BIGINT` column. The masked `PAT_KEY` is skipped, and so are the `VG` views. Snowflake runs one query per table as `FIELD_SALES`. The manifest stays unchanged, so its hash and the Databricks pins do not move. The preflight computes the same figures on Snowflake and compares them, with a tolerance for decimal sums. It covers all 29 commercial tables and the 14 supply tables. A missing, malformed, partial or other-manifest file is exit 2.
- **Done when:** A recorded fixture passes. One changed value in a fake table stops the preflight with exit 2, and the message names the table and the column.

**Step 9.0a: Replace the policies with secure views.** Owner: agent, task SF-034. Size: M, about 300 lines, not counting compiled files. Status: done on 2026-12-16 in commit ccce6511. The live deploy and preflight in step 9.1 passed with the secure views.
- **Why:** The account is Standard Edition, which has no masking or row access policies. Snowflake's edition table does not list secure views as an Enterprise feature, and the first run of the script confirms it. The views keep the old table names, so prompts, the catalog, the guard, scoring and the audit need no name change.
- **Base tables:** `PATHPT_LVL` and `IC_GOAL` move to the `GOVERNANCE` schema. No benchmark role gets a grant there. Admin roles and the deployer can still read them, which a masking policy would have prevented. `snowflake_load.sql` loads them there, so a reload keeps the views. `PHARMA_BENCH` is a fresh load, so no table is moved.
- **Views:** `snowflake_governance.sql` creates secure views at `RAW_3P.PATHPT_LVL` and `CORE.IC_GOAL`, with the same columns, types and comments. The first shows `***MASKED***` for `PAT_KEY` to every role. The second returns rows only when `CURRENT_ROLE()` is `FIELD_SALES` or `COMP_ANALYST`. Each view's comment stays the table's comment, because the catalog reads it. The script names each policy id in a SQL comment above its view.
- **Grants:** The governance script grants `SELECT` on the two views to `PHARMA_DATA_READER`, because the table grants in `snowflake_roles.sql` do not cover views. It revokes any grant on the two base tables. It uses `COPY GRANTS`, so a second run keeps the view grants.
- **Deploy role:** `snowflake_deploy_role.sql` gives `PHARMA_DEPLOYER` ownership of the two views and `SELECT` on the two base tables. It drops the two `APPLY ... POLICY` grants.
- **Catalog:** A view has no row count in `INFORMATION_SCHEMA`, so `pharma-sf catalog` counts the rows through the view.
- **Run order:** The load runs first, then the roles, governance and deploy role scripts, then the layer deploy. The setup script does not run `snowflake_vg_views.sql`. A later run of the governance script drops the layer's comments and tags on the two views. The operator then runs the deploy role script and `pharma-sf deploy` again.
- **Layer:** The compiler writes `COMMENT ON VIEW` and `ALTER VIEW` for the two names. The deploy no longer attaches policies. The arm S hash still covers the governance script.
- **Preflight:** The mask and row checks do not change. A new check confirms that each role is refused both base tables.
- **Done when:** A test checks that the script names the same roles, tables and column as `40_governance.sql`. The script is safe to run again. No compiled statement names a masking or row access policy. A fake role that can read a base table stops the preflight with exit 2.

**Step 9.1: Deploy and run the preflight.** Owner: operator. Size: S, about 1 hour. Status: done on 2026-12-16. The deploy succeeded. The first preflight failed on two faults in the check itself. It passed a bare `NULL` to two functions, and it did not accept the "unknown function" code 2143 as a refusal. Both are fixed, and the preflight passed without a new deploy.
- **Before it:** The operator runs `infra/snowflake/snowflake_deploy_role.sql` and sets the two deployer names in `.env`.
- **Work:** The operator runs `python -m pharma_eval.fingerprints` once for each data build, or the preflight exits 2. The operator runs `pharma-sf catalog` and keeps the frozen file, before the layer is ever deployed. The deploy writes comments on data tables, so a later freeze would serve the layer's comments to arms W and K. Then the operator compiles the layer with `--out runs-local/snowflake-layer`, so the committed fixture copy stays as it is. The deploy and the preflight get the same directory with `--plan-dir`, and arm S reads it by default. The operator reviews the deploy plan, deploys the layer and runs `pharma-eval snowflake-preflight --plan-dir runs-local/snowflake-layer`. Without it the layer is not checked. A deploy that fails or loses its connection is run again before anything else, because the layer can be left half built. This step also covers Round 1 step 5.4. The preflight checks that the layer's semantic views are listed and that each function runs as each role. For all four personas it checks that a plain session is refused the layer and an arm S session reads it. The run also compares the table fingerprints from step 9.0.
- **Done when:** Every role passes every check. No layer function reads a masked or filtered column, so step 9.3 checks the row filter through a semantic view.

**Step 9.2: Run each tool pair on Snowflake.** Owner: operator. Size: S, about 1 hour. Status: done on 2026-12-16 by `scripts/snowflake_tool_check.py run`. The run made 308 calls, of which 264 were tool calls and reference keys were read back with the rest. 302 returned data. 6 were filtered as expected, because `MARKET_ACCESS` and `SUPPLY_PLANNER` cannot see incentive goals. No call failed or came back empty. `check_policy` allowed `FIELD_SALES` and `COMP_ANALYST` and denied the other two. The run took about 3 minutes. Its credit figure is not final until 00:00 UTC on 2026-12-17, and `credits` reports it.
- **Work:** The operator runs each arm S tool with its generated calls. The run records the rows and the Snowflake credits.
- **Done when:** Every call returns rows or a clear error.

**Step 9.3: Check results against the golden answers.** Owner: operator. Size: S, about 1 hour. Status: not started.
- **Work:** The operator runs each metric and both certified queries natively and compares the rows with the DuckDB golden answers.
- **Done when:** Every row set matches under the row rule, or the difference is written down and ruled on.
- **Bound values:** The operator runs one metric with a filter and one `check_policy` call, because binding inside them is not tested offline. The query history may show `?` where `meta.sql` shows `:name`, which would audit a bound statement twice. Step 10.0 fixes this offline.
- **Goal rows:** As `MARKET_ACCESS`, `IC_ATTAINMENT` returns no goal rows. As `FIELD_SALES` it returns rows, so an empty result is not just a broken view.
- **Guard checks:** The operator also tries to read a stage file with a quoted path, `FROM '@stage/path'`. If it runs, the guard must refuse it. The guard does not check functions that only return metadata about an object named by a string, such as `TAG_REFERENCES`. Functions that take a stage as a string, such as `TO_FILE('@stage','path')`, pass the same way and are checked with it. The operator also checks whether a lone carriage return ends a `--` comment on Snowflake. The guard assumes it does. The operator checks whether a form feed or `U+2028` ends a comment. The guard assumes they do not. The guard finds `SHOW` and `DESCRIBE` with one of its readings only, and refuses the known `//` case before that.

**Step 9.4: Freeze the native catalog and compare.** Owner: operator. Size: S, about 30 minutes. Status: not started.
- **Work:** The operator compares the catalog frozen at the start of step 9.1 with the Round 1 catalog. It is not frozen again after the deploy.
- **Done when:** The report lists every difference, and the user has read it.

### Round 3: Arm N on Snowflake

- **Round 3 scope:** Round 3 builds the Neo4j graph and the arm N tools for Snowflake. They build from the native knowledge and catalog, so there is no translation step.
- **Size:** About 840 changed lines across two phases, sized L. The Round 3 tracker adds SF-035 to SF-037 and a reset and check task, which bring the round to about 1,450 lines, sized XL.
- **Start point:** The code can start now, because Phases 6 to 8 are merged. The live steps keep the order, so Phase 11 runs after Phase 9.
- **Guide:** Builders follow "Build agent guide for Round 3".

#### Phase 10: Graph and arm N tools on native Snowflake

- **Goal:** The goal is a graph that holds the mapping and no SQL, and arm N tools that return that mapping. The model then writes the Snowflake SQL itself.
- **How to build it:** Task SF-033 fixes the audit first. Two tasks can then run at the same time. Task SF-020 builds the graph and defines the graph snapshot hash. Task SF-021 builds the tools and the prompt, and merges after SF-020. Task SF-032 adds the pair tests after both.

**Step 10.0: Match bound statements in the audit.** Owner: agent, task SF-033. Size: S, about 100 lines. Status: not started.
- **Work:** A tool call with bound values is recorded with `:name`, while Snowflake receives `?`. The audit then checks the statement twice, and the session check can miss another arm's bound statement on an arm S session. The agent makes the audit treat the two forms as one statement.
- **Done when:** A recorded fixture audits a bound statement once. Another arm's bound statement on an arm S session fails the audit. Databricks audit results do not change.

**Step 10.1: Build the graph from native inputs.** Owner: agent, task SF-020. Size: M, about 350 lines. Status: not started.
- **Work:** `pharma-neo build` reads the native knowledge and the native catalog when `WAREHOUSE_SOURCE=snowflake`. The graph holds Snowflake table and column nodes and the mapping fields from step 6.1. It holds no rows and no SQL text. The builder reads only the mapping fields, and never a source query, a measure expression or a certified query file.
- **Other SQL today:** The Databricks build also writes each certified query's text and the SQL steps of past decisions. The Snowflake graph gets neither.
- **One warehouse at a time:** The graph describes one warehouse at a time. Each warehouse has its own snapshot hash. The reset step clears the graph before a rebuild for the other warehouse.
- **Done when:** A fake build produces the expected Cypher, and the check command compares the graph with the plan. A test fails if any written property comes from a SQL field.

**Step 10.2: Give arm N the mapping tools, the dialect prompt and the hash check.** Owner: agent, task SF-021. Size: M, about 260 lines. Status: not started.
- **Work:** On Snowflake, arm N keeps five mapping tools: `get_context`, `describe_object`, `join_path`, `get_reference` and `check_policy`. It drops `query_metric`, `trace_supply_exposure` and `shortest_bom_path`. The model writes SQL from the mapping and runs it with the base SQL tool, under the same read-only guard and role. `describe_object` returns a metric's mapping and no SQL. `arms.yaml` lists `snowflake` for arm N, and the prompt names the dialect and the five tools. `arms.yaml` and `ArmConfig` hold one tool list per arm today, so the task also lets an arm declare its list per platform, in `config.py` and `arms.yaml`. Arm N keeps its eight Databricks tools until Phase 15 merges. The maintainer first updates `contracts/tools.md` for the five tools and for what `get_context` returns on Snowflake.
- **No SQL from `get_context`:** Today it returns certified query text and the SQL of prior decisions. On Snowflake it returns neither.
- **Graph hash check:** The arm N preflight reads the snapshot hash stored in the graph and compares it with the hash of the target warehouse's native knowledge and catalog. A mismatch stops the run with exit 2 before any paid call. This guards against a graph built for the other warehouse.
- **Done when:** A fake graph returns the mapping for each tool, and no arm N tool result carries stored SQL text. A fake graph with the wrong hash stops the preflight.

**Step 10.3: Test each pair across arms S and N.** Owner: agent, task SF-032. Size: S, about 130 lines. Status: not started.
- **Work:** The agent adds offline tests for the five shared pairs. P1 returns equal knowledge item keys. P2, P4, P7 and P8 return equal output. For P3, P5 and P6, a test checks that the mapping names the same tables and columns that arm S's functions read.
- **Done when:** All pair tests pass.

#### Phase 11: First pilot with all four arms

- **Goal:** The goal is proof that arms W, K, S and N work end to end on Snowflake.
- **How to build it:** One operator runs it after Phases 9 and 10 merge. The user gives the go and the dollar cap first. This pilot replaces Round 1 steps 5.5 and 5.6.

**Step 11.1: Run the pilot.** Owner: operator. Size: S, about 1 hour. Paid. Status: not started.
- **Work:** The operator runs a few questions on W, K, S and N, then scores and audits them.
- **Done when:** Every run finishes or stops with a clear reason. The audit matches every statement to its role.

**Step 11.2: Write the pilot report.** Owner: agent, outside sandwright. Size: S, about 80 lines of notes.
- **Work:** The report covers model cost, Snowflake credits, audit results and any problems. It puts the scores next to the same questions' Databricks results. It scores arm N's two supply questions apart from its 11 metric questions, because the supply questions test the model's recursive SQL as well as the mapping. It counts gateway errors apart from warehouse errors. The notes are built from `scores.csv` and the audit, because `pharma-score report` needs arms W, D and N and a Snowflake pilot set has no arm D.
- **Done when:** The report ends with a go or no-go for Round 4.

### Round 4: Retire the mapping, then federate Fabric

- **Round 4 scope:** Round 4 removes the Round 1 mapping, then replaces the loaded supply copy with federation to Fabric. The end state reads the 14 supply tables from the Fabric lakehouse through Snowflake.
- **Size:** About 600 changed lines across three phases, sized L.

#### Phase 12: Retire the Round 1 mapping

- **Goal:** The goal is one native path for every arm on Snowflake.
- **How to build it:** One task, SF-022, runs after the Phase 11 report says go.

**Step 12.1: Remove the name map, the derived catalog and the overlays.** Owner: agent, task SF-022. Size: M, about 300 lines, mostly deletions.
- **Work:** The agent removes the name map, the command that builds the catalog through it and the five overlay files. Arms W and K switch to the native catalog and the native knowledge files. Scoring looks up each table in the frozen native catalog.
- **Done when:** Nothing imports the name map. The W and K prompts differ from Round 1 only by a deliberate diff, which the review reads. The runtime pin takes the new hashes.

**Step 12.2: Re-check W and K.** Owner: operator. Size: S, about 30 minutes. Paid.
- **Work:** The operator runs a few questions on W and K after the switch. The user gives the go and the cap.
- **Done when:** Scores and audit results match the Phase 11 results for the same questions, or the difference is explained.

#### Phase 13: Federate the supply tables from Fabric

- **Goal:** The goal is to have Snowflake read the 14 supply tables straight from the Fabric lakehouse, with no copy in the `SUPPLY` schema.
- **How it works:** Fabric OneLake can show its Delta tables to other engines as Iceberg tables. Snowflake reads them through three objects: a catalog integration for the OneLake REST catalog, an external volume that points at the lakehouse, and a catalog-linked database. Microsoft and Snowflake list this as generally available.
- **Manual setup:** The operator creates the three objects in Snowsight. The operator then consents to Snowflake's Entra app and gives it read access to the Fabric workspace. Last, the operator grants the SUPPLY_PLANNER role read access to the new database.
- **How to build it:** One operator does the setup and one agent builds the code, in task SF-023. The setup can start at any time after Phase 9.

**Step 13.1: Add the federated source.** Owner: agent, task SF-023. Size: M, about 300 lines.
- **Work:** The agent adds a setting that picks loaded or federated supply tables. The native knowledge, the catalog and the layer compile gain the federated names. The layer's supply views and functions point at the federated database. The preflight compares the federated row counts and fingerprints with the manifest and `data/fingerprints.json`.
- **Done when:** Every supply table maps to one federated name. A recompile with the setting on changes only the supply objects. The catalog freeze matches a fresh build on a recorded fixture.

**Risks to check first:**
- **Name case:** Federated tables may keep lower case names, which Snowflake then needs in double quotes.
- **Types:** Delta types, such as timestamps and decimals, may arrive as different Snowflake types.
- **Speed:** Queries may run slower than on the loaded copy.
- **Capacity:** The Fabric capacity must be running for every run.

#### Phase 14: Final live check

- **Goal:** The goal is proof that the final architecture works before the full batch.
- **How to build it:** One operator runs it after Phase 13 merges. The user gives the go and the dollar cap first.

**Step 14.1: Check the federated layer.** Owner: operator. Size: S, about 1 hour. Status: not started.
- **Work:** The operator redeploys the layer with the federated setting and runs the preflight with `--plan-dir`, as in step 9.1. The operator then reruns step 9.3 for the supply metrics and both certified queries.
- **Done when:** Every row set matches the golden answers, and the preflight passes.

**Step 14.2: Run the final pilot.** Owner: operator. Size: S, about 1 hour. Paid. Status: not started.
- **Work:** The operator runs a few supply questions on all four arms, then scores and audits them. The report scores the supply questions apart from the metric questions and counts gateway errors apart from warehouse errors.
- **Done when:** Every run finishes or stops with a clear reason. The report ends with a go or no-go for the full batch.

**Step 14.3: Drop the loaded supply copy.** Owner: operator. Size: S, about 15 minutes. Status: not started.
- **Work:** The operator drops the `SUPPLY` schema copy, after the user agrees.
- **Done when:** The preflight passes again with no copy present.

### Round 5: Databricks graph and the docs

- **Round 5 scope:** Round 5 gives the Databricks graph the same mapping-only design, so arm N compares across platforms. It then updates the tool contract and the docs to match the built system.
- **Size:** About 1,610 changed lines across two phases, sized XL. About 1,210 of them are prose in the docs.
- **Start point:** Phase 15 is built offline once SF-015 merges. Its merge waits for the Phase 11 report to give a go, so the design is proven on Snowflake first. Phase 16 starts when Phase 14 passes, because the docs describe the end state.

#### Phase 15: Databricks graph holds mapping, not SQL

- **Goal:** The goal is a Databricks graph that holds no SQL, and an arm N on Databricks that uses the same five mapping tools as on Snowflake.
- **How to build it:** Task SF-025 adds the mapping fields. Task SF-026 changes the graph build and the tools. The operator then rebuilds the graph and runs a pilot.
- **Effect on old results:** Earlier Databricks arm N runs used the stored SQL. They are not comparable with new runs, and the pilot report says so.

**Step 15.1: Add mapping fields to the shared knowledge.** Owner: agent, task SF-025. Size: M, about 150 lines.
- **Work:** The agent adds the step 6.1 mapping fields to the 11 metric specs and the two certified queries. They go in the neutral shared files in `semantic/shared/knowledge/`. The fields name only Databricks tables and columns. The SQL stays in place, because arm D compiles its metric views and functions from it.
- **Done when:** The knowledge validator passes. Each metric and trace has its mapping fields, and they name only tables and columns in the catalog. The keys are the ones step 6.1 hides from K, and the Databricks K knowledge text is byte-identical to before the task. `semantic/` is a sensitive path.

**Step 15.2: Change the Databricks graph build and the arm N tools.** Owner: agent, task SF-026. Size: M, about 250 lines.
- **Work:** `compile_metric_specs` and `_certified` in `src/pharma_semantic/neo4j/semantic.py` stop writing the source query, the measure expression, the filter, the dimension expressions and the certified text. They write the mapping fields. On Databricks, arm N drops `query_metric`, `trace_supply_exposure` and `shortest_bom_path` from `src/pharma_semantic/neo4j/tools.py`. `describe_object` returns a metric's mapping and no SQL. The maintainer first updates `contracts/tools.md` for the shorter list, as in step 10.2.
- **Tests:** The two tests named under "Why the graph holds no SQL" run on the Databricks build. One fails if a graph property comes from a SQL field. One checks that the mapped tables and columns match what arm D's functions read.
- **Done when:** The tests pass, and no arm N tool result carries stored SQL text.

**Step 15.3: Rebuild the graph and run a pilot.** Owner: operator. Size: S, about 1 hour. Paid.
- **Work:** The operator resets the Aura graph, rebuilds it for Databricks and runs the preflight with the hash check. The operator then runs a few questions on arm N. The user gives the go and the dollar cap first. The operator rebuilds the Snowflake graph before the next Snowflake run.
- **Done when:** The preflight passes, and every run finishes or stops with a clear reason.

#### Phase 16: Contract and docs

- **Goal:** The goal is docs that describe the built system and match the code.
- **How to build it:** Steps 16.1 to 16.4 are agent tasks. Step 16.1 starts after SF-026 merges. Steps 16.2 to 16.4 start after Phase 14 passes, because the runbook needs the live results. Step 16.5 comes last.
- **Writing rules:** Every doc follows the `no-emdash` skill. The architecture pages and pictures follow the `architecture-writing-guide` skill. The agent checks every count in a doc against the code, because `docs/layer-design.md` lists wrong counts in the old architecture page.

**Step 16.1: Update the tool contract.** Owner: agent, task SF-027. Size: S, about 100 lines.
- **Work:** The agent updates `docs/b3/tool-contract.md`. Pairs P3, P5 and P6 lose their arm N side. The notes on certified queries, the binding rule and the `sql` output say that arm N holds no SQL. The doc names arm S's `sf_` tools next to the `uc_` tools.
- **Done when:** Every pair in the doc matches `contracts/tools.md` and the code.

**Step 16.2: Write the two architecture pages.** Owner: agent, task SF-028. Size: M, about 450 lines.
- **Databricks page:** The agent writes `docs/architecture-databricks.md` from the current `architecture.md` and brings it up to date. It covers five arms, W, K, D, N and G, with Genie as its own arm. It covers the eight tool pairs and the mapping-only graph.
- **Snowflake page:** The agent writes `docs/architecture-snowflake.md` for the end state. It covers the 29 commercial tables, the supply tables federated from Fabric, arms W, K, S and N, the semantic layer and model calls through the Databricks AI Gateway. It embeds `docs/images/architecture-snowflake.svg`.
- **Old page and links:** The agent deletes `docs/architecture.md` and repoints every link to it. The links are in `README.md`, `docs/pipeline.md`, `docs/knowledge-layers.md`, `docs/walkthrough.md` and the runbooks `local-dev.md`, `neo4j-aura.md`, `run-eval.md` and `fabric-databricks.md`. `docs/layer-design.md` quotes line numbers from the old page, and it stays as a record.
- **Pictures:** A background agent redraws `docs/images/architecture.svg` as the Databricks picture, because it shows three arms and puts Genie inside arm D. A second background agent checks `docs/images/architecture-snowflake.svg` against the built system and fixes any difference.
- **Done when:** Both pages and both pictures agree with the code, and no link to `architecture.md` remains. Both pictures pass `xmllint` and a render check.

**Step 16.3: Update the other docs.** Owner: agent, task SF-029. Size: M, about 300 lines.
- **Work:** The agent updates `README.md` for both platforms, both pictures and the `WAREHOUSE_SOURCE` setting. It updates `docs/walkthrough.md` for the arms, the Snowflake modules and the `pharma-sf` command. It updates `docs/pipeline.md` for the Snowflake load and the federation path. It updates `docs/knowledge-layers.md` for the Snowflake layer and the mapping-only graph. It updates `docs/evaluation.md` for what is comparable and the Snowflake audit source.
- **Done when:** Each page's claims about platforms, arms and tools match the code, and every doc link resolves.

**Step 16.4: Write the Snowflake runbook.** Owner: agent, task SF-030. Size: M, about 300 lines.
- **Work:** The agent writes `docs/runbooks/snowflake.md` from the live results of Phases 9, 11 and 14. It covers account setup, the load scripts, the roles, governance, the catalog, the layer deploy, the preflight, federation, the pilot and the cleanup. It links from `run-eval.md` and `local-dev.md`.
- **Done when:** An operator who has not read this plan can follow it. Every command in it has run once on the live account.

**Step 16.5: Update this plan's status.** Owner: agent, outside sandwright. Size: S, about 60 lines.
- **Work:** The agent marks each step done or skipped and links the new docs.
- **Done when:** No finished step reads as future work.

#### Sandwright tasks for Rounds 2 to 5

| Task | Steps | Size | Depends on | Notes |
|---|---|---|---|---|
| SF-015 | 6.1 | about 320 lines | Round 1, SF-031. Step 6.0 is deferred, so the agent assumes semantic views and recursive functions work and marks that UNTESTED. | Native knowledge files with graph mapping fields. `semantic/` is a sensitive path. |
| SF-016 | 6.2 | about 150 lines | SF-015, SF-031 | Catalog from the live database. Recorded fixtures. |
| SF-017 | 7.1 | about 500 lines | SF-015, SF-016 | Layer compiler. May split in two if over 400 lines. |
| SF-018 | 7.2 | about 300 lines | SF-017 | Deployer and the deploy role script. The maintainer adds the two `.env.sample` names. |
| SF-019 | 8.1 to 8.4 | about 500 lines | SF-017 | Arm S. `arms.yaml` is a sensitive path. Only the maintainer edits `contracts/`. |
| SF-020 | 10.1 | about 350 lines | SF-015, SF-016 | Graph build from the mapping fields. No SQL in the graph. |
| SF-021 | 10.2 | about 260 lines | SF-015, SF-016 to build, SF-020 to merge | Arm N on Snowflake. `arms.yaml` is a sensitive path. Only the maintainer edits `contracts/`. |
| SF-032 | 10.3 | about 130 lines | SF-019, SF-020, SF-021 | Pair tests across arms S and N. Needs arm S. |
| SF-033 | 10.0 | about 100 lines | SF-019 | Bound statements in the audit. Merges before SF-021. |
| SF-022 | 12.1 | about 300 lines | Phase 11 report | Retires the Round 1 mapping. |
| SF-023 | 13.1 | about 300 lines | SF-022, manual setup | Federated source. |
| SF-024 | 9.0 | about 220 lines | Round 1 preflight | Table fingerprints in the preflight. |
| SF-031 | 6.0a | about 120 lines | Round 1 merged | Shared hand-written fixtures marked UNTESTED. Merges before SF-015 and SF-016. |
| SF-025 | 15.1 | about 150 lines | SF-015 to build, Phase 11 report to merge | Mapping fields in the neutral shared files. `semantic/` is a sensitive path. |
| SF-026 | 15.2 | about 250 lines | SF-025, SF-020 to build, Phase 11 report to merge | Databricks graph and arm N tools. `arms.yaml` is a sensitive path. Only the maintainer edits `contracts/`. |
| SF-027 | 16.1 | about 100 lines | SF-026 | Tool contract doc. |
| SF-028 | 16.2 | about 450 lines | Phase 14, SF-027 | Two architecture pages, links and pictures. |
| SF-029 | 16.3 | about 300 lines | Phase 14, SF-027 | README, walkthrough, pipeline, knowledge layers and evaluation. |
| SF-030 | 16.4 | about 300 lines | Phase 14 | Snowflake runbook. |

- **Done and on `next`:** SF-031, SF-015 to SF-019 and SF-024.
- **Not started:** SF-020 to SF-023, SF-025 to SF-030, SF-032 and SF-033. SF-034, which is step 9.0a, is built.

## Size and time estimates

- **T-shirt scale:** S is under 150 changed lines. M is 150 to 450. L is 450 to 900. XL is over 900. Lines include tests.
- **Time basis:** Round 1 merged about 1,760 lines in about one working day of agent runs. The first merge came at 14:52 and the last at 23:19 on 2026-12-10, after its plan was written. The estimates below use that pace and add review rounds. They treat the semantic views and functions as new ground, so they are more cautious than Round 1.
- **Not counted:** The docs lines are prose, so they build faster per line than code, and the estimate reflects that. The times leave out user approvals, the Entra admin for federation and the pilot run times.

| Phase | Size | Changed lines | Agent build and review | Operator time |
|---|---|---|---|---|
| 6 Native knowledge and catalog | L | about 590 | 1 to 1.5 days | 1 hour |
| 7 Layer compiler and deployer | L | about 800 | 1 to 2 days | None |
| 8 Arm S tools and wiring | M | about 400 | 0.5 to 1 day | None |
| 9 Deploy and live checks | L | about 620 | 1 day | 0.5 day |
| 10 Graph and arm N tools | L | about 840 | 1 to 1.5 days | None |
| 11 First four-arm pilot | S | about 80 of notes | 0.25 day | 0.5 day, paid |
| 12 Retire the mapping | M | about 300 | 0.5 day | 0.25 day, paid |
| 13 Federation | M | about 300 | 1 day | 0.5 day, plus the Entra wait |
| 14 Final live check | S | None | None | 0.5 day, paid |
| 15 Databricks graph | M | about 400 | 1 to 1.5 days | 0.25 day, paid |
| 16 Contract and docs | XL | about 1,210 of prose | 1.5 to 2 days | None |
| **Total** | **XL** | **about 5,400** | **8.5 to 12.5 working days** | **about 3.5 days** |

- **Round 2 actual:** It added about 3,400 lines of source and 3,900 lines of tests, against an estimate of 2,110 lines for both. Knowledge files, the compiled layer and fixtures added about 5,200 more. Treat the line estimates below as low.
- **With parallel work:** Arm N code in Phase 10 can run beside Phases 7 and 8. Phase 15 can run beside Phases 12 to 14, and steps 16.2 to 16.4 run at the same time. That cuts the elapsed time to about 7 to 11 working days.
- **Round totals:** Round 2 is L and about 2,410 lines. Round 3 is XL and about 1,450 lines, counting the tasks the Round 3 tracker adds. Round 4 is L and about 600 lines. Round 5 is XL and about 1,610 lines, and about 1,210 of them are prose.
- **What could stretch it:** Step 6.0 could show that semantic views or recursive functions behave differently than planned. A function or semantic view that hides the caller's role from the secure views would force a new governance design. Federation could stall on the Entra consent.

## How the work runs in parallel

### Round 1

- **Operator lane:** The operator does steps 0.1, 0.5 and 0.6 once SF-003 merges. These steps block only the live phases.
- **Waves:** The tasks run in the waves listed under "Sandwright tasks for Round 1". SF-001 sets the shared types, so most other tasks wait for it.
- **Final gate:** The full test suite runs once on the Round 1 tip. Rounds 2 to 5 follow "How agents, integrators and the reviewer work together".

### Rounds 2 to 5

- **Operator lane:** The operator runs step 6.0 first and the federation setup at any time after Phase 9.
- **Layer lane:** SF-031 goes first, then SF-015 and SF-016. SF-017 follows them, then SF-018 and SF-019 run at the same time.
- **Arm N lane:** SF-033 goes first. SF-020 and SF-021 need SF-015 and SF-016, which are merged. SF-021 merges after SF-020. SF-032 starts after SF-020 and SF-021 merge.
- **Merge order:** Phases 7, 8 and 10 merge before Phase 9 runs. Phase 11 runs after Phase 9 and Phase 10.
- **Databricks lane:** SF-025 and SF-026 are built offline once SF-015 merges. Their merge waits for the Phase 11 report and comes before step 15.3.
- **Docs lane:** SF-027 starts after SF-026 merges. SF-028 to SF-030 start after Phase 14 passes and run at the same time. Step 16.5 runs last.
- **Final gate:** An integrator runs the full test suite once per wave. The runs on the Round 3 tip before Phase 11, the Round 4 tip before Phase 14 and the Round 5 tip before step 15.3 are the last wave of each round, not extra runs.

## How agents, integrators and the reviewer work together

Earlier projects lost time and money because several agents each ran the full test suite, often more than once. This plan splits the work so the shared checks run once per wave, and only an integrator runs them.

### Roles

- **Builder agents:** A builder is a background agent that owns one sandwright task. Builders for tasks in the same wave run in parallel, each in its own git worktree and on its own branch named `agent/sf-NNN-<id>`.
- **Integrators:** flk and seq are the two integrators. Each owns a set of waves and has its own integration branch cut from `next`, named `integ/flk` and `integ/seq`. An integrator is the only one that merges its waves' branches, runs the shared checks and decides what goes back to a builder. The user accepts the risk of conflicts between the two branches.
- **Reviewer:** zim is the reviewer. It reads a diff against its "Done when" line and reports findings to the integrator. It changes no files and merges nothing.
- **Operator:** The operator runs the live steps and the paid runs. A builder never runs a live step.

### Who owns which waves

- **flk:** flk owns Round 2, which is waves 0, A, B and C, and Round 4, which is wave E.
- **seq:** seq owns Round 3, which is wave D, and Round 5, which is waves F and G.
- **Start of wave D:** seq starts wave D after flk merges wave A into `next`, because SF-020 and SF-021 need SF-015 and SF-016.
- **Changing the split:** The split is the plan's default. The user can move any wave to the other integrator.

### Keeping two integration branches in step

- **Worktrees:** Each integrator works in its own git worktree, so the two never share a checkout.
- **The `next` branch:** flk creates a local `next` from `origin/next` once, and the plan is committed on it before wave A starts. Nobody keeps `next` checked out. An integrator advances it with `git fetch . integ/<name>:next`, which only fast-forwards.
- **Held Phase 15:** SF-025 and SF-026 go on a separate branch, `integ/seq-f`, so their held merge cannot reach `next` with another wave.
- **Publish:** `origin/next` takes only a pull request whose "Offline checks" passed. The integrator prepares the branch, and the user pushes it and merges it. Each wave gets its own pull request.
- **Merge into `next`:** An integrator merges its branch into local `next` when its wave's gate is green. Before that, it merges `next` into its own branch and reruns the touched node ids. It reruns the full suite only when the merge had a conflict in code.
- **Shared files:** `src/pharma_semantic/neo4j/tools.py`, `eval/config/arms.yaml`, `semantic/shared/knowledge/` and `pyproject.toml` are the files most likely to clash. An integrator messages the other before it merges a task that touches one of them. SF-019 and SF-021 both edit `arms.yaml`. The one that merges second merges `next` first and keeps both changes.
- **Order:** When both integrators are ready, the one whose gate went green first merges first. The other merges `next` into its branch and rechecks.

### The loop for one wave

1. **Start:** The integrator picks the next wave it owns from the task tables. A task is ready when every task it depends on has merged. The integrator starts one builder per ready task, each from its integration tip.
2. **Build:** Each builder writes its failing test first, then the code, as `CLAUDE.md` requires. The builder runs only the tests it wrote or changed, by node id, and `ruff check` and `ruff format --check` on its own files. It does not run the full suite, a whole slow test file or repo-wide `mypy`.
3. **Hand over:** The builder stops and hands the integrator a note. The note holds the branch, the commit, the files changed, the node ids it ran and their results, the failing-test output from before the code, the fixtures added and any open problem. The builder does not merge, push or open a pull request.
4. **Review:** For each task on the review list, the integrator sends zim the base commit, the head commit, the step numbers with their "Done when" lines quoted in full, the task's `allowed_paths` and the builder's note. zim returns findings. The integrator sends each finding to the builder as a fix. Other tasks get the integrator's own read.
5. **Merge:** The integrator merges the wave's branches one at a time into its integration branch. After each merge it runs the touched node ids. It resolves a plain text conflict itself. It sends a conflict that changes meaning back to the later builder to rebase.
6. **Gate:** The integrator runs the shared checks once on the merged wave, in this order: `uv run ruff check`, `uv run ruff format --check`, `uv run mypy` and `uv run pytest`. Every run is wrapped in `timeout` and ends with `< /dev/null`.
7. **Hand back:** The integrator maps each failure to the task that caused it. It sends that builder the failing node ids and the output, and nothing else. The builder fixes the code, runs only those node ids and hands over a new commit. A builder gets at most two fix rounds. After that, the integrator logs the problem under "Open questions for the user" and goes on.
8. **Recheck:** The integrator merges the fix and runs only the node ids that failed. It runs the full suite a second time only when a fix touched code outside the tests that failed.
9. **Close:** When the gate is green, the integrator merges its branch into `next`, updates the status table and starts the next wave.

### Rules

- **One full run per wave:** Only an integrator runs the full suite, once per wave of its own. The runs named under "Final gate" are the last wave of each round, not extra runs.
- **No retry loops:** Nobody reruns a failing test to see if it passes. A failure goes to the builder that caused it.
- **Builders stay addressable:** The integrator sends fix notes to the same builder, so it keeps its context.
- **Builder limits:** A builder has a time limit of 90 minutes and writes one log line per step to a file in the scratchpad. The integrator checks a builder whose log gains no line for 10 minutes with `ps`, stops it and reports. The 90 minutes is a starting point, and the integrator can change it.
- **Sensitive paths:** `orchestrator.toml` lists them: `src/pharma_semantic/`, `semantic/`, `eval/config/`, `eval/plans/`, `scripts/live/`, `pyproject.toml` and `uv.lock`. An integrator merges such a change after the review and a green gate, and the user checks it later.
- **Protected paths:** `orchestrator.toml` also lists paths that agents may not change, among them `contracts/`, `tasks/`, `CLAUDE.md`, `.github/`, `.claude/` and `scripts/live/guard.py`. Only the maintainer changes them. A builder diff that touches one is a review finding, and it does not merge.
- **Allowed paths:** `tasks/` has files up to SF-014 only, and agents cannot write there. For SF-015 on, the integrator sets `allowed_paths` in the builder brief from the plan step. The list names any existing test the task may change and says why. zim gets the same list and checks the diff against it.
- **Review list:** zim reviews every task on a sensitive path, plus SF-016 to SF-024, SF-031 and SF-032. zim also reviews SF-033 and any change to `src/pharma_eval/agent/sql_guard.py`, the tool fence or `src/pharma_eval/scoring/`.
- **Re-review:** On a task on the review list, every new commit and every hand-resolved conflict goes back to zim as a delta before the merge into `next`. This covers fixes for review findings and fixes for a failed gate.
- **Push and pull request:** Integrators never push. Each push, the pull request into `next` and the pull request into `main` stay the user's call.
- **Live and paid steps:** These stay with the operator and need the user's go and a dollar cap first.
- **No stalls:** Every builder brief copies the no-stall rules from `CLAUDE.md`. Each command ends with `< /dev/null`, runs under `timeout` when it can take over a minute, and never prompts.
- **Cost of the loop:** Merge and gate time per wave is about 30 to 60 minutes and is counted in the review time of the estimates.

### Waves

- **Round 2:** Wave 0 is SF-031, the shared fixtures. Wave A is SF-015 and SF-016. Wave B is SF-017. Wave C is SF-018 and SF-019. SF-024 runs in any wave, because it only needs the Round 1 preflight.
- **Round 3:** Wave D is SF-033, then SF-020 and SF-021. SF-032 follows them. All four merge before Phase 11.
- **Round 4:** Wave E is SF-022 and SF-023.
- **Round 5:** Wave F is SF-025, then SF-026, then SF-027. Wave G is SF-028, SF-029 and SF-030 together, after Phase 14.

## Development cycle

"How agents, integrators and the reviewer work together" says who does what for a wave. This section gives the cycle for one task, from brief to close. Every sandwright task, SF-015 on, follows it.

### Stages for one task

| Stage | Owner | Work | Exit rule |
|---|---|---|---|
| 1 Brief | Integrator | Writes the builder brief from the plan step. | The brief holds the step text, the "Done when" line, the files to touch, the sensitive paths, the fixtures to use and the no-stall rules. |
| 2 Acceptance test | Builder | Writes the failing test for the "Done when" line before any code. | The test fails for the right reason. It checks behavior, not only that a key exists. |
| 3 Build | Builder | Writes the code. Searches the vendor SDKs and PyPI before writing a parser, client or retry loop. Uses frozen dataclasses inside the code and Pydantic where outside data enters. Follows the `python-focus` skill. | The change stays near 400 changed lines. No new dependency is added without the user's approval. |
| 4 Self-check | Builder | Runs the tests it wrote or changed by node id. Runs `ruff check` and `ruff format --check` on its own files. | Both pass. The builder runs no full suite and no repo-wide `mypy`. |
| 5 Hand over | Builder | Stops and sends the integrator a note. | The note holds the branch, the commit, the files changed, the node ids run with results, the failing-test output from before the code, the fixtures added and any open problem. |
| 6 Review | zim, or the integrator | For a task on the review list, zim reads the diff against the "Done when" line. For any other task, the integrator reads it. The reader checks that tests check behavior and that no generated file is stale. | The diff matches the step and nothing outside it changed. Each finding is fixed, or the integrator records why not. |
| 7 Merge | Integrator | Merges the branch into the wave's integration branch and runs the touched node ids. | The merge is clean, or the integrator has resolved the conflict, and the touched tests pass. |
| 8 Gate | Integrator | Runs the shared checks once for the whole wave, in this order: `ruff check`, `ruff format --check`, `mypy`, then `pytest`. | All four pass. The cheap checks run first, so a lint error does not wait for the full suite. |
| 9 Fix | Builder | Takes the failing node ids and output for its own failures. Fixes the code and runs only those node ids. | Two fix rounds at most. A fix on a review-list task goes back to zim before the merge into `next`. |
| 10 Close | Integrator | Merges its branch into `next`, then updates the status table and the task table. Starts the next wave. | The gate is green and the status table matches the merged work. |

### Handling a failed gate

- **One cause:** When a failure names one task's files or tests, the integrator sends it to that builder.
- **Unclear cause:** When the cause is unclear, the integrator reruns only the failing node ids on each branch in turn, so it finds which merge broke them. It does not rerun the full suite.
- **Same failure twice:** A failure that survives the second fix round goes to "Open questions for the user". The wave then ends without that task, and later tasks that depend on it wait.
- **Failure outside any task:** A failure in code no task touched is logged, and the integrator checks it against `next` before the wave.

### Offline fixtures

- **Why:** Builders make no live Snowflake calls, so they cannot record live output.
- **Hand-written fixtures:** A builder writes a Snowflake fixture by hand from Snowflake's documented formats. It marks the file UNTESTED. The shared ones come from SF-031, so two builders do not invent two versions.
- **Tracking:** A test from SF-031 lists every fixture still marked UNTESTED. The reports for Phases 9 and 14 count them.
- **Clearing the mark:** A live run in step 9.1 confirms or replaces each fixture. The mark is removed only then.

### Operator steps

- **Dry run first:** Every live step has a script or fixture run that passes offline before the operator runs it live.
- **Go and cap:** A paid step starts only after the user gives a go and a dollar cap. A run that reaches the cap stops, and resuming it needs its own go.
- **Log:** The operator writes one log line per step to a file in the scratchpad. The integrator checks the log if it gains no line for 10 minutes.
- **Result:** The operator's output goes back to the integrator, who records it in the status table and the pilot report.
- **Order:** Step 9.0a merges first. Steps 0.5, 0.6 and 6.0 follow, and then step 9.1.

### Definition of done for a task

- **Test:** The failing test now passes, and it checks behavior.
- **Size:** The change stays within one review round, about 400 lines.
- **Checks:** `ruff check`, `ruff format --check`, `mypy` and `pytest` pass on the merged wave.
- **Sources:** The code uses a maintained library where one exists. The builder's note names what it found.
- **Types:** Values that pass between modules have declared types. No `dict[str, Any]` crosses a module boundary, and a failed read raises an error.
- **Generated files:** Every committed generated file matches a fresh build.
- **Fixtures:** Every hand-written Snowflake fixture is marked UNTESTED.

## How Round 2 went

### Process used

1. **Design:** flk settled design choices with seq or zim and recorded them under "Decisions made".
2. **Build:** One background agent built each task in its own local worktree, on an `agent/` branch. No sandwright box was used.
3. **Review:** zim reviewed every code branch before its merge. Findings went back to the builder.
4. **Merge:** flk integrated all of Round 2. seq supplied the SF-018 deployer and SF-024 on agent branches, and `integ/seq` got no Round 2 work.
5. **Gate:** The full checks ran on the merged tip, and local `next` was then fast-forwarded.
6. **Publish:** Arm S and two later branches waited on protected files. A script merged the three branches, applied four maintainer patches and ran the gate. The user ran it, published PR #71 with it and merged the pull request.

### Numbers

| Measure | Value |
|---|---|
| All seven Round 2 tasks built | 22:15 on 12-11 to 00:36 on 12-12, about 2.5 hours |
| Follow-ups and publish | 07:15 to about 09:35 on 12-12 |
| Added lines, without this plan | About 12,900: 3,400 source, 3,900 tests, 4,400 knowledge and compiled layer, 770 fixtures, the rest docs and setup |
| Final gate | 5,314 tests passed |
| Pull request | 130 files |

### What worked

- **Parallel builders:** Separate worktrees let builders work at the same time.
- **Shared fixtures first:** SF-031 gave every later task one version of the Snowflake formats.
- **Independent review:** zim found problems that green tests had passed. They include gaps in the SQL guard, the auditor using the wrong platform's rules, an audit crash on semantic views, missing route scoring for arm S and a session check that passed when it saw no history.
- **Gate after merging:** It caught a test that still imported a module another branch had moved.

### What did not work, and the change for Round 3

| Problem | What happened | Change |
|---|---|---|
| Protected files came last | Arm S could not merge without `contracts/` changes. Two branches stacked on it, and publishing needed a one-off script | The integrator writes every protected-file patch before the builders start. The user applies it before the first merge |
| Tasks too large | Source and tests came to about 3.5 times the estimate | A task expected to pass about 400 changed lines is split before the build. A builder that passes it tells the integrator |
| One large pull request | 130 files are too many to review | One pull request per wave |
| Full gate repeated | The gate ran more than once per wave, mostly to test the publish script | One full gate per wave. CI is the second run |
| A question on stale facts | The user was asked about table comments that SF-016 had already added | The integrator checks the current tip before it asks the user |
| A gap in the plan found late | No step scored arm S routes, so step 8.4 was added | Before the build, the integrator lists every reader of arm and tool names: scoring, reports and audit. Each one gets a step |
| A third fix round | SF-017 went past the two-round limit for a newly found guard gap | A new gap found in review becomes a new task |

Green offline tests still prove nothing about live Snowflake. That changes only when step 9.1 runs.

## Build agent guide for Round 3

A builder reads this section, its task's step and `CLAUDE.md` before it writes code.

### Before the builders start

The integrator does these.

- **Owner:** The plan gives Round 3 to seq. The user confirms who builds it.
- **Contract patch:** The integrator writes the `contracts/tools.md` patch for step 10.2, and the user applies it.
- **Readers of arm N's tools:** The integrator searches scoring, reports and audit for code that assumes arm N has eight tools or runs only on Databricks. Each place goes into a brief.
- **Base:** Every builder branches from an integration tip that holds commit 53895498, which includes the secure views.

### Rules for every builder

- **Stay in your task:** Change only the files your brief allows. Report anything else you think needs a change.
- **Test first:** Write the failing test for the "Done when" line, run it and keep its output. Then write the code.
- **Databricks does not change:** Prompts, tool lists, Cypher and audit results on Databricks stay the same. Do not edit an existing test unless your brief names it.
- **No live calls:** Builders and tests never call Snowflake, Aura or a model. A new hand-written Snowflake fixture is marked UNTESTED.
- **Protected paths:** Never edit `.github/`, `.claude/`, `CLAUDE.md`, `.mcp.json`, `contracts/`, `tasks/`, `scripts/live/guard.py`, `scripts/box_pytest.sh`, `orchestrator.toml` or `.env*`.
- **Python:** Load the `python-focus` skill. Search for a maintained library before you write a parser or client. Use frozen dataclasses inside the code and Pydantic where outside data enters. No new dependency is added without the user's approval.
- **Size:** Tell the integrator when your change passes about 400 lines, fixtures not counted.
- **No stalls:** End every command with `< /dev/null`. Put `timeout` on anything that can take more than a minute. Start scripts with `set -euo pipefail`. Never prompt. Use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y`. Write one log line per step to a file in scratch. Stop after 90 minutes and report.
- **Git:** Commit on your own `agent/sf-NNN-<id>` branch. Do not merge, push or open a pull request.

### Commands for a builder

```bash
timeout 600 uv run pytest "tests/<path>.py::<test_name>" < /dev/null
timeout 300 uv run ruff check <your files> < /dev/null
timeout 300 uv run ruff format --check <your files> < /dev/null
timeout 300 uv run lint-imports < /dev/null
```

Do not run the full suite, a whole slow test file or repo-wide `mypy`.

### Hand-over note

The note holds these items.

- The branch and the commit
- The files changed and the line count without fixtures
- The node ids you ran and their results
- The failing-test output from before the code
- The fixtures you added
- Open problems and anything you could not verify

A builder gets at most two fix rounds. In a fix round it changes only what the failure needs and runs only the failing node ids.

### SF-033: bound statements in the audit

- **Goal:** Do step 10.0.
- **Read first:** `positional` and `SnowflakeBackend` in `src/pharma_eval/agent/sql_backends.py`, then `auditor.py` and `audit_history.py` in `src/pharma_eval/scoring/`.
- **Tests:** Extend `tests/pharma_eval/test_audit_snowflake.py` or `test_auditor_snowflake.py`.
- **Watch out:** `meta.sql` follows the tool contract. Ask the integrator before you change what it records.

### SF-020: graph from native inputs

- **Goal:** Do step 10.1.
- **Read first:** `load_native` and `native_manifest` in `src/pharma_semantic/shared/native.py`, `shared/graph_mapping.py`, and `build.py`, `semantic.py`, `reference.py`, `catalog.py` and `cli.py` in `src/pharma_semantic/neo4j/`.
- **Tests:** Extend `tests/pharma_semantic_neo4j/test_plan.py` and `test_cli.py`.
- **No SQL:** Three places write SQL text today: the metric specs, the certified query text and the SQL steps of past decisions. The test walks every written property, so a fourth place fails it.
- **Import rule:** `pharma_semantic` must not import `pharma_eval`, and the frozen native catalog model is in `pharma_eval/sf/catalog.py`. Move the model into `pharma_semantic.shared` or pass the data in. Say which in your note.
- **Hash:** Define the graph snapshot hash in one function that SF-021 calls.

### SF-021: arm N tools, prompt and hash check

- **Goal:** Do step 10.2.
- **Read first:** `tools.py` and the `tool_*.py` files in `src/pharma_semantic/neo4j/`, `eval/config/arms.yaml`, and `config.py`, `prompts.py`, `arm_adapters.py` and `cli.py` in `src/pharma_eval/agent/`.
- **Tests:** Extend `tests/pharma_eval/test_arm_platforms.py` and `test_prompts_snowflake.py`, and the tool tests in `tests/pharma_semantic_neo4j/tools/`.
- **No SQL:** `get_context` returns certified query text and prior decision SQL today. On Snowflake it returns neither.
- **Bound values:** `get_reference` and `check_policy` run bound statements, so SF-033 must be merged first.
- **Shared file:** `arms.yaml` also holds arm S. Keep its entry unchanged.

### SF-032: pair tests across arms S and N

- **Goal:** Do step 10.3.
- **Read first:** The "Arm S tools" table in `contracts/tools.md`, `src/pharma_eval/agent/sf_tools.py` and `src/pharma_semantic/neo4j/tools.py`.
- **Column types:** Compare `sf_describe_object` with arm N's Snowflake describe. The decision "Arm S column types" asks for this.
- **A failing pair:** Report it to the integrator. Do not change a tool to make your test pass.

### Closing the wave

The integrator follows "The loop for one wave". The gate is `ruff check`, `ruff format --check`, `mypy`, `lint-imports` and `bash scripts/box_pytest.sh -q`. The integrator then updates the status table, the step status lines and the task list, and gives the user one pull request to publish.

## Delivery time risks

These are the bottlenecks found in the plan. The Status column says what the user decided. A proposed fix is not part of the plan until the user approves it.

| # | Bottleneck | Cost | Fix | Status |
|---|---|---|---|---|
| 1 | No Snowflake access | Every live step, about 3.5 operator days | Build offline with fixtures marked UNTESTED. Run step 6.0 first when access returns. | Closed. Access is back |
| 2 | Serial chain in Round 2 | 3 to 5 days on the critical path | Split SF-017 into a view compiler and a function compiler, and fix their shared output type in SF-015. | Closed. Round 2 is built |
| 3 | User approvals and maintainer steps | Idle waits at each paid step and each `contracts/` edit | One dialog for all pilot caps. One `contracts/` edit for steps 10.2 and 15.2. | Proposed |
| 4 | One integrator | One wave at a time | Two integrators, flk and seq, and zim as reviewer. | Accepted |
| 5 | Federation consent | A wait on people outside this team | Send the Entra consent request at the start. | Proposed |
| 6 | Docs tail | 1.5 to 2 days after Phase 14 | Start SF-027 and the Databricks page early. Draft the Snowflake page against the end state and check it after Phase 14. | Proposed |
| 7 | Phase 15 waits for the Phase 11 report | About 1 day idle | Build SF-025 and SF-026 offline now. Hold their merge until the report gives a go. | Accepted |
| 8 | One Aura instance | Arm N runs on the two platforms cannot overlap | A second Aura instance. | Open question |
| 9 | Pilot rate limits | Longer pilots from Snowflake 429 errors and AI Gateway limits | Check both limits before Phase 11 and size the batches to them. | Proposed |
| 10 | Test suite time | Every wave's gate. The full suite took under 3.5 minutes on 2026-12-12. | Add `pytest-xdist`. | Not needed now. It would need the user's approval as a new dependency |

## Decisions made

- **Driver:** The user approved `snowflake-connector-python` as a new dependency on 2026-12-10, and PR #55 added it. It is pinned below 5, because every 5.x release caps protobuf below 7 and would move protobuf down. Driver 4.8.1 raises a typed `TooManyRequests` on HTTP 429.
- **Role setup:** The user chose one shared service user that holds all four roles, plus one auditor user. The auditor matches each statement on its role name.
- **K knowledge text:** The user chose option (a). A Snowflake version replaces only the platform lines, and the Databricks K text stays the same. Phase 12 replaces the overlays with full native files.
- **Maintainer step:** The `contracts/` update and the `.env.sample` names are done in commit 7415322d on branch `snowflake`.
- **Sensitive paths:** Agents merge sensitive-path tasks into `next` after a review and green checks. The user checks them later.
- **Sandwright spending limit:** The Round 1 sandwright build has a $100 cap. Bedrock does not stop a run at a dollar limit, so the operator watches spend.
- **Semantic layer first, 2026-12-11:** The user moved the Snowflake semantic layer ahead of arm N. The layer is the Snowflake equivalent of arm D, and its arm is called S.
- **Native, not mapped, 2026-12-11:** The user chose native Snowflake names, SQL and catalog for all new work. Phase 12 replaces the Round 1 name map and overlays after the first four-arm pilot.
- **Snowflake data only until federation, 2026-12-11:** The layer starts on Snowflake data, with the supply tables as a loaded copy. Fabric joins only in Phase 13.
- **Layer contents, 2026-12-11:** The layer holds semantic views, functions and governance. It has no Cortex Analyst. Arm D on Databricks has no Genie either, because Genie is arm G. Arm S therefore has no counterpart for G.
- **N and S build separately, 2026-12-11:** Arm N and arm S both build from the shared knowledge. Arm N does not call the layer's objects.
- **Graph holds mapping, not SQL, 2026-12-11:** The user ruled that SQL in the graph is an anti-pattern. The Snowflake graph holds the semantic mapping only, and the model writes the SQL.
- **Federation stays in Round 4, 2026-12-11:** The user kept the order. A failed federation check in Round 4 can force a layer redesign after the pilot, and the plan accepts that risk.
- **Graph hash check, 2026-12-11:** The arm N preflight compares the graph's snapshot hash with the target warehouse and stops on a mismatch. The plan keeps one Aura instance.
- **Table fingerprints, 2026-12-11:** The preflight checks column sums, date ranges and key counts for all 43 tables, in addition to row counts.
- **No method hint, report apart, 2026-12-11:** The graph holds no recipe for the supply and bill-of-materials questions. The reports score those two questions apart from the metric questions.
- **Gateway kept, 2026-12-11:** Model calls stay on the Databricks AI Gateway. The plan records the dependency as a limit and plans no replacement.
- **Databricks graph in Round 5, 2026-12-11:** The Databricks graph gets the same mapping-only design after the Snowflake pilot proves it. This changes an existing arm and makes older Databricks arm N runs not comparable.
- **Docs scope defaults, 2026-12-11:** The user asked for these items in the plan without choosing the scope. The plan uses two pages named `architecture-databricks.md` and `architecture-snowflake.md`, an updated Databricks page, updates to the README, walkthrough, pipeline, knowledge layers and evaluation docs, and a new Snowflake runbook. The user can change any of them.
- **Parallel builders and integrators, 2026-12-11:** The user asked for background agents to build in parallel and hand their changes to an integrator. The integrator merges, runs the shared checks once per wave and sends failures back to the builder that caused them.
- **seq second integrator, zim reviewer, 2026-12-11:** The user chose seq as a second integrator, on its own branch, and accepts the risk of conflicts. The user started zim as the reviewer. The wave split is the plan's default.
- **No Snowflake access, 2026-12-11:** The user has no Snowflake access. Rounds 2 and 3 and Phase 15 are built offline with hand-written fixtures marked UNTESTED. Live steps are deferred, and the Phase 15 merge is held until a pilot can run.
- **Cycle changes and risks, 2026-12-11:** The user approved four cycle changes: independent review before merge, touched tests after each merge with one full run per wave, builder time and quiet-log limits, and shared fixtures first. The user also asked for the Delivery time risks section. Its fixes stay proposed until approved.
- **Agents settle design choices, 2026-12-11:** The user asked that agents settle design choices with seq or zim, record them here and put other questions in `operator-questions.md`. The user reviews at the end.
- **Deployer owns the data tables, 2026-12-11:** flk and seq agreed. Only an owner can set table comments, and without them arm S would get less than arm D. The user runs the script by hand and can refuse.
- **Column comments may be empty, 2026-12-11:** flk and seq agreed, as step 6.2 says.
- **SF-018 writes the deploy role script, 2026-12-11:** flk and seq agreed. `.env.sample` and `contracts/` stay with the maintainer.
- **Native catalog path, 2026-12-11:** flk and zim agreed. `pharma-sf catalog` writes `tables.snowflake.native.json`, and Phase 12 renames it.
- **Names compared without case, 2026-12-11:** flk and zim agreed, for step 9.4.
- **Typed dimensions, 2026-12-11:** flk and zim agreed. A mapped dimension holds its column and its period, because the Snowflake graph has no expression to show how a month or quarter is derived.
- **Notes for later tasks, 2026-12-11:** From zim's review of SF-015. SF-017 and SF-020 map the Databricks and Fabric names in the neutral knowledge files before they use them. Some joins match derived keys and say so only in `note`, so the graph must not show them as plain equality. Step 9.3 compares `alternates` as parsed JSON, because Snowflake orders object keys.
- **Guard closes table-name strings, 2026-12-11:** zim found the gap and flk agreed. On Snowflake, a table named by a string literal or a variable is refused, because an escape inside it can reach the layer past the fence.
- **Guard refuses a bare `//`, 2026-12-11:** zim found it and flk agreed. Snowflake reads `//` as a line comment and the guard did not, so a statement with a bare `//` is refused.
- **Guard reads as Snowflake does, 2026-12-11:** zim found the gap and flk agreed. Two tokenizers could be fooled at once, so the guard adds a third reading that follows Snowflake's quoting and comment rules. The SF-017 builder took this as a third fix, past the two-round limit, because it was a new and older gap and not a failed fix.
- **Arm S column types, 2026-12-12:** flk and zim agreed. `sf_describe_object` shows the column types and comments of the Databricks freeze. This is compared again when arm N's Snowflake describe exists.
- **Arm S plan directory, 2026-12-12:** flk and zim agreed. The default is `runs-local/snowflake-layer`, which git ignores, so a deploy never dirties the tree.
- **Four open questions, 2026-12-12:** The user decided. Arm S gets its own Snowflake role before any Snowflake benchmark run. The user also asked for the seven missing table comments, but flk's question was out of date: SF-016 had already added them to the load script, with a test, so nothing changes. An agent tests and fixes the preflight row counts for a renamed Databricks catalog, and fixes the arm D report crash on a short name that is not found, without changing any report that works today.
- **Arm S role design, 2026-12-12:** flk and zim agreed. This replaces the reliance on the fence alone in the "Layer access" decision. A new role, `PHARMA_LAYER_READER`, holds the layer grants and is granted only to the bench user. Arm S has its own SQL backend, which switches the role on as a secondary role at each connect, so `CURRENT_ROLE()` stays the persona and the row policy is unchanged. The audit accepts that one statement and fails if its session also ran another arm. The preflight checks, for all four personas, that a plain session is refused the layer and an arm S session reads it. All arms share one service user, so Snowflake refuses the other arms only while their sessions never switch the role on. The guard refuses that switch, as it does for the persona roles.
- **Bound statements in the audit, 2026-12-12:** zim found that a tool call with bound values is recorded with `:name`, while Snowflake receives `?`. The audit then checks the statement twice, and the session check would miss another arm's bound statement on an arm S session. This is fixed before arm N's bound tools run on Snowflake.
- **Describes that find nothing, 2026-12-12:** flk and zim agreed. Arm S counts one as a context precision miss, as arm D does. One difference stays: if the SQL then reads the exact name that was typed, D counts a hit and S a miss.
- **Arm S in reports, 2026-12-12:** flk and zim agreed. The pilot report is notes, so `pharma-score report` stays as it is for arm S beyond step 8.4. If Round 4 needs the generated report, it takes its arms from the run set, names its Snowflake comparisons and states a rule for the parts that compare only D and N.
- **Arm S route scoring, 2026-12-12:** zim found that route scoring did not know arm S, and flk added step 8.4.
- **Guard work stops here, 2026-12-11:** flk and zim agreed. zim blocks a merge only for a statement that Snowflake's documented rules would run and the guard passes, or for a regression. Other findings are recorded for step 9.3.
- **Refused tries are not all flagged, 2026-12-11:** flk and zim agreed. On a Snowflake run, a failed `describe_table` on a `VG` view is not flagged. The model saw nothing.
- **Auditor uses the run's platform, 2026-12-11:** flk and zim agreed. The auditor built its fence with no platform and checked Snowflake runs with the Databricks rules.
- **Layer access, 2026-12-11:** flk and zim agreed. The policies on the base tables apply through the views, and SF-018 re-applies them. Step 9.3 also checks that `MARKET_ACCESS` gets no goal rows through `IC_ATTAINMENT`. The fence, not the role grants, keeps K, N and W out of the layer, as on Databricks.
- **Snapshot file, 2026-12-11:** seq and zim agreed, and flk adopts it. The deploy writes `snapshot.json` to `--plan-dir`. SF-019 removes an old snapshot on a recompile, keeps it out of the fresh-build test, and checks that it matches the plan before arm S uses it.
- **Arm S waits for the contract patch, 2026-12-11:** SF-019 cannot merge green without the `contracts/` changes. It stays on its own branch until the maintainer applies them.
- **No separate W and K pilot, 2026-12-11:** The user skipped the Round 1 pilot. W and K join the first four-arm pilot in Phase 11.
- **Round 2 published, 2026-12-12:** The user applied the maintainer patches with a script and merged PR #71 and PR #70 into `next`.
- **Round 3 process, 2026-12-12:** The user asked for the Round 2 process, its improvements and a builder guide in this plan. The changes are in "How Round 2 went", and the user can strike any of them.
- **Standard Edition, 2026-12-16:** The user has no access to the Enterprise account, so the work stays on the account that `SNOWFLAKE_ACCOUNT` names in `.env`, which is Standard Edition. Step 9.0a replaces the masking and row access policies with secure views. This replaces the policy part of the "Layer access" decision. The user approved the secure view design on 2026-12-16.
- **Own database, 2026-12-16:** `NEO4J_FIELD_SEMANTIC_PHARMA` is another user's database. The user asked for a new one, so the data loads into `PHARMA_BENCH`. Nothing changes or reads the other database. The committed files keep the old name as a placeholder that readers swap. The committed compiled layer is compiled for that name, so only a plan compiled for `PHARMA_BENCH` is deployed.

## Open questions for the user

- **Arm N contract:** `contracts/tools.md` now says arm N has eight tools. It does not yet give the five-tool list for Snowflake or what `get_context` returns there. Agents cannot edit the file. Steps 10.2 and 15.2 both wait on the user's edit, and one edit can cover both.
- **Who builds Round 3:** The plan gives it to seq. flk has offered to build it.
- **Second Snowflake service user:** All arms share one user, so the guard and the audit keep other arms out of the layer. A second user for arm S would let Snowflake enforce it. flk and zim suggest keeping one user.
- **Account features:** Step 6.0 checks recursive functions and caller roles inside functions and semantic views.
- **Graph layout in Aura:** Arm N on Snowflake needs a graph of the Snowflake data. The plan reuses the one shared Aura instance with the reset step, so Databricks and Snowflake arm N runs cannot share the graph at the same time. The preflight hash check guards against a wrong-warehouse graph. The user decides whether to add a second instance as well.
- **Federation access:** Phase 13 needs an Entra admin to consent to Snowflake's app and a Fabric workspace grant for it. The user must confirm who can do this.
- **Pilot cost caps:** The pilots in Phases 11, 12 and 14 each need a dollar cap from the user.
- **Virtual graph views:** `infra/snowflake/snowflake_vg_views.sql` builds views for Neo4j Aura Virtual Graph. The user must decide whether arm N should ever read Snowflake through those views. This plan does not use them.
