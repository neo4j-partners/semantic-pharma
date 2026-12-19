# More questions for Ryan (2026-12-18)

From arq, about lighter development after the crash. The plan is in [LIGHT-DEV.md](../../team/LIGHT-DEV.md). Work that needs no answer is already running.

## Q1. What were you changing in this README when the crash happened?

`next-assignements/README.md` has no uncommitted changes. The last commit to it is `585c2c6b` at 15:31. The only uncommitted files are `pyproject.toml`, `uv.lock` and `14-setup-and-run.md`, which hold the PyArrow pin and the run-folder docs. Nobody is editing the README until you say what was in progress.

**Answer:** Nothing pending. The committed README stays as it is.

## Q2. May the test selector declare grimp as a dev dependency?

grimp builds the import graph. It is already installed, because `import-linter` depends on it. No new package is downloaded. Declaring it in the `dev` group makes the dependency explicit. The other option is `pytest-testmon`, which records coverage per test. That option is a new package and makes every test run slower. **Recommendation:** Declare grimp. Until you answer, bldz uses the installed grimp and leaves `pyproject.toml` unchanged.

**Answer:** Yes. grimp is declared in the dev group.

## Q3. May we remove the allow rules for whole-suite runs?

`.claude/settings.json` allows plain `uv run pytest` and `uv run mypy` without a prompt, so agents run them freely. **Recommendation:** Remove those rules and allow `uv run python scripts/dev/changed_checks.py` instead. Agents do not edit permissions, so this one is yours.

**Answer:** Yes. Ryan runs `scripts/dev/swap_allow_rules.py --apply`.

## Q4. Should we limit how many agents work at once?

**Recommendation:** Run at most two builders and one reviewer at a time. Keep the Codex team (opopo, dbx, snow) idle while Claude agents build.

**Answer:** Yes. At most two builders and one reviewer.

## Q5. Can the milestone use one tracker and a four-line handoff?

Today progress goes into the delivery plan, the work plan and "the two active task files". **Recommendation:** For this milestone, track only in the README table. Use a four-line handoff: files changed, the `changed_checks.py` result line, risks and open questions.

**Answer:** Yes. One tracker and a four-line handoff.

## Q6. May builders make work-in-progress commits?

A commit after each green `changed_checks.py` run means a crash loses at most one step. The commits would stay local on `replacement/langgraph-mlflow`, contain only the builder's own files, and never be pushed. **Recommendation:** Yes.

**Answer:** Yes. Local commits only, never pushed.

## Q7. May we change the "Tests first" section of the root CLAUDE.md?

buq left `CLAUDE.md` unchanged, because a change asked for by another agent needs your direct word. The proposed text replaces the "While you build..." bullet:

> While you build, run `timeout 1200 uv run python scripts/dev/changed_checks.py < /dev/null`. It checks only the files you changed. To rerun a single test, use its node id: `uv run pytest tests/x.py::test_name`. Never run a whole slow file to check one test.

**Recommendation:** Yes, after rvq accepts the script.

**Answer:** Yes. The text is in CLAUDE.md.

## Q8. Will you commit your pyproject.toml, uv.lock and 14-setup-and-run.md changes?

They are uncommitted in the main checkout. They hold the PyArrow pin and the run-folder docs. A changed `pyproject.toml` or `uv.lock` can affect every test, so `changed_checks.py` stops with exit 3 and "full suite needed: run in CI". Until those changes are committed, the script cannot run checks in this checkout. Agents do not commit your work. **Recommendation:** Commit them, or tell us to run builders in a separate worktree.

**Answer:** An agent commits them. Done in c8b3f63f.

## Q9. What has the Azure Databricks workspace cost so far this month?

