# B3 batch pre-registration 3

This is pre-registration 3, version 3.2. The B3 driver wrote it on 2026-12-10 for step R6 of `docs/b3/b3-improved.md`, under the user's "r6 go". Version 3.1 fills the R6 slots after the user kept both caps on 2026-12-10. Version 3.2 corrects group N and the all-files hash to the values after the PR #23 fix, from seq's M8 rerun at READY. It holds no question text, no question ids, no keys, no SQL and no resource IDs.

- **What it is:** It governs the B3 scored batch after the redesign of 2026-12-06. That redesign split Genie into its own arm, G, and gave D and N the same improvements.
- **What it replaces:** Pre-registration 2.3, `docs/b3/preregistration-2.md`, was superseded by the redesign before any layer arm ran on a pool question. 2.3 and seq's READY files stay unchanged as the record, by Decision 11. seq's READY files for 2.3 are `seq-b3-4.9-ready.md`, sha256 `cb1607bc`, and `seq-b3-4.9-ready-carry.md`, sha256 `179c6874`, both in scratch. seq's 4.7 review of 2.3 is `seq-b3-4.7-prereg-2.3-review.md`, sha256 `04e770ed`.
- **What carries over:** Every 2.3 rule this file does not change still holds. The sections below restate the ones the batch needs, and mark each change. "2.3 rows superseded" at the end lists each 2.3 rule this file replaces.
- **Review:** seq reviews this draft. No scored run starts until seq finds it READY.
- **Before the hash:** A user decision or a seq ruling before the hash lands as version 3.x, with its reason in `docs/b3/steps.md`.
- **The hash:** When every slot is filled, the driver hashes this file before the first scored run. After that run, nothing in either tested family changes. A later version marks each changed row as exploratory, logs its reason in `docs/b3/steps.md` and is never an edit in place.

## Fixed

- **Model:** `claude-sonnet-5-5` runs every arm, through the Databricks AI Gateway. Haiku is out of this benchmark.
- **Arms:** W, K, D and N enter family A on all 90 pool questions. G enters family G on its 30.
- **Pool:** The frozen pool, `holdout_sha256` `e97d495f1b03395756f34fd60cb567be1f40b2c9e7798211ef80ba18f5724165`, 90 questions, 30 per skill group, with 0 drops. Every question is scored.
- **Runs:** Every arm runs once per question. That is 360 runs on W, K, D and N, plus 30 runs on G.
- **Bootstrap seed:** 298895000, the constant `SEED` in `src/pharma_eval/scoring/report.py`, as in 2.3.
- **Run order seed:** 1542980334, as in 2.3. G's draw uses the same number.
- **Prompt:** The B3 fact prompts, unchanged from 2.3.

## Layers and arms

This section replaces 2.3's. 2.3 ran B2's layers untuned. B3 changed the layers on purpose, under the parity rule of Decision 1.

| Arm | What it runs |
|---|---|
| W | B2's arm W tools: the raw schema and `run_sql`. Unchanged from B2 |
| K | W's tools, plus K's knowledge text in the prompt. The text now holds the shared knowledge after lane A's gap work |
| D | The improved Unity Catalog layer, with no `genie_ask`. D is not B2's D |
| N | The improved Neo4j layer, with a mirror of every D tool or a disclosed reason. N is not B2's N |
| G | A Claude agent whose only data tool is `genie_ask`, on a fresh Genie space compiled from the improved shared knowledge |

- **Parity:** Every D tool names its N mirror in `arms.yaml`, or `semantic/shared/parity/not_expressible.yaml` gives the reason. That file's sha256 is `d6b15ac21e21f60db8d095e80cdaca55a94aa38d01d79e758185d2ae92b0e485`.
- **G's identity:** G runs as each question's role principal, with CAN_RUN only on its space. The Genie learning check passed for that space at R4.
- **N's certified query mirrors:** They run the same certified SQL on the warehouse, because the graph holds no supply or bill-of-materials rows. The report says so.
- **The P7 view [seq C4]:** On a P7 warehouse call, N's agent sees the mapped call, not the SELECT that ran. D's agent sees its function call. Neither agent sees the join.
- **P7 rights, contract revision 3.8 [seq M3]:** D's function may run with its owner's rights, and N runs as the principal. On any P7 difference, the principal's rights govern: D is fixed to refuse, and N is never widened to match D. All 44 P1 and P7 checks passed at R5 attempt 4.
- **Report wording, a change from 2.3:** D and N are the improved layers under the parity rule of Decision 1, not B2's layers. There is no claim about weaker models. The pool is "written to be hard on the raw schema, and inside what B2's layers serve".
- **Genie's model:** G's space hash check cannot prove that the model behind Genie is the same through the batch. The report says so beside G1 and G2.

