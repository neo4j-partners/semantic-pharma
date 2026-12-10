# B3 improved: Genie as its own arm, and better Databricks and Neo4j layers

**Status:** Draft, 2026-12-06. The B3 driver wrote it at the user's request. The user answered the five open questions in a dialog on 2026-12-06, and the answers are recorded below. seq's R0 review, `seq-b3-r0-redesign-review.md` in the b3 scratch folder at sha256 `fbc890ba…`, found 7 MUST, 5 SHOULD and 2 NIT items. seq's recheck, `seq-b3-r0-recheck.md` at sha256 `3bde4a94…`, agreed and added M8, S6 and N3 to N5. This revision handles each one, as the table under "seq's R0 findings" shows. The scored batch at `d55f7b87` is on hold, and nothing in this plan has started. seq reviews the design before any build starts.

## Summary

The user found that arm D is not a clean test of the Databricks semantic layer. D carries a `genie_ask` tool, and a Genie agent, the new name for a Genie space, is a semantic layer of its own. So B3 changes in three ways:

- **D:** D drops Genie and becomes the Unity Catalog layer alone.
- **G:** Genie gets its own arm, G, which runs on part of the pool.
- **Both layers:** D and N each get the same set of improvements, built in parallel, so neither layer gets an edge the other lacks.

The 90 frozen pool questions stay as they are. No layer arm has run on them, so they are still clean.

### Removed

- `genie_ask` from arm D.
- Arm T, the tuned Databricks arm. Its one extra tool, `uc_get_context`, moves into D.
- The B2 snapshot check, task 4.7, as the gate for D and N. The layers change on purpose now, so a fresh snapshot freeze replaces it.
- The `b3-batch` tag at `d55f7b87`, the 5.1 guard patch `2d3481d1` and the $78 cap. They belonged to the old design.

### Fixed

- **D:** D measured "Unity Catalog plus Genie". It becomes "Unity Catalog only".
- **D and N tools:** D has two tools that N lacks: `uc_trace_supply_exposure` and `uc_shortest_bom_path`. They run certified queries, while N gets only the query text from `get_context`. N gets a mirror of each, and every tool on either layer has a mirror or a disclosed reason [M1].
- **Open gaps:** Neither layer serves 16 knowledge items: every `platforms`, `roles`, `standards` and `teams` item, and the comments of `core.account`, `call_act`, `call_plan` and `territory`. Both layers and K's text serve them.

### Added

- **Arm G:** A Claude agent whose only data tool is `genie_ask`, on a fresh Genie space compiled from the improved shared knowledge.
- **A metric tool on both layers:** It turns a named metric, its dimensions and its filters into correct warehouse SQL. D builds it on the metric views and N on its Metric nodes.
- **A join path tool on both layers:** It returns the join path between two tables. N finds it by a graph path over its JoinPath nodes. D finds it from its declared keys. The contract fixes one path rule, with its tie break, so both return the same path [M7].
- **Richer table facts on both layers:** These cover allowed values for category columns, units, and certified or deprecated status. D serves them in `uc_describe` and N in `get_context`.
- **New metric views and certified queries:** They live in the shared knowledge, so both layers get them.
- **Pre-registration 3:** It covers the new arm set, the tested rows, G's subset and the new layer snapshots. It pins the scoring inputs by hash and discloses the redesign [M6].
- **Cross-layer tests:** Each mirrored tool pair runs on the same fixture inputs, and the test checks equal results [M7].
- **One leak check at the freeze:** seq's script checks every compiled layer, K's text and the Genie space against the pool once, at R3 [M4].

## Does the Neo4j layer need the same improvements?

Yes. The evidence points to the same gaps on both layers:

- **The same results:** B2's D and N scored the same on 34 of 39 questions. The diagnosis found that both layers deliver the same knowledge, so the agent writes the same SQL on both.
- **The same missing knowledge:** Table 24 lists the same open items on both platforms.
- **A tool gap on N:** N has three tools: `get_context`, `get_reference` and `check_policy`. D has six. N cannot run a certified query or compute a metric, so the agent writes every data statement itself.
- **A strength N does not use:** The graph holds join paths as nodes and edges, but no tool walks them for the agent.

So N gets every improvement D gets, by the parity rule below. N's join path tool is the most graph-native of them. N's certified query mirrors run the same certified SQL on the warehouse, because the graph holds no supply or bill-of-materials rows.

## Deliberately not doing

