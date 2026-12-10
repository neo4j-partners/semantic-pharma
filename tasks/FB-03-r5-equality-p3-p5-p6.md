---
id: FB-03
type: tool
size: m
allowed_paths: [scripts/live/r5_equality.py, tests/scripts/test_live_r5_equality.py]
---
# R5: live equality runner for P3, P5 and P6

## Goal
`scripts/b2/r5_calls.py` already writes the P3, P5 and P6 equality calls offline. Build `scripts/live/r5_equality.py`, which runs each written call on both sides, D and N, under each of the four principals in `eval/config/principals.yaml`, and compares the results. Read `docs/b3/tool-contract.md`, sections "The mirrored pairs" and "Live equality at R5", and `docs/b3/b3-improved.md`, section "R5, smoke".

- **Executor:** Define `Executor = Callable[[str, dict[str, Any], Role], ToolResult]` in your module, exactly as written. It takes a tool name, the tool input and the principal's `Role`, and returns the tool's `ToolResult`. `Role` is in `src/pharma_eval/records.py`. `ToolResult` is in `src/pharma_semantic/shared/tool_contract.py`. FB-02, FB-03 and FB-04 define the same alias, and FB-05 builds executors from the live registries.
- **Refusal:** A refusal is a `ToolResult` whose `error` is not `None`. A refusal on both sides counts as equal, whatever its error text. D and N word their errors differently by design. A refusal on one side only is a difference. The reason never prints error text, because it can hold values.
- **Inputs:** `r5_calls.py` has a writer for the calls file but no reader, and you don't change it. Define `read_calls(path: Path) -> list[R5Call]` in `scripts/live/r5_equality.py`. It is `yaml.safe_load` on the file and `R5Call(**entry)` for each entry under its `calls` key. Import `R5Call` and `is_column` with `from scripts.b2.r5_calls import ...`, as `scripts/live/ready.py` imports from `scripts.b2`.
- **Each call:** Run `d(call.d_tool, input, role)` and `n(call.n_tool, input, role)`. For a P3 call, add `"role": role.value` to the input, as `r5_calls.py`'s docstring says.
- **The row rule:** Sort both sides' rows by every output column and cut them at the same 200-row cap. Define a sort key that handles `None`, such as `(value is None, value)` for each column.
  - Compare two numbers by value. They must be exactly equal when both are `int`, and agree within a relative 1e-9 when either is a `Decimal` or a `float`. So an `int` on one side and a `Decimal` of the same value on the other are equal. D's metric view and N's plain SQL can type the same number differently.
  - Compare dates, `None` and strings exactly.
  - A difference names its column in the reason.
- **Output:** An `EqualityResult` per call and principal, a frozen dataclass with `call_id: str`, `principal: str`, `equal: bool` and `reason: str`. The reason names columns but no values.
- **Entry point:** `run_equality(calls: Sequence[R5Call], d: Executor, n: Executor, roles: Sequence[Role]) -> tuple[EqualityResult, ...]`. FB-05 calls it with live D and N executors and the four roles from `load_principals` in `src/pharma_eval/agent/principals.py`. Don't add a `main`.
- **Coverage check:** `run_equality` raises `ValueError` with one line when no P3 call filters on a computed dimension. A P3 filter holds the dimension's name, not its expression, and a bare name always parses as a column. So look each P3 filter's `column` up in the metric specs and call `is_column` on that dimension's `expr`, as `filter_column` in `r5_calls.py` does. Load the specs inside `run_equality` with `load_metric_specs` from `src/pharma_semantic/shared/metric_specs.py`, with today's date, as `r5_calls.main` does. The calls read only names and dimensions, which no as-of date changes.

Tests use fake D and N executors. Fake P3 calls use real ratified metric and dimension names from the shared knowledge, or the spec lookup fails. Cover:
- equal rows, and rows in a different order;
- decimals inside and outside the tolerance, and an `int` against a `Decimal` of the same value;
- rows holding `None`;
- the 200-row cap;
- a refusal on one side only, and on both sides with different error texts, with a reason that holds neither text;
- the role added to P3 inputs;
- `read_calls` on a file that `r5_calls.write` produced;
- the missing computed-dimension filter.

## Rules
- You have no network, credentials, sealed folder or run results. Never try to reach Databricks, Aura, Genie or a model.
- Never read, guess at or ask about the B3 question pool or its answers.
- Don't change `scripts/b2/r5_calls.py`, `scripts/live/guard.py`, `src/` or `eval/`. If you need a change there, stop and say so in `open_questions`.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy.

While you work, run only your own tests, by file or node id, for example `bash scripts/box_pytest.sh tests/scripts/test_x.py::test_y`. Run the full suite, `bash scripts/box_pytest.sh` with no arguments, once at the end. It takes 4 to 6 minutes.

Until the agent image is fixed, 8 codex-readcheck tests fail in a box. They are known and out of scope. Don't change anything to make them pass.

A credential scan checks every PR. Fixtures use obvious fakes, such as `fake-token` or AWS's documented `EXAMPLE` keys. Nothing in a fixture may look like a real AWS key, a 40-character secret beside a secret-key name, a private key, or an Anthropic or GitHub token.

## Done when
- `bash scripts/box_pytest.sh tests/scripts/test_live_r5_equality.py tests/scripts/test_r5_calls.py` passes with zero skipped.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only the two allowed paths changed.
