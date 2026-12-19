# R · Decide whether each leg may start

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| R.1 Reproduce the candidate checks | | 20 min | XS | The reviewer can trace the proposed run to one verified revision. |
| R.2 Challenge maximum exposure | | 25 min | XS | The reviewer independently reproduces or rejects each proposed ceiling. |
| R.3 Record separate decisions | | 15 min | XS | Each leg has a signed and scoped PROCEED or SKIP with invalidation conditions. |

## Scope and dependencies

**Pending, 60 minutes.** An independent reviewer checks the [6C packet](6C-pilot-readiness.md) against [E2](E2-integration-verification.md) and [the authorized pilot](../../12-pilot-decision.md). The incoming coordinator records the decision. Review the exact build without live calls. This gate concerns dispatch only. [6R](6R-pilot-decision.md) judges actual outcomes.

## R.1 Reproduce the candidate checks

- [ ] Compare the actual candidate, lock, installed entry point, experiment and Q1 pins to the evidence. Inspect exclusions, skipped checks, wheel support and independent replay. Reject a clean test run on a different dependency set as release proof.
- [ ] Trace the operator path to preflight, model and SQL dispatch, blind extraction, durable receipts, independent audit and settlement. Select a negative case for each platform and reproduce its zero-dispatch result offline. Check that a second tool request and a fresh store cannot bypass the limits.

## R.2 Challenge maximum exposure

- [ ] Recalculate costs using the published on-demand rates and maximum quantities for the exact deployment. Trace both model budgets to Databricks. Check the common ledger plus witness against independent records, including failed sends, unresolved balances, overlapping activation windows and available capacity after the first leg.
- [ ] Inspect the evidence for forced tool support, token caps, transport limits, invocation fan-out, effective identity and history completeness. Reject unbounded shutdown, unsupported pricing, missing scope or a reliance on historical fallback matching. A prior login or synthetic test cannot prove a paid upper bound.

## R.3 Record separate decisions

- [ ] Record reviewer, coordinator, timestamp, artifact digests, authorized maximum quantities and spend, readiness conditions, and reasons in the [decision record](CUTOVER.md#decision-record). Only mark PROCEED when all required evidence is present and the request is within existing authority.
- [ ] Route eligible work to [6A](6A-limited-live-pilot.md). If both legs are skipped, preserve the decision and issue list with no live work. Record the hold for 6R. Do not waive requirements to obtain a comparison.

## Acceptance and handoff

Any changed revision, configuration, rate, balance or unresolved exposure invalidates the affected decision until rechecked. Return implementation defects to their task owner, rebuild with E2 and refresh 6C. This review grants no retirement or production approval.
