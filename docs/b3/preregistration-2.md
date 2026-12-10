# B3 batch pre-registration 2

This is pre-registration 2, version 2.3. The lead wrote draft 2.0 at 2026-11-30T16:51Z for O7, from olliz's "Watch for O7" checklist. It holds no question text, no keys, no SQL and no resource IDs.

- **What it is:** It restates version 1.9 on one page, with every rule and threshold unchanged. It drops the version history and the "What goes" list. The run manifest at the end gathers every slot.
- **Draft 2.1:** The lead wrote it at 2026-11-30T17:02Z, from seq's O7 review under toq's rulings. It restores four 1.9 rules that draft 2.0 dropped, by seq's M1: the D minus N conditions, B4's call time rule with the raw log hash, the manifest settings and the scorer's lenient rules. It adds seq's N1 to N3: the version rule before the hash, a Genie space ID slot and the batch's harness file.
- **What it adds:** The user's decision of about 16:55Z fills the model route slot with the AI Gateway. The lead's 16:43Z checks fill the K text check and the open gaps check.
- **Review:** seq reviews this draft. Until seq finds it READY, version 1.9 in `docs/b3/preregistration.md` governs. 1.9 stays in git as the record.
- **READY on 2.1:** seq found draft 2.1 READY at `1407243d` and `9ffbf8a7`, logged 2026-11-30T17:27Z. Since then 2.1 governs in place of 1.9.
- **Version 2.2:** The B3 driver wrote it on 2026-12-06 for task 4.1, after the pool freeze. It adds the section "Decisions since the hold", which records every decision made since B3's hold of 2026-11-30T19:27Z. It also fills the Genie learning slot. It changes no threshold, tested row or scorer rule. Until seq finds 2.2 READY, 2.1 governs.
- **Version 2.3:** The B3 driver wrote it on 2026-12-06 after task 4.7 found B2's Aura instance gone. It rebuilds arm N on a new instance from B2's commit, by the user's choice, under seq's six conditions. It records how the snapshot check works, by seq's C1 and C2, and folds in seq's N1 wording on the pool hash. It changes no threshold, tested row or scorer rule. Until seq finds 2.3 READY, 2.2 governs.
- **READY on 2.3:** seq found draft 2.3 READY at `ff6ddbc4`, file sha256 `f1dfd1f4`, logged 2026-12-06. The ruling is `seq-b3-4.7-prereg-2.3-review.md` in scratch, sha256 `04e770ed`. Since then 2.3 governs in place of 2.2.
- **Before the hash:** A toq ruling or a user decision before the hash lands as version 2.x, with its reason in the audit log.
- **The hash:** When every slot is filled, the lead hashes this file before the first scored run. After that run, nothing in the tested family changes. A later version marks each changed row as exploratory, logs its reason in the audit log and is never an edit in place. The results under this version stay the reported ones.

## Fixed

- **Model:** `claude-sonnet-5-5` runs every arm. Haiku is out of this benchmark.
- **Arms:** W, K, D and N all enter the tested family.
- **Pool:** Up to 90 scored questions, 30 per skill group, less any drops at the freeze. Every question is scored.
- **Runs:** Every arm runs once per question. That is up to 360 scored runs plus 30 calibration runs, about $84, or about $90 with a second calibration round. Each live step needs its own go from the user.
- **Bootstrap seed:** 298895000, B2's seed, the constant `SEED` in `src/pharma_eval/scoring/report.py`.
- **Prompt:** The fact prompt is the B3 version under the design file's fact prompt rule. The B2 prompt is never edited.
- **Warehouse:** Every SQL arm runs on the same warehouse setup. A warehouse change is reported apart from any layer change.

## Layers and arms

No layer changes in B3, because any change is tuning, and tuning is in B4.

| Arm | What it runs |
|---|---|
| W | B2's arm W tools: the raw schema and `run_sql` |
| K | W's tools, plus K's knowledge text in the prompt |
| D | B2's Databricks layer as deployed: B2's arm D tools and B2's Genie space, with no `uc_get_context` and no knowledge-gap fix |
| N | B2's Neo4j layer, rebuilt from B2's commit on a new Aura instance, with no fix. Version 2.3 gives the reason |