- **New pool questions:** The 90 frozen questions and keys stay. Writing a new pool would repeat about $57 of sealed author and checker work.
- **No score gain from the open gaps:** The open-gap bar kept every pool question off the four gap tables, so closing the gaps cannot move this pool's scores. It is still done, so that K, D and N hold the same knowledge. A gap question set waits for B4.
- **Operational data in either layer:** The user ruled that neither layer holds operational data. N stays a metadata graph, and D stays metadata over the warehouse. No layer gets precomputed data tables, so the tuned-layer plan's precomputed policy and lineage tables are dropped. A metric view or certified query is a definition that runs on the warehouse, so it is allowed.
- **Databricks managed MCP servers:** They change how D's tools are served, not what the layer knows. They wait for B4.
- **The billed platform cost table:** It stays in B4, as the user's cut 1 ruled.
- **A B2-as-deployed D arm:** It would mix the Genie question back in. B2's own report stays the B2 baseline.

## Decisions

The user settled decisions 4, 6 and 7 and the operational data rule on 2026-12-06. seq ruled on 1, 3, 5 and 8 to 11 in its R0 review.

1. **Parity rule:** Parity covers every tool, old and new [M1]. The R1 contract lists every D, N and G tool. Each D tool names its N mirror in `arms.yaml`, as `mirrors:` does today. A D tool with no possible mirror is dropped, or the user rules to keep it and the report discloses it beside A4 to A6. The item parity test, `not_expressible.yaml` and the cross-layer tests are the checks. The D and N tool descriptions and prompts differ only in platform names, or the contract lists each difference [M7]. Without this rule, a score gap could come from the tool count, not the layer.
2. **Shared first:** Gap items, new metric definitions and new certified queries go in `semantic/shared/`. Each layer then compiles them in its own form. A fix for both layers lives in one place, so neither gets it late.
3. **The pool stays frozen, and builders see nothing of it:** The pool is `e97d495f`, `PQ01` to `PQ90`. seq ruled that it may be reused. Builders never read the sealed folder, the pool, its keys, the B2 records, the pre-registration pool slot, its tag and role mix, or `eval/results/b3-cal*` [M3]. Lane reviewers work under the same no-read list, because their comments reach builders [S6]. Each layer change cites its `b2-diagnosis.md` item or its contract line, and the lane reviewer checks the citation.
4. **Design-driven changes, one smoke pass:** The improvements come from B2's structural evidence in `b2-diagnosis.md`, not from score-chasing on dev runs. One dev pass checks that every tool works. The user chose this over an iterative tuning loop.
5. **One owner per file:** Each file has one lane, as the lane table shows [S1]. The harness files, `arms.yaml` and the agent wiring belong to lane E's builder, because a driver commit may hold only `docs/` and `eval/questions/`. Other lanes ask for wiring through contract lines, not diffs. The driver alone edits the plan, the pre-registration and the guard patches. This prevents merge conflicts between the parallel branches.
6. **G's arm shape:** G is the same Claude harness with `genie_ask` as its only tool. It has no `run_sql`, so every answer comes through Genie. This keeps the answer format and scorer the same as the other arms. The user chose this over sending each question straight to Genie.
7. **G's subset:** 30 questions, 10 from each skill group, drawn by a seeded random draw. W and D run on all 90, so G's rows compare on the same 30. Picking questions Genie should do well on would bias G. The user chose this over the 30 Databricks-group questions and over all 90. Lane D tests the draw script on fixtures, and seq checks it. The seed is committed before the draw. The driver runs the script on the sealed `run/` folder, it prints ids only, and the ids and their hash go in the log [S2].
8. **G's identity:** G runs as each question's role principal, with CAN_RUN only on the fresh space. The Genie learning check repeats for that space [S3].
9. **The smoke pass checks tools only:** It records tool errors, not scores, and builders never see its answers. After R5, the only changes allowed are fixes for logged tool errors [M5].
10. **The leak check runs once, at R3:** seq writes and hashes the script. It runs on the compiled D layer, N's export, K's text and the full Genie space content, never per merge, because naming a hit to a builder would tell them a pool topic [M4]. Pre-registration 3 fixes the rule in advance:
    - **A key value or shingle text in an artifact is a leak:** The driver traces its source, and seq rules. The owning lane removes it on a contract line that gives no reason [N3].
    - **Same-computation overlap is not a leak:** No layer changes and the question stays. A sensitivity row runs without the flagged questions. Builders see only the count.
    - **The check covers what runs [M8]:** If a checked artifact changes after R3, through an R4 deploy or an R5 tool-error fix, the same script reruns on it before R6, under the same rule. Pre-registration 3 records each checked artifact's hash. Each hash must equal its frozen snapshot: D's snapshot, N's export, K's text and the Genie content hash.
