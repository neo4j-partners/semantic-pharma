---
id: FB-06
type: tests
size: xs
allowed_paths: [tests/pharma_infra/test_dbx_grants.py]
---
# Grants test: pin the semantic-only grants under the default names

## Goal
In `tests/pharma_infra/test_dbx_grants.py`, add `(ENV, True)` to `MODES`. This pins the semantic-only grant set under the default catalog names too, which was seq's parked NIT. If the new case fails, don't change `src/`. Report what failed in `open_questions`.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy.

While you work, run only your own tests, by file or node id, for example `bash scripts/box_pytest.sh tests/scripts/test_x.py::test_y`. Run the full suite, `bash scripts/box_pytest.sh` with no arguments, once at the end. It takes 4 to 6 minutes.

Until the agent image is fixed, 8 codex-readcheck tests fail in a box. They are known and out of scope. Don't change anything to make them pass.

A credential scan checks every PR. Fixtures use obvious fakes, such as `fake-token` or AWS's documented `EXAMPLE` keys. Nothing in a fixture may look like a real AWS key, a 40-character secret beside a secret-key name, a private key, or an Anthropic or GitHub token.

## Done when
- `bash scripts/box_pytest.sh tests/pharma_infra/test_dbx_grants.py` passes with zero skipped, and the parametrized `test_grants_every_role` shows four cases.
- Only `tests/pharma_infra/test_dbx_grants.py` changed.
