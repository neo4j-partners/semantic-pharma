# Caller ownership for the replacement

**0R baseline** · At `25c02e52`, 135 tracked Python files outside the two retiring packages import the legacy runtime, scoring or records. The [delivery plan](03-delivery-plan.md) is the progress tracker. This inventory assigns one file owner per path. An assignment indicates responsibility for equivalent behavior, including moving or retiring a test after proof. It does not release an assignment or authorize a live script.

| Direct imports | Files | Breakdown |
|---|---:|---|
| Source | 10 | Six Snowflake modules, three shared role consumers and the benchmark command |
| Scripts | 19 | Fourteen live utilities, three question utilities and two Snowflake utilities |
| Tests and support | 106 | 98 test modules and eight fixtures or helpers. 74 files in `tests/pharma_eval`, 14 in `tests/scripts`, 18 elsewhere |
| **Total** | **135** | **135 unique paths, each assigned once** |

## Who changes each file

Join the directory and each listed filename. Task IDs resolve to the [team roster](team/roster.toml). In particular, snow owns 1D, 2A, 4C and conditional 4F, and dbx owns 2C and 4E. opopo arbitrates changes to shared interfaces. For mixed files, other builders add new tests under their own paths and send the case mapping to the file owner.

| Task | Directory | Count | Files |
|---|---|---:|---|
| 1D | `src/` | 9 | `pharma_eval/questions.py`, `pharma_eval/sf/catalog.py`, `pharma_eval/sf/cli.py`, `pharma_eval/sf/compile.py`, `pharma_eval/sf/deploy.py`, `pharma_eval/sf/layer_names.py`, `pharma_eval/sf/layer_tables.py`, `pharma_infra/core/roles.py`, `pharma_infra/fabric/principals.py` |
| 4A | `src/` | 1 | `pharma_eval/bench.py` |
| 7D | `scripts/` | 6 | `live/bench.py`, `live/deploy_layers.py`, `live/federation_check.py`, `live/ic_goal_members.py`, `live/ready.py`, `live/redeploy_genie.py` |
| 7D | `scripts/` | 2 | `live/fresh_genie.py`, `live/genie_hash.py` |
| 7D | `scripts/` | 6 | `live/r5.py`, `live/r5_coverage.py`, `live/r5_equality.py`, `live/r5_equality_p1_p7.py`, `live/r5_errors.py`, `live/r5_probes.py` |
| 7D | `scripts/` | 3 | `questions/leak_scan.py`, `questions/question_set.py`, `questions/similarity.py` |
| 1D | `scripts/` | 1 | `snowflake_setup.py` |
| 7D | `scripts/` | 1 | `snowflake_tool_check.py` |
| 5C | `tests/` | 1 | `conftest.py` |
| 1A | `tests/pharma_eval/` | 5 | `_gateway_fakes.py`, `test_direct_api.py`, `test_llm_gateway.py`, `test_llm_gateway_auth.py`, `test_llm_gateway_cli.py` |
| 1B | `tests/pharma_eval/` | 7 | `_harness_fakes.py`, `test_arm_platforms.py`, `test_arm_runtime_inputs.py`, `test_manifest.py`, `test_questions.py`, `test_warehouse_source.py`, `test_warehouse_stamp.py` |
| 1D | `tests/pharma_eval/` | 6 | `_snowflake_fixtures.py`, `test_sf_catalog.py`, `test_sf_compile.py`, `test_sf_deploy.py`, `test_snowflake_preflight.py`, `test_snowflake_principals.py` |
| 1C | `tests/pharma_eval/` | 14 | `conftest.py`, `test_base_tools_snowflake.py`, `test_fence_snowflake.py`, `test_governance_check.py`, `test_harness_environment.py`, `test_harness_setup.py`, `test_harness_tools.py`, `test_needed_env_snowflake.py`, `test_plain_value.py`, `test_snowflake_backend.py`, `test_sql_guard.py`, `test_sql_guard_snowflake.py`, `test_sql_parameters.py`, `test_tools.py` |
| 2A | `tests/pharma_eval/` | 2 | `test_prompts_snowflake.py`, `test_sf_tools.py` |
| 2B | `tests/pharma_eval/` | 3 | `test_dry_run_n.py`, `test_eval_instance_selector.py`, `test_neo_logical_names.py` |
| 2C | `tests/pharma_eval/` | 6 | `test_b3_arms.py`, `test_genie_results.py`, `test_model_view.py`, `test_new_arms.py`, `test_policy_fairness.py`, `test_supply_demo_fence.py` |
| 3A | `tests/pharma_eval/` | 5 | `_infra_fakes.py`, `test_infra.py`, `test_infra_runner.py`, `test_infra_snowflake.py`, `test_loop_runner.py` |
| 3B | `tests/pharma_eval/` | 7 | `test_b1_schemas.py`, `test_compare.py`, `test_extract.py`, `test_lenient.py`, `test_route.py`, `test_route_snowflake.py`, `test_scoring_cli.py` |
| 3C | `tests/pharma_eval/` | 4 | `audit_fixtures.py`, `test_auditor.py`, `test_auditor_snowflake.py`, `test_holdout_audit.py` |
| 4A | `tests/pharma_eval/` | 4 | `test_batch_workers.py`, `test_bench.py`, `test_cost_tier.py`, `test_plan.py` |
| 4B | `tests/pharma_eval/` | 2 | `scores_fixtures.py`, `test_b3_families.py` |
| 4C | `tests/pharma_eval/` | 4 | `test_audit_history_snowflake.py`, `test_audit_snowflake.py`, `test_session_audit.py`, `test_snowflake_shared_fixtures.py` |
| 4D | `tests/pharma_eval/` | 2 | `test_context.py`, `test_scores_report.py` |
| 4E | `tests/pharma_eval/` | 3 | `test_audit_attribution.py`, `test_audit_history.py`, `test_audit_window.py` |
| 1D | `tests/pharma_infra/` | 1 | `test_principals.py` |
| 1D | `tests/pharma_infra/` | 1 | `test_snowflake_scripts.py` |
| 2C | `tests/pharma_semantic_databricks/` | 4 | `test_arm_neutral_text.py`, `test_get_context.py`, `test_store_function.py`, `test_tools.py` |
| 2B | `tests/pharma_semantic_neo4j/` | 3 | `test_arm_neutral_text.py`, `test_integration_docker.py`, `test_p2_names.py` |
| 1B | `tests/pharma_semantic_shared/` | 4 | `test_load_settings.py`, `test_native_snowflake.py`, `test_results_schema.py`, `test_shared_helpers.py` |
| 1D | `tests/pharma_semantic_shared/` | 1 | `test_org_roles.py` |
| 2C | `tests/pharma_semantic_shared/` | 1 | `cross_layer/test_descriptions.py` |
| 3B | `tests/pharma_semantic_shared/` | 1 | `test_platform_snowflake.py` |
| 3C | `tests/pharma_semantic_shared/` | 1 | `test_reference_sql.py` |
| 7D | `tests/scripts/` | 6 | `test_federation_check.py`, `test_ic_goal_members.py`, `test_live_bench.py`, `test_live_ready.py`, `test_question_set.py`, `test_snowflake_tool_check.py` |
| 7D | `tests/scripts/` | 8 | `test_live_r5.py`, `test_live_r5_coverage.py`, `test_live_r5_equality.py`, `test_live_r5_equality_p1_p7.py`, `test_live_r5_errors.py`, `test_live_r5_probes.py`, `test_live_r5_wiring.py`, `test_r5_calls.py` |