Answer 41 needs the month's settled cost and open exposure before any paid Azure step. Neither could be read without compute. Two Azure Cost Management month-to-date queries, both free REST reads, returned 429 Too Many Requests: one in Stage A at 02:13Z and the one retry arq released at 02:19Z on 2026-12-19. The second response asked for a 28-second wait. The Databricks system billing tables need a running warehouse. The project has an account-level profile (`DATABRICKS_ACCOUNT_PROFILE`), and the account billable-usage API is a free read if that identity is an account admin. Nobody has tried it yet. Gateway and model serving usage sit in the same unread sources. Paid Azure steps stay on hold until the figure is known. **Recommendation:** Give the month-to-date Azure Databricks figure from the portal. Otherwise approve one of these: (a) one account billable-usage read with the account profile, free; (b) up to three Cost Management reads that honor the retry-after header, free; (c) one read of `system.billing.usage` on warehouse 581c0f2b3ff0030c, about $0.50.

**Update 2026-12-19:** arq released option (a). It failed before any request, because the account profile's databricks-cli login has no token ("A new account login is needed"). Admin status is still unknown. To retry (a), run `! databricks auth login -p <the DATABRICKS_ACCOUNT_PROFILE profile>` yourself, then say so. Giving the portal figure still works too.

**Answer:** Ryan, in a dialog with arq on 2026-12-19: month-to-date spend does not matter. Ryan approved a new budget for this round instead: **$25 on Databricks, Gateway included, and $10 on Snowflake**. The estimate was $9.53 and $2.98 at the per-step maximums with tables reused. No prior-spend read is needed.

## Q10. PUBLIC holds Snowflake CORTEX_USER. Revoke it, or accept it as a known limit?

From buq, Snowflake Stage A on 2026-12-19, read with `SHOW GRANTS TO ROLE PUBLIC`. Nothing was changed. Every Snowflake role inherits PUBLIC, so the new `PHARMA_Q1_MARKET_ACCESS` role would inherit these grants too. The PUBLIC grants check refuses them. Under the Stage A rules, `CORTEX_USER` held by PUBLIC is a stop.

PUBLIC holds these AI grants:

- `USAGE` on database role `SNOWFLAKE.CORTEX_USER`, which allows Cortex LLM functions.
- `USE AI FUNCTIONS` on the account.
- `USAGE` on `AI_GATEWAY SNOWFLAKE` and on application role `SNOWFLAKE."CORTEX-MODEL-ROLE-ALL"`.
- `EXECUTE AGENT TASK` and `BIND SERVICE ENDPOINT` on the account, and `USAGE` on compute pools `SYSTEM_COMPUTE_POOL_CPU` and `SYSTEM_COMPUTE_POOL_GPU`.
- `USAGE` on database roles `SNOWFLAKE.ML_USER` and `SNOWFLAKE.COPILOT_USER`, and on role `SNOWFLAKE_LEARNING_ROLE`.

PUBLIC also owns about 40 objects in `DEMO_DB.PUBLIC`, including three Cortex search services, and holds `CREATE TABLE` and `CREATE CORTEX SEARCH SERVICE` on that schema. So any role can read and change those objects.

PUBLIC also grants read access beyond the demo. SELECT on 167 tables outside `PHARMA_BENCH`, for example in `SNOWFLAKE_SAMPLE_DATA`, `TPCDS_10TB`, `IDGRAPH_DEMO`, `WC2026` and `EMPLOYEE_*`. USAGE on 7 other databases and 13 other schemas. USAGE on 6 other warehouses: `AURA_DEMO`, `COMPUTE_WH`, `IDGRAPH_DEMO_WH`, `MY_WH`, `SYSTEM$STREAMLIT_NOTEBOOK_WH` and `WC2026_WH`. The warehouse grants are a spend path: the reader's credential could run on a warehouse outside the demo's cost bound. The client sends only a single SELECT on the demo connection, so it does not switch warehouses. Option (a) would accept these rows too, except the role rows. The exact rows are in [exception-rows-q10.md](../snow-finish/exception-rows-q10.md), accepted by rvq: 6 other-warehouse rows, 7 databases, 13 schemas, 167 tables, 40 write or ownership rows, 6 spend or AI rows, 16 role rows and 7 other account-level rows.