### What changed after the pool froze

The report discloses each of these beside every row they touch.

- **The layers and K changed after the freeze:** Builders with no pool access made every change. Each change cites its `b2-diagnosis.md` item or its contract line, and a lane reviewer under the same no-read list checked the citation.
- **The pool was aimed:** The authors were aimed using W's misses on dev questions. That favours the layers against W. The pool is kept inside what B2's layers serve.
- **2.3 was superseded:** The redesign came before any pool run. W ran only on calibration questions before it.
- **D is not B2's D:** D dropped `genie_ask`, gained `uc_get_context`, a metric tool, a join path tool and richer table facts. D's and N's prompts and `arms.yaml` entries differ from B2's. The arm pins below give both.
- **G's draw ran before R5:** By seq's ruling 3 in `seq-b3-r6-four-rulings.md`, the draw ran on 2026-12-09 on `next` at `9ecb874c`, before R5. The reason was the schedule. The subset never changes, whatever R5 found.

### Harness changes before the batch

- **Array cells, PR #22:** `plain_value` turns numpy arrays into lists and numpy scalars into Python values, once, on every cell in `fetch_limited`. Before it, W, K and D saw ARRAY cells as numpy repr strings, in B2 and in B3's W calibration. N saw lists, and G is not affected. B2 to B3 comparisons on questions that read an ARRAY column carry this caveat.
- **N's prior decisions, PR #23:** N now serves a prior decision's stored artifact list in stored order, as D does. Before it, N dropped the 2 tool-kind entries that no node backs, and sorted the list. B2's N numbers carry that defect.
- **G's space re-pin, PR #25:** G's live space hash moved from R4's `bf8299f8` to `d428dfd1`, by `seq-b3-r5-attempt2-genie-ruling.md`. The service added 8 joins by itself right after create. seq's M8 rerun on the live content passed.
- **R5 coverage step, PR #26:** R5 gained a direct coverage step. It changes no arm's tools or prompt.
- **Two R5 lines that got no fix:** R5 attempt 4 logged `K run_sql errors=1` and `D uc_query_metric errors=1`. The first was the agent's own invalid SQL, and the second was a refused undeclared dimension, which N refuses too. Both runs recovered. seq ruled neither a tool fault, in `seq-b3-r5-attempt4-pass-ruling.md`, so no Decision 9 fix and no pin move followed.
- **R5 was a tool check [seq R0 M5]:** R5's answers were not scored or shown to builders.

## The leak rule

Decision 10 fixed this rule in `docs/b3/b3-improved.md` before seq's check ran at R3. This file restates it unchanged.

- **A leak:** A key value or shingle text in an artifact is a leak. The driver traces its source, and seq rules. The owning lane removes it on a contract line that gives no reason.
- **Not a leak:** Same-computation overlap is not a leak. No layer changes and the question stays. A sensitivity row runs without the flagged questions. Builders see only the count.
- **The check covers what runs [M8]:** If a checked artifact changes after R3, the same script reruns on it before the batch, under the same rule.
- **The script:** `b3-r3-leak-check.py`, sha256 `b7c750b052c24c1220d4e8d7d59016dfea570dd478c1092c1dc750760779adac`.
- **The result:** R3 PASS by ruling. There were 17 value hits, all traced to artifacts older than the pool, and none was a leak. The M8 rerun after R4 found the same 17, and the G read-back rerun after R5 attempt 2 added none. seq's M8 rerun at READY, on `1df3093b`, found the same 17 hits, none in `semantic/neo4j/tools.cypher`. No sensitivity row is needed.

