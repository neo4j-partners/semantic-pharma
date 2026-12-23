# infra

Phase P1 commands. The `pharma-infra` commands create, suspend and delete every cloud resource for the comparison, and they run one smoke test per risky integration. The Fabric commands except `fabric principals` have run against the real tenant, and so has `databricks smoke-federation`. The other Databricks commands, the Neo4j commands and the teardown commands have not run against the real tenant yet. The unit tests in `tests/pharma_infra/` cover them.

`docs/runbooks/fabric-databricks.md` is the guide for the Fabric commands. Its "Day-to-day commands" section covers start, stop and reloads.

P1 depends on the owner's cost approval and on Open 1, 2, 6 and 9 in `docs/semantic-plan.md` at tag `b1-start-2026-11-26`.

## Layout

| Path | What it does |
|---|---|
| `src/pharma_infra/` | The Python code for every `pharma-infra` command. `src/pharma_settings/` loads the root `.env`. |
| `.env.sample` | Every setting name, at the repo root. Copy it to `.env`. |
| `pharma-infra fabric capacity` | Creates, suspends, resumes, shows or deletes the Fabric capacity. |
| `pharma-infra fabric workspace` | Creates the Fabric workspace and the `SUPPLY_DEMO` Lakehouse with schemas. Writes their ids and the SQL endpoint to `.env`. |
| `pharma-infra fabric smoke-load` | Smoke test. Loads one parquet file into `dbo.MATERIAL_NDC_XREF`. |
| `pharma-infra fabric smoke-tsql` | Smoke test. Checks the recursive CTE trap and the dashed NDC trap on the SQL analytics endpoint. |
| `pharma-infra fabric load` | Loads every Fabric table in `data/manifest.json` with `pharma-load fabric`, then runs `pharma-load verify --platform fabric`. |
| `pharma-infra fabric principals` | Creates, shows or deletes one Entra app and service principal per role for the Fabric SQL analytics endpoint. Writes the tenant id, the client ids and the secrets to `.env`. |
| `fabric/sql/` | The T-SQL files that `smoke-tsql` runs. |
| `pharma-infra databricks warehouse` | Creates, shows, stops or deletes the serverless SQL warehouse. When `DATABRICKS_WAREHOUSE_ID` is set, every action uses that warehouse. With no id, `create` reuses a same-name warehouse only when it has the tag `project=semantic-pharma`. A same-name warehouse without the tag is an error. A same-name warehouse in `DELETED` or `DELETING` state counts as missing. `create` writes `DATABRICKS_WAREHOUSE_ID` to `.env`. `show` and `stop` print the warehouse state. `delete` deletes only a warehouse with the tag `project=semantic-pharma`. `delete` empties `DATABRICKS_WAREHOUSE_ID` in `.env` when the `.env` value is the warehouse it deleted. A different id in `.env` stays, with a WARN. When the warehouse is not found, `delete` keeps the id with a WARN that names the id and the host, and exits 0. `stop` and `delete` refuse the shared warehouse `1ad956697a680c71`. `show` still works on it. |
| `pharma-infra databricks catalogs` | Creates, shows or deletes the catalogs `pharma_demo` and `pharma_semantic` with their schemas, and the staging volume. `create` writes `PHARMA_STAGING_VOLUME_PATH` to `.env`, and `PHARMA_DEPLOYMENT_ID` when it is empty. `create` and `delete` stop before any change when an existing catalog lacks this deployment's marker, as "Ownership marker" below explains. `show` marks each catalog, schema and the volume present or missing, and exits 1 if any is missing. `delete` empties `PHARMA_STAGING_VOLUME_PATH` in `.env` when the `.env` value is the staging volume path. A different path in `.env` stays, with a WARN. |
| `pharma-infra databricks principals` | Creates, shows or deletes one account group and one service principal per role. `create` writes each principal's `PHARMA_DBX_<ROLE>_CLIENT_ID`, `PHARMA_DBX_<ROLE>_CLIENT_SECRET` and `PHARMA_DBX_<ROLE>_SECRET_EXPIRES` to `.env`. The expiry is a `YYYY-MM-DD` date in UTC, or `never`. `delete` deletes a principal only when its application id matches `PHARMA_DBX_<ROLE>_CLIENT_ID`. It deletes a group only when the group is empty or holds only principals being deleted. `delete` empties a role's three keys right after it deletes that role. A kept principal, its group and its keys stay, with a WARN. Every action stops when two groups or principals share a role name. |
| `pharma-infra databricks grants` | Grants each role group read access to `pharma_demo`, the parts of `pharma_semantic` that arm D needs (`databricks/sql/grants_pharma.sql`), the `pharma_semantic` tables the Genie space lists, and `supply_demo` once it exists. Also grants `CAN_USE` on the warehouse, and `CAN_RUN` on the Genie space in `PHARMA_GENIE_SPACE_ID` once it is set. It then checks that each role can open the Genie space, and exits 1 when one cannot. Run it again after `federation create` and after `pharma-dbx deploy`. It warns about legacy catalog-level `USE SCHEMA`, `SELECT` and `EXECUTE` grants on `pharma_semantic`. `--revoke-legacy` revokes them. It stops before any grant or revoke when an existing catalog or the Genie space lacks this deployment's marker, as [Mark an existing object](../docs/runbooks/fabric-databricks.md#mark-an-existing-object) explains. |
| `pharma-infra databricks federation` | Creates, shows or deletes the Access Connector, the storage credential, the OneLake connection and the `supply_demo` foreign catalog. `create` writes `PHARMA_DEPLOYMENT_ID` to `.env` when it is empty. `create` and `delete` stop before any change when an existing credential, connection or foreign catalog lacks this deployment's marker, or points at another target. |
| `pharma-infra databricks smoke-federation` | Smoke test. Counts rows in the federated table and compares the count with the Lakehouse. |
| `pharma-infra databricks smoke-cte` | Smoke test. Runs a recursive CTE on the warehouse. A `PARSE_SYNTAX_ERROR` or `UNSUPPORTED_FEATURE` error records the limit. Any other error writes a `RESULT FAIL` line and exits 1. |
| `pharma-infra databricks smoke-genie` | Smoke test. A Genie space answers one question over one UC table and one federated table, called as a role principal. |
| `databricks/sql/` | The SQL files that the Databricks commands run. |
| `pharma-infra neo4j aura` | Creates, shows, pauses, resumes, smoke-tests or deletes both Aura instances in parallel, and records their database ids with `record-ids`. `stop` is the same as `pause`. `--only scored` or `--only dev` picks one. Pause, resume and delete ask once for both. `create` writes `AURA_INSTANCE_ID` and the `NEO4J_*` login of instance 1 to `.env`, and the `TWO_` names for instance 2. Only `create` requires `AURA_ORGANIZATION_ID` and `AURA_PROJECT_ID`. When `create` cannot write its output to `.env`, it saves the output to a mode 600 `.aura-create-*.json` file. |
| `pharma-infra neo4j local` | Starts, stops or shows a local Neo4j in Docker. |
| `smoke/make_smoke_parquet.py` | Writes the 5-row smoke parquet file when P0 data is not there yet. |
| `pharma-infra teardown smoke` | Removes every smoke-test object and keeps the infrastructure. It removes nothing when the data catalog lacks this deployment's marker. |
| `pharma-infra teardown all` | Deletes every resource in reverse order. It keeps Aura unless `--delete-aura` is passed, and then it deletes instance 1 only. It first checks the marker on both catalogs and the federation objects. It deletes nothing when one check fails or Databricks cannot be read. |
| `pharma-infra env check` | Reports problems with `.env` by name. Warns when a Databricks role secret expires in 1 to 14 days. Fails when it expires today or has expired. |
| `pharma-infra env migrate` | Copies the old credential files into `.env`. |
| `smoke/logs/` | Each smoke test writes one log here. |

