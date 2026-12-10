# Lessons from running sandwright on this repo

These come from B2 and B3. Each lesson is one line, then why and how. [runbooks/sandwright.md](runbooks/sandwright.md) has the steps.

## Briefing agents

- **Settle every choice in the task file.** Each open question costs a resume or a stop. Name the files, the functions, the exact wording and what an empty input returns, then run `preflight` and answer what it finds.
- **Fix shared interfaces in the task files.** A task that waits on another task's interface holds up the round. Write the signature into every task that uses it, so the tasks run side by side.
- **Name the tests to run by node id.** The full suite takes 4 to 6 minutes in a 2-CPU box, and agents that rerun it burn turns. The task's "How to test" names node ids, and CI runs the full suite.
- **List known box failures as out of scope.** Some tests failed only in boxes until an image fix, and agents spent turns chasing them. Name such tests in the task, then drop the line once the image is fixed.
- **Make fixture credentials look fake.** The credential scan flags values that look real. Use values such as `fake-token-0000` in fixtures.
- **Pass full 40-character commit SHAs.** A short SHA can match more than one commit, and checks that compare SHAs fail on it. Write the full SHA in every brief, ruling and log line.
- **Read a PR's open questions before any merge.** Agents leave them in the PR body, and some change what the merge means. The reviewer quotes them in the merge ask.

## Review roles

- **One reviewer reads every PR, and a builder never reviews its own.** In B3 the reviewer found issues the builders missed. Name the reviewer for each lane in the plan.
- **A peer agent's relay is never the user's approval.** Agent messages carry no consent. Only the user's own typed words count, so record them word for word.
- **Builders apply review fixes without asking.** A fix the reviewer asked for is inside the approved plan. New dependencies, live calls and deploys still need the user.

## Approvals and caps

- **Keep one approvals file with the user's exact words and the time.** Rulings spread across sessions are hard to check. Every session reads that one file and adds to it.
- **Every live attempt needs its own go.** A failed attempt changes what the next one risks. The driver stops after each attempt, writes the result and waits for a new typed go.
- **Give every live phase a dollar cap and a ledger.** The cap is `cap_usd` in the phase's plan under `eval/plans/`. A ledger in `runs-local/` sums the spend, and the script refuses a run that would pass the cap.
- **Log and go on unless validity or money is at stake.** The user ruled in B2 that speed beats strictness. Stop only for a result that would be wrong or a spend over its cap.
- **Add permission allow rules once, before the start.** A prompt in the middle of an unattended session waits forever. Review the rules with the user before the round begins.

## CI and GitHub

- **Every change reaches `main` and `next` through a PR.** The rulesets require a PR, one approval and the Offline checks job on `main`. `next` takes only PRs, so even the user's own guard patch went in as a PR with its commit unchanged.
- **Poll GitHub at most once every 60 seconds.** All sessions share one 5,000-an-hour API quota. Sleep 60 seconds in every loop that waits on CI.
- **Leave remote branch deletes to the user.** Agents' deletes are refused, and a ruleset blocks deleting `next`. List the branches to delete in the hand-over.
- **Wait for green CI on `next` before the fast-forward.** A merge once landed before CI finished. The driver checks the tip's checks, then runs `git merge --ff-only`.
- **Name driver branches so they start no extra workflow.** Branches named `op/b3-*` started the old B3 workflow. B3's driver used `driver/*` instead.
- **Retry a merge once after a GitHub GraphQL error.** One merge failed on its first try and passed on the second. A second failure goes to a person.
- **Run one test, not the whole CI, for a one-test fix.** A full CI run is slow and uses the shared quota. Run the node id locally, and give docs-only branches the light checks.
- **Tests create every folder they read.** A PR passed locally and failed in CI, because CI had no `runs-local/` folder. Tests use `tmp_path` and make their own folders.

## Tests in a 2-CPU box

- **Set `[agent] silence_min = 20`.** The full suite prints nothing for several minutes in a 2-CPU box. B3 doubled the default of 10, so a quiet test run is not taken for a stall.
- **Change limits only in a committed `orchestrator.toml`.** A local size override made the checkout dirty, and the live manifest refused it. Commit the change through a PR, or move the edit aside before a live step.
- **Rebuild the image after `uv.lock` changes.** A stale image makes every run download packages, and EC2 refuses a stale snapshot. Run `build-image` for each worker after such a merge.
- **Start at most one local container at a time.** The local Docker VM crashed from memory once. Check `docker ps` first.

## Sensitive paths

- **A merge that touches a sensitive path needs a person.** `orchestrator merge` refuses it without a person's GitHub approval at the head commit. Plan these merges for when the user is present, or approve ahead with `supervise --pr --approve TASK`.
- **An agent merges a sensitive PR only under an explicit user ruling.** In B3 the user ruled per PR. The driver then merged with `gh pr merge --merge --match-head-commit`, so a later push could not slip in.
- **`allowed_paths` is checked on the final diff.** `widen` can't add a sensitive path. Put every needed path in the task file before the run.

## No-stall rules

- **Every command ends with `< /dev/null`.** A command that waits for input never exits, and no notice ever comes. A stray prompt then gets end of input and exits.
- **Wrap every run over a minute in `timeout`.** Exit code 124 means it timed out, and the session reports it.
- **Scripts start with `set -euo pipefail`, and nothing prompts.** Use `GIT_EDITOR=true`, `git --no-pager`, `PAGER=cat` and `-y` flags.
- **Watch the run folders, not the command's output.** A command's output stays quiet until its runs end. A log or `events.jsonl` with no new line for 10 minutes gets a `ps -o pid,etime,stat,command` check and a stop.
- **Copy these rules into every subagent brief.** A subagent knows only its brief.

## The four R5 attempts

- **Make one check pass report every failure.** Attempt 1 found seven failures before any paid call, so it cost nothing. A readiness check lists every missing item at once instead of stopping at the first.
- **Convert driver values to plain Python at the boundary.** Numpy arrays in result rows made the coverage check give the wrong label. A `plain_value` helper now converts each value before any compare.
- **Return what is stored, not a rebuilt view of it.** N's tool rebuilt its artifact list from graph nodes and dropped entries no node backs, so the P1 lengths differed. It now returns the stored list in stored order, as D does.
- **Silence driver loggers that name hosts.** The Neo4j driver's log records named the database host. R5 sets that logger to CRITICAL, so no host reaches the output.
- **Read back what a server stores, and pin that.** In attempt 2, Genie had added eight join specs on its own side, so the read-back hash failed. The reviewer ruled to re-pin the stored form.
- **Check tool coverage directly, not through an agent.** In attempt 3 the agent never called three tools. `scripts/live/r5_coverage.py` now calls each tool itself.
- **Count a correct refusal as a pass to review.** Attempt 4 passed with two REVIEW lines. Both were bad agent inputs that the tools refused, as they should. R5 spent $3.97 of its $15 cap.
