# Snowflake decision brief

**Proceed with W, K and S offline. Keep Snowflake N disabled and the four-arm pilot blocked.** Use the [shared LangGraph runtime](01-architecture.md) and [OSS MLflow evaluation](02-components.md). Databricks AI Gateway remains the route for agent and extraction calls and the source of model usage. Snowflake supplies data, semantic objects and independent query history. Exclude Cortex Analyst and Genie from this comparison.

This review covers repository revision `27a5815f` and official documentation on 2026-12-17. It establishes no live account behavior. The [Round 3 tracker](../docs/plans/snowflake-round-three.md) owns readiness and approvals.

## Tool boundaries

All four arms get `list_tables`, `describe_table` and `run_sql`. Freeze the platform-specific schemas and prompts before dispatch. Reject unsupported combinations before inference. See [current wiring](../eval/config/arms.yaml) and the [tool contract](../contracts/tools.md).

| Arm | Additional knowledge and tools | Snowflake session |
|---|---|---|
| W | Warehouse catalog only | Persona only |
| K | Frozen shared text, excluding graph mappings | Persona only |
| S | All eight [`sf_*` tools](../contracts/tools.md#arm-s-tools), including metric and supply execution | Persona plus `PHARMA_LAYER_READER` |
| N proposed | Neo4j supplies `get_context`, `describe_object`, `join_path`, `get_reference` and `check_policy`. The model writes Snowflake SQL for `run_sql`. | Persona only |

Port the [S domain queries](../src/pharma_eval/agent/sf_tools.py) to typed [LangChain tools](https://docs.langchain.com/oss/python/langchain/tools). Inject attempt, arm, principal and scoped access through `ToolRuntime`. A public `role` argument can inform an advisory lookup but cannot select credentials. Keep one read-only SELECT or WITH SELECT per execution, 60 seconds per statement, 200 rows and 50,000 characters of row JSON for `run_sql`. Block `PHARMA_SEMANTIC` for W/K/N. Keep policy advice separate from enforcement.

Use [`content_and_artifact`](https://reference.langchain.com/python/langchain-core/tools/convert/tool) for bounded results or safe errors and restricted evidence. Verify persisted MLflow spans and checkpoint contents, including failures. Link a restricted artifact by attempt and tool-call ID if tracing drops fields. Keep secrets and clients out of both stores.

## Session isolation

The [role script](../infra/snowflake/snowflake_roles.sql) gives one service user four persona roles and no default secondary roles. The [connector](../src/pharma_eval/agent/sql_backends.py) sets the primary role explicitly. Only S issues `USE SECONDARY ROLES PHARMA_LAYER_READER` on connection. Snowflake documents [stateful connections and races](https://docs.snowflake.com/en/developer-guide/driver-connections) and warns that [session policy can restrict activation](https://docs.snowflake.com/en/sql-reference/sql/use-secondary-roles) even when the command succeeds.

**Recommendation.** Give each attempt its own connection, close it on every exit and repeat setup on reconnect. Serialize calls in model order, including two calls in one turn. Verify `CURRENT_ROLE()` and `CURRENT_SECONDARY_ROLES()` against the expected pair. Retain the [preflight probes](../src/pharma_eval/agent/snowflake_preflight.py) for actual layer access, masking and row visibility under all four personas. Test S → W/K/N with the same persona, then switch personas and retry. Require successful setup on each S session. Any non-S statement on a reader session fails the whole-run [session check](../tests/pharma_eval/test_session_audit.py), even across attempts.

## Attribute each execution once

**Verified gap (SF-033).** The connector converts declared `:name` markers to server-bound `?` in occurrence order. [Evidence comparison](../src/pharma_eval/scoring/audit_evidence.py), [attempt attribution](../src/pharma_eval/scoring/audit_attribution.py) and [session checks](../src/pharma_eval/scoring/session_audit.py) use text normalization that leaves those forms distinct. This can count one read twice and hide a bound non-S read on an S session. Snowflake documents [server binding and cursor.sfqid](https://docs.snowflake.com/en/developer-guide/python-connector/python-connector-example). The exact history rendering for this workload still needs the R3-06 fixture.

1. **Capture at execution.** Preserve ordered `meta.sql` semantics, including samples, internal reads and failures. Record attempt, tool-call ID, ordinal, platform, principal, role, UTC start, original and submitted templates, row count, truncation, error and query ID when available. Never interpolate or collect [bind values](https://docs.snowflake.com/en/sql-reference/bind-variables) for matching.
2. **Reconcile independently.** Join query ID to [auditor history](../src/pharma_eval/scoring/audit_history.py), checking user, role, session, timing, status and SQL across all attempts. Preserve unexpected rows and failed executions. Distinguish a local rejection from a submitted failure. Archive restricted evidence promptly. [Information Schema history](https://docs.snowflake.com/en/sql-reference/functions/query_history) uses completion windows within seven days and caps results at 10,000 before filtering. Split saturated windows or mark coverage incomplete.
3. **Test legacy evidence.** Share one Snowflake-only matcher across all three paths. Prefer the submitted template. Without IDs require a unique one-to-one match using role, time, available session evidence and equivalent bind positions. Protect casts, literals, quoted names and comments. Test repeated binds, identical SQL with distinct IDs, retries, missing history and cross-arm leakage. Ambiguity stays unresolved. Missing required audits block publication. Pin Databricks results unchanged.

## Conditions for the four-arm pilot

- **Get evidence first.** R3-06 targets December 22 for a recorded filtered metric and policy call. The tracker reports S answered live despite older source comments. Correctness remains open. Compare every metric and both certified queries against trusted answers, resolve five truncated results, review catalog differences and verify read-only access (R3-10–14).
- **Qualify N once.** Follow [Phase 10](../snowflake.md#phase-10-graph-and-arm-n-tools-on-native-snowflake) and [delivery task 4F after 4C](03-delivery-plan.md). The maintainer must amend the contract for Snowflake’s five tools and SQL-free context. Preserve Databricks N’s eight tools. Use the native catalog, knowledge and [mapping fields](../src/pharma_semantic/shared/graph_mapping.py) consistently for build, reset, check and snapshot. Store no warehouse rows. Check every graph property and mapping response for stored SQL, including metric expressions, certified text and prior decisions. Compare the graph’s snapshot hash with one derived from the target warehouse’s native knowledge and catalog. Stop before inference on absence or mismatch.
- **Prove parity and isolation.** Compare P1 knowledge keys and P2/P4/P7/P8 outputs. For P3/P5/P6 compare mapped tables and columns with S’s actual reads. Rehearse all four arms offline with Snowflake labels throughout. Before a separately authorized pilot, settle Aura isolation or restoration, verify the loaded graph and every N tool per role, freeze questions and cap, then require the manifest, gateway checks and live preflight. Apply [acceptance checks A01, A03, A09 and A10](04-acceptance.md).