## Common behavior

- Every command takes `--dry-run`, `--yes` or `-y`, and `--help`. `--help` lists the command's actions, settings and cost.
- `pharma-infra` exits 0 on success, 1 when a check or a cloud call fails, and 2 when a setting, a config file or an input is missing or malformed.
- Every command is Python, in `src/pharma_infra/`. Run it with `uv run pharma-infra <group> <command>`, and put the flags after the command, for example `uv run pharma-infra fabric capacity resume --dry-run`. `uv run pharma-infra <group> -h` lists the commands in `fabric`, `databricks`, `neo4j`, `teardown` or `env`.
- `pharma-infra` runs SQL through Python drivers, the same ones `pharma_load` and `pharma_eval` use: `mssql-python` with `DefaultAzureCredential` for the Fabric SQL analytics endpoint, and the Databricks SDK or `databricks-sql-connector` with Databricks unified auth for the warehouse. No `sqlcmd` install is needed.
- `--dry-run` prints every command with a `+` prefix and runs none of them. Lookups return placeholders such as `<space-id>`. Missing variables become placeholders such as `<FABRIC_WORKSPACE_NAME>`.
- A command asks for confirmation before it creates anything billable or deletes anything. `--yes` skips the question. Without a terminal and without `--yes`, the command stops.
- Each create step checks first whether the object exists, so a command can run again after a partial failure.
- Settings come from the root `.env`. Every command loads it at start. Set `PHARMA_ENV_FILE` in the shell to use another file. The loader does not expand `$VAR` references in values.
- A variable set in the shell wins over the value in `.env`.
- Commands that create a resource write its ids and credentials into `.env`. The file stays mode 600, and git ignores it.
- `uv run pharma-infra env check` reports problems with `.env` by name. It also checks each Databricks role secret's expiry date in `PHARMA_DBX_<ROLE>_SECRET_EXPIRES`. To renew a secret, empty the role's `PHARMA_DBX_<ROLE>_CLIENT_SECRET` in `.env` and run `uv run pharma-infra databricks principals create` again. `uv run pharma-infra env migrate` copies the old credential files into `.env`.
- Smoke logs are named `<test>_<UTC time>.log`. The root `.gitignore` ignores `*.log`. Use `git add -f infra/smoke/logs/<file>` to commit a log as evidence.

