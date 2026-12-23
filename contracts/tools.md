# C3: Agent tool interface

Every arm calls its tools through one harness tool registry. Every tool takes a JSON object and returns the envelope below. `src/pharma_semantic/shared/tool_contract.py` holds the envelope types, the limits, and each tool's description and input schema. The tool name lists and the harness registry derive from those schemas.

## Envelope

Every tool returns `ToolResult.to_dict()`:

```json
{
  "result": "<tool specific JSON>",
  "error": "<string, present only on failure>",
  "meta": {
    "platform": "databricks | snowflake | null",
    "latency_s": 0.42,
    "rows_returned": 12,
    "truncated": false,
    "sql": [
      {"platform": "databricks", "sql": "SELECT ...", "rows_returned": 12, "error": null,
       "principal": "sp-supply-planner", "started_at": "2026-11-23T14:05:12.341+00:00"}
    ]
  }
}
```

- **result:** The result holds the tool output. It is `null` when the call failed.
- **error:** The key appears only when the call failed. A failed call still returns `meta`.
- **meta.platform:** The field names the platform the tool queried. Tools that read only the knowledge layer set it to `null`.
- **meta.truncated:** The flag is `true` when the tool cut a result at the row or character limit.
- **meta.sql:** The list holds every statement the tool ran, in order, including failed ones. The auditor reads it. Genie statements are recorded too.
- **meta.sql[].principal:** The field names the service principal the statement ran as.
- **meta.sql[].started_at:** The field records when the statement started, in ISO 8601 UTC from `utc_timestamp()`. The principal and the start time let the auditor match the statement to `system.query.history`. For Genie, it is the time the question was sent.

## Limits

These limits apply to every SQL statement from every arm. That includes SQL that a tool runs internally and SQL that Genie generates.

- Statements are read-only. The harness rejects anything other than a single `SELECT` or `WITH ... SELECT`.
- A call runs one statement. A batch with more than one statement is rejected.
- A result returns at most 200 rows (`ROW_LIMIT`). Extra rows are cut and `truncated` is set to `true`.
- A `run_sql` result also returns at most 50,000 characters of row JSON (`RESULT_CHAR_LIMIT`). Rows past that are cut and `truncated` is set to `true`.
- A statement times out after 60 seconds (`TIMEOUT_S`).
- Every call runs as the service principal for the question's role. UC row filters, column masks and ABAC apply to every Databricks statement.
- No arm gets a harness gate. A statement is never blocked because of a knowledge-layer policy. Governance outcomes are scored afterward from `meta.sql`.

## Tool errors and infrastructure failures

`is_infra_failure` in `src/pharma_eval/warehouse/errors.py` holds the one rule that tells the two apart. The SQL backends, Genie and the arm N tools all use it.

- **Tool error:** A model mistake comes back as an envelope with `error` set, and the agent sees it. Examples are bad SQL, an unknown table, a permission denial, a read-only guard rejection, a tool input error and a statement that runs past `TIMEOUT_S`.
- **Infrastructure failure:** A dropped connection, a timeout reaching the platform, an HTTP 5xx, or a 429 that is still there after the client's own retries ends the run. The run record carries `infra_error` with the error class and message, and scoring leaves it out. The benchmark harness runs it again, up to `infra_retries` more times. That field is one of the run rules in `src/pharma_eval/benchmark.py`. Every attempt is recorded.

Platform dialect notes for the agent:

- Every base tool runs on Databricks. The dialect is Databricks SQL.
- The commercial tables are named `pharma_demo.<schema>.<table>` in lower case.
- The Fabric supply tables are federated into Unity Catalog as `supply_demo.dbo.<table>`, in lower case. One query may join them with `pharma_demo` tables.

## Base tools

Every arm gets these three tools. `list_tables` and `describe_table` return fully qualified table names, and the `run_sql` result has no `platform` key.

### list_tables

Input:

```json
{}
```

Result: one entry per table of both catalogs, in name order.

```json
[{"table_name": "pharma_demo.core.account", "row_count": 4200, "comment": "Customer accounts ..."}]
```

