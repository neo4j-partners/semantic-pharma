# Run sandwright on this repo

sandwright runs headless Claude Code agents in boxes, one task each, and opens a PR per task. Reviewed task PRs merge directly into `replacement/langgraph-mlflow` after CI passes. Only the maintainer merges into `main`. [Development workflow](../design/development-workflow.md#briefing-agents) holds the rules behind these steps.

Each block stands alone and sets its own values at the top. Steps marked **Costs money** use the Claude subscription, EC2 hours or both. sandwright has no dollar cap of its own.

## 1. Write a task file

A task file is YAML front matter, then the prompt. Name it `<id>-<slug>.md` in `tasks/`, and list the exact files the agent may change. Settle every choice in the file, because each open question costs a resume.

```bash
set -euo pipefail
cd ~/projects/neo4j-field/semantic-pharma
mkdir -p tasks
cat > tasks/EX-001-name-check.md <<'EOF'
---
id: EX-001
type: tests
size: xs
allowed_paths: [tests/example/test_name_check.py]
---
# Test that an empty name is refused

## Goal
Add one test to `tests/example/test_name_check.py`. It checks that `check_name("")` raises `ValueError`.

## How to test
Run only this test while you work: `bash scripts/box_pytest.sh tests/example/test_name_check.py < /dev/null`.

## Rules
End commands with `< /dev/null`. Wrap anything over a minute in `timeout`. Use `git --no-pager`.

## Done when
The new test passes, and only the allowed path changed.
EOF
```

## 2. Prepare the working branch

Submit the task files through a reviewed PR to `replacement/langgraph-mlflow`. After it merges, update a clean checkout. Verify that the commit has green CI and that the working branch requires the `Offline checks` result. Sandwright reads its base from the committed `orchestrator.toml`.

```bash
set -euo pipefail
cd ~/projects/neo4j-field/semantic-pharma
test -z "$(git status --porcelain)"
git fetch origin
git switch replacement/langgraph-mlflow
git merge --ff-only origin/replacement/langgraph-mlflow
test "$(git rev-parse HEAD)" = "$(git rev-parse origin/replacement/langgraph-mlflow)"
```

## 3. Preview init

The dry run prints every answer and the plan, then stops. The plan must show `ok` for `orchestrator.toml` and for branch `replacement/langgraph-mlflow`. Confirm that the profile targets this branch before launching tasks.

```bash
cd ~/projects/personal/sandwright
uv run orchestrator init semantic-pharma --project-dir ~/projects/neo4j-field/semantic-pharma --dry-run < /dev/null
```

## 4. Run init

init writes the profile file and adds the rulesets and labels. It shows its plan and waits for you to type `yes`.

```bash
cd ~/projects/personal/sandwright
uv run orchestrator init semantic-pharma --project-dir ~/projects/neo4j-field/semantic-pharma
```

## 5. Size the host and add the worker settings

Each box gets 2 CPUs and 4 GB, so 7 boxes need at least 14 vCPUs and 28 GB, plus room for the host. `MAX_PARALLEL` counts every project's runs together. A host resize needs no sandwright setting. **Costs money:** The EC2 host bills while it runs, and the idle stop shuts it down.

```bash
cd ~/projects/personal/sandwright
cat >> .env.semantic-pharma <<'EOF'
MAX_PARALLEL=7
EC2_CPU=2
EC2_MEMORY_GB=4
EC2_IDLE_STOP_MIN=30
EOF
```

## 6. Check the GitHub App

The output must list this repository. The App's settings live in sandwright's own checkout, and no agent reads them.

```bash
cd ~/projects/personal/sandwright
export SUPERVISOR_PROFILE=semantic-pharma
uv run python -m orchestrator.github_app < /dev/null
```

## 7. Build the images and run doctor

The publish step runs in local Docker, so build the local image too. Rebuild both after any merge that changes `uv.lock`. **Costs money:** The EC2 build starts the host.

```bash
cd ~/projects/personal/sandwright
export SUPERVISOR_PROFILE=semantic-pharma
uv run orchestrator build-image < /dev/null
uv run orchestrator build-image --worker ec2 < /dev/null
uv run orchestrator doctor --baseline < /dev/null
uv run orchestrator doctor --worker ec2 --baseline < /dev/null
```

## 8. Check the tasks and preflight them

`tasks` lists every invalid task file and exits 1. `preflight` reads each task as an agent would and lists the questions it would stop on. Answer them in the task file. **Costs money:** Preflight costs about $0.50 a task.

```bash
cd ~/projects/personal/sandwright
export SUPERVISOR_PROFILE=semantic-pharma
uv run orchestrator tasks < /dev/null
uv run orchestrator preflight EX-001 < /dev/null
```

## 9. First run, with no PR

Run the smallest task once before any round. Read its verdict with `show`, and check its row in `runs/semantic-pharma/runs.csv`. **Costs money:** The run uses the subscription and the host.

```bash
cd ~/projects/personal/sandwright
export SUPERVISOR_PROFILE=semantic-pharma
uv run orchestrator run EX-001 --worker ec2 --no-pr < /dev/null
uv run orchestrator tasks < /dev/null
```

## 10. Run a round

The supervisor is an interactive session that starts the tasks, answers what the task files settle and opens PRs. Name tasks that share no files. Keep the laptop awake, since the supervisor runs here. **Costs money:** Each run uses the subscription and the host.

```bash
cd ~/projects/personal/sandwright
export SUPERVISOR_PROFILE=semantic-pharma
caffeinate -i uv run orchestrator supervise --pr --worker ec2 EX-001
```

## 11. Watch the round

A command's own output says little until its runs end, so watch the run folders instead. Each `run.json` names its stage, and `events.jsonl` grows while the agent works. A run whose `events.jsonl` gains nothing for 10 minutes is a stall to check with `ps`.

```bash
cd ~/projects/personal/sandwright
RUN=$(ls -td runs/semantic-pharma/run_* | head -1)
jq '{stage, verdict}' "$RUN/run.json"
ls -l "$RUN/events.jsonl"
ps -o pid,etime,stat,command -ax | grep "[o]rchestrator"
```

## 12. Review and merge the task PR

Merge a PR only after CI's Offline checks job is green and the reviewer has read it, its open questions included. A PR that touches a `[merge] sensitive_paths` entry needs a person's GitHub approval at its head commit first. `merge --check` says what would block the merge.

```bash
cd ~/projects/personal/sandwright
export SUPERVISOR_PROFILE=semantic-pharma
TASK=EX-001
uv run orchestrator merge "$TASK" --check < /dev/null
uv run orchestrator merge "$TASK" < /dev/null
```

## 13. Verify the integration commit

Check that the PR merged into `replacement/langgraph-mlflow` and the combined commit passed CI. Use that commit for the next tasks. Only the maintainer opens the promotion to `main`.

## 14. Know where approvals sit

Follow the [project configuration review](../design/development-workflow.md#project-configuration-review) for changes to `pyproject.toml`. The aggregate CI result includes that decision. Recheck the PR head after a push.

`scripts/live/` and `eval/config/` are sensitive paths, so a change to a live script or a run setting needs a person's approval. The `[merge]` table in `orchestrator.toml` lists every sensitive path. The deploy and reset scripts in `scripts/live/` call `scripts/live/guard.py` first, and the guard refuses a checkout with local changes under `scripts/live/`.

```bash
cd ~/projects/neo4j-field/semantic-pharma
grep -n -A9 '^\[merge\]' orchestrator.toml
```

## 15. Stop

Type `/exit` in the supervisor. Ctrl-C on a `run`, `resume` or `refresh` stops its agents, keeps their work and saves each `run.json`. Then collect any box a dead session left behind, and check that no task is still running.

```bash
cd ~/projects/personal/sandwright
export SUPERVISOR_PROFILE=semantic-pharma
uv run orchestrator sweep < /dev/null
uv run orchestrator tasks < /dev/null
```
