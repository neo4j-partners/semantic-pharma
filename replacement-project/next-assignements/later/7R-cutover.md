# 7R · Cutover

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| 7R.1 Verify the integrated build | | 30 min | XS | Offline, isolation, wheel and pilot replay results are recorded for the exact release SHA. |
| 7R.2 Decide and record the release | | 30 min | XS | The release owner records a hold or approves the between-batches switch with rollback evidence. |

## Scope and dependencies

**Blocked** pending passing 6R, separate retirement sign-off and accepted 7D, 7A, 7B and 7C handoffs. Run last. This 60-minute baseline is reviewer time with automation and candidate evidence ready. Re-estimate any failed integration, changed behavior or required requalification. Use the [delivery plan](../../03-delivery-plan.md), [acceptance checks](../../04-acceptance.md), [migration runbook](../../05-migration.md) and [cutover review](../../13-cutover-review.md). Promotion still requires explicit release authority.

## 7R.1 Verify the integrated build

- [ ] Record the candidate SHA, lockfile hash, wheel hash, installed command matrix and manifest pins. Require successful offline CI or equivalent on the exact SHA including full tests, lint, formatting, types, launcher checks and import contracts. Build and test the wheel from outside the source tree, including supported Snowflake commands.
- [ ] Rerun the absolute and dynamic caller scan, check shipped entry points and config strings, and run [replacement tests](../../../tests/pharma_eval/replacement/) with retired imports blocked. Inspect remaining historical strings individually.
- [ ] Replay accepted pilot evidence offline in an isolated store. Compare trace-to-attempt coverage, independent history, policy results, grades, paired results and reconciled spend against 6R. Verify a second replay sends zero external calls and adds no assessments. Stop for gaps, leaks, drift, incomplete spend or changed behavior and return to the affected owner for requalification.

## 7R.2 Decide and record the release

- [ ] Confirm 7C's clean rollback rehearsal, the previous supported pin and matching state, immutable evidence retention and a named rollback owner. Check the batch boundary and resolve outstanding external work before any switch.
- [ ] Record approval or hold against the exact build. After explicit approval, switch between batches using a new manifest and separate output state. Use the [operator guide](../../14-setup-and-run.md) for the supported workflow. Keep prior evidence linked to its own release.
- [ ] Check the first authorized section against plan counts, stops and spend. For missing attempts, an exceeded budget gate or mixed-version evidence, stop dispatch, preserve the candidate state and reconcile in-flight work. Return to the prior pin with its own dependencies and storage after verifying layer identities.

## Acceptance and handoff

Publish the decision record with integrated check results, pilot replay comparison, approved scope, new manifest identity if released and the prior pin and rollback evidence. For a hold, identify each failed gate and its owner and leave promotion pending. Retain the previous release until first-section evidence and rollback readiness have been reviewed.