11. **2.3 stays as it is:** Pre-registration 2.3 and seq's READY files are never changed. Pre-registration 3 cites them [S5].

## Tested rows under pre-registration 3

| Family | Id | Comparison | Questions | Smallest gap it can find, at spread 0.324 |
|---|---|---|---|---|
| A, Holm of 6, as in 2.3 | A1 to A6 | D, N and K against W and each other | 90 | about 0.12 |
| G, Holm of 2 at 0.05 | G1 | G minus W, directional, like A1 to A3 | G's 30 | about 0.17 |
| G, Holm of 2 at 0.05 | G2 | G minus D, two-sided, like A4 to A6 | G's 30 | about 0.18 |

- **Two families:** G1 and G2 form their own Holm family of 2, and A1 to A6 keep 2.3's family [M2]. The report keeps the G rows apart, with their n.
- **How the gaps were found:** Each gap is the factor times the spread over the square root of n, at 80% power. The family-of-2 factors are 2.80 for G1, at a one-sided 0.025, and 3.08 for G2, at a two-sided 0.025. A1 to A6 keep 2.3's factor of 3.48.
- **At the user's spread of 0.45:** G1 can find a gap of about 0.23, and G2 a gap of about 0.25.

## How the work runs in parallel

The work splits into five builder lanes and the driver. Each lane is a builder on its own `op/b3-<name>` branch and worktree. The parity contract comes first, because it binds every lane.

| Lane | Branch | Owns | Starts after |
|---|---|---|---|
| A, shared knowledge | `op/b3-knowledge-gaps`, the held brief, widened | `semantic/shared/`, the item parity list, `KNOWLEDGE_OPEN_GAPS` and K's text in `src/pharma_eval/agent/prompts.py` | The contract |
| B, Databricks layer | `op/b3-dbx-layer` | `src/pharma_semantic/databricks/` except its `genie*.py` files, and `semantic/databricks/` except `genie/` | The contract |
| C, Neo4j layer | `op/b3-neo-layer` | `src/pharma_semantic/neo4j/` and `semantic/neo4j/` | The contract |
| D, Genie arm | `op/b3-genie-arm` | `src/pharma_semantic/databricks/genie*.py`, `semantic/databricks/genie/`, the subset draw script | The contract |
| E, harness | `op/b3-arms` | `eval/config/arms.yaml`, `arm_adapters.py`, `arm_tools.py`, `src/pharma_eval/agent/genie.py`, the rest of `prompts.py`, the cross-layer tests | The contract |
| Driver | `b3` | The plan, pre-registration 3, guard patches, report rows | Now |

- **What runs at once:** Lanes B to E build against fixture knowledge while lane A works. When A merges, they rebase and recompile. The driver drafts pre-registration 3 alongside them.
- **Reviews:** Each lane gets an independent reviewer, who also checks that each layer change cites its diagnosis item or contract line. seq reviews the contract, pre-registration 3 and the draw script, and runs the one leak check at R3.
- **Merge order:** A, then B and C in either order, then D, then E. Full gates run once on the final tip.
- **Serial steps:** The live deploys run after the merge, one at a time: the Databricks redeploy, the fresh Genie space, then the Aura reset. Aura is never paused. Warehouse `1ad956697a680c71` is never touched.
- **Machine limits:** At most one container runs at a time. Builders run node-id tests while they build, and the whole suite runs once.

## Status

| Phase | Outcome | Status |
|---|---|---|
| R0, decide | The user answers the open questions, and seq reviews this design | Complete. seq gave AGREE at `6390ae0a` |
| R1, contract | One parity contract lists every D, N and G tool with its mirror, the join path rule and each description difference. seq agrees | Complete |
| R2, build | Lanes A to E merge with tests first, each reviewed. The item parity list is empty | Complete at `b56d06b1` |
| R3, integrate | `arms.yaml` has W, K, D, N and G. Full gates pass on the tip. The offline compiles give new snapshots, and seq's one leak check runs | Complete, 2026-12-07: full gates green on `0c899fc0`, seq's leak check PASS |
| R4, live | Databricks redeploy, fresh Genie space and Aura reset, each with its own go. The snapshot freeze records the new hashes | Complete, 2026-12-07, on `1c15b97f`. seq's M8 rerun PASS on `3d048c8a` |
| R5, smoke | One dev pass on all five arms shows every tool works. It records tool errors only, and no pool question runs | Paused by the user, 2026-12-07. No R5 runner exists yet. See "Current status and next steps" |
| R6, pre-register | Pre-registration 3 is READY. The plan files, cap and guard patch are set, G's subset is drawn, the dry run passes, and `b3-batch` is tagged | Pending |
| R7, batch | 360 runs on W, K, D and N, plus 30 runs on G | Pending |
| R8, report and merge | The report covers the tested rows and the G rows. The `b3` merge into `main` is the user's | Pending |