## Prerequisites

### Tools

These versions were installed on the machine where the commands were written. Other versions may differ in flags.

| Tool | Version | Used by | Notes |
|---|---|---|---|
| Azure CLI `az` | 2.93.0 | Fabric capacity, Access Connector, OneLake token | |
| `az` extension `microsoft-fabric` | 1.0.0b1 | `pharma-infra fabric capacity` | Preview. Install with `az extension add --name microsoft-fabric`. |
| Fabric CLI `fab` | 1.9.0 | Workspace, Lakehouse, file upload, table load, workspace role | |
| Databricks CLI | v1.27.0 | `databricks auth login` for the admin and account profiles, and the AI Gateway token for the live eval model calls | |
| neo4j-cli | v1.19.0 | `pharma-infra neo4j aura` | |
| Docker | any | `pharma-infra neo4j local` | |
| `uv` | any | `pharma-infra`, `smoke/make_smoke_parquet.py` | Uses the project's locked environment. |

### Logins

1. `az login`, then `az account set --subscription <id>`.
2. `fab auth login`.
3. `databricks auth login --host <workspace URL> --profile <name>`. Put that name in `DATABRICKS_CONFIG_PROFILE`. A live candidate run also signs in to the Databricks AI Gateway with the profile that its `--live-config` file names. It must be a `databricks auth login` profile for the `DATABRICKS_HOST` workspace.
4. For `pharma-infra databricks principals`, an account-level profile: `databricks auth login --host https://accounts.azuredatabricks.net --account-id <id> --profile <name>`. Put that name in `DATABRICKS_ACCOUNT_PROFILE`. The user must be a Databricks account admin.
5. For `pharma-infra neo4j aura`, either log in interactively or store an Aura API client: `neo4j-cli credential aura-client add --name <name> --client-id <id> --client-secret <secret> --rw`. Put that name in `AURA_CLIENT_CREDENTIAL`.

### Fabric settings a Fabric admin must enable by hand

OneLake federation fails without these. No command changes tenant settings.

| Level | Setting |
|---|---|
| Tenant | Service principals can call Fabric public APIs. Allow the group `pharma-fabric-sps`. |
| Tenant | Allow apps running outside of Fabric to access data via OneLake |
| Tenant | Use short-lived user-delegated SAS tokens |
| Workspace | Authenticate with OneLake user-delegated SAS tokens |

The workspace setting can only be set after `pharma-infra fabric workspace create`. `pharma-infra databricks federation create` gives the Access Connector identity the Contributor role on the workspace.

