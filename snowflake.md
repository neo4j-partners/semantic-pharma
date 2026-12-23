# Snowflake: what exists and what was planned

## Status

**Live Snowflake work remains paused.** Ryan paused the rollout on 2026-12-19. The [refactor plan](docs/design/architecture-refactor-plan.md#2c-connect-both-platforms) pairs Snowflake and Databricks development using recordings and fake services. Live setup, deployment and validation require separate approval.

**The scope boundary is the tool:** Ryan ruled that the agent's tool is the only scope boundary. The SQL tool limits the agent to SELECT on the tables it is given, through `TableScope`, `sql_guard` and `SemanticFence`. No run audits the grants of a Snowflake role or user. To read the ruling, run `git show 8267b0a9:replacement-project/next-assignements/questions/more-questions.md` and find Q16.

**This page is a summary:** The full proposal had the reasoning, the step details and the build guide. To read it, run `git show 9b10972f:snowflake.md`. The step numbers below are kept because code comments cite them.

## What exists

- **Arms:** W, K and S can run on Snowflake. The code refuses D, N and G there.
- **Command line:** `pharma-sf` in `src/pharma_eval/sf/` has the commands `catalog`, `compile`, `deploy` and `preflight`.
- **Setup and redeploy:** [snowflake_setup.py](scripts/snowflake_setup.py) has the stages `prepare` and `deploy`. [snowflake_redeploy.py](scripts/dev/snowflake_redeploy.py) recompiles and redeploys the layer.
- **SQL scripts:** The roles, governance and load scripts are in [infra/snowflake](infra/snowflake/).
- **Knowledge:** The native files are in [semantic/snowflake](semantic/snowflake/README.md). The older overlays are in `semantic/shared/knowledge/snowflake/`.
- **Table catalogs:** They are `eval/config/tables.snowflake.json` and `eval/config/tables.snowflake.native.json`.
- **Harness:** The new harness has a live path for question Q1 on Snowflake. It takes its settings from the `snowflake` block of the live config, as in [q1-live.example.json](eval/config/q1-live.example.json).

## What ran live

The data load, layer deploy, preflight and arm S tool run passed on a live Snowflake account on 2026-12-16. The tool run made 308 calls and none failed. It ran through a script that commit `8267b0a9` later removed.

## What was never done

- The results of arm S were never checked against the golden answers. That is step 9.3.
- The access check by hand, step 0.6, never ran.
- No pilot or scored batch ran, so there are no Snowflake benchmark results.
- Arm N was never built on Snowflake.
- The Fabric tables were never federated into Snowflake. The supply tables there are a loaded copy.

## Facts that the code depends on

- **Edition:** The account that `SNOWFLAKE_ACCOUNT` names is Standard Edition, which has no masking or row access policies. Two secure views do that work.
- **Database:** The data loads into `PHARMA_BENCH`. Committed files write the database as `NEO4J_FIELD_SEMANTIC_PHARMA`, and readers swap in `SNOWFLAKE_DATABASE`. A database with that placeholder name belongs to another user and is never read or changed.
- **Sign-in:** One service user holds the four benchmark roles. A second user is the auditor.
- **Arm S role:** `PHARMA_LAYER_READER` holds the layer grants. Arm S switches it on as a secondary role.
- **Driver:** `snowflake-connector-python` is pinned below 5, because 5.x would move protobuf down a major version.
- **Old setting:** `.env.sample` still names `WAREHOUSE_SOURCE`, but no code reads it.

## Step index

The `SF-` numbers are the task ids of the original build. Commit `8267b0a9` removed the old agent code, `arms.yaml` and the old scoring. Steps 1.3, 1.4, 3.6, 5.2b and 8.4 describe code from that set.

### Round 1: W and K on Snowflake

The SF-001 to SF-014 task files are summarized in [docs/archive/snowflake-tasks.md](docs/archive/snowflake-tasks.md).

| Step | What it covers | State |
|---|---|---|
| 0.1 | Load the data | Done |
| 0.2 | Roles script, SF-003 | Done |
| 0.3 | Governance script, SF-003 | Done, then replaced by 9.0a |
| 0.4 | Settings in `.env.sample` | Done |
| 0.5 | Run the setup and make the keys | Done |
| 0.6 | Check access by hand | Never done |
| 1.1, 1.2 | Read the warehouse setting and add the platform value, SF-001 | Done |
| 1.3, 1.4, 1.5 | Declare and filter platforms per arm and record the warehouse, SF-002 | Done |
| 2.1 to 2.3 | Driver, sign-in per role and environment check, SF-004 | Done |
| 2.4, 2.5 | SQL backend and error classes, SF-005 | Done |
| 2.6 | Read query history for the auditor, SF-006 | Done |
| 3.1, 3.2 | Name map and table catalog, SF-007 | Done |
| 3.3, 3.5 | Catalog choice, platform record and fence, SF-008 | Done |
| 3.4 | Read-only guard, SF-009 | Done |
| 3.6 | Score and audit Snowflake SQL, SF-010 | Done |
| 4.1 to 4.4 | Platform text, mapped names, K's knowledge text and prompt tests, SF-011 | Done |
| 5.1, 5.2 | Preflight and catalog check, SF-012 | Done |
| 5.2a | Pin the runtime inputs, SF-013 | Done |
| 5.2b | Wire query history into the audit, SF-014 | Done |
| 5.3, 5.4 | Offline gate and live preflight | Done |
| 5.5, 5.6 | Pilot and report | Skipped, to run with Round 3 |

### Round 2: the semantic layer and arm S

| Step | What it covers | State |
|---|---|---|
| 6.0 | Check what the account supports | Partly done |
| 6.0a | Shared test fixtures, SF-031 | Done |
| 6.1 | Native knowledge files, SF-015 | Done |
| 6.2 | Table catalog from the live database, SF-016 | Done |
| 7.1 | Compile the layer, SF-017 | Done |
| 7.2 | Deploy the layer, SF-018 | Done |
| 8.1 to 8.4 | Arm S tools, value binding, arm, prompt, fence and route scoring, SF-019 | Done |
| 9.0 | Table fingerprints in the preflight, SF-024 | Done |
| 9.0a | Secure views in place of the policies, SF-034 | Done |
| 9.1 | Deploy and live preflight | Done |
| 9.2 | Run each tool pair live | Done |
| 9.3 | Check results against the golden answers | Never done |
| 9.4 | Freeze the native catalog and compare | Never done |

### Rounds 3 to 5

| Step | What it covers | State |
|---|---|---|
| 10.0 to 10.3 | Arm N on Snowflake, with a graph that holds mapping and no SQL | Never built |
| 11.1, 11.2 | First pilot with arms W, K, S and N | Never run |
| 12 to 14 | Retire the name map, federate the Fabric tables and check again | Never built |
| 15 | Give the Databricks graph the same design | Never built |
| 16 | Contract and docs for both platforms | Never built |

[The Round 3 summary](docs/archive/snowflake-round-three.md) covers steps 10 and 11.

## Open questions from the old plan

The new plans can drop or answer these.

- Which tools does arm N have on Snowflake? `contracts/tools.md` does not say.
- Should arm S get its own Snowflake user, so that Snowflake keeps other arms out of the layer?
- How should arm N on Snowflake and on Databricks share the Aura instances?
- Who can give the Entra consent that Fabric federation needs?
- What is the dollar cap for a Snowflake pilot?
- Should arm N ever read Snowflake through the views in `infra/snowflake/snowflake_vg_views.sql`?