## Scores and tests

These keep 2.3's rules, with family G added.

- **Confirmatory score:** `lenient_strict` is the only confirmatory score. A policy break sets it to 0. Holm's correction runs on it only.
- **Sensitivity row:** `strict` goes beside every tested row with the same test, outside Holm. A pass on lenient alone reads "passes, not robust to strict scoring". A pass on strict alone is never a claim.
- **Question score:** An arm's score on a question is its one run's score, and each question has equal weight.
- **Method:** B2's method, from `docs/b2/design.md` section 11.2: paired gaps by question, a 95% percentile bootstrap range over questions, 10,000 resamples, stratified by skill group, with the fixed seed. If any group holds fewer than 5 questions in a row's set, that row resamples unstratified.
- **p and Holm:** The two-sided p is 2 × min(share of resamples ≤ 0, share ≥ 0), capped at 1. Holm runs at alpha 0.05 within each family.
- **Directional rows:** They pass only when the gap is above zero and its Holm-adjusted p is below 0.05.
- **Two-sided rows:** A Holm-adjusted p below 0.05 means "differs", and the report names the higher arm. Otherwise the outcome is "no difference shown".
- **Extractor check:** As in 2.3, with the extractor error rate and failed quote count per arm as descriptive rows.

## The tested families

Two families, on Sonnet, on `lenient_strict`. No other row has a p-value.

| Family | Id | Gap | Direction | Questions |
|---|---|---|---|---|
| A, Holm of 6 | A1 | D minus W | Above zero | 90 |
| A | A2 | N minus W | Above zero | 90 |
| A | A3 | K minus W | Above zero | 90 |
| A | A4 | D minus N | Two-sided | 90 |
| A | A5 | D minus K | Two-sided | 90 |
| A | A6 | N minus K | Two-sided | 90 |
| G, Holm of 2 | G1 | G minus W | Above zero | G's 30 |
| G | G2 | G minus D | Two-sided | G's 30 |

- **G's rows:** G1 and G2 compare on G's 30 only, with W's and D's runs on those 30. The report keeps family G apart, with its n.
- **What A4 to A6 measure [seq R1 S1]:** D and N share the matcher, the knowledge and equal tool behavior. So A4 to A6 test how each tool renders its output, the four mapped terms, and where the work runs: `MEASURE()` against plain SQL, and functions against warehouse SQL. They do not test a difference in knowledge. The cross-layer tests in `tests/pharma_semantic_shared/cross_layer/` check equal behavior on each mirrored pair [seq R0 M7].
- **Asymmetries [seq R0 M1]:** Every asymmetry kept in `not_expressible.yaml` is disclosed beside A4 to A6.
- **Size:** These are planning figures, and they change no rule. Each gap a row can find is the factor times the spread over the square root of n, at 80% power, with the alpha of Holm's first step. Family A keeps 2.3's factor of 3.48, at 0.05/6, about 0.12 at spread 0.324 and n = 90. Family G uses 3.08 for both rows, at 0.05/2 two-sided, about 0.18 at 0.324 and 0.25 at the user's 0.45 with n = 30. The 2.80 for G1 in `b3-improved.md` line 87 is superseded. G's rows can show only a large gap, and the report says so beside each.
- **Labels:** Beside A1 to A3 and G1, the report gives the aiming label and the ceiling, 1 minus W's score, as 2.3 says. The redesign note goes beside every row.

## Descriptive rows

2.3's descriptive rows carry over unchanged, now with G where its 30 allow. These add to them:

- **Genie's dropped items:** The list of shared items that Genie's size limits dropped sits beside G1 and G2.
- **Run times:** Times are not comparable with B2, or with B3's serial calibration runs, because the batch runs up to 3 questions at once [seq condition 8]. The warehouse result cache is on, as in 2.3, and the report says so wherever it gives times.

## Run rules