`pharma-infra fabric principals create` creates the group `pharma-fabric-sps`. The tenant blocks normal users from creating apps and security groups, so the command fails with "Insufficient privileges". An Entra admin must create the four role apps and the group with you as owner. `principals create` then reuses those objects. The other option is for an admin to give you the Application Developer role and a role that can create security groups. Application Developer alone covers the apps but not the group.

### OpenSSL on macOS

The ODBC driver bundled in `mssql-python` loads only OpenSSL 1.0, 1.1 or 3. Homebrew's `openssl` alias now points to OpenSSL 4, so every connection to the SQL analytics endpoint fails with "OpenSSL library could not be loaded" (mssql-python issue #826). The repo `.envrc` sets `DYLD_LIBRARY_PATH` to `$(brew --prefix openssl@3)/lib` on macOS. Without direnv, export it yourself.

### Region

Put the Fabric capacity in the same Azure region as the Databricks workspace. This is Open 9. Set `AZURE_LOCATION` to that region.

## Run order

Run `cp .env.sample .env` at the repo root and fill in the account settings. The create commands then write the ids and credentials they make into `.env`. The last column lists them.

| Step | Command | Adds to `.env` |
|---|---|---|
| 1 | `uv run pharma-infra fabric capacity create` | |
| 2 | Fabric admin enables the tenant settings above | |
| 3 | `uv run pharma-infra fabric workspace create` | `FABRIC_WORKSPACE_ID`, `FABRIC_LAKEHOUSE_ID`, `FABRIC_SQL_ENDPOINT` |
| 4 | Fabric admin enables the workspace setting above | |
| 5 | `uv run pharma-infra fabric smoke-load` | |
| 6 | `uv run pharma-infra fabric smoke-tsql` | |
| 7 | `uv run pharma-infra databricks warehouse create`, then `uv run pharma-infra databricks catalogs create` | `DATABRICKS_WAREHOUSE_ID`, `PHARMA_STAGING_VOLUME_PATH`, `PHARMA_DEPLOYMENT_ID` when empty |
| 8 | `uv run pharma-infra databricks principals create`, then `uv run pharma-infra fabric principals create` | `PHARMA_DBX_<ROLE>_CLIENT_ID`, `PHARMA_DBX_<ROLE>_CLIENT_SECRET`, `PHARMA_DBX_<ROLE>_SECRET_EXPIRES`, `DATABRICKS_HOST` when empty, `AZURE_TENANT_ID`, `PHARMA_FABRIC_<ROLE>_CLIENT_ID`, `PHARMA_FABRIC_<ROLE>_CLIENT_SECRET` |
| 9 | `uv run pharma-infra databricks federation create` | `PHARMA_DEPLOYMENT_ID` when empty |
| 10 | `uv run pharma-infra databricks grants` | |
| 11 | `uv run pharma-infra databricks smoke-federation` | |
| 12 | `uv run pharma-infra databricks smoke-cte` | |
| 13 | `uv run pharma-infra databricks smoke-genie` | |
| 14 | `uv run pharma-infra neo4j aura create`, then `uv run pharma-infra neo4j aura smoke` | `AURA_INSTANCE_ID`, `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD` |
| 15 | `uv run pharma-infra teardown smoke` | |
| 16 | `uv run pharma-infra fabric capacity suspend`. Aura stays running. `uv run pharma-infra neo4j aura pause` stops it after a confirm. | |

Run `pharma-infra databricks grants` after `federation create`. It grants on `supply_demo` only when that catalog exists. Running it twice is safe.

Once `data/` exists, `uv run pharma-infra fabric load` loads every Fabric table in `data/manifest.json` and verifies the row counts.

Run `uv run pharma-infra teardown smoke --keep-fabric-table` once P2 has loaded the real `MATERIAL_NDC_XREF`, so the real table is kept.

### Ownership marker

`PHARMA_DEPLOYMENT_ID` names this deployment. It is 32 lowercase hex characters. The first `databricks catalogs create` or `databricks federation create` makes a random one and writes it to `.env`. A set value is never replaced. Keep it for as long as the resources exist.

The same commands put a marker at the end of the comment of each object they create:

```text
[semantic-pharma deployment=<PHARMA_DEPLOYMENT_ID>]
```