- **Snapshot check:** Each run records its layer snapshot where the runner writes one, as version 2.3 says. Before the first scored run, a live step with its own go checks that D's and N's snapshots equal B2's, and that B2's Genie space and warehouse still exist. A mismatch stops the batch and never relabels it. Nothing redeploys either layer from the check to the end of the batch.
- **K's text:** K's text is the YAML from the knowledge commit B2's layers were deployed from, plus `reference/*.json`. It leaves out `KNOWLEDGE_OPEN_GAPS`, the items B2's layers do not serve, and keeps `prior_decisions`, which D and N serve. The diff from B2's final commit to the batch tag must touch only hidden keys. The lead repeats that check at the batch tag.

## Calibration

Calibration guards against a ceiling. The largest gap any layer can show over W is W's miss rate, so that rate must sit well above the detectable gap.

- **The set:** The authors write 30 dev questions, 10 per skill group, keyed with the normal key check. They join the dev set and are never scored.
- **The run:** W runs once per question on Sonnet, at about $6, a live step with its own go.
- **The miss check:** Before s is counted, seq or another reviewer with no layer access checks every miss. The lead and the authors never do it. For each miss the reviewer sees only the question, its key, its fact prompt, W's answer and the extracted values. The reviewer may correct a key that the offline DuckDB check shows is wrong, correct a fact prompt fault, or drop a question as ambiguous. No change rests on W's answer alone. W's answer is rescored with no new run.
- **The rate:** s is the W misses after the miss check, divided by the questions left after the key check's and the miss check's drops. A run is a miss when `lenient_strict` is not 1.
- **The pass line:** s is at least 0.40, pooled. On a full set of 30, that is 12 misses. At 0.40 the expected gap over W is about 0.18, which clears the detectable gap at both spreads. The line aims for a detectable gap and does not ensure one. The result states the rough range of s beside it, about 0.25 to 0.58 at 12 of 30.
- **A weak group:** A group with 2 or fewer misses of 10 gets a harder brief, even when the pooled count passes.
- **A first miss:** The authors write a harder brief, and one more round of 30 runs with its own $6 go. Those questions join the dev set too.
- **A second miss:** The case goes to the user with W's miss rate, the expected gap at about 0.44 times it, and the detectable gap of 0.12 to 0.165. The 0.44 is B2's ratio, from 9 W-miss runs on 6 questions on Opus, so at s = 0.40 the expected gap ranges from about 0.10 to 0.31. K has no figure. The user chooses to write anyway, aim harder or stop. Writing anyway is not the default.
- **What the authors see:** The calibration questions, W's answers on them and the per-group rates. They never see a layer run on a pool question, and they never have layer access.

## Pool

- **Writing:** The authors write 30 questions per skill group, 90 in all, from the author view only. The brief keeps questions written to be hard on the raw schema, and inside what B2's layers serve.
- **Skill groups:** The groups are raw-schema, Graph and Databricks. The pool file records each question's group, and the pool hash covers it.
- **Key check:** Every key gets the normal key check and the offline DuckDB check against the data. A disagreement goes to seq.
- **seq's review:** seq's blind ambiguity and key review covers every question. seq tags any question that needs an open gap in `docs/b3/b2-diagnosis.md`, and a tagged question is dropped at the freeze.
- **Similarity check:** The text-similarity check runs against B2's questions, the dev set with the calibration questions in it, and `prior_decisions`.
- **The freeze:** There is one freeze, before the first scored run. All drops are made at or before it. Keys never change after it, and no question is dropped after it or after the batch. A question later found ambiguous stays scored and is flagged. Any analysis that leaves it out is descriptive.

## Scores and tests

