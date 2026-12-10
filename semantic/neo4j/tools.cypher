// Read statements behind the arm N tools (contracts/tools.md, C3, and the
// B3 pairs of docs/b3/tool-contract.md).
// src/pharma_semantic/neo4j/tools.py runs them and shapes the results.
// Every value travels as a parameter.

// name: context_terms
// One row per concept with the words get_context matches a question against:
// its synonyms, its id prefixes and the names of its metrics, tables, data
// products and the reports that show its metrics.
CYPHER 25
MATCH (c:Concept)
RETURN c.name AS concept,
       coalesce(c.synonyms, []) AS synonyms,
       coalesce(c.idPrefixes, []) AS id_prefixes,
       COLLECT { MATCH (m:Metric)-[:MEASURES]->(c) RETURN m.name } AS metrics,
       COLLECT { MATCH (c)-[:MAPPED_TO]->(t:Table) RETURN t.name } AS tables,
       COLLECT { MATCH (p:DataProduct)-[:REALIZES]->(c) RETURN p.name } AS products,
       COLLECT {
         MATCH (r:Report)-[:HAS_METRIC]->(:Metric)-[:MEASURES]->(c)
         RETURN DISTINCT r.name
       } AS reports
ORDER BY concept

// name: context_concepts
// The concept's synonyms and id prefixes, the words a question may use for it.
// Every metric of the concept, ratified or not, with its status, its semantic
// model and that model's instructions. The join paths that start or end at the
// concept, its domain.yaml relationships as [source, TYPE, target], and the
// standard terms it aligns with.
CYPHER 25
UNWIND $names AS conceptName
MATCH (c:Concept {name: conceptName})
RETURN c.id AS id,
       c.name AS name,
       c.area AS area,
       c.definition AS definition,
       coalesce(c.synonyms, []) AS synonyms,
       coalesce(c.idPrefixes, []) AS id_prefixes,
       COLLECT {
         MATCH (r:BusinessRule)-[:APPLIES_TO]->(c)
         WITH r ORDER BY r.id
         RETURN r {.id, .name, .owner, .text}
       } AS business_rules,
       COLLECT {
         MATCH (m:Metric)-[:MEASURES]->(c)
         WITH m ORDER BY m.name
         RETURN m {
           .name, .description, .expression, .status, .model,
           ratified_by: m.ratifiedBy,
           instructions: head(COLLECT {
             MATCH (s:SemanticModel {name: m.model})
             RETURN s.instructions
           }),
           variant_of: COLLECT {
             MATCH (m)-[:VARIANT_OF]->(v:Metric)
             WITH v ORDER BY v.name
             RETURN v.name
           },
           reported_in: COLLECT {
             MATCH (r:Report)-[:HAS_METRIC]->(m)
             WITH r ORDER BY r.name
             RETURN r.name
           }
         }
       } AS metrics,
       COLLECT {
         MATCH (c)-[:MAPPED_TO]->(t:Table)
         WITH t ORDER BY t.fqName
         RETURN {
           table: t.fqName,
           columns: COLLECT {
             MATCH (c)-[:MAPPED_TO]->(col:Column)<-[:HAS_COLUMN]-(t)
             WITH col ORDER BY col.ordinal
             RETURN col.name
           }
         }
       } AS maps_to,
       COLLECT {
         MATCH (j:JoinPath)-[:FROM_CONCEPT|TO_CONCEPT]->(c)
         WITH DISTINCT j ORDER BY j.name
         RETURN j {
           .name, .description, .transform, .steps, .platforms,
           max_depth: j.maxDepth
         }
       } AS join_paths,
       COLLECT {
         MATCH (c)-[r]-(:Concept)
         WITH DISTINCT r
         RETURN [startNode(r).name, type(r), endNode(r).name]
       } AS relationships,
       COLLECT {
         MATCH (c)-[:ALIGNED_WITH]->(st:StandardTerm)-[:IN_STANDARD]->(s:Standard)
         WITH s, st ORDER BY s.key, st.term
         RETURN {standard: s.key, name: s.name, uri: s.uri, term: st.term}
       } AS aligned_with

// name: context_platforms
// Each platform get_context lists: its description and its physical names.
CYPHER 25
MATCH (d:Database)
WHERE d.description IS NOT NULL
RETURN d.platform AS name,
       d.description AS description,
       d.physicalNames AS physical_names
ORDER BY name

// name: context_teams
CYPHER 25
MATCH (t:Team)
RETURN t.name AS name, t.description AS description
ORDER BY name

// name: context_roles
CYPHER 25
MATCH (r:Role)
RETURN r.name AS name, r.team AS team, r.description AS description
ORDER BY name

