# B3 approval record

**Status:** APPROVED

Only the user approves this record. After the user's word, toq changes the status line to `**Status:** APPROVED` and commits it. The launch script's `setup` and `start` refuse until the line reads that way and every hash below matches.

This record pins only the guard, the settings, CI and the launcher. It has no money, Codex or budget rows: B3 runs no live step, no paid call and no Codex run.

The plan, docs/plans/b3-plan.md, is not pinned. The user unpinned it on 2026-11-30 in toq's session, so the lead's plan ticks need no re-pin.

## Pinned files

Each line is `<sha256>  <path>`, with the path relative to the B3 worktree. This file cannot hold its own hash, so the guard pin rule and the settings deny rules protect it instead. CI is `.github/workflows/b2.yml` and `.github/workflows/b3.yml`.

```
cc4f6cede7ca5ca61ac061ed6a8223509f25d70061e94b9e9077bf7758570acb  .claude/hooks/guard_bash.py
cc411e0fcd507270ed7d408113c633bed427aae099580c66a83c96f505b7e4bf  .claude/hooks/guard_rules.py
ce8bf744d5dbe23ad24033883d947ac69478561da5613eb248d33d4f0dd52bcb  .claude/hooks/make_worktree.py
05d3b9c6dde01d26d4b570391fab41a5d17e3974ded86cd9db1d2a31c84f0c2f  .claude/hooks/notify.py
a834c39a52b1fbb173dc76fb610ade6e32ebf508744297f3924b29968965a56d  .claude/settings.json
eab9be0f1b751d6ad6548dfa1a9437858aa072670f5bec0caa145602ab1539b5  .github/workflows/b2.yml
4c4401ff8b810f2c81b1f9b4244071299aae6b775ec7c87eaa2cfd4334284431  .github/workflows/b3.yml
cb6d476b32bb11b8bc9d98306cd271dc83084b47ef9e3b29e78f1900fbddf37e  eval/config/batches/b3.yaml
1d41d7461f6d15e02fb130afc75da43f03cb3f5e23467ab044e72204d3f07b75  scripts/b2/batch_config.py
baa6825efb415c189e3353be007b9462e79828bd3fc64ef1c8d9c03db49ab0bf  scripts/b2/ci_mode.py
f391b4095a6de36a2bcf79a560d7256756e5852f8df8be93205d0ca37bae8e27  scripts/b2/codex-run.sh
f92345324fbee693cefaabd8acf078f74497fe4d5969084c231e2cce1e867488  scripts/b2/launch.py
324ac23b3bb30fe3657ea5966d9133530a849eff186a77dc6c10198736e2de41  scripts/b2/watcher.py
```

## User words

The plan and the bootstrap diff:

> have toq do one more review and then the plan is approved. also approved the b3 guard and settings diff

The daz question in section 8:

> `2  The "### daz" question in section 8  - yes`

The dialog choices, as `b3-user-decisions.md` in the b3 scratch folder lists them:

> From the 2026-11-29T06:11:02Z user dialog (toq), B3 bootstrap next round:
> - Tag rules: remove both `git tag b3-start` and `git tag -f b3-start` allow rules from b3 settings.json.
> - Codex: block codex-run.sh and codex-readcheck.sh for B3. Remove their allow rules from b3 settings and have the guard refuse them.
> - Records: new docs/b3/ records and a B3 approval record with fresh hashes. Guard and settings point at docs/b3/. B2 records untouched.
> - CI: new b3.yml for b3 and op/b3-*, copies to the b3 folder name, with a light job for docs-only pushes.
> From the 2026-11-29T06:18:45Z user dialog (toq), after olliz bootstrap review:
> - Feedback: add the daz and lead suggestions to B3 Phase 2 as a plan revision, olliz reviews, user approves.
> - B2 fence (olliz HIGH 1): full fence. Guard blocks the B2 tree, -b2-wp, -b2-scratch, -b2-sealed for every agent incl. the lead, in file tools and shell text; refuses b2-lead and b2-watcher tmux targets; b3 settings.json adds Read deny rules for the four B2 folders; tests per agent kind for Read, cat, grep, cd.
> - Live gate (olliz LOW 1): b3 guard refuses every live script and pharma-bench run outright, no marker unlock.
> From the 2026-11-29T06:36:26Z user dialog (toq), after olliz round 3 review:
> - Parent reads (olliz HIGH 1): refuse them. B2 folders join the guard's hidden-folder handling, so recursive reads and globs rooted at BASE or above cannot reach B2, for every agent.
> From the 2026-11-29T06:54:19Z user dialog (toq), after olliz round 4 review:
> - Approval pin (olliz HIGH 2): pin both records. Guard pin rule and TESTED_DOCS name docs/b3/approval.md; b3 settings.json adds Edit and Write deny for it and keeps the docs/b2/approval.md deny.
> - Codex layer (olliz LOW 2): add a self-refusal; codex-run.sh and codex-readcheck.sh exit 2 when run from a b3 tree; new codex-run.sh hash goes in docs/b3/approval.md.

