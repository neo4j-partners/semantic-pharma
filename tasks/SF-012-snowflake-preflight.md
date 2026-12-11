---
id: SF-012
type: tool
size: m
title: Snowflake preflight, the live catalog check and the run wiring
allowed_paths:
  - src/pharma_eval/agent/snowflake_preflight.py
  - src/pharma_eval/agent/cli_check.py
  - src/pharma_eval/agent/cli.py
  - src/pharma_eval/agent/cli_options.py
  - src/pharma_eval/agent/runner.py
  - src/pharma_eval/agent/manifest.py
  - src/pharma_eval/bench.py
  - tests/pharma_eval/test_snowflake_preflight.py
  - tests/pharma_eval/test_warehouse_stamp.py
  - tests/fixtures/snowflake/preflight/
depends_on: [SF-002, SF-003, SF-004, SF-005, SF-007, SF-008]
---
# Snowflake preflight, the live catalog check and the run wiring

## Goal
Build steps 5.1 and 5.2 of `snowflake.md`.
- Wire Snowflake into the run. No earlier task does this. In `cli.py`, `open_runner` opens one `snowflake_backend(endpoint)` per run from SF-005, with SF-004's `SnowflakeEndpoint`. Check SF-004's merged code for a function that builds the endpoint from the environment, and use it if there is one. Otherwise build it in `snowflake_preflight.py` with `require_env` for the three names from `endpoint_env(Service.SNOWFLAKE)`, and import it into `cli.py`. Do not change `config.py`. It opens one connection per role, as `DbApiBackend` does for Databricks. The run passes its `warehouse_source` explicitly to the prompt functions, which otherwise fall back to reading `WAREHOUSE_SOURCE` themselves. In `runner.py`, pass `self.warehouse_source` to `system_prompt` and `knowledge_snapshot`. In `manifest.py`, the check and the freeze pass their `warehouse_source` to `knowledge_text` and `knowledge_snapshot`. Change nothing else in those two files. It calls SF-008's `table_catalog_path(harness, warehouse_source)` in `cli.py`, so a Snowflake run's base tools read the Snowflake catalog. `run_needs` asks for the Snowflake names on a Snowflake run. A Snowflake run skips `require_env` for the Genie space id and passes `""` as `genie_space_id` to `check_manifest`, so its manifest is frozen with `""`. The freeze command is `cmd_manifest` in `bench.py`: on a Snowflake plan it skips `require_env` for the Genie space id and writes `""`. A Databricks freeze is unchanged. A Databricks run keeps today's check.
- Add the command `pharma-eval snowflake-preflight`, registered in `cli_options.py` and `cli.py`. Give it `--env-file` only if its sibling commands take it. It exits 2 through `run_main`. It signs in as each role and checks `CURRENT_ROLE()`. It also signs in as the auditor, with SF-004's `load_snowflake_auditor` and SF-005's `snowflake_connect`, and checks `CURRENT_ROLE()` is `PHARMA_AUDITOR`, so a missing auditor name or key fails before any paid run. It compares row counts with `data/manifest.json`, leaving out the VG views. It checks the mask and the row filter from step 0.3 by behaviour, with SELECT only, following the hand checks in step 0.6: every role sees the masked column masked, the roles the filter excludes see 0 rows in the filtered table, and the roles it allows see the full count. It does not read policy metadata, which no role is granted. An unmasked value or a hidden row that shows stops the preflight with exit 2.
- Add a check that compares `eval/config/tables.snowflake.json` from SF-007 with the live `INFORMATION_SCHEMA.COLUMNS`.
- Build it against recorded fixtures only. The operator runs it live later, in step 5.4.
- The task is about 260 lines.

## How to test
- New tests in `tests/pharma_eval/test_snowflake_preflight.py`, with fixtures under `tests/fixtures/snowflake/preflight/`.
- SF-002 left a stop-gap guard in `open_runner` that refuses a Snowflake run with "Snowflake runs are not wired until SF-012". Remove the guard and its test in `tests/pharma_eval/test_warehouse_stamp.py`, and change nothing else in that file. The Snowflake wiring tests replace it.
- Run each by node id through `bash scripts/box_pytest.sh`.

## Done when
- Step 5.1: A recorded fixture passes. A changed row count or a missing policy stops the preflight with exit 2. A Snowflake run with a fake connection opens one connection per role, each with its own role, uses the Snowflake catalog, and stops before any paid call when a Snowflake name is unset.
- A test shows `open_runner` passes `table_catalog_path`'s result to the base tools on a Snowflake run.
- With `WAREHOUSE_SOURCE` unset, tests show a Snowflake run's prompt and knowledge snapshot, and a Snowflake manifest's knowledge snapshot, are the Snowflake ones.
- A Snowflake run needs no Genie space id, and a Snowflake freeze writes `""`. A Databricks run and freeze still need it.
- A missing auditor name or key stops the preflight with exit 2.
- Step 5.2: A missing table, a missing column or a changed type stops the preflight and names it.

## Rules
- Read `CLAUDE.md` and the named steps in `snowflake.md` before you start. The doc is the source of truth. If this file and the doc disagree, follow the doc and say so in `open_questions`.
- Write the failing test first, then the code.
- Run only the tests you touch, by node id: `bash scripts/box_pytest.sh -q tests/<file>.py::<test> < /dev/null`. Do not run whole slow files. CI runs the full suite on the PR.
- Before you finish, run `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` on the files you changed, each ending in `< /dev/null`.
- No live or network calls. Snowflake and Databricks are reached only through a fake backend or a recorded fixture.
- Add no dependency. Use typed values: frozen dataclasses inside the code, Pydantic where outside data comes in. A failed read raises; never return an empty "not found" value.
- Change only the files in `allowed_paths`. If another file must change, stop and say which and why in `open_questions`.
- No stalls: end every command with `< /dev/null`. Wrap anything that can run over a minute in `timeout`, for example `timeout 900 ... < /dev/null`; exit 124 means it timed out, so report it. Start shell scripts with `set -euo pipefail`. Never prompt: use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y` flags.
