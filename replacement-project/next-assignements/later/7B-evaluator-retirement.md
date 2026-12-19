# 7B · Evaluator retirement

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| 7B.1 Freeze parity and historical evidence | | 30 min | XS | Baseline inputs, outputs and approved scoring dispositions are pinned. |
| 7B.2 Remove retired evaluator and reports | | 40 min | S | Active scoring and reporting load with legacy imports blocked. |
| 7B.3 Verify replay and report parity | | 50 min | S | Frozen grades, exclusions, governance, paired populations and replay idempotence pass. |

## Scope and dependencies

**Blocked** pending passing 6R, separate retirement sign-off, accepted 7D and resolution of the saved-trace evaluation writer decision in the [cutover review](../../13-cutover-review.md). Work alongside 7A and 7C after 7D. Agree with 7A on shared records and fixtures and have the integration owner edit package and lock configuration. Follow the [migration map](../../05-migration.md) and [acceptance checks](../../04-acceptance.md). Hold for re-estimation if parity or writer implementation is still pending.

## 7B.1 Freeze parity and historical evidence

- [ ] Record the accepted manifest, restriction and scorer versions, parity outputs, artifact digests and historical release pin. Record each historical-only report with the exact inputs and revision needed to regenerate it.
- [ ] Reproduce the [phase 0 fixture](../../../tests/fixtures/replacement/baseline-0c.yaml) at its approved revision before withdrawing legacy-only assertions. Keep archived JSONL and [its result schema](../../../contracts/results.schema.json) versioned together. Inventory private locations in restricted storage and put public references in the handoff.

## 7B.2 Remove retired evaluator and reports

- [ ] Remove superseded [scoring modules](../../../src/pharma_eval/scoring/) and obsolete [records and transcript machinery](../../../src/pharma_eval/records.py) once shared consumers have moved. Coordinate the `pharma-score` command disposition and remove obsolete dependencies only after checking all callers.
- [ ] Preserve [native evaluation](../../../src/pharma_eval/evaluation/), [analysis](../../../src/pharma_eval/analysis.py), [reporting](../../../src/pharma_eval/reporting.py), benchmark-specific scoring rules and independent audits. Scan test fixture imports, subprocesses and historical trial scripts for retired evaluator paths.
- [ ] Review the approved single feedback writer and verify replay has one write path. Keep blind extraction inputs separate from key, arm, SQL and audit data. Confirm replay of saved evidence issues zero model or warehouse calls.

## 7B.3 Verify replay and report parity

- [ ] Run [replacement evaluation checks](../../../tests/pharma_eval/replacement/) for native accuracy, extraction failures, missing or stale audit, independent history, coverage, reporting and analysis. For the eight-run, nine-attempt fixture, verify six valid strict assessments and no feedback writes on a second replay. Verify a missing checkpoint or history row blocks publication and wrong-experiment or conflicting feedback is refused.
- [ ] Compare strict and lenient results, governance and route exceptions, B2 and B3 paired populations, historical sensitivity and separate G subsets. Check incomplete data remains visible and confirm the public report excludes private evidence.

## Acceptance and handoff

Supply 7R with baseline and current artifact identities, a field-level parity record, the feedback-writer decision, archived report references and zero-dispatch replay evidence. Hold if grades, provenance, eligibility, multiplicity or evidence differ without a recorded disposition. Keep archives intact. To investigate a failure, replay original results with the pinned historical evaluator and independent storage, then requalify the candidate.
