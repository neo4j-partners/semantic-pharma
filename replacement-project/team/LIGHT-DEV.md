# Lighter development: check only what changed

Status: accepted by rvq and approved by Ryan, 2026-12-18. Owner: arq. Builders: bldz, buq. Reviewer: rvq.

## Why

The laptop has 16 GB of memory and 10 cores. Several agents ran the whole pytest suite and a whole-repo mypy at the same time, and the machine crashed. Whole-repo mypy covers `src` and `tests` in strict mode. The whole pytest suite has about 300 test files and takes about 4 minutes. CI already runs every check on every push, so a full local run per agent repeats CI work.

## The rule

1. While you build, run only the checks for the files you changed. Use one command:

   ```bash
   timeout 1200 uv run python scripts/dev/changed_checks.py < /dev/null
   ```

2. Never run plain `uv run pytest`, `uv run mypy` or `scripts/dev/preflight.py` on your own. The full suite runs in CI, or once before a live step when arq or the user asks for it.
3. If only docs or CSV files changed, run no code checks.
4. Only one agent runs checks at a time. The script waits for a lock that the main checkout and its worktrees share. A separate clone does not share it. Do not work around the lock.
5. The reviewer reruns `changed_checks.py` on the exact diff under review. The reviewer does not run the full suite.
6. The script checks uncommitted work by default. When the work is already committed, pass `--base <commit before the work>`.
7. Do not start Docker tests locally.

## What `changed_checks.py` does (bldz builds it)

**Changed files:** The script compares against a base ref, by default `HEAD`. It counts staged, unstaged and untracked files, plus commits after the base. `--base REF` overrides the base, for example `--base main` for a whole branch. On this branch the merge base with `main` gives 325 files, which is nearly the whole suite.

**Affected modules:** For each changed `.py` file under `src/`, the script finds every first-party module that imports it, directly or through other modules. It uses grimp, the import-graph library that `lint-imports` already uses. It does not write its own import parser.

**Selected tests:** The script selects these test files:

- every changed test file;
- every test file that imports a changed or affected module, read with the standard `ast` module;
- for a changed `conftest.py` or test helper such as `tests/pharma_eval/_gateway_fakes.py`, the test files in that folder and below that import it or sit under that `conftest.py`.

**Steps:** The script runs them in this order and stops at the first failure: `ruff check` and `ruff format --check` on the changed `.py` files, `lint-imports` on the whole repository when a `.py` file under `src/` changed or was deleted, `pytest` on the selected test files, and `mypy` on the changed `.py` files. `lint-imports` takes well under a second, so it needs no narrower scope. It uses the step runner in `scripts/dev/dev_steps.py`, so each step has a timeout, closed input and a log file in scratch.

**Full-suite triggers:** A change to `pyproject.toml`, `uv.lock`, `tests/conftest.py` or the import-linter settings can affect every test. Then the script prints `full suite needed: run in CI`, names the file, runs nothing and exits 3.

**Dry run:** `--list` prints the changed files, affected modules and selected tests, then exits 0 without running anything.

**Timeouts:** A SIGTERM from the outer `timeout` stops the running step's whole process group before the lock is released. The lock wait and step timeouts can add up to more than 1200 seconds. A very large selection can then end with exit 124, the same code as a lock timeout. Read the log to tell them apart.

**Deleted files:** A deleted module or helper selects the tests that still import it by name. A deleted module also selects the tests of the modules that imported it. A deleted folder `conftest.py` selects its folder.

**Limits:** Selection follows Python imports only. A test that reads a data file or starts a CLI in a subprocess can be missed. CI's full run catches those.

### Acceptance cases (write these tests first, in `tests/scripts/test_changed_checks.py`)

Build a small git repository under `tmp_path` with two source modules and three test files.

- **Positive:** Change `pkg/a.py`. `b.py` imports `a`. The selection holds the tests that import `a` and the tests that import `b`.
- **Counterexample:** A test that imports neither module is not selected.
- **Docs only:** A change to a `.md` file selects no tests and runs no steps.
- **Full suite:** A change to `pyproject.toml` exits 3 with the message and runs nothing.
- **Conftest:** A change to `tests/x/conftest.py` selects every test under `tests/x/` and none outside it.
- **Lock:** A second run waits while the lock is held, then runs. A wait past `--lock-timeout` exits 124.

## Docs and roles (buq updates them)

- Replace the test lines in `team/DEVELOPMENT.md` "Check each result once" with the rule above.
- Add one line to `roles/author.md` and `roles/reviewer.md` that points to the rule.
- Add the command to the "Tests first" section of the root `CLAUDE.md`. Keep the node-id rule. The script is the default, and node ids are for a single test.
- Do not touch `.claude/settings.json`. Permission changes are the user's.

## Decisions (Ryan, 2026-12-18)

- grimp is declared in the `dev` group.
- The root `CLAUDE.md` "Tests first" section names `changed_checks.py` as the default check.
- Builders make local work-in-progress commits of their own files after each green `changed_checks.py` run. They never push.
- Ryan swaps the allow rules with `uv run python scripts/dev/swap_allow_rules.py --apply`. Without `--apply` it shows the change only.
- At most two builders and one reviewer run at a time. The Codex team stays idle while Claude agents build.
- The milestone table in `next-assignements/README.md` is the only tracker for this milestone.
- A handoff has four lines: files changed, the `changed_checks.py` result line, risks, open questions.

## Decisions (Ryan, 2026-12-19)

- Builders rebase their branch on the current tip of `replacement/langgraph-mlflow` before a handoff. After rvq accepts, arq fast-forwards the branch to that exact commit with `git merge --ff-only`. Nobody cherry-picks.
- If the tip moved after the review, the builder rebases again. rvq then checks only `git range-diff` between the reviewed and the rebased commits.
- arq pushes after rvq accepts and `changed_checks.py` passes. No push needs a separate ask. Ryan still approves live runs, spending, tags and pushes to `main`. This rule covers pushes only.
- CI runs on every push to `replacement/langgraph-mlflow`. A push that changes only Markdown files under `replacement-project/` runs no checks. A newer push cancels the older run. Nobody starts CI by hand. The `exception-rows-*.md` files are archived in `next-assignements/archive/`, and no test reads them once buq's tool-boundary change lands.
- The agent's tool is the only scope boundary on both platforms. `TableScope`, `sql_guard` and `SemanticFence` limit the agent to SELECT on the four Q1 tables. No run audits the reader's grants, and no exception rows exist. Each platform runs on its own. No leg waits for the other leg's log. See [Q16](../next-assignements/questions/more-questions.md#q16-the-step-h-audit-refused-303-extra-rows-the-snowflake-reader-can-reach-through-public-approve-them).
- arq commits tracker status updates directly. rvq reviews only changes to rules, gates, costs or owners.
- The [Remaining work](../next-assignements/README.md#remaining-work) table is the only tracker. The old step 2 log is in `next-assignements/tracker-history.md`.
