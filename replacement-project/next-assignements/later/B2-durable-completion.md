# B2 · Durable completion

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| B2.1 Define the durable attempt record | | 30 min | XS | One versioned record binds the manifest, claim, checkpoint and evidence for each completed attempt. |
| B2.2 Persist before section completion | | 60 min | S | A section receives a completion receipt only after its restricted evidence is durable. |
| B2.3 Exercise interruption and competing owners | | 60 min | S | Every tested interruption rebuilds evidence or stops with a specific reconciliation case. |
| B2.4 Hand off recovery behavior | | 30 min | XS | C2 and E1 can consume the durable record and distinguish replay from reconciliation. |

## Scope and dependencies

Pending. Start in wave 1 alongside A2 and D1. B1 already claims attempts atomically in the checkpoint store. Retain that claim, the command output lock and the section lock. The [recovery finding](../../13-cutover-review.md#3-recovery-needs-ownership-and-durable-evidence-at-the-same-boundary) covers a completed section receipt whose supporting evidence only existed in memory. Read [attempt and section execution](../../../src/pharma_eval/benchmark.py), [the command boundary](../../../src/pharma_eval/candidate.py) and [rehearsal persistence](../../../src/pharma_eval/rehearsal.py). C2 consumes the recovered evidence. E1 uses the same completion boundary for its spend handoff.

## B2.1 Define the durable attempt record

- [ ] Bind experiment and manifest identity, section, run, attempt ordinal and ID, validated terminal status, checkpoint, segment trace IDs and ordered call evidence. Include references or digests for observations, audit, history and spend receipts. Identify evidence that is still outstanding explicitly.
- [ ] Use versioned validation and stable identity across continuation. A distinct retry keeps its own record and prior violations. Define duplicate, mismatch and unsupported-version behavior, including pre-change replay-only stores.
- [ ] Write down the durable state transitions and where an external action may have succeeded without a local receipt. Keep success inference out of recovery.

## B2.2 Persist before section completion

- [ ] At the existing execution boundary, persist the restricted record through an atomic durable write before exposing the section completion. Keep identity and evidence checks within the existing single-writer rules. A repeated identical write is safe, while conflicting bytes fail closed.
- [ ] Rebuild section projections from the durable records and verify them against saved messages, trace provenance and receipts before replay. Publish a report only when the required audits, observations and independent histories agree.
- [ ] Preserve partial evidence after an error or lost acknowledgement. Record enough identity for later reconciliation even when some supporting evidence is unavailable. Keep restricted tool details out of the public report.

## B2.3 Exercise interruption and competing owners

- [ ] Use temporary stores, simulated services and process barriers. Stop before and after claim, after external action, after trace or checkpoint persistence, after durable attempt evidence, after section receipt, and before publication. Count every attempted send.
- [ ] Restart with the same identities. When all inputs survived, rebuild the same projections and replay without new network calls or duplicate feedback. When evidence or spend is uncertain, assert a named reconciliation case and zero redispatches.
- [ ] Race two resumes and exercise mismatched checkpoint, manifest, audit digest, missing trace and incomplete history. Prove a stale process cannot replace a newer complete snapshot. Confirm pre-change replay still reproduces its existing report.

## B2.4 Hand off recovery behavior

- [ ] Provide the record schema, write ordering, crash matrix, immutable identities and recovery commands. Give C2 a validated terminal record and E1 a distinct settlement or unresolved-exposure reference.
- [ ] Demonstrate which partial states are eligible for read-only rebuild and which require independent history or billing evidence. Keep checkpoint support separate from completion eligibility.

## Acceptance and handoff

Planning allowance is 180 minutes. Deliver the offline fault and race results and a successful byte-identical replay. Stop when a required record conflicts, is incomplete, or has an uncertain paid action. Retain the original claim and stored evidence, reconcile the identified operation and resume from validated records only. Never infer success from a graph checkpoint alone.
