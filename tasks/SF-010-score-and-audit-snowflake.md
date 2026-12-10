---
id: SF-010
type: tool
size: m
title: Score and audit Snowflake SQL
allowed_paths:
  - src/pharma_eval/scoring/route.py
  - src/pharma_eval/scoring/compare.py
  - src/pharma_eval/scoring/auditor.py
  - src/pharma_eval/scoring/audit_evidence.py
  - tests/pharma_eval/test_route_snowflake.py
  - tests/pharma_eval/test_auditor_snowflake.py
depends_on: [SF-007]
---
# Score and audit Snowflake SQL

## Goal
Build step 3.6 of `snowflake.md`.
- Map Snowflake names back through the SF-007 name map before route scoring and auditing.
- Add the `snowflake` dialect to `DIALECTS` in `compare.py`.
- Snowflake runs report crossing as not applicable. Keep `SNOWFLAKE` out of `CATALOGS`.
- `auditor.py` treats a statement as Databricks when its platform is `databricks` or empty. Make a `snowflake` statement go through the same checks after the names are mapped back.
- Scoring for Databricks runs must not change.

## How to test
- New tests in `tests/pharma_eval/test_route_snowflake.py` and `tests/pharma_eval/test_auditor_snowflake.py`.
- Also run the existing `tests/pharma_eval/test_route.py`, `test_compare.py` and `test_auditor.py` tests you touch, by node id.

## Done when
- A recorded Snowflake run scores the same route recall and audit result as the same statements in Databricks names.
- Snowflake-only SQL that reads a fenced table fails the audit.

## Rules
- Read `CLAUDE.md` and the named steps in `snowflake.md` before you start. The doc is the source of truth. If this file and the doc disagree, follow the doc and say so in `open_questions`.
- Write the failing test first, then the code.
- Run only the tests you touch, by node id: `bash scripts/box_pytest.sh -q tests/<file>.py::<test> < /dev/null`. Do not run whole slow files. CI runs the full suite on the PR.
- Before you finish, run `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` on the files you changed, each ending in `< /dev/null`.
- No live or network calls. Snowflake and Databricks are reached only through a fake backend or a recorded fixture.
- Add no dependency. Use typed values: frozen dataclasses inside the code, Pydantic where outside data comes in. A failed read raises; never return an empty "not found" value.
- Change only the files in `allowed_paths`. If another file must change, stop and say which and why in `open_questions`.
- No stalls: end every command with `< /dev/null`. Wrap anything that can run over a minute in `timeout`, for example `timeout 900 ... < /dev/null`; exit 124 means it timed out, so report it. Start shell scripts with `set -euo pipefail`. Never prompt: use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y` flags.