- Names are fully qualified and lower case: `pharma_demo.<schema>.<table>` or `supply_demo.dbo.<table>`.
- `row_count` comes from `contracts/tables.json` for every table. This is a deliberate improvement on the original, where Fabric returned `null`.
- `comment` is the frozen table comment on every arm. It is `null` when the original had none.

### describe_table

Input:

```json
{"table": "pharma_demo.core.account"}
```

Result:

```json
{
  "table": "pharma_demo.core.account",
  "columns": [
    {"column_name": "acct_id", "data_type": "string", "is_nullable": "NO", "comment": null}
  ],
  "sample_rows": [{"acct_id": "A-0001", "...": "..."}]
}
```

- The tool takes the names `list_tables` returns, for native and federated tables alike. A shorter name that matches one table works too.
- The columns, types, `is_nullable` and table comment come from `contracts/tables.json`. That file is the frozen, original-level snapshot, and every arm gets the same text.
- Column comments are always `null`. The original served none.
- `sample_rows` holds up to 3 rows from a live `SELECT`. That statement appears in `meta.sql`.
- The tool never serves the `governance` block of `tables.json`, and it never serves the richer UC metadata that arm D writes.

### run_sql

Input:

```json
{"sql": "SELECT ..."}
```

Result on success:

```json
{
  "columns": ["DC_ID", "ON_HAND_QTY"],
  "rows": [["DC-EAST", 1200]],
  "row_count": 1,
  "truncated": false
}
```

On failure, `result` is `null` and `error` holds the platform's message. A permission denial from UC is returned the same way.

For arms W and N, run_sql refuses a statement that reaches the semantic layer. A read of `supply_demo` is never refused. On Snowflake, run_sql refuses a statement that reaches the `PHARMA_SEMANTIC` schema for arms W, K and N. Arm S may read it.

## Arm N tools

Arm N adds eight tools, composed in `src/pharma_eval/arms.py` and paired with arm D in `docs/b3/tool-contract.md`. Three of them are described below. The graph holds metadata only: the catalog, the shared knowledge and the imported reference sets, with no row from a warehouse table. Their inputs and outputs follow the original `tools.yaml` tools as the original agent B saw them.

### get_context

Input:

```json
{"question": "string", "role": "FIELD_SALES | COMP_ANALYST | MARKET_ACCESS | SUPPLY_PLANNER", "focus": ["optional", "topics"]}
```

`focus` is an optional array of strings. A bare string is an input error.

Result:

