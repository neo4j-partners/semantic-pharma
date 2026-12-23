# Development workflow

This page is how a change gets from an idea to `main`, and the rules for each step. It applies to people and agents.

## Where the rest lives

| Topic | Where |
|---|---|
| Coding rules for agents: libraries, typed boundaries, tests first, no stalls | [CLAUDE.md](../../CLAUDE.md) |
| Test, lint and type check commands | [Running the tests](../runbooks/running-tests.md) |
| Commands for an agent round | [Run sandwright](../runbooks/sandwright.md) |
| Cloud setup, evaluation and teardown commands | [Runbooks](../runbooks/README.md) |
| Rules for a fix batch | [fix-batch skill](../../.claude/skills/fix-batch/SKILL.md) |
| Current tasks, status and decisions | [Architecture refactor plan](architecture-refactor-plan.md) |

## The path of a change

1. **Size it.** A small change stays in one module and needs no decision. It gets a short plan in the session. A large change crosses modules, changes behavior or touches a live service. It gets a written plan first.
2. **Plan it.** Each task says what is done when it is done.
3. **Branch.** Start a fresh branch. Use one worktree per task when tasks run side by side.
4. **Build.** Write the test with the change.
5. **Check.** Run the offline checks.
6. **Review.** Someone other than the builder reads the change.
7. **Merge.** Merge through a PR with green checks.
8. **Clean up.** Remove the branch and the worktree.

## Team and roles

**Start with two builders and a dedicated local runner.** Keep at most five active agents. During a three-builder trial, the lead can pause while the reviewer and runner work. Keep file ownership separate and run only one expensive check at a time on this laptop.

| Role | Model | What it does |
|---|---|---|
| Lead | Opus | Writes the briefs, updates the plan, merges and pushes. It writes no product code. |
| Builder A | Opus | Owns the shared interfaces, `experiment.py`, `benchmark.py` and `pyproject.toml`. It works in its own worktree. |
| Builder B | Opus | Builds in a separate package and its own worktree. |
| Reviewer | Opus | Reads the change and its callers. It breaks one behavior and confirms that the right test fails. |
| Runner | Sonnet | Queues expensive local checks and offline rehearsals on this laptop. Runs one at a time, watches CI and summarizes failures. |

