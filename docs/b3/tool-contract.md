# B3 tool contract, phase R1

**Status:** Draft for seq's review, 2026-12-06. The B3 driver wrote it for phase R1 of `docs/b3/b3-improved.md`. It binds lanes A to E. A change to this file needs seq's check before any lane builds on it. Revision 2 handles seq's review `seq-b3-r1-contract-review.md` in the b3 scratch folder, sha256 `070760d5…`, as the table at the end shows. Revision 3, on 2026-12-06 during R2, adds the output shapes, the lookups and the place of the 8 shared gap items, in the section "Revision 3" before seq's table. It needs seq's check.

## What this contract fixes

- **Every tool:** Each tool of arms W, K, D, N and G is listed, with its inputs, its outputs and the lane that builds it.
- **Mirrors:** Every D tool has an N mirror, and every N tool has a D mirror. No tool lives on one layer only [M1].
- **Equal behavior:** Each mirrored pair returns equal results on the same fixture inputs, under the comparison rule in its row [M7].
- **Descriptions:** The two tools in a pair have the same description, except for the platform terms listed below [M7].
- **No operational data:** No layer stores warehouse rows. A tool that returns data runs SQL on the bench warehouse at call time.

The schemas themselves live in one place, `src/pharma_semantic/shared/tool_contract.py`, as today. Lane E owns that file. This contract says what the schemas must be. The code is the record.

## Base tools

| Arm | `list_tables` | `describe_table` | `run_sql` |
|---|---|---|---|
| W, K | Yes | Yes | Yes, refuses semantic-layer statements |
| D | Yes | Yes | Yes, refuses the metric views and other semantic-layer objects |
| N | Yes | Yes | Yes, refuses semantic-layer statements |
| G | No | No | No |

- **G gets no base tools:** Decision 6 of the plan says every G answer comes through Genie. The harness gains a per-arm switch for the base tools, which lane E builds. W, K, D and N keep today's base tools. The user said `genie_ask` is G's "only data tool", and `list_tables` and `describe_table` read only metadata, so this reading is logged for the user as item 17 in `future-operator-questions.md` [S2]. It does not block R2.
- **D's `run_sql` refuses the metric views [M1]:** Today it may read them, and N's cannot, so that is a capability on one layer only. Under the plan's parity rule it is dropped. Metrics reach D and N only through the P3 pair. Lane E extends the refusal that W and N have today to D's metric views.

## The mirrored pairs

Each row is one pair. "D" is the arm D tool and "N" is the arm N tool. Lane B builds the D side, lane C builds the N side, and lane E writes the schema and the cross-layer test.

| # | D | N | State today | Inputs | Output | Equal when |
|---|---|---|---|---|---|---|
| P1 | `uc_get_context` | `get_context` | Both exist with different inputs | `question`, `role`, optional `focus` list | Concepts, metrics, tables, join paths, business rules, policies, prior decisions and certified query names that apply | The sets of knowledge item keys are equal |
| P2 | `uc_describe_object` | `describe_object` | D side renamed from `uc_describe`, N side is new | `object`: a table, metric or certified query name | Comment, columns with type, comment, allowed values, unit and status, tags, constraints. A metric adds its definition. A certified query adds its inputs and text | Equal after the platform-term mapping |
| P3 | `uc_query_metric` | `query_metric` | Both new | `metric`, `role`, optional `dimensions` list, optional `filters` list of `{column, op, value}` | The SQL it ran and up to 200 rows | Same spec offline. Equal rows live at R5, under the row rule |
| P4 | `uc_join_path` | `join_path` | Both new | `from`, `to`: each a concept or a table name | The ordered steps of the chosen approved join paths, with each transform | Equal output |
| P5 | `uc_trace_supply_exposure` | `trace_supply_exposure` | N side is new | `supplier_id`, optional `material_id` | The certified query's rows | Same SQL offline. Equal rows live at R5, under the row rule |
| P6 | `uc_shortest_bom_path` | `shortest_bom_path` | N side is new | `material_id`, `finished_good` | The certified query's rows | Same SQL offline. Equal rows live at R5, under the row rule |
| P7 | `uc_get_reference` | `get_reference` | Both exist | `set_name`, optional `key` | The reference rows | Equal rows, as today's test checks |
| P8 | `uc_check_policy` | `check_policy` | Both exist | `tables`, `role`, `purpose` | Allowed or not, the policies and the compliant alternative | Equal output, as today's test checks |

