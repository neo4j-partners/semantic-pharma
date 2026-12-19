# 6R · Evaluate outcomes and decide whether to hold

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| 6R.1 Reconcile the planned population | | 20 min | XS | Every scheduled leg has a disposition and all activity is attributable. |
| 6R.2 Reproduce the verdict | | 25 min | XS | A second offline replay reproduces the assessment and adds no new feedback. |
| 6R.3 Issue a scoped decision | | 15 min | XS | A dated record identifies the accepted scope, hold reasons and next owner. |

## Scope and dependencies

**Conditional, 60 minutes.** Use [6A](6A-limited-live-pilot.md) evidence or the explicit skip record from [R](R-independent-review.md). Work offline with the [acceptance rules](../../04-acceptance.md). A skip can be documented immediately and never counts as a pass. Keep unqualified arms and the prior workflow unchanged.

## 6R.1 Reconcile the planned population

- [ ] Compare the original eligibility decisions with planned and actual attempts, trace IDs, terminal checkpoints, independent execution history and billable Gateway invocation IDs. Include preflight, failed work, history, cloud services and teardown. Verify the shared budgets and witness against actual charges.
- [ ] Distinguish SKIP, incomplete evidence, failed execution and a completed attempt. Preserve unplanned work as an explicit discrepancy. Block release on missing, duplicate or ambiguous evidence, guard violations, unknown costs or outstanding reservations.

## 6R.2 Reproduce the verdict

- [ ] For each executed leg require one complete linked attempt, verified roles and independent history, one eligible supported extraction, strict score 1 and both `policy_break` and `any_policy_break` false. Require no cap breach, unresolved invocation or unattributed cost. Preserve unsupported answers as unscored.
- [ ] Compare permitted tool behavior, outcomes, latency and cost with the frozen criteria and any comparable existing reference evidence. Separate deterministic defects, model variation and incomparable inputs. Preserve denominators and exclusions. One case cannot establish equivalence or qualify other arms.

## 6R.3 Issue a scoped decision

- [ ] Report each leg separately as PASS, FAIL, INCOMPLETE or SKIP. Record a hold when the proposed migration lacks required coverage. A partial success cannot authorize a broader cutover. Map each discrepancy to an owner, a reproducible fixture and the earliest gate to rerun.
- [ ] If the required scope passes, request separate retirement sign-off before any M1 through M4 work. Preserve the previous runtime and storage until [7R](7R-cutover.md). A new paid attempt requires fresh authority where it exceeds the one-attempt limit.

## Acceptance and handoff

Give the coordinator the redacted [decision record](CUTOVER.md#decision-record), evidence digests and rollback reference. Reproduce defects offline, rebuild the candidate and revisit E2, 6C and R as needed. A hold, failed leg or unresolved cost cannot be converted into a retirement approval.