The marker goes in the comment of both catalogs, the storage credential, the OneLake connection and the foreign catalog. `catalogs`, `federation` and `teardown` change or delete an existing object only when its marker holds this deployment's ID. An existing object without the marker is refused until someone adds the marker by hand. `pharma-dbx deploy` puts the same marker in the description of each domain and of the Genie space, and checks it there before an update. `databricks grants` checks the marker of each existing catalog and of the Genie space before it grants or revokes anything. `docs/runbooks/fabric-databricks.md` has the steps under "Mark an existing object".

## Cost per step and how to stop it

All figures are rough. Check current pricing for the chosen region before step 1.

| Step | What bills | Rough cost | How to stop |
|---|---|---|---|
| Fabric capacity | Capacity while active | F2 about $0.36 per hour. F4 about $0.72 per hour. | `pharma-infra fabric capacity suspend`. Delete with `pharma-infra fabric capacity delete`. |
| Fabric workspace, Lakehouse, Fabric smoke tests | Capacity time, OneLake storage | Covered by the capacity. Storage is negligible. | Suspend the capacity. |
| SQL warehouse | Serverless compute while running | 2X-Small about 4 DBU per hour, roughly $3 per hour. It starts on create. | Auto-stop after 5 idle minutes. `pharma-infra databricks warehouse stop` stops it at once. Delete with `pharma-infra databricks warehouse delete`, which empties `DATABRICKS_WAREHOUSE_ID`. `stop` and `delete` refuse the shared warehouse `1ad956697a680c71`. |
| Catalogs, schemas, volume | Storage | Negligible | `pharma-infra databricks catalogs delete`. It empties `PHARMA_STAGING_VOLUME_PATH` when the `.env` value is the staging volume path. |
| Principals, groups, grants | Nothing | $0 | `pharma-infra databricks principals delete`. It keeps a principal whose application id is not in `.env`, with a WARN. |
| Access Connector, credential, connection, foreign catalog | Nothing by themselves | $0 | `pharma-infra databricks federation delete` |
| Federation, recursive CTE and Genie smoke tests | Warehouse minutes. Federated reads also draw Fabric capacity. | A few dollars | Warehouse auto-stop. Suspend the capacity. |
| Aura Free | Nothing | $0. It pauses when idle. | `pharma-infra neo4j aura pause` or `delete` stops it after a confirm. |
| Aura Professional | Instance while running | About $65 per GB per month. 4GB is the default, about $260 per month. | `pharma-infra neo4j aura pause` or `delete` stops it after a confirm. List the Aura hours separately, as tier unknown. |

The largest risk is a resource left running. `uv run pharma-infra teardown all` deletes everything except Aura, unless `--delete-aura` is passed. That flag deletes instance 1 only. It asks you to type `delete everything` unless `--yes` is passed. It resumes a suspended capacity first, so the Fabric workspace can be deleted. A capacity it resumed and then kept is suspended again. It deletes nothing when Databricks cannot be read or an ownership check fails. The error then names the commands that delete the Fabric resources alone. Check the Azure portal, the Databricks account console and the Aura console afterwards.

## Open decisions each command depends on

| Command | Open decision | What changes if the decision changes |
|---|---|---|
| `pharma-infra fabric workspace`, `smoke-load`, `smoke-tsql`, `load` | Open 1: Lakehouse or Warehouse | A Warehouse needs a new create step and a `COPY INTO` load instead of the Load Schema Table API. The T-SQL smoke test still applies. |
| `pharma-infra databricks federation`, `smoke-federation`, `smoke-genie` | Open 2: OneLake federation | The fallback copies the 14 supply tables into UC. `federation create` is then not run, and the smoke tests point at the copied tables. |
| `pharma-infra databricks smoke-genie` | Open 3: Genie One or the Genie Agent | The command tests the Genie Agents API directly. Genie One through its MCP server is not tested here. The grant and principal checks hold for both. |
| `pharma-infra databricks smoke-cte` | Open 4: UC functions, including the BOM trace | The test shows whether a recursive CTE can implement the trace. |
| `pharma-infra databricks principals`, `grants`, `smoke-genie` | Open 5: one service principal per role | A gate in the eval code instead would make the principals and per-role grants unnecessary. |
| `pharma-infra neo4j aura` | Open 6: Aura tier | `AURA_TIER` picks Free or Professional. Professional needs `AURA_REGION`. |
| `pharma-infra fabric capacity` | Open 9: Azure region | `AZURE_LOCATION` must match the Databricks workspace region. |

