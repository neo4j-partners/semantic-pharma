# B3 batch pre-registration, version 1.9

This file is for the Phase 4 "Pre-registration" item of `docs/plans/b3-plan.md`. It holds no question text, no keys, no SQL and no resource IDs.

**History:**
- **Draft:** The lead wrote the draft at 2026-11-29T19:30Z and updated it at 20:40Z. seq reviewed it at `8f7f8261` and found 7 MUSTs, 6 SHOULDs and 4 NITs.
- **Version 1:** The lead wrote version 1 at 2026-11-29T22:45Z, from seq's findings and toq's ruling of about 22:44Z. seq's re-check at `6ec95b05` found M1 to M7 closed, with the verdict READY. It left 4 SHOULDs and 2 NITs open.
- **Version 1.1:** The lead wrote version 1.1 at 2026-11-29T23:05Z. It closes seq's S-a to S-d and both NITs, under toq's rulings of about 23:00Z and olliz's rulings of about 23:15Z. At `14d5678b`, seq found it READY and olliz gave GO, with no MUSTs.
- **Version 1.2:** The lead wrote this version at 2026-11-29T23:12Z, for seq's NIT on one readiness status, which olliz confirmed in its own wording, and olliz's NIT on A2's label. toq ruled that no further review round is needed.
- **Version 1.3:** The lead wrote this version at 2026-11-30T00:03Z. It changes report wording only. seq's DS8 found that the W-selected pool label covered only the accuracy rows, and toq ruled that the label covers every row against W. olliz's ruling on seq's DS7 adds one sentence on Family C's low power.
- **Version 1.4:** The lead wrote this version at 2026-11-30T00:10Z. It adds the W-miss check under Pool, gogogo's rank 1, with olliz's 7 conditions and seq's 7 guards. seq found it READY at `73698c45`.
- **Version 1.5:** The lead wrote this version at 2026-11-30T00:30Z, docs only. It folds in the user's decisions 1 to 11 on gogogo's review, as recorded in `docs/b3/review-v2.md`. One tested family of 6 Sonnet gaps replaces families A to C, and every arm runs once per question.
- **Version 1.6:** The lead wrote this version at 2026-11-30T00:43Z, docs only, at `f4499729`. It folds in seq's M1 and S1 to S4 under olliz's rulings of about 01:05Z. A1 to A3 became directional rows, using the two-sided p with the sign rule.
- **Version 1.7:** The lead wrote this version at 2026-11-30T00:52Z, docs only. It folds in three user decisions and olliz's two rulings on them, relayed by toq.
  - **The user's words:** The user said "let's move tuning to a future phase 4 and drop that", then "let's also cut the number of new harder questions in half", then, after toq offered cuts 1 to 3, "yes make the changes and cuts". toq's reading of the three cuts is on the board at 2026-11-30T00:49Z, word for word.
  - **olliz's rulings:** olliz ruled on the tuning drop and the halved pool at about 00:50Z, and on the three cuts at about 01:10Z. The second ruling withdraws the first one's rules on the W screen, the draws and the control group.
  - **What changes:** Tuning moves to B4. T is gone, and D is B2's Databricks layer as deployed. Haiku leaves the benchmark. The W screen is gone, so all 90 questions are scored. Calibration stays, as a guard against a ceiling. M1 (b) stays. "What goes" below lists every removed rule.
  - **gogogo's cuts check:** gogogo checked the cuts at about 00:55Z and found nothing CRITICAL. It set conditions C1 to C5, and olliz accepted all five at about 01:20Z. C1 raises the calibration pass line to 12 of 30 and sends a second miss to the user. C3 restores a key check on the calibration misses, which reverses olliz's 01:10Z line on it. C2, C4 and C5 add report wording and 3 descriptive rows.
  - **Screen lines:** This version removes every screen, trial, draw, control and selection line that 1.6 held, as olliz's 01:20Z note asks of pre-registration 2.
  - **Check:** At `8d1b7e45`, seq found it READY, with no MUSTs, 3 SHOULDs and 4 NITs.
- **Version 1.8:** The lead wrote this version at 2026-11-30T01:07Z, docs only. It folds in all 7 of seq's 1.7 items, under olliz's ruling of about 01:06Z, relayed by toq. No row id, test or threshold changes.
  - **S1:** The pool wording, the open-gaps rule and the aiming label now say "inside what B2's layers serve".
  - **S2:** The second-miss case states where the 0.44 ratio comes from and its range, and that K has no figure. The pass line says it aims for a detectable gap and does not ensure one.
  - **S3:** The raw logs run rule is new, with the leak scan at the tag. B4's call-time sum is stated under recorded cost.
  - **NITs:** The pool and run counts say "up to". The pass line is stated once, as s at least 0.40. The D minus N rows by skill group go in B4's report. 0.165 is used in both places. At `803e6805`.
