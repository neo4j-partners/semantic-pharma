# Proposal: run the benchmark on Snowflake or Databricks

## Overview

This proposal adds Snowflake as a second warehouse for the benchmark. One setting picks the warehouse for a whole run: `WAREHOUSE_SOURCE=snowflake` or `WAREHOUSE_SOURCE=databricks`. Databricks stays the default, so every current run works with no change.

The questions, the golden answers and the scoring stay the same on both warehouses. The golden answers come from DuckDB, so they do not depend on the warehouse. Only the place where the agent's SQL runs changes.

The Snowflake data is loaded by hand with the scripts in `infra/snowflake/`. The harness only reads that data. It never creates or loads tables in Snowflake.

Each arm declares which warehouses it supports. An arm that has no Snowflake version is left out of a Snowflake run, and the run says so up front.

Model calls keep going through the Databricks AI Gateway on both warehouses. The Genie arm G is dropped from the Snowflake plan, and nothing replaces it.

## Key terms

- **Warehouse source:** The warehouse source is the platform where the agent's SQL runs for a run. The `WAREHOUSE_SOURCE` environment variable sets it.
- **Arm:** An arm is one agent setup in the benchmark. Each arm has its own prompt and tools. The arms are W, K, N, D and G.
- **Base tools:** The base tools are `list_tables`, `describe_table` and `run_sql`. Every arm except G gets them.
- **SQL backend:** A SQL backend is the code that connects to a warehouse and runs one statement as one role. Today the only real backend is Databricks.
- **Role principal:** A role principal is the login the agent uses for one business role, such as FIELD_SALES. The role decides which tables the agent may read.
- **Table catalog:** The table catalog is the frozen list of tables, columns and comments that `list_tables` and `describe_table` return.
- **Certified query:** A certified query is a fixed, reviewed SQL file that an arm N tool runs, such as `semantic/shared/certified/shortest_bom_path.sql`.
- **Metric spec:** A metric spec is the stored SQL source for one business metric. Arm N's `query_metric` tool builds its SQL from it.
- **Name map:** The name map turns a Databricks table name into its Snowflake name. For example, `pharma_demo.core.product` becomes `NEO4J_FIELD_SEMANTIC_PHARMA.CORE.PRODUCT`.

## Key requirements

- **One switch:** The `WAREHOUSE_SOURCE` variable picks the warehouse for the whole run. A missing value means `databricks`. A value other than `snowflake` or `databricks` stops the run with exit code 2.
- **No change to Databricks runs:** A Databricks run must give the same tools, prompts and SQL as today. The existing tests must pass with no edits. A task may change an existing test only where its `allowed_paths` lists the file and its Goal says what to change. Such a change keeps every Databricks assertion the test makes today. No other test changes.
- **Same questions and answers:** Both warehouses use the same question set and the same golden answers. The scoring rules stay the same. Step 3.6 changes scoring code only so it can read Snowflake SQL.
- **Manual data load:** The operator loads Snowflake with `infra/snowflake/snowflake_load.sql` and `infra/snowflake/snowflake_supply_load.sql`. The harness checks row counts against the data manifest before a paid run and stops if they differ.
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
| N | Neo4j knowledge layer, with SQL run on the warehouse | Yes | Yes, in this plan |
| D | Databricks semantic layer: metric views and Unity Catalog functions | Yes | No. It is Databricks only. |
| G | Databricks Genie | Yes | No. The Snowflake plan drops it. |

- **Why W and K move easily:** W and K use only the base tools. They need a Snowflake backend, a Snowflake table catalog and a prompt that names the Snowflake SQL dialect.
- **Why N moves with some work:** The Neo4j graph holds no warehouse rows. N's data tools run certified queries and metric SQL on the warehouse. That SQL is written in Databricks SQL today, so it needs a Snowflake version.
- **Why D stays on Databricks:** D depends on Unity Catalog metric views and functions. Snowflake's version of a metric view is called a semantic view. Building a Snowflake D arm is a separate project, listed as an optional Phase 8.
- **Why G is dropped:** G depends on the Genie service. The plan builds no Snowflake replacement for it.

## Approach

The harness already has a clean split between the tools and the warehouse. Every SQL call goes through one `SqlBackend` protocol in `src/pharma_eval/agent/sql_backends.py`. The plan adds a second backend behind that protocol and picks it with the new setting.

