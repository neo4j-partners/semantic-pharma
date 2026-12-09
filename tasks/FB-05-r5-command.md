---
id: FB-05
type: tool
size: m
allowed_paths: [scripts/live/r5.py, tests/scripts/test_live_r5.py]
depends_on: [FB-01, FB-02, FB-03, FB-04]
---
# R5: one command that runs every R5 check

## Goal
Build `scripts/live/r5.py`. `uv run python scripts/live/r5.py`, with no arguments, runs every R5 check in this order:

1. The probes from `scripts/live/r5_probes.py`.
2. The P3, P5 and P6 equality calls from `scripts/live/r5_equality.py`, on the calls file at `runs-local/b3/r5-calls.yaml`.
3. The P1 and P7 checks from `scripts/live/r5_equality_p1_p7.py`.
4. The dev pass: `pharma-bench run --plan eval/plans/b3-smoke.yaml`, then `scripts/live/r5_errors.py`.

Read `docs/b3/b3-improved.md`, section "R5, smoke", for the rules.

- **Live clients:** Build them the way `scripts/live/fresh_genie.py` and `scripts/live/reset_aura.py` do, from the live env file that `PHARMA_ENV_FILE` names. Refuse with one line when the variable is unset or the file is missing.
- **Output:** One line per check: the step, the check name, and `pass` or `FAIL` with its short reason. No answer text, SQL, ids, row values or keys. A last line says `R5 pass` or `R5 FAIL: <n> checks`.
- **Cap:** R5 and R4 share a $15 cap, and R4 spent $0. Refuse to start the dev pass when the plan's `cap_usd` exceeds $15. Treat a `pharma-bench` cap stop, exit code 4, as a failed check.
- **Exit codes:** 0 when all checks pass, 1 when any check fails, and 2 on a setup refusal.

Tests fake every live client and the `pharma-bench` subprocess. Cover a clean pass, one failing probe, a cap stop, a missing env file, and an output check that the printed lines hold none of the fakes' row values or SQL.

## Rules
- You have no network, credentials, sealed folder or run results. Never try to reach Databricks, Aura, Genie or a model.
- Never read, guess at or ask about the B3 question pool or its answers.
- Don't change `scripts/live/guard.py`. The driver writes the guard patch that opens this command, and the user applies it.
- Every subprocess call has a timeout, and stdin is `subprocess.DEVNULL`.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy. `bash scripts/box_pytest.sh` with no arguments runs the full suite.

## Done when
- `bash scripts/box_pytest.sh tests/scripts/test_live_r5.py` passes with zero skipped.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only the two allowed paths changed.
