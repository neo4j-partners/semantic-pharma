---
id: FB-01
type: tool
size: m
allowed_paths: [eval/plans/b3-smoke.yaml, scripts/live/r5_errors.py, tests/scripts/test_live_r5_errors.py, src/pharma_eval/records.py, src/pharma_eval/agent/runner.py, tests/pharma_eval/test_loop_runner.py]
---
# R5: smoke plan, a per-call error flag and the tool-error summary

## Goal
B3's R5 step runs one dev pass on each arm, W, K, D, N and G. It records tool errors only. Read `docs/b3/b3-improved.md`, section "R5, smoke", for the rules.

The dev pass reuses the existing runner, `pharma-bench run --plan`. Don't write a new runner. Build three things.

1. **`eval/plans/b3-smoke.yaml`:** A plan in the shape of `eval/plans/b3-dry.yaml`.
   - Copy `harness`, the top-level `questions`, `holdout_dir` and `holdout_questions` from `b3-dry.yaml`. Set `manifest` to `runs-local/b3/smoke-manifest.json`.
   - It has one phase, named `b3-smoke`, with `sections: [r5]`, arms `[W, K, D, N, G]`, `seed: 647153806`, `workers: 1` and `cap_usd: 5`.
   - Copy the phase's `questions` list from `b3-dry.yaml` unchanged, and add a `# DRIVER:` comment above it. `Phase.questions` in `src/pharma_eval/agent/plan.py` can't be empty. The driver confirms or replaces the list before R5. Don't add, remove or invent ids.
   - The plan must load with `Plan` from `src/pharma_eval/agent/plan.py`. It must not contain `memory_writes`, as `tests/pharma_eval/test_b3_arms.py` checks.
2. **A per-call error flag in the run records:** Today a record can't tell which tool call failed. `ToolUse` in `src/pharma_eval/records.py` holds only `tool` and `turn`. The flag exists as `ToolCallLog.is_error` in `src/pharma_eval/agent/loop.py`, but `src/pharma_eval/agent/runner.py` drops it where it builds `tool_uses`.
   - Add `is_error: bool = False` to `ToolUse`, after `turn`. A record written before this change has no `is_error` key. It must still load through `RunRecord.from_dict`, with `is_error` read as `False`.
   - In `runner.py`, write the flag: `ToolUse(c.name, c.step, c.is_error)`.
   - `contracts/results.schema.json` already allows an optional boolean `is_error` on `ToolUse`. If `tests/pharma_semantic_shared/test_results_schema.py` fails on `is_error`, stop and say so in `open_questions`. Don't edit `contracts/`.
   - In `tests/pharma_eval/test_loop_runner.py`, add a test that a failing tool call gives `is_error` true on its `ToolUse`. Update an existing assertion there only if the new field changes what it compares.
   - Records written before this change have `tool_uses` entries without `is_error`. Add a test in `tests/pharma_eval/test_loop_runner.py` that builds a made-up record in that old shape in `tmp_path`, loads it with `read_runs`, and finds every `is_error` read as `False`. Don't open, read or copy anything under `eval/results/`.
   - `src/pharma_eval/scoring/route.py` and `src/pharma_eval/scoring/scores.py` read `ToolUse` but need no change, because the new field has a default. `tests/pharma_eval/test_route.py` and `tests/pharma_eval/test_scores_report.py` must still pass unchanged.
3. **`scripts/live/r5_errors.py`:** A script that reads `eval/results/b3-smoke/runs.jsonl` with `read_runs` from `src/pharma_eval/records.py`. Add no other record reader, and don't read `raw/` or `transcripts/`.
   - For each arm and tool, it prints one line: the arm, the tool name, the number of calls and the number of calls with `is_error` true, from `RunRecord.tool_uses`.
   - For each arm, it prints one line with the number of failed runs. A failed run is a record whose `failure` property is not empty: an infra error, a context-too-long stop, a turn-limit stop or an empty answer. R5 counts a failed run as a tool error.
   - A final line names the arms or tools with any error or failed run, or says `no tool errors`.
   - The summary covers only tools that were called, and the driver checks tool coverage by reading the per-tool lines.
   - It prints no answer text, SQL, question ids, row values or keys.
   - Expose `summarize(path: Path) -> ErrorSummary`. `ErrorSummary` is a frozen dataclass with `lines: tuple[str, ...]` and `ok: bool`. FB-05 calls it. Add a `main()` too, so the driver can run the script alone.
   - Exit 0 when there are no errors, 1 when any tool errored or any run failed, and 2 when the file is missing or a record can't be read.

Tests use records written in `tmp_path` from the record models, with made-up questions and answers. Include a test that a record holding answer text and SQL produces output containing neither.

## Rules
- You have no network, credentials, sealed folder or run results. Never try to reach Databricks, Aura, Genie or a model.
- Never read, guess at or ask about the B3 question pool or its answers. Fixtures use made-up questions only.
- Don't change `scripts/live/guard.py`, `contracts/`, `eval/config/`, `eval/results/` or `eval/plans/b3.yaml`.
- Change no other field of `ToolUse` or `RunRecord`.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy.

While you work, run only your own tests, by file or node id, for example `bash scripts/box_pytest.sh tests/scripts/test_x.py::test_y`. Run the full suite, `bash scripts/box_pytest.sh` with no arguments, once at the end. It takes 4 to 6 minutes.

Until the agent image is fixed, 8 codex-readcheck tests fail in a box. They are known and out of scope. Don't change anything to make them pass.

A credential scan checks every PR. Fixtures use obvious fakes, such as `fake-token` or AWS's documented `EXAMPLE` keys. Nothing in a fixture may look like a real AWS key, a 40-character secret beside a secret-key name, a private key, or an Anthropic or GitHub token.

## Done when
- `bash scripts/box_pytest.sh tests/scripts/test_live_r5_errors.py tests/pharma_eval/test_b3_arms.py tests/pharma_eval/test_loop_runner.py tests/pharma_semantic_shared/test_results_schema.py tests/pharma_eval/test_route.py tests/pharma_eval/test_scores_report.py` passes with zero skipped.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only the allowed paths changed.