1. **Add the setting:** Read `WAREHOUSE_SOURCE` once at start-up into a typed value. Add `SNOWFLAKE` to the `Platform` enum in `src/pharma_semantic/shared/tool_contract.py`.
2. **Add the backend:** Write `snowflake_backend()` next to `databricks_backend()`. It reuses the existing `DbApiBackend` class, because the Snowflake driver follows the same DB-API standard. Each role signs in with its own key pair from `.env`.
3. **Classify errors:** Teach `src/pharma_eval/agent/infra.py` the Snowflake driver's network and server errors. This keeps one rule for what ends a run.
4. **Map names:** Build one name map from Databricks names to Snowflake names. The Snowflake tables sit in one database, `NEO4J_FIELD_SEMANTIC_PHARMA`. The supply tables sit in its `SUPPLY` schema as a loaded copy, so the first phases need no federation to Fabric. Phase 7 adds federation later.
5. **Freeze a Snowflake catalog:** Build the Snowflake table catalog from the Databricks one through the name map, so the comments stay the same. `list_tables` and `describe_table` read the catalog that matches the run's warehouse. The preflight checks it against the live database.
6. **Translate arm N's SQL:** Use `sqlglot`, which the project already uses, to turn each metric spec from Databricks SQL into Snowflake SQL. Write the two recursive certified queries by hand, because they use Databricks-only functions such as `POSEXPLODE` and `MIN_BY` over a `STRUCT`. Check every result against the DuckDB golden answers.
7. **Filter arms:** Add a `platforms:` list to each arm in `arms.yaml`. The harness drops or refuses arms that do not support the chosen warehouse.
8. **Adjust prompts:** Name the SQL dialect in the W, K and N prompts from the setting. The knowledge text for K shows Snowflake table names on a Snowflake run.
9. **Grant roles by hand:** Add `infra/snowflake/snowflake_roles.sql`. It creates one read-only role and one key-pair user per benchmark role, with the same table access as `infra/databricks/sql/grants_pharma.sql`. The operator runs it in Snowsight, like the load scripts.

## Phased implementation plan

The work runs in two rounds. Round 1 is the MVP. Round 2 adds arm N, federation and the optional arm D.

Sizes use changed lines, including tests. The project rule caps one change at about 400 lines, so each phase below is one review round unless marked otherwise.

### Round 1: MVP

- **MVP scope:** The MVP runs arms W and K on Snowflake with the loaded data. Model calls go through the Databricks AI Gateway.
- **Size:** The MVP is about 1,760 changed lines across twelve sandwright tasks, plus the manual Snowflake setup and a paid pilot.
- **Why this cut:** W and K use only the base tools. They prove the connection, the roles, the read-only guard, the table catalog and the scoring end to end. They need no SQL translation.
- **Left out of the MVP:** Arm N, federation and arm D wait for Round 2. Arm G is dropped.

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
- **Account edition:** Masking policies and row access policies need Snowflake Enterprise Edition or higher. The user has not yet confirmed the edition. The operator checks it in Snowsight before running the governance script.

**Step 0.1: Load the data.** Owner: operator. Size: about 30 minutes.
- **Work:** The operator runs `snowflake_load.sql` and `snowflake_supply_load.sql` in Snowsight. The operator uploads the parquet files between their steps.
- **Done when:** Every table's row count in STEP 3 matches `data/manifest.json`. The VG views are left out of the comparison, because they have no row count.

**Step 0.2: Write the roles script.** Owner: agent, task SF-003. Size: about 60 lines of SQL.
- **Work:** The agent writes `infra/snowflake/snowflake_roles.sql`. It creates the four roles FIELD_SALES, COMP_ANALYST, MARKET_ACCESS and SUPPLY_PLANNER.
- **Grants:** Each role gets read access to the data schemas BIZ, CORE, MART, RAW_3P, REF, SANDBOX and SUPPLY. No role gets access to STAGING or VG.
- **Other objects:** The script creates an X-Small virtual warehouse with a short auto-suspend. It creates one shared service user that holds all four roles, as the user decided. It creates an auditor role and an auditor user that can read the service users' query history.
- **Done when:** The grants match `infra/databricks/sql/grants_pharma.sql` for the data tables. The service user has no default secondary roles, so each session runs as exactly one role.

**Step 0.3: Write the governance script.** Owner: agent, task SF-003. Size: about 50 lines of SQL and tests.
- **Work:** The agent writes `infra/snowflake/snowflake_governance.sql`. It mirrors the two controls in `semantic/databricks/governance/40_governance.sql`.
- **Mask:** A masking policy shows `***MASKED***` for `RAW_3P.PATHPT_LVL.PAT_KEY` to every role. This enforces POL-PHI-02.
- **Row filter:** A row access policy lets only FIELD_SALES and COMP_ANALYST read rows of `CORE.IC_GOAL`. This enforces POL-IC-03.
- **Done when:** Each policy's comment names its policy id, and every statement is safe to run again. A test checks that the script names the same roles, table and column as `40_governance.sql`. The auditor reads the Databricks file, so this test keeps the two files in step.

