# Run sandwright on this repo

sandwright runs headless Claude Code agents in boxes, one task each, and opens a PR per task. Green PRs merge into `next`, and `next` fast-forwards into the round's working branch. Only the maintainer merges into `main`. [sandwright-lessons.md](../sandwright-lessons.md) says why the steps are shaped this way.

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

## 2. Commit the tasks and cut `next`

Run this on the round's working branch, not `main`, since a ruleset refuses a direct push to `main`. init needs a clean checkout, and `next` must exist before init. `git status --short` must print nothing before the pushes.

```bash
set -euo pipefail
cd ~/projects/neo4j-field/semantic-pharma
WORK=$(git branch --show-current)
git add tasks
git commit -m "Tasks for sandwright"
git status --short
git push origin "$WORK"
git push origin "$WORK:refs/heads/next"
```

## 3. Preview init

The dry run prints every answer and the plan, then stops. The plan must show `ok` for `orchestrator.toml` and for branch `next`.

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

## 12. Review and merge into `next`

Merge a PR only after CI's Offline checks job is green and the reviewer has read it, its open questions included. A PR that touches a `[merge] sensitive_paths` entry needs a person's GitHub approval at its head commit first. `merge --check` says what would block the merge.

```bash
cd ~/projects/personal/sandwright
export SUPERVISOR_PROFILE=semantic-pharma
TASK=EX-001
uv run orchestrator merge "$TASK" --check < /dev/null
uv run orchestrator merge "$TASK" < /dev/null
```

## 13. Bring `next` into the working branch

Wait for CI on the tip of `next` to go green, then fast-forward. The full offline checks then run once on the working branch's tip.

```bash
set -euo pipefail
cd ~/projects/neo4j-field/semantic-pharma
WORK=$(git branch --show-current)
git fetch origin
git merge --ff-only origin/next
git push origin "$WORK"
```

## 14. Know where approvals and caps sit

Each live phase's dollar cap is `cap_usd` in its plan under `eval/plans/`. That folder and `scripts/live/` are sensitive paths, so a change to a cap or a live script needs a person's approval. Every live script calls `scripts/live/guard.py` first, and the guard refuses a checkout with local changes under `scripts/live/`.

```bash
cd ~/projects/neo4j-field/semantic-pharma
grep -rn "cap_usd" eval/plans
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
