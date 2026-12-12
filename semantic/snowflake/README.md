# Native Snowflake layer

`knowledge/` holds the Snowflake knowledge files [snowflake.md step 6.1]: the five
platform files, the metric specs and the certified queries, all with Snowflake names.
Write `${SNOWFLAKE_DATABASE}` for the database. The neutral files stay in
`semantic/shared/knowledge/`.

Each metric spec and certified query has a `graph_mapping`. It states the same facts
for the graph of arm N, and arm K never sees it.

## UNTESTED

Nothing here has run on a Snowflake account.

- Semantic views built from the metric specs are UNTESTED.
- Recursive SQL functions built from the certified queries are UNTESTED. This includes
  the recursive CTEs, the `ARRAY_*` functions and `LATERAL FLATTEN`.

The offline tests only parse the SQL in the Snowflake dialect and check its tables and
columns against `eval/config/tables.snowflake.json`. The live proof against the golden
answers is step 9.3.
