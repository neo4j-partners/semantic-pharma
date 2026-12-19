# SLICE.2 and SLICE.3 setup preview, with the DEMO.2 and DEMO.3 bounds

Prepared December 18, 2026, by buq on `task/buq-demo2-demo3`. This is a paper preview. No login, SQL, model request, upload, grant or warehouse start was made for it. Prices come from the public rates already recorded in [09-dbx-readiness.md](../../09-dbx-readiness.md) and [09-snow-readiness.md](../../09-snow-readiness.md). Nothing here lifts the paid hold. Under [answer 42](../questions/FUP-QUESTIONS.md) opopo releases each priced step after its checks pass.

## Isolation plan: option A, approved in Q45

**The existing reader identities cannot give MARKET_ACCESS a four-table view.** [Answer 38](../questions/FUP-QUESTIONS.md) says: if the effective principal can read unrelated objects, use an authorized isolated target instead, and never regrant shared assets to make them fit.

- **Azure.** [grants_pharma.sql](../../../infra/databricks/sql/grants_pharma.sql) gives every role principal, `pharma-sp-market-access` included, `USE CATALOG, USE SCHEMA, SELECT` on the whole data catalog and `BROWSE` plus `EXECUTE` on the semantic catalog. A new isolated catalog does not change that. The same principal can still read all of `pharma_demo`.
- **Snowflake.** [snowflake_roles.sql](../../../infra/snowflake/snowflake_roles.sql) grants `PHARMA_DATA_READER` to `MARKET_ACCESS`. That reader holds `SELECT` on all tables and future tables in seven `PHARMA_BENCH` schemas. A new database granted to `MARKET_ACCESS` leaves `PHARMA_BENCH` readable.

**The coordinator chose option A:** a new isolated target plus a new reader identity on each platform that can read only the four tables. The new identities are a new resource outside approved scope, so under [answer 42](../questions/FUP-QUESTIONS.md) they go to Ryan as question 45. **Ryan approved both readers and the minimal grants on 2026-12-18 (answer 45).** Every identity step below is cleared for Stage B once arq releases it.

**TableScope stays as a second layer.** The DEMO.2 and DEMO.3 code refuses any statement outside the four tables before it is sent (`TableScope` in [demo.py](../../../src/pharma_eval/warehouse/demo.py)), and the answering model sees only `run_sql` and the four-table schema under answer 36. These client controls back up the grants. They never replace them. TableScope is defense in depth, not the boundary: a statement that names no table, such as `SELECT current_metastore()` or Snowflake `SELECT GET_DDL('database', 'OTHER_DB')`, passes it. The reader identity's grants are the boundary.

**The code already supports option A on Snowflake.** `snowflake_demo_backend(endpoint, Role.MARKET_ACCESS, run_role="PHARMA_Q1_MARKET_ACCESS")` signs in with the reader role, refuses credentials that name another Snowflake role before sign-in, and checks `CURRENT_ROLE()` against the reader role. Without `run_role` the behavior is unchanged: the run role is `MARKET_ACCESS`. On Azure the reader identity is simply the OAuth client the run is given.

## Objects per platform

Names in angle brackets are configuration. None of them is in generic code. Each value is recorded in the four-file manifest before any write.

### Azure Databricks (SLICE.2)

| Object | Proposed name | Created by | Owned by this run |
| --- | --- | --- | --- |
| Workspace | `azure-rk-knight` profile host | existing | no |
| SQL warehouse | candidate `581c0f2b3ff0030c` (answer 39) | existing | no, unless Q39 checks show project ownership |
| Catalog | `<q1_catalog>`, for example `pharma_q1_demo` | dbx | yes |
| Schemas | `raw_3p`, `biz`, `core`, `ref` | dbx | yes |
| Tables | `raw_3p.rxt_wkly`, `biz.mkt_def_driver`, `core.product`, `ref.chnl` | [Databricks loader](../../../src/pharma_load/databricks_loader.py) with the four-file manifest | yes |
| Staging volume | `/Volumes/<q1_catalog>/<staging_schema>/load`, outside the four schemas | dbx | yes, disposable |
| Reader identity, **approved in Q45** | new service principal, for example `pharma-sp-q1-market-access`, with its own OAuth secret. No group membership added by the project; the automatic `users` and `account users` memberships remain, covered by answer 12 and the SLICE.4 grant and warehouse checks. No entitlements beyond SQL access. | workspace admin | yes |
| Reader grants, **approved in Q45** | `USE CATALOG` on `<q1_catalog>`, `USE SCHEMA` on the four schemas, `SELECT` on the four tables, `CAN USE` on the warehouse. Nothing on `pharma_demo` or the semantic catalog. | dbx | yes |

The staging volume sits in a fifth schema, so the reader identity gets no `USE SCHEMA` on it. Before the run, a check as the reader identity lists its visible catalogs and tables through the Unity Catalog API and must find only `<q1_catalog>` and the four tables. `PHARMA_STAGING_VOLUME_PATH` must name the configured catalog, as [pharma_load/config.py](../../../src/pharma_load/config.py) already checks.