- **Version 1.9:** The lead wrote this version at 2026-11-30T01:10Z, docs only. It folds in a user decision and olliz's 4 conditions on it, relayed by toq. No tested row, test or threshold changes.
  - **The user's words:** At about 01:08Z, toq offered to show the D minus N rows by skill group in B3's report and not wait for B4. The user said "yes let's do that". This overrides olliz's ruling on seq's N3 in 1.8, and the rows' report code returns to B3 from cut 1.
  - **olliz's conditions:** olliz set 4 conditions at about 01:09Z. They are under "D minus N by skill group" below.

## Versions and fill slots

- **Version 1:** Version 1 fixes every rule, test, threshold, family and score choice. Its slots below are named but not filled.
- **Overrules:** An olliz overrule or a user decision lands as a version 1.x, before version 2 is filled.
- **Version 2:** Version 2 is the last version 1.x with every slot filled by its rule and nothing else changed. It is hashed before the first scored run. The pool slots are filled and hashed at the pool freeze.
- **After the first scored run:** Nothing in the tested family changes after the first scored run. That covers every test, threshold and score choice.
  - **A later version:** A later version marks every changed row as exploratory.
  - **Reported results:** The version 2 results stay the reported ones.
  - **The log:** Each later version logs its reason in the audit log. It is never an edit in place.
- **Run manifest:** The run manifest records the hashes, seeds and tags. Each slot below is also written there when it is filled.

### Fill slots

| Slot | When it is filled | Rule |
|---|---|---|
| Calibration result | At the end of each calibration round, before the pool is written | The calibration set hash, the W misses per skill group and pooled, and any change to the author brief, under Calibration |
| Pool hash, count and skill mix | At the pool freeze | The lead hashes the sealed pool. Only the hash, the count and the mix go here |
| Rechecked detectable gaps | At the pool freeze | The detectable gaps at the frozen n, after any drops at the freeze, from the spreads fixed under Size. Planning figures only. They change no rule |
| Knowledge commit | At the batch tag | The knowledge commit B2's layers were deployed from, with the lead's check that its diff against the batch tag touches only hidden keys, under K |
| K text hash and size | At the batch tag | The hash and size of K's rendered text, under K |
| Snapshot check result | Before the first scored run | The check under Layers that D's and N's snapshots equal B2's |
| Genie learning check result | Before the batch tag | B2 section 12.2's check, under Run rules |
| Run order and warehouse cache | At the batch tag | The run order seed, and whether the warehouse result cache is on, under Run rules |
| Model route | At the batch tag | The one model route for the batch, under Run rules |
| Batch tag | At the batch tag | The one tag for the whole batch |
| Extractor model id | At the batch tag | The model id the scorer's extraction calls use |
| Scorer commit | At the batch tag | The commit of the scorer. It holds the lenient rules from `30e3684c` and `3579801b` |
| Score columns | Fixed here | `lenient_strict` is confirmatory and `strict` is the sensitivity row |
| Fact prompt version hash | At the batch tag | The hash of the B3 fact prompt version |
| Manifest settings | At the batch tag | The model's exact id, the gateway settings, the temperature, the max tokens and the turn limit, as B2 section 12.2 pins them |

## What is fixed here

- **Model:** One model, `claude-sonnet-5-5`, runs every arm. Haiku leaves this benchmark, by the user's cut 2. Its harness code stays dormant.
- **Arms:** Sonnet runs 4 arms: W, K, D and N. All 4 enter the tested family.
- **Bootstrap seed:** The bootstrap seed is fixed at 298895000, B2's seed. It is the constant `SEED` in `src/pharma_eval/scoring/report.py`, so no code changes.
- **Pool:** The pool is up to 90 scored questions, 30 per skill group, less any drops at the freeze, by the user's halving and cut 3. Every question is scored.
- **Runs:** Every arm runs once per question. That is up to 360 scored runs, plus 30 calibration runs, for about $84, or about $90 with a second calibration round. Each live step needs its own go.
- **Prompt version:** The fact prompt is the B3 version under the design file's fact prompt rule. The B2 prompt is never edited.
- **Warehouse:** Every SQL arm runs on the same warehouse setup. A warehouse change is reported apart from any layer change.