### Notes on the pairs

- **P1, one input shape:** `uc_get_context` took a list of object names in arm T. It now takes the same inputs as N's `get_context`. A matcher in `src/pharma_semantic/shared/` turns the question and focus into concept names, so both layers pick the same concepts. Each layer then serves those concepts' content from its own store. Lane A builds the matcher from N's current `context_terms` rule.
- **P2, richer facts:** Allowed values, units and status come only from the shared knowledge. Lane A declares them there, each citing its `b2-diagnosis.md` item. No layer samples the warehouse to find allowed values, because that would copy data into the layer.
- **P3, the metric tool:** The metrics are the ratified metrics in the shared knowledge, given as an enum in the schema. Dimensions and filter columns must be ones the metric declares. D runs `MEASURE()` over the metric view. N builds plain SQL from the same shared metric spec. Both run on the bench warehouse.
- **P3 offline:** D's `MEASURE()` cannot run offline. The offline test checks that both sides compile from the same shared spec: the same source table, expression, dimensions and filters.
- **P4, the join path rule [S3]:** This rule is fixed for both sides:
  - **Inputs:** `from` and `to` are each a concept name from `domain.yaml` or a full table name. A concept matches a path when it is the path's `from_concept` or `to_concept`. A table matches a path when one of the path's steps reads that table. A concept never resolves to a table list.
  1. **Direct paths:** Return every approved path in `join_paths.yaml` that matches `from` at one end and `to` at the other, in either direction. Sort them by path name.
  2. **Chained paths:** If there is no direct path, find chains of approved paths. In a chain, the first path matches `from`, the last path matches `to`, and each pair of consecutive paths shares at least one table among their steps, in either direction. Return the chain with the fewest paths, up to 3. If chains tie on length, compare each chain's tuple of path names element by element and return the smallest.
  3. **No path:** Return the error "no approved join path". Never build a join that the shared knowledge does not hold.
  - N walks its JoinPath nodes. D reads the same paths from its compiled layer. Neither side may use any other join source.
  - **Tests:** The cross-layer test covers a direct match, a chain of 2, a chain of 3, a tie and the no-path error.
- **P5 and P6 offline [M2]:** D's function body, the shared SQL file and N's node text are the same SQL once whitespace is normalized.
- **P5 and P6, certified queries:** Both sides run the same SQL from `semantic/shared/certified/`. D calls its Unity Catalog function. N reads the certified query text from its graph node and runs it on the warehouse. The graph holds no supply or bill-of-materials rows. The report says that N's mirrors run warehouse SQL, not graph walks [N5].
- **New certified queries:** Lane A may add a certified query to `semantic/shared/certified/` only with a citation. Each one becomes a new named pair under this pattern, through a change to this contract and seq's check.

### Live equality at R5 [M2]

- **The calls:** Each metric gets three calls on both sides: one with no dimension, one with one declared dimension and one with one declared filter. P5 and P6 each get one call. A script generates the calls from the metric specs and the certified query inputs only, and they are committed before R5. No call comes from a question.
- **The row rule:** Both sides' rows are sorted by every output column and cut at the same 200-row cap. Integers and strings must be exactly equal. Decimals must agree within a relative 1e-9.
- **A failure:** A failed equality is a tool error under Decision 9 of the plan. The fix is logged.

### What A4 to A6 now measure [S1]

With equal tools, equal knowledge and a shared matcher, A4 to A6 no longer measure a difference in knowledge. They measure how each layer renders the same knowledge, the mapped platform terms, and `MEASURE()` against plain SQL. Pre-registration 3 and the report say so. A change to the matcher's vocabulary falls under the citation rule.

## Arm G

| Tool | Inputs | Output | Built by |
|---|---|---|---|
| `genie_ask` | `question`, `role` | Genie's answer text, its SQL and up to 200 rows | Lane E wires the arm. Lane D builds the space |

