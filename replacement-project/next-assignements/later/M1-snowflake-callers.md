# M1 · Snowflake callers

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| M1.1 Refresh Snowflake caller inventory | | 20 min | XS | Snowflake and shared role references have a current disposition. |
| M1.2 Migrate remaining Snowflake callers | | 45 min | S | Compile, setup and tool check use maintained platform interfaces. |
| M1.3 Verify isolation and role behavior | | 25 min | XS | Offline compile, command and persona tests pass with retired imports blocked. |

## Scope and dependencies

**Blocked** pending passing 6R and separate retirement approval. Proposed 90-minute implementation estimate for residual work before [7D](7D-downstream-callers.md). Read the [caller inventory](../../10-caller-ownership.md), [cutover review](../../13-cutover-review.md) and [migration map](../../05-migration.md). Work in parallel with M2–M4.

Own [Snowflake modules](../../../src/pharma_eval/sf/), [setup](../../../scripts/snowflake_setup.py), [tool check](../../../scripts/snowflake_tool_check.py), [developer redeploy](../../../scripts/dev/snowflake_redeploy.py), [shared role consumers](../../../src/pharma_infra/core/roles.py), [Fabric principals](../../../src/pharma_infra/fabric/principals.py), and the directly associated Snowflake tests. M3 owns question consumers and `r5_calls.py`. M2 owns mixed developer script tests. Provide their owners any required changes without editing their paths.

## M1.1 Refresh Snowflake caller inventory

- [ ] Pin the candidate SHA. Refresh absolute imports, subprocess strings, dynamically resolved handlers and monkeypatch targets within the owned files. Verify the completed 1D moves against the current tree. Return evidence only if the scan and acceptance checks already pass.

## M1.2 Migrate remaining Snowflake callers

- [ ] Move any remaining plan, configuration and preflight calls onto the maintained Snowflake and shared warehouse modules. Preserve `pharma-sf`, the setup preflight subprocess, the frozen plan and deployment identity boundaries.
- [ ] Route the tool check to the native tool interface with the configured principal and correct connection isolation. Preserve the existing R5 input generator dependency and report any interface gap to M3. Use the SDK-free `pharma_settings.roles.Role` for the owned role consumers.

## M1.3 Verify isolation and role behavior

- [ ] Compile and compare the frozen fixture with the retired modules blocked. Run [setup](../../../tests/scripts/test_snowflake_setup.py), [tool-check](../../../tests/scripts/test_snowflake_tool_check.py) and [Snowflake plan and preflight tests](../../../tests/pharma_eval/) using fakes and network isolation.
- [ ] Check the exact preflight subprocess route, each persona, wrong role rejection and missing configuration. Assert an invalid path cannot reach a deployment or tool execution. Send any mixed developer test cases to M2.

## Acceptance and handoff

Send 7D the residual scan, changed paths or evidence-only disposition, compile comparison, command and persona results, and blockers. Escalate packaging or shared fixture changes to the integration owner. If an active path still depends on retired code, hold 7D and keep the prior pinned workflow available in separate state.