// name: context_products
CYPHER 25
UNWIND $names AS conceptName
MATCH (p:DataProduct)-[:REALIZES]->(:Concept {name: conceptName})
WITH DISTINCT p
RETURN p.id AS id,
       p.name AS name,
       p.owner AS owner,
       p.status AS status,
       p.description AS description,
       COLLECT {
         MATCH (p)-[:REALIZES]->(c:Concept)
         WITH c ORDER BY c.name
         RETURN c.name
       } AS realizes,
       COLLECT {
         MATCH (p)-[:INCLUDES]->(t:Table)
         WITH t ORDER BY t.fqName
         RETURN t.fqName
       } AS tables,
       COLLECT {
         MATCH (r:Report)-[:READS]->(:Table)<-[:INCLUDES]-(p)
         WITH DISTINCT r
         WITH r ORDER BY r.name
         RETURN r {.name, .owner, .description}
       } AS reports
ORDER BY name

// name: context_tables
// The named tables plus every deprecated or sandbox table they replace. A
// $ratified table lists each column that a $ratified metric is computed from or
// a policy restricts, with those metrics and policies. Other tables list none.
CYPHER 25
UNWIND $tables AS tableName
MATCH (t:Table {fqName: tableName})
OPTIONAL MATCH (old:Table)-[:REPLACED_BY]->(t)
WITH collect(DISTINCT t) + collect(DISTINCT old) AS found
UNWIND found AS t
WITH DISTINCT t
OPTIONAL MATCH (t)-[:REPLACED_BY]->(replacement:Table)
RETURN t.fqName AS table,
       t.platform AS platform,
       t.status AS status,
       replacement.fqName AS replaced_by,
       t.statusReason AS reason,
       t.statusListed AS status_listed,
       t.description AS description,
       t.comment AS comment,
       COLLECT {
         MATCH (t)-[:HAS_COLUMN]->(col:Column)
         WHERE t.status = $ratified
         WITH col,
              COLLECT {
                MATCH (m:Metric {status: $ratified})-[:COMPUTED_FROM]->(col)
                WITH DISTINCT m ORDER BY m.name
                RETURN m.name
              } AS metrics,
              COLLECT {
                MATCH (p:Policy)-[:RESTRICTS]->(col)
                WITH DISTINCT p ORDER BY p.id
                RETURN {id: p.id, effect: p.effect}
              } AS policies
         WHERE metrics <> [] OR policies <> []
         WITH col, metrics, policies ORDER BY col.ordinal
         RETURN {column: col.name, metrics: metrics, policies: policies}
       } AS columns
ORDER BY table

// name: context_decisions
// Every prior decision with the artifacts it used. tools.py picks the relevant ones.
// used is the stored list in stored order, as D serves it, with the entries no
// USED node backs [seq P1 ruling].
CYPHER 25
MATCH (d:DecisionTrace)
RETURN d.id AS id,
       d.question AS question,
       d.answer AS answer,
       d.role AS role,
       d.`when` AS `when`,
       coalesce(d.artifactsUsed, []) AS used,
       COLLECT {
         MATCH (d)-[:HAS_STEP]->(s:SqlStep)
         WITH s ORDER BY s.ordinal
         RETURN s {.platform, .sql}
       } AS sql
ORDER BY id

// name: context_certified
// The certified queries that read any of the context tables, with their text.
CYPHER 25
MATCH (q:CertifiedQuery)-[:READS]->(t:Table)
WHERE t.fqName IN $tables
WITH DISTINCT q
RETURN q.name AS name, q.description AS description, q.inputs AS inputs,
       q.text AS text
ORDER BY name

// name: certified_query
// One certified query by name, with its inputs and its text.
CYPHER 25
MATCH (q:CertifiedQuery {name: $queryName})
RETURN q.name AS name, q.description AS description, q.inputs AS inputs,
       q.text AS text