- **Space:** G's Genie space is fresh, compiled from the shared knowledge after lane A.
- **Identity:** G runs as each question's role principal, with CAN_RUN only [S3].
- **Dropped items:** The compile report lists every shared item that Genie's limits drop [S4].
- **Out of D:** `genie_ask` leaves arm D. Arm T is removed.
- **G's prompt [M3]:** G's prompt must not describe tools G lacks. It is the base text with two changes. The sentence that starts "The same SQL tool reaches both catalogs" and the rule that starts "Queries are read-only" are replaced by one fixed sentence: "The genie_ask tool reaches both catalogs: Genie writes and runs the SQL and returns at most {row_limit} rows." The platform lines, the as-of date, the role rule and the final-answer block stay. Lane E's test checks G's prompt text.

## Arms after R3

| Arm | Prompt | Tools beyond the base tools |
|---|---|---|
| W | `warehouse` | None |
| K | `knowledge` | None. The knowledge text is in its prompt |
| D | `databricks` | P1 to P8, D side |
| N | `neo4j` | P1 to P8, N side |
| G | `genie` | `genie_ask` only, with no base tools |

## Descriptions and prompts

- **The prompts:** Each arm's system prompt is the same base text, plus one line per tool built from the tool descriptions. So equal descriptions give equal prompts, apart from the tool names.
- **The platform-term map:** The two descriptions in a pair must be equal once the D side's terms are swapped for the N side's terms:

| D term | N term |
|---|---|
| `uc_` tool-name prefix | No prefix |
| Unity Catalog object | knowledge graph node |
| metric view | metric |
| Unity Catalog functions | certified queries |
| Unity Catalog function | certified query |

- **The check:** Lane E's test applies this map to every pair and checks that the descriptions are equal. A difference not in the map fails the test. Adding a row to the map needs seq's check.
- **Base tools and banned words [S5]:** The test also checks that the base tool descriptions are the same for every arm that has them. No tool description names `MEASURE()` or Cypher.
- **Memory writes [S4]:** The N-only memory sentence appears only when `memory_writes` is on. Lane E adds a test that every B3 plan file under `eval/plans/` leaves `memory_writes` off, so the sentence is never a difference in B3.

## Who builds what

| Lane | Builds |
|---|---|
| A | The shared matcher for P1. The allowed values, units and status for P2. The ratified metric specs for P3. Any new certified query. The 16 gap items. Lane A owns `KNOWLEDGE_OPEN_GAPS` and K's text in `prompts.py` [N4] |
| B | The D side of P1 to P6. Its metric views and functions |
| C | The N side of P1 to P6. Its Cypher statements and graph nodes |
| D | G's Genie space compile, the dropped-item list and the subset draw script |
| E | Every schema in `tool_contract.py`, `arms.yaml`, the adapters, the base-tool switch for G, G's prompt, D's metric view refusal in `run_sql`, the rest of `prompts.py`, the cross-layer, description, prompt and plan tests, and the R5 call generator |

## Rules for every lane

- **No pool information:** Builders and lane reviewers never read the sealed folder, the pool, its keys, the B2 records, the pre-registration pool slot or `eval/results/b3-cal*` [M3, S6].
- **Citations:** Each layer change cites its `b2-diagnosis.md` item or its line in this contract. The lane reviewer checks the citation.
- **Tests first:** Each pair's cross-layer test is written before either side is built. It fails until both sides pass it.
- **No-stall rules:** Each brief copies the No-stall rules from `CLAUDE.md`.

## Revision 3, R2 rulings

Lanes B and C built P2 and P4 with different output shapes, and neither layer had a place for 8 of the shared items. These rules settle both. N's shapes came first, so D adopts them.

### Output shapes

- **P2:** Both sides return the keys `object`, `type`, `comment`, `warehouse_comment`, `tags`, `columns`, `constraints`, `definition`, `parameters`, `found` and `truncated`.
  - `type` is `TABLE`, `METRIC` or `CERTIFIED_QUERY`.
  - Each column has `name`, `type`, `nullable` as `YES` or `NO`, `comment`, `tags`, and lane A's `allowed_values`, `unit` and `status` when the shared knowledge declares them.
  - `comment` is the curated description in `table_descriptions.yaml`, else the comment in the frozen `tables.json`. Columns follow the same rule. Neither side reads a live Unity Catalog comment, which D's compile may have rewritten [seq S1]. The comment carries no prose about related data products, concepts, reports or policies. That context belongs to P1.
  - `warehouse_comment` is the table's comment in `warehouse_metadata.yaml`, given only when it differs from `comment`. Otherwise it is null.
  - A metric's `definition` is its shared spec's expression. A certified query's `definition` is its shared SQL text, and `parameters` is a list of `{"name": <input>}`.
  - Lookup ignores case. A table wins a tie. An unknown name gives `found: false`, not an error.