The run signs in as the new service principal through configuration alone, with no code change. `databricks_demo_backend` signs in with the MARKET_ACCESS principal's `databricks` block in `principals.yaml`. That block names the env keys for the OAuth client id and secret (today `PHARMA_DBX_MARKET_ACCESS_CLIENT_ID` and `PHARMA_DBX_MARKET_ACCESS_CLIENT_SECRET`). For the run, either set those keys to the new principal's values, or load a demo copy of `principals.yaml` whose MARKET_ACCESS block names new keys. The run configuration also names the reader's application id, which is not a secret, as `reader_application_id`. Before any SQL session opens, `databricks_demo_backend` reads who signed in through the Databricks SDK (`current_user.me()`, a workspace REST read with no warehouse compute and no SQL submission) and ends the run unless the application id matches. A wrong env value, such as the broad `pharma-sp-market-access`, therefore stops the run, the same way the Snowflake role check does. The visibility check above also runs with the same principal configuration as the run.

### Snowflake (SLICE.3)

| Object | Proposed name | Created by | Owned by this run |
| --- | --- | --- | --- |
| Account | configured endpoint, AWS `us-west-2`, Standard Edition | existing | no |
| Warehouse | `PHARMA_BENCH_WH`, X-Small, `AUTO_SUSPEND = 60` | existing | no, but project-made by [snowflake_setup.py](../../../scripts/snowflake_setup.py) |
| Database | `<q1_database>`, for example `PHARMA_Q1_DEMO` | snow | yes |
| Schemas | `RAW_3P`, `BIZ`, `CORE`, `REF` | snow | yes |
| Tables | `RAW_3P.RXT_WKLY`, `BIZ.MKT_DEF_DRIVER`, `CORE.PRODUCT`, `REF.CHNL`, names from [warehouse_names.py](../../../src/pharma_eval/warehouse_names.py) | snow | yes |
| Stage | `<q1_database>.STAGING.LOAD`, internal, `FILE_FORMAT = (TYPE = PARQUET)` | snow | yes, disposable |
| Reader role, **approved in Q45** | `PHARMA_Q1_MARKET_ACCESS`, not granted `PHARMA_DATA_READER` or any other role | `SECURITYADMIN` or `ACCOUNTADMIN` | yes |
| Reader user, **approved in Q45** | new service user, for example `PHARMA_Q1_SVC`, key-pair auth, `DEFAULT_SECONDARY_ROLES = ()`, holding only the reader role. Reusing `PHARMA_BENCH_SVC` would let a session switch to the shared roles, so a new user is safer. | `SECURITYADMIN` or `ACCOUNTADMIN` | yes |
| Operator user, **approved by Ryan on 2026-12-19** | `PHARMA_OPS_SVC`, a service user with key-pair auth that holds only `PHARMA_DEPLOYER`. Agents run operator steps through it without a browser sign-in. Known limit: a step b rerun needs `USERADMIN` and `SECURITYADMIN` on the operator user, which this user does not hold. Setup in [pharma-ops-setup.md](../snow-todo/pharma-ops-setup.md). | `USERADMIN` creates it, `SECURITYADMIN` grants the role | yes |
| Reader grants, **approved in Q45** | `USAGE` on the database and four schemas, `SELECT` on the four tables, `USAGE` on the warehouse. No future grants, no `STAGING`. | snow | yes |

The run passes `run_role="PHARMA_Q1_MARKET_ACCESS"`, and the MARKET_ACCESS principal's Snowflake credentials name that role and the new user's keys. `SHOW GRANTS TO ROLE PHARMA_Q1_MARKET_ACCESS` must list only the grants above. The reader user keeps `DEFAULT_SECONDARY_ROLES = ()`. The demo backend still runs `USE SECONDARY ROLES NONE` and checks `CURRENT_ROLE()` and `CURRENT_SECONDARY_ROLES()` before the task statement.

## Function and integration grants, checked in SLICE.4

**The grants are the control that stops a call out of the warehouse, not a list of function names.** A user-defined function such as Snowflake `http_request`, backed by an external access integration, can reach the network from a plain `SELECT`. Its name can be anything, so neither `sql_guard.check_read_only` nor TableScope can list every such name. The reader identity must hold no grant that lets it call code.

- **Snowflake.** The reader role `PHARMA_Q1_MARKET_ACCESS`, and `PUBLIC` as it reaches that role, hold no `USAGE` on any function, procedure or external access integration. They also hold no role or database role, because a role carries its own grants.
- **Azure Databricks.** The reader service principal, and every group it belongs to with `account users` included, hold no `EXECUTE` on the Q1 catalog, its four schemas or any function in them. They also hold no `USE_CONNECTION` and no other grant on an external connection.