### Current status and next steps, 2026-12-07

B3 is paused at R5 by the user. Nothing runs until the user's go. All B3 work is on `b3`. No `op/b3-*` branch is open on the remote. Three stale local branches hold only old copies of work that later merged under other names: `op/b3-knowledge-gaps`, `op/b3-dbx-layer-2-r1-p2` and `wip/b3-cross-layer`. The user deletes them.

**Values R4 fixed, for R5, R6 and pre-registration 3:**

| Value | Hash | Source |
|---|---|---|
| D's deployed layer | `571d233f…` | Offline compile from the deploy's inputs. `data/semantic/databricks/snapshot.json` reads the same value |
| G's live space | `d428dfd1…` | R5 attempt 2 read-back, re-pinned by seq's ruling `seq-b3-r5-attempt2-genie-ruling.md`. R5 and the batch close compare against it |
| G's sent body | `0cbd263a…` | `fresh_genie.py` at create, for provenance |
| N's export | `a9f7f3e3…` | `reset_aura.py`. Equal to the committed `semantic/neo4j/snapshot/layer.cypher` |
| seq's leak group N | `2bf5588a…` | M8 rerun. Replaces R3's group N value |
| seq's all checked files | `26308844…` | M8 rerun. Replaces R3's all-files value |

**Why R5 is paused:** The R5 checklist below names five checks, but no script runs them live, and the guard opens no R5 step. Today the guard opens only the three R4 scripts and the `b3-cal1`, `b3-cal2`, `b3-dry` and `b3` plans. `scripts/b2/r5_calls.py` writes the P3, P5 and P6 equality calls offline, and `scripts/live/genie_baseline.py` holds G's hash function, but nothing calls either live.

**Plan for R5:**
1. **Build the runner.** One builder branch adds an R5 runner. It runs, under one command with no arguments: one dev pass on each of W, K, D, N and G that logs tool errors only, the short-name probe, N's NULL `material_id` call, the P1, P3, P5, P6 and P7 equality calls under each of the four principals, and G's read-back hash against the pin, `d428dfd1…` since attempt 2. It prints one line per check, with no answer text, SQL, ids or keys, and refuses past the $15 cap. Tests use recorded fixtures. A lane reviewer and seq review it. The builder's brief settles whether the dev pass reuses the existing batch runner with a smoke plan.
2. **Guard patch.** The driver writes a patch that opens exactly the R5 command to the lead, only when `contracts`, `semantic`, `src` and `scripts/live` are as committed. The user applies and commits it.
3. **Run.** The driver runs R5 from a tip seq's M8 covers. A changed checked artifact reruns M8 first. Any tool error is fixed under Decision 9, and each fix moves the pins in the open.
4. **Pause.** The driver stops after R5 and reports. R6 waits for the user's go.

**Next steps and estimates:**

| Step | Size | Estimate | Who |
|---|---|---|---|
| R5 runner, review and merge | M | 2.5 to 4 h | Builder, reviewer, seq |
| R5 guard patch | S | 15 min, then the user applies it | Driver, user |
| R5 run | S | 30 to 60 min, within the $15 cap. R4 used no model spend | Driver |
| R6: G in the plan files, G's draw, re-pins, pre-registration 3 | M to L | 3 to 5 h | Builder, driver, seq |
| R6: batch guard patch rebuilt on the R4 patches, dry run on all five arms | S to M | About 1 h, then the user sets the batch cap | Driver, user |
| R7, scored batch | L | A rough 4 to 8 h. The dry run firms it up | Driver |
| R8, report | M | 2 to 3 h | Driver, seq |

**Parked NITs:** seq's dbx-default-names NIT goes into the next branch that touches `tests/pharma_infra/test_dbx_grants.py`: add `(ENV, True)` to `MODES`, so the semantic-only grant set is also pinned under the default names. The arm-runtime NIT-2 and the genie NITs 2 to 4 also stay parked.

