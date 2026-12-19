# More questions for Ryan (2026-12-18)

From arq, about lighter development after the crash. The plan is in [LIGHT-DEV.md](../team/LIGHT-DEV.md). Work that needs no answer is already running.

## Q1. What were you changing in this README when the crash happened?

`next-assignements/README.md` has no uncommitted changes. The last commit to it is `585c2c6b` at 15:31. The only uncommitted files are `pyproject.toml`, `uv.lock` and `14-setup-and-run.md`, which hold the PyArrow pin and the run-folder docs. Nobody is editing the README until you say what was in progress.

**Answer:** Nothing pending. The committed README stays as it is.

## Q2. May the test selector declare grimp as a dev dependency?

grimp builds the import graph. It is already installed, because `import-linter` depends on it. No new package is downloaded. Declaring it in the `dev` group makes the dependency explicit. The other option is `pytest-testmon`, which records coverage per test. That option is a new package and makes every test run slower. **Recommendation:** Declare grimp. Until you answer, bldz uses the installed grimp and leaves `pyproject.toml` unchanged.

**Answer:** Yes. grimp is declared in the dev group.

## Q3. May we remove the allow rules for whole-suite runs?

`.claude/settings.json` allows plain `uv run pytest` and `uv run mypy` without a prompt, so agents run them freely. **Recommendation:** Remove those rules and allow `uv run python scripts/dev/changed_checks.py` instead. Agents do not edit permissions, so this one is yours.

**Answer:** Yes. Ryan runs `scripts/dev/swap_allow_rules.py --apply`.

## Q4. Should we limit how many agents work at once?

**Recommendation:** Run at most two builders and one reviewer at a time. Keep the Codex team (opopo, dbx, snow) idle while Claude agents build.

**Answer:** Yes. At most two builders and one reviewer.

## Q5. Can the milestone use one tracker and a four-line handoff?

Today progress goes into the delivery plan, the work plan and "the two active task files". **Recommendation:** For this milestone, track only in the README table. Use a four-line handoff: files changed, the `changed_checks.py` result line, risks and open questions.

**Answer:** Yes. One tracker and a four-line handoff.

## Q6. May builders make work-in-progress commits?

A commit after each green `changed_checks.py` run means a crash loses at most one step. The commits would stay local on `replacement/langgraph-mlflow`, contain only the builder's own files, and never be pushed. **Recommendation:** Yes.

**Answer:** Yes. Local commits only, never pushed.

## Q7. May we change the "Tests first" section of the root CLAUDE.md?

buq left `CLAUDE.md` unchanged, because a change asked for by another agent needs your direct word. The proposed text replaces the "While you build..." bullet:

> While you build, run `timeout 1200 uv run python scripts/dev/changed_checks.py < /dev/null`. It checks only the files you changed. To rerun a single test, use its node id: `uv run pytest tests/x.py::test_name`. Never run a whole slow file to check one test.

**Recommendation:** Yes, after rvq accepts the script.

**Answer:** Yes. The text is in CLAUDE.md.

## Q8. Will you commit your pyproject.toml, uv.lock and 14-setup-and-run.md changes?

They are uncommitted in the main checkout. They hold the PyArrow pin and the run-folder docs. A changed `pyproject.toml` or `uv.lock` can affect every test, so `changed_checks.py` stops with exit 3 and "full suite needed: run in CI". Until those changes are committed, the script cannot run checks in this checkout. Agents do not commit your work. **Recommendation:** Commit them, or tell us to run builders in a separate worktree.

**Answer:** An agent commits them. Done in c8b3f63f.
