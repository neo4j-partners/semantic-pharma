---
id: SF-002
type: tool
size: m
title: Arm platforms, the run-start filter and the warehouse stamp
allowed_paths:
  - eval/config/arms.yaml
  - src/pharma_eval/agent/config.py
  - src/pharma_eval/agent/cli.py
  - src/pharma_eval/agent/manifest.py
  - src/pharma_eval/agent/runner.py
  - src/pharma_eval/records.py
  - src/pharma_eval/scoring/report.py
  - src/pharma_eval/scoring/cli.py
  - tests/pharma_eval/test_arm_platforms.py
  - tests/pharma_eval/test_warehouse_stamp.py
  - tests/pharma_eval/test_harness_environment.py
  - tests/pharma_eval/test_b3_arms.py
  - tests/pharma_semantic_databricks/test_tools.py
depends_on: [SF-001]
---
# Arm platforms, the run-start filter and the warehouse stamp

## Goal
Build steps 1.3, 1.4 and 1.5 of `snowflake.md`.
- Add a required `platforms:` list to each arm in `eval/config/arms.yaml`, read by `load_arms_config`. W and K list both warehouses. N, D and G list only `databricks`.
- Check every asked arm against the warehouse source before the first model call.
- Add the warehouse source to the run manifest and each run record, in the field `warehouse_source`. Records without it read as `databricks`. The maintainer has already added this optional field to `contracts/results.schema.json`. Scoring reads it.
- The `platforms:` key is required. Two existing tests hold inline arm YAML without it: `tests/pharma_eval/test_harness_environment.py` and `tests/pharma_eval/test_b3_arms.py`. Add `platforms: [databricks]` to that inline YAML and change nothing else in those files. This is one of two exceptions to the rule in `snowflake.md` that existing tests pass with no edits.
- The other exception is the arm pin tests in `tests/pharma_semantic_databricks/test_tools.py`. They hash each raw `arms.yaml` entry, so the new key would break the recorded B2 and B3 hashes. Make the pin helper drop the `platforms` key from each entry before hashing, so `B2_ARM_PINS` and `B3_ARM_PINS` keep their recorded values. Change nothing else in that file. `test_arm_platforms.py` pins the `platforms` values themselves.
- `tests/pharma_eval/test_scores_report.py` slices `NEW_SCORES_COLUMNS[-6:-2]`. Put `warehouse_source` earlier in the tuple than the last six entries, so that test keeps passing.
- `eval/config/` is a sensitive path, so an agent (seq or world) merges it into `next` after a review and green checks, and the user checks it later.

## How to test
- New tests in `tests/pharma_eval/test_arm_platforms.py` and `tests/pharma_eval/test_warehouse_stamp.py`.
- Run each by node id through `bash scripts/box_pytest.sh`.

## Done when
- A missing or unknown platform in `arms.yaml` fails the config load with a clear error.
- A Snowflake run that asks for N, D or G exits 2 and names the arm and the warehouse. A Databricks run is unchanged.
- The B2 and B3 arm pin tests pass with their recorded hashes unchanged.
- Old records with no stamp read as `databricks`. A scoring report refuses to put Snowflake and Databricks records in one number.

## Rules
- Read `CLAUDE.md` and the named steps in `snowflake.md` before you start. The doc is the source of truth. If this file and the doc disagree, follow the doc and say so in `open_questions`.
- Write the failing test first, then the code.
- Run only the tests you touch, by node id: `bash scripts/box_pytest.sh -q tests/<file>.py::<test> < /dev/null`. Do not run whole slow files. CI runs the full suite on the PR.
- Before you finish, run `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` on the files you changed, each ending in `< /dev/null`.
- No live or network calls. Snowflake and Databricks are reached only through a fake backend or a recorded fixture.
- Add no dependency. Use typed values: frozen dataclasses inside the code, Pydantic where outside data comes in. A failed read raises; never return an empty "not found" value.
- Change only the files in `allowed_paths`. If another file must change, stop and say which and why in `open_questions`.
- No stalls: end every command with `< /dev/null`. Wrap anything that can run over a minute in `timeout`, for example `timeout 900 ... < /dev/null`; exit 124 means it timed out, so report it. Start shell scripts with `set -euo pipefail`. Never prompt: use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y` flags.
