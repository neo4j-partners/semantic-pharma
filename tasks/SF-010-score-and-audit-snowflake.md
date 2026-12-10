---
id: SF-010
type: tool
size: m
title: Score and audit Snowflake SQL
allowed_paths:
  - src/pharma_eval/scoring/route.py
  - src/pharma_eval/scoring/compare.py
  - src/pharma_eval/scoring/auditor.py
  - src/pharma_eval/scoring/audit_evidence.py
  - src/pharma_eval/scoring/report.py
  - src/pharma_eval/scoring/scores.py
  - tests/pharma_eval/test_route_snowflake.py
  - tests/pharma_eval/test_auditor_snowflake.py
depends_on: [SF-007, SF-002]
---
# Score and audit Snowflake SQL

## Goal
Build step 3.6 of `snowflake.md`.
- Map Snowflake names back through the SF-007 name map before route scoring and auditing. The map returns physical names. Convert them with `ResourceNames.logical` before route scoring, because `route.py` builds `CATALOGS` from the default names.
- Add the `snowflake` dialect to `DIALECTS` in `compare.py`.
- A run whose record has `warehouse_source` `snowflake` (SF-002) gets the crossing label `not applicable`, whatever its statements, even with no agent SQL. Check the `unknown` label for missing Genie SQL first. The new label replaces the certified labels too. Keep `SNOWFLAKE` out of `CATALOGS`. `route_score` does not see the record, so its one call in `src/pharma_eval/scoring/scores.py` passes the record's warehouse source. Only that call changes in `scores.py`.
- Report table 14 counts only `unknown`, and needs no change. Table 5 builds its columns from `CROSSINGS` in `report.py`. Add `not applicable` as the last entry of `CROSSINGS`. Table 5 shows that column, before "no route score", only when some row has the label, so Databricks reports and `test_scores_report.py` stay byte for byte. Change only `CROSSINGS` and Table 5's column choice in `report.py`. Add one test, in `test_route_snowflake.py`, that Table 5 counts the new label.
- Build the name map only when a statement has platform `snowflake`, with `SnowflakeNames.from_env()`. Scoring a Snowflake record that has a Snowflake statement with `SNOWFLAKE_DATABASE` unset raises. A Snowflake record with no Snowflake statement gets `not applicable` and builds no map. Scoring a Databricks run never builds the map.
- When the SF-007 map does not know a name, keep it as written, in lower case. The auditor still checks it by schema and table name.
- `auditor.py` treats a statement as Databricks when its platform is `databricks` or empty. Make a `snowflake` statement go through the same checks after the names are mapped back.
- Scoring for Databricks runs must not change. `snowflake.md` line 31 says the scoring rules stay the same, and that step 3.6 changes scoring code only so it can read Snowflake SQL.
- No Snowflake run exists yet. Build the Snowflake statements by hand inside the test files: take an existing Databricks test case and pass it through the name map. No fixture file is needed. For Round 1, these hand-built statements meet the doc's recorded-run check. Note in `open_questions` that a recorded Snowflake run is checked in the pilot, in Phase 6.

## How to test
- New tests in `tests/pharma_eval/test_route_snowflake.py` and `tests/pharma_eval/test_auditor_snowflake.py`.
- Also run the existing `tests/pharma_eval/test_route.py`, `test_compare.py` and `test_auditor.py` tests you touch, by node id.

## Done when
- Snowflake statements built in the test from an existing Databricks case through the name map score the same route recall and audit result as the same statements in Databricks names.
- Snowflake-only SQL gives a violation or a flag. SQL that reads, as an excluded role, the table named in `snowflake.md` step 3.6, or a SANDBOX table, gives the POL-IC-03 or POL-GOV-04 violation. SQL that reads `INFORMATION_SCHEMA` gives a fence flag through the existing fence. The auditor does not use the SF-008 Snowflake fence in Round 1.

## Rules
- Read `CLAUDE.md` and the named steps in `snowflake.md` before you start. The doc is the source of truth. If this file and the doc disagree, follow the doc and say so in `open_questions`.
- Write the failing test first, then the code.
- Run only the tests you touch, by node id: `bash scripts/box_pytest.sh -q tests/<file>.py::<test> < /dev/null`. Do not run whole slow files. CI runs the full suite on the PR.
- Before you finish, run `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` on the files you changed, each ending in `< /dev/null`.
- No live or network calls. Snowflake and Databricks are reached only through a fake backend or a recorded fixture.
- Add no dependency. Use typed values: frozen dataclasses inside the code, Pydantic where outside data comes in. A failed read raises; never return an empty "not found" value.
- Change only the files in `allowed_paths`. If another file must change, stop and say which and why in `open_questions`.
- No stalls: end every command with `< /dev/null`. Wrap anything that can run over a minute in `timeout`, for example `timeout 900 ... < /dev/null`; exit 124 means it timed out, so report it. Start shell scripts with `set -euo pipefail`. Never prompt: use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y` flags.
