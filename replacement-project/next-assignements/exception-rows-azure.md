# Azure exception rows for Q12 and Q13

These rows come from metadata reads on 2026-12-19, run as the azure-rk-knight operator: C2 at 02:20Z and Stage A at 02:13Z. No new calls were made for this file. Each row has the form the check will match:

`privilege | securable type | full name | principal | inherited through`

"Inherited through" was not read directly. The C2 read listed each group's effective privileges per securable but not their source. A row is marked `direct (derived)` when the privilege is missing from the parent's and the metastore's effective rows, so it can only be granted on the securable itself.

## Q12. `account users` on the workspace default catalog

Ryan's option (a) would approve exactly these rows as a known limit. The CREATE rows are the write privileges that make this a C2 stop.

```text
USE_CATALOG | CATALOG | partner_demo_workspace_v2 | account users | direct (derived)
CREATE_FUNCTION | SCHEMA | partner_demo_workspace_v2.default | account users | direct (derived)
CREATE_MATERIALIZED_VIEW | SCHEMA | partner_demo_workspace_v2.default | account users | direct (derived)
CREATE_MODEL | SCHEMA | partner_demo_workspace_v2.default | account users | direct (derived)
CREATE_TABLE | SCHEMA | partner_demo_workspace_v2.default | account users | direct (derived)
CREATE_VOLUME | SCHEMA | partner_demo_workspace_v2.default | account users | direct (derived)
USE_SCHEMA | SCHEMA | partner_demo_workspace_v2.default | account users | direct (derived)
```

The same read also showed this row. It is read-only, not a write, and it applies to every catalog's `information_schema`. The check must match it too:

```text
USE_SCHEMA | SCHEMA | partner_demo_workspace_v2.information_schema | account users | direct (derived)
```

## Q13. Pay-per-token serving endpoints

Today the workspace lists 25 serving endpoints. All of them are `databricks-*` pay-per-token system endpoints with no endpoint id, so their access lists cannot be read. The reader does not exist yet, so its `permission_level` on each one is unread. As a reference point, the operator sees `CAN_MANAGE` on `databricks-claude-opus-5-5`.

Ryan chooses one of these:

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

The `system.ai` row could not be read. The operator lacks READ METADATA on that schema:

```text
EXECUTE | SCHEMA | system.ai | account users | unread
```

## Other `account users` rows seen in C2, not part of Q12 or Q13

None of these is a write. They are listed so the check can account for every row C2 found outside `pharma_demo`:

```text
USE_MARKETPLACE_ASSETS | METASTORE | (workspace metastore) | account users | direct (derived)
BROWSE | CATALOG | supplychain | account users | direct (derived)
USE_SCHEMA | SCHEMA | supplychain.information_schema | account users | direct (derived)
```

The operator's effective-grant reads were refused on `samples`, `system`, `boeing_test` and `wc_2026`. Their rows are unknown until SLICE.4 reads them as the reader.
