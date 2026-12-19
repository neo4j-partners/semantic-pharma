# 4F · Qualify Snowflake N

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| 4F.1 Verify upstream prerequisites | | 15 min | XS | Accepted contract, graph and 4C evidence are pinned to the candidate. |
| 4F.2 Verify paired tool and snapshot behavior | | 30 min | XS | Paired evidence covers the five tools and rejects absent or wrong-warehouse snapshots. |
| 4F.3 Record qualification and pilot boundaries | | 15 min | XS | The disposition records remaining gates, graph recovery and per-role coverage. |

## Scope and dependencies

Blocked. Begin the 60-minute qualification review after 4C and after R3-02, SF-020a/b, SF-021 and SF-032 have deliverables available. The allowance covers qualification of completed upstream work. See the [qualification record](../../11-snow-qualification.md), [Round 3 plan](../../../docs/plans/snowflake-round-three.md) and [public W decision](../../12-pilot-decision.md). W admission is independent. Keep Snowflake N and the four-arm pilot disabled while the prerequisites remain open.

## 4F.1 Verify upstream prerequisites

- [ ] Verify SF-033 acceptance with the recorded R3-06 fixture. Obtain the maintainer-approved R3-02 contract with exactly five mapping tools and a decision on P2's mapping-only output versus S's measure or certified SQL description.
- [ ] Inspect SF-020a/b evidence for build, reset, check and snapshot using the same native catalog and mapping-only knowledge. Require a recorded graph hash tied to those inputs. Inspect every emitted property for stored SQL and warehouse rows. The [current builder](../../../src/pharma_semantic/neo4j/build.py) and [native inputs](../../../src/pharma_semantic/shared/native.py) identify the paths the upstream work must cover.

## 4F.2 Verify paired tool and snapshot behavior

- [ ] Exercise SF-021 context, description, join, reference and policy in SF-032 against S, using the agreed P2 comparison. Compare P1 knowledge keys, mapped tables and columns for P3/P5/P6 against S's reads, and P4/P7/P8 contract outputs. Verify Snowflake dialect and absence of SQL or warehouse rows in N outputs.
- [ ] Pass the expected warehouse and digest, then substitute a missing snapshot, stale hash and Databricks graph. Require rejection before any model call. Extend the [existing exclusion test](../../../tests/pharma_eval/replacement/sf_history/test_qualification.py) only when the upstream inputs qualify. Verify [Databricks N](../../../src/pharma_eval/tools/neo4j.py) still exposes its approved tool set.
- [ ] Verify the manifest, offline W/K/S/N rehearsal and per-role tool evidence identify the same graph, platform and catalog. Record the discrepancy and keep the gate closed if any output or role differs from the approved contract.

## 4F.3 Record qualification and pilot boundaries

- [ ] Check independent R3-10 through R3-14 acceptance before any S comparison, including saved metric and certified answers, five truncated groups, catalog differences and role access.
- [ ] Record the graph isolation option or restoration procedure and the frozen graph, contract, role and test evidence. Escalate unresolved P2 decisions to the maintainer with the affected comparison case.
- [ ] Record the resulting qualification status in the handoff. The [cost and admission rules](../../12-pilot-decision.md) govern any subsequent live pilot.

## Acceptance and handoff

Deliver the evidence index and explicit pass or hold to the integrator. Stop before enabling N if a prerequisite, paired result, snapshot or role check is missing. Preserve the last known graph and gate status. Investigate against a separate identified snapshot, restore via the approved graph recovery procedure if needed, and repeat offline qualification against the corrected frozen inputs. A qualification result alone authorizes no live operation.