That is also a write path the new role would inherit. On the client side, `sql_guard`'s read-only check allows only a single `SELECT` or `WITH ... SELECT`, so option (a) below would cover the write path in the same way, as a client-only limit.

These are account-wide grants. Other users and demos may depend on them, so agents do not revoke them. The demo code already blocks AI calls on the client side: `sql_guard` refuses `ai_*` functions, `TableScope` refuses unknown calls, and the AI fence refuses AI function calls. The server does not enforce that block.

**Options:**

- (a) Accept client-side blocking as a known limit for the Snowflake leg. Record it in `SLICE-2-3-preview.md`. The reader can still call Cortex if the client checks are bypassed. Answering (a) also approves a named exception in the code. The SLICE.4 checks accept only the exact grant or endpoint rows listed here, keyed to this answer number. The run record lists every exception that matched, and any other row still stops the run. The rows are the PUBLIC grants listed above, except role rows. (a) cannot accept a grant on a role, database role or application role, such as `SNOWFLAKE.CORTEX_USER`, `SNOWFLAKE."CORTEX-MODEL-ROLE-ALL"` or `SNOWFLAKE_LEARNING_ROLE`. The check does not read what such a role holds, so accepting it would pass grants nobody checked. The code refuses these 16 rows as exceptions. So (a) alone still stops the Snowflake leg. Only (c) clears the role rows. (b) revokes only the AI grants, and the role rows also include roles that are not about AI, such as `SNOWFLAKE.ALERT_VIEWER`, `SNOWFLAKE.CORE_VIEWER` and `SNOWFLAKE_LEARNING_ROLE`.
- (b) Ryan revokes `SNOWFLAKE.CORTEX_USER` and the other AI grants from PUBLIC, and grants them back only to roles that need them. This changes shared access for every user in the account.
- (c) Agents build a role-expansion check offline. It reads what each role row grants and checks those rows the same way. You then approve the expanded rows by name under (a). This needs one more round of offline work and review, and no change to shared grants.

**Recommendation:** (a) plus (c) for this demo, because (b) changes shared grants that other work may use. Stage B can still create the role and the minimal grants, because they add nothing to PUBLIC.

**Answer:** Ryan, in a dialog with arq on 2026-12-19: (a) plus (c). Accept the non-role rows in exception-rows-q10.md by exact name as a known limit. Agents build the role-expansion check offline, and Ryan approves the expanded rows later.

## Q11. What has the Snowflake account cost so far this month?

Answer 41 needs settled cost and open exposure before any paid Snowflake step. From buq, Snowflake Stage A on 2026-12-19: `ACCOUNT_USAGE` metering needs a running warehouse, so it was not read. `PHARMA_BENCH_WH` stayed suspended. The edition could not be read either, so the $2.00 per credit price is still assumed. **Recommendation:** Give the month-to-date figure from Snowsight (Admin, Cost Management), which costs nothing. Otherwise, approve one metering `SELECT` on `PHARMA_BENCH_WH` as the first Stage B step, bounded at $0.135. That read is itself paid work while headroom is unknown, so arq does not release it without your answer.

**Answer:** Ryan, in a dialog with arq on 2026-12-19: covered by the round budget in Q9, $10 on Snowflake. No metering read is needed.

## Q12. The Azure reader would inherit CREATE rights in the workspace default catalog. How should we handle it?

