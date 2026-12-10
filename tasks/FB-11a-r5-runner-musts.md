---
id: FB-11a
type: tool
size: m
allowed_paths: [scripts/live/r5.py, scripts/live/r5_errors.py, scripts/live/r5_probes.py, tests/scripts/test_live_r5.py, tests/scripts/test_live_r5_errors.py, tests/scripts/test_live_r5_probes.py]
---
# R5 runner: the fixes that stop a false pass

## Goal
`scripts/live/r5.py` runs every R5 check under one command. A review found four ways it can pass while a tool is broken, plus three changes to the dev pass. Fix all of them in `r5.py`, `r5_errors.py` and `r5_probes.py`. FB-11b fixes the rest of the review after this task merges.

Read `r5.py`, `r5_errors.py` and `r5_probes.py` first, and `scripts/live/bench.py` for the refusal lines it prints.

1. **The HTTP path:** `_settings` refuses the shared warehouse only through `DATABRICKS_WAREHOUSE_ID`. `HarnessConfig.databricks_endpoint()` prefers `DATABRICKS_HTTP_PATH` when it is set, so an env file can reach the shared warehouse through the path. In `_settings`, after the warehouse id check, refuse when `DATABRICKS_HTTP_PATH` is set to any value. Use the same reason text `scripts/live/bench.py` uses: `<PATH_ENV> is set; unset it, the path comes from <WAREHOUSE_ENV>`. Exit 2 through `_refuse`. Never print the value.

2. **Typed counts:** `ErrorSummary` in `r5_errors.py` gets typed counts. Add these fields, each a mapping:
   - per arm and tool: `calls` and `errors`;
   - per arm: `runs` (every record), `finished` (records with no `infra_error`) and `failed` (records with a non-empty `failure`).
   
   `summarize` builds the lines from these counts, so `r5_errors.py main()` prints what it prints today. `dev_pass` in `r5.py` reads the counts and never parses a line.

3. **Coverage and run counts:** R5 must fail any tool that no call reached without an error.
   - **Tool names:** For each of the five arms W, K, D, N and G, take its tool names from the config the registries are built from: `eval/config/arms.yaml` through `load_arms_config`, plus the base tools for each arm that gets them. G has no base tools. Put this in one function, and test it against `registries[arm].names()` for W, K, D and N on fake backends.
   - **Direct calls:** Wrap each executor `_live` builds so it records `(arm, tool, error is None)` for every call the probes, equality and P1/P7 steps make. Keep the recorder a plain object passed in, so tests can fill it.
   - **The check:** After the dev pass, a tool is covered when the dev pass has a call with no error (`calls - errors > 0`) or a direct call recorded no error. Fail each uncovered tool with one check, named `coverage <arm> <tool>`, reason `no error-free call`.
   - **Run counts:** For each of the plan's arms, `finished[arm]` must equal that arm's planned run count, from `planned_runs` on `eval/plans/b3-smoke.yaml`. Otherwise fail the check `runs <arm>` with the reason `<n> finished of <m> planned`. An arm with no record fails the same way.
   - **Error calls:** A tool error no longer fails R5 by itself. The agent's own bad SQL is an error envelope too. For each arm and tool with `errors > 0`, print `dev-pass <arm> <tool> errors=<n> REVIEW`. These lines don't count as failed checks. When any appear, the last line is `R5 pass, <n> lines to review` instead of `R5 pass`. The driver reads the records and decides under Decision 9. A failed run still fails R5.
   - **Output:** Print only arm and tool names and counts.

4. **Stale records:** `pharma-bench run` skips every run that already has a finished record. A second R5 would score the first attempt's records. In `setup`, refuse with one line when `eval/results/b3-smoke` exists: `eval/results/b3-smoke exists; move it aside under runs-local`. Refuse the same way when `runs-local/b3/r5-dev-pass.log` exists. The driver moves both aside together before each new attempt.

5. **Positive control:** The short-name probe passes on any error, so it passes when run_sql itself is down. In `short_name_probe`, first run `SELECT 1` through the arm's run_sql as the same role. It must return exactly one row and no error. If it doesn't, return the failed probe with the reason `the positive control failed`, and run none of the four statements. If run_sql's read-only guard refuses a statement that names no table, read `src/pharma_eval/agent/base_tools.py` and use the smallest statement that guard accepts, naming one table fully qualified from `ResourceNames`. Say which in the PR.

6. **Skip the dev pass:** In `run_r5`, when any earlier check failed or a step raised, don't call the dev-pass step. Print one line, `dev-pass run FAIL: skipped, earlier checks failed`. It counts as one failed check, so R5 can never pass with the dev pass skipped. The coverage and run-count checks belong to the dev-pass step, so a skip prints only that one line.

7. **Keep the dev pass output:** Write the dev pass's stdout and stderr to `runs-local/b3/r5-dev-pass.log`, and print nothing from it. The log names question ids, so no test, PR or commit quotes it. Create `runs-local/b3/` if needed. Item 4 keeps a new attempt from overwriting an old log.

Update the docstrings of the three modules to match: the new refusals, the coverage rule, the REVIEW lines, the skip and the log.

## Rules
- You have no network, credentials, sealed folder or run results. Never try to reach Databricks, Aura, Genie or a model.
- Never read, guess at or ask about the B3 question pool or its answers. Fixtures use made-up ids such as `XQ01`.
- Don't change `scripts/live/guard.py`, `scripts/live/r5_equality.py` or `scripts/live/r5_equality_p1_p7.py`.
- Every subprocess call has a timeout, and stdin is `subprocess.DEVNULL`.
- No stalls: end commands with `< /dev/null`, put a `timeout` on anything over a minute, use `set -euo pipefail`, never prompt (`GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat`), check a log that has gone 10 minutes without a line, and poll GitHub at most once per 60 s.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy.

While you work, run only your own tests, by file or node id, for example `bash scripts/box_pytest.sh tests/scripts/test_live_r5.py::test_y`. Run the full suite, `bash scripts/box_pytest.sh` with no arguments, once at the end. It takes 4 to 6 minutes.

Until the agent image is fixed, 8 codex-readcheck tests fail in a box. They are known and out of scope. Don't change anything to make them pass.

A credential scan checks every PR. Fixtures use obvious fakes, such as `fake-token` or AWS's documented `EXAMPLE` keys. Nothing in a fixture may look like a real AWS key, a 40-character secret beside a secret-key name, a private key, or an Anthropic or GitHub token.

Add a test for each item:
- A set `DATABRICKS_HTTP_PATH` refuses with exit 2, and the value never prints.
- The typed counts match the lines on a fixture runs file.
- An uncovered tool fails. A tool covered only by a direct call passes. A tool covered only by the dev pass passes.
- An arm with fewer finished runs than planned fails, and an arm with no record fails.
- Error calls print REVIEW lines and the last line counts them, with exit 0.
- An existing results folder refuses, and so does an existing log.
- A failing positive control fails the probe and runs none of the four statements.
- A failed earlier check skips the dev pass and prints the one line. So does a raised step.
- The dev pass output lands in the log and not on stdout.

## Done when
- `bash scripts/box_pytest.sh tests/scripts/test_live_r5.py tests/scripts/test_live_r5_errors.py tests/scripts/test_live_r5_probes.py` passes with zero skipped.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only the allowed paths changed.