- **P4:** Both sides return `{"from", "to", "chained", "paths"}`. Each path has `name`, `from_concept`, `to_concept`, `description`, `steps`, `transform` and `max_depth`. Matching ignores case. A name holding a dot is a table, and any other name is a concept. A test checks that no concept name holds a dot. The error text is exactly "no approved join path".
- **P5 and P6:** Both sides return `{"certified_query", "sql", "columns", "rows", "row_count", "truncated"}`. Each row is a mapping from column name to value.
- **Unratified metrics:** The `metric` enum of P3 holds the ratified metrics only. The shared spec file may hold an unratified metric that D's compile needs, such as `paid_rate_rep_v1`. No tool on either side serves it as data, and no R5 call names it. A P1 result may name it only as knowledge: its name, its unratified status, `variant_of` and the `metric_guidance` text. That entry is equal value for value on both sides, and it holds no definition, source table or expression. This keeps the "do not report" rule on D and N as it is on K and G. D compiles it as a metric view in Unity Catalog, so the cross-layer test asks P2 for it on both sides and expects `found: false`, and checks that the P1 entry is equal on both sides [seq M2, recheck]. G's Genie space holds it only as a line under "Metrics you must not report" in its instructions, not as a data source. The compile report already lists it as "compiled but kept out".

### The 8 shared gap items

Neither layer served platforms, roles, standards, teams or the warehouse comments of four tables. Each one goes in the same place on both sides:

| Items | Place |
|---|---|
| `platforms` | P1 output, a `platforms` list in every result: each platform's name and description, with physical names |
| `teams` and `roles` | P1 output, an `organization` block in every result: every team's name and description, and every role's name, team and description |
| `standards` | P1 output: each concept entry has `aligned_with`, a list of `{standard, name, uri, term}` |
| The four `warehouse_metadata` comments | P2's `warehouse_comment` |

The P1 key sets then include these items' keys. The key-set test cannot see the content of these blocks, so the cross-layer test also checks that `platforms`, `organization` and each concept's `aligned_with` are equal value for value on both sides, after the term map [seq M1]. The platforms' physical names pass the same ResourceNames mapping on both sides before the result returns, and the test compares after it [seq S2]. The bigger P1 results also raise each run's input tokens on both arms, and pre-registration 3's cost estimate allows for that. A later change of place needs seq's check.

## Revision 3.1, lane C review

Lane C's review, `neo-layer-review.md`, found cases revision 3 left open. These rules settle them for both sides.

- **P4 edge cases:** A `from` equal to `to`, after case folding, gives the error "no approved join path". A chain never uses the same path twice. Names sort by code point, which is Python's default string order.
- **P5 and P6 inputs:** Each side reads which inputs are required from the shared input schema, not from a list in code. An empty string counts as missing on both sides. A missing required input gives an error and runs no SQL. A missing optional input is a NULL parameter of the input's declared type.
- **P5 and P6 binding:** No input is ever written into SQL text, because Databricks string literals treat a backslash as an escape, so doubled quotes do not stop injection [seq 3.1 M1]. Each side maps physical names in the certified text, keeps the `:name` markers unchanged, and runs it with the inputs as native named parameters, typed from the shared input schema. The locked `databricks-sql-connector` supports these. `fetch_limited` gains an optional parameters argument. An offline backend may rename markers, but never splices a value into the text. D calls its function with the same parameters. A test sends a backslash-quote input, a plain quote and a value that looks like a `:marker`, and checks that the SQL text is unchanged and each value reaches the backend only as a parameter.
- **P5 and P6 `sql`:** `sql` is the shared certified text after physical-name mapping, with its `:name` markers unbound. It is equal on both sides, and it never claims to be a statement one side ran. The agent supplied the inputs, so nothing is lost. D's read-back of its function body is the offline equality test. The tool descriptions call it "the certified query text" [seq 3.1 S1].
- **P2 parameters:** Each entry is `{"name", "type", "required"}`, from the shared input schema.
- **P2 tags and constraints:** Both sides derive them from the shared knowledge by one shared function, the rules D's compile uses today: policy tags and the certification tag, and the informational primary and foreign keys. D's P2 gives no other key, so `return_type` and `docs_unavailable` go.
- **P2 type:** `type` is one of `TABLE`, `METRIC` or `CERTIFIED_QUERY` on both sides, as revision 3 says. D maps its information-schema and function types to these.

