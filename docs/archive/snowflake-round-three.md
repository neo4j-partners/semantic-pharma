# Snowflake Round 3: arm N on Snowflake

**Status:** Round 3 never started building. Snowflake work was paused on 2026-12-19.

**Full tracker:** Run `git show 9b10972f:docs/plans/snowflake-round-three.md`. Its status is as of 2026-12-16.

## What Round 3 was for

Round 3 had two goals. The first was to build arm N on Snowflake, with a graph loaded from the Snowflake catalog without SQL. The second was the first pilot with the four arms W, K, S and N.

## What was done

Only the base branch was published, with the secure views and the check scripts from Round 2. Commit `8267b0a9` later removed the arm S tool check script.

## What was never done

- No code loads the Neo4j graph from the Snowflake catalog.
- The arm N tools have no Snowflake version.
- The planned checks of the Round 2 results against the golden answers were not run.
- The pilot never ran, so there are no Snowflake scores.

## Before reusing the tracker

The tracker was written for code that has changed since:

- It names the old `eval/plans/` folder and `src/pharma_eval/agent/`. Commit `8267b0a9` removed both.
- It plans an audit of bound statements. The audits were removed, and the agent's SQL tool is now the only table boundary.

[snowflake.md](../../snowflake.md) says what exists on Snowflake today.