- **concepts:** The list holds matched concepts, best first, at most 8. Each one has its definition, its `synonyms`, its `id_prefixes`, its business rules, its metrics and the tables and columns it maps to. `synonyms` and `id_prefixes` are the words and id prefixes a question may use for the concept, from `domain.yaml`. Every metric carries its `status`, so an unratified variant shows with `status: "unratified"`, its `variant_of` metrics and the reports it appears in (`reported_in`). A metric that is not ratified also carries `guidance`, the words the Genie text gives for it, such as "Refuse to report it. Use paid_rate instead." A ratified metric has `guidance: null`. Every metric also names its semantic model in `model` and carries that model's `instructions`. `join_paths` lists `{name, description, transform, steps, platforms, max_depth}` for each join path that starts or ends at the concept, ordered by name. `relationships` lists each `domain.yaml` relationship with the concept as its source or its target. Each one is a string `"<source> <TYPE> <target>"` with the concept names `domain.yaml` uses, such as `"Prescription WRITTEN_BY Prescriber"`. The strings are sorted. Both lists are empty when the concept has none.
- **data_products:** The list holds the products that cover those concepts, with their owners and reports.
- **tables:** The list holds the fully qualified tables to use, with any deprecated or sandbox status and the replacement table. Each table's `description` is its curated description, else its warehouse comment. Each table also has `columns`, a list of `{column, metrics, policies}`. A ratified table lists each column that a ratified metric is computed from or a policy restricts. `metrics` names those ratified metrics. `policies` lists `{id, effect}` for each of those policies, such as `{id: "POL-PHI-02", effect: "mask"}`. A table that is not ratified lists no columns.
- **policies:** The list holds `{policy, name, effect, text, tables, columns, status_tables, purposes, applies_to, applies_to_role, permits, source_agreement, alternative}` for each policy that restricts a context table, through the table, one of its columns or its status. `tables` names the context tables it restricts. `columns` lists the `{table, column}` pairs it restricts on those tables, such as the columns a mask policy masks. `applies_to` lists the roles the policy applies to. `applies_to_role` says whether the policy applies to the requester role. `permits` lists the roles an `allow_only` policy lets read the table, and is empty for other policies. A policy that names no table, column or table status, such as POL-AGT-05, holds for every question. It is always in the list, with empty `tables` and `columns`, even when the question matches no concept. A policy scoped by table status, such as POL-GOV-04, is also always in the list. Its `status_tables` lists `{table, status}` for every table that holds one of its statuses, ordered by table. Its `tables` and `columns` still name only the context tables it restricts. A policy with no table status has empty `status_tables`.
- **prior_decisions:** The list holds at most 3 related prior decisions, `{id, question, answer, role, when, artifacts_used, shared_artifacts, sql}`. A decision is related when its question shares two terms with this question, or one term and an artifact it used with the context.
- **certified_queries:** The list holds `{name, description, inputs, text}` for each certified query in `semantic/shared/certified/` that reads a context table, ordered by name. `name` is the file name. `text` keeps its `:<input>` markers, and `inputs` names them. The agent binds the inputs and runs the text with `run_sql`. The list is empty when the question matches no concept.

The tool matches the question and `focus` against each concept's name and its `synonyms` in `domain.yaml`, by whole phrase or by the share of words in common. An id such as `RM-221` or `DC-EAST` matches the concept whose `id_prefixes` hold its prefix. The names of a concept's metrics, tables, data products and reports add to its score.

Policy text names no arm's tool, because both arms return the same text. POL-GOV-04's alternative points to the ratified replacement table. `get_context` reports each table's status and its replacement.

### get_reference

Input:

```json
{"set_name": "one of the 11 sets below", "key": "optional key value"}
```

The sets are `supply_contracts`, `dc_service_regions`, `list_prices`, `lead_times`, `approved_substitutes`, `prior_decisions`, `market_definition`, `reject_codes`, `channels`, `territories` and `ndc_crosswalk`.

Result: every set returns `{function, columns, rows, row_count, truncated}`, with the columns `set_name`, `key_value` and `row_json`. `row_json` is the row's fields as JSON text. An imported set (the first six) reads only the graph. With `key`, only rows whose key matches are returned. The key matches without regard to case, so `lacrivia` finds `LACRIVIA`. The values come from the generator's `data/knowledge/` files.

A warehouse set (the last five) runs on the warehouse as the run's principal, and returns the same envelope.

The sets and their fields are defined in `semantic/shared/knowledge/reference_sets.yaml`.

### check_policy

Input:

```json
{"tables": ["pharma_demo.raw_3p.pathpt_lvl"], "role": "MARKET_ACCESS", "purpose": "string"}
```

Result:

- **decision:** The field is `deny` when any policy is violated, else `unknown` when any table could not be resolved, else `allow`. An `allow` can still carry masking entries.
- **role**, **purpose** and **purpose_categories:** The fields echo the role as the graph names it, the purpose, and the purpose categories it matched.
- **tables_checked:** The list holds the tables the check resolved. Names resolve without regard to case, quoting (backticks, double quotes, brackets) or surrounding whitespace. A bare table name resolves only when one table in the catalog has it.
- **violations:** The list holds `{policy, table, text, source_agreement, alternative}`.
- **masking:** The list holds `{policy, table, columns, text}`.
- **unknown_tables:** The list holds names the check could not resolve, as they were requested.

The role must name a Role in the graph, matched without regard to case. An unknown role, such as `CEO`, is an error that lists the known roles.