**SLICE.4 checks this as the reader before any inference.** The check reads grants as rows and passes them to `check_reader_grants` in [demo.py](../../../src/pharma_eval/warehouse/demo.py) as typed `GrantRow` values. The check uses an allow list by object type: on Snowflake `USAGE` on a database, schema or warehouse and `SELECT` on a table, and on Databricks `USE_CATALOG`, `USE_SCHEMA` and `SELECT` on a table. Any other grant raises `GrantScopeError`, which names each grant and who holds it, and the run ends.

- **Snowflake rows** come from `SHOW GRANTS TO ROLE PHARMA_Q1_MARKET_ACCESS` and `SHOW GRANTS TO ROLE PUBLIC`, read as rows, never as text: `privilege`, `granted_on`, `name` and `grantee_name`. These are cloud-services metadata reads with no warehouse compute.
- **Databricks rows** come from `read_reader_grants` in demo.py. `read_reader_identities` first reads the reader's own SCIM Me: its application id must be the one signed in, and Me gives its groups, each marked direct or indirect. The identities are the reader, each of those groups and `account users`. Next, the reader lists every securable it can see, browse-only ones included: the metastore, catalogs, schemas, tables and views, functions, volumes, registered models, external locations, storage credentials, service credentials and connections. Service credentials are listed by purpose `SERVICE` only, because storage credentials have their own list. Every list is read to its end. Then the operator reads `grants.get_effective` on each securable for each identity, every page. Both clients must report the same workspace id. An inherited privilege becomes one row on the securable it comes from, keyed by that securable's type and name, so a catalog grant is one row however many children inherit it. A view or materialized view is a table to the grants API. Rows are deduplicated on principal, privilege, type and name. These are REST reads with no warehouse compute.
- **The Databricks read fails closed.** The read must hold all 9 contract grants, or it raises `InfraError` "reader grant read incomplete" and names each missing grant, so an empty read never passes. It stops at a fixed call count and an overall deadline with "reader grant read too large", and it never returns part of a read. Any SDK or transport error raises `InfraError`. The run record carries who listed, who read the grants, the groups with their membership type, the identities, the securable count and the call count.

**Known limits of the Databricks grant read.** No code round closes these. Stage B checks L2 on the real reader.

- **L1. The securable list is the reader's own view.** A securable the reader cannot list is not read. A grant on it cannot reach the reader through the listing, but the check does not prove that. Service credentials are listed without `include_unbound`, so one not bound to this workspace is not read. A grant on it cannot be used from this workspace.
- **L2. A nested account group that Me does not list is missed.** A grant through it is not read, so the check fails open for it. Stage B compares `get_effective` for the service principal alone with the union over its groups. The record keeps each group with its direct or indirect type for that comparison. The run record lists this limit under `not_checked`.
- **L3. Thirteen securable types and online tables are not read.** SDK 0.170 has 24 securable types, and the read covers 11. Service credentials, type `CREDENTIAL`, are read under arq's F1 (a) ruling. The 13 unread types are `AGENT_SERVICE`, `CLEAN_ROOM`, `EXTERNAL_METADATA`, `FEATURE`, `MCP_SERVICE`, `MODEL_PROVIDER_SERVICE`, `MODEL_SERVICE`, `PIPELINE`, `PROVIDER`, `RECIPIENT`, `SHARE`, `SKILL` and `STAGING_TABLE`. The run record names each of them, and online tables, under `not_checked`. A test fails when an SDK update adds a type the code has not placed. Registered models are read with the `function` type and service credentials with the `credential` type. Both are unverified; a wrong type fails closed, and Stage B checks it.
- **L4. The four AI service types are a known limit.** A grant on `AGENT_SERVICE`, `MCP_SERVICE`, `MODEL_PROVIDER_SERVICE` or `MODEL_SERVICE` may reach paid model calls. SDK 0.170 has no list call for them, so the read cannot see such a grant. Under arq's F1 (a) ruling they stay unread. The client-side AI checks are the only block. The run record names this limit on its own line under `not_checked`.

**Stop condition: a refused grant on a shared identity.** If the check refuses a grant held by `PUBLIC` or `account users`, SLICE.4 stops before inference and records the grant `GrantScopeError` names. Ryan decides what happens next. Answer 45 says pre-existing grants stay intact, so the run never revokes them. One known case is the Snowflake default `USAGE` on `DATABASE_ROLE SNOWFLAKE.CORTEX_USER` held by `PUBLIC`, which lets any role call paid Cortex functions. If SLICE.4 finds it, the step stops and names that grant.

