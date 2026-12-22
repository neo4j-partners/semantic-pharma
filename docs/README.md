# Docs index

One line per doc. Start with the walkthrough, then the architecture.

## Understand the project

- [walkthrough.md](walkthrough.md): a tour of the folders, packages and modules for a new engineer.
- [architecture.md](architecture.md): the platforms, the arms, the components and the governance model.
- [pipeline.md](pipeline.md): each stage from data generation to the write-up, with the commands and gates.
- [knowledge-layers.md](knowledge-layers.md): how one knowledge source becomes the Databricks layer and the Neo4j graph.
- [pharma-schema.md](pharma-schema.md): the generated tables, columns, traps, joins and rules.
- [layer-design.md](layer-design.md): a comparison of this repo's Neo4j graph model with neocarta.

## Code structure

- [code-overview.md](code-overview.md): what the code does, how big each part is and where the hard parts sit.
- [diagrams/](diagrams/): the SVG diagrams used by `code-overview.md`.

## Benchmark and evaluation

- [evaluation.md](evaluation.md): the arms, the questions, scoring, audit and the report tables.
- [benchmark-design.md](benchmark-design.md): the fixed rules for scoring, failed runs, stops, go rules and arm comparison.
- [b2/questions/](b2/questions/): the B2 question files (`dev.yaml`, `scored.yaml`) and the per-question answer schemas.
- [questions/](questions/): the generated business spec and data dictionary, plus three worked question examples for authors.
- [b3/tool-contract.md](b3/tool-contract.md): the paired tool contract for arms D and N. Code and tests cite it.
- [b3/preregistration-3.md](b3/preregistration-3.md): the last B3 pre-registration (version 3.2). The B3 batch was cancelled, so it was never frozen.
- [b3/steps.md](b3/steps.md): the B3 step log. Kept as a record of the cancelled B3 work.
- [b3/g-subset.txt](b3/g-subset.txt): the question subset used for arm G in B3.

## Plans

- [plans/snowflake-round-three.md](plans/snowflake-round-three.md): the Round 3 tracker for arm N on Snowflake. Snowflake work is paused.
- [plans/b3-plan.md](plans/b3-plan.md): the B3 benchmark-improvement plan. B3 was cancelled on 2026-12-10, so this is history.
- [langgraph-conversion.md](langgraph-conversion.md): the 2026-12-16 plan for moving the agent to LangGraph.
- [next-steps.md](next-steps.md): the one plan for refactoring and cleanup, with stages, tasks, status and parallel work.

## Runbooks

- [runbooks/README.md](runbooks/README.md): the runbook list and the order for a full run.
- [runbooks/local-dev.md](runbooks/local-dev.md), [running-tests.md](runbooks/running-tests.md), [fabric-databricks.md](runbooks/fabric-databricks.md), [neo4j-aura.md](runbooks/neo4j-aura.md), [run-eval.md](runbooks/run-eval.md), [teardown.md](runbooks/teardown.md): the steps for each stage.
- [runbooks/sandwright.md](runbooks/sandwright.md): running coding tasks in parallel agent boxes.
- [sandwright-lessons.md](sandwright-lessons.md): lessons from using sandwright in B2 and B3.

## Images

- [images/](images/): the SVG pictures used by the docs above.