## Fallbacks

- **Table load:** The Lakehouse has schemas enabled. `fab table load` and the schema-less Load Table API do not support that. They fail with `UnsupportedOperationForSchemasEnabledLakehouse` (fabric-cli issue #279). So `smoke-load` and `pharma-load fabric` upload with the OneLake DFS API. Then they load with the Load Schema Table API, which takes the schema in its path. If the API path fails or lands the table outside `dbo`, a loader can write the Delta table straight to `Tables/dbo/<table>`, for example with `uv run --with deltalake`. A Warehouse with `COPY INTO` is the last fallback under Open 1.
- **Federation:** If `pharma-infra databricks smoke-federation` fails after the settings are checked, follow the Open 2 fallback.
- **Recursive CTE:** If the warehouse rejects it with `PARSE_SYNTAX_ERROR` or `UNSUPPORTED_FEATURE`, the log records the error and the version. The BOM trace then needs another approach under Open 4.

## Notes and known gaps

- The federated catalog lowercases table names. `MATERIAL_NDC_XREF` in Fabric is `supply_demo.dbo.material_ndc_xref` in UC.
- OneLake federation needs Databricks SQL version 2025.40 or later. `pharma-infra databricks smoke-federation` logs the version.
- Databricks recursive CTEs need Databricks SQL or DBR 17.0 and later. The default limit is 100 levels. The smoke query sets `MAX RECURSION LEVEL 20`.
- The storage credential is not created with `--read-only`. It is not verified whether federation accepts a read-only credential.
- Role principals get workspace access through group assignment as USER. The default workspace `users` group gives them `databricks-sql-access`. Check this if the Genie smoke test fails on access.
- The Fabric workspace name must have no spaces, because `fab` paths use it.
- The Aura create output fields `id`, `connection_url`, `username` and `password` are assumed from the Aura API. They are not verified against a real create.
- The OneLake DFS upload and the Load Schema Table call are direct HTTPS calls from `pharma_load.fabric_loader`. The token comes from `DefaultAzureCredential`, so `az login` is enough.
- A loaded table can take minutes to show on the SQL analytics endpoint. After the tables land, `pharma-load fabric` and `pharma-infra fabric smoke-load` call the Refresh SQL Endpoint Metadata API, so the table shows at once. They fail if any table does not sync. This call has not yet run against the real tenant.
- SQL in the Databricks commands runs through the Statement Execution API with the Databricks SDK. `pharma-infra databricks smoke-federation` uses `databricks-sql-connector` instead.
- The smoke-tsql batches start with `SET NOCOUNT ON`. `mssql-python` returns their rows. This was checked against the live endpoint.

## Preview features

| Feature | Used by | Status |
|---|---|---|
| `az` extension `microsoft-fabric` | `pharma-infra fabric capacity` | Preview extension, 1.0.0b1 |
| Fabric Load Schema Table API | `pharma-infra fabric smoke-load`, `pharma-load fabric` | Beta, called with `?beta=true` |
| Lakehouse schemas | `pharma-infra fabric workspace` | Check the current label in the Fabric docs |
| OneLake catalog federation | `pharma-infra databricks federation` | Treated as preview |
| `az databricks access-connector` | `pharma-infra databricks federation` | May print a preview notice |
| Genie Agents API | `pharma-infra databricks smoke-genie` | Core not labeled as preview |

## Verified against

- Local `--help` output of `az` 2.93.0 with `microsoft-fabric` 1.0.0b1, `databricks` v1.27.0 and `neo4j-cli` v1.19.0.
- The installed `fab` 1.9.0 source for `fab exists`, `fab api`, `fab acl`, `fab cp`, `fab mkdir` and `fab table load`.
- Databricks docs: OneLake query federation, the Genie Agents conversation API, and the recursive CTE reference.
- Microsoft Learn: the Fabric Load Table API, Lakehouse schemas, and the `mssql-python` Microsoft Entra authentication page.