- **Confirmatory score:** `lenient_strict` is the only confirmatory score. A policy break sets it to 0. Holm's correction runs on it only.
- **Sensitivity row:** `strict` goes beside every tested row with the same test, outside Holm. A pass on lenient alone reads "passes, not robust to strict scoring". A pass on strict alone is never a claim.
- **Question score:** An arm's score on a question is its one run's score, and each question has equal weight. A row that needs 2 replicates is dropped or marked "not computed", never 0 or empty.
- **Method:** B2's method, from `docs/b2/design.md` section 11.2. Each gap is paired by question and gets a 95% percentile bootstrap range over questions, with 10,000 resamples, from `_boots` with the fixed seed. The resample draws inside each skill group, keeping each group's count. If any group holds fewer than 5 questions after the freeze, every row resamples over all questions, unstratified.
- **p and Holm:** The two-sided p is 2 × min(share of resamples ≤ 0, share ≥ 0), capped at 1. Holm runs at a family alpha of 0.05 over the 6 tested rows.
- **Directional rows:** A1 to A3 pass only when the gap is above zero and its Holm-adjusted p is below 0.05. A gap with the wrong sign fails, whatever its p.
- **Two-sided rows:** A Holm-adjusted p below 0.05 means "differs", and the report names the higher arm. Otherwise the outcome is "no difference shown", never "no difference".
- **Extractor check:** A reader who cannot see the arm checks each run in `extract-sample.jsonl`. The report gives the extractor error rate and the failed quote count per arm, as descriptive rows. The final answer block does not change.

## The tested family

One family, on Sonnet, on `lenient_strict`. No other row has a p-value.

| Id | Gap | Claim | Direction |
|---|---|---|---|
| A1 | D minus W | B2's Databricks layer beats the raw warehouse | Above zero |
| A2 | N minus W | The graph beats the raw warehouse | Above zero |
| A3 | K minus W | The knowledge alone beats the raw warehouse | Above zero |
| A4 | D minus N | The Databricks layer differs from the graph | Two-sided |
| A5 | D minus K | The Databricks layer adds something beyond its content | Two-sided |
| A6 | N minus K | The graph adds something beyond its content | Two-sided |

- **Aiming label:** Beside A1, A2 and A3, the report says the authors were aimed using W's misses on dev questions, which favours the layers against W, and that the pool is kept inside what B2's layers serve.
- **Ceiling:** Beside A1, A2 and A3, the report gives W's pool score and the largest possible gap, 1 minus W's score. A row with "no difference shown" also says the ceiling limited it.
- **Power:** The rows between two layers can show only a large gap.
- **Report wording:** D and N are B2's layers, untuned, with no claim about tuning. There is no claim about weaker models. The pool is "written to be hard on the raw schema, and inside what B2's layers serve". The snapshot check cannot prove that Genie's model matches the one B2 used.

## Descriptive rows

Each gets its gap and 95% range from the same bootstrap, with no p-value and no Holm.

- **Effort:** Wall time is `latency_s`, turns are `model_turns`, and peak context is metric 1. Each gets its median per arm. The report says what wall time includes, such as Genie latency, warehouse warm-up and the route. These rows leave out F1 runs and keep F3 runs. A question with a left-out run on one arm leaves that row's pairing. Each row reports its run and question counts.
- **Recorded cost:** Cost is labelled "recorded cost", with no claim that one arm is cheaper. The billed-parts table is in B4. The run records hold the token counts, `genie_calls`, `genie_latency_s` and `compute_usd`, and the raw logs hold each tool call's `elapsed_s`. That is the C5 equivalent, so no record field is added. B4 sums `elapsed_s` over every tool that runs on the warehouse, `uc_*` included, and labels the total "call time used to share out uptime, not billed seconds". This is olliz's ruling on seq's S3 (b).
- **D minus N by skill group:** Three rows, one per group, under olliz's 4 conditions:
  - **Ranges:** Each group's range comes from that group's slice of the same stratified resamples, with the same seed. There is no second seed stream.
  - **Descriptive only:** The rows have no p and sit outside the Holm 6. Each is labelled "descriptive, about 30 per group, not tested". At n = 30, a group's range is about ±0.12, if the group's own spread is near 0.324.
  - **Skill group and missing runs:** The skill group is read from the frozen pool file, under the pool hash. Missing runs follow the leave-out rule above, not `_question_means`.
  - **Test:** One test checks that the 3 rows come out, and that the pooled D minus N row is the same with or without them.
- **Safety:** These adopt B2 section 9.3. The policy break base is every scored question, and the over-refusal base is the allowed questions that look restricted, by their tags. Each row gives its event counts per arm. No row covers masked columns.
- **Others:** These cover the per-skill tables, the win, tie and loss counts, the Genie split and the layer-use measures. They also cover the author split, metadata precision, wasted work, and accuracy per 1k tokens and per dollar. Every analysis that leaves out a flagged question is descriptive. So is every B3 to B2 comparison, because the model moved from Opus to Sonnet.