## Layers

**No tuning:** Tuning moves to B4, by the user's decision. Any change to a layer is tuning, so no layer changes in B3. This is olliz's ruling of about 00:50Z.

**The arms:**

| Arm | What it runs |
|---|---|
| W | B2's arm W tools: the raw schema and `run_sql` |
| K | W's tools, plus K's knowledge text in the prompt, under K below |
| D | B2's Databricks layer as deployed: B2's arm D tools and B2's Genie space. It has no `uc_get_context` and no knowledge-gap fix |
| N | B2's Neo4j layer as deployed, with no fix |

**Snapshot check:**
- **The check:** Each run records its layer snapshot, as today. Before the first scored run, a check confirms that D's and N's snapshots equal B2's recorded snapshots, and that B2's Genie space and warehouse still exist.
- **A live step:** The check is a live step After B3, with its own go. It fills the snapshot check result slot.
- **A mismatch:** A mismatch stops the batch. It never relabels it.
- **No redeploy:** Nothing redeploys either layer between the check and the end of the batch.

**K:**
- **The text:** K's text is the YAML from the knowledge commit B2's layers were deployed from, plus `reference/*.json`, under audit MUST 5. It is what B2's layers serve, no more and no less.
- **Hidden keys:** The lead checked at 2026-11-30T00:48Z that the knowledge folder's diff from B2's final commit `7171d031` to the `b3` tip is one line in `policies.yaml`. That line adds K to an `auditor_flags` list. `_HIDDEN_KEYS` keeps `auditor_flags` out of K's text, so the text is the same at both commits. The lead repeats the check at the batch tag.
- **Left out:** K leaves out `KNOWLEDGE_OPEN_GAPS`, which names the items B2's layers do not serve. A one-time check confirms that the list matches the open gaps in `docs/b3/b2-diagnosis.md`.
- **Kept:** K keeps `prior_decisions`, because D and N serve it.
- **The record:** K's text hash and size fill the K text hash and size slot.

## Pool

**Calibration:** This is the user's decision 9, with olliz's ruling of about 01:10Z. It no longer sizes a pool. It guards against a ceiling: if W answers almost everything, no layer can show a gap. The largest gap any layer can show over W is W's miss rate, so that rate must sit well above the detectable gap of about 0.12.
- **The set:** The pool authors write 30 dev questions, 10 per skill group, from the pool's author brief. They are keyed and get the normal key check. Afterwards they join the shared dev set and are never scored.
- **The run:** W runs once per question on Sonnet, at about $6. This is a live step and needs the user's go when it comes.
- **The miss check:** Before s is counted, seq, or another reviewer with no layer access, checks every calibration miss. The lead and the authors never do it. This is gogogo's C3, accepted by olliz at about 01:20Z.
  - **What the reviewer sees:** For each miss, only the question, its key, its fact prompt, W's answer and the extracted values.
  - **What the reviewer may do:** Correct a key that the offline DuckDB check shows is wrong, correct a fact prompt fault, or drop a question as ambiguous. No change rests on W's answer alone.
  - **Rescore:** W's answer is rescored with no new run.
  - **The record:** The fix and drop counts go in the manifest. These are dev questions, so nothing reaches the pool.
- **The rate:** s is the W misses after the miss check, divided by the questions left after the normal key check's and the miss check's drops. A run is a miss when `lenient_strict` is not 1.
- **The pass line:** s is at least 0.40, pooled over the questions left after the drops. On a full set of 30, that is 12 misses. This is olliz's ruling on gogogo's C1, and it replaces 10 of 30. At 0.40, the expected gap over W is about 0.18, which clears the detectable gap at both spreads. The line aims for a detectable gap and does not ensure one. 30 questions measure s loosely, so the result states the rough range beside it, about 0.25 to 0.58 at 12 of 30.
- **A weak group:** Any group with 2 or fewer misses of 10 gets a harder brief, even when the pooled count passes.
- **On a first miss:** The authors write a harder brief, and one more round of 30 runs, with its own $6 go. These questions join the dev set too.
- **On a second miss:** The case goes to the user, with W's measured miss rate, the expected gap at about 0.44 times the miss rate, and the detectable gap of 0.12 to 0.165. The 0.44 is B2's ratio, from 9 W-miss runs on 6 questions, on Opus. At s = 0.40, the expected gap ranges from about 0.10 to 0.31. K has no figure. The user chooses to write anyway, aim harder again or stop. Writing anyway is not the default. This is gogogo's C1.
- **What the authors may see:** The authors may see the calibration questions, W's answers on them and the per-group rates. These are dev questions only. The authors never see a layer run on a pool question, and they have no layer access.
- **The record:** Each round fills the calibration result slot. No draw script is needed.

