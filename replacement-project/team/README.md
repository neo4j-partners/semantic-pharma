# Run the replacement team

The [launcher](../start-agent-team) adapts the local Codex team starter to this repository. It starts one Codex CLI process per assigned task in the selected wave. opopo coordinates the team. A fresh reviewer checks each integrated phase independently. The [delivery plan](../03-delivery-plan.md) holds progress. The [roster](roster.toml) maps its 30 assignments and eight phase reviews to sessions.

## Preview and prepare

Run from the repository root. The launcher uses Python 3.11+ and the standard library. For actual work, use a supported project Python and a signed-in Codex CLI with `exec --no-subagents`. Account model availability and charges apply to every live session. A dry run needs neither sign-in nor Codex.

```bash
./replacement-project/start-agent-team --phase 0 --dry-run
./replacement-project/start-agent-team --phase 0 --work --dry-run
```

Review the prompts, model IDs and permissions. Previews always mask the thread IDs. Start in an isolated integration checkout that includes this directory. Confirm local edits and pre-existing owners. Keep the reference checkout clean. The launcher uses a **shared working tree**. File boundaries are instructions to each author. It does not create branches, isolate paths or lock out another invocation. Run only one writing wave at a time.

Before implementation, opopo checks dependencies and agrees on shared interfaces. The Phase 0 trials use the development group installed by `uv sync --locked`. Promote each library to runtime dependencies when application code first imports it. The launcher never installs packages.

### Set up local contacts

Before any real session, create `replacement-project/team/threads.local.toml` in the integration checkout. Replace each placeholder below with the corresponding existing Codex thread UUID. Confirm the project and thread owner when several threads share a title. Keep this file private and outside version control. The team directory's `.gitignore` excludes it.

```toml
[threads]
opopo = "<coordinator UUID>"
dbx = "<Databricks specialist UUID>"
snow = "<Snowflake specialist UUID>"
xol = "<independent reviewer UUID>"
```

The launcher requires four distinct canonical UUIDs before opening Codex or queuing messages. Dry runs and launcher tests work without the file. After setup, use either command for a read-only readiness check.

```bash
./replacement-project/start-agent-team --phase 0
./replacement-project/start-agent-team --lead --phase 0
```

Without `--work`, builders report readiness in parallel and exit. The optional `--lead` command opens a fresh interactive integration helper that reports to opopo. It waits after its inventory. Use `--lead --work` for explicitly assigned integration work. It cannot resume the opopo thread or assume its authority.

## Reporting to opopo

