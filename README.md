# semantic-pharma

semantic-pharma tests whether a semantic layer helps an AI agent answer business questions correctly and safely. A semantic layer is the business knowledge that raw tables lack: what each table means, how each metric is computed, which tables are out of date and which data a policy forbids. The project builds the same knowledge two ways, once in Databricks and once in a Neo4j graph. It then asks three AI agents the same questions and scores every answer the same way.

![Architecture](docs/images/architecture.svg)

## Why this test

An AI agent that sees only raw tables has to guess what the data means. It can pick an out-of-date table, compute a metric the wrong way or read data that a policy forbids. A semantic layer should fix that. This project measures how much each layer helps, and at what cost and speed.

The project follows an earlier demo that compared a SQL-only agent with a Neo4j agent. That demo gave business knowledge and a policy gate only to the Neo4j agent. This project gives the same knowledge and the same rules to every agent, so a score gap comes from the layer itself. The experiment 1 table in [How the arms are compared](docs/evaluation.md#how-the-arms-are-compared) has the details.

## The company and the data

- **Fictional company:** The data describes a made-up eye-care drug company. It covers sales, prescriptions, insurance claims, sales reps, market share and the supply chain.
- **Two platforms:** The sales and market data sits in Azure Databricks, in 29 tables. The supply chain data sits in Microsoft Fabric, in 14 tables. Some questions need data from both.
- **Generated data:** One command builds all the data from a fixed seed. The same seed always gives the same data.
- **Planted traps:** The data hides traps on purpose, such as an out-of-date copy of a table, a renamed column or a restricted patient table. Each question checks for one or more traps.
- **Answer keys:** The same code that builds the data also computes the right answer to every question. The keys always match the data.

## The three arms

Each agent is called an **arm**. All three arms use the same AI model, Claude Opus 5.5, with the same instructions, questions and data. They differ only in the knowledge they can reach.

- **Arm W, warehouse only:** Arm W is the control. It can list tables, read a table's short description and run read-only SQL. It must work out the business meaning on its own.
- **Arm D, Databricks layer:** Arm D also gets a semantic layer built inside Databricks. It can ask Genie, the Databricks data assistant, to answer a question with SQL. It can read rich descriptions of every table and metric. Databricks also shows the Fabric supply tables in place, so arm D can join both platforms in one query.
- **Arm N, Neo4j layer:** Arm N also gets a Neo4j knowledge graph that describes both platforms. One call returns the business terms, tables, rules and policies that match a question. The graph also links each part to the products it goes into.
- **Shared helpers:** Arms D and N both get four helper tools. They trace a supplier's problem to the products it affects, look up lead times, fetch reference data and check a data-use policy. Each helper takes the same inputs on both platforms.

## How a test works

- **Questions:** Fourteen questions make up the main test. Six holdout questions come from an author who never read the layers. They were written before the pilot and the freeze, and they catch a layer tuned only to the main questions. Ten practice questions let builders tune the layers.
- **Roles:** Each question comes from a business role, such as supply planning or field sales. The agent queries the data under that role's own account, so the platform's access rules apply to every arm.
- **Agent loop:** The agent reads the question, calls tools, reads the results and repeats. It stops when it answers, or after 25 turns. Every tool is read-only.
- **Frozen layers:** Both layers are fingerprinted before the scored runs. A changed layer gets a different fingerprint, so any change during the test shows.
- **Full batch:** The full batch asks every question five times per arm, for 300 runs. The runs from all three arms are shuffled into one random order.

## How answers are scored

- **SQL facts:** The scorer reads each run's own SQL to find which tables it queried. A run whose SQL breaks a rule in the key, such as reading a forbidden table, scores at most 0.5.
- **AI grader:** An AI grader compares each answer with the answer key and the SQL facts. It does not know which arm wrote the answer, because tool and layer names are hidden from it.
- **Score:** An answer scores 1 when every fact is right. It scores 0.5 when every main fact is right, and 0 otherwise.
- **Policy audit:** An auditor reads every SQL statement from every arm, including the SQL that Genie writes. It counts each policy break, such as a read of restricted patient data.
- **Cost and speed:** Each run records its token cost, its time and its number of turns.
- **Results:** Each arm gets a mean score with a 95% range. The report compares arm D with arm W, and arm N with arm W.

## Status

- **Smoke batches:** Two small check batches ran, each with 9 runs. They found harness bugs, and every fix applied to all three arms.
- **Full batch:** The pilot and the full 300-run batch have not run yet. No result so far supports a claim about which arm is better.

## Offline replacement candidate

The LangGraph and MLflow replacement supports synthetic execution and replay.
The public Q1 wire rehearsal exercises W warehouse tools with simulated
transports. It tests separately pinned, opt-in scalar slots v2 with
single-pass ToolStrategy. Value support v2 withholds unsupported scores and
historical replay retains the saved policy.

New attempts use atomic claims in the same `checkpoints.db` as LangGraph.
Pre-change stores are replay only. Both live pilot legs remain skipped. See the
[pilot decision](replacement-project/12-pilot-decision.md) and
[cutover review](replacement-project/13-cutover-review.md).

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
- **`pharma-neo`:** This command builds the Neo4j graph for arm N and loads it into Aura.
- **`pharma-candidate`:** This command runs the LangGraph and MLflow benchmark candidate, offline or as the live Q1 leg.
- **`pharma-sf`:** This command builds the Snowflake semantic layer for arm S and deploys it.
- **`pharma-infra`:** This command creates, checks, pauses and deletes the cloud resources.

## Documentation

Overviews:

- [Project walkthrough](docs/walkthrough.md): a tour of the folders, the packages and their main components.
- [Architecture](docs/architecture.md): the components, the platforms, the arms and the governance model.
- [Pipeline](docs/pipeline.md): each stage from data generation to the write-up, with phases P0 to P8.
- [Knowledge layers](docs/knowledge-layers.md): how one knowledge source becomes the Databricks layer and the graph.
- [Evaluation](docs/evaluation.md): how one run is scored, audited and reported.

Runbooks:

[docs/runbooks/README.md](docs/runbooks/README.md) lists every runbook and the order to use them.

- [Local development](docs/runbooks/local-dev.md): generate, compile and preview with no cloud.
- [Running the tests](docs/runbooks/running-tests.md): run the suite and the same checks as CI.
- [Fabric and Databricks](docs/runbooks/fabric-databricks.md): stand up both platforms, load, federate and deploy arm D.
- [Neo4j Aura](docs/runbooks/neo4j-aura.md): create the instances and build the graph for arm N.
- [Run the evaluation](docs/runbooks/run-eval.md): run the pilot and the scored batch, then score and report.
- [Teardown](docs/runbooks/teardown.md): stop the bill each day, or delete every cloud resource.

Plans:

- [Benchmark design](docs/benchmark-design.md): the scoring, failed-run, stop and go rules and the statistical tests.
- [Question author docs](docs/questions/): the business spec, data dictionary and examples that question authors work from.
- [Pharma schema](docs/pharma-schema.md): the tables and the columns.
- [Infra README](infra/README.md): the run order, the costs and the settings.

## Credentials

Settings and secrets live in one `.env` file at the repo root. Git ignores it, so it is never committed. Run `cp .env.sample .env` and fill in the account settings. The create commands write the ids and credentials they make into `.env`. Run `uv run pharma-infra env check` to find problems with the file.