**TableScope backs this up in the client.** It refuses a qualified function call, such as `SNOWFLAKE.CORTEX.COMPLETE(...)` or `MYDB.MYSCH.fn(...)`, and any call the parser does not know as built in, such as `http_request(...)` or `ai_gen(...)`. The refusal names the function. Two built-ins the parser does not know are allowed, unqualified and unquoted only: Snowflake `RATIO_TO_REPORT`, a natural way to compute a share, and Databricks `make_date`. Any other built-in the parser does not know is refused too, which costs that attempt but sends no statement. The list grows only when a probe shows a real built-in being refused. An unquoted word that is not ASCII is refused as well, because the parser would read a look-alike such as `ſum`, with a long s, as `SUM` while the warehouse receives another name. A quoted name used as a call, such as `"sum"(a)` or `` `sum`(a) ``, is refused even with a comment or line break before the bracket. In Snowflake a quoted name is exact and can name a UDF, while the parser may read it as the built-in. An AI function is refused even when the parser knows it as a built-in, because each one is a paid model call. The rule refuses a function whose parser class name starts with `AI`, or whose SQL name starts with `AI_` in any case. Examples are Databricks `ai_classify` and `ai_similarity` and Snowflake `AI_EMBED`. The name rule also catches an AI function a later parser version adds under another class name.

**Known limits of TableScope, covered by the grant checks.** These calls pass TableScope. No code round closes them, because the SLICE.4 checks stop the run before inference if the reader could use them.

- **Snowflake `IDENTIFIER('db.s.fn')(x)`.** The parser reads it as a dynamic identifier, not as a function call, and Snowflake accepts `IDENTIFIER()` as a function name. A UDF called this way needs `USAGE` on the function, which the reader may not hold. A Cortex function needs `CORTEX_USER`, which is the `PUBLIC` stop condition. `IDENTIFIER()` in `FROM` or `JOIN` is still refused.
- **Snowflake `AI_CLASSIFY`, `AI_SIMILARITY`, `AI_AGG`, `AI_SUMMARIZE_AGG` and `AI_EMBED`.** The parser knows these as built-ins. Each is a paid Cortex function that needs `CORTEX_USER`, so the `PUBLIC` stop condition covers them. TableScope now refuses these calls too, by the AI function rule. The line stays because the grant stop is still the control.
- **An unqualified name the parser types as a built-in but the warehouse lacks, such as `GENERATE_TEXT`.** It passes TableScope. The warehouse can only resolve it to a UDF, which needs `USAGE` on the function, so the grant check covers it.
- **Databricks `ai_query` against an endpoint a named exception accepts.** If Ryan's Q13 answer accepts `CAN_QUERY` on an endpoint, the endpoint check passes it, so only TableScope refuses `ai_query` against it. Ryan's Q13 (a1) answer accepts `CAN_QUERY` on the 25 pay-per-token endpoints, the answering endpoint among them, so this case does arise. See "Serving endpoint permissions, checked in SLICE.4".

## Serving endpoint permissions, checked in SLICE.4

**Databricks AI functions are not UDFs, so the Unity Catalog grant check does not cover them.** `ai_query`, `ai_gen`, the other `ai_*` functions and `vector_search` call a model serving endpoint. The endpoint's own permissions decide who can call it. A reader that can query an endpoint can make paid model calls from a plain `SELECT`. TableScope refuses all of them in the client, `ai_classify` and `ai_similarity` included, by the AI function rule. Whether Databricks bills task AI functions such as `ai_classify` on managed capacity, outside any endpoint the check reads, is unverified.

**DEMO.2 uses two different principals.** The SQL reader is the reader service principal. It signs in with OAuth M2M, and `confirm_reader` in [demo.py](../../../src/pharma_eval/warehouse/demo.py) checks its application id before any SQL session opens. The Gateway caller is the operator's Databricks CLI profile, because `bind_gateway_model` in [gateway.py](../../../src/pharma_eval/gateway.py) accepts only a named `databricks-cli` profile. So the reader needs no query access to any endpoint, the answering endpoint included. The endpoint check has no exception for the Gateway caller.

**SLICE.4 reads the endpoint permissions as the reader, before any inference.**

1. Build a `WorkspaceClient` from the reader's own OAuth M2M config and one from the operator's profile, and pass both to `read_endpoint_permissions` in demo.py. Both must report the same workspace id. The operator lists the serving endpoints with `serving_endpoints.list`. An endpoint it lists with no id is a system endpoint; that flag comes from the operator's list, never from the name. The reader must list exactly the same names. Then, as the reader, `serving_endpoints.get(name).permission_level` gives the reader's own level on each one. All of it is read as SDK objects, never as text. An empty operator list, a name listed twice or with no name, a list that differs between reader and operator, a missing level, any `DatabricksError` or a transport error raises `InfraError`. These are REST reads with no warehouse compute and no model call.
2. Pass the rows to `check_endpoint_permissions`. `CAN_VIEW` passes. `CAN_QUERY`, `CAN_MANAGE` or any other level raises `EndpointScopeError`, which names each endpoint and the level. The answering endpoint gets no automatic exemption: it passes only through the Q13 (a1) list. A named exception keyed to Ryan's Q13 answer can accept `CAN_QUERY` only, never `CAN_MANAGE`. Each match is listed in the run record. The shipped list is Ryan's Q13 (a1) answer: one `exact` rule with the 25 names in [exception-rows-azure.md](../dbx-todo/exception-rows-azure.md), section Q13. `system.ai` AI Functions are not checked server-side, because `system.ai` `EXECUTE` cannot be read. The run record says they are covered client-side only.
3. A read that fails or comes back incomplete raises `InfraError`, and the step stops. That covers a failed `get`, a missing level and a list that differs between reader and operator. The step does not fall back to a read by another identity without Ryan.