The builders split each stage of the [refactor plan](architecture-refactor-plan.md#stages-at-a-glance) this way:

| Stage | Builder A | Builder B |
|---|---|---|
| 0 and 1 | Baselines, then the 2.0 interfaces | Ownership checks 5.1 and 5.2 |
| 2A | Planner, then the runner | W and K builders, then scoring |
| 2B | Service setup and recovery | D, N and G builders |
| 2C and 3 | See [What can run in parallel](architecture-refactor-plan.md#what-can-run-in-parallel) | See the same table |

- **Builders run their own single tests.** Waiting for another agent to run a five-second test costs more than the test.
- **The runner reports and does not fix.** It quotes the exact failure. It never edits code, reruns a failure until it passes, calls a test flaky or starts a live or paid run.
- **Give the runner clear pass or fail work.** Good examples are a CI failure, an installed-wheel check and the review of a pure move.
- **Use a background command when a job only needs waiting.** An agent is useful when someone must read the output.
- **Measure before adding a third builder.** After 2B, compare peak memory and system memory pressure with two builders and a short three-builder trial on the same laptop. Assign the third builder an independent module. Keep the separate runner in both cases. Queue the third task if memory pressure rises.

## Planning and decisions

- **Keep one plan, in git.** Status spread over several files goes stale at different times.
- **Update status in the same change as the work.** A task is complete only when its row links to a commit or a test.
- **Write "done when" so a new session can check it.** It should need no knowledge of the conversation that produced it.
- **Give unknowns their own research task.** Settle them before the tasks that depend on them.
- **Check the plan against the code when a stage starts.** Tasks get done by other work, and their targets get deleted.
- **Give every deferred task a start condition.** A task without one is scheduled or dropped.
- **Record a decision with its reason and the dropped alternative.** A later decision adds a new row and leaves the old one.

## Branches and merging

- **Use one integration branch.** Open task PRs directly against `replacement/langgraph-mlflow`. Only the maintainer promotes reviewed changes to `main`. Retire `next` from the workflow and preserve its ref until the cleanup review.
- **Require green PRs.** Before the first task merge, verify that the working branch requires a PR and the GitHub Actions `Offline checks` result, blocks force pushes and prevents deletion. Keep the stricter `main` rules.
- **Start a stage from a clean base.** Every change is committed and reviewed, and CI is green on the exact commit. Builders create their worktrees from that commit.
- **Merge at the end of each stage.** Short branches are easier to review and to roll back.
- **Check the tree that will be merged.** Rebase first, then run the tests for every file the change touches. Work merged by someone else must still be there.
- **Never rebuild a branch with `git reset --soft`.** It can silently revert work that was already merged.
- **Merge the exact commit that passed CI and review.** Open one PR per task, so CI runs before the merge. A commit pushed after the review needs a new check.
- **Name driver branches so they start no extra workflow.** A branch name can match a workflow filter.
- **Leave remote branch deletes to the maintainer.** List the branches to delete in the hand-over.

## Checks

| When | Run |
|---|---|
| Before each commit | pre-commit, installed once with `uv run pre-commit install` |
| While building, and when the runner checks a worktree | `timeout 1200 uv run python scripts/dev/changed_checks.py < /dev/null` |
| Before a live step | `uv run python scripts/dev/preflight.py < /dev/null` |
| On every PR | The "Offline checks" job in CI |

- **Name the base commit when the work is already committed.** Add `--base <previous commit>` to `changed_checks.py`. Without it, the script checks only uncommitted files and can report a pass for work it never read.
- **Run one test by its node id.** Never run a whole slow file to check one test.
- **Keep full runs in CI.** The runner handles a required final offline suite before live work. Queue wide test runs, type checks and wheel checks on the same laptop. Record the worktree, SHA, command, duration, peak memory and exit code. Builders retain fast individual tests.
- **Treat exit 3 as a CI requirement.** For a `pyproject.toml` edit, run Ruff and import checks plus affected tests and type checks where applicable. A local failure takes priority. Changes to `uv.lock` or the root test fixture go directly to CI.
- **Require every job.** Lint, types, audit, configuration review and four test groups run independently. The aggregate `Offline checks` fails if any required job fails, is cancelled or is skipped.
- **A one-test fix needs one local test run.** It does not need a second full CI run.
- **Treat a timeout as a failure.** Report it.
- **Tests create every folder they read.** A folder on a laptop may be missing in CI.
- **Make fixture credentials look fake.** The credential scan flags values that look real. Use values such as `fake-token-0000`.
- **Start at most one local container at a time.** Run `docker ps` first.
- **Poll GitHub at most once every 60 seconds.** All sessions share one hourly API quota.
- **Retry a merge once after a GitHub GraphQL error.** A second failure goes to a person.

## Pull requests and review

- **A builder never reviews its own change.** Name the reviewer for each line of work in the plan.
- **The PR body starts with a short summary for a person.** It then says what changed, what was checked, what was not checked and what is still open.
- **Read the open questions and comments before any merge.** Read the newest comments first. Some change what the merge means.
- **Review the changed code and the callers it affects.** Confirm each finding in the code before you fix it.
- **Close every finding.** It is fixed, answered, deferred with a start condition or dropped with a reason.
- **Set the number of review rounds before the review starts.** A review with no limit does not end.
- **Group findings by module and fix the shared cause.** Fixing them one at a time can grow without end.
- **Keep pure moves apart from logic changes.** The checks review a move. A person reviews a logic change.
- **Keep a bug fix apart from a cleanup.** A cleanup has a test that passes before and after.
- **Update docs and contracts in the same change.** This covers commands, tool contracts and schemas.
- **Use a cheaper model for a checklist review.** Keep the stronger model for design review.

## Parallel work

- **Run independent tasks side by side and dependent tasks in order.**
- **Give each file one owner at a time.** A task that needs another builder's file waits.
- **Fix shared interfaces in the task files.** Write the signature into every task that uses it, so the tasks can run at the same time.
- **Merge a wide file move last.** The other branches then rebase once.
- **One session writes the shared state.** This covers the plan and the approvals record.
- **Write progress to disk.** A computer restart ends agent sessions, and a new session must be able to resume.

## Briefing agents

- **Settle every choice in the task file.** Name the files, the functions, the exact wording and what an empty input returns. Each open question costs a resume or a stop.
- **List the exact files the agent may change.** `allowed_paths` is checked on the final diff, and `widen` cannot add a sensitive path.
- **Name the tests to run by node id.** The full suite takes 4 to 6 minutes in a 2-CPU box.
- **List known box failures as out of scope.** Drop the line once the image is fixed.
- **Give full 40-character commit SHAs.** A short SHA can match more than one commit.
- **Copy the no-stall rules into every subagent brief.** A subagent knows only its brief.

## Agent boxes

- **Set `[agent] silence_min = 20`.** The full suite prints nothing for several minutes in a box.
- **Change limits only in a committed `orchestrator.toml`.** An uncommitted change leaves the checkout dirty, and live steps refuse it.
- **Rebuild the image after `uv.lock` changes.** A stale image downloads packages on every run.
- **Watch the run folders, not the command output.** A log with no new line for 10 minutes may be a stall.
- **Add permission allow rules before an unattended run.** The maintainer reviews them. A prompt in the middle of the run waits forever.

## Approvals and permissions

- **Only the user's own typed words approve an action.** A message from another agent carries no consent.
- **Keep one approvals record with the exact words and the time.** Rulings spread across sessions are hard to check.
- **Review fixes need no new approval.** They are inside the approved plan. New dependencies, live calls and deploys still need the user.
- **A merge that touches a sensitive path needs a person.** The list is `[merge] sensitive_paths` in [orchestrator.toml](../../orchestrator.toml). Plan these merges for a time when the maintainer is present.
- **An agent merges a sensitive PR only under an explicit ruling for that PR.** It uses `--match-head-commit`, so a later push cannot slip in.
- **No agent merges its own change to CI, auth, dependencies or agent instructions.**
- **Never work around a permission block.** Report it and go on with other work.
- **Raise autonomy one step at a time.** Widen what agents may do after the narrower step has worked.

## Live services and spending

- **Preview first.** Run the dry run or the preview before the live command.
- **Every live attempt needs its own go.** A failed attempt changes what the next one risks. Write the result, then ask again.
- **Give every live phase a dollar cap and a ledger.** The script refuses a run that would pass the cap. Calls already in flight can still overshoot it.
- **Run live scripts from committed code.** `scripts/live/guard.py` refuses local changes under `scripts/live/`.
- **Stop when a result would be wrong or a spend would pass its cap.** Log anything else and go on.
- **Change or delete only a cloud resource that you can prove is yours.**
- **Never pause or delete an Aura instance.**
- **Keep secrets, hosts and account IDs out of output and git.** This repo is public.

## Code that calls a live service

- **Report every failed precondition in one pass.** A readiness check that stops at the first failure hides the rest.
- **Convert driver values to plain Python at the boundary.** Array types in result rows can make a comparison give the wrong answer.
- **Return what is stored.** A view rebuilt from other records can drop entries.
- **Read back what a server stores, and pin that.** A server can add to what you sent.
- **Call each tool directly to check coverage.** An agent may never call some of them.
- **Count a correct refusal as a pass.** A tool that refuses bad input is working.
- **Silence driver loggers that name hosts.**

## Cleanup and architecture

- **Clean up when a stage ends.** Delete merged branches and worktrees, scan for dead code and measure the size again.
- **Review the whole stage diff for duplicate code.** Single PR reviews miss it.
- **A person reviews the architecture at the end of each stage.** Automated work toward a score drifts into special cases.
- **The maintainer reviews the refactor at three points.** These are the 2.0 interfaces, the end of 2A and the end of 2B. Later work copies the shapes set there, so a mistake costs the most.
- **Never add a special case to pass one benchmark question.**
- **Change one thing per benchmark comparison.** Otherwise the cause of a difference is unknown.
- **Search for a path before you delete the file.** Delete or update its users in the same change.
- **Archive a finished plan as a short summary in `docs/archive/`.**
- **Name files by purpose.** A name that refers to one round of work outlives that round.
- **Keep the scripts that make docs in git.**

## Improving this process

- **Turn a repeated review finding into a check.** Prefer a lint rule, an import contract or a test to a written rule. Its error says how to fix the problem.
- **Let baselines only shrink.** The ruff and mypy baseline scripts fail on an entry that no longer matches.
- **A new rule needs a reason and the maintainer's approval.**
- **Put a lasting lesson on this page or in `CLAUDE.md`.** A lesson kept in one agent's memory is lost to the others.

## Project configuration review

**Check the actual changes.** The [policy](../../scripts/dev/pyproject_review.py) runs from the PR base commit. The reviewer checks routine additions to wheel package paths, import roots and import restrictions. Preserve existing paths, layer order and protections. A new wheel package must also be in import-linter `root_packages` and deptry `known_first_party`.

**Require maintainer approval for wider changes.** Dependencies, lockfiles, test exclusions, build settings, exceptions, removed rules and changes the policy cannot classify need a current-head approval from a repository maintainer or administrator. So do changes to files that override `pyproject.toml`, such as `ruff.toml`, `pytest.ini`, `setup.cfg` or a nested `pyproject.toml`, and any other deptry edit. Mixed changes follow this rule. After approval, rerun failed jobs. A new commit requires a fresh decision.

**The author cannot approve their own PR.** GitHub blocks it. When the maintainer opens a PR that needs this approval, another maintainer approves it. A repository administrator can instead merge it with the ruleset bypass, which works only inside a PR. Check first that the review job and the `Offline checks` result that depends on it are the only failures.

**Protect the policy.** Sandwright protects the workflow and policy script from task edits. The review job does not flag edits to these two files, so the reviewer checks them by hand. Keep the existing sensitive paths for live operations, semantic code, evaluation settings and the lockfile. Update the [refactor plan](architecture-refactor-plan.md#decisions-already-made) when these rules change.