- **Order, a change from 2.3:** 2.3's "Order" line read "Runs go one at a time. The question order is random from the manifest seed. Each question's arm runs go back to back in a random arm order from the same seed." Its first sentence is superseded [seq condition 10]. The question order and arm order rules still hold.
- **Workers:** The W, K, D and N batch, `eval/plans/b3.yaml`, runs at 3 workers. A worker takes one question and runs its arms back to back in the seeded order. G's plan, `eval/plans/b3-g.yaml`, runs at 1 worker, and the G lock keeps one G run in flight. `MAX_WORKERS` in `plan.py` bounds the count at 3, and `--workers` may only lower it.
- **Cap overshoot [seq condition 3]:** The cap is checked before each run starts. At 3 workers, up to 2 runs already in flight may finish after the cap is reached, so the batch can overshoot by at most 2 runs.
- **"In a row" [seq condition 4]:** The infra stop's "3 runs in a row" reads the records in finish order.
- **Load stop [seq condition 6]:** Above 1 worker, a SQL timeout or a rate-limit refusal is a load stop. The section stops and exits 3. A load-stop record counts toward no infra limit, neither adds to nor resets the in-a-row count, and does not count toward a run's exhaustion. The section runs again only with `--workers 1`, and that rerun needs the user's go.
- **Failed runs:** B2's rules in `docs/b2/design.md` section 10 apply, F1 and F3 included, with `infra_retries` of 2. The infra limit is a tenth of the planned runs, at least 2.
- **One route and one tag:** One model route and one tag cover the whole batch. Nothing outside `docs/` changes after the tag until the batch ends, and the tag never moves.
- **No early stop:** Results never change the plan, the questions or the layers.
- **Raw logs:** As in 2.3, archived in the git-ignored `runs-local/` area and never committed.
- **Block order:** W, K, D and N run first, then G's block. Each block and each resume needs the user's own go, under the user's cap.
- **Before G's block:** The lead runs `uv run python scripts/live/genie_hash.py`, which reads G's live space once and compares its hash with `d428dfd1`. It writes nothing and calls no model. A FAIL line means G's block does not start.
- **Batch close:** The lead runs `genie_hash.py` again. The lead also reads `layer_snapshot` from D's run records, an offline file read with no live call, and compares it with `571d233f`. A mismatch in either flags the runs since the last check that matched, and the report says so.

### The dry run

- **Kept:** The user kept the dry run under "dry run cap $5". seq's item 2, the smoke pass in its place, is not taken.
- **Shape:** `eval/plans/b3-dry.yaml` runs one dev question on all 5 arms, at 3 workers and a $5 cap. It measures cost per run for each arm, G's first rate included. The user sets the batch cap and G's cap after it.
- **Why 3 workers:** Only the pool path turns a rate limit into a load stop, and the batch uses that path. So the dry run runs it too, by seq's PR #29 review.
- **G in the dry run:** G goes through a one-thread pool there, while its batch block runs serial at 1. The only difference is that a Genie rate limit would read as a load stop. That is acceptable for an unscored run.

## The scorer

- **The pin, a change from 2.3:** `src/pharma_eval/scoring` last changed at `47d668b6205db0eae0cafc11e63622c97e9d8398`, 2026-12-06. 2.3's scorer row, `61b00c95`, was true when filled at `d55f7b87` and went stale later that day. That row and the `61b00c95` in the R6 checklist of `b3-improved.md` are superseded. 2.3 is not edited.
- **What changed:** `47d668b6` is the only scoring change since `61b00c95`. It replaces the one name `uc_describe` with the set `UC_DESCRIBE_TOOLS`, which holds `uc_describe_object` and `uc_describe`, and edits one error message. B3's D calls its P2 tool `uc_describe_object`. Without the change, a P2 call would count as a data call and as a read for two policy rules. B2's scores are unchanged, because the old name stays in the set.
- **The lenient rules:** `30e3684c` and `3579801b` are both ancestors of `47d668b6`.
- **At the tag [seq condition 1]:** `git log 47d668b6..<tag> -- src/pharma_eval/scoring` must print nothing. If it prints a commit, the tag waits.
- **Other scorer inputs [seq condition 2]:** The scorer also reads `UC_DESCRIBE_TOOLS` and `SAMPLE_TOOLS` from `src/pharma_semantic/shared/tool_contract.py`, the knowledge files, `semantic/databricks/governance/40_governance.sql` and `src/pharma_settings/resources.py`. Any change to them between `47d668b6` and the tag is disclosed here with its effect on scores. Today there is one: `2f3e0bed`, a docstring fix in `tool_contract.py`, with no effect on scores.

