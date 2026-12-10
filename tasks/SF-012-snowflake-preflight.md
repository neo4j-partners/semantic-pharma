---
id: SF-012
type: tool
size: m
title: Snowflake preflight and the live catalog check
allowed_paths:
  - src/pharma_eval/agent/snowflake_preflight.py
  - src/pharma_eval/agent/cli_check.py
  - tests/pharma_eval/test_snowflake_preflight.py
  - tests/fixtures/snowflake/preflight/
depends_on: [SF-003, SF-005, SF-007]
---
# Snowflake preflight and the live catalog check

## Goal
Build steps 5.1 and 5.2 of `snowflake.md`.
- Add a preflight command. It signs in as each role and checks `CURRENT_ROLE()`. It compares row counts with `data/manifest.json`, leaving out the VG views. It checks the mask and the row filter from step 0.3.
- Add a check that compares `eval/config/tables.snowflake.json` from SF-007 with the live `INFORMATION_SCHEMA.COLUMNS`.
- Build it against recorded fixtures only. The operator runs it live later, in step 5.4.

## How to test
- New tests in `tests/pharma_eval/test_snowflake_preflight.py`, with fixtures under `tests/fixtures/snowflake/preflight/`.
- Run each by node id through `bash scripts/box_pytest.sh`.

## Done when
- Step 5.1: A recorded fixture passes. A changed row count or a missing policy stops the preflight with exit 2.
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