**Step 0.4: Add the settings.** Owner: maintainer, outside sandwright. Size: about 20 lines. Status: done in commit 7415322d.
- **Work:** The maintainer adds the new names to `.env.sample` by hand, because sandwright tasks cannot edit `.env` files. They are `WAREHOUSE_SOURCE`, `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_WAREHOUSE`, `SNOWFLAKE_DATABASE`, and `PHARMA_SF_<ROLE>_USER` and `PHARMA_SF_<ROLE>_PRIVATE_KEY_PATH` for FIELD_SALES, COMP_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER and AUDITOR. With one shared user, the four role entries hold the same user and key path.
- **Done when:** Each name has a one-line comment, and no value is filled in.

**Step 0.5: Run the setup and make the keys.** Owner: operator. Size: about 30 minutes.
- **Work:** The operator makes a key pair for each service user and for the auditor. The operator sets each public key on its user and runs the roles and governance scripts. The operator then fills in `.env`.
- **Done when:** Each role and the auditor can sign in with their key from the command line.

**Step 0.6: Check access by hand.** Owner: operator. Size: about 15 minutes.
- **Work:** The operator confirms the account is Enterprise Edition or higher. The operator then signs in as each role and runs four checks.
- **Done when:** `PAT_KEY` shows as masked for every role. MARKET_ACCESS and SUPPLY_PLANNER see no `IC_GOAL` rows. FIELD_SALES and COMP_ANALYST see all of them. No role can create or change a table.

#### Phase 1: Setting, platform and arm filter

- **Goal:** The goal is a harness that knows which warehouse it targets and which arms may run there.
- **How to build it:** Task SF-001 goes first. It fixes the shared types that Phases 2 to 4 build on, so it merges before they start. Task SF-002 follows it.

**Step 1.1: Read the setting.** Owner: agent, task SF-001. Size: about 60 lines.
- **Work:** The agent adds a `WarehouseSource` value with `databricks` and `snowflake`. It is read once from `WAREHOUSE_SOURCE` in `src/pharma_eval/agent/config.py`.
- **Done when:** A missing value gives `databricks`. A bad value raises a config error. The CLI then exits 2 with a message that names the variable and the allowed values.

**Step 1.2: Add the platform value.** Owner: agent, task SF-001. Size: about 30 lines.
- **Work:** The agent adds `SNOWFLAKE` to `Platform` in `src/pharma_semantic/shared/tool_contract.py`. Tool records and executed statements use the new value.
- **Kept out:** The value stays out of `CATALOGS` in `src/pharma_eval/scoring/route.py`, because the crossing rule counts those entries. It also stays out of `for_platform` in `pharma_load`, which describes where the source data lives.
- **Generated files:** `contracts/results.schema.json` and `contracts/tools.md` list the platforms. `contracts/` is a protected path for sandwright, so the maintainer updated both files ahead of the task in commit 7415322d. Both already list `snowflake`.
- **Done when:** mypy passes. Every place that branches on `Platform` handles the new value or raises.

**Step 1.3: Declare platforms per arm.** Owner: agent, task SF-002. Size: about 70 lines.
- **Work:** The agent adds a required `platforms:` list to each arm in `eval/config/arms.yaml`. `load_arms_config` reads it. W and K list both warehouses. N, D and G list only `databricks`.
- **Done when:** A missing or unknown platform in `arms.yaml` fails the config load with a clear error.

**Step 1.4: Filter arms at run start.** Owner: agent, task SF-002. Size: about 50 lines.
- **Work:** The agent makes the run check every asked arm against the warehouse source before the first model call.
- **Done when:** A Snowflake run that asks for N, D or G exits 2 and names the arm and the warehouse. A Databricks run is unchanged.

**Step 1.5: Stamp the warehouse on every record.** Owner: agent, task SF-002. Size: about 50 lines.
- **Work:** The agent adds the warehouse source to the run manifest and to each run record, in the field `warehouse_source`. Scoring reads it.
- **Schema:** `contracts/results.schema.json` allows no extra fields, and sandwright tasks cannot edit `contracts/`. The maintainer adds the optional field `warehouse_source` with the values `databricks` and `snowflake` before SF-002 runs.
- **Arm key:** The `platforms:` key is required. SF-002 may add `platforms: [databricks]` to the inline arm YAML in two existing tests, and change nothing else in them.
- **Done when:** Old records with no stamp read as `databricks`. A scoring report refuses to put Snowflake and Databricks records in one number.

#### Phase 2: Snowflake SQL backend and query history

- **Goal:** The goal is a backend that runs one statement on Snowflake as one role, and an auditor that can read Snowflake's query history.
- **How to build it:** Task SF-004 adds the driver, the sign-ins and the environment check. Tasks SF-005 and SF-006 then run at the same time. The driver dependency must be approved first.
- **Moved to Round 2:** Server-side parameter binding moves to Phase 6. The base tools never pass parameters. Only arm N binds values.