**Stop condition: broad access to an endpoint.** If the check refuses a level, for example the reader's level on a `databricks-*` pay-per-token endpoint is `CAN_QUERY`, SLICE.4 stops before inference and names the endpoint. The run never changes endpoint permissions. That is Ryan's call.

**The check reads the reader's own level on every endpoint the operator lists.** An endpoint the operator lists but the reader does not see stops the step, so no endpoint is skipped. `get(name)` returns the level of the identity that calls it. Stage B pins on the real reader whether that level includes grants through its groups.

## Warehouse access, checked in SLICE.4

**The Databricks reader may use the bench warehouse `581c0f2b3ff0030c` and no other.** Two reads in demo.py check this before any inference. No call names `1ad956697a680c71`, and agents never change a warehouse ACL, except Stage B step b adds the one reader CAN_USE row on the bench warehouse under answer 45.

1. **The reader's list.** `read_reader_warehouses` reads `warehouses.list` as the reader, to the end of the list. Both clients must report the same workspace id. An empty list, an entry with no id, an id listed twice or any read error raises `InfraError`. `check_reader_warehouses` then requires the bench warehouse in the list, or `InfraError`. Any other listed warehouse raises `WarehouseScopeError`, unless a named exception keyed to Ryan's answer accepts its exact id. Its level is never worked out. The shared warehouse can never be an exception, so listing it always stops the run. The shipped exception list is empty.
2. **The bench warehouse ACL (B1).** `read_bench_warehouse_permissions` makes one `warehouses.get_permissions` call as the operator, naming only the bench id. `check_warehouse_permissions` passes `CAN_USE` and `CAN_VIEW`. Any other level held by the reader, a group from its Me list, `users` or `account users` raises `WarehouseScopeError`, `CAN_MONITOR` included. Rows held by anyone else, such as the operator's `CAN_MANAGE` or the owner, are not the reader's. A failed or empty read, an entry with no principal or more than one, or a permission with no level raises `InfraError`.

**Known limit.** A warehouse the reader can use through a group is assumed to appear in its list. That is unverified, and the run record says so.

## Q39 checks before any write

The Azure checks are metadata reads through the Databricks SDK. Snowflake check 2 is a `SHOW` command sent through the connector, read as rows. It needs no running warehouse and bills only cloud services, expected near $0 but unpriced (see Unpriced items). No text output is parsed.

**Azure**

1. The `azure-rk-knight` profile, read only through [databricks_profiles.py](../../../src/pharma_settings/databricks_profiles.py), resolves to the expected workspace host.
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

**Verify and reuse (answer 38).** Use an existing target only when all of these hold: target identity, permitted use, snapshot ID, four schemas, the four content hashes from SLICE.1, the four row counts (259,059, 12, 12 and 6), applicable controls, four-table isolation for the new reader identity and passing SLICE.4 results. A prior deployment note is not enough. Stop on any conflicting object. Never overwrite, regrant or drop a shared asset.

Reusing the four tables in `pharma_demo` or `PHARMA_BENCH` is allowed only where the new reader can be granted the four tables without regranting shared objects. On both platforms that grant adds entries to the shared catalog or database and its schemas: `USE CATALOG` and `USE SCHEMA` on Azure, and `USAGE` on the database and schemas in Snowflake. Treat those as changes to shared assets. Answer 45 approves those added grants and prefers reuse. Load fresh only where the shared tables are missing or do not match.

**Create and load what is missing.** Create only the objects named above. Load each table once with the manifest types. Preserve dates, numeric types and leading zeros in product codes. On restart reuse only a load whose hash and count match. A conflicting existing object stops the step.

## Cost per step

Rates: Azure Premium Serverless SQL at $0.70 per DBU and 4 DBU per hour for 2X-Small, so **$2.80 per hour**. Snowflake X-Small at up to 1.35 credits per hour at $2.00, so **$2.70 per hour**, with a 60-second minimum per resume. Storage for about 615 KB is under one cent a month on either platform.

The Azure figures assume a demonstrated maximum window per step and add the full ten-minute auto-stop tail ($0.47) unless the step ends with a confirmed `warehouses.stop`. The Snowflake figures use the readiness assumption of 120 extra seconds per statement for start, idle and suspend, as if every statement resumed the warehouse. Each maximum includes a failed step and its shutdown.

**Known limit of the Stage B stop.** A Stage B step stops the bench warehouse `581c0f2b3ff0030c` only when the operator created it and the query history shows no open statement on it. Otherwise it skips the stop and counts the tail. The script reads that history as the operator. It shows other users' statements only if the operator's `CAN_MANAGE` on the bench warehouse gives it every user's query history, which is unverified. If it does not, the stop could end another user's running statement on the bench warehouse.

