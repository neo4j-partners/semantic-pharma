# Databricks semantic layer

This folder holds the arm D layer for phase P4a. `pharma-dbx compile` writes every file here from the shared knowledge and the C1 manifest. Only this README and the files in `governance/` are written by hand. Do not edit the generated files. Change the knowledge, the compilers or the governance files, then compile again.

The compile also writes `sql/` and `deploy_plan.json` to the output folder for review. They are not committed. Deploy and validate build the plan in memory from the compile inputs.

## Regenerate

```bash
uv run pharma-dbx compile --manifest <manifest.json> --data <generator data dir>
```

The default output is `data/semantic/databricks`. Use `--out semantic/databricks` with default resource settings to regenerate the committed fixture. For a separate deployment, use its own `PHARMA_ENV_FILE` and output directory. Deploy and validate check that the plan's resource settings match the active environment.

- **Inputs:** The compiler reads `semantic/shared/knowledge/`, the manifest, the reference rows under `<data>/knowledge/` and the dev questions in `eval/questions/dev.yaml`.
- **Artifact layout:** The compiler groups long SQL files by complete statements and records their order in `deploy_plan.json`. The reference compiles are checked for valid metadata and deployment targets.
- **Current inputs:** The committed files were compiled from the test fixture manifest, `tests/pharma_semantic_shared/fixtures/manifest.json`. Compile again once the generator writes the real manifest.

## Contents

| Path | What it holds |
| --- | --- |
| `sql/00_schemas.sql` | Compile output, not committed. The `metrics`, `ref`, `tools` and `memory` schemas in the `pharma_semantic` catalog. |
| `sql/10_uc_comments.sql` | Compile output, not committed. Table and column comments for the ratified tables and the governed deprecated or sandbox tables. Foreign tables get their docs in `ref.table_docs` instead. |
| `sql/20_constraints.sql` | Compile output, not committed. Informational primary and foreign keys on the Delta tables. |
| `sql/30_certification.sql` | Compile output, not committed. `system.certification_status` tags on tables and metric views. |
| `sql/31_policy_tags.sql` | Compile output, not committed. One `pharma_policy_<id>` tag per policy on each table and column it restricts. The value is the policy's effect. |
| `governance/40_governance.sql` | Hand-written, with the default names. The mask and row filter functions, then the direct masks and row filters. |
| `governance/41_governance_abac.sql` | Hand-written, with the default names. The ABAC variant of the same controls. |
| `sql/40_governance.sql`, `sql/41_governance_abac.sql` | Compile output, not committed. The two governance files with the environment's catalog names, group names and ABAC tag key. |
| `sql/50_reference_load*.sql` | Compile output, not committed. Reference sets, policies, table status and the prior decision memory. |
| `sql/60_functions*.sql` | Compile output, not committed. The UC functions behind arm D's tools. Each certified query in `semantic/shared/certified/` becomes one function, named after its file, with a recursive CTE. The other functions are `get_reference`, `check_policy`, `table_docs`, `join_paths` and `context_store`. |
| `sql/70_metric_views*.sql` | Compile output, not committed. The metric views. Their YAML is also in `metric_views/`. |
| `sql/80_domain_tags.sql` | Compile output, not committed. The tags that place tables and metric views in their domains. |
| `genie/serialized_space.json` | The Genie Agent space. |
| `genie/space.json` | The create and update request body for the space. |
| `knowledge/domains.json`, `knowledge/pages.json` | UC Domains and Pages. |
| `uc_metadata.json` | The UC metadata dump that the snapshot hashes. |
| `deploy_plan.json` | Compile output, not committed. Every deploy step in order. Deploy builds the same plan in memory. |
| `compile_report.md` | Counts, Genie limits, what was left out of the space and why. |
| `snapshot.json` | The C4 layer snapshot. |

## Deploy

```bash
uv run pharma-dbx deploy --dry-run --manifest <manifest.json> --data <data dir> \
  --var WAREHOUSE_ID=<id> --var PARENT_PATH=<path>
uv run pharma-dbx deploy --manifest <manifest.json> --data <data dir> \
  --profile <profile> --var WAREHOUSE_ID=<id> --var PARENT_PATH=<path> \
  --var PAGE_OWNER_ID=<id>
```

Deploy takes the compile inputs `--manifest`, `--data`, `--knowledge` and `--dev-questions`, and builds the deploy plan in memory from them. It writes no file. To deploy a reviewed compile instead, pass its plan with `--plan <out>/deploy_plan.json`. One of `--plan` and `--manifest` is required.

Deploy runs the plan in three phases:

1. **build:** The build phase creates the schemas, loads the reference tables and creates the functions and metric views.
2. **metadata:** The metadata phase writes comments, constraints, certification tags, policy tags and governance. It then creates or updates the governed tags of the Domains and sets the domain tags that use them.
3. **knowledge:** The knowledge phase creates or updates the Domains, the Pages and the Genie space.

