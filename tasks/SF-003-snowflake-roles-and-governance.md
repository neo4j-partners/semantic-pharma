---
id: SF-003
type: tool
size: m
title: Snowflake roles and governance scripts
allowed_paths:
  - infra/snowflake/snowflake_roles.sql
  - infra/snowflake/snowflake_governance.sql
  - tests/pharma_infra/test_snowflake_scripts.py
depends_on: []
---
# Snowflake roles and governance scripts

## Goal
Build steps 0.2 and 0.3 of `snowflake.md`. Step 0.4, the `.env.sample` names, is already done, so leave it out. The agent writes SQL and tests only. The operator runs the scripts in Snowsight later.

**Role setup (user decision, 2026-12-10):** The roles script creates the four benchmark roles, one shared key-pair service user that holds all four role grants, and an auditor role with its own key-pair user. The shared user has no default secondary roles, so each session runs as exactly one role. The audit matches each statement on its role name. Name the auditor role `PHARMA_AUDITOR`. SF-004 uses that name.

**Account edition:** The edition is not yet known. Build the masking and row access policies for Enterprise Edition as planned. The governance script's header tells the operator to check the edition in Snowsight before running it. If the account is Standard Edition, the operator stops and reports, because the governance step then needs a new design.

## How to test
- New tests in `tests/pharma_infra/test_snowflake_scripts.py`. They read the SQL files as text. They run nothing against Snowflake.
- Run each by node id through `bash scripts/box_pytest.sh`.

## Done when
- Step 0.2: The grants match `infra/databricks/sql/grants_pharma.sql` for the data tables. The shared service user has no default secondary roles.
- Step 0.3: Each policy's comment names its policy id, and every statement is safe to run again. A test checks that the script names the same roles, table and column as `40_governance.sql`.

## Rules
- Read `CLAUDE.md` and the named steps in `snowflake.md` before you start. The doc is the source of truth. If this file and the doc disagree, follow the doc and say so in `open_questions`.
- Write the failing test first, then the code.
- Run only the tests you touch, by node id: `bash scripts/box_pytest.sh -q tests/<file>.py::<test> < /dev/null`. Do not run whole slow files. CI runs the full suite on the PR.
- Before you finish, run `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` on the files you changed, each ending in `< /dev/null`.
- No live or network calls. Snowflake and Databricks are reached only through a fake backend or a recorded fixture.
- Add no dependency. Use typed values: frozen dataclasses inside the code, Pydantic where outside data comes in. A failed read raises; never return an empty "not found" value.
- Change only the files in `allowed_paths`. If another file must change, stop and say which and why in `open_questions`.
- No stalls: end every command with `< /dev/null`. Wrap anything that can run over a minute in `timeout`, for example `timeout 900 ... < /dev/null`; exit 124 means it timed out, so report it. Start shell scripts with `set -euo pipefail`. Never prompt: use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y` flags.
