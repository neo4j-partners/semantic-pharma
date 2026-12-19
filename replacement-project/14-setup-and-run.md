# Setup and run the LangGraph replacement

**Paste this into Terminal on this Mac.** It syncs the locked environment, checks the checkout, runs a smoke test, pauses and resumes four synthetic cases, then checks that replay produces an identical report. No credentials, Docker, agent sessions or paid calls are needed.

```bash
cd "$HOME/projects/neo4j-field/semantic-pharma" &&
uv run --locked replacement-project/run.py quickstart
```

Look for **PASS — 4 cases complete, zero billed, identical replay**. The [script](run.py) prints the private run folder and remembers it. Run the remaining commands from the same repository root. Use `uv run --locked replacement-project/run.py --help` to list them.

## Settings

**No exports are required.** The script sets offline tracing defaults, uses the project’s Python and finds the latest run automatically. Only the platform checks read project credentials. Use the existing private `.env` without sourcing it. Shell values take precedence.

| Setting | Default | When to change it |
|---|---|---|
| `PHARMA_RUNS_DIR` | `$HOME/.local/share/semantic-pharma` | Optional shell override for all runs. Choose a private directory outside Git. |
| `PHARMA_MLFLOW_PORT` | `5050` | Optional shell override if the local port is busy. |
| `PHARMA_ENV_FILE` | Repository `.env` | Optional shell override for the private file used by platform checks and `env-init`. |
| `DATABRICKS_CONFIG_PROFILE` and `DATABRICKS_HOST` | Azure profile `azure-rk-knight` and its workspace URL | Set these in `.env` for [Azure](#azure-databricks). |
| Snowflake account, database, warehouse, users and key paths | Existing `.env` | See [Snowflake](#snowflake) for the two Q1 identities. |

## 1. Setup

Skip to [results](#3-results-and-recovery) if quickstart passed. This Mac already has Git, uv and GNU timeout. On another Mac with Homebrew, install missing tools with `brew install uv coreutils`. The project pins Python 3.14. The first uv run may download Python and dependencies.

<details>
<summary>New checkout only — use existing GitHub SSH access</summary>

The script arrives with the clone. This bootstrap uses uv outside a project. It leaves an existing checkout alone.

```bash
test ! -e "$HOME/projects/neo4j-field/semantic-pharma" &&
uv run --no-project -- timeout 300 git clone --single-branch --branch integration/langgraph-mlflow git@github.com:neo4j-partners/semantic-pharma.git "$HOME/projects/neo4j-field/semantic-pharma" < /dev/null
```

Then paste the quickstart block at the top.

</details>

**Setup only** shows Git status, revision, Python and candidate options. Both setup and quickstart check for `replacement/langgraph-mlflow` or `integration/langgraph-mlflow`. They leave your branch and working files in place. If you previously set `UV_PROJECT_ENVIRONMENT` for another project, run `unset UV_PROJECT_ENVIRONMENT` first.

```bash
uv run --locked replacement-project/run.py setup
```

## 2. Run and replay

**Repeat the whole offline rehearsal.** The script creates a fresh private run folder automatically under `~/.local/share/semantic-pharma` and prints its path. After a successful run, `show`, `ui` and `replay` use that folder automatically. The smoke test checks the synthetic answer 42, strict score 1 and both policy flags. The two invented questions exercise warehouse tools alone (W) and warehouse tools with knowledge (K). They cannot establish real model accuracy.

```bash
uv run --locked replacement-project/run.py run
```

**To practice recovery manually**, start a separate section. The script creates another private run folder, pauses after one case and selects that folder for `resume`.

```bash
uv run --locked replacement-project/run.py init
```

Finish that paused section.

```bash
uv run --locked replacement-project/run.py resume
```

Rebuild a completed report from saved evidence and compare it byte for byte.

```bash
uv run --locked replacement-project/run.py replay
```

## 3. Results and recovery

List the section files and preview the report.

```bash
uv run --locked replacement-project/run.py show
```

### Start local MLflow

From the repository root, run the following command after `run` or `quickstart`. It opens the tracking database for the same run that `show` displays.

```bash
uv run --locked replacement-project/run.py ui
```

Leave the command running. When the server is ready, open [local MLflow](http://127.0.0.1:5050), select **Experiments → synthetic**, then open **Traces**. Press **Control-C** in Terminal to stop MLflow before replaying. The server listens only on localhost and stops after an hour.

If port `5050` is busy, run `PHARMA_MLFLOW_PORT=5051 uv run --locked replacement-project/run.py ui` and open [local MLflow on port 5051](http://127.0.0.1:5051).

### Select or recover a run

- **Selecting a run.** `quickstart`, `run` and `init` update the `latest` file only on success. For an older run, append `--run-root "/absolute/path/to/run.folder"` to `show`, `ui`, `resume` or `replay`. Use the parent of `section`. With the previous guide’s exported variable, append `--run-root "$RUN_ROOT"`.
- **If a command fails**, stop at the first error. Exit 124 means a timeout. Preserve the printed run folder for opopo, including the locks, databases, manifest, history and audits. Do not delete locks, edit evidence or start another writer to force recovery. The previous selection may still point to a different run.
- **Warnings.** MLflow can warn about missing tool inputs during the synthetic run. If an older checkout reports a Snowflake/PyArrow version warning, use the updated `pyproject.toml` and `uv.lock` and rerun quickstart. `uv run --locked` syncs the compatible PyArrow version for Python 3.14.

## 4. Offline checks

Run the focused pilot, script and team launcher tests.

```bash
uv run --locked replacement-project/run.py check
```

Before integration, run Git checks, Ruff, mypy, import contracts, dependency checks and the default offline pytest suite. Save the revision and results for opopo.

```bash
uv run --locked replacement-project/run.py full
```

Before recommending cutover, also test the replacement with legacy runtime and scorer imports blocked.

```bash
uv run --locked replacement-project/run.py isolation
```

## 5. Team

**Preview only.** Inspect the phase 6 readiness assignment (6C) without signing in or starting agents.

```bash
uv run --locked replacement-project/run.py team-preview
```

Verify the CLI reports ChatGPT sign-in. If needed, run `codex login` interactively and select the existing ChatGPT account.

```bash
uv run --locked replacement-project/run.py team-login
```

**Optional real review.** This consumes Codex allowance. The script checks sign-in again and starts one read-only readiness review. The launcher requires [local contacts](team/README.md#set-up-local-contacts) for opopo, dbx, snow and xol. The private file already exists on this Mac. Check the printed report directory for the handoff.

```bash
uv run --locked replacement-project/run.py team-review
```

**Assign implementation work separately.** Copy the [next assignments](team/cutover-handoff.txt) to your Mac clipboard, then paste into the existing opopo chat. This command sends nothing. Omit `| pbcopy` to preview the text. A1, B1 and C1 are [review tasks](13-cutover-review.md#next-assignments) outside the phase launcher.

```bash
uv run --locked replacement-project/run.py handoff | pbcopy
```

## 6. Platform setup

Optional for the offline workflow. Create a private settings file from [.env.sample](../.env.sample) if absent. The command preserves an existing file. Fill in approved settings locally. Keep credentials out of chat and Git.

```bash
uv run --locked replacement-project/run.py env-init
```

### Azure Databricks

Compare the project host, CLI profile and local MCP configuration without opening a connection. Use `azure-rk-knight`. The AWS profile points to another workspace.

```bash
uv run --locked replacement-project/run.py dbx-check
```

In the existing `.codex/config.toml`, only the Databricks entry needs `DATABRICKS_CONFIG_PROFILE = "azure-rk-knight"` under `[mcp_servers.databricks.env]`. Reconnect MCP after changes and verify its reported workspace separately.

**Optional network check.** If the existing Azure profile needs a login refresh, run `databricks auth login azure-rk-knight` interactively. This command checks CLI identity without running SQL or a model. It cannot verify MCP, Gateway capabilities or warehouse grants.

```bash
uv run --locked replacement-project/run.py dbx-identity
```

### Snowflake

Set `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_WAREHOUSE` and `SNOWFLAKE_DATABASE`. For both `PHARMA_SF_MARKET_ACCESS` and `PHARMA_SF_AUDITOR`, fill in the `_USER` and `_PRIVATE_KEY_PATH` entries. This command checks settings and file presence only. The previous FIELD_SALES login did not verify these two roles.

```bash
uv run --locked replacement-project/run.py snow-check
```

## 7. Cutover

**Stop after offline verification for now.** `pharma-candidate` only runs synthetic cases. There is no live flag. Keep the existing runtime available and avoid using legacy commands as a shortcut to launch this pilot.

1. **Qualify the candidate.** Complete the [cutover assignments](13-cutover-review.md#next-assignments), including the real eight-field Q1 schema, crash recovery, quote validation, request counts, durable spend accounting and packaging. Record the exact tested revision.
2. **Check each platform independently.** Require effective roles, exact execution IDs, complete history and priced upper bounds through shutdown. The cumulative ceilings are **$50 for Azure Databricks including all Gateway calls for both platforms** and **$50 for Snowflake**. Skip anything unpriced. No other paid services.
3. **Revisit the [pilot decision](12-pilot-decision.md)** with opopo and xol. Only an eligible leg can run public Q1 as MARKET_ACCESS with warehouse tools alone, one worker and one attempt. Run Azure first, then eligible Snowflake. Keep sealed questions and other arms out.
4. **Review the evidence before [migration and rollback](05-migration.md).** Reconcile every physical request, charge and statement, including failures. A passing smoke test or one public case cannot authorize retirement.