### Phase checklists

**R0, decide**
- [x] The user answers open questions 1 to 5, in a dialog on 2026-12-06.
- [x] seq reviews this file. Its R0 review found 7 MUST, 5 SHOULD and 2 NIT items, handled in this revision.
- [x] seq rechecks this revision: AGREE, plus M8, S6 and N3 to N5, which are added.
- [x] seq checks the M8 and S6 lines: AGREE at `6390ae0a`, and R0 is closed.
- [x] `steps.md` and `future-operator-questions.md` log the hold and the redesign.

**R1, contract**
- [x] The tool contract, `docs/b3/tool-contract.md`, names every D, N and G tool, its inputs and outputs, and its mirror or the reason it has none.
- [x] The contract fixes the join path rule with its tie break, and lists every difference between the D and N tool descriptions and prompts.
- [x] Each lane's brief and each lane reviewer's brief carries the No-stall rules, the no-pool-information rule and the citation rule [S6].
- [x] Lane A's and lane E's briefs name their two `prompts.py` regions: lane A owns `KNOWLEDGE_OPEN_GAPS` and K's text, and lane E owns the rest [N4].
- [x] seq agrees with the contract: AGREE at `1b36dbd7`, with N2 for lane E's brief. The briefs are `redesign-common.md`, `redesign-budget.md`, `knowledge-gaps.md`, `dbx-layer.md`, `neo-layer.md`, `genie-arm.md`, `arms.md` and `lane-review.md` in `docs/b3/briefs/`.

**R2, budget**
- [x] `op/b3-redesign-budget` raises the `semantic` source budget from 11858 to 13300, and merges before any lane. The source is exactly at its budget today, so every lane would fail the fast check without it.

