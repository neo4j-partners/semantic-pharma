---
id: SF-014
type: tool
size: m
title: Wire the Snowflake query history into the audit
allowed_paths:
  - src/pharma_eval/scoring/auditor.py
  - src/pharma_eval/scoring/audit_evidence.py
  - src/pharma_eval/scoring/audit_history.py
  - src/pharma_eval/scoring/cli.py
  - src/pharma_eval/agent/sql_backends.py
  - src/pharma_eval/agent/principals.py
  - tests/pharma_eval/test_audit_snowflake.py
  - tests/pharma_eval/test_audit_history_snowflake.py
  - tests/fixtures/snowflake/audit/
depends_on: [SF-006, SF-012]
---
# Wire the Snowflake query history into the audit

## Goal
Build step 5.2b of `snowflake.md`. SF-006 added `SnowflakeQueryHistory` in `audit_history.py`, but nothing calls it. The MVP pilot's audit must match each Snowflake statement to its role.
- **Identities:** `run_history` in `auditor.py` passes the transcript's `principal_id` and `principal` as identities. On a Snowflake run, pass the run's Snowflake role name instead: the `snowflake.role` that `eval/config/principals.yaml` gives the transcript's role. `SnowflakeQueryHistory` matches rows on the role name. A Databricks run does not change.
- **Platform:** `history_calls` in `audit_evidence.py` stamps every history statement with `Platform.DATABRICKS`. Stamp the run's platform instead, so a Snowflake run's history statements say `snowflake`.
- **Build the reader:** `cmd_audit` in `scoring/cli.py` reads history only from `--query-history-csv` today. On a Snowflake results directory, build `SnowflakeQueryHistory` on the Snowflake backend from SF-005 and the endpoint from `HarnessConfig.snowflake_endpoint`. Two users are involved. The reader connects and signs in as the auditor, from `load_snowflake_auditor`. The `user` whose history it reads is the shared service user that runs the benchmark, from the four roles' `SnowflakeCredentials.sign_in`. If the four roles give different users, refuse with a clear error. The CSV path stays as it is. `cmd_audit` knows a results directory is Snowflake from its records' `warehouse_source`, read through `report.one_warehouse` from SF-002, so a directory that mixes warehouses is refused. Do not add a new flag for it.
- **Auditor sign-in:** `SnowflakeQueryHistory` takes `auditor: Principal`, and callers borrow a benchmark `Role` to build one, because the auditor has none. Remove that borrowing, in `test_audit_history_snowflake.py` too. Give the auditor its own sign-in value that the Snowflake backend accepts, without a benchmark `Role`. If this needs any file outside `allowed_paths`, such as `src/pharma_eval/agent/fakes.py` for the `SqlBackend` protocol, or runs over about 60 lines, keep the borrowing and say why in `open_questions`. Do not stop for this: finish the rest of the task.
- **Row limit:** The history query asks the backend for 10,000 rows. `SnowflakeBackend.execute` already passes `max_rows` through to `fetch_limited`, and only the agent tools apply `ROW_LIMIT`. So change no backend code: add the test below to prove a history read gets its full 10,000 rows. Leave the `>=` check in `SnowflakeQueryHistory._window` as it is. A window that returns the row limit raises on purpose, per `snowflake.md` step 2.6.

## How to test
- New tests in `tests/pharma_eval/test_audit_snowflake.py`, with fixtures in `tests/fixtures/snowflake/audit/`.
- An end to end test audits a recorded Snowflake transcript against recorded query history, and shows each statement is matched to its role.
- A test uses the real Snowflake backend class with a fake driver connection, and shows a 10,000-row history request gets all 10,000 rows. A history read goes through `fetch_limited`, so the test calls `SnowflakeBackend.execute` with `max_rows=10000`, on a fake driver connection that returns 10,000 rows, and shows all of them arrive. A test that calls `fetch_limited` directly, or uses a fake backend, does not count.
- Run them and the existing `tests/pharma_eval/test_audit_history.py` and `tests/pharma_eval/test_audit_history_snowflake.py` tests by node id through `bash scripts/box_pytest.sh`.

## Done when
- Step 5.2b: The end to end test passes, with Snowflake role names as identities and `snowflake` as the history statements' platform.
- The 10,000-row test passes, and agent queries still stop at `ROW_LIMIT`.
- No caller borrows a benchmark `Role` for the auditor, or `open_questions` says why it stays.
- Every existing Databricks audit test still passes unchanged. `test_audit_history_snowflake.py` changes only to drop the borrowed `Role`, and its checks still hold.

## Rules
- Read `CLAUDE.md` and the named steps in `snowflake.md` before you start. The doc is the source of truth. If this file and the doc disagree, follow the doc and say so in `open_questions`.
- Write the failing test first, then the code.
- Run only the tests you touch, by node id: `bash scripts/box_pytest.sh -q tests/<file>.py::<test> < /dev/null`. Do not run whole slow files. CI runs the full suite on the PR.
- Before you finish, run `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` on the files you changed, each ending in `< /dev/null`.
- No live or network calls. Snowflake and Databricks are reached only through a fake backend or a recorded fixture.
- Add no dependency. Use typed values: frozen dataclasses inside the code, Pydantic where outside data comes in. A failed read raises; never return an empty "not found" value.
- Change only the files in `allowed_paths`. If another file must change, stop and say which and why in `open_questions`.
- No stalls: end every command with `< /dev/null`. Wrap anything that can run over a minute in `timeout`, for example `timeout 900 ... < /dev/null`; exit 124 means it timed out, so report it. Start shell scripts with `set -euo pipefail`. Never prompt: use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y` flags.
