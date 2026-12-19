# 7A · Runtime retirement

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| 7A.1 Remove legacy agent and runner | | 40 min | S | The old runtime and batch runner are absent and native attempt tests pass. |
| 7A.2 Remove obsolete tool registries | | 35 min | S | Standalone and benchmark tools work without retired factories. |
| 7A.3 Verify runtime packaging and imports | | 45 min | S | Wheel commands, package checks and runtime isolation pass. |

## Scope and dependencies

**Blocked** pending passing 6R, separate retirement sign-off and accepted 7D caller verification. Run alongside 7B and 7C after 7D. Coordinate edits to package configuration, lockfile, shared test fixtures and operator references through the integration owner. Use the [delivery plan](../../03-delivery-plan.md), [migration map](../../05-migration.md) and [caller inventory](../../10-caller-ownership.md). Retain the pinned runtime and its original dependencies for historical replay.

## 7A.1 Remove legacy agent and runner

- [ ] Use the 7D inventory to remove [the old agent package](../../../src/pharma_eval/agent/) and [batch runner](../../../src/pharma_eval/bench.py). Confirm shared validation, configuration, roles, timeout and budget rules are called from their maintained homes. Hand off the `records.py` dependency boundary to 7B before either task deletes a shared definition.
- [ ] Check [native graph, attempt, execution and section tests](../../../tests/pharma_eval/replacement/) for a multi-call turn, cutoff with a parsed call, infrastructure failure after successful SQL, parallel stop and drain, and interrupted recovery. Assert terminal or rejected replies cannot dispatch new work and a resumed workflow cannot repeat a settled attempt.

## 7A.2 Remove obsolete tool registries

- [ ] Remove the configured-executor state and obsolete handler factories from [Databricks tools](../../../src/pharma_semantic/databricks/tools.py). Remove both obsolete Neo4j registries after validating the [standalone Neo4j command](../../../src/pharma_semantic/neo4j/cli.py) and native arm composition. Scan [arm configuration](../../../eval/config/arms.yaml) and embedded import strings for old factories.
- [ ] Keep logical names, input and output contracts, SQL limits, policy refusals and warehouse principal binding. Prove offline that a missing certified query fails on startup, disallowed tools stay absent and a wrong role cannot run a warehouse-backed reference lookup.
- [ ] Update the legacy error import in [semantic errors](../../../src/pharma_semantic/shared/errors.py) and runtime guidance in [.env.sample](../../../.env.sample) and [holdout configuration](../../../eval/questions/holdout.yaml). Coordinate the guide and diagrams with 7C.

## 7A.3 Verify runtime packaging and imports

- [ ] Submit console target and dependency changes in [pyproject.toml](../../../pyproject.toml) and [uv.lock](../../../uv.lock) through the designated editor. Resolve the disposition of `pharma-eval` and `pharma-bench` against the single supported workflow. Review every removed dependency for remaining active callers. Check `pharma-sf` and standalone tool commands.
- [ ] Build a wheel and run supported installed commands from a temporary directory. Exercise help and an offline native run with retired imports blocked. Verify packaged governance and Snowflake assets for installed commands, or verify checkout-only commands have a clear documented requirement.
- [ ] Run runtime tests, import contracts and static checks with network and credentials isolated. Remove stale test mocks, lint exceptions and import allowlists only after equivalent protections and required tests are in place.

## Acceptance and handoff

Give 7R the removal inventory, command dispositions, wheel identity, dependency and import-check results, and evidence for the failure and recovery cases. Pause for active registry callers, missing assets or any regression against the accepted pilot contract. Keep the original runtime reproducible at its pinned release. If checks fail after integration, recover through the separate checkout and preserve the failed candidate evidence.
