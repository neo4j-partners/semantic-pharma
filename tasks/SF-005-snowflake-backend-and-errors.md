---
id: SF-005
type: tool
size: m
title: Snowflake SQL backend and error rules
allowed_paths:
  - src/pharma_eval/agent/sql_backends.py
  - src/pharma_eval/agent/infra.py
  - pyproject.toml
  - tests/pharma_eval/test_snowflake_backend.py
  - tests/pharma_eval/test_infra_snowflake.py
  - tests/fixtures/snowflake/backend/
depends_on: [SF-004]
---
# Snowflake SQL backend and error rules

## Goal
Build steps 2.4 and 2.5 of `snowflake.md`.
- Write `snowflake_backend()` next to `databricks_backend()`, reusing `DbApiBackend`. Each connection opens with the role's user, key, role, warehouse and database, and sets `STATEMENT_TIMEOUT_IN_SECONDS`. It takes SF-004's `SnowflakeEndpoint` (account, warehouse, database) as an argument, as `databricks_backend` takes `DatabricksEndpoint`, and does not read the endpoint from the environment. `snowflake_connect` gets the role's user and key path when it opens the connection by calling SF-004's `SnowflakeCredentials.sign_in(env)`, which is merged in `next`. It returns a frozen `SnowflakeSignIn` (user, private_key_path, role) or raises one error naming every unset key. Take the endpoint from SF-004's `HarnessConfig.snowflake_endpoint(env)`, also in `next`. Do not rebuild either. `sign_in` does not read the key file: when the key file is missing, `snowflake_connect` raises a clear error that names the env key holding the path, and never prints the file's contents. `principals.py` does not change.
- The backend raises if a caller passes parameters. Round 1 needs none.
- The Snowflake backend turns a `Decimal` into a float. Leave the shared `plain_value` and `tests/pharma_eval/test_plain_value.py` unchanged: Databricks runs show decimals as strings today (`loop.py`), and a Databricks run must not change.
- Expose `snowflake_connect(credentials, endpoint, timeout_s)` in `sql_backends.py`. It opens one driver connection and sets `role=` explicitly. `snowflake_backend` uses it, and SF-012 reuses it for the auditor's sign-in.
- The private key is unencrypted, and there is no passphrase setting. Pass the key path to the driver's own private-key-file connect argument, with no password. Do not import `cryptography`, which is not a direct dependency.
- Remove the `DEP002` ignore for `snowflake-connector-python` that PR #55 added to `pyproject.toml`, since this task imports the driver. If strict mypy reports untyped calls into the driver's error classes, you may also add that module, such as `snowflake.connector.errors`, to `untyped_calls_exclude`, as `databricks.sql.exc` is today. Change no other line in `pyproject.toml`.
- Teach `src/pharma_eval/agent/infra.py` the driver's network errors, sign-in server errors and 429 or 5xx errors. A statement timeout becomes a `SqlTimeoutError`.
- Also teach `_rate_limited` in `infra.py` the driver's 429, so a Snowflake run with more than 1 worker trips the load stop as a Databricks run does. Keep the Databricks 429 handling unchanged. Detect the Snowflake 429 by the driver's typed class `snowflake.connector.errors.TooManyRequests`, which driver 4.8.1 raises for HTTP 429, searched along the `__cause__` chain as `is_rate_limit` does. Use the error number only as a fallback. Never match message text (`CLAUDE.md`). If no typed signal survives the driver's own retries, the error still ends the run as an infrastructure failure. Say so in `open_questions`.
- Build recorded driver errors under `tests/fixtures/snowflake/backend/` from the driver's own exception classes. Do not connect to anything.

## How to test
- New tests in `tests/pharma_eval/test_snowflake_backend.py` and `tests/pharma_eval/test_infra_snowflake.py`.
- Also run the existing `tests/pharma_eval/test_infra.py` tests that cover what you change, by node id, as a regression check, including the Databricks 429 cases. Do not edit that file. New cases go only in `test_infra_snowflake.py`.

## Done when
- Step 2.4: A fake connection shows the role and timeout are set. Rows stop at the row limit, and the truncation flag is right. On a Snowflake run, a `Decimal` reaches the model as a number. A Databricks value is unchanged.
- Step 2.5: Recorded driver errors show three things. A dropped connection ends the run as an infrastructure failure. A timeout reaches the model as a timeout. A bad column reaches the model as a SQL error.

## Rules
- Read `CLAUDE.md` and the named steps in `snowflake.md` before you start. The doc is the source of truth. If this file and the doc disagree, follow the doc and say so in `open_questions`.
- Write the failing test first, then the code.
- Run only the tests you touch, by node id: `bash scripts/box_pytest.sh -q tests/<file>.py::<test> < /dev/null`. Do not run whole slow files. CI runs the full suite on the PR.
- Before you finish, run `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` on the files you changed, each ending in `< /dev/null`.
- No live or network calls. Snowflake and Databricks are reached only through a fake backend or a recorded fixture.
- Add no dependency. Use typed values: frozen dataclasses inside the code, Pydantic where outside data comes in. A failed read raises; never return an empty "not found" value.
- Change only the files in `allowed_paths`. If another file must change, stop and say which and why in `open_questions`.
- No stalls: end every command with `< /dev/null`. Wrap anything that can run over a minute in `timeout`, for example `timeout 900 ... < /dev/null`; exit 124 means it timed out, so report it. Start shell scripts with `set -euo pipefail`. Never prompt: use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y` flags.
