# Runbooks

Each runbook is a list of numbered steps. Every step has one code block that you can paste into a shell at the repo root. Steps that cost money or touch a live service say so.

## Which runbook to use

| Runbook | Use it to | Costs money |
| --- | --- | --- |
| [local-dev.md](local-dev.md) | Set up a laptop, generate the data, compile both layers and preview every deploy. | No |
| [running-tests.md](running-tests.md) | Run the test suite, the lint, format and type checks, and the same checks CI runs. | No |
| [fabric-databricks.md](fabric-databricks.md) | Stand up Fabric and Databricks, load and federate the data, and deploy the arm D layer. | Yes |
| [neo4j-aura.md](neo4j-aura.md) | Create the Aura instances and build the arm N graph. | Yes |
| [run-eval.md](run-eval.md) | Run the offline demo and the live Q1 check. | Yes, for the live check |
| [teardown.md](teardown.md) | Stop the bill at the end of a day, or delete every cloud resource. | Stops cost |
| [sandwright.md](sandwright.md) | Run coding tasks in parallel agent boxes with sandwright, from task file to merge. | Yes |

## Order for a full run

1. [local-dev.md](local-dev.md), then [running-tests.md](running-tests.md).
2. [fabric-databricks.md](fabric-databricks.md).
3. [neo4j-aura.md](neo4j-aura.md).
4. [run-eval.md](run-eval.md).
5. [teardown.md](teardown.md).

The stage order behind these steps, with every flag, is in [../pipeline.md](../pipeline.md).
