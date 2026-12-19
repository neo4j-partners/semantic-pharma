# E2 · Integration verification

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| E2.1 Pin and inventory the integrated candidate | | 30 min | XS | The clean revision, lock, runtime and required implementation handoffs are recorded. |
| E2.2 Run integrated checks and the offline pilot | | 45 min | S | The actual revision passes the full checks, isolation and gated public Q1 rehearsal. |
| E2.3 Verify the installed wheel | | 30 min | XS | Supported installed commands pass outside the checkout with packaged resources. |
| E2.4 Hand off verification to 6C and R | | 15 min | XS | The evidence packet names the verified revision, remaining gaps and each release gate. |

## Scope and dependencies

Pending. Start after integration of both implementation waves and the proposed P1 Gateway evidence collector, P2 Databricks history collector, P3 Snowflake history collector and P4 offline gated pilot command. The 6C readiness packet and independent R review follow. Use [the delivery plan](../../03-delivery-plan.md#phase-5--qualify-the-candidate-offline), [cutover verification](../../13-cutover-review.md#verification-after-corrections), [documented operator checks](../../README.md), [packaging configuration](../../../pyproject.toml) and [CI configuration](../../../.github/workflows/ci.yml). Only offline qualification is in scope.

## E2.1 Pin and inventory the integrated candidate

- [ ] Record the clean integration SHA, lock checksum, Python and dependency versions, wheel build inputs and public case and manifest pins. Clear inherited credentials and direct all outputs to isolated temporary storage.
- [ ] Confirm coverage from A2, B2, C2, D1, D2 and E1. Verify that integration includes the collectors and guarded pilot entry point. Trace independent evidence from Gateway invocation and each warehouse history through settlement and replay.
- [ ] Record documented working environments and the connector decision. Isolate optional version comparisons from the release lock and tests for the candidate.

## E2.2 Run integrated checks and the offline pilot

- [ ] Run the documented full suite, launcher checks and legacy-import isolation on the pinned revision with services denied. Record commands, results, durations, deselections and warnings. Include lint, format, type, dependency and import contracts.
- [ ] Use the real integrated pilot entry point with fake transports and public Q1. Exercise W only, one attempt and a serial plan. Assert zero live sends, the physical request limits, exact-ID reconciliation, one eligible score and the expected spend projection. Verify replay from saved records creates no new requests or feedback.
- [ ] Confirm a missing history row, uncertain ledger charge or mismatched checkpoint blocks score publication or further dispatch as applicable. Preserve the audit and outstanding receipts across restart. Confirm pre-change replay and the synthetic operator path remain usable.

## E2.3 Verify the installed wheel

- [ ] Build the candidate wheel and record its digest. Install from local inputs into a clean environment and run supported installed entry points from outside the repository. Exercise resource loading, Databricks governance SQL and D2's supported Snowflake plan, compile and snapshot paths.
- [ ] Confirm checkout-only commands state their scope. Check that resource discovery needs no inherited source path. Repeat the installed offline smoke with bounded synthetic data and temporary outputs.

## E2.4 Hand off verification to 6C and R

- [ ] Provide the exact revision and lock, test and wheel evidence, output digests, request and history reconciliation matrix, and admission decisions. Record platform-specific gaps separately, including live route acceptance, billing visibility and pricing bounds.
- [ ] Identify any change since the verified revision that would invalidate its result. Keep platform readiness and the independent release verdict pending until the corresponding evidence is available.

## Acceptance and handoff

Planning allowance is 120 minutes. Deliver complete offline verification on the integrated SHA. Stop on failed checks, packaging gaps or unexplained evidence or spend differences. Preserve the failing artifact and logs, fix through the responsible owner and rerun the affected checks on the new revision. 6C records readiness and R independently reviews each leg. Both live legs remain skipped until authorized bounds and platform evidence are established.