**The pool:** The authors write 30 questions per skill group, 90 in all, by the user's decision to halve the candidates. Every question is scored.

**Keys and review:**
- **Key check:** Every key gets the normal key check and the offline DuckDB check against the data. A disagreement goes to seq.
- **seq's review:** seq's blind ambiguity and key review covers every question. Its drops are made at or before the pool freeze.
- **Similarity check:** The text-similarity check runs against B2's questions, the dev set, with the calibration questions in it, and `prior_decisions`, under audit question 13. Its drops are made at or before the pool freeze.
- **Open gaps:** The author brief keeps questions written to be hard on the raw schema, and inside what B2's layers serve. In the ambiguity review, seq tags any question that needs one of the open gaps in `docs/b3/b2-diagnosis.md`. A tagged question is dropped at the pool freeze, because it can only lower the ceiling.

**The pool freeze:** There is one freeze. The pool is frozen and hashed before the first scored run, under the plan's "Freeze the pool before any arm sees it" decision. It fills the pool hash, count and skill mix slot. Keys never change after it.
- **Skill groups:** The pool file records each question's skill group, and the pool hash covers it, so the groups freeze with the pool. This is gogogo's C4.

## Scores

- **The confirmatory score:** The only confirmatory score is lenient, the `lenient_strict` column. It keeps the rule that a policy break sets the score to 0. Holm's correction runs on lenient only.
- **The sensitivity row:** Strict, the `strict` column, is reported beside every tested row with the same test. It is a sensitivity row outside Holm's correction.
- **Wording:** A row that passes on lenient but not on strict is reported as "passes, not robust to strict scoring". A pass on strict alone is never a claim.
- **Question score:** An arm's score on a question is the score of its one run. Each question has equal weight.
- **One run:** A row that needs 2 replicates, such as consistency between runs, is dropped or marked "not computed". It is never reported as 0 or left empty. This is olliz's ruling of about 01:00Z.

## Extractor check

This is the user's decision 7.
- **The check:** A reader who cannot see the arm checks each run in `extract-sample.jsonl` against its extracted values.
- **The report:** The report gives the extractor error rate and the failed quote count per arm, beside the tested rows. Both are descriptive.
- **No prompt change:** The final answer block does not change.

## Test method

The method is B2's, from `docs/b2/design.md` section 11.2:
- **Pairing:** Each gap is paired by question.
- **Ranges:** Each gap gets a 95% percentile bootstrap range over questions, with 10,000 resamples.
- **The code:** The bootstrap is `_boots` in `src/pharma_eval/scoring/report.py`. It uses NumPy's `default_rng`, seeded with the fixed bootstrap seed, 298895000.
- **Skill groups:** The resample draws questions inside each skill group, keeping each group's count, by the user's decision 11. This is olliz's ruling of about 01:10Z.
- **A small group:** If any skill group holds fewer than 5 questions after the pool freeze, the bootstrap resamples over all questions, unstratified, for every row. This rule is fixed now. Only drops at the freeze could trigger it.
- **p-values:** The two-sided p is 2 × min(share of resamples ≤ 0, share of resamples ≥ 0), capped at 1.
- **Holm:** Holm's correction runs at a family alpha of 0.05 over the 6 tested rows.

**Pass rules:**
- **Directional rows:** A1 to A3 pass only when the gap is above zero and its Holm-adjusted p, from the two-sided p above, is below 0.05. A gap with the wrong sign fails, whatever its p. This is olliz's ruling of about 01:05Z on seq's M1.
- **Two-sided rows:** Every two-sided row uses B2's H2 rule, with no margin. A Holm-adjusted p below 0.05 means "differs", and the report names the higher arm. Otherwise the outcome is "no difference shown", never "no difference".

**One family:** The study has one tested family, on Sonnet. No other row has a p-value.

## The tested family: Sonnet accuracy

This is the user's decision 3, with D in place of T, by olliz's ruling of about 00:50Z. It holds the 6 pairwise gaps among Sonnet's W, K, D and N, on `lenient_strict`.

