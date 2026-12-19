# Q10 (c): role-expansion check and the Snowflake grant read

Design by buq, 2026-12-18, for rvq's review before any code. Ryan answered Q10 with (a) plus (c). Agents build the role-expansion check offline, and Ryan approves the expanded rows later. Nothing here changes a shared grant, and nothing here runs live without arq's release.

## What it must do

The Snowflake leg of SLICE.4 must read every grant that reaches the reader role `PHARMA_Q1_MARKET_ACCESS` and check each one. The read is built: `read_hierarchy_grants` in `demo.py` reads the account and the hierarchy on a pinned reader connection, and `reader_scope_record` carries the check's record in its `hierarchy` field. Per arq's session ruling (a), the SLICE.4 check opens its own reader connection: `snowflake_connect`, then `pin_session_role`, then `read_hierarchy_grants`, then close. `candidate.py` runs that check on the Snowflake leg (integrated as e3f2d2e5..95b4fef3), using `eval/config/principals-demo.yaml`. The 16 role rows in [exception-rows-q10.md](../snow-finish/exception-rows-q10.md) cannot pass, because a grant on a role passes on everything the role holds, and before Q10 (c) nothing read that. Q10 (c) closes that gap. A role row may pass only when the run has read the role's own grants and every one of them passes too.

## The read: one statement

```sql
SHOW GRANTS TO ROLE PHARMA_Q1_MARKET_ACCESS INCLUDE HIERARCHY
```