**Step 2.1: Add the driver.** Owner: agent, task SF-004. Size: about 5 lines, plus the lock file.
- **Work:** The agent adds `snowflake-connector-python` to `pyproject.toml` and updates `uv.lock`.
- **Done when:** The user has approved the dependency. `uv run pytest` passes with it installed.

**Step 2.2: Add Snowflake sign-in per role and for the auditor.** Owner: agent, task SF-004. Size: about 70 lines.
- **Work:** The agent adds a `snowflake:` block per role to `eval/config/principals.yaml`. The block holds the `.env` names of the role's user and key path, and the role name written out, such as `role: FIELD_SALES`. A role name is not a secret. The agent adds the same block for the auditor, whose role is `PHARMA_AUDITOR`. A Pydantic model reads each block.
- **Done when:** An unset key path raises one error. The error lists every missing name and never shows a value.

**Step 2.3: Check the right environment.** Owner: agent, task SF-004. Size: about 50 lines.
- **Work:** `needed_env` in `config.py` loops over the `Service` enum and reads only the Databricks block. The agent adds a Snowflake service. A Snowflake run then needs the Snowflake names from step 2.2. A Databricks run needs the Databricks warehouse names. Both need the AI Gateway profile.
- **Done when:** `needed_env` and `require_environment` return and report the Snowflake names, shown by unit tests. SF-012 makes the run command use them, so a Snowflake run with an unset name stops before any paid call. The message lists every unset name.

**Step 2.4: Build the backend.** Owner: agent, task SF-005. Size: about 110 lines.
- **Work:** The agent writes `snowflake_backend()` next to `databricks_backend()` in `src/pharma_eval/agent/sql_backends.py`. It reuses `DbApiBackend`. Each connection opens with the role's user, key, role, warehouse and database. It sets `STATEMENT_TIMEOUT_IN_SECONDS`.
- **Parameters:** The backend raises an error if a caller passes parameters. Round 1 needs none.
- **Numbers:** Snowflake returns many computed numbers as `Decimal`, such as averages and divisions. The run loop writes unknown types as text with `json.dumps(..., default=str)`, so the model would see `"12.5"` as a string. Databricks decimals reach the model as text today, and that stays. The Snowflake backend turns a `Decimal` into a float. `plain_value` stays the same, so Databricks runs do not change.
- **Done when:** A fake connection shows the role and timeout are set. Rows stop at the row limit, and the truncation flag is right. A `Decimal` reaches the model as a number.

**Step 2.5: Classify Snowflake errors.** Owner: agent, task SF-005. Size: about 70 lines.
- **Work:** The agent teaches `src/pharma_eval/agent/infra.py` the Snowflake driver's network errors, sign-in server errors and 429 or 5xx errors. A statement timeout becomes a `SqlTimeoutError`.
- **Done when:** Recorded driver errors show three things. A dropped connection ends the run as an infrastructure failure. A timeout reaches the model as a timeout. A bad column reaches the model as a SQL error.

**Step 2.6: Read Snowflake query history for the auditor.** Owner: agent, task SF-006. Size: about 130 lines.
- **Work:** The agent adds a Snowflake `QueryHistorySource` next to the Databricks one in `src/pharma_eval/scoring/audit_history.py`. It signs in as the auditor from step 2.2. It reads `INFORMATION_SCHEMA.QUERY_HISTORY_BY_USER`, which has no delay.
- **Limits:** This function covers only the last 7 days and returns at most 10,000 rows per call. It has no statement id to page on, so the reader pages by time window. The audit must run within 7 days of the run.
- **Matching:** With one user per role, the reader matches each statement to its user. With one shared user, it matches on the role name instead.
- **Done when:** A recorded fixture shows each statement matched to its role. A time window that returns the row limit raises an error, so the audit cannot undercount.

#### Phase 3: Table catalog, name map, guard and scoring

- **Goal:** The goal is correct base tools and correct scoring on Snowflake.
- **How to build it:** Task SF-007 builds the name map and catalog first, because Phase 4, the scoring step and Round 2 need them. Tasks SF-008 and SF-010 follow it. Task SF-009 has no dependency and can start at once.

**Step 3.1: Build the name map.** Owner: agent, task SF-007. Size: about 80 lines.
- **Work:** The agent writes one module that maps Databricks names to Snowflake names and back. The map starts from the physical names after `ResourceNames.physical`, so environment renames still work.
- **Mapping:** `pharma_demo.<schema>.<table>` becomes `<database>.<SCHEMA>.<TABLE>`. `supply_demo.dbo.<table>` becomes `<database>.SUPPLY.<TABLE>`. Two-part names such as `core.ic_goal` map too. The database name comes from `SNOWFLAKE_DATABASE`.
- **Done when:** Every table in `contracts/tables.json` maps to exactly one Snowflake table and back. An unknown name raises an error.

