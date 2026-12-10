---
id: SF-007
type: tool
size: m
title: Snowflake name map and the Snowflake table catalog
allowed_paths:
  - src/pharma_eval/warehouse_names.py
  - src/pharma_eval/snowflake_catalog.py
  - tests/pharma_eval/test_warehouse_names.py
  - tests/pharma_eval/test_snowflake_catalog.py
  - eval/config/tables.snowflake.json
depends_on: [SF-001]
---
# Snowflake name map and the Snowflake table catalog

## Goal
Build steps 3.1 and 3.2 of `snowflake.md`.
- Write one module, `src/pharma_eval/warehouse_names.py`, that maps Databricks names to Snowflake names and back. Start from the physical names after `ResourceNames.physical`. The committed catalog uses the database `NEO4J_FIELD_SEMANTIC_PHARMA`, which the load script creates. At run time the map reads `SNOWFLAKE_DATABASE` and raises when it is unset.
- The public API is one frozen dataclass, `SnowflakeNames(resources, database)`, with `from_env()`, `snowflake_name(fq)`, `databricks_name(fq)`, `knows(fq)` and `render(text)`.
  - `databricks_name` takes two- or three-part names in any case, and raises on an unknown name. It accepts both the Fabric form and the federated form of a supply table, and returns the federated physical form in lower case. Physical names keep environment renames working (`snowflake.md` step 3.1). SF-010 converts them to logical names before route scoring.
  - `knows` says whether the map has a name. SF-010 uses it to let unknown names pass.
  - `render` rewrites the names in prompt text and in SQL. It writes Snowflake names in lower case, the same spelling `list_tables` shows. Snowflake accepts them unquoted. The committed catalog's `fq_name` stays upper case. `render` rewrites three-part names, in the Databricks, federated and Fabric forms. It also rewrites four-part `catalog.schema.table.column` names: it rewrites the three-part table prefix and keeps the column as written. The K text holds many of them, and SF-011 relies on this. A four-part name whose table the map does not know raises, the same as an unknown three-part name. `render` matches only names whose first part is a Databricks catalog, the federated catalog or the Fabric lakehouse, after the `ResourceNames` physical rename. Only a three-part or four-part name under one of those whose table the map lacks raises. One-part and two-part names under those catalogs, such as `pharma_semantic.metrics`, and any other dotted text stay as written. Two-part `schema.table` names and `schema.table.column` triples stay as written, because they resolve against the session database that SF-005 sets.
  - The map also covers the Fabric form `SUPPLY_DEMO.dbo.<TABLE>`, which `contracts/tables.json` lists as `fq_name`. SF-011 needs it.
- Write a build command, a `main()` in `src/pharma_eval/snowflake_catalog.py` run as `uv run python -m pharma_eval.snowflake_catalog`, that makes `eval/config/tables.snowflake.json` from `contracts/tables.json` through the name map and a type map. The comments stay word for word the same. Commit the built file. The fresh-build test calls the build function directly. Do not change `pyproject.toml` or `cli.py`.
  - Each record keeps its column names as `contracts/tables.json` writes them, so arms see the same columns on both warehouses. SF-012 compares column names without regard to case.
  - `fq_name` is the Snowflake name in upper case. `federated_name` is null. `platform` is `snowflake`.
  - `namespace` is `<database>.<SCHEMA>`, `name` is `<TABLE>`, and `governance.replaced_by` is the Snowflake `fq_name`, all in upper case through the name map. The top-level `contract`, `version`, `as_of` and `seed` are copied unchanged. The file then holds no Databricks or Fabric table names.
  - `manifest_hash`, `path` and `content_hash` stay as they are, because they describe the source data.
  - The type map writes the forms that Snowflake's `INFORMATION_SCHEMA.COLUMNS.DATA_TYPE` reports, such as `TEXT` and `NUMBER`, so SF-012 can compare types as plain text.
- `eval/config/` is a sensitive path, so an agent (seq or world) merges it into `next` after a review and green checks, and the user checks it later.
- SF-008, SF-010, SF-011 and SF-012 import this name map, so keep its public names small and stable.

## How to test
- New tests in `tests/pharma_eval/test_warehouse_names.py` and `tests/pharma_eval/test_snowflake_catalog.py`.
- `test_warehouse_names.py` covers four-part names. A known one renders its table prefix and keeps the column. One whose table the map does not know raises, the same as a three-part one.
- `render("pharma_semantic.metrics")` returns its input unchanged.
- Run each by node id through `bash scripts/box_pytest.sh`.

## Done when
- Step 3.1: Every table in `contracts/tables.json` maps to exactly one Snowflake table and back. An unknown name raises an error.
- Step 3.2: The committed file matches a fresh build. Every column has a Snowflake type.

## Rules
- Read `CLAUDE.md` and the named steps in `snowflake.md` before you start. The doc is the source of truth. If this file and the doc disagree, follow the doc and say so in `open_questions`.
- Write the failing test first, then the code.
- Run only the tests you touch, by node id: `bash scripts/box_pytest.sh -q tests/<file>.py::<test> < /dev/null`. Do not run whole slow files. CI runs the full suite on the PR.
- Before you finish, run `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` on the files you changed, each ending in `< /dev/null`.
- No live or network calls. Snowflake and Databricks are reached only through a fake backend or a recorded fixture.
- Add no dependency. Use typed values: frozen dataclasses inside the code, Pydantic where outside data comes in. A failed read raises; never return an empty "not found" value.
- Change only the files in `allowed_paths`. If another file must change, stop and say which and why in `open_questions`.
- No stalls: end every command with `< /dev/null`. Wrap anything that can run over a minute in `timeout`, for example `timeout 900 ... < /dev/null`; exit 124 means it timed out, so report it. Start shell scripts with `set -euo pipefail`. Never prompt: use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y` flags.
