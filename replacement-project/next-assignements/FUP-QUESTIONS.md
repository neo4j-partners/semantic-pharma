# Follow-up questions on the handoff README

Review of [README.md](README.md) on 2026-12-18, against the checkout on `replacement/langgraph-mlflow` at `f8a99617`.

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

**Start wave 1 on the committed lock.** Its SHA-256 is `12c0bb2bb74d22754d9f981990e7cd9bab89764cea44afc7c62cf6c08b8be08b`. The local proposal hashes to `9fa0a37f1e88c0eb6b792b9a50eeb2550f37977c739a73179cef62e8e2372555`. Keep it in its own checkout. The [previous checks](../13-cutover-review.md#verification-after-corrections) used both environments for different suites. The optional pandas/PyArrow warning alone does not establish a row-fetch failure.

Have the [D1 owner](D1-session-behavior.md) compare both Arrow versions with the locked connector and report import warnings, typed row results and dependency changes. The integration owner owns any resulting `pyproject.toml` and `uv.lock` commit after review. [E2](E2-integration-verification.md) verifies the actual integrated SHA and lock together. Record any new digest alongside that candidate and preserve the historical one.

4. **Is `14-setup-and-run.md` part of the baseline?** It also has uncommitted edits. Should it be committed together with the PyArrow pin?

**Only the committed [setup guide](../14-setup-and-run.md) belongs to the baseline.** The run-folder and local MLflow clarifications can land independently after a walkthrough. The sentence promising a compatible Arrow version should land with a verified pin, or be revised if the current lock stays. Do not copy local setup instructions into wave 1 as a prerequisite.

### People and tools

5. **Who fills the three roles?** The README asks for a coordinator, an integration owner and an independent reviewer, but names nobody. The existing team uses opopo as coordinator and xol as reviewer. Do those sessions carry over, or are these new people or sessions? Is the project owner, the person who receives escalations, you?

**Use the existing role names for continuity.** My recommended assignments are incoming `opopo` for coordination, a designated integration lead for merges and packaging, and `xol` for independent review. The coordinator can also integrate if needed. The reviewer must be independent of the work under review. Ryan is the project owner for scope, budget and release escalations.

The incoming sessions have yet to confirm their assignments. Have the incoming team acknowledge them and verify [private contacts](../team/README.md#set-up-local-contacts) before using the old launcher. Ask peers first, then bring unresolved or critical issues to the coordinator. Keep thread IDs out of Git.

6. **Where do updates go?** The README says to choose one place for updates. Is that the CSV in Git, an external tracker, or `03-delivery-plan.md`? If it is an external tracker, which one?

**Use the individual task files in Git for day-to-day tracking.** Fill the Owner cells, check off requirements and append a dated [completion report](README.md#completion-report) with the revision, status and sanitized evidence. The coordinator records acceptance or blockers there and updates [the original delivery plan](../03-delivery-plan.md) only when an original milestone changes. Leave [the CSV](assignments.csv) as an import snapshot. No external tracker is required.

7. **Are builders Codex sessions, Claude sessions or people?** The budget rule says to use the existing Codex allowance only. The model names Sol and Astra are not defined in this README. `team/README.md` defines them as `gpt-6.2-sol` and `gpt-6.3-astra`. Should the README link that definition? Which of the 26 new task IDs may use Astra? The roster marks complex tasks only for the old 30 assignments.

**Use Codex sessions on the existing allowance.** People can take assignments or review results. No additional paid agent service is authorized. Yes, link the [model definitions](../team/roster.toml) from the README at its next update. The following is my recommended dispatch rule for this backlog. The old roster does not enforce it.

- Default to Sol (`gpt-6.2-sol`) for all 26 tasks, including research, fixtures, tests, review, documentation and operations.
- Reserve Astra (`gpt-6.3-astra`) for complex implementation decisions within [B2.1–2](B2-durable-completion.md) on atomic recovery, [C2.2](C2-native-evaluation.md) on single-writer evaluation, [E1.1–2](E1-lifetime-spend.md) on overlapping reservations and [P4.2](P4-pilot-command.md) on enforcing limits across services. Use Sol for the remaining work in those files. Eligibility alone does not require using Astra.

8. **Does `team-review` fit the new 6C?** The README says the launcher's `team-review` action starts a read-only 6C review. That action lives in `run.py`, not in `start-agent-team`. It reviews the old roster's 6C, which is a "read-only pilot readiness inventory". The new 6C assembles evidence after E2. Should builders use `team-review` for the new 6C, or is the sentence only a warning that the launcher does not know the new IDs?

**Assign [the new 6C](6C-pilot-readiness.md) directly after E2.** `team-review` in [run.py](../run.py) invokes [start-agent-team](../start-agent-team) for the old read-only 6C inventory. That optional inventory can flag gaps and consumes Codex allowance. It cannot assemble or accept the new evidence packet, release the pilot or dispatch new backlog IDs.

### Scope and approvals

9. **Who approves the proposed tasks?** P1 to P4 and M1 to M4 have the state "Proposed". Does the coordinator accept them, or do they need your approval before a builder starts?

**The coordinator may accept P1–P4 for offline work** after checking prerequisites, overlap and existing implementations. They fit the authorized offline replacement. M1–M4 are marked **Deferred** in the [directory](README.md#task-directory). Their estimates are proposals. Implementation waits for a passing [6R](6R-pilot-decision.md) and Ryan’s separate retirement approval. Planning or inventory does not authorize removal, paid work or service changes.

10. **Is a Snowflake 5.x lab allowed?** D1 compares connector 4.8.1 with 5.4.0 in a separate environment. Your earlier decision pinned `snowflake-connector-python>=4.8.1,<5`. The project rules require approval for a new dependency. Does a lab-only install of 5.4.0 need your approval, and is testing 5.x still wanted given the pin?

**Yes, keep the isolated 5.4.0 comparison in D1.** It tests whether a future upgrade would change retries, driver errors, roles and statement IDs. The [prior comparison](../13-cutover-review.md) had four failures and changed transitive dependencies. Repeat it in a disposable environment with synthetic inputs, outside the project environment and release lock. Comparing a different version of an existing package there adds no project dependency and needs no new dependency approval. Retain `>=4.8.1,<5` for the project. Bring a proposed major upgrade to Ryan separately and follow [the dependency rule](../../CLAUDE.md#library-first) for any new project dependency.

11. **Who gathers the real evidence that R needs?** P1, P2 and P3 are offline and synthetic. P3 says no account login is part of the task. The decision record still requires a real Gateway route, Azure deployment checks, actual Snowflake session roles and auditor visibility before R can say PROCEED. Which task collects that live evidence, and what approval covers those read-only logins? Without such a task, both legs stay SKIP by construction.

**There is a missing collection step.** I recommend that `opopo` assign a separate evidence collection activity to `dbx` and `snow` in parallel with offline work, then refresh it against E2 before [6C](6C-pilot-readiness.md). It sits outside the current 60-minute packet review and the 53 h 15 min estimate. P1–P3 stay offline.

| When | Responsible role | What to provide |
| --- | --- | --- |
| Before R | `dbx` | Dated [Azure target evidence](../09-dbx-readiness.md), effective Gateway route and capability evidence, applicable rates, guaranteed limits, governance configuration and history visibility. |
| Before R | `snow` | Account and warehouse configuration, current grants, existing proof of cross-user history visibility, session controls and [cost bounds](../09-snow-readiness.md). |
| Before R | Budget owner and coordinator | Reconcile prior usage, identify separately priced setup and cleanup, and document any missing proof. Pass the packet to the independent reviewer. |
| During an admitted [6A](6A-limited-live-pilot.md) | Operator and platform specialists | Recheck actual deployed controls and fresh session roles before inference. Abort on mismatch. Collect the attempt’s exact execution IDs, history, invocations and settlement for 6R. |

The earlier connection-verification authorization covers existing identities and read-only identity or metadata checks that are known to be free. Prefer existing exports. A read-only operation can still incur charges. Do not run unpriced logins, SQL, history queries, warehouse starts or model probes. If an indispensable pre-R check would cost money, document its maximum and ask Ryan for a separately scoped exception before running it. Anything unpriced stays skipped. [R](R-independent-review.md) can approve a bounded attempt with mandatory startup checks. It cannot waive missing cost bounds or require receipts for a future attempt.

12. **Does the Snowflake account support the W pilot?** The last recorded state is a Standard Edition account without Enterprise Edition access. P3 depends on `QUERY_HISTORY_BY_USER` and role checks. Has anyone confirmed that the auditor role can see that history on this account?

**W remains unqualified. I found no recorded proof of cross-user auditor visibility.** The [December 16 deployment](../../snowflake.md#L509-L516) used Standard Edition with secure views. The [role script](../../infra/snowflake/snowflake_roles.sql#L76-L83) grants warehouse `USAGE` and `MONITOR` to `PHARMA_AUDITOR`. The [auditor preflight](../../src/pharma_eval/sf/preflight.py#L198-L212) checks `CURRENT_ROLE()`. The [history fixtures](../11-snow-qualification.md) are synthetic. None establishes what the deployed auditor can retrieve for the benchmark user.

Have `snow` produce a sanitized, independently captured `QUERY_HISTORY_BY_USER` result for a known benchmark-user execution on the intended warehouse. Match the exact query ID, session, effective role, time and status, and document coverage of the requested window. Use an existing record or the authorized collection path in question 11. Keep Snowflake W at SKIP while this is unknown. There is no basis here to require an edition upgrade.

### Budget and deadlines

13. **What is the prior spend against each $50 cap?** The decision record asks for prior spend and remaining headroom. Do the caps start from zero for this pilot, or do they include earlier spend on the same accounts? If earlier spend counts, where is the authoritative figure?

**The limits are cumulative for the replacement project.** Include earlier work attributable to this authorization, including checks, failed calls, cleanup and unresolved reservations. Exclude unrelated account usage and prior experiments outside the authorization. Charge all Gateway usage for both legs to Databricks. A new team, branch or run directory does not reset a cap.

The [pilot record](../12-pilot-decision.md) reports zero dispatched replacement pilot SQL, Genie or model requests on either platform. I found no authoritative reconciled project balance for either account. Do not enter `$0` prior spend or `$50` available solely from that record. The budget owner must reconcile the private [project ledger](../../src/pharma_eval/budget.py) and adjacent `.witness` with independent Databricks billing and Gateway usage, Snowflake metering and any pending charges for the same period. For each platform subtract settled project spend and outstanding exposure once from $50. Unknown exposure blocks admission.

14. **Is December 22 still a real target?** The README asks intake to flag the December 22 evidence target. That is four days away. 4C is blocked on a sanitized R3-06 recording, and the Round 3 plan notes seven-day history retention. Who makes that recording, and should the side track stay on the schedule at all?

**Keep December 22, 2026 as the capture target for the December 16 history.** It is a retention precaution in [Round 3](../../docs/plans/snowflake-round-three.md#L56-L59). The W pilot has its own schedule. Assign `snow` to prepare the narrow P3/P8 history selection now. The original plan assigns the operator, Ryan or his designated account operator, to save the sanitized fixture. Preserve consistent IDs and session evidence privately and exclude bind values.

Use an existing export first. The deadline does not authorize a paid query or rerunning the S tool check. If the window expires without an approved capture, mark R3-06 blocked and defer [4C](4C-snowflake-history.md) and [4F](4F-snowflake-n-qualification.md) until a separately authorized recording is available. Keep them off the W critical path.

15. **Who grants the later sign-offs?** M1 to M4 need "separate retirement sign-off". 7R needs "release authority before switch". Are both yours?

**Ryan retains both decisions unless he explicitly delegates them.** The independent reviewer supplies evidence and `opopo` records the outcome. After a passing 6R, retirement sign-off opens M1–M4 and the subsequent phase 7 work. [7R](7R-cutover.md) separately needs release authority for the exact build, batch boundary and rollback plan before switching traffic. Existing approval to push and merge to the integration branch covers neither action.

### Housekeeping

16. **Should the folder be renamed?** The folder is `next-assignements`, which is misspelled. Renaming it to `next-assignments` now is cheap. Later it breaks links in the CSV `Specification` column, in trackers and in builder prompts.

**Keep `next-assignements` for this handoff.** It is the path Ryan requested and the published links and prompt already use it. The CSV’s `Specification` values are relative filenames, so a directory rename alone would leave those values intact. Consumers that store the parent path would still need updates. If Ryan chooses the corrected spelling later, do one coordinated rename, update parent links and prompts, and verify tracker imports and links. Maintain one copy.
