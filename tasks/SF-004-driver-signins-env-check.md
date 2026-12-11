---
id: SF-004
type: tool
size: m
title: Snowflake driver, sign-ins per role and the environment check
allowed_paths:
  - eval/config/principals.yaml
  - src/pharma_eval/agent/principals.py
  - src/pharma_eval/agent/config.py
  - tests/pharma_eval/test_snowflake_principals.py
  - tests/pharma_eval/test_needed_env_snowflake.py
  - tests/pharma_eval/test_supply_demo_fence.py
  - tests/pharma_eval/_harness_fakes.py
depends_on: [SF-002]
---
# Snowflake driver, sign-ins per role and the environment check

## Goal
Build steps 2.2 and 2.3 of `snowflake.md`. Step 2.1 is done: `next` already has `snowflake-connector-python>=4.8.1,<5` in `pyproject.toml` and `uv.lock`, with its `DEP002` ignore. Do not change `pyproject.toml` or `uv.lock`.
- Add a `snowflake:` block per role and one for the auditor to `eval/config/principals.yaml`. The auditor's Snowflake role is `PHARMA_AUDITOR`, as SF-003 creates it. It holds `.env` names only, never values. A Pydantic model reads each block.
- `load_principals` turns every key under `principals:` into a `Role`, which has only the four benchmark roles. So put the auditor under a top-level `auditor:` key, with its name and a `snowflake:` block holding `role: PHARMA_AUDITOR`. Read it with its own loader, `load_snowflake_auditor(path)`, which returns the same credentials model. Do not make the auditor a `Role` or put it under `principals:`. SF-006 and SF-012 use this loader.
- The four role blocks reach `needed_env` through `Principal`. Add `snowflake: SnowflakeCredentials | None = None` to `Principal`, and have `load_principals` parse each role's `snowflake:` block the way `_databricks` does. Its role handling and its every-role check stay the same. `Principal.credential_keys` keeps returning only the Databricks keys, because `tests/pharma_eval/test_harness_setup.py` checks that.
- Add a Snowflake service to the `Service` enum. `needed_env` asks for the Snowflake names on a Snowflake run and the Databricks warehouse names on a Databricks run. Both need the AI Gateway profile.
- `endpoint_env(Service.SNOWFLAKE)` returns `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_WAREHOUSE` and `SNOWFLAKE_DATABASE`, as the Databricks branch returns its host and warehouse path. Add a frozen `SnowflakeEndpoint(account, warehouse, database)` next to `DatabricksEndpoint`. SF-005 takes it.
- One shared service user holds all four roles, and the auditor has its own user. Each role block still names its own `.env` keys: `PHARMA_SF_<ROLE>_USER` and `PHARMA_SF_<ROLE>_PRIVATE_KEY_PATH`, with `<ROLE>` one of FIELD_SALES, COMP_ANALYST, MARKET_ACCESS, SUPPLY_PLANNER and AUDITOR. These names are already in `.env.sample`. The operator enters the same shared user in all four role keys. The Snowflake role name is not a secret and has no `.env` key: write it literally in each block, for example `role: FIELD_SALES`.
- Each sign-in sets its role explicitly when the session opens. Never rely on a default role. In this task, make `role` a required, non-empty field of the credentials model. SF-005 passes it on every connect.
- A Snowflake run's environment check does not ask for the auditor's names. `needed_env(Service.SNOWFLAKE)` asks for the three `SNOWFLAKE_*` endpoint names and the user and key path of each role in `needs`, as the Databricks check does today. SF-012's preflight checks the auditor's names.
- `RUNTIME_LAYER` in `tests/pharma_eval/test_supply_demo_fence.py` hashes `eval/config/*.yaml`, so the new `principals.yaml` changes it. Re-pin `RUNTIME_LAYER` to the hash the new file gives. Above the constant, add a short comment: `aba9a2b2...` is the pre-Snowflake B3 value in `docs/b3/preregistration-3.md:170`; B3 is cancelled, and SF-004 moved the pin for the Snowflake sign-in names in `principals.yaml`. Change no other line in that file, and leave `docs/b3/` unchanged.
- `tests/pharma_eval/_harness_fakes.py` builds `EVERYTHING` from every `Service`, which now includes Snowflake. Change it to `EVERYTHING = dict.fromkeys(set(Service) - {Service.SNOWFLAKE}, EVERY_ROLE)`, with a one-line comment saying a run never needs both warehouses. Leave `tests/pharma_eval/test_harness_environment.py` unchanged.
- Since that drops Snowflake from the shared harness test, add a test in `test_needed_env_snowflake.py` that `require_environment` names each unset Snowflake key when Snowflake is needed.
- Add `SnowflakeCredentials.sign_in(env)` and `HarnessConfig.snowflake_endpoint(env)`, which builds a `SnowflakeEndpoint` from the three `SNOWFLAKE_*` names. SF-005 and SF-012 use them.
- `eval/config/` is a sensitive path, so an agent (seq or world) merges it into `next` after a review and green checks, and the user checks it later.

## How to test
- New tests in `tests/pharma_eval/test_snowflake_principals.py` and `tests/pharma_eval/test_needed_env_snowflake.py`.
- Run each by node id through `bash scripts/box_pytest.sh`.

## Done when
- Step 2.1: Done in `next`. `uv run pytest` passes with the driver installed.
- Step 2.2: An unset key path raises one error. The error lists every missing name and never shows a value.
- Step 2.3: Unit tests show that `needed_env` and `require_environment` in `config.py` ask for and report the endpoint names and each needed role's names on a Snowflake run, and not the auditor's. The message lists every unset name. SF-012 makes the run command use them, so do not change `cli.py`.

## Rules
- Read `CLAUDE.md` and the named steps in `snowflake.md` before you start. The doc is the source of truth. If this file and the doc disagree, follow the doc and say so in `open_questions`.
- Write the failing test first, then the code.
- Run only the tests you touch, by node id: `bash scripts/box_pytest.sh -q tests/<file>.py::<test> < /dev/null`. Do not run whole slow files. CI runs the full suite on the PR.
- Before you finish, run `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` on the files you changed, each ending in `< /dev/null`.
- No live Snowflake or Databricks calls. Both are reached only through a fake backend or a recorded fixture.
- Add no other dependency. Use typed values: frozen dataclasses inside the code, Pydantic where outside data comes in. A failed read raises; never return an empty "not found" value.
- Change only the files in `allowed_paths`. If another file must change, stop and say which and why in `open_questions`.
- No stalls: end every command with `< /dev/null`. Wrap anything that can run over a minute in `timeout`, for example `timeout 900 ... < /dev/null`; exit 124 means it timed out, so report it. Start shell scripts with `set -euo pipefail`. Never prompt: use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y` flags.
