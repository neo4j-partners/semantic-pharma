---
id: SF-001
type: tool
size: m
title: Warehouse source setting and the SNOWFLAKE platform value
allowed_paths:
  - src/pharma_eval/agent/config.py
  - src/pharma_eval/agent/cli.py
  - src/pharma_eval/agent/cli_check.py
  - src/pharma_semantic/shared/tool_contract.py
  - src/pharma_semantic/shared/manifest.py
  - src/pharma_data/spec.py
  - scripts/questions/spec_docs.py
  - tests/pharma_eval/test_warehouse_source.py
  - tests/pharma_semantic_shared/test_platform_snowflake.py
depends_on: []
---
# Warehouse source setting and the SNOWFLAKE platform value

## Goal
Build steps 1.1 and 1.2 of `snowflake.md`.
- Add a typed `WarehouseSource` with `databricks` and `snowflake`, read once from `WAREHOUSE_SOURCE` in `src/pharma_eval/agent/config.py`.
- Add `SNOWFLAKE` to `Platform` in `src/pharma_semantic/shared/tool_contract.py`.
- Keep `SNOWFLAKE` out of `CATALOGS` in `src/pharma_eval/scoring/route.py` and out of `for_platform` in `pharma_load`. Do not change either.
- Snowflake is a query target, not a data source. Add a `SOURCE_PLATFORMS` list (databricks and fabric) in `src/pharma_semantic/shared/manifest.py`. The `data_dictionary` loop in `scripts/questions/spec_docs.py` goes over `SOURCE_PLATFORMS` only. `docs/questions/data-dictionary.md` must stay byte for byte the same.
- Do not edit `contracts/`. It is protected. The `snowflake` platform value is already in `contracts/results.schema.json` and `contracts/tools.md`.

## How to test
- New tests in `tests/pharma_eval/test_warehouse_source.py` and `tests/pharma_semantic_shared/test_platform_snowflake.py`.
- Run each by node id through `bash scripts/box_pytest.sh`.

## Done when
- A missing value gives `databricks`. A bad value raises a config error. The CLI then exits 2 with a message that names the variable and the allowed values.
- mypy passes. Every place that branches on `Platform` handles the new value or raises.
- A test shows that `SOURCE_PLATFORMS` is exactly databricks and fabric. `tests/scripts/test_spec_docs.py::test_data_dictionary_is_fresh` passes.
- A Databricks run gives the same tools, prompts and SQL as today. Existing tests pass with no edits.

## Rules
- Read `CLAUDE.md` and the named steps in `snowflake.md` before you start. The doc is the source of truth. If this file and the doc disagree, follow the doc and say so in `open_questions`.
- Write the failing test first, then the code.
- Run only the tests you touch, by node id: `bash scripts/box_pytest.sh -q tests/<file>.py::<test> < /dev/null`. Do not run whole slow files. CI runs the full suite on the PR.
- Before you finish, run `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` on the files you changed, each ending in `< /dev/null`.
- No live or network calls. Snowflake and Databricks are reached only through a fake backend or a recorded fixture.
- Add no dependency. Use typed values: frozen dataclasses inside the code, Pydantic where outside data comes in. A failed read raises; never return an empty "not found" value.
- Change only the files in `allowed_paths`. If another file must change, stop and say which and why in `open_questions`.
- No stalls: end every command with `< /dev/null`. Wrap anything that can run over a minute in `timeout`, for example `timeout 900 ... < /dev/null`; exit 124 means it timed out, so report it. Start shell scripts with `set -euo pipefail`. Never prompt: use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y` flags.