## Sequence and shared fixtures

- **1D first for shared types.** Move roles into `pharma_settings`, move Snowflake plan and preflight into `pharma_eval/sf` and redirect the setup program's `PREFLIGHT` subprocess at the same time. Remove the compiler's dependencies on legacy config, SQL connection and error definitions. 7D checks these changes again without taking a second edit lease.
- **1A–3C** prove model, tool and scoring behavior against native objects. The fixture owners above supply synthetic replacements before withdrawing old imports. 1C owns `tests/pharma_eval/conftest.py`. 5C alone changes the root `tests/conftest.py` protections, including removal of the old model-client patch after equivalent network and credential isolation is demonstrated. Keep offline protection in force throughout.
- **4D** owns the entire mixed `test_scores_report.py`. Take score decisions from 3B, governance cases from 3C, statistical populations from 4B and Genie history from 4E. Verify the combined report at 4R. **3B** owns `test_scoring_cli.py`, including extraction sampling and retries. **4A** owns `test_bench.py` and worker limits, with interruption examples from 3A. **4C** owns session isolation. **4E** owns cross-platform attribution assertions, including repeated statements.
- **5B** compares the new outputs to the pinned expectations. The new phase 0 reference tests are outside the baseline count. Before retirement, 5B owns the replay of `tests/fixtures/replacement/baseline-0c.yaml` and withdrawal of the old-only `test_baseline_0c.py` imports. 3B must also replace the legacy extractor dependency of `tests/pharma_eval/replacement/traces/trial.py` with the approved native extraction trial. Keep the historical checkout available for the original replay.
- **7D** verifies remaining consumers and runs the final sweep before 7A removes the runtime and 7B removes scoring. Pin the historical revision, fixture IDs and parity evidence before removing any legacy-only assertions. Do not introduce import aliases or a second runner.

## Operations and historical studies

