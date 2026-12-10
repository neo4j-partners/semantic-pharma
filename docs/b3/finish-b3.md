# Finish B3 with sandwright

**Status:** Setup in progress, 2026-12-09. B3 itself is still paused at R5. This file changes only who builds the code. The B3 rules in `b3-improved.md` still hold.

**Current B3 plan:** [`docs/b3/b3-improved.md` on branch `b3`](https://github.com/neo4j-partners/semantic-pharma/blob/b3/docs/b3/b3-improved.md). Its "Current status and next steps, 2026-12-07" section and its phase checklists are the source of truth.

**sandwright version:** `main` at `99ae547` on `github.com/retroryan/sandwright`. It has D86, the per-profile GitHub App, and ledz's merge for init: `orchestrator.toml` is read as untrusted input, init requires only CI jobs that run on PRs into `next`, and doctor checks that `next` exists.

## Review for an 8-hour finish

olliz reviewed this section on 2026-12-09 at ozz's request, against `b3` at `3bf6dc34`. It read the nine task files, `orchestrator.toml`, `b3-improved.md` and the code the tasks name. It read no sealed folder, no run result and no env file. ozz reviews this section first, and the user decides.

### Verdict

All of B3 can't finish in 8 hours. The plan's own estimates for R5 to R8 add up to about 13 to 22 hours. The batch alone is 4 to 8 hours, because `eval/plans/b3.yaml` runs one run at a time (`workers: 1`). Even with agents that never stall, the path holds about a dozen human and live steps:
- reviews by the lane reviewer and seq;
- the user's GitHub approval of each PR that touches a sensitive path;
- two guard patches;
- three live gos;
- the batch cap;
- seq's READY;
- the tag.

What can be done in 8 hours is everything up to the `b3-batch` tag. The batch would then run overnight under the user's cap, and the report would follow the next day. The proposed slice below does that.

The tasks are close. Two of them can't be finished as written, FB-01 and FB-08. Three need one decision written into them, FB-02, FB-04 and FB-07. The rest are ready.

### Each task

| Task | Verdict | What is missing |
|---|---|---|
| FB-01 | Not as written | See note 1 |
| FB-02 | Needs decisions | See note 2 |
| FB-03 | Ready, with small gaps | See note 3 |
| FB-04 | Needs a decision | See note 4 |
| FB-05 | Ready once the interfaces are fixed | See note 5 |
| FB-06 | Ready | Nothing. It is a good first EC2 run |
| FB-07 | Needs a fix | See note 6 |
| FB-08 | Not as written | See note 7 |
| FB-09 | Ready | Nothing blocks it. It is off the critical path |

1. **FB-01 can't count tool errors from the record models.**
   - `RunRecord.tool_uses` holds `ToolUse(tool, turn)` only (`src/pharma_eval/records.py:89`). The run's `is_error` flag lives on `ToolCallLog` in `src/pharma_eval/agent/loop.py:152`, and `runner.py:279` drops it.
   - The only errors a record keeps are SQL errors, in `ExecutedStatement.error` and `sql_errors`. A failing `get_context`, metric tool or `genie_ask` call leaves no trace in `runs.jsonl`.
   - The per-call flag also sits in `raw/<run_id>.jsonl`. Those events carry `input` and `result_excerpt`, which hold answer text, so reading them needs care, and the task forbids a new reader.
   - The agent would have to guess. Pick one of two fixes. (a) Add `is_error: bool = False` to `ToolUse`, write it in `runner.py`, and widen `allowed_paths` to both files. (b) Allow a reader of `raw/*.jsonl` that keeps only the `type`, `tool` and `is_error` keys.
   - The task should also say whether runs with `infra_error`, a turn limit or a context-too-long stop count as failures. It should give the plan's `sections` name and `seed`, which `b3-dry.yaml` has and the task doesn't mention.
2. **FB-02 needs three decisions.**
   - **How to call an arm's `run_sql`:** The probe must use the same fenced registry the arm runs with. `build_registry` in `src/pharma_eval/agent/arm_tools.py:83` adds `semantic_fence()` for the fenced arms. A probe on a bare executor would skip the fence it exists to test. Name `build_registry` with `ArmDeps`, built as `src/pharma_eval/agent/cli.py:111` builds them.
   - **The principal:** `b3-improved.md` says the probe runs under one principal. The task doesn't say which one.
   - **The NULL probe's `supplier_id`:** Say it comes from the R5 values file that `scripts/b2/r5_calls.py values` writes. Also define a pass: any call that returns no error envelope passes.
   - **The full Genie hash:** No tracked file holds more than its 8-character prefix. "The driver supplies it in the PR review" is a human step in the middle of the run, and no agent reads review comments back into code. Give `run_probes()` an `expected_sha256` argument, and let FB-05 read the value from the live env file. Or write the full value into the task file now. It is a content hash, not pool information.
3. **FB-03:**
   - `r5_calls.py` has a writer for the calls file and a reader only for the values file. "Read the calls file through `r5_calls.py`'s own models" therefore means `yaml.safe_load` plus `R5Call(**entry)`. Say so.
   - Define a refusal as a result with a non-null `error` envelope.
   - Fix the executor's signature, the same in FB-03 and FB-04, for example `Callable[[str, dict, Role], ToolResult]`. FB-05 can then be built in parallel.
4. **FB-04:**
   - b3-improved's R5 checklist covers each P7 *warehouse-set* call under contract revision 3.8. The task says "each reference set" and points at a folder of seven files, one of which is `index.json`. Name the sets, or name the contract line that lists them.
   - Say that N's direct SELECT is the `sql` in the audit envelope, from `to_dict()` and not from `model_view()`, re-run as the principal.
5. **FB-05:**
   - It waits for FB-01 to FB-04 to merge only because their interfaces are unknown. Write each module's entry function and result type into FB-01 to FB-04, and FB-05 can run in the same round against fakes. That saves about 1.5 hours of serial time.
   - Point the live clients at `src/pharma_eval/agent/cli.py`, around lines 100 to 230, and at `load_principals`. `fresh_genie.py` and `reset_aura.py` are admin scripts and build different clients.
   - Give the `pharma-bench` subprocess a stated timeout, for example 60 minutes.
6. **FB-07 checks a field that doesn't exist per question.**
   - `as_of` is a field of the question file, `QuestionSet.as_of`, read from the top level at `src/pharma_eval/questions.py:100`. Questions have no as-of date of their own.
   - Reword it: every question file in the folder, loaded with `load_questions`, has an `as_of` equal to the manifest's, and a file with an empty `as_of` fails.
   - Name one manifest model, and say why. Both `src/pharma_semantic/shared/manifest.py` and `src/pharma_load/manifest.py` have an `as_of`. The first is the one `scripts/b2/question_set.py` used to write the question files' `as_of`, so the check compares the same field. Name the manifest file the driver passes.
7. **FB-08 does its re-pin before the input it pins is final.**
   - `RUNTIME_LAYER` hashes plan file bytes, and `b3-improved.md` says it is re-pinned on the final plan files. The driver fills G's 30 ids after FB-08 merges, which changes `b3-g.yaml` and breaks the pin again.
   - The task also leaves to the agent whether `b3-g.yaml` joins the pin. That is a pre-registration input, so it is the driver's and seq's call, not a builder's. The test comment's own rule ("every B3 arm runs the B3_PLAN plan... the plan by name") says that it joins.
   - It waits for the R6 go, a human step.
   - `b3.yaml` still carries the old design's `cap_usd: 78` and its comment, which the R6 driver step has to change anyway.

**Across all tasks:**
- `[merge] sensitive_paths` covers `scripts/live/` and `eval/plans/`. Six of the nine PRs (FB-01 to FB-05 and FB-08) therefore wait for the user's approval on GitHub. Add the lane reviewer and seq on each PR, and reviews are the largest human cost in the run.
- Until ledz's image fix lands, 8 codex-readcheck tests fail in boxes. A task that runs the full suite will see them and may chase them. Each task should name them as known and out of scope.
- Setup step 7 below still says the test command is `uv run pytest ...`, and its protected list leaves out `scripts/box_pytest.sh`. `orchestrator.toml` runs `bash scripts/box_pytest.sh` and protects it. The text is stale, not the file.
- The plan says 7 runs at once, and open decision 3 suggests 3.

### What to cut, and stay valid

These cuts keep pre-registration 3 and every seq rule whole:
1. **Run FB-05 in the first round.** Fix the interfaces in FB-01 to FB-04 so FB-05 doesn't wait for them. This saves about 1.5 hours.
2. **Run G's draw before R5.** The draw needs only the sealed run folder and the committed seed. The ids are logged in the open anyway, by Decision 7. The driver commits the draw's output to `docs/b3/g-subset.txt`, and FB-08 reads the ids from that file, so they stay out of the task file and its PR text. FB-08 then runs in the first round with one re-pin. This removes a round and the R6 go from FB-08. It changes the order of a pre-registered step, so seq rules on it first.
3. **Smallest smoke pass.** Use one dev question per arm, 5 runs, as the dry run does. b3-improved asks for "a few", so the driver picks the count.
4. **Drop FB-09 from the critical path.** The driver fills the report at R8 anyway. Run it if a slot is free.
5. **One review per PR, in parallel.** Brief the lane reviewer and seq together as soon as CI is green, not one after the other. seq's review of the R5 runner can cover FB-01 to FB-05 as one unit before `next` merges into `b3`.
6. **The user's approvals in one sitting.** The user approves the sensitive PRs in one pass at a planned time.
7. **Draft pre-registration 3 during the R5 build.** The driver writes it while agents build. Only the R5 results and the dry-run numbers wait.

These would change a pre-registered or user-set rule. Each needs seq and the user:
- **`workers` above 1 in the batch.** This is the one cut that could bring R7 near 2 hours. Pre-registration 3 is still unwritten, so it could set the worker count, but 2.3's "one run at a time" would have to be disclosed as superseded.
- **The R5 dev pass as the dry run.** Both measure cost per arm on the five arms. The dry run also proves the batch plan files and the batch guard patch work, which the smoke pass does not.
- **Taking `scripts/live/` out of `sensitive_paths`.** The protected guard already stops any new live script from running without the user's patch. ledz recommends `--approve` instead. See Decisions.

These are not valid cuts:
- running fewer than the 90 questions on W, K, D and N;
- dropping the P1 or P7 live equality checks;
- skipping seq's M8 rerun after an R5 fix.

### Smaller slices

| Slice | What it gives | What it gives up |
|---|---|---|
| **To the `b3-batch` tag in one day (recommended)** | R5 green, pre-registration 3 READY and the tag, in about 7 to 8 hours. The batch runs overnight, and the report follows the next day | A same-day result |
| **R5 only** | A proven R5 runner and a tool-health result on all five arms, in about 5 hours with slack | Everything from R6 on. It moves the decision point, nothing more |
| **Family A without G** | Saves FB-08, the draw, G's probe and about 1 hour | G1 and G2. Pre-registration 3 would have to defer G openly, and that reverses the user's decision 6 |

Running fewer questions is not a valid slice. The tested gaps in pre-registration 3 assume 90, and 30 for G.

### Timeline for the recommended slice

Times are hours from the start. "Driver" means the local driver session.

| From | To | Step | Who |
|---|---|---|---|
| 0:00 | 0:30 | Apply the task changes below. Commit the seed, run G's draw if seq approves it before R5, and write the R5 values and calls files | Driver, user commits |
| 0:30 | 1:15 | Operator steps 8, 9 and 10: doctor, the tasks and preflight, and FB-06 as the first EC2 run. Steps 2 to 7 are done | User |
| 1:15 | 3:00 | FB-01 to FB-07 and FB-09 in one round. FB-08 waits for round 2. The driver drafts pre-registration 3 alongside | Agents, driver |
| 2:30 | 3:45 | Reviews as each PR goes green, then the user's approvals in one sitting and the merges | Reviewer, seq, user |
| 3:45 | 4:15 | `next` into `b3`, then full gates once on the tip | User, CI |
| 4:15 | 4:30 | R5 guard patch. The user applies it | Driver, user |
| 4:30 | 5:30 | R5 run. A tool error stops the slice here. A fix task, its review and the M8 rerun add about 2 to 3 hours | Driver |
| 5:30 | 6:15 | As-of check, the batch guard patch and the user's apply. Then the dry run | Driver, user |
| 6:15 | 7:30 | The user sets the cap. Pre-registration 3 is final, seq gives READY, CI is green and the driver tags `b3-batch` | User, seq, driver |
| 7:30 | 8:00 | Slack | |

After the slice, R7 runs for 4 to 8 hours at one worker, with each resume needing the user's go. R8 takes 2 to 3 hours.

### Exact changes to make

olliz applied the task-file changes and this plan's changes on 2026-12-09, uncommitted, for ozz's review. The user chose fix (a) for FB-01. Items 6 and 8 below differ from the first draft of this review, per ozz's corrections.

**Task files:**
1. **FB-01:**
   - Choose fix (a) or (b) from note 1. For (a), add `src/pharma_eval/records.py` and `src/pharma_eval/agent/runner.py` to `allowed_paths`.
   - Say which run stops count as failures.
   - Give the `sections` name and the `seed`.
   - Name the entry function and its return type for FB-05.
2. **FB-02:**
   - Name `build_registry` with the arm's real `ArmDeps` and fence.
   - Name the probe's principal.
   - Say the NULL probe's `supplier_id` comes from the values file, and that any call with no error envelope passes.
   - Replace the `# DRIVER:` hash with an `expected_sha256` argument. Or write the full value into the task.
   - Fix the `run_probes()` signature.
3. **FB-03 and FB-04:**
   - Give one shared executor signature.
   - Define a refusal as a non-null `error`.
   - FB-03 reads the calls file with `yaml.safe_load` and `R5Call(**entry)`.
   - FB-04 names the P7 warehouse sets, or contract revision 3.8, and the audit `sql` as the direct SELECT.
4. **FB-05:**
   - Remove `depends_on` and build against the fixed signatures.
   - Point the live clients at `src/pharma_eval/agent/cli.py` and `load_principals`.
   - Take the expected Genie hash from the env file.
   - Set a `pharma-bench` timeout.
5. **FB-07:**
   - Check each question file's `as_of`, not each question's.
   - Name `pharma_semantic.shared.manifest.Manifest`, with the reason, and the manifest path argument.
   - Replace the "question with no as-of date" test with a file whose `as_of` is empty.
6. **FB-08:**
   - Read the 30 ids from `docs/b3/g-subset.txt`, which the driver commits after the draw. The ids stay out of the task file and its PR text.
   - Keep the dependency on the draw, which works whether the draw runs before R5 or at R6.
   - State that `b3-g.yaml` joins `RUNTIME_LAYER`, pending seq's ruling.
   - Re-pin once, on the final files. Superseded on 2026-12-10: the pin is provisional, and the R6 cap edits move it again.
   - Leave `b3.yaml`, and its cap, to the driver at R6.
7. **Every task:** Name the 8 codex-readcheck box failures as known and out of scope.
8. **Every task, from ledz's answers on sandwright's file limits:**
   - `allowed_paths` lists every file the task might touch, since sandwright checks it on the final diff and `widen` can't add a sensitive path.
   - Run your own tests by node id while working, and the full suite once at the end. It takes 4 to 6 minutes in a box.
   - Fixtures use obvious fake credentials, because the credential scan flags real-looking ones.

**This plan:**
1. Under "Run order", step 2, add FB-05 and FB-08 to the first round. Move G's draw and the R5 values and calls files ahead of it.
2. Under "Setup", step 7, change the test command to `bash scripts/box_pytest.sh ...`, and add `scripts/box_pytest.sh` to the protected list.
3. Under "Decisions", add four open items for seq, none applied yet:
   - batch `workers` above 1;
   - the smoke pass as the dry run;
   - `scripts/live/` out of `sensitive_paths`, now replaced by ledz's `--approve` proposal, pending the user;
   - G's draw before R5.
4. Under "Tasks", replace the "Driver steps the tasks leave open" list with the files and values the driver now supplies.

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

**Values R4 fixed:** R5 and R6 compare against these hashes. D's deployed layer is `571d233f…`. G's live space is `d428dfd1…`, re-pinned after R5 attempt 2 from `bf8299f8…`. N's export is `a9f7f3e3…`. seq's leak group N is `2bf5588a…`, and all checked files hash to `26308844…`.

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
5. [x] **Cut `next` from `b3`, then run init:** sandwright is at `99ae547`, ledz's merge for init. Operator commands 2 to 4 below have the commands. `next` must exist before init runs, or init cuts it from `main`, which lacks B3's work.
6. [x] **Check the App:** `SUPERVISOR_PROFILE=semantic-pharma uv run python -m orchestrator.github_app` must list `neo4j-partners/semantic-pharma`. It needs the profile file that `init` writes.
7. [x] **Write `orchestrator.toml`:** It is committed on `b3` in `20e58936`, so `next` gets it when it is cut. init leaves an existing file alone, so no setup PR into `main` and no merge of `main` into `next` are needed. `main` holds 211 commits that `b3` lacks, and that merge would bring them into B3. The file sets:
   - `base = "next"` and `id_prefix = "FB"`.
   - `[tests] command` runs `bash scripts/box_pytest.sh -q -p no:cacheprovider --junitxml=/out/junit.xml`. The script copies the box's `/work` to the path the B3 harness expects and runs pytest there. pyproject's `addopts` already leaves out the Docker tests. `rerun = false`, since CI's `Offline checks` job runs the suite on every PR.
   - `[agent] silence_min = 20`, since the suite runs quietly for several minutes.
   - `protected_paths`: `.github/`, `.claude/`, `CLAUDE.md`, `.mcp.json`, `scripts/live/guard.py`, its test `tests/scripts/test_b2_guard.py`, `docs/b3/b3-improved.md`, `docs/b3/preregistration*.md`, `docs/b3/approval.md`, `contracts/`, `tasks/` and `scripts/box_pytest.sh`.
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

The supervisor is an interactive session. It starts the 8 tasks, which share no files. FB-05 no longer waits for FB-01 to FB-04, because their interfaces are now fixed in the task files. The `is_error` line in `contracts/results.schema.json` is committed with the task files, so it reaches `next` before the round. FB-08 is held for round 2. It runs only after seq rules on the draw's timing and the driver commits `docs/b3/g-subset.txt`.

```bash
cd ~/projects/personal/sandwright
export SUPERVISOR_PROFILE=semantic-pharma
uv run orchestrator supervise --worker ec2 FB-01 FB-02 FB-03 FB-04 FB-05 FB-06 FB-07 FB-09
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
| FB-01 | **R5 smoke plan, error flag and error summary:** `eval/plans/b3-smoke.yaml` for one dev pass on W, K, D, N and G through `pharma-bench run`. `is_error` on `ToolUse`, written by the runner. A script that prints tool calls, tool errors and failed runs per arm and tool, with no answers or SQL. It reuses the batch runner | M | none | `eval/plans/b3-smoke.yaml`, `scripts/live/r5_errors.py`, `src/pharma_eval/records.py`, `src/pharma_eval/agent/runner.py`, two tests |
| FB-02 | **R5 probes:** The short-name probe on each arm's fenced `run_sql`, N's NULL `material_id` call, and G's read-back hash against a full `expected_sha256`. Typed functions with fake executors | M | none | `scripts/live/r5_probes.py`, its test |
| FB-03 | **R5 equality, P3, P5 and P6:** Runs the calls `scripts/b2/r5_calls.py` writes on D and N under each of the four principals, with the contract's row rule | M | none | `scripts/live/r5_equality.py`, its test |
| FB-04 | **R5 equality, P1 and P7:** P1 compared value for value after `ResourceNames`. P7 on the warehouse sets, with N's direct SELECT as the third result | M | none | `scripts/live/r5_equality_p1_p7.py`, its test |
| FB-05 | **R5 command:** One command with no arguments runs FB-01 to FB-04, prints one line per check, and refuses past the $15 cap. Built against the fixed interfaces, with fakes | M | none | `scripts/live/r5.py`, its test |
| FB-06 | **Grants NIT:** `(ENV, True)` in `MODES` | XS | none | `tests/pharma_infra/test_dbx_grants.py` |
| FB-07 | **As-of check:** Every question file's `as_of` equals the manifest's. Prints only the result | S | none | `scripts/b3_as_of_check.py`, its test |
| FB-08 | **Plan file for G, RUNTIME_LAYER re-pin, round 2:** `eval/plans/b3-g.yaml` with the ids from the committed draw file. `b3-g.yaml` joins the pin, pending seq's ruling. The pin is provisional, and the R6 cap edits move it again | S | seq's ruling and the draw file | `eval/plans/b3-g.yaml`, two pin tests |
| FB-09 | **Report skeleton:** `docs/b3/b3-report.md` in the shape of `docs/runs/mb1-report.md`, every number `TBD` | S | none | `docs/b3/b3-report.md` |

**What the driver supplies:**
- **Before the first round:** The `is_error` line in `contracts/results.schema.json`'s `ToolUse` is committed to `b3` with the task files, so it reaches `next`. `contracts/` is protected, so no agent can make it.
- **Before R5:** The driver confirms or replaces the smoke plan's question list. FB-01 copies `b3-dry.yaml`'s list, because a phase can't have an empty list.
- **Before R5:** The driver writes four untracked files for FB-05. `runs-local/b3/r5-calls.yaml` and `runs-local/b3/r5-values.yaml` come from `scripts/b2/r5_calls.py`. `runs-local/b3/r5-expected.yaml` holds `genie_space_sha256`, the full Genie hash, and `short_name_principal`, the role the short-name and NULL probes run under. `runs-local/b3/smoke-manifest.json` comes from `uv run python scripts/live/bench.py pharma-bench manifest --plan eval/plans/b3-smoke.yaml`. `r5.py` refuses with exit 2 when any of the four is missing.
- **Before FB-08:** seq rules on the draw's timing and on `b3-g.yaml` in `RUNTIME_LAYER`. Then the driver commits G's draw output to `docs/b3/g-subset.txt`. FB-08 checks its `sha256` line and copies the ids into `b3-g.yaml`.

**`docs/runs/b2-report.md`:** This file isn't on `b3`. `main` moved the benchmark reports out of the repo in `6f41eac1`. FB-09 uses `mb1-report.md` for its shape instead. Where the final B3 report lives is the user's call at R8.

After each PR goes green, the local reviewer session and seq review it. Then `orchestrator merge FB-xx` merges it into `next`. The maintainer merges `next` into `b3`.

## Run order

1. **Setup:** Operator commands 2 to 10 above.
2. **R5 code, round 1:** Run the 8 tasks FB-01 to FB-07 and FB-09 in parallel. They share no files, and FB-05 builds against the fixed interfaces. Merge each into `next`, then `next` into `b3`. Full gates run once on the `b3` tip. FB-08 is held for round 2. It runs once seq rules and the driver commits `docs/b3/g-subset.txt`, before R5 if seq approves the early draw, or at R6.
3. **R5 guard patch:** The driver writes the patch that opens exactly `scripts/live/r5.py`. The user applies and commits it.
4. **R5 run:** The driver confirms the smoke plan's ids and writes the four driver files. The smoke manifest comes from `uv run python scripts/live/bench.py pharma-bench manifest --plan eval/plans/b3-smoke.yaml`. Then the driver runs R5 from a tip that seq's M8 covers. Any tool error becomes a new sandwright task under Decision 9, and each fix moves its pins in the open. The driver stops and reports.
5. **R6:** After the user's go, the driver runs G's seeded draw, unless it ran before R5, and commits `docs/b3/g-subset.txt`. Then run FB-08 as round 2, unless it already ran. The driver writes pre-registration 3, runs the as-of check locally, and rebuilds the batch guard patch. The user applies it. The driver runs the dry run, and the user sets the batch cap. seq gives READY, CI goes green, and the driver tags `b3-batch`.
6. **R7:** The driver runs the batch under the user's cap. Each resume needs the user's go.
7. **R8:** The driver fills FB-09's skeleton. seq checks the numbers. The user merges `b3` into `main`.

## Decisions

Answered on 2026-12-09:
- **Project:** A sandwright profile, `semantic-pharma`, on the `neo4j-partners/semantic-pharma` repo.
- **Python 3.14:** Widened and re-locked.
- **Base branch:** `next`, cut from `b3`. The maintainer merges `next` into `b3`.

Answered on 2026-12-10, after preflight on all nine tasks ($4.13):
- **Preflight choices:** The user accepted every recommendation in the preflight reports, and the task files carry them. FB-01 counts only called tools. FB-03 counts a refusal on both sides as equal and compares numbers by value. FB-04's P1 question must match a concept. FB-05 runs the dev pass through `scripts/live/bench.py`, checks the guard and refuses the shared warehouse. The smoke manifest is a fourth driver file. FB-07 has a fixed ERROR line. FB-09 may show the fixed design values.
- **FB-08:** Held for round 2, until seq rules and the driver commits `docs/b3/g-subset.txt`.
- **Skipped tests:** The 5 case-sensitive tests in `test_reset.py` are deselected on a case-sensitive filesystem instead of skipped, in PR #3.

Still open for the user:
1. **Rulesets:** Are init's rulesets on `main` acceptable on `neo4j-partners/semantic-pharma`?
2. **Reviewers:** Confirm that the lane reviewer and seq still review each PR before merge, as `b3-improved.md` requires. Name the sessions that take those roles now.
3. **Subscription use:** sandwright has no dollar cap and draws on the Claude plan's limits. Confirm a parallel limit, such as `MAX_PARALLEL=3`.
4. **`--approve` for sensitive tasks:** Settled by the user on 2026-12-09: use `--approve`. ledz recommends keeping `scripts/live/` and `eval/plans/` in `sensitive_paths`, and starting the supervisor with `--approve FB-0X` for the sensitive tasks. `--approve` holds only while the task file is unchanged since the session began, every sensitive file is in `allowed_paths`, and the review is clean with green CI. This replaces open item 3 for seq below. Preflight on all 9 tasks, about $4.50, is approved too.

Open for seq, asked at the user's request on 2026-12-09. None is applied yet:
1. **Batch workers above 1:** Pre-registration 3 could set the batch's `workers` above 1. Section 2.3's "one run at a time" would then be disclosed as superseded.
2. **The smoke pass as the dry run:** Both measure cost per arm. The dry run also proves the batch plan files and the batch guard patch, which the smoke pass does not.
3. **`scripts/live/` out of `sensitive_paths`:** Withdrawn. The user chose `--approve` instead.
4. **G's draw before R5:** The driver would run the draw and commit `docs/b3/g-subset.txt` before R5, so FB-08's round 2 runs before R5 instead of at R6. FB-08's task depends on the draw file, so it works either way.
5. **`b3-g.yaml` in `RUNTIME_LAYER`:** FB-08 adds G's plan to G's `RUNTIME_INPUTS` and re-pins `RUNTIME_LAYER`. That pin is provisional, because the R6 cap edits move it again. seq rules whether the pin covers `b3-g.yaml`. FB-08 runs only after that ruling.
