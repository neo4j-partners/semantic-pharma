# First milestone · Four tables, one question, two live warehouses

> [!WARNING]
> **Stay on track. Support empty targets. Load or verify the same four complete tables in Azure Databricks and Snowflake, then run the new LangGraph agent live on both. Compare the results in MLflow.**
>
> Reduce scope by selecting tables. Keep every row, including competing products and all payer channels. A local DuckDB check, scripted responses, historical answers or a single live platform cannot complete the comparison.

## The first test

Ask [public Q1](../../eval/questions/questions.yaml#L16-L23) as MARKET_ACCESS using warehouse tools only (W).

> What is Lacrivia's market share by payer channel over the last 13 weeks, and how is it trending?

| Logical table | Rows | Purpose |
| --- | ---: | --- |
| `raw_3p.rxt_wkly` | 259,059 | Weekly prescriptions across products and channels |
| `biz.mkt_def_driver` | 12 | Which products count toward the market on each date |
| `core.product` | 12 | Which products belong to Lacrivia |
| `ref.chnl` | 6 | Payer channel labels |
| **Total** | **259,089** | **615,117 bytes of local Parquet files** |

The seed 42 snapshot is dated 2026-09-30. The last complete week ends 2026-09-25. The four files matched the committed [source](../../contracts/tables.json) and [Snowflake](../../eval/config/tables.snowflake.json) row counts and content hashes locally. Running the [reference calculation](../../src/pharma_data/golden/questions.py#L98-L141) in DuckDB with only these tables reproduced the [Q1 answer](../../eval/golden/golden_answers.json) exactly. **Both targets still need verification and live runs.** Reuse a permitted existing load only if its content, access isolation and reference results match.

## Work in order

**Reader access approved.** Prefer verified existing tables on each platform. Ryan approved a dedicated Azure service principal and a restricted Snowflake role for the run user, with read access to only the four tables and necessary parent access. Keep existing readers and grants unchanged. Follow [answer 45](FUP-QUESTIONS.md#reader-identity) for the exact scope and cleanup. Paid work still requires the checks below.

| Step | Assignment | Finish when |
| --- | --- | --- |
| 1 | [SLICE.1 · Prepare the data](SLICE-four-tables.md) | Done. bldz froze the four-file input list and verified the local answer. Integrated in 63bd8d0a. |
| 2 | [SLICE.2–3 · Prepare both warehouses](SLICE-four-tables.md) and [DEMO.1–3 · Build the live path](DEMO-internal-comparison.md) | DEMO.1–3 done offline and integrated through 57059cce. Ryan asked arq on 2026-12-18 to fan out the rest. arq releases each paid stage after rvq reviews the previous one. Stage A, read-only checks: both accepted by rvq ($0, nothing shared changed, tables reused on both platforms). Ryan answered Q9-Q13 on 2026-12-19: round budget $25 Databricks with Gateway and $10 Snowflake, prior spend not needed; Q10 (a)+(c), Q12 (a), Q13 (a1). Integrated offline work: item 7 (Snowflake 390112 stop for the demo reader), name binding, the endpoint rewrite, the reader scope in the run record, and the UC grant read and warehouse checks (through 652d0bc3), each accepted by rvq. Also integrated through 7d52eba0: the warehouse table hash, the round ledger reads committed_micros and open_services, and the real reader checks wired into --live. Round ledger: one shared ledger at runs-local/demo-round/ledger.sqlite, made by arq on 2026-12-19, $0 charged. Snowflake Stage B script accepted by rvq and integrated through 4788d00e. Now: the Snowflake leg goes first. Step a is released alone ($1.08 bound, one attempt). The slice folder is frozen offline to runs-local/demo-round/q1-slice first. Steps b and c each wait for their own release. Nothing live yet. The Azure Stage B script is accepted by rvq and integrated through 1904c949; it runs after the Snowflake leg settles. Ryan routed live jobs to runner agents: dbx runs Databricks and snow runs Snowflake, each writing its log to runs-local/demo-round/. The two legs run one at a time; the second starts only after rvq reads the first leg's log. Step a is held on Q14: Ryan adds a neutral Snowflake sign-in entry and confirms its direct roles. Ryan asked arq to script the sign-in entry; the alias was made, but the $0 roles check timed out on a browser sign-in (Q14 update). Q14 answer (a): Ryan runs each Snowflake sign-in step himself. After the Q15 grants, his $0 roles check passed with all three roles held directly. The SHOW GRANTS TO ROLE PHARMA_DEPLOYER read showed USAGE but not OPERATE on PHARMA_BENCH_WH, which step a needs to suspend the warehouse. Ryan granted OPERATE; rvq checked all 9 warehouse grant rows (only OPERATE was new). Step a ran live on 2026-12-19 06:11Z: exit 0, settled at the $1.08 bound, accepted by rvq. Gap noted: the warehouse state before step a was not captured; step b's precheck requires SUSPENDED strictly. Next: step b ($0, reader user PHARMA_Q1_SVC with a new key pair), then step h, then step c. The SLICE.4 Snowflake reader check in candidate.py, with eval/config/principals-demo.yaml, is integrated as e3f2d2e5..24e5800d; rvq found it identical to the reviewed commits, and 324 related tests pass. Q10 (c) range 1 is integrated as 6a0f806f and step h as 0ee67e1f, both accepted by rvq. Step h's live read ($0, reader) waits for release after step b settles; its first run is expected to exit 3 on the 16 role rows. Browser timeout for the operator session integrated as 12513f31; it does not bound a SAML sign-in, so Ryan stays at the browser and an exit 124 is settled by arq at the full bound after rvq reads it. The CREDENTIAL read (F1 (a)) is accepted by rvq and integrated as d21f5321. The accepted rows (Q10 (a) 246, Q12 (a) 11, Q13 (a1) 25 endpoints) are accepted and integrated as 9b466d2c. Snowflake SLICE.4 stops on the 16 role rows until Q10 (c) is built and Ryan approves the expanded rows. Offline next: buq fills the exception lists, then the Snowflake grant read with the Q10 (c) role-expansion check. |
| 3 | [SLICE.4 · Validate parity](SLICE-four-tables.md) | Both warehouses match the expected counts and reproduce the Q1 reference results before inference. |
| 4 | [DEMO.4–5 · Run and compare](DEMO-internal-comparison.md) | Run Azure first, then Snowflake. Report both live answers, facts matched out of eight, latency, tokens, observed SQL calls and approximate cost. |

[Active assignment CSV](assignments.csv) · [Operating decisions 36–44](FUP-QUESTIONS.md#follow-up-questions-round-4) · [Reader access and target choice, answer 45](FUP-QUESTIONS.md#reader-identity) · [Spending limits](../12-pilot-decision.md)

Initial estimate is **12 h 30 min of effort** across setup and validation (3 h 45 min) and the live workflow (8 h 45 min). These estimates exclude waiting for access or cost information. Use Sol for routine work and reserve Astra for the most complex coding and architecture. Record progress in the two active task files.

## Keep the comparison simple

- Supply the four-table schema up front. Allow one read-only SQL tool call, no discovery or samples, then one final answer. Keep the two-request ceiling. Label the result “W with schema supplied”.
- Use the same tested code, lock, answering model revision, settings, timing boundaries and data on both platforms. Use Databricks AI Gateway for both. Keep the agent's answer free-form and the answer key private. Use the existing [offline command](../14-setup-and-run.md) for smoke tests only. The [candidate](../../src/pharma_eval/candidate.py) still needs a live mode.
- Use local open-source MLflow for both live traces. Skip automated extraction for this comparison. One operator compares the answers manually against [eight public facts](../../eval/b1_schemas/Q1.yaml). No independent auditor, query-history export, statistical study or formal release review is required. This tests SQL generation and interpretation on a supplied schema. It does not measure table discovery.
- **Expand only after the matched comparison.** Add the next business question and only its required tables. Defer the full 43-table load, Neo4j, Fabric, Genie, semantic layers, broad campaigns and the [cutover backlog](CUTOVER.md).

## Before any paid work

opopo releases in-scope steps once access, prior spend and maximum costs are verified and reserved. Paid setup and execution stay on hold until then. Continue offline work now. Use separate setup and read-only agent identities. Keep applicable masking, filters and role checks. Budget for creation, staging, storage, loading, validation, inference, failures and shutdown. The cumulative limits remain **$50 Databricks including Gateway for both runs** and **$50 Snowflake**. Skip unpriced work. If a step is blocked, name the blocker, owner and next action. Continue independent work and leave the comparison incomplete.
