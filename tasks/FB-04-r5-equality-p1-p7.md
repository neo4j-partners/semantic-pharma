---
id: FB-04
type: tool
size: m
allowed_paths: [scripts/live/r5_equality_p1_p7.py, tests/scripts/test_live_r5_equality_p1_p7.py]
---
# R5: live equality for P1 and P7

## Goal
Build `scripts/live/r5_equality_p1_p7.py` for the two R5 equality checks that `scripts/b2/r5_calls.py` doesn't write. Read `docs/b3/tool-contract.md`, pairs P1 and P7, and `docs/b3/b3-improved.md`, section "R5, smoke", for the rules.

1. **P1:** For each principal in `eval/config/principals.yaml`, make one D call to `uc_get_context` and one N call to `get_context` with the same fixed inputs. Compare the whole result value for value, after both sides pass through the `ResourceNames` mapping in `src/pharma_settings/resources.py`, not only the key sets. The fixed inputs are a constant in the module: a made-up generic question and that principal's role. A difference is a tool error.
2. **P7:** For each reference set and each principal, call D's `uc_get_reference` and N's `get_reference`. Also run N's SELECT directly as the principal, as a third result. On a difference, report which side differs from the principal's direct result. The principal's rights govern. The report says D must refuse, and it never suggests widening N. Find the reference set names in the shared knowledge, under `semantic/shared/knowledge/reference/`.

Each check returns a typed result per principal and set: equal or not, with a short reason that names fields but no values. Add a function that the R5 command, task FB-05, calls with live executors. Don't add a `main`.

Tests use fake executors. Cover an equal P1 pair, a P1 pair whose key sets match but whose values differ, a P1 pair equal only after `ResourceNames`, and P7 with D wider than the principal's rights, N wider, and all three equal.

## Rules
- You have no network, credentials, sealed folder or run results. Never try to reach Databricks, Aura, Genie or a model.
- Never read, guess at or ask about the B3 question pool or its answers. Use a made-up question for P1.
- Don't change `scripts/live/guard.py`, `src/` or `eval/`. If you need a change there, stop and say so in `open_questions`.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy. `bash scripts/box_pytest.sh` with no arguments runs the full suite.

## Done when
- `bash scripts/box_pytest.sh tests/scripts/test_live_r5_equality_p1_p7.py` passes with zero skipped.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only the two allowed paths changed.
