---
id: FB-08
type: tool
size: s
allowed_paths: [eval/plans/b3-g.yaml, tests/pharma_eval/test_supply_demo_fence.py, tests/pharma_eval/test_b3_arms.py]
---
# Plan file for arm G, and the RUNTIME_LAYER re-pin

## Goal
Arm G runs 30 questions, a subset drawn by `scripts/b2/g_subset_draw.py`. Give G its own plan file, `eval/plans/b3-g.yaml`, and re-pin `RUNTIME_LAYER` on the plan files as they stand. The pin is provisional. The R6 cap edits to `b3.yaml` and `b3-g.yaml` move it again, and the driver re-pins then. Read `docs/b3/b3-improved.md`, section "R6, pre-register", the "Plan files with G" item.

- **When it runs:** This task is held for round 2. It runs only after seq rules on when the draw runs and the driver commits `docs/b3/g-subset.txt` to the base branch. The draw runs at R6, unless seq approves running it before R5. If the file is missing, stop and say so in `open_questions`.
- **The draw file:** `docs/b3/g-subset.txt` is the draw's output as printed: 30 ids, one per line, then one line `sha256 <hex>`. The hex is the sha256 of the 30 id lines joined by newlines, as `g_subset_draw.py`'s docstring says. Check that the hash matches and that there are 30 distinct ids. If either check fails, stop and say so in `open_questions`.
- **The plan:** `eval/plans/b3-g.yaml` is in the shape of `eval/plans/b3.yaml`, with the same `manifest`, `harness`, top-level `questions`, `holdout_dir` and `holdout_questions`. It has one phase, named `b3-g`, with arms `[G]`. Its `sections`, `seed` and `workers` copy `b3.yaml`'s phase. Its `cap_usd` is `5`, with a `# DRIVER:` comment that the user sets the cap at R6. The phase's `questions` are the 30 ids from the draw file, in the file's order. Copy them exactly. Don't add, drop or reorder any. It must load with `Plan` from `src/pharma_eval/agent/plan.py`, and it must not contain `memory_writes`.
- **The pin:** Whether `b3-g.yaml` joins `RUNTIME_LAYER` is pending seq's ruling. This task assumes it joins. If seq rules otherwise, the driver rewrites this item before the task runs. The test's comment says every B3 arm runs the plan it pins by name, and G now runs from `b3-g.yaml`. In `tests/pharma_eval/test_supply_demo_fence.py`, add a `B3_G_PLAN = "eval/plans/b3-g.yaml"` beside `B3_PLAN`, add it to G's entry in `RUNTIME_INPUTS`, and update the comment. Then re-pin `RUNTIME_LAYER` to the value the test computes on the files as they stand. Say in the updated comment that this pin is provisional: it covers the drawn ids, and the R6 cap edits move it again.
- **`tests/pharma_eval/test_arm_runtime_inputs.py`:** It stays as is. It traces G on `b3.yaml`, and that is accepted, because both plans name the same harness. Don't change it.
- **`eval/plans/b3.yaml`:** Don't change it. The driver sets its cap at R6.
- **PR text:** Put the old and new `RUNTIME_LAYER` values in the PR description. Don't put any question id in the PR title, description or commit messages. Refer to the draw file by its path.

## Rules
- You have no network, credentials, sealed folder or run results.
- Never read, guess at or ask about the B3 question pool or its answers. The draw file holds only ids, which Decision 7 logs in the open. Don't look for anything else about them.
- Don't change `scripts/live/guard.py`, `eval/config/`, `eval/plans/b3.yaml` or `docs/`.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy.

While you work, run only your own tests, by file or node id, for example `bash scripts/box_pytest.sh tests/scripts/test_x.py::test_y`. Run the full suite, `bash scripts/box_pytest.sh` with no arguments, once at the end. It takes 4 to 6 minutes.

Until the agent image is fixed, 8 codex-readcheck tests fail in a box. They are known and out of scope. Don't change anything to make them pass.

A credential scan checks every PR. Fixtures use obvious fakes, such as `fake-token` or AWS's documented `EXAMPLE` keys. Nothing in a fixture may look like a real AWS key, a 40-character secret beside a secret-key name, a private key, or an Anthropic or GitHub token.

## Done when
- `bash scripts/box_pytest.sh tests/pharma_eval/test_supply_demo_fence.py tests/pharma_eval/test_b3_arms.py tests/pharma_eval/test_arm_runtime_inputs.py` passes with zero skipped.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only allowed paths changed.
