---
id: SF-008
type: tool
size: m
title: Base tools pick the Snowflake catalog, and the Snowflake fence
allowed_paths:
  - src/pharma_eval/agent/base_tools.py
  - src/pharma_eval/agent/cli.py
  - src/pharma_eval/agent/sql_guard.py
  - src/pharma_semantic/shared/tool_contract.py
  - tests/pharma_eval/test_base_tools_snowflake.py
  - tests/pharma_eval/test_fence_snowflake.py
depends_on: [SF-007, SF-002]
---
# Base tools pick the Snowflake catalog, and the Snowflake fence

## Goal
Build steps 3.3 and 3.5 of `snowflake.md`.
- On a Snowflake run, use `eval/config/tables.snowflake.json` from SF-007 as the table catalog. Add a function in `cli.py` that takes the harness and the warehouse source and returns the catalog path. Test it directly. SF-012 calls it from `open_runner`. Swap it only when the harness names `contracts/tables.json`, and use any other value as written. When `SNOWFLAKE_DATABASE` differs from the committed `NEO4J_FIELD_SEMANTIC_PHARMA`, swap the database part of each name at load. Do not change `config.py`; SF-004 changes it in the same wave.
- The base tools stamp the run's platform instead of the fixed `Platform.DATABRICKS`. Take it from `backend.platform`, which the `SqlBackend` protocol declares. `_registries` in `cli.py` passes the platform to `semantic_fence`. The dry run stays Databricks only.
- The base tool descriptions in `src/pharma_semantic/shared/tool_contract.py` name the Databricks catalogs and Databricks SQL. Add a Snowflake set of base tool descriptions there as the module constant `SNOWFLAKE_BASE_TOOL_SCHEMAS`, next to `BASE_TOOL_SCHEMAS` and with the same keys. SF-011 reads it by that name. The base tools pick the set by the backend's platform, so the tool definitions sent on a Snowflake run hold no `pharma_demo`, `supply_demo`, Unity Catalog or foreign catalog text. The Databricks text stays byte for byte. `src/pharma_semantic/` is a sensitive path, so this PR merges after a review (seq or world), not on green CI alone.
- Make the semantic fence refuse the STAGING and VG schemas and the `SNOWFLAKE` system database on a Snowflake run. Add a `platform` argument to `semantic_fence` that defaults to Databricks. On Snowflake it adds these entries and keeps the POL-GOV-04 entries. `policies.yaml` does not change. Update the module docstring.
- Use only `FakeSqlBackend(platform=Platform.SNOWFLAKE)`. SF-012 wires the live Snowflake backend into the run, so do not change `open_runner`. SF-009 also changes `sql_guard.py`, for the guard's forbidden forms. Keep this task's change to the fence part.

## How to test
- New tests in `tests/pharma_eval/test_base_tools_snowflake.py` and `tests/pharma_eval/test_fence_snowflake.py`.
- A test checks that `SNOWFLAKE_BASE_TOOL_SCHEMAS` and `BASE_TOOL_SCHEMAS` have the same keys.
- Run each by node id through `bash scripts/box_pytest.sh`.

## Done when
- Step 3.3: On a Snowflake run, `list_tables` returns Snowflake names in lower case, which Snowflake accepts unquoted. `describe_table` samples rows through the fake Snowflake backend. Every tool record shows `snowflake`. The base tool descriptions on a Snowflake run hold no `pharma_demo`, `supply_demo`, Unity Catalog or foreign catalog text, and the Databricks descriptions match today's text byte for byte.
- Step 3.5: `run_sql` refuses a statement that reads any of them and records the refusal.

## Rules
- Read `CLAUDE.md` and the named steps in `snowflake.md` before you start. The doc is the source of truth. If this file and the doc disagree, follow the doc and say so in `open_questions`.
- Write the failing test first, then the code.
- Run only the tests you touch, by node id: `bash scripts/box_pytest.sh -q tests/<file>.py::<test> < /dev/null`. Do not run whole slow files. CI runs the full suite on the PR.
- Before you finish, run `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` on the files you changed, each ending in `< /dev/null`.
- No live or network calls. Snowflake and Databricks are reached only through a fake backend or a recorded fixture.
- Add no dependency. Use typed values: frozen dataclasses inside the code, Pydantic where outside data comes in. A failed read raises; never return an empty "not found" value.
- Change only the files in `allowed_paths`. If another file must change, stop and say which and why in `open_questions`.
- No stalls: end every command with `< /dev/null`. Wrap anything that can run over a minute in `timeout`, for example `timeout 900 ... < /dev/null`; exit 124 means it timed out, so report it. Start shell scripts with `set -euo pipefail`. Never prompt: use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y` flags.