**R2, build**
- [x] Lane A: the 16 gap items reach D, N and K. New shared metrics and certified queries each cite their diagnosis item. Merged as `dd4a742c` after review and recheck.
- [x] Lane B: D has the metric tool, the join path tool, richer `uc_describe` and the certified query functions. D has no Genie. The last branch, `dbx-layer-11`, merged as `2ea2d0c1` after review, seq's check and the Docker tests. `dbx-layer-10` added the S4 dropped items to the compile report.
- [x] Lane C: N has the metric tool, the graph join path tool, richer `get_context`, and mirrors of `uc_trace_supply_exposure` and `uc_shortest_bom_path`. Merged in six rounds, the last as `3388a554`, after review. `neo-layer-7` moves N's P1 row shaping into `shared/` for D's P1. It serves lane B. `neo-layer-9` (P7 parity, the model-facing `shown` text, and the term map under the run's names) merged as `adb6689b` after two reviews, seq's check and the Docker tests.
- [x] Lane D: the Genie space compiles from the new knowledge within Genie's limits. The compile report lists any shared item that Genie's limits drop [S4]. The subset draw script is tested on fixtures. Merged as `0dc66b45`. The dropped-item list reaches the compile report in lane B round 2.
- [x] Lane E: `arms.yaml` and the agent wiring for every arm. The cross-layer tests pass on every mirrored pair. `arms-wire` merged as `2410d814` and `arms-wire-2` as `b56d06b1`, each after review and a fix check.
- [x] Every lane: tests first, a reviewer pass, and its fixes merged.

**R3, integrate**
- [x] `arms.yaml` defines W, K, D, N and G, and arm T is gone. Done in `arms-wire`.
- [x] The item parity test, the mirror check and the cross-layer tests pass. Full CI 47788323648 on `0c899fc0`.
- [x] seq's leak check runs once on the compiled D layer, N's export, K's text and the Genie space content. Any leak is handled by Decision 10.
- [x] Lane E adds `B3_ARM_PINS` for W, K, D, N and G, in the same shape as the B2 pin test: each system prompt's sha256 and each `arms.yaml` entry's sha256. A prompt change after R3 then fails CI. An R4 or R5 fix updates the pins in the open, which triggers the M8 rerun [seq 3.9 S1].
- [x] The check runs only after `dbx-layer-10` merges, so D's snapshot covers `sql/` [seq F1]. At R3 it checks N's offline load plan. The M8 rerun after the R4 reset checks N's new export [seq F2].
- [x] Full gates pass on the tip: pytest, ruff, the format check and mypy. CI 47788323648 on `0c899fc0`, all 5 test shards.

**R4, live**
Each live step has its own guard patch, which the user applies, and its own go [N2].
- [x] Each live step runs from the tip that R3's leak check covered, or that seq's M8 rerun covers. Each R4 script first refuses data whose hashes do not combine to the manifest hash committed in `contracts/tables.json` [seq R4 review M1]. All three ran from `1c15b97f`. Its only input change since R3's `399ab784` is the default-name fix below, and seq's M8 rerun on `3d048c8a` covers it.
- [x] No Aura reset runs before the `r4-aura` patch is applied and the user gives the go [seq R4 review M2]. The user applied the three R4 patches as `ba55ecd2` and gave the go for all three in order.
- [x] The Databricks layer redeploys to the bench catalogs. Its guard patch and go. The live env file names no catalog, so the bench catalogs are the defaults `pharma_demo`, `pharma_semantic` and `supply_demo`, which arm D reads. The user ruled to drop the default-name refusal, merged as `1c15b97f` after seq's AGREE. Warehouse `1ad956697a680c71` is still refused. The deployed layer is `571d233f`.
- [x] A fresh Genie space deploys. Its id goes in the env file only. G's principals get CAN_RUN only, and the Genie learning check passed. The space lists no `tools` function of D's store [seq M1]. Live space sha256 `bf8299f8…`. It was re-pinned to `d428dfd1…` after R5 attempt 2.
- [x] `reset_aura.py` rebuilds N, and the export hash is recorded: `a9f7f3e3…`, from 134 statements.
- [ ] The snapshot freeze records D's snapshot, N's export hash, G's space content hash and K's text hash. D, N and G are recorded above. K's text hash is recorded in pre-registration 3 at R6.

**R5, smoke** (paused, see "Plan for R5" above)
- [ ] The R5 runner is built, reviewed by a lane reviewer and seq, and merged. Its guard patch is applied by the user.
- [ ] One dev pass on a few dev questions per arm, under the $15 cap shared with R4. Every tool is called at least once with no error.
- [ ] The pass records tool errors only. No scores are computed, and builders never see its answers.
- [ ] G's space content sha256, printed by `fresh_genie.py` at create, is compared again here and at the batch close [seq R4 review S3].
- [ ] The short-name probe runs under one principal. Each arm's `run_sql`, on W, K, N and D, runs `SELECT * FROM tools.context_store()`, the bare `context_store()`, and the same two forms for `join_paths`. Each must return an error and no rows. Any rows count as a Decision 9 tool error, and the guard change lands before any scored run [seq, dbx-layer-9b stop].
- [ ] N's trace supply exposure tool runs once with `material_id` missing, to check that the warehouse takes the untyped NULL parameter. If it refuses, the fix adds a CAST to the shared certified text and recompiles D.
- [ ] The equality calls run each generated P3, P5 and P6 call under each of the four principals. Equal means the same rows or the same refusal on both sides [contract 3.3, seq M1].
- [ ] At least one P3 equality call filters on a dimension whose declared expression is not a raw column, such as a quarter [seq, revision 3.4 check].
- [ ] P1 equality runs live under each principal in `principals.yaml`: one D P1 call and one N P1 call per principal. Each pair compares the whole result value for value after `ResourceNames`, not only the key sets. A difference is a Decision 9 tool error. Only a live read finds a bad load or a role with no grant on the new reference tables. It costs warehouse time only [seq M2, "D's P1 stop"].
- [ ] The equality calls run each P7 warehouse-set call under each of the four principals. Each also runs N's SELECT directly as the principal, as a third result. On a difference, the principal's rights govern: D is fixed to refuse, and N is never widened [contract 3.8, seq M3 and S2].
- [ ] After R5, only fixes for logged tool errors land.

**R6, pre-register**
- [ ] Pre-registration 3 holds the arms, both families, G's seed, the snapshots and the caps. It cites 2.3 and seq's READY files, which stay unchanged.
- [ ] Pre-registration 3 discloses that on a P7 warehouse call, N's agent sees the mapped call, not the SELECT that ran, and that D's agent sees its function call. Neither agent sees the join [seq C4].
- [ ] It pins by hash: the pool `e97d495f`, the scorer `61b00c95`, `extract.py` `fb50d78a`, the fact prompts `690f8ff8`, the Sonnet harness and the score columns [M6].
- [ ] It discloses that the layers and K changed after the pool froze, by builders without pool access; that the pool was aimed using W's dev misses; that 2.3 was superseded before any pool run; and that D is not B2's D.
- [ ] It fixes the leak rule of Decision 10 before the check runs.
- [ ] It cites contract 3.8's P7 rights rule: on a P7 difference, the principal's rights govern, D is fixed to refuse, and N is never widened [seq M3].
- [ ] It records the sha256 of seq's leak-check script and of its group D output [seq F1].
- [ ] A script checks that every pool question's as-of date equals the data manifest's date and prints only the result, so K's prompt holds one date [lane A review S1].
- [ ] Pre-registration 3 records each B3 arm's system prompt sha256 and `arms.yaml` entry sha256 from the R3 freeze, for W, K, D, N and G. It discloses that D's and N's prompts and entries differ from B2's, citing B2's hashes kept in the test comment. The M8 rerun compares against these hashes [contract 3.9, seq M2].
- [ ] Pre-registration 3 records D's layer snapshot and seq's group D hash, both from the same fresh compile on the R3 tip. Any later change to D must move both. If only one moves, seq stops the M8 rerun and reports [seq, F1 close].
- [ ] Pre-registration 3 states that 2.3's rule, an N export hash other than B2's `7a1434a6` takes N out, no longer applies after the B3 layer change. It records N's new export hash from seq's M8 rerun [seq R4 review M2].
- [ ] Any checked artifact that changed after R3 is checked again by the same script [M8]. Pre-registration 3 records each checked artifact's hash, and each equals its frozen snapshot.
- [ ] The seed is committed, the driver runs the draw, and the ids and their hash are logged.
- [ ] The plan files and the guard patch exist, and the user applies the patch.
- [ ] The dry run passes, seq gives READY, CI is green, and `b3-batch` is tagged. The pre-registration hash is logged.
- [ ] **Plan files with G:** `eval/plans/b3.yaml` gains G with its subset, or G gets its own plan file. `RUNTIME_LAYER`, provisional at `fd023b1b…` over 37 files, is re-pinned on the final plan files.
- [ ] **G's draw:** The driver runs the seeded draw of 30, 10 per skill group. The draw reads ids and groups only. The steps line names the draw script's sha256, and seq rechecks the ids.
- [ ] **Pre-registration 3 values from R4:** It records ARM_D_LAYER `bd3d92bd`, the deployed layer `571d233f` in the default catalogs with warehouse `1ad956697a680c71` refused, N's export `a9f7f3e3`, group N `2bf5588a`, all checked files `26308844`, G's live space `d428dfd1`, re-pinned by `seq-b3-r5-attempt2-genie-ruling.md` from R4's `bf8299f8`, `ARM_N_LAYER`, `RUNTIME_LAYER`, each plan file's sha256, G's seed and the sha256 of `not_expressible.yaml`. The 2.3 change line names `a9f7f3e3` as the fixed N export.
- [ ] **Harness change before the batch [seq, R5 array ruling]:** Pre-registration 3 lists the `plain_value` fix, PR #22, as a harness change made before the scored batch. W, K and D saw ARRAY cells as numpy repr strings in B2. B2 to B3 comparisons on questions that read an ARRAY column carry this caveat. It also lists N's prior-decision fix, under which N serves the stored artifact list as D does. B2's N numbers carry that defect.
- [ ] **Batch guard patch:** The 5.1 batch patch is rebuilt on top of the applied R4 patches and opens the plan files above. The user applies it.
- [ ] **Dry run:** It runs on the exact batch arm list, W, K, D, N and G. It measures cost per run for each arm, including G's first rate. The user sets the batch cap after it.

**R7, batch**
- [ ] The batch runs under the user's cap. Each resume needs the user's own go.
- [ ] It runs 360 runs on W, K, D and N, then 30 on G, from the tagged `b3-batch` tip. A change to the export, `data/semantic/databricks`, `semantic/`, `src/` or `contracts/` reruns seq's M8 check first.
- [ ] At the batch close, G's live space hash is compared with `d428dfd1`, and D's snapshot with `571d233f`. A mismatch stops G's block or flags the run.
- [ ] The grader scores every run. The step log records the spend per block and any stop.

**R8, report and merge**
- [ ] The report is a stand-alone executive document in the same form as `docs/runs/b2-report.md`, with terms defined and tables. seq checks the numbers before it is pushed.
- [ ] The report gives family A, then family G apart with its n, and the redesign beside every row.
- [ ] The D arm description says P1's content sits in reference tables that B3 loads into Unity Catalog from the shared knowledge, not in native Unity Catalog features [seq S2].
- [ ] The list of shared items that Genie's limits dropped sits beside G1 and G2.
- [ ] Any sensitivity row from the leak check sits beside its family.
- [ ] The report says that N's mirrors of the two certified query tools run warehouse SQL, not graph walks [N5].

## Cost estimate

- **Batch:** The 4.8 dry run cost $0.46 for 4 runs. 360 runs on W, K, D and N come to about $42 at those rates. The new tools may raise D's and N's cost per run, so about $50 is a safer estimate.
- **G:** 30 runs at about $0.12 each, or about $4. That rate is a guess at W's rate, because G has never run [N1]. The smoke pass and the dry run measure it. Genie and warehouse compute bill separately on the platform.
- **Smoke pass:** About $5.
- **Caps:** The user sets each cap at its go, after the dry run.

## Risks

- **G's power:** 30 questions can show only a large gap. The report says so beside each G row.
- **Layer changes that encode answers:** New example SQL, metric views and certified queries could carry a pool answer. The guard is that builders see nothing of the pool. seq's one leak check at R3 is the backstop, under a rule fixed in advance.
- **Parity drift:** One lane could finish a tool the other cannot express. The contract stops that lane, and the user rules, as `not_expressible.yaml` requires.
- **Genie limits:** A richer Genie space may pass Genie's size limits. The compile report's limit check guards that, and it lists any dropped item for the report.
- **Time:** Five lanes, three live deploys and a new pre-registration add days before the batch.

## seq's R0 findings and how each is handled

| Finding | Handled in |
|---|---|
| M1, parity covers every tool | Fixed, Decision 1, R1 and lane C |
| M2, G forms its own Holm family of 2 | Tested rows table, recomputed gaps |
| M3, builders see no pool information, and changes cite their source | Decision 3, R1 briefs, lane reviews |
| M4, one leak check at R3 with a rule fixed in advance | Decision 10, R3 and R6 |
| M5, the smoke pass checks tools only | Decision 9 and R5 |
| M6, pre-registration 3 pins and discloses | R6 |
| M7, behavior parity, the join path rule and description differences | Decision 1, Added, R1 and lane E |
| S1, an owner for every harness and Genie file | Decision 5 and the lane table |
| S2, the draw script process | Decision 7 and R6 |
| S3, G's principals and the Genie learning check | Decision 8 and R4 |
| S4, the list of items Genie drops | Lane D and R8 |
| S5, 2.3 and the READY files stay unchanged | Decision 11 and R6 |
| M8, the leak check covers what runs | Decision 10 and R6 |
| S6, lane reviewers are under the no-read list | Decision 3 and R1 |
| N1, the G cost is a guess | Cost estimate |
| N2, each live step names its guard patch and go | R4 |
| N3, who makes a leak removal | Decision 10 |
| N4, the two `prompts.py` regions | R1 |
| N5, N's certified query mirrors run warehouse SQL | R8 |

## User answers, 2026-12-06

1. **G's shape:** G is a Claude agent with `genie_ask` as its only data tool.
2. **G's subset:** G runs on a seeded random 30, 10 per skill group.
3. **Operational data:** Neither layer holds any operational data.
4. **Tuning:** The changes are design-driven, with one smoke pass.
5. **Cap:** R4 and R5 together have a $15 cap. The batch cap waits for the dry run.

## Done when

- [ ] Arm D has no `genie_ask`, and arm G exists with `genie_ask` as its only data tool.
- [ ] Every D tool has an N mirror in `arms.yaml` or a disclosed reason, and the mirror check and cross-layer tests pass.
- [ ] The item parity test passes with `open_gaps: []`.
- [ ] The new D, N, G and K snapshots are recorded in pre-registration 3, and seq gives READY.
- [ ] The batch ran under the user's cap, and the report gives every tested row and G row.

## Where to look

- B2's evidence: `docs/b3/b2-diagnosis.md`, hypothesis 2 and "What this means for Phase 4".
- The held gap brief: `docs/b3/briefs/knowledge-gaps.md`.
- The held tuning plan: `docs/b3/tuned-layer-plan.md`.
- Arm definitions: `eval/config/arms.yaml`.
- Layer code: `src/pharma_semantic/databricks/` and `src/pharma_semantic/neo4j/`, with `semantic/neo4j/README.md` for what N's tools read.
- The parity checks: `semantic/shared/parity/` and the item parity test under `tests/pharma_semantic_databricks/knowledge_parity/`.
