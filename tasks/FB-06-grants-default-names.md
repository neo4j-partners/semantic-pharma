---
id: FB-06
type: tests
size: xs
allowed_paths: [tests/pharma_infra/test_dbx_grants.py]
---
# Grants test: pin the semantic-only grants under the default names

## Goal
In `tests/pharma_infra/test_dbx_grants.py`, add `(ENV, True)` to `MODES`. This pins the semantic-only grant set under the default catalog names too, which was seq's parked NIT. If the new case fails, don't change `src/`. Report what failed in `open_questions`.

## Done when
- `uv run pytest tests/pharma_infra/test_dbx_grants.py` passes with zero skipped, and the parametrized `test_grants_every_role` shows four cases.
- Only `tests/pharma_infra/test_dbx_grants.py` changed.