| Step | Azure maximum additional cost | Snowflake maximum additional cost |
| --- | --- | --- |
| Q39 target checks, metadata only | $0 compute | $0 warehouse; cloud services unpriced |
| Reuse check: four counts and four hashes | one 15-minute window $0.70 + tail $0.47 = **$1.17** | 8 statements × 180 s = **$1.08** |
| Create and load: namespace, schemas, staging, upload, four loads, four counts | one 20-minute window $0.94 + tail $0.47 = **$1.41** | 4 `COPY INTO` + 4 counts, 8 × 180 s = **$1.08** |
| Create the reader identity, **approved in Q45** | **$0** (account and workspace API, no warehouse) | **$0** warehouse; cloud services unpriced |
| Grants and deny checks as the reader identity: 4 allowed, 2 refused, **approved in Q45** | one 10-minute window $0.47 + tail $0.47 = **$0.94** | 6 statements × 180 s = **$0.81** |
| Cleanup: drop staging, stop compute | **$0** (Files API and `warehouses.stop`) | **$0** warehouse (`REMOVE`, `DROP STAGE`, `ALTER WAREHOUSE ... SUSPEND`) |
| **Setup total, create path** | **$2.35** | **$1.89** |

### SLICE.4 reference checks, budgeted separately

| Check | Azure | Snowflake |
| --- | --- | --- |
| Four counts, key types, one reference query for six channels, role check | one 15-minute window $0.70 + tail $0.47 = **$1.17** | 7 statements × 180 s = **$0.95** |

These are setup costs. They stay apart from the single DEMO.4 task submission.

### Unpriced items

Two meters have no published ceiling for these operations. Under the plan opopo decides whether to skip or bound them before each step. This preview does not.

- **Snowflake cloud services.** Sign-in, compilation, `SHOW`, `PUT`, grants and user or role creation can consume cloud services. No reviewed source gives a maximum per request.
- **Databricks Gateway logging and add-ons.** Usage tracking, inference tables and any evaluator, fallback or policy add-on on the route are not yet priced. The DEMO.4 answering figure below excludes them.

### DEMO.4 per platform, for opopo's reservation

Under the round-4 limits each platform gets two answering requests, one SQL submission and zero extraction requests. At the readiness bound of **$1.27 per Opus request** (32,000 input tokens at the one-hour cache-write rate, 16,000 output tokens), the answering cost is **$2.54 per platform**, or **$5.08** for both legs on the Databricks ledger. Add **$0.70 + $0.47** for the Azure task window and **$0.135** for the one Snowflake task statement. Gateway logging and add-on meters are unpriced, as 09-dbx-readiness.md records.

## Bounds the code enforces

