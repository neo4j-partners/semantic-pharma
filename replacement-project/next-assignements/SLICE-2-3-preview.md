# SLICE.2 and SLICE.3 setup preview, with the DEMO.2 and DEMO.3 bounds

Prepared December 18, 2026, by buq on `task/buq-demo2-demo3`. This is a paper preview. No login, SQL, model request, upload, grant or warehouse start was made for it. Prices come from the public rates already recorded in [09-dbx-readiness.md](../09-dbx-readiness.md) and [09-snow-readiness.md](../09-snow-readiness.md). Nothing here lifts the paid hold. Under [answer 42](FUP-QUESTIONS.md) opopo releases each priced step after its checks pass.

## Finding that needs a decision first

**Neither existing target can give MARKET_ACCESS a four-table view.** [Answer 38](FUP-QUESTIONS.md) says: if the effective principal can read unrelated objects, use an authorized isolated target instead, and never regrant shared assets to make them fit.

- **Azure.** [grants_pharma.sql](../../infra/databricks/sql/grants_pharma.sql) gives every role principal, `pharma-sp-market-access` included, `USE CATALOG, USE SCHEMA, SELECT` on the whole data catalog and `BROWSE` plus `EXECUTE` on the semantic catalog. A new isolated catalog does not change that. The same principal can still read all of `pharma_demo`.
- **Snowflake.** [snowflake_roles.sql](../../infra/snowflake/snowflake_roles.sql) grants `PHARMA_DATA_READER` to `MARKET_ACCESS`. That reader holds `SELECT` on all tables and future tables in seven `PHARMA_BENCH` schemas. A new database granted to `MARKET_ACCESS` leaves `PHARMA_BENCH` readable.

The DEMO.2 and DEMO.3 code refuses any statement outside the four tables before it is sent (`TableScope` in [demo.py](../../src/pharma_eval/warehouse/demo.py)). The answering model also sees only `run_sql` and the four-table schema under answer 36. Those are client controls. They do not change what the principal may read.

| Option | What it takes | Meets answer 38 |
| --- | --- | --- |
| **A. New isolated target and a new reader identity (recommended)** | Azure: a new catalog and a new service principal or group with `USE` and `SELECT` on the four tables only. Snowflake: a new database and a new role, for example `PHARMA_Q1_MARKET_ACCESS`, granted only to the four tables and the warehouse, held by a new service user or by the existing one. | Yes. It needs a new identity, which is a new resource. Escalate under answer 42. In code, the Snowflake role name would then differ from the `MARKET_ACCESS` persona. `snowflake_demo_backend` takes the role name from the `Role` value today, so option A needs a small, reviewed mapping change. |
| **B. New isolated target, existing MARKET_ACCESS identity** | Isolation comes from client controls only. | No. The principal can still read the shared data. |
| **C. Reuse `pharma_demo` or `PHARMA_BENCH`** | Verify the four hashes and counts and then use them. | No, for the same reason as B. |

The rest of this preview prices option A. Options B and C cost the same or less, because they create fewer objects.

## Objects per platform

Names in angle brackets are configuration. None of them is in generic code. Each value is recorded in the four-file manifest before any write.

### Azure Databricks (SLICE.2)

| Object | Proposed name | Created by | Owned by this run |
| --- | --- | --- | --- |
| Workspace | `azure-rk-knight` profile host | existing | no |
| SQL warehouse | candidate `581c0f2b3ff0030c` (answer 39) | existing | no, unless Q39 checks show project ownership |
| Catalog | `<q1_catalog>`, for example `pharma_q1_demo` | dbx | yes |
| Schemas | `raw_3p`, `biz`, `core`, `ref` | dbx | yes |
| Tables | `raw_3p.rxt_wkly`, `biz.mkt_def_driver`, `core.product`, `ref.chnl` | [Databricks loader](../../src/pharma_load/databricks_loader.py) with the four-file manifest | yes |
| Staging volume | `/Volumes/<q1_catalog>/<staging_schema>/load`, outside the four schemas | dbx | yes, disposable |
| Reader identity | new principal or group, option A | admin | yes |
| Grants | `USE CATALOG` on `<q1_catalog>`, `USE SCHEMA` on the four schemas, `SELECT` on the four tables, `CAN USE` on the warehouse | dbx | yes |

The staging volume sits in a fifth schema, so the reader identity gets no `USE SCHEMA` on it. `PHARMA_STAGING_VOLUME_PATH` must name the configured catalog, as [pharma_load/config.py](../../src/pharma_load/config.py) already checks.

### Snowflake (SLICE.3)

