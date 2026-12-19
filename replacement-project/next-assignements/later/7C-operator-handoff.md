# 7C · Operator handoff

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| 7C.1 Document the supported workflow | | 35 min | S | Setup, checkpoint, publication and cleanup steps agree with the candidate command map. |
| 7C.2 Rehearse historical rollback | | 55 min | S | A clean pinned checkout reproduces a public result with independent storage. |
| 7C.3 Verify operator handoff evidence | | 30 min | XS | Dry-run evidence and any external rollback dependencies are recorded. |

## Scope and dependencies

**Blocked** pending passing 6R, separate retirement sign-off and accepted 7D. Run alongside 7A and 7B using the agreed command and artifact decisions. Check final bindings with both owners before handing off to 7R. Use the [setup guide](../../14-setup-and-run.md), [migration and rollback procedure](../../05-migration.md#rollback-rehearsal) and [cutover review](../../13-cutover-review.md). The rehearsal uses public or synthetic data and isolated storage. Any external layer rollback requires its own approved operation. Re-estimate if clean locked environments or historical artifacts are unavailable.

## 7C.1 Document the supported workflow

- [ ] Update the [operator setup guide](../../14-setup-and-run.md), [repository README](../../../README.md), [runbooks](../../../docs/runbooks/) and affected [pipeline](../../../docs/images/pipeline.svg) and [setup order](../../../docs/images/setup-order.svg) diagrams. Label historical commands with their revision. Document the installed and checkout-only command boundaries.
- [ ] Walk through setup, preflight, manifest pinning, output directory ownership, pause, resume, replay and public publication using the supported launcher. Specify who owns go, stop and reconciliation, how to detect in-flight charges and why evidence stores and ledger witnesses travel together.
- [ ] Describe failed-run recovery, storage locations, restricted evidence handling and cleanup after the retention decision. Document the explicit live approval boundary and applicable spend limits.

## 7C.2 Rehearse historical rollback

- [ ] Use separate clean candidate and prior checkouts, dependency environments, experiment stores and checkpoint paths. Confirm the candidate's evidence remains readable and preserve checksums before rehearsing rollback.
- [ ] Reproduce the public reference with source at `25c02e52` and the original harness at `b89be746` using its recorded SHA-256 `5e04cc792fc60b2d8f34b535356795b1b4f699adce93a82f690f30c0766bd453`. Confirm the source imports and locked dependencies belong to the historical checkout. Compare the nine public reference cases.
- [ ] Rehearse stopping new attempts, collecting unsettled spend and isolating candidate evidence. Show a matching historical batch can use its own state offline and a mixed-version checkpoint or manifest is rejected. Record dataset, graph and warehouse identity requirements separately from the source pin.

## 7C.3 Verify operator handoff evidence

- [ ] Run the documented safe commands from a clean setup with temporary output and compare resulting trace, checkpoint and report identities to the guide. Exercise a refusal or interrupted state so the recovery branch can be followed from the written instructions.
- [ ] Record which external layers would require independent restore and verification, who owns each step and how to prevent new work until checks clear. Record any external or frozen-batch checks still outstanding as blockers where required for release.

## Acceptance and handoff

Give 7R the final commands, historical source and harness pins, lock identity, public replay result and evidence that storage stayed independent. Identify the go/stop owner and the operator rollback steps. Hold if any required prior result cannot be reproduced or if the guide points to a retired command. On an actual failure, stop dispatch and preserve candidate evidence before returning to the independently validated prior release.