| Bound | Where |
| --- | --- |
| One physical task SQL submission per platform. A second call raises `SubmissionSpentError` before any SQL is sent, whether caused by invalid SQL, a second tool call or a lost reply. | `OneSubmission` in demo.py |
| Reads limited to the four tables. Table functions, `RESULT_SCAN`, lateral views, non-query statements and more than one statement are refused before send. So are qualified function calls, calls to any function the parser does not know as built in, such as `http_request`, and AI functions the parser does know, such as `ai_classify` or `AI_EMBED`. The refusal names the function. | `TableScope` in demo.py |
| The reader holds only the contract's grants. On Snowflake that is 10: USAGE on the run's warehouse, database and four schemas, and SELECT on the four tables. On Databricks it is 9: USE_CATALOG on the run's catalog, USE_SCHEMA on the four schemas and SELECT on the four tables. A grant of the right type on any other object ends the run, and so does any function, procedure, integration, connection, role, database role or `EXECUTE` grant to the reader, `PUBLIC` or a reader group, when SLICE.4 checks the grants. A named exception passes one exact row keyed to Ryan's answer. The shipped rows are Q10 (a), the 246 non-role `PUBLIC` rows in [exception-rows-q10.md](../snow-finish/exception-rows-q10.md), and Q12 (a), the 11 `account users` rows in [exception-rows-azure.md](../dbx-todo/exception-rows-azure.md). A role, database role or application role can never be one, because the check does not read what a role holds. | `check_reader_grants`, `GrantRow` in demo.py and the rows in accepted_rows.py, tested with fixture rows in `test_reader_grants.py` and against the docs in `test_accepted_rows.py` |
| The Databricks reader can query no serving endpoint. The reader and operator report the same workspace id and list the same endpoints. On each one the reader's own level from `get(name)` must be `CAN_VIEW`; any higher level ends the run when SLICE.4 checks the endpoints, the answering endpoint included. Only a named exception keyed to Ryan's Q13 answer passes, and only `CAN_QUERY`. | `read_endpoint_permissions`, `check_endpoint_permissions`, `EndpointPermissionRow` in demo.py, tested with fixture rows and SDK objects in `test_endpoint_permissions.py` |
| The Databricks grant read covers every securable the reader lists, for the reader, each Me group and `account users`. An inherited row is keyed by its source securable. A read without all 9 contract grants, past the call cap or past the deadline raises `InfraError` and returns nothing. | `read_reader_identities`, `read_reader_grants`, `MAX_GRANT_READ_CALLS`, `GRANT_READ_SECONDS` in demo.py, tested with SDK objects in `test_reader_grant_read.py` |
| The Databricks reader lists the bench warehouse and no other, except a named exception on an exact id; the shared warehouse always stops the run. On the bench warehouse the reader's reach holds only `CAN_USE` or `CAN_VIEW`. Neither read names the shared warehouse. | `read_reader_warehouses`, `check_reader_warehouses`, `read_bench_warehouse_permissions`, `check_warehouse_permissions` in demo.py, tested in `test_reader_warehouses.py` |
| Databricks driver resends off: urllib3 `total`, `connect`, `read`, `status`, `other` and `redirect` all 0, and any client other than Thrift refused. | `pin_no_resend` in demo.py |
| Snowflake connector resends off with `_no_retry`. A lost reply closes the session and ends the run. | `SnowflakeBackend` in [sql.py](../../../src/pharma_eval/warehouse/sql.py) |
| Snowflake session runs as the one run role with no secondary roles, checked before the task statement. The run role defaults to the persona's role and can be set only to that persona's own four-table reader role, `PHARMA_Q1_<persona>`; any other role, such as `ACCOUNTADMIN`, is refused when the backend is built. A wrong persona, or credentials that name another Snowflake role, are refused before sign-in. The backend exposes the pinned role as `session_role`, which the tool layer checks again before send. | `pin_session_role`, `snowflake_demo_backend(run_role=...)`, `expected_run_roles` in [roles.py](../../../src/pharma_settings/roles.py) |
| Shared warehouse and a mismatched HTTP path refused before connecting. | `databricks_demo_backend` |
| Databricks identity read (`current_user.me()`) tried once, with no SDK retry and an HTTP timeout equal to the statement timeout. Any failure of it ends the run before a SQL session opens. | `confirm_reader`, `OneAttemptClock` in demo.py |
| One session per attempt on both platforms: the session opened and checked ahead of the run is the one that sends the task statement, even from the tool's worker thread. | `per_thread=False` on `DbApiBackend` in sql.py, set by both demo factories |
| Statement timeout and row limit | existing `STATEMENT_TIMEOUT` and `STATEMENT_TIMEOUT_IN_SECONDS`, `ROW_LIMIT` |
| Gateway: one route for both legs from a file, `max_completion_tokens`, request timeout, `max_retries=0`, no redirects, no proxy from the environment, refusal of another workspace host before any send. A redirect, an error reply, a rate limit that invites a retry, a lost connection or a read timeout each end the call after one request. A failed token read, a client that follows redirects, a credential that is not a named CLI profile, a tool schema the Gateway cannot take or an invalid correlation sends nothing. | `GatewayRoute`, `gateway_http_client`, `bind_gateway_model`, `gateway_correlation` in [gateway.py](../../../src/pharma_eval/gateway.py), tested in `test_gateway_sends.py` |
| Two answering requests and one tool | `thread_limit=2`, `single_tool=True` in [graph.py](../../../src/pharma_eval/graph.py), wired by bldz |

## Bounds nothing enforces yet

1. **Input tokens per request.** The 32,000 figure is an assumption. No counting path is qualified.
2. **Gateway server-side limits.** Rate limits, budgets and logging on the route are unverified, and logging and add-ons are unpriced. Databricks calls its budget enforcement approximate.
3. **Azure warehouse runtime.** Auto-stop, size and cluster count are read, not enforced by the code. There is no published minimum charge per activation for SQL Serverless.
4. **Snowflake suspend time.** Suspension is checked about every 30 seconds with no deadline.
5. **Snowflake cloud services.** Unpriced. No source gives a maximum per request. A resource monitor cannot stop them.
6. **Snowflake duplicate statements.** With `_no_retry` the connector does not resend. Whether the server would deduplicate a resent request ID is unverified, and `_no_retry` is a private connector option.
7. **Databricks resend pin.** `pin_no_resend` sets fields on driver internals of `databricks-sql-connector` 4.9.0. A driver upgrade needs the same tests to pass again.

Model ID, served revision, Gateway host and request limits stay in the route file and the run configuration. None is fixed in code.

## Usage and compute bounds per platform

This is the DEMO.2 and DEMO.3 statement of what limits one DEMO.4 attempt. The prices are the readiness rates above. "Enforced" means offline tests show the code stops there. "Unknown" means no code or published limit caps it.

**Azure Databricks leg**