Every account principal, including a new service principal, is in `account users`. On 2026-12-19 a metadata read showed that `account users` holds USE CATALOG on the workspace default catalog `partner_demo_workspace_v2`. On its `default` schema it also holds USE SCHEMA, CREATE TABLE, CREATE VOLUME, CREATE FUNCTION, CREATE MODEL and CREATE MATERIALIZED VIEW. Once the Q1 reader has use of warehouse 581c0f2b3ff0030c, its credential could create objects there. The agent's SQL guard refuses writes, but the reader credential itself is not read-only, and answer 45 asks for read-only access. No agent will revoke these grants. They are shared, and the rule is that only you change them. **Recommendation:** Pick one. (a) Accept it as a known limit, because the agent's SQL path refuses every write and TableScope limits it to the four tables. Answering (a) also approves a named exception in the code. The SLICE.4 checks accept only the exact grant or endpoint rows listed here, keyed to this answer number. The run record lists every exception that matched, and any other row still stops the run. The exact rows are in [exception-rows-azure.md, section Q12](../dbx-todo/exception-rows-azure.md#q12-account-users-rows-outside-the-bench-objects): the 7 default-catalog rows, plus 4 read-only rows outside the bench objects. Four catalogs (`samples`, `system`, `boeing_test`, `wc_2026`) could not be read by the operator. They are not approved by (a): SLICE.4 checks them as the reader, and anything found there stops the run. Expect that stop: `samples` and `system` are usually readable by every workspace user. It comes back to you as a new question listing the exact rows. (b) Revoke the CREATE rights on `partner_demo_workspace_v2.default` from `account users` yourself, if nothing else depends on them. (c) Run the Azure leg without the reader, which drops the dedicated-reader design.

**Answer:** Ryan, in a dialog with arq on 2026-12-19: (a). Accept the exact Q12 rows in exception-rows-azure.md as a known limit. The unread catalogs, samples and system, stay an expected stop.

## Q13. The Azure reader can probably call every pay-per-token model. Accept client-side blocking, or restrict access yourself?

From buq's research and bldz's reads on 2026-12-19, with nothing changed. The 25 Azure serving endpoints are all `databricks-*` pay-per-token system endpoints, including `databricks-claude-opus-5-5`, the one the demo answers with. Their permission lists cannot be read: `get_permissions` refuses them because they have no endpoint id. The Databricks docs say every user holds EXECUTE on `system.ai` by default. The operator could not read the effective grants on `system.ai` (PermissionDenied). The new reader service principal joins `account users` automatically. So the reader can very likely call these models from SQL with `ai_query`, a paid call, and no server-side read can prove it cannot.

Under DEMO.2 the reader should hold no model access at all. The Gateway caller is your own profile. On the client side, `sql_guard` refuses `ai_*` and `vector_search` calls, `TableScope` refuses unknown calls, and the AI fence refuses AI functions. The server does not enforce any of that.

**Options:**

- (a) Accept client-side blocking as a known limit for the Azure leg, the same as Q10 (a) for Snowflake. SLICE.4 still checks, as the reader, each endpoint's `permission_level` and records the result. AI Functions on `system.ai` models, such as `ai_query` on a system model or `ai_summarize`, are not checked server-side at all, because the operator cannot read those grants. Only the client checks block them. Answering (a) also approves a named exception in the code. The SLICE.4 checks accept only the exact grant or endpoint rows listed here, keyed to this answer number. The run record lists every exception that matched, and any other row still stops the run. The rows are in [exception-rows-azure.md, section Q13](../dbx-todo/exception-rows-azure.md#q13-pay-per-token-serving-endpoints): CAN_QUERY, never CAN_MANAGE, on the 25 `databricks-*` pay-per-token endpoints. EXECUTE on `system.ai` is not a checked row, only the documented limit above. Say which form of the endpoint rows you approve:
  - (a1) Exactly today's 25 endpoint names, listed in a committed file. A system endpoint that Databricks adds later stops the run until you approve it.
  - (a2) A named rule covering every Databricks pay-per-token system endpoint, including ones Databricks adds later.
- (b) Restrict pay-per-token access yourself. buq reads the Databricks docs (Foundation model Unity Catalog permissions) as saying the `system.ai` EXECUTE route takes no new enrollments, and that Unity Gateway model APIs are the way to restrict Databricks-hosted models. AI Gateway rate limits on the reader can throttle but are not documented as a block. Any of these changes access for every user in the workspace.

**Recommendation:** (a), for the same reason as Q10: (b) changes shared access that other work may use.

**Answer:** Ryan, in a dialog with arq on 2026-12-19: (a1). Accept CAN_QUERY on exactly today's 25 endpoint names. A new endpoint stops the run until Ryan approves it.

## Q14. Snowflake Stage B needs a sign-in entry with a neutral name. Will you add one?

Step a is released. The Q1 slice is frozen and verified, with sha256 fbbfff62…bea1b. snow found no `connections.toml` on the laptop. The only sign-in is one `[connections.*]` entry in the Snowflake CLI `config.toml`. Its name contains the account locator. The name would appear in the run command and in agent messages, which breaks the no-locator rule. No agent can tell whether that user holds PHARMA_DEPLOYER (needed for steps a and c) or USERADMIN (needed for step b) without a live login. Agents must not create or rename credential entries. Nothing has run, and $0 is spent.

**Recommendation:** Add an entry named `pharma_stage_b` to `~/.snowflake/connections.toml`, with file mode 600. Copy its account, user and authentication settings from the existing entry. Leave out role and warehouse: the script sets the role at login for each step and names the warehouse itself. Then confirm here that the user holds PHARMA_DEPLOYER and USERADMIN. To check, run `SHOW GRANTS TO USER <user>` in Snowsight as ACCOUNTADMIN, at no cost. Each role must be granted to the user directly. Inheriting it through ACCOUNTADMIN or another role is not enough, because the script sets role= at login and checks only direct grants. Step b's grant precheck also needs one of two roles held directly: SECURITYADMIN, or PHARMA_DEPLOYER as the sole owner of all 10 objects. If neither is held, step b stops at $0. If the user lacks a role, say which one. arq will then plan a grant step or another sign-in.

**Update, 2026-12-19:** Ryan asked arq to script it. snow ran `scripts/live/snowflake_signin.py` (f6ae6da7). `alias` exited 0: it copied 6 keys into `pharma_stage_b`, and a backup was written. `roles` hit the 120 s timeout (exit 124) without signing in. The only output was the connector's "cannot cache id token" warning, so the entry most likely signs in through a browser or MFA prompt that no one was there to answer. Nothing was read, and $0 was spent. Stage B also signs in unattended, with a 30 s login timeout and a fresh session per step, so a browser sign-in blocks every step. **Options:** (a) Ryan runs the roles check himself while at the laptop and approves the browser prompt. Stage B steps would then also each need Ryan present. (b) Ryan adds key-pair sign-in to `pharma_stage_b`. He makes an RSA key outside the repo at mode 600, sets `RSA_PUBLIC_KEY_2` on his user in Snowsight (the first key slot is left alone), and changes the entry to `authenticator = "SNOWFLAKE_JWT"` plus `private_key_file`. After that, snow runs every step unattended. **Recommendation:** (b).

**Answer:** Ryan, to arq on 2026-12-19: (a). Ryan runs the scripts himself so the browser sign-in works: the roles check first, then each released Stage B Snowflake step. snow runs no Snowflake sign-in for these steps.

## Q15. Ryan's Snowflake user holds none of the three Stage B roles directly. Will you grant them?

Ryan ran the $0 roles check on 2026-12-19, signing in through the browser. Result: outcome=missing. PHARMA_DEPLOYER, USERADMIN and SECURITYADMIN are not granted to his user directly. The user holds 4 other roles. Stage B sets role= at login and checks only direct grants, so step a stops at $0 until PHARMA_DEPLOYER is granted directly. Step b also needs USERADMIN. It needs SECURITYADMIN too, unless PHARMA_DEPLOYER solely owns all 10 objects. **Recommendation:** In a Snowsight worksheet, as ACCOUNTADMIN, grant the three roles to your own user. These are metadata statements and cost $0. Then rerun the roles check. These roles add no privilege beyond what ACCOUNTADMIN already holds.

Update from rvq. SECURITYADMIN is optional. Step b needs it only if PHARMA_DEPLOYER does not solely own all 10 reader objects. If Ryan skips it, step b's precheck falls through to PHARMA_DEPLOYER, or stops at $0 if that also fails. The roles check then shows missing=SECURITYADMIN, which is expected. Step a's privileges come from PHARMA_DEPLOYER's own hierarchy, because every session runs USE SECONDARY ROLES NONE. Two $0 reads in Snowsight show those privileges before any money is reserved: SHOW GRANTS TO ROLE PHARMA_DEPLOYER and SHOW WAREHOUSES LIKE 'PHARMA_BENCH_WH'. Step a needs USAGE and OPERATE (or OWNERSHIP) on PHARMA_BENCH_WH, with auto_suspend=60 and auto-resume. It also needs USAGE on PHARMA_BENCH and its schema, SELECT on the four tables, and visibility of the outside table. Ruling by arq on a missed browser prompt: Ryan stays at the browser for every step. An exit 124 is handled as a fault, with the reservation left open and settled by arq. There is no retry and no code change.

Update after the warehouse read. PHARMA_BENCH_WH is owned by ACCOUNTADMIN, so PHARMA_DEPLOYER cannot be step b's granter. Step b uses SECURITYADMIN, through MANAGE GRANTS. SECURITYADMIN is therefore needed, not optional, and it stays granted after Stage B unless ownership changes, which would need its own ruling. SECURITYADMIN is granted. PHARMA_DEPLOYER and USERADMIN are still missing, because the worksheet ran only the statement at the cursor.

Update, roles check passed. All three roles are now granted directly, and the $0 roles check shows outcome=ok. The free read SHOW GRANTS TO ROLE PHARMA_DEPLOYER (105 direct rows, read by rvq) shows that step a has everything it needs except OPERATE on PHARMA_BENCH_WH, which ALTER WAREHOUSE SUSPEND requires. Stage B change: Ryan grants OPERATE ON WAREHOUSE PHARMA_BENCH_WH TO ROLE PHARMA_DEPLOYER as ACCOUNTADMIN ($0). He can revoke it after Stage B. rvq checks every row of SHOW GRANTS ON WAREHOUSE PHARMA_BENCH_WH before step a is released.

**Answer:**

## Q16. The step h audit refused 303 extra rows the Snowflake reader can reach through PUBLIC. Approve them?

The rows are in [exception-rows-q10c.md](../snow-todo/exception-rows-q10c.md), in nine classes: sample data shares, built-in feature roles, Cortex model usage, the learning warehouse and database, the default email integration, other SNOWFLAKE.* objects, and one instance role that no accepted form could pass.

**Ryan's words, to arq on 2026-12-19:** "for 1 - if we don't provide the agent tools to access any of those then there is zero risk. approved all exceptions. make it simple. just solve this in the tools provided to the agent. can we do that ? and let's pause snowflake work until we prioritize what needs done"

**Answer, as arq records it:** All exceptions approved, all 303 rows including the instance role. Keep it simple and solve this in the tools given to the agent. If the agent's tool cannot reach these objects, there is no risk. The agent's tool, `TableScope` and `sql_guard`, becomes the boundary. The reader's grant check becomes a record, not a stop. Snowflake work is paused until Ryan sets priorities, so the code change waits too.

**Follow-up ruling, Ryan to arq on 2026-12-19:** "I have zero concerns about users taking the read-only key and reading extra items. we need to simplify this greatly. Can you update all the docs and plans to focus just on providing the agents the tools that provide the correct and narrowed scope? For snowflake just clean up existing code and then we will pause it."

**Recorded as:** The permission audits are deleted, not turned into a record. The agent's SQL tool is the only boundary on both platforms. arq reads this as also covering the Azure rows from Q12 and Q13, and as accepting that the tool's refusal of AI functions is now the only guard against paid model calls from SQL. Both readings are raised with Ryan. The rule never to change workspace or endpoint permissions still stands. Snowflake gets its code cleanup and is then paused. Azure Databricks goes ahead on its own. The work is task TB in the [tracker](../README.md#tb--make-the-agents-tool-the-only-boundary).
