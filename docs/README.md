# Docs index

One line per doc. Start with the walkthrough, then the architecture.

## Understand the project

- [walkthrough.md](walkthrough.md): a tour of the folders, packages and modules for a new engineer.
- [architecture.md](architecture.md): the platforms, the arms, the components and the governance model.
- [pipeline.md](pipeline.md): each stage from data generation to the write-up, with the commands and gates.
- [Knowledge layers](knowledge-layers.md) explains the current Databricks, Neo4j and Snowflake builds and their snapshots.
- [pharma-schema.md](pharma-schema.md): the generated tables, columns, traps, joins and rules.
- [Graph design comparison](layer-design.md) evaluates neocarta as an optional source of catalog metadata and search.

## How we work

- [design/development-workflow.md](design/development-workflow.md): the path of a change and the rules for planning, review, merging, agents and live runs.

## Code structure

- [design/architecture-review.md](design/architecture-review.md): the current architecture, its size and its problems.
- [Target architecture](design/target-architecture.md) explains arm selection, shared interfaces and the module layout.
- [Architecture refactor plan](design/architecture-refactor-plan.md) tracks the milestones, parallel assignments and acceptance tests.
- [design/diagrams/](design/diagrams/): the diagrams used by the design documents.

## Benchmark and evaluation

- [evaluation.md](evaluation.md): the arms, the questions, scoring, audit and the report tables.
- [benchmark-design.md](benchmark-design.md): the fixed rules for scoring, failed runs, stops, go rules and arm comparison.
- `b2/questions/`: the B2 question files (`dev.yaml`, `scored.yaml`) and the per-question answer schemas. The folder is git-ignored, so a clone does not have it.
- [questions/](questions/): the generated business spec and data dictionary, plus three worked question examples for authors.
- [b3/tool-contract.md](b3/tool-contract.md): the paired tool contract for arms D and N. Code and tests cite it.
- [b3/preregistration-3.md](b3/preregistration-3.md): the last B3 pre-registration (version 3.2). The B3 batch was cancelled, so it was never frozen.
- [b3/steps.md](b3/steps.md): the B3 step log. Kept as a record of the cancelled B3 work.
- [b3/g-subset.txt](b3/g-subset.txt): the question subset used for arm G in B3.

## Archive

- [archive/b3.md](archive/b3.md): the third benchmark batch, cancelled on 2026-12-10.
- [archive/snowflake-round-three.md](archive/snowflake-round-three.md): arm N on Snowflake, which was never built.
- [archive/snowflake-tasks.md](archive/snowflake-tasks.md): the 14 Snowflake task files.
- [archive/langgraph-conversion.md](archive/langgraph-conversion.md): the move of the agent to LangGraph.
- [../snowflake.md](../snowflake.md): what exists on Snowflake and what was planned. The work is paused.

## Runbooks

- [runbooks/README.md](runbooks/README.md): the runbook list and the order for a full run.
- [runbooks/local-dev.md](runbooks/local-dev.md), [running-tests.md](runbooks/running-tests.md), [fabric-databricks.md](runbooks/fabric-databricks.md), [neo4j-aura.md](runbooks/neo4j-aura.md), [run-eval.md](runbooks/run-eval.md), [teardown.md](runbooks/teardown.md): the steps for each stage.
- [runbooks/sandwright.md](runbooks/sandwright.md): running coding tasks in parallel agent boxes.

## Images

- [images/](images/): the SVG pictures used by the docs above.
