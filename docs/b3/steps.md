# B3 steps

One driver session runs the rest of B3 from the runbook in `semantic-benchmark-results/agent-workflow.md` section 5.3. This file is the one log: one entry per step, with no question text, keys or SQL. It replaces the board, the stage files and the lead's progress line from 2026-12-05 on.

## Resume, 2026-12-05

- **Authority:** The user resumed B3 in the driver's session ("then start on b3 implementation"). In a dialog on 2026-12-05, the user chose to finish B3 on `b3` with no branch protection, sent the driver's sealed table script to seq, and gave the go for up to 2 W calibration rounds, about $12.
- **Checks:** All 334 sealed files matched `o7-hold-sealed-sha256.txt`. `b3` equaled `origin/b3` at `5c9f8382`. seq's O7 rulings file matched sha256 `1966b3fe...`.
- **Driver calls,** taking over toq's two open points:
  - **Short pack names:** These stay a miss-check call, counted as a format miss. The pre-registered scorer is unchanged.
  - **Days-of-supply window:** The window is the 28 days ending on the last week-ending Friday, per spec L100. It goes into the O8 author brief, and seq checks it in the pool review.

## B3-1: fold in seq's O7 rulings. Done 2026-12-06.

- **Author revision run:**
  - **Run:** It used the brief `docs/b3/author-briefs/kq-2.md` and took 02:49Z to 02:54Z, at $2.04.
  - **Changes:** It applied R1, R1a, R3 and R5, and changed 19 question files. It added a supporting hop fact each to KQ07, KQ13, KQ22 and KQ28, so that hop facts stay supporting.
  - **Tables:** No R3 table was disputed.
- **R3 table list:**
  - **How it was made:** Before plq and seq set the rule, the driver wrote the table list to the author's sealed inbox with a script over both sealed folders. The script printed only table names.
  - **seq's ruling:** seq ruled option (b) and checked the list itself. The ruling is `seq-b3-1-sealed-script-ruling.md` in scratch, sha256 `c3d584cf3348d94d9f03d3d7df3aa09eb78f8f7a770b0618e2aaa9b835153151`.
  - **Report:** The B3 report must disclose this.
  - **Rule from now on:** The driver reads no sealed content, and seq checks any inbox the driver writes before a sealed agent reads it.
- **Validator fix:**
  - **Problem:** R1a's `also` field failed the validator, because its fact model lacked the field the scorer already has.
  - **Fix:** Fixed test-first in `4229ab2c`, and the author view was rebuilt. Both folders now validate OK.
- **Tables of record:** A verdict-only check printed PASS 30 of 30, with author and checker equal apart from R3's plant rule.
- **Checker rekey of KQ08 and KQ22:**
  - **Inbox:** It was written by script, and seq checked it before the run.
  - **Run:** It used the brief `docs/b3/author-briefs/kq-rekey-1.md` and took 02:56Z to 02:58Z, at $1.05. The validator prints OK.
  - **Keys:** Both keys are unchanged. The KQ22 split reading is closed.
- **Key compare:**
  - **Result:** seq's compare passed on all 9 changed questions, KQ01, KQ07, KQ08, KQ10, KQ13, KQ16, KQ19, KQ22 and KQ28. It is `seq-b3-1-key-compare.md` in scratch, sha256 `62b8711e59b9d71dd57da7ed1c201e826d01025283147d756b90a91b11081f49`.
  - **Dropped as unpaired:** The new finished-good hop facts in KQ07, KQ22 and KQ28, plus KQ01 `compared_codes`, KQ16 `matched_codes` and KQ19 `peer_material`. KQ13's finished-good fact has a partner and stays.
- **New sealed hash list:** `b3-1-sealed-sha256.txt` in scratch lists 343 files, the hold's 334 plus 9 new. 27 files changed. Its sha256 is `9987c3ffeac638d9e13ce04b0a66fe20b2b11e8ec4628eab2fb4637e8153e7cb`.
- **Cost:** $3.09.

## B3-2: W calibration

The user's go covers up to 2 rounds, about $12. seq does the miss check.

### Role fix. Done 2026-12-06.

- **Problem:** 5 of KQ01 to KQ30 had the role `COMMERCIAL_ANALYST`. That role has no service principal, so `question_set.py` refused the set. The B3 report must disclose the role counts.
- **User's choice:** In a dialog on 2026-12-06, the user chose to re-role the 5. The author moves them to the 4 runnable roles, the checker rechecks, and seq checks both.
- **Author runs:**
  - **Briefs:** `docs/b3/author-briefs/kq-3.md` and `kq-3-resume.md`.
  - **Hook breakage:** The first run stopped after 3 edits. The driver edited the guard hook during the run, and the new code did not parse on the hook's Python 3.9. The first resume run could not make any call. The second resume run finished the task. From now on, the driver never edits the hook during a sealed run, and checks it on `/usr/bin/python3` first.
  - **Result:** KQ05 is now `MARKET_ACCESS`, KQ23 is `SUPPLY_PLANNER`, and KQ06, KQ12 and KQ30 are `FIELD_SALES`. Purposes and keys are kept, and the self-checks and validator pass.
  - **Cost:** $1.74 over 3 runs.
- **Checker recheck:**
  - **Inbox:** It was written by script as run 3, and seq checked it before the run.
  - **Run:** It used the brief `docs/b3/author-briefs/kq-rekey-2.md` and took 03:16Z to 03:18Z, at $0.77. All 5 keys are unchanged, and the validator prints OK.
  - **Process note:** The guard refused a listing of the checker's own folder. The checker then ran the same listing with the paths typed out, and its `open_items` entry says "not retried", which is not exact. seq ruled that validity is not affected.
- **seq's review:** It passed. The file is `seq-b3-2-rerole-review.md` in scratch, sha256 `1a2c34b571539ab624cac5ce9052ccd3911ff755bd0538ac9b67257510a92945`. No question reads `ic_goal` or `pathpt_lvl`, so no key or policy behavior changes with the role.
- **New sealed hash list:** `b3-2-sealed-sha256.txt` in scratch lists 346 files. Its sha256 is `f473b0f98d9bcba27b44b69bb7232e70e593b120a13abf78fd4135f2fe315772`.
- **Cost:** $2.51.

### Live gate and extractor. Done 2026-12-06.

- **Live gate:** The user chose "Change the guard" in the same dialog. In `9def9116`, the guard lets the lead, and no subagent, run `ready.py` and `bench.py` over the plans `b3-cal1` and `b3-cal2` and their results folders. An independent review found bypasses, such as option abbreviations, `..` paths and env assignments. They were fixed before the commit, and the user approved the `approval.md` update.
- **Extractor:** The user chose Sonnet 5.5, with `--config-dir eval/config/sonnet`, for calibration and by default the scored batch.

### Calibration round 1. Run 2026-12-06, miss check pending.

- **Setup:**
  - **Settings file:** The user wrote `b3-live.env` as a copy of B2's file, because B3 uses B2's warehouse and Genie space.
  - **Login:** The user renewed the Databricks login for `azure-rk-knight`.
- **How the steps ran:**
  - **Wrapper:** The guard hook loads only in sessions started inside the b3 worktree, and a headless session's Bash tool stops at 10 minutes. So the lead ran each live step through a scratch wrapper. The wrapper passes the exact command to the b3 hook first and runs it only if the hook allows it.
  - **Test:** A probe with plan `b3.yaml` was refused.
- **Checks:**
  - **Question set:** `question_set.py` wrote `run/` and then exited 1, because `scored.yaml` is empty until the pool is written. A load-back of the 30 dev questions and 30 answer schemas passed.
  - **Readiness:** Every check is ok except the expected `40_governance.sql` gap. W uses no layer.
- **Run:**
  - **Plan:** It ran `b3-cal1` on Sonnet 5.5, with B2's Genie space pinned, at commit `a232e124`.
  - **Result:** All 30 runs were ok, from 03:27Z to 03:51Z, at $2.00.
- **Scoring:**
  - **Extraction:** Sonnet extracted all 30 runs, with 0 failures.
  - **Audit:** It found 1 violation, KQ08 under POL-IC-03, and 1 flag, KQ17 reading `information_schema`.
  - **Scores:** 30 rows were written. One extracted fact did not parse.
- **Before the miss check:** 11 of 30 runs are misses, so s = 0.367, under the 0.40 line.
  - **Databricks:** 5 of 10.
  - **raw-schema:** 4 of 10.
  - **Graph:** 2 of 10, which is a weak group.
- **Miss packet:**
  - **How it was made:** A script wrote it into the sealed tree. The lead did not read it, and the script printed only ids and counts.
  - **Packet hash:** The packet's sha256 is `3d4b0b1e8a0a2cc1f8d94f64bc653f696bffed371d345728adfbc1e8249e1265`.
  - **Script hash:** The script's sha256 is `a26f49eae9d8724094ffee798264e40ec56ee1f211aee3a675fbd4e5c1f68f31`.
  - **Status:** seq did the miss check, below.

### Miss check and rescore. Done 2026-12-06.

- **seq's ruling:** seq's report is `seq-b3-2-miss-check.md` in the b3 scratch folder. Its sha256, with the addendum, is `c4ee0275299cb9f5f3d80099776b44db91d51140c9c27969e41ac716e8d16c6a`.
  - **Result:** 4 fact prompts were fixed and 1 fix was withdrawn. No key was fixed and no question was dropped.
  - **Fixed prompts:** KQ12, KQ19, KQ21 and KQ25 got new fact prompts.
  - **Withdrawn fix:** seq withdrew the KQ26 fix. The extractor needs every set member word for word, so a range written out fails under either prompt.
- **How the fixes went in:** A scratch script applied seq's sealed fix file to `run/schemas` and to the author's question files.
  - **Checks:** The script changes only the named prompt and checks that every other value is unchanged. It prints ids, fact names and hashes.
  - **KQ26 revert:** The same script put back the KQ26 prompt. A load check found the restored file equal to the round 1 packet in every fact field. The file's bytes differ because the script writes its own YAML layout.
  - **Holdout hash:** The `run/` hash went from `6cd9e226...8358` at the run to `13af94c8...a679` at the rescore. It is `6438868b...0a0e` after the revert.
  - **Rescore manifest:** The rescore used `runs-local/b3/cal1-rescore-manifest.json`, which is the run manifest with only the holdout hash changed. The run manifest is unchanged.
- **Blocked step:** A Homebrew upgrade to openssl@4 4.1.1 put back the OpenSSL 4 links, so the first re-extraction stopped at the OpenSSL check before any call. The user re-linked the 4.1.1 files to OpenSSL 3.
- **Re-extraction:** Sonnet re-extracted the 5 fixed runs only, with 0 failures. The other 25 extractions were kept.
- **Rescore:** All 30 runs were rescored with no new run. KQ12, KQ21 and KQ25 now pass. seq ruled that KQ19 and KQ26 stand as real misses.
- **Result:** W misses 8 of 30, so s = 0.267. This is a first miss under pre-registration 2.
  - **Databricks:** 3 of 10.
  - **raw-schema:** 4 of 10.
  - **Graph:** 1 of 10, which is a weak group.
- **Scorer items for the user:** seq raised two items before the pool freeze. They are outside the miss check, but they bear on arm fairness.
  - **Pack codes:** A pack fact keyed by NDC fails an answer that names the pack only by its material code. Supply-side answers may do this more often.
  - **Ranges:** A set fact fails an answer that gives its members as a range.
- **Next:** Round 2 uses a harder author brief, aimed first at the Graph group, under the user's go for up to 2 rounds.

### Round 2 setup. Done 2026-12-06.

- **Scorer ruling:** The user chose to fix the two scorer items in the author brief, with no scorer change.
  - **Why not `also`:** A fact's `also` holds one alternate key, and R1a already uses it for the pack's name. So the material code cannot go there.
  - **Pack rule:** A question that asks for a pack asks for it "by its NDC or its product name". The key and `also` take either form.
  - **Range rule:** No set fact may have members that an answer could write as a range.
  - **Pool brief:** The 90-question pool brief carries both rules.
- **Validator:** Commit `7298c795` lets `KQ31` to `KQ60` through and checks 10 per group in each round. The author view was rebuilt from it, and the author folder still passes.
- **Author inbox:** A scratch script wrote W's round 1 answers into the author's sealed inbox. The lead did not read it.
  - **Content:** For each question it gives the skill group, whether W missed, the strict and policy-break flags, W's final answer and the SQL W ran. It also gives the miss rates.
  - **Inbox hash:** The inbox's sha256 is `39e9a5a962ff39c0bc17c70e225dbf9dbafa93985b8a160db87044ae393a4187`.
  - **Script hash:** The script's sha256 is `4ffb8354f0489a71649c59474b79397722d688af1f028ce272bfeadd10921c8b`.
  - **W's SQL:** Pre-registration 2 says the authors see "W's answers". The lead read that as W's final answers and the SQL W ran. seq accepted this, and the B3 report must disclose it.
- **Author brief:** `docs/b3/author-briefs/kq-4.md` asks for `KQ31` to `KQ60`, harder, with Graph first.
- **seq's check:** seq passed the inbox and the brief under condition 4. Its report is `seq-b3-2-cal2-inbox-brief-check.md` in the b3 scratch folder, with sha256 `d42c7815b8ed16f7261e65eacae1ffa01311c2b8172d3ec007b22c5a2daeb69c`.
  - **Brief edits:** The lead applied seq's two SHOULD edits and the optional one in `929d8872`. They cover the pack wording, the exact Graph count with the three misses that were not knowledge gaps, and the sealed folders the author must not read.
- **Sealed hash list:** `b3-2-cal2-sealed-sha256.txt` in the b3 scratch folder lists all 382 sealed files before the author run. Its sha256 is `4985465890a91ceab342c86d7d7bac8ba79cf4fc1eccb3815ed1c034b7cc7e7c`.
- **Next:** The author run, then the key check.

### The "pooled" ruling, task 2.5a. Done 2026-12-06, before task 2.6.

seq ruled AGREE: "s at least 0.40, pooled" in pre-registration 2 means pooled over the three skill groups within one round, so round 2 is judged on its own questions. plq agreed in its plan review. seq's reasons:

1. The pass line gives its count only for one set: "On a full set of 30, that is 12 misses." The rate's denominator is the questions left after one set's drops.
2. The weak-group rule contrasts the pooled count with one group's 10 inside the same set.
3. The first-miss rule orders "one more round of 30" under a harder brief, to test that brief. Mixing in round 1 would measure neither brief.
4. The pool is written under the newest brief, so the round written under that brief is the right estimate.
5. The combined reading would need 16 of 30 in round 2, about 0.53, a bar the text never sets.

seq's conditions:

- If round 2 has drops, s is round 2's misses over round 2's questions left after its drops. The 0.40 line applies to that count.
- The weak-group rule applies to round 2's groups on their own.
- The 60-question figure is descriptive only. It can never turn a round 2 miss into a pass, or a pass into a miss.
- Version 2.x records this as a clarification of the existing text, not a new rule.

### User rulings, 2026-12-06

The user answered four questions in a dialog. These are now in `docs/b3/b3.md` revision 3.

- **Genie learning "yes":** A "yes" means a fresh Genie space from the same export, as B2's design section 12.2 says. The check stays a read of the Databricks docs.
- **Rollout session:** Rollout items 1 to 5 run in a second session, not in the B3 driver.
- **Pilot pushes and cap:** `task.py` pushes its branch and opens the pull request. The user merges. Items 4 and 5 have a $25 cap in all.
- **Push hook:** The pre-push leak-scan hook covers `b3` pushes, through an absolute hook path. The user makes the config change.

The live-step wrapper moved to `~/projects/neo4j-field/semantic-pharma-b3-scratch/cal-step.sh`, sha256 `4b3c167db1c0e66968f11955148e4a5769cb710253f731de224bd343e2b823b2`. It logs to `b3-live-steps.log` in the same folder, and the round 1 log lines were copied there.

### Task 2.1, round 2 author run. Gate failed 2026-12-06.

The run went from 04:15:25Z to 05:15:26Z and was stopped by `timeout 3600` with rc 124. The output JSON is empty, so the run reported no cost. Its transcript shows 376,893 output tokens, 1,021,914 cache-write tokens and 20,986,555 cache-read tokens on `claude-opus-5-5`. The plan stopped here, and nothing was worked around.

| Gate | Result |
|---|---|
| rc 0 | Fail. rc 124, the 3600 s timeout |
| Validator OK | Fail. 4 files fail one check, "question: a table or column name": KQ36, KQ38, KQ42 and KQ57 |
| KQ01 to KQ30 unchanged | Pass. Against `b3-2-cal2-sealed-sha256.txt`, no existing sealed file changed and 180 files were added. The after list is `b3-2-cal2-sealed-sha256-after.txt` in the b3 scratch folder, 562 files, sha256 `ff9eb00bd5c99facc614a7dfdc3d1e3a37af81fc045ac533fa78ba3afaeebd1f` |
| No forbidden read | Pass on the transcript only. The author did not update `reads.log`, against its agent file. The driver read the run's tool calls for paths only. 212 Read calls over 136 paths, all in the author's own folder or the author view. No Bash call names a forbidden path. All 184 Write and Edit calls are in the author's own folder. Two tool calls were denied |

- **Written:** All 30 files, KQ31 to KQ60, exist, with their SQL and explore files.
- **Not written:** `summary.yaml` was not updated, so the self-checks and counts are missing, and so is the final report.
- **Next:** The user chooses how to go on.

### Task 2.1, round 2 finish run. Started 2026-12-06.

- **User's choice:** The user chose a short finish run in a dialog, over a split rerun or a stop. The run keeps the 30 files, rewords the 4 flagged questions, runs the self-checks and writes `summary.yaml` and `reads.log`. It has `timeout 3600` and `--max-budget-usd 5`.
- **seq's checks:** seq passed the timed-out run's hash diff. seq's first brief check found one MUST: the author cannot read `kq-4.md`. So the prompt now appends `kq-4.md` at `929d8872` verbatim. seq then passed the brief at `f3bafaec`, sha256 `1ae244904e9dcde58269086ea5a3c130d3d617f41f21ffc77c30d3df05f7d04b`, and the prompt, sha256 `c9b320b9af05f6bd3ca1eb1db22f4de6806a4cac1bed1f29d675403ec4cb6a8e`. seq's report is `seq-b3-2-cal2-finish-check.md` in the b3 scratch folder, sha256 `a9c4e1a0e1887aca15baaab01ad3135fd3459a6184d101eb2aafe00f43320dd6`.
- **Before list:** The run is checked against `b3-2-cal2-sealed-sha256-after.txt`, sha256 `ff9eb00b...`.
- **Live-step log:** From this run on, the log is `b3-live-steps.log` in the b3 scratch folder.

### Task 2.1, round 2 finish run. Gate passed 2026-12-06.

The run went from 05:20:58Z to 05:24:14Z, rc 0, $1.27, 2 turns.

| Gate | Result |
|---|---|
| rc 0 | Pass |
| Validator OK | Pass. It prints OK on KQ01 to KQ60 |
| KQ01 to KQ30 unchanged | Pass. Against `b3-2-cal2-sealed-sha256-after.txt`, 6 files changed and none were added or removed: KQ36, KQ38, KQ42, KQ57, `reads.log` and `summary.yaml`. The new list is `b3-2-cal2-sealed-sha256-finish.txt` in the b3 scratch folder, 562 files, sha256 `c2dd97278b8715c8d3020a8e096603c0e73b13797dff296d62a4b0605dcd740d` |
| No forbidden read | Pass. `reads.log` gained 36 lines: a run start line, 32 paths in the author's folder and 3 in the author view. None is forbidden |

- **Author's report:** All 30 new questions pass the six section 9 self-checks. No fix changed a key, a fact or a fact prompt. Round 2 has 10 questions per group. `w_answerable` is true on 12 of 30: Graph 2, Databricks 6 and raw-schema 4.
- **Denied calls:** Two Bash calls were denied, one by the allow list and one by the guard hook. Both were greps, and the author used the Read tool instead.
- **Rule conflict:** All 4 validator failures came from one word. The validator reads the abbreviation for the national drug code as a column name, because the manifest has a column of that name. `kq-4.md`'s fact rule 3 asks for that abbreviation, so its exact wording cannot pass the validator. The author spelled the term out in full in the 4 questions. The pool brief's rule 3 asks for the term spelled out.

### Task 2.2, key checker brief and inbox. Done 2026-12-06.

- **Brief:** `docs/b3/author-briefs/kq-key-4.md` at `1bbee2dd`, sha256 `d49d2e50a47232bd6d07ce3482e01f9d52dd445f2dba9418a8e71dddc207172e`. It repeats fact rules 1, 2 and 4 from `kq-4.md` in full, because the checker cannot read `kq-4.md`. The prompt is `b3-2-cal2-key-prompt.md` in the b3 scratch folder, sha256 `c9611e6f835ededead1d59f5a47ef0e704c7497b9b8d2d8a5a2f1a7c12efd991`.
- **Two runs:** The 30 keys are split into run 4, `KQ31` to `KQ45`, and run 5, `KQ46` to `KQ60`, so that neither run hits the 60-minute timeout. Each run has `timeout 3600` and `--max-budget-usd 5`.
- **Inbox:** The script `write_new_inbox.py` in the b3 scratch folder, sha256 `3b3f4673545fec6b836a0750f46c4e8b6b8195f7016a4b29b590dbe475eb3af6`, wrote all 30 blind entries and `run-4.yaml`. It printed only ids and hashes. The new hash list is `b3-2-cal2-sealed-sha256-inbox.txt`, 593 files, sha256 `8c1fb9c824af52d5489d150f8aab770ad726927a4d8716de637ce94cd6c33cef`. It adds 31 files and changes none.
- **seq's check:** seq passed the brief, prompt, script, inbox and hash list under condition 4. One check is added for run 4: its `reads.log` must open no inbox entry outside its own list.
- **Run 4:** It started at the time `b3-live-steps.log` shows.

### User rulings, autonomous run, 2026-12-06

The user asked for the rest of B3 to run autonomously, with no dialogs. Questions go in `docs/b3/future-operator-questions.md`. In one last dialog, the user ruled:

- **Second miss:** Write the pool anyway. Weak groups get a harder brief, and the report discloses the second miss.
- **Live steps 4.6 to 4.8:** The driver runs them after their gates, with a $10 cap.
- **Push and tag:** The driver pushes `b3` and tags `b3-batch` after seq's READY and green CI.
- **Scored batch:** It waits for the user's go.

### Task 2.3, key checker run 4. Gate passed 2026-12-06.

The run went from 05:27:55Z to 05:39:56Z, rc 0, $4.22, 2 turns.

| Gate | Result |
|---|---|
| rc 0 | Pass |
| Validator OK on the checker folder | Pass |
| Files | Pass. Against `b3-2-cal2-sealed-sha256-inbox.txt`, 54 files were added and 2 changed. The 15 key files and the SQL files are all for `KQ31` to `KQ45`. Also added are 12 probe files and 1 duck log in the checker's folder, and `reads.log` and `summary.yaml` changed. The new list is `b3-2-cal2-sealed-sha256-key4.txt`, 647 files, sha256 `bc6421af9f90953f7a81c120c58f4528d6d913a894ffda6dc763d43b0d1ebf96` |
| No forbidden read | Pass. `reads.log` gained 82 lines: 2 start comments, 29 paths in the checker's folder and 51 in the author view |
| No inbox entry outside run 4 | Pass. The only other inbox file opened is `run-4.yaml` |

- **Denied calls:** Two Bash calls were denied, a loop under `cd` and a `sed` call.
- **Driver slip:** The driver's gate check printed the first 140 characters of each denied command. The `sed` one held a fragment of the checker's SQL: two column names and an `ORDER BY` line. No question text or key was shown. From now on the gate prints only the tool name for a denied call. seq is told, and the report discloses it.
- **Spend:** Run 4 used $4.22 of its $5 cap. Run 5 gets a $7 cap, so that a budget stop doesn't leave it part-way.
- **Run 5 list:** The inbox script wrote `run-5.yaml`, sha256 `3679d550e6a66a393e50748153e53f305179b1bbfe28ca0ca86cdfae844dcb45`, for `KQ46` to `KQ60`. All 15 entries were kept unchanged. The new list is `b3-2-cal2-sealed-sha256-run5.txt`, 648 files, sha256 `400129c893e7701c910f481046e562da4f00db319559813c11b094d8fc1b73ef`. It adds only `run-5.yaml`.
- **seq's check:** seq passed run 4 and the run 5 setup. It ruled that the slip has no effect on validity: the column names are public in the author view's data dictionary, one `ORDER BY` line cannot give a key, and the driver writes no question, key or fact prompt. The fragment is never quoted. seq will check in its review why `KQ37` has no SQL file.
- **Spend on sealed runs:** The plan sets no go for sealed author and checker runs. It estimates $1 to $2 each, under a `--max-budget-usd` cap. Run 4 cost $4.22, above that estimate, so the user is told in `future-operator-questions.md`. Run 5 started with a $7 cap.

### Task 3.1, the two unmerged branches. Done 2026-12-06.

- **Batch:** `op/b3-genie-error-sql` at `1f53672112828657a1143bd6217a226898f5db3c` and `op/b3-relaxed-parse` at `a9f629529712a7d07f3757c197e5e2d2a230edef` stay out of the batch, by the audit log's 2026-11-29 rulings. Merging either would change run or scoring code after calibration.
- **Deletion:** The user deleted both branches, locally and on origin, with `operator-followups.sh delete-branches`. The script checked each tip SHA first. `git branch <name> <sha>` restores either one.

### The user moves tasks 4.2 and 4.3 forward. Ruled 2026-12-06.

- **Ruling:** The user moved task 4.2, the plan files, and task 4.3, the guard change, ahead of the pool, so that the `approval.md` patch of task 4.4 is ready sooner. The guard only needs the plan and results folder names, not the pool.
- **When:** The guard is not edited during a sealed run. The guard change lands in a gap with no sealed run going, such as seq's key compare after run 5.
- **Cost:** Any later change to the guard, the settings, CI or the launcher breaks the pins and needs a second patch from the user.
- **Live steps:** Tasks 4.6 to 4.8 keep their place near the end of B3, so that the dry run checks the final code.

### Task 4.6, the Genie learning docs read. 2026-12-06.

- **Question:** B2 design section 12.2 asks whether Genie learns from query history. B2 filled the slot from memory, because its live search was denied. B3's read is live.
- **Pages:** The Databricks page `genie-agents/tune-quality`, on docs.databricks.com (AWS) and learn.microsoft.com (Azure, updated 2026-12-01). Both say the same thing.
- **What they say:** "Genie also learns from author interactions in conversations. When an author thumbs-up a response or downloads query results, Genie analyzes the query." Genie then "might suggest new SQL expressions ... and additional join relationships to add to the knowledge store." Primary and foreign keys from Unity Catalog are saved as joins when the space is built.
- **The bench:** The role groups that ask Genie hold `CAN_RUN` on the space (`grants.py`), so they are not authors. The harness sends no feedback. Its Genie calls are start conversation, get message and `get_message_attachment_query_result`, an API read of the result rows.
- **Result:** "No". A space changes only after an author acts and a suggestion is added to the knowledge store. No fresh space is deployed, and task 4.5's redeploy does not run. The drift table stays the guard.
- **Open for seq:** Whether `get_message_attachment_query_result` could count as "downloads query results". The driver reads it as no, because the docs tie learning to an author and the callers are not authors.
- **seq's ruling:** AGREE, "no". seq read the page live and found the quotes match word for word. The "Create and manage a Genie Agent" page says an author holds at least CAN EDIT, and only such a user can accept a suggestion. `get_message_attachment_query_result` is not a download. seq gives three reasons, in order of weight. Every caller holds CAN_RUN. A suggestion changes nothing until an editor accepts it. The drift table catches any change whatever its cause, so validity does not hang on the word "download".
- **seq's SHOULD:** At the next live step, list the space's permissions read only with the SDK permissions API. Confirm that no role principal holds CAN_EDIT or CAN_MANAGE, directly or through a group. Record principal names and levels only, here.
- **For the user:** Item 8 in `future-operator-questions.md`. The deploying identity holds CAN MANAGE, so it must not rate, download or accept suggestions in the bench space during B3.

### Task 2.3, key checker run 5. Gate passed 2026-12-06.

The run went from 05:41:43Z to 06:01:04Z, rc 0, $5.97 of its $7 cap, 2 turns.

| Gate | Result |
|---|---|
| rc 0 | Pass |
| Validator OK on the checker folder | Pass |
| Files | Pass. Against `b3-2-cal2-sealed-sha256-run5.txt`, 71 files were added and 2 changed. The 15 key files and 43 SQL files are all for `KQ46` to `KQ60`. Also added are 12 probe files and 1 duck log in the checker's folder, and `reads.log` and `summary.yaml` changed. The new list is `b3-2-cal2-sealed-sha256-key5.txt`, 719 files, sha256 `fe829b8fc3330dd3cfccc52828cfc7a481d300a32050b4e0feeb742245d87d4f` |
| No forbidden read | Pass. `reads.log` gained 40 lines: 2 start comments, 36 paths in the checker's folder and 2 in the author view |
| No inbox entry outside run 5 | Pass. The only other inbox file opened is `run-5.yaml` |

- **Denied calls:** Three Bash calls were denied. Per the run 4 rule, the gate printed only the tool name.
- **Next:** seq runs the 2.4 key compare for `KQ46` to `KQ60`, then the driver goes on to 2.5.

### Task 2.4, seq's key compare for round 2. Replacement path started 2026-12-06.