## Run manifest

Each slot is filled by its rule and written here and, where it applies, in the run manifest file.

| Slot | When | State |
|---|---|---|
| Pool hash, count and skill mix | Fixed | `e97d495f…5724165`, 90 questions, 30 per group, 0 drops, as in 2.3 |
| Score columns | Fixed | `lenient_strict` is confirmatory and `strict` is the sensitivity row |
| Scorer commit | Batch tag | `47d668b6`, by the scorer section above. The tag check is open |
| Fact prompt version hash | Fixed | `690f8ff8c2d4f2c35cd144a57e89adf397adf7aad4954b964aca8cf16256fa56`, by 2.3's rule |
| Extractor prompt | Fixed | `src/pharma_eval/scoring/extract.py`, sha256 `fb50d78aa0e6752bb577c5109ef9b57a3ca304910aaf70673ee4cc223061a472`, unchanged from 2.3 |
| Extractor model id | Fixed | `claude-sonnet-5-5`, read from the Sonnet harness file by `--config-dir eval/config/sonnet`, as in 2.3 |
| Sonnet harness file | Fixed | `eval/config/sonnet/harness.yaml`, sha256 `8b08976122835f74cf277cf71ec39d91072b66de97d4df38f4799d568f110cbb`, unchanged from 2.3, with the same settings |
| Model route | Fixed | The Databricks AI Gateway, as in 2.3 |
| As-of dates | Filled 2026-12-10 | `scripts/b3_as_of_check.py`, sha256 `99be90a767f0a050aad17da3a663df78f6fe6a72618b1c69c5466a4dc8ace1e2`, printed "as-of check pass: 2 files" and exited 0 on `next` at `a95a47ce`. Every pool question's as-of date equals the data manifest's date, so K's prompt holds one date |
| Arm pins, B3 | Filled at the R3 freeze, b3 `ba63b9bf` | System prompt sha256 and `arms.yaml` entry sha256, as canonical JSON, pinned in `B3_ARM_PINS`. W `2bd16ce315b7831784a05ef1b9115cfdf5fda5faad6b3adb9fe9921c8684ab61`, `13e0c9806492431478c648d0a468c2e581e800376ea6ad609786ac394291cf5c`. K `a4f3e06fdc76ed17e4358c137b02978c1b8a91253727bee7813aaace46fde879`, `649759f15a446eb55a64a5545a6c552d25d303001d09cc263d6e32d43b1e22bf`. D `e9cc53ecc91401bfc48dfe6f0510aefe35d8c59485beeea0fa8b093de2f241f9`, `31b1ac3573de65fb7288350b4a2af128d587d58ac5cb17d318ca2801ebe179de`. N `86c544e9b1238f6433396773d91b05c995de19ac7e937bc8b313d8dd08831c3a`, `aeb2c626671bda694883fe75a703611d4861c90ec22f1e804c3d06834835a96b`. G `c3b5a3610fdd65df017e262a7e4dbc28c9b311a37f1c2fbb93f1cf026ef7b335`, `4596b3746ac10d37dab98ab71a361670f10216aaaac68069e917c175391f4c6b` |
| Arm pins, B2 | Record | W is the same as B2. B2's D was `3d9e302e4d927badd0568d0320c960222bfe90ac8718a9914614337b743c37fb`, `3bf39611b45025ee8a818cc89a20227c5d597879016be2aa3d700d6317dc5437`. B2's N was `d72e1a71c02cbd5bf8f6461d2547c4b35db70b51f487db271ed9fad33744131f`, `cfc173b3bbbd9e78bec51e384e44ea31467f0f96204a7820ff66edf90fd125a7` |
| `arms.yaml` file | Filled 2026-12-10 | sha256 `c3ad8044450c189b069a34598ca6be00ad32c11fbd83acdfbea1745bd89a9062` on `next` at `a95a47ce` |
| D's layer | Filled at R3 and R4 | Three values, by seq's M1. `ARM_D_LAYER` `sha256:bd3d92bd5a4b7f34764532e5f9e8dd0721cb568f9c0aec3b42ee63a7c2cb7c09` is the committed fixture build. The deployed layer, compiled from data manifest `f9650b5a…98f1`, is `sha256:571d233f36ad98fd8a89cbb993573011a457e23682c694823023e11d1f37e978`. Group D from the leak check, from the same compile, is `56cffb016977bf53428124898d47484ba40f5605d62248fed7a3d93bf086525d`. Any later change to D must move both the snapshot and group D. The R4 deploy used the default catalogs and refuses the protected warehouse that `b3-improved.md` names |
| D's local snapshot | Rechecked 2026-12-10 | `data/semantic/databricks/snapshot.json` must read `571d233f`, so D's records carry the deployed layer. It did at seq's M8 rerun on `3d048c8a`, and again in the lead tree on 2026-12-10, where the R6 dry run's D record carried it. `steps.md` logs a last read before the first scored run |
| N's layer | Filled at R4 | `ARM_N_LAYER` `e58b96705bcf3925980688ed06fe96ff238577686a1303d35c5cc33b4b86ae1f`, after the PR #23 fix. N's export after the R4 reset is `a9f7f3e3de692a7353a122e4d1375bc7c3956b0a0f08f1ac5d75a895738ff380`. Group N is `f2e2a671971324f40ff9fe4403b4860ff3c5d728c5efaf1ac8b1fbca9c186062`, from seq's M8 rerun at READY, after the PR #23 change to `semantic/neo4j/tools.cypher`. It replaces `2bf5588a`, the value from before that change |
| 2.3's N export rule | Lapsed | 2.3 dropped N on any export hash other than B2's `7a1434a6`. That rule no longer applies after the B3 layer change. `a9f7f3e3` is now the fixed N export, by seq's R4 review M2 |
| K's text | Filled from the smoke manifest at `a95a47ce` | `knowledge_snapshot` `sha256:094cf1696ee8557c24d11c14059d469b0df16dc04bf1e236fa65722f63420f89`, `knowledge_chars` 79504. It equals the K snapshot the leak check read at R3. Group K is `a746713643c7a5c5a9428ec4c8023451739b6b363214cc2cb20378b15cd6d8ad`. The manifest step repeats at the tagged commit |
| G's space | Filled at R5 | Live space content sha256 `d428dfd1f9a19fa75d0b189f9289810b50308aae456db42fc17b598e13002d0c`, re-pinned from R4's `bf8299f8` by `seq-b3-r5-attempt2-genie-ruling.md`. Group G is `80d30944e8acd4dd989025d3b8a2e983d48a5da18f5b2535f76eba149d068f23`. The space ID stays out of git, and the batch manifest pins it |
| All checked files | Filled at seq's M8 rerun at READY | 48 files, `b38dea4617e80b4617db7fe76a4db5704e04e9526621728feb5eb92d610a2ca5`. It replaces `26308844`, the value from before the PR #23 change to `semantic/neo4j/tools.cypher`, which replaced R3's `97c8a93d` |
| G's subset | Filled 2026-12-09 | Seed 1542980334. Script `scripts/b2/g_subset_draw.py`, sha256 `95fd73d227203f6093111e86442de241413f66390b18497ad17e17a65ca6f6a8`. The 30 ids, 10 per skill group, are in `docs/b3/g-subset.txt`, sha256 `be512ce67f38c1e87084f64bfc431e7ff7445d83905921b49585319fd5d28531`. The seed was committed at `e411c4f3`, as `steps.md` records. seq reran the draw read only and its output was byte-equal, in `seq-b3-g-draw-recheck.md` in scratch, sha256 `4128f5e5` |
| Plan files | Filled 2026-12-10 | `eval/plans/b3.yaml` at 3 workers and the user's $78 cap, sha256 `80abe416777849e0c980578fdc963d20a86db4e93505cce170fb8776e0515dc5`. `eval/plans/b3-g.yaml` at 1 worker and the user's $5 cap, sha256 `f26368496acfdc12dd49e18696d0c3b19cc7169e98a874ffc6110762a5be3f88` |
| Warehouse result cache | Filled 2026-12-10 | On, as in 2.3. The SQL connector sets only `STATEMENT_TIMEOUT` in the session, so the warehouse keeps its default. The connector's `connect` method in `src/pharma_eval/agent/sql_backends.py` is byte-identical to `7171d031` on `next` at `66e2e5e1`, and the file has no commit since `a549eb2a`. The file changed before that, for the thread connections and the array cells. `steps.md` logs the recheck at the tag |
| `RUNTIME_LAYER` | Filled 2026-12-10 | `aba9a2b2e29e5d8b9be1cbe3c72e145abee296d32022394525ab3d842a8e723a` over the same 38 files, after the cap edits. It replaces PR #29's provisional `ab71dc64be8765fc5d9db511b327b4b0ef5cd7a6b6e1188391675d1c9f81befa` |
| Batch cap and G's cap | Filled 2026-12-10 | The user kept both after the dry run: $78 for the batch and $5 for G. Extraction counts against the same cap. At the dry run and R5 dev pass rates, with extraction, the batch comes to about $42 to $51 and G to about $2.10 to $3.30 |
| Dry run result | Filled 2026-12-10 | `b3-dry`, one dev question, one run per arm, on `66e2e5e1`, dry manifest sha256 `84a3c256929418882cbb6e6ebe90d55edf4165dfe90df25206c976cf2ef7ada3`. Cost per run: W $0.0850, K $0.1828, D $0.1455, N $0.1291, G $0.1025. Total $0.6449 of the $5 cap. Exit 0, no infra error, no tool error, every run ended on end_turn, and G called only `genie_ask`. D's record read `571d233f`. seq ruled it PASS in `seq-b3-r6-dry-run-review.md` in scratch, sha256 `cc79ae21` |
| Batch guard patch | Done 2026-12-10 | `b3-approval-r6-batch.patch`, sha256 `771caeb9d6ae7b10926e446179332e4c3d5c194c37fb195654f84b43fc8f3f08`, checked by seq. The user committed it as `1aacfcb6`, merged into `next` as `66e2e5e1`. `.claude/hooks/guard_rules.py` there has sha256 `cc411e0fcd507270ed7d408113c633bed427aae099580c66a83c96f505b7e4bf` |
| Batch tag | Batch tag | `b3-batch`, on seq's READY commit itself. The guard patch is already in `next`, so no commit lands between READY and the tag. This file cannot hold the id of a commit that contains it, so `steps.md` logs the tagged commit's id beside this file's hash. Open |
| Raw log archive hash | Batch end | Open |

## 2.3 rows superseded

Each 2.3 rule below is replaced by this file. Line numbers are those of `docs/b3/preregistration-2.md`.

- **Line 37, and lines 161 to 163 with row 177:** The snapshot check against B2, D's and N's snapshots equal to B2's, and the local compile giving `3e1b802b`. Replaced by the slots "D's layer" and "D's local snapshot".
- **Line 69, and lines 74 to 76:** One family of 6 rows. Replaced by families A and G.
- **Line 90:** The report wording that D and N are B2's layers, untuned. Replaced by "Report wording" under "Layers and arms". Its Genie model sentence moves to G.
- **Line 109, Order's first sentence:** "Runs go one at a time." Replaced by "Workers" under "Run rules".
- **Line 157, the N export rule:** A hash other than `7a1434a6` drops N. Replaced by the slot "2.3's N export rule".
- **Row 175:** K's text `06e8cea6`, 55035 chars. Replaced by the slot "K's text".
- **Row 181:** Workers 1 and the plan sha256 `2c48fcb0`. Replaced by "Workers" and the slot "Plan files". The seed and the cache rule carry over.
- **Row 185:** The scorer commit `61b00c95`. Replaced by "The scorer".

Any other 2.3 row that this file restates with a new value is superseded by it.
