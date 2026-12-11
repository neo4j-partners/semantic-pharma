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
  - src/pharma_eval/scoring/scores.py
  - src/pharma_eval/bench.py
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
- Add the warehouse source to the run manifest and each run record, in the field `warehouse_source`. Records without it read as `databricks`. On `Manifest`, which forbids extra keys, the field is optional and written only for a Snowflake run, so Databricks manifests stay byte for byte and `test_manifest.py` passes unchanged. An unset field is left out of the dump. In `src/pharma_eval/bench.py`, only `cmd_manifest` and `cmd_run` change. Each passes on `args.warehouse_source`, the value SF-001 reads once: `cmd_manifest` to `write_manifest`, and `cmd_run` to `cli.open_runner` as a new positional parameter `warehouse_source` after `as_of`. `cmd_run` passes it by position, because two tests replace `open_runner` with a stand-in that takes positional arguments only. `open_runner` uses it for the arm check, `check_manifest` and the record stamp, and does not read the environment again. Two tests outside `allowed_paths` call `open_runner` (`tests/pharma_eval/test_model_view.py` and `tests/pharma_eval/test_arm_runtime_inputs.py`), so the parameter defaults to `WarehouseSource.DATABRICKS`. `cmd_run` always passes it. Change no test outside `allowed_paths`.
- Stop-gap guard: SF-012 wires the Snowflake backend, so until then a Snowflake run would stamp `snowflake` on results that come from Databricks. After the arm check, `open_runner` raises `ConfigError` on a Snowflake run with the message "Snowflake runs are not wired until SF-012". SF-012 removes this guard and its test.
- `records.py` cannot import `WarehouseSource` from `agent/config.py`, because `config.py` imports `records.py`. Use `Literal["databricks", "snowflake"]` or a small type of your own there. `check_manifest` refuses a manifest whose warehouse source differs from the run's. The maintainer has already added this optional field to `contracts/results.schema.json`. Scoring reads it.
- The `platforms:` key is required. Two existing tests hold inline arm YAML without it: `tests/pharma_eval/test_harness_environment.py` and `tests/pharma_eval/test_b3_arms.py`. Add `platforms: [databricks]` to that inline YAML and change nothing else in those files. This is one of two exceptions to the rule in `snowflake.md` that existing tests pass with no edits.
- The other exception is the arm pin tests in `tests/pharma_semantic_databricks/test_tools.py`. They hash each raw `arms.yaml` entry, so the new key would break the recorded B2 and B3 hashes. Both pin tests hash each entry inline. Add a helper that drops the `platforms` key from an entry before hashing, and call it from `test_the_b2_arms_are_pinned` and `test_the_b3_arms_are_pinned`, so `B2_ARM_PINS` and `B3_ARM_PINS` keep their recorded values. Change nothing else in that file. `test_arm_platforms.py` pins the `platforms` values themselves.
- `tests/pharma_eval/test_scores_report.py` slices `NEW_SCORES_COLUMNS[-6:-2]`. Put `warehouse_source` earlier in the tuple than the last six entries, so that test keeps passing.
- `src/pharma_eval/scoring/scores.py` changes only in its docstring, which lists the score columns (`docs/evaluation.md`). The row fills from the record, so no code changes there.
- Tests build `ArmConfig(...)` directly, so give the new `platforms` field a default. `load_arms_config` enforces that `arms.yaml` sets it.
- `eval/config/` is a sensitive path, so an agent (seq or world) merges it into `next` after a review and green checks, and the user checks it later.

## How to test
- New tests in `tests/pharma_eval/test_arm_platforms.py` and `tests/pharma_eval/test_warehouse_stamp.py`.
- SF-001 sets `warehouse_source` with `parser.set_defaults` on the top-level parser, and no test yet shows it reaching a subcommand. In `test_warehouse_stamp.py`, add one test: with `WAREHOUSE_SOURCE=snowflake`, a subcommand's `args.warehouse_source` is `WarehouseSource.SNOWFLAKE`.
- In `test_warehouse_stamp.py`, also test that `cmd_run` passes `args.warehouse_source` to `cli.open_runner`, so the default never applies on a paid run.
- In `test_warehouse_stamp.py`, test that `open_runner` raises `ConfigError` with the stop-gap message on a Snowflake run.
- Test that the `records.py` warehouse values equal the values of `WarehouseSource`, so the two cannot drift apart.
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