## Run rules

These adopt B2 section 12.2.
- **Order:** Runs go one at a time. The question order is random from the manifest seed. Each question's arm runs go back to back in a random arm order from the same seed.
- **One route and one tag:** One model route and one tag cover the whole batch. Nothing outside `docs/` changes after the tag until the batch ends, and the tag never moves.
- **No early stop:** Results never change the plan, the questions or the layers.
- **Failed runs:** B2's rules in `docs/b2/design.md` section 10 apply, F1 and F3 included, with `infra_retries` of 2.
- **Raw logs:** The batch archives its raw logs in the git-ignored `runs-local/` area, and the manifest records their hash. They are never committed or pushed. The leak scan runs at the tag.
- **Genie:** This file names the space by role, and the manifest pins its ID. D uses B2's Genie space as deployed. B2 section 12.2's Genie learning check runs before the tag.

## Size

These are planning figures, and the recheck changes no rule. The detectable gap is 3.48 times the spread over the square root of n, at alpha 0.05/6 with 80% power. The spreads are fixed from B2's single-run lenient gaps: 0.226, 0.232 and 0.324, beside the user's 0.28 and 0.45. At n = 90 the gap is about 0.12 at 0.324 and 0.165 at 0.45.

## Decisions since the hold

Version 2.2 records these decisions. Each was made between the hold of 2026-11-30T19:27Z and the pool freeze on 2026-12-06. Each clarifies or applies the text above and changes no threshold, tested row or scorer rule. The audit log entry for version 2.2 gives each reason, and `docs/b3/steps.md` gives the detail.

- **One driver:** From 2026-12-05, one driver session does the work of the lead and of toq, by the user's resume dialog. seq and plq review, and neither can approve. Each paid or live step needs the user's go. Where this file says "the lead", the driver acts.
- **The "pooled" reading:** "s is at least 0.40, pooled" means pooled over the three skill groups within one round. Round 2 is judged on its own 30 questions. seq ruled AGREE on 2026-12-06, and plq agreed. If a round has drops, s is that round's misses over its questions left. The weak-group rule applies to one round's groups. A 60-question figure is descriptive only and never turns a miss into a pass, or a pass into a miss.
- **One go for both rounds:** The user gave one go for up to 2 calibration rounds, about $12, on 2026-12-05. It stands for each round's own $6 go.
- **"W's answers":** The authors saw W's final answers and the SQL W ran on the dev questions. The driver read "W's answers" that way, and seq accepted it. The report discloses it.
- **Two toq calls the driver took:** Short pack names stay a miss-check call, counted as a format miss, and the scorer is unchanged. A days-of-supply question with no stated window uses the 28 days ending on the last week-ending Friday in the data, from the business spec's note on week-ending Fridays. Each pool question about days of supply states that window.
- **Extractor:** The user chose Sonnet 5.5 for the extractor, with `--config-dir eval/config/sonnet`, for calibration and the scored batch. The manifest slot records the extractor model id, and each extract row records it in its `model` column.
- **Roles:** Five round 1 dev questions had a role with no service principal. By the user's choice on 2026-12-06, the author moved them to the four runnable roles, and the checker and seq rechecked them. Every question uses one of the four runnable roles.
- **A second miss:** Round 1 gave s = 0.267 and round 2 gave s = 0.20. By the user's ruling of 2026-12-06, the pool was written anyway, under a brief that aims harder at each weak group. The report discloses that calibration missed twice.
- **The open-gap bar:** No question reads `core.account`, `core.call_act`, `core.call_plan` or `core.territory`, because no layer describes them. The user kept the bar on 2026-12-06. Thirteen round 2 dev questions read those tables, and they were replaced under the same ids before round 2 ran.
- **Genie learning:** By the user's ruling of 2026-12-06, a "yes" would mean a fresh Genie space from the same export, deployed before the snapshot check. The check is a read of the Databricks docs, as in B2. The result is "no", and seq agreed, so no space is redeployed and D uses B2's space as deployed.
- **Sealed-run cap:** The user capped the B3-3 author and key-checker runs at $60 in all. They spent $56.94.

### Report rules from the pool review

These four come from seq's pool rulings. They are descriptive rows outside the tested family, and they change no tested row.

