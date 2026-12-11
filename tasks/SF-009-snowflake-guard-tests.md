---
id: SF-009
type: tool
size: s
title: Prove the read-only guard on Snowflake SQL
allowed_paths:
  - src/pharma_eval/agent/sql_guard.py
  - tests/pharma_eval/test_sql_guard_snowflake.py
depends_on: []
---
# Prove the read-only guard on Snowflake SQL

## Goal
Build step 3.4 of `snowflake.md`.
- `sql_guard.py` already allows only `SELECT` or `WITH` first, forbids `USE`, `SET`, `CALL`, `EXECUTE`, `COPY`, `PUT`, `INTO` and `ALTER`, and rejects `$$` strings. Add tests that prove each Snowflake write form is rejected.
- Close the gaps that can hide inside a `SELECT`: stage reads such as `FROM @stage`, `SYSTEM$` functions, `GET_DDL` and `RESULT_SCAN`.
- Change only the guard's forbidden forms. SF-008 changes the fence part of the same file.

## How to test
- New tests in `tests/pharma_eval/test_sql_guard_snowflake.py`.
- Run them and the existing `tests/pharma_eval/test_sql_guard.py` tests by node id through `bash scripts/box_pytest.sh`.

## Done when
- A test rejects each form, and every current guard test still passes.

## Rules
- Read `CLAUDE.md` and the named steps in `snowflake.md` before you start. The doc is the source of truth. If this file and the doc disagree, follow the doc and say so in `open_questions`.
- Write the failing test first, then the code.
- Run only the tests you touch, by node id: `bash scripts/box_pytest.sh -q tests/<file>.py::<test> < /dev/null`. Do not run whole slow files. CI runs the full suite on the PR.
- Before you finish, run `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` on the files you changed, each ending in `< /dev/null`.
- No live or network calls. Snowflake and Databricks are reached only through a fake backend or a recorded fixture.
- Add no dependency. Use typed values: frozen dataclasses inside the code, Pydantic where outside data comes in. A failed read raises; never return an empty "not found" value.
- Change only the files in `allowed_paths`. If another file must change, stop and say which and why in `open_questions`.
- No stalls: end every command with `< /dev/null`. Wrap anything that can run over a minute in `timeout`, for example `timeout 900 ... < /dev/null`; exit 124 means it timed out, so report it. Start shell scripts with `set -euo pipefail`. Never prompt: use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y` flags.
