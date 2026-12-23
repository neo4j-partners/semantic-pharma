# Knowledge layers

This page describes the layers available today. The [target architecture](design/target-architecture.md#knowledge-layers) describes the proposed interfaces. The [refactor plan](design/architecture-refactor-plan.md#knowledge-layer-work) tracks the changes and tests.

**Shared definitions feed three builds.** `pharma-knowledge` validates the shared YAML against the data manifest and imports reference sets. Databricks builds Unity Catalog objects and a Genie space. Neo4j builds a graph. Snowflake combines shared definitions with its own model files and SQL.

![Current Databricks and Neo4j build paths](images/knowledge-compile.svg)

The diagram covers Databricks and Neo4j. The [Snowflake layer](#snowflake-layer) has a separate build today.

Related docs: [architecture.md](architecture.md), [pipeline.md](pipeline.md), [evaluation.md](evaluation.md), [runbooks/local-dev.md](runbooks/local-dev.md), [runbooks/fabric-databricks.md](runbooks/fabric-databricks.md), [runbooks/neo4j-aura.md](runbooks/neo4j-aura.md) and [runbooks/teardown.md](runbooks/teardown.md).

## Overview

A knowledge layer gives an AI agent the business knowledge that raw tables lack. A table shows column names and values. It does not say which table is out of date, how a metric is computed, or which data a policy forbids. The layer supplies those answers, so the agent writes correct queries and follows the rules.

The comparison depends on which facts a user can retrieve through each tool. Check those facts directly. A successful build proves that a platform accepted its inputs.

- **Shared knowledge:** The common files define terms, metrics, business rules, policies, joins, table status and reference sets. The [Snowflake loader](../src/pharma_semantic/shared/native.py#L45) also reads native definitions for concepts, platforms, joins, models, metrics and certified queries.
- **Check before build:** A check confirms that every table and column the knowledge names exists in the generated data. A wrong name stops the build.
- **Separate builds:** Each platform produces its own artifacts. Snowflake still imports some Databricks implementation code. The refactor moves shared logic into neutral modules.
- **Paired tools:** The layers offer the same eight tools. They fetch context, describe an object, query a metric, find a join path, trace supplier exposure, walk the bill of materials, fetch reference data and check a policy.
- **Pinned for a run:** A phase manifest records a digest of the layer and of the graph, as `src/pharma_eval/experiment.py` declares.

### Databricks layer

The Databricks layer spreads the knowledge across several Databricks features. The agent in arm D reaches it through eight `uc_` tools. Arm G asks the Genie space instead.

- **Descriptions on the tables:** Each table and column gets a plain description of what it holds and how to use it.
- **Metrics defined once:** Each of the 11 business metrics gets one fixed formula in a metric view, so an agent does not rebuild the math.
- **Trust labels:** Approved tables and metrics get a certified label. Out-of-date tables get a deprecated label, so the agent knows to avoid them.
- **Built-in protection:** Databricks hides patient keys and limits who sees sales goals. These rules apply to every query, whoever runs it.
- **Stored reference data:** Reference data, policies and past decisions are loaded as tables. The agent can query facts that no warehouse table holds.
- **SQL functions:** UC functions do multi-step work. One walks the bill of materials from a supplier to the finished products.
- **Genie space:** A curated Genie room holds the approved tables, the metrics, the functions, written instructions and example questions. It leaves out tables the agent should avoid.
- **Fabric data:** The supply data lives in Microsoft Fabric. Databricks shows those tables in place without copying them, so queries can join both platforms.

### Neo4j layer

The Neo4j layer puts the knowledge into one connected graph. The agent in arm N reaches it through graph tools that follow the links between facts.

- **Map of the data:** The graph holds a node for every database, schema, table and column on both platforms.
- **Business meaning:** Business terms, metrics, rules and policies are nodes too. Each one links to the tables and columns it describes.
- **Linked terms:** Business terms link to each other, such as a product to its brand. The agent follows a link to find related facts.
- **Reference data:** Contracts, lead times, regions and past decisions are typed nodes. The agent looks them up by name.
- **Certified queries:** Each certified query is a node that holds its text. The two supply trace tools read that text and run it on the warehouse.
- **Context search:** One tool takes a question and returns the matching terms, tables, rules, policies and past decisions.
- **Clean rebuild:** Every build deletes the graph and loads it again, so nothing from an earlier build stays.

### Snowflake layer

The Snowflake layer holds semantic views, SQL functions, comments, tags and governance. The agent in arm S reaches it through `sf_` tools. Its knowledge files with Snowflake names are in [`semantic/snowflake/`](../semantic/snowflake/README.md). `pharma-sf` freezes the table catalog, compiles the layer, deploys it and runs a preflight. [Live Snowflake work](../snowflake.md#status) remains paused. The refactor uses the frozen catalog and recorded responses offline.

## The shared knowledge

`semantic/shared/knowledge/` holds these YAML files.

- **`domain.yaml`:** The file defines about 30 business concepts and the standards they align with, such as FHIR, IDMP, NDC and GS1. Each concept has a definition, synonyms, id prefixes and the tables and columns it maps to. The file also lists the relationships between concepts.
- **`semantic_model.yaml`:** The file holds the semantic models in OSI 0.1.1 form. Each model lists its datasets, fields, AI context and metrics.
- **`metric_links.yaml`:** The file links 11 metrics to the measures they compute and the team that ratified them. `paid_rate_rep_v1` is an unratified variant of `paid_rate`.
- **`metric_specs.yaml`:** The file holds one spec for each metric. Both the metric views and arm N's metric query come from these specs.
- **`business_rules.yaml`:** The file holds the business rules, such as BR-SUB-01 for approved substitutes and BR-LEAD-01 for lead times.
- **`join_paths.yaml`:** The file holds the join paths. Examples are the cross-platform NDC join, which strips dashes, and the bill-of-materials walk with a maximum depth of 10.
- **`policies.yaml`:** The file holds the five policies, POL-DUA-01 to POL-AGT-05. Each policy has an effect of `deny`, `allow_only` or `mask`. A policy can also carry purpose keywords, an implementation note and auditor flags.
- **`data_products.yaml`:** The file holds the data products and their reports. Each product id is both the Databricks domain id and the Neo4j node id.
- **`org.yaml`:** The file holds 6 teams and 5 roles.
- **`platforms.yaml`:** The file holds the naming rules for Databricks and Fabric, including the federated name `supply_demo`.
- **`reference_sets.yaml`:** The file defines 11 reference sets. Six come from the generator's `data/knowledge/` files, such as `supply_contracts` and `lead_times`. Five come from warehouse tables, such as `reject_codes` and `ndc_crosswalk`.
- **`table_status.yaml`:** The file marks 4 tables as deprecated and names each replacement. It also marks 9 tables as sandbox.
- **`table_descriptions.yaml`:** The file holds curated descriptions for 6 tables. Other tables keep their warehouse comment.
- **`warehouse_metadata.yaml`:** The file freezes the original table comments and not-null columns. The base tools serve these values.

Concept ids, product ids and policy ids stay the same in every layer. That shared id lets a reader trace one fact from the YAML to a UC page and to a graph node.

## Validate and import: pharma-knowledge

Run these commands before a layer compiles.

- **`pharma-knowledge validate`:** The command loads the YAML into typed objects and checks its shape. It then resolves every table, column, metric, concept, role and rule against `data/manifest.json`. Errors block the run. Warnings flag gaps in coverage. The command also flags names left over from the original experiment, such as `PHARMA_DEMO.`.
- **`pharma-knowledge contracts`:** The command writes `contracts/tables.json`. Names, types, row counts and hashes come from the manifest. Table comments and not-null columns come from `warehouse_metadata.yaml`. Column comments are always null. A `governance` block serves the builders and the auditor, and the base tools never show it.
- **`pharma-knowledge import-reference`:** The command checks the sha256 of each `data/knowledge/` file against the manifest. It checks each row against `reference_sets.yaml`. It then writes `semantic/shared/knowledge/reference/<name>.json` and an `index.json` that records the manifest hash.

## Databricks layer: pharma-dbx

`pharma-dbx` builds the Databricks layer in two steps. The compile step turns the shared knowledge into files on disk. The deploy step loads those files into Databricks.

- **Compile:** The compile step reads the knowledge, the data manifest, the dev questions and the reference data. It writes SQL scripts, metric definitions and a Genie space definition. Two compiles of the same inputs write the same files.
- **Deploy:** The deploy step runs the compiled files against the workspace in three phases. The first phase creates the schemas, reference tables, functions and metric views. The second phase adds the descriptions, trust labels and protection rules. The third phase creates the Domains, Pages and Genie space.
- **Safe to repeat:** Every deploy step can run again without harm. A data reload can wipe the descriptions and labels, so each deploy adds them back.
- **Curated Genie space:** The Genie space holds only approved tables, metrics and functions, plus instructions and example questions. The compile stops when the space grows past Genie's size limits.
- **Snapshot:** The compile records five [component hashes](#snapshots) and a combined layer hash.

The file list, the Genie space rules and the deploy options are in [Databricks build details](#databricks-build-details) at the end of this page.

### How arm D uses the layer

The rich metadata does not reach the agent through the base `describe_table`. That tool serves the same metadata to every arm, so the base tools give arm D no extra knowledge. Arm D reaches the layer through eight tools of its own, which `src/pharma_eval/tools/databricks.py` binds.

- **`uc_get_context`:** The tool reads the reference and memory tables through the `context_store` function and returns the context for a question and role.
- **`uc_describe_object`:** The tool checks that Unity Catalog holds one table, metric or certified query. The description itself comes from the shared knowledge.
- **`uc_query_metric`:** The tool queries a ratified metric view with `MEASURE()`.
- **`uc_join_path`:** The tool returns the approved join between two tables.
- **`uc_trace_supply_exposure`, `uc_shortest_bom_path`, `uc_get_reference` and `uc_check_policy`:** Each tool calls one UC function in `pharma_semantic.tools`.

Arm G has one tool, `genie_ask`. It hands a question to the Genie space and returns Genie's answer, its SQL and the result rows.

## Neo4j layer: pharma-neo

- **Cypher files:** The files in `semantic/neo4j/` are written by hand. `schema.cypher` holds the constraints and indexes, and `load.cypher` holds the load statements. `src/pharma_semantic/neo4j/model.py` maps each of the 27 managed node labels to its key.
- **`pharma-neo build`:** The command builds a plan. It checks the database id against `--expect-db-id`, deletes everything in the graph, then loads the plan. The plan adds a `Layer` node with the as-of date, manifest hash and seed. It then adds the catalog, the semantics, the certified queries and the reference sets. `--dry-run` never connects.
- **`pharma-neo check`:** The command compares the graph with the plan and the table catalog.
- **`pharma-neo snapshot`:** The command writes a deterministic Cypher export to `semantic/neo4j/snapshot/layer.cypher`. It also records the SHA-256 of that export.
- **`pharma-neo reset`:** The command checks the database id, wipes the graph, loads it and writes the snapshot on one connection.
- **`pharma-neo serve`:** The command answers arm N tool calls as JSON lines on stdio.

### Graph contents

The graph holds metadata only. The build reads no row from a Fabric or Databricks source table. [`semantic/neo4j/README.md`](../semantic/neo4j/README.md) lists what the graph holds and what each tool reads.

The load runs `schema.cypher` first, then nodes, then relationships. Each load uses UNWIND batches of 1000 rows. Every write is a MERGE on the node key. A final prune deletes managed nodes that are not in the plan.

`semantic/neo4j/tools.cypher` holds the queries behind the arm N tools. `checks.cypher` and `snapshot.cypher` hold the check and export queries. The connection comes from `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD` and `NEO4J_DATABASE`.

## Snapshots

- **Manifest hash:** The manifest hash ties every artifact to one data set. It appears in the golden answers, the reference index, the Databricks compile report and the graph's `Layer` node.
- **Databricks snapshot:** [Five parts](../src/pharma_semantic/databricks/snapshot.py#L26) contribute to `snapshot.json`. They cover the Genie space, metric views, UC metadata, reference-load SQL and function SQL. Without a deploy plan the command reuses the recorded SQL hashes. An exported Genie space can replace the compiled space for this check.
- **Neo4j snapshot:** `layer.cypher` is a sorted export of the graph. Its SHA-256 identifies the graph state.
- **Snowflake snapshot:** The [snapshot code](../src/pharma_eval/sf/plan.py#L91) groups statements by object type and hashes the groups. It checks the recorded snapshot against the deploy plan for the selected database.

These hashes describe different things. Compare each target with its own expected version. Use the same input cases to check whether two tools return equivalent facts.

## Paired tools

Arms D and N offer the same eight tools. `TOOL_PAIRS` in `src/pharma_semantic/shared/tool_contract.py` defines the pairs and their inputs. Arm S has the matching `sf_` tools.

| Arm N tool | Arm D tool | What arm N reads |
| --- | --- | --- |
| `get_context` | `uc_get_context` | The graph |
| `describe_object` | `uc_describe_object` | The graph |
| `query_metric` | `uc_query_metric` | The metric spec in the graph, then the warehouse |
| `join_path` | `uc_join_path` | The graph |
| `trace_supply_exposure` | `uc_trace_supply_exposure` | The certified query in the graph, then the warehouse |
| `shortest_bom_path` | `uc_shortest_bom_path` | The certified query in the graph, then the warehouse |
| `get_reference` | `uc_get_reference` | The graph for an imported set, and the warehouse for a warehouse set |
| `check_policy` | `uc_check_policy` | The graph |

The [D and N coverage tests](../tests/pharma_semantic_databricks/knowledge_parity/test_item_parity.py#L183) check that each listed knowledge item reaches both arms or has a documented exception. That check covers item availability. A separate comparison must check values, visibility by role and behavior on invalid requests. The [Snowflake record](../semantic/snowflake/README.md) describes successful tool calls and the outstanding answer checks.

**Keep experimental retrieval separate.** The [graph comparison](layer-design.md#refactor-recommendation) explains why the manifest and shared word matcher remain the baseline. An alternative search method should run as a separate arm against the same knowledge version.

## Databricks build details

`pharma-dbx compile` reads the manifest, the knowledge, the dev questions and the reference rows. It takes the reference rows from `--data` with hash checks, or from the imported reference files. It writes to the gitignored `data/semantic/databricks/` by default. The committed copy in `semantic/databricks/` is compiled from the test fixtures, and a test checks it. The output is deterministic, so two runs on the same inputs write the same bytes.

### Compiled files

[`semantic/databricks/README.md`](../semantic/databricks/README.md) describes every file. The SQL files run in this order: schemas, comments, constraints, certification tags, policy tags, governance, reference load, functions, metric views and domain tags. The compile writes 7 domains, 28 pages and 11 metric views.

The functions step creates seven UC functions. Four are tool functions: `trace_supply_exposure`, `shortest_bom_path`, `get_reference` and `check_policy`. The other three are `table_docs`, `join_paths` and `context_store`.

### Genie space

The space holds the certified tables, the ratified metric views, the tool functions, text instructions and knowledge snippets. Example SQL comes from the dev questions DEV01 to DEV10. DEV08 has no example, because it expects a refusal. The space leaves out deprecated and sandbox tables, `pathpt_lvl` and `paid_rate_rep_v1`. The compiler checks Genie's limits. A space over the limit of 200 knowledge store snippets fails the compile with a `CompileError`. The error lists the biggest contributors. The committed compile uses 40 of 50 data sources.

### Deploy

`pharma-dbx deploy` runs the deploy plan in three phases.

- **Build:** The build phase creates the schemas, loads the reference sets and creates the functions and metric views.
- **Metadata:** The metadata phase sets comments, constraints, certification tags, governance controls, tag policies and domain tags. The tag policies run before the domain tags. A data reload can wipe this metadata, so deploy re-applies it on every run.
- **Knowledge:** The knowledge phase creates the Domains, Pages and the Genie space. Deploy finds the Genie space by `GENIE_SPACE_ID`, or by the same title and parent path. It updates a found space and creates a new one otherwise.

> **Known on 2026-11-24:** The Pages API was gated at the account level, so the live deploy skipped the `pages` section. Every other section was deployed.

`--dry-run` prints the steps without running them. `--only build|metadata|knowledge` runs one phase. `--governance direct|abac` picks the governance variant, and `direct` is the default. The `abac` variant creates the governed tag `pharma_governance` in its first step, before its policies. The tag allows only the values `pol_phi_02` and `pol_ic_03`, which are the policy ids in use.