- **Answering, enforced:** At most two Gateway requests, `thread_limit=2` in graph.py, wired by bldz. Each request is one HTTP send with no retry, no redirect and an output cap of `max_output_tokens`. The request timeout is the route's `timeout_s`.
- **Answering, unknown:** Input tokens per request are not counted. The $1.27 bound per request assumes at most 32,000 input tokens. Gateway rate limits, budgets, logging and add-ons are unverified and unpriced.
- **SQL, enforced:** One physical statement on the four tables, with no driver resend. It runs on the configured warehouse only, never `1ad956697a680c71`, under `STATEMENT_TIMEOUT` and the row limit.
- **Compute, unknown:** Warehouse size, cluster count and auto-stop are read before the run, not enforced by the code. The estimate is one 15-minute window plus the ten-minute tail, **$1.17**.
- **Maximum per attempt:** $2.54 answering plus $1.17 compute, **$3.71**, if the input-token assumption holds. Gateway logging and add-ons come on top.

**Snowflake leg**

- **Answering:** The same Gateway route and the same two-request bound. The charge lands on the Databricks ledger, so this leg adds another **$2.54** there.
- **SQL, enforced:** One physical statement on the four tables, sent with `_no_retry`. A lost reply ends the run. The session runs as the one run role with no secondary roles, checked again on every new session. `STATEMENT_TIMEOUT_IN_SECONDS` and the row limit apply.
- **Compute:** One statement at the readiness assumption of 180 seconds on X-Small, **$0.135**, with a 60-second minimum per resume.
- **Unknown:** Cloud services for sign-in and compilation are unpriced, and a resource monitor cannot stop them. Suspension has no deadline. Server deduplication of a resent request is unverified, and `_no_retry` is a private connector option.
- **Maximum per attempt:** $2.54 answering on the Databricks ledger plus **$0.135** warehouse compute, with cloud services unknown.
- **Reservation and stops:** Before the leg, opopo reserves the full $0.135 statement bound on the Snowflake ledger. A stop after the statement is sent settles the reservation at the full $0.135, and the reservation is never released. This holds for `SessionRenewalStop` and for every other stop. For the demo reader (stop_on_renewal), `snowflake_connect` raises `SessionRenewalStop` when Snowflake asks to renew the session (390112). No second statement runs in that attempt. A stop before the statement is sent settles at $0.

### Left for a live step

The offline DEMO.2 and DEMO.3 checks are done. These items need a live step and stay open until opopo releases it:

1. Azure workspace host, calling identity, model support and generation settings for the answering route, under answer 40.
2. Governance, masking, row filters and read-only access on the isolated SLICE.2 target, checked as the reader identity, approved in Q45.
3. Four-table visibility for the new reader identity on both platforms, approved in Q45.
4. The Snowflake data snapshot and the eight Q1 reference facts on the isolated SLICE.3 target, in SLICE.4.
5. The Q39 target checks on both platforms.
6. The Gateway server-side limits and the logging and add-on meters on the route.
7. **Answered:** On a 390112 reply, `snowflake_connect` now stops the run with `SessionRenewalStop` for the demo reader (stop_on_renewal), so the connector re-posts nothing (commit 46b2eb99).
8. The function and integration grant check on both platforms, as the reader, before inference in SLICE.4. See "Function and integration grants, checked in SLICE.4". A refused grant on `PUBLIC` or `account users` stops the step for Ryan.
9. The serving endpoint check on Databricks, as the reader, before inference in SLICE.4. See "Serving endpoint permissions, checked in SLICE.4". Broad access to any endpoint stops the step for Ryan.

## Cleanup and retention (answer 44)

| Item | Owned | Authorized action | When | Max ongoing cost |
| --- | --- | --- | --- | --- |
| Azure staging volume and files | yes | drop after SLICE.4 passes | end of SLICE.4 | $0 after drop |
| Snowflake stage and staged files | yes | `REMOVE`, then `DROP STAGE` | end of SLICE.4 | $0 after drop |
| Four tables per platform | yes | keep through DEMO.5, then drop the catalog or database | proposed: 14 days after DEMO.5 sign-off; opopo confirms or changes it before provisioning | under $0.01 a month |
| Azure reader service principal, its OAuth secret and grants, **approved in Q45** | yes | revoke grants, delete the secret, then delete the service principal | same retention end as the tables; the secret expires no later than that date | $0 |
| Snowflake reader user, role and grants, **approved in Q45** | yes | `DROP USER`, then `DROP ROLE`, which removes its grants | same retention end as the tables | $0 warehouse; cloud services unpriced |
| Azure warehouse | no | `warehouses.stop` only if Q39 shows project ownership and no other work needs it; otherwise let auto-stop run and count the tail | after each stage | $0.47 tail per activation |
| `PHARMA_BENCH_WH` | project-made | `ALTER WAREHOUSE ... SUSPEND` after each stage | after each stage | $0.045 minimum per resume |
| `pharma_demo`, `PHARMA_BENCH`, shared roles | no | none | never | none |

Without deletion authority, flag the retained objects and their cost to Ryan and leave them intact. Local manifests and results stay for reproducibility.