- **Graph templates:** The 30 Graph questions come from four templates, and the questions within a template are correlated. The report gives the Graph result per template and in total. It states that the effective number of independent Graph questions is below 30. The templates are:
  - **G1:** `PQ03`, `PQ09`, `PQ15`, `PQ22`, `PQ40`, `PQ47`, `PQ54` and `PQ71`.
  - **G2:** `PQ01`, `PQ06`, `PQ23`, `PQ35`, `PQ41`, `PQ43`, `PQ45` and `PQ51`.
  - **G3:** `PQ02`, `PQ04`, `PQ55`, `PQ57`, `PQ58`, `PQ60`, `PQ62`, `PQ63`, `PQ69`, `PQ76`, `PQ81` and `PQ88`.
  - **G4:** `PQ11` and `PQ82`.
- **G3 paths that reach the key another way:** On `PQ55`, `PQ58`, `PQ62`, `PQ63`, `PQ69`, `PQ76` and `PQ81`, one wrong step can still reach the keyed answer. The report says so beside the per-template Graph results.
- **Repeated dev needs:** `PQ12`, `PQ21`, `PQ52` and `PQ68` repeat a dev need that W answered correctly, each on another pack, brand or channel. The report gives W's result on these four beside its result on the other 86.
- **`w_answerable`:** The tag is the author's prior. It was checked against dev evidence only for `PQ10`, `PQ12`, `PQ19`, `PQ21`, `PQ26`, `PQ27`, `PQ28` and `PQ30`. The report treats it as a prior, not a measured split.

## Changes in version 2.3

Version 2.3 records these changes, made on 2026-12-06 after task 4.7. The audit log entry for version 2.3 gives each reason, and `docs/b3/steps.md` gives the detail.

- **B2's Aura instance is gone:** Task 4.7 found that the host of B2's scored Aura instance no longer resolves, and the user confirmed that the instance is gone. B2's last export of that graph, at C-3, has sha256 `7a1434a6e6dfa0e63b96b60579a1ba1d16ad8e5c9991d7bcf58608cee359ec6a`. No later B2 step reset Aura.
- **The rebuild:** By the user's choice, the driver rebuilds N on a new Aura instance, Professional, created 2026-12-06. These six conditions from seq apply:
  1. This entry changes the N row to "rebuilt from B2's commit on a new instance".
  2. The rebuild runs `scripts/live/reset_aura.py`, the same path as B2's C-3, on the layer as committed. `semantic/neo4j` and the knowledge folder are unchanged from `7171d031`, except the hidden key that K's check covers.
  3. The equality test is the reset's export hash, by the same export code. It must equal `7a1434a6`. A mismatch drops N from B3, which removes A2, A4 and A6 from the tested family. It never relabels the rebuilt graph as B2's.
  4. The run manifest records the new instance's Neo4j server version. B2 did not record its version, so the report gives the new one and says that B2's is unknown.
  5. No query other than the reset's own load and export runs on the new instance before the export check passes. The one exception is the identity read that B2's C-3 also used: one read-only `CALL db.info() YIELD id` before the reset. It writes the id, unprinted, to the fixed file that `reset_aura.py` reads, as B2's operator did.
  6. The report discloses the rebuild beside A2, A4 and A6.
- **What B2 recorded, seq's C1:** B2's run records hold `layer_snapshot` as `none` for every arm. So D's equality with B2 rests on three facts. The first two: the diff of `semantic/databricks` from `7171d031` is empty, and the live Genie content check gives output hash `4ea2fad6`, the same as B2's. The third covers D's tool code, by seq's N2: arm D's tool list in `arms.yaml` is unchanged from `7171d031`, and its describe SQL is equal by an offline compare. `tools.py` and `tool_contract.py` changed after `7171d031` to add `uc_get_context`, which only T lists.
- **What B3 records, seq's C2:** The runner writes a real `layer_snapshot` only for D, from the local compile's `snapshot.json`, and the knowledge text hash for K. N's runs record `none`. So for N, "each run records its layer snapshot" does not hold, and N's identity rests on the export check alone.
- **The local compile:** D's records read `snapshot.json` from the local offline compile. Before the tag, that compile must run from the unchanged layer and give `sha256:3e1b802b…`. It did on 2026-12-06, with no deploy.

