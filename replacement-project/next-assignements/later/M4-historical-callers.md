# M4 · Historical callers

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| M4.1 Pin R5 and Genie history | | 30 min | XS | Frozen inputs, tools, Genie identity and outputs have reproducible source pins. |
| M4.2 Migrate R5 behavioral controls | | 65 min | M | Replacement offline tests cover the active controls previously exercised by R5. |
| M4.3 Separate active Genie snapshot checks | | 35 min | S | Reusable Genie checks use experiment identity with retired imports blocked. |
| M4.4 Verify historical caller handoff | | 20 min | XS | Historical routes are pinned and active deployment safeguards have evidence. |

## Scope and dependencies

**Blocked** pending passing 6R and separate retirement approval. Proposed 150-minute implementation estimate for residual work before [7D](7D-downstream-callers.md). Use the [caller inventory](../../10-caller-ownership.md), [cutover review](../../13-cutover-review.md) and [migration map](../../05-migration.md). Work in parallel with M1–M3.

Own the six historical `r5*.py` files, `fresh_genie.py`, `genie_hash.py` and `genie_baseline.py` under [scripts/live](../../../scripts/live/), and their directly named live R5 and Genie baseline tests under [tests/scripts](../../../tests/scripts/). Place any new R5-specific coverage in an owned test file. M2 owns active deployment and redeploy callers and their tests. M3 owns `r5_calls.py` and its tests. Supply interfaces and case expectations to those owners.

## M4.1 Pin R5 and Genie history

- [ ] Pin the candidate SHA and refresh residual imports and historical references in the owned files. Cross-check the [B3 operations record](../../../docs/b3/steps.md), [R5 driver](../../../scripts/live/r5.py) and [Genie hash check](../../../scripts/live/genie_hash.py). Identify the historical source revision, lock, inputs, JSONL outputs and frozen Genie digest. Return evidence only if the current dispositions and checks already pass.

## M4.2 Migrate R5 behavioral controls

- [ ] Port current controls from R5 coverage, equality and error probes to socket-disabled native tests before withdrawing obsolete routes. Exercise keyed and unkeyed P7, paired native results, missing or duplicate outcomes, denial and infrastructure failure accounting. Match the published behavior and keep the historical fixture and results pinned.
- [ ] Use the maintained `r5_calls.py` inputs through their active interface. Provide fixture and test coverage references to M3 and 7D. Repoint historical reproduction instructions to the pinned workflow and confirm network-disabled inspection can resolve its inputs.

## M4.3 Separate active Genie snapshot checks

- [ ] Preserve reusable [Genie canonicalization](../../../scripts/live/genie_baseline.py). Qualify active identity checks against the frozen experiment snapshot. Remove any dependency on historical probes or a hard-coded B3 digest from the active route.
- [ ] Preserve the appropriate provisioning safeguards from historical [Genie creation](../../../scripts/live/fresh_genie.py) in the supported workflow. Send guard and snapshot cases to M2. Include wrong space, changed hash, refused target and a canonical equivalent control using fakes.

## M4.4 Verify historical caller handoff

- [ ] Run owned R5 and Genie script tests or their native successors offline. Confirm active checks pass with retired imports blocked and no deployment or query is attempted. Verify historical commands are discoverable by revision and their archived artifacts have unchanged digests.

## Acceptance and handoff

Deliver the archival record, guard and parity outcomes, caller dispositions and any blocked integration dependency to 7D. Hold removal if a historical study cannot be reproduced at its pin or an active guard lacks a replacement. Use the historical checkout with separate state for rollback comparison.