| Disposition | Owner | Decision |
|---|---|---|
| Active commands | 7D | Repoint `live/bench.py`, `live/ready.py`, `live/ic_goal_members.py`, `live/federation_check.py` and `snowflake_tool_check.py` to supported settings, native tool calls and evidence. Preserve the command allowlist, warehouse refusals, role checks, timeouts and read-only controls. Keep deploy utilities separate from benchmark execution. |
| Active validation | 7D | Preserve question validation, similarity and leakage checks. Replace the literal `src/pharma_eval/agent/prompts.py` in `scripts/questions/leak_scan.py` with the actual replacement prompt and tool inputs. Prove a seeded matching phrase is detected without exposing it. |
| Historical B3 R5 run | 7D | The six `live/r5*.py` files encode a frozen smoke run, including specific inputs, old JSONL results and a pinned Genie hash. Preserve that run at the reference revision. Port controls for coverage, keyed and unkeyed P7, paired results, denial and error accounting into offline tests before removing the old commands. Preserve `scripts/questions/r5_calls.py` as an active input generator because the Snowflake check imports it. |
| Genie operations | 7D | Keep guarded `deploy_layers.py` and `redeploy_genie.py` independent of the runtime. The B3-specific creation path in `fresh_genie.py` and the hard-coded pin in `genie_hash.py` are historical. Preserve creation safeguards and the reusable `genie_baseline.py` canonicalization. Bind future space checks to the experiment snapshot before dropping `genie_hash.py`'s import of `r5_probes`. |

These are proposed migration decisions based on the [B3 operations record](../docs/b3/steps.md), [R5 driver](../scripts/live/r5.py), [Genie check](../scripts/live/genie_hash.py) and [Snowflake tool check](../scripts/snowflake_tool_check.py). Confirm the operator runbook has a replacement for each active safeguard before deletion.

## Additional paths outside the direct count

| Owner | Paths and action |
|---|---|
| opopo at 1R and 7R | Update `pyproject.toml` and `uv.lock` as callers migrate. Verify all three scripts, `pharma-eval`, `pharma-score` and `pharma-bench`, plus the exhaustive import layers and scorer isolation. Preserve `pharma-sf`. |
| opopo at 2R | Own the single edit to `eval/config/arms.yaml` after agreeing on the new selection rules. There are **16** factory references targeting legacy N and S handlers, **eight more** targeting D's Databricks module, and **one** Genie selector. Keep descriptive names, platform restrictions and tool pairings. D gets eight UC tools and G gets Genie alone. Keep the old configuration available to the pinned reference. |
| 2B | Move `src/pharma_semantic/neo4j/cli.py` off the registry before removing the two registries in `src/pharma_semantic/neo4j/tools.py`. Migrate `tests/pharma_semantic_neo4j/tools/` files `test_certified_tools.py`, `test_describe_object.py`, `test_join_path.py`, `test_policy.py` and `test_query_metric.py`. |
| 2C | Remove shared configured state and handler factories from `src/pharma_semantic/databricks/tools.py` when consumers are ready. Preserve startup failure on a missing certified query in `tests/pharma_semantic_databricks/test_certified.py`. Rewrite the embedded fresh-interpreter imports in `tests/pharma_semantic_shared/cross_layer/test_r5_inputs.py` and keep the assertion that model inputs cannot read R5 values. |
| 1D | Retarget `scripts/dev/snowflake_redeploy.py` and `tests/scripts/test_snowflake_setup.py` alongside the setup subprocess. Hand its revised command sequence to 7D for the shared developer script test. |
| 7D | Migrate `scripts/dev/harness_checks.py` and `tests/scripts/test_dev_scripts_more.py`, retaining the explicit paid-call switch. Account for the two old module strings in `eval/config/batches/b3.yaml` and `tests/scripts/test_b2_batch_config.py`. Preserve the frozen B3 record and verify new active configuration with `scripts/questions/batch_config.py`. |
| 7D | Verify indirect script tests under `tests/scripts/` including `test_leak_scan.py`, `test_similarity.py`, `test_live_deploy.py`, `test_live_fresh_genie.py`, `test_live_genie_hash.py` and `test_genie_baseline.py`. |
| 7A | Update the legacy error class reference in `src/pharma_semantic/shared/errors.py` and obsolete CLI guidance in `.env.sample` and `eval/questions/holdout.yaml`. Keep `contracts/results.schema.json` versioned with the historical JSONL contract. |
| 7C | Check live runbooks and current diagrams including `docs/images/pipeline.svg` and `docs/images/setup-order.svg`. Label historical commands with their pinned revision. |

## Verification and remaining decisions

At 0R the index matched the baseline for the scanned files. Enumerate `git ls-files '*.py'`, exclude `src/pharma_eval/agent/` and `src/pharma_eval/scoring/`, then parse each tracked source with Python's AST. Count each path once for any absolute import of `pharma_eval.agent`, `pharma_eval.scoring`, `pharma_eval.records` or their submodules. Include names imported directly from `pharma_eval`. Search literals, handler specifications, registry methods and entry points separately. Recheck the candidate, including new files, before 7D and after 7A/7B. Inspect remaining references individually so a stale executable path cannot hide behind a historical description.

**Schedule risk.** The final 7D sweep has 32 direct files plus indirect callers. Treat two hours as a verification estimate only. Before releasing it, opopo should split any outstanding implementation into separate checks for Snowflake, question utilities, live commands and historical R5/Genie retirement, each at most three hours. No production action follows from this inventory. The [approved project caps](03-delivery-plan.md#approved-scope-and-operating-limits) override historical resume allowances for live work.