## Revision 3.2, lane B review

Lane B's review, `dbx-layer-review.md`, found one case where the two sides differ.

- **P4 input spaces:** Both sides strip leading and trailing spaces from `from` and `to` before matching. A name that is empty after stripping gives the error "no approved join path". Today N strips and D does not, so `" Claim"` finds a path on N and none on D [lane B review S3].
- **P4 input errors:** Every P4 input that matches nothing gives the one error text "no approved join path" on both sides, with no other wording.

## Revision 3.3, lane C round 2

Lane C's round 2 report found four points revision 3.2 leaves open. These rules settle them for both sides.

- **P3 filter ops:** `op` is one of `=`, `!=`, `<`, `<=`, `>`, `>=`. There is no `IN` and no `LIKE`. A value is a string or a number and runs as a named parameter, never in the SQL text. A boolean value, an unknown op or an empty column is an error and runs no SQL.
- **P3 role and dimensions:** `role` must be a known role, matched without regard to case, as `check_policy` matches it. It is otherwise unused. A dimension named twice counts once. Each side builds its own SQL: D runs `MEASURE()` over the metric view, and N builds plain SQL from the shared spec. The rows must be equal at R5 under the row rule; the SQL text need not be.
- **P1 knowledge keys:** Each P1 item gives its key as `<field>:<key>`, the form item parity uses. `<field>` is the knowledge file's field, such as `concepts` or `join_paths`. `<key>` is the item's id, else its name, else its table. A relationship's key is `<source> <type> <target>`. The cross-layer key-set test compares these strings.
- **Table comments in P2:** A table's warehouse comment reaches each side through P2's `warehouse_comment`. Item parity therefore reads P2 results for the `warehouse_metadata` items on both sides, as well as P1 and reference results.
- **P3 columns [seq S2]:** P3's columns are the dimensions in the order given, after repeats are dropped, then one value column named after the metric. They are the same on both sides. With no dimension, the result is one row with one column.
- **The run's principal [seq S1]:** P3, P5 and P6 run as the run's principal, which is the question's role, on both sides. They never run as the `role` argument. A test on each side shows that a `role` argument different from the run's role changes nothing.
- **Equality under every principal [seq M1]:** D reads a metric view and N reads the base tables, and a Unity Catalog view can run with its owner's rights. So R5's equality calls run each generated P3, P5 and P6 call once under each principal in `eval/config/principals.yaml`: FIELD_SALES, COMP_ANALYST, MARKET_ACCESS and SUPPLY_PLANNER. Equal means the same rows, or the same refusal on both sides. A difference is a Decision 9 tool error, fixed and logged. These calls cost warehouse time only, with no model call.

## Revision 3.4, lane C round 2 review

Lane C's round 2 review found three points where D and N could differ. These rules settle them for both sides.

- **P3 value text:** Both sides bind every filter value as a STRING named parameter on the warehouse. A string goes as it is. A number goes as `json.dumps` gives it, so `7` is `"7"` and `1e16` is `"1e+16"`. The same warehouse then casts the same text on both sides.
- **P3 names:** `metric` and each dimension or filter column match exactly, with case, on both sides. The metric enum and each metric's declared dimensions give the spellings.
- **P4 input shape:** A missing `from` or `to`, or one that is not a string, is an input error on both sides, with the same error envelope type. Only an empty, space-only or unknown string gives "no approved join path".

## Revision 3.5, the unratified metric's description

- **Unratified metric entry in P1:** The P1 entry for an unratified metric, such as `paid_rate_rep_v1`, holds its name, its unratified status, `variant_of`, the `metric_guidance` text, its knowledge `description` and its key. The description is the same prose G's instructions give under "Metrics you must not report", and it tells the agent why the metric is not reported. The entry still holds no expression, measure, source table, filter or SQL. It is equal value for value on both sides. This replaces the field list in revision 3's "Unratified metrics" rule, and the rest of that rule stands.

## Revision 3.6, R2 round 4 and 5 rulings