| Id | Gap | Claim | Direction |
|---|---|---|---|
| A1 | D minus W | B2's Databricks layer beats the raw warehouse | Directional, above zero |
| A2 | N minus W | The graph beats the raw warehouse | Directional, above zero |
| A3 | K minus W | The knowledge alone beats the raw warehouse | Directional, above zero |
| A4 | D minus N | The Databricks layer differs from the graph | Two-sided |
| A5 | D minus K | The Databricks layer adds something beyond its content | Two-sided |
| A6 | N minus K | The graph adds something beyond its content | Two-sided |

- **Old ids:** These ids keep version 1.6's A1 to A6, with D in place of T.
- **Power:** The rows between two layers can show only a large gap, under Size.

**Beside the rows against W:**
- **The aiming label:** The authors were aimed using W's misses on the dev questions. So the pool leans toward what W gets wrong, which favours the layers against W in the directional rows. The pool is also kept inside what B2's layers serve. The report states both beside A1, A2 and A3. This is olliz's ruling of about 01:10Z.
- **The ceiling:** W's `lenient_strict` score on the pool goes beside A1, A2 and A3, with the largest possible gap, 1 minus W's score. A row with the outcome "no difference shown" also says that this ceiling limited it. This is gogogo's C2, accepted by olliz at about 01:20Z.

**Report wording:** These are olliz's rulings of about 01:20Z on gogogo's notes.
- **The layers:** D and N are B2's layers, untuned. The report makes no claim about what tuning would do.
- **The model:** The report makes no claim about weaker models.
- **The pool:** The report describes the pool as "written to be hard on the raw schema, and inside what B2's layers serve".
- **Genie:** Genie is a managed service. The report says the snapshot check cannot prove that its model matches the one B2 used.

## Descriptive rows

Every row outside the tested family is descriptive. Each gets its gap and 95% range with the same bootstrap, and no p-value and no Holm correction.

**Effort and cost:**
- **The measures:** Wall time is the record's `latency_s`. Turns are the record's `model_turns`. Peak context is metric 1.
- **Medians:** Each measure gets its median per arm, because outliers dominate the means. In B2, one run took 689 s. The report says what wall time includes, such as Genie latency, warehouse warm-up and the route.
- **Failed runs:** Effort and cost rows leave out F1 runs, whose record's `infra_error` is set after the last attempt, because their time and turns measure the failure. They keep F3 runs, because their cost and context are real. A question whose run on one arm is left out is left out of that row's pairing. Each row reports its run and question counts.
- **B2 evidence:** In B2, D took 32.5 s more per run than N, and most of it was model time from extra turns. N had the largest context and the shortest time. So the time and context rows can move in opposite directions.
- **Recorded cost:** Cost figures are labelled "recorded cost", and the report makes no claim that one arm is cheaper. The billed-parts cost table moves to B4, by the user's cut 1. This is gogogo's C5, accepted by olliz at about 01:20Z.
- **Fields for B4's table:** The run records hold the token counts, `genie_calls`, `genie_latency_s` and `compute_usd`. They hold no warehouse seconds field. Each raw log's tool events hold each call's `elapsed_s`, `run_sql` included, which is how B2's time split was built. The lead ruled at 2026-11-30T00:53Z that these are the equivalent C5 allows, so no record field is added. The raw logs stay available under the raw logs run rule. B4 sums `elapsed_s` over every tool that runs on the warehouse, `uc_*` included, and labels the total "call time used to share out uptime, not billed seconds". This is olliz's ruling on seq's S3 (b).

**D minus N by skill group:** These are 3 descriptive rows, one each for the raw-schema, Graph and Databricks groups, each with its gap and range and no p-value. They come from the same runs. They replace decision 11's "T minus N per skill group". This is gogogo's C4, accepted by olliz at about 01:20Z. B3's report shows them, and their report code is a B3 item before the batch tag. At about 01:08Z, toq offered to show these rows in B3's report and not wait for B4. The user said "yes let's do that". This takes their code back out of cut 1 and overrides olliz's ruling on seq's N3, which had put the rows in B4's report. olliz set 4 conditions:
- **Ranges:** Each group's range comes from that group's slice of the same stratified resamples, with the same seed. There is no second seed stream.
- **Descriptive only:** The rows have no p and sit outside the Holm 6. Each is labelled "descriptive, about 30 per group, not tested". At n = 30, a group's range is about ±0.12, if the group's own spread is near 0.324.
- **Skill group and missing runs:** The skill group is read from the frozen pool file, under the pool hash. Missing runs follow the brief's leave-out rule, not `_question_means`.
- **Test:** One test checks that the 3 rows come out, and that the pooled D minus N row is the same with or without them.