The b3 CI and full-suite dialog answers (toq):

> - On b3 CI: "Same modes on b3"
> - On the full-suite backstop: "i want to make the whole process lighter what if we just do it on stage end ?"
> - On the stage-end run allow rule: "Add that one rule"

Plan rev 5, relayed by daz, recorded on main ddda3916. The request of about 08:20Z:

> I want to change the plan for b3. drop making any of the langraph changes and focus only on benchmark improvements suggested above. allow b3 session to access b2 data. approved to have b3 access b2. we can have an independent agent seq help and clear their history.

The dialog answers:

> - On the sealed folder and answer keys: "Open now, read-only"
> - On the kit scope: "let's just do the four parts. can we be sure the work trees are checked into git so they are not lost"
> - On rev 5: "Approve rev 5"

B approved by the user directly in toq's session, 2026-11-29 ~09:05Z: 'toq: B approved'

The plan unpin, approved by the user directly in toq's session, 2026-11-30 ~16:45Z: 'change to stop pinning is approved.'

BLK-6, the guard lets `question-author` and `key-checker` run, approved by the user directly in toq's session in a dialog, 2026-11-30 ~18:50Z: '(a) One-line guard fix (Recommended)'

The W calibration live gate, approved by the user directly in the B3 driver's session in a dialog, 2026-12-06. The question: the b3 guard refuses every live script and pharma-bench run for any Claude session, so how should the W calibration round run? The answer: 'Change the guard'. The guard now lets the lead, and no subagent, run `uv run python scripts/live/ready.py` and `uv run python scripts/live/bench.py`, from the b3 worktree only, over the plans `eval/plans/b3-cal1.yaml` and `b3-cal2.yaml` and their results folders, with the Sonnet extractor, no `--resume`, no `report` and no other option or wrapper. Every other live step stays refused. The scored batch and the D and N live checks still need their own go.

The batch and dry run live gate, task 4.3. The user's words in the B3 driver's session, 2026-12-06: 'yes move 4.2 and 4.3 forward'. The user approves this opening by applying the driver's patch, which changes this record, the guard and its tests together. The guard now also lets the lead, and no subagent, run `uv run python scripts/live/bench.py` over the dry run plan `eval/plans/b3-dry.yaml` and its results folder, in the same exact form as the W calibration steps. For the scored batch plan `eval/plans/b3.yaml`, it opens only `pharma-bench manifest` and the score steps over `eval/results/b3`. `pharma-bench run` over `b3.yaml` stays refused. Three limits are new for every lead live step. Each argument is plain text that the shell cannot expand. An extract names `--config-dir eval/config/sonnet`. The files under `eval/plans` and `eval/config` match the last commit. No `--resume` is open, because a resume after a stop needs the user's own go and its own opening. Only the lead may name the scratch wrapper `cal-step.sh`. A lead commit must name its paths, because the guard reads the staged list before an earlier `git add` in the same command runs. A lead commit may use only `-m`, `-q` and their long forms, because `-i`, `--include` and other options can commit more than the named paths. That gap let the driver commit the two plans on `b3` in e411c4f3, outside the lead's `docs/` and `eval/questions/` folders. A sealed run's starter session counts as the lead, but no allow rule reaches the wrapper and it runs with no settings file, so it cannot start a paid step. This opening does not start the batch. The scored batch run, step 5.1, still waits for the user's own go, and it opens with its own small patch to this record and the guard.

The rebuild of arm N, pre-registration 2.3. The user's words in the B3 driver's session, 2026-12-06: 'aura instance gone. can we use the neo4j cli to create a new aura instance', then 'create a professional instance with aws us-west-2 4 GB of memory and Vector-optimized configuration'. The user approves this opening by applying the driver's patch, which changes this record, the guard and its tests together. The guard now also lets the lead, and no subagent, run `uv run python scripts/live/reset_aura.py` with no arguments, when `semantic/neo4j` and `semantic/shared/knowledge` are as committed. The reset wipes the new instance, loads B2's committed layer and exports it. The export hash must equal B2's `7a1434a6`, or arm N leaves B3.

