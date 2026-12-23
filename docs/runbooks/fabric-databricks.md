# Fabric and Databricks runbook

This runbook builds the Fabric and Databricks side of semantic-pharma from nothing. It loads the data, federates the Fabric tables into Unity Catalog, creates the role principals, grants access and deploys the arm D layer.

The data lives in two places. Databricks holds 29 tables in the Unity Catalog catalog `pharma_demo`. Fabric holds 14 supply tables in the Lakehouse `SUPPLY_DEMO`, schema `dbo`. Databricks reads the Fabric tables through the OneLake foreign catalog `supply_demo`. Arm D adds its semantic layer in the catalog `pharma_semantic`.

![Data split and federation](../images/data-federation.svg)

![Setup order](../images/setup-order.svg)

- **Other runbooks:** [local-dev.md](local-dev.md) sets up the machine. [neo4j-aura.md](neo4j-aura.md) stands up arm N. [../evaluation.md](../evaluation.md) describes the evaluation. [teardown.md](teardown.md) stops the bill each day and deletes everything at the end.
- **Design docs:** `../architecture.md` explains the three arms. `../pipeline.md` explains the data flow. `../knowledge-layers.md` explains what each layer holds. `../evaluation.md` explains the scoring.
- **Full command list:** `infra/README.md` holds every command, the costs and the open decisions. `semantic/databricks/README.md` describes every deploy option and the idempotency rules.

## Before you start

### What it costs

All figures are rough. Check current pricing for `eastus`.

- **Fabric capacity:** An active F2 capacity bills about $0.36 per hour. Suspend stops the bill and keeps every item.
- **SQL warehouse:** A 2X-Small serverless warehouse bills about 4 DBU per hour, roughly $3 per hour, while it runs. It starts on create and stops after 5 idle minutes.
- **Everything else:** Catalogs, principals, groups, grants, the Access Connector and the federation objects cost nothing or close to nothing. Storage is close to free.
- **Largest risk:** A capacity left active is the largest cost risk. Suspend it at the end of each session, as [teardown.md](teardown.md) shows.

Each step below that bills or touches a live service starts with a **Cost:** line.

### Tools