The [roster](roster.toml) assigns responsibilities. The [local contacts](#set-up-local-contacts) supply the thread IDs in each live prompt. Review them before using this checkout with a different team. In batch mode, the launcher publishes a private `<task>.thread` file when the CLI emits the initial thread ID. Peers use that address to contact each other within the wave.

- Existing specialist threads and the interactive helper acknowledge assignments directly to opopo. Batch workers skip individual acknowledgments. Ask the affected peer first about routine questions using available thread tools. Escalate critical or unresolved issues to opopo immediately. If messaging is unavailable, record the recipient and decision needed in the handoff and mark blocked work `BLOCKED`. Follow the [coordination rules](DEVELOPMENT.md#coordinate-with-opopo).
- The outer launcher uses `codex queue` to send opopo one launch notice per wave and one result per task. Workers do not need to run that command. A launch notice only confirms dispatch. The result includes the task, status and private directory. The detailed evidence stays in the local Markdown report. A worker failure or missing report produces `FAILED`. An unrecognized report heading produces `REPORT_AVAILABLE`.
- A successful queue command confirms submission. It does not force opopo to resume or confirm the message was read. If queuing fails, inspect `undelivered.txt` beside the reports. A failed notice never changes the worker result. Existing specialist threads and the interactive helper report directly. No notices are sent by `--dry-run`.
- Only opopo changes the [tracker](../03-delivery-plan.md) after checking evidence. No message authorizes a live action or starts the next wave.

## Implement and review phase 0

Run each command separately. The first starts 0A for LangGraph, 0B for MLflow and 0C for public reference cases. The second starts 0D for portable structured output and 0E for recovery. The third starts a fresh reviewer.

```bash
./replacement-project/start-agent-team --phase 0 --wave 1 --work
# opopo checks the three reports and records readiness in the plan.
./replacement-project/start-agent-team --phase 0 --wave 2 --work
# opopo integrates the results and records the candidate and evidence.
./replacement-project/start-agent-team --phase 0 --review
```

- A builder with `--work` begins immediately. The previous phase review must be at 100% and all earlier waves of this phase at least 50%. A task already at 50% or 100% is skipped. Return affected tasks to 0% for rework. Read-only previews can inspect future waves.
- Only opopo edits the tracker. Follow [development practices](DEVELOPMENT.md) and use the [handoff template](WORK-PLAN.md). Record 100% after acceptance. Read-only reviewers inspect evidence already available in the checkout. Use `--goal` for safe additional context or pointers. Keep secrets and raw results out of prompts.
- Batch runs print a private temporary directory with one log and Markdown report per task. Treat logs as sensitive. Retain sanitized evidence before the temporary files expire. A failed process, three-hour timeout or absent report fails the command. Other workers finish. Read every report for blocked checks even when the command succeeds.
- Phase 6 is read-only in this tool. Live pilots, Git changes to history, dependency installations, deployments and service mutations stay outside these assignments. A gate passing never authorizes spend.

## Coordinate with dbx and snow

The existing Codex threads own the platform work below. Give each specialist the task ID and candidate when its prerequisites are met. Record their handoffs under the same acceptance rules. The CLI starts fresh processes and cannot resume those threads. In `--work` mode, the launcher skips the tasks reserved in `[specialists]` and prints their owners. Even an explicit `--lane` cannot duplicate a reserved assignment. Remove a reservation only after opopo has confirmed reassignment. Read-only previews include the entire wave by default. Use `--lane` to select a subset.

| Phase and wave | dbx | snow | Local lanes while specialists work |
|---|---|---|---|
| 1 wave 1 | Advise on governance | 1D shared roles and Snowflake preflight | `--lane A --lane B` |
| 2 wave 1 | 2C Databricks and Genie | 2A K and Snowflake S | `--lane B` |
| 4 wave 1 | Prepare attribution examples | 4C Snowflake history | `--lane A --lane B` |
| 4 wave 2 | 4E Databricks history | 4F conditional N qualification | `--lane B` |

For 1C and 3C, the assigned builder owns shared code. Specialists supply platform-specific checks to that owner. Keep a single author for each test file. Authentication confirms session access only. Verify warehouse permissions, policy enforcement and pilot authorization separately.

```bash
./replacement-project/start-agent-team --phase 2 --lane B --dry-run
```

## Models and skills

| Model tier | Default Codex model | Assignments |
|---|---|---|
| Standard | `gpt-6.2-sol` | Coordination, independent review, routine implementation, tests, documentation and SDK assessment |
| Complex | `gpt-6.3-astra` | A small set of assignments for graph architecture, checkpoint and runtime design, extraction and governance boundaries, and history reconciliation |

These model IDs govern development sessions only. Sol is eligible for every assignment. The launcher accepts Astra only with `--work` for assignments marked complex in the roster. Readiness previews use Sol. A lane override takes precedence over the general setting. Apply the same policy when assigning work to existing specialist threads, whose models the launcher does not change.

```bash
./replacement-project/start-agent-team --phase 7 --wave 2 --dry-run
./replacement-project/start-agent-team --phase 0 --wave 2 --work --model gpt-6.2-sol --agent-model B=gpt-6.3-astra --dry-run
./replacement-project/start-agent-team --sdk --dry-run
```

The launcher includes the selected role, practices and skill text in each prompt. No global skill install or user configuration change is needed. [Parallel delivery](skills/pharma-parallel-delivery/SKILL.md) guides the lead and builders. [Benchmark review](skills/pharma-benchmark-review/SKILL.md) guides the reviewer. [SDK audit](skills/pharma-sdk-audit/SKILL.md) supports a separate read-only `--sdk` check against the [infrastructure assessment](../08-sdk-review.md).

## Test without model calls

```bash
python3 -B -m unittest discover -s replacement-project/team -p 'test_launcher.py'
```

The tests use a temporary project and a fake Codex executable. They verify wave coverage, actual process overlap, sandbox and model arguments, prerequisites, invalid requests, partial failures, peer discovery, delivery to opopo and local fallback.
