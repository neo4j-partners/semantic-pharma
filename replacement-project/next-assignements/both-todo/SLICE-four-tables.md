# SLICE · Prepare and verify the four-table Q1 dataset

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| SLICE.1 Freeze the four source files | | 30 min | XS | A repeatable selection verifies the four hashes and reproduces the entire DuckDB Q1 answer. |
| SLICE.2 Set up and load Azure Databricks | | 75 min | M | An isolated Azure target contains the four complete tables and the agent has read-only access. |
| SLICE.3 Set up and load Snowflake | | 75 min | M | An isolated Snowflake target contains the same four complete tables under the approved mapping. |
| SLICE.4 Validate both warehouses | | 45 min | S | Both targets match the four counts and the six-channel reference results under MARKET_ACCESS. |

## Scope and dependencies

Start with the [four-table contract](../README.md#the-first-test). Prefer verified tables in `pharma_demo` and `PHARMA_BENCH`. Ryan approved [dedicated readers and minimal grants](../questions/FUP-QUESTIONS.md#reader-identity) on these four tables and their parents. Verify content as the setup identity before adding grants, then validate parity as the dedicated readers. Use an authorized fresh deployment if reuse fails. Leave shared data, policies and pre-existing grants intact.

SLICE.2 and SLICE.3 can proceed in parallel after SLICE.1. Build and test the corresponding [agent connections](DEMO-internal-comparison.md) while access or cost checks are pending. Use existing platform accounts and approved compute where available. Identify missing resources, deployment authority and priced limits before creating anything. No full-stack deployment is required.

## SLICE.1 Freeze the four source files

- [ ] Select exactly these relative paths under `data/databricks/` from the seed 42 dataset. Keep all columns, dates, products and rows. Never upload the parent directories wholesale.

| Parquet path | Expected rows | Local bytes |
| --- | ---: | ---: |
| `raw_3p/rxt_wkly.parquet` | 259,059 | 610,695 |
| `biz/mkt_def_driver.parquet` | 12 | 1,700 |
| `core/product.parquet` | 12 | 1,899 |
| `ref/chnl.parquet` | 6 | 823 |

- [ ] If the generated files are missing, use the [existing generator](../../../src/pharma_data/cli.py) with seed 42 and a fresh local output folder. Select the four files before staging. Local generation may create additional files. Keep those out of both loads.
- [ ] Record the parent manifest hash, snapshot date, logical names, schema, row counts and individual content hashes in a separate four-file manifest. Compare with [contracts/tables.json](../../../contracts/tables.json) and [the Snowflake catalog](../../../eval/config/tables.snowflake.json) using the [existing content check](../../../src/pharma_load/content_hash.py). Preserve the full manifest and key. Byte sizes are informational.
- [ ] Run [Q1](../../../src/pharma_data/golden/questions.py#L98-L141) locally with only the four selected tables. Require an exact match to the committed [golden Q1 result](../../../eval/golden/golden_answers.json). Demonstrate refusal for a missing, altered or extra input. Pass the same verified selection to both builders.

## SLICE.2 Set up and load Azure Databricks

- [ ] dbx verifies the Azure target and setup authority. Prefer the approved benchmark warehouse if it matches the configured Azure workspace and cost limits. Never use shared warehouse `1ad956697a680c71`. Preview the exact objects and cost before writes. For a fresh load only, prepare an isolated namespace and four schemas. Use the [Databricks loader](../../../src/pharma_load/databricks_loader.py) where appropriate with the four-file selection.
- [ ] Verify matching existing tables or load each missing table once. Preserve dates, numeric types and product codes including leading zeros. On restart reuse only a verified matching load. Stop on conflicting existing objects. Never overwrite unrelated objects.
- [ ] Follow [answer 45](../questions/FUP-QUESTIONS.md#reader-identity) for reader creation and grant authority. Check effective access for the dedicated Azure principal, including inherited grants. Scope discovery and policy checks to the four tables. The [full governance script](../../../semantic/databricks/governance/40_governance.sql) targets tables outside this slice. Verify applicable controls and deny out-of-scope reads without weakening full-run preflight.

## SLICE.3 Set up and load Snowflake

- [ ] snow verifies the target account, setup authority and priced compute. For a fresh load only, prepare an isolated namespace and the same four schemas. Resolve physical names through the [warehouse mapping](../../../src/pharma_eval/warehouse_names.py). The source question names Databricks, so verify every referenced column before using the shared key.
- [ ] Reuse only verified matching tables. For missing tables, stage and load only the required files. [Full setup](../../../scripts/snowflake_setup.py) collects folders and checks a full manifest. Use an explicit selection and isolated staging so sibling files cannot enter the load. Match the source types and refuse duplicate loads or conflicting objects.
- [ ] Follow [answer 45](../questions/FUP-QUESTIONS.md#reader-identity) for reader creation and grant authority. Verify the physical role mapped to MARKET_ACCESS, no active secondary roles, effective read-only grants and the four-table discovery scope on each connection. Keep setup credentials out of the agent. Leave S, N, the auditor and full-dataset checks out of this W-only run. Preserve existing full-run checks.

## SLICE.4 Validate both warehouses

- [ ] Verify the four logical schemas, per-table row counts and key types on each warehouse. Use the dedicated read-only Q1 readers for validation. Record actual counts, mapped names and the snapshot identifier privately.
- [ ] Run the same deterministic reference calculation in each SQL dialect against the fixed window ending 2026-09-25. Compare all six channels, market prescription totals, 13-week shares, first and last four-week shares and trend directions to DuckDB at the reference rounding precision. Use the effective-dated market definition. Keep validation SQL, expected answers and results out of the agent context.
- [ ] Price and track validation as setup work, separately from the single agent task SQL submission. Stop on any mismatch and fix the data or mapping before inference. Never apply the informal one-point answer tolerance to excuse a load error.
- [ ] Record owned objects, cleanup steps and any continuing storage or compute cost. Release temporary staging and stop idle compute within the approved bounds. Keep the two validated datasets available for the matched attempts. Agree on bounded retention and cleanup before setup. Preserve all shared objects and only stop authorized, idle demo compute. See [answer 44](../questions/FUP-QUESTIONS.md#after-the-runs).

## Acceptance and handoff

Give DEMO.4 a single source revision, two validated target mappings, checks for each table and channel, access results and setup spend. A local match alone leaves live parity pending. Keep provisioning, loading and reference-query costs visible separately from the per-answer comparison.
