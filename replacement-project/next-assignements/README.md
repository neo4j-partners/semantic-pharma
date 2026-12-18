# Run the replacement live on Databricks and Snowflake

> [!WARNING]
> **Stay on track. The goal is to run the new LangGraph agent against both live warehouses and compare the results in MLflow.** We simplified the evaluation process. Both live runs are still required.
>
> A synthetic walkthrough, a search for old answers or a single-platform result cannot complete this assignment. If a run is blocked, name the blocker, keep working on the other tasks and report the comparison as incomplete.

## What we want to learn

Can the same replacement agent answer the same business question on Azure Databricks and Snowflake? Show where the answers differ, how long each took and roughly what each cost. This is an internal, one-question comparison. Avoid claims about which platform is better overall.

Use [public Q1](../../eval/questions/questions.yaml#L16-L23) on both platforms.

> What is Lacrivia's market share by payer channel over the last 13 weeks, and how is it trending?

Use the same tested code and lock, data snapshot, MARKET_ACCESS role, warehouse-only tools (W), model revision, generation settings and limits. Verify the Snowflake table mapping and key because the source question lists Databricks. Keep the answer key out of the agent's inputs.

## What to do next

**Build the missing live path first.** The [current candidate command](../../src/pharma_eval/candidate.py) and `run.py run` use simulated services. Use them for smoke tests only. Adding credentials will not make them live.

1. **opopo** owns the shared LangGraph execution path, MLflow traces, spending checks and final comparison. Use native LangChain model integrations and standard structured output for blind extraction. Keep the agent's answer free-form. Avoid provider-specific wrappers and a second agent implementation.
2. **dbx and snow** work in parallel on the two read-only warehouse paths. Use Databricks AI Gateway for both platforms’ model calls. Test failure cases offline while resolving access, route and cost limits.
3. **opopo** runs the eligible platforms serially, Azure first, then Snowflake. Keep a separate trace for each actual attempt. Show both results in one table with facts matched out of eight, elapsed time, input and output tokens, observed SQL calls, estimated USD and any caveats.

[Active checklist](DEMO-internal-comparison.md) · [Assignment CSV](assignments.csv) · [Answers to questions 28–35](FUP-QUESTIONS.md#follow-up-questions-round-3)

## What we simplified

- **One operator can review the results.** No independent reviewer, auditor account, query-history export, December 22 capture or formal sign-off is required for the demo.
- **Use lightweight evidence.** Read the final answers, application traces and available usage records. A manual check against [the eight Q1 facts](../../eval/b1_schemas/Q1.yaml) is sufficient. Label estimates and unknowns. Leave the formal replay and policy checks intact.
- **Defer unrelated work.** Skip legacy result searches, connector upgrade experiments, release packaging and retirement. The [cutover backlog](CUTOVER.md) is parked. Only the active checklist and CSV drive this assignment.

## Spending and access still apply

**Paid dispatch is on hold until the live path and bounds are verified.** Continue implementation and offline tests now. Keep actual role checks, masking, row filters, read-only SQL and private traces. Follow the [existing limits](../12-pilot-decision.md). Databricks has $50 total including Gateway usage for both platforms. Snowflake has $50 total. Count earlier project use, setup, failures and shutdown. Skip unpriced operations. An approximate cost in the report does not relax the hard caps.

Use Sol for routine work. Reserve Astra for the most complex coding and architecture. Escalate unresolved scope, access or budget decisions to Ryan. A blocked report should say exactly what is missing, who owns it and what would allow the run.