The Databricks layer redeploy, B3 plan phase R4. The user's words in the B3 driver's session, 2026-12-06, in a dialog before the user left for the night: 'R2 + R3, stop before live (Recommended)'. That answer has the driver write the three R4 guard patches for the user to apply in the morning, with no live call overnight. The plan, `docs/b3/b3-improved.md`, phase R4: 'Each live step has its own guard patch, which the user applies, and its own go.' The user approves this opening by applying the driver's patch, which changes this record, the guard and its tests together. Applying the patch is not the go. The redeploy still waits for the user's own go. The guard now also lets the lead, and no subagent, run `uv run python scripts/live/deploy_layers.py --databricks-only`, with no other argument, when `contracts`, `semantic`, `src` and `scripts/live` are as committed. `data/` is git-ignored, so the script itself refuses any data whose hashes do not combine to the manifest hash committed in `contracts/tables.json`. The redeploy writes the bench catalogs only. It never touches warehouse `1ad956697a680c71`. It deploys no Genie space, because arm G's fresh space is its own step with its own patch.

Arm G's fresh Genie space, B3 plan phase R4. The user's words in the B3 driver's session, 2026-12-06: 'R2 + R3, stop before live (Recommended)', as for the Databricks layer redeploy above. The plan, phase R4: 'A fresh Genie space deploys. Its id goes in the env file and the manifest only. G's principals get CAN_RUN only, and the Genie learning check runs.' The user approves this opening by applying the driver's patch, which changes this record, the guard and its tests together. Applying the patch is not the go. The deploy still waits for the user's own go. The guard now also lets the lead, and no subagent, run `uv run python scripts/live/fresh_genie.py` with no arguments, when `contracts`, `semantic`, `src` and `scripts/live` are as committed. `data/` is git-ignored, so the script itself refuses any data whose hashes do not combine to the manifest hash committed in `contracts/tables.json`. The script creates a new space and never updates an old one. `redeploy_genie.py` stays refused.

Arm N's rebuild from the B3 layer, B3 plan phase R4. The user's words in the B3 driver's session, 2026-12-06: 'R2 + R3, stop before live (Recommended)', as for the Databricks layer redeploy above. The plan, phase R4: 'Each live step has its own guard patch, which the user applies, and its own go.' The user approves this change by applying the driver's patch, which changes this record, the guard and its tests together. Applying the patch is not the go. The rebuild still waits for the user's own go. The lead runs `uv run python scripts/live/reset_aura.py` with no arguments, as under pre-registration 2.3, but now only when `contracts`, `semantic`, `src` and `scripts/live` are as committed. `data/` is git-ignored, so the script itself refuses any data whose hashes do not combine to the manifest hash committed in `contracts/tables.json`. The rebuild loads arm N from the B3 layer. Its export hash is recorded in the run record, not compared with B2's `7a1434a6`. For phase R4 this replaces 2.3's rule that a different hash takes arm N out of B3. The rebuild never pauses Aura.

The batch runs of step 5.1, B3 plan phase R6. The user's words in the B3 driver's session, 2026-12-10: 'r6 go', with the driver writing the batch guard patch for the user to apply. The plan, `docs/b3/b3-improved.md`, phase R6, and pre-registration 3. The user approves this opening by applying the driver's patch, which changes this record, the guard and its tests together. Applying the patch is not the go. The batch cap, arm G's cap, the batch start and each rerun still wait for the user's own go. The guard now also lets the lead, and no subagent, run `uv run python scripts/live/bench.py pharma-bench run --plan eval/plans/b3.yaml` and the same over `eval/plans/b3-g.yaml`, with no other argument or with only `--workers 1`, the rerun after a load stop. It opens them only when the lead tree's HEAD carries the `b3-batch` tag and `contracts`, `semantic`, `src`, `scripts/live`, `eval/plans`, `eval/config`, `pyproject.toml` and `uv.lock` are as committed. `--resume` stays refused, and so do `--workers` on the dry run and calibration plans and the smoke plan. The manifest step and the score steps open for `b3-g` as for `b3`. The dry run over `b3-dry` stays open as before. The guard also lets the lead, and no subagent, run `uv run python scripts/live/genie_hash.py` with no arguments, on the same committed files but with no tag. It reads arm G's live space once and compares its hash with the pin, before G's block and at the batch close. It writes nothing and calls no model.

### Plan dialogs with olliz, relayed from olliz's dialog record

- "Approve rev 4" (rev 4, 1d0abac4)
- "Yes, light run"
- "Message first, send-keys fallback"
- "Approve after diff"
- "After toq's review"
- "daz pushes"

## seq

seq is the independent reviewer. Its brief gives it a read-only scope over the b3 tree, the allow-listed B2 data paths and the Phase 3 and 4 files. seq keeps its own session settings, set by the user. It edits nothing in b3.