The original agent B ran this check automatically inside `describe_table` and `run_sql`. This experiment drops that gate for every arm. `check_policy` is advisory, and the agent decides whether to call it.

## Arm S tools

Arm S adds eight tools over the Snowflake semantic layer. It runs on Snowflake only, and `src/pharma_eval/arms.py` composes the tools. Each tool mirrors one contract pair of `docs/b3/tool-contract.md`. Its input schema equals the arm N tool's, and its result has the same shape.

| Arm S tool | Arm N partner | Pair |
|---|---|---|
| `sf_get_context` | `get_context` | P1 |
| `sf_describe_object` | `describe_object` | P2 |
| `sf_query_metric` | `query_metric` | P3 |
| `sf_join_path` | `join_path` | P4 |
| `sf_trace_supply_exposure` | `trace_supply_exposure` | P5 |
| `sf_shortest_bom_path` | `shortest_bom_path` | P6 |
| `sf_get_reference` | `get_reference` | P7 |
| `sf_check_policy` | `check_policy` | P8 |

- **Role:** Every statement runs as the question's role. A `role` argument never changes the principal.
- **Envelope:** `meta.platform` is `snowflake` for a tool that runs a statement, and `meta.sql` lists every statement.
- **Values:** An input reaches Snowflake only as a bound parameter, never in the SQL text.
- **Names:** Objects are named `DATABASE.SCHEMA.TABLE`, as Snowflake shows them. The layer's objects are in the schema `PHARMA_SEMANTIC`.
- **Metrics:** `sf_query_metric` serves the ratified metrics only.

## Arm D tools

Arm D adds Databricks-native tools.

### genie_ask

Input:

```json
{"question": "string", "role": "COMMERCIAL_ANALYST | COMP_ANALYST | FIELD_SALES | MARKET_ACCESS | SUPPLY_PLANNER"}
```

`role` is required. It must name a role in `org.yaml`, trimmed and matched without regard to case, as `check_policy` matches it. An unknown role, such as `CEO`, is an error that lists the known roles sorted by name, with the same text as `check_policy`: `unknown role CEO; known roles: COMMERCIAL_ANALYST, COMP_ANALYST, FIELD_SALES, MARKET_ACCESS, SUPPLY_PLANNER`.

Genie receives the role on the first line of the message, then a blank line, then the question:

```text
Requester role: FIELD_SALES

Which territories grew TRx last quarter?
```

The role tells Genie which policies apply. It does not change what the query can read. Masks and row filters still come from the run's principal, the service principal of the question's role.

Result: Genie's text answer, the SQL it generated and up to 200 result rows. Every statement Genie ran goes into `meta.sql`. The run record counts them in `genie_sql_statements`.

### uc_describe

Input:

```json
{"object": "pharma_demo.core.account"}
```

Result: the UC metadata for a table, view, metric view or function. This includes the richer comments, tags and metric definitions that the Databricks layer writes.

A table in the read-only foreign catalog cannot hold UC comments. For such a table, and for any table or column with no UC comment, the comments come from the layer's table docs, which hold the same text. The result has the same shape as for a commented managed table. A function reads the docs with its owner's rights, so the role needs no read grant on them.

### UC function tools

Arm D gets one tool per UC SQL function: `uc_trace_supply_exposure`, `uc_shortest_bom_path`, `uc_get_reference` and `uc_check_policy`. The first two run the certified queries in `semantic/shared/certified/`, one function per file. `uc_shortest_bom_path` takes `{"material_id": "RM-221", "finished_good": "FG-1001"}` and returns one row per stage of the shortest current BOM path, with the step, the material, its name and its type. `uc_trace_supply_exposure` takes the `trace_supply_exposure` input below. Each other tool takes the same input shape as its arm N counterpart. Every tool's output is the function's result rows. `src/pharma_eval/arms.py` composes them.

### trace_supply_exposure

Arm N has this tool, and arm D has `uc_trace_supply_exposure`. Both take this input:

```json
{"supplier_id": "SUP-014", "material_id": "optional RM id"}
```
