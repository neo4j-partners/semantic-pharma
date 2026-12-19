# 7D · Downstream callers

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| 7D.1 Refresh caller inventory | | 30 min | XS | Every remaining executable reference has a disposition and owner. |
| 7D.2 Verify Snowflake and infrastructure callers | | 25 min | XS | Compiler, setup and role checks pass with retired imports blocked. |
| 7D.3 Verify active commands and validation | | 35 min | S | Active utilities pass offline command and refusal tests. |
| 7D.4 Verify historical callers and handoff | | 30 min | XS | Historical callers have pinned reproductions and the active caller scan is clear. |

## Scope and dependencies

**Blocked** pending passing 6R and separate retirement sign-off for the accepted candidate. Accept the handoffs from [M1 Snowflake callers](M1-snowflake-callers.md), [M2 active commands](M2-active-commands.md), [M3 question utilities](M3-question-utilities.md) and [M4 historical callers](M4-historical-callers.md) before starting 7D. An evidence-only handoff is sufficient if the lane was already migrated and all its checks passed. This 120-minute baseline covers final verification. If implementation remains, return it to the assigned lane for re-estimation before restarting. Use the [caller ownership inventory](../../10-caller-ownership.md), [migration map](../../05-migration.md), and [cutover review](../../13-cutover-review.md). Complete 7D before releasing 7A, 7B and 7C.

## 7D.1 Refresh caller inventory

- [ ] Pin the candidate SHA and run a fresh AST import inventory across tracked and new paths outside the retiring packages. Include imports through the package root and direct imports of `agent`, `scoring`, `bench` and `records`.
- [ ] Search [script launchers](../../../scripts/), [package entry points](../../../pyproject.toml), [benchmark configuration](../../../eval/config/), test fixtures, subprocess strings, handler names and dynamic factory paths. Record each as active, retiring with 7A or 7B, or historical with an immutable pin. Assign remaining implementation before proceeding.

## 7D.2 Verify Snowflake and infrastructure callers

- [ ] Verify [Snowflake plan, deployer and preflight](../../../src/pharma_eval/sf/) and [setup](../../../scripts/snowflake_setup.py) route to the supported modules. Compile the frozen fixture offline. Probe setup and [developer redeploy](../../../scripts/dev/snowflake_redeploy.py) subprocess arguments with fakes.
- [ ] Verify [infrastructure roles](../../../src/pharma_infra/core/roles.py), [Fabric principals](../../../src/pharma_infra/fabric/principals.py) and [question loading](../../../src/pharma_eval/questions.py) use the SDK-free role enum. Exercise the [Snowflake tool check](../../../scripts/snowflake_tool_check.py) for every configured persona, including refusal on a wrong role.

## 7D.3 Verify active commands and validation

- [ ] Exercise the active routes for [benchmark](../../../scripts/live/bench.py), readiness, IC checks, federation and deployment utilities using [offline script tests](../../../tests/scripts/). Cover a disallowed command, an unsupported warehouse, a timeout and a missing role. Verify deployment commands remain separate and the paid switch in [developer checks](../../../scripts/dev/harness_checks.py) fails closed.
- [ ] Check [question validation, similarity, leak scan and batch config](../../../scripts/questions/) against current prompt and tool inputs. Verify a seeded overlap is caught without printing it and that active config parses with retired imports blocked. Preserve frozen B3 command strings with their historical revision.

## 7D.4 Verify historical callers and handoff

- [ ] Confirm historical R5 scripts, B3 Genie provisioning and the pinned Genie hash can be traced to their original inputs and revisions. Preserve the active `r5_calls.py` input generator, reusable Genie canonicalization and guarded deploy utilities. Check offline coverage of keyed and unkeyed P7, paired output, denials and errors.
- [ ] Rerun the inventory and script tests with retired imports blocked. Send the active-command map and remaining retirement-only references to 7A, 7B and 7C. Request one editor for shared package and test configuration.

## Acceptance and handoff

Record the before and after counts by caller class, command and test outcomes, fixture pins, residual references and assigned blockers. Fail the handoff for any active unresolved route or unverified command safeguard. Keep the prior pinned release and its independent storage available for rollback. Restore a failed caller migration from that pin in an isolated checkout and repeat the dependent checks before proceeding.
