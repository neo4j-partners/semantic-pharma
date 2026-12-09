---
id: FB-03
type: tool
size: m
allowed_paths: [scripts/live/r5_equality.py, tests/scripts/test_live_r5_equality.py]
---
# R5: live equality runner for P3, P5 and P6

## Goal
`scripts/b2/r5_calls.py` already writes the P3, P5 and P6 equality calls offline. Build `scripts/live/r5_equality.py`, which runs each written call on both sides, D and N, under each of the four principals in `eval/config/principals.yaml`, and compares the results. Read `docs/b3/tool-contract.md`, sections "The mirrored pairs" and "Live equality at R5", and `docs/b3/b3-improved.md`, section "R5, smoke".

- **Inputs:** The calls file that `r5_calls.py calls` writes, read through `r5_calls.py`'s own models. Add the principal's role to each P3 call, as that file's docstring says.
- **The row rule:** Sort both sides' rows by every output column and cut them at the same 200-row cap. Integers and strings must be exactly equal. Decimals must agree within a relative 1e-9. The same refusal on both sides counts as equal.
- **Output:** A typed result per call and principal: the call id, the principal name, and equal or not, with a short reason that names columns but no values.
- **Entry point:** A function the R5 command, task FB-05, calls with live D and N executors. Don't add a `main`.
- **Coverage check:** The function refuses a calls file in which no P3 call filters on a dimension whose expression is not a raw column. Use `is_column` from `r5_calls.py`.

Tests use fake D and N executors. Cover equal rows, rows in a different order, decimals inside and outside the tolerance, the 200-row cap, a refusal on one side only and on both sides, and the missing computed-dimension filter.

## Rules
- You have no network, credentials, sealed folder or run results. Never try to reach Databricks, Aura, Genie or a model.
- Never read, guess at or ask about the B3 question pool or its answers.
- Don't change `scripts/b2/r5_calls.py`, `scripts/live/guard.py`, `src/` or `eval/`. If you need a change there, stop and say so in `open_questions`.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy. `bash scripts/box_pytest.sh` with no arguments runs the full suite.

## Done when
- `bash scripts/box_pytest.sh tests/scripts/test_live_r5_equality.py tests/scripts/test_r5_calls.py` passes with zero skipped.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only the two allowed paths changed.
