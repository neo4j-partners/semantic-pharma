# 6A · Run only independently eligible public legs

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| 6A.1 Validate the decision at run time | | 20 min | XS | A changed pin, unresolved balance or unapproved scope prevents the first paid action. |
| 6A.2 Execute eligible legs serially | | 30 min | XS | Each admitted leg has at most one attempt and an ordered receipt for every send. |
| 6A.3 Retain evidence through shutdown | | 25 min | XS | Actual executions, model invocations, charges and unresolved items remain attributable. |
| 6A.4 Prepare the decision packet | | 15 min | XS | 6R receives sanitized outcomes and pointers to retained private evidence. |

## Scope and dependencies

**Conditional, 90 minutes of operator time. Currently SKIP for both platforms.** Use only the reviewed [P4 command](P4-pilot-command.md) after [R](R-independent-review.md) records PROCEED for the specific leg. Follow [the pilot decision](../../12-pilot-decision.md). The existing synthetic command has no live mode. A skipped leg consumes no reservation or external request.

## 6A.1 Validate the decision at run time

- [ ] Match code, lock, installed artifact, workspace, role, case, rules, models, tariffs, remaining capacity and expiry against the reviewed packet. Require exclusive run ownership, the persistent ledger and witness, a fresh isolated experiment and the same approved pilot identity across restarts.
- [ ] Check one worker, zero retries, no redirect following and no automatic repairs. Reserve the lifetime ceiling and all applicable operations before each dispatch according to E1. Leave both legs closed on ambiguous prior work. Keep credentials in the approved private environment.

## 6A.2 Execute eligible legs serially

- [ ] Consider Azure Databricks first. Only execute a leg with current approval. Verify the deployed governance state for all required Databricks principals or the actual Snowflake session roles before inference as applicable. Stop on any discrepancy.
- [ ] Use only public Q1, MARKET_ACCESS and W. Enforce one physical task SQL submission, two physical answering requests and one physical blind extraction at most. A second requested tool execution ends the trial. Meter setup, audit and teardown separately. Do not launch a reference run, alternate model or replacement attempt.
- [ ] Close and reconcile the first admitted leg before considering the next. Recheck shared Databricks capacity for Snowflake Gateway usage and the independent Snowflake balance. Keep experiments separate. Refuse the next leg on any unresolved spend or invalidated review.

## 6A.3 Retain evidence through shutdown

- [ ] Apply this step after each leg. Preserve attempt claim, checkpoint, trace, tool and extraction receipts, ordered execution IDs, independent history and Gateway usage including failed or extra invocations. Capture teardown and actual warehouse lifetime. Record every unmatched item and protect outstanding reservations.
- [ ] On interruption stop new task sends, execute only already bounded cleanup and reconciliation, and retain partial state. Never reset the ledger, replace the run identity or retry an uncertain send. If settlement is delayed, defer further dispatch and keep the leg pending.

## 6A.4 Prepare the decision packet

- [ ] Compare observed and allowed quantities per category, including zero activity on skipped legs. Record terminal status, budget before and after, evidence digests, any policy issue and unexplained discrepancy. Exclude raw content, credentials and identifiers from the shared packet.
- [ ] Hand off to [6R](6R-pilot-decision.md) for offline replay. A missing trace or partial history stays visible as a failed gate.

## Acceptance and handoff

Stop on any exceeded limit, uncertain acceptance, role or policy mismatch or incomplete settlement. Preserve the evidence and inform the coordinator. Time spent waiting for authoritative records is outside the estimate. Completion of this task records execution only.
