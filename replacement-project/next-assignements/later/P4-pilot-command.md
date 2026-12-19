# P4 · Integrate the guarded public pilot command

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| P4.1 Separate planning from dispatch | | 35 min | S | A default run or incomplete plan exits with zero external calls. |
| P4.2 Compose the native execution path | | 50 min | S | The integrated fixture links the graph, extraction, audit and ledger to one attempt. |
| P4.3 Prove limits through the operator entry point | | 60 min | S | End-to-end tests show exact send counts and no automatic second attempt. |
| P4.4 Publish the operator procedure | | 35 min | S | A second operator reproduces the offline plan and a deliberate refusal. |

## Scope and dependencies

**Proposed offline implementation, 180 minutes.** Integrate accepted [P1](P1-gateway-evidence.md), [P2](P2-databricks-evidence.md), [P3](P3-snowflake-evidence.md), [C2](C2-native-evaluation.md) and [E1](E1-lifetime-spend.md). A disabled leg with tested refusal may proceed to offline verification. Preserve [the synthetic command](../../../src/pharma_eval/candidate.py) and [its run guide](../../14-setup-and-run.md). The new operator path must remain closed until the exact candidate and eligible leg pass review. Exercise only fakes here.

## P4.1 Separate planning from dispatch

- [ ] Expose a distinct, explicit pilot operation. Its offline plan lists target, public case, role, treatment, code and lock digests, manifest pins, price assumptions, remaining exposure and each missing proof. Credentials alone must never enable it.
- [ ] Validate the [frozen public protocol](../../../src/pharma_eval/rehearsal.py) against trusted inputs before building live clients. Reject wrong workspace, public question drift, extra questions, sealed inputs, unreviewed revisions, combined legs and unsupported model settings. Keep historical and synthetic stores separate.

## P4.2 Compose the native execution path

- [ ] Use the existing [benchmark](../../../src/pharma_eval/benchmark.py), LangGraph checkpoints, native model binding and W tools. Preserve the free-form answer, bounded single-pass blind extraction, value support and single MLflow evaluator. Keep a single worker and zero infrastructure retries for the pilot.
- [ ] Require a matching per-leg decision and available reservation before spending. Execute priced platform checks before inference. Reserve setup, history and cleanup independently while retaining warehouse exposure. Enforce the SQL cap at submission even when the model requests multiple tools in one turn or a metadata operation samples rows.
- [ ] Connect independent usage and history to B2 evidence. Track failures and interruption before publishing anything. Close the pool in every exit path and preserve outstanding costs through delayed settlement.

## P4.3 Prove limits through the operator entry point

- [ ] Extend [the pilot tests](../../../tests/pharma_eval/replacement/verification/test_pilot.py) with separate Azure and Snowflake W fixtures. Require at most two physical answering sends, one physical task SQL submission and one physical extraction. Reject a second requested tool execution. Test redirects, lost responses, denial, delayed usage and expired rates.
- [ ] Exercise concurrent callers, a new output directory, stale approval, restart after the first SQL submission, an exhausted run and a missing witness. Verify no duplicate send, account reset or partial feedback. Confirm shared Gateway capacity can block Snowflake independently of its own balance.
- [ ] Demonstrate an eligible control, a disabled platform and both legs disabled. With sockets denied, verify the default quickstart still produces four synthetic cases, zero billed and identical replay.

## P4.4 Publish the operator procedure

- [ ] Document the actual implemented entry point, required private inputs, exact approval binding, exit statuses, sanitized evidence paths, interrupt procedure and offline replay in the operator guide. Keep all examples safe by default.
- [ ] Give [E2](E2-integration-verification.md) the installed-command test, changed files, fixture identities and denied-path matrix. Record any path that only works in a checkout.

## Acceptance and handoff

Accept an offline command only when an incomplete decision cannot dispatch. Stop on uncertain authorization, missing coverage or ambiguous spend. Reopen the restricted record for reconciliation without issuing further task calls. P4 supplies a tested mechanism. Only [6A](6A-limited-live-pilot.md) can exercise an eligible live leg under the existing limits.