**Step 3.2: Build the Snowflake table catalog.** Owner: agent, task SF-007. Size: about 100 lines.
- **Work:** The agent writes a build command that makes `eval/config/tables.snowflake.json` from `contracts/tables.json`. It uses the name map and a type map. The comments stay word for word the same, so arms see the same text on both warehouses.
- **Location:** The file sits in `eval/config/`, because sandwright tasks cannot write to `contracts/`. A box can then run the fresh-build test itself.
- **Done when:** The committed file matches a fresh build. Every column has a Snowflake type.

**Step 3.3: Pick the catalog and stamp the platform.** Owner: agent, task SF-008. Size: about 90 lines.
- **Work:** The harness config already has a `table_catalog` setting. The agent points it at the Snowflake file on a Snowflake run, but only when the harness names `contracts/tables.json`. Any other value is used as written. The database part of each name is swapped at load when `SNOWFLAKE_DATABASE` differs from the committed `NEO4J_FIELD_SEMANTIC_PHARMA`. SF-008 proves this with a fake Snowflake backend. The base tools in `src/pharma_eval/agent/base_tools.py` stamp the run's platform instead of the fixed `Platform.DATABRICKS`. A Snowflake set of base tool descriptions in `src/pharma_semantic/shared/tool_contract.py` replaces the Databricks catalog text on a Snowflake run.
- **Done when:** On a Snowflake run, `list_tables` returns Snowflake names in lower case, which Snowflake accepts unquoted. `describe_table` samples rows through the Snowflake backend. Every tool record shows `snowflake`. The tool descriptions hold no Databricks catalog text, and the Databricks descriptions do not change.

**Step 3.4: Prove the read-only guard on Snowflake.** Owner: agent, task SF-009. Size: about 50 lines.
- **Already covered:** `src/pharma_eval/agent/sql_guard.py` allows only `SELECT` or `WITH` as the first word. It already forbids `USE`, `SET`, `CALL`, `EXECUTE`, `COPY`, `PUT`, `INTO` and `ALTER`, and it rejects `$$` strings.
- **Work:** The agent adds tests that prove each Snowflake write form is rejected. The agent then closes the gaps that can hide inside a `SELECT`. These are stage reads such as `FROM @stage`, `SYSTEM$` functions, `GET_DDL` and `RESULT_SCAN`.
- **Done when:** A test rejects each form, and every current guard test still passes.

**Step 3.5: Set the fence for Snowflake.** Owner: agent, task SF-008. Size: about 30 lines.
- **Work:** The agent makes the semantic fence refuse the STAGING and VG schemas and the `SNOWFLAKE` system database on a Snowflake run. The role grants already block STAGING and VG, so the fence is a second guard there.
- **Where:** `semantic_fence` takes a `platform` argument that defaults to Databricks. On Snowflake it adds these entries and keeps the POL-GOV-04 entries. `policies.yaml` does not change.
- **Done when:** `run_sql` refuses a statement that reads any of them and records the refusal.

**Step 3.6: Score and audit Snowflake SQL.** Owner: agent, task SF-010. Size: about 100 lines.
- **Problem:** Route scoring in `src/pharma_eval/scoring/route.py` keys on Databricks names, so every Snowflake run would score a route recall of 0. The auditor parses SQL with only the `databricks` and `tsql` dialects in `compare.py`. Snowflake-only SQL would then read as touching no tables and pass the audit unchecked.
- **Work:** The agent maps Snowflake names back through the name map before route scoring and auditing. The agent adds the `snowflake` dialect to the parser.
- **Auditor checks:** `auditor.py` runs its Databricks checks only when a statement's platform is `databricks` or empty. The agent makes a `snowflake` statement go through the same checks after its names are mapped back.
- **Crossing:** On Snowflake every table sits in one database, so the "did not cross" label has no meaning. A run whose record has warehouse source `snowflake` gets the crossing label `not applicable`, even with no agent SQL. Table 5 shows that column only when a row has the label. The `unknown` label for missing Genie SQL is checked first.
- **Unknown names:** A name the map does not know stays as written, in lower case. The auditor still checks it by schema and table name.
- **Done when:** A recorded Snowflake run scores the same route recall and audit result as the same statements in Databricks names. Snowflake-only SQL that reads `CORE.IC_GOAL` as an excluded role, or a SANDBOX table, gives the POL-IC-03 or POL-GOV-04 violation. Snowflake SQL that reads `INFORMATION_SCHEMA` gives a fence flag.

