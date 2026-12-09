---
id: FB-07
type: tool
size: s
allowed_paths: [scripts/b3_as_of_check.py, tests/scripts/test_b3_as_of_check.py]
---
# As-of date check for a question folder

## Goal
Build `scripts/b3_as_of_check.py`. Given a question folder and the data manifest, it checks that every question's as-of date equals the manifest's date, so K's prompt can hold one date. It prints only the result: `as-of check pass: <n> questions` or `as-of check FAIL: <n> questions differ`, with no question ids, text or dates. Exit codes are 0 on pass, 1 on a mismatch and 2 when a file can't be read.

- **Questions:** Read them through the existing loaders in `src/pharma_eval/questions.py`.
- **Manifest date:** Read it through the existing manifest model. Find the right one among `src/pharma_load/manifest.py` and `src/pharma_semantic/shared/manifest.py`, and say which in the PR.
- **No new parsers:** Add no new YAML or JSON parser.
- **Where it runs:** The driver runs this script on the sealed folder, which you can't see. Your tests use made-up question files in `tmp_path`.

Tests cover all dates equal, one date different, a question with no as-of date, and an unreadable file. Include a test that the output holds no id or date from the fixtures.

## Rules
- You have no network, credentials, sealed folder or run results.
- Never read, guess at or ask about the B3 question pool or its answers. Fixtures use made-up questions only.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy. `bash scripts/box_pytest.sh` with no arguments runs the full suite.

## Done when
- `bash scripts/box_pytest.sh tests/scripts/test_b3_as_of_check.py` passes with zero skipped.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only the two allowed paths changed.
