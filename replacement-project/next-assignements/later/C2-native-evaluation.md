# C2 · Native evaluation

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| C2.1 Freeze fixture and eligible trace inputs | | 30 min | XS | The eight-run fixture yields nine attempts and six eligible trace-level scores. |
| C2.2 Make native evaluation the single writer | | 60 min | S | Eligible fresh final traces receive one validated native MLflow strict assessment each. |
| C2.3 Verify parity and replay exclusions | | 60 min | S | First publication matches reference results and second replay writes no assessments. |
| C2.4 Record provenance and recovery behavior | | 30 min | XS | Integrator receives assessment provenance, replay totals and a conflict recovery procedure. |

## Scope and dependencies

Pending. Start in wave 2 after B2 provides durable attempt records. D2 and E1 can proceed in parallel. Follow the [MLflow finding](../../13-cutover-review.md#5-mlflow-owns-evidence-but-the-application-still-runs-the-scorer). Reuse the domain logic in [scorers](../../../src/pharma_eval/evaluation/scorers.py), the saved-trace and assessment checks in [replay](../../../src/pharma_eval/evaluation/replay.py), and the [reference parity test](../../../tests/pharma_eval/replacement/verification/test_parity.py). This work covers fresh reconciled traces and preserves historical replay policy.

## C2.1 Freeze fixture and eligible trace inputs

- [ ] Capture the reference fixture's ordered run and attempt IDs, terminal trace IDs, key and dataset revision, manifest, value-support policy and expected eligibility. Record the six strict outcomes, paired and effort populations, and governance finding from the earlier failed attempt.
- [ ] Join B2 records, trace, checkpoint, ordered tool evidence, audit and independent history in a read-only step. Filter excluded runs before planning assessment writes. Keep key and policy context confined to evaluation and blind extraction inputs unchanged.

## C2.2 Make native evaluation the single writer

- [ ] Run native MLflow evaluation over the eligible saved final traces using the existing decorated scorer and domain scoring rules. Preserve experiment ownership, exact trace IDs and integer strict score semantics. Retain the provenance and evidence digest validation already used by replay.
- [ ] Use one exclusive evaluator per experiment. Keep manual feedback writing out of the fresh native evaluation path. Verify that trace-level assessment source, scope, validity, integer type and evidence match the expected record.
- [ ] Exercise the actual reference fixture through the publication entry point. Ensure the extraction receipt stays linked to the answering trace and that neither evaluator nor replay repeats inference or SQL.

## C2.3 Verify parity and replay exclusions

- [ ] Verify six new strict assessments across eight runs and nine attempts. Keep the successful retry's strict score and earlier governance violation. Keep unread, unsupported and otherwise excluded results unscored. Compare report values and trace IDs against the pinned reference.
- [ ] Reopen from disk and replay twice. Require unchanged assessment identities and counts and deterministic report output. Include existing historical quote-v1 records and new value-v2 provenance.
- [ ] Test wrong experiment, stale digest, missing trace, wrong split or key, duplicate assessment, span-level human feedback, boolean false masquerading as zero and interrupted evaluation. Missing or conflicting inputs stop before publication and retain existing feedback for review.

## C2.4 Record provenance and recovery behavior

- [ ] Hand over the scorer and writer configuration, fixture pins, eligibility counts and per-run differences. Document selective recovery with verified existing assessments if an evaluation only wrote a subset, or a stop with the conflicting identities if their provenance cannot be established.

## Acceptance and handoff

Planning allowance is 180 minutes. Require one writer, six verified scores, matching governance and eligibility, and zero additional assessments on replay. Stop on unexplained parity changes or conflicting feedback. Preserve the evidence and route the affected trace to reconciliation. Provide the integrator with offline commands and results before E2.