seq agreed this revision at b3 `09827944`. It changes no tool name or input.

- **`ratified_by` in the unratified entry:** Revision 3.5's field list for an unratified metric also holds `ratified_by`. The list is closed beyond that.
- **P2 names:** Each side gives `object` and each FK's `references` in its own names: D's UC names, and N's plan names. Equality compares them after the ResourceNames mapping.
- **P2 names usable:** Every `object` and `references` name a side's P2 gives is accepted by that side's P2, by its P4 where the knowledge has an approved join path for that table, and by its `run_sql` where `run_sql` reads that table. A test on each side checks it.
- **P3 values:** A filter value that is `inf`, `-inf` or `NaN` is an error that runs nothing, on both sides. An empty filter column is an error that runs nothing. Both sides give the same error text for it.
- **P3 description:** The P3 pair starts from D's text in the lane B round 2 review addendum, with three changes. It drops "from its metric view". It says each value is a string or a number, passed as a string parameter. It says the metric is the last column and a repeated dimension counts once. Lane E writes both sides in `tool_contract.py`.

## Revision 3.7, the plural map row

- **Plural row:** The description map gains "Unity Catalog functions" to "certified queries". The test applies it before the singular row, because a plain swap of the singular gives "certified querys". seq checked and approved this row on 2026-12-06.

## Revision 3.8, lane E's cross-layer stops

Lane E wired the cross-layer test at `op/b3-cross-layer` `65cca629`. P1, P3 to P6, P8 and P7's imported sets pass. These rules settle what it found. They change no tool input. seq agreed on 2026-12-06, with the P7 MUSTs and SHOULDs below.

- **P2 on D:** D's `uc_describe` still follows the pre-revision-3 shape. Its `type` is `MANAGED`, `METRIC_VIEW` or `FUNCTION`, its `comment` folds in related knowledge, and a metric's `definition` is the whole metric view YAML. Branch `dbx-layer-11` rebuilds D's P2 to revisions 3, 3.1 and 3.6, with `warehouse_comment`. It also gives the test fixture's certified queries a `routines` row, so a certified query is found.
- **P2 column order:** Both sides list a table's columns in the frozen `tables.json` order.
- **P2 `object`:** The test compares `object` after the ResourceNames mapping, as P1's physical names are compared.
- **P2 name:** `uc_describe` becomes `uc_describe_object` in branch `arms-wire`, with its scoring references in `context.py`, `route.py` and `auditor.py`. Those scorers accept `uc_describe` too, for B2 records, with a test [seq S3].
- **P7 warehouse sets:** Both sides return the reference rows, as the pair table says. Today N returns a warehouse set's source table, key, fields and join, and D returns its rows. N's `get_reference` reads a warehouse set's rows on the warehouse with the same columns, order, key filter and row limit as D's compiled function. The key is a named parameter. It runs as the run's principal. R5's equality calls run each P7 warehouse call under each principal, as revision 3.3 does for P3, P5 and P6. Branch `neo-layer-9` builds it.
- **P7 same SELECT [seq M1]:** N runs the same SELECT text as D's branch for that set, built by the same code from the same reference-set spec. That code moves to `pharma_semantic.shared`. N never rebuilds the JSON or the filter in Python. A test checks N's SQL for each warehouse set against the matching branch of D's compiled `tools.get_reference`, after the ResourceNames mapping.
- **P7 scope [seq M2]:** N's warehouse statement holds only the asked set's branch, and it never names the semantic catalog. Imported sets are still served from the graph. A test checks both.
- **P7 inputs [seq S1]:** One shared function normalises `set_name` and `key` on both sides. An empty key counts as missing, so it applies no key filter, as revision 3.1 says for P5 and P6. Both sides give the same unknown-set error. Rows order by set name, key value and row JSON, and the row limit and the cut flag apply after the order.
- **P7 rights [seq M3]:** D's function may run with its owner's rights, and N runs as the principal. P7 reads governed data tables, including the foreign `supply_demo` ones. On any P7 difference at R5, the principal's rights govern: D is fixed to refuse under Decision 9, and N is never widened to match D. Pre-registration 3 cites this rule.
- **P7 third result [seq S2]:** For each P7 warehouse equality call, R5 also runs N's SELECT directly as the principal. That third result shows which side differs. It adds no model call.
- **"Served by" suffix:** `tool_shape` adds " Served by a Unity Catalog function." to each mirrored D tool. N has no such text, so the suffix goes, in branch `arms-wire`.
- **P2 description [seq S]:** D: "Describe a Unity Catalog object in the semantic layer: a table, a metric view or a Unity Catalog function. It returns the comment, columns, tags and constraints. A metric view adds its definition, and a Unity Catalog function adds its inputs and text." The map needs no new row.
- **P3 description:** The lane B round 2 addendum's text, with the three changes of revision 2's "P3 description" line. D and N: "Run one ratified metric and return the SQL and up to 200 rows. Inputs: metric (the exact metric name), role (your role), optional dimensions (the metric's declared dimensions, in the order you want them as columns) and optional filters, a list of {column, op, value} on declared dimensions with op one of = != < <= > >=. Each value is a string or a number, passed as a string parameter. The columns are the dimensions in order, then the metric. A repeated dimension counts once. An unratified metric, an undeclared dimension or filter column, or an unknown role is an error that runs nothing."
- **P4 description [seq S]:** No text existed. D and N: "Get the approved join paths between two concepts or tables, with each path's ordered steps and any transform. Two names can be joined by one approved path or by a chain of them. A name holding a dot is a table, and any other name is a concept. When no approved path joins them, the error is "no approved join path"."

