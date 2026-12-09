---
id: FB-08
type: tool
size: s
allowed_paths: [eval/plans/b3.yaml, eval/plans/b3-g.yaml, tests/pharma_eval/test_supply_demo_fence.py, tests/pharma_eval/test_b3_arms.py]
---
# Plan files with arm G, and the RUNTIME_LAYER re-pin

## Goal
Arm G runs 30 questions, a subset drawn by `scripts/b2/g_subset_draw.py`. Give G its own plan file, `eval/plans/b3-g.yaml`, in the shape of `eval/plans/b3.yaml`: arm `[G]`, the same harness and holdout settings, and `questions:` empty with a `# DRIVER:` comment. The driver fills in the 30 drawn ids after the seeded draw. Don't invent ids. Read `docs/b3/b3-improved.md`, section "R6, pre-register", the "Plan files with G" item.

Then re-pin. `RUNTIME_LAYER` in `tests/pharma_eval/test_supply_demo_fence.py` pins `eval/plans/b3.yaml` by name. Decide with the test's comment whether `b3-g.yaml` joins that pin, and say why in the PR. Re-pin `RUNTIME_LAYER` to the value the test computes, and put the old and new values in the PR description. Change `eval/plans/b3.yaml` only if the pin needs it.

## Rules
- You have no network, credentials, sealed folder or run results.
- Never read, guess at or ask about the B3 question pool or its answers.
- Don't change `scripts/live/guard.py` or `eval/config/`.
- This task runs only after the driver's go for R6. Don't start it before.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy. `bash scripts/box_pytest.sh` with no arguments runs the full suite.

## Done when
- `bash scripts/box_pytest.sh tests/pharma_eval/test_supply_demo_fence.py tests/pharma_eval/test_b3_arms.py tests/pharma_eval/test_arm_runtime_inputs.py` passes with zero skipped.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only allowed paths changed.