With `--dry-run`, deploy prints each step and makes no calls. Without it, deploy runs live against the workspace of the `--profile` config profile.

A renamed semantic catalog gets its own Domain IDs, Knowledge Page names and
governed tag keys, including the ABAC tag. Use the compiled deploy plan for the
names, Page-to-Domain links and update paths for that catalog. Recompile older
plans for renamed catalogs before deploying.

### Live deploy

- **Before the first call:** Deploy checks the placeholders in the selected steps and requires a warehouse ID. It reads the warehouse ID, Genie parent path and Genie space ID from settings when present. Explicit `--var` values take precedence. The Genie space ID is optional. Deploy then prints one line with the host, the warehouse id, the governance variant, the phase filter and the number of steps.
- **SQL steps:** Each statement runs on the `WAREHOUSE_ID` warehouse through the Statement Execution API. Deploy polls it with a backoff capped at 10 seconds. A statement that runs for more than 30 minutes is canceled.
- **Errors:** Deploy stops at the first failed step. The error names the step index, the section and the first line of the SQL or the API call, followed by the server message. The command then exits with code 1.
- **Progress:** Deploy prints each step to stderr before it runs.
- **Genie space id:** At the end, deploy prints the Genie space ID. Set `PHARMA_GENIE_SPACE_ID` in the deployment settings or pass `--var GENIE_SPACE_ID=<id>` on later runs.

The Pages REST shape is unverified. Probe it with one step before a full run:

```bash
uv run pharma-dbx deploy --manifest <manifest.json> --data <data dir> \
  --profile <profile> --var WAREHOUSE_ID=<id> --var PAGE_OWNER_ID=<id> --step <index>
```

The index is the position in the `steps` list of the plan. Compile to a scratch folder, then `jq '.steps[<index>]' <out>/deploy_plan.json` shows the step.

### Deploy is idempotent

Deploy is safe to run again and again. A second run leaves the layer in the same state as the first.

- **SQL objects:** The SQL uses `CREATE SCHEMA IF NOT EXISTS`, `CREATE OR REPLACE`, `COMMENT ON` and `SET TAG`. Each of these overwrites the earlier value.
- **Constraints:** Each foreign key is dropped with `DROP CONSTRAINT IF EXISTS` before any key is added. Each primary key is then dropped the same way, and then the keys are added again.
- **Masks and row filters:** Each column mask and row filter is dropped before it is set. `DROP MASK` and `DROP ROW FILTER` do nothing when there is none.
- **Governed tags:** Each domain is built on an account-level governed tag, which the API calls a tag policy. Deploy gets each tag by its key through the SDK Tag Policies API. The `tag_policies` section runs in the metadata phase, just before the `domain_tags` section, so each tag exists before a `SET TAG` uses its key. It creates a missing tag with no allowed values, because `80_domain_tags.sql` sets key-only tags. It updates an existing tag when its description differs. A tag that already matches is left alone. Governed tags belong to the account, so a deploy to another workspace can create the tag between the lookup and the create. When the create fails because the tag already exists, deploy looks the tag up again and updates it. When only the description differs and the caller may not update the tag, deploy logs a warning and goes on. Any other difference, such as the allowed values, fails the step when the update is refused.
- **ABAC governed tag:** With `--governance abac`, the first step of the `governance_abac` section creates or updates the governed tag the same way. Its default key is `pharma_governance`. The tag allows one value per policy id that becomes a column mask or a row filter, the values the section's `SET TAG` statements set. It runs before any `SET TAG` or `CREATE POLICY` that uses the tag. The default `--governance direct` skips the whole section.
- **Domains:** Deploy gets each domain by its id through the SDK Domains API. It creates a missing domain. It updates an existing domain with an update mask that lists only the fields that differ. A domain that already matches is left alone.
- **Genie space:** A configured ID selects an existing space. Otherwise deploy looks for a matching title and parent path and creates a space when none matches. For renamed deployments, updates verify the selected space's title and configured parent. Use a deployment-specific title or a verified parent to distinguish the default title. An update does not move the space to a new parent path.
- **Pages:** Pages have no SDK API, so deploy sends the plan's REST call. It posts the create call first. When the server answers that the page already exists, deploy sends the same body to the `update_path` in the plan. Any other error stops the deploy.

### Tear down Domains

Deploy never deletes. To remove the Domains, delete each domain first with `w.domains.delete_domain("domains/<domain_id>")`. Then delete its governed tag with `w.tag_policies.delete_tag_policy("<tag_key>")`. The `domains` and `tag_policies` steps of `deploy_plan.json` list the ids and tag keys.