- **Azure CLI:** `az` 2.93.0 creates the capacity and the Access Connector. It also needs the preview extension `microsoft-fabric`.
- **Fabric CLI:** `fab` 1.9.0 creates the workspace and the Lakehouse and sets workspace roles.
- **Databricks CLI:** `databricks` v1.27.0 logs in the admin and account profiles. `pharma-infra` then uses those profiles through the Databricks SDK. `databricks-sdk` 0.170.0 is in the uv lock file.
- **uv:** `uv` runs `pharma-infra`, `pharma-data`, `pharma-load` and `pharma-dbx` from the locked environment.
- **OpenSSL on macOS:** The ODBC driver in `mssql-python` needs OpenSSL 3. Any command that opens the Fabric SQL endpoint needs the fix. That includes `smoke-tsql`, `smoke-federation` and `pharma-load verify`. The repo `.envrc` sets `DYLD_LIBRARY_PATH` when direnv is active. [local-dev.md, TLS on macOS](local-dev.md#tls-on-macos) has the lasting fix.

[local-dev.md](local-dev.md) covers the install. Add the `az` extension, and set the OpenSSL variable when you do not use direnv:

```bash
az extension add --name microsoft-fabric
export DYLD_LIBRARY_PATH="$(brew --prefix openssl@3)/lib"
```

### Admins you need

Some steps need rights that a normal user does not have. Ask for them before you start.

- **Fabric admin:** A Fabric admin turns on the tenant settings in step 4. A Fabric admin also allows the group `pharma-fabric-sps` to call Fabric APIs after step 12.
- **Entra admin:** The tenant blocks normal users from creating apps and groups. An Entra admin creates the four role apps and the group `pharma-fabric-sps` in step 12. The other option is to give you the Application Developer role and a role that can create security groups. Step 12 is optional, as it explains.
- **Databricks account admin:** An account admin runs step 11, which creates the role principals and groups.
- **Databricks workspace and metastore admin:** You need workspace admin to create the warehouse, catalogs and Genie space, load data and deploy. You need `CREATE CATALOG`, `CREATE CONNECTION` and `CREATE STORAGE CREDENTIAL` on the metastore for steps 10 and 13. A metastore admin has all three.
- **Azure Contributor:** You need Contributor on the resource group `rg-semantic-pharma` to create the capacity and the Access Connector.
- **Fabric workspace admin:** You need Admin on the workspace `semantic-pharma` to give the connector identity a role in step 13. The user who creates the workspace is its admin.
- **Governed tags:** The Domains in step 18 build on account-level governed tags. The deploy user needs the right to create governed tags.

### Databricks workspace

- **Cloud:** The workspace must be Azure Databricks. OneLake catalog federation authenticates only with an Azure managed identity or an Azure service principal. The Databricks on AWS docs have no OneLake federation page, so an AWS workspace cannot reach the Fabric data.
- **Region:** The Fabric capacity and the workspace must be in the same Azure region. This project uses `eastus`. Set `AZURE_LOCATION` to it.
- **Tier:** The workspace must be Premium, with Unity Catalog and a metastore attached.
- **Compute:** Serverless SQL warehouses must be on.
- **Versions:** The warehouse must run Databricks SQL 2025.40 or later for OneLake federation. Recursive CTEs need DBSQL or DBR 17.0 or later. The serverless warehouse on the current channel meets both. `smoke-federation` logs the version.
- **Catalog storage:** If the metastore has no default storage root, set `DATABRICKS_CATALOG_STORAGE_ROOT` to a managed location.
- **Reuse:** Your `~/.databrickscfg` may already have an Azure workspace profile. If that workspace meets this list, log in again and reuse it. If not, create a new Premium workspace in the Fabric region.

### Preview features

Turn these on in the workspace **Previews** page, or ask the account admin to.

| Feature | Used by | Needed for |
|---|---|---|
| OneLake catalog federation | `pharma-infra databricks federation` | The `supply_demo` foreign catalog |
| Genie Agents API | `pharma-infra databricks smoke-genie`, the `genie_ask` tool, `pharma-dbx deploy` | Arm G `genie_ask` and the space deploy |
| Metric view agent metadata | `70_metric_views*.sql` | Display names, synonyms and formats. It needs DBSQL on DBR 17.3 or later. |
| UC Domains | `pharma-dbx deploy` knowledge phase | The 7 domains |
| Pages | `pharma-dbx deploy` knowledge phase | The 28 knowledge pages |

ABAC is not needed, because arm D uses the direct masks and row filters.

### How the commands behave

- **Settings:** Every command reads the root `.env` when it starts. That includes `pharma-infra`, `pharma-load` and `pharma-dbx`. A variable set in your shell wins over `.env`.
- **Written for you:** The create commands write the ids and credentials they make into `.env`. Each step names what it writes.
- **Defaults:** An empty value takes the command default. For example, `FABRIC_LAKEHOUSE_NAME` defaults to `SUPPLY_DEMO`.
- **Dry run:** Every `pharma-infra` command and `pharma-dbx deploy` take `--dry-run`. A dry run prints each command with a `+` prefix and runs nothing.
- **Confirmation:** A command asks before it creates cost or deletes anything. `--yes` or `-y` answers for you. An agent or a script without a terminal must pass `--yes`.
- **Safe to repeat:** Each create step checks first whether the object exists. Run a step again after a partial failure.
- **Ownership check:** `databricks catalogs`, `databricks federation`, `databricks grants` and `teardown` change or delete an existing Unity Catalog object only when its comment holds this deployment's marker. `pharma-dbx deploy` applies the same rule to each domain and Genie space it selects, and `databricks grants` applies it to the Genie space. Domains and Genie spaces hold the marker in their description. [Mark an existing object](#mark-an-existing-object) shows the marker and how to add it.
- **Exit codes:** `pharma-infra` and `pharma-dbx` exit 0 on success and 1 when a check or a cloud call fails. They exit 2 when a setting, a config file or an input is missing or malformed.
- **Flag order:** Put the flags after the command, for example `uv run pharma-infra fabric capacity resume --dry-run`.
- **Help:** Add `-h` to any command to see its settings and its cost.

## Setup steps

Run the steps in order from the repo root.

### 1. Log in

`az login` gives the Python tools their token through `DefaultAzureCredential`. The OneLake upload and the SQL endpoint use it. `fab` keeps its own login. Set the three values at the top first. The lowercase names keep them apart from the `.env` settings.

```bash
subscription_id="..."   # your Azure subscription id
workspace_url="https://adb-....azuredatabricks.net"   # your Databricks workspace URL
account_id="..."        # your Databricks account id
az login
az account set --subscription "$subscription_id"
fab auth login
databricks auth login --host "$workspace_url" --profile pharma-admin
databricks auth login --host https://accounts.azuredatabricks.net --account-id "$account_id" --profile pharma-account
```

### 2. Create the settings file

`.env` holds the role client secrets. It is gitignored and must be mode 600. Never commit `.env` or `.envrc`.

```bash
cp -n .env.sample .env
chmod 600 .env
uv run pharma-infra env check
```

Then fill in these values in `.env` and leave the others empty for now:

- **Azure:** `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP` with `rg-semantic-pharma`, and `AZURE_LOCATION` with `eastus`.
- **Fabric:** `FABRIC_CAPACITY_NAME` with `pharmacap`, `FABRIC_CAPACITY_ADMINS` and `FABRIC_WORKSPACE_NAME` with `semantic-pharma`. `FABRIC_CAPACITY_ADMINS` takes comma-separated UPNs or object ids.
- **Databricks:** `DATABRICKS_CONFIG_PROFILE` with `pharma-admin`, `DATABRICKS_HOST`, `DATABRICKS_WORKSPACE_ID` and `DATABRICKS_ACCOUNT_PROFILE` with `pharma-account`.

A live candidate run signs in to the Databricks AI Gateway with the Databricks CLI profile that its `--live-config` file names. Only step 11 uses `DATABRICKS_ACCOUNT_PROFILE`.

### 3. Create the Fabric capacity

The command creates the capacity `pharmacap` at `FABRIC_CAPACITY_SKU`, default F2, in `eastus`. It starts active. A user with Contributor on the resource group runs it. It adds nothing to `.env`.

**Cost:** An active F2 capacity bills about $0.36 per hour from this step on.

```bash
uv run pharma-infra fabric capacity create --dry-run
uv run pharma-infra fabric capacity create
uv run pharma-infra fabric capacity show
```

`capacity show` prints the state `Active`.

### 4. Turn on the Fabric tenant settings

A Fabric admin does this step by hand. No command changes tenant settings. OneLake federation fails with 401 without them. Open **https://app.fabric.microsoft.com**, then the gear icon, then Admin portal, then Tenant settings.

- **External apps:** Turn on "Allow apps running outside of Fabric to access data via OneLake".
- **Short-lived SAS:** Turn on "Use short-lived user-delegated SAS tokens".
- **Service principal APIs:** Turn on "Service principals can call Fabric public APIs" for the group `pharma-fabric-sps`. This one waits until step 12 creates the group.

Tenant settings cost nothing.

### 5. Create the workspace and the Lakehouse

The command creates the workspace `semantic-pharma` on the capacity. It then creates the Lakehouse `SUPPLY_DEMO` with schemas turned on. You become the workspace admin. The workspace name must not contain spaces or slashes.

- **Adds to .env:** `workspace create` writes `FABRIC_WORKSPACE_ID`, `FABRIC_LAKEHOUSE_ID` and `FABRIC_SQL_ENDPOINT`, each as soon as it exists.

**Cost:** The capacity covers it. Storage is close to free.

```bash
uv run pharma-infra fabric workspace create
uv run pharma-infra fabric workspace show
```

### 6. Turn on the workspace SAS setting

A workspace admin does this step by hand in the Fabric web UI. The setting exists only after step 5 creates the workspace. It costs nothing.

- **Setting:** Open Workspaces, then `semantic-pharma`, then Workspace settings, then Delegated Settings, then OneLake settings. Turn on "Authenticate with OneLake user-delegated SAS tokens".

### 7. Run the Fabric smoke tests

- **smoke-load:** The test loads one parquet file into `dbo.MATERIAL_NDC_XREF` and checks that it landed in `dbo`. It uses `data/fabric/dbo/MATERIAL_NDC_XREF.parquet` when the generator has written it. Otherwise it writes a 5-row file with `infra/smoke/make_smoke_parquet.py`. It then calls the SQL endpoint refreshMetadata API so the table shows at once.
- **smoke-tsql:** The test checks two traps on the SQL endpoint. A recursive CTE must fail, and every NDC must keep its dashes.
- **Logs:** Each test writes a log to `infra/smoke/logs/<test>_<UTC time>.log`. Lines that start with `RESULT PASS`, `RESULT FAIL` or `RESULT INFO` are the outcome.

**Cost:** The tests draw a little capacity time. The capacity must be active.

```bash
uv run pharma-infra fabric smoke-load
uv run pharma-infra fabric smoke-tsql
```

### 8. Generate the data

The generator writes the parquet files and `data/manifest.json` on your machine. It prints the manifest hash, which must be `f9650b5a…98f1`. Keep the default seed. This step runs locally and costs nothing.

```bash
uv run pharma-data generate --seed 42 --out data/
```

### 9. Load the 14 Fabric tables

The command runs `pharma-load fabric` for every Fabric table in the manifest. It uploads each file with the OneLake DFS API and loads it with the Load Schema Table API. The loader calls the SQL endpoint refreshMetadata API after the tables land, and writes a JSON run log to `data/load-logs`.

- **Verify:** The command then runs `pharma-load verify --platform fabric`. Verify checks data only. It runs five checks against the manifest: `exists`, `types`, `row_count`, `fingerprint` and `extra_tables`. `--no-verify` skips it.

**Cost:** The load draws Fabric capacity. The capacity must be active.

```bash
uv run pharma-infra fabric load --dry-run
uv run pharma-infra fabric load
```

The verify summary reports 0 failed checks. A full load reports 143 checks.

### 10. Create the warehouse and the catalogs

A workspace admin with `CREATE CATALOG` on the metastore runs this step. `warehouse create` creates the serverless warehouse `pharma-serverless` and tags it `project=semantic-pharma`. `catalogs create` then creates the catalogs `pharma_demo` and `pharma_semantic`, their schemas and the staging volume.

- **Existing warehouse:** When `DATABRICKS_WAREHOUSE_ID` is set, every warehouse action uses that warehouse. `create` then reports it and creates nothing. To reuse a warehouse, set its id before you run `create`. A reused warehouse keeps its own auto-stop setting.
- **Warehouse by name:** With no id, `create` looks for the warehouse named in `DATABRICKS_WAREHOUSE_NAME`, default `pharma-serverless`. It reuses a same-name warehouse only when it has the tag `project=semantic-pharma`. A same-name warehouse without the tag stops `create` with an error. A same-name warehouse in `DELETED` or `DELETING` state counts as missing.
- **Size and auto-stop:** `DATABRICKS_WAREHOUSE_SIZE` defaults to 2X-Small. `DATABRICKS_WAREHOUSE_AUTO_STOP_MINS` defaults to 5.
- **Shared warehouse:** `warehouse stop` and `warehouse delete` refuse the shared warehouse `1ad956697a680c71`. `warehouse show` still works on it.
- **Adds to .env:** `warehouse create` writes `DATABRICKS_WAREHOUSE_ID`. `catalogs create` writes `PHARMA_STAGING_VOLUME_PATH`. It also writes `PHARMA_DEPLOYMENT_ID` when that is empty.
- **Deployment ID:** `PHARMA_DEPLOYMENT_ID` names this deployment. `catalogs create` puts it in the comment of each catalog it creates. Keep the value for as long as the resources exist.
- **Existing catalogs:** `catalogs create` stops before any change when `pharma_demo` or `pharma_semantic` exists without this deployment's marker. [Mark an existing object](#mark-an-existing-object) has the fix.

**Cost:** The warehouse bills about $3 per hour while it runs. It starts on create.

```bash
uv run pharma-infra databricks warehouse create --dry-run
uv run pharma-infra databricks warehouse create
uv run pharma-infra databricks catalogs create --dry-run
uv run pharma-infra databricks catalogs create
uv run pharma-infra databricks warehouse show
uv run pharma-infra databricks catalogs show
```

`warehouse show` prints the warehouse state and its JSON. `catalogs show` marks each catalog, schema and the staging volume present or missing. It exits 1 if any is missing.

### 11. Create the Databricks role principals

A Databricks account admin runs this step with the account profile. The command creates one account group and one service principal per role, named as in `eval/config/principals.yaml`. The roles are FIELD_SALES, COMP_ANALYST, MARKET_ACCESS and SUPPLY_PLANNER. It assigns each group to the workspace.

- **Secrets:** The command creates one OAuth secret per role. The secrets expire after `DATABRICKS_SP_SECRET_LIFETIME_SECONDS`, which defaults to 90 days. The benchmark code signs in as each role with OAuth M2M.
- **Adds to .env:** The command writes `PHARMA_DBX_<ROLE>_CLIENT_ID`, `PHARMA_DBX_<ROLE>_CLIENT_SECRET` and `PHARMA_DBX_<ROLE>_SECRET_EXPIRES` for each role. It also writes `DATABRICKS_HOST` when `.env` has none.
- **Secret expiry:** The expiry is a `YYYY-MM-DD` date in UTC, or `never`. For a kept secret with an empty expiry key, the command reads the principal's secrets from the account and writes that expiry. With several active secrets, it writes the earliest one and prints a WARN.
- **Duplicate names:** Every `principals` action stops when two groups or two principals share a role name. Delete or rename the extra ones by hand, then run the command again.

Principals and groups cost nothing.

```bash
uv run pharma-infra databricks principals create --dry-run
uv run pharma-infra databricks principals create
uv run pharma-infra databricks principals show
```

### 12. Create the Fabric role principals

This step is optional. The benchmark arms read the Fabric tables only through `supply_demo` on Databricks, so they do not use these apps. The Databricks principals from step 11 cannot sign in to Fabric. Each role needs its own Entra app to read the Fabric SQL endpoint directly.

- **Blocked for normal users:** The tenant's authorization policy sets `allowedToCreateApps` and `allowedToCreateSecurityGroups` to false. `principals create` then stops at `az ad group create` with "Insufficient privileges" and creates nothing.
- **Fix:** An Entra admin creates the four apps and the group `pharma-fabric-sps` with you as owner. `principals create` then reuses those objects.
- **Other fix:** An Entra admin gives you the Application Developer role and a role that can create security groups, such as Groups Administrator. Application Developer alone covers the apps but not the group.
- **App names:** The apps are `pharma-sp-field-sales`, `pharma-sp-comp-analyst`, `pharma-sp-market-access` and `pharma-sp-supply-planner`. The names come from `eval/config/principals.yaml`.
- **Creates:** The command adds each app to `pharma-fabric-sps` and gives each one Viewer on the workspace. It creates a client secret only for a role that has none in `.env`. The secrets expire after `FABRIC_PRINCIPAL_SECRET_DAYS`, which defaults to 30 and can be at most 365.
- **Adds to .env:** The command writes `AZURE_TENANT_ID`, plus `PHARMA_FABRIC_<ROLE>_CLIENT_ID` and `PHARMA_FABRIC_<ROLE>_CLIENT_SECRET` for each role.
- **After:** A Fabric admin allows `pharma-fabric-sps` under "Service principals can call Fabric public APIs", as in step 4.

Entra objects and workspace roles cost nothing.

```bash
uv run pharma-infra fabric principals create --dry-run
uv run pharma-infra fabric principals create
uv run pharma-infra fabric principals show
```

### 13. Federate the Fabric tables

Steps 4 and 6 must be done, and the capacity must be active. You need Azure Contributor, Fabric workspace admin and the metastore rights from "Admins you need". The command creates the Access Connector `pharma-onelake-connector` and gives its identity Contributor on the Fabric workspace. It then creates the storage credential `onelake_supply_cred`, the connection `onelake_supply_demo` and the foreign catalog `supply_demo`.

- **Names:** The foreign catalog lowercases table names. `dbo.MATERIAL_NDC_XREF` in Fabric is `supply_demo.dbo.material_ndc_xref` in Unity Catalog.
- **Settings:** `AZURE_ACCESS_CONNECTOR_NAME`, `DATABRICKS_ONELAKE_CREDENTIAL` and `DATABRICKS_ONELAKE_CONNECTION` override the three names.
- **Adds to .env:** The command writes `PHARMA_DEPLOYMENT_ID` when it is empty.
- **Existing objects:** The command puts the ownership marker in the comment of the credential, the connection and the foreign catalog. It stops before any change when one of them exists without this deployment's marker, or points at another target. [Mark an existing object](#mark-an-existing-object) has the fix.

**Cost:** These objects cost nothing by themselves. Each federated read uses warehouse time and Fabric capacity.

```bash
uv run pharma-infra databricks federation create --dry-run
uv run pharma-infra databricks federation create
uv run pharma-infra databricks federation show
```

### 14. Grant the role groups

A catalog owner or a metastore admin runs this step. The command grants each role group read access to `pharma_demo`, and to `supply_demo` when it exists. It grants the parts of `pharma_semantic` that arm D uses, and `CAN_USE` on the warehouse.

- **Arm D grants:** In `pharma_semantic`, roles get SELECT on the metric views, EXECUTE on the `tools` functions and BROWSE for `uc_describe`. They get no direct SELECT on `ref` or `memory`, because SQL function and view bodies run with the owner's privileges. Arm D reaches the reference sets and the prior decision through `uc_get_reference`.
- **Auditor:** All arms run as the same role principal, so grants cannot keep arms W and N out of `pharma_semantic`. The auditor flags any arm W or N statement that touches it.
- **Legacy grants:** Older versions granted `USE SCHEMA`, `SELECT` and `EXECUTE` on the whole `pharma_semantic` catalog. `grants` warns when the role groups still hold them. Add `--revoke-legacy` to revoke them.
- **Repeat:** The command grants on objects only when they exist. Step 19 runs it again after the deploy.

**Cost:** The grants use a few warehouse minutes and start the warehouse if it is stopped.

```bash
uv run pharma-infra databricks grants --dry-run
uv run pharma-infra databricks grants
```

### 15. Run the Databricks smoke tests

- **smoke-federation:** The test logs the warehouse version, which must be 2025.40 or later. It checks that the row count of `supply_demo.dbo.material_ndc_xref` matches the Lakehouse. It also checks that every NDC keeps its dashes.
- **smoke-cte:** The test runs a recursive CTE on the warehouse. A `PARSE_SYNTAX_ERROR` or `UNSUPPORTED_FEATURE` error records the CTE as not supported, with the version, for the BOM trace decision. Any other error writes a `RESULT FAIL` line and exits 1.
- **smoke-genie:** The test creates a smoke table and a smoke Genie space. A role principal then asks the space one question over one UC table and one federated table. Before it creates anything, it checks the role's client id, secret and workspace group. `GENIE_SMOKE_ROLE` picks the role, default SUPPLY_PLANNER.
- **Cleanup:** `teardown smoke --keep-fabric-table` removes the smoke objects and keeps the real `MATERIAL_NDC_XREF`. Set `GENIE_PARENT_PATH` so it can find and delete the smoke Genie space.

**Cost:** The tests use warehouse minutes and some Fabric capacity.

```bash
uv run pharma-infra databricks smoke-federation
uv run pharma-infra databricks smoke-cte
uv run pharma-infra databricks smoke-genie
uv run pharma-infra teardown smoke --keep-fabric-table
```

### 16. Load the 29 Databricks tables

The loader stages the parquet files in the UC volume and loads the 29 `pharma_demo` tables. Verify with `--platform all` then checks Databricks, Fabric and the `supply_demo` foreign catalog.

- **Foreign check:** The foreign catalog has no `information_schema`. Verify lists its tables with `SHOW TABLES` and reads its columns with `DESCRIBE TABLE`. It also compares each federated table's fingerprint with the Lakehouse.
- **Governed skips:** The `pharma_demo.core.ic_goal` row filter skips that table's `row_count` and `fingerprint`. The `pharma_demo.raw_3p.pathpt_lvl.pat_key` mask leaves that column out of the fingerprint. The admin sees governed values, so verify reports these checks as skipped.
- **Reload rule:** A reload replaces the tables and removes the comments, tags, constraints, masks and row filters. Day-to-day commands has the reload block.

**Cost:** The load uses warehouse minutes.

```bash
uv run pharma-load databricks --manifest data/manifest.json
uv run pharma-load verify --manifest data/manifest.json --platform all
```

Verify reports `0 failed` and `3 skipped (governed)`. The last full run reported 337 checks.

### 17. Compile, validate and preview the arm D layer

Put `GENIE_PARENT_PATH` and `PHARMA_PAGE_OWNER_ID` in `.env` first. `pharma-dbx` fills the plan's `WAREHOUSE_ID` from `DATABRICKS_WAREHOUSE_ID`, `PARENT_PATH` from `GENIE_PARENT_PATH` and `PAGE_OWNER_ID` from `PHARMA_PAGE_OWNER_ID`. A `--var KEY=VALUE` flag overrides any of them. `PARENT_PATH` is the workspace folder for the Genie space. `PAGE_OWNER_ID` owns the 28 knowledge pages.

- **Compile:** `compile` writes the layer into `data/semantic/databricks`. Do not compile into the committed `semantic/databricks`, because a test checks that tree against the test fixtures. The real compile differs from it in its manifest hash, the reference rows and the prior decision.
- **Validate:** `validate` creates each function and metric view of the plan in a scratch schema `pharma_semantic.validate_<8 hex digits>`. It reports every statement Databricks rejects, exits 1 if any fails, and drops the schema at the end. It needs `USE CATALOG` and `CREATE SCHEMA` on `pharma_semantic`.
- **Validate gap:** Validate does not check the fallback functions in `61_functions_bounded*.sql`. They are not in the deploy plan.
- **Dry run:** The dry run prints every step and makes no calls. Read it before the live run.
- **Profile:** `validate` and `deploy` use `DATABRICKS_CONFIG_PROFILE`. Pass `--profile` to use another one.

**Cost:** Compile and the dry run run locally. Validate uses a few warehouse minutes.

```bash
uv run pharma-dbx compile --manifest data/manifest.json --data data/ --out data/semantic/databricks
uv run pharma-dbx validate --plan data/semantic/databricks/deploy_plan.json
uv run pharma-dbx deploy --plan data/semantic/databricks/deploy_plan.json --dry-run
```

Fix every validate failure before step 18.

### 18. Deploy the arm D layer

A workspace admin runs this step. The deploy has three phases. `build` creates the schemas, reference tables, UC functions and metric views. `metadata` writes comments, constraints, certification tags, masks, row filters, domain tags and tag policies. `knowledge` creates the Domains, Pages and the Genie space.

The Pages API is gated at the account level, so a full deploy stops at the first Pages step. This block runs the phases and the knowledge sections without `pages`. When Pages is on for your account, a plain `deploy --plan` without `--only` or `--section` runs everything.

- **Build first:** Stop if `--only build` fails, and do not run `--only metadata`. The metadata phase sets masks and row filters that call functions from the build phase.
- **Genie space id:** Leave `PHARMA_GENIE_SPACE_ID` empty on the first deploy. Deploy then updates the one space with the same title and parent path, or creates one, and prints `Store PHARMA_GENIE_SPACE_ID=<id>`. Copy that id into `.env`. Later deploys pin that space. Arm D does not start without it.
- **Governance:** The default `--governance direct` applies direct masks and row filters. `--governance abac` instead creates the governed tag `pharma_governance` and runs `CREATE POLICY ... MATCH COLUMNS has_tag_value('pharma_governance', ...)`. Apply only one variant to a workspace, because a direct mask and an ABAC mask on the same column conflict.
- **Ownership check for one command:** Before its first step, `pharma-dbx deploy` reads the domains and the Genie space that this one command selects. It stops with no change if one lacks this deployment's marker. `--only build` and `--only metadata` select neither, so they check no owner. Set `PHARMA_DEPLOYMENT_ID` first, and add the marker to the description of a space or domain that already exists. See [Mark an existing object](#mark-an-existing-object).
- **Ownership check for a whole run:** `scripts/live/deploy_layers.py` and `scripts/live/redeploy_arm_d.py --live` run several deploy commands. Each script first checks the three catalogs, the domains and any Genie space that its run would change. If a check fails, the script names each object with the reason and stops with no change. The check needs `FABRIC_LAKEHOUSE_ID` once `supply_demo` exists. Tag policies hold no marker, so no command checks them. `scripts/live/redeploy_genie.py` runs one deploy command and needs no extra check.
- **Stop on error:** Deploy stops at the first failed step and names its index and section. Fix the cause and run it again. Deploy is safe to repeat.

**Cost:** The deploy uses warehouse minutes.

**Before you type these commands:** Check that the three catalogs, the domains and the Genie space hold this deployment's marker if they already exist. The first two commands check no owner, so a refusal at `domains` or `genie` comes after they have changed the workspace. The scripts above check everything first.

```bash
P=data/semantic/databricks/deploy_plan.json
uv run pharma-dbx deploy --plan "$P" --only build
uv run pharma-dbx deploy --plan "$P" --only metadata
uv run pharma-dbx deploy --plan "$P" --section domains
uv run pharma-dbx deploy --plan "$P" --section genie
```

`--section <name>` runs one plan section. `--step <index>` runs one step. The sections are `schemas`, `reference_load`, `functions`, `governance`, `metric_views`, `uc_comments`, `constraints`, `certification`, `policy_tags`, `governance_direct`, `governance_abac`, `domain_tags`, `tag_policies`, `domains`, `pages` and `genie`.

### 19. Grant again and take the snapshot

Set `PHARMA_GENIE_SPACE_ID` from step 18 first.

- **Table grants:** The second run adds SELECT on the `pharma_semantic` tables that the Genie space lists. It reads the list from `data/semantic/databricks/genie/serialized_space.json`, or from the committed copy when that file is missing. It skips any table that does not exist yet.
- **Genie space access:** Deploy creates the space with no grants. `grants` gives each role group `CAN_RUN` on the space in `PHARMA_GENIE_SPACE_ID`.
- **Genie space check:** `grants` then signs in as each role's service principal and reads the space. Each role gets a `PASS` or a `FAIL` line, and any `FAIL` exits 1. A role with no credentials in `.env` gets a `WARN`, and its check is skipped.
- **Ownership check:** `grants` first checks the marker of each catalog and of the Genie space, and stops with no change if one is missing. It needs `FABRIC_LAKEHOUSE_ID` once `supply_demo` exists. See [Mark an existing object](#mark-an-existing-object).
- **Snapshot:** `snapshot` prints the layer hash. The hash covers the Genie space, the UC metadata dump and the metric view YAML. The evaluation records it.

**Cost:** The grants use a few warehouse minutes. The snapshot runs locally.

```bash
uv run pharma-infra databricks grants
uv run pharma-dbx snapshot --dir data/semantic/databricks
```

The script `scripts/live/redeploy_arm_d.py` runs steps 17 to 19 in one run. Without `--live` it compiles, validates and prints the dry run, then stops. With `--live` it checks the owners right after the compile. It then validates, prints the dry run and goes on with build, metadata, domains, genie, grants and the snapshot. It stops at the first step that fails. It runs the guard checks of `deploy_layers.py --databricks-only` first, so it needs the live env file. The validate step uses warehouse minutes, so a plain run is not offline.

```bash
uv run python scripts/live/redeploy_arm_d.py
uv run python scripts/live/redeploy_arm_d.py --live
```

### 20. Stop the bill

Suspend keeps the workspace, the Lakehouse, the tables and the settings. The warehouse stops by itself after 5 idle minutes, and `stop` ends the bill at once. [teardown.md](teardown.md) has the daily stop checklist and the full teardown.

```bash
uv run pharma-infra fabric capacity suspend
uv run pharma-infra databricks warehouse stop
```

## Day-to-day commands

### Start and stop a session

Resume the capacity before any work that reads Fabric or `supply_demo`. While it is suspended, the workspace, the SQL endpoint and federated reads are unavailable.

**Cost:** The capacity bills about $0.36 per hour from `resume` until `suspend`.

```bash
uv run pharma-infra fabric capacity resume
uv run pharma-infra fabric capacity show
uv run pharma-infra fabric smoke-tsql
```

The Azure portal also shows the capacity, with Pause and Resume buttons. Search the portal for `pharmacap`. Stop with step 20 or [teardown.md](teardown.md).

### Reload the data

A reload replaces the `pharma_demo` tables and drops the deployed comments, tags, constraints, masks and row filters. Before the benchmark code binds a Databricks arm, it compares the deployed masks and row filters with the deploy files and stops if they differ. The metadata phase puts them back in one pass.

**Cost:** The loads use warehouse minutes and Fabric capacity.

```bash
uv run pharma-infra fabric load
uv run pharma-load databricks --manifest data/manifest.json
uv run pharma-load verify --manifest data/manifest.json --platform all
uv run pharma-dbx deploy --plan data/semantic/databricks/deploy_plan.json --only metadata
```

### Check settings and secret expiry

`env check` exits 1 when `.env` is missing, readable by other users or not ignored by git. It lists the names your shell overrides and the names in `.env.sample` that `.env` lacks. It prints `RESULT WARN` when a role secret expires in 1 to 14 days, and `RESULT FAIL` when it expires today or has expired.

```bash
uv run pharma-infra env check
```

To renew a Databricks role secret, empty that role's `PHARMA_DBX_<ROLE>_CLIENT_SECRET` in `.env` and run step 11 again.

### Mark an existing object

The create commands and `pharma-dbx deploy` mark each object they make. An object made before the marker existed has none, so the commands refuse to change or delete it. Someone must check the object and add the marker by hand. No command adds it to an existing object. `show` still works without the marker.

The marker is this exact text, with the value of `PHARMA_DEPLOYMENT_ID` from `.env`:

```text
[semantic-pharma deployment=<PHARMA_DEPLOYMENT_ID>]
```

1. Check in Databricks that the object belongs to this deployment. Do not mark an object that someone else uses.
2. Look at `PHARMA_DEPLOYMENT_ID` in `.env`. If it is empty, run `openssl rand -hex 16` and set the result there. Use the same value for every object.
3. Add the marker to the end of the object's comment or description with the command below for its type. The text must hold exactly one marker.
4. Run the command again. It checks the marker before it changes anything.

| Object | Where the marker goes | What must also match `.env` |
|---|---|---|
| Catalogs `pharma_demo` and `pharma_semantic` | Catalog comment | Nothing else |
| Storage credential `onelake_supply_cred` | Credential comment | The Access Connector in `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP` and `AZURE_ACCESS_CONNECTOR_NAME` |
| Connection `onelake_supply_demo` | Connection comment | `FABRIC_WORKSPACE_ID` and `DATABRICKS_ONELAKE_CREDENTIAL` |
| Foreign catalog `supply_demo` | Catalog comment | `DATABRICKS_ONELAKE_CONNECTION` and `FABRIC_LAKEHOUSE_ID` |
| The 7 domains | Domain description | Nothing else |
| Genie space of arm D | Space description | `PHARMA_GENIE_SPACE_TITLE` and `GENIE_PARENT_PATH`, when they are set |

**Not yet run live:** The commands below come from the Databricks docs and the help text of the Databricks CLI. Nobody has run them on these objects yet. Read each comment or description again after you change it.

First read the current comment of each catalog, connection and credential. Each command prints it in the `comment` field.

```bash
databricks catalogs get pharma_demo --profile pharma-admin
databricks catalogs get pharma_semantic --profile pharma-admin
databricks catalogs get supply_demo --profile pharma-admin
databricks connections get onelake_supply_demo --profile pharma-admin
databricks storage-credentials get onelake_supply_cred --profile pharma-admin
```

A new comment replaces the whole old one. Put the current text in place of `<current comment>`, so that it stays. Leave the placeholder out when the object has no comment. In the SQL statements, write a single quote in that text as `\'`.

Run these statements in the SQL editor for the three catalogs and the connection. You must own the object or have `MANAGE` on it. The syntax is in [COMMENT ON](https://learn.microsoft.com/en-us/azure/databricks/sql/language-manual/sql-ref-syntax-ddl-comment). That page covers catalogs in general and does not name foreign catalogs separately.

```sql
COMMENT ON CATALOG pharma_demo IS '<current comment> [semantic-pharma deployment=<PHARMA_DEPLOYMENT_ID>]';
COMMENT ON CATALOG pharma_semantic IS '<current comment> [semantic-pharma deployment=<PHARMA_DEPLOYMENT_ID>]';
COMMENT ON CATALOG supply_demo IS '<current comment> [semantic-pharma deployment=<PHARMA_DEPLOYMENT_ID>]';
COMMENT ON CONNECTION onelake_supply_demo IS '<current comment> [semantic-pharma deployment=<PHARMA_DEPLOYMENT_ID>]';
```

`COMMENT ON` has no form for a storage credential, so use the Databricks CLI for that one. You must own the credential. A metastore admin who does not own it can change only its owner. The options are in [the storage-credentials commands](https://learn.microsoft.com/en-us/azure/databricks/dev-tools/cli/reference/storage-credentials-commands).

```bash
databricks storage-credentials update onelake_supply_cred \
  --comment '<current comment> [semantic-pharma deployment=<PHARMA_DEPLOYMENT_ID>]' \
  --profile pharma-admin
```

A domain and a Genie space keep the marker in the description. Read it first. The first command also prints the `tag_key` that the domain update needs. The deploy dry run prints each domain as `domains/<domain id>`. The domain commands are in Public Preview.

```bash
databricks domains get-domain domains/<domain id> --profile pharma-admin
databricks genie get-space <PHARMA_GENIE_SPACE_ID> --profile pharma-admin
```

A new description also replaces the whole old one. A domain description holds at most 4096 characters, and the marker counts. Each command changes only the description.

```bash
databricks domains update-domain domains/<domain id> description <tag_key> \
  --description '<current description> [semantic-pharma deployment=<PHARMA_DEPLOYMENT_ID>]' \
  --profile pharma-admin
databricks genie update-space <PHARMA_GENIE_SPACE_ID> \
  --description '<current description> [semantic-pharma deployment=<PHARMA_DEPLOYMENT_ID>]' \
  --profile pharma-admin
```

Each command checks its own objects before its first change:

- **`teardown all`:** It checks the catalogs, the credential and the connection.
- **`databricks grants`:** It checks the three catalogs and the Genie space.
- **`pharma-dbx deploy`:** It checks the domains and the Genie space in the steps you select. A deploy of the `build` or `metadata` phase alone checks none of them.

### Refresh the SQL endpoint metadata

A table can take several minutes to appear on the SQL analytics endpoint after a load. Until then, a query fails with "Invalid object name". `pharma-load fabric` and `smoke-load` run this refresh after every load. Set the workspace id at the top from `.env` or from `fabric workspace show`.

```bash
FABRIC_WORKSPACE_ID="..."   # from uv run pharma-infra fabric workspace show
sql_endpoint_id="$(fab get semantic-pharma.Workspace/SUPPLY_DEMO.Lakehouse -q properties.sqlEndpointProperties.id)"
fab api -X post "workspaces/$FABRIC_WORKSPACE_ID/sqlEndpoints/$sql_endpoint_id/refreshMetadata" -i '{}'
```

### Run an ad hoc Fabric query

No `sqlcmd` install is needed. This uses the same `mssql-python` connection as the smoke tests. The endpoint speaks T-SQL. Use `TOP`, not `LIMIT`. Recursive CTEs are not supported.

```bash
DYLD_LIBRARY_PATH="$(brew --prefix openssl@3)/lib" uv run python - <<'EOF'
from pharma_infra.core.context import Context
from pharma_infra.core.sql import fabric_sql

ctx = Context.create(dry_run=False, assume_yes=True)
ctx.default_env("FABRIC_LAKEHOUSE_NAME", "SUPPLY_DEMO")
with fabric_sql(ctx.env) as engine:
    for row in engine.query("SELECT TOP 3 * FROM dbo.MATERIAL_NDC_XREF"):
        print(row)
EOF
```

### Look around with `fab`

`fab` paths use the form `<workspace>.Workspace/<item>.<type>`.

```bash
fab ls semantic-pharma.Workspace
fab ls semantic-pharma.Workspace/SUPPLY_DEMO.Lakehouse/Tables/dbo
fab get semantic-pharma.Workspace/SUPPLY_DEMO.Lakehouse -q properties.sqlEndpointProperties
fab acl ls semantic-pharma.Workspace
fab exists semantic-pharma.Workspace
```

### Fabric web UI

Open **https://app.fabric.microsoft.com** and sign in with your neo4j account. The page at fabric.microsoft.com that offers "Microsoft Fabric free" is a license sign-up. You do not need it.

| Task | Where |
|---|---|
| Open the workspace | Workspaces, then `semantic-pharma` |
| OneLake SAS setting | Workspace settings, then Delegated Settings, then OneLake settings |
| Workspace roles | Workspace, then Manage access |
| Tenant settings | Gear icon, then Admin portal, then Tenant settings. Only a Fabric admin can open it. |

### Names

| Object | Name |
|---|---|
| Resource group | `rg-semantic-pharma`, in `eastus` |
| Capacity | `pharmacap`, F2 |
| Workspace | `semantic-pharma` |
| Lakehouse | `SUPPLY_DEMO`, with schemas enabled. Tables live in `dbo`. |
| Smoke table | `dbo.MATERIAL_NDC_XREF` |
| Fabric role apps | `pharma-sp-field-sales`, `pharma-sp-comp-analyst`, `pharma-sp-market-access`, `pharma-sp-supply-planner` |
| Fabric role group | `pharma-fabric-sps` |
| Warehouse | `pharma-serverless`, tag `project=semantic-pharma` |
| Catalogs | `pharma_demo`, `pharma_semantic`, and the foreign catalog `supply_demo` |
| Federation objects | `pharma-onelake-connector`, `onelake_supply_cred`, `onelake_supply_demo` |

### Settings for the role sign-ins

The benchmark code runs arm SQL as the service principal of the question's role. It reads these names from the environment:

| Name | Value |
|---|---|
| `DATABRICKS_HOST` | The workspace URL |
| `PHARMA_DBX_<ROLE>_CLIENT_ID`, `PHARMA_DBX_<ROLE>_CLIENT_SECRET` | From step 11 |

`pharma-candidate --live` does not load `.env`, so set these names in the shell that runs it. That run takes its warehouse id and its AI Gateway profile from the `--live-config` file. `eval/config/q1-live.example.json` shows the keys.

`PHARMA_GENIE_SPACE_ID` comes from step 18. `pharma-infra databricks grants` and the scripts in `scripts/live/` read it.

## Check it worked

Run these after the setup. The capacity must be active.

```bash
uv run pharma-infra env check
uv run pharma-infra fabric capacity show
uv run pharma-infra fabric workspace show
uv run pharma-infra fabric smoke-tsql
uv run pharma-infra databricks warehouse show
uv run pharma-infra databricks catalogs show
uv run pharma-infra databricks federation show
uv run pharma-infra databricks smoke-federation
uv run pharma-load verify --manifest data/manifest.json --platform all
uv run pharma-infra databricks grants
```

- **Capacity:** `capacity show` prints `Active`.
- **Endpoint:** `smoke-tsql` logs `RESULT PASS` for both traps.
- **Catalogs:** `catalogs show` marks every catalog, schema and the volume present.
- **Federation:** `federation show` marks the connector, credential, connection and catalog present, and exits 1 if any is missing. `smoke-federation` logs `RESULT PASS`.
- **Data:** `pharma-load verify` reports 0 failed checks on all three targets. Expect 3 skipped checks for the `ic_goal` row filter and the `pathpt_lvl.pat_key` mask. Verify checks data only, so it does not compare comments or tags.
- **Roles:** `grants` prints a `PASS` line for each role on the Genie space.
- **Layer:** A second run of the step 18 block finishes with no errors. The `genie` section prints `Genie space updated`.
- **Fabric principals:** When you ran step 12, `uv run pharma-infra fabric principals show` lists four apps with future secret expiry dates. It never prints a secret.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| "OpenSSL library could not be loaded" | The Homebrew `openssl` alias points to OpenSSL 4. The ODBC driver loads only OpenSSL 1.0, 1.1 or 3. | Export `DYLD_LIBRARY_PATH="$(brew --prefix openssl@3)/lib"`, or allow the repo `.envrc` with direnv. [local-dev.md](local-dev.md#tls-on-macos) has the lasting fix. |
| "Invalid object name 'dbo.<table>'" after a load | The SQL endpoint metadata has not synced yet. | Run the refresh block in Day-to-day commands, or pass `--wait-seconds` to `pharma-load verify`. Its default is 600. |
| A Fabric command hangs or fails with capacity errors | The capacity is suspended. | Run `uv run pharma-infra fabric capacity resume`. |
| `UnsupportedOperationForSchemasEnabledLakehouse` | `fab table load` does not support a Lakehouse with schemas. | Load with `pharma-load fabric`, which uses the Load Schema Table API. |
| Federated read fails with 401 "Access token validation failed" | A OneLake SAS setting is off. | Check the tenant settings in step 4 and the workspace setting in step 6. |
| Federated read fails while Fabric works | The capacity is suspended, or the connector lost its workspace role. | Resume the capacity. Run `uv run pharma-infra databricks federation show` and check the workspace role. |
| `supply_demo` table not found | The foreign catalog lowercases table names. | Query `supply_demo.dbo.material_ndc_xref`, not `MATERIAL_NDC_XREF`. |
| "Insufficient privileges" from `fabric principals create` | The tenant blocks app and group creation for your account. | Follow the fixes in step 12, or skip step 12. |
| `databricks principals create` fails on auth | The account profile is missing, or you are not an account admin. | Log in with the account profile and set `DATABRICKS_ACCOUNT_PROFILE`. |
| A principals action stops on duplicate names | Two groups or two principals share a role name. | Delete or rename the extra ones by hand, then run the command again. |
| `warehouse create` stops on a same-name warehouse | A warehouse named `DATABRICKS_WAREHOUSE_NAME` lacks the tag `project=semantic-pharma`. | Set `DATABRICKS_WAREHOUSE_ID` to reuse it, or pick another `DATABRICKS_WAREHOUSE_NAME`. |
| "Cannot tell whether ... belongs to this deployment" | The object has no ownership marker, the marker is malformed, or a setting that the check needs is empty. The command changed nothing. | Check that the object is yours, then follow [Mark an existing object](#mark-an-existing-object). |
| "... does not belong to this deployment" | The marker holds another ID, or the object points at another target. The command changed nothing. | Point the settings in `.env` at this deployment's own resources. Leave the object alone. |
| `teardown all` prints "Teardown stopped before any delete." | An ownership check failed, or Databricks could not be read. | Fix the cause that the message names. To delete the Fabric resources alone, run the Fabric commands that the message lists. |
| `catalogs create` fails on storage | The metastore has no default storage root. | Set `DATABRICKS_CATALOG_STORAGE_ROOT` and run it again. |
| A role principal gets "permission denied" on `supply_demo` or `pharma_semantic` | The grants ran before the catalog or the layer existed. | Run `uv run pharma-infra databricks grants` again. |
| `genie_ask` says "does not have read permission for node", or `grants` prints `RESULT FAIL: <ROLE> cannot open Genie space` | The role group has no `CAN_RUN` on the Genie space. | Set `PHARMA_GENIE_SPACE_ID` in `.env`, then run `uv run pharma-infra databricks grants` again. |
| `pharma-load` says a setting is missing | The setting is empty or missing in `.env`. | Fill in the named setting in `.env`. |
| "live deploy needs --var ..." | A placeholder in the plan has no value. | Set the matching `.env` setting from step 17, or pass `--var KEY=VALUE`. |
| Deploy says the resource settings differ from the active environment | The plan was compiled under other catalog or resource names. | Compile again with the current `.env`, as in step 17. |
| Deploy stops on two matching Genie spaces | Two spaces share the same title and parent path. | Set `PHARMA_GENIE_SPACE_ID` to the space to keep, or pass `--var GENIE_SPACE_ID=...`. |
| A full deploy stops at the first Pages step | The Pages API is gated at the account level. | Run the step 18 block, which skips `pages`. |
| `--only metadata` fails on masks or row filters | The build phase failed or did not run. | Fix the build failure first, then run `--only build` and `--only metadata` again. |
| Arm D refuses to start after a reload | The reload removed the masks and row filters. | Run `uv run pharma-dbx deploy --plan data/semantic/databricks/deploy_plan.json --only metadata`. |
| `env check` prints `RESULT WARN` or `RESULT FAIL` for a role secret | The Databricks role secret expires soon or has expired. | Empty that role's `PHARMA_DBX_<ROLE>_CLIENT_SECRET` in `.env` and run step 11 again. |
| "Confirmation needed and stdin is not a terminal" | A script or an agent ran the command. | Add `--yes`. |
| A value in `.env` is ignored | Your shell sets the same name, and the shell wins. | Run `unset` on that name. `uv run pharma-infra env check` lists the names your shell overrides. |

## Notes

### Open items before a full deploy

- **Pages request shape:** The Pages body and path in `deploy_plan.json` are assumptions, because the Pages API is gated. The first live Pages deploy should send one page and stop on the first error.
- **Recursive CTE inside a SQL function:** This is unverified. If `smoke-cte` passes but the function fails, deploy uses `61_functions_bounded*.sql`.

### Why the deploy uses the SDK

The deploy uses the Databricks SDK for Python, plus SQL run through the Statement Execution API.

- **SQL-only objects:** Most of the layer has no declarative resource type in Declarative Automation Bundles, Terraform or the SDK. That covers UC functions, metric views, comments, informational constraints, tags, column masks and row filters. Databricks manages them with SQL DDL. The compiled `deploy_plan.json` holds that DDL, and the SDK runs it on the warehouse with `w.statement_execution.execute_statement`.
- **Typed API objects:** The Genie space and the Domains have typed SDK calls: `w.genie.create_space`, `w.genie.update_space` and `w.domains.create_domain`. The SDK checks the request shape.
- **Preview objects:** Pages have no SDK call yet. The client sends them with `w.api_client.do`.
- **Bundles:** Bundles support `genie_space`, `catalog`, `schema`, `volume` and `sql_warehouse`. They suit long-lived infrastructure deployed to several environments. This experiment uses one workspace and hashes the deployed layer into a snapshot. One SDK client running one compiled plan keeps that simple and reproducible.
- **Later:** The warehouse, catalogs, schemas and volume could move to a bundle later. That choice does not change the layer deploy.

## Sources

- `infra/README.md`: the run order, costs, open decisions and fallbacks.
- `semantic/databricks/README.md`: every deploy option and the idempotency rules.
- `uv run pharma-infra fabric -h` and `uv run pharma-infra databricks -h`: the current command lists.
