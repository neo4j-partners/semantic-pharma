---
id: FB-10
type: tool
size: l
allowed_paths: [src/pharma_eval/agent/plan.py, src/pharma_eval/agent/runner.py, src/pharma_eval/bench.py, src/pharma_eval/agent/infra.py, src/pharma_eval/agent/llm.py, src/pharma_eval/agent/sql_backends.py, eval/plans/b3-smoke.yaml, tests/pharma_eval/test_plan.py, tests/pharma_eval/test_bench.py, tests/pharma_eval/test_batch_workers.py, tests/scripts/test_live_r5_errors.py]
---
# Batch workers: up to 3 questions at once

## Goal
A batch runs one run at a time today. `Phase.workers` in `src/pharma_eval/agent/plan.py` is typed `Literal[1]`, `Runner.run_all` in `src/pharma_eval/agent/runner.py` is a plain loop, and `_run_phase` in `src/pharma_eval/bench.py` checks the cap and the infra stop after each record. Let a phase run up to 3 questions at once, under the rules below.

Read `plan.py`, `runner.py` and `bench.py` first, then `src/pharma_eval/agent/infra.py` and `src/pharma_eval/agent/sql_backends.py`.

1. **The count:** `workers` becomes an int from 1 to 3. A plan with 0 or 4 fails to load, with a `ConfigError` that names the field. A higher count needs a new ruling, so don't make the maximum configurable.

2. **The unit is the question:** Group the specs `planned_runs` returns by section and question, keeping plan order. Dispatch questions in that order. A worker takes the next question and runs its arms back to back, in the seeded arm order `planned_runs` gave them. A spec's infra retries stay in the same worker, right after the failed attempt, as today.

3. **Workers 1 is today's runner:** At `workers: 1`, `run_all` runs in the calling thread, exactly as now: the same order, the same records and the same files. Use the pool only above 1.

4. **G stays at 1:** Genie has a per-workspace rate limit, and a throttled Genie call would read as a G tool error. In a phase with `workers` above 1, at most one G run is in flight at any time. A worker whose next run is G blocks until no G run is in flight. It never runs that question's later arms first, so the seeded arm order holds. Other workers' runs go on while it waits. `eval/plans/b3-g.yaml` is not yours, and it keeps `workers: 1`.

5. **One writer:** Only the calling thread appends to `runs.jsonl` and calls `on_record`, in the order runs finish. A worker thread may write its own attempt's transcript and raw log, whose names are unique per attempt.

6. **The cap:** Once `on_record` raises, no new run starts. That covers a new question, the next arm of a question in flight, and an infra retry. Runs already in flight finish. Their records are written to `runs.jsonl` and printed, so they are kept, counted and scored. Then the first error is raised again. At 3 workers the overshoot is at most 2 runs. A refused model request, `LLMRequestError`, stops the batch the same way.

7. **The infra stop reads finish order:** `infra_stop`'s "in a row" reads the section's records in the order they were written, which is finish order. Pre-registration 3 states this, so keep it exactly so. Resume still skips finished ids.

8. **The load stop:** At `workers` above 1, a SQL timeout or a rate-limit refusal stops the block.
   - **Detect by type:** Every SQL timeout starts as a `SqlTimeoutError` in `SqlBackend.classify`. Every rate-limit refusal is an HTTP 429 in the error's cause chain, on SQL, Genie or the model client. Detect each by type or status, never by free message text. Add `is_rate_limit(exc)` to `infra.py` next to `is_infra_failure`. If `LLMError` carries no status, add it in `llm.py`. For SQL timeouts, either count them in the backend per run, or match one module constant for the timeout message in the tool envelopes. Say which you chose in the PR.
   - **Never scored:** At `workers` above 1, a run with a SQL timeout or a rate-limit refusal gets `infra_error` set, starting `load stop: `, and is not retried. Scoring already leaves infra errors out.
   - **Outside the infra budget:** A `load stop: ` record counts toward none of `plan.infra_stop`'s total limit, its in-a-row count, or run exhaustion. One load event can write up to 3 such records, and they must not use up the section's infra budget or stop the `--workers 1` rerun at once. Pre-registration 3 states this rule.
   - **The stop:** No new run starts, in-flight runs finish and are written, as in item 6. `pharma-bench run` prints `load stop: <arm> <sql timeout | rate limit> at workers <n>; rerun with --workers 1 after the user's go` last, and exits `EXIT_INFRA`.
   - **Nothing drops to 1 automatically:** Add `--workers N` to `pharma-bench run`. It may only lower the phase's count. A higher value refuses with a `ConfigError`. A run of a section whose records hold a `load stop:` infra error refuses unless `--workers 1` is given. The refusal line names `--workers 1`.
   - **At workers 1:** A SQL timeout stays a tool error the model sees, under the existing rule in `infra.py`.

9. **The timeout count:** At each section's end and at any stop, `pharma-bench run` prints one line counting SQL timeouts per arm in that block: `sql timeouts: W=<n> K=<n> ...`, for the phase's arms in plan order. It prints no ids.