// name: describe_object
// The table, metric or certified query whose name matches $objectName without
// regard to case, a table first. tools.py shapes the first row as P2 asks.
// An unratified metric is never served [contract revision 3].
CYPHER 25
CALL () {
  MATCH (t:Table) WHERE toLower(t.fqName) = toLower($objectName)
  RETURN 0 AS rank, t.fqName AS name,
         t.description AS description, t.comment AS comment,
         t.warehouseComment AS warehouse_comment,
         COLLECT {
           MATCH (t)-[:HAS_COLUMN]->(col:Column)
           WITH col ORDER BY col.ordinal
           RETURN col {
             .name, .description, .comment, .unit, .status,
             data_type: col.dataType, not_null: col.notNull,
             allowed_values: coalesce(col.allowedValues, [])
           }
         } AS columns,
         null AS definition
  UNION
  MATCH (m:Metric {status: $ratified})
  WHERE toLower(m.name) = toLower($objectName)
  RETURN 1 AS rank, m.name AS name,
         m.description AS description, null AS comment,
         null AS warehouse_comment, [] AS columns, m.measure AS definition
  UNION
  MATCH (q:CertifiedQuery) WHERE toLower(q.name) = toLower($objectName)
  RETURN 2 AS rank, q.name AS name,
         q.description AS description, null AS comment,
         null AS warehouse_comment, [] AS columns, q.text AS definition
}
RETURN rank, name, description, comment, warehouse_comment, columns, definition
ORDER BY rank, name

// name: metric_spec
// One $ratified metric's shared spec for query_metric [contract P3]: its source
// query, measure, filter and declared dimensions with their expressions.
CYPHER 25
MATCH (m:Metric {name: $metricName, status: $ratified})
RETURN m.name AS name, m.source AS source, m.measure AS measure,
       m.filter AS filter, m.dimensions AS dimensions,
       m.dimensionExprs AS dimension_exprs

// name: table_descriptions
// Every table's curated description and warehouse comment. tools.py picks the
// description when there is one, else the comment, for list_tables and describe_table.
CYPHER 25
MATCH (t:Table)
RETURN t.fqName AS table,
       t.description AS description,
       t.comment AS comment
ORDER BY table

// name: reference_sets
// Every set with its kind. A warehouse set also carries its source table, key,
// fields, the columns those fields read and the join.
CYPHER 25
MATCH (s:ReferenceSet)
RETURN s.name AS name, s.kind AS kind, s.source AS source, s.key AS key,
       s.fields AS fields, s.columns AS columns, s.`join` AS `join`
ORDER BY name

// name: reference_imported
// Every row of one imported set. tools.py joins the key parts, matches the key,
// orders the rows and cuts them as D's get_reference does (contract 3.9).
CYPHER 25
MATCH (:ReferenceSet {name: $setName})-[:HAS_ROW]->(r:ReferenceRow)
RETURN r.keyValues AS keyValues, r.data AS data

// name: policy_tables
// Resolve each requested name against the lower-case aliases of every table.
// tools.py has already stripped quoting and whitespace and lower-cased the names.
CYPHER 25
UNWIND range(0, size($names) - 1) AS position
WITH position, $names[position] AS requested
OPTIONAL MATCH (t:Table)
  WHERE toLower(requested) IN t.aliases
RETURN position, requested, t.fqName AS table, t.status AS status
ORDER BY position

// name: join_paths
// Every approved join path with its end concepts and ordered steps. tools.py
// applies the P4 rule of docs/b3/tool-contract.md to pick the paths.
CYPHER 25
MATCH (j:JoinPath)-[:FROM_CONCEPT]->(f:Concept),
      (j)-[:TO_CONCEPT]->(t:Concept)
RETURN j.name AS name,
       f.name AS from_concept,
       t.name AS to_concept,
       j.description AS description,
       j.steps AS steps,
       j.transform AS transform,
       j.maxDepth AS max_depth
ORDER BY name

// name: policy_roles
CYPHER 25
MATCH (r:Role)
RETURN r.name AS role
ORDER BY role

// name: policy_rules
CYPHER 25
MATCH (p:Policy)
RETURN p.id AS policy,
       p.name AS name,
       p.effect AS effect,
       p.text AS text,
       p.sourceAgreement AS source_agreement,
       p.alternative AS alternative,
       p.purposes AS purposes,
       p.tableStatus AS table_status,
       COLLECT {
         MATCH (p)-[:RESTRICTS]->(t:Table)
         WITH t ORDER BY t.fqName
         RETURN t.fqName
       } AS tables,
       COLLECT {
         MATCH (p)-[:RESTRICTS]->(c:Column)
         WITH c ORDER BY c.fqName
         RETURN {table: c.table, column: c.name}
       } AS columns,
       COLLECT {
         MATCH (t:Table)
         WHERE t.status IN p.tableStatus
         WITH t ORDER BY t.fqName
         RETURN {table: t.fqName, status: t.status}
       } AS status_tables,
       COLLECT {
         MATCH (p)-[:APPLIES_TO]->(r:Role)
         WITH r ORDER BY r.name
         RETURN r.name
       } AS applies_to,
       COLLECT {
         MATCH (p)-[:PERMITS]->(r:Role)
         WITH r ORDER BY r.name
         RETURN r.name
       } AS permits
ORDER BY policy