#### Phase 4: Prompts and knowledge text for W and K

- **Goal:** The goal is prompts that tell the model the right SQL dialect, table names and platform facts.
- **How to build it:** Task SF-011 builds it. It touches the prompt code and the platform lines in five knowledge files. It starts when SF-007 merges, because it renders names through the map.

**Step 4.1: Write the Snowflake platform text.** Owner: agent, task SF-011. Size: about 50 lines.
- **Work:** The agent adds a Snowflake version of the "Data platforms" block in `src/pharma_eval/agent/prompts.py`. It names one Snowflake database and tells the model to write Snowflake SQL. It shows the full name form `<database>.schema.table`, in lower case as `list_tables` shows it, and says the supply tables sit in the SUPPLY schema.
- **Done when:** The Snowflake text says the same things as the Databricks text, in the same order, apart from the platform facts.

**Step 4.2: Render names through the map.** Owner: agent, task SF-011. Size: about 40 lines.
- **Work:** On a Snowflake run, `system_prompt` and `knowledge_text` render names through `ResourceNames.physical` first and then the name map, which starts from physical names.
- **Done when:** The K knowledge text names each table by its Snowflake name.

**Step 4.3: Fix the platform facts in K's knowledge text.** Owner: agent, task SF-011. Size: about 90 lines.
- **Problem:** `knowledge_text` serves the values in every file in `semantic/shared/knowledge`. YAML comments are dropped. Five files describe Databricks and Fabric in their values.
- **Files:** `platforms.yaml` describes Unity Catalog and the Fabric foreign catalog. `domain.yaml` line 30 says where each platform stores the NDC. `join_paths.yaml` lists platforms per path and says Fabric has no recursive CTEs. `semantic_model.yaml` names Databricks and Fabric in its model descriptions. `metric_specs.yaml` holds SQL on the foreign catalog, which the name map renders.
- **Work:** The user chose option (a). The agent adds a Snowflake version of only these platform lines, as overlay files in `semantic/shared/knowledge/snowflake/`. The five base files do not change, so the Databricks K text stays the same byte for byte.
- **Recursive walks:** The Snowflake text says that recursive CTEs work on Snowflake. This is a true platform fact, so it replaces the Fabric limit.
- **Kept as written:** The key names in `reference_sets.yaml` and the file `reference/prior_decisions.json` stay the same, because they are historical records.
- **Done when:** The Snowflake K text describes only Snowflake. It differs from the Databricks K text only in the lines the decision lists.

**Step 4.4: Lock both prompts with tests.** Owner: agent, task SF-011. Size: about 60 lines.
- **Work:** The agent adds snapshot tests for the W and K prompts on both warehouses.
- **Done when:** The Databricks prompts match today's text byte for byte. The Snowflake prompts hold no `pharma_demo`, `supply_demo`, Unity Catalog or foreign catalog text.

#### Phase 5: Live checks and the MVP pilot

- **Goal:** The goal is proof that W and K work end to end on Snowflake before any large batch.
- **How to build it:** Task SF-012 builds the preflight with recorded fixtures. One operator runs the live steps after Phases 0 to 4 merge. Every paid step needs the user's go.

**Step 5.1: Build the Snowflake preflight and wire the run.** Owner: agent, task SF-012. Size: about 210 lines.
- **Wiring:** `open_runner` and `run_needs` in `cli.py` open one Snowflake backend per run, with one connection per role, and ask for the Snowflake names on a Snowflake run. `cmd_manifest` in `bench.py` freezes a Snowflake manifest with an empty Genie space id. No earlier task does this, so SF-012 does it last.
- **Work:** The agent adds the command `pharma-eval snowflake-preflight`. It signs in as each role and as the auditor, and checks `CURRENT_ROLE()`. It compares row counts with `data/manifest.json`, leaving out the VG views. It checks the mask and the row filter from step 0.3 by behaviour, with SELECT only, as the hand checks in step 0.6 do.
- **Done when:** A recorded fixture passes. A changed row count or a missing policy stops the preflight with exit 2. A Snowflake run with a fake connection opens one connection per role, uses the Snowflake catalog, and stops before any paid call when a Snowflake name is unset.

**Step 5.2: Check the catalog against the live database.** Owner: agent, task SF-012. Size: about 50 lines.
- **Work:** The agent adds a check to the preflight. It compares `eval/config/tables.snowflake.json` with the live `INFORMATION_SCHEMA.COLUMNS`.
- **Done when:** A missing table, a missing column or a changed type stops the preflight and names it.

