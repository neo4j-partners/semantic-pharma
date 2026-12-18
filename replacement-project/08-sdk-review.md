# Where to replace custom infrastructure with SDKs

**Start with the runtime.** Six files around the model, tools and execution contain 1,854 lines. They mix library mechanics with benchmark decisions. In the cloud infrastructure reviewed, most operations already use vendor clients. The largest separate opportunity is the Fabric loader, with 606 lines across two modules. These counts measure the scope to inspect, not expected savings. They include comments, models and necessary policy.

## Replace during the conversion

| Owner and timing | Current implementation | Direct replacement and test |
|---|---|---|
| A, 0A and 1A | [Model client](../src/pharma_eval/agent/llm.py) and [gateway](../src/pharma_eval/agent/gateway.py), 769 lines | Configure a supported [chat integration](https://docs.langchain.com/oss/python/langchain/models) with the established gateway and Databricks SDK credentials. Delete custom HTTP auth, stream translation, model protocol and duplicate usage parsing when callers move. Verify refresh, redaction, request tags, failed calls and gateway attribution. Never count a retry twice. |
| A, 0A, 0E, 3A and 4A | [Loop](../src/pharma_eval/agent/loop.py), [registry](../src/pharma_eval/agent/registry.py), [runner](../src/pharma_eval/agent/runner.py) and [exception classification](../src/pharma_eval/agent/infra.py), 1,085 lines | Use [native agents and tools](02-components.md), LangGraph checkpoints and supported retry policies. Retire the worker pool and bespoke dispatch. Use one retry owner for each operation. Keep rules for SQL timeouts, ordered tools, interrupted calls, load stops, attempt budgets and failure eligibility. Test a failed query followed by a successful retry and offline replay. |
| C, 2C | [Genie conversation and wait](../src/pharma_eval/agent/genie.py#L185) | The code takes `waiter.response` and polls separately. Try the [SDK waiter](https://databricks-sdk-py.readthedocs.io/en/stable/workspace/dashboards/genie.html) with its timeout and callback. In the inspected `databricks-sdk 0.170.0`, `wait_get_message_genie_completed` recognizes completion and failure directly. The project also stops on cancellation and expired results. Simulate both, plus timeout, success and failure. Verify attachment statement IDs and failures survive into the audit. If a supported callback cannot preserve these outcomes, retain only the missing terminal-state logic and document the discrepancy. |
| B and C, 2B and 2C | [Databricks tools](../src/pharma_semantic/databricks/tools.py) and [Neo4j tools](../src/pharma_semantic/neo4j/tools.py) | Remove process-global registration and handler lookups as callers move. Call the domain operations from native tools with trusted runtime context. Verify the principal, allowed tool set, query limits and error classification. Keep the SQL guard and independent audit. |

A tool registration mechanism is separate from the database driver. Use the existing [Snowflake connector](../src/pharma_eval/agent/sql_backends.py#L294) directly for sessions and query IDs. The benchmark still needs [independent history reconciliation](07-snowflake.md) for repeated executions, missing evidence and policy decisions. The [migration map](05-migration.md) controls deletion after the last caller moves.

## Cloud provisioning and loading

| Area | Assessment | Recommendation |
|---|---|---|
| [Fabric API](../src/pharma_load/fabric_api.py) and [items](../src/pharma_load/fabric_items.py) | Azure Core already handles HTTP and bearer authentication. The project adds paging, throttling, long-running operations, conflict handling, item requests and response models. | Highest priority outside the conversion. Evaluate [microsoft-fabric-api](https://pypi.org/project/microsoft-fabric-api/) against the operations in use. The reviewed release is classified beta. Require supported authentication, compatible Python and behavioral parity before adopting it. Retain unique-name and ownership checks. |
| [OneLake table metadata](../src/pharma_load/onelake_table.py) | 118 lines for one [Delta table API](https://learn.microsoft.com/en-us/fabric/onelake/table-apis/delta-table-apis-overview) lookup using Azure Core. [File storage](../src/pharma_load/onelake.py) already uses the Azure storage SDK. | Keep the small lookup until typed support for the exact endpoint, storage audience and ID-based location is confirmed. Preserve column order and rejection of empty schemas. |
| [Databricks clients](../src/pharma_infra/core/databricks.py) and [deployment](../src/pharma_semantic/databricks/deploy_live.py#L220) | Workspace and account clients are in use. Domains, tag policies and Genie use typed APIs. Pages uses the SDK's generic request path. | Recheck for typed Pages methods when upgrading the pinned SDK. Preserve idempotent updates and explicit statement cancellation. Avoid another transport layer. |
| [Fabric capacity](../src/pharma_infra/fabric/capacity.py) and [Entra](../src/pharma_infra/fabric/entra.py) | Already use Azure management polling and Microsoft Graph/Kiota. | Keep provisioning order, owner checks, paging and cleanup. Simplify client lifetime only if a focused test establishes a problem. |
| [Neo4j Aura](../src/pharma_infra/neo4j/aura.py) | Uses the vendor CLI for [Aura management](https://neo4j.com/docs/aura/api/overview/). Much of the code protects resource identity and credentials. | Keep lifecycle operations separate from driver queries. Require equivalent dev/scored isolation, recovery and safe teardown before switching management clients. |

## Optional investigations outside the 73-hour estimate

| Task name | Brief summary | Estimated T-shirt size | Time to complete | Percentage complete |
|---|---|---|---:|---:|
| SDK1 · Fabric coverage | Map the package's public methods and supported versions to each workspace, lakehouse, role and load operation. Record gaps. | S | 1 h | 0% |
| SDK2 · Fabric behavior | After SDK1, replay [API](../tests/pharma_load/test_fabric_api.py) and [item](../tests/pharma_load/test_fabric_items.py) cases with fake responses. Test 202 polling, Retry-After, off-host continuation rejection, conflicts and no duplicate writes after uncertain failure. | L | 2 h 30 min | 0% |
| SDK3 · OneLake and Pages | Check typed endpoint support and existing [metadata fixtures](../tests/pharma_load/test_onelake_table.py). Record a supported call or a specific missing feature for each. | S | 1 h | 0% |

SDK1 and SDK3 can run alongside phase 0 without editing runtime files. Decide on a separate migration after the results. No dependency installation, remote checks or infrastructure changes are part of this assessment. Do not put a new facade in front of the old client.
