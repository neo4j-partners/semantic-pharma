---
id: SF-006
type: tool
size: m
title: Snowflake query history reader for the auditor
allowed_paths:
  - src/pharma_eval/scoring/audit_history.py
  - tests/pharma_eval/test_audit_history_snowflake.py
  - tests/fixtures/snowflake/history/
depends_on: [SF-004]
---
# Snowflake query history reader for the auditor

## Goal
Build step 2.6 of `snowflake.md`.
- Add a Snowflake `QueryHistorySource` next to `DatabricksQueryHistory` in `src/pharma_eval/scoring/audit_history.py`. It signs in as the auditor principal from SF-004.
- It reads `INFORMATION_SCHEMA.QUERY_HISTORY_BY_USER`. That covers only the last 7 days, returns at most 10,000 rows per call and has no statement id to page on, so the reader pages by time window. The function returns only 100 rows unless the query passes `RESULT_LIMIT => 10000`, so always pass it, and test the generated SQL for it.
- One shared service user holds all four roles, so match each statement to its benchmark role on `ROLE_NAME`. The reader takes the shared user's name in its constructor and reads that user's history. The `identities` passed to `statements()` are role names, and the reader keeps only statements whose `ROLE_NAME` is one of them.
- Add a field `role: str = ""` to `HistoryStatement`. The default keeps `StaticQueryHistory` and the CSV loader working.
- The fixture is a recorded result set you write by hand in the shape the function returns. Put it under `tests/fixtures/snowflake/history/`. Do not connect to anything.

## How to test
- New tests in `tests/pharma_eval/test_audit_history_snowflake.py`.
- Run each by node id through `bash scripts/box_pytest.sh`.

## Done when
- A recorded fixture shows each statement matched to its role on `ROLE_NAME`, with all four roles under one shared user.
- A time window that returns the 10,000-row limit raises an error, so the audit cannot undercount.

## Rules
- Read `CLAUDE.md` and the named steps in `snowflake.md` before you start. The doc is the source of truth. If this file and the doc disagree, follow the doc and say so in `open_questions`.
- Write the failing test first, then the code.
- Run only the tests you touch, by node id: `bash scripts/box_pytest.sh -q tests/<file>.py::<test> < /dev/null`. Do not run whole slow files. CI runs the full suite on the PR.
- Before you finish, run `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` on the files you changed, each ending in `< /dev/null`.
- No live or network calls. Snowflake and Databricks are reached only through a fake backend or a recorded fixture.
- Add no dependency. Use typed values: frozen dataclasses inside the code, Pydantic where outside data comes in. A failed read raises; never return an empty "not found" value.
- Change only the files in `allowed_paths`. If another file must change, stop and say which and why in `open_questions`.
- No stalls: end every command with `< /dev/null`. Wrap anything that can run over a minute in `timeout`, for example `timeout 900 ... < /dev/null`; exit 124 means it timed out, so report it. Start shell scripts with `set -euo pipefail`. Never prompt: use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y` flags.
