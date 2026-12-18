# How to prove the replacement works

Use this as the acceptance record for the [delivery plan](03-delivery-plan.md). The [phase reviews](03-delivery-plan.md#phase-0--evaluate-the-replacement) record completed checks and open conditions. A passing framework demo proves only that one request completed. Release requires evidence that the experiment still measures the same thing.

## Establish the reference before changing behavior

Use a clean checkout of the selected baseline commit. The planning reference is `27a5815f`. Record the actual baseline commit, dependency lock, resolved prompts, tool schemas, plan and seed, dataset hash, layer versions, model and extractor settings. Compare each warehouse separately. Use synthetic or public examples in tests. Keep sealed keys, live rows, raw traces and identifiers in the approved private store.

Use three distinct comparisons.

| Comparison | Inputs | Acceptance rule |
|---|---|---|
| Scripted execution | Identical model replies, tool results, simulated errors and clock | Exact agreement on model-visible content, call order, role, evidence and stops. Ignore generated IDs and timings after checking the associations. |
| Scoring replay | Identical stored answers, extracted facts, statement history and expected results | Exact agreement on eligibility, counts, decisions, paired sets and rounded published results. Record intentional corrections separately. No warehouse queries or model calls. |
| Live pilot | Frozen questions, warehouse, roles, model settings, arm order and budget | Compare runs by question, arm and replicate. Review every changed verdict, missing statement and unexpected cost. A small pilot detects integration faults. It cannot establish statistical equivalence. |

For the live pilot, predeclare the comparison set, spend limit and acceptable differences in the experiment plan. A second generation of answers or a fresh blind extraction consumes model calls. Use the reference results already available when comparable. Keep both versions in separate experiments.

## First end-to-end test

Use one invented warehouse question with a numeric answer. Arm W calls a read-only tool. The tool returns the value 42 while the restricted audit artifact records the statement and principal. The model answers “The total is 42.” The blind extractor receives the scrubbed answer and a neutral numeric prompt. It supplies the value and a matching quote. Only the scorer sees the expected value.

| Change one input at a time | Required outcome |
|---|---|
| Correct value, permitted read, matching history | One scored attempt, strict score 1 and no policy break. |
| Same answer after a confirmed forbidden read | Strict score 0 and a policy break, even when every fact is right. |
| Quote absent after the permitted retry | Unread, excluded from scored tables, named in the report. |
| Unparseable SQL with no other confirmed policy break | Unchecked policy, no strict score. |
| Audit record removed | Stop publication and name the affected run. This intentionally closes a gap in the existing scorer. |
| Failure after the first query, followed by success | Two distinct attempts, one final result, and both attempts available for audit and cost reconciliation. |

## Structured output across models

Apply this test in 0A, 3B and 5B. Use two official chat integrations with recorded or simulated responses, including one for a locally runnable model. Exercise both framework strategies. No live model is required to validate the contract offline.

| Fixture | Expected evidence |
|---|---|
| The same numeric answer on both paths | One strict positional schema, one exported JSON Schema digest, identical validated value, quote, eligibility and score. Only model configuration and recorded strategy differ. |
| Extra field, missing position, numeric string in a numeric-only field or multiple structured replies | Reject the result. No regular expression, provider-specific parser or unrecorded schema repair. |
| Correct shape with a fabricated quote | Reject the quote independently of schema validation. Apply the frozen retry rule and preserve the failed evidence. |
| Invalid reply twice or infrastructure failure at every try | Match the [reference extractor](../src/pharma_eval/scoring/extract.py). Allow two extraction passes at most, each with up to three infrastructure tries. A failed validation after both passes is unread. Exhausted infrastructure attempts leave extraction outstanding. Count every consumed call once. |
| No native schema support and no usable tool calling | Reject that model configuration before dispatch. Never silently change the model or schema during a comparison. |

The scoring model gets a scrubbed answer and neutral prompts only. Keep the original free-form answer when comparing with historical runs. If the answering agent itself must emit structured facts in a future study, define a separate experiment so the required answer format cannot influence this comparison.

## Acceptance matrix

Use the existing tests below as sources of expected behavior. Recreate the assertions against native objects and saved evidence. The replacement test suite must run without importing retired modules.

| ID | Scenario | Pass condition | Reference tests |
|---|---|---|---|
| A01 | Arm isolation | Every supported arm gets exactly the agreed prompt, privileges and tools. G gets Genie only. Unsupported pairs stop before a model call. On Databricks, remove one deployed filter or mask and verify the preflight stops W-only and G-only runs too. Cover every principal. Snowflake N needs its own contract tests. | [Governance](../tests/pharma_eval/test_governance_check.py), [arms](../tests/pharma_eval/test_new_arms.py), [model view](../tests/pharma_eval/test_model_view.py) |
| A02 | Multiple calls in one turn | A scripted pair executes in model order, once each, with matching IDs. Verify actual execution order as well as returned order. Roles, purpose and warehouse come from trusted runtime context. | [Loop](../tests/pharma_eval/test_loop_runner.py), [tools](../tests/pharma_eval/test_tools.py) |
| A03 | Limits and isolation | Preserve the configured model-turn limit, SQL timeout, row and result size limits. Model input excludes audit-only metadata, credentials, answer keys and other attempts. Check traces and checkpoint storage separately. | [Tool contract](../contracts/tools.md), [SQL guard](../tests/pharma_eval/test_sql_guard.py) |
| A04 | Stops and retries | Exercise context overflow, cut-off, empty answer, turn limit, ordinary tool error, infra exhaustion and fatal refusal. Compare the final verdict, retry count, extraction eligibility and evidence retained before failure. | [Infra](../tests/pharma_eval/test_infra_runner.py), [scores](../tests/pharma_eval/test_scores_report.py) |
| A05 | Interruption and resume | Interrupt before a model call, after a query and after a completed trace. No completed case runs twice. If execution or spend is ambiguous, stop and reconcile it before another paid call. A new retry has a distinct attempt identity. | [Batch](../tests/pharma_eval/test_bench.py), [plan](../tests/pharma_eval/test_plan.py) |
| A06 | Dataset and release identity | Mismatched dataset, layer, role, plan, model, prompt, tool set or code version prevents resume. Check the dataset hash separately from the hash of the run manifest. A mismatched key prevents scoring. | [Manifest](../tests/pharma_eval/test_manifest.py), [holdout](../tests/pharma_eval/test_holdout_audit.py) |
| A07 | Blind extraction | Verify tool and layer names are scrubbed. The extractor sees neutral prompts and types, with no keys, arm identity or trace. Exercise invalid quotes, malformed output, false booleans and empty sets. | [Extraction](../tests/pharma_eval/test_extract.py) |
| A08 | Fact scoring | Check exact strings, product codes, absolute and relative tolerance boundaries, dates, sets, ordered lists and policy refusals. A wrong supporting fact changes fact score only where specified. Keep strict, lenient and historical scores separate. | [Comparison](../tests/pharma_eval/test_compare.py), [lenient rules](../tests/pharma_eval/test_lenient.py) |
| A09 | SQL evidence | Distinguish metadata lookups, reads, denied calls, mask exposure, sample rows, Genie-generated SQL and missing history. A confirmed break survives later errors. List unchecked calls and unattributed statements explicitly. | [Auditor](../tests/pharma_eval/test_auditor.py), [attribution](../tests/pharma_eval/test_audit_attribution.py) |
| A10 | Warehouse-specific behavior | Check Snowflake logical names, bound parameter forms and session isolation across retries. Reconcile actual history against statements. A non-S run using an S layer-reader session fails review. Test Genie history on Databricks separately. | [Sessions](../tests/pharma_eval/test_session_audit.py), [history](../tests/pharma_eval/test_audit_history.py), [Round 3 SF-033](../docs/plans/snowflake-round-three.md) |
| A11 | Coverage and scoring replay | Match the seeded schedule against attempts, traces, audits and assessments. Reject unexplained missing or duplicate results. Re-evaluating stored evidence with fixed extractions invokes neither the agent nor the extractor. | [Scoring CLI](../tests/pharma_eval/test_scoring_cli.py), [scoring](../tests/pharma_eval/test_scores_report.py) |
| A12 | Spending and run order | Compare exact seeded order and per-section stop decisions. Associate gateway records with the correct run, attempt and extractor. Account for failed and in-flight calls. Keep warehouse compute and fixed costs separate. | [Plan](../tests/pharma_eval/test_plan.py), [workers](../tests/pharma_eval/test_batch_workers.py), [cost](../tests/pharma_eval/test_cost_tier.py) |
| A13 | Paired analysis | Replay a fixed set with ties, missing arms, retries and an unscored run. Compare included question IDs, paired differences, interval endpoints, adjusted p-values and release decisions. | [Report](../tests/pharma_eval/test_scores_report.py), [analysis rules](../docs/benchmark-design.md) |

### Concurrent execution and historical analyses

- **A12 · B3 workers.** Use [the three-worker plan](../eval/plans/b3.yaml) and [the dry run](../eval/plans/b3-dry.yaml). Keep each question’s arms together in seeded order and at most one G attempt active. Handle results in finish order. On a load stop, admit no new work, retain all in-flight completions and require single-worker recovery. Check SQL timeouts, rate limits, stop counters and the per-resume reserve. The serial live pilot does not exercise this behavior.
- **A13 · B2.** Test the three strict differences D minus W, N minus W and D minus N. Reproduce the H2 decision using the 90% interval against the ±0.10 margin.
- **A13 · B3.** Freeze the six lenient-strict comparisons and retain strict sensitivity outside the Holm family. Test groups of four and five questions on opposite sides of the stratification threshold. Keep exhausted infrastructure failures in the score population and exclude them only for the specified timing, cost and context summaries. Treat the [separate 30-question G study](../eval/plans/b3-g.yaml) as its own schedule.
- **A13 · Snowflake.** Declare the W/K/S/N comparison family before the pilot. Do not silently substitute S for D in a historical hypothesis.

## Rules for interpreting results

- Start from the frozen schedule, including cases that generated no trace. A missing trace must never improve a denominator. Match the [last-attempt rule](../src/pharma_eval/scoring/scores.py) for the strict score. Report any earlier forbidden read in the all-attempt governance audit and retain all costs. A change to make an earlier violation override a later strict score requires a separate experiment decision.
- Keep unread facts, unchecked policy, confirmed violations and infrastructure losses distinguishable. Preserve the current exclusion of a question from paired comparisons when a required arm has no scored replicate for the section. Publish the excluded IDs and reasons.
- Group replicates by question before averaging. The reference analysis uses 10,000 paired percentile resamples with seed `298895000`, the same question draws across arms, and Holm adjustment for the declared comparison family. Preserve stratification where the plan specifies it. Pin the resampling order and quantile convention. Match the [reference report](../src/pharma_eval/scoring/report.py) on fixed inputs before changing libraries.
- Retain the applicable G1–G6 decisions covering infrastructure stops, planned coverage, extraction, smoke cost, leakage and manifest integrity. Keep the separate audit completeness check explicit. A migration never silently changes the statistical family or authorizes a new scoring policy.

## Review record

For each release candidate, save one review record with the two commit IDs, environment lock hashes, experiment IDs, checks A01–A13 with evidence locations, any intentional differences, spend, reviewer and decision. Link to restricted evidence by opaque ID. Keep question text, answers and raw SQL out of the public review record.

**Release only when** every applicable offline check passes, the pilot has a recorded outcome, unexplained differences are resolved and the [rollback procedure](05-migration.md) has been rehearsed. A deferred warehouse pairing remains disabled and clearly marked. A four-arm Snowflake release requires all four arms.
