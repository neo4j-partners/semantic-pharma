# Neo4j knowledge layer

This folder holds the Cypher files of the arm N layer, all written by hand. `schema.cypher` holds the constraints, the indexes and the drops of older constraint names. `load.cypher` holds the node upserts, relationship upserts and pruning statements. It has one node statement and one prune statement per key property name, and one relationship statement per pair of key names. The label-to-key map in `src/pharma_semantic/neo4j/model.py` picks the statement for each label. The load writes each label into the statement's label slot, so the planner seeks the key's unique index. It takes labels only from that map. Relationship types travel as Cypher 25 dynamic parameters. `tools.cypher`, `checks.cypher` and `snapshot.cypher` hold the other reads.

## What the graph holds

The graph holds metadata only: the catalog of tables and columns, the shared knowledge, the imported reference sets and the certified queries. The build reads no row from a Fabric or Databricks source table. Each file in `semantic/shared/certified/` is a `CertifiedQuery` node keyed by its file name, with its `description`, `text` and `inputs`, and a `READS` relationship to each `Table` its text reads. A warehouse reference set is a `ReferenceSet` node with its source table, key, fields and join, and no rows. A graph built before the supply data left the build still holds its old supply nodes, because the prune step leaves alone the labels the plan does not manage, so rebuild it from empty with the steps in "Rebuild from empty" below.

Arm N has these tools: `get_context`, `get_reference`, `check_policy`, `join_path`, `describe_object`, `trace_supply_exposure` and `shortest_bom_path`. `get_reference` returns an imported set's rows, and for a warehouse set the table to query. `join_path` applies the P4 rule of `docs/b3/tool-contract.md` to the `JoinPath` nodes. `describe_object` describes one `Table`, `Metric` or `CertifiedQuery` node. `trace_supply_exposure` and `shortest_bom_path` read their `CertifiedQuery` node's text and run it on the warehouse with the runner the harness passes in, so they run warehouse SQL, not graph walks. The text keeps its `:name` markers, and the inputs go to the runner as named parameters, never into the text.

## What get_context reads from the graph

`get_context` reads these facts with the named statements in `tools.cypher`. `contracts/tools.md` gives the full result shape.

- **Concept words and links:** `context_concepts` returns each concept's `synonyms` and `idPrefixes` properties as `synonyms` and `id_prefixes`. Its `join_paths` list holds each `JoinPath` that reaches the concept through `FROM_CONCEPT` or `TO_CONCEPT`, ordered by name. Its `relationships` list holds each `domain.yaml` relationship between the concept and another `Concept` as `[source, TYPE, target]`. `get_context` turns each one into a sorted `"<source> <TYPE> <target>"` string.
- **Column facts:** `context_tables` gives each `$ratified` table a `columns` list. It walks `(Table)-[:HAS_COLUMN]->(Column)` and keeps each column that a `$ratified` Metric reaches through `COMPUTED_FROM`, or that a Policy reaches through `RESTRICTS`. Each column names its policies as `{id, effect}`, from the Policy `id` and `effect` properties. A table with any other status lists no columns.
- **Policy columns and roles:** `policy_rules` returns each policy's `RESTRICTS` columns and its `PERMITS` roles. `get_context` keeps the columns that sit on a context table.
- **Policies on no table:** A policy with no `RESTRICTS` relationship and no `tableStatus` holds for every question. `get_context` always lists it, with no tables.
- **Certified queries:** `context_certified` returns each `CertifiedQuery` that `READS` a context table, with its name, description, inputs and text.

The load writes all of these from the shared knowledge.

## Keys and unique names

- **Keys:** Concept and DataProduct nodes are keyed by their stable `id` from the shared knowledge. The load MERGEs on the id and sets the name. A rename therefore updates the node in place and keeps its relationships.
- **Unique names:** The schema also makes `name` unique on both labels. `pharma-knowledge validate` rejects two concepts or two data products that share a name.
- **Older databases:** The schema step first drops the constraint names that earlier schemas created, then creates the current ones. A database built before the id keys therefore ends up with the current constraints.

## Name swaps need a rebuild from empty

A rename is safe when the new name is free. A swap is different. Suppose two concepts trade names in the knowledge. The load sets the first concept's new name while the second concept still holds it. The unique name constraint then fails mid-load, and the build stops.

The same failure can happen when one entry takes a name that another entry gives up in the same change. Whether it fails depends on the load order.

## An id change that keeps its name needs one too

The reverse case fails as well. Suppose a Concept or DataProduct gets a new `id` in the knowledge but keeps its `name`. The load MERGEs on the new id, so it creates a second node with the same name. The node with the old id still holds that name, because the prune step runs last. In `src/pharma_semantic/neo4j/build.py:121`, `load` calls `prune` only after every load batch. The `concept_name_unique` or `data_product_name_unique` constraint then fails, and the build stops before the prune can remove the old node.

## Rebuild from empty

`pharma-neo build` has no reset flag. Its options are `--data`, `--manifest`, `--knowledge`, `--batch-size` and `--dry-run`. Its prune step removes nodes whose ids left the knowledge. That does not help with a swap, because both swapped ids are still there. It does not help with an id change either, because the load fails before the prune runs. To load either change, empty the graph first, then build again.

### Neo4j Aura

```bash
neo4j-cli query "MATCH (n) DETACH DELETE n" --credential semantic-pharma-aura --rw
uv run pharma-neo build
uv run pharma-neo check
```

The first command is the wipe step of the Aura runbook, `docs/runbooks/neo4j-aura.md`. It deletes every node and relationship. The constraints and indexes stay, and the next build reuses them. Load the connection settings for `pharma-neo` as the runbook describes before you build.

### Local Docker

Arm N runs on the local Docker container `semantic-pharma-neo4j` for now. Its settings are the `NEO4J_*` variables in the root `.env`, which `.env.sample` documents. `NEO4J_URI` there is `bolt://127.0.0.1:47687`. `pharma-neo` has no wipe command, so run the wipe with `cypher-shell` inside the container:

```bash
set -a; source .env; set +a
docker exec semantic-pharma-neo4j cypher-shell \
  -u "$NEO4J_USERNAME" -p "$NEO4J_PASSWORD" -d "${NEO4J_DATABASE:-neo4j}" \
  "MATCH (n) DETACH DELETE n"
uv run pharma-neo build
uv run pharma-neo check
```

The first line exports the root `.env` into the shell, so `cypher-shell` and the two `pharma-neo` commands see the same settings. Every `pharma-*` command also reads `.env` by itself at start. To start the container, run `uv run pharma-infra neo4j local start`. `cypher-shell` runs inside the container, so it connects to the container's own port 7687, not to the published port 47687. The wipe deletes every node and relationship. The constraints and indexes stay, as they do on Aura.
