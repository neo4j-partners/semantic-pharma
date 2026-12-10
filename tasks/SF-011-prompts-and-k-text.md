---
id: SF-011
type: tool
size: m
title: Prompts and K knowledge text on Snowflake
allowed_paths:
  - src/pharma_eval/agent/prompts.py
  - tests/pharma_eval/test_prompts_snowflake.py
  - tests/fixtures/prompts/
  - semantic/shared/knowledge/
depends_on: [SF-007, SF-008]
---
# Prompts and K knowledge text on Snowflake

## Goal
Build steps 4.1 to 4.4 of `snowflake.md`.
- Add a Snowflake version of the "Data platforms" block in `prompts.py`.
- On a Snowflake run, `system_prompt` and `knowledge_text` apply `ResourceNames.from_env().physical` first, then render names through the SF-007 name map. Two-part `schema.table` names stay as written in the K text, as SF-007 says. SF-007's `render` also rewrites the table prefix of four-part `catalog.schema.table.column` names, so the K text's column references render too.
- On a Snowflake run, `_tool_paragraph` takes the tool descriptions from SF-008's `SNOWFLAKE_BASE_TOOL_SCHEMAS`. A Databricks run keeps `BASE_TOOL_SCHEMAS`.
- Fix the platform facts in K's knowledge text per the decision below, which is step 4.3.
- Lock the W and K prompts on both warehouses with snapshot tests.
- `prompts.py` reads SF-001's `WarehouseSource` itself, the way it calls `ResourceNames.from_env()`. An optional keyword lets tests set it. `knowledge_snapshot` follows the same setting.

**K knowledge text (user decision, 2026-12-10: option (a)):** The Databricks K text stays the same byte for byte. On a Snowflake run, a Snowflake version replaces only the platform lines. `_served_file` in `prompts.py` drops YAML comments, so only values count. The platform lines are in five files under `semantic/shared/knowledge/`:
- `platforms.yaml`: the Unity Catalog and Fabric foreign catalog descriptions.
- `domain.yaml` line 30: where each platform stores the NDC.
- `join_paths.yaml` line 9, the `platforms` lists per path, and "no recursive CTEs in Fabric". The Snowflake text says that recursive CTEs work on Snowflake.
- `semantic_model.yaml`: the Databricks and Fabric model descriptions, and the instructions at line 112.
- `metric_specs.yaml`: SQL on the foreign catalog. The SF-007 name map renders it, so change a line here only if the map cannot. One line uses the two-argument Databricks `DATE_SUB`, which Snowflake lacks: overlay that line with the Snowflake form and note it in `open_questions` for Phase 6.

Put the Snowflake versions in overlay files under `semantic/shared/knowledge/snowflake/`. `prompts.py` globs only `*.yaml` and `reference/*.json`, so a subfolder never reaches the Databricks text. The five base files do not change. The key names in `reference_sets.yaml` and the file `reference/prior_decisions.json` stay as written on disk, because they are historical records. The Snowflake text still renders their table names through the SF-007 name map, which covers the Fabric form. The step 4.3 test allows their kept platform labels and key names.

An overlay file holds only the changed values, merged over the base file by key or entry id. It is not a full copy. When an overlay key holds a list without ids, such as `platforms:` in `platforms.yaml`, that list replaces the base list whole: the Snowflake `platforms:` holds one `snowflake` entry with its schemas. The "(cross-platform)" join-path id stays as written and is on the step 4.3 allow-list. Build the overlay path from `REPO_KNOWLEDGE_DIR` each time it is used, because `tests/pharma_eval/test_manifest.py` monkeypatches that value.

The runtime-input pin in `tests/pharma_eval/test_supply_demo_fence.py` does not match the overlay folder, so B3 digests do not change. Leave that pin alone. Record the gap in `open_questions` and do not stop. A Snowflake runtime pin comes later, before the pilot.

The task is about 240 lines. `semantic/` is a sensitive path, so an agent (seq or world) merges it into `next` after a review and green checks, and the user checks it later.

## How to test
- New tests in `tests/pharma_eval/test_prompts_snowflake.py`, with snapshots under `tests/fixtures/prompts/`.
- Run each by node id through `bash scripts/box_pytest.sh`.

## Done when
- Step 4.1: The Snowflake text says the same things as the Databricks text, in the same order, apart from the platform facts.
- Step 4.2: The K knowledge text names each table by its Snowflake name.
- Step 4.3: The Snowflake K text describes only Snowflake, apart from the kept historical values. A test shows the Snowflake platforms list has no `fabric` or `databricks` entry. It differs from the Databricks K text only in the lines the decision lists.
- Step 4.4: The Databricks prompts match today's text byte for byte. The Snowflake prompts hold no `pharma_demo`, `supply_demo`, Unity Catalog or foreign catalog text, in any case. The test also reads, without changing, the base tool descriptions that SF-008 sends on a Snowflake run, and checks the same.

## Rules
- Read `CLAUDE.md` and the named steps in `snowflake.md` before you start. The doc is the source of truth. If this file and the doc disagree, follow the doc and say so in `open_questions`.
- Write the failing test first, then the code.
- Run only the tests you touch, by node id: `bash scripts/box_pytest.sh -q tests/<file>.py::<test> < /dev/null`. Do not run whole slow files. CI runs the full suite on the PR.
- Before you finish, run `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` on the files you changed, each ending in `< /dev/null`.
- No live or network calls. Snowflake and Databricks are reached only through a fake backend or a recorded fixture.
- Add no dependency. Use typed values: frozen dataclasses inside the code, Pydantic where outside data comes in. A failed read raises; never return an empty "not found" value.
- Change only the files in `allowed_paths`. If another file must change, stop and say which and why in `open_questions`.
- No stalls: end every command with `< /dev/null`. Wrap anything that can run over a minute in `timeout`, for example `timeout 900 ... < /dev/null`; exit 124 means it timed out, so report it. Start shell scripts with `set -euo pipefail`. Never prompt: use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y` flags.
