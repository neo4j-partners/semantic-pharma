# Follow-up questions on the handoff README

> [!NOTE]
> **Superseded on 2026-12-19: the agent's tool is the only scope boundary.** Ryan's ruling is recorded with [Q16 in more-questions.md](more-questions.md#q16-the-step-h-audit-refused-303-extra-rows-the-snowflake-reader-can-reach-through-public-approve-them). It supersedes [Q10](more-questions.md#q10-public-holds-snowflake-cortex_user-revoke-it-or-accept-it-as-a-known-limit), [Q12](more-questions.md#q12-the-azure-reader-would-inherit-create-rights-in-the-workspace-default-catalog-how-should-we-handle-it) and [Q13](more-questions.md#q13-the-azure-reader-can-probably-call-every-pay-per-token-model-accept-client-side-blocking-or-restrict-access-yourself). It also supersedes the parts of answers 38 and 45 below that ask for grant audits, effective-access checks or proofs that the reader can reach nothing else. No run reads or checks the reader's grants any more. The old answers stay below unchanged as a record.

> [!WARNING]
> **Current direction. Start with empty targets and the [four whole Q1 tables](../both-todo/SLICE-four-tables.md). Validate both loads against DuckDB, then run the replacement live on Azure Databricks and Snowflake.** Simplify scoring and review, keep the live agent, real warehouse calls and MLflow traces. Synthetic and legacy results do not meet the goal. [Round 3 answers](#follow-up-questions-round-3) and the [active handoff](../README.md) supersede conflicting earlier instructions.

Review of [the original README](../later/CUTOVER.md) on 2026-12-18, against the checkout on `replacement/langgraph-mlflow` at `f8a99617`.

The checks below describe the original snapshot. [Round 2](#follow-up-questions-round-2) adds L1 and updates the [cutover task directory](../later/CUTOVER.md#task-directory).

**Historical context.** Questions 1–27 concern the earlier cutover plan. Its independent reviewer, auditor account, query-history export and December 22 capture are outside the current demo. Spending and access limits still apply.

## Checked and consistent

- The CSV has 93 sub-tasks across 26 task IDs. Each task's CSV total matches the README effort column.
- The scope totals match the CSV. Offline work through R is 30 h 30 min. The pilot is 2 h 30 min. Deferred work is 18 h. The side track is 2 h 15 min. All work is 53 h 15 min.
- The 15 h 30 min critical path is B2, E1, P3, P4, E2, 6C, R. It matches the dependency columns.
- No file totals more than three hours. The T-shirt sizes match the stated minute ranges.
- The committed `uv.lock` at `f6224870` hashes to `12c0bb2b...e08b`, as stated.
- All relative links resolve. The `#next-assignments` and `#verification-after-corrections` anchors exist in `13-cutover-review.md`.

## Answers from the outgoing coordinator

Reviewed December 18, 2026. **Start A2, B2 and D1 offline with the committed lock. Both live legs remain SKIP.** The role assignments and work allocation below are recommendations for the incoming team. No new service access, spend or release authority is granted by this review.

## Questions

### Baseline and branch

1. **Which SHA is the recorded base?** The README names `f6224870` as the starting revision. `origin/integration/langgraph-mlflow` now points at `f8a99617`, which adds this backlog and edits `team/cutover-handoff.txt`. Should builders record `f8a99617` as base and treat `f6224870` as the last code revision? The completion report asks for one base SHA.

**Record the exact commit you started from.** For the reviewed checkout that is `f8a99617e345e2b1baadea15a3fd8cfdd368f8ee`. If the branch has advanced by the time you start, use the newer checked-out SHA in the single base field. Record the result SHA separately. `f6224870` is the last application-code change at handoff and the reference for prior test results. The handoff commit changed documentation, the CSV and the team prompt. Both commits have the same lock.

2. **Which branch is canonical?** The README says to start from `integration/langgraph-mlflow`. Local work happens on `replacement/langgraph-mlflow`, and the setup guide accepts either name. Do both branches stay, or should builders use only the integration branch from now on?

**Use `origin/integration/langgraph-mlflow` as the shared source and integration target.** Work on a local branch based on that revision. The existing `replacement/langgraph-mlflow` checkout can stay in use if its base matches. There is no second release line to maintain. The integration owner coordinates merges to the shared branch. Leave `main` and `next` alone.

3. **Does the PyArrow pin land before wave 1?** The working tree has an uncommitted `pyproject.toml` change. It pins `pyarrow<24` on Python 3.14 for the Snowflake import check. The resulting lock hashes to `9fa0a37f...2555`, not the committed `12c0bb2b...e08b`. The setup guide already tells users to use the updated files. Should this change be committed before A2, B2 and D1 start? If so, the README's baseline lock digest changes. If not, every builder runs on a lock that warns, and E2 compares against a stale baseline. Who owns the commit?

**Start wave 1 on the committed lock.** Its SHA-256 is `12c0bb2bb74d22754d9f981990e7cd9bab89764cea44afc7c62cf6c08b8be08b`. The local proposal hashes to `9fa0a37f1e88c0eb6b792b9a50eeb2550f37977c739a73179cef62e8e2372555`. Keep it in its own checkout. The [previous checks](../../13-cutover-review.md#verification-after-corrections) used both environments for different suites. The optional pandas/PyArrow warning alone does not establish a row-fetch failure.

Have the [D1 owner](../later/D1-session-behavior.md) compare both Arrow versions with the locked connector and report import warnings, typed row results and dependency changes. The integration owner owns any resulting `pyproject.toml` and `uv.lock` commit after review. [E2](../later/E2-integration-verification.md) verifies the actual integrated SHA and lock together. Record any new digest alongside that candidate and preserve the historical one.

4. **Is `14-setup-and-run.md` part of the baseline?** It also has uncommitted edits. Should it be committed together with the PyArrow pin?

**Only the committed [setup guide](../../14-setup-and-run.md) belongs to the baseline.** The run-folder and local MLflow clarifications can land independently after a walkthrough. The sentence promising a compatible Arrow version should land with a verified pin, or be revised if the current lock stays. Do not copy local setup instructions into wave 1 as a prerequisite.

### People and tools

5. **Who fills the three roles?** The README asks for a coordinator, an integration owner and an independent reviewer, but names nobody. The existing team uses opopo as coordinator and xol as reviewer. Do those sessions carry over, or are these new people or sessions? Is the project owner, the person who receives escalations, you?

**Use the existing role names for continuity.** My recommended assignments are incoming `opopo` for coordination, a designated integration lead for merges and packaging, and `xol` for independent review. The coordinator can also integrate if needed. The reviewer must be independent of the work under review. Ryan is the project owner for scope, budget and release escalations.

The incoming sessions have yet to confirm their assignments. Have the incoming team acknowledge them and verify [private contacts](../../team/README.md#set-up-local-contacts) before using the old launcher. Ask peers first, then bring unresolved or critical issues to the coordinator. Keep thread IDs out of Git.

6. **Where do updates go?** The README says to choose one place for updates. Is that the CSV in Git, an external tracker, or `03-delivery-plan.md`? If it is an external tracker, which one?

**Use the individual task files in Git for day-to-day tracking.** Fill the Owner cells, check off requirements and append a dated [completion report](../later/CUTOVER.md#completion-report) with the revision, status and sanitized evidence. The coordinator records acceptance or blockers there and updates [the original delivery plan](../../03-delivery-plan.md) only when an original milestone changes. Leave [the CSV](../later/cutover-assignments.csv) as an import snapshot. No external tracker is required.

7. **Are builders Codex sessions, Claude sessions or people?** The budget rule says to use the existing Codex allowance only. The model names Sol and Astra are not defined in this README. `team/README.md` defines them as `gpt-6.2-sol` and `gpt-6.3-astra`. Should the README link that definition? Which of the 26 new task IDs may use Astra? The roster marks complex tasks only for the old 30 assignments.

**Use Codex sessions on the existing allowance.** People can take assignments or review results. No additional paid agent service is authorized. Yes, link the [model definitions](../../team/roster.toml) from the README at its next update. The following is my recommended dispatch rule for this backlog. The old roster does not enforce it.

- Default to Sol (`gpt-6.2-sol`) for all 26 tasks, including research, fixtures, tests, review, documentation and operations.
- Reserve Astra (`gpt-6.3-astra`) for complex implementation decisions within [B2.1–2](../later/B2-durable-completion.md) on atomic recovery, [C2.2](../later/C2-native-evaluation.md) on single-writer evaluation, [E1.1–2](../later/E1-lifetime-spend.md) on overlapping reservations and [P4.2](../later/P4-pilot-command.md) on enforcing limits across services. Use Sol for the remaining work in those files. Eligibility alone does not require using Astra.

8. **Does `team-review` fit the new 6C?** The README says the launcher's `team-review` action starts a read-only 6C review. That action lives in `run.py`, not in `start-agent-team`. It reviews the old roster's 6C, which is a "read-only pilot readiness inventory". The new 6C assembles evidence after E2. Should builders use `team-review` for the new 6C, or is the sentence only a warning that the launcher does not know the new IDs?

**Assign [the new 6C](../later/6C-pilot-readiness.md) directly after E2.** `team-review` in [run.py](../../run.py) invokes [start-agent-team](../../start-agent-team) for the old read-only 6C inventory. That optional inventory can flag gaps and consumes Codex allowance. It cannot assemble or accept the new evidence packet, release the pilot or dispatch new backlog IDs.

### Scope and approvals

9. **Who approves the proposed tasks?** P1 to P4 and M1 to M4 have the state "Proposed". Does the coordinator accept them, or do they need your approval before a builder starts?

**The coordinator may accept P1–P4 for offline work** after checking prerequisites, overlap and existing implementations. They fit the authorized offline replacement. M1–M4 are marked **Deferred** in the [directory](../later/CUTOVER.md#task-directory). Their estimates are proposals. Implementation waits for a passing [6R](../later/6R-pilot-decision.md) and Ryan’s separate retirement approval. Planning or inventory does not authorize removal, paid work or service changes.

10. **Is a Snowflake 5.x lab allowed?** D1 compares connector 4.8.1 with 5.4.0 in a separate environment. Your earlier decision pinned `snowflake-connector-python>=4.8.1,<5`. The project rules require approval for a new dependency. Does a lab-only install of 5.4.0 need your approval, and is testing 5.x still wanted given the pin?

**Yes, keep the isolated 5.4.0 comparison in D1.** It tests whether a future upgrade would change retries, driver errors, roles and statement IDs. The [prior comparison](../../13-cutover-review.md) had four failures and changed transitive dependencies. Repeat it in a disposable environment with synthetic inputs, outside the project environment and release lock. Comparing a different version of an existing package there adds no project dependency and needs no new dependency approval. Retain `>=4.8.1,<5` for the project. Bring a proposed major upgrade to Ryan separately and follow [the dependency rule](../../../CLAUDE.md#library-first) for any new project dependency.

11. **Who gathers the real evidence that R needs?** P1, P2 and P3 are offline and synthetic. P3 says no account login is part of the task. The decision record still requires a real Gateway route, Azure deployment checks, actual Snowflake session roles and auditor visibility before R can say PROCEED. Which task collects that live evidence, and what approval covers those read-only logins? Without such a task, both legs stay SKIP by construction.

**There is a missing collection step.** I recommend that `opopo` assign a separate evidence collection activity to `dbx` and `snow` in parallel with offline work, then refresh it against E2 before [6C](../later/6C-pilot-readiness.md). It sits outside the current 60-minute packet review and the 53 h 15 min estimate. P1–P3 stay offline.

| When | Responsible role | What to provide |
| --- | --- | --- |
| Before R | `dbx` | Dated [Azure target evidence](../../09-dbx-readiness.md), effective Gateway route and capability evidence, applicable rates, guaranteed limits, governance configuration and history visibility. |
| Before R | `snow` | Account and warehouse configuration, current grants, existing proof of cross-user history visibility, session controls and [cost bounds](../../09-snow-readiness.md). |
| Before R | Budget owner and coordinator | Reconcile prior usage, identify separately priced setup and cleanup, and document any missing proof. Pass the packet to the independent reviewer. |
| During an admitted [6A](../later/6A-limited-live-pilot.md) | Operator and platform specialists | Recheck actual deployed controls and fresh session roles before inference. Abort on mismatch. Collect the attempt’s exact execution IDs, history, invocations and settlement for 6R. |

The earlier connection-verification authorization covers existing identities and read-only identity or metadata checks that are known to be free. Prefer existing exports. A read-only operation can still incur charges. Do not run unpriced logins, SQL, history queries, warehouse starts or model probes. If an indispensable pre-R check would cost money, document its maximum and ask Ryan for a separately scoped exception before running it. Anything unpriced stays skipped. [R](../later/R-independent-review.md) can approve a bounded attempt with mandatory startup checks. It cannot waive missing cost bounds or require receipts for a future attempt.

12. **Does the Snowflake account support the W pilot?** The last recorded state is a Standard Edition account without Enterprise Edition access. P3 depends on `QUERY_HISTORY_BY_USER` and role checks. Has anyone confirmed that the auditor role can see that history on this account?

**W remains unqualified. I found no recorded proof of cross-user auditor visibility.** The [December 16 deployment](../../../snowflake.md#L509-L516) used Standard Edition with secure views. The [role script](../../../infra/snowflake/snowflake_roles.sql#L76-L83) grants warehouse `USAGE` and `MONITOR` to `PHARMA_AUDITOR`. The [auditor preflight](../../../src/pharma_eval/sf/preflight.py#L198-L212) checks `CURRENT_ROLE()`. The [history fixtures](../../11-snow-qualification.md) are synthetic. None establishes what the deployed auditor can retrieve for the benchmark user.

Have `snow` produce a sanitized, independently captured `QUERY_HISTORY_BY_USER` result for a known benchmark-user execution on the intended warehouse. Match the exact query ID, session, effective role, time and status, and document coverage of the requested window. Use an existing record or the authorized collection path in question 11. Keep Snowflake W at SKIP while this is unknown. There is no basis here to require an edition upgrade.

### Budget and deadlines

13. **What is the prior spend against each $50 cap?** The decision record asks for prior spend and remaining headroom. Do the caps start from zero for this pilot, or do they include earlier spend on the same accounts? If earlier spend counts, where is the authoritative figure?

**The limits are cumulative for the replacement project.** Include earlier work attributable to this authorization, including checks, failed calls, cleanup and unresolved reservations. Exclude unrelated account usage and prior experiments outside the authorization. Charge all Gateway usage for both legs to Databricks. A new team, branch or run directory does not reset a cap.

The [pilot record](../../12-pilot-decision.md) reports zero dispatched replacement pilot SQL, Genie or model requests on either platform. I found no authoritative reconciled project balance for either account. Do not enter `$0` prior spend or `$50` available solely from that record. The budget owner must reconcile the private [project ledger](../../../src/pharma_eval/budget.py) and adjacent `.witness` with independent Databricks billing and Gateway usage, Snowflake metering and any pending charges for the same period. For each platform subtract settled project spend and outstanding exposure once from $50. Unknown exposure blocks admission.

14. **Is December 22 still a real target?** The README asks intake to flag the December 22 evidence target. That is four days away. 4C is blocked on a sanitized R3-06 recording, and the Round 3 plan notes seven-day history retention. Who makes that recording, and should the side track stay on the schedule at all?

**Keep December 22, 2026 as the capture target for the December 16 history.** It is a retention precaution in [Round 3](../../../docs/plans/snowflake-round-three.md#L56-L59). The W pilot has its own schedule. Assign `snow` to prepare the narrow P3/P8 history selection now. The original plan assigns the operator, Ryan or his designated account operator, to save the sanitized fixture. Preserve consistent IDs and session evidence privately and exclude bind values.

Use an existing export first. The deadline does not authorize a paid query or rerunning the S tool check. If the window expires without an approved capture, mark R3-06 blocked and defer [4C](../later/4C-snowflake-history.md) and [4F](../later/4F-snowflake-n-qualification.md) until a separately authorized recording is available. Keep them off the W critical path.

15. **Who grants the later sign-offs?** M1 to M4 need "separate retirement sign-off". 7R needs "release authority before switch". Are both yours?

**Ryan retains both decisions unless he explicitly delegates them.** The independent reviewer supplies evidence and `opopo` records the outcome. After a passing 6R, retirement sign-off opens M1–M4 and the subsequent phase 7 work. [7R](../later/7R-cutover.md) separately needs release authority for the exact build, batch boundary and rollback plan before switching traffic. Existing approval to push and merge to the integration branch covers neither action.

### Housekeeping

16. **Should the folder be renamed?** The folder is `next-assignements`, which is misspelled. Renaming it to `next-assignments` now is cheap. Later it breaks links in the CSV `Specification` column, in trackers and in builder prompts.

**Keep `next-assignements` for this handoff.** It is the path Ryan requested and the published links and prompt already use it. The CSV’s `Specification` values are relative filenames, so a directory rename alone would leave those values intact. Consumers that store the parent path would still need updates. If Ryan chooses the corrected spelling later, do one coordinated rename, update parent links and prompts, and verify tracker imports and links. Maintain one copy.

## Follow-up questions, round 2

Raised on 2026-12-18 after reading the answers above. The cited lines in `snowflake.md`, `snowflake_roles.sql`, `preflight.py`, `snowflake-round-three.md` and `team/roster.toml` match what the answers say.

### Deadline decisions

17. **Is there an existing export of the December 16 history?** Answer 14 says to use an existing export first and not to run a paid query. The Round 3 plan says Snowflake keeps this history for seven days, so the window closes around December 23. If no export exists, the only way to save R3-06 is a live `QUERY_HISTORY_BY_USER` query that Ryan or a designated account operator runs before then. Will Ryan run it, and is it charged to the $50 Snowflake cap or a separate exception? The Round 3 fallback is to rerun the arm S tool check. That uses credits. Answer 14 rules it out. Is it ruled out for good?

**No independent export found in the checked locations.** On this checkout, `runs-local/snowflake-tool-check/20261216T170629Z/` contains `calls.jsonl`, `window.json` and `credits.log`. The [tool check](../../../scripts/snowflake_tool_check.py#L376-L400) recorded 308 calls from 17:06:29 to 17:09:15 UTC on December 16. These files do not establish what the auditor saw. Check with the account operator for a separately saved export before requesting another read.

Ryan has not committed to running a query. Ask Ryan or his designated operator to decide by **December 22**. Under the [Round 3 retention assumption](../../../docs/plans/snowflake-round-three.md#L56-L59), the earliest records could age out around 17:06 UTC on December 23. Allow time for earlier session setup. A paid pre-review capture needs specific authorization and a defensible ceiling. Count it once against the $50 Snowflake cap unless Ryan expressly authorizes separate funding. No additional funding is recorded. The S rerun remains a possible later fallback with its own approval and cost bound. Do not rerun it automatically.

18. **Can one capture serve both R3-06 and the auditor proof?** Answer 12 needs `PHARMA_AUDITOR_SVC` to show it can read the benchmark user's history for a known execution. The December 16 tool check made 308 known calls as the benchmark user. If the auditor role captures that history, the same result could record R3-06 and prove cross-user visibility. Should `snow` prepare that single query, with its maximum cost, for Ryan to approve before December 22?

**Yes. Have `snow` prepare one bounded auditor capture for both purposes under [L1.1](../later/L1-live-evidence.md).** Start with the recorded window, allow for session setup and completion, and request benchmark-user history as `PHARMA_AUDITOR_SVC` using `PHARMA_AUDITOR`. Preserve proof of the authenticated reader separately from the history rows. Include a filtered P3 and a P8 call, their private template mappings, session setup, roles, execution IDs, times and statuses. Check completeness and truncation. The 308 tool calls are not an expected server row count.

Judge the evidence twice. [4C](../later/4C-snowflake-history.md) needs usable bound-statement examples and session coverage. Cross-user visibility needs the reader identity and a verifiable match to a known benchmark execution. The local call log lacks independent server IDs. If an exact match cannot be substantiated, record that gap even if the fixture is usable. Historical S evidence cannot certify a future W session. Include the maximum charge for setup, history, compute through suspension and cloud services, or explicitly return **unbounded, SKIP**. Preparation does not authorize submission.

### Missing owners

19. **Who is the budget owner?** Answer 13 makes the budget owner reconcile the ledger with independent billing before R. Answer 5 names no budget owner. Is it Ryan, `opopo` or the integration lead?

**`opopo` is accountable for both budgets by default.** The E1 engineer maintains the ledger implementation. The platform specialists supply authoritative usage records. Under [L1.3](../later/L1-live-evidence.md), `opopo` reconciles both accounts, records outstanding exposure and signs the balance calculation. `xol` independently checks it at R. Ryan retains authority to change the caps or scope.

20. **Where are the ledger and `.witness` file?** Answer 13 links to `budget.py`, which is the code. Reconciliation needs the private files. Which path holds the project ledger for this authorization?

**There is no verified project ledger path in this handoff.** [The initializer](../../../src/pharma_eval/budget.py#L95-L113) takes a caller-supplied path and generates a UUID. The [witness](../../../src/pharma_eval/budget.py#L41-L47) appends `.witness` to the full filename. The [pilot test](../../../tests/pharma_eval/replacement/verification/test_pilot.py#L80) uses temporary storage. I found no matching pair in the checkout or the default private run area under `~/.local/share/semantic-pharma`. Other private locations remain unverified.

Have `opopo` obtain the original handle and trusted UUID from the prior custodian. If either file is missing or the UUID is uncertain, stop and reconcile independently. Only after confirming that no ledger was ever initialized and accounting for earlier exposure should the custodian initialize one durable pair outside Git, record the path and UUID privately and share the same handle across both legs. Never create a replacement to clear uncertainty.

21. **Who is the integration lead?** Answer 5 recommends "a designated integration lead" but does not name one. Answer 5 also says the coordinator can integrate. Should `opopo` hold both roles until someone else is named? Several answers send commits to this role, such as the lock commit in answer 3 and merges in answer 2.

**Yes. `opopo` is the interim integration lead** until a named successor acknowledges the handoff. This includes base revision selection, packaging and lock review, merging builder changes and recording acceptance. Keep `xol` independent of implementation and integration. These are assignments for the incoming team, without any assumption that a previous session is still active.

### Scope gaps

22. **Should the live evidence collection get its own task file?** Answer 11 adds a collection step for `dbx` and `snow` outside the 53 h 15 min estimate. Answer 6 makes the task files the tracker. Without a file, this step has no owner cell, finish conditions or completion report. Should `opopo` write one, for example `L1-live-evidence.md`, with an estimate and a CSV row?

**Yes. Added [L1 · Collect platform and budget evidence](../later/L1-live-evidence.md)** with four assignable rows in [the CSV](../later/cutover-assignments.csv). Allow 120 minutes of work alongside the offline waves. Start the time-sensitive Snowflake preparation at intake. [6C](../later/6C-pilot-readiness.md) now consumes L1 and E2 together. An explicit, documented gap lets review continue to a SKIP decision. Live execution, approval waits and remediation are outside this estimate. The revised backlog contains 27 tasks, 97 sub-tasks and 55 h 15 min of effort.

23. **Where is the earlier connection-verification authorization recorded?** Answer 11 says it covers free read-only identity and metadata checks. `dbx` and `snow` need a link to its exact wording to know what they may run without a new exception.

**The source is Ryan’s earlier project conversation.** There is no verified shareable transcript URL in the repository. This [authorization record](#connection-authorization-record) quotes the relevant instructions so builders can cite them without copying private session IDs.

#### Connection authorization record

Ryan’s connection request was

> After this can you delegate databricks work to the agent dbx and snowflake work to the agent snow and ping them and ensure they are able to connect to databricks and snowflak

Ryan later approved the workspace-specific change

> Yes, change the workspace MCP profile to azure-rk-knight and verify it. Leave other MCP entries alone.

The spending instruction was

> Use verified published on-demand rates as ceilings where applicable. Skip anything unpriced.

Answer 11 described an interpretation of the connection request. It did not grant standing permission for all metadata calls. Reuse the [Azure verification](../../09-dbx-readiness.md#target-verified-through-metadata) and existing Snowflake evidence first. Limit any repeat to necessary, known-free connection verification with the existing identities. New grants, further profile changes, warehouse queries, history reads and model probes require their own applicable authority and cost checks. If the cost is uncertain, skip the operation.

24. **Does D1 grow to cover the Arrow comparison?** Answer 3 asks the D1 owner to compare both PyArrow versions. D1.1 only records whether the warning affects row fetching. Should D1.1 gain a checkbox for the two Arrow versions? Does the 150-minute estimate still hold?

**Keep D1 at 150 minutes.** [D1.1](../later/D1-session-behavior.md#d11-pin-the-connector-lab) now uses its existing 30 minutes to repeat the same row-fetch probe with PyArrow 26.0.1 and 23.0.1 under connector 4.8.1. Hold Python and pandas fixed and keep the 5.4.0 experiment separate. If setup or a failure requires deeper work, report the blocker and estimate a follow-up. The release lock stays unchanged.

### Working setup

25. **Do parallel builders get one worktree each?** Answer 2 says to work on a local branch per builder. `team/README.md` says the launcher uses one shared working tree and does not create branches. A2, B2 and D1 run in parallel. Should each builder get its own worktree from the integration revision, or should they share one tree and rely on file boundaries?

**Use one clean worktree per parallel builder** on separate task branches from the same recorded integration SHA. Give each its own virtual environment and private `PHARMA_RUNS_DIR` so runs cannot overwrite another builder’s selection. Keep the existing [shared-tree launcher](../../team/README.md#preview-and-prepare) out of these implementation assignments.

Run `quickstart` in a clean integration checkout first. [The branch check](../../run.py#L54-L59) accepts only the two named branches. On task branches use the [offline checks](../../14-setup-and-run.md#4-offline-checks) and `run` for rehearsal. The integration lead repeats the full checks on the combined revision.

26. **Should this checkout be cleaned before wave 1?** This checkout holds the uncommitted PyArrow proposal, the `14-setup-and-run.md` edits and untracked docs such as `docs/code-review.md` and `scripts/setup_databricks_mcp.py`. Answer 3 says to keep the proposal in its own checkout. Should those edits move to a separate branch or worktree first, so builders who start here get the committed lock?

**Leave this checkout as it is.** Create the clean worktrees from the committed integration revision. Uncommitted and untracked files stay here. Verify clean status and the [committed lock digest](../later/CUTOVER.md#baseline-to-preserve) in each new worktree. Do not stash, move, delete or commit the local proposal, setup changes or unrelated files to make room for wave 1.

27. **Who folds these answers into README.md, and when?** Several answers change the instructions: task files as tracker, the Sol and Astra rule, the collection step, `team-review` scope and owner names. Builders read the README brief, not this file. Should `opopo` update the README before dispatching A2, B2 and D1? Answer 7 links `team/roster.toml` for the model definitions. That file has only the IDs. The descriptions are in `team/README.md`. Should the README link both?

**`opopo` owns the instructions before dispatch.** I updated the [handoff README](../later/CUTOVER.md#first-shift) in this revision with the interim roles, tracker, worktree policy, [model descriptions](../../team/README.md#models-and-skills), [model IDs](../../team/roster.toml), L1 and the limits of `team-review`. The incoming coordinator still needs to confirm actual assignees and their starting SHA. No builders were launched by this review.

## Follow-up questions, round 3

**Correction to the plan at `aa6e24bc`.** The 90-minute estimate below covered an offline walkthrough and saved answers. It excluded the live implementation that is now the priority. The original questions and checks are preserved for context. Use the [SLICE setup](../both-todo/SLICE-four-tables.md) and [DEMO checklist](../both-todo/DEMO-internal-comparison.md) to assign work.

Raised on 2026-12-18 after the demo simplification in `aa6e24bc`. The following checks describe that earlier revision.

- The five DEMO rows total 90 minutes, as the README states. The CSV matches the task file.
- `run.py run` exists. It pauses, resumes and checks replay on four synthetic cases. `ui` serves MLflow on port 5050 by default.
- `team/cutover-handoff.txt` and `12-pilot-decision.md` now point at the demo and keep the spending limits.

### What the comparison compares

28. **Is a comparison of the previous system acceptable?** The replacement has never run live, so every saved Q1 answer that DEMO.2 and DEMO.3 can find comes from the previous system. The demo then has two separate parts. Part one shows the new LangGraph and MLflow workflow on synthetic data. Part two compares Databricks and Snowflake using old runs. Is that the intended message for the audience? Or should the summary say plainly that the comparison does not involve the replacement?

**No. Both comparison rows must come from the replacement running live.** The earlier suggestion to combine a synthetic walkthrough with legacy answers was off track. Demonstrate the new LangGraph agent answering public Q1 on both warehouses and inspect the two MLflow traces. Historical results can provide clearly labeled background only.

29. **Does a saved Snowflake W answer to Q1 exist?** The DEMO task already rules out the December 16 S tool log. The two Snowflake folders in `runs-local` do not mention Q1. I did not search the EC2 hosts. If no Snowflake round ran Q1 for MARKET_ACCESS with warehouse tools, DEMO.3 ends as "unavailable" and DEMO.4 has one row. Is a one-platform result acceptable for this demo, or does that outcome mean a live run must be scoped?

**A saved Snowflake answer is unnecessary.** I found no matching W answer in the local Snowflake folders. The [MVP pilot was skipped](../../../snowflake.md#L360) and the December 16 S tool check tested a different workload. Build the live Snowflake W path for the same public Q1 case. One live platform is partial progress. If the second is blocked, report the missing prerequisite and owner without claiming a completed comparison.

30. **Where should `dbx` and `snow` look?** The DEMO task asks for "authorized saved" results but names no location. Databricks results sit in git-ignored folders such as `runs-local/set-1`. Snowflake rounds ran on the EC2 hosts. Which folders count as authorized sources, and may the agents read results from the EC2 hosts?

**Start from the same four local Parquet inputs.** Create isolated demo objects on both empty targets, load the complete tables and verify counts and Q1 parity. Stop searching archives. `dbx` should use the configured Azure workspace and Gateway. `snow` should verify the Snowflake data mapping and MARKET_ACCESS session. Neither needs to search EC2 hosts or retrieve old transcripts. The five local Q1 candidates under `runs-local/set-1/results/` came from the previous system. This assignment grants no new remote access.

31. **Are models and settings close enough to compare?** DEMO.4 says to omit the ranking when models, snapshots or timing boundaries differ. Earlier Databricks and Snowflake rounds used different harnesses and possibly different models. If no pair matches, the table only lists results side by side. Is that the expected outcome, or should DEMO.2 and DEMO.3 prefer runs that used the same model even when they are older?

**Match the new runs before sending either request.** First compare actual Q1 reference results from both warehouses to DuckDB. Reserve the informal ±1 percentage point tolerance for agent answers only. Use the same tested replacement revision, lock, public question, snapshot, role, W tools, answering and extraction model revisions, settings, time boundaries and spending definitions. Record platform-specific SQL and mapping differences. If a key condition differs, show the observations with the mismatch clearly marked. Leave the matched comparison incomplete and avoid a ranking. Do not spend another attempt to improve the result.

### Scoring and setup

32. **How is "facts matched out of eight" counted?** DEMO.4 asks for a count against `Q1.yaml` tolerances, and the formal replay path needs verified history. Should `opopo` count by hand, or is there an existing offline command that scores one saved answer under value-v2 without history? A hand count is fine for an informal demo but should say so in the notes column.

**A manual check is sufficient.** After each answer is saved, use [Q1.yaml](../../../eval/b1_schemas/Q1.yaml). Give one point for each of six correctly labeled channel shares within ±1 percentage point of the key, inclusive. Normalize percentages to fractions before applying the 0.01 tolerance. Give one point each for Commercial trending up and Medicare Part D trending down. Missing, wrong or ambiguous facts earn no point. Withhold the count for a missing or unreadable answer or known access violation.

Label the result “manual Q1 check, x/8” and note discrepancies. This is an informal measure. The [formal replay path](../../../src/pharma_eval/evaluation/replay.py) requires verified history. Keep that behavior unchanged and leave unverified policy status unknown. No extra model call is needed for the hand count.

33. **Which checkout runs the demo?** This checkout has the uncommitted PyArrow pin, so `uv run --locked` here uses lock `9fa0a37f...` rather than the committed `12c0bb2b...`. Answer 26 sends builders to a clean worktree. Should `opopo` run DEMO.1 in a clean worktree from `origin/integration/langgraph-mlflow` and record that lock, or is this checkout fine for a demo?

**Use one clean integration build for both live runs.** Start from `origin/integration/langgraph-mlflow`, integrate the live implementation and record the actual tested SHA and committed lock digest. Keep the local PyArrow proposal and other uncommitted changes separate. This working tree is fine for a preliminary synthetic smoke check. A dependency change is unnecessary solely to silence the warning.

### Effects of dropping work

34. **Do you accept losing the December 16 history?** The demo drops the December 22 capture. Snowflake keeps that history for about seven days, so it expires around December 23. After that, the deferred 4C and 4F tasks need a fresh recording, and the Round 3 fallback reruns the S tool check, which uses Snowflake credits. Is that cost acceptable for a future cutover, or should the capture be done anyway before it expires, if its cost is known and small?

**Let the December 16 history expire for this demo.** No December 22 capture, paid history read or S rerun is needed. Preserve any existing material under its current handling rules. If a later cutover needs a fresh fixture, scope and price it then. No future spend is approved by this decision.

35. **Should the cutover files move out of the active folder?** The folder now holds the DEMO task next to 27 deferred task files, including L1, which still says to start Snowflake preparation at intake. Agents who list the folder may pick up the wrong task. Should the cutover files move into a subfolder such as `cutover/`? If so, CUTOVER.md, `cutover-assignments.csv` and the links in FUP-QUESTIONS.md need the same move.

**Keep the current paths for now.** Use the [four-table setup](../both-todo/SLICE-four-tables.md), [live checklist](../both-todo/DEMO-internal-comparison.md) and [active CSV](../both-todo/assignments.csv) for dispatch. [CUTOVER.md](../later/CUTOVER.md), its CSV and the 27 release tasks are deferred, including L1 and R. Their start instructions do not apply. A folder move can wait until after the live comparison.

## Follow-up questions, round 4

Raised on 2026-12-18 after the four-table plan in `eed278d5`. These checks hold for the new [README](../README.md), [SLICE task](../both-todo/SLICE-four-tables.md), [DEMO task](../both-todo/DEMO-internal-comparison.md) and [CSV](../both-todo/assignments.csv).

- The four Parquet files exist under `data/databricks/` with the stated byte sizes. DuckDB counts 259,059, 12, 12 and 6 rows.
- The Q1 reference query at `questions.py` lines 98 to 141 joins exactly these four tables.
- SLICE totals 3 h 45 min and DEMO totals 8 h 45 min, so the 12 h 30 min estimate matches. The CSV matches both task files.
- The cited loaders, `warehouse_names.py`, `content_hash.py`, `snowflake_setup.py` and the governance script all exist.

### Call limits versus the agent loop

36. **Can the agent answer within two answering requests?** Each tool round needs its own model request. With a limit of two, the first request must already contain the final SQL, and the second turns the result into the answer. The agent then has no room to call `list_tables` or `describe_table` first. Should the prompt carry the four-table schema, or should the answering limit rise to cover one discovery round? The limit of two came from the earlier pilot design.

**Keep two answering requests. Put the four-table schema in the first request.** Use the frozen SLICE.1 catalog to give both agents equivalent permitted table names, columns, types, documented relationships, SQL dialect and the same as-of date. Include the same neutral metric definitions and time conventions on both sides. Exclude sample rows, reference SQL, expected values and hints taken from the answer key. Record the prompt revision and include all metadata in the input-token bound.

Request one asks the model for one read-only `run_sql` tool call. Request two turns that result into a free-form answer. Use [the existing graph limits](../../../src/pharma_eval/graph.py#L84-L139) with `thread_limit=2` and `single_tool=True`. For this demo expose only the execution tool to the answering model, or enforce the same restriction before tool dispatch. Preserve the ordinary W tools for other runs. Label the comparison “W with schema supplied” so nobody treats it as a test of discovery. Two requests are feasible under that design, with no guarantee that the first query will be correct.

37. **Is one SQL submission still the right limit?** A syntax or column error in the first query ends the attempt without an answer. Answer 31 says not to spend another attempt. Do you accept that one typo can leave a platform without a result? `describe_table` can also fetch sample rows. Should sample rows be off for this run, so discovery never issues SQL?

**Keep one physical task SQL submission per platform and disable samples.** Set `sample_rows=0` in demo composition. [The tool factory](../../../src/pharma_eval/tools/warehouse.py#L250-L333) defaults to three and [the current caller](../../../src/pharma_eval/arms.py#L139-L145) inherits that default. Do not rely on a prompt instruction alone. Reject discovery, multiple calls and follow-up tools before they can send SQL. Test both dialects with fakes and separately budget the fixed SLICE.4 reference checks.

A rejected, invalid or timed-out query can leave the comparison incomplete. Save the failure and any charge, diagnose it offline and do not automatically retry, repair, switch warehouses or start another attempt. Ask Ryan only if another paid attempt or a changed cap is necessary.

### Targets and models

38. **Must the targets be new even if matching data already exists?** The README says to start from empty targets. The Azure workspace already holds the `pharma_demo` catalog from B1 and B2, and Snowflake `PHARMA_BENCH` was loaded on December 16. Reusing objects whose hashes match would save loading time and cost. Does "empty targets" mean "assume nothing exists", or "always create new isolated objects"?

**Plan for an empty environment and reuse verified inputs where possible.** The handoff must be executable from scratch. It does not require reloading a matching deployment. Treat `pharma_demo` and `PHARMA_BENCH` as candidates until the target identity, permitted use, snapshot, schemas, four table hashes, counts, applicable controls and SLICE.4 results are verified. A prior deployment note alone is insufficient.

Require four-table isolation in both discovery and execution. A prompt filter alone is insufficient. Use the [approved dedicated readers and minimal grants in answer 45](#reader-identity). Keep all existing grants and shared data intact. Report reuse versus fresh loading separately from answer latency.

39. **Which Databricks SQL warehouse should dbx use?** An earlier rule says never to touch warehouse `1ad956697a680c71`. The B2 benchmark used warehouse `581c0f2b3ff0030c`. Should SLICE.2 and DEMO.2 use the B2 warehouse, create a new one, or use another?

**Prefer the configured Azure benchmark warehouse if verified.** The earlier [benchmark script](../../../scripts/live/ic_goal_members.py#L41) pins `581c0f2b3ff0030c`. Treat that ID as a candidate for SLICE.2 and DEMO.2. Check the `azure-rk-knight` workspace, resolved HTTP path and configured warehouse ID, project ownership, permitted use, capacity and cost limits before activation. Use the same verified target for setup checks and the run. Do not hard-code a historical ID into the generic agent.

Keep `1ad956697a680c71` completely off limits under the [existing restriction](../../../docs/plans/b3-plan.md#L137). If the candidate is absent, mismatched, shared without permission or unbounded, pause that platform and give Ryan the proposed alternative and maximum cost. No automatic creation or fallback.

40. **Which models answer and extract?** The plan pins "answering and extraction model revisions" but names none. `gateway.py` has special handling for `claude-opus-5-5`. Which model IDs and Gateway endpoints should DEMO.2 configure? The choice drives the cost bound under the $50 Databricks cap, which carries the model calls for both platforms.

**Use one answering model for both legs and manual scoring for this demo.** The first candidate is [the configured endpoint](../../../eval/config/harness.yaml#L1-L11) `system.ai.claude-opus-5-5` (logical model `claude-opus-5-5`). Use the existing [native Gateway binding](../../../src/pharma_eval/gateway.py#L151-L194) with base URL `https://<verified-azure-workspace-host>/ai-gateway/mlflow/v1` on both legs. Record the actual served revision and matching token and time limits. Leave `reasoning_effort` unset and native structured answering off for this candidate. Verify the exact tool request, settings, route and price bound before sending. Live support for these settings remains unverified.

**Leave the extractor off for this comparison.** Use the manual eight-fact check in answer 32. Zero extraction calls fits the ceiling of one. Record manual scoring explicitly. The [existing formal pilot manifest](../../../src/pharma_eval/rehearsal.py#L73-L112) requires an extractor, so give the informal demo its own explicit scoring setting instead of inventing a revision or weakening formal replay. Keep the native blind extractor for future automated scoring. Never silently substitute another route on one platform.

### Money and approvals

41. **How does opopo establish prior spend now?** Answer 20 says no verified ledger path exists, and L1 is deferred. DEMO.4 still needs prior spend and remaining headroom. May opopo use this month's Azure cost records and Snowflake metering as prior spend, and start a new ledger from there?

**Use monthly records as inputs to reconciliation. Do not reset the budget.** `opopo` should identify the authorization window, attribute only this project's activity across all affected billing periods, include all Gateway usage on Databricks, and account for reporting lag, failures and pending charges. Compare Azure cost and Gateway records and Snowflake metering with the private project records. Avoid counting the same charge twice. The remaining amount per platform is $50 less settled project cost and open exposure.

Recover the trusted ledger UUID, database and witness if they ever existed. If records establish that no ledger was initialized, establish one durable pair once, with a verified opening balance for each platform. [The initializer](../../../src/pharma_eval/budget.py#L95-L113) creates an empty ledger. Account for any earlier settled spend before permitting new dispatch. Never treat missing files as zero spend or initialize over uncertain state. [The current reservation logic](../../../src/pharma_eval/budget.py#L127-L156) stops on an unsettled charge, so prove the planned compute window and Gateway calls can fit safely before starting. Unknown exposure keeps paid work on hold.

42. **Who lifts the paid hold?** `12-pilot-decision.md` says opopo checks the limits before provisioning, loading or inference, without a formal review. The CSV gates SLICE.2, SLICE.3 and DEMO.4 on "authorized setup and bounded costs". Does opopo start each paid step once its checks pass? Or does each step need your explicit go: the two warehouse setups and the two live runs?

**opopo can release each already-authorized, bounded step without asking Ryan four times.** Before each setup or run, record scope, deployment rights, target, maximum additional cost, remaining headroom and the reservation. For live inference also require parity on both warehouses, verified roles and a tested path that enforces the call limits. Run Azure first and then eligible Snowflake. Recheck shared Gateway headroom before the second leg.

The public pilot approval does not confer additional administrative rights. Ryan separately approved [the two demo readers and limited grants](#reader-identity). Escalate a new resource outside approved scope, other shared-object changes, additional paid attempts, unpriced work or a requested increase in a cap. Skip any unpriced operation under the current instructions. This answer records who decides and does not clear the current hold.

### After the runs

43. **Which MLflow holds the comparison?** The README says to compare the results in MLflow. Is that the local MLflow on port 5050 from `run.py ui`, or a Databricks-managed experiment? A managed experiment adds a small Databricks cost and makes the traces visible to others in the workspace.

**Use private local open-source MLflow.** Keep both live traces in the same local tracking store under a dedicated comparison experiment, with a common comparison ID and distinct platform and attempt IDs. Mark the scoring method as manual. Store the two result rows together and keep raw tool content private. No managed experiment or extra paid service is required.

Port 5050 serves the UI. [The current UI command](../../run.py#L143-L173) opens the selected run's `section/tracking.db` and checks for section state. Ensure the live command documents how to open its actual store. Do not assume the most recent synthetic run points to the live comparison or fabricate section state to satisfy the UI.

44. **What happens to the demo objects afterwards?** SLICE.4 says to keep both datasets for the matched attempts. After DEMO.5, should dbx and snow drop the isolated objects, or keep them for the next question? Storage for 615 KB is cheap, but compute left running is not.

**Close sessions promptly and avoid idle compute.** Before provisioning, record which objects this run owns, the authorized cleanup actions, the retention end and the maximum storage and shutdown cost. Remove disposable staging after verification when authorized. Stop or suspend only project-owned compute that this run is allowed to control and that no other work needs. Do not leave compute running between stages just to retain the data.

Preserve existing or shared data unchanged. Keep new isolated tables through the comparison and reuse them for the next question only within a documented, priced retention period. Otherwise use the agreed cleanup procedure for those exact demo objects. Without deletion authority, flag the retained objects and cost to Ryan and leave them intact. Keep local manifests and comparison results for reproducibility.

## Follow-up questions, round 5

### Reader identity

45. **May SLICE.2 and SLICE.3 create a new four-table reader identity on each platform?** No existing reader identity can meet answer 38's four-table isolation rule. On Azure, [the grants](../../../infra/databricks/sql/grants_pharma.sql) give `pharma-sp-market-access` SELECT on the whole data catalog and the semantic catalog. On Snowflake, `MARKET_ACCESS` holds `PHARMA_DATA_READER`, which reads seven `PHARMA_BENCH` schemas. A new isolated catalog or database does not change what these principals can read. Answer 38 rules out client-side filtering alone and rules out regranting shared assets. The remaining option is a new reader with SELECT on only the four tables: an Azure service principal or group, and a Snowflake role such as `PHARMA_Q1_MARKET_ACCESS` granted to the run user. Answer 42 says a new resource outside approved scope must be escalated. buq has planned SLICE.2 and SLICE.3 for this option. The client-side table scope stays as a second layer. Do you approve creating these two identities, scoped to the four demo tables, with cleanup under answer 44? If not, which platform should pause?

    Reusing `pharma_demo` or `PHARMA_BENCH` with the new reader also changes a shared asset. The new reader needs `USE CATALOG` and `USE SCHEMA` on Azure, and `USAGE` on the Snowflake database and schemas, alongside SELECT on the four tables. Answer 38 forbids regranting shared assets, so the plan treats reuse as blocked unless you approve these grants. Without that approval, both platforms use a new isolated target and load the four tables fresh. Do you approve those grants on the existing objects, or should both platforms load fresh?

**Yes. Ryan approved both demo readers and minimal read grants on verified existing tables and their parents on 2026-12-18.** Prefer reuse. No fresh load is required for a matching target. This is the specific exception to answers 38 and 42. Neither platform is waiting for further approval for these grants.

First use authorized setup access to verify the workspace or account, the four exact [SLICE.1 tables](../both-todo/SLICE-four-tables.md#slice1-freeze-the-four-source-files), snapshot, schemas, counts, hashes and applicable controls in `pharma_demo` or `PHARMA_BENCH`. Record the exact grants to add. Where the tables are missing or mismatched, leave shared data untouched and use the fresh-load path only in an authorized isolated namespace. After binding the readers, run SLICE.4 as those readers before inference.

- **dbx** uses a dedicated Azure service principal. Grant only the required compute access, `USE CATALOG`, `USE SCHEMA` on the four parents and table-level `SELECT`. A narrow group cannot remove a principal’s existing broad grants.
- **snow** assigns the run user a dedicated primary role such as `PHARMA_Q1_MARKET_ACCESS`. Allow only the necessary warehouse, database and schema `USAGE` and four table-level `SELECT` grants. Exclude `PHARMA_DATA_READER`. Verify the primary role and no active secondary roles on each connection or reconnect. Reject role changes from agent SQL.
- **DEMO.2–3** keep the logical persona `MARKET_ACCESS`. Bind it to the approved physical reader only for Q1 W. [Composition currently requires identical Snowflake role names](../../../src/pharma_eval/arms.py#L112-L124). Test the explicit demo mapping, reject a different reader and preserve the default check for all other runs. [Session validation](../../../src/pharma_eval/sf/preflight.py#L183-L195) already checks the configured physical role.

Check effective access including inherited and public grants. Verify the four reads. Use permission checks and offline tests to verify denial of unrelated reads and writes. Keep the application allowlist. If isolation fails, pause that platform and continue independent work.

Keep all existing readers, grants, policies and data unchanged. No broad, future-table, write or ownership grants. At the agreed cleanup point, revoke only the grants and role assignment added for this demo and retire only the dedicated demo readers. Record the changes privately. This access decision leaves the cost and release checks in answers 41–44 in force.
