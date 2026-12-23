# Native Snowflake layer

`knowledge/` holds the Snowflake knowledge files [snowflake.md step 6.1]: the five
platform files, the metric specs and the certified queries, all with Snowflake names.
Write `${SNOWFLAKE_DATABASE}` for the database. The neutral files stay in
`semantic/shared/knowledge/`.

Each metric spec and certified query has a `graph_mapping`. It states the same facts
for the graph of arm N, and arm K never sees it.

## What has run on Snowflake

The layer was deployed and passed its preflight on a live account on 2026-12-16. A tool check then ran each arm S tool pair there, and no call failed. Commit `8267b0a9` deleted the check script.

The results were never checked against the golden answers. That check is step 9.3 of [`snowflake.md`](../../snowflake.md), and the Snowflake work is paused.

The offline tests only parse the SQL in the Snowflake dialect and check its tables and columns against `eval/config/tables.snowflake.json`.
