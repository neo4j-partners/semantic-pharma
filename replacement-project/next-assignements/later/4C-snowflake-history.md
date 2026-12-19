# 4C · Reconcile Snowflake bound history

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| 4C.1 Verify the recorded R3-06 fixture | | 25 min | XS | A sanitized P3 and P8 recording establishes provenance and interval completeness. |
| 4C.2 Verify execution and session reconciliation | | 30 min | XS | Recorded P3 and P8 each match once and adverse fixtures stop publication. |
| 4C.3 Validate replay and hand off SF-033 | | 20 min | XS | Offline replay preserves distinct failed and successful execution evidence across attempts. |

## Scope and dependencies

Blocked on the approved recorded R3-06 fixture. The [delivery plan](../../03-delivery-plan.md) records 50% progress and the original 150-minute estimate. This is a revised remaining planning allowance of 75 minutes after delivery of the fixture. The [qualification record](../../11-snow-qualification.md) and [Round 3 tracker](../../../docs/plans/snowflake-round-three.md) distinguish this S-arm evidence gate from public W, which independently requires complete exact-ID history and effective roles. Existing [matcher](../../../src/pharma_eval/evaluation/snowflake_history.py), [native synthetic test](../../../tests/pharma_eval/replacement/sf_history/test_native.py) and [negative fixtures](../../../tests/pharma_eval/replacement/sf_history/test_history.py) provide the offline baseline.

## 4C.1 Verify the recorded R3-06 fixture

- [ ] Obtain the approved, sanitized recording through the Round 3 owner. The tracker targets December 22 and notes the seven-day retention window. Record the source, collection interval, completeness and any redaction. A new paid capture requires separate admission.
- [ ] Require filtered P3 and P8 with the authored and submitted templates, consistent execution IDs, UTC start times, effective user and role, terminal status and session ID. Include reader setup and enough scope to detect extra executions. Exclude bind values and credentials.
- [ ] Inspect the frozen [audit fixture](../../../tests/fixtures/snowflake/audit/query_history_by_user.json), [history fixture](../../../tests/fixtures/snowflake/history/query_history_by_user.json) and [shared fixture](../../../tests/fixtures/snowflake/shared/query_history_by_user.json). Keep synthetic provenance distinct from recorded coverage.

## 4C.2 Verify execution and session reconciliation

- [ ] Pass both recorded operations through the matcher and audit. Show that named and positional bind forms produce one match per execution, with exact IDs taking priority. Preserve repeated template executions with separate IDs across retries.
- [ ] Test the historical fallback with one unique eligible history row and then two eligible rows. Refuse the ambiguous case. Confirm the live W gate requires exact IDs.
- [ ] Mutate role, user, setup marker, timing, status and history coverage. Reject missing and conflicting rows, duplicate claims and cross-arm leakage such as W or K reading from an S reader session. Keep failed submitted statements and their IDs visible.

## 4C.3 Validate replay and hand off SF-033

- [ ] Replay the section from saved traces and independent history with network disabled. Compare the ordered match identities, session decisions and report across two runs.
- [ ] Remove history or alter the recorded coverage and prove replay withholds assessment. Verify that detection leaves prior evidence intact and does not dispatch SQL.
- [ ] Record the fixture digest, test results and accepted history scope. Assign any downstream failures to the responsible owner before reporting SF-033 accepted.

## Acceptance and handoff

Keep 4C blocked if the recorded fixture is unavailable, incomplete or unsafe to share. Preserve the synthetic tests and document exactly which artifact is missing. On mismatch, retain the original capture and reconcile the evidence before repeating offline replay. Deliver the recorded fixture provenance, coverage and test transcript to the integrator and 4F. Public W remains subject to its separate controls.
