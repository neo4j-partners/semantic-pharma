# Neo4j semantic layer design: this repo and neocarta

This report compares two graph models. The first is the Neo4j semantic layer in this repo. The second is [neo4j-labs/neocarta](https://github.com/neo4j-labs/neocarta) at commit `ba6bf7945bf9c60640c664a03ccc26d0013996bf`, dated 2026-08-03. The report covers only what metadata each graph stores, where each piece comes from, and what the agent reads at query time.

Paths in this repo are plain, such as `semantic/neo4j/load.cypher`. Paths in neocarta carry an `nc:` prefix and are relative to the neocarta repository root, such as `nc:neocarta/enums.py`. neocarta was read as text only. None of its code was run.

## Refactor recommendation

**Keep the manifest as the benchmark catalog.** Use the existing [catalog reader](../src/pharma_semantic/neo4j/catalog.py#L28) to read a frozen list of tables and columns. Keep definitions, policies, reference sets, transformed joins and metric approvals in the project's curated knowledge. Each platform builds from those inputs independently.

- **Catalog imports:** If a live connector is useful, test it against recorded metadata first. Map each external name to one logical table or column. Reject ambiguous matches, disable value sampling and report additions, edits and removals before accepting a new snapshot.
- **Search:** Keep the [shared matcher](../src/pharma_semantic/shared/concept_match.py#L113) as the baseline. Test another search method in a separately selected arm. Use the same graph, prompt, model and questions. Record the search configuration and index version separately from the graph snapshot.
- **Graph ownership:** Give the project compiler sole responsibility for the benchmark graph. Write experimental indexes outside its exported properties. A repeated import must produce the same catalog and graph for the same inputs.
- **Decision:** Keep neocarta optional. The comparison below records a source review of one revision. It establishes no measured search gain or live connector compatibility.

See the [target architecture](design/target-architecture.md#knowledge-layers) and [implementation checks](design/architecture-refactor-plan.md#knowledge-layer-work). The [knowledge layers guide](knowledge-layers.md) covers the current platform builds.

## Summary

**Potential uses:** The reviewed revision offers live catalog readers and full-text, vector and hybrid search over table, column and metric descriptions. Its OSI connector reads the same OSI 0.1.1 format as `semantic/shared/knowledge/semantic_model.yaml`. A connector could supply a draft catalog for validation before the project freezes its manifest.

**Project responsibilities:** The curated graph adds concepts with typed links, standards, join transformations, metric approvals, table lifecycle, access policies, business rules, data products, reports, reference rows and decision traces. These account for 20 of its 27 labels.

**How the designs differ:** This repo compiles a curated knowledge base into a closed, deterministic graph. Every build wipes the graph and loads the plan, and `pharma-neo snapshot` hashes a sorted export. neocarta harvests whatever the sources expose into an open, additive graph. Its loader MERGEs with `ON CREATE` semantics and never deletes, so a re-ingest does not refresh edited comments or drop removed tables.

## 1. This repo's layer

![This repo's Neo4j semantic layer](images/layer-design/repo-neo4j-model.svg)

### How the graph is built

The model defines 27 node labels, each with one key property. The map is `NODE_KEYS` in `src/pharma_semantic/neo4j/model.py:23-55`. `semantic/neo4j/schema.cypher` gives each label a uniqueness constraint on that key.

`build_plan` in `src/pharma_semantic/neo4j/build.py:70-85` fills a `LoadPlan` in three steps:

1. It adds one `Layer` node with the manifest's `asOf`, `manifestHash` and `seed`.
2. `compile_catalog` in `src/pharma_semantic/neo4j/catalog.py:62-126` adds `Database`, `Schema`, `Table` and `Column`. It reads them from the C1 manifest through `ManifestCatalogReader`. The module docstring at `catalog.py:1-11` says a live `information_schema` reader "would implement the same interface once the platforms are loaded". No such reader exists today.
3. `compile_semantics` in `src/pharma_semantic/neo4j/semantic.py:70` and `compile_reference` in `src/pharma_semantic/neo4j/reference.py:47` add the curated labels from `semantic/shared/knowledge/*.yaml`, `semantic/shared/certified/*.sql` and `semantic/shared/knowledge/reference/*.json`.

`pharma-neo build` wipes the graph. `load` in `build.py:95-124` then applies the schema and runs the statements in `semantic/neo4j/load.cypher`. There is one node statement per key name, such as `node_fqName` at `load.cypher:19`. Each one runs `MERGE` on the key and `SET n += row.props`, so a rebuild overwrites changed properties. There is one relationship statement per key pair, such as `rel_fqName_fqName` at `load.cypher:73`. Concept-to-concept links use a dynamic type in `rel_concept_to_concept` at `load.cypher:131`. The prune statements at `load.cypher:139-173` run last, from `prune` at `build.py:127`. They `DETACH DELETE` every node of a managed label whose key the plan does not hold.

`semantic/neo4j/snapshot.cypher` reads every managed node and relationship. `src/pharma_semantic/neo4j/snapshot.py:121` turns the rows into a sorted Cypher export and hashes it with SHA-256. The same inputs always give the same hash.

The graph holds metadata only. `semantic/neo4j/README.md:7` states that the build reads no row from a Fabric or Databricks source table.

### Labels, relationships and sources

The "Read" column says whether an arm N tool query in `semantic/neo4j/tools.cypher` reads the label.

| Label | Key | Other properties | Relationships out | Source | Read |
|---|---|---|---|---|---|
| Layer | name | asOf, manifestHash, seed | none | `data/manifest.json` via `build.py:70-85` | no |
| Database | name | platform | HAS_SCHEMA to Schema | `data/manifest.json` via `catalog.py:62-126` | yes |
| Schema | fqName | name, database, platform | HAS_TABLE to Table | `data/manifest.json` via `catalog.py` | no |
| Table | fqName | name, platform, namespace, federatedName, path, rowCount, contentHash, comment, description, status, statusReason, aliases | HAS_COLUMN to Column; REPLACED_BY to Table | manifest; comment from `warehouse_metadata.yaml`; description from `table_descriptions.yaml`; status and REPLACED_BY from `table_status.yaml` | yes |
| Column | fqName | name, table, dataType, ordinal, comment, description, notNull | none | manifest; `table_descriptions.yaml`; notNull from `warehouse_metadata.yaml` | yes |
| Team | name | description | OWNS_RULE, OWNS_POLICY, OWNS, PUBLISHES | `org.yaml` via `semantic.py:120` | yes |
| Role | name | team, description | MEMBER_OF to Team | `org.yaml` | yes |
| Standard | key | name, uri | none | `domain.yaml` via `semantic.py:130` | yes |
| StandardTerm | id | term, standard | IN_STANDARD to Standard | `domain.yaml` | yes |
| Concept | id | name, area, definition, synonyms, idPrefixes | MAPPED_TO to Table and Column; ALIGNED_WITH to StandardTerm; 33 typed links to Concept | `domain.yaml`, links at lines 217-249 | yes |
| SemanticModel | name | description, instructions | HAS_DATASET to Table with fields, primaryKey, description; HAS_JOIN; HAS_METRIC | `semantic_model.yaml` via `semantic.py:167` | yes |
| Join | id | name, model, fromDataset, toDataset, fromColumns, toColumns | HAS_SOURCE_TABLE, HAS_TARGET_TABLE to Table | `semantic_model.yaml` | no |
| Metric | name | description, expression, model, status, ratifiedBy | MEASURES to Concept; RATIFIED_BY to Team; COMPUTED_FROM to Column; VARIANT_OF to Metric | `semantic_model.yaml` plus `metric_links.yaml` | yes |
| JoinPath | name | description, platforms, transform, maxDepth, steps | FROM_CONCEPT, TO_CONCEPT to Concept; USES_COLUMN to Column with table | `join_paths.yaml` via `semantic.py:239` | yes |
| BusinessRule | id | name, owner, text | APPLIES_TO to Concept | `business_rules.yaml` via `semantic.py:279` | yes |
| Policy | id | name, sourceAgreement, effect, text, purposes, tableStatus, owner, alternative | RESTRICTS to Table and Column; APPLIES_TO, PERMITS to Role | `policies.yaml` | yes |
| DataProduct | id | name, owner, status, description | INCLUDES to Table; REALIZES to Concept | `data_products.yaml` via `semantic.py:329` | yes |
| Report | name | owner, description | READS to Table; HAS_METRIC to Metric | `data_products.yaml` | yes |
| CertifiedQuery | name | description, text, inputs | READS to Table | `semantic/shared/certified/*.sql` via `semantic.py:99`, parsed with sqlglot in `src/pharma_semantic/shared/certified.py` | yes |
| ReferenceSet | name | kind, source, key, fields, rowCount, columns, join | GOVERNED_BY to BusinessRule; HAS_ROW to ReferenceRow; SOURCED_FROM to Table | `reference_sets.yaml` via `reference.py:47-110` | yes |
| ReferenceRow | id | set, ordinal, keyValues, data | none | `knowledge/reference/*.json` | yes |
| SupplyContract | accountId | account, tier, expires | none | `knowledge/reference/*.json` via `reference.py:111` | no |
| State | code | none | none | `reference.py:120` | no |
| LeadTime | id | materialTyp, materialId, transitDays, makeDays, qcDays, note | none | `reference.py:126` | no |
| DecisionTrace | id | question, answer, role, when, artifactsUsed | MADE_BY to Role; USED to Table, Concept, DataProduct, JoinPath or Metric; HAS_STEP to SqlStep | `reference.py:169` | yes |
| SqlStep | id | ordinal, platform, sql | none | `reference.py:169` | yes |
| MedicinalProduct | name | none | APPROVED_SUBSTITUTE to MedicinalProduct with condition | `reference.py:142` | no |

Team owns and publishes through these relationships: OWNS_RULE to BusinessRule, OWNS_POLICY to Policy, OWNS to DataProduct and PUBLISHES to Report.

### What the agent reads at query time

Arm N has eight graph tools: `get_context`, `describe_object`, `query_metric`, `join_path`, `trace_supply_exposure`, `shortest_bom_path`, `get_reference` and `check_policy`. `neo4j_tools` in `src/pharma_eval/tools/neo4j.py` builds them for a benchmark arm. `NeoTools` in `src/pharma_semantic/neo4j/tools.py` serves the same names to `pharma-neo serve`.

- **get_context:** The [arm N tool](../src/pharma_eval/tools/neo4j.py#L209) reads `context_terms` from the graph. It passes synonyms, ID prefixes, metric names, tables, products and reports to the shared `match_concepts` function. The function keeps up to eight matches and returns them in name order. The [Databricks tool](../src/pharma_semantic/databricks/tools.py#L785) uses the same matcher.
- **Platforms and people:** `context_platforms`, `context_teams` and `context_roles` return the platforms, teams and roles.
- **Concept detail:** `context_concepts` at `tools.cypher:24` returns each chosen concept's rules, metrics with status, instructions, variants and reports, its mapped tables and columns, its join paths, its concept links and its standard terms.
- **Table detail:** `context_tables` at `tools.cypher:147` returns status, replacement, reason, description and comment. It lists columns only for ratified tables. It lists only the columns that a ratified metric is computed from or that a policy restricts.
- **More context:** `context_products`, `context_decisions` and `context_certified` return data products, prior decisions with their SQL steps, and certified query text.
- **Other tools:** `describe_object`, `metric_spec` and `join_paths` serve `describe_object`, `query_metric` and `join_path`. `certified_query` gives `trace_supply_exposure` and `shortest_bom_path` their SQL text.
- **get_reference:** The tool reads `reference_imported` at `tools.cypher:286` for an imported set. It runs the lookup for a warehouse set on the warehouse.
- **check_policy:** The tool reads `policy_tables`, `policy_roles` and `policy_rules`. Table names resolve through `Table.aliases`.

Column data types do not come from the graph. The base tools `list_tables`, `describe_table` and `run_sql` in `src/pharma_eval/tools/warehouse.py` serve a table catalog built from `contracts/tables.json`.

Seven labels are stored but read by no arm N tool. They are Layer, Schema, Join, SupplyContract, State, LeadTime and MedicinalProduct.

## 2. neocarta's model

![neocarta graph model](images/layer-design/neocarta-model.svg)

### How the graph is built

neocarta defines its labels in `nc:neocarta/enums.py` and its node and relationship shapes as Pydantic models under `nc:neocarta/data_model/`. Connectors under `nc:neocarta/connectors/` extract from a source, transform rows into those models, and load them.

- **Keys:** Every node MERGEs on `id`. The node query builder is at `nc:neocarta/ingest/utils.py:194`. Constraints on `id` are in `nc:neocarta/ingest/rdbms/constraints.py`.
- **Updates:** With `overwrite_existing=False`, properties are set only `ON CREATE`. The branch is at `nc:neocarta/ingest/utils.py:204-218`. The OSI loader defaults to `False` at `nc:neocarta/connectors/osi/load.py:57`.
- **Deletes:** A text search of `nc:neocarta/` finds no `DELETE` statement. `nc:neocarta/connectors/databricks/README.md:169-174` says re-ingest "does not refresh changed metadata" and "does not remove tables, columns, or edges that were dropped at the source".
- **Embeddings:** `LiteLLMEmbeddingsConnector` embeds each node's `description` into an `embedding` property, for the labels the caller names. It creates a cosine vector index per label. The source is `nc:neocarta/enrichment/embeddings/README.md:7-27`.
- **Full-text:** `create_full_text_index` in `nc:neocarta/ingest/indexes.py:57-90` indexes `name` and `description`. The RDBMS loader calls it for Schema, Table, Column, BusinessTerm and GovernanceTagKey at `nc:neocarta/ingest/rdbms/load.py:164-557`.

### Labels, relationships and sources

The "Read" column says whether a Cypher file under `nc:neocarta/_mcp/cypher/` matches the label. This is a text search, not a run.

| Label | Key | Other properties | Relationships out | Source | Read |
|---|---|---|---|---|---|
| Database | id | name, platform, service, description, embedding | HAS_SCHEMA to Schema | `nc:neocarta/data_model/schema/rdbms/models.py:8` | yes |
| Schema | id | name, description, embedding | HAS_TABLE to Table | same file | yes |
| Table | id | name, description, embedding | HAS_COLUMN to Column; HAS_ASPECT | same file | yes |
| Column | id | name, description, type, nullable, is_primary_key, is_foreign_key, embedding | REFERENCES to Column with criteria; HAS_VALUE to Value | same file, `models.py:56` and `models.py:112-125` | yes |
| Value | id | value | none | `nc:neocarta/data_model/instance/models.py:8` | yes |
| Glossary | id | name, description, resource_path | HAS_CATEGORY to Category | `nc:neocarta/data_model/glossary/models.py` | no |
| Category | id | name, description, resource_path | HAS_BUSINESS_TERM to BusinessTerm | same file | no |
| BusinessTerm | id | name, description, embedding, resource_path | none; Column, Table, Schema and Metric point to it with TAGGED_WITH | same file, `models.py:72-78` | yes |
| GovernanceTagKey | id | name, description, embedding | HAS_VALUE_OPTION to GovernanceTagValue | `nc:neocarta/data_model/governance/models.py:34` | no |
| GovernanceTagValue | id | name, description | none | same file, line 54 | no |
| GovernanceTag | id | key, value | HAS_DEFINITION to GovernanceTagValue; Column, Table and Schema point to it with TAGGED_WITH | same file, lines 72-136 | no |
| Query | id | name, content, description, embedding | USES_TABLE to Table; USES_COLUMN to Column; DEFINES to CTE | `nc:neocarta/data_model/query/models.py` | no |
| CTE | id | name, definition, query_id | none | same file | no |
| Domain, with OsiSemanticModel | id | name, description, embedding, osi_version | HAS_TABLE to Table; HAS_METRIC to Metric; HAS_QUERY to Query; HAS_ASPECT | `nc:neocarta/data_model/osi/models.py:15-37` | yes |
| OsiTable, on Table | id | source, primary_key, unique_keys | as Table | `osi/models.py:38` | yes |
| OsiColumn, on Column | id | label, is_time_dimension | HAS_EXPRESSION to Expression; USED_IN_JOIN to Join | `osi/models.py:65` | yes |
| Metric | id | name, description, embedding | HAS_EXPRESSION to Expression; TAGGED_WITH to BusinessTerm | `osi/models.py:83` | yes |
| Expression | id | dialect, expression | none | `osi/models.py:125` | yes |
| Join | id | name, from_columns, to_columns | HAS_SOURCE_TABLE, HAS_TARGET_TABLE to Table | `osi/models.py:135-157` | yes |
| Aspect, with OsiAiContext | id | data, a JSON string of instructions, synonyms and examples | none | `osi/models.py:94-115` | yes |
| Aspect, with OsiCustomExtensions | id | data, vendor_name | none | `osi/models.py:116` | not checked |
| `__neocarta_graph__` | singleton | initial_version, latest_version, create_date, last_updated | none | `nc:neocarta/data_model/metadata/models.py` | no |

HAS_ASPECT can start at Domain, Schema, Table, Column, Query, Metric or Join, per `osi/models.py:158-175`.

### Where each piece comes from

- **Databricks:** `DatabricksSchemaConnector` reads `<catalog>.information_schema` views `schemata`, `tables`, `columns`, `table_constraints`, `key_column_usage` and `referential_constraints`. The list is at `nc:neocarta/connectors/databricks/README.md:126-137`. The UC `comment` becomes `description` at `nc:neocarta/connectors/databricks/schema/extract.py:239`, `:288` and `:333`. Value samples run `collect_set` per column, which reads table data. It is on by default with 10 values, per `README.md:163-168`. Keys appear only when tables declare constraints, per `README.md:175-178`. Cross-catalog foreign keys are skipped, per `README.md:183`.
- **Databricks tags:** `DatabricksTagsConnector` loads tag-policy definitions only. Assignments are "a planned follow-up", per `nc:neocarta/connectors/databricks/README.md:207-222`.
- **JDBC:** `JdbcSchemaConnector` runs the SchemaCrawler CLI and writes Database, Schema, Table, Column and REFERENCES. It writes no Value nodes. The source is `nc:neocarta/connectors/jdbc/README.md:1-50`.
- **Query logs:** Query nodes, USES_TABLE and USES_COLUMN come from BigQuery and Snowflake logs and the generic `query_log` connector. JOIN conditions found in logged SQL become the `criteria` property on Column REFERENCES Column, per `nc:neocarta/connectors/query_log/README.md:18`.
- **OSI:** The OSI connector ingests and exports OSI 0.1.1 YAML. Each `ai_context` synonym becomes a BusinessTerm merged on `name`, per `nc:neocarta/connectors/osi/README.md:93-99`. A `dataset.source` must be a 3-part name or a SQL query.
- **Glossary:** The Dataplex connector writes Glossary, Category, BusinessTerm and TAGGED_WITH edges, per `nc:neocarta/connectors/dataplex/glossary/transform.py:24-124`.

### What the agent reads at query time

neocarta serves the graph through an MCP server. Its tools are registered in `nc:neocarta/_mcp/tools/*.py`.

- **Catalog tools:** `list_schemas`, `list_tables_by_schema` and `get_full_metadata_schema` are in `catalog.py:18-58`.
- **Search tools:** `get_context_by_table_*`, `get_context_by_column_*` and `get_context_by_metric_*` come in full-text, vector, hybrid and business-term hybrid forms. They are in `full_text_search.py`, `vector_search.py`, `hybrid_search.py` and `hybrid_business_term_search.py`. A schema-and-table vector search is at `vector_search.py:187`.
- **OSI tools:** `list_domains`, `list_metrics_by_domain`, `get_domain_context` and `get_metric_expression` are in `osi_catalog.py`, `osi_domain.py` and `osi_definitions.py`.
- **Return shape:** A table result carries columns with type, nullability, example values, key type, references, expressions and aspects. It also carries joins, primary key and search scores. The models are in `nc:neocarta/_mcp/models.py:6-103`.

A text search of `nc:neocarta/_mcp/cypher/` finds no match for GovernanceTag, Query, CTE, Glossary or Category. The MCP tools appear to leave those labels unread.

## 3. Side by side

![What each graph stores](images/layer-design/comparison.svg)

| Topic | This repo | neocarta |
|---|---|---|
| Catalog source | The C1 manifest, frozen, through `ManifestCatalogReader` in `catalog.py` | Live `information_schema`, UC REST, JDBC, BigQuery or Snowflake |
| Node key | A natural key per label: name, fqName, id, key, accountId or code | `id` on every label |
| Table text | `comment` from the warehouse plus a curated `description` | `description`, filled from the source comment |
| Column facts | dataType, ordinal, notNull, comment, description | type, nullable, is_primary_key, is_foreign_key, description |
| Keys between tables | None in the graph. Join knowledge lives in JoinPath and Join. | Declared PK and FK as Column REFERENCES Column, plus join criteria mined from query logs |
| Sample values | None. The graph holds metadata only. | Value nodes from `collect_set`, on by default |
| Semantic model | SemanticModel, Join, Metric from OSI-shaped YAML | Domain:OsiSemanticModel, Join, Metric, Expression, Aspect from OSI YAML |
| Metric trust | status, ratifiedBy, RATIFIED_BY, VARIANT_OF, COMPUTED_FROM | None |
| Business meaning | Concept with definition, synonyms, id prefixes, 33 typed links and standard alignment | BusinessTerm in a Glossary and Category tree, linked by TAGGED_WITH |
| Cross-platform joins | JoinPath with transform, maxDepth, ordered steps and platforms | None |
| Table lifecycle | status, statusReason, REPLACED_BY, aliases | None |
| Access control | Policy with effect, purposes, tableStatus and roles, read by `check_policy` | Governance tag definitions; no MCP tool reads them |
| Business rules | BusinessRule linked to Concept and ReferenceSet | Documented as Not Implemented |
| Products and reports | DataProduct and Report | None |
| Query knowledge | Two CertifiedQuery nodes with text and READS | Query and CTE from logs with USES_TABLE and USES_COLUMN |
| Reference data | ReferenceSet and ReferenceRow, plus typed facts | None |
| Decision memory | DecisionTrace and SqlStep | None |
| Retrieval | Word match over concept names, synonyms and id prefixes | Full-text, vector and hybrid search over descriptions |
| Refresh | Full rebuild. The build wipes the graph and loads the plan again. | Additive. Properties set on create only; nothing deleted. |
| Provenance | Layer node with manifest hash; sorted export with SHA-256 | `__neocarta_graph__` with version and dates |

## 4. How neocarta would have helped

### What neocarta could replace

**In `load.cypher`:** The statements in `load.cypher` are generic. One statement serves every label that shares a key name. neocarta would not remove any statement, because the curated labels still need them. It would replace the catalog rows that feed four of them:

- `node_name` for Database, at `load.cypher:13`.
- `node_fqName` for Schema, Table and Column, at `load.cypher:19`.
- `rel_name_fqName` for HAS_SCHEMA, at `load.cypher:57`.
- `rel_fqName_fqName` for HAS_TABLE and HAS_COLUMN, at `load.cypher:73`.

The Python behind those rows is `compile_catalog` and `ManifestCatalogReader` in `catalog.py`. A neocarta Databricks harvest is the live `information_schema` reader that `catalog.py:5` says is missing.

**In the semantic model:** neocarta's OSI connector could load `semantic_model.yaml` in place of `_models` in `semantic.py:167-238`. It would produce Domain, Join and Metric nodes and keep ordered join columns. It would also round-trip the file back to YAML.

**At query time:** Search could help when a question uses different words from the indexed terms. Measure whether a new method finds more relevant concepts and whether those matches improve the final answers.

**Extra facts:** neocarta would add declared keys and value samples. The Databricks layer already writes informational PK and FK constraints from the join paths, at `src/pharma_semantic/databricks/uc_metadata.py:304-315`. A neocarta harvest after that deploy would read those keys back as REFERENCES, within one catalog only.

**In `snapshot.cypher`:** neocarta replaces nothing here. It has no deterministic export. Its `__neocarta_graph__` node records versions and dates, not a content hash.

### What this repo would still add

- Concept nodes with definitions, id prefixes and 33 typed links. A neocarta BusinessTerm has a name and a description only. TAGGED_WITH cannot carry `[Material, COMPONENT_OF, Material]`.
- Standard and StandardTerm alignment to FHIR, IDMP, NDC, NCPDP, ATC, GS1 and ISA95.
- JoinPath with `transform`, `maxDepth` and ordered `steps`. The cross-platform NDC join strips dashes, so no declared foreign key can express it.
- Metric status, ratifier, VARIANT_OF and COMPUTED_FROM. `context_tables` uses these to pick which columns to show.
- Table status, REPLACED_BY and aliases. `check_policy` resolves table names through aliases.
- Policy, Role and Team, with deny, allow_only and mask effects.
- BusinessRule, DataProduct, Report, CertifiedQuery, ReferenceSet, ReferenceRow, DecisionTrace and SqlStep.
- The full rebuild, the Layer node and the snapshot hash.

### Fit problems

- **Refresh:** neocarta's loader is additive. This repo's build wipes the graph before it loads the plan. A neocarta harvest would have to run again after each build.
- **Keys:** neocarta keys every node on `id`. This repo keys Table and Column on `fqName`. The two loaders would create separate Table nodes unless the ids match the fqNames.
- **Metadata only:** Value sampling reads table rows. It would break the rule in `semantic/neo4j/README.md:7` unless `value_sample_limit=0` is set.
- **Snapshot:** `snapshot_nodes` returns `properties(n)`. Embedding vectors written onto Table or Column nodes would enter the hash.
- **Fabric:** neocarta has no Fabric connector. The JDBC connector lists SQL Server among its targets. Whether it reads a Fabric warehouse is not shown in neocarta's docs.

### Verdict

The strongest candidates for a separate trial are catalog import and search. The overlap covers Database, Schema, Table, Column, SemanticModel, Join and part of Metric. The project still needs concept links, metric approval, transformed joins, policies, table status and reference data. Test each candidate independently so any improvement can be traced to one change.

## neocarta claims not verified

- **Fabric through JDBC:** No file in neocarta mentions Fabric. The SQL Server support in `nc:neocarta/connectors/jdbc/README.md:179` may or may not reach a Fabric warehouse.
- **MCP reads:** The "Read" column for neocarta comes from a text search of `nc:neocarta/_mcp/cypher/`. No tool was run. `OsiCustomExtensions` was not checked.
- **Query-log joins:** `nc:README.md:274` says the BigQuery logs connector discovers "Join relationships between tables". The query_log README says these become REFERENCES criteria. The BigQuery logs transform code was not read.
- **Embedding scope:** The embeddings README shows Table and Column as example labels. Which labels a default run embeds was not checked.
- **Overwrite default for the RDBMS loader:** The OSI loader defaults `overwrite_existing` to `False`. The Databricks README states the RDBMS loader uses `ON CREATE`. The RDBMS loader's own default was not read.
