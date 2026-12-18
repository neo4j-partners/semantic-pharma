# Internal demo and approximate comparison

**Run the existing demo now.** One operator can show the LangGraph workflow and MLflow results without a platform login, independent reviewer or query-history export. From the repository root, run `uv run --locked replacement-project/run.py run`. To inspect traces, run `uv run --locked replacement-project/run.py ui` and open [local MLflow](http://127.0.0.1:5050).

The offline example asks two invented questions twice, once with warehouse tools alone (W) and once with tools plus knowledge (K). The answers are scripted. The latest rehearsal completed four cases, billed $0 and reproduced the same report on replay. Both configurations passed 2 of 2 scripted cases. That checks the workflow. It tells us nothing about which warehouse is faster or more accurate.

## One assignment

[DEMO · Prepare the comparison](DEMO-internal-comparison.md) · [Five rows for the tracker](assignments.csv) · [Setup guide](../14-setup-and-run.md)

Allow **90 person-minutes** for a walkthrough and a first comparison using available results. Stop after the walkthrough if that meets the need. No code migration, connector upgrade, auditor credentials, separate review meeting or December 22 capture is required.

1. **opopo** runs the demo, selects the comparison and writes the result. One person can do the whole task.
2. **dbx and snow** can look for comparable saved public Q1 answers in parallel. Use the same question, data snapshot, role, tools and scoring rules. Distinguish historical runs from the replacement. The December 16 Snowflake S tool log cannot substitute for an answering run.
3. **opopo** shows a small table of observed results. Label each row synthetic, saved or live. Show missing measurements explicitly. With no comparable pair, report the available result and leave the comparison open.

Use Sol for the demo. Record progress in the task file. No launcher or `team-review` step is needed. Escalate scope or spending changes to Ryan.

## If live results are needed

The [current command](../../src/pharma_eval/candidate.py) is synthetic only. A live run still needs a bounded execution path and confirmed pricing. The 90-minute estimate excludes building that path or generating new results. Neither platform is cleared for paid dispatch today.

- Keep public Q1, MARKET_ACCESS and W for a shared comparison. Preserve read-only access, actual role checks, masking, filters and private handling of raw outputs. Use application traces for observed calls and standard usage records for costs. Leave unverified policy status unknown.
- Use the [existing cost and call limits](../12-pilot-decision.md). Retain $50 total for Databricks including Gateway calls from both platforms, $50 total for Snowflake and no additional paid services. Skip unpriced work. Estimated reporting never increases the spending limits.
- Use a descriptive fact count for an informal result. The [formal replay path](../../src/pharma_eval/evaluation/replay.py) still requires verified history. Keep it intact. Never invent history, record a clean policy verdict without evidence or publish a demo as a release benchmark.

The [original 27-task plan](CUTOVER.md) and [its CSV](cutover-assignments.csv) remain available for a future cutover. They are outside the active demo scope.