## seq's answers and findings, revision 2

seq answered the four questions. A shared matcher is right. G without base tools is right, with M3 and S2. The four term rows are right. The P3 check needed M2.

| Finding | Handled in |
|---|---|
| M1, D's `run_sql` reads metric views | Option (a): D's `run_sql` refuses them. Base tools table and its note |
| M2, equality reaches the code paths that differ | P5 and P6 offline note, "Live equality at R5", the pair table |
| M3, G's prompt names only G's tool | Arm G, "G's prompt" |
| S1, what A4 to A6 measure | "What A4 to A6 now measure" |
| S2, log the G base-tool reading | Base tools note, and item 17 in `future-operator-questions.md` |
| S3, the join path rule | P4 rule and its tests |
| S4, memory writes off by test | Descriptions and prompts, "Memory writes" |
| S5, base tools and banned words in the description test | Descriptions and prompts, "Base tools and banned words" |
| N1, pair names differ only by `uc_` | P2 is `uc_describe_object` and `describe_object` |

## Revision 3.9, lane E's second stop

Lane E's whole-envelope check, cross-layer rule 11, found two things at `op/b3-cross-layer` `674351b2`. These rules change no tool input.

- **P7 envelope:** D's shape is the one both sides return. That shape is `function`, `columns` `["set_name", "key_value", "row_json"]`, `rows` with `row_json` as JSON text, `row_count` and `truncated`. D's shape comes from its compiled function, and `neo-layer-9` rule 2 allows no compiled byte change. N's warehouse sets already run D's SELECT, so their rows come back in this shape. N's imported sets change from a list of decoded rows to this envelope, and `function` names N's tool through the term map. Branch `neo-layer-9` builds it as rule 17.
- **B2 arm pins:** The test that pins B2's arm D and arm N prompts and `arms.yaml` entries is retired for D and N. The plan's "Removed" list drops the B2 snapshot check as the D and N gate, because the layers change on purpose now, and it rules out a B2-as-deployed D arm. The fresh R3 snapshot freeze and pre-registration 3 replace it. W stays pinned. B2's hashes stay in the test file as a comment, so B2's report can still be checked against them. Lane E makes the change, citing this line.
- **seq's check of 3.9:** seq agreed on 2026-12-06, with two MUSTs and one SHOULD.
  - **One row_json serializer [M1]:** N's imported sets write `row_json` with the same function D's reference load uses, moved to `pharma_semantic.shared`. The text is then byte-equal, and `ORDER BY row_json` sorts the same on both sides. The pair case compares `row_json` as text, never decoded.
  - **Arm hashes in pre-registration 3 [M2]:** Pre-registration 3 records each B3 arm's system prompt and `arms.yaml` entry sha256 from the R3 freeze. It discloses that D's and N's prompts and entries differ from B2's, citing B2's hashes.
  - **B3 arm pins [S1]:** At the R3 freeze, lane E adds `B3_ARM_PINS` for all five arms, so a later prompt change fails CI.
