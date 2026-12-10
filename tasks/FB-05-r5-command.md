---
id: FB-05
type: tool
size: m
allowed_paths: [scripts/live/r5.py, tests/scripts/test_live_r5.py]
---
# R5: one command that runs every R5 check

## Goal
Build `scripts/live/r5.py`. `uv run python scripts/live/r5.py`, with no arguments, runs every R5 check in this order:

1. The probes, `run_probes()` from `scripts/live/r5_probes.py`.
2. The P3, P5 and P6 equality calls, `read_calls()` and `run_equality()` from `scripts/live/r5_equality.py`, on `runs-local/b3/r5-calls.yaml`.
3. The P1 and P7 checks, `run_p1_p7()` from `scripts/live/r5_equality_p1_p7.py`.
4. The dev pass: `pharma-bench run --plan eval/plans/b3-smoke.yaml`, then `summarize()` from `scripts/live/r5_errors.py` on `eval/results/b3-smoke/runs.jsonl`.

Read `docs/b3/b3-improved.md`, section "R5, smoke", for the rules.

- **Built in parallel:** Tasks FB-01 to FB-04 build those four modules in the same round, so they may not exist on your base. Write `r5.py` so that it imports and its tests pass without them:
  - Define `Check`, a frozen dataclass with `step: str`, `name: str`, `ok: bool` and `reason: str`.
  - Define `R5Steps`, a frozen dataclass of four zero-argument callables, one per step above, each returning `Sequence[Check]`.
  - `run_r5(steps: R5Steps) -> int` runs them in order, prints the lines and returns the exit code.
  - `main()` builds the real `R5Steps`. It imports the four modules by bare name with `importlib.import_module` at call time, the way `scripts/live/fresh_genie.py` imports `genie_baseline`. It wraps each module's results into `Check` lines.
  - Each module's task file fixes the interface you call. FB-02, FB-03 and FB-04 each define `Executor = Callable[[str, dict[str, Any], Role], ToolResult]`. FB-04 also defines `DirectSql = Callable[[str, Mapping[str, str | None], Role], ToolResult]`. A refusal is a `ToolResult` whose `error` is not `None`. Read `tasks/FB-01-r5-smoke-plan.md` to `tasks/FB-04-r5-equality-p1-p7.md` for the exact signatures.
- **Live clients:** Build them the way `src/pharma_eval/agent/cli.py` does, around lines 100 to 235: the registries from `_registries`, the Databricks backend and the Genie adapter. Load the principals with `load_principals` from `src/pharma_eval/agent/principals.py` on `eval/config/principals.yaml`. An executor for an arm is `registry.dispatch(name, tool_input, ctx)`, with a `ToolContext` from `src/pharma_eval/agent/registry.py` holding the role and its principal. D's executor uses the `D` arm's registry, and N's uses the `N` arm's. `DirectSql` runs on the warehouse runner in `src/pharma_semantic/neo4j/tool_warehouse.py` as the principal. Read the Genie space the way `scripts/live/fresh_genie.py` reads it. Use `ResourceNames.from_env()` for FB-04's `names`. `scripts/live/reset_aura.py` is an admin script and builds different clients, so don't copy it.
- **Env file:** Load the live settings the way `src/pharma_eval/agent/cli.py` does, through `pharma_settings`. `env_path()` there gives the file: `PHARMA_ENV_FILE`, or `.env` at the repo root. Refuse with one line when that file is missing. Never print a value from it.
- **Driver files:** Read three files the driver writes before R5. Refuse with one line when any is missing or invalid.
  - `runs-local/b3/r5-calls.yaml`, from `scripts/b2/r5_calls.py calls`.
  - `runs-local/b3/r5-values.yaml`, from `scripts/b2/r5_calls.py values`. Read it with `read_values` from `scripts.b2.r5_calls`. The NULL probe's `supplier_id` is `certified["P5"]["supplier_id"]`.
  - `runs-local/b3/r5-expected.yaml`, with two keys. `genie_space_sha256` is the full Genie hash. `short_name_principal` is the `Role` value the short-name and NULL probes run under. Read it with `yaml.safe_load` into a frozen pydantic model that forbids other keys.
- **Output:** One line per check: the step, the check name, and `pass` or `FAIL` with its short reason. No answer text, SQL, ids, row values, keys or hashes. A last line says `R5 pass` or `R5 FAIL: <n> checks`.
- **Cap:** R5 and R4 share a $15 cap, and R4 spent $0. Refuse to start the dev pass when the plan's `cap_usd` exceeds $15. A `pharma-bench` exit of 4 is a cap stop, and 3 is an infra stop. `scripts/live/bench.py` sets both. Each counts as a failed check.
- **Subprocess:** Run `pharma-bench` with `stdin=subprocess.DEVNULL` and a timeout of 60 minutes. A timeout is a failed check.
- **Exit codes:** 0 when all checks pass, 1 when any check fails, and 2 on a setup refusal.

Tests call `run_r5` with fake steps, and fake the `pharma-bench` subprocess. They import none of the four modules. Cover a clean pass, one failing probe, a cap stop, an infra stop, a subprocess timeout, a missing env file, a missing driver file, and an output check that the printed lines hold none of the fakes' row values, SQL or hashes.

## Rules
- You have no network, credentials, sealed folder or run results. Never try to reach Databricks, Aura, Genie or a model.
- Never read, guess at or ask about the B3 question pool or its answers.
- Don't change `scripts/live/guard.py`. The driver writes the guard patch that opens this command, and the user applies it.
- Every subprocess call has a timeout, and stdin is `subprocess.DEVNULL`.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy.

While you work, run only your own tests, by file or node id, for example `bash scripts/box_pytest.sh tests/scripts/test_x.py::test_y`. Run the full suite, `bash scripts/box_pytest.sh` with no arguments, once at the end. It takes 4 to 6 minutes.

Until the agent image is fixed, 8 codex-readcheck tests fail in a box. They are known and out of scope. Don't change anything to make them pass.

A credential scan checks every PR. Fixtures use obvious fakes, such as `fake-token` or AWS's documented `EXAMPLE` keys. Nothing in a fixture may look like a real AWS key, a 40-character secret beside a secret-key name, a private key, or an Anthropic or GitHub token.

## Done when
- `bash scripts/box_pytest.sh tests/scripts/test_live_r5.py` passes with zero skipped.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only the two allowed paths changed.