| Object | Proposed name | Created by | Owned by this run |
| --- | --- | --- | --- |
| Account | configured endpoint, AWS `us-west-2`, Standard Edition | existing | no |
| Warehouse | `PHARMA_BENCH_WH`, X-Small, `AUTO_SUSPEND = 60` | existing | no, but project-made by [snowflake_setup.py](../../scripts/snowflake_setup.py) |
| Database | `<q1_database>`, for example `PHARMA_Q1_DEMO` | snow | yes |
| Schemas | `RAW_3P`, `BIZ`, `CORE`, `REF` | snow | yes |
| Tables | `RAW_3P.RXT_WKLY`, `BIZ.MKT_DEF_DRIVER`, `CORE.PRODUCT`, `REF.CHNL`, names from [warehouse_names.py](../../src/pharma_eval/warehouse_names.py) | snow | yes |
| Stage | `<q1_database>.STAGING.LOAD`, internal, `FILE_FORMAT = (TYPE = PARQUET)` | snow | yes, disposable |
| Reader role | `PHARMA_Q1_MARKET_ACCESS`, option A | admin | yes |
| Grants | `USAGE` on the database and four schemas, `SELECT` on the four tables, `USAGE` on the warehouse. No future grants, no `STAGING`. | snow | yes |

The reader role's user keeps `DEFAULT_SECONDARY_ROLES = ()`. The demo backend still runs `USE SECONDARY ROLES NONE` and checks `CURRENT_ROLE()` and `CURRENT_SECONDARY_ROLES()` before the task statement.

## Q39 checks before any write

Each check is a metadata read through the vendor SDK or REST API. No text output is parsed.

**Azure**

1. The `azure-rk-knight` profile, read only through [databricks_profiles.py](../../src/pharma_settings/databricks_profiles.py), resolves to the expected workspace host.
2. The configured warehouse ID equals the ID inside the resolved HTTP path (`/sql/1.0/warehouses/<id>`). `databricks_demo_backend` refuses any mismatch and the shared warehouse `1ad956697a680c71` before connecting.
3. `warehouses.get` returns serverless, 2X-Small, one cluster minimum and maximum, and a known auto-stop. Record the owner and tags.
4. Project ownership and permitted use are recorded. If the warehouse is absent, mismatched, shared without permission or unbounded, pause the platform and send Ryan the proposed alternative and its maximum cost. No automatic creation.
5. Setup, SLICE.4 and DEMO.4 use the same verified host, path and warehouse.

**Snowflake**

1. The account locator and region match the configured endpoint.
2. `SHOW WAREHOUSES LIKE 'PHARMA_BENCH_WH'` reports X-Small, one cluster, `AUTO_SUSPEND = 60`, `AUTO_RESUME = TRUE` and no other user's running queries.
3. The edition is Standard, so the $2.00 per credit rate applies.
4. Setup runs as the admin role. The demo reader identity never holds setup credentials.

## Reuse or create

**Verify and reuse (answer 38).** Use an existing target only when all of these hold: target identity, permitted use, snapshot ID, four schemas, the four content hashes from SLICE.1, the four row counts (259,059, 12, 12 and 6), applicable controls, four-table isolation for the reader identity and passing SLICE.4 results. A prior deployment note is not enough. Under the finding above, only an isolated target made earlier under option A can pass. Stop on any conflicting object. Never overwrite, regrant or drop a shared asset.

**Create and load what is missing.** Create only the objects named above. Load each table once with the manifest types. Preserve dates, numeric types and leading zeros in product codes. On restart reuse only a load whose hash and count match. A conflicting existing object stops the step.

## Cost per step

Rates: Azure Premium Serverless SQL at $0.70 per DBU and 4 DBU per hour for 2X-Small, so **$2.80 per hour**. Snowflake X-Small at up to 1.35 credits per hour at $2.00, so **$2.70 per hour**, with a 60-second minimum per resume. Storage for about 615 KB is under one cent a month on either platform.

The Azure figures assume a demonstrated maximum window per step and add the full ten-minute auto-stop tail ($0.47) unless the step ends with a confirmed `warehouses.stop`. The Snowflake figures use the readiness assumption of 120 extra seconds per statement for start, idle and suspend, as if every statement resumed the warehouse. Each maximum includes a failed step and its shutdown.

| Step | Azure maximum additional cost | Snowflake maximum additional cost |
| --- | --- | --- |
| Q39 target checks, metadata only | $0 compute | $0 warehouse; cloud services unbounded |
| Reuse check: four counts and four hashes | one 15-minute window $0.70 + tail $0.47 = **$1.17** | 8 statements × 180 s = **$1.08** |
| Create and load: namespace, schemas, staging, upload, four loads, four counts | one 20-minute window $0.94 + tail $0.47 = **$1.41** | 4 `COPY INTO` + 4 counts, 8 × 180 s = **$1.08** |
| Grants and deny checks as the reader identity: 4 allowed, 2 refused | one 10-minute window $0.47 + tail $0.47 = **$0.94** | 6 statements × 180 s = **$0.81** |
| Cleanup: drop staging, stop compute | **$0** (Files API and `warehouses.stop`) | **$0** warehouse (`REMOVE`, `DROP STAGE`, `ALTER WAREHOUSE ... SUSPEND`) |
| **Setup total, create path** | **$2.35** | **$1.89** |

