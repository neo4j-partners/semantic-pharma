---
id: FB-02
type: tool
size: m
allowed_paths: [scripts/live/r5_probes.py, tests/scripts/test_live_r5_probes.py]
---
# R5: short-name, NULL-parameter and Genie read-back probes

## Goal
Build `scripts/live/r5_probes.py` with three probes. Each probe is a typed function that takes its client or executor as an argument and returns a frozen dataclass result: the probe name, pass or fail, and a short reason with no row values. Read `docs/b3/b3-improved.md`, section "R5, smoke", for the rules.

1. **Short-name probe:** For each of the arms W, K, N and D, call that arm's `run_sql` tool with four statements: `SELECT * FROM tools.context_store()`, `SELECT * FROM context_store()`, `SELECT * FROM tools.join_paths()` and `SELECT * FROM join_paths()`. Each statement must return an error and no rows. Any rows fail the probe. Find each arm's `run_sql` through `eval/config/arms.yaml` and `src/pharma_eval/agent/`.
2. **NULL `material_id` probe:** Call N's `trace_supply_exposure` once with a `supplier_id` and no `material_id`. It passes when the call returns rows or an empty result without a parameter type error. See `docs/b3/tool-contract.md`, pair P5.
3. **Genie read-back probe:** Read the live space back and hash it with `space_sha256` from `scripts/live/genie_baseline.py`. It passes only when the hash equals the pinned value `bf8299f8` followed by the rest of the full sha256. Put the full value in one constant. The driver supplies the full value in the PR review, so leave a `# DRIVER:` comment with the 8-character prefix until then. Follow how `scripts/live/fresh_genie.py` reads the space.

Also add a `run_probes()` function that the R5 command, task FB-05, calls with live clients. It returns all results in a fixed order. Don't add a `main` or a command-line entry. FB-05 owns the command.

Tests use fake executors and a fake Genie client. Cover each probe passing and failing, including a short-name statement that returns rows.

## Rules
- You have no network, credentials, sealed folder or run results. Never try to reach Databricks, Aura, Genie or a model.
- Never read, guess at or ask about the B3 question pool or its answers.
- Don't change `scripts/live/guard.py`, `src/` or `eval/`. If a probe needs a change in `src/`, stop and say so in `open_questions`.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy. `bash scripts/box_pytest.sh` with no arguments runs the full suite.

## Done when
- `bash scripts/box_pytest.sh tests/scripts/test_live_r5_probes.py` passes with zero skipped.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only the two allowed paths changed.
