# DEMO · Internal walkthrough and approximate comparison

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| DEMO.1 Run the walkthrough | | 15 min | XS | Four scripted cases complete with zero billed and identical replay. |
| DEMO.2 Check saved Databricks results | | 20 min | XS | One comparable public answer is identified or marked unavailable. |
| DEMO.3 Check saved Snowflake results | | 20 min | XS | One comparable public answer is identified or marked unavailable. |
| DEMO.4 Compare like cases | | 25 min | XS | The table distinguishes observed values from missing or incomparable results. |
| DEMO.5 Share the takeaway | | 10 min | XS | A short internal summary names the sample size and limitations. |

## Scope and dependencies

Use the [existing offline demo](../14-setup-and-run.md) and authorized saved public results only. No new service calls or formal audit. Stop after DEMO.1 for a workflow demo. For a platform comparison, DEMO.2 and DEMO.3 can run in parallel. Fill owner cells when assigning work.

## DEMO.1 Run the walkthrough

- [ ] Run `uv run --locked replacement-project/run.py run`. Show the smoke response, pause, resume and identical replay. Open local MLflow if helpful. Keep raw traces private.
- [ ] Describe W as warehouse tools and K as tools plus knowledge. Identify the two questions and scripted responses. Treat the four cases as a demonstration of execution and scoring.

## DEMO.2 Check saved Databricks results

- [ ] Find an authorized saved answer to [public Q1](../../eval/questions/questions.yaml) for MARKET_ACCESS using W. Record the run date, data revision, model settings, tool set and whether it came from the replacement or the previous system.
- [ ] Capture available elapsed time, input and output tokens, observed app-level SQL calls and estimated cost. State what cost includes. If no matching record exists, mark unavailable and move on.

## DEMO.3 Check saved Snowflake results

- [ ] Apply the same criteria and check the Q1 table mapping and answer key. A role login or the December 16 S tool log provides no matching W answer.
- [ ] Record the same measurements when available. Exclude private rows and identifiers. Do not request an auditor account, export query history or rerun the tool check.

## DEMO.4 Compare like cases

- [ ] Compare only matched conditions. Use the [eight public facts](../../eval/b1_schemas/Q1.yaml) and their declared tolerances. Count supported matches out of eight, flag disputed facts and mark absent runs unavailable. Withhold a score for an unreadable answer or known access violation. Preserve unknown policy status. No formal strict score is required.
- [ ] Fill one row per platform. Keep unmeasured values blank or marked unknown. If models, snapshots, timing boundaries or cost coverage differ, state the difference and omit the affected ranking. Compare latency and cost only for like measurements.

| Platform | Source and date | Facts matched / 8 | Elapsed s | Input / output tokens | Observed SQL calls | Estimated USD | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Databricks | Pending | — | — | — | — | — | |
| Snowflake | Pending | — | — | — | — | — | |

## DEMO.5 Share the takeaway

- [ ] Write one observation, the number of matched cases and one limitation. Keep synthetic examples separate. A single Q1 pair supports an example of a difference, with no general winner or statistical claim.

## Acceptance and handoff

The operator can finish with the verified walkthrough and an explicit account of missing results. If a real comparison is still needed, identify the missing run and consult the [live limits](../12-pilot-decision.md). Do not start paid work from this checklist.
