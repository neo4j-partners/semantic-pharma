# Development practices for semantic-pharma

Adapted from the portable Codex starter. Apply repository and user instructions. The [delivery plan](../03-delivery-plan.md) is the single progress tracker. The [assignment record](WORK-PLAN.md) describes the evidence each author returns.

## Coordinate with opopo

**opopo is the team coordinator and integration lead.** Only opopo assigns files, resolves critical decisions, updates the tracker and releases the next wave. The interactive integration helper reports to opopo. A peer discussion never changes ownership or authorizes a new action.

- The launcher handles routine notices for batch workers. Existing specialist threads and the interactive helper acknowledge assignments directly to opopo with the task, scope and thread ID.
- Use the Codex thread messaging tool when available with a verified contact from the prompt, local contacts or a current wave's thread file. Do not guess names, message yourself, request new sessions or bypass a sandbox restriction.
- Ask the affected peer first about routine questions. Coordinate Databricks with dbx and Snowflake with snow. Discuss cross-platform details directly and include the agreed solution in the handoff. Preserve independent review judgments. Avoid copying opopo on routine discussion.
- Bring critical or unresolved blockers to opopo with the task, impact, peers consulted, options and recommendation. If access, spend, data loss, confidentiality or benchmark validity is at risk, pause the affected action and notify opopo immediately. Keep unrelated safe work moving. If messaging is unavailable or fails, record the issue and intended recipient in the handoff. Mark blocked work `BLOCKED` so the launcher alerts opopo. Never infer approval from silence.
- Finish with the files, tests, results, safe evidence references, remaining blockers and review readiness. Batch workers return the full handoff in their final report. The launcher queues its status for opopo. Existing specialist threads and the interactive helper send their own final handoffs. Keep credentials, private transcripts and raw data out of all messages.

## Release one group at a time

1. opopo identifies the project root, accepted baseline, local and untracked changes, open owners and the exact wave. Resolve overlap before writing. Use an isolated integration checkout for the phase. Keep frozen benchmark checkouts untouched.
2. opopo owns shared dependencies, lockfile, console scripts, import contracts, shared test fixtures unless expressly assigned, and tracker edits. Establish prerequisites before parallel writers start. Authors use exclusive modules and test files. Changes outside an assignment go to opopo. Preserve other edits.
3. Set a positive example, a counterexample and the expected result before coding. Split work over three hours. Keep one owner per task and a different reviewer. Document waits separately.
4. Use the library first. Use the repository's web-research workflow before looking up vendor behavior when research is permitted. Reuse official clients and existing domain logic. Verify the installed version supports the operation. Keep SDK-specific transport out of the graph. Respect CLAUDE.md for dependency approval, typed boundaries, tests and noninteractive commands.
5. Use framework types directly, strict Pydantic at external boundaries and plain internal types. Avoid wrappers, duplicated config parsers, new dispatch tables, custom model clients and generic new retry loops. Fail explicitly on unreadable evidence. Keep auth and token metering in the Databricks gateway for managed runs.

## Check each result once

- While you build, check only the files you changed. Run `timeout 1200 uv run python scripts/dev/changed_checks.py < /dev/null`. Use a node id only to rerun a single test. If the work under check is already committed, add `--base <commit before the work>`. By default the script compares against `HEAD`, so it checks nothing once the work is committed. See [LIGHT-DEV.md](LIGHT-DEV.md) "The rule".
- Never run plain `uv run pytest`, `uv run mypy` or `scripts/dev/preflight.py` on your own. The full suite runs in CI, or once before a live step when arq or the user asks for it.
- If only docs or CSV files changed, run no code checks.
- Only one agent runs checks at a time. `changed_checks.py` waits for a lock that the main checkout and its worktrees share. Do not work around the lock.
- Do not start Docker tests locally.
- Use fakes in tests. Never read credentials or sealed content to build examples. Keep SQL evidence out of public logs and keys out of agent state. Preserve failed attempts.
- Integrated checks on the candidate run only in CI, or once before a live step when arq or the user asks. Record commit plus uncommitted inputs, lock and fixture versions, exact selection and pass, fail and skip counts. Reuse results only if all relevant inputs still match. A blocked check stays blocked.
- The final offline gate runs only in CI, or once before a live step when arq or the user asks. It uses the repository's pytest, Ruff lint, Ruff format check, mypy and lint-imports commands. Use the documented timeouts and closed input. A changed candidate invalidates affected results.
- Agree on experiment cases, exclusions, layer and dataset identities, stop conditions and budget before comparing outputs. The reviewer reconstructs the expected result from evidence before reading author conclusions. A clean tool result alone cannot establish governance compliance.

## Hand off

Authors return the task ID, files, checks and risks to opopo. The reviewer supplies a verdict on the exact integrated candidate. opopo records 50% for work ready for review and 100% only for accepted work. Review completion never authorizes a release, deployment, spending or data change. Keep external actions, dependency additions, commits, pushes and infrastructure changes outside a normal launch.
