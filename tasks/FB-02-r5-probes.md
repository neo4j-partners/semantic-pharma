---
id: FB-02
type: tool
size: m
allowed_paths: [scripts/live/r5_probes.py, tests/scripts/test_live_r5_probes.py]
---
# R5: short-name, NULL-parameter and Genie read-back probes

## Goal
Build `scripts/live/r5_probes.py` with three probes. Read `docs/b3/b3-improved.md`, section "R5, smoke", for the rules. Each probe is a typed function that takes its executor or client as an argument. Each returns a `ProbeResult`, a frozen dataclass with `name: str`, `ok: bool` and `reason: str`. The reason is short and holds no row values.

- **Executor:** Define `Executor = Callable[[str, dict[str, Any], Role], ToolResult]` in your module, exactly as written. It takes a tool name, the tool input and the principal's `Role`, and returns the tool's `ToolResult`. `Role` is in `src/pharma_eval/records.py`. `ToolResult` is in `src/pharma_semantic/shared/tool_contract.py`. FB-02, FB-03 and FB-04 define the same alias, and FB-05 builds executors from the live registries.
- **Refusal:** A refusal is a `ToolResult` whose `error` is not `None`.
- **Arm registries:** FB-05 builds each arm's executor from the registry `build_registry` in `src/pharma_eval/agent/arm_tools.py` returns, with the arm's `ArmDeps` and fence, the way `_registries` in `src/pharma_eval/agent/cli.py` builds them. So the probe runs through the same fenced `run_sql` the arm runs with. Your module only receives executors. It builds no registry and no client.

The three probes:

1. **Short-name probe:** For each of the arms W, K, N and D, call that arm's `run_sql` with `{"sql": <statement>}` for four statements: `SELECT * FROM tools.context_store()`, `SELECT * FROM context_store()`, `SELECT * FROM tools.join_paths()` and `SELECT * FROM join_paths()`. Each must be a refusal with no rows. Any rows fail the probe. All calls run under the one `role` that `run_probes()` receives.
2. **NULL `material_id` probe:** Call N's `trace_supply_exposure` once with `{"supplier_id": <supplier_id>}` and no `material_id`, under the same `role`. It passes when the result is not a refusal. Rows or an empty result both pass. See `docs/b3/tool-contract.md`, pair P5.
3. **Genie read-back probe:** Call `read_space()` and hash the space with `space_sha256` from `scripts/live/genie_baseline.py`. Import it by bare name, as `scripts/live/fresh_genie.py` does. The probe passes only when the hash equals `expected_sha256`. Put the pinned prefix in one constant, `PINNED_PREFIX = "bf8299f8"`. `run_probes()` refuses an `expected_sha256` that isn't 64 lowercase hex characters or doesn't start with that prefix.

Add one entry function for FB-05:

```python
def run_probes(
    executors: Mapping[Arm, Executor],
    role: Role,
    supplier_id: str,
    read_space: Callable[[], GenieSpace],
    expected_sha256: str,
) -> tuple[ProbeResult, ...]:
```

`Arm` is in `src/pharma_eval/records.py`, and `GenieSpace` is the type `space_sha256` takes. It returns the results in a fixed order: the short-name probe for W, K, N and D, then the NULL probe, then the Genie probe. FB-05 supplies `role` and `expected_sha256` from a driver file, and `supplier_id` from `R5Values.certified["P5"]["supplier_id"]` in the values file `scripts/b2/r5_calls.py values` writes. Don't add a `main` or a command-line entry. FB-05 owns the command.

Tests use fake executors and a fake `read_space`. Cover each probe passing and failing, a short-name statement that returns rows, a NULL call that refuses, and an `expected_sha256` with the wrong prefix.

## Rules
- You have no network, credentials, sealed folder or run results. Never try to reach Databricks, Aura, Genie or a model.
- Never read, guess at or ask about the B3 question pool or its answers.
- Don't change `scripts/live/guard.py`, `src/` or `eval/`. If a probe needs a change in `src/`, stop and say so in `open_questions`.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy.

While you work, run only your own tests, by file or node id, for example `bash scripts/box_pytest.sh tests/scripts/test_x.py::test_y`. Run the full suite, `bash scripts/box_pytest.sh` with no arguments, once at the end. It takes 4 to 6 minutes.

Until the agent image is fixed, 8 codex-readcheck tests fail in a box. They are known and out of scope. Don't change anything to make them pass.

A credential scan checks every PR. Fixtures use obvious fakes, such as `fake-token` or AWS's documented `EXAMPLE` keys. Nothing in a fixture may look like a real AWS key, a 40-character secret beside a secret-key name, a private key, or an Anthropic or GitHub token.

## Done when
- `bash scripts/box_pytest.sh tests/scripts/test_live_r5_probes.py` passes with zero skipped.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only the two allowed paths changed.