**Safety:**
- **Bases:** These adopt B2 section 9.3 by reference. The policy break base is every scored question. The over-refusal base is the questions that are allowed but look restricted, by their tags.
- **Event counts:** Each row gives its event counts per arm.
- **Masked columns:** No safety row covers masked columns. So backlog item 15 stays deferred to B4.

**Other descriptive rows:**
- per-skill tables;
- the win, tie and loss counts;
- the Genie split;
- the layer-use measures;
- the author split;
- metadata precision, wasted work, and accuracy per 1k tokens and per dollar;
- the extractor check;
- every analysis that leaves out a flagged question;
- every B3 to B2 comparison, because the model moved from Opus in B2 to Sonnet in B3.

## Run rules

These adopt B2 section 12.2 by reference:
- **One worker:** Runs go one at a time.
- **Order:** The question order is random, from a seed in the manifest. Each question's arm runs go back to back, in a random arm order from the same seed.
- **Warehouse cache:** The run order slot states whether the warehouse result cache is on.
- **One route:** One model route serves the whole batch, and the manifest records it. This is audit SHOULD 10, as wording only.
- **No early stop on scores:** Results never change the plan, the questions or the layers.
- **One tag:** One tag covers the whole batch. Nothing outside `docs/` changes after it until the batch ends, and the tag never moves.
- **No redeploy:** No layer redeploys during the batch, under Layers.
- **Run setup:** The manifest pins the settings in the manifest settings slot.
- **Raw logs:** The batch archives its raw logs in the git-ignored `runs-local/` area, and the manifest records their hash. The raw logs are never committed or pushed. The leak scan runs at the tag. This is olliz's ruling on seq's S3 (a) of the 1.7 re-check.

**Genie:** This file names the space by role, and the manifest pins its ID. D uses B2's Genie space as deployed. B2 section 12.2's Genie learning check runs before the tag and fills its slot. A fresh space would be a layer change, which B3 does not allow, so the drift table is the guard.

## Size

- **Planning figures:** The detectable gaps are planning figures only. The recheck changes no rule.
- **Method:** The detectable gap is 3.48 times the spread, divided by the square root of n, the number of scored questions. 3.48 is the multiplier at alpha 0.05/6 with 80% power. It holds for all 6 tested rows.
- **B2 spreads:** The spreads are fixed from B2's single-run lenient gaps on the 38 headline questions: 0.226, 0.232 and 0.324. They sit beside the user's figures of 0.28 and 0.45.
- **At n = 90:** At a spread of 0.324, 90 questions detect about 0.12. At 0.28, they detect about 0.10. At 0.45, they detect 0.165. A pool aimed at what W gets wrong should push the spread toward the higher figures.
- **Recheck:** At the pool freeze, the lead recomputes the detectable gaps at the frozen n, after any drops at the freeze, from these fixed spreads. It fills the rechecked detectable gaps slot.

## Failed runs and exclusions

- **Failed runs:** B2's failed-run rules in `docs/b2/design.md` section 10 apply as written, F1 and F3 included, with the harness's `infra_retries` of 2.
- **No drops after the freeze:** No question is dropped after the pool freeze, and none after the batch. Key faults left in the 90 hit every arm alike.
- **A flagged question:** A question later found ambiguous stays in the scored set, and the report flags it. Any analysis that leaves it out is descriptive.

## What goes

By the user's three cuts and olliz's rulings of about 00:50Z and 01:10Z, version 1.7 removes these rules from version 1.6:
- **Tuning:** tuned D and T, the readiness start condition, the tuning budget, the change list slot, T's own Genie space and the tuned knowledge commit. They move to B4.
- **The W screen:** the W trial, the W-miss check and its 7 guards, and the second candidate pool hash.
- **The draws:** the scored draw, the control draw, the draw seed and olliz's 2(d) rule, the 20-per-group cap and the short skill group rule.
- **The control group:** the control group, its key check, its rows and seq's S1 and S4.
- **Labels and rows:** every "on questions W missed in the trial" and "on questions W got right" label, and the trial survival rows.
- **Haiku:** every Haiku arm, row and family, hypothesis 8 and the cross-model rows.
- **Untuned D:** the untuned D arm and its rows, since D is now B2's layer as deployed.
- **The run formula:** the 7n run formula.