**Step 5.2a: Pin the Snowflake runtime inputs.** Owner: agent, task SF-013. Size: about 40 lines.
- **Work:** The agent adds a test pin that hashes the Snowflake knowledge overlays and `eval/config/tables.snowflake.json`, the way `RUNTIME_LAYER` pins `eval/config`. K's `layer_snapshot` already hashes the Snowflake knowledge text on each record, but the pilot needs a fixed pin before it starts.
- **Done when:** The pin test passes on the merged files, and a change to any covered file makes it fail.

**Step 5.2b: Wire the Snowflake query history into the audit.** Owner: agent, task SF-014. Size: about 150 lines.
- **Work:** The agent connects SF-006's `SnowflakeQueryHistory` to the audit. On a Snowflake run, the audit asks for history by the run's Snowflake role, stamps history statements with the `snowflake` platform, and reads history through the auditor's own sign-in. A history read gets its full 10,000 rows, while agent queries keep `ROW_LIMIT`.
- **Done when:** A recorded Snowflake audit matches every statement to its role, and the 10,000-row test passes on the real backend class with a fake connection.

**Step 5.3: Run the offline gate.** Owner: operator, outside sandwright. Size: about 20 minutes.
- **Work:** The operator runs `uv run pytest`, `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` once on the Round 1 tip.
- **Done when:** All four pass.

**Step 5.4: Run the preflight live.** Owner: operator. Size: about 10 minutes.
- **Work:** The operator runs the preflight with `WAREHOUSE_SOURCE=snowflake`.
- **Done when:** Every role passes every check.

**Step 5.5: Run the MVP pilot.** Owner: operator. Size: about 1 hour; paid.
- **Work:** The operator runs a few questions on W and K on Snowflake, then scores and audits them. The user gives the go and the dollar cap first.
- **Done when:** Every run finishes or stops with a clear reason. Scoring works, and the audit matches every statement to its role.

**Step 5.6: Write the pilot report.** Owner: agent, outside sandwright. Size: about 80 lines of notes.
- **Work:** The agent writes a short report. It covers model cost, Snowflake credits, audit results and any problems found. It puts the scores next to the same questions' Databricks results.
- **Done when:** The report ends with a clear go or no-go for Round 2.

#### Sandwright tasks for Round 1

| Task | Steps | Size | Depends on | Notes |
|---|---|---|---|---|
| SF-001 | 1.1, 1.2 | about 90 lines | Nothing | Sensitive path. `contracts/` is already updated. |
| SF-002 | 1.3, 1.4, 1.5 | about 170 lines | SF-001 | `eval/config/arms.yaml` is a sensitive path. |
| SF-003 | 0.2, 0.3 | about 110 lines | Nothing | One shared user. The operator checks the edition before running the governance script. |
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

### Round 2: arm N, federation and arm D

- **Round 2 scope:** Round 2 adds arm N on Snowflake, then federation of the supply tables from Fabric. A Snowflake version of arm D is optional.
- **Size:** Arm N and federation are about 950 to 1,150 changed lines across four reviews, plus the federation setup. Arm D needs its own proposal.
- **Start point:** Round 2 code can start once Phase 3 merges, because it needs the name map. Its live pilots wait for the MVP pilot result.

| Phase | Name | Size | Depends on | Can run in parallel with |
|---|---|---|---|---|
| 6 | Arm N on Snowflake | Large, about 450 to 650 lines, two changes; paid pilot | Phase 3, MVP pilot for its live step | Phases 7 and 8 |
| 7 | Federate the supply tables from Fabric | Medium, about 250 lines plus manual setup | Phase 3, Phase 6 for its arm N check | Phases 6 and 8 |
| 8 | Optional: Snowflake semantic arm D | Large, its own proposal | Phase 5 | Phases 6 and 7 |

#### Phase 6: Arm N on Snowflake

- **Goal:** The goal is arm N tools that return the same rows on Snowflake as on Databricks.
- **Parts built:** This phase adds a translator from metric specs to Snowflake SQL with `sqlglot` and the name map, plus hand-written Snowflake versions of `shortest_bom_path.sql` and `trace_supply_exposure.sql`. It also adds server-side parameter binding to the Snowflake backend, because arm N's tools bind values and the driver writes values into the SQL text by default. The arm N warehouse runner picks the SQL that matches the warehouse source. The N prompt names the dialect, and arm N lists `snowflake` in `arms.yaml`.
- **Tests:** Each translated metric runs in a parity test against the DuckDB golden data. Each certified query returns the same rows as its Databricks version on a recorded fixture.
- **Metric spec check:** Before the N pilot, the operator runs every metric spec source once on Snowflake and lists any that fail, for example SQL that works only on Databricks. This is part of the pilot preflight, not a new paid task.
- **Live steps:** After the offline checks pass, run a small pilot of a few questions on N with a cost cap the user sets.
- **How to build it:** Split it into two changes. Change A covers the metric translator. Change B covers the two certified queries and the N prompt. Two agents build A and B at the same time.

