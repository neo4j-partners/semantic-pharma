# Setup and run the LangGraph replacement

**On this Mac, paste steps 1 and 2 into Terminal.** They use the existing checkout and run synthetic cases locally. The first sync may download Python and packages. You need no cloud credentials, Docker, Codex session or running MLflow server.

| Goal | Go to |
|---|---|
| First run or refresh after code changes | [1. Setup](#1-setup) → [2. Run and replay](#2-run-and-replay) |
| Repeat a run, inspect traces or recover | [3. Results and recovery](#3-results-and-recovery) |
| Verify a change before integration | [4. Offline checks](#4-offline-checks) |
| Preview the team or hand work to opopo | [5. Team](#5-team) |
| Check Azure and Snowflake configuration | [6. Platform setup](#6-platform-setup) |
| Decide what can run next | [7. Cutover](#7-cutover) |

## 1. Setup

These commands use macOS zsh, Git, `uv` and GNU `timeout`. The project pins Python 3.14. Use the project executables even if `python3` points to 3.15. On this Mac the tools are already installed. On a new Mac with Homebrew, install missing tools with `brew install uv coreutils`.

<details>
<summary>New checkout only — skip if semantic-pharma already exists</summary>

Use your existing GitHub SSH access. This clones the integration branch without changing another checkout.

```bash
(
  set -euo pipefail
  mkdir -p "$HOME/projects/neo4j-field"
  cd "$HOME/projects/neo4j-field"
  test ! -e semantic-pharma
  timeout 300 git clone --single-branch --branch integration/langgraph-mlflow git@github.com:neo4j-partners/semantic-pharma.git semantic-pharma < /dev/null
)
```

</details>

Check the branch and revision. The working branch here is `replacement/langgraph-mlflow`. The published branch is `integration/langgraph-mlflow`. The block stops on other branches and leaves existing edits in place.

```bash
(
  set -euo pipefail
  cd "$HOME/projects/neo4j-field/semantic-pharma"
  git status -sb
  git rev-parse --short HEAD
  case "$(git branch --show-current)" in
    replacement/langgraph-mlflow|integration/langgraph-mlflow) ;;
    *) echo "Check the branch before continuing." >&2; exit 1 ;;
  esac
  uv --version
  command -v timeout
  unset UV_PROJECT_ENVIRONMENT
  timeout 600 uv sync --locked --inexact --python 3.14 < /dev/null
  .venv/bin/python --version
  timeout 90 .venv/bin/pharma-candidate --help < /dev/null
)
```

Look for Python 3.14 and the `--output-dir` and `--section` options. The sync respects `uv.lock` and keeps extra packages already installed. If the lock check fails, verify the checkout before changing any dependencies.

## 2. Run and replay

Paste the whole block. Each run gets a private folder outside Git. The first printed line starts with `export RUN_ROOT=`. **Save that line** and paste it in any terminal where you want to inspect this run later. The block itself needs no edits.

```bash
(
  set -euo pipefail
  umask 077
  cd "$HOME/projects/neo4j-field/semantic-pharma"
  base="$HOME/.local/share/semantic-pharma"
  mkdir -p "$base"
  run_root="$(mktemp -d "$base/run.XXXXXXXX")"
  printf 'export RUN_ROOT=%q\n' "$run_root"
  export MLFLOW_DISABLE_TELEMETRY=true LANGSMITH_TRACING=false
  timeout 180 .venv/bin/pharma-candidate --output-dir "$run_root/demo" < /dev/null
  timeout 180 .venv/bin/pharma-candidate --output-dir "$run_root/section" --section init < /dev/null
  timeout 180 .venv/bin/pharma-candidate --output-dir "$run_root/section" --section resume < /dev/null > "$run_root/resume.json"
  cp "$run_root/section/report.json" "$run_root/before-replay.json"
  timeout 180 .venv/bin/pharma-candidate --output-dir "$run_root/section" --section replay < /dev/null > "$run_root/replay.json"
  cmp "$run_root/before-replay.json" "$run_root/section/report.json"
  .venv/bin/python -c '
import json, sys
from pathlib import Path
report = json.loads(Path(sys.argv[1]).read_text())
if (report["status"], report["completed"], report["billed_micros"]) != ("complete", 4, 0):
    raise SystemExit("Unexpected report. Keep this folder for review.")
print("PASS — 4 cases complete, zero billed, identical replay")
' "$run_root/section/report.json"
  printf 'export RUN_ROOT=%q\n' "$run_root"
)
```

| Stage | Expected result |
|---|---|
| Smoke test | `The total is 42.`, `strict` equals 1 and both policy flags are false. |
| Initialize | `paused` after one completed case. This is intentional. |
| Resume | Four cases complete across warehouse tools alone (W) and warehouse tools with knowledge (K). |
| Replay | The saved evidence reproduces the report exactly. The block prints `PASS`. |

These are two invented questions. They test the workflow and say nothing about real model accuracy or warehouse performance.

## 3. Results and recovery

Paste the printed `export RUN_ROOT=…` line first. If you lost it, list the newest run folders with `ls -td "$HOME"/.local/share/semantic-pharma/run.* | head` and choose the correct one.

```bash
(
  set -euo pipefail
  cd "$HOME/projects/neo4j-field/semantic-pharma"
  cd "${RUN_ROOT:?Paste the export line from step 2 first}/section"
  ls -lh
  head -c 800 report.json
  printf '\n'
)
```

For a visual trace view, run this optional block in a second terminal after exporting the same path. Open [local MLflow](http://127.0.0.1:5050), select the experiment and open **Traces**. Stop the server with Control-C before replaying. It also stops automatically after one hour.

```bash
(
  set -euo pipefail
  cd "${RUN_ROOT:?Paste the export line from step 2 first}/section"
  test -s tracking.db
  export MLFLOW_DISABLE_TELEMETRY=true
  timeout 3600 "$HOME/projects/neo4j-field/semantic-pharma/.venv/bin/mlflow" ui --backend-store-uri "sqlite:///$PWD/tracking.db" --host 127.0.0.1 --port 5050 --workers 1 < /dev/null
)
```

**To repeat a completed section**, use the following block. For a clean, intentional pause after `init`, change only `replay` to `resume`. Start a new independent rehearsal by repeating step 2.

```bash
(
  set -euo pipefail
  cd "$HOME/projects/neo4j-field/semantic-pharma"
  test -s "${RUN_ROOT:?Paste the export line from step 2 first}/section/section.db"
  timeout 180 .venv/bin/pharma-candidate --output-dir "$RUN_ROOT/section" --section replay < /dev/null
)
```

**If a command fails**, stop at the first error. Exit 124 means the timeout expired. If a writer is active, wait for it. Keep the entire folder together, including the locks, SQLite databases, manifest, attempts, history, audits and observations. Leave incomplete evidence untouched for opopo to reconcile. Never force recovery by deleting a lock, editing a manifest or running two writers. Keep raw evidence out of Git.

The locked environment can warn about Snowflake’s optional pandas/PyArrow versions and missing MLflow tool inputs. The offline rehearsal passed with both warnings. Keep the lock in place and use the checks below before relying on changed dependencies or traces.

## 4. Offline checks

Run the focused pilot safeguards and launcher tests first.

```bash
(
  set -euo pipefail
  cd "$HOME/projects/neo4j-field/semantic-pharma"
  timeout 300 .venv/bin/python -m pytest -q --disable-socket tests/pharma_eval/replacement/verification/test_pilot.py < /dev/null
  timeout 180 .venv/bin/python -m unittest discover -s replacement-project/team -p test_launcher.py < /dev/null
)
```

Before integration, run the full offline checks once on the revision being reviewed. Also repeat the [legacy import isolation check](README.md#repeat-the-offline-isolation-check) before recommending cutover. Save the revision and results for opopo.

```bash
(
  set -euo pipefail
  cd "$HOME/projects/neo4j-field/semantic-pharma"
  git rev-parse HEAD
  git diff --check
  timeout 180 .venv/bin/ruff check < /dev/null
  timeout 180 .venv/bin/ruff format --check < /dev/null
  timeout 600 .venv/bin/mypy < /dev/null
  timeout 300 .venv/bin/lint-imports < /dev/null
  timeout 180 .venv/bin/deptry src < /dev/null
  timeout 1800 .venv/bin/python -m pytest -q < /dev/null
)
```

## 5. Team

**Preview only.** This shows the phase 6 readiness assignment (6C) and permissions. It opens no sessions and masks thread IDs.

```bash
(
  set -euo pipefail
  cd "$HOME/projects/neo4j-field/semantic-pharma"
  .venv/bin/python replacement-project/start-agent-team --phase 6 --wave 1 --dry-run < /dev/null
)
```

**Optional real readiness review.** The private contact file already exists in this checkout. On a new checkout, follow [local contacts](team/README.md#set-up-local-contacts) to supply the four distinct thread IDs for opopo, dbx, snow and xol. Keep the file out of Git. Check the login separately.

```bash
codex login status
```

Continue only with the existing ChatGPT Codex allowance. If the CLI shows an API key or no login, stop and select the intended ChatGPT account with `codex login`. This next block spends Codex allowance and requests a read-only review. It never starts a benchmark.

```bash
(
  set -euo pipefail
  cd "$HOME/projects/neo4j-field/semantic-pharma"
  test -s replacement-project/team/threads.local.toml
  timeout 11000 .venv/bin/python replacement-project/start-agent-team --phase 6 --wave 1 < /dev/null
)
```

Check the printed private report directory. `READY_FOR_REVIEW` means a handoff awaits review. The launcher can notify opopo when a task finishes independently of any timer.

**To start the next implementation work**, paste this into the existing opopo chat. The [review assignments](13-cutover-review.md#next-assignments) use different names from the launcher’s phase numbers. A1, B1 and C1 have no launcher flags.

```text
opopo, coordinate the offline cutover work in replacement-project/13-cutover-review.md.
Assign A1 to dbx, B1 to execution and C1 to evaluation in parallel.
Agree on separate file ownership and tests first. Have peers discuss routine
questions directly and escalate critical decisions to opopo. Keep the release
lock unchanged. Collect test evidence and have xol review the integrated work.
Then coordinate A2/B2/D1 with snow on D1, followed by C2/D2/E1 and E2.
Use the existing Codex allowance only. No live SQL, model calls, deployments
or retirement. Report what passed and what still blocks each pilot leg.
```

## 6. Platform setup

Skip this section for local runs. On a **new checkout only**, create the private settings file if absent. Fill in the values from approved local settings. The project reads the file itself and existing shell variables take precedence. Never paste keys or tokens into chat.

```bash
(
  set -euo pipefail
  umask 077
  cd "$HOME/projects/neo4j-field/semantic-pharma"
  test -e .env || cp .env.sample .env
)
```

### Azure Databricks

Use `azure-rk-knight`. The AWS profile points to another workspace. This **local** check compares the project host with the CLI profile and reads the checkout’s MCP override. It prints no host or credentials.

```bash
(
  set -euo pipefail
  cd "$HOME/projects/neo4j-field/semantic-pharma"
  .venv/bin/python - <<'PY'
import os, tomllib
from pathlib import Path
from pharma_settings import load_env
from pharma_settings.databricks_profiles import config_file, read_profile

load_env()
name = "azure-rk-knight"
host = (read_profile(config_file(), name).host or "").rstrip("/")
if not host or host != os.getenv("DATABRICKS_HOST", "").rstrip("/"):
    raise SystemExit("Check DATABRICKS_HOST and the Azure profile.")
print("Project and CLI hosts match.")
path = Path(".codex/config.toml")
config = tomllib.loads(path.read_text()) if path.is_file() else {}
server = config.get("mcp_servers", {}).get("databricks", {})
if server.get("env", {}).get("DATABRICKS_CONFIG_PROFILE") != name:
    raise SystemExit("Check the local Databricks MCP profile.")
print("Local MCP profile matches.")
PY
)
```

For an existing Databricks MCP entry, set only `DATABRICKS_CONFIG_PROFILE = "azure-rk-knight"` under `[mcp_servers.databricks.env]` in `.codex/config.toml`. Reconnect the MCP session after changes and verify its reported workspace and profile. A running session can retain the old profile.

**Optional network check.** If the existing Azure profile needs a login refresh, run `databricks auth login azure-rk-knight` interactively. The following command verifies CLI identity without running SQL or a model. It does not verify MCP, route support or warehouse grants.

```bash
timeout 60 databricks current-user me --profile azure-rk-knight > /dev/null < /dev/null && echo "Azure CLI identity verified"
```

### Snowflake

Check the local settings for public Q1 and its independent auditor. Use private key paths in `.env`. The prior FIELD_SALES login says nothing about MARKET_ACCESS or the auditor. This check opens no connection.

```bash
(
  set -euo pipefail
  cd "$HOME/projects/neo4j-field/semantic-pharma"
  .venv/bin/python - <<'PY'
import os
from pathlib import Path
from pharma_settings import load_env

load_env()
names = ["SNOWFLAKE_ACCOUNT", "SNOWFLAKE_WAREHOUSE", "SNOWFLAKE_DATABASE"]
for role in ("MARKET_ACCESS", "AUDITOR"):
    names.extend(f"PHARMA_SF_{role}_{suffix}" for suffix in ("USER", "PRIVATE_KEY_PATH"))
missing = []
for name in names:
    value = os.getenv(name, "").strip()
    if not value or (name.endswith("_PATH") and not Path(value).expanduser().is_file()):
        missing.append(name)
if missing:
    raise SystemExit("Missing settings or files: " + ", ".join(missing))
print("Q1 and auditor settings present. Login and grants remain unverified.")
PY
)
```

## 7. Cutover

**Stop after offline verification for now.** `pharma-candidate` only runs synthetic cases. There is no live flag. Keep the existing runtime available and avoid using legacy commands as a shortcut to launch this pilot.

1. **Qualify the candidate.** Complete the [cutover assignments](13-cutover-review.md#next-assignments), including the real eight-field Q1 schema, crash recovery, quote validation, request counts, durable spend accounting and packaging. Record the exact tested revision.
2. **Check each platform independently.** Require effective roles, exact execution IDs, complete history and priced upper bounds through shutdown. The cumulative ceilings are **$50 for Azure Databricks including all Gateway calls for both platforms** and **$50 for Snowflake**. Skip anything unpriced. No other paid services.
3. **Revisit the [pilot decision](12-pilot-decision.md)** with opopo and xol. Only an eligible leg can run public Q1 as MARKET_ACCESS with warehouse tools alone, one worker and one attempt. Run Azure first, then eligible Snowflake. Keep sealed questions and other arms out.
4. **Review the evidence before [migration and rollback](05-migration.md).** Reconcile every physical request, charge and statement, including failures. A passing smoke test or one public case cannot authorize retirement.
