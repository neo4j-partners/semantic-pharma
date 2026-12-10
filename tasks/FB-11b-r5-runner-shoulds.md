---
id: FB-11b
type: tool
size: m
allowed_paths: [scripts/live/r5.py, scripts/live/r5_probes.py, scripts/live/r5_equality_p1_p7.py, tests/scripts/test_live_r5.py, tests/scripts/test_live_r5_probes.py, tests/scripts/test_live_r5_equality_p1_p7.py, tests/scripts/test_live_r5_wiring.py]
---
# R5 runner: the spend ledger, keyed P7, clean errors and a wiring test

## Goal
`scripts/live/r5.py` runs every R5 check under one command. FB-11a fixed the ways it could pass with a broken tool. This task fixes the rest of the same review. Read `r5.py`, `r5_probes.py` and `r5_equality_p1_p7.py` first.

1. **The spend ledger:** R4 and R5 share the $15 cap. Today `setup` checks only the smoke plan's own cap, so R4's spend and earlier R5 attempts are not counted.
   - The driver keeps `runs-local/b3/r5-spend.yaml`. It is a YAML list. Each entry has `step`, a non-empty string, and `usd`, a number of at least 0. The driver adds one entry per R4 step and one per R5 attempt.
   - Read it with `yaml.safe_load` into a frozen pydantic model that forbids other keys. A missing or invalid file refuses with one line, naming the path and only the error's type.
   - Refuse when the ledger's total plus the smoke plan's cap is over the $15 cap. The line names the cap only, never the ledger's entries or total.
   - R5 never uses `bench.py --resume`, because a resume runs under the reserve cap, which is above R5's cap. Say so in `r5.py`'s docstring. Add a test that the dev-pass command holds no `--resume`.

2. **Client-build errors:** Any error while `_live` builds its clients prints a traceback today. That covers `require_env`, the backend, the catalog, the Neo4j wiring and the Genie client. A connection error's text can carry a host or URI. Catch errors around the client build, print one line, `r5 refused: client setup failed: <error type>`, and exit 2. Print only the type, never the message. Errors raised inside a step are still handled by `run_r5`.

3. **Keyed P7:** P7 runs once per warehouse set and principal, with no key. Add one keyed P7 call per warehouse set and principal, after the unkeyed one.
   - Some principals are rightly refused under contract 3.8, so the key can't come from each principal's own result. For each warehouse set, take the key from the first principal, in role order, whose unkeyed direct result has rows. Use the first row after the M2 sort, its `key_value` column. `REFERENCE_COLUMNS` in `src/pharma_semantic/shared/reference_sql.py` names it. Run that one key under every principal.
   - Call D and N with `{"set_name": <set>, "key": <key>}`. Run the direct statement with the keyed parameters from `reference_input(...).parameters()`. Compare the three results by the same rule as the unkeyed call, so matching refusals are equal.
   - Fail with the reason `no key to test` only when no principal's unkeyed direct result has a row for that set.
   - Add a `keyed: bool` field to `EqualityResult`, and add `keyed` to the check name in `r5.py` when it is true. Never print the key, in a name or a reason.

4. **P7's reason:** When N's result has no `meta.sql` entry, the reason becomes `N failed before its statement ran`. Add a unit test where the warehouse refuses N's statement for a principal. The fake warehouse stamps the statement, appends a failed stamp to `meta.sql` and raises, as `Warehouse.run` in `src/pharma_semantic/neo4j/tool_warehouse.py` does. The test shows the failed stamp in `meta.sql`, and an equal result when D and the direct run both refuse.

5. **The Genie read:** A Genie read error inside `run_probes` raises and hides the short-name and NULL probe results. Catch the read error inside `genie_probe` and return one failed probe, `genie read-back`, whose reason is `read failed: <error type>`. Print only the type. Also drop the 8-hex digest prefix from the mismatch reason: it becomes `read-back hash differs`.