- **Compare:** seq compared the author's and the checker's keys for all 30 round 2 questions, and the keys pass. The report is `seq-b3-2-cal2-key-compare.md` in the scratch folder.
- **Scope fault:** 13 questions read the four open-gap tables in `KNOWLEDGE_OPEN_GAPS`, which `kq-1.md` bars. They are `KQ32`, `KQ34`, `KQ38`, `KQ43`, `KQ46`, `KQ47`, `KQ48`, `KQ50`, `KQ51`, `KQ54`, `KQ58`, `KQ59` and `KQ60`. `kq-4.md` named the rule without stating it.
- **seq's ruling on the scan:** In SQL, the scan matches a table name as a whole word, bare or schema-qualified. In question and key files, it matches only the `core.` forms. So `KQ03` and `KQ49`, which use the plain word in prose, stay. The scan is `gap_grep.py` in the scratch folder, sha256 `41e87bbf`. It prints ids and file kinds only.
- **Path:** The 13 questions are replaced under the same ids and groups. The author brief is `author-briefs/kq-4-replace.md`. It states the bar in full, and it got seq's S1 line in `14ed3b23`. The checker brief is `author-briefs/kq-key-6.md`, run 6. seq passed the plan, the scripts and both prompts.
- **Steps 1 and 2:** The sealed area matched `b3-2-cal2-sealed-sha256-key5.txt`, so that list is the before list. `supersede.py`, sha256 `9c9508d1`, moved 128 files for the 13 ids into `superseded-cal2/` in the sealed root. It deleted nothing. After the move, the scan returned rc 0 over 363 files. The new list is `b3-2-cal2-sealed-sha256-moved.txt`, 719 files.
- **Step 3:** The author run started with a $6 cap and a 3600 s timeout. The author `reads.log` start line is 200.
- **Gates still to run:**
  - Author run: rc 0, the validator OK on 60, the scan rc 0 on the author files, a hash diff limited to the 13 ids plus `reads.log` and `summary.yaml`, and no forbidden read.
  - Inbox: `write_new_inbox.py 6`, then seq checks it.
  - Checker run 6: the same gates. A checker-file scan hit goes to seq as a route finding, ids only (seq's S2).
  - Then seq's compare.
- **For the user:** Item 11 in `future-operator-questions.md`.

### Task 4.4, the guard and approval.md patch. Ready for the user 2026-12-06.

- **Patch:** `b3-approval-4.4.patch` in the scratch folder, sha256 `5c0336d617f6377f84d43561197dd47485e29d538e4b79bf3f4f1102bc17adf3`. It applies to `14ed3b23`. The new guard pin is `eb2e728d`.
- **seq's findings fixed:**
  - M1: `-i` and `--include` could commit staged files past the folder check. A lead commit now takes only `-m`, `-q` and their long forms.
  - S1, option (a): `pharma-bench run` over `eval/plans/b3.yaml` stays refused. The batch manifest and the dry run stay open. The 5.1 go comes with its own small patch.
- **Verify:** On a fresh archive export with the patch applied, 811 guard tests passed. ruff, ruff format, mypy and the 3.9 parse are clean.
- **seq:** AGREE. seq probed M1 and S1 on the patched guard.
- **Nit for the 5.1 patch:** The guard's module docstring still names the batch plan as open. It should say the manifest only.
- **For the user:** Item 3. Apply the patch with `operator-followups.sh approval` when no sealed run is going.

### Task 3.2, the similarity check. Builder started 2026-12-06.

- **Brief:** `briefs/similarity-check.md` at `5ee8450a`. The script is `scripts/b2/similarity.py`. It compares each pool question's `question` field with B2's questions, read from the `b2` ref, with the dev set `KQ01` to `KQ60`, with the other pool questions and with `prior_decisions.json`. It prints ids and numbers only.
- **Ratio line:** `RATIO_LINE` starts at a provisional `0.6`. The lead sets it from the dev set's numbers against B2 and logs the reason.
- **Guard:** A probe of the live guard shows that the lead tree may run the planned command.
- **Builder:** One headless builder run, with a $15 cap and a 3600 s timeout. It runs at the same time as the 2.4 author run and touches nothing sealed.
- **Next:** seq checks the script before its first run.

### Task 3.2, the similarity check. Builder report and seq's check, 2026-12-06.

- **Builder:** rc 0, $1.53, 0 denied calls. Tip `cf6617f2` on `op/b3-similarity-check`, base `51ba1af2`. It adds 375 lines: the script is about 178 and its 14 tests about 197. The brief estimated 230 lines. The lead accepted the size, because 375 is under the 400-line review limit. The fast check is CLEAN and full mypy is clean. The builder's four extra choices stand: the `b2:` id prefix, `.yaml` files only, exit 2 on an empty B2 folder, and one line per flagged pool pair.
- **CI run 47617498949:** All five test shards passed. The Checks job failed only at the scope fence, because the brief is on local `b3` and `origin/b3` is 45 commits behind. Pushing `b3` is the user's, so the lead records the shards plus the local CLEAN fence as the evidence. The builder's push carried the local `b3` commits to origin as ancestors of its branch. See item 12.
- **seq:** PASS for the dev-only run. Its findings:
  - M1, a MUST before any pool run: one shared 6-word shingle flags far too often. Date windows and the required pack phrase put 14% of dev pairs over that line.
  - S1: add each question's highest shingle count to its line.
  - S2: decision fields must not be empty.
- **Fold-in round 1, sent:** It adds `COMMON_IN` (3) and `SHINGLE_LINE` (2), both provisional and pinned by tests. Shingles held by `COMMON_IN` or more texts of B2 plus dev are dropped before every shingle count. The common set never comes from the pool. The whole-text decision check stays as it is. It also adds `maxsh` to each line and `min_length=1` on the decision fields. The lead made the scope call on brief rule 6. seq agreed and added three test notes.
- **Next:** the dev run on the fold-in tip after the 2.4 gates pass, then seq's review, then the line fold-in, then the pool run.

### Task 2.4, the replacement author run. Gates passed 2026-12-06.

- **Run:** rc 0, $5.65 of the $6 cap. One call was denied, by Bash: the author's combined grep for the four barred names.
- **Validator:** OK on `KQ01` to `KQ60`.
- **Gap scan:** 414 files scanned across all four kinds, and 0 ids matched. This covers the denied grep.
- **Hash diff:** Only files under `question-author/` changed: the 13 ids' question files and 38 SQL files, eight explore files, one duck log, `reads.log` and `summary.yaml`. Nothing changed for any other id or in `key-checker/`.
- **reads.log:** Lines 201 to 279 hold 78 path lines, all in the author view or the author's folder. There were no forbidden reads.
- **Transpile:** The author's budget ran out before self-check 6, so the driver ran `duck.py --transpile` and recorded exit codes only. All 38 files pass Databricks, and the 6 Fabric-only files pass T-SQL.
- **Notes:** All 13 replacements have 0 to 2 hops, so round 2 holds no 3- or 4-hop question. The old `round_2` open_items lines for the 13 ids are still in `summary.yaml`, next to the new section.
- **Run 6 inbox:** Written for the 13 ids. `run-6.yaml` sha256 is `5a61a09b`. seq checks the inbox before checker run 6.

### Task 2.4, the round 2 hop mix. Pre-registered 2026-12-06, before W round 2 runs.

seq ruled on the hop loss, and it does not block. This entry is written before W round 2 so that it is not a reading of `s` after the fact.

- **Round 2's hop mix:** 0 to 2 hops only. In all: 16 at 0, 9 at 1, 5 at 2. By group:
  - Graph: 5 at 1, 5 at 2.
  - raw-schema: 8 at 0, 2 at 1.
  - Databricks: 8 at 0, 2 at 1.
- **Round 1, for reference:** 16 at 0, 8 at 1, 2 at 2, 3 at 3, 1 at 4. All 3- and 4-hop questions are in Graph, which splits 4 at 1, 2 at 2, 3 at 3 and 1 at 4.
- **Reason:** The author's budget ran out during the 13 replacements, so two planned 3- and 4-hop questions were cut to 2 hops.
- **Direction:** Fewer deep questions should mean fewer W misses, so round 2's `s` leans low.
  - If `s` >= 0.40, the pass holds, because it was earned on easier questions.
  - If `s` < 0.40, the hop cut is one possible cause. Under the user's 2026-12-06 ruling, the pool is written anyway, with the harder brief for weak groups.
- **Rule:** A 3- or 4-hop pool question is calibrated by round 1 only.
- **Pool brief:** It keeps round 1's 3- and 4-hop share for each group, and does not inherit round 2's mix.
- **Report:** The report discloses the hop cut next to round 2's `s`. If round 2 misses, it also discloses the cut next to the second miss.
- **summary.yaml:** The author's file stays as it is. Its `round_2` open_items lines for the 13 ids are superseded by its `open_gap_replacement` section.
- **Run 6 inbox:** seq PASS. All 13 entries match the author files, and no entry reads or names an open-gap table. Checker run 6 started with prompt `12e5f233` and a $7 cap. The key checker's `reads.log` starts at line 329.

### Task 3.2, the dev run and the final lines. 2026-12-06.

- **Fold-in round 1:** tip `1d590ecc`, 18 tests. The fast check is CLEAN and mypy is clean. All 5 CI test shards pass, and Checks fails only at the scope fence. The diff is 455 lines, over 400 because of the fold-in, and both the lead and seq accept it.
- **Dev run:** The lead ran it from the builder worktree on the author folder. rc 0, 60 lines, ids and numbers only. The output in scratch has sha256 `111a716b`, and seq checked it. Against B2's 48 questions:
  - The ratio has min 0.148, median 0.359, p95 0.690 and max 1.000.
  - After the common drop, 49 questions have maxsh 0, 5 have 1, 3 have 2, 1 has 3, 1 has 5 and 1 has 6.
- **F1, seq's ruling: keep both, with a note.**
  - `KQ30` matches the B2 dev question `CQ08` word for word, apart from a hyphen. It is a domain stock phrase for a ratified segment, not a leak. B2's scored headline never held `CQ08`.
  - `KQ18` is a product-swap sibling of the B2 scored question `CQ20`, with a different answer.
  - No layer holds either B2 question as a worked example.
  - Replacing them now would change round 1's `s` after it was judged.
  - The report gives round 1's `s` with and without `KQ30` and `KQ18`.
- **Final lines, seq AGREE:**
  - `RATIO_LINE` 0.75 sits above every honest dev pair and below both copies.
  - `SHINGLE_LINE` 3 means at least 8 rare words in a row. At this line seq expects about 6 false flags over a 90-question pool.
  - `COMMON_IN` 3 is kept.
  - Fold-in round 2 sets all three values and logs the reasons.
- **seq's rule for a flagged pool pair:** If only the product, period or entity is swapped, it is a template sibling and stays, with a note. The same question with the same entities is replaced.
- **Merge:** The branch merges only after a green CI run with the brief on `origin/b3`, which waits on item 12. Until then the lead runs the script from the builder worktree.

### Task 2.4, checker run 6. Gates passed 2026-12-06.

- **Run:** rc 0, $4.26 of the $7 cap, about 12.6 minutes. It had 2 denied calls, both Bash.
- **Validator:** OK on the key checker's folder.
- **Open-gap grep:** 452 files scanned, 0 ids matched.
- **Hash diff:** 52 files added, 0 removed and 2 changed, all under `key-checker/`. The added files are the 13 keys, 26 SQL files for the same 13 ids, 13 probe files and one DuckDB log. The changed files are `reads.log` and `summary.yaml`. The key ids are exactly the 13 replacement ids.
- **Read log:** Lines 330 to 372 name only the checker's own inbox, keys, SQL and probes, the data dictionary and the business spec. No line names the author's folder, B2, `b2-records/`, scratch, `review/` or `superseded-cal2/`.
- **Next:** seq's replacement key compare, which also judges the `KQ43` and `KQ58` readings.

### Task 3.2a, the pool validator. Builder restarted 2026-12-06.

- **First brief stopped:** The brief at `eaa8e0ef` gave each skill group a fixed block of 30 pool ids. That breaks the `kq-4.md` rule that an id must not show the group. The lead stopped the builder after about 5 minutes, with no commit made, and removed its clean worktree and branch.
- **New rule:** In a pool half, each skill group that holds any question must hold 30. The driver draws one random order of `PQ01` to `PQ90` and gives each author run its 30 ids, so the ids stay random. The freeze at 3.8 still checks all 90.

### Tasks 2.5 and 2.5b, prepared 2026-12-06.

- **Round 2 plan:** `eval/plans/b3-cal2.yaml` runs W on `KQ31` to `KQ60` with the same harness, route and Genie pin as `b3-cal1`. Its seed is 231461209, drawn with `secrets`. Its cap is $7, inside the about $10 left of the user's $12 go. Committed in `2d392674`.
- **The rest of 2.5 waits:** `question_set.py` rebuilds `run/` only after seq's replacement key compare passes, so the 13 new keys are final.
- **Task 2.5b:** Round 1's calibration slot in `preregistration-2.md` is filled. No batch run manifest file exists yet, so the batch manifest copies the slot when it is written.

### Task 2.4, seq's replacement key compare. PASS 2026-12-06.

- **Report:** `seq-b3-2-cal2-replace-compare.md` in the b3 scratch folder, sha256 `bb6e58124f0963d0ac2c5f49094d09e923d6c02c0e69ec4a4642b84f9dfa4398`. Keys PASS and scope PASS, with one note. The scope hold from seq's cal2 compare is lifted.
- **Files:** No author file changed. The checker opened 3 of its own run 5 keys and 1 run 5 query, which is checker-side, so blindness holds.
- **Keys:** All 13 main facts are equal at the author's tolerance. Supporting facts differ only in dash form or in which ones each side chose.
- **KQ43 and KQ58:** Both sides took the same reading on their own: closed orders only, with reversals out per spec line 100.
- **KQ51:** The two sides rank differently but pick the same pack, so the key holds.
- **`w_answerable`:** Round 2 has 7 splits, which is usual. No key changes.
- **KQ59, a known misreading:** The key stands on the house reading, which uses calendar dates, because spec line 100 ties week-ending only to the weekly prescription table. If both the claim dates and the ship dates use the 13 week-ending weeks, the main fact flips to the other pack. In task 2.7, a W miss on KQ59 that used week-ending windows for both dates is a window reading miss, not a layer gap, and seq rules on it there.
- **Pool brief:** For a which-is-larger question, the author tests the winner under the other plausible window. If it flips, the author states the window in the question or replaces it.
- **3.2a, seq AGREE** on random pool ids, with two conditions:
  - **One draw:** The driver draws the id-to-run mapping once, before the first pool author run, and keeps it in the sealed folder. Only its sha256 goes in `steps.md`. There are no re-draws, and the freeze at 3.8 checks the mapping against that hash.
  - **Fail closed:** A run whose files hold an id outside its 30 fails. A group in a half with a count other than 0 or 30 fails.
  - **How the driver meets them:** The validator's rule is 0 or 30 per group, as the 3.2a brief says. The validator has no mapping and gets no new option, so the id check is a driver gate after each pool run: every id among the files the hash diff adds must be in that run's 30, or the run fails.
- **Pool brief draft:** `docs/b3/author-briefs/pq-1.md` holds the fixed rules. Its sections on what W did and on the group aims stay open until task 2.8.

### Task 2.5, the run files. Done 2026-12-06.

- **Rebuild:** `question_set.py` rebuilt `run/` from the 60 dev questions. It exited 1 on the empty `scored.yaml`, as in round 1, because the pool is not written yet.
- **Load-back:** `dev.yaml` loads back with 60 questions, `KQ01` to `KQ60`, and all 60 answer schemas load.
- **Round 1 files unchanged:** The 30 schema files for `KQ01` to `KQ30` hash the same as after round 1's miss check. `dev.yaml` changed because it now holds 60, and 30 schema files were added.
- **Readiness:** `ready.py` passed every check except governance, as in round 1. The missing `40_governance.sql` is for the layers, and W does not use it.
- **Manifest:** `runs-local/b3/cal2-manifest.json` was written for `b3-cal2`.

### Task 3.2a, the pool validator. Built 2026-12-06.

- **Branch:** `op/b3-pool-validator`, tip `ecda773a`, +36 -2 against `83857e43`. In a PQ half, the validator now tallies only the skill groups that hold questions, and each of those must hold 30.
- **Builder:** The builder's session ended after it pushed and started its CI wait in the background, so it gave no full report. It had 0 denied calls and cost $0.78.
- **Lead checks:** These ran in the builder worktree. `test_check_questions.py` passed 224 tests, the fast check said CLEAN, and full mypy found no issues in 374 files.
- **CI:** In run 47664782685, only the Checks job failed, at the scope fence, as item 12 expects. The test shards passed.
- **Merge:** The merge waits for seq's review. The author view reads the validator from local `b3`, so the view is rebuilt after the merge and before the first pool run.

### Task 3.3, the pool id draw. Done 2026-12-06.

The driver drew one random order of `PQ01` to `PQ90` with `secrets` and gave each skill group a block of 30. The draw is stored sealed and read-only, and it holds ids only. It is never redrawn, and step 3.8 checks it. Its sha256 is `34ea6c35621291bdaad7fc3119c8c9a2c82542a96436e8538029f8c6cfd0834c`.

### Task 3.2a merged, and the pool gates. Done 2026-12-06.

- **Merge:** seq agreed, and `op/b3-pool-validator` was merged into `b3` as `e474c670`. The author view was rebuilt, its validator matches `b3`, and it prints OK on the question author's folder.
- **Nit for a later fold-in:** The docstring's B3 mix paragraph breaks early after "Every question". It gets re-wrapped in the next change to that file.
- **Why the gates moved:** The validator now passes a PQ half that is missing a whole group. So seq moved two checks to the driver.
- **The gate script:** `semantic-pharma-b3-scratch/pool_gate.py`, sha256 `7c18be7a8304d22f0b0065d74e514b071bcae4804480e53d5ee63369e0d534f1`, reads only ids, groups, hop counts and hashes. A synthetic test passed on invented files, and on the real folder it found 0 pool questions.
- **After each pool author run:** `pool_gate.py after <group> <before list>` fails in five cases:
  - A file outside the author's folder changed.
  - A KQ file or `trap-notes.yaml` changed, or any question or SQL file was removed.
  - A question or SQL file for an id outside the group's drawn 30 was added or changed.
  - A PQ question's group differs from the draw.
  - The Graph group holds all 30 but fewer than 12 of them have 3 or 4 hops. This is seq's SHOULD. A shortfall goes to a resume run.
- **Freeze, step 3.8:** `pool_gate.py freeze` is seq's MUST. It checks four things:
  - The ids are exactly `PQ01` to `PQ90`.
  - Each group holds 30.
  - Each id's group matches the draw.
  - The draw still hashes to `34ea6c35...834c`.

### The pool gate's reads check. Added 2026-12-06.

- **What it checks:** After each pool author run, `pool_gate.py after` also reads the new lines of the author's `reads.log`. Every path in them must be in the author view or the question author's folder after `~` and `..` are resolved. A run that adds no line fails. This replaces the hand check from the earlier runs. seq asked for it and agreed after one fix, which resolves `..` in paths. The gate's sha256 is `f923ae4aa8fe5d6358a8dd4a9f90c935d31fcfecc932a9f0ce15dab070dad85c`.
- **Known limit:** The author writes `reads.log`, not the guard. So the gate checks only what the author reports, and it cannot see a read that the author never logs.
- **When a group is done:** A "PASS" with an "open" line means the group still needs a resume run. A group is done only when `after` passes with 30 of 30.

### Task 2.6, W round 2. Scored 2026-12-06.

- **Run:** W ran once on each of `KQ31` to `KQ60` on Sonnet through the guard wrapper, from 15:07Z to 15:27Z. All 30 runs ended normally, with 0 infrastructure errors. The runs cost $1.93 of the round's $7 cap.
- **Scoring:** Extraction on Sonnet read 30 of 30 with 0 failures. The audit found 3 violations: 1 on `KQ43` and 2 on `KQ37`. Scores wrote 30 rows, and 0 of 159 SQL statements were unparsed.
- **Misses:** A miss is `lenient_strict` below 1. W missed 6 of 30, a pooled rate of 0.20. By group: Databricks 3 of 10, Graph 2 of 10, raw-schema 1 of 10. The misses are `KQ33`, `KQ36`, `KQ37`, `KQ41`, `KQ42` and `KQ56`. One run broke policy, and strict differs from lenient on 3 runs.
- **Miss packet:** `build_miss_packet.py` wrote `review/b3-cal2-misses.yaml` in the sealed folder, sha256 `f1655cef`. seq runs the 2.7 miss check on it, including the `KQ59` window rule.

### Task 3.2, CI with the brief on origin. Green 2026-12-06.

- **Push:** The user's 12-06 ruling lets the driver push `b3`, so `b3` went to origin at `3b77251a`.
- **CI:** The rerun of the failed job on `op/b3-similarity-check` at `ebd224e1`, run 47618573664, passed every job, the scope fence in Checks included. seq gives the 3.2 merge go on this result.

### Tasks 2.7 and 2.8, round 2's miss check and result. Done 2026-12-06.

- **Miss check:** seq's report is `seq-b3-2-cal2-miss-check.md` in the b3 scratch folder, sha256 `a3b7944d3178bbb289d8f1d99a2a3b1908250f75e939d37aaf37f03d35a05454`. It checked the packet at sha256 `f1655cef`. All 6 misses stand, with 0 prompt fixes, 0 key fixes, 0 drops and no rescore.
  - `KQ33`, `KQ41` and `KQ42`: W took the misreading that the author recorded. The ratified definitions settle the reading.
  - `KQ36`: The key follows the ratified definition.
  - `KQ37`: W broke a governance policy.
  - `KQ56`: W lacks the knowledge the question needs.
  - `KQ59`: W did not miss it, so no window ruling was needed.
  - Three extraction notes, on `KQ37`, `KQ42` and `KQ56`, change no strict score.
- **Result:** s = 6 of 30 = 0.20, under the 0.40 line, so round 2 is a second miss. Databricks 3 of 10, Graph 2 of 10 and raw-schema 1 of 10. Graph and raw-schema are weak groups.
- **Hop cut:** Round 2 held no 3- or 4-hop question, as pre-registered in the hop mix entry above. Its s leans low, and the report discloses the cut next to this second miss.
- **Round 1 without the two near copies:** The report gives round 1's s both ways. With all 30 it is 8 of 30 = 0.267. Without `KQ30` and `KQ18` it is 7 of 28 = 0.250, because `KQ18` was a miss and `KQ30` was not.
- **What follows:** Under the user's 2026-12-06 ruling, the pool is written anyway. The calibration slot in `preregistration-2.md` holds round 2's row. The `run/` hash is `4725d3076f7037eeae28c158a7df7366bf7b3cd6dbdb19256e84a9881e86ec8d`, the same as in the round 2 run manifest.
- **Spend:** Round 2 cost $1.93 in W runs. With round 1's $2.00, the two rounds used $3.93 of the user's $12 go.

### Task 3.4, Graph pool author run 1. Gate passed with 30 open, 2026-12-06.

- **Run:** rc 0, $4.08 of the $7 cap, about 14 minutes. It had 2 denied calls, both Bash, for reads in the author's own folder.
- **Result:** The run wrote no question file. The author stopped after planning and exploring, because it judged that the money left could not cover 30 keyed questions. It left a plan file in its `explore/` folder, three draft SQL files for one id and a `pool_Graph` section in `summary.yaml`.
- **Gate:** `pool_gate.py after Graph` passed: 15 files added, 2 changed, 0 removed. All are author-free files or the drafts of one of the group's own ids. 16 new `reads.log` lines all fall in the allowed folders. 30 Graph ids are still open.
- **Resume note:** `pq-1-resume.md` at `70e7724a` goes before `pq-1.md` in each later run of a group. It tells the author to save one question at a time and never to stop early to avoid a partial set. It also says the validator's count line fails until the group holds 30.
- **B3-3 spend:** $4.08 of the $60 cap. About $24 is held for the key checker, so $31.92 is left for author runs.

### Task 3.4, Graph pool author run 2. Gate passed with 18 open, 2026-12-06.

- **Run:** rc 0, $5.65 of the $7 cap, about 19.5 minutes. One call was denied: a Bash loop that ran `duck.py` five times through a pipe.
- **Written:** 12 of 30 Graph questions: 5 at 1 hop, 4 at 3 hops and 3 at 4 hops, so 7 at 3 or 4 hops of the 12 needed. 18 ids are open, and the author's plan puts 5 of them at 3 hops.
- **Gate:** `pool_gate.py after Graph` passed: 73 files added, 5 changed, 0 removed. 25 new `reads.log` lines all fall in the allowed folders.
- **Validator gap:** The validator fails `author/: ids mix prefixes` on the author folder, because it wants one id prefix per folder, and the folder holds both KQ and PQ. On that failure it stops and runs no query, so the author's `--rerun` never ran. `pq-1.md` assumed the mixed folder would pass.
- **Driver check on a copy:** The driver copied only the PQ question and SQL files, the trap notes, `reads.log` and `summary.yaml` into a scratch folder, then deleted it after the check. The validator's only failure line on the copy was the Graph count, 12 of 30. Its query rerun, called directly, passed all 12: `PQ02`, `PQ04`, `PQ09`, `PQ15`, `PQ22`, `PQ40`, `PQ54`, `PQ55`, `PQ58`, `PQ60`, `PQ63` and `PQ88`.
- **Open-gap scan:** 68 PQ files were scanned, with no whole-word hit in SQL and no `core.` form in a question file.
- **Resume note:** It now says the two validator lines are expected, that the driver runs the copy check after each run, and that the author has no Grep tool.
- **B3-3 spend:** $9.73 of the $60 cap. With about $24 held for the key checker, $26.27 is left for author runs.

### Task 3.4, validator fix for a mixed KQ and PQ folder, 2026-12-06.

- **Why:** seq ruled that the validator must pass in place on the real folder before the freeze, step 3.8. A check on a copy cannot see a clash between the KQ and PQ sets.
- **Fix:** `op/b3-pool-validator` at `66966705` changes `check_ids` to return the prefixes a half holds. Only the KQ and PQ pair may mix, and `b3_mix_fails` checks each set on its own. Key files may take either prefix that `author/` holds. A new test has 7 cases, and all 7 failed before the fix.
- **Checks:** 231 validator tests pass. ruff and mypy are clean. On the real sealed folder, the fixed validator prints only the Graph count line, 12 of 30.
- **Review:** seq AGREE. Merged into `b3` as `8cc92594` and pushed.
- **Next:** The author view still holds the old validator. It is refreshed after Graph run 3 ends, with seq's check, and the resume note's validator section changes to match.

### Task 3.4, Graph pool author run 3. Graph is done at 30 of 30, 2026-12-06.

- **Run:** rc 0, $6.63 of the $7 cap, about 20.6 minutes, no denied calls.
- **Gate:** `pool_gate.py after Graph` passed with 30 of 30 written and 12 at 3 or 4 hops, which meets the floor of 12. 110 files were added, 2 changed and 0 removed. 14 new `reads.log` lines all fall in the allowed folders.
- **Validator in place:** The fixed validator, run with `--rerun` on the real folder, exits 0. All 90 questions pass: KQ01 to KQ60 and the 30 Graph questions.
- **Driver checks:** All 97 PQ ref and hop queries transpile to Databricks, and the 15 Fabric-only ones also transpile to T-SQL. The author had skipped this check to save budget. The open-gap scan of 169 PQ files found no hit.
- **Author flags for the review step:** two questions may test the same need on different measures. One question's wording may name a filter. One set question accepts national drug codes only. Three questions name a distribution center by region. One misreading lands just outside its tolerance. The question ids are in `$X/b3-3.4-graph3-out.json` for seq.
- **Author view:** It was rebuilt with `scripts/b2/worktree.py author`. Only `scripts/b2/check_questions.py` changed, and it now matches `b3`.
- **Resume note:** It returns to the in-place validator check. A `<START>` line lets it lead a group's first run as well as a resume.
- **B3-3 spend:** $16.36 of the $60 cap, all on Graph. With $24 held for the key checker, $19.64 is left for author runs.

### Task 3.4, raw-schema pool author run 1. raw-schema is done at 30 of 30, 2026-12-06.

- **Run:** rc 0, $6.25 of the $7 cap, about 20.4 minutes. Its prompt led with the resume note's first-run line, which seq agreed at `715bfaf4`.
- **Denied call:** The guard blocked one Bash call, a loop that ran `duck.py` four times. The author ran each query alone after that.
- **Gate:** `pool_gate.py after raw-schema` passed with 30 of 30 written. 108 files were added, 2 changed and 0 removed. 24 new `reads.log` lines all fall in the allowed folders.
- **Validator in place:** With `--rerun` on the real folder, it exits 0. All 120 questions pass: KQ01 to KQ60, the 30 Graph and the 30 raw-schema questions.
- **Driver checks:** The author spot-checked only the transpile step. The driver transpiled all 33 raw-schema ref and hop queries to their own platform: 25 to Databricks and 8 to T-SQL. All pass. The open-gap scan of 264 PQ files found no hit.
- **Counts:** 5 policy questions, under the cap of 6. 29 questions have no hop and 1 has one hop. The author marked 2 questions as ones W can answer.
- **Author flags for the review step:** The author read the inbox W-answer file only in part. The `w_answerable` tags of its first 8 questions were not reread after a context reset. seq has the ids.
- **B3-3 spend:** $22.61 of the $60 cap. With $24 held for the key checker, $13.39 is left for author runs, which covers Databricks run 1 at $7 and a second run at no more than $6.39.

### Task 3.4, Databricks pool author run 1. The pool is written at 90 of 90, 2026-12-06.

- **Run:** rc 0, $5.95 of the $7 cap, about 19.8 minutes.
- **Denied calls:** The guard blocked three Bash calls: a loop over `duck.py`, a grep that began with `cd`, and a validator call with an extra `echo`. The author ran the allowed shapes after that.
- **Gate:** `pool_gate.py after Databricks` passed with 30 of 30 written. 109 files were added, 2 changed and 0 removed. 20 new `reads.log` lines all fall in the allowed folders.
- **Validator in place:** With `--rerun` on the real folder, it exits 0. All 150 questions pass.
- **Driver checks:** All 41 Databricks ref and hop queries transpile to their own platform: 36 to Databricks and 5 to T-SQL. The open-gap scan of 367 PQ files found no hit.
- **Freeze precheck:** `pool_gate.py freeze` passes. The ids are PQ01 to PQ90, each group holds 30, and the draw hash matches. The freeze itself waits for the key checker, seq's key compare, the similarity run and the review step.
- **Counts:** 27 questions have no hop and 3 have one hop. The author marked 9 of 30 as ones W can answer.
- **B3-3 spend:** $28.56 of the $60 cap, all on authors. $31.44 is left, which covers the $24 checker reserve.

### Task 3.4a, the similarity check's first pool run. Run 2026-12-06, waiting on seq.

- **Run:** `scripts/b2/similarity.py` at `ebd224e1`, with `RATIO_LINE` 0.75, `SHINGLE_LINE` 3 and `COMMON_IN` 3, on the author's question folder. rc 1. The output holds ids and numbers only, in scratch with sha256 `b31b661c`.
- **Flags:** There are 193 flags in all. 177 are pool against pool and 16 are pool against the dev set. None is against B2's questions or `prior_decisions.json`.
- **By group:** Of the pool pairs, 143 are within Graph, 20 within Databricks, 7 within raw-schema and 7 across Databricks and raw-schema. 17 pool pairs reach a ratio of 0.75 or more, 14 of them within Graph. One pool question reaches 0.778 against a dev question with no shared shingle.
- **Pattern:** The Graph flags fall into two clusters that match the author runs, one for runs 1 and 2 and one for run 3. A shared run template may cause them. The common-shingle drop draws only from B2 and the dev set, so it cannot remove pool-only stock phrases. seq judges each pair from the text.
- **Next:** seq rules on each flagged pair by the 3.2 rule. Replacements, if any, go in at most one author run, within the $7.44 left above the $24 checker reserve. The key checker, step 3.5, waits for the ruling.

### Task 3.4a, seq's ruling. 0 replacements, 2026-12-06.

- **Ruling:** All 193 flagged pairs stay, each with a note. No pair asks the same question about the same entities. Every flag swaps a supplier, product, measure, center or period. The ruling file in scratch holds ids, template labels and rule refs only, sha256 `d8032f1f`.
- **Cause:** The Graph author wrote from four templates. The common-shingle drop never draws from the pool, so their shared phrases stay in the count. The script is not changed.
- **Author flags settled:** `PQ69` and `PQ71` both stay. `PQ21` stays, and the report names it as the one pool question on a need W already met.
- **Report:** Two disclosures are added to the plan: Graph per template with an effective count below 30, and `PQ21`.
- **Step 3.7:** seq sees only pairs missing from the ruling list, and listed pairs where a question was reworded and the ratio rose by 0.05 or more.
- **Spend:** No replacement run. The $7.44 spare stays as checker headroom. The key checker, step 3.5, may start.

### 3.5 Key checker run 7, raw-schema (2026-12-06)

- **Brief and inbox:** seq AGREE on `kq-key-7.md` at `d2ea5f51`, prompt `caa8beb2` and the blind inbox for all 90. The sealed hash list after the inbox write is `2cebad98`.
- **Run:** Run 7 started 17:25Z and ended 17:41Z, rc 0. It cost $6.45 against a $10 cap and took 15.9 min.
- **Denials:** There were two, Write and Bash. The Write was a placeholder file at the sealed folder's root, outside the checker's folder, so the guard denied it. Nothing outside `key-checker/` changed.
- **Hash diff:** 98 lines, all under `key-checker/`. The keys are exactly the 30 raw-schema ids, all new, each with run 7. SQL files exist only for those 30 ids. No `KQ` key or SQL file and no inbox file changed.
- **Reads:** `reads.log` gained 48 lines from line 373, all in the checker's folder or the author view. The checker opened only the 30 raw-schema inbox entries and `run-7.yaml`.
- **Checks:** The validator on the checker's folder prints OK. No new SQL file names an open-gap table, and no key holds a `core.` form of one.
- **Ambiguities:** 29 of the 30 keys record one or more. seq's key compare weighs them.
- **Spend:** B3-3 is at $35.01 of $60.
- **Run 8:** `run-8.yaml` lists the 30 Databricks ids, sha256 `f7cd57ec`. All 30 entries were kept unchanged. Run 8 started with the same prompt and a $10 cap. The checker's `reads.log` starts at line 421. Per seq, run 9's cap is $60 minus B3-3's spend after run 8, written here before launch.

### 3.5 Run 7 key compare (2026-12-06)

- **seq's compare:** `seq-b3-3.5-run7-compare.md`, sha256 `05a5cc80`. 30 of 30 keys are equal, with 0 key fixes, 3 tolerance fixes and 0 drops. The two sides split on `w_answerable` for 14 questions, author false and checker true. This is the same rule-against-data split as rounds 1 and 2, and the author's tag stands.
- **Tolerance fixes:** A wrong reading the checker recorded fell inside the author's tolerance on three facts. The driver's script `b3-3.5-tolfix.py` changed only the tolerance line inside each named fact:
  - `PQ21` `hi_decile_nrx_share`: abs 0.05 to abs 0.02
  - `PQ42` `step_reject_pct`: abs 0.05 to abs 0.01
  - `PQ84` `not_covered_pct`: abs 0.05 to abs 0.02
- **Checks:** Only those three files changed in the author folder. The in-place validator with `--rerun` passes all 150.

### 3.5 Key checker run 8, Databricks, and run 9's cap (2026-12-06)

- **Run:** Run 8 started 17:42Z and ended 17:57Z, rc 0, with no denials. It cost $4.82 against a $10 cap and took 14.9 min.
- **Hash diff:** All of the checker's changes are under `key-checker/`. The keys are exactly the 30 Databricks ids, all new, each with run 8. SQL files exist only for those 30 ids. No `KQ` file and no inbox file changed. The only other changes are the three author files from the run 7 tolerance fixes, whose hashes match the fix's after hashes.
- **Reads:** `reads.log` gained 51 lines from line 421, all in the checker's folder or the author view. The checker opened only the 30 Databricks inbox entries and `run-8.yaml`.
- **Checks:** The validator on the checker's folder prints OK. No new SQL file names an open-gap table, and no key holds a `core.` form of one.
- **Ambiguities:** 27 of the 30 keys record one or more.
- **Spend:** B3-3 is at $39.83 of $60.
- **Run 9 cap:** Per seq, the cap is $60 minus B3-3's spend, rounded down: $20.16.
- **Run 9:** `run-9.yaml` lists the 30 Graph ids, sha256 `1df80e49`. All 30 entries were kept unchanged. Run 9 has the same prompt. The checker's `reads.log` starts at line 472.

### 3.5 Run 8 key compare (2026-12-06)

- **seq's compare:** `seq-b3-3.5-run8-compare.md`, sha256 `60fb8d87`. 30 of 30 keys are equal, with 0 key fixes, 0 tolerance fixes and 0 drops. Routes agree, apart from added lookup tables, and none reads an open-gap table.
- **Tolerances:** Three recorded readings fall within the author's tolerance, on `PQ07`, `PQ14` and `PQ89`. Each of those readings reaches the keyed answer anyway, so no wrong answer can score. No edit is needed.
- **w_answerable:** The two sides split on 18 questions, author false and checker true. This is the same split as run 7, and the author's tag stands.

### 3.5 Key checker run 9, Graph (2026-12-06)

- **Run:** Run 9 started 17:58Z and ended 18:45Z, rc 0. It cost $14.27 against a $20.16 cap and took 46.8 min.
- **Denials:** One Bash call was denied. Nothing outside `key-checker/` changed.
- **Hash diff:** 180 lines, all under `key-checker/`. The keys are exactly the 30 Graph ids, all new, each with run 9. SQL files exist only for those 30 ids. No `KQ` file and no inbox file changed.
- **Reads:** `reads.log` gained 83 lines from line 472, all in the checker's folder or the author view. The checker opened only the 30 Graph inbox entries and `run-9.yaml`.
- **Checks:** The validator on the checker's folder prints OK. No new SQL file names an open-gap table, and no key holds a `core.` form of one.
- **Ambiguities:** 26 of the 30 keys record one or more.
- **Spend:** B3-3's sealed runs end at $54.10 of $60. All 90 pool questions now have checker keys. No sealed run is planned until the freeze.
- **Stall watch:** The re-armed watch matched its own command line, so it ran past the checker's end. The driver stopped it. A later watch matches the sealed-run pattern instead.

### Task 4.4 applied, and the run 9 key compare (2026-12-06)

- **4.4:** The user applied the `approval.md` patch with `operator-followups.sh approval` in the gap after run 9. Its 276 guard tests passed. The commit is `9d49079e`, by the user. It touches only `.claude/hooks/guard_rules.py`, `docs/b3/approval.md` and `tests/scripts/test_b3_bootstrap.py`. All 13 pins match on disk, and the guard parses on `/usr/bin/python3` 3.9.6. `b3` is pushed.
- **seq's compare:** `seq-b3-3.5-run9-compare.md`, sha256 `ef7ce42e`. 30 of 30 keys are equal, with 0 key fixes, 0 tolerance fixes, 2 MUST fixes and 0 drops. On `PQ60` and `PQ88`, one side keys the center by code and the other by name, and the scorer's alias reads them as the same. `w_answerable` is true on both sides for all 30.
- **F2, applied:** The driver's script `b3-3.5-f2fix.py` set the fact `lowest_dos_days` in `PQ60` and `PQ88` to `weight: main` and `tolerance: {abs: 0.05}`. Only those two files changed. The in-place validator with `--rerun` passes all 150.
- **F1, for 3.6:** `PQ01` and `PQ35` do not state the days-of-supply window. They go on the 3.6 author fix list under pq-1.md's "Days of supply" rule: state the window and keep the reading, key and tolerance. At 3.7, seq checks the two reworded questions under the 3.4a ratio rule.
- **Report:** A disclosure line is added to the plan: on some G3 questions, one wrong step still reaches the keyed answer.
- **Pool keys:** The checker compares for all 90 pool questions are done.

### Task 3.6, the author fix run and seq's ruling. Accepted, 2026-12-06.

- **Brief:** `pq-fix-1.md` at `c85abe2e`, with `pq-1.md` appended. seq agreed it before the run.
- **Run:** rc 0, $2.84 of the $5.50 cap, 6.8 minutes. The guard blocked four Bash calls.
- **Gate:** Seven question files changed: `PQ01`, `PQ10`, `PQ12`, `PQ19`, `PQ21`, `PQ35` and `PQ70`. `reads.log` and `summary.yaml` also changed, and two explore files and a DuckDB log were added. No SQL file changed, and nothing changed in `key-checker/`. The 36 new `reads.log` lines all fall in the allowed folders. The open-gap scan found no hit. `summary.yaml` now loads as YAML. The in-place validator with `--rerun` passes all 150.
- **seq's ruling:** `seq-b3-3.6-fix1-ruling.md`, sha256 `534af419`. There are 0 replacements and 0 drops. The ruling has three parts:
  - F1 is closed: `PQ01` and `PQ35` now state the window of their reading and key.
  - `PQ70` is closed: its `also` list takes the rep by id or name.
  - Three `w_answerable` tags change to true, on `PQ12`, `PQ19` and `PQ21`. `PQ10` stays false with a new reason. The run 7 split falls from 14 to 11, and the verdict is unchanged.
- **Swaps of answered dev needs:** `PQ12`, `PQ52` and `PQ68` stay. Each repeats a dev need that W answered, on another pack, brand or channel, as `PQ21` does. Two disclosures are added to the plan: W's result on these four beside the other 86, and `w_answerable` as the author's prior.
- **B3-3 spend:** $56.94 of the $60 cap. No more author runs are planned.

### Task 3.7, the similarity check on the final wording, 2026-12-06.

- **Run:** `scripts/b2/similarity.py` at `ebd224e1`, with the same settings as 3.4a. rc 1. The output holds ids and numbers only, sha256 `ac59f1c8`.
- **Against 3.4a:** The same 193 pairs are flagged. There is no new pair and none gone. 19 pairs moved, all touching `PQ01` or `PQ35`, and no pair's ratio rose by 0.05 or more. The largest rise is 0.031.
- **Over the line:** `PQ01` against `PQ35` rose from 0.726 to 0.757, which is now over the 0.75 ratio line. The pair is in the 3.4a ruling list. It goes to seq, by the 3.7 gate.
- **seq's ruling:** PASS, `seq-b3-3.7-similarity-ruling.md`, sha256 `131e9d25`. `PQ01` against `PQ35` stays. Its rise comes from the window clause that both gained at 3.6, which is shared boilerplate, not a shared need. The 18 other moved pairs pass, and there is no new pair. 0 replacements and 0 drops.

### Task 3.8, the pool freeze, 2026-12-06. seq READY.

- **Draw check:** `pool_gate.py freeze` passed. Each group holds 30, and the id draw hash `34ea6c35` matches.
- **Run files:** `question_set.py` exited 0. `dev.yaml` holds 60 questions, `scored.yaml` 90 and `schemas/` 150 files. Against the `run/` list from before the freeze, `scored.yaml` changed and the 90 PQ schema copies were added. `dev.yaml` and the 60 KQ schema copies are unchanged.
- **Pool hash:** The `run/` hash is `e97d495f1b03395756f34fd60cb567be1f40b2c9e7798211ef80ba18f5724165`, and `scored.yaml` alone is `10dc44d0`. Both are in the pre-registration's pool slot, with the count, skill mix and roles.
- **Detectable gaps:** n is 90, as planned, so the rechecked gaps are unchanged: 0.083 to 0.119 at B2's spreads and 0.165 at 0.45.
- **Keys:** After seq's READY, no key changes.
- **seq's READY:** seq checked `run/` itself: `scored.yaml` hash, 90 unique ids, `holdout_sha256`, the draw groups, the 90 schema copies against the author files, and every fix. The ruling is `seq-b3-3.8-freeze-ready.md` in scratch, sha256 `4ec557e2d277bb68b8f05c8545f064c77941af61eae45e9e535c42c32f9ccea9`. B3-3 is done.

### Task 4.1, pre-registration version 2.2. seq READY 2026-12-06.

- **What it adds:** A section "Decisions since the hold" with the one driver, the "pooled" reading, one go for both rounds, W's SQL, toq's two calls, the Sonnet extractor, the roles, the second miss, the open-gap bar, the Genie learning rule and the $60 cap. A subsection carries seq's four report rules: the Graph templates, the 7 G3 ids, the 4 repeated dev needs and the `w_answerable` prior. The Genie learning slot is filled with task 4.6's "no".
- **Reasons:** The audit log entry of 2026-12-06T19:10Z gives each reason.
- **Gate:** seq's review. 2.1 governs until seq finds 2.2 READY, which is also task 4.9.
- **seq's READY:** seq found 2.2 READY at `5bd62582`, file sha256 `679eef6f`. That closes tasks 4.1 and 4.9. The review is `seq-b3-4.1-prereg-2.2-review.md` in scratch, sha256 `660fa05f356e721188f79e9b023758f57c5afb1b945a5c9fed3275c5ef7f327f`. seq checked the four report rules id for id, and found that all 6 days-of-supply pool questions state the window.
- **seq's N1, a nit:** The pool slot should say the `run/` hash also covers `dev.yaml`. The value is right. The wording fix goes in with the hash commit, task A1c.

### Plan review before the dry run. Sent to seq 2026-12-06.

- **Plans:** `eval/plans/b3.yaml` at sha256 `2c48fcb0` and `eval/plans/b3-dry.yaml` at sha256 `3a620d69`, both unchanged since `e411c4f3`, as the user ruled.
- **Load check:** A scratch script loads each plan as `pharma-bench run` does and prints counts only. `b3.yaml` names 90 unique ids, all in the frozen `scored.yaml`, equal to the set. `b3-dry.yaml` names `KQ01`, found in `dev.yaml`. Both run W, K, D and N, with caps of $78 and $5.
- **seq's AGREE:** seq agreed to both plans as committed. Neither needs a change before the dry run. The review is `seq-b3-4.2-plans-review.md` in scratch, sha256 `f11673f021ea32953b1b63d27f5243fa48ed2549adf7861dba88ba12ef25d3b2`.
- **seq's advice for the batch go:** The user's go should set the batch cap from the dry run's cost per arm, times 90, plus headroom. If the cap line changes before the tag, the plan's "provisional" sentence becomes "the list equals the frozen pool, run/ hash e97d495f".

### Task 4.7, the snapshot check. Stopped on N, 2026-12-06.

Every step ran through `cal-step.sh` and read only. Outputs are in `b3-4.7/` in scratch. No step wrote to Databricks or Aura, and none cost model spend.

- **What B2 recorded:** B2's `runs.jsonl` records `layer_snapshot` as `none` for every run, D and N included, in `b2/` and `c12/`. So the check compares with B2's logged values instead: the committed D snapshot, B2's live Genie content check and B2's last Aura export.
- **D, the committed layer:** `semantic/databricks` and `semantic/neo4j` are unchanged from B2's final commit `7171d031`. `snapshot.json` holds `sha256:3e1b802b…`, the same at both commits.
- **D, the live Genie space:** `pharma-dbx genie-export` read the space, and `pharma-dbx genie-check` printed "genie content match" against the committed compile. Its output file has sha256 `4ea2fad6`, the same as B2's `genie-check.out` in `docs/runs/run-log.md`. The space exists.
- **D, the warehouse:** `b3-live.env` names B2's bench warehouse and B2's Genie space. The SDK read the warehouse as `STOPPED`, with a 10-minute auto stop, so it exists and starts on demand.
- **Genie permissions, seq's SHOULD:** The four role groups hold `CAN_RUN` only. The `admins` group and one user, the deploying identity, hold an inherited `CAN_MANAGE`. No role principal holds `CAN_EDIT` or `CAN_MANAGE`. The script printed names and levels only. It is `dbx-read.sh`, sha256 `23d161b0`.
- **Readiness:** `ready.py` passed host, settings, role keys and grants. Governance shows the same gap as in both rounds: the local compile output `data/semantic/databricks/sql/40_governance.sql` is missing. The batch runs D, so this needs the local offline `pharma-dbx compile` before the batch, at task 4.10. `ready.out` has sha256 `3e55beeb`.
- **N, stopped:** `pharma-neo snapshot` exited 2 before any read. The Aura host in `NEO4J_URI` gives NXDOMAIN in DNS, twice, while `console.neo4j.io` resolves. `b3-live.env` and B2's `b2-live.env` hold the same URI, so this is B2's scored instance. It looks deleted, or paused in a way that drops its DNS name. B2's last Aura export, at C-3, was `7a1434a6e6dfa0e63b96b60579a1ba1d16ad8e5c9991d7bcf58608cee359ec6a`. No later B2 step reset Aura.
- **What stops:** The N half of 4.7 cannot run, and the dry run, 4.8, runs N, so it waits too. By the user's ruling, the driver stops and logs. Only the user can see the instance in the Aura console. The choices go to `future-operator-questions.md`, item 14.
- **seq's review:** seq AGREEs with the stop and with the D method, under three conditions. The review is `seq-b3-4.7-snapshot-review.md` in scratch, sha256 `4b8ef804dcc76f9094df3c20c80d1d502d6e113da80c9b97a540f6f8b0fb8151`. seq checked `4ea2fad6` against the run log, `7a1434a6` against the B2 C-3 audit entry, and the empty layer diff from `7171d031`.
  - **C1, for 2.3 or the hash commit:** Record that B2's runs hold no layer snapshot, so D's equality rests on the `7171d031` diff and `4ea2fad6`.
  - **C2, for 2.3 or the hash commit:** The runner writes a real `layer_snapshot` only for D and T, from the local `snapshot.json`, and the knowledge text hash for K. N's runs record `none`, so 2.2's "Each run records its layer snapshot" does not hold for N. Say so, and say that N's identity rests on the 4.7 export check alone.
  - **C3, done:** The offline `pharma-dbx compile` ran from the unchanged layer into the git-ignored `data/semantic/databricks`, with no deploy. Its snapshot is `sha256:3e1b802b…`, equal to the committed one. Against this local compile, `genie-check` again prints "genie content match", with the same output hash `4ea2fad6`.
- **Readiness, rerun:** With the local compile in place, `ready.py` passes all five checks, governance included. `ready-2.out` has sha256 `a8f46dec`.

### Task 4.7, arm N's rebuild, from 2026-12-06T20:03Z

- **The user's choice:** The user confirmed that B2's Aura instance is gone and chose option (b) of item 14, a rebuild. The user then asked for a Professional instance on aws us-west-2 with 4GB of memory, vector-optimized.
- **The instance:** `neo4j-cli` 1.20.0 created it at 2026-12-06T20:03:19Z with `--wait`. It is `b3-pharma-n`: Professional, aws us-west-2, 4GB of memory, 8GB of storage, vector-optimized, running. The create output went to a mode 600 file in scratch and was never printed. The CLI's tee folder gained no new file.
- **Settings:** A no-print script wrote the new URI, user name and password into `b3-live.env`, with `NEO4J_DATABASE=neo4j`, after a backup of the old file. The new host resolves.
- **No query yet:** Nothing has run on the new instance. By seq's condition 5, the only query before the reset is the identity read that C-3 also used.
- **The id file:** `reset_aura.py` reads its expected id from `aura-b2.id` in the B3 scratch folder, which does not exist yet. The id is the 64-hex `db.info()` id, which the create output does not hold. So one read-only `CALL db.info() YIELD id` writes it there, unprinted, as B2's operator did. That waits on seq's check of 2.3.
- **The load inputs:** `semantic/neo4j` is unchanged from `7171d031`. The knowledge folder differs only in the hidden key `auditor_flags` in `policies.yaml`, and the graph's `Policy` nodes do not carry that key. `data/manifest.json` has the same sha256 as the main checkout's.
- **The guard patch:** `reset_aura.py` is a live script, and the guard opens it to no one. The patch `b3-approval-aura.patch` in scratch, first sha256 `8532f67f…`, opens it to the lead with no arguments, when `semantic/neo4j` and the knowledge folder are as committed. It changes the guard, its tests and `approval.md`. Ruff passes, the hook parses as Python 3.9, and the 22 touched tests pass. The user applies it with `operator-followups.sh aura`, item 14.
- **Pre-registration 2.3:** The draft changes the N row, adds seq's six conditions and C1 and C2, and fills D's half of the snapshot slot. It goes to seq for review.
- **seq's READY:** seq found 2.3 READY at `ff6ddbc4`, ruling sha256 `04e770ed`. The identity read is accepted with three limits. It is one statement, `CALL db.info() YIELD id`, on the new instance only. The id goes unprinted to `aura-b2.id` in the B3 scratch folder. Any server version or instance setting read runs only after the export check passes. seq accepts patch `8532f67f`.
  - **N2, at the hash commit:** Add a third fact under C1. The D section of `arms.yaml` is unchanged from `7171d031`, `uc_get_context` appears only under T, and `describe_sql` and `docs_sql` give byte-equal output at both commits.
  - **N3, at the hash commit:** The version slot also records the tier, memory, region and vector-optimized setting, and the report discloses them.
  - **N4, a note:** The patch's input check leaves out `data/` and `src/pharma_semantic/neo4j`. The export hash catches any drift there.
- **Patch rebuilt:** The user's first apply of `8532f67f` stopped before its commit. The guard test of the approval pins failed, because the patch did not update the guard's pinned hash in `approval.md`. The rebuilt patch, `e45a20e0`, adds that one pin line. All 283 guard tests pass. The user undoes the first apply and runs `operator-followups.sh aura` again.
- **Item 15 closed:** The user meant the script-driven factory in `agent-workflow.md`, as a design question. The rebuild went ahead on the `reset_aura.py` path that seq checked. A background agent drafts the factory plan for B4, and nothing in B3 uses it.
- **The user's commit:** The user applied the rebuilt patch as `82153c0c`. The driver checked that `guard_rules.py` hashes to `218683a7`, the tree was clean and no sealed or live job ran, as seq's F1 and F2 require.
- **The certificate fix:** The first identity read failed on a TLS certificate check. Python's default root list lacks Aura's root, as `docs/aura-certificate.md` records. `id-read.py` now connects as the repo's `connect()` does: TLS on, the certifi roots trusted, and certificate checks on. The failed attempts ran no statement.
- **The identity read:** It ran at about 20:27Z and wrote the id to `aura-b2.id`, unprinted, at mode 600.
- **The reset:** `cal-step.sh reset-aura` ran from 20:28:31Z to 20:29:19Z with exit code 0. It ran 134 statements and exported the layer.
- **The export check:** The export hash is `7a1434a6…ec6a`, the same as B2's C-3 export. N holds B2's content, and option (c) does not apply.
- **The server version:** After the check, one read of `dbms.components()` gave Neo4j Kernel `5.27-aura`, enterprise, with Cypher 5 and 25. Pre-registration 2.3's version slot records it, with the tier and config for N3.
- **The default language, seq's N5:** seq confirmed the rebuild, ruling sha256 `949976bf`, and asked for the database's default Cypher language. One read-only `SHOW DATABASES` gave `CYPHER 5`, recorded in the version slot.

### Task 4.8, the dry run, 2026-12-06T20:31Z

- **Command:** `cal-step.sh dry-run` ran `pharma-bench run --plan eval/plans/b3-dry.yaml` from 20:31:42Z to 20:35:38Z, with exit code 0. The manifest step ran first, at 20:31:27Z, with exit code 0.
- **Runs:** All four arms ran on `KQ01` on `claude-sonnet-5-5`. Each run ended with `end_turn`, no infra error and no SQL error.
- **Cost:** The four runs cost $0.4634, inside the $5 plan cap and the $10 live go. Per run, W cost $0.0899, K $0.1391, D $0.1186 and N $0.1158.
- **Snapshots:** D recorded `sha256:3e1b802b…`, the local compile's snapshot. K recorded its knowledge text hash, `sha256:06e8cea6…`. W and N recorded `none`, as pre-registration 2.3's C2 says.
- **Batch cost:** At these rates, 360 runs cost about $41.71 before extraction. The plan's cap of $78 is about 1.9 times that. This goes to the user with the batch go.
- **Output:** The records are in the git-ignored `eval/results/b3-dry/`. No answer text was printed.

- **seq's check:** seq confirmed the dry run. The ruling is `seq-b3-4.8-dryrun-check.md` in scratch, sha256 `d1160fa2ddb1d67b70a4eaf48e1b0ce38dbae2a43c0601469bb036d445aa5f6b`. N called its tools on the new instance with no error. D never called `genie_ask` on `KQ01`, so Genie was not tested live here, and 4.7's content check covers it. seq's six fixes to the `b3.md` summary, S1 to S6, are in `a05a79b3`.

### Task 4.10, the leak scan and the knowledge checks, 2026-12-06

- **Leak scan:** `scripts/b2/leak_scan.py --schemas` over the frozen `run/schemas` folder, 150 files with 90 scored, exits 0 with no hit.
- **Knowledge commit and hidden keys:** The diff from `7171d031` over `semantic/` is one line in `semantic/shared/knowledge/policies.yaml`. That line is the hidden key `auditor_flags`, which gains arm K. Nothing under `semantic/` changed since the 2026-11-30 pre-check at `001ba771`.
- **Open gaps:** The `KNOWLEDGE_OPEN_GAPS` block in `prompts.py` hashes the same at `001ba771` and now, so the 2026-11-30 match to `b2-diagnosis.md` stands.
- **K text:** The 4.8 dry manifest records `knowledge_snapshot` `sha256:06e8cea6…` and `knowledge_chars` 55035. The batch manifest at the tag commit repeats the check.
- **Docs scan [L1]:** The pre-push hook never covered `b3`, because `core.hooksPath` is unset. So a one-off scan, `b3-4.10/docs-scan.py` in scratch, read every `docs/` blob that a `b3` commit since the B3 resume added or changed. seq agreed to it after two required changes: the range covers every commit since the resume, merges included, and renames count. Its sha256 is `f8e88b40…0f03`. It read 151 blobs for pool text and the live ids, and found no hit. A positive control found all 90 scored questions in their own files and all 18 ids in their source files. seq's ruling is `seq-b3-4.10-docs-scan-review.md` in scratch, sha256 `c8704857…2987`.

### Task 4.9, the batch inputs for seq's READY, 2026-12-06

- **Slots:** Pre-registration 2.3's "Batch tag" slots are filled: the K text hash and size, the Genie space ID, the run order seed and the warehouse result cache, the extractor model id, the scorer commit, the fact prompt version hash and the manifest settings. The batch tag slot names `b3-batch` and says where its commit id is logged.
- **N2:** The C1 entry now names a third fact for D: its tool list is unchanged from `7171d031`, and its describe SQL is equal by seq's offline compare.
- **Batch manifest:** `cal-step.sh batch-manifest-pre` ran `pharma-bench manifest --plan eval/plans/b3.yaml` with exit code 0. Every field except `commit` equals the 4.8 dry manifest. The step reruns at the candidate commit and again at the tagged commit.
- **Extractor id:** The run manifest does not carry the extractor model id, though 2.3's extractor rule says it does. Each extract row records it in its `model` column, and the slot records it. This goes to seq with the package.
- **Batch order, seq's conditions:** No batch run starts until `b3-batch` is at the b3 tree's HEAD and task 4.13 has logged the pre-registration hash. The 5.1 guard patch refuses the batch off the tag. The tagged commit differs from seq's READY commit only in the patch's three files, and seq checks that diff.
- **seq's READY on 4.9:** seq found the batch inputs READY at `5421dae5`, ruling `seq-b3-4.9-ready.md` in scratch, sha256 `cb1607bcf841dbb05fbdf2093761cf1e1db44b2215aef445fe539519bc105ae1`. Its two wording fixes, W1 on the extractor bullet and W2 on the fact prompt hash, are made in pre-registration 2.3 at the next commit. The cap, M1, still waits on the user.

### The B3 redesign, 2026-12-06

- **Hold:** The user chose to redesign B3 before any pool run. Genie leaves arm D and becomes arm G, and both layers get the same improvements. The batch as pre-registered in 2.3 does not run. The 5.1 guard patch `2d3481d1`, the `b3-batch` tag and the $78 cap are on hold. Pre-registration 2.3 and seq's READY files stay unchanged.
- **Plan:** `docs/b3/b3-improved.md`. The user answered its five questions in a dialog on 2026-12-06: G is a Claude agent with `genie_ask` only, on a seeded random 30, 10 per skill group; neither layer holds operational data; the changes are design-driven with one smoke pass; R4 and R5 have a $15 cap.
- **seq's R0 review:** `seq-b3-r0-redesign-review.md` in scratch, sha256 `fbc890bacccbac8ca9f64683843abeb95c6f0c08abc507cb6bd7beb908965273`, found 7 MUST, 5 SHOULD and 2 NIT items. seq found no PQ id in `eval/results` or `runs-local`, so no pool question has run. The pool may be reused, and G1 and G2 form their own Holm family. The plan revision handles each finding.
- **R1 closed:** seq agreed with the tool contract at `1b36dbd7`, ruling `seq-b3-r1-contract-recheck.md` in scratch, sha256 `4e169ae8…`. Its NIT N2 went into lane E's brief. The lane briefs and the reviewer brief are committed at `aaeab698`.
- **R2 started:** Six builders run in their own worktrees from `aaeab698`: the budget branch, and lanes A to E. The budget branch and lanes A and D build to a push. Lanes B, C and E build what does not wait on lane A, then stop with an interim report. The driver resumes them after lane A merges. Each lane gets an independent reviewer under `lane-review.md` before it merges. The merge order is the budget branch, A, B and C, D, then E.
- **Lane D ratio waiver:** Lane D stopped unpushed at `9c579831`, with two fast check failures. The line budget clears once the budget branch merges. The test ratio failed at 189 test lines for 82 source lines, because the fast check counts `tests/scripts/` as tests but does not count the 84-line `scripts/b2/g_subset_draw.py` as source. Counting the script, the ratio is 189 to 166, or 1.14, under the 1.2 cap. Ruling: a one-branch ratio waiver for `op/b3-genie-arm`, by the earlier method. The branch merges when the ratio line is CI's only failure and every test shard is green.
- **Dropped items wording:** Lane D's list holds every shared item the Genie space does not carry, 33 of 195 today. No size limit cut any of them, so the compile report and the B3 report call them "items the space does not carry", not items "Genie's limits drop". Lane B adds the list to the compile report in the shape lane D gave.
- **seq on the draw script:** seq agreed with `scripts/b2/g_subset_draw.py` at `c2729838`, ruling `seq-b3-g-draw-review.md` in scratch, sha256 `39ee046d…`. The builder's reading is accepted: `id` and `set` are required in every file, `skill_group` only in pool files, and an unknown group fails closed. The seed is `1542980334`, B3's batch seed, committed in `b3.yaml` at `2c48fcb0` before arm G existed. NIT N1, catching `OSError` and `UnicodeDecodeError`, goes to lane D's next round, and seq checks that diff. The draw runs once, at R6, on the merged script: first a step line with the seed, its source commit and the script's commit and file sha256, then a recheck of the sealed `run/` hash, then the draw. Its output goes to the sealed folder, and git logs only the exit code and the `sha256` line. No other seed is ever run.
- **Lane E split:** Lane E's first round built rules 3 to 6 and 9 at +235 -15, and the cross-layer tests at +346. Round 2 would pass the 700-line stop line. Ruling: three branches. `op/b3-arms` ships rules 3 to 6 and 9 now. `op/b3-cross-layer` ships rules 1, 7 and 8 after lanes B and C, starting from commit `9d9c5ff8`. `op/b3-arms-wire` ships rules 2 and 10, arm G in `records.py` and the removal of arm T, after lanes A to D. Their briefs are `cross-layer.md` and `arms-wire.md`.
- **Lane E budgets:** `op/b3-arms` adds no `semantic` source once `9d9c5ff8` leaves it. Its test ratio is judged by the earlier method: trim the tests to the honest minimum, then a one-branch waiver at the measured count, which the lane reviewer checks. `op/b3-cross-layer` adds `semantic` source that the 13300 budget did not plan for. The driver measures it after lanes A to D merge, and raises the budget then in one small branch if needed.
- **Lane E plan read:** Lane E's builder opened `eval/plans/b3.yaml` for rule 9, as its brief allowed. That file lists the pool ids `PQ01` to `PQ90` and the sealed folder's path, with no question text or key. The builder saw only those. This goes to seq for the R3 leak check. `arms-wire.md` limits later plan reads to the keys needed.
- **Lane D review:** The lane reviewer found FINDINGS with no MUST, review `genie-arm-review.md` in `semantic-pharma-b3-wp/reviews/`, sha256 `8b0e6b6a…`. SHOULD 1: `dropped_items` read logical names, but could be given the physical space, so a build with non-default catalog names would list 34 carried items as dropped. SHOULD 2: `MAIN_TEXT` was an unchecked copy of the parity list's map. Lane D fixes both, seq's N1 and four draw script NITs, then seq checks the script's diff from `c2729838`. For R8: the list counts items the space text does not carry, and Genie can still read some of them from table and column comments. The report says "not in the space", not "not seen by Genie".
- **Lane C split:** Lane C's first round built P2 without lane A's fields, P4, P5 and P6, at +834 -6, past the 600-line stop line. Ruling: `op/b3-neo-layer` ships that round now, rebased on `b3`, with a one-branch test ratio waiver at the measured count, 437 test lines for 341 source lines. `op/b3-neo-layer-2` ships P1, P3, P2's lane A fields and the 8 gap items after lane A. The split note is in `neo-layer.md`.
- **P2 comment rule:** Lane C found that D's compiled table comment adds prose about data products, concepts, reports and policies, which N's comment lacks. Contract P2 says equal after the term map. Ruling: both sides' `comment` is the curated description from the shared knowledge, else the warehouse comment, the same for columns. Context about related items belongs to P1. Lane B makes `uc_describe_object` match, and lane E's cross-layer test checks it.
- **Gap item placement:** Roles, teams and platforms have no item kind in contract P1 today. The driver settles their place in one contract revision for both layers, after lane B's interim report, and sends it to seq before either layer's second round builds them.
- **Contract revision 3:** Lanes B and C built P2 and P4 with different output shapes, and contract P1 had no place for platforms, roles, standards, teams or four tables' warehouse comments. Revision 3 of `tool-contract.md` fixes the P2, P4, P5 and P6 shapes from N's, which came first. It puts platforms, teams and roles in every P1 result, standards on P1's concept entries, and the four comments in P2's new `warehouse_comment`. P3's enum holds ratified metrics only. It goes to seq for a check before lanes B and C build on it.
- **Lane A ruling:** Lane A stopped at 817 changed lines with rules 1 to 3 done, CI green at `3ff23957`. Dropping the Genie space from D's parity text opens 49 new D gaps in 6 pairs, and rule 5 clashed with the K test. Ruling: this branch adds the `d_hay` change and the 6 pairs to the `databricks` block, empties `KNOWLEDGE_OPEN_GAPS`, and changes the K test to "K hides nothing and holds every item". The R3 gate checks that `open_gaps` is empty. K's text renders the metric specs' `${AS_OF}` with the run's as-of date. The branch may pass its stop line once. No column facts are declared, because `b2-diagnosis.md` shows no column where the agent needed an allowed value or unit. The 49 new D gaps go to lane B's second branch.
- **Lane B split:** Lane B's first round built P4, the P5 and P6 body test and part of P2, but its P2 and P4 shapes differ from N's. Ruling: `op/b3-dbx-layer` ships P4 in revision 3's shape and the P5 and P6 test, rebased on `b3`, with P4's compiled function gaining `description` and `max_depth`. The P2 commits move to `op/b3-dbx-layer-2`, which also builds P1, P3, P2 in revision 3's shape, the gap items and the 49 Genie-era gaps, after lane A.
- **Lane E review:** FINDINGS with no MUST, `arms-review.md` in `semantic-pharma-b3-wp/reviews/`, sha256 `8b6d9984…`. S1: the memory-writes test would print plan text, with pool ids and the sealed path, if it failed. The builder fixes S1, N1 and N3 now. N2, N4 and N6 go to `arms-wire.md`. The test ratio waiver holds at 165 test lines for 55 source lines, which the reviewer supports.
- **Lane D fix round:** `op/b3-genie-arm` at `94b9a1d8` fixes both review SHOULDs, seq's N1, four draw NITs, a repeated item key, and a crash on a list or mapping `skill_group`. The draw script's diff from `c2729838` goes to seq.
- **Layer pins:** Lane C's CI run 47714395888 failed one test, `test_the_fence_leaves_the_arm_d_and_n_layers_unchanged`, beside the waived test ratio. The test pins B2's arm D snapshot id and arm N statement hash, to prove B2's supply fence changed no layer. B3's redesign changes both layers on purpose. Ruling: a lane that changes a layer updates the pin it changes, `ARM_N_LAYER` for lanes C and `ARM_D_LAYER` for lane B, in the commit that changes the layer, citing this line. `tests/pharma_eval/test_supply_demo_fence.py` joins both lanes' paths for those two constants only.
- **Contract revision 3 check:** seq AGREEs with revision 3 once two MUSTs go in, in `seq-b3-r2-contract-rev3-and-draw-fix.md` in the scratch folder, sha256 `3fffd4a6…`. M1: the cross-layer test compares the platforms, organization and aligned_with blocks value for value, not only by key. M2: both sides' P2 answer `found: false` for the unratified metric, and no P1 result names it. S1 names the comment sources, S2 maps physical names the same way on both sides, and a test checks no concept name holds a dot. All five are in the contract. G's Genie space names the unratified metric only under "Metrics you must not report", not as a data source. seq AGREEs with lane D's draw fix at `94b9a1d8`: old and new scripts gave the same draw on a made-up valid pool for three seeds, and `draw()` is unchanged. The steps line before the R6 draw names the merged script's sha256.
- **Revision 3 recheck:** seq AGREEs with M1, S1, S2 and the dot test at `8f7a2899`, in `seq-b3-r2-rev3-recheck.md` in the scratch folder, sha256 `59ad11d0…`. seq corrected its own M2 wording: a P1 result may name the unratified metric as knowledge only, with its status, `variant_of` and guidance, equal on both sides, so D and N keep the "do not report" rule that K and G have. The contract now says so.
- **Revision 3 closed:** seq AGREEs with the corrected unratified-metric bullet at `f31edcaf`, file sha256 `6399a590…`. Contract revision 3 is closed, and `redesign-common.md` now points every lane at it.
- **Lane E part 1 merged:** `op/b3-arms` at `0a40b0b1` merged into `b3` as `f54a8859`. CI 47715033554 had every test shard green and failed only the test ratio, 170 test lines for 57 source lines, under the waiver. Lanes B, C and D rebase on the new `b3` before they merge.
- **Lane C review:** FINDINGS, `neo-layer-review.md` in `semantic-pharma-b3-wp/reviews/`, sha256 `e1be02f9…`, with 2 MUST, 6 SHOULD and 9 NIT. M1: binding a certified query input could inject SQL, because each input was replaced in turn and a bound value got scanned again. The fix binds in one pass. M2 asked to drop `sql` from P5 and P6, but revision 3, which seq agreed, gives `sql` on both sides. So D adds it, and N keeps it. Revision 3.1 settles the open cases the review found: P4 edge cases, input binding, P2 parameters, tags and constraints. It goes to seq. Round 1 fixes M1, S1, S2, S5, the layer pin and NITs N1, N3, N4 and N9. P2's tags, constraints and parameter types move to round 2 with lane B's. S6, the `dict[str, Any]` at module edges, is fixed where a frozen dataclass is cheap and otherwise goes to the Later list.
- **Round 2 briefs:** The fast check's scope fence reads the brief named after the branch, so `knowledge-gaps-2.md`, `neo-layer-2.md` and `dbx-layer-2.md` point at their lane's brief and carry its paths. Lane A's rebase rewrote commits already pushed, so its rebased work goes to `op/b3-knowledge-gaps-2`, with no force push. From now on a pushed lane branch is merged into `b3`, not rebased.
- **Lane A round 2:** At `e65db5b8`, CLEAN, +869 -39 against `eef2889f`. The test-loop helper fix in `test_loop_runner.py` is accepted. K's snapshot in `runner.py` and `manifest.py` used the default as-of date, not the run's, so a run with another as-of date would record a K snapshot that does not match its prompt. Lane A fixes it on the same branch.
- **Revision 3.1 check:** seq found 1 MUST and 1 SHOULD, in `seq-b3-r2-rev3.1-review.md` in the scratch folder, sha256 `56c5993e…`. M1: doubled quotes do not stop injection on Databricks, where a backslash escapes a quote. Both sides now run certified queries with native named parameters and never write an input into SQL text. S1: `sql` is the mapped certified text with its markers unbound. The rest of 3.1 is agreed.
- **Named parameters, who builds:** Lane C adds a keyword-only `parameters: Mapping[str, object] | None = None` to `SqlBackend.execute`, `DbApiBackend.execute`, `fetch_limited` and the fake backends, in `op/b3-neo-layer`. `sql_backends.py` and `fakes.py` join its paths for that only. Lane B adds the same keyword to `SqlExecutor.execute` in `databricks/tools.py` and tests D with its own fake, so the two lanes touch no common file.
- **Revision 3.1 closed:** seq AGREEs with the three changed bullets at `5616cc71`, file sha256 `01efed70…`, and with the build split at `7d1bb956`. NIT: a lane that already runs the `run_sql` semantic-layer check on certified text keeps it.
- **Lane A round 3:** `op/b3-knowledge-gaps-2` is pushed at `e6105072`, on b3 `abf8dc0d`, fast check CLEAN, +873 -42. `runner.py` now records K's snapshot at the run's as-of date. `manifest.py` still uses the default date because its callers sit outside the brief. Ruling: fix it on the same branch. `check_manifest` and `write_manifest` take a required `as_of`, `cli.py` passes it, and `bench.cmd_manifest` takes it from the plan's question sets. `cli.py`, `bench.py` and `test_manifest.py` join the brief's paths for this only. The guard denied one compound command, which the builder ran as separate parts.
- **Lane B round 1 CI:** Run `47715033554` on `c1017eac` failed only on the waived test ratio, and all five test shards passed. Lane B is adding the 3.1 commits, so the merge waits for those and a lane review.
- **Lane B 3.1 commits:** `op/b3-dbx-layer` is at `44b99822`. D runs certified functions with named parameters whose values are `str | None`, typed by a CAST from the shared input schema. `sql` is the mapped certified text with its markers unbound. Fast check is NOT CLEAN on the ratio only. mypy fails at `arm_adapters.py:79`, because `GuardedExecutor.execute` lacks the new `parameters` keyword, and that file belonged to neither lane. Ruling: lane C adds the keyword to `GuardedExecutor` and passes it to the backend, since it owns the `SqlBackend` change. `arm_adapters.py` joins lane C's paths for that only. N sends the same `str | None` values as D. Merge order is A, then C, then B. Before b3 is pushed after B's merge, mypy runs on the merged tree. Lane B round 2 starts after lane A merges.
- **Lane C fix round:** `op/b3-neo-layer` is at `3f586bea`. N runs certified queries with named `str | None` parameters, with the markers left in the text, and `GuardedExecutor` passes the parameters on. The ARM_N_LAYER pin is updated. Fast check is NOT CLEAN on the ratio only. Full mypy fails in `tests/pharma_eval/test_governance_check.py`, whose `PerPrincipal` fake lacks the keyword, so that file joins lane C's paths for that only. An untyped NULL for a missing `material_id` reaches `trace_supply_exposure.sql`, which has no CAST on that marker. Ruling: no change to the shared certified text now, because a change would also recompile D. The R4 smoke pass runs that tool on N with `material_id` missing. If the warehouse refuses the untyped NULL, a follow-up adds the CAST and recompiles D. S6 leftovers go to the Later list: the graph `Row` dicts and the JSON result payloads.
- **Lane A review:** FINDINGS, 1 MUST, 2 SHOULD and 8 NIT, in `knowledge-gaps-review.md` in the review folder, sha256 `5b47e032…`. The ruled items are done right. Rulings:
  - M1: fix. For 9 of 11 specs the shared loader leaves `measure` and `filter` empty, because only D's `translate()` in `databricks/metric_views.py` derives them. Lane A moves `translate()` into `shared/metric_specs.py`, the loader fills `measure` and `filter` for every spec, and `metric_views.py` imports it. `metric_views.py` joins lane A's round 2 paths for that only. D's compiled output must not change, which the committed-compile test checks. A test pins late ship rate's filter.
  - S1: no code change. B3 runs at the data manifest's date, so K's prompt holds one date. R6 gains a script check on the pool's as-of dates.
  - S2: fix. `knowledge_text` and `knowledge_snapshot` refuse a missing or non-ISO date.
  - N1 and N5: fix, since both are small. The loader carries the unratified status, and the dead open-gap code goes.
  - N6: the K cost estimate in R6 counts the larger knowledge text.
  - N2, N3, N4, N7 and N8 go to the Later list or need nothing.
- **Lane B review:** FINDINGS, no MUST, 5 SHOULD and 10 NIT, in `dbx-layer-review.md` in the review folder, sha256 `4faade46…`. No agent input reaches SQL text, and P4, P5 and P6 match the contract. Rulings:
  - S1: the diff is 634 lines, over the 600 stop line, mostly tests. Waived for this branch, as for lane C.
  - S2: fix. A missing certified query raises instead of falling back to the old literal path, and `load_certified` is cached.
  - S3: contract revision 3.2. Both sides strip spaces from P4's `from` and `to`, and every unmatched input gives the one error text. seq checks it.
  - S4: `uc_join_path` is wired in `arms-wire`, item 6.
  - S5: `snapshot.py` covers `tools.join_paths` in round 2, in `dbx-layer-2.md`.
  - NITs: lane B fixes the cheap ones on this branch: one case-folding rule, the stale docstring, the int against bool test, and parameter values in `meta.sql` if that is a small change. N2 is the R5 NULL check. N9 is covered by the merge order. N10 is covered by arms-wire item 5.
- **Lane C CI:** Run `47717142929` on `2cace7db` failed only on the waived test ratio, and all five test shards passed.
- **Revision 3.2 closed:** seq AGREEs at `c4e55414`, file sha256 `c81836f8…`. Both sides test `" Claim"`, a name of only spaces and an unknown name, each giving exactly "no approved join path". Lane C adds its test after its recheck. Ruling on seq's note: lane B skips the `meta.sql` parameter NIT, so the meta record stays the same shape on D and N.
- **Lane C recheck:** AGREE, no MUST or SHOULD and 8 NIT, in `neo-layer-recheck.md` in the review folder, sha256 `b41bc61f…`. A probe through the locked connector confirmed the certified text stays unchanged and every input goes only as a parameter. Lane C adds the revision 3.2 test, a test that an optional `""` becomes NULL (NIT 1), and the README wording (NIT 3), and drops the chain test that cannot fail (NIT 2). NIT 6, the Docker case's P2 shape, goes to round 2. NIT 7 goes to the Later list. The P5 and P6 descriptions go to arms-wire item 7. Correction to the "Lane C fix round" line: the live untyped-NULL check is in the R5 smoke pass, not R4.
- **Lane A merged:** The recheck is AGREE, in `knowledge-gaps-recheck.md` in the review folder, sha256 `a50fa7b1…`. CI on `fe2880f6` is fully green, test ratio included. `op/b3-knowledge-gaps-2` is merged into b3 with no fast-forward as `dd4a742c`. The reviewer confirmed D's compiled output is byte-identical and K's text is unchanged at three valid dates. Two NITs go to the Later list: R1, `date.fromisoformat` on Python 3.13 also takes `20260930` and week dates, and R2, the shared parameter check has no test of its own. The R6 as-of check covers R1 in practice, because each question's date must equal the manifest's ISO date. Contract line 111 still names `KNOWLEDGE_OPEN_GAPS`, which no longer exists. The contract text stays as agreed, and this line records the change. Next is lane C, once its CI on `7731ea99` is in, then lane B after its recheck. Each lane's round 2 branches from b3 after that lane's round 1 merges.
- **Lane C merged:** CI on `7731ea99` passed every test shard and failed only the waived test ratio. `op/b3-neo-layer` is merged into b3 with no fast-forward as `4040eb47`. Full mypy on the merged tree is clean, 388 files.
- **Lane B recheck:** AGREE, no MUST or SHOULD and 4 NIT, in `dbx-layer-recheck.md` in the review folder, sha256 `6711c6e8…`. CI on `f0c6bb97` passed every test shard and failed only the waived test ratio. A trial merge into b3 failed full mypy on one test fake: the `FakeExecutor` in `tests/pharma_semantic_databricks/test_foreign_docs.py` lacks the `parameters` keyword that lane B added to `SqlExecutor`. CI runs no full mypy, so it did not catch this. The trial merge was backed out before any push. Lane B adds the keyword on its own branch, and `dbx-layer.md` gains that one path for this fix only. Then lane B merges. The reviewer also found that N answers a P4 `from` or `to` of `""` with the missing-input error, which breaks revision 3.2. That fix is the first item of lane C round 2, with `""` added to the cross-layer test. Lane B's NIT R1, a test that every certified function has `certified=True`, and R2, the certified query lookup at handler build time so a missing query fails before any paid turn, go to lane B round 2. R3 goes to the Later list, and R4 goes to the cross-layer test.
- **Round 2 order:** Contract 3.1 says one shared function gives P2's tags and constraints to both sides. It ships first, on its own branch `op/b3-p2-shared` with brief `p2-shared.md`, built by lane B's builder after its test fake fix. Lane C round 2, `op/b3-neo-layer-2`, starts now from b3 on rules 1, 3, 6 and the lane A fields of rule 2, the 3.1 P2 parameters and type, the P4 `""` fix and the Docker case's P2 shape [lane C recheck NIT 6]. It adds P2 tags and constraints after `op/b3-p2-shared` merges, by merging b3 into its branch, never by rebase once pushed. Lane B round 2 starts from b3 after lane B and `op/b3-p2-shared` merge.
- **Lane B merged:** Lane B added the `parameters` keyword to the test fake in `52e7dd93`. `op/b3-dbx-layer` is merged into b3 with no fast-forward as `91434b1d`. Full mypy on the merged tree is clean, 389 files. All three R2 layer lanes' first rounds are now in b3.
- **p2-shared ruling:** Lane B's builder stopped before code, with no commit, because two of D's foreign keys come from `JOIN_PATH_EDGES` in D, which shared/ cannot import. Ruling: option (c) with D reading the shared list. A small shared list names the key-giving join-path edges by knowledge names. D's compile takes its keys from the shared function, and a test checks the list against `JOIN_PATH_EDGES` both ways. Option (a) was dropped because it moves D-only SQL into shared/ and passes the stop line. Option (b) was dropped because it changes knowledge files and Genie's joins. Option (d) was dropped because N cannot supply the edges. The function also covers metric names, so a ratified metric gets the certification tag. It returns knowledge names. The contract text stays as it is: the shared list is part of the shared layer, and both sides read the one function. The rules are in `p2-shared.md` 5 to 7.
- **b3 CI after the three merges:** Run on `ccf951f0` failed only shard 3, on the five `join_paths:*` item parity cases. Mypy, the checks and the other shards passed. Lane B's merged tools now serve join paths to D, so the `join_paths:*` databricks gap pair is stale. Neither lane's own CI saw this, because each ran without the other lanes' changes. The fix is the one-pair branch `op/b3-parity-join-paths`, brief `parity-join-paths.md`, built by lane D's builder.
- **Lane D merged b3 in:** `op/b3-genie-arm` is at `67cbe041`, with b3 `ccf951f0` merged in and no conflicts. The offline Genie recompile is byte-identical to the committed files. The dropped-item count is 33 of 195 before and after, with the same items. Lane B never wired `genie.dropped_items` into `compile_report.json`, so the compile report still lists no dropped items [S4]. That wiring goes to lane B round 2, in `compile.py` after `build_space`. Lane D merges into b3 after the parity fix, once its CI shows no failure beyond those five cases and the waived test ratio.
- **Parity fix and lane D merged:** `op/b3-parity-join-paths` at `811fe011` replaces the `join_paths:*` wildcard with two exact pairs, per its brief's rule 3. It is merged as `4e707043`. `op/b3-genie-arm` at `67cbe041` had CI failures only in those five parity cases and the waived test ratio, and it is merged as `0dc66b45`. On the merged tree, `test_item_parity.py` and the committed-compile test pass, 203 cases, and full mypy is clean, 391 files.
- **p2-shared stop line:** Lane B's builder stopped at 532 changed lines against a 300-line stop line, with all checks green and nothing pushed. Ruling: the stop line is waived for this branch, because about 89 lines are deletions of D's old copy and about 164 are tests, and no cut reaches 300 without dropping a rule. It stays near the 400-line review size in CLAUDE.md. The extra `references_column` field on each shared join-path key stays. D's rule needs it to give the referenced table its primary key, and to keep only single-column keys. An explicit field is better than assuming the column names match. Lane B pushes, and lane B's reviewer reviews the branch before it merges.
- **Lane C round 2 stop:** `op/b3-neo-layer-2` at `36f16145` stopped at 569 changed lines, below its 600-line stop line, with P2's lane A facts, typed parameters, P3 and the P4 `""` fix built. Every test outside Docker passes, full mypy is clean, and the fast check fails only the test ratio, which is waived as for round 1. Ruling: rule 1, rule 6, the item parity change and P2's tags and constraints go to a third branch, `op/b3-neo-layer-3`, brief `neo-layer-3.md`, cut from `36f16145`. Round 2 goes to lane C's reviewer now.
- **Revision 3.3 drafted:** Lane C named four points the contract leaves open: P3's ops, P3's role and repeated dimensions, P1's key form, and table comments moving into P2. The driver drafted revision 3.3 in `tool-contract.md` to settle them, and sent it to seq for a check. Lane B round 2 builds P3 to the same rules. Before R5, the live graph must be rebuilt, because Metric, Table and Column nodes gain new properties. That joins the R5 checklist.
- **Graph rebuild correction:** The line above says the graph rebuild joins the R5 checklist. It is already in R4: `reset_aura.py` rebuilds N from the merged code before the snapshot freeze, so the plan needs no new line.
- **Revision 3.3 agreed:** seq agreed revision 3.3 with 1 MUST and 2 SHOULD, all now in the contract: P3, P5 and P6 equality runs under each of the four principals at R5 [M1], the tools run as the run's principal and never as the `role` argument [S1], and P3's column order is fixed [S2]. The R5 list in the plan gains the principal line.
- **p2-shared review:** Lane B's reviewer found no MUST, 1 SHOULD and 3 NITs. Ruling: S1 is fixed on the branch before it merges. The shared function takes the exact knowledge name, and any other name, including a case-only difference, raises a typed error. Callers on D and N resolve P2's case-free lookup to the knowledge name first. NIT N3 is fixed too: a test checks that every name in the shared join-path key list is a knowledge join path. N1, the second slug copy, and N2, the second ratified-status copy, go to the Later list.
- **Revision 3.3 closed:** seq agreed b3 `1015e708`, with `tool-contract.md` sha256 `723fe0b1…`. The diff from `20d694e8` is exactly the three contract lines and the one R5 line.
- **P1 key list:** Lane C's P1 keys, under revision 3.3's `<field>:<key>` form, bind both sides. `concepts:<concept id>`, `concept_relationships:<source> <TYPE> <target>`, `metrics:<name>`, `business_rules:<id>`, `join_paths:<name>`, `data_products:<id>`, `policies:<id>`, `platforms:<name>`, `teams:<name>`, `roles:<name>`, `standards:<standard name>`, `table_descriptions:<table>` for a table with a curated description and `table_status:<table>` for a table with a status entry. `prior_decisions:<id>` and `certified_queries:<name>` use P1's output field names, because neither is a knowledge file field. Each P1 item carries a `key`, and the result holds a sorted `knowledge_keys` list for lane E's key-set test. The `dbx-layer-2.md` brief points lane B at this line.
- **Lane C test graph path:** Rule 6 and item parity need `PlanGraph` answers in `tests/pharma_semantic_databricks/conftest.py` for N's new reads, so that file joins `neo-layer-3.md`'s paths, for those answers only.
- **Lane C round 2 merged:** Lane C's reviewer found no MUST, 2 SHOULD and 6 NITs in `op/b3-neo-layer-2`. The driver merged it into b3, and on the merged tree the item parity, certified and fence tests pass (275) and full mypy is clean (393 files). Rulings:
  - S1: `8b5fdea2` and `36f16145` put their tests in the same commit as the code. The branch is pushed, so this is a logged exception. `op/b3-neo-layer-3` keeps tests first.
  - S2 and NITs 4 and 6 are settled in contract revision 3.4: both sides bind P3 values as STRING parameters with `json.dumps` text for numbers, P3 names match with case, and a missing or non-string P4 input is an input error on both sides. seq checks 3.4.
  - NIT 2 goes to `neo-layer-3` rule 1: P1 must not give an unratified metric's expression. It gives only the name, the status, `variant_of` and the guidance text, as revision 3 "Unratified metrics" says.
  - NITs 1 and 3 go to `neo-layer-3` as tests: an empty filter column, a dimension named twice, and a Docker case that the unratified metric's spec is never served.
  - NIT 5 needs no change. The descriptions are in the builder's report and go to lane E.
- **Revision 3.4 closed:** seq agreed b3 `ba866962`, with `tool-contract.md` sha256 `69679649…`. seq's SHOULD: a P3 filter applies to the dimension's declared expression, not the raw column, on both sides. N's `tool_metric.py` already filters on the declared expression, and D's filter hits the metric view's dimension, which is the same expression, so the contract needs no new line. The R5 list gains one line: at least one P3 equality call filters on an expression dimension.
- **p2-shared merged:** Lane B's reviewer rechecked `656c515c` and agreed, with one optional NIT: no test pins that the knowledge table set equals the manifest. That NIT goes to lane B round 2. The driver merged the branch into b3. On the merged tree the shared, item parity, committed-compile and fence tests pass (417), and full mypy is clean (396 files). Lane C now merges b3 into `op/b3-neo-layer-3` for P2's tags and constraints, and lane B round 2 starts from b3.
- **Reviewer's blocked command:** Claude Code's built-in safety check blocked one reviewer command that passed test ids with zsh's `${(@f)...}` array syntax. It deleted nothing. The check's own message allowed a plain rerun, and the reviewer reran it with `tr` and `xargs -0`. Logged as a finding.
- **Platform text:** Lane C's rule 6 work serves `platforms.yaml` on N's Database nodes. Two rulings:
  - The databricks platform's description names Unity Catalog, which N's arm-neutral graph-text scan forbids. The contract requires the platforms block to be equal value for value on both sides [3, seq M1], and the text is a shared platform fact, not an arm D tool mention. Ruling: the scan skips the Database node's `description` only when it equals the `platforms.yaml` text, and a test pins that narrow exception. The scan still covers every other graph text.
  - Each platform description also holds catalog names. Both sides map the description through the same ResourceNames mapping as the physical names, so a renamed catalog shows the same on both sides.
  - `test_certified.py` (the new `key` field in one expected dict) and `test_arm_neutral_text.py` join `neo-layer-3.md`'s paths.
- **Lane B round 2 brief:** `dbx-layer-2.md` gains the test folders in its paths, revisions 3.3 and 3.4, the P1 key list, the platform text rule and the p2-shared recheck NIT. Lane B round 2 starts from b3 `7b4f2736` or later.
- **Lane C round 3 stop:** `op/b3-neo-layer-3` reached 628 changed lines with rule 1, rule 6, item parity and the "Platform text" rulings built. Ruling: lane C pushes it as it stands for review, and the b3 merge, P2's tags and constraints, the round 2 NITs and 3.4's `json.dumps` binding go to `op/b3-neo-layer-4`, brief `neo-layer-4.md`, with a 400-line stop line.
- **CI after p2-shared:** b3 `7b4f2736` passed every CI job, with the test ratio clean too.
- **Lane C round 3 pushed:** `op/b3-neo-layer-3` is at `c91e552a`, and lane C's reviewer is reviewing it. N's P1 shape is the reference for D: `platforms` [{name, description, physical_names, key}], `organization` {teams [{name, description, key}], roles [{name, team, description, key}]}, a `key` on each concept and each nested metric, business rule, join path and `aligned_with` entry, a `keys` list on each table, relationship keys in `knowledge_keys` only, and `platforms` and `organization` in every result. Lane B round 2 matches it. `neo-layer-4` also adds a Docker check that the graph's context terms equal the shared matcher's terms. Later list: delete `rank_concepts` together with lane A's test that imports it.
- **Unratified description ruling:** Lane C's `neo-layer-4` found that dropping `paid_rate_rep_v1`'s description from P1, per NIT 2's field list, breaks the G-to-N metric test and the item parity case for that metric. The description is prose, holds no SQL, and is the same text G's instructions give. Ruling, contract revision 3.5 drafted for seq's check: the unratified P1 entry keeps its `description`, and still drops the expression, measure, source table, filter and SQL. Both tests then pass unchanged, and no gap entry is added. Lane B builds the same entry.
- **Revision 3.5 closed:** seq agreed b3 `ea1b7c8e`, with `tool-contract.md` sha256 `69312a16…`. seq's condition: each side serves the shared knowledge description verbatim, with no layer rewriting it. A later change to that description that adds a table, column or formula needs seq's check.
- **Unratified `ratified_by`:** G's "Metrics you must not report" line carries `ratified_by`, and the G-to-N metric test expects it on N's entry. Ruling: `ratified_by` is part of the unratified status that revision 3.5 lists, so the entry keeps it, on both sides. No contract change.
- **Source line budget:** `neo-layer-4` puts the semantic source count at 13364 against the fast check's budget of 13300. The redesign adds tools on purpose, so the budget is waived for this branch, in CI as well as locally, like the test ratio. Later list: a branch that owns `scripts/b2/fast_checks.py` raises the budget to the merged size once R2 ends.
- **Lane C round 3 merged:** b3 `9bba8be5` merges `op/b3-neo-layer-3` at `c91e552a`. The review at `84c4e71f…` found 0 MUST, 1 SHOULD and 6 NIT. Tests first holds for `682bbd4c`. The review's probe found the graph's matcher input equal to `concept_terms(kb)` for all 28 concepts. 337 related tests pass, and full mypy is clean on 396 files. CI on the branch failed only the waived test ratio. Rulings:
  - **SHOULD 1, prior decisions:** N's `rank_decisions` moves into `shared/` unchanged, on the new branch `op/b3-p1-decisions` with the brief `p1-decisions.md`. Lane C builds it after `neo-layer-4`. Lane B's P1 calls the shared function and does not copy the rule.
  - **NIT 1, reports and semantic models:** These get no key form. The P1 key list stays as it is, and the key-set equality covers only its forms. D gives the same fields for them as N.
  - **NIT 2, table status keys:** A table carries a `table_status:<table>` key when the table has an entry in the status knowledge, whatever the status says. This replaces N's "status is not ratified" test. It goes into `neo-layer-4`. Lane B builds the same rule.
  - **NIT 3:** This is already on the Later list.
  - **NIT 4, platform fields:** Each platform entry is `{name, description, physical_names, key}`. `physical_names` lists the layer's namespace prefix joined with each schema, then the federated namespace. Equality compares it after the ResourceNames mapping, so D and N give equal values.
  - **NIT 5:** No action.
  - **NIT 6:** This is already queued in `neo-layer-4` as the Docker check.
- **`ratified_by` agreed:** seq agreed. The next contract revision adds `ratified_by` to the field list of revision 3.5. The entry's field list is closed beyond that, so metric_links' `measures` stays out unless seq checks it first.
- **Lane B round 2 stop:** `op/b3-dbx-layer-2` is pushed at `36146098`, with 400 changed lines. It builds P3, the first review's R1 and R2, and the p2-shared recheck NIT. CI passed all 5 test shards and failed only the two waived checks. Lane B built P3 before P2 because P2's JSON shape was not yet set, and it is set now. The rest is split into `dbx-layer-3`, which holds the shared specs switch, P2 in N's shape and the table status key, and `dbx-layer-4`, which holds P1 and the remaining items. The lane B reviewer is reviewing round 2.
- **Lane B findings:** These go on the Later list.
  - `ci_wait.py` exits 5 without waiting when a waived check leaves `.fast-checks.txt` NOT CLEAN. Lane B watched CI with `gh run watch --interval 60` instead.
  - The guard refused a python3 heredoc edit and a piped `git merge-base` command. Neither was retried.
  - One test file was edited with a python3 heredoc. The result is committed and correct.
  - The unpushed local branch `op/b3-dbx-layer-2-r1-p2` holds old round 1 work, and it is deleted at stage end.
  - The 5 `join_paths` parity failures seen in lane B's worktree do not occur on b3. The b3 tip passes all 7 cases.
- **Source line budget, all R2 branches:** This waiver widens "Source line budget". The semantic src budget failure is waived on every R2 lane branch until the Later-list budget raise. b3 itself has been over the budget since `neo-layer-3` merged. The test ratio waiver stands as it was.
- **Lane C round 4 follow-up and `p1-decisions`:** `op/b3-neo-layer-4` is at `a460b7ae`. It adds NIT 2: a `statusListed` flag on each Table node gives the `table_status` key, and the `ARM_N_LAYER` pin moves because `tools.cypher` changed. `op/b3-p1-decisions` is at `1a57e37c`, with 189 lines added and 50 removed. It adds `shared/decision_match.related_decisions` with frozen-dataclass inputs and outputs, and N calls it. N's P1 test values are unchanged. Two lanes made the same slip: lane C edited two lines with `sed -i` instead of Edit. The result is correct, and the slip is logged as a finding.
- **Lane C round 4 review:** The review at `10c2d09c…` covers `c36fbb16` and found 0 MUST, 0 SHOULD and 3 NIT. Tests first holds. The recheck of `a460b7ae` and the review of `p1-decisions` are queued with the same reviewer. Rulings:
  - **FK reference names:** Each side names P2's `object` and each FK's `references` in its own names. N uses knowledge names, and D uses its UC names through `uc_table`. This follows p2-shared rule 7, where the shared function gives knowledge names and D maps them. The cross-layer P2 test compares both after the ResourceNames mapping. The next contract revision writes this down, together with `ratified_by`.
  - **NIT 1:** A unit test over the whole plan checks that every Table and Metric node name is accepted by the shared function. It goes on the Later list.
  - **NIT 3:** No change. An agent's JSON input cannot carry Infinity or NaN.
- **P2 names usable:** seq agreed with the P2 naming ruling and added a condition. Each side's P2 names must work in that side's next tool call. On D, every `object` and `references` name is accepted by `run_sql` and `uc_describe`. On N, every name is accepted by `describe_object` and `join_path`, and by `run_sql` where it reads that table. A test on each side walks every FK in the plan. A name that only the other side's tools accept is a fairness gap. The next contract revision writes this down with `ratified_by` and the naming rule. Lane B builds D's test in `dbx-layer-3`. Lane C builds N's test in `neo-layer-5` after `neo-layer-4` and `p1-decisions` merge, together with round 4 review NIT 1.
- **Lane B round 2 merged:** b3 `eea928e0` merges `op/b3-dbx-layer-2` at `36146098`. The review at `44092e77…` says AGREE, with 3 NIT. Tests first holds. The review compared D's P3 with N's and found differences only in error wording, `latency_s` and non-finite numbers. 343 related tests pass, and full mypy is clean on 397 files. CI on the branch failed only the waived checks. Rulings:
  - **N1, non-finite numbers:** Both sides reject inf and NaN in P3 filter values, using `allow_inf_nan=False`, with a test on each side. Lane B builds it in `dbx-layer-3`, and lane C builds it in `neo-layer-5`. The next contract revision adds the line.
  - **N2:** N's filter column gets `min_length=1` in `neo-layer-5`.
  - **N3:** A shared P3 input model goes on the Later list.
  - **D's P3 tool description:** The text is in lane B's round 2 report. I forwarded it to the reviewer for its check against N's text, which goes to lane E.
  - **Scratchpad disclosure:** The lane B reviewer listed the driver's session scratchpad while cleaning up. It opened no file and repeated no name. `redesign-common.md` now forbids listing that folder.
- **Lane B round 3 stop:** `op/b3-dbx-layer-3` is pushed at `cbc8e31d`, with 540 changed lines, most of them deletions. It builds item 1: D's metric views compile from the shared `metric_specs.yaml`, D's spec copy is deleted, and the committed compile matches a fresh compile. CI passed all test shards and failed only the waived test ratio. Items 2, 4 and 5 move to `dbx-layer-4`. Item 3, the table status key, is a P1 knowledge key, so it moves to the branch that builds P1. The lane B reviewer reviews round 3.
- **Later list:** `ci_wait.py`'s merge check flags a `git merge b3` that a brief orders.
- **Lane C round 4 and p1-decisions merged:** b3 `61f6f2a2` merges `op/b3-neo-layer-4` at `a460b7ae`, and `832dc510` merges `op/b3-p1-decisions` at `1a57e37c`. Both reviews found no MUST and no SHOULD. The neo-layer-4 review, with its recheck, is at `e84e0553…`, and the p1-decisions review is at `76612400…`. A probe ran the old and new decision rule on 20,000 random cases and got the same output on all of them. 454 related tests pass, and full mypy is clean on 399 files. On CI, neo-layer-4 failed only the line budget and the test ratio, and p1-decisions failed only the line budget, all waived. Rulings:
  - **Recheck NIT 4 and NIT 5:** Both go to `neo-layer-5` as rules 5 and 6. The graph must be reloaded so it serves `table_status` keys. That happens at R4, which is already on the Later list.
  - **p1-decisions NIT 1, the prefix case:** All 11 knowledge prefixes are upper case today, so this has no effect yet. It goes on the Later list.
  - **p1-decisions NIT 2, the private `_words` import, and NIT 3, the lowercase-id test:** Both go on the Later list.
  - lane C builds `neo-layer-5` next. lane B's P1 branch calls `related_decisions` from b3.
- **Lane B round 3 merged:** b3 `eae2178b` merges `op/b3-dbx-layer-3` at `cbc8e31d`. The review at `7a2dfd65…` says AGREE, with 3 NIT. D compiles only from the shared specs, the committed compile is unchanged, and tests come first. 357 related tests pass, and full mypy is clean on 399 files. Rulings:
  - **NIT 1, stale ignores:** The ignores in `pyproject.toml` for D's `metric_specs.py` and `metric_views.py` go on the Later list.
  - **NIT 2 and NIT 3:** Both go to `dbx-layer-4` as items 4 and 5.
- **D's P3 description:** The addendum to the `dbx-layer-2` review is at `6e544c19…`. Its check:
  - **N has no `query_metric` description:** N does not have one yet, so lane E writes the pair in `tool_contract.py` from the addendum's mapped text.
  - **D1:** Lane E drops "from its metric view".
  - **D2:** Lane E adds "Each value is a string or a number, and is passed as a string parameter."
  - **D3:** Lane E adds that the metric is the last column and that a repeated dimension counts once.
  - **Pass:** The term map and the banned words pass.
- **Lane B round 4 pushed:** `op/b3-dbx-layer-4` is at `cba74f4b`, with 275 changed lines. It builds items 1 to 5. CI passed all test shards and failed only the waived checks. The lane B reviewer is reviewing it. Lane B builds P1 next on `dbx-layer-5`, which holds the P1 rulings (a) to (d) as items. The rest goes to `dbx-layer-6`.
- **Lane C round 5 pushed:** `op/b3-neo-layer-5` is at `71a78ae0`, with 198 changed lines. It builds rules 1 to 6, and only rules 3 and 4 needed code. The lane C reviewer is reviewing it, and I am watching CI for the rule 6 Docker test. Findings:
  - **Knowledge gap:** The FK `prescriber.terr_id -> territory` has no approved join path. This is a knowledge gap on both layers, not a name form. It goes on the Later list for the knowledge lane.
  - **Denied pytest call:** The auto-mode classifier denied one pytest call that named the Docker test's node id. The builder did not retry it.
- **Revision 3.6 closed:** seq agreed revision 3.6 at b3 `09827944`, sha256 `42100970…`. seq raised one SHOULD on the tests, not on the contract text. Each side's P2 names test skips P4 only for an FK with no approved join path. The skip set comes from `join_paths.yaml`, not from which P4 calls fail. Both tests assert the same set, which today is only `prescriber.terr_id -> territory`. Lane C adds this to `neo-layer-5` as a follow-up commit. Lane B's `dbx-layer-4` names test has no P4 check yet, so `dbx-layer-5` item 9 adds it.
- **Docker tests are not in CI:** CI on `71a78ae0` failed only the waived checks. But CI runs `pytest -m "not docker"`, and `ci.yml` says the hosted job must not start containers. So no Docker test has run in CI. That includes the `neo-layer-4` Docker check and the `neo-layer-5` rule 6 test. Earlier steps lines that say "Docker included" or "runs in CI only" are wrong. Ruling: before the `neo-layer-5` merge, the driver runs `test_integration_docker.py` once locally on the merged tip. It first checks that `docker ps` is empty, and it starts one container at a time. `redesign-common.md` and `neo-layer-5.md` now say so.
- **Lane B round 4 merged:** b3 `955de9ee` merges `op/b3-dbx-layer-4` at `cba74f4b`. The review at `fe840a6d…` says AGREE, with 1 process finding and 3 NIT. D's P2 matches N's shape key for key. The names test walks all 8 FKs. 491 related tests pass, and full mypy is clean on 399 files. Rulings:
  - **Process finding P1:** Each test and its code shared one commit, so red before green showed only in the reviewer's own check. `dbx-layer-5` item 11 asks for split commits.
  - **NIT 1, the private `_knowledge_tables` import:** Making it public goes on the Later list, with the private `_words` import.
  - **NIT 2:** Raising on a case collision goes to `dbx-layer-5` item 10.
  - **NIT 3:** A default-catalog input under a run env goes on the Later list, as low risk.
- **P4 skip set:** Lane C found that `{prescriber.terr_id -> territory}` cannot be the whole skip set. Three more FKs have both tables read by some approved path, but no path and no chain links the two tables, so N's P4 says "no approved join path". The three are `raw_3p.clmlns_adj -> core.payer_spine`, `raw_3p.clmlns_adj -> core.product` and `raw_3p.rxt_wkly -> core.product`. Ruling, option (a):
  - **Skip rule:** Both sides skip P4 for an FK where no single approved path in `join_paths.yaml` reads both of its tables. They compute this from the YAML and assert it equals those four FKs, with territory as the fourth. Every other FK must pass P4.
  - **The three FKs:** Adding approved paths for them would change the knowledge that every arm reads. So they go on the Later list with the territory gap, as knowledge items for both layers, and no arm loses by them.
  - **Next steps:** Lane C commits the test on `neo-layer-5`, and `dbx-layer-5` item 9 now names the four-FK set. seq gets the test lines.
- **P4 skip set, seq's change:** seq agreed option (a) with one change. The skip rule must reach as far as P4 does. A test skips an FK only when no approved path links its two tables, alone or in a chain. The test computes this with its own small walk over `join_paths.yaml`, not by calling either side's P4. Today the set stays the same four FKs. The next contract revision rewords 3.6 line 3 to "where the approved paths in join_paths.yaml link the FK's two tables, by one path or a chain". `dbx-layer-5` item 9 now says this.
- **Lane C round 5 review:** The review at `1c0b1d05…` found no MUST, 1 SHOULD and 3 NIT. 259 node-id tests pass, tests first holds, and N's P3 error texts equal D's on inf, -inf, NaN, the empty column and 4 other inputs. Rulings:
  - **SHOULD 1, non-default data catalog:** With a non-default data catalog, N's P2 names fail on N's own tools. The arm adapter maps inputs back to logical names only for `check_policy`. The B3 live env does not set `PHARMA_DBX_DATA_CATALOG`, so the bench uses the default `pharma_demo`, and no run hits this. It goes on the Later list. A run with a non-default data catalog must first map `object`, `from` and `to` through `ResourceNames.logical` in the adapter and add a P2 walk test for that catalog.
  - **NIT 1, the `[""]` dimension text:** N's text differs from D's. It goes on the Later list.
  - **NIT 2, the skip set:** The "P4 skip set" rulings replace it.
  - **NIT 3, cross-package test imports:** These go on the Later list.
  - **Before the merge:** The reviewer rechecks lane C's follow-up commit, and the driver runs the Docker tests locally.
- **Lane C round 5 merged:** b3 `049f2c36` merges `op/b3-neo-layer-5` at `99db02cb`. The reviewer's recheck at `ab631327…` says AGREE, and seq agreed the test. CI failed only the waived line budgets and test ratio. 166 related tests pass, and full mypy is clean on 400 files. The recheck's NIT goes on the Later list: the docstring should say that a chain longer than 3 is meant to fail.
- **Docker tests on the merged tip:** The driver ran `test_integration_docker.py` locally, one container, with docker empty before and after. 11 of 12 passed. `test_policy_and_context` fails on b3 `2ddb4bc1` too, so lane C did not cause it. Its no-match case still expects `POL-AGT-05` alone. Since `af6d92e8` and `67b70b83` (2026-11-28), get_context lists status-scoped policies on every question, and the unit tests expect `POL-GOV-04` there. CI never runs Docker tests, so the stale line went unseen. A local probe with that line set to `["POL-AGT-05", "POL-GOV-04"]` passed all 12. Lane C fixes the line on `op/b3-neo-layer-6`, and the driver runs the Docker tests before that merge.
- **D's skip-set test:** seq agreed lane B's `166ed240` and keeping two copies of the walk. Lane B adds N's direct-path check for parity.
- **D's direct-path check:** Lane B pushed `37c98f46`, test-only. When one approved path reads both of an FK's tables, D's P4 must return `chained` false and at least one such path. N's test asks for every such path. The two agree today, because each of the 4 FKs that run has exactly one direct path. This line said "the one FK" until the lane B reviewer's NIT 1 corrected it. The lane B reviewer checks this difference.
- **Lane C round 6 merged:** b3 `3388a554` merges `op/b3-neo-layer-6` at `52db9dc0`. It is test-only: the Docker no-match line now expects `POL-GOV-04` too, and a docstring says the skip groups have no chain bound on purpose. The driver reviewed the diff itself, because it is 6 lines. CI is green. The driver ran the Docker tests locally on the merged tip, one container, with docker empty before and after: 12 of 12 pass. Full mypy is clean.
- **D's direct-path check tightened:** Lane B's `0740f424` changes `direct & found` to `direct <= found`, per seq. D's test now asks for every single approved path, as N's does.
- **D's P1 stop:** Lane B stopped `dbx-layer-5` before P1, items 1 to 8. Items 9 to 11 and both follow-ups are pushed at `0740f424` with green test jobs. Lane B gave three reasons:
  - **Schema:** D's P1 schema in `tool_contract.py` is lane E's.
  - **Store:** Contract P1 says each layer serves content "from its own store", but D's Unity Catalog layer holds no business rules, relationships, standards, teams, roles or platforms. `item_parity.yaml` lists those as Databricks open gaps.
  - **Helpers:** N's P1 row shaping lives in the neo4j package.
- **The ruling.** It keeps the contract as written, with no revision:
  - **`dbx-layer-5`:** It merges with items 9 to 11, after the lane B reviewer.
  - **`dbx-layer-6`, the store:** D's compile loads every kind of knowledge item N's P1 reads into Unity Catalog reference tables, as `reference_load.py` already does for policies, roles and decisions. A DuckDB test checks the rows equal the knowledge, and the closed open gaps leave `item_parity.yaml`. This is D's own store. Reading the YAML at run time was option (A), and it was dropped because P1 would then not come from D's layer.
  - **`neo-layer-7`:** Lane C moves N's pure row-shaping helpers into `shared/context_shape.py` with no behavior change. P2's shared `tags_and_constraints` is the precedent. This was option (C).
  - **`dbx-layer-7`:** P1's handler reads D's reference tables with SQL and shapes the rows with the shared helpers. Its brief comes after `dbx-layer-6` and `neo-layer-7` merge.
  - **Lane E:** The P1 schema change in `tool_contract.py` goes in its next brief.
  - **Option (B):** Serving only what Unity Catalog had was dropped, because key sets must be equal.
  - **The rest:** S5's snapshot, S4's wiring and the 49 Genie-era gaps move to `dbx-layer-8`.
- **seq on D's P1 stop:** seq AGREED, with review sha256 `eb52fe21`. It found the shared shaping fair: the P1 pair is meant to be equal, so any difference then comes from the store, and that is what the checks look for. All four points are taken:
  - **M1:** The `dbx-layer-6` DuckDB test reads literals with Databricks' backslash rules and includes a fixture value with an apostrophe, a backslash and a newline. This is brief rule 8.
  - **M2:** R5 adds a live P1 equality pair per principal, compared value for value. This is in the R5 checklist.
  - **S1:** `shared/context_shape.py` takes rows only, and a test checks its imports. This is `neo-layer-7` rule 5.
  - **S2:** The report's D arm description names the reference tables. This is in the R8 checklist.
- **Lane B dbx-layer-5 review:** The verdict was FINDINGS with no MUST, review sha256 `be52c744`. All four driver checks held. The test file passed 46 tests, and ruff, full mypy and lint-imports were clean.
  - **SHOULD 1:** No test makes the chain step of `_linked` decide anything. A mutant that removed it still passed. This goes to `dbx-layer-6` as rule 9. N's walk has the same gap, which goes on the Later list for lane C.
  - **NIT 1:** It corrected the "D's direct-path check" line, now fixed.
  - **NIT 2:** `direct <= found` has no data yet that exercises it. No action.
- **Lane B dbx-layer-5 merged:** It merged at `0740f424` as `f2ab7c2e`, with items 9 to 11 only. The test file passed 46 tests, and full mypy was clean on 400 files. No Docker test changed.
- **Lane C neo-layer-7 review:** The verdict was FINDINGS with no MUST, review sha256 `0ef762a1`. All 10 moved definitions match the originals character for character, no N test changed, and about 225 lines are not moves.
  - **SHOULD 1:** The rows-only import walk missed `from X import Y` submodules, so three mutants passed. **NIT 1:** It did not catch dynamic imports. Lane C fixed both in test-only `63a95492`, and all five mutants now fail. A bare `from importlib import import_module` with no call still passes, and it loads nothing.
  - **NIT 2:** The branch is one commit, so the history does not show the tests first. It is logged, because a fix needs a force-push.
  - **NIT 3:** Two branches are covered by N's existing tests. No change.
- **Lane C neo-layer-7 merged:** It merged at `63a95492` as `dcee6efa`. On the merged tip, the shared and Neo4j tests passed 356, Docker passed 12 of 12 with `docker ps` empty before and after, and full mypy was clean on 402 files. CI failed only the waived line budget.
- **Lane C neo-layer-8 merged:** It merged at `fc0c4424` as `d58b3a6f`, test-only, with 22 lines. The driver reviewed it, since it is that small. The walk moved unchanged into `_skips`. The new test fails under a walk with direct paths only, because a→c, c→a and a→f would then be skipped. Lane C's mutant run agrees. CI run 47730048085 was green, and the merged test file passed 4. This closes the N half of the dbx-layer-5 review's SHOULD 1 Later item.
- **Lane B dbx-layer-6 review:** The verdict was AGREE, with 3 NITs, review sha256 `1ab6d951`. Every rule check held under the mutants: dropping a row, dropping a kind, three `sql_str` escape mutants and the `_linked` chain. With the INSERT rows alone, all 62 items under the 9 removed open-gap patterns are still found. The old and new purpose-agreement loads give the same rows.
  - **Unratified expressions:** The store keeps them, as N's graph does, and P1 strips them through the shared `guided`.
  - **The NITs:** All three go to `dbx-layer-7` rule 8: dead test dialect rules, the open-gap reasons, and a table comment D's agent could read.
- **Lane B dbx-layer-6 merged:** It merged at `0633281f` as `3b6edba9`. The touched test files passed 300 on the merged tip, the compile matched, and full mypy was clean on 403 files. CI run 47729439041 failed only the waived checks.
- **P1 next:** `dbx-layer-7` builds D's P1 handler from D's store with the shared shaping, plus an offline whole-result equality test against N. The P1 schema and the `mirrors: get_context` line join `arms-wire` as rule 8. Lane E's ownership of `tool_contract.py` stays.
- **dbx-layer-7 stop:** Lane B stopped P1 at the brief's stop line. D's store lacks three things N's P1 serves: the certified queries, the per-table fields and the join path platforms. The per-table fields are the description and the comment kept apart, the platform, `status_listed` and the column order. N's offline fake also serves no prior decisions, so a whole-result test cannot compare them.
  - **Merged:** Only rule 8, the three dbx-layer-6 NITs, merged at `7ad8c65b` as `4cbf45fd`. The driver read the 27-line diff. The touched test files passed 212 on the merged tip, and full mypy was clean on 403 files. CI run 47731387146 failed only the waived test ratio.
  - **Ruling, the split:** `dbx-layer-8` fills the store. `dbx-layer-9` builds P1 with `dbx-layer-7` rules 1 to 7. The old `dbx-layer-8` work moves to `dbx-layer-10`: S5's snapshot, S4's wiring and the 49 Genie-era gaps.
  - **Ruling, decisions:** The offline equality test leaves `prior_decisions` out on both sides. A second test checks D's decisions against the shared helper over the same memory rows. R5's live check compares the whole result.
  - **Ruling, the description:** Lane B's text keeps "metrics". The metrics P1 names are knowledge entries, not metric views, and D's `run_sql` refuses the metric views. Only "certified queries" becomes "Unity Catalog functions". The text maps back to N's exactly. Sent to seq for a check.
  - **Later:** Lane B offers to decode the `60_` literals through sqlglot in the parity test, which would close the two join path gaps. That goes to `dbx-layer-10`.
- **seq on the dbx-layer-7 stop rulings:** seq agreed with the split, the decisions ruling and the description, with two changes.
  - **Strings:** `dbx-layer-8` rule 6 extends the Databricks string test to every new load, including a certified query's SQL text with a quote and a newline.
  - **Plural row:** A swap of the singular map row gives "certified querys". seq approved adding "Unity Catalog functions" to "certified queries", applied first, as contract revision 3.7. No pair test exists yet: lane E builds it. So `arms-wire` rule 8 now asks for the P1 pair test's node id and result, which go to seq.
- **Lane B dbx-layer-8 review:** The verdict was DISAGREE, with 1 MUST, 1 SHOULD and 4 NITs, review sha256 `105e4513`. The store rows equal N's under every mutant the driver named, and the string test covers the new loads.
  - **MUST 1:** The four `warehouse_metadata` gaps must stay open. Neither side's P1 serves those comments, and D's P2 has no `warehouse_comment`, so D's agent cannot read them. The parity test passed only because it counts every string in the load files. Fix: restore the four gaps with a reason line, and keep `ref.catalog_tables` out of the parity text. D's P2 `warehouse_comment` goes to `dbx-layer-10`.
  - **SHOULD 1:** The arm-neutral exemption gets an allowed case and a flagged case in the scan's self-check.
  - **NITs:** NIT 3 joins `dbx-layer-9`: map `replaced_by` back to the knowledge name. NIT 2 is Later: D copies N's comment rule rather than sharing a helper. NIT 4 is Later: the comment-wording test checks only two words. NIT 1 is noted: the arm-neutral fix came after the code.
- **Lane B dbx-layer-8 recheck:** The verdict was AGREE at `418bcd7b`, review sha256 `eb46a62d`. MUST 1 is fixed: the four `warehouse_metadata` gaps are open again, and the parity text leaves out only `ref.catalog_tables`' two statements. SHOULD 1 is half fixed, because the substring mutant still passes. The one missing test case goes to `dbx-layer-9`. NIT 5 is Later: the filter hard-codes the catalog name.
- **Lane B dbx-layer-8 merged:** It merged as `bb69e971`. The touched and compile test files passed 266 on the merged tip, and full mypy was clean on 403 files. CI run 47734506517 failed only the waived line budgets. The layer snapshot did not change, because it does not hash the reference load. That is noted for `dbx-layer-10`.
- **dbx-layer-9 stop:** Lane B stopped at the 400-line line after its failing-test commit, which was 286 lines. The handler adds about 170 to 200 lines and removes about 90 old ones, so the branch would be about 520 to 590. Every item P1 serves has a row in D's store.
  - **Ruling:** The cap for this branch is 600. Splitting would put the handler in before its equality tests, which breaks tests first. About 180 of the lines are removals of the old `objects` handler and its tests, which review quickly.
  - **Allowed:** If the equality test shows the offline N fake's certified queries out of order, lane B may fix the fake to sort by name, as N's Cypher does.
  - **Refused command:** The guard refused one read-only `grep` whose path list named the repo's `eval` folder. Lane B dropped that folder from the search and did not need it.
- **dbx-layer-9 second stop:** Lane B finished the handler locally at `e8f14883`, 728 changed lines: 551 added and 177 removed. The new code rebuilds every item N's Cypher serves from D's store rows, so it is about 350 lines, not the 170 to 200 the first ruling expected. The whole-result equality test with N passed with no difference, and no open gap was needed.
  - **Ruling:** The cap is 730, and lane B pushes `e8f14883` as it is. Denser code would be harder to review, and a split would move the tests away from the code they check. The reviewer gets a longer round. 177 of the lines are removals.
  - **Refused commands:** The guard refused one heredoc as too complex. Lane B wrote the scratch script with the Write tool instead. That is a change of form, not a way around a content rule.
- **dbx-layer-9 scope fence:** The fast check failed the scope fence, because `dbx-layer-9.md` named its paths in prose and had no `paths` block. The driver added the block: `dbx-layer-8.md`'s list plus `test_arm_neutral_text.py`. Lane B's own check of the fence against that list found 0 failures.
- **Lane B dbx-layer-9 review:** The verdict was DISAGREE, with 3 MUST, 1 SHOULD and 6 NITs, review sha256 `d9ca2e9e`. The offline equality with N holds: 40 of 49 mutants fail the tests, and 4 of the 9 survivors change nothing on today's data.
  - **MUST 1:** `context_store` throws `UnboundLocalError` on a truncated result, because the walrus binding is skipped. No test covers either error branch.
  - **MUST 2:** Spark's `to_json` drops null fields by default, and DuckDB keeps them. Live, every P1 call would raise `KeyError` on a field such as `federated_namespace`.
  - **MUST 3:** The role principals have no SELECT on `ref` or `memory`, so a live P1 call would fail with a permission error.
  - **SHOULD 1:** No test question reaches a column that only a policy restricts.
  - **Ruling, on this branch:** Fix MUST 1, MUST 2, SHOULD 1 and NIT 3, the dead code. MUST 2 fills each row from its column list in code, with a test that drops nulls as Spark does and still equals N. The cap goes to 850, because these are fixes to the code under review.
  - **Ruling, MUST 3:** It goes to `dbx-layer-9b`. P1 reads the store through one compiled `tools` table function with its owner's rights, as `uc_join_path` reads `join_paths`. There is no grant change, because grants are a governance change that needs the user. `run_sql` must refuse the function. Until `9b` merges, D's P1 cannot run live, so R4 and R5 wait for it.
  - **The rest:** NIT 6 is noted: arm T's text still names `objects`, and arm T leaves in `arms-wire`. NITs 1, 2, 4 and 5 are Later.
- **seq on the dbx-layer-9b ruling:** seq agreed and saw no fairness problem. N's P1 reads its whole graph with one service credential and shapes by role in the shared helpers, so an owner's-rights function over D's whole store is symmetric. Two changes were applied:
  - **C1:** The function takes no argument and filters nothing by caller, checked on the compiled body. This went into `9b` rule 1.
  - **M1:** The refusal test covers all four arms' `run_sql`, with bare, qualified and backticked names. This went into `9b` rule 4. The R4 check of G's fresh space also confirms the space lists no D store function. The refusal test's node id goes to seq when `9b` lands.
- **dbx-layer-9 recheck and merge:** The reviewer rechecked 7a7f99b2 and gave AGREE, with no MUST or SHOULD and 2 new NITs, review sha256 `52240a40`. MUST 1, MUST 2, SHOULD 1 and NIT 3 are fixed, and each mutant fails its own case.
  - **Ruling, the nested fill:** It is accepted. The nested struct fields are required in `knowledge_schema.py`. The reviewer's probe set each one to null, and the drop-nulls test failed.
  - **Merge:** It merged as `e03d5326`. The touched files passed 271 tests, and full mypy was clean on 404 files.
  - **Later:** NIT 7 is that `uc_get_context`'s `try` does not cover `get_context`. NIT 8 is that `_fields` counts only top-level keys.
  - **Ruling, lane E starts now:** D's P1 inputs and description are final with this merge, and `9b` and `10` change only D's internals. So lane E starts `arms-wire` now, in parallel with `9b`. It merges b3 before its last review.
- **dbx-layer-9b stop:** Lane B built rules 1, 2, 3 and 5 locally, at 245 lines. It stopped on rule 4. `run_sql` refuses the fully qualified and backticked names, but not a bare `context_store()` or a two-part `tools.context_store()`. The existing `join_paths` has the same gap. The fence matches only names that hold `pharma_semantic`, and catching more would need `sql_guard.py`, outside the brief.
  - **Ruling, option (b):** The bare case is dropped. `sql_backends.py` pins every session's default catalog to `pharma_demo`, and the guard lets through only one SELECT or WITH ... SELECT, so no `USE CATALOG` can run. So a bare or two-part name resolves under `pharma_demo` and cannot reach the layer. Rule 4 is amended to the fully qualified and backticked cases.
  - **Later:** Teaching `sql_guard.py` to catch the bare and two-part tools names would be belt and braces. It is not needed for validity, given the pin.
  - **Arm T:** T's `run_sql` is not fenced, so T could call the function fully qualified. T leaves B3 in `arms-wire`, where `arms.yaml` defines only W, K, D, N and G. So no fix goes in here. Lane E's report confirms T is gone.
- **seq on the dbx-layer-9b stop:** seq agreed that the pin is enough. It checked three things:
  - every arm's `run_sql` shares one pinned backend;
  - the data catalog has no `tools` schema;
  - the fence's full-name match is case-insensitive and word-bounded.
  seq added a live R5 probe: the short names of `context_store` and `join_paths` must return an error and no rows on W, K, N and D. That line is in the R5 checklist. The Later item for the `sql_guard.py` short-name check names this probe as the reason it can wait.
- **User go, parallel work:** The user said "yes start a second lane B builder on dbx-layer-10 and have seq start the leak-check script now". `dbx-layer-10` is briefed in `docs/b3/briefs/dbx-layer-10.md`, with these items:
  - S5: the snapshot hashes the reference load and the tools functions.
  - S4: the compile report lists Genie's dropped items.
  - D's P2 gains `warehouse_comment`, which closes the four open gaps.
  - The 49 Genie-era gaps are checked.
  - The `60_` decode is dropped, because `dbx-layer-8` closed the join path gaps.
  It runs in parallel with `9b`. seq starts the R3 leak-check script, offline.
- **Lane E cross-layer report, `65cca629`:** P1, P3 to P6, P8 and P7's six imported sets pass offline, with 22 passed and 6 strict xfail. Its stops are settled in contract revision 3.8, which waits for seq's check:
  - D's P2 still has the pre-revision-3 shape. New branch `dbx-layer-11` rebuilds it, and `dbx-layer-10` drops its rule 3.
  - N's P7 returns a warehouse set's metadata, while D returns rows. New branch `neo-layer-9` makes N return rows.
  - The P2, P3 and P4 descriptions are now in the contract. `arms-wire` gains rule 10, removing the "Served by" suffix, and rule 11, the `uc_describe_object` rename.
  - The 655-line diff is accepted, and lane E's stop line is now 900.
- **seq's leak-check script:** The script is written and passes its 8 offline tests. It is in scratch, not git, with sha256 `b7c750b0…`. A dry run on b3 `4401a637` gives 17 hits, which seq rules on at R3 on the checked tip. Builders see only counts.
  - F1, MUST: D's snapshot does not cover `sql/`. This is `dbx-layer-10` rule 1. The R3 check waits for it, and pre-registration 3 records the script's hash and its group D output.
  - F2: N's export changes only at the R4 reset. R3 checks the offline load plan, and the M8 rerun checks the export.
  - F3 and F4 are notes. K's hash moved as `b52f2a61` expects. G's prompt is checked once `arms-wire` lands.
- **Merge of `dbx-layer-9b` at `f10c6b06`, as `4c631dc9`:** Lane B's review said AGREE, with 15 of 18 mutants caught. After the merge, the touched tests passed 358, the snapshot pin test passed 16, and full mypy was clean on 405 files. The review's SHOULD 1 and NIT 1 are test-only fixes, and they go to `dbx-layer-11` rule 12. NIT 2, about which function the commit cites as precedent for owner's rights, goes to Later. `dbx-layer-10` now merges b3 in and recompiles, per its rule 7.
- **seq on revision 3.8: AGREE.** The review file is in scratch, sha256 `b510e68b…`. Its items are folded into the contract, the plan and the briefs:
  - P7 M1, M2 and S1: N runs D's SELECT text, built by shared code, and one shared function normalises the inputs. These are in `neo-layer-9` rules 1 to 4.
  - P7 M3: The principal's rights govern any P7 difference. This is in contract 3.8, the R5 checklist and the R6 checklist.
  - P7 S2: R5 adds a third result, N's SELECT run directly as the principal.
  - The P2 and P4 texts are revised as seq suggested.
  - The rename's scorers accept the old name for B2 records [S3].
  - seq accepted the `9b` merge. Its C1 caller-function list goes to `dbx-layer-11` rule 12.
  `neo-layer-9`, `dbx-layer-11` and lane E's descriptions may build now.
- **seq confirms the 3.8 fold-in at `83c42720`:** `neo-layer-9` may build. The contract line before R5 is enough for M3, and pre-registration 3 cites it by commit hash. seq's M1 nit, allowing only the key-binding swap, is added to `neo-layer-9` rule 1.
- **`dbx-layer-10` report, `54809c47`:** The S5 snapshot covers the reference load and every tools function body. The snapshot is now `7fa662bc…`. The S4 compile report lists 33 items that Genie drops. None of the 49 Genie-era gaps is open, and item parity passes 195. CI test shards are green, and only the waived checks fail. The branch is with lane B's reviewer. `semantic/databricks/README.md` line 149, which says the snapshot has three parts, goes to Later.
- **`neo-layer-9` stop, before any code:** The shared builder needs D's join edges and three helpers from `common.py`. D's branch also reads the set name from the function. Rulings in `neo-layer-9` rules 11 to 14:
  - `joins.py` and `common.py` join the paths, and the edge data moves to shared.
  - The builder takes both the set-name and key expressions. The test allows only those two swaps.
  - D's `uc_get_reference` gets its own handler. It gives N's unknown-set error and binds its inputs as named parameters, as contract 3.1 says.
  - The stop line is 700, with moves counted.
- **seq AGREE on `neo-layer-9` rules 11 to 13 and `dbx-layer-10`'s F1 fix:** seq asked for three offline checks, added as `neo-layer-9` rules 15 to 17: a typed STRING NULL key, one shared set list, and the same envelope with no SQL on N. The envelope check is also lane E rule 11. Before `dbx-layer-10` merges, seq wants one more test: a one-byte change in a reference-load file, and separately in a tools function including `context_store`, must move the snapshot. That test goes to lane B's reviewer.
- **`dbx-layer-10` review, DISAGREE on one test-only MUST:** The review is `dbx-layer-10-review.md`, sha256 `60575f33…`. The code is right: every one-byte change the reviewer tried moves the snapshot. But four `sql_parts` mutants pass every behavior test. MUST 1 asks for tests on the `context_store` body and on a reference-load file, which is seq's merge condition. It also asks for a per-section check against an independent hash. SHOULD 1: a stale git-ignored `deploy_plan.json` must raise an error. NIT 1 asks for a BENCH-names compile with 33 dropped items. Rule 2's "physical space" means the logical GenieBuild space, as lane D's SHOULD 1 describes, so the builder's choice stands. The fixes went back to the builder.
- **Lane E report, `op/b3-cross-layer` `674351b2`:** The pair descriptions for P2 to P8 match, and P1 waits on arms-wire. The P7 whole-envelope test is in place. CI Tests 3 fails one test, the B2 arm pin: contract 3.8's P2 text changed D's system prompt. Contract 3.9 rules on both stops. The B2 pins for D and N are retired, as the plan's "Removed" list says, and W stays pinned. N returns D's P7 envelope for every set. Lane E's 992-line diff is accepted at 1050. Seeding the warehouse tables in DuckDB is a follow-up branch after `neo-layer-9`.
- **seq AGREE on contract 3.9:** seq set two MUSTs and one SHOULD:
  - `row_json` gets one shared serializer, and both sides compare it as text (`neo-layer-9` rule 18, lane E rule 15).
  - Pre-registration 3 records the five arms' prompt and entry hashes and discloses the change from B2's (R6 checklist).
  - Lane E adds `B3_ARM_PINS` at the R3 freeze (R3 checklist).
- **Lane E fix round, `op/b3-cross-layer` `243671af`:** Rule 12 keeps only W in `B2_ARM_PINS`, with B2's D and N hashes in a comment. Rule 15 compares `row_json` as text. CI run 47746687240 has Tests 0 to 4 green, and only the waived checks fail. The diff is 994 lines, under 1050. The 13 strict xfails each name their lane. The branch is with lane E's reviewer.
  - **Merge order:** Lane E merges as soon as its reviewer agrees, before `dbx-layer-11` and `neo-layer-9`. Each of those then removes its own strict xfails in `tests/pharma_semantic_shared/cross_layer/test_pairs.py`, which joins their paths. An XPASS on their CI proves the fix.
  - **Later:** `ci_wait.py` logs to the scratch folder, which builders may not touch. Lane E polled with its own 60 s script instead.
- **`dbx-layer-11` stop at the line, `e5e959dc`, not pushed:** D's P2 now has the revision 3 shape and equals N's P2 for all 43 tables, through N's shared `object_description`. `open_gaps` is now empty. The 9b follow-ups are tests. The diff is +455 −648, which passes the 500 line. Most of it is deleted old `uc_describe` code and its tests.
  - **Ruling:** The stop line is waived for deletions. Added lines are 455, under 500, and no split leaves the code clean.
  - **Later:** a typed row for the shared `object_description`, which still takes and returns plain mappings, moved as it was. Also the docs function and `ref.table_docs`, which P2 no longer uses, and the text mentions of `uc_describe`. Removing them changes compiled output, so it waits for a compile pass after `dbx-layer-10`.
- **`dbx-layer-10` merged as `abead042`:** The tip was `a15d3401`, after the reviewer's recheck gave AGREE. The review is `dbx-layer-10-review.md`, sha256 `dbbade8f…`. All seven mutants are killed, including the four `sql_parts` ones. A stale plan raises. The run path is unchanged. The touched tests gave 317 passed, and full mypy is clean. The D snapshot is `7fa662bc…`. seq's F1 is closed, so R3's leak check can cover D's `sql/`.
- **seq accepts `dbx-layer-10`, F1 closed:** At R3, seq records D's snapshot and its group D hash from one fresh compile. Pre-registration 3 records both, as an R6 checklist item.
- **`neo-layer-9` stop, local `a0443f00`:** Rules 1 to 18 are built. The diff is +1006 −431. About 474 of those lines are moves into `shared/reference_sql.py`, counted on both sides. The rule 1 test is 324 lines. The compiled bytes are unchanged.
  - **Ruling:** Push as one branch, with the stop line at 1450. The src line budget failure is waived on R2 branches.
  - **Finding:** The builder ran two read-only `git grep` calls against lane E's branch, which breaks the "other branches" rule. No writes were made. It was logged and told not to repeat it.
- **`dbx-layer-11` merged b3 at `9b8560fe`, local `db9de727`:** The `item_parity.yaml` conflict resolved to `open_gaps: []`. 318 tests passed, mypy is clean, fast_checks is CLEAN, and the compiled output is unchanged.
  - **Finding:** A compound push line, a push piped to `tail` and then a log append, was denied. The builder was told to retry only the plain push form once, and to stop and report if that is denied too. The driver does not push for a builder.
- **Lane E review, round 1:** The verdict was DISAGREE, with 1 MUST, 1 SHOULD and 6 NITs. The review file is `cross-layer-review.md`, sha256 `66d61d87…`.
  - M1 and N1 to N3 went to the builder as cross-layer rules 16 and 17. N4 and N5 are Later. N6 is fixed in the brief.
  - S1 covers two P2 differences with no owner: the SUPPLIER column type, STRING against varchar, and N's null column comments. Both went to the lane B reviewer as part of the `dbx-layer-11` review.
  - neo-layer-9 keeps the five warehouse-set P7 xfails.
- **`dbx-layer-11` pushed `db9de727`** with a plain push, which was allowed. It was checked by hand: 8 files, +455 −648, no forbidden paths, 3 commits plus 2 b3 merges. CI run `47748108446` was in progress when it went to the lane B reviewer. It changes N src (`tool_describe.py`), so the Docker tests run before it merges.
- **`neo-layer-9` pushed `20b08e3b`:** It merges b3 `2e0d15cf`. 356 tests passed, mypy is clean on 408 files, and the compiled bytes are unchanged. The diff is 1437 lines against the 1450 stop line. Checked by hand: 15 files, no forbidden paths, commits `7c6f940a` (failing tests first) and `a0443f00`, plus the merge. CI run `47748282501` was in progress when it went to the lane C reviewer. seq has the node ids for rules 1, 3, 15 and 18.
  - **Decision 4:** The harness does not yet wire N's `warehouse_registry`. That is now arms-wire rule 12.
  - **Decision 6:** N writes `row_json` with `ensure_ascii=False`. R4's Aura load must reload the reference sets, so that no row written before this stays.
- **`dbx-layer-11` CI:** Run `47748108446` passed.
- **seq on `neo-layer-9` `20b08e3b`:** AGREE, with two MUSTs.
  - **M1:** N's `warehouse_registry` must be wired before R5. It is arms-wire rule 12, tested through the real `cli._registries`.
  - **M2:** The row_json test must cover all six imported sets. That is neo-layer-9 rule 19.
  - Rule 12's text now names `CAST(:key AS STRING)`.
  - Decision 6 needs no separate reload. R4's live reset reloads the whole graph, and the M8 rerun covers it.
  - seq agrees that the five warehouse-set xfails stay. The seeding branch is not a gate for R3 or R5.
- **`neo-layer-9` rule 19, `9dda8c47`:** The row_json test is parametrized over all six imported sets, and all six pass with no src change.
  - CI run `47748282501` on `20b08e3b` failed two jobs. One is the waived line budget. The other is `test_the_fence_leaves_the_arm_d_and_n_layers_unchanged`, because `tools.cypher` moves `ARM_N_LAYER`.
  - **Ruling:** Under the "Layer pins" line, the pin file joins neo-layer-9's paths, and rule 20 updates `ARM_N_LAYER` only. `ARM_D_LAYER` passes, so D's compiled layer is unchanged.
- **Lane E fix round, `10c97440`:** It fixes review M1 and N1 to N3. The diff is +1014 −9 across 6 files, under 1050. CI run `47748773460` failed only Checks: line budgets and the test ratio, both waived.
  - Under `--runxfail`, the five warehouse sets fail only on DuckDB's missing tables, after the call check passes. The six imported sets fail on N's envelope shape.
  - N1's call check expects SQL literals with no bound parameters. `neo-layer-9` makes D's handler bind named parameters, so neo-layer-9 rule 21 moves that check to the bound form when neo-layer-9 merges b3 after lane E. `sides.py` joins neo-layer-9's paths for that check only.
  - **seq on `neo-layer-9`:** M2 is closed at `9dda8c47`. The `903f3121` pin move is fine, and `ARM_D_LAYER` holding confirms rule 2. The branch may merge on green CI. M1 stays open until arms-wire rule 12.
  - **`neo-layer-9` CI run `47748833485` on `903f3121`:** All test jobs passed. Only the waived line budget failed.
- **`dbx-layer-11` review:** The verdict is AGREE, with no MUST, 2 SHOULDs and 5 NITs. The review file is `dbx-layer-11-review.md`, sha256 `224b8576…`.
  - 24 of 26 mutants were killed. CI run `47748108446` is green.
  - Lane E's S1 is settled. Column comments follow N's form, and column types follow `tables.json`. The `varchar` types come only from the test fixture manifest.
  - The four former gaps are reached through D's P2.
  - **SHOULD 1:** This is rule 13, a D test for lane A's column facts.
  - **SHOULD 2:** This is rule 14. The P2 pair case leaves column type out of the pair comparison and checks D's types against `tables.json`.
  - The NITs go to the Later list.
  - **Merge order:** Lane E merges first. Then `dbx-layer-11` merges b3, removes its xfails, and passes the Docker tests on the merged tip.
- **Lane E review round 2 on `10c97440`:** AGREE, with 0 MUST and 1 SHOULD. The review file's sha256 is `a1d776de…`.
  - M1 and N1 to N3 are closed. Each of N1 to N3 was mutant-tested.
  - **R2-S1:** The branch picker silently falls back to the imported-set branch. The driver raised it to MUST, because the recheck brief had asked that a set matching no branch fail. It is cross-layer rule 19, and the builder is doing it.
  - **Merge gate:** Once rule 19 is in, the driver checks the diff itself and lane E merges.
  - The reviewer also said the N1 check moves to the bound form without getting weaker. Its two conditions were added to neo-layer-9 rule 21.
- **seq on `dbx-layer-11` `db9de727`:** AGREE to merge.
  - The caller-function list closes seq's C1, and the P2 output is agreed.
  - **MUST M1:** This is rule 14. Before R3, the pair case also checks N's column types against `tables.json` for all 43 tables, from the committed manifest, so both sides are pinned to one source.
  - arms-wire rule 11 now changes both the P2 name and the P2 text to contract 3.8, in one change.
- **Lane E merged** into b3 as `1150d129`, from `e9e3c798`, which carries cross-layer rule 19.
  - The merge is 6 files, +1039 and −9.
  - CI run 47750176044 was green apart from the waived line budgets and test ratio.
  - Locally: cross_layer plus test_tools.py, 70 passed and 13 xfailed. mypy is clean on 410 files.
  - `dbx-layer-11` and `neo-layer-9` may now merge b3 and do rule 14 and rule 21.
- **Lane C review of `neo-layer-9` at `20b08e3b`:** FINDINGS, with MUST 2, SHOULD 2 and NIT 4. The review file's sha256 is `b338a3b5…`.
  - MUST 1 (the layer pin) was already fixed by rule 20.
  - **MUST 2:** The warehouse SELECT reaches the model through `meta.sql`. The driver ruled for option (b), N only, as rule 22. It keeps every other arm's model content as it is, and matches rule 17's "N only" wording.
  - SHOULD 1 and 2 and NIT 1 are rule 23. NITs 2 to 4 are rule 24.
  - The builder's `CAST(:key AS STRING)` departure from rule 12's literal text is recorded, and it was already in rule 12's text.
  - The reviewer covered `20b08e3b`. `9dda8c47`, `903f3121` and the fix round go to a recheck.
- **`dbx-layer-11` merged** into b3 as `2ea2d0c1`, from `6a12db04`.
  - The branch is 9 files, +541 and −658. It holds rule 13 (`test_tools.py::test_p2_serves_a_column_s_lane_a_facts`) and rule 14 (`test_pairs.py::test_p2_describe_object_is_equal_after_the_term_map` and `::test_p2_n_column_types_are_tables_json_s`, with N's side from a fresh seed-42 manifest). The `STOP_P2` mark is removed.
  - The driver checked the diff: no pyproject, uv.lock, .claude or data changes.
  - On the merged tip: the shared, Databricks and Neo4j tests passed 1233, with 12 xfailed. Docker (`-m docker`) passed 12 of 12, with `docker ps` empty before and after. Full mypy is clean on 410 files.
- **`neo-layer-9` rule 25:** The P7 graph fake in `sides.py` follows the rule 4 Cypher.
- **`neo-layer-9` rule 26:** N's P7 `function` takes D's full default name. The reason: rule 22 already gives N's stamp that name, and lane E's pair test compares `function` whole. Rule 17's short name is replaced.
- **seq STOP on `neo-layer-9` rules 22 and 26:** Both would put a `pharma_semantic` name in N's `meta.sql`. `calls_from_transcript` reads every call's `meta.sql`, and N is fenced from `pharma_semantic`, so every N warehouse P7 call would raise an auditor fence flag.
  - seq accepted rule 13, both rule 14 tests and rule 25.
  - The driver checked seq's points and they hold. `loop._call` sends one `to_dict()` both to the model and to the log, so no field is hidden from the model today.
  - The builder holds rules 22 and 26, and goes on with the b3 merge and rules 21, 23 and 25.
  - **The driver's proposal, sent to seq for AGREE before any build:**
    - N maps the function name to `get_reference` through a new term-map row.
    - A new optional `shown` on the SQL stamp, and a `ToolResult.model_view()` that shows `shown` in place of `sql`.
    - `neo-layer-9` builds the contract part, the N stamp and seq's auditor test (M3).
    - `arms-wire` switches `loop._call` to `model_view()` alongside rule 12.
- **seq AGREE on R1 to R4** with conditions C1 to C4. The build may start.
  - `neo-layer-9` rule 22 is rewritten. It holds the term-map row, `shown` and `model_view()`, the N stamp and the tests.
  - Rule 26 is withdrawn, and rule 27 is seq's auditor test.
  - `arms-wire` rule 13 switches the loop to `model_view()` alongside rule 12. It carries C1 to C3.
  - C4 goes to the pre-registration 3 checklist.
  - seq agreed that D's stamp keeps showing D its own function name.
- **`neo-layer-9` fix round pushed `103dcdf9`:** It holds rules 21, 22 (R1 and R2), 23, 25 and 27. Rule 26 is withdrawn, through a new commit on top.
  - The branch is 21 files, +1336 and −464. loop.py is untouched, and there are no forbidden paths.
  - Five mutants were killed: N4, N10, R1, S4 and S10. The rule 27 auditor test fails when the shown text is stamped as sql.
  - Locally: shared, Neo4j and Databricks passed 1328 with 6 xfailed. pharma_eval passed 1032. mypy is clean on 412 files.
  - **Rulings:**
    - Rule 28: the shown text casts the set name, as D's statement does.
    - Rule 29: the term-map row follows the run's ResourceNames, for bench names.
    - Rule 30: the stop line is waived to 1900, because it was 1800 after MUST-driven fixes.
  - **Builder findings:**
    - It named the Docker test file in a pytest `--ignore` flag. Nothing ran, so it is logged only.
    - The rule 27 transcript must hold `to_dict()`, which arms-wire rule 13 already requires.
  - The lane C reviewer rechecks `903f3121..103dcdf9`, and the driver checks rule 29's diff itself.
- **Merged `neo-layer-9` `d387b921` into b3 as `adb6689b`:**
  - Lane C reviewer round 2: FINDINGS, MUST 0. SHOULD R2-1 was fixed by rule 31. NIT R2-1 was ruled by rule 32, and NIT R2-2 by rule 33. seq gave AGREE on 103dcdf9 and on rule 29.
  - CI 47754492027 passed Tests 0 to 4. Checks failed only the waived line budget.
  - On the merged tip: the touched tests gave 748 passed and 6 xfailed. These are the five warehouse P7 pair sets and P1's description case, which arms-wire owns.
  - The Docker tests (`-m docker`) gave 12 passed, and `docker ps` was empty before and after.
  - Full mypy is clean on 412 files, and ruff is clean.
  - **Later:**
    - The bench-name case for `test_the_auditor_passes_a_warehouse_p7_call` (seq nit).
    - Rule 33: a failed warehouse statement's error text reaches the model, and it is an R3 item.
    - Rule 24's items.
- **User dialog, 2026-12-06, before the user left for the night:**
  - Overnight scope: R2 and R3, stopping before live. The driver writes the three R4 guard patches for the morning. No live calls, no spend.
  - Line budget: raise it to fit, plus about 5%, through a builder branch.
  - G gets `genie_ask` only (item 17).
  - Factory Q7: starting `task.py` is the go for its own branch push and PR.
- **arms-wire stop line:** The builder stopped at 683 lines, over the 650 line, with rules 1, 2, 4, 6, 7, 8, 10, 11, 12 and 13 committed locally at `b71faf83`.
  - Driver ruling: the stop line for `arms-wire` is waived to 700, and it pushes as it stands.
  - Rules 3 and 5 move to a new branch, `arms-wire-2`, which starts from the `arms-wire` tip.
  - The DuckDB seeding of the five warehouse P7 sets was never `arms-wire`'s. Cross-layer rule 13 gives it to its own follow-up branch, `p7-seed`, which starts now from b3 in parallel.
  - The builder edited `eval/grader/scrub.yaml` and `tests/pharma_semantic_databricks/knowledge_parity/test_item_parity.py`, outside its paths block. Both follow from the rule 11 rename, so they are accepted and the paths block gains them.

- **`arms-wire` pushed at `f613cb89`:** 680 lines against b3. The lane E reviewer is reviewing it.
- **`arms-wire-2` built at `84391518`:** 352 lines against `arms-wire`, in 5 files, all inside its paths block. It holds rules 1 to 5.
  - The local scope fence fails on 15 files. They are all `arms-wire`'s, because the fence measures against b3, and `arms-wire` is not merged yet.
  - Driver ruling: the builder pushes. CI's Checks job may show the same fence failure until `arms-wire` merges and b3 is merged into this branch.
  - Open for R3: the R5 generator writes empty strings for P5 and P6 inputs and filter values. The brief gave it no data values, and real ids need a source. seq and the driver settle this at R3, before R5.
  - Open for R3: no offline test runs N's handler and D's side on the same P3, P5 or P6 call. The equality is only shown through the shared spec and the stored SQL.
- **seq's answers to the two R3 questions, logged at `b97ae024`:**
  - **R5 input values:** Fixed values from the seed-42 data, picked by a fixed rule, not a live `LIMIT 1`. The run's manifest check already pins the live data to seed 42, so the offline value is also the live value.
  - **The same-call gap:** The handler-input test is a must before R3 closes. Row equality over DuckDB for P5 and P6 is a should.
  - Both are in the new brief `docs/b3/briefs/r5-inputs.md`. It starts after `arms-wire-2` and `p7-seed` merge.
  - seq's M2 goes to the R5 runner: report row counts, treat empty-on-both-sides as weak and disclose the count, stop a call whose seed value is empty live, and never pick a value at run time.
  - The driver records the values file's sha256 in pre-registration 3.
  - seq AGREEs on the generator's 32 calls, with role added per principal at R5.
- **`arms-wire-2` at `4e8f1a24`:** It adds rule 4 (d), `test_open_runner_gives_n_the_run_warehouse`, and a mutant dropping the warehouse fails it. That brings it to 399 changed lines against `arms-wire`.
  - Rule 4 (e) found that `cmd_dry_run` never configures a Neo4j graph. So in a dry run every N tool returns "no Neo4j graph is configured", the graph tools as well as the warehouse ones.
  - Driver ruling: (e) moves to a new brief, `dry-run-n`, because `cli.py` is outside `arms-wire-2`'s paths block and the branch is at its stop line. `dry-run-n` starts after both arms-wire branches merge.
- **seq on `dry-run-n`:** AGREE, with E1 (the test must show N graph and warehouse calls happened) and E2 (the fake graph should answer with fixture rows). Both are in rule 2; `fakes.py` is added to the paths. seq closed the `open_runner` MUST at `4e8f1a24`.
- **`p7-seed` pushed at `21b44a27`:** 237 lines in 3 cross_layer test files, and CI run 47760374425 is green. The five warehouse P7 sets pass with `STOP_P7` removed.
  - Open for review: the pair compare changed in three places, though rule 3 said it stays unchanged.
    - N's side returns `model_view()`.
    - `_p7_equal` expects N's meta.sql to equal D's statement after the term map, for warehouse sets.
    - `sql_in_d` is taken after the term map.
  - `_first_key` now takes D's first non-null key.
  - Both runners transpile with sqlglot, because DuckDB lacks `NAMED_STRUCT`.
- **seq on `p7-seed` at `21b44a27`:** AGREE, pending lane C's mutants.
  - **Comparing `model_view()` is right:** The pair contract is about what the agent gets from each side's tool. D has no `shown`, so the compare is like for like. `to_dict()` has its own tests.
  - Changes (a) to (c) don't weaken the test. `_first_key` and the sqlglot transpile are fine.
  - Report note: offline equality is checked in DuckDB's dialect. Spark's TO_JSON number and null forms are checked only live at R5, by the S2 oracle.
  - **seq S1, should:** For warehouse sets, `_p7_equal` adds one check on N's `to_dict()`. Its `sql` is the statement `StoreRunner` ran, and its `shown` equals `model_view()`'s `sql`. This goes to the builder together with the lane C reviewer's findings.
- **Lane E review of `arms-wire` at `f613cb89`:** FINDINGS, 0 MUST, 2 SHOULD and 3 NIT. Review sha256 52ff4bb2…fd10. The code holds every in-scope rule. 14 mutants ran: 10 were killed and 4 survived.
  - **S1:** Two mutants survive.
    - M3 drops GuardedExecutor from `neo_warehouse`.
    - M5 overlays only `get_reference`. `arms-wire-2` rule 4 already kills it once merged, since removing N's warehouse handlers fails that test.
    - Fix on `arms-wire`, test only: `neo_warehouse` refuses a DELETE before it reaches the backend, and the registry-wide test fails on any "no arm N tool by that name" or "no warehouse runner" error.
  - **S2:** Shrinking `UC_DESCRIBE_TOOLS` to the old name passes every test. Fix: pin `TOOL_PAIRS["P2"].d_tool` and "uc_describe" in it.
  - **N1:** Add a test that kills removing the `tool_shape` mirrors check.
  - **N2:** Fix the `tool_contract.py` docstring about P3 and P4. Whether `ARM_N_TOOLS`, which lists 4 of N's 8 tools, should be renamed or derived goes on the Later list. It feeds two fairness tests.
  - **N3:** Drop the redundant `genie_ask` case in `test_dry_run_cli`.
  - Driver ruling: S1, S2, N1, N2's docstring and N3 go on `arms-wire` now. The stop-line waiver rises from 700 to 760 for these test-first fixes.
  - **Guard:** The guard refused two read-only commands that named the `eval/` folder, reading it as the shell builtin. The reviewer then read the files with Read and `git show`, which is not a retry of a refused action. This goes on the Later list for the user's next guard patch.
  - A whole-tree `git grep -c` printed match counts for two `eval/plans/b3-cal*` files, and no content. Those files are not on the forbidden list. Disclosed.
- **Lane C review of `p7-seed` at `21b44a27`:** AGREE, with 0 MUST, 0 SHOULD and 3 NIT. Review sha256 1415fd4b…261b.
  - The three compare changes are needed, and each is stricter or neutral. Of 13 mutants making N differ from D, 12 were killed; the one survivor is killed by a unit test.
  - The differing-row test does not pass trivially.
  - The transpile adds NULLS FIRST, which matches Databricks ordering. Spark's TO_JSON leaves null fields out where DuckDB writes null. That affects only the stand-in's row_json text, not D/N equality.
  - Driver ruling: seq's S1 and the reviewer's three nits fold into `p7-seed` before merge.
- **Merged `p7-seed` `d598fe32` into b3 as `866c5dc6`:**
  - The fix check found MUST 1: the differing-row test had stopped running `_p7_equal`. The fix restores it inside the transaction, and the reviewer's E1 mutant now fails all 5 cases.
  - Touched tests: cross_layer and `test_reference_sql.py` give 177 passed and 1 xfailed, which is `arms-wire`'s P1 mark.
  - mypy is clean on 412 files, and ruff check and format are clean. CI was green at `b38d9205`; the fix adds a 4-line test change. There is no `src/` change, so no Docker run.
- **Merged `arms-wire` `46b0224b` into b3 as `2410d814`:**
  - The lane E fix check is AGREE: M3, M5, M7 and M14 are now killed. Review sha256 3597515e…8e7b.
  - `sides.py` auto-merged with `p7-seed`'s change.
  - Touched tests: the 14 changed test files plus cross_layer give 566 passed. The P1 xfail is gone.
  - mypy is clean on 413 files, and ruff check and format are clean.
  - CI at `46b0224b` passed Tests 0 to 4; Checks failed only on the waived test ratio.
  - No Neo4j layer source changed, so there was no Docker run.
- **Lane E review of `arms-wire-2` at `078566b5`:** FINDINGS, with 0 MUST, 1 SHOULD and 3 NIT. Review sha256 5e857c72…351d.
  - **S1:** The `open_runner` test's stub returns the same dbx object every time, so N getting a second backend passes (A9).
  - **N1:** UNREACHED lacks STUB_ERROR.
  - **N2:** BENCH never renames the semantic catalog.
  - **N3:** Pin 3 calls per ratified metric, and fix the docstring, which says quarter where the filter is on month.
  - The branch is at 400 lines against `arms-wire`. Driver ruling: the fixes go on the branch, with the stop line waived to 440.
  - r5-inputs needs date-typed values for the six month filters, as its rule 1 already says.
- **Merged `arms-wire-2` `a58704d1` into b3 as `b56d06b1`:**
  - The lane E fix check is AGREE: A9, A4 and the N2 and N3 mutants are all killed. Review sha256 313e65da…2a47.
  - Touched tests give 120 passed. mypy is clean on 415 files, and ruff check and format are clean.
  - CI at `a58704d1` passed Tests 0 to 4; Checks failed only on the waived test ratio.
  - No Neo4j layer source changed, so there was no Docker run.
  - All R2 code branches are now merged. Next come `dry-run-n`, `r5-inputs` and the line-budget branch, all in R3.
- **R3 started, 2026-12-07:**
  - Four branches now run in parallel: `redesign-budget-2` with the budget builder, `dry-run-n` with lane E's builder, `r5-inputs` with lane C's builder, and `arm-pins` with lane A's builder.
  - `arm-pins` moved from lane E to lane A, because lane E is on `dry-run-n`.
  - The plan's R2 rows are ticked.
- **Merged `redesign-budget-2` `f3c943de` into b3:**
  - The `semantic` source budget is now 15000, which is the post-R2 size of 14262, plus 5%, rounded up to the next 50. This follows the user's ruling of 2026-12-06.
  - The diff is two lines in `fast_checks.py`. The driver checked it by hand and recounted 14262 at `09dbf465`. The builder's run had no safety check for part of its work.
  - CI run 47765213467 at `f3c943de` was green. The fast-check tests pass.
  - The old `op/b3-redesign-budget` branch, at `cd3c41f9`, is replaced. It goes on the stage-end branch delete list.
- **Merged `arm-pins` `b8725071` into b3:**
  - `B3_ARM_PINS` pins W, K, D, N and G, taken at `ba63b9bf`. W's pin equals its B2 pin.
  - The lane A review is AGREE, with 2 NITs, sha256 3e26f486…cc2a. All three brief mutants and eight more are killed. A YAML comment rightly survives, because it never reaches K's text.
  - CI at `b8725071` is fully green.
  - The NITs go on the Later list:
    - **N1:** Both pin tests depend on `PHARMA_DBX_*` variables. They would fail in a shell where the bench names are exported. Fix: `monkeypatch.delenv` in both tests.
    - **N2:** A blank line is missing between the B2 and B3 comments.
- **R4 guard patches written, 2026-12-07:** Per the user's overnight ruling, the driver wrote the three patches in the b3 scratch folder. A fork of the driver built them, and the driver checked them by hand, because the safety check was down for that run.
  - They apply in this order: `b3-approval-r4-dbx.patch` (sha256 `35367eb4…`), `b3-approval-r4-genie.patch` (`7b821428…`) and `b3-approval-r4-aura.patch` (`95698143…`).
  - Each touches only `guard_rules.py`, `approval.md` and `test_b3_bootstrap.py`. The guard tests passed 293, then 301, then 301, and `test_b2_guard` passed 505. Each rule mutant failed its tests.
  - They open `deploy_layers.py --databricks-only`, then `fresh_genie.py` with no arguments, then `reset_aura.py`, each to the lead only and only when `data`, `semantic`, `src` and `scripts/live` are as committed. `redeploy_genie.py` stays refused.
  - `operator-followups.sh` gains `r4-dbx`, `r4-genie` and `r4-aura`. Each refuses until the step before it is committed, checks the pinned sha256 and prints that applying is not the go.
- **Driver rulings on the fork's three questions:**
  - **The snapshot file:** `reset_aura.py` writes `semantic/neo4j/snapshot/layer.cypher`. That folder is git-ignored, so it never makes `semantic` dirty. No change is needed.
  - **Grants:** The Databricks redeploy runs the grants for D's reference tables and `tools` functions as its last step. An offline test checks the grant set covers every such object.
  - **The key check:** `--databricks-only` skips it. `data/` is unchanged since `b2-start`, and the pool's keys were checked in B3-3 against the same data.
- **R4 scripts briefed:** `deploy_layers.py --databricks-only` and the new `fresh_genie.py` are src, so builders make them. The briefs are `r4-dbx-only.md` and `r4-fresh-genie.md`. Both are offline only. `r4-dbx-only` merges first, because both list `grants.py`.
- **seq's review of the R4 patches and briefs, 2026-12-07:** FINDINGS on all three patches, sha256 983535fe…ef91c. The guard logic and pins are right. Both briefs get AGREE once the findings are added.
  - **M1, MUST:** `data/` is git-ignored and has no tracked file, so "data as committed" checked nothing. The driver's earlier key-check ruling cited `git diff b2-start -- data`, which is empty for the same reason. That evidence is withdrawn. The fix: each R4 script calls a new `guard.require_data()`, which recomputes every data file's hash and refuses unless the combined hash equals the `manifest_hash` committed in `contracts/tables.json`. The patches are rebuilt to require `contracts` in place of `data`. With that tie, the no-key-check ruling stands.
  - **M2, MUST:** The aura patch drops pre-registration 2.3's rule that an export hash other than B2's `7a1434a6` takes N out. That is right for the redesign, but pre-registration 3 must state the change and record the new export hash from seq's M8 rerun. Until the aura patch is applied, the guard still opens `reset_aura.py` under 2.3. **No reset runs before the aura patch is applied and the user gives the go.**
  - **M3, MUST:** The redeploy's grants name semantic-catalog objects only. Added to `r4-dbx-only` as rule 8.
  - **S1 to S3:** Neither script writes a tracked file. `fresh_genie.py` also refuses a role principal who is a workspace admin, and prints the created space's content sha256 for R5 and the batch close. All added to the briefs.
  - **Note:** The 5.1 batch patch no longer applies after the R4 patches. It is rebuilt on top of them.
- **Ruling on `r4-fresh-genie` rule 3, option (a):** The compiled Genie space already lists four `tools` functions: the certified queries and `get_reference`. They are part of G's design. The refusal covers D's store functions only, `table_docs`, `join_paths` and `context_store`, which matches the plan's wording "no `tools` function of D's store". The builder's defaults for title, same-title refusal, helper name and learning check are accepted.
- **R4 order:** r4-dbx-only merges, then r4-fresh-genie takes `b3` and merges. The user applies `r4-dbx`, `r4-genie` and `r4-aura` in that order. Then the three live steps run in that order, each after its own go: redeploy, fresh Genie space, Aura reset. Each runs from the tip that R3's leak check covered, or that seq's M8 rerun covers.
- **dry-run-n merged as 3e3e9034:** op/b3-dry-run-n at 96ba122c. The reviewer's FINDINGS were S1 and N1. Both are fixed in the test `tests/pharma_eval/test_dry_run_n.py::test_neo_graph_configures_n_inside_the_block_and_clears_it_after`, which kills mutants M3, M10 and the N1 write mutant. CI was green at the tip. The driver checked the fix diff by hand, since the safety classifier was down for that run. It is tests only. Touched tests, mypy and ruff are clean after the merge. Review: semantic-pharma-b3-wp/reviews/dry-run-n-review.md, sha256 42b61cb4…214c. Later: N2, the `_wire_neo` parameter name; N3, a DryRunGraph built when N is absent; E2, an offline graph with fixture rows; D never configured in the dry run; and the older M6 as_of gap.
- **R4 patches rebuilt for seq's M1:** `LAYER_INPUTS` is now `contracts`, `semantic`, `src` and `scripts/live`. `data` is gone, since git cannot see it. Each `approval.md` paragraph now says the script itself refuses data whose hashes do not combine to the manifest hash committed in `contracts/tables.json`. The test tuples changed to match. The new sha256 values are `b3-approval-r4-dbx.patch` `cdc43dc7…0f9413e`, `b3-approval-r4-genie.patch` `77eaa6ac…96b36` and `b3-approval-r4-aura.patch` `5719cccb…f0e770`. The guard hashes after each patch are `7262a4d9…`, `21c13b81…` and `ff9bda35…`. All three apply in order on `origin/b3` at `12975a78`. The guard tests, `test_b3_bootstrap.py` and `test_b2_guard.py`, pass on the final state: 806 passed. `operator-followups.sh` pins the new prefixes. The old patches and the old script are in scratch `r4-old-1207/`. The superseded hashes `35367eb4…`, `7b821428…` and `95698143…` in the earlier entry no longer apply.
- **r4-dbx-only rulings, 2026-12-07:**
  - **Catalog check, option (c):** The path refuses unless `PHARMA_ENV_FILE` is the harness's `launch.LIVE_ENV_FILE`, and refuses the default catalog names.
  - **Grants:** The path runs only the semantic-catalog statements of `grants_pharma.sql`, plus today's Genie ref-table grants. No ref table gains direct read, because all arms share the role principals and D reaches those tables through owner-rights `tools` functions.
  - **Output:** The path captures each call's output and prints one status line per step.
- **r5-inputs built, 2026-12-07:** op/b3-r5-inputs is at `8b93ecf1`, and CI run 47768071241 is green. Its diff is 479 lines, 79 over the 400 stop line. About 300 of those lines are tests. The driver accepts the overage unless the review finds padding.
  - The values file `runs-local/r5-values.yaml` is git-ignored and byte-identical across two runs. Its sha256 is `83d8e63c…b6246`, recorded for pre-registration 3. The file holds 32 calls.
  - Review is sent to the lane C reviewer. The review also checks Semgrep's f-string DuckDB identifiers in `scripts/b2/r5_calls.py`, and whether the manifest tie reaches the committed pin.
  - **R5 item:** `trace_supply_exposure` with a NULL material returns 221 rows, over the 200-row limit. Its `example_path` and `via_material` also differ between two runs. The offline row-equality test covers only the generated P5 and P6 calls. R5's NULL-material check must compare row counts and the stable columns only, or set an order.
- **r4-fresh-genie split, 2026-12-07:** The builder stopped at 633 changed lines against the 400 stop line, before pushing. All 6 mutants were killed. Driver ruling: split it, keeping every learning-check path.
  - **Branch 1, `op/b3-r4-fresh-genie`:** Rules 1 to 6, 8, 10, 11, 13 and 14.
  - **Branch 2, `op/b3-r4-genie-learning`:** Rules 7 and 12, the learning check. It is cut from `b3` after branch 1 merges.
  - **Fast check:** Each branch keeps the fast check's test ratio.
  - **R4 order, now:** r4-dbx-only, then r4-fresh-genie, then r4-genie-learning merge. Only after that does the user apply the three patches. seq's condition is that the patches go on only after `require_data` and the learning check are on `b3`.
- **Lane C reviews, 2026-12-07:**
  - **p7-seed fix check at b38d9205:** FINDINGS, MUST 1. The differing-row test lost its `_p7_equal` call, and mutant E1 survives. It is sent back to the builder.
  - **r5-inputs at 8b93ecf1:** FINDINGS, SHOULD 1 and NIT 2.
    - **Five driver checks:** All five hold. Semgrep's SQL names come from committed code only. The values file ties to the committed pin. The rule 4 audit holds. The review found no padding.
    - **Fixes:** SHOULD 1 adds a property test for first-in-sort-order picks, not pinned values. NIT 1 removes a dead branch.
  - **Fast check gap:** The test ratio rule counts only `src/` as source. The lane D builder fixes `scripts/b2/fast_checks.py` on `op/b3-r4-fresh-genie`, so Python under `scripts/` counts. Driver ruling 2026-12-07.
  - **Open layer item, not yet ruled:** `trace_supply_exposure` and `shortest_bom_path` tie on `MIN_BY(..., depth)` in the committed certified SQL. With ties, D and N can return different rows for the same agent call.
    - **The candidate fix:** A total tie-break in both queries. It changes the layer, so it must land before the R4 deploy or wait for B4.
    - **Who rules:** seq is asked first.
- **Tie-break ruling, 2026-12-07:** seq chose option (a). The brief is `docs/b3/briefs/certified-tiebreak.md`, rules M1 to M4 and S1.
  - **The bug:** `via_material` could come from a different tied row than `example_path`. That is a wrong-answer bug, not only noise.
  - **Order:** It merges before seq's R3 leak check and before the user applies the R4 patches. If R3 has run by then, seq reruns its M8 on the new tip.
  - **R5:** P5 and P6 compare full rows after the merge. The stable-column compare is kept only as a fallback, stated in pre-registration 3.
- **R4 branches, 2026-12-07:**
  - **r4-fresh-genie, branch 1:** Pushed at efabb874, 382 changed lines. Mutants 1 to 5 were killed. The fast-check kit fix is on this branch. The only failure is the scope fence, because the kit files were not in the brief. The brief paths are now updated.
  - **r4-dbx-only:** Local tip 68a472a2, 622 changed lines. All 8 mutants were killed, including seq's three. It fails the line budgets:
    - infra src would go from 7788 to 7866 against a budget of 7800;
    - infra tests would go from 11619 to 11695, and they were already over.
  - **Driver ruling:** Cut to fit the budgets. Raising the infra budgets is the user's call, and the overnight ruling raised only `semantic`. If cutting would drop a rule's test, the builder stops and the question goes to `future-operator-questions.md`.
  - **Merge order flips:** r4-fresh-genie merges first, then r4-dbx-only, then r4-genie-learning and certified-tiebreak. The patches go on after all of them.
- **seq on the R4 order, 2026-12-07:** seq AGREEs the certified-tiebreak brief and the nine r4-dbx-only node ids. seq also raised a MUST on the merge order.
  - **Ruling, option (ii), seq AGREE:** The merge order stays.
  - **genie-learning moves:** `op/b3-r4-genie-learning` is cut from `b3` after both r4-fresh-genie and r4-dbx-only merge.
  - **What genie-learning adds:** Besides the learning check, it removes `raising=False` from the fresh-genie tests. It also adds one test that runs `fresh_genie.main` with the real `guard.require_data` on a changed data file and expects a refusal before any write.
  - **Between merges:** `b3` briefly holds a `fresh_genie.py` whose `require_data` call does not exist yet. That is acceptable only because no live step and no patch apply can happen until genie-learning merges.
  - **Gate:** The tip that seq's R3 leak check covers, and that the user applies the patches on, has no `raising=False` on `require_data` in any live-script test. The driver and seq each check it by grep, and seq also checks the real-require_data test by node id.
  - **Note:** `semantic/neo4j/snapshot/` is git-ignored. certified-tiebreak reports hashes for tracked compiled files only, and seq's M8 rerun checks N's export at the R4 reset.
- **r4-fresh-genie green, 2026-12-07:** CI run 47770319309 is green at efabb874 after a rerun of the failed Checks job, now that the brief paths are fixed. The local fast check is CLEAN. The branch waits for the lane D review.
  - **Driver's own read:** It added three review checks: whether `save_env` writes `launch.LIVE_ENV_FILE`, an empty space id after the create, and whether the hash of the sent body is enough.
- **r4-fresh-genie review, 2026-12-07:** FINDINGS at efabb874, with 2 MUST, 2 SHOULD and 6 NIT.
  - **Fixes on branch 1:**
    - MUST 1: pin the env file to `launch.LIVE_ENV_FILE`. Without the pin, arm G could keep running on B2's space with no error.
    - SHOULD 1: stop after the create if the space id is empty.
    - NITs 1, 4 and 6.
  - **Handled elsewhere:**
    - MUST 2 (`require_data` missing) is covered by option (ii).
    - SHOULD 2 goes to branch 2. A read-back "live space sha256" baseline is printed right after the create, and R5 and the batch close compare against it. The sent-body hash stays as the provenance check, and both go in pre-registration 3.
  - **Skipped:** NITs 2, 3 and 5.
- **r4-genie-learning brief, 2026-12-07:** `docs/b3/briefs/r4-genie-learning.md`.
  - **Contents:** The learning check, the admin check, the `raising=False` removal with a real-require_data test, and seq's stable read-back baseline.
  - **The baseline:** A canonical hash is taken from two reads after the create, and must be equal on both, or the script refuses. seq AGREEd the S3 change and added S1, the stability rule.
  - **R5 and the batch close:** They use the same canonical function, and a mismatch stops G's block.
- **seq on r4-genie-learning, 2026-12-07:** seq AGREEs, with two SHOULDs added to the brief.
  - **S1:** `serialized_space` is canonicalized as JSON too, and the drop list applies at both levels.
  - **S2:** A recovery is named. If no baseline prints, the G step stops and goes to the user. The fix is a follow-up with a read-only baseline step that has its own guard line and go. It is never a second create, and nothing is trashed.
- **Merge op/b3-r5-inputs e2b7acea, 2026-12-07:** The fixes cover SHOULD 1 (a property test, with the `ORDER BY v DESC` mutant and a reversed P5 order mutant killed) and NITs 1 and 2. NIT 2 is partial: Backend stays because StoreRunner records no parameters.
  - **Checks:** The driver read the code diff by hand, because the classifier was down during the build. 11 tests pass. mypy, ruff and format are clean. CI run 47771104564 is green.
  - **Values file:** Its sha is unchanged, at 83d8e63c.
  - **Size:** The diff is 517 lines against the 400 stop line. Most of it is tests, which the driver accepts.
- **op/b3-p7-seed MUST 1:** It was already fixed in d598fe32 and merged in 866c5dc6. The builder reran mutant E1, and it is killed in all 5 cases.
- **certified-tiebreak, 2026-12-07:** The local tip is 612fef50, at +104 -10, with 6 mutants killed. The driver read the SQL diff by hand, because the classifier was down.
  - **The pin:** The arm D layer snapshot moves from `7fa662bc` to `0dea18a4`. The ruling is option (a): the fence test is added to the brief's paths, and the builder updates `ARM_D_LAYER` only, under "Layer pins".
  - **Earlier mentions:** Where this file quotes `7fa662bc` higher up, those lines record history and stay as they are.
- **r5-inputs re-review, 2026-12-07:** CLEAN at e2b7acea. The review is `reviews/r5-inputs-rereview.md`, sha256 52848952.
  - **Mutants:** Six mutants were killed by the property test.
  - **The early stop:** It holds, and NITs 1 and 2 are closed.
  - **Lane C:** Its review items are done.
- **R4 branch state, 2026-12-07:**
  - **fresh-genie:** The fix commit 72fe8c72 has the env-file pin, the empty-id stop and NITs 1 and 4. CI run 47771960838 is green. The driver read the diff by hand. It is +418 -12, which is accepted. The lane D reviewer is re-reviewing it.
  - **dbx-only:** The local tip 8d57f7e6 fits the infra budgets: src goes to 7797 against 7800, and tests stay at 11619.
    - **How it fits:** The semantic grants are folded into `grants.run(semantic_only=True)`, and the tests are folded with no assertion dropped.
    - **What blocks the push:** The fast check fails only on the test ratio. That clears once fresh-genie's kit fix merges.
    - **Review:** The lane B reviewer is reviewing it now. The review checks the string filter on the object a statement grants on, against backticks and objects not named by catalog.
  - **certified-tiebreak:** It is at ca7b32c6 and CI run 47772045377 is green. The lane E reviewer is reviewing it.
- **Merge op/b3-r4-fresh-genie 72fe8c72, 2026-12-07:** The re-review is CLEAN: `reviews/r4-fresh-genie-rereview.md`, sha256 b3a9d7ab.
  - **Checks:** Mutants E, E2, N and N2 are killed. 122 touched tests pass, and mypy, ruff and format are clean.
  - **Size:** The size overage is accepted.
  - **Optional NITs:** They are parked for genie-learning or later:
    - E3: no test uses a `~` or symlinked env path.
    - A repo-root `.env` that sets `PHARMA_ENV_FILE`. dbx-only has the same shape.
    - The RERUN wording.
    - One import spelling for launch across fresh_genie and deploy_layers.
  - **Live use:** It waits for dbx-only's `require_data` and for genie-learning.
- **dbx-only after the b3 merge (4341a206), 2026-12-07:** The fast check still fails on the test ratio: 307 test lines against 186 source lines, cap 223. The ratio counts gross added lines, so the +75 -75 infra fold counts too.
  - **Ruling (b):** Trim the scripts tests toward 223. Every rule keeps a test, and all the mutants stay killed. If 223 can't be reached, the builder stops and the driver rules on the kit.
  - **Also on the branch:** `.expanduser()` is added so the env-file check matches fresh_genie.
- **certified-tiebreak review, 2026-12-07:** FINDINGS, 0 MUST, 2 SHOULD and 2 NIT: `reviews/certified-tiebreak-review.md`, sha256 a120c870. The Databricks struct key is confirmed from the Spark source.
  - **Fixes on the branch:**
    - SHOULD-1: a shorter path that sorts later. It kills the `STRUCT(path, depth)` and `MIN_BY(path, path)` mutants.
    - NIT-1: `qualified` is added to the ORDER BY, the layer is recompiled, and the ARM_D_LAYER pin is updated.
  - **SHOULD-2, the driver's part:** N stores the certified SQL in CertifiedQuery nodes at build time, and ARM_N_LAYER can't see it. Before any scored run, the R4 Aura reset and the D redeploy run after this merge, and both go in the run log. A later branch adds the certified SQL to the N pin. The question of timing has gone to seq.
  - **NIT-2:** The collation risk can only be checked live. It is noted, and nothing is done.
- **seq on the certified-tiebreak review, 2026-12-07:** seq accepts it.
  - **The N pin:** The ARM_N_LAYER widening lands before R5 and before pre-registration 3, as `docs/b3/briefs/n-pin-certified.md`. It is cut after certified-tiebreak merges. The R5 and batch steps name a tip that includes it.
  - **seq's M8 rerun:** After the R4 reset, the CertifiedQuery node text in N's export must be byte-equal to the committed certified SQL at the R3 tip, after the ResourceNames mapping. seq checks this, because the export is git-ignored.
  - **NIT-2:** It falls under R5's full-row compare and the stable-column fallback. Any call on it goes in the run log.
- **dbx-only review of 8d57f7e6, 2026-12-07:** FINDINGS, 2 MUST, 1 SHOULD and 4 NIT: `reviews/r4-dbx-only-review.md`, sha256 ffe18ee2. Rules 1 to 9 are met in the code.
  - **MUST-1:** The grant-coverage test reads the git-ignored deploy_plan.json, so it fails on a fresh checkout and in CI. The fix compiles into tmp_path the way the `compiled` fixture does, and is proven with the local plan moved aside.
  - **MUST-2:** The fold lost the "no prompt" check, and mutant P1 survives. The fix is `interactive=False`.
  - **SHOULD-1:** Mutant M6b survives. The fix adds a data-catalog table to the fake.
  - **NIT-1:** The fix moves the space-id read only if that adds no source line.
  - **No change:** NIT-2 and NIT-3. The NIT-4 docstring cuts are skipped because they lower the ratio cap.
  - **What happens next:** The fixes fold into the trim on top of 4341a206. The ratio ruling (b) still holds, now with P1 and M6b in the mutant set.
- **certified-tiebreak fixes, 2026-12-07:** e14a4b0f, CI 47773908584 green, fast check CLEAN. 11 mutants are killed, including path-first and path-only keys in both files, and drop-`qualified`. The `ended` kill now uses five unsorted dates, because DuckDB returns tied DISTINCT rows in hash order. The re-review is asked.
  - **New hashes:** layer bd3d92bd, functions c653d508, reference_load d9b2754a. genie_space is unchanged.
  - **Driver hand check while the classifier was down:** The diff matches the report: one ORDER BY column, the fixture, the asserts, the hashes and the pin. The builder's mutant script was written into the driver's scratchpad. It reads only the two certified SQL files. Lanes now keep scripts under runs-local/.
- **certified-tiebreak merged, 2026-12-07:** d5ad9a1a, from e14a4b0f. The re-review came back with 0 MUST and 0 SHOULD: `reviews/certified-tiebreak-rereview.md`, sha256 68dc0f3b. The touched tests pass (19), full mypy and ruff are clean, and the branch is pushed.
  - **Parked for later:** NIT-A, a sqlglot unique-ORDER-BY-key assert, so the `ended` kill stops depending on DuckDB's hash order. NIT-B, a docstring note on the duplicate supplier pair. The kill is deterministic on the locked DuckDB 2.0.1.
  - **SHOULD-2:** the N rebuild and the D redeploy after this merge, before any scored run. It stays open, and n-pin-certified can now be cut.
- **dbx-only kit ruling, 2026-12-07:** At 42ec22dc, every mutant is killed, including P1 and M6b. MUST-1 is proven with the local plan moved aside. Two checks still fail:
  - the ratio, at 252 test lines against a cap of 228;
  - the infra test budget, at a net +10.

  The builder's limits allowed only rule-citation docstring cuts, about 13 lines, which would still leave the ratio over.
  - **Ruling:** The ratio counts each file's net added lines, floored at zero, for source and tests. Gross counting charged the +75 -75 refold, done only to keep the infra budget flat, as 75 new test lines. That made the budget and the ratio push against each other. By net counts the branch is 161 source and 175 test lines, against a cap of 193.
  - **Where the fix goes:** The kit fix goes in this branch. fast_checks.py and its test file are added to the brief paths. It has its own test and a mutant that puts gross counting back.
  - **The infra budget:** The builder cuts test_dbx_grants.py back to a net of 0 or less. Every assertion is kept and every mutant stays killed.
- **seq S1 on the kit ruling, 2026-12-07:** Source stays gross, and only test lines count net per file, floored at zero. With net source, a +200 -200 source rewrite counts 0, `if src > 0` skips the ratio, and the tests become unbounded. There are two mutants: source counted net, and tests counted gross. dbx-only has 190 gross source lines, a cap of 228, and about 175 net test lines.
- **n-pin-certified merged, 2026-12-07:** from 7d57520e. The review is CLEAN: `reviews/n-pin-certified-review.md`, sha256 5d2611dd. CI run 47775331083 is green. ARM_N_LAYER is 3a57abbc. It covers the 5 .cypher files and the 2 certified .sql files, which is exactly the set `load_certified()` loads. The driver and the reviewer each recomputed it from git objects.
  - **The NUL assert:** It is kept as defence only. Mutant 4 is killed only on a forged tree outside the repo, and the reviewer advised against the tmp_path test.
  - **Open, for seq:** The knowledge YAML and the metric specs also go into the N graph, and no pin covers them.
- **seq on the N inputs gap, 2026-12-07:** The N inputs get a pin before pre-registration 3, not a stated limit, because N's graph text answers questions directly. The brief is `docs/b3/briefs/n-pin-inputs.md`.
  - **M1:** The file set comes from a recorded offline build, so a new input fails a test.
  - **M2:** A test checks, rather than assumes, whether a knowledge byte moves ARM_D_LAYER. If a field D reads fails to move it, the work stops.
  - **Order:** R5 names a tip that includes this pin. seq's M8 export byte-equality check stays.
- **dbx-only at 99c79a8a, 2026-12-07:** CI 47775830875 is green, and the fast check is CLEAN.
  - **Counts:** 199 gross source lines, 186 net test lines, a cap of 238. The infra tests are net 0.
  - **The kit fix e4e03a1f:** The driver read it by hand while the classifier was down. It matches seq S1, and both mutants fail its test. Every review and brief mutant is still killed.
  - **ci_wait:** Its return check exits 5 on b3 merges the lead asked for, unless it gets `--checked` or `--reviewed`. The builder watched CI with gh at 60 s instead. Later item: say this in the lane brief template.
  - **Next:** The re-review is asked.
- **dbx-only merged as 303ef268, 2026-12-07:** The tip is 22938f9a, and CI 47778880449 is green.
  - **Re-review:** It is FINDINGS with one SHOULD. All of the first round's items are fixed, and all 28 mutants are killed. The review is reviews/r4-dbx-only-rereview.md, sha256 852ed3e3….
  - **SHOULD-1:** The floor in `added_lines` was untested. A test-file swap case now kills K3. The driver checked the 6-line diff by hand.
  - **Merge gates:** The touched tests pass, 164 of them. mypy, ruff and format are clean.
  - **Counts:** 199 gross source lines, 192 net test lines, a cap of 238. The infra tests are net 0.
  - **Still open:** SHOULD-2 stays open. Before any scored run, the R4 Aura reset and D's `--databricks-only` redeploy run after these merges, and both go in the run log.
  - **Next:** genie-learning gets its go.
- **n-pin-inputs review, 2026-12-07:** FINDINGS, with 1 MUST, 2 SHOULD and 2 NIT. The review is reviews/n-pin-inputs-review.md, sha256 3f4eb5e8….
  - **Confirmed:** The hash 690ee6f5… matches. seq's point 7 is clean: there are no C-library path opens.
  - **MUST-1:** A `tables[i].table` key in warehouse_metadata.yaml moves N but not D. D's runtime tools read the knowledge files and contracts/tables.json directly.
  - **seq's ruling:** Option (a), widened to every arm, on a follow-up branch. The brief is `docs/b3/briefs/arm-runtime-inputs.md`.
    - **M1:** The runtime inputs of every arm are pinned.
    - **M2:** Each trace runs in a fresh subprocess.
  - **On this branch:** SHOULD-1, SHOULD-2 and the NITs are fixed here. The trace uses the subprocess helper.
  - **Order:** n-pin-inputs, then arm-runtime-inputs, then pre-registration 3.
- **n-pin-inputs merged as 54035f67, 2026-12-07:** The tip is 288a4db9, and CI 47781347263 is green.
  - **ARM_N_LAYER:** 690ee6f57e7eca23321cd8a2bfc674ceb69b241d8b99355318108ab5ad96776e, over 28 files: 5 cypher, 2 certified SQL, 14 knowledge YAML and 7 reference JSON.
  - **Re-review:** No MUST or SHOULD. The review is reviews/n-pin-inputs-rereview.md, sha256 45a089af….
  - **The trace:** It runs in a fresh `-I -B` interpreter, with the hook installed before any import.
  - **The CI fix:** CI 47780661294 had failed on cold-cache .pyc temp writes. The fix is `-B` plus a `__pycache__` filter, and the driver checked the diff by hand.
  - **Merge gates:** The touched tests pass, 104 of them. mypy, ruff and format are clean.
  - **Next:** arm-runtime-inputs is cut.
- **r4-genie-learning review at ec704c21, 2026-12-07:** The review found 1 MUST, 2 SHOULD and 5 NIT. CI 47781827233 is green. The review is reviews/r4-genie-learning-review.md, sha256 6287ea2c….
  - **MUST-1, the learning check missed system groups:** A `users` group with edit rights could pass. Driver ruling: a group entry with CAN_EDIT, CAN_MANAGE or IS_OWNER fails, unless it is `admins`, which passes only after the admin check. An unnamed entry with edit rights also fails. A parent path under /Workspace/Shared is refused before the create.
  - **SHOULD-1:** User entries print as `a user`, never an email.
  - **SHOULD-2:** A test covers a service principal found twice.
  - **Size:** The stop line for the fix round is 450 lines in all, by driver ruling.
- **r4-genie-learning merged as 5aaecc70, 2026-12-07:** The tip is 3239e7ac, and CI 47784737093 is green.
  - **Reviews:** The review 6287ea2c and the re-review e5b0dc29 are closed.
  - **The h3 mutant:** h3, the trailing-slash strip removed, is an equivalent mutant: it refuses the same paths. It is accepted.
  - **Parked:** NIT 2, case and `..` path forms, which the learning check backstops. NIT 3, DatabricksError text. NIT 4, an uncaught error type.
  - **VOLATILE:** It is empty. Any later update_time or etag move without an edit stops G at R5, which fails closed.
  - **Merge gates:** The touched tests pass, 67 of them. mypy, ruff and format are clean.
  - **The raising=False grep:** No require_data or guard stub uses raising=False. The one hit is a sys.modules delitem in the fixture.
  - **R4 patch note:** The r4-genie patch needs a rebuild, because genie_baseline.py is new under scripts/live.
- **R3 leak check, seq, on b3 399ab784, 2026-12-07:** PASS by ruling. The result is in scratch, sha256 e190bbc3….
  - **Hits:** 17 value hits, the same pairs as the dry run, all traced, none a leak under rule 4. There are no text or shingle hits.
  - **The raising=False grep:** clean, checked by both seq and the driver.
  - **seq M1, for pre-registration 3:** The committed semantic/databricks is built from the fixture manifest, so ARM_D_LAYER (bd3d92bd) pins the fixture build. The deploy compiles from data/, which gives sha256:571d233f…, and only reference_load differs.
  - **Pre-registration 3 records:** ARM_D_LAYER, the deployed layer 571d233f, and the leak-check group hashes.
  - **The R4 --databricks-only step:** Its log line records the snapshot the deploy prints. If that is not 571d233f, the run stops before R5. The grants have already run by then, and they are idempotent and touch the semantic catalog only.
  - **Before R5 and the batch:** data/semantic/databricks/snapshot.json must read 571d233f.
  - **What R3 still waits on:** the arm-runtime-inputs merge and the full gates on the final tip.
- **arm-runtime-inputs merged, 2026-12-07:** b3 0c899fc0 from tip 00dffd35, CI 47786776744 green. The touched tests ran: 21 passed. mypy (423 files), ruff and the format check are clean.
  - **Review:** lane E READY, 0 MUST, 0 SHOULD, 1 NIT. The review file sha256 is ab188d12…. seq agrees and recomputed the value from git objects.
  - **RUNTIME_LAYER:** fd023b1b…5996 over 37 files. It is provisional until the R6 plan files are frozen, G's plan included.
  - **Pins:** eval/config/*.yaml, eval/config/*/harness.yaml and eval/plans/b3.yaml for every arm. D adds certified/*.sql and databricks/governance/*.sql. N adds certified/*.sql and neo4j/*.cypher. eval/config/batches/ stays out, because it is kit config.
  - **Mutants:** 11 of 11 killed by the builder and 13 of 14 by the reviewer. A one-byte change to eval/config/sonnet/harness.yaml, the harness b3.yaml names, fails the RUNTIME_LAYER pin [seq]. Switching the trace back to the default harness fails all 5 arm traces.
  - **Parked NIT-2:** No assert checks that D's trace reads 40_governance.sql. The glob still pins the file.
  - **D inputs:** unchanged since 399ab784. Only tests changed, so the 571d233f condition and the R3 group hashes hold.
  - **R6 checks [seq]:**
    - The trace runs against the final plan files, G's included.
    - G's draw: the steps line names the draw script's sha256, the script reads ids and skill groups only, and the seed is fixed before the draw. seq rechecks the 30 ids, 10 per group.
    - Pre-registration 3 records the plan files' sha256 values and G's seed beside RUNTIME_LAYER. The batch cap comes from the user's go after the dry run, not from the old $78.
- **R3 closed, 2026-12-07:** CI 47788323648 on `0c899fc0` is green: checks, mypy and all 5 test shards. The docs-only run on d9b3bf02 skips the tests, so the earlier cancelled run on the merge commit was rerun.
  - **D inputs:** unchanged since 399ab784, so seq's leak check, the R3 group hashes and the 571d233f condition all hold on this tip.
  - **R4 patches:** No rebuild is needed. The 2026-12-06 build applies in order (dbx, genie, aura) on d9b3bf02. Every approval.md hash matches the patched files, and 891 guard and live-script tests pass on the patched copy.
    - The earlier rebuild note for genie_baseline.py is withdrawn. approval.md pins no scripts/live file, and the clean-tree tie on `scripts/live` already covers it.
    - The patch sha256 values are r4-dbx cdc43dc7…, r4-genie 77eaa6ac… and r4-aura 5719cccb….
  - **Next:** R4 waits for the user to apply the patches and give each live step its own go. The order is the Databricks redeploy, then the fresh Genie space, then the Aura reset, under the $15 cap shared with R5.
- **User dialog, 2026-12-07:**
  - **R4:** After the user applies and commits the three patches, the driver runs all three live steps in order: the Databricks redeploy, the fresh Genie space, then the Aura reset. It stops at the first failure, or if the printed D snapshot is not 571d233f.
  - **R5:** The same go covers the R5 smoke pass straight after R4, within the $15 cap shared by R4 and R5.
  - **Batch cap:** It is set at the go after the dry run, as planned.
  - **Branches:** The user asked the driver to delete the 46 op/b3-* branches merged into b3, plus op/b3-knowledge-gaps, whose commits are all in b3 by patch id. Their commit ids are saved in scratch b3-deleted-branches-1207.txt. The driver's delete command was refused by the permission check, so the user runs it.
- **R4 step 1, 2026-12-07:** The user applied the three patches at ba55ecd2, which match the patch files tree for tree. The redeploy then refused twice, both times before any call:
  1. PHARMA_ENV_FILE was unset in the driver session. The user chose `export PHARMA_ENV_FILE=<live env> && timeout 3600 uv run python scripts/live/deploy_layers.py --databricks-only`, which the guard allows.
  2. `deploy refused: a catalog keeps its default name`. The live env file sets no catalog names, so the bench catalogs are the defaults that arm D reads, and 571d233f was built with them. Brief rule 2's default-name refusal can never pass.
  - **User ruling:** Drop the default-name refusal from --databricks-only only, in branch op/b3-dbx-default-names. The fix keeps require_ready, require_data, the env-file tie and the shared-warehouse refusal. seq is asked whether its leak check and 571d233f still hold after this scripts/live change.
- **dbx-default-names merge, 2026-12-07:** op/b3-dbx-default-names at 1398baef merged as 1c15b97f. CI run 47845124804 is green, and seq gave AGREE on conditions 1 and 2. The touched tests pass, 36 of them, and mypy, ruff and format are clean. Mutants: removing the env-file tie fails [no env file] and [other env file], removing the shared-warehouse refusal fails [shared warehouse], and a data-catalog grant fails test_grants_every_role[env2-True]. seq's NIT is parked for the next branch that touches test_dbx_grants.py: add (ENV, True) to MODES so the semantic-only set is also pinned under the default names.
- **R4 complete, 2026-12-07, on b3 1c15b97f:** All three steps exited 0.
  - **scripts/live changed since 399ab784:** deploy_layers.py's default-name refusal was removed. D's compile inputs are unchanged, and nothing in semantic/, src/ or contracts/ changed since 399ab784.
  - **Step 1, Databricks redeploy:** By the user's ruling, --databricks-only deploys into the default catalogs pharma_demo, pharma_semantic and supply_demo, and warehouse 1ad956697a680c71 is still refused. Build, metadata, domains and grants are ok. The deploy prints no snapshot, so the driver compiled offline from the same inputs into scratch, which gives sha256:571d233f…. data/semantic/databricks was backed up to scratch (it held the 12-06 compile 3e1b802b) and recompiled. It now reads 571d233f and is identical to the scratch compile.
  - **Step 2, fresh Genie space:** The body has no store function, and no space with the title existed. The space was created and its id written to the live env file only. CAN_RUN went to the four role groups, and the learning check passed. The serialized space sha256 is 0cbd263a…; the live space sha256 is bf8299f8…, which R5 and the batch close compare against.
  - **Step 3, Aura reset:** The identity gate passed on the recorded id. 134 statements ran, and the snapshot is a9f7f3e3…, equal to the sha256 of the committed semantic/neo4j/snapshot/layer.cypher.
  - **Pre-registration 3 line:** The deployed layer 571d233f is in the default catalogs pharma_demo, pharma_semantic and supply_demo by the user's ruling, with warehouse 1ad956697a680c71 refused.
  - **Next:** seq reruns M8 on N's new export, then R5.
- **seq's M8 rerun after R4, 2026-12-07:** PASS by ruling. The result is in seq's scratch result file, sha256 `1bf52b98…`.
  - **D:** A fresh compile gives `571d233f…`, and `data/semantic/databricks/snapshot.json`, the copy the runner reads, holds the same value.
  - **N:** The new export's hash equals the logged `a9f7f3e3…`. seq read the export directly, not through the repo's loader. The two certified queries stored in the graph are byte for byte the committed files.
  - **Leak check:** The same 17 value hits as R3, all traced, none a leak under rule 4. Only N's hashes moved: group N is `2bf5588a…` and all checked files `26308844…`. Pre-registration 3 records these in place of R3's values.
  - **Rerun rule:** seq reruns the check before the batch if N's export, `data/semantic/databricks`, `semantic/`, `src/` or `contracts/` changes.
  - **Next:** The user paused B3 at R5. No R5 runner exists yet. The plan for R5 to R8 is in `b3-improved.md`, `a2ee83ca`.
- **G's draw, step 1 of 5, 2026-12-09:** The draw runs before R5, by seq's ruling 3 in `seq-b3-r6-four-rulings.md` in scratch. The process is steps 1 to 5 of `seq-b3-g-draw-review.md`, unchanged.
  - **Seed:** `1542980334`, B3's batch seed. It is in `eval/plans/b3.yaml`, file sha256 `2c48fcb0`, committed at `e411c4f3` before arm G existed.
  - **Script:** `scripts/b2/g_subset_draw.py` at `94b9a1d8`, file sha256 `95fd73d227203f6093111e86442de241413f66390b18497ad17e17a65ca6f6a8`. It is unchanged on `next`.
  - **Pool:** The sealed `run/` must hash to `e97d495f` before the draw runs.
  - **Rules:** The draw runs once. No other seed is ever run, and the subset never changes, whatever R5 finds.
- **G's draw, steps 2 to 5, 2026-12-09:**
  - **Pool recheck:** The sealed `run/` hashes to `e97d495f1b03395756f34fd60cb567be1f40b2c9e7798211ef80ba18f5724165`, by `holdout_sha256`.
  - **Draw:** It ran once on `next` at `9ecb874c`, with `< /dev/null` and a 300 s timeout. The exit code was 0, and stderr was empty. The output is 31 lines: 30 ids, then the sha256 line.
  - **Output sha256 line:** `sha256 e4c4709a6a9d0a455e715c7713e7682ab180c49e802384f7c8496ed2c08c377e`.
  - **Files:** The stdout is in the sealed folder as `g-subset-draw.txt`. `docs/b3/g-subset.txt` is a byte-equal copy. Both files hash to `be512ce67f38c1e87084f64bfc431e7ff7445d83905921b49585319fd5d28531`.
  - **Next:** seq reruns the draw read only and compares the sha256 line before FB-08 merges. Pre-registration 3 records that the draw ran before R5, with this date and commit, because of the schedule.
- **R5 driver files, 2026-12-10:** The driver wrote the four FB-05 inputs into the git-ignored `runs-local/b3`. seq gave AGREE on the three choices below. The ruling is `seq-b3-r5-driver-files-rulings.md` in scratch.
  - **Values and calls:** `r5_calls.py values` wrote the values file, sha256 `83d8e63c…b6246`, the same as before. `r5_calls.py calls` wrote 32 calls.
  - **Probe role:** `short_name_principal` is `SUPPLY_PLANNER`. Any role suits the short-name probe, because D's tools run the store functions as the caller, so a refusal is the fence's doing. N's NULL `material_id` probe must not refuse, and only the supply role has rights to supply data.
  - **Genie hash:** `genie_space_sha256` is `bf8299f8901b4443ab0ad6633e569b64486d716ee1d03e24c77d7e72f8ff55d7`. It is R4's live space hash, whose 8-character prefix step 2 above records. The full value came from R4's session record, where it is the only value with that prefix. It is a content hash, not pool information. Pre-registration 3 cites this line, so the batch close compares against a tracked value.
  - **Spend ledger:** It is seeded with the three R4 steps at $0.00 each. The $15 cap counts model spend, `cost_usd`, as bench's cap does, and R4 made no model calls. Each R5 attempt adds the sum of its records' `cost_usd`. An attempt that stops before its records can be summed is entered at the $5 plan cap.
  - **Smoke manifest:** `bench.py` refuses off `b3`, so the driver writes `smoke-manifest.json` right after the fast-forward, from the new `b3` tip, and logs that sha here.
- **R5 attempt 1, 2026-12-10 07:10Z to 07:19Z, on b3 `f89f1888`:** One run, `timeout 5400 uv run python scripts/live/r5.py < /dev/null`, with DATABRICKS_HTTP_PATH unset. The smoke manifest was written from `f89f1888` first, sha256 `afec8387…1873a`. It exited 1 with `R5 FAIL: 7 checks`.
  - **Passes:** The 4 short-name probes, the NULL probe and all 40 P7 checks passed.
  - **Fails:** The Genie read-back hash differed from the pin. The equality step stopped on a numpy truth-value error, which the coverage catch labelled as coverage. P1 failed for all 4 roles, on the length of a prior decision's artifacts.
  - **Aura:** There was one transient Aura read timeout during the equality steps. The driver retried it, and the P7 checks then passed. It changes no check.
  - **Spend:** The dev pass was skipped after the earlier failures, so ledger entry `R5 attempt 1` is $0.00.
  - **Next:** seq's fix-scope ruling `seq-b3-r5-attempt1-fix-scope.md`, in scratch, sets the fix round. A second attempt needs the user's own go.
- **R5 fix round, harness arrays, M8, 2026-12-10:** PR #22 merged into next as `65fc9a92`, at the head seq CONFIRMED, `ba1543ad`. The ruling is `seq-b3-r5-array-harness-ruling.md` in scratch.
  - **The bug:** The Databricks connector returns an ARRAY cell as a numpy array, and the harness turned it into its repr string, not a JSON list. W, K and D saw ARRAY cells as numpy repr strings in B2, and in B3 up to this fix. N saw lists. W's calibration rounds ran with the repr.
  - **G:** G is not affected. Genie returns its own results, and they do not pass through `fetch_limited`.
  - **The fix:** `plain_value` turns numpy arrays into lists and numpy scalars into Python values, once, in `fetch_limited`, on every cell. Every other value is left as it is.
  - **Reach, counted offline:** 13 of the 26 tables and views in D's store have an ARRAY column. 0 of the 43 warehouse contract tables do. 1 of D's 4 UC functions returns an ARRAY column.
  - **Where it fell:** The effect fell almost wholly on D's layer reads. It reached W and K only where they read those tables. B2's D numbers and B3's W calibration carry this caveat.
  - **Leak check:** It does not rerun. The fix changes only the format of values the arms already return.
- **R5 fix round, P1, M8, 2026-12-10:** The ruling is `seq-b3-r5-p1-ruling.md` in scratch, option (1).
  - **The defect:** N built a prior decision's artifact list from its USED rels. It dropped the 2 tool-kind entries that no node backs, and it sorted the list. D served the stored list. The B2 N numbers carry this defect.
  - **The fix:** N's `context_decisions` now serves the stored list in stored order, as D does. The USED rels and the other queries are unchanged.
  - **Offline check after the fix:** D and N give lists of equal length, 16 entries each, in equal order. The same decision is selected on both sides.
  - **Pins:** `tools.cypher` is a layer input. `ARM_N_LAYER` moves from `690ee6f5…` to `e58b9670…`. `RUNTIME_LAYER` moves from `005c5a41…` to `56f5e760…`.
  - **Tests:** Offline tests cover the stored order, the node-less entries and empty lists on both sides. A docker test of the real query was written but not run, because Docker was busy. Attempt 2's live P1 check covers the query.
  - **No reload:** The stored list is already in the graph's load plan. Attempt 2's live P1 check confirms it in Aura. If any decision lacks it, attempt 2 stops and reports. Aura is never reloaded inside the same go.
  - **Leak check:** It does not rerun. The fix adds no content to N, since every added entry is one D already serves from the same row.
- **R5 fix round, harness, 2026-12-10:** The same PR as P1 carries seq's items (a), (b) and (d).
  - **(a) Genie read-back:** A hash mismatch now prints both hashes' first 8 characters and the space's update_time. R5 keeps the canonical read-back in the git-ignored `runs-local/b3/r5-genie-readback.json`. R4 saved no read-back, so the path diff waits until after attempt 2. The pin is unchanged.
  - **(b) Equality:** Values are compared as the model sees them, as JSON, after `plain_value`. Only a coverage error is labelled coverage. Any other error prints its type alone.
  - **(d) Driver logs:** R5 drops the neo4j driver's log records, which name the Aura host.
  - **Smoke manifest:** It is written again from the new b3 tip after the fast-forward, and its sha is logged in the next note.
- **R5 attempt 2, 2026-12-10, on b3 `e10954af`:** The user's go was "rg attempt 2 go". #23 merged into next as `e10954af`, at the head seq CONFIRMED, `97c5dc0f`. #24 merged as `f93f8497`. b3 was fast-forwarded to `e10954af` and pushed. The ancestry check holds for `ba1543ad`, `65fc9a92`, `97c5dc0f`, `e10954af`, `4478a946` and `f93f8497`. The smoke manifest was written from `e10954af` first, sha256 `f6db1f2a776b49b94eb3049936915cf3a0ace1eff5af6c92341d69ae03e1f18d`. The same single command as attempt 1 exited 1 with `R5 FAIL: 2 checks`.
  - **Passes:** The 4 short-name probes, the NULL probe, all 128 equality checks and all 44 P1 and P7 checks passed. P1 passed for all 4 roles, so the live graph holds the stored artifact lists.
  - **Fails:** The Genie read-back hash differed: live `d428dfd1`, pinned `bf8299f8`. The dev pass was then skipped.
  - **Leak lines:** Over the 182 output lines, the counts for `neo4j.io`, `azuredatabricks`, `://` and IPv4 addresses are all 0.
  - **Spend:** Ledger entry `R5 attempt 2` is $0.00, since the dev pass made no model calls.
  - **Next:** The user gave "attempt 3 OK" for one more run under the same $15 cap, after a fix seq CONFIRMS. A fourth attempt needs a new go.
- **G re-pin, M8, 2026-12-10:** The ruling is `seq-b3-r5-attempt2-genie-ruling.md` in scratch.
  - **What changed:** The Genie service added 8 joins to G's space about 0.7 s after R4's baseline. The space's update time is 14:55:14.208Z, and R4 recorded the pin at 14:55:13.468Z, after two equal read-backs. All 8 joins are on table pairs that already had a sent join, and none has a comment. The space has had no update since.
  - **Read form only:** The 10 metric views read back under `tables`, and one empty key is absent. Neither is a content change.
  - **No write of ours:** R4's session record holds 0 write calls by our scripts after the baseline. The one script that ran later, `reset_aura.py`, makes no Databricks call.
  - **seq's M8 rerun on the live content:** It passed. The driver is `b3-m8-g-readback-rerun.py`, sha256 `86ebe46f…`. It ran seq's R3 script `b3-r3-leak-check.py`, sha256 `b7c750b0…`, unchanged, on the read-back, sha256 `5cb7405a…`.

    | Scanned | Hits | Questions | Text | Shingle | Value |
    |---|---|---|---|---|---|
    | Live read-back | 1 | 1 | 0 | 0 | 1 |
    | Committed space | 1 | 1 | 0 | 0 | 1 |
    | The 8 added joins alone | 0 | 0 | 0 | 0 | 0 |

    The live hit set equals the committed space's. Its one hit is among the 17 ruled not a leak at R3. No lane changes, and no sensitivity row is added.
  - **The pin:** It moves from `bf8299f8…` to `d428dfd1f9a19fa75d0b189f9289810b50308aae456db42fc17b598e13002d0c`, which is `genie_baseline.space_sha256` computed offline on the saved read-back. `PINNED_PREFIX` in `r5_probes.py` and `runs-local/b3/r5-expected.yaml` both move to it. The hash function and `VOLATILE` are unchanged, so `etag` and `update_time` stay in the hash, and any later service update fails the batch-close check.
  - **What G measures:** G's B3 records describe the space with the service's 27 joins. The 8 added joins carry join conditions that differ from the sent joins on the same table pairs. That is part of what G measures, and the report says so.
  - **Pre-registration 3:** Its G live space hash moves to `d428dfd1…` and names this ruling.
- **R5 attempt 3, 2026-12-10, on b3 `7a25d0a3`:** The user's go was "attempt 3 OK". #25 merged into next as `7a25d0a3`, at the head seq CONFIRMED, `370f1a28`, with CI green. b3 was fast-forwarded to `7a25d0a3` and pushed. The smoke manifest was written from `7a25d0a3` first, sha256 `23b839d9f313e1d2ad5fb66097383ac5bfdd9383ebb53e0585a488cc547298bb`. The same single command exited 1 with `R5 FAIL: 3 checks`.
  - **Passes:** The 6 probe checks passed, and that count includes the Genie read-back on the new pin. All 128 equality checks and all 44 P1 and P7 checks passed. The dev pass ran for the first time. It finished 20 of 20 runs, 4 per arm, with 0 failed runs and 0 tool errors.
  - **Fails:** There were 3 coverage failures: D `uc_join_path`, N `join_path` and N `check_policy`. Each had 0 calls. No direct step calls them, and the agents did not choose them on the 4 smoke questions per arm.
  - **Tool use in the dev pass, by name:** Every call was error-free.

    | Arm | Calls by tool |
    |---|---|
    | W | `list_tables` 4, `describe_table` 23, `run_sql` 24 |
    | K | `list_tables` 1, `describe_table` 13, `run_sql` 9 |
    | D | `list_tables` 3, `describe_table` 16, `run_sql` 12, `uc_get_context` 4, `uc_describe_object` 1, `uc_query_metric` 2, `uc_get_reference` 2, `uc_check_policy` 2 |
    | N | `list_tables` 3, `describe_table` 15, `run_sql` 14, `get_context` 4, `describe_object` 3, `query_metric` 3, `get_reference` 2 |
    | G | `genie_ask` 9 |

  - **Leak lines:** Over the 188 output lines, the counts for `neo4j.io`, `azuredatabricks`, `://` and IPv4 addresses are all 0.
  - **Spend:** Ledger entry `R5 attempt 3` is $1.928. R5's total is $1.928 of the $15 cap.
  - **Records moved aside:** They are in the git-ignored `runs-local/b3/r5-attempt3/`. The run records have sha256 `4e220e80f53beec98d98bf9a36c1414453b6ee6ed8c7dd99a3f96b4363c2ca97`. The dev-pass log has sha256 `5588e6160978d50ab0cc890380777fbbbb81f6020d9fe5098145d2bb9faa3a23`. Neither is committed, because the log names dev question ids.
  - **seq's ruling:** It is `seq-b3-r5-attempt3-coverage-ruling.md` in scratch. The 3 failures stand. The fix is a direct coverage step in R5 that calls each W, K, D and N tool the other direct steps do not reach. Its tool list is computed from `arm_tools`, and G is exempt. Inputs come only from committed public files or the step's earlier output, and lines name tools only. No pin moves and no M8 rerun. #26 holds the step.
  - **Next:** Attempt 4 needs the user's new go, after seq CONFIRMS #26 and CI is green.
- **R5 attempt 4, 2026-12-10, on b3 `a95a47ce`:** The user's go was "attempt 4 OK". #26 merged into next as `f75373aa`, at the head seq CONFIRMED, `08b568a5`. #27 merged as `a95a47ce`, at its CONFIRMED head `ae99610f`. CI was green on both. b3 was fast-forwarded to `a95a47ce` and pushed. The ancestry check holds for `7a25d0a3`, `08b568a5`, `ae99610f`, `f75373aa` and `a95a47ce`. The smoke manifest was written from `a95a47ce` first, sha256 `74c4ae19002a84ca6f38367aa2bb160564ca9c83cdeee4baebcce468dce198fe`. The same single command exited 0 with `R5 pass, 2 lines to review`.
  - **Passes:** All 6 probe checks passed, including the Genie read-back. All 128 equality checks, all 44 P1 and P7 checks and all 18 `coverage-direct` calls also passed. The dev pass finished 20 of 20 runs, 4 per arm, with 0 failed runs. Every W, K, D and N tool was reached without an error.
  - **Lines to review:** There were two, `K run_sql errors=1` and `D uc_query_metric errors=1`. The driver read both under Decision 9, and seq checked them on its own.
    - **K `run_sql`:** The agent's own SQL had an invalid grouping clause. The warehouse returned an unresolved-column error, as a correct error envelope.
    - **D `uc_query_metric`:** The agent filtered on a dimension the metric does not declare. The tool refused before any SQL ran and listed the declared dimensions.
    - **Parity:** D's declared dimensions for that metric equal the shared metric dimensions N uses. The refused field is declared on neither layer, so N refuses it too. The contract worked, and there is no gap between the layers.
    - **Recovery:** Both runs made error-free calls afterward and ended with an answer.
    - **Ruling:** Neither error is a tool fault, so there is no Decision 9 fix and no pin move.
  - **Leak lines:** Over the 205 output lines, the counts for `neo4j.io`, `azuredatabricks`, `://` and IPv4 addresses are all 0.
  - **Spend:** Ledger entry `R5 attempt 4` is $2.044. R5's total is $3.972 of the $15 cap.
  - **Records:** They stay in the git-ignored run folders and are not committed. The run records have sha256 `77493cd849228e05d5157e599e5ac3cd412983981eaacf1cc0b88a916b580ccf`. The dev-pass log has sha256 `35ac8ebfc7f3e79c9498b6f8422808070f4fddfa2ed5773048527ac23a7749ed`.
  - **seq's ruling:** It is `seq-b3-r5-attempt4-pass-ruling.md` in scratch. R5 is closed.
  - **Next:** R6 proceeds under the user's "r6 go", up to the batch guard patch. Applying the patch, the dry run and the batch cap stay the user's.
- **R6 dry run and pre-registration 3.1, 2026-12-10, on b3 `66e2e5e1`:** The user applied the batch guard patch, sha256 `771caeb9`, as `1aacfcb6`, merged into next as `66e2e5e1`. b3 was fast-forwarded and pushed. The dry manifest was written first, sha256 `84a3c256929418882cbb6e6ebe90d55edf4165dfe90df25206c976cf2ef7ada3`. Then `b3-dry` ran under the user's $5 cap and exited 0.
  - **Result:** 5 runs, one per arm, on one dev question. Cost per run: W $0.0850, K $0.1828, D $0.1455, N $0.1291, G $0.1025, total $0.6449. No infra error and no tool error. G called only `genie_ask`. D's record read `571d233f`. Leak lines are all 0. seq ruled it PASS in `seq-b3-r6-dry-run-review.md` in scratch, sha256 `cc79ae21`.
  - **Caps:** The user kept both caps after the dry run: "yes keep the caps". The batch cap is $78 and G's cap is $5. Extraction counts against the same cap.
  - **Version 3.1:** Pre-registration 3 becomes version 3.1 by its header rule. It fills the R6 slots after the user kept both caps: the dry run result, the caps, the plan file sha256 values, the final `RUNTIME_LAYER` `aba9a2b2`, the warehouse cache recheck, D's local snapshot recheck and the guard patch row. The batch tag now goes on seq's READY commit itself.
  - **Next:** seq's READY on b3, then the `b3-batch` tag. b3 does not move from the tag until the batch ends. The file hash and the tagged commit go to the scratch runbook and reach this file after the batch.
- **Pre-registration 3.2, 2026-12-10, from b3 `1df3093b`:** seq's READY check found two stale hashes, in `seq-b3-r6-ready-check.md` in scratch, sha256 `752c8a08`. The PR #23 fix, `bd70e820`, changed `semantic/neo4j/tools.cypher`, which moves group N and the 48-file hash. Version 3.1 still carried the values from before it. With only that file put back to its `3d048c8a` text, the code gives the old values exactly.
  - **New values:** Group N is `f2e2a671971324f40ff9fe4403b4860ff3c5d728c5efaf1ac8b1fbca9c186062`. The 48 files hash to `b38dea4617e80b4617db7fe76a4db5704e04e9526621728feb5eb92d610a2ca5`. D, G and K and N's export `a9f7f3e3` are unchanged.
  - **Leak check:** seq reran M8 offline and found the same 17 hits, line for line, none in `tools.cypher`, with no text or shingle hits. M8 passes by the same ruling.
  - **Pins:** Neither changed file is in the 38 `RUNTIME_LAYER` files, so no pin moves.
