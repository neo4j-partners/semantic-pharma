# Azure exception rows for Q12 and Q13

These rows come from metadata reads on 2026-12-19, run as the azure-rk-knight operator: C2 at 02:20Z and Stage A at 02:13Z. One more read filled the metastore row's id: `metastores.current()` as the operator at 02:32Z. Each row has the form the check will match:

`privilege | securable type | full name | principal | inherited through`

"Inherited through" was not read directly. The C2 read listed each group's effective privileges per securable but not their source. A row is marked `direct (derived)` when the privilege is missing from the parent's and the metastore's effective rows, so it can only be granted on the securable itself.

The grant read keys an inherited row by its source: the type and name of the securable the grant is on. So each row here matches once, however many children inherit it. A direct row is keyed by the securable it is read on.

## Q12. `account users` rows outside the bench objects

The check refuses any row outside the bench warehouse, `pharma_demo`, its four schemas and its four tables, even a read-only one. Ryan's option (a) would approve exactly the rows in this section as known limits.

### The workspace default catalog

The CREATE rows are the write privileges that make this a C2 stop.

```text
USE_CATALOG | CATALOG | partner_demo_workspace_v2 | account users | direct (derived)
CREATE_FUNCTION | SCHEMA | partner_demo_workspace_v2.default | account users | direct (derived)
CREATE_MATERIALIZED_VIEW | SCHEMA | partner_demo_workspace_v2.default | account users | direct (derived)
CREATE_MODEL | SCHEMA | partner_demo_workspace_v2.default | account users | direct (derived)
CREATE_TABLE | SCHEMA | partner_demo_workspace_v2.default | account users | direct (derived)
CREATE_VOLUME | SCHEMA | partner_demo_workspace_v2.default | account users | direct (derived)
USE_SCHEMA | SCHEMA | partner_demo_workspace_v2.default | account users | direct (derived)
```

The same read also showed this read-only row:

```text
USE_SCHEMA | SCHEMA | partner_demo_workspace_v2.information_schema | account users | direct (derived)
```

### Other read-only rows

```text
USE_MARKETPLACE_ASSETS | METASTORE | 62b20e7e-cd6f-4c4f-9475-14dbf36230f5 | account users | direct (derived)
BROWSE | CATALOG | supplychain | account users | direct (derived)
USE_SCHEMA | SCHEMA | supplychain.information_schema | account users | direct (derived)
```

### Unread catalogs

The operator's effective-grant reads were refused on these catalogs, so their `account users` rows are unknown:

```text
unread | CATALOG | samples | account users | unread, SLICE.4 probes as the reader
unread | CATALOG | system | account users | unread, SLICE.4 probes as the reader
unread | CATALOG | boeing_test | account users | unread, SLICE.4 probes as the reader
unread | CATALOG | wc_2026 | account users | unread, SLICE.4 probes as the reader
```

## Q13. Pay-per-token serving endpoints

Today the workspace lists 25 serving endpoints. All of them are `databricks-*` pay-per-token system endpoints with no endpoint id, so their access lists cannot be read. The reader does not exist yet, so its `permission_level` on each one is unread. As a reference point, the operator sees `CAN_MANAGE` on `databricks-claude-opus-5-5`.

Option (a) approves CAN_QUERY on these endpoints only, never CAN_MANAGE. Ryan chooses one of these:

- **(a1) Exact names.** Approve exactly the 25 names below. A new endpoint stops the check.
- **(a2) A rule.** Approve any endpoint whose name starts with `databricks-` and that has no endpoint id. This also covers endpoints Databricks adds later.

```text
permission_level: unread | SERVING_ENDPOINT | databricks-bge-large-en | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-claude-haiku-4-5 | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-claude-haiku-5-5 | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-claude-opus-4-1 | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-claude-opus-4-5 | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-claude-opus-4-6 | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-claude-opus-4-7 | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-claude-opus-4-8 | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-claude-opus-5 | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-claude-opus-5-5 | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-claude-sonnet-4-5 | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-claude-sonnet-4-6 | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-claude-sonnet-5 | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-claude-sonnet-5-5 | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-gemma-3-12b | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-gpt-oss-120b | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-gpt-oss-20b | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-gte-large-en | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-llama-4-maverick | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-meta-llama-3-1-8b-instruct | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-meta-llama-3-3-70b-instruct | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-openjev-qwen35-4b | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-qwen3-embedding-0-6b | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-qwen3-next-80b-a3b-instruct | reader | unread
permission_level: unread | SERVING_ENDPOINT | databricks-qwen35-122b-a10b | reader | unread
```

The `system.ai` row could not be read. The operator lacks READ METADATA on that schema. It is a documented limit, not a code row: nothing reads it, so the exception constant must not carry it as a matchable row. Not checked, client-side only:

```text
EXECUTE | SCHEMA | system.ai | account users | unread
```
