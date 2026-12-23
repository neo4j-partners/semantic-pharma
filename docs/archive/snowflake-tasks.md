# Snowflake task files SF-001 to SF-014

**Status:** All 14 tasks were built. Snowflake work was paused on 2026-12-19, and the task files were removed from `tasks/`.

**Full text:** Run `git show 9b10972f:tasks/<file name>`. `git show 9b10972f:tasks/` lists the file names.

The tasks built arms W and K on Snowflake.

| Task | What it built |
|---|---|
| SF-001 | The warehouse source setting and the `SNOWFLAKE` platform value |
| SF-002 | Platforms per arm, checked at run start and recorded in the run |
| SF-003 | The Snowflake role and governance SQL scripts |
| SF-004 | The Snowflake driver, a sign-in per role and the environment check |
| SF-005 | The Snowflake SQL backend and error classes |
| SF-006 | A query history reader for the audit |
| SF-007 | The name map between Databricks and Snowflake, and the Snowflake table catalog |
| SF-008 | The catalog choice and SQL fence for the base tools |
| SF-009 | Tests that the read-only guard refuses Snowflake write forms |
| SF-010 | Scoring and audit for Snowflake SQL |
| SF-011 | Prompts and K's knowledge text on Snowflake |
| SF-012 | The Snowflake preflight and live catalog check |
| SF-013 | A pin on the Snowflake runtime inputs |
| SF-014 | Query history wired into the audit |

The table describes what each task built at the time. Later commits removed or replaced parts of it, including the audits. The task files name the old `src/pharma_eval/agent/` and `src/pharma_eval/scoring/` folders.

[snowflake.md](../../snowflake.md) says what exists on Snowflake today.
