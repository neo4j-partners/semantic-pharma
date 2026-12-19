# P3 · Snowflake W sessions and independent SQL history

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| P3.1 Freeze the public question mapping | | 30 min | XS | A regression detects changed data, answer key or role before connection. |
| P3.2 Enforce attempt isolation | | 40 min | S | Every simulated connection proves actual roles and closes with evidence intact. |
| P3.3 Build the auditor snapshot | | 45 min | S | Independent history covers every relevant session and reports gaps explicitly. |
| P3.4 Test strict pilot reconciliation | | 35 min | S | Only complete one-to-one matches with verified roles can qualify W. |

## Scope and dependencies

**Proposed offline implementation, 150 minutes.** Use [D1](D1-session-behavior.md), [D2](D2-packaging.md) and [E1](E1-lifetime-spend.md) decisions. Implement the supported driver path for [P4](P4-pilot-command.md) using synthetic sessions. The [Snowflake history matcher](../../../src/pharma_eval/evaluation/snowflake_history.py) already consumes normalized evidence. Keep [4C](4C-snowflake-history.md) and [4F](4F-snowflake-n-qualification.md) separate. No account login, warehouse resume or driver upgrade is part of this task.

## P3.1 Freeze the public question mapping

- [ ] Compare Q1 in [the question set](../../../eval/questions/questions.yaml) with [its public facts](../../../eval/b1_schemas/Q1.yaml), [the public key](../../../eval/golden/golden_answers.json) and [Snowflake catalog](../../../eval/config/tables.snowflake.json). Reproduce the four logical table mappings, referenced columns, as-of date and eight keyed values by channel.
- [ ] Bind MARKET_ACCESS and W only. Reject changed content hashes, missing columns, wrong case, a substituted key or a request for layer-reader access. Keep the key out of model and extractor inputs.

## P3.2 Enforce attempt isolation

- [ ] Apply D1 findings in [the Snowflake connection path](../../../src/pharma_eval/warehouse/sql.py). Use one fresh pool per attempt. Verify actual primary role and secondary role state before task work on open and reconnect. Fail on inherited layer access or unverified identity. Coordinate shared changes with P2.
- [ ] Preserve `sfqid` for successful, failed and setup statements before closing cursors. Account for role probes, chunks, polling and cleanup independently. Test renewal, an expired session, lost acceptance and cleanup failure. Never authorize another task submission to recover state.

## P3.3 Build the auditor snapshot

- [ ] Read simulated independent `QUERY_HISTORY_BY_USER` pages for the pinned service user. Cover each session opening through the inclusive UTC end of activity. Capture query ID, query text, user, role, start, status and session ID privately. Check truncation, retention, saturation, late rows and page continuity.
- [ ] Distinguish approved setup and auditor operations from task SQL with exact IDs and separate receipts. Retain unexpected work. Refuse incomplete visibility and missing session openings. Include maximum history requests, cloud services, startup, rounding and suspension in E1 bounds.

## P3.4 Test strict pilot reconciliation

- [ ] Pass the normalized snapshot to `reconcile_snowflake_history`. For the new pilot require the captured ID to equal the independent query ID for each execution. Leave historical fallback behavior intact.
- [ ] Extend [session and history checks](../../../tests/pharma_eval/replacement/sf_history/) with repeated text, missing IDs, wrong role, layer-reader setup in W, unknown session, unexpected failed work, conflicting duplicates and a matching control. Check public reports omit identifiers and bind values.

## Acceptance and handoff

Send P4 a verified mapping fixture, session matrix, audit counts and unresolved cost and visibility assumptions. Return a disabled path when the locked driver cannot enforce dispatch limits. Preserve ambiguous sends for reconciliation. A passing synthetic test grants no clearance for a live session or either semantic arm.
