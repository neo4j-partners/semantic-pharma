# M2 · Active commands

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| M2.1 Refresh active command inventory | | 25 min | XS | Each active command and launch path has a maintained destination. |
| M2.2 Migrate benchmark and readiness routes | | 65 min | M | Bench, readiness, IC and federation use supported settings and evidence. |
| M2.3 Preserve deployment and developer guards | | 55 min | S | Deploy and developer commands preserve explicit authorization and guard behavior. |
| M2.4 Verify active command handoff | | 35 min | S | Offline routing and refusal tests pass with retired imports blocked. |

## Scope and dependencies

**Blocked** pending passing 6R and separate retirement approval. Proposed 180-minute implementation estimate for residual work before [7D](7D-downstream-callers.md). Use the [caller inventory](../../10-caller-ownership.md), [cutover review](../../13-cutover-review.md) and [migration map](../../05-migration.md). Parallel with M1, M3 and M4.

Own `bench.py`, `ready.py`, `ic_goal_members.py`, `federation_check.py`, `deploy_layers.py` and `redeploy_genie.py` under [scripts/live](../../../scripts/live/), plus [developer checks](../../../scripts/dev/harness_checks.py), their direct tests and [the mixed developer script test](../../../tests/scripts/test_dev_scripts_more.py). Get Snowflake developer cases from M1 and use M4's reusable Genie snapshot interface. Keep package configuration with the integration owner.

## M2.1 Refresh active command inventory

- [ ] Pin the candidate SHA. Scan owned files and command tests for legacy imports, hard-coded module routes and calls through retiring package entry points. Map each live command to its supported invocation and guard. Return evidence only if current routing and acceptance checks already pass.

## M2.2 Migrate benchmark and readiness routes

- [ ] Repoint [benchmark routing](../../../scripts/live/bench.py) to the supported workflow after confirming its invocation contract with the integration owner. Preserve the command allowlist, permitted warehouse and plan inputs, manifest boundaries and stop behavior.
- [ ] Update readiness, IC and federation callers to maintained settings, role identity and native evidence. Preserve timeouts, warehouse refusals and read-only controls. Verify rejection occurs before dependency construction when inputs fail validation.

## M2.3 Preserve deployment and developer guards

- [ ] Keep active layer deployment and Genie redeploy independent of the benchmark runtime. Preserve target validation and explicit operation switches. Confirm M4's snapshot verification can be consumed without importing the frozen R5 driver.
- [ ] Repoint developer checks to supported routes while keeping the paid-call switch. Update the mixed test with any command cases supplied by M1. Exercise invalid targets, an absent paid switch and a refused deployment with fakes.

## M2.4 Verify active command handoff

- [ ] Run [offline script tests](../../../tests/scripts/) for live bench, readiness, IC, federation, deployment, redeploy and developer checks. Inject an unsupported warehouse, wrong role, read-only refusal and timeout. Verify imports and dry runs start no service work.
- [ ] Repeat the command and import scan with retired modules blocked. Give the command map and shared entry-point requirements to 7D and 7C.

## Acceptance and handoff

Record the active command map, changed paths or evidence-only disposition, test outcomes and remaining integration dependencies. Treat a missing supported route or guard regression as a blocker for 7D. Keep the prior pinned command workflow and its state available until cutover.