#### Phase 7: Federate the supply tables from Fabric

- **Goal:** The goal is to have Snowflake read the 14 supply tables straight from the Fabric lakehouse, with no copy in the `SUPPLY` schema.
- **How it works:** Fabric OneLake can show its Delta tables to other engines as Iceberg tables. Snowflake reads them through three objects: a catalog integration for the OneLake REST catalog, an external volume that points at the lakehouse, and a catalog-linked database. Microsoft and Snowflake list this as generally available.
- **Manual setup:** The operator creates the catalog integration, the external volume and the catalog-linked database in Snowsight. The operator then consents to Snowflake's Entra app and gives it read access to the Fabric workspace. Last, the operator grants the SUPPLY_PLANNER role read access to the new database.
- **Parts built:** This phase adds a setting that picks loaded or federated supply tables. It adds the federated names to the name map, a table catalog snapshot for the federated tables, and a preflight check that compares their row counts with the data manifest.
- **Tests:** Every supply table maps to one federated name. The federated snapshot matches a fresh build. After Phase 6 merges, arm N's two certified queries return the same rows on a recorded fixture.
- **Risks to check first:** Federated tables may keep lowercase names, which Snowflake then needs in double quotes. Delta column types, such as timestamps and decimals, may arrive as different Snowflake types. Queries may run slower than on the loaded copy. The Fabric capacity must be running for every run.
- **How to build it:** One operator does the setup and one agent builds the code. The manual setup can start at any time after Phase 0.

#### Phase 8: Optional Snowflake semantic arm D

- **Goal:** The goal is a fair Snowflake match for arm D.
- **Parts built:** This phase would add a Snowflake semantic layer built from semantic views, Snowflake functions, tags, masking policies and row access policies.
- **How to build it:** This phase needs its own proposal. It is out of scope for this plan.

## How the work runs in parallel

### Round 1

- **Operator lane:** The operator does steps 0.1, 0.5 and 0.6 once SF-003 merges. These steps block only Phase 5.
- **Waves:** The tasks run in the five waves listed under "Sandwright tasks for Round 1". SF-001 sets the shared types, so most other tasks wait for it.
- **Final gate:** The full test suite runs once on the Round 1 tip. Phase 5 runs after that.

### Round 2

- **Early start:** Round 2 agents can start as soon as Phase 3 merges. They do not need to wait for the MVP pilot.
- **Lanes for arm N, two agents:** One agent builds Phase 6 Change A and one builds Phase 6 Change B.
- **Lane for federation, one operator and one agent:** The operator does the Phase 7 setup. One agent builds the Phase 7 code beside Phase 6.
- **Lane for arm D:** Phase 8 runs on its own proposal, beside Phases 6 and 7.
- **Merge order:** Phase 6 merges before the arm N check in Phase 7 runs.
- **Final gate:** The full test suite runs once on the Round 2 tip. The arm N pilot runs after that.

## Decisions made

- **Driver:** The user approved `snowflake-connector-python` as a new dependency on 2026-12-10, and PR #55 added it. It is pinned below 5, because every 5.x release caps protobuf below 7 and would move protobuf down. Driver 4.8.1 raises a typed `TooManyRequests` on HTTP 429.
- **Role setup:** The user chose one shared service user that holds all four roles, plus one auditor user. The auditor matches each statement on its role name.
- **K knowledge text:** The user chose option (a). A Snowflake version replaces only the platform lines, and the Databricks K text stays the same.
- **Maintainer step:** The `contracts/` update and the `.env.sample` names are done in commit 7415322d on branch `snowflake`.
- **Sensitive paths:** Agents merge sensitive-path tasks into `next` after a review and green checks. The user checks them later.
- **Sandwright spending limit:** The Round 1 sandwright build has a $100 cap. Bedrock does not stop a run at a dollar limit, so the operator watches spend.

## Open questions for the user

- **Account edition:** Masking policies and row access policies need Snowflake Enterprise Edition or higher. The user is not sure of the edition. The operator checks it in Snowsight before running the governance script. If the account is Standard Edition, the governance step needs a new design.
- **Arm D:** The plan leaves D as Databricks only. The user must decide whether Phase 8 is wanted.
- **Federation access:** Phase 7 needs an Entra admin to consent to Snowflake's app and a Fabric workspace grant for it. The user must confirm who can do this.
- **Pilot cost caps:** The MVP pilot in Phase 5 and the arm N pilot in Phase 6 each need a dollar cap from the user.
- **Virtual graph views:** `infra/snowflake/snowflake_vg_views.sql` builds views for Neo4j Aura Virtual Graph. The user must decide whether arm N should ever read Snowflake through those views. This plan does not use them.
