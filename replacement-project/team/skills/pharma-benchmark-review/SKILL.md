---
name: pharma-benchmark-review
description: Independently review a semantic-pharma LangGraph and MLflow replacement phase against its acceptance matrix, frozen fixtures, audit trail and rollback criteria.
---

Read the selected review row and checklist in replacement-project/03-delivery-plan.md. Identify the exact candidate, local edits, fixture versions and evidence available for inspection. Compare the diff to the agreed file ownership. Use 04-acceptance.md to select relevant checks.

- For A01–A06 reconstruct arm and principal, tool order, stop reason and identity across interruptions. Confirm the preflight runs before inference and resume refuses mismatched inputs.
- For A07–A11 inspect blind inputs, quote validation, planned case coverage and the join from attempts to traces, warehouse execution IDs and assessments. Look for a failed attempt followed by a success. Keep both attempts' evidence and count one eligible outcome. Repeated SQL text can represent different executions.
- For A12–A13 reconcile in-flight spend and finish order. Reproduce the included pairs and exclusions before comparing report totals. Keep the B2 and B3 decisions distinct.
- At retirement check downstream imports, the supported CLI and rollback evidence against 05-migration.md.

Read the author's conclusions last. Cite files or safe evidence for each finding. Classify each relevant check as passed, failed or unverified. Return accept, changes required or blocked. A missing mandatory artifact blocks acceptance. Never edit the tracker or initiate a live check.
