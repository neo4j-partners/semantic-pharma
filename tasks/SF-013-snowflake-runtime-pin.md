---
id: SF-013
type: tool
size: s
title: Pin the Snowflake runtime inputs
allowed_paths:
  - tests/pharma_eval/test_snowflake_runtime_pin.py
depends_on: [SF-012]
---
# Pin the Snowflake runtime inputs

## Goal
Build step 5.2a of `snowflake.md`.
- `RUNTIME_LAYER` in `tests/pharma_eval/test_supply_demo_fence.py` pins the files an arm reads at run time, but it does not cover the Snowflake inputs. Add a pin for them before the MVP pilot.
- Add `SNOWFLAKE_RUNTIME_LAYER` in a new file, `tests/pharma_eval/test_snowflake_runtime_pin.py`. It hashes `semantic/shared/knowledge/snowflake/*.yaml` and `eval/config/tables.snowflake.json`, framed the way `RUNTIME_LAYER` frames its files: each file as its repo path, a zero byte, its bytes and a zero byte, in sorted path order.
- Write the framing helper in the new file. Do not import from `test_supply_demo_fence.py`, and do not change it.
- A second test checks the globs find every Snowflake overlay file and the Snowflake catalog, so a renamed or moved file fails the test rather than leaving the pin empty.
- Add a short comment above the constant: what it covers, and that a change to those files needs a new pin.

## How to test
- New tests in `tests/pharma_eval/test_snowflake_runtime_pin.py`.
- Run them by node id through `bash scripts/box_pytest.sh`.

## Done when
- Step 5.2a: The pin test passes on the merged files. Changing any covered file makes it fail. The file-list test fails when a covered file is missing.

## Rules
- Read `CLAUDE.md` and the named steps in `snowflake.md` before you start. The doc is the source of truth. If this file and the doc disagree, follow the doc and say so in `open_questions`.
- Write the failing test first, then the code.
- Run only the tests you touch, by node id: `bash scripts/box_pytest.sh -q tests/<file>.py::<test> < /dev/null`. Do not run whole slow files. CI runs the full suite on the PR.
- Before you finish, run `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` on the files you changed, each ending in `< /dev/null`.
- No live or network calls. Snowflake and Databricks are reached only through a fake backend or a recorded fixture.
- Add no dependency. Use typed values: frozen dataclasses inside the code, Pydantic where outside data comes in. A failed read raises; never return an empty "not found" value.
- Change only the files in `allowed_paths`. If another file must change, stop and say which and why in `open_questions`.
- No stalls: end every command with `< /dev/null`. Wrap anything that can run over a minute in `timeout`, for example `timeout 900 ... < /dev/null`; exit 124 means it timed out, so report it. Start shell scripts with `set -euo pipefail`. Never prompt: use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y` flags.