### SLICE.4 reference checks, budgeted separately

| Check | Azure | Snowflake |
| --- | --- | --- |
| Four counts, key types, one reference query for six channels, role check | one 15-minute window $0.70 + tail $0.47 = **$1.17** | 7 statements × 180 s = **$0.95** |

These are setup costs. They stay apart from the single DEMO.4 task submission.

### DEMO.4 per platform, for opopo's reservation

Under the round-4 limits each platform gets two answering requests, one SQL submission and zero extraction requests. At the readiness bound of **$1.27 per Opus request** (32,000 input tokens at the one-hour cache-write rate, 16,000 output tokens), the answering cost is **$2.54 per platform**, or **$5.08** for both legs on the Databricks ledger. Add **$0.70 + $0.47** for the Azure task window and **$0.135** for the one Snowflake task statement. Gateway logging and add-on meters are not yet priced, as 09-dbx-readiness.md records.

## Bounds the code enforces

| Bound | Where |
| --- | --- |
| One physical task SQL submission per platform. A second call raises `SubmissionSpentError` before any SQL is sent, whether caused by invalid SQL, a second tool call or a lost reply. | `OneSubmission` in demo.py |
| Reads limited to the four tables. Table functions, `RESULT_SCAN`, lateral views, non-query statements and more than one statement are refused before send. | `TableScope` in demo.py |
| Databricks driver resends off: urllib3 `total`, `connect`, `read`, `status`, `other` and `redirect` all 0, and any client other than Thrift refused. | `pin_no_resend` in demo.py |
| Snowflake connector resends off with `_no_retry`. A lost reply closes the session and ends the run. | `SnowflakeBackend` in [sql.py](../../src/pharma_eval/warehouse/sql.py) |
| Snowflake session runs as the one role with no secondary roles, checked before the task statement. A wrong principal is refused before sign-in. | `pin_session_role`, `snowflake_demo_backend` |
| Shared warehouse and a mismatched HTTP path refused before connecting. | `databricks_demo_backend` |
| Statement timeout and row limit | existing `STATEMENT_TIMEOUT` and `STATEMENT_TIMEOUT_IN_SECONDS`, `ROW_LIMIT` |
| Gateway: one route for both legs from a file, `max_completion_tokens`, request timeout, `max_retries=0`, no redirects, no proxy from the environment, refusal of another workspace host before any send. | `GatewayRoute`, `gateway_http_client`, `bind_gateway_model` in [gateway.py](../../src/pharma_eval/gateway.py) |
| Two answering requests and one tool | `thread_limit=2`, `single_tool=True` in [graph.py](../../src/pharma_eval/graph.py), wired by bldz |

## Bounds nothing enforces yet

1. **Input tokens per request.** The 32,000 figure is an assumption. No counting path is qualified.
2. **Gateway server-side limits.** Rate limits, budgets and logging on the route are unverified. Databricks calls its budget enforcement approximate.
3. **Azure warehouse runtime.** Auto-stop, size and cluster count are read, not enforced by the code. There is no published minimum charge per activation for SQL Serverless.
4. **Snowflake suspend time.** Suspension is checked about every 30 seconds with no deadline.
5. **Snowflake cloud services.** No source gives a maximum per request. A resource monitor cannot stop them.
6. **Snowflake duplicate statements.** With `_no_retry` the connector does not resend. Whether the server would deduplicate a resent request ID is unverified, and `_no_retry` is a private connector option.
7. **Databricks resend pin.** `pin_no_resend` sets fields on driver internals of `databricks-sql-connector` 4.9.0. A driver upgrade needs the same tests to pass again.

Model ID, served revision, Gateway host and request limits stay in the route file and the run configuration. None is fixed in code.

## Cleanup and retention (answer 44)

| Item | Owned | Authorized action | When | Max ongoing cost |
| --- | --- | --- | --- | --- |
| Azure staging volume and files | yes | drop after SLICE.4 passes | end of SLICE.4 | $0 after drop |
| Snowflake stage and staged files | yes | `REMOVE`, then `DROP STAGE` | end of SLICE.4 | $0 after drop |
| Four tables per platform | yes | keep through DEMO.5, then drop the catalog or database | retention end set by opopo before provisioning | under $0.01 a month |
| Reader identity and grants | yes, option A | revoke and remove with the target | same retention end | $0 |
| Azure warehouse | no | `warehouses.stop` only if Q39 shows project ownership and no other work needs it; otherwise let auto-stop run and count the tail | after each stage | $0.47 tail per activation |
| `PHARMA_BENCH_WH` | project-made | `ALTER WAREHOUSE ... SUSPEND` after each stage | after each stage | $0.045 minimum per resume |
| `pharma_demo`, `PHARMA_BENCH`, shared roles | no | none | never | none |

Without deletion authority, flag the retained objects and their cost to Ryan and leave them intact. Local manifests and results stay for reproducibility.
