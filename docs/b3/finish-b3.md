# Finish B3 with sandwright

**Status:** Setup in progress, 2026-12-09. B3 itself is still paused at R5. This file changes only who builds the code. The B3 rules in `b3-improved.md` still hold.

**Current B3 plan:** [`docs/b3/b3-improved.md` on branch `b3`](https://github.com/neo4j-partners/semantic-pharma/blob/b3/docs/b3/b3-improved.md). Its "Current status and next steps, 2026-12-07" section and its phase checklists are the source of truth.

**sandwright version:** `main` at `99ae547` on `github.com/retroryan/sandwright`. It has D86, the per-profile GitHub App, and ledz's merge for init: `orchestrator.toml` is read as untrusted input, init requires only CI jobs that run on PRs into `next`, and doctor checks that `next` exists.

## Where B3 stands

B3 has been paused at R5 by the user since 2026-12-07.

| Phase | What it does | Status |
|---|---|---|
| R0, decide | User answers and seq's design review | Complete |
| R1, contract | Parity contract for every D, N and G tool | Complete |
| R2, build | Lanes A to E merged with tests and reviews | Complete at `b56d06b1` |
| R3, integrate | Five arms in `arms.yaml`, full gates, seq's leak check | Complete on `0c899fc0` |
| R4, live | Databricks redeploy, fresh Genie space, Aura reset | Complete on `1c15b97f`. seq's M8 rerun passed on `3d048c8a` |
| R5, smoke | One dev pass on all five arms, tool errors only | Paused. No R5 runner exists. Tasks FB-01 to FB-05 build it |
| R6, pre-register | Pre-registration 3, G's draw, plan files, guard patch, dry run, `b3-batch` tag | Pending |
| R7, batch | 360 runs on W, K, D and N, plus 30 on G | Pending |
| R8, report | Executive report, then the user merges `b3` into `main` | Pending |

**Values R4 fixed:** R5 and R6 compare against these hashes. D's deployed layer is `571d233f…`. G's live space is `bf8299f8…`. N's export is `a9f7f3e3…`. seq's leak group N is `2bf5588a…`, and all checked files hash to `26308844…`.

**Remaining estimate:** The plan estimates about 13 to 21 hours of work. Model spend is about $5 for R5 under the $15 cap, about $50 for W, K, D and N in the batch, and about $4 for G. The user sets the batch cap after the dry run.

**Branch state:** On 2026-12-09 the local `origin` moved to `git@github.com:neo4j-partners/semantic-pharma.git`. The old `neo4j-field` repo is reachable as the remote `old`. `b3`, `archive/run-413ab6a` and the tags `b1-start-2026-11-26` and `b2-start` are pushed to the new repo. `main` holds 211 commits that `b3` lacks, and `b3` is not merged into `main`. Both repos are public.

## What sandwright is

sandwright runs coding tasks as headless Claude Code agents, one task per throwaway sandbox. The code lives in `~/projects/personal/sandwright`. Start with its `README.md`, `docs/overview.md`, `docs/setup.md`, `docs/operations.md` and `docs/best-practices.md`.

- **Project:** A project is a GitHub repo with `orchestrator.toml` at its root. sandwright also keeps a profile file, `.env.<name>`, in its own checkout.
- **Task:** A task is a markdown file in the project's tasks folder. Its front matter sets `id`, `type`, `size`, `allowed_paths` and `depends_on`. The body has `# Title`, `## Goal` and `## Done when`.
- **Agent:** Each run is `claude -p` on a fresh clone of the base branch, in a Docker container or on EC2. The agent has no GitHub credential. It commits locally and writes a manifest.
- **Publish:** A separate container checks the branch, pushes `agent/<task>-<id>` as a GitHub App and opens a PR.
- **CI:** The project's own CI is the test verdict. A failed run gets fix-up runs. A green PR gets a read-only advisory review.
- **Integration branch:** Green PRs merge into `next` through `orchestrator merge`. Only the maintainer merges `next` onward. Nothing the orchestrator does can reach `main`.
- **Supervisor:** `orchestrator supervise` is an interactive session that runs batches, answers questions the task file already settles and merges what passes.
- **Several projects:** One sandwright checkout runs several projects at once. Each project has its own profile, state folder `runs/<profile>/` and agent image. Run slots are shared, so `MAX_PARALLEL` counts every project's runs together. Each project gets its own terminal with `export SUPERVISOR_PROFILE=<name>`.

**Secrets:** Production credentials never enter a sandbox. The agent gets only the Claude token. Profile files refuse any variable named with TOKEN, KEY, SECRET, PASSWORD or CREDENTIAL. So no sandwright agent can reach Databricks, Aura, Genie or a paid model API.

**Cost:** sandwright has no dollar cap. Agents draw on the Claude subscription's limits. Each task has turn and time limits, capped at 180 minutes.

**What agents see:** Agents see only the tracked files of the base branch. The sealed pool, its keys, B2 records and `runs-local/` are untracked, so agents cannot read them. This enforces B3's no-read rule, Decision 3, by construction. Task files, PRs and review comments are public, so they never name pool topics, questions or answers. Fixtures use made-up questions.

## How B3 splits

sandwright builds and tests code offline. Everything live, sealed or approval-gated stays with the local driver session and the user, as today.

| Work | Who | Why |
|---|---|---|
| R5 runner code and its fixture tests | sandwright tasks | Offline code. CI is the verdict |
| R6 plan files with G, re-pins and small check scripts | sandwright tasks | Offline code and config |
| Parked test NITs | sandwright tasks | Small offline fixes |
| Lane review and seq's review of each PR | Local reviewer session, then seq | The plan requires both. sandwright's advisory review is extra |
| Plan, pre-registration 3, guard patches | Driver, local | Decision 5: the driver alone edits these |
| Applying guard patches and every live go | User | Unchanged |
| R5 run, M8 reruns, G's draw, dry run, batch | Driver, local | Needs live credentials or sealed files |
| Filling question ids and pinned hashes into task output | Driver, local | Agents see no pool and no full live hashes |
| R8 report numbers | Driver, then seq | Reads untracked run results |

## Setup, done once by the maintainer

1. [x] **Python 3.14 on `b3`:** `requires-python` is widened to `>=3.13,<3.15` and re-locked with no version changes, in `52cc35f8`. The offline suite passes on 3.13 and 3.14.10, with 5481 passed each.
2. [x] **The `neo4j-partners` repo:** `b3` is pushed there. The user has admin. `pyproject.toml` and `uv.lock` are at the root.
3. [x] **Per-project GitHub App:** The user wrote `.env.semantic-pharma.github` at sandwright's root, mode 600, with App `6138702` and installation `190985712`. No agent reads or writes it. sandwright's D86 reads it for this profile only.
4. [x] **CI after merges into `next`:** `ci.yml` runs on pull requests and on push to `main` and `next`, from `80ae2b52`. `orchestrator merge` reads the checks on the tip of `next` and refuses a merge when they failed or were cancelled. Without the push run, a broken `next` would keep taking merges. `b3.yml` runs on push only, so it posts no checks on agent PRs.
5. [ ] **Cut `next` from `b3`, then run init:** sandwright is at `99ae547`, ledz's merge for init. Operator commands 2 to 4 below have the commands. `next` must exist before init runs, or init cuts it from `main`, which lacks B3's work.
6. [ ] **Check the App:** `SUPERVISOR_PROFILE=semantic-pharma uv run python -m orchestrator.github_app` must list `neo4j-partners/semantic-pharma`. It needs the profile file that `init` writes.
7. [x] **Write `orchestrator.toml`:** It is committed on `b3` in `20e58936`, so `next` gets it when it is cut. init leaves an existing file alone, so no setup PR into `main` and no merge of `main` into `next` are needed. `main` holds 211 commits that `b3` lacks, and that merge would bring them into B3. The file sets:
   - `base = "next"` and `id_prefix = "FB"`.
   - `[tests] command` runs `uv run pytest -q -p no:cacheprovider --junitxml=/out/junit.xml`. pyproject's `addopts` already leaves out the Docker tests. `rerun = false`, since CI's `Offline checks` job runs the suite on every PR.
   - `[agent] silence_min = 20`, since the suite runs quietly for several minutes.
   - `protected_paths`: `.github/`, `.claude/`, `CLAUDE.md`, `.mcp.json`, `scripts/live/guard.py`, its test `tests/scripts/test_b2_guard.py`, `docs/b3/b3-improved.md`, `docs/b3/preregistration*.md`, `docs/b3/approval.md`, `contracts/` and `tasks/`.
   - `[merge] sensitive_paths`: `src/pharma_semantic/`, `semantic/`, `eval/config/`, `eval/plans/`, `scripts/live/`, `pyproject.toml` and `uv.lock`. A change there moves pins, triggers seq's M8 rerun or changes the agent image, so the user approves it on GitHub.
8. [ ] **Build and check:**

   ```bash
   uv run orchestrator build-image < /dev/null
   uv run orchestrator doctor --profile semantic-pharma --baseline < /dev/null
   ```

   Doctor must name `.env.semantic-pharma.github` as the App's source.
9. [ ] **Commit the task files** on `b3` before `next` is cut, then run `orchestrator tasks` to validate them. Run `preflight` on each before its first run.

## Operator commands

The user runs these in order. Each block stands alone: it moves to the right folder and sets the profile itself, so you can paste it into any terminal. Agents run on the shared EC2 host, `sandwright-agent-host`, with 7 at once. Step 1 is done. ledz's merge for init is in, at sandwright `99ae547`.

### 1. Resize the EC2 host: done 2026-12-09

The user approved the resize, and the host is now an `m7i.4xlarge`: 16 vCPUs and 64 GB, enough for 7 boxes of 2 CPUs and 4 GB. It runs at about $0.81 an hour instead of $0.40, and the idle stop still shuts it down. ledz confirmed that sandwright doesn't store the instance type and needs no `ec2 setup` afterward. Doctor in step 8 checks the host's room. To check the type:

```bash
aws ec2 describe-instances --region us-west-2 --instance-ids i-0b2bb894666b9ea01 --query 'Reservations[0].Instances[0].[InstanceType,State.Name]' --output text
```

### 2. Commit the tasks, push `b3` and cut `next` from it

init needs a clean checkout, so the task drafts are committed first. `next` must exist before init, or init cuts it from `main`. `git status --short` must print nothing before the pushes.

```bash
cd ~/projects/neo4j-field/semantic-pharma-b3
git add tasks
git commit -m "Tasks FB-01 to FB-09 for sandwright"
git status --short
git push origin b3
git push origin b3:refs/heads/next
```

### 3. Preview init

The answers are in `runs/semantic-pharma/setup/answers.toml` in sandwright: base `next`, prefix `FB`, required check `Offline checks`, egress `log`, and the same paths as `orchestrator.toml`. The plan must show `ok` for `orchestrator.toml` and for branch `next`. It lists CI on pushes to `next` as yours, which `80ae2b52` already did.

```bash
cd ~/projects/personal/sandwright
uv run orchestrator init semantic-pharma --project-dir ~/projects/neo4j-field/semantic-pharma-b3 --answers runs/semantic-pharma/setup/answers.toml --dry-run < /dev/null
```

### 4. Run init

init writes the profile file and adds the two rulesets and the two labels. It shows its plan and waits for you to type `yes`.

```bash
cd ~/projects/personal/sandwright
uv run orchestrator init semantic-pharma --project-dir ~/projects/neo4j-field/semantic-pharma-b3 --answers runs/semantic-pharma/setup/answers.toml
```

### 5. Add the EC2 settings and 7 runs at once

The profile file accepts these keys, so they reach only this project. `WORKER` stays unset, so other projects keep their default. `MAX_PARALLEL` counts every project's runs together, so a run in another project takes one of the 7.

```bash
cd ~/projects/personal/sandwright
cat >> .env.semantic-pharma <<'EOF'
MAX_PARALLEL=7
EC2_HOST=sandwright-agent-host
EC2_INSTANCE_ID=i-0b2bb894666b9ea01
AWS_REGION=us-west-2
EC2_CPU=2
EC2_MEMORY_GB=4
EC2_IDLE_STOP_MIN=30
EOF
```

### 6. Check the GitHub App

The output must list `neo4j-partners/semantic-pharma`.

```bash
cd ~/projects/personal/sandwright
export SUPERVISOR_PROFILE=semantic-pharma
uv run python -m orchestrator.github_app < /dev/null
```

### 7. Check that `next` has `orchestrator.toml`

The file came with `b3`, so there is nothing to merge. The first line must be the comment that names `docs/b3/finish-b3.md`.

```bash
cd ~/projects/neo4j-field/semantic-pharma-b3
git fetch origin
git show origin/next:orchestrator.toml
```

### 8. Build the images and run doctor

The publish step still runs in local Docker, so the local image is built too. The EC2 build starts the instance and takes several minutes the first time. Doctor must name `.env.semantic-pharma.github` as the App's source. On EC2 it warns if the host can't hold 7 boxes.

```bash
cd ~/projects/personal/sandwright
export SUPERVISOR_PROFILE=semantic-pharma
uv run orchestrator build-image < /dev/null
uv run orchestrator build-image --worker ec2 < /dev/null
uv run orchestrator doctor --baseline < /dev/null
uv run orchestrator doctor --worker ec2 < /dev/null
uv run orchestrator doctor --worker ec2 --baseline < /dev/null
```

### 9. Check the tasks

The task files came with `b3`, so `commit-tasks` isn't needed.

```bash
cd ~/projects/personal/sandwright
export SUPERVISOR_PROFILE=semantic-pharma
uv run orchestrator tasks < /dev/null
uv run orchestrator preflight FB-01 FB-02 FB-03 FB-04 FB-05 FB-06 FB-07 FB-09 < /dev/null
```

### 10. First EC2 run, with no PR

This runs the smallest task once. Check its row in `runs/semantic-pharma/runs.csv` before the batch.

```bash
cd ~/projects/personal/sandwright
export SUPERVISOR_PROFILE=semantic-pharma
uv run orchestrator run FB-06 --worker ec2 --no-pr < /dev/null
```

### 11. Run the first round on EC2

The supervisor is an interactive session. It starts the 7 tasks that share no files, and starts FB-05 once FB-01 to FB-04 are merged. FB-08 waits for your R6 go.

```bash
cd ~/projects/personal/sandwright
export SUPERVISOR_PROFILE=semantic-pharma
uv run orchestrator supervise --worker ec2 FB-01 FB-02 FB-03 FB-04 FB-06 FB-07 FB-09 FB-05
```

While the round runs, check the host's disk from a second terminal. Seven checkouts and their virtual environments share a 100 GB disk. If it gets tight, grow the volume.

```bash
ssh sandwright-agent-host df -h / < /dev/null
```

### 12. Merge a green PR into `next`

Merge each PR after it goes green and the lane reviewer and seq have reviewed it. A PR that touches a sensitive path needs your approval on GitHub first. Set `TASK` to the task's id.

```bash
cd ~/projects/personal/sandwright
export SUPERVISOR_PROFILE=semantic-pharma
TASK=FB-06
uv run orchestrator merge "$TASK" --check < /dev/null
uv run orchestrator merge "$TASK" < /dev/null
```

### 13. Bring `next` into `b3`

Run this once the round is merged. Full gates then run once on the `b3` tip.

```bash
cd ~/projects/neo4j-field/semantic-pharma-b3
git fetch origin
git merge --ff-only origin/next
git push origin b3
```

## Tasks

The drafts are in `tasks/` on the `b3` worktree. Operator step 2 commits them. All nine parse with sandwright's task parser. Each one names its exact files, forbids live calls and any pool access, and keeps `scripts/live/guard.py` off limits. CLAUDE.md's rules reach the agents through the repo.

| Id | Task | Size | Depends on | Files |
|---|---|---|---|---|
| FB-01 | **R5 smoke plan and error summary:** `eval/plans/b3-smoke.yaml` for one dev pass on W, K, D, N and G through `pharma-bench run`, plus a script that prints tool calls and errors per arm and tool, with no answers or SQL. It reuses the batch runner | M | none | `eval/plans/b3-smoke.yaml`, `scripts/live/r5_errors.py`, its test |
| FB-02 | **R5 probes:** The short-name probe on each arm's `run_sql`, N's NULL `material_id` call, and G's read-back hash. Typed functions with fake clients | M | none | `scripts/live/r5_probes.py`, its test |
| FB-03 | **R5 equality, P3, P5 and P6:** Runs the calls `scripts/b2/r5_calls.py` writes on D and N under each of the four principals, with the contract's row rule | M | none | `scripts/live/r5_equality.py`, its test |
| FB-04 | **R5 equality, P1 and P7:** P1 compared value for value after `ResourceNames`. P7 with N's direct SELECT as the third result | M | none | `scripts/live/r5_equality_p1_p7.py`, its test |
| FB-05 | **R5 command:** One command with no arguments runs FB-01 to FB-04, prints one line per check, and refuses past the $15 cap | M | FB-01 to FB-04 | `scripts/live/r5.py`, its test |
| FB-06 | **Grants NIT:** `(ENV, True)` in `MODES` | XS | none | `tests/pharma_infra/test_dbx_grants.py` |
| FB-07 | **As-of check:** Every question's as-of date equals the manifest's date. Prints only the result | S | none | `scripts/b3_as_of_check.py`, its test |
| FB-08 | **Plan file for G, RUNTIME_LAYER re-pin:** `eval/plans/b3-g.yaml` with empty ids for the driver | S | R6 go | `eval/plans/b3.yaml`, `eval/plans/b3-g.yaml`, two pin tests |
| FB-09 | **Report skeleton:** `docs/b3/b3-report.md` in the shape of `docs/runs/mb1-report.md`, every number `TBD` | S | none | `docs/b3/b3-report.md` |

**Driver steps the tasks leave open:**
- FB-01 and FB-08 leave question ids empty. The driver fills them from the sealed folder.
- FB-02 holds G's hash as the 8-character prefix. The driver supplies the full value.
- FB-05 reads `runs-local/b3/r5-calls.yaml`, which the driver writes with `scripts/b2/r5_calls.py`.

**`docs/runs/b2-report.md`:** This file isn't on `b3`. `main` moved the benchmark reports out of the repo in `6f41eac1`. FB-09 uses `mb1-report.md` for its shape instead. Where the final B3 report lives is the user's call at R8.

After each PR goes green, the local reviewer session and seq review it. Then `orchestrator merge FB-xx` merges it into `next`. The maintainer merges `next` into `b3`.

## Run order

1. **Setup:** Operator commands 2 to 10 above.
2. **R5 code:** Run FB-01, FB-02, FB-03, FB-04, FB-06, FB-07 and FB-09 in parallel. They share no files. Then run FB-05. Merge each into `next`, then `next` into `b3`. Full gates run once on the `b3` tip.
3. **R5 guard patch:** The driver writes the patch that opens exactly `scripts/live/r5.py`. The user applies and commits it.
4. **R5 run:** The driver fills the smoke plan's ids, writes the calls file and runs R5 from a tip that seq's M8 covers. Any tool error becomes a new sandwright task under Decision 9, and each fix moves its pins in the open. The driver stops and reports.
5. **R6:** After the user's go, run FB-08. The driver writes pre-registration 3, runs G's seeded draw and the as-of check locally, and rebuilds the batch guard patch. The user applies it. The driver runs the dry run, and the user sets the batch cap. seq gives READY, CI goes green, and the driver tags `b3-batch`.
6. **R7:** The driver runs the batch under the user's cap. Each resume needs the user's go.
7. **R8:** The driver fills FB-09's skeleton. seq checks the numbers. The user merges `b3` into `main`.

## Decisions

Answered on 2026-12-09:
- **Project:** A sandwright profile, `semantic-pharma`, on the `neo4j-partners/semantic-pharma` repo.
- **Python 3.14:** Widened and re-locked.
- **Base branch:** `next`, cut from `b3`. The maintainer merges `next` into `b3`.

Still open for the user:
1. **Rulesets:** Are init's rulesets on `main` acceptable on `neo4j-partners/semantic-pharma`?
2. **Reviewers:** Confirm that the lane reviewer and seq still review each PR before merge, as `b3-improved.md` requires. Name the sessions that take those roles now.
3. **Subscription use:** sandwright has no dollar cap and draws on the Claude plan's limits. Confirm a parallel limit, such as `MAX_PARALLEL=3`.