6. **A wiring test:** No test runs `r5.py`'s closures against the real modules, so a signature mismatch would first show in a paid live run.
   - Split `_live` so one function takes the executors, the direct runner, the Genie reader, the roles and the names, and returns `R5Steps`. `_live` builds the live clients, then calls it.
   - Add `tests/scripts/test_live_r5_wiring.py`. It imports the four real modules, `r5_probes`, `r5_equality`, `r5_equality_p1_p7` and `r5_errors`, the way `r5.py` does. It builds the steps from fake executors and runs the probe, equality and P1/P7 steps. It also runs FB-11a's coverage check on what the fakes recorded. Fake the dev-pass subprocess.
   - The fakes return made-up rows. Assert the step results, not printed values.

7. **The control and coverage:** FB-11a's positive control, `POSITIVE_CONTROL` in `short_name_probe` (`r5_probes.py`), goes through the recording `_executor` in `r5.py`. It succeeds, so on its own it marks `run_sql` as covered for every arm in `CallLog`, even if every real statement fails.
   - Keep the control call out of `CallLog`. `run_sql` coverage for an arm then needs a real statement other than the control to succeed. How the control skips the log is up to you, but `short_name_probe` must still fail with `the positive control failed` when the control fails.
   - Never weaken the coverage check itself.

Update the docstrings of the three modules to match.

## Rules
- You have no network, credentials, sealed folder or run results. Never try to reach Databricks, Aura, Genie or a model.
- Never read, guess at or ask about the B3 question pool or its answers. Fixtures use made-up ids and keys.
- Don't change `scripts/live/guard.py`, `scripts/live/r5_equality.py` or `scripts/live/r5_errors.py`.
- Every subprocess call has a timeout, and stdin is `subprocess.DEVNULL`.
- Nothing prints a key, a row value, SQL, a hash or an env value.
- No stalls: end commands with `< /dev/null`, put a `timeout` on anything over a minute, use `set -euo pipefail`, never prompt (`GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat`), check a log that has gone 10 minutes without a line, and poll GitHub at most once per 60 s.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy.

While you work, run only your own tests, by file or node id, for example `bash scripts/box_pytest.sh tests/scripts/test_live_r5.py::test_y`. Run the full suite, `bash scripts/box_pytest.sh` with no arguments, once at the end. It takes 4 to 6 minutes.

Until the agent image is fixed, 8 codex-readcheck tests fail in a box. They are known and out of scope. Don't change anything to make them pass.

A credential scan checks every PR. Fixtures use obvious fakes, such as `fake-token` or AWS's documented `EXAMPLE` keys. Nothing in a fixture may look like a real AWS key, a 40-character secret beside a secret-key name, a private key, or an Anthropic or GitHub token.

Add a test for each item:
- A missing ledger, an invalid ledger, and a ledger whose total plus the plan cap is over the cap each refuse with exit 2.
- A client-build error prints one line with the type only and exits 2.
- The keyed P7 call passes on matching fakes and fails on a mismatch. With one principal refused and another holding rows, every principal's keyed check runs on that key and the refused one compares equal by the refusal rule. With no principal holding a row it fails with `no key to test`. The key never appears in the output.
- The refused-N case in item 4.
- A Genie read error returns one failed probe, and the short-name and NULL results still come back.
- A read-back hash mismatch prints `read-back hash differs` and no hex digest.
- The wiring test in item 6.
- Item 7: with fakes where the control succeeds but every other `run_sql` call fails, the `run_sql` coverage check fails for that arm. With one real `run_sql` success, it passes. The log holds no control call.

## Done when
- `bash scripts/box_pytest.sh tests/scripts/test_live_r5.py tests/scripts/test_live_r5_probes.py tests/scripts/test_live_r5_equality_p1_p7.py tests/scripts/test_live_r5_wiring.py` passes with zero skipped.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only the allowed paths changed.