An `--governance abac` deploy also creates a governed tag. Drop the ABAC policies first with `DROP POLICY <name> ON SCHEMA <schema>`. Then call `w.tag_policies.delete_tag_policy("<tag_key>")` with the key from the first `governance_abac` step. The `CREATE OR REPLACE POLICY` steps after it hold the policy names and schemas.

### Re-run metadata after every data load

A data reload overwrites the table and column comments and tags. Deploy therefore runs the metadata phase on every run, after the build phase. After a reload on its own, re-apply only the metadata:

```bash
uv run pharma-dbx deploy --dry-run --manifest <manifest.json> --data <data dir> \
  --only metadata
```

The loader reads `PHARMA_STAGING_VOLUME_PATH` and `FABRIC_WORKSPACE_NAME`. Run the metadata phase after each load that uses them.

### Options

- **`--governance direct|abac`:** The flag picks one governance variant. The default is `direct`. Apply only one variant to a workspace, because a direct mask and an ABAC mask on the same column conflict.
- **`--var KEY=VALUE`:** The flag fills a `{{KEY}}` placeholder. The plan uses `WAREHOUSE_ID`, `PARENT_PATH`, `PAGE_OWNER_ID` and `GENIE_SPACE_ID`.
- **`--only build|metadata|knowledge`:** The flag runs one phase.
- **`--section <name>`:** The flag runs one plan section, for example `domains`, `pages` or `genie`.
- **`--step <index>`:** The flag runs the one step at that index of the plan's `steps` list. The filters combine, so a step outside the chosen governance variant or phase is an error.
- **`--profile <name>`:** The flag picks the Databricks config profile for a live deploy. The default is `DATABRICKS_CONFIG_PROFILE`.
- **`--dry-run`:** The flag prints the steps and makes no calls.

## Validate

Some SQL runs in DuckDB but fails in Unity Catalog, so the DuckDB tests cannot catch it. Validate checks the functions and metric views against the workspace before a deploy, without touching the deployed layer:

```bash
uv run pharma-dbx validate --dry-run --manifest <manifest.json> --data <data dir>
uv run pharma-dbx validate --manifest <manifest.json> --data <data dir> \
  --profile <profile> --var WAREHOUSE_ID=<id>
```

- **Scratch schema:** Validate creates a new schema `pharma_semantic.validate_<hex>`, with a random suffix, and drops it with `CASCADE` when it ends. It drops it on success, on failure and on Ctrl-C. When the drop fails, validate prints the `DROP SCHEMA` statement to run by hand.
- **Statements:** Validate runs each function and metric view step of the plan, in plan order. It moves only the name after `CREATE OR REPLACE FUNCTION` or `CREATE OR REPLACE VIEW` into the scratch schema, and the object keeps its own name. The body is unchanged, so it reads the same tables as a deploy.
- **Errors:** A rejected statement does not stop the run. Validate prints each failure with its step index, section, object name and server message. It exits with code 1 when any statement failed, and with code 0 when all passed.
- **Privileges:** The caller needs `USE CATALOG` and `CREATE SCHEMA` on `pharma_semantic`, and the same reads as a deploy.
- **Options:** Validate takes `--plan` or the compile inputs, `--governance`, `--var`, `--profile` and `--dry-run` as deploy does. `WAREHOUSE_ID` is required for a live run. With `--dry-run`, validate prints the statements and makes no calls.
- **Limits:** Validate creates the objects only and does not call them, so it catches errors at create time.

## Snapshot

```bash
uv run pharma-dbx snapshot
uv run pharma-dbx snapshot --serialized-space <exported space.json>
```

The snapshot hashes the Genie `serialized_space`, the UC metadata dump and the metric view YAML. With `--serialized-space` it hashes a space exported from the workspace instead of the compiled one.

## Arm D tools

`pharma_semantic.databricks.tools` holds the SQL and the result shaping behind arm D's eight `uc_` tools: `uc_get_context`, `uc_describe_object`, `uc_query_metric`, `uc_join_path`, `uc_trace_supply_exposure`, `uc_shortest_bom_path`, `uc_get_reference` and `uc_check_policy`. `src/pharma_eval/tools/databricks.py` binds them as the agent's tools, and each statement runs as the question's principal.

## Preview features

The layer relies on these features. Confirm each one at G3.

- **Recursive CTE:** Recursive CTEs need DBR 17.0. The certified query functions use them inside a SQL function, and B1 deployed them in that form.
- **Metric view agent metadata:** Display names, synonyms and formats need DBR 17.3.
- **ABAC:** ABAC policies are in Beta.
- **Pages and Domains:** Both are previews. The domain body follows the `Domain` type and the governed tag body follows the `TagPolicy` type in databricks-sdk 0.170.0. The Pages REST shape is an assumption.
- **Genie space fields:** Column configs, join specs, snippets and benchmarks follow the version 2 export. Their shapes are assumptions.