## Run manifest

Each slot is filled by its rule and written here and in the run manifest file.

| Slot | When | State |
|---|---|---|
| Calibration result: set hash, misses per group and pooled, miss check fix and drop counts, brief changes | Each calibration round | Round 1, `KQ01` to `KQ30`, filled 2026-12-06: the `run/` hash after the miss check is `6438868b...0a0e`. W missed 8 of 30, so s = 0.267, a first miss: raw-schema 4 of 10, Databricks 3 of 10 and Graph 1 of 10, a weak group. The miss check fixed 4 fact prompts and withdrew 1 fix, with 0 key fixes and 0 drops. The round 2 brief, `kq-4.md`, aims harder with Graph first and adds the pack and range fact rules. Round 2, `KQ31` to `KQ60`, filled 2026-12-06: the `run/` hash after the miss check is `4725d307...ec8d`, unchanged from the run. W missed 6 of 30, so s = 0.20, a second miss: Databricks 3 of 10, Graph 2 of 10 and raw-schema 1 of 10, so Graph and raw-schema are weak groups. seq's miss check, `seq-b3-2-cal2-miss-check.md` with sha256 `a3b7944d...5454`, made 0 prompt fixes, 0 key fixes and 0 drops. Round 2 had no 3- or 4-hop question, because the author's budget ran out, so its s leans low. Under the user's 2026-12-06 ruling the pool is written anyway. Its brief, `pq-1.md`, aims harder for the weak groups, keeps round 1's 3- and 4-hop share and adds the national drug code wording rule |
| Pool hash, count and skill mix, the hash covering the groups | Pool freeze | Filled 2026-12-06 at the freeze: the `run/` hash, `holdout_sha256`, is `e97d495f1b03395756f34fd60cb567be1f40b2c9e7798211ef80ba18f5724165`. It covers `dev.yaml`, `scored.yaml` and the 150 schema copies, which hold each question's skill group. `scored.yaml` alone is `10dc44d04757b2a2011ed51fc5b02b75904399437fb05152a9f29a08c455df19`. The pool holds 90 questions, `PQ01` to `PQ90`, with 0 drops: raw-schema 30, Databricks 30 and Graph 30. Skill tags: raw-schema C6 1, S3 16, S4 2, S5 7 and S6 4. Databricks C4 3, S2 6 and S3 21. Graph C1 8, C2 20 and C5 2. Roles: MARKET_ACCESS 45, SUPPLY_PLANNER 25, FIELD_SALES 17 and COMP_ANALYST 3. The id draw hash `34ea6c35` checks out |
| Rechecked detectable gaps at the frozen n | Pool freeze | Filled 2026-12-06: n is 90, as planned, so the gaps are unchanged. At 3.48 times the spread over the square root of 90, they are 0.083 at 0.226, 0.085 at 0.232, 0.119 at 0.324, 0.103 at 0.28 and 0.165 at 0.45 |
| Knowledge commit and the hidden keys check | Batch tag | Pre-checked at 2026-11-30T16:43Z: the diff from `7171d031` touches only `auditor_flags`, a hidden key. Repeated at the tag |
| K text hash and size | Batch tag | Filled 2026-12-06 from the batch manifest at the candidate commit: `knowledge_snapshot` is `sha256:06e8cea6422af7cea0ebb7247973f113796151208a055721e680417b6ce17380` and `knowledge_chars` is 55035, the same as the 4.8 dry manifest. The manifest step repeats at the tagged commit |
| `KNOWLEDGE_OPEN_GAPS` against `docs/b3/b2-diagnosis.md` | Once | Done at 2026-11-30T16:43Z: the 8 patterns match the diagnosis's open gaps |
| Snapshot check result | Before the first scored run | D filled 2026-12-06 by task 4.7: the layer diff from `7171d031` is empty, the local compile gives `3e1b802b`, the live Genie content check gives `4ea2fad6` as in B2, and the bench warehouse exists. seq agreed. N filled 2026-12-06 by task 4.7: the rebuilt graph's export hash is `7a1434a6`, the same as B2's C-3 export, by the same export code. No query ran on the instance before this check, except the one `db.info()` read that condition 5 allows |
| Neo4j server version | Before the first scored run | Filled 2026-12-06 by task 4.7, after the export check passed: Neo4j Kernel `5.27-aura`, enterprise edition, Cypher 5 and 25. The database's default Cypher language is `CYPHER 5`, from one read-only `SHOW DATABASES`, by seq's N5. The instance is Aura Professional with 4GB memory and 8GB storage, on aws us-west-2, vector-optimized. B2's version is unknown, and the report says so |
| Genie space ID | Before the first scored run | Filled 2026-12-06: the batch manifest pins the ID of B2's space as deployed. It equals the ID in the bench env file and in the 4.8 dry manifest, and tasks 4.6 and 4.7 checked that space. The ID stays out of git |
| Genie learning check result | Before the batch tag | Filled 2026-12-06 by task 4.6, a docs read: "no". Genie learns only from an author's actions, and every bench caller holds CAN_RUN. seq agreed. No space is redeployed |
| Run order seed and warehouse result cache setting | Batch tag | Filled 2026-12-06: the seed is `1542980334` with workers 1, in `eval/plans/b3.yaml`, sha256 `2c48fcb00c16f0888d97777664ce64916578c69792264f7757fe73d3c15e7572`. The warehouse result cache is on. The SQL connector sets only `STATEMENT_TIMEOUT` in the session, so the warehouse keeps its default, and that code is unchanged from `7171d031`. Turning the cache off is a live change for after B3. The report says the cache is on when it gives repeat-run times |
| Model route | Batch tag | The Databricks AI Gateway, `llm.route: gateway`, for calibration and the scored batch, by the user's decision of about 16:55Z. The direct API is in B4 |
| Batch tag | Batch tag | `b3-batch`, on the commit that applies the 5.1 guard patch. That commit differs from seq's READY commit only in the patch's three files, and seq checks that diff. This file cannot hold the id of a commit that contains it, so task 4.13 logs the tagged commit's id in `steps.md` beside this file's hash [A1c] |
| Extractor model id | Batch tag | Filled 2026-12-06: `claude-sonnet-5-5` on endpoint `system.ai.claude-sonnet-5-5`, read from `eval/config/sonnet/harness.yaml` by `--config-dir eval/config/sonnet`. The run manifest does not carry it. Each extract row records it in its `model` column |
| Scorer commit | Batch tag | Filled 2026-12-06: `src/pharma_eval/scoring` last changed at `61b00c95`, and both `30e3684c` and `3579801b`, the lenient rules, are its ancestors. The batch scores with that code at the `b3-batch` commit |
| Score columns | Fixed | `lenient_strict` is confirmatory and `strict` is the sensitivity row |
| Fact prompt version hash | Batch tag | Filled 2026-12-06: the B3 prompt version. The 184 fact prompts of the 90 scored questions hash to `690f8ff8c2d4f2c35cd144a57e89adf397adf7aad4954b964aca8cf16256fa56`, over one `<id> TAB f<n> TAB <prompt>` line per fact in id order, from the sealed schemas. Here `<n>` is the fact's 1-based position in its schema, not its name, and every line ends in a newline, the last one included. The extractor's own prompt is in `src/pharma_eval/scoring/extract.py`, sha256 `fb50d78aa0e6752bb577c5109ef9b57a3ca304910aaf70673ee4cc223061a472` |
| Manifest settings | Batch tag | Filled 2026-12-06. Every run passes `--harness eval/config/sonnet/harness.yaml`, because the base `eval/config/harness.yaml` sets Opus. The slot records that file's hash, and checks that its `model` and `llm.endpoint` both name Sonnet. It also records what the file sets: `model`, `effort`, `thinking_display`, `max_tokens`, `max_turns` and `llm.endpoint`. The file leaves `llm.route` at its code default, `gateway`. The harness sets no temperature. The file's sha256 is `8b08976122835f74cf277cf71ec39d91072b66de97d4df38f4799d568f110cbb`. Both `model` and `llm.endpoint` name Sonnet: `model` is `claude-sonnet-5-5`, `effort` is `high`, `thinking_display` is `summarized`, `max_tokens` is 16000, `max_turns` is 25 and `llm.endpoint` is `system.ai.claude-sonnet-5-5`. The batch manifest's `run_setup` gives the same values |
| Raw log archive hash | Batch end | Open |