10. **Shared clients:** `open_runner` in `src/pharma_eval/agent/cli.py` builds one Databricks backend for every arm. `SqlBackend` caches one connection per principal, and a DB-API connection is not safe across threads. Make the cache give each thread its own connection, or lock each connection while a statement runs. Then check every other object the `Runner` shares across workers: the registries, the base tools, N's graph and warehouse, the Genie adapter and the model client. List each in the PR with why it is safe. If one is not safe and its file is outside `allowed_paths`, don't widen the task. Say so in the PR and stop.

11. **The smoke plan:** Set `workers: 3` in `eval/plans/b3-smoke.yaml`, so R5 proves the batch worker count. Change nothing else in the file. Don't add or change any question id: the driver sets that list. Don't change `eval/plans/b3.yaml`. The driver sets its count under pre-registration 3.

12. **Docstrings:** Update the module docstrings of `plan.py`, `runner.py` and `bench.py`. `plan.py` says "Runs go one at a time, so workers must be 1".

## Tests that pin today's behavior
These must still pass. Change only the two noted lines.
- `tests/pharma_eval/test_plan.py`: every test. In `test_plan_file_is_validated`, the `workers=2` case becomes `workers=4`. Add a `workers=0` case.
- `tests/pharma_eval/test_bench.py`: every test, including `test_phases_run_in_order_and_a_rerun_starts_no_finished_run`, `test_a_phase_stops_at_its_cap_and_its_infra_limit` and `test_only_a_resume_reruns_an_exhausted_run`. The `{"workers": 2}` case near line 36 becomes `{"workers": 4}`.
- `tests/pharma_eval/test_infra_runner.py` and `tests/pharma_eval/test_loop_runner.py`: every test, unchanged.
- `tests/pharma_eval/test_supply_demo_fence.py`: unchanged. `b3-smoke.yaml` is outside `RUNTIME_LAYER`, and `b3.yaml` stays the same.
- `tests/scripts/test_live_r5_errors.py`: `test_smoke_plan_runs_one_r5_phase_on_all_five_arms` expects `workers` 1. Change that one value to 3.

## New tests
Put them in `tests/pharma_eval/test_batch_workers.py`. Use the fake LLM and fake tools in `tests/pharma_eval/_harness_fakes.py`. Control timing with events or barriers, never sleeps.
- On a fixture plan at 3 workers, questions start in plan order, and each question's arms run in the seeded arm order.
- At 3 workers, the set of records equals the set at 1 worker, by run id.
- No run starts after the cap line. In-flight runs finish and their records are in `runs.jsonl`.
- The infra stop counts "in a row" in finish order, on a case where finish order and plan order differ.
- A rerun after a stop with runs in flight runs only the unfinished ids.
- A SQL timeout at 3 workers ends its run with `load stop:`, starts no new run and exits `EXIT_INFRA`. A rerun refuses without `--workers 1` and runs with it. At 1 worker the same timeout is a tool error.
- A 429 after retries at 3 workers is a load stop.
- At most one G run is in flight at once.
- When a worker's next run is G and another G run is in flight, that question's arms still run in the seeded arm order.
- `load stop: ` records count toward neither the infra total, the in-a-row count nor run exhaustion. Test each of the three.
- `--workers` above the plan's count refuses.
- Two threads never use one backend connection at once.

## Rules
- You have no network, credentials, sealed folder or run results. Never try to reach Databricks, Aura, Genie or a model.
- Never read, guess at or ask about the B3 question pool or its answers. Fixtures use made-up ids such as `XQ01`.
- Use threads from the standard library. Add no dependency.
- No stalls: end commands with `< /dev/null`, put a `timeout` on anything over a minute, use `set -euo pipefail`, never prompt (`GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat`), check a log that has gone 10 minutes without a line, and poll GitHub at most once per 60 s.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. Edit files in `/work` only; each run makes a fresh copy.

While you work, run only your own tests, by file or node id. Run the full suite, `bash scripts/box_pytest.sh` with no arguments, once at the end. It takes 4 to 6 minutes. A threaded test that hangs is a failure: give each a timeout.

Until the agent image is fixed, 8 codex-readcheck tests fail in a box. They are known and out of scope. Don't change anything to make them pass.

A credential scan checks every PR. Fixtures use obvious fakes, such as `fake-token`. Nothing in a fixture may look like a real key or token.

## Done when
- `bash scripts/box_pytest.sh tests/pharma_eval/test_batch_workers.py tests/pharma_eval/test_plan.py tests/pharma_eval/test_bench.py tests/pharma_eval/test_infra_runner.py tests/pharma_eval/test_loop_runner.py tests/pharma_eval/test_supply_demo_fence.py tests/scripts/test_live_r5_errors.py` passes with zero skipped.
- The full suite passes, apart from the 8 known codex-readcheck failures.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only the allowed paths changed.
