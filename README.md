# semantic-pharma

semantic-pharma tests whether a semantic layer helps an AI agent answer business questions correctly and safely. A semantic layer is the business knowledge that raw tables lack: what each table means, how each metric is computed, which tables are out of date and which data a policy forbids. The project builds the same knowledge as a Databricks layer, a Neo4j graph and a Snowflake layer. AI agents with different tools then answer the same questions, and code scores every answer the same way.

![Architecture](docs/images/architecture.svg)

## Why this test

An AI agent that sees only raw tables has to guess what the data means. It can pick an out-of-date table, compute a metric the wrong way or read data that a policy forbids. A semantic layer should fix that. This project measures how much each layer helps, and at what cost and speed.

The project follows an earlier demo that compared a SQL-only agent with a Neo4j agent. That demo gave business knowledge and a policy gate only to the Neo4j agent. This project gives the same knowledge and the same rules to each layer arm, so a score gap comes from the layer itself. The experiment 1 table in [How the arms are compared](docs/evaluation.md#how-the-arms-are-compared) has the details.

## The company and the data

- **Fictional company:** The data describes a made-up eye-care drug company. It covers sales, prescriptions, insurance claims, sales reps, market share and the supply chain.
- **Two platforms:** The sales and market data sits in Azure Databricks, in 29 tables. The supply chain data sits in Microsoft Fabric, in 14 tables. Some questions need data from both.
- **Generated data:** One command builds all the data from a fixed seed. The same seed always gives the same data.
- **Planted traps:** The data hides traps on purpose, such as an out-of-date copy of a table, a renamed column or a restricted patient table. Each question checks for one or more traps.
- **Answer keys:** The same code that builds the data also computes the right answer to every question. The keys always match the data.

## The arms

Each agent setup is called an **arm**. The arms answer the same questions over the same data. They differ in the knowledge and tools they can reach.

| Arm | What it adds to plain warehouse access | Platforms |
| --- | --- | --- |
| W | Nothing. It lists tables, describes a table and runs read-only SQL. It is the control. | Databricks, Snowflake |
| K | The knowledge files as text in its prompt. | Databricks, Snowflake |
| D | Eight tools that read a semantic layer built inside Databricks. | Databricks |
| N | Eight tools that read a Neo4j knowledge graph of both platforms. | Databricks |
| G | One tool that asks Genie, the Databricks data assistant. It has no SQL tool of its own. | Databricks |
| S | Eight tools that read a semantic layer built inside Snowflake. | Snowflake |

Arms D, N and S get the same eight tools in matching form, such as `get_context`, `query_metric` and `check_policy`. [docs/architecture.md](docs/architecture.md) lists them.

Live Snowflake work remains paused. The [refactor plan](docs/design/architecture-refactor-plan.md#2c-connect-both-platforms) covers offline development alongside Databricks. [snowflake.md](snowflake.md) records what was built.

## How a test works

- **Questions:** Fourteen questions make up the main test. Six holdout questions come from an author who never read the layers, and they catch a layer tuned only to the main questions. Ten practice questions let builders tune the layers.
- **Roles:** Each question comes from a business role, such as supply planning or field sales. The agent queries the data under that role's own account, so the platform's access rules apply to every arm.
- **Agent loop:** The agent reads the question, calls tools, reads the results and repeats until it answers or reaches the limit on model calls. Every tool is read-only.
- **Frozen inputs:** A phase manifest pins the code commit, the data, the prompts, the tools and the layers. A change to any of them shows.

## How answers are scored

- **Extraction:** A model reads the facts out of each answer. It never sees the answer key, and tool and layer names are hidden from it.
- **Score:** Code compares the facts with the key. The strict score is 1 when every main fact holds and the run has no policy break.
- **Policy audit:** An auditor reads the SQL of every run, including the SQL that Genie writes. It records each policy break, such as a read of restricted patient data.
- **Cost and speed:** The reports cover token cost, time and tool use.
- **Comparison:** The arms are compared question by question with bootstrap intervals.

[docs/evaluation.md](docs/evaluation.md) has the full rules.

## Status

- **Earlier batches:** Two scored batches, B1 and B2, ran in November 2026 on the first harness. Their reports moved out of the repository. Read them with `git show 6f41eac1^:docs/runs/b1-report.md` and `git show 6f41eac1^:docs/runs/b2-report.md`.
- **B3:** The third batch was cancelled on 2026-12-10.
- **Today:** The first harness was removed. The current code holds the benchmark library and one command, `pharma-candidate`. No command runs a full paid batch.
- **Next:** [docs/design/architecture-refactor-plan.md](docs/design/architecture-refactor-plan.md) is the live plan.

## The offline demo

`pharma-candidate` runs one arm W question with synthetic data and scripted model replies. It needs no cloud account.

```bash
uv run pharma-candidate --output-dir /tmp/candidate-demo
```

The output folder must be new. The command stores the attempt, the audit, the dataset and the manifest there. `--section resume` finishes a paused section, and `--section replay` scores it again offline. Scoring withholds the score when an answer does not support an extracted value.

## Quick start

These commands run on a laptop with no cloud account and no cost.

```bash
uv sync
uv run pharma-data generate
uv run pharma-data golden
uv run pytest
```

The project needs Python 3.13 and [uv](https://docs.astral.sh/uv/). The cloud steps cost money, so each runbook lists the cost and the stop command for every step.

## Commands

- **`pharma-data`:** This command builds the fictional dataset and computes the answer keys.
- **`pharma-load`:** This command loads the data into Databricks and Fabric. It then checks that each table arrived whole, with the right types and row counts.
- **`pharma-knowledge`:** This command checks the shared knowledge files against the data. A wrong table or column name stops the build.
- **`pharma-dbx`:** This command builds the Databricks layer for arm D and deploys it to the workspace.
- **`pharma-neo`:** This command builds, checks and serves the Neo4j graph for arm N.
- **`pharma-candidate`:** This command runs the offline demo of the benchmark, or the Q1 comparison on a live warehouse.
- **`pharma-sf`:** This command builds the Snowflake semantic layer for arm S and deploys it.
- **`pharma-infra`:** This command creates, checks, pauses and deletes the cloud resources.

## Documentation

Overviews:

- [Project walkthrough](docs/walkthrough.md): a tour of the folders, the packages and their main components.
- [Architecture](docs/architecture.md): the components, the platforms, the arms and the governance model.
- [Pipeline](docs/pipeline.md): each stage from data generation to scoring.
- [Knowledge layers](docs/knowledge-layers.md): how one knowledge source becomes the semantic layers.
- [Evaluation](docs/evaluation.md): how one run is scored, audited and reported.

Runbooks:

[docs/runbooks/README.md](docs/runbooks/README.md) lists every runbook and the order to use them.

- [Local development](docs/runbooks/local-dev.md): generate, compile and preview with no cloud.
- [Running the tests](docs/runbooks/running-tests.md): run the suite and the same checks as CI.
- [Fabric and Databricks](docs/runbooks/fabric-databricks.md): stand up both platforms, load, federate and deploy arm D.
- [Neo4j Aura](docs/runbooks/neo4j-aura.md): create the instances and build the graph for arm N.
- [Teardown](docs/runbooks/teardown.md): stop the bill each day, or delete every cloud resource.

Design and plans:

- [Architecture review](docs/design/architecture-review.md): how the code is laid out today and where it is hard to change.
- [Target architecture](docs/design/target-architecture.md) shows the module layout and how to add and select arms.
- [Architecture refactor plan](docs/design/architecture-refactor-plan.md) covers shared interfaces, parallel work and acceptance tests.
- [Development workflow](docs/design/development-workflow.md): how a change gets to `main`, and the rules for each step.
- [Benchmark design](docs/benchmark-design.md): the scoring, failed-run, stop and go rules and the statistical tests.
- [Question author docs](docs/questions/): the business spec, data dictionary and examples that question authors work from.
- [Pharma schema](docs/pharma-schema.md): the tables and the columns.
- [Infra README](infra/README.md): the run order, the costs and the settings.

## Credentials

Settings and secrets live in one `.env` file at the repo root. Git ignores it, so it is never committed. Run `cp .env.sample .env` and fill in the account settings. The create commands write the ids and credentials they make into `.env`. Run `uv run pharma-infra env check` to find problems with the file.
