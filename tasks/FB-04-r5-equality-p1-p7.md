---
id: FB-04
type: tool
size: m
allowed_paths: [scripts/live/r5_equality_p1_p7.py, tests/scripts/test_live_r5_equality_p1_p7.py]
---
# R5: live equality for P1 and P7

## Goal
Build `scripts/live/r5_equality_p1_p7.py` for the two R5 equality checks that `scripts/b2/r5_calls.py` doesn't write. Read `docs/b3/tool-contract.md`, pairs P1 and P7 and revisions 3.8 and 3.9, and `docs/b3/b3-improved.md`, section "R5, smoke", for the rules.

- **Executor:** Define `Executor = Callable[[str, dict[str, Any], Role], ToolResult]` in your module, exactly as written. It takes a tool name, the tool input and the principal's `Role`, and returns the tool's `ToolResult`. `Role` is in `src/pharma_eval/records.py`. `ToolResult` is in `src/pharma_semantic/shared/tool_contract.py`. FB-02, FB-03 and FB-04 define the same alias, and FB-05 builds executors from the live registries.
- **Refusal:** A refusal is a `ToolResult` whose `error` is not `None`.
- **Direct SQL:** Define `DirectSql = Callable[[str, Mapping[str, str | None], Role], ToolResult]`. It takes a SQL text, its named parameters and the principal's `Role`, and runs the SQL on the warehouse as that principal. Its `result` has N's envelope keys, `columns` and `rows`. FB-05 builds it from the warehouse runner in `src/pharma_semantic/neo4j/tool_warehouse.py`.

The two checks:

1. **P1:** For each principal, make one D call to `uc_get_context` and one N call to `get_context` with the same fixed inputs. The fixed inputs are a constant in the module: a made-up question, plus `"role": role.value`. The question must match at least one concept under the shared matcher, `match_concepts` in `src/pharma_semantic/shared/concept_match.py`, so that each side's result holds tables and certified queries. A question that matches nothing fills only policies, platforms and the organization, and P1 would pass without reading the reference tables it exists to check. The question must not paraphrase any real question. Map each side's whole `result` with `names.physical_value(...)`, where `names` is a `ResourceNames` from `src/pharma_settings/resources.py`. Then compare the two value for value, not only their key sets. A difference is a tool error.
2. **P7:** The R5 check covers the warehouse sets of contract revision 3.8. Take each set's `name` from the entries of `load_knowledge().warehouse_sets` in `pharma_semantic.shared.knowledge`. They are the `warehouse:` sets in `semantic/shared/knowledge/reference_sets.yaml`. The imported sets under `semantic/shared/knowledge/reference/` read only the graph, so this check leaves them out. For each warehouse set and each principal:
   - Call D's `uc_get_reference` and N's `get_reference` with `{"set_name": <name>}` and no key.
   - Run N's SELECT directly as the principal, as a third result. The SQL is the `sql` of the first entry in `to_dict()["meta"]["sql"]` of N's result. That is the audit text, so don't use `model_view()`, which shows other text. The parameters are `reference_input({"set_name": <name>}).parameters()` from `pharma_semantic.shared.reference_sql`. If N's result has no `meta.sql` entry, the check fails with that reason.
   - Compare the rows under the same row rule as P3: sorted by every column and cut at 200 rows.
   - On a difference, report which side differs from the principal's direct result. The principal's rights govern. When D returns more than the direct result, the report says D must refuse. It never suggests widening N.

Each check returns an `EqualityResult` per principal and set: a frozen dataclass with `check: str`, `principal: str`, `set_name: str | None`, `equal: bool` and `reason: str`. The reason names fields but no values.

The entry function for FB-05 is `run_p1_p7(d: Executor, n: Executor, direct: DirectSql, roles: Sequence[Role], names: ResourceNames) -> tuple[EqualityResult, ...]`. It returns P1's results first, then P7's, in a fixed order. Don't add a `main`.

Add an offline test that the P1 question matches at least one concept under the shared matcher, with tables and certified queries in its result.

Tests use fake executors and a fake `DirectSql`. Cover an equal P1 pair, a P1 pair whose key sets match but whose values differ, a P1 pair equal only after the `ResourceNames` mapping, and P7 with D wider than the principal's rights, N wider, all three equal, and an N result with no `meta.sql`.

## Rules
- You have no network, credentials, sealed folder or run results. Never try to reach Databricks, Aura, Genie or a model.
- Never read, guess at or ask about the B3 question pool or its answers. Use a made-up question for P1, built from concept names in the shared knowledge, not from any real question.
- Don't change `scripts/live/guard.py`, `src/` or `eval/`. If you need a change there, stop and say so in `open_questions`.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy.

While you work, run only your own tests, by file or node id, for example `bash scripts/box_pytest.sh tests/scripts/test_x.py::test_y`. Run the full suite, `bash scripts/box_pytest.sh` with no arguments, once at the end. It takes 4 to 6 minutes.

Until the agent image is fixed, 8 codex-readcheck tests fail in a box. They are known and out of scope. Don't change anything to make them pass.

A credential scan checks every PR. Fixtures use obvious fakes, such as `fake-token` or AWS's documented `EXAMPLE` keys. Nothing in a fixture may look like a real AWS key, a 40-character secret beside a secret-key name, a private key, or an Anthropic or GitHub token.

## Done when
- `bash scripts/box_pytest.sh tests/scripts/test_live_r5_equality_p1_p7.py` passes with zero skipped.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only the two allowed paths changed.
