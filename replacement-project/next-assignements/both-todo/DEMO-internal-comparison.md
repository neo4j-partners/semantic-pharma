# DEMO · Compare the live replacement on two warehouses

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| DEMO.1 Build the shared live path | | 120 min | M | One LangGraph workflow can target either warehouse and log the answering attempt to MLflow. |
| DEMO.2 Connect Azure Databricks | | 120 min | M | The Azure W path and shared Gateway settings pass focused offline checks. |
| DEMO.3 Connect Snowflake | | 120 min | M | The Snowflake W path verifies Q1 mapping and session roles in offline checks. |
| DEMO.4 Check limits and run both platforms | | 120 min | M | Two live replacement attempts produce usable Q1 answers and separate traces under the agreed limits. |
| DEMO.5 Compare the live results | | 45 min | S | Both rows are traceable to the matched live runs and the summary states the limitations. |

## Scope and dependencies

Follow the [active direction](../README.md). After [SLICE.1](SLICE-four-tables.md) freezes the four complete inputs, develop DEMO.1–3 alongside the two warehouse setups. Support empty targets and verified reuse as described in [SLICE](SLICE-four-tables.md). Each platform's DEMO.4 leg requires that platform's SLICE.4 validation. Each platform runs on its own, and neither leg waits for the other leg's results or log. The agent's tool is the only scope boundary. `TableScope`, `sql_guard` and `SemanticFence` limit the agent to SELECT on the four Q1 tables. No step audits the reader's grants, and no exception rows exist. See [Q16](../questions/more-questions.md#q16-the-step-h-audit-refused-303-extra-rows-the-snowflake-reader-can-reach-through-public-approve-them). Snowflake is paused after its code cleanup until Ryan sets new priorities. Use these times as initial work estimates. Re-estimate unresolved implementation work before dispatch. The previous 90-minute walkthrough estimate is obsolete. No formal auditor or release review is required.

## DEMO.1 Build the shared live path

- [ ] opopo owns the shared [candidate entry point](../../../src/pharma_eval/candidate.py). Keep the synthetic default separate. Add an explicit live selection for one warehouse at a time. Use the existing LangGraph workflow, W tools, native LangChain configuration and MLflow tracing. Share the same code across both platforms. Limit discovery, prompts and permitted reads to the four mapped tables. Do not include reference SQL, results or answer keys in the model context.
- [ ] Record a common case ID, platform, code and lock, data revision, model settings, answer, elapsed time, available token usage, observed SQL calls and estimated cost. Keep raw inputs and traces private. Use a private local MLflow comparison experiment for both traces. Document how to open that store. Label this run as manually scored, with zero extraction calls. Leave the formal extractor and replay requirements intact. Keep keys out of model inputs.
- [ ] Supply equivalent four-table metadata in the initial prompt. Bind the demo to one read-only `run_sql` call, followed by the final answer. Disable discovery and samples, including `sample_rows=0` at tool composition. Test that invalid SQL, an extra tool request or a lost reply cannot trigger another submission. See [answers 36–37](../questions/FUP-QUESTIONS.md#call-limits-versus-the-agent-loop).
- [ ] Use simulated services to check routing and failure handling. A simulation cannot satisfy DEMO.4. Document the actual live invocation once implemented.

## DEMO.2 Connect Azure Databricks

- [ ] dbx owns the Azure W path and [Gateway configuration](../../../src/pharma_eval/gateway.py) shared by both runs. Verify the Azure workspace, calling identity, model support and generation settings. Qualify the answering route in [answer 40](../questions/FUP-QUESTIONS.md#targets-and-models) before using it on both platforms. Use the isolated SLICE.2 target. Verify applicable governance, masking, row filters and read-only SQL. Test that the agent's tool refuses any read outside the four tables.
- [ ] Test that an invalid target, failed preflight, redirect or retry cannot silently issue another paid request. Report enforceable usage and compute bounds or identify the missing bound. No independent SQL history collector is needed.

## DEMO.3 Connect Snowflake

- [ ] snow owns the [Snowflake path](../../../src/pharma_eval/warehouse/sql.py). Use the isolated SLICE.3 target. Confirm the [public Q1](../../../eval/questions/questions.yaml#L16-L23) mappings, data snapshot and eight reference facts. Test the [Q1-only MARKET_ACCESS mapping](../questions/FUP-QUESTIONS.md#reader-identity) at composition and on reconnect, no active secondary roles, read-only W access through the tool and session cleanup. Exclude the S layer and auditor account.
- [ ] Test wrong-role refusal, statement limits and cleanup with simulated connections. Identify the maximum setup, compute, cloud services and shutdown costs or flag the unknowns. No EC2 archive search or S tool rerun is needed.

## DEMO.4 Check limits and run both platforms

- [ ] Check the [warehouse validation results](SLICE-four-tables.md#slice4-validate-both-warehouses). Each target must match the snapshot, counts and reference results before its own agent call. Record the initial setup and validation spend separately.
- [ ] opopo uses a clean integration revision and the same committed lock for both targets. Check the [spending and call limits](../../12-pilot-decision.md) against prior spend, remaining headroom and the maximum new charge. Keep automatic retries and redirects off. Test the stop conditions before paid work. Follow [answers 41–42](../questions/FUP-QUESTIONS.md#money-and-approvals) for prior spend, reservations and authority.
- [ ] When a platform is eligible, run the public Q1 on it with MARKET_ACCESS and W. Each platform runs on its own, in either order. Use one worker, one attempt per platform, at most one physical task SQL submission, two answering requests and zero extraction requests per platform. Preserve charges for failures and stop on ambiguous spend.
- [ ] If either leg is blocked, record which check failed, who owns it and the next action. Keep the comparison incomplete. Preserve any completed attempt and avoid duplicate charges.

## DEMO.5 Compare the live results

- [ ] Check the [six shares and two trends](../../../eval/b1_schemas/Q1.yaml) by hand using [answer 32](../questions/FUP-QUESTIONS.md#scoring-and-setup). Use the same timing and cost coverage for both rows. Mark unavailable measurements unknown. Keep the informal count separate from formal strict scores.
- [ ] Show the two live answers and local MLflow trace references privately. Label the comparison “W with schema supplied”. Summarize one observation and one limitation. State that a single question on a four-table catalog does not establish a general winner. Keep setup costs and validation time separate from answering costs and latency.

| Platform | Live run date | Manual Q1 / 8 | Elapsed s | Input / output tokens | Observed SQL calls | Estimated USD | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Azure Databricks | Pending | — | — | — | — | — | |
| Snowflake | Pending | — | — | — | — | — | |

- [ ] Apply the [cleanup plan](../questions/FUP-QUESTIONS.md#after-the-runs) on success or failure. Keep the private comparison report and account for any retained storage.

## Acceptance and handoff

Complete only with both matched live replacement results and their comparison. Leave formal replay checks unchanged. Never infer a clean policy verdict from absent history. Historical results, scripted tests and one-platform reports cannot close this task. Expand the dataset only after this milestone succeeds.