Snowflake expands the hierarchy itself. The [SHOW GRANTS reference](https://docs.snowflake.com/en/sql-reference/sql/show-grants) says the expansion lists the grants of the named role, of every account role, database role and application role granted to it, recursively, and of PUBLIC. `grantee_name` names the role that holds each grant. So the code does not walk roles one statement at a time, and it does not build its own recursion. This follows the library-first rule.

- The reader session runs it, after `pin_session_role` and before any task statement. It is the reader's own hierarchy. arq ruled this. If Snowflake refuses the statement as the reader, the step stops at exit 3. It never switches to the operator session without a new ruling.
- The reference says SHOW GRANTS needs no running warehouse. It is metadata, priced at $0 under the warehouse bound.
- It runs with the metadata timeout, `METADATA_TIMEOUT_S`, and no retry. A refusal or a driver error raises, and the leg stops. A failed read never returns an empty list.
- More than 5,000 rows stops the leg. Stage A read 262 rows for PUBLIC alone.

A second statement in the same session reads the account for the placeholder rule below:

```sql
SELECT CURRENT_ACCOUNT(), CURRENT_ACCOUNT_NAME()
```

`pin_session_role` already runs a `SELECT CURRENT_ROLE()` of the same kind. Stage B checks that this one also needs no running warehouse.

## Parsing

A Pydantic model, `HierarchyGrantRow`, reads each row at the boundary: `privilege`, `granted_on`, `name`, `granted_to`, `grantee_name` and `grant_option`, strict, with other columns such as `created_on` ignored. A row that does not fit raises. The model lives in `warehouse/demo.py`. Stage B's `RoleGrantRow` covers the same columns; I will make one model serve both, since both files are mine.

Each parsed row becomes a `GrantRow`:

- `grantee` is the holding role, as `grantee_name` writes it.
- `privilege`, `on_type` and `on_name` are `privilege`, `granted_on` and `name`.
- `inherited_from` is the path from the reader role to the holder, such as `PHARMA_Q1_MARKET_ACCESS -> PUBLIC -> SNOWFLAKE.CORTEX_USER`. It goes into the run record only, never into a key.

## The account placeholder rule

The Stage A fixture, the exception-rows files and `accepted_rows.py` write every ACCOUNT row as `<account_locator>`. The real account never appears in a message, a commit or the run record. So the read applies one rule:

- An ACCOUNT row whose `name` equals the session's `CURRENT_ACCOUNT()` or `CURRENT_ACCOUNT_NAME()` gets `on_name = "<account_locator>"`. It is matched and recorded in that form only.
- An ACCOUNT row with any other name stops the leg. The error says an ACCOUNT row names another account and does not quote the name.
- The two account values are held in local variables only. They are never written to the log, the report or an error.

Which of the two forms SHOW GRANTS writes is not verified. Stage A wrote the placeholder in place of the real value, and the fixture does not say which form it replaced. Accepting either form is safe, because both name the session's own account.

Tests, as arq asked: a real-looking locator, such as `XY12345`, on all 10 ACCOUNT rows of the PUBLIC fixture. All 10 still match their accepted Q10 (a) rows. `XY12345` appears nowhere in the returned record, in its JSON or in any error text. A row naming `ZZ99999` stops, and the error does not contain `ZZ99999`.

## Linking every holder to the reader

The expansion is trusted only as far as the code can link it. Role-membership rows, where `granted_on` is ROLE, DATABASE_ROLE or APPLICATION_ROLE, form edges from the holder to the granted role. The reader role and PUBLIC are the roots. Then:

- Every `grantee_name` in the output must be reachable from a root through those edges. A holder that cannot be linked stops the leg. This also catches a naming mismatch, for example if a membership row writes `SNOWFLAKE.CORTEX_USER` and the holder column writes `CORTEX_USER`. Stage B shows which form Snowflake writes, and the tests pin it then.
- A membership row on an instance role, a service role or a class role stops the leg. The reference says the expansion does not list the grants those roles hold, so nothing would read them.
- A role reached with no grants of its own is recorded as "held, no grants listed".

## The check

`check_reader_grants` keeps its rules for every row that is not a role membership: in scope, or an exact `AcceptedGrant`, or the leg stops. Q10 (a) rows still match unchanged, because PUBLIC's own rows still come with `grantee_name` PUBLIC.

For role-membership rows:

- `AcceptedGrant` still refuses ROLE, DATABASE_ROLE and APPLICATION_ROLE when it is built.
- A new frozen dataclass, `AcceptedRole(answer, grantee, on_type, on_name)`, is the only way a role row can pass. It refuses any type that is not a role type.
- A role row passes only when it matches an `AcceptedRole` and the rows came from a hierarchy read. The grant read carries that as a typed field, set only by the hierarchy reader. Rows from a plain `SHOW GRANTS TO ROLE`, or from the Databricks read, can never pass a role row.
- The role's own rows are checked like any other row. If one fails, the leg stops, whatever the role row's acceptance says.
- `ACCEPTED_ROLES` ships empty. Until Ryan approves the expanded rows, every role row still stops the Snowflake leg, as it does today.

The record lists each passed role row with its answer, each expanded row that passed with its answer and path, and each role read with no grants listed.

## How the rows reach Ryan

1. Offline: build the reader, the placeholder rule, the linking and the check against a synthetic hierarchy fixture. `ACCEPTED_ROLES` stays empty.
2. Live, at $0, after arq's own release for it and only after step b settles: snow runs the hierarchy read once and records it as a fixture, with the account written as `<account_locator>`. arq ruled that this is a new read-only step of `stage_b_snowflake.py`, not part of step c, whose script is accepted and stays unchanged. It reserves nothing, because the read costs $0 and touches no warehouse. Like step b, it checks before and after that `PHARMA_BENCH_WH` is suspended.
3. I write `exception-rows-q10c.md` from that fixture: the 16 role rows and every row each one holds, in the same table form as exception-rows-q10.md. rvq reviews it.
4. Ryan approves the rows by name. The approved role rows become `AcceptedRole("Q10 (c)", ...)`, and the approved expanded rows become `AcceptedGrant("Q10 (c)", ...)`, each pinned row for row by a test against that file. arq ruled the key "Q10 (c)": Ryan approves these rows himself, so they stay apart from (a).

## A limit Ryan must see before step 4

SHOW GRANTS lists only privileges that were explicitly granted. A Snowflake-defined role, such as `SNOWFLAKE.CORTEX_USER`, may allow things that are not listed as grants, such as calling Cortex functions. So an expansion can list fewer abilities than the role gives. Approving such a role row accepts what the role allows, not only what the read shows. For the AI roles this is the same client-side limit Q10 (a) already accepts: `sql_guard`, `TableScope` and the AI fence block AI calls on the client. exception-rows-q10c.md must say this above the role rows.

## Ownership

- `warehouse/demo.py`, the new fixture and the tests: buq.
- `stage_b_snowflake.py`, for the new read-only recording step: buq.
- `candidate.py`, to call the Snowflake read and check in place of the refusal: bldz, after rvq accepts this design. The leg stays refused until then.

## Tests, written first

- The hierarchy fixture parses. A row missing `grantee_name` raises. Extra columns are ignored.
- A failed read raises. It never yields an empty list.
- More than 5,000 rows stops.
- The placeholder tests above.
- A holder that no membership edge reaches stops, and the error names the holder.
- A membership row on an instance role or a service role stops.
- With `ACCEPTED_ROLES` empty, each of the 16 role rows stops, as today.
- With a test-only `AcceptedRole` and every expanded row accepted, the role row passes, and the record lists the role row, its rows and their paths.
- With the same `AcceptedRole` and one expanded row not accepted, the leg stops and names that row and its holder.
- A plain read, not a hierarchy read, never passes a role row, even with a matching `AcceptedRole`.
- `AcceptedRole` refuses a non-role type. `AcceptedGrant` still refuses a role type.
- The Q10 (a) rows still pass unchanged through a hierarchy read.

## Rulings and the open point

arq ruled on 2026-12-18, subject to rvq's ACCEPT:

1. The recording read is a new read-only step with its own release. Step c stays unchanged.
2. The expanded rows are keyed "Q10 (c)".
3. The reader session runs the read. A refusal stops the step at exit 3.

Open for rvq: confirm that the reader role can run `SHOW GRANTS TO ROLE` on itself with `INCLUDE HIERARCHY`. The reference says the command "only returns objects for which the current user's current role has been granted at least one access privilege", and does not say who may list a role's grants. If the reader is refused, the step stops at exit 3, as ruled.
