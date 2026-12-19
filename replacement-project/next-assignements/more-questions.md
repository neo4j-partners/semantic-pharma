# More questions for Ryan (2026-12-18)

From arq, about lighter development after the crash. The plan is in [LIGHT-DEV.md](../team/LIGHT-DEV.md). Work that needs no answer is already running.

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

Answer 41 needs the month's settled cost and open exposure before any paid Azure step. Stage A could not read it without compute. The one Azure Cost Management query, a free REST read, returned 429 Too Many Requests, and Stage A allows no retry. The Databricks system billing tables need a running warehouse. The account billable-usage API needs an account-level profile, which this project does not have. Gateway and model serving usage sit in the same unread sources. **Recommendation:** Let bldz repeat the free Cost Management read once in Stage B, before any compute. If it fails again, give the month-to-date Azure Databricks figure from the portal, or approve one read of `system.billing.usage` on warehouse 581c0f2b3ff0030c, about $0.50.

**Answer:**

## Q10. PUBLIC holds Snowflake CORTEX_USER. Revoke it, or accept it as a known limit?

From buq, Snowflake Stage A on 2026-12-19, read with `SHOW GRANTS TO ROLE PUBLIC`. Nothing was changed. Every Snowflake role inherits PUBLIC, so the new `PHARMA_Q1_MARKET_ACCESS` role would inherit these grants too. The PUBLIC grants check refuses them. Under the Stage A rules, `CORTEX_USER` held by PUBLIC is a stop.

PUBLIC holds these AI grants:

- `USAGE` on database role `SNOWFLAKE.CORTEX_USER`, which allows Cortex LLM functions.
- `USE AI FUNCTIONS` on the account.
- `USAGE` on `AI_GATEWAY SNOWFLAKE` and on application role `SNOWFLAKE."CORTEX-MODEL-ROLE-ALL"`.
- `EXECUTE AGENT TASK` and `BIND SERVICE ENDPOINT` on the account, and `USAGE` on compute pools `SYSTEM_COMPUTE_POOL_CPU` and `SYSTEM_COMPUTE_POOL_GPU`.
- `USAGE` on database roles `SNOWFLAKE.ML_USER` and `SNOWFLAKE.COPILOT_USER`, and on role `SNOWFLAKE_LEARNING_ROLE`.

PUBLIC also owns about 40 objects in `DEMO_DB.PUBLIC`, including three Cortex search services, and holds `CREATE TABLE` and `CREATE CORTEX SEARCH SERVICE` on that schema. So any role can read and change those objects.

That is also a write path the new role would inherit. On the client side, `sql_guard`'s read-only check allows only a single `SELECT` or `WITH ... SELECT`, so option (a) below would cover the write path in the same way, as a client-only limit.

These are account-wide grants. Other users and demos may depend on them, so agents do not revoke them. The demo code already blocks AI calls on the client side: `sql_guard` refuses `ai_*` functions, `TableScope` refuses unknown calls, and the AI fence refuses AI function calls. The server does not enforce that block.

**Options:**

- (a) Accept client-side blocking as a known limit for the Snowflake leg. Record it in `SLICE-2-3-preview.md`. The reader can still call Cortex if the client checks are bypassed.
- (b) Ryan revokes `SNOWFLAKE.CORTEX_USER` and the other AI grants from PUBLIC, and grants them back only to roles that need them. This changes shared access for every user in the account.

**Recommendation:** (a) for this demo, because (b) changes shared grants that other work may use. Stage B can still create the role and the minimal grants, because they add nothing to PUBLIC.

**Answer:**

## Q11. What has the Snowflake account cost so far this month?

Answer 41 needs settled cost and open exposure before any paid Snowflake step. From buq, Snowflake Stage A on 2026-12-19: `ACCOUNT_USAGE` metering needs a running warehouse, so it was not read. `PHARMA_BENCH_WH` stayed suspended. The edition could not be read either, so the $2.00 per credit price is still assumed. **Recommendation:** Give the month-to-date figure from Snowsight (Admin, Cost Management), which costs nothing. Otherwise, approve one metering `SELECT` on `PHARMA_BENCH_WH` as the first Stage B step, bounded at $0.135. That read is itself paid work while headroom is unknown, so arq does not release it without your answer.

**Answer:**
