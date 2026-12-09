---
id: FB-01
type: tool
size: m
allowed_paths: [eval/plans/b3-smoke.yaml, scripts/live/r5_errors.py, tests/scripts/test_live_r5_errors.py]
---
# R5: smoke plan and tool-error summary

## Goal
B3's R5 step runs one dev pass on each arm, W, K, D, N and G. It records tool errors only. Read `docs/b3/b3-improved.md`, section "R5, smoke", for the rules.

The dev pass reuses the existing runner, `pharma-bench run --plan`. Don't write a new runner. Build two things:

1. **`eval/plans/b3-smoke.yaml`:** A plan in the shape of `eval/plans/b3-dry.yaml`. It has one phase named `b3-smoke` with arms `[W, K, D, N, G]`, `workers: 1` and `cap_usd: 5`. Take `manifest`, `harness`, `holdout_dir` and `holdout_questions` from `b3-dry.yaml`, with the manifest at `runs-local/b3/smoke-manifest.json`. Leave `questions:` empty under the phase with a `# DRIVER:` comment. The driver fills in the dev question ids. Don't invent ids.
2. **`scripts/live/r5_errors.py`:** A script that reads the run records the smoke phase writes under `eval/results/b3-smoke/` and prints one line per arm and tool: the arm, the tool name, the number of calls and the number of errors. A final line names the arms or tools with any error, or says `no tool errors`. It prints no answer text, SQL, question ids, row values or keys. Read the records with the existing models in `src/pharma_eval/records.py`, and add no new record reader. Exit 0 when there are no errors, 1 when any tool errored, and 2 when a record can't be read.

Tests use records written in `tmp_path` from the record models, with made-up questions and answers. Include a test that a record holding answer text and SQL produces output containing neither.

## Rules
- You have no network, credentials, sealed folder or run results. Never try to reach Databricks, Aura, Genie or a model.
- Never read, guess at or ask about the B3 question pool or its answers. Fixtures use made-up questions only.
- Don't change `scripts/live/guard.py`, `eval/config/` or `eval/plans/b3.yaml`. A plan matching `b3*.yaml` must not contain `memory_writes`, as `tests/pharma_eval/test_b3_arms.py` checks.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy. `bash scripts/box_pytest.sh` with no arguments runs the full suite.

## Done when
- `bash scripts/box_pytest.sh tests/scripts/test_live_r5_errors.py tests/pharma_eval/test_b3_arms.py` passes with zero skipped.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only the three allowed paths changed.
