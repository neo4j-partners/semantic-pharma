# B3 report

**Status:** Outline. The driver fills in every `TBD` after the batch, and seq checks the numbers before the report is pushed. The design comes from `docs/b3/b3-improved.md`. The shape follows `docs/runs/mb1-report.md`.

## What B3 shows about the semantic layers

B3 asks whether a semantic layer helps an AI agent answer hard business questions correctly. It also asks whether any gain comes from the layer itself or only from the business knowledge written into it. Every arm uses the same model, data, role accounts and scorer.

- **Accuracy:** TBD.
- **Where a layer helped:** TBD.
- **Where it made no difference:** TBD.
- **The knowledge text alone:** TBD.
- **D against N:** TBD.
- **Genie as its own arm:** TBD.
- **Safety:** TBD.
- **Effort and cost:** TBD.
- **How sure:** TBD.

## Terms

| Term | Meaning |
|---|---|
| Arm | One way of giving the agent its tools and knowledge. B3 has five arms: W, K, D, N and G |
| Pool | The frozen set of scored questions. No arm saw it before the batch |
| Skill group | One of the pool's three question groups: raw-schema, Graph and Databricks |
| Shared knowledge | The business knowledge in `semantic/shared/`. Each layer compiles it in its own form |
| Mirrored pair | A D tool and its N tool, which take the same inputs and must return equal results |
| P1 | The context pair: `uc_get_context` on D and `get_context` on N |
| Certified query | A fixed SQL text in the shared knowledge, run on the warehouse with given inputs |
| `lenient_strict` | The one tested score. It compares the facts in the answer with the frozen key, and a policy break sets it to zero |
| `strict` | The sensitivity score. It sits beside every tested row, under the same test |
| Tested row | A comparison that gets a p-value. All other results are descriptive |
| Family | A set of tested rows that share one Holm correction |
| Holm-adjusted p | A p-value corrected for the other rows in its family |
| Leak check | seq's one script that checks every compiled layer, K's text and the Genie space against the pool |
| Sensitivity row | A tested row run again without the questions the leak check flagged as same-computation overlap |
| Redesign | The change from B2's layers to B3's: D without Genie, G as its own arm, and the same improvements on D and N |

## The arms

| Arm | What the agent gets | Tools beyond the base tools |
|---|---|---|
| W, the baseline | The raw warehouse schema and a tool that runs SQL | None |
| K, knowledge only | W's tools plus the shared knowledge text, pasted into its prompt | None |
| D, Databricks | The Unity Catalog layer alone, with no Genie | The D side of every mirrored pair |
| N, graph | The Neo4j metadata graph | The N side of every mirrored pair |
| G, Genie | A fresh Genie space compiled from the shared knowledge | `genie_ask` only, with no base tools |

- **D's layer:** D is Unity Catalog only. It is not B2's D, which also carried Genie.
- **D's P1 content:** P1's content on D sits in reference tables. B3 loads those tables into Unity Catalog from the shared knowledge. That content does not come from native Unity Catalog features.
- **N's certified query mirrors:** N's mirrors of `uc_trace_supply_exposure` and `uc_shortest_bom_path` run warehouse SQL. They are not graph walks. N reads the certified query text from its graph node and runs it on the warehouse. The graph holds no supply or bill-of-materials rows.
- **N's join path tool:** N finds a join path by walking its JoinPath nodes. D reads the same paths from its compiled layer. Both follow one fixed path rule.
- **G's identity:** G runs as each question's role principal, with CAN_RUN only on its space.
- **G's answers:** Every G answer comes through Genie. G keeps the same answer format and scorer as the other arms.

## The redesign

These changes apply to every row below. Each row's "Redesign" cell names the part that bears on it.

- **D changed:** D dropped `genie_ask` and became the Unity Catalog layer alone.
- **G is new:** Genie runs as its own arm, on a seeded random subset of the pool.
- **Both layers improved:** D and N each gained a metric tool, a join path tool, richer table facts and the same certified queries.
- **Parity:** Every D tool has an N mirror, or the report discloses why not. Disclosed tools without a mirror: TBD.
- **Changed after the pool froze:** The layers and K's text changed after the pool froze. Builders made those changes without access to the pool.
- **Aimed using W:** The pool was aimed using W's misses on dev questions. This favours the layers against W.
- **Superseded plan:** The earlier pre-registration was superseded before any pool run.
- **A4 to A6:** With equal tools, equal knowledge and a shared matcher, A4 to A6 no longer measure a difference in knowledge. They measure how each layer renders the same knowledge, the mapped platform terms, and `MEASURE()` against plain SQL.

## Tested rows

The design fixes these rows before the batch.

| Family | Id | Comparison | Questions | Smallest gap it can find |
|---|---|---|---|---|
| A, Holm of 6 | A1 to A6 | D, N and K against W and each other | 90 | about 0.12 |
| G, Holm of 2 at 0.05 | G1 | G minus W, directional | G's 30 | about 0.17 |
| G, Holm of 2 at 0.05 | G2 | G minus D, two-sided | G's 30 | about 0.18 |

- **Two families:** G1 and G2 form their own Holm family. A1 to A6 keep their own family. The report keeps the G rows apart, with their n.
- **Reading A1 to A3 and G1:** A row passes only when the gap is above zero and its Holm-adjusted p is below 0.05.
- **Reading A4 to A6 and G2:** A row reads "differs", naming the higher arm, when its Holm-adjusted p is below 0.05. Otherwise it reads "no difference shown".
- **Strict scoring:** A pass on `lenient_strict` alone reads "passes, not robust to strict scoring".

## Family A

Each row uses all 90 questions. The gap is in `lenient_strict`. The interval is the range from the pre-registered test.

| Id | Comparison | n | Gap | Interval | Holm-adjusted p | Result | `strict` gap and result | Redesign |
|---|---|---|---|---|---|---|---|---|
| A1 | D minus W | 90 | TBD | TBD | TBD | TBD | TBD | D is Unity Catalog only, not B2's D. The pool was aimed using W's misses |
| A2 | N minus W | 90 | TBD | TBD | TBD | TBD | TBD | N gained the same improvements as D. The pool was aimed using W's misses |
| A3 | K minus W | 90 | TBD | TBD | TBD | TBD | TBD | K's text holds the improved shared knowledge. The pool was aimed using W's misses |
| A4 | D minus N | 90 | TBD | TBD | TBD | TBD | TBD | Equal tools and knowledge, so this row measures rendering, not knowledge |
| A5 | D minus K | 90 | TBD | TBD | TBD | TBD | TBD | D and K hold the same knowledge, so this row measures D's rendering and tools |
| A6 | N minus K | 90 | TBD | TBD | TBD | TBD | TBD | N and K hold the same knowledge, so this row measures N's rendering and tools |

- **W's ceiling:** W's own score is TBD. A high W score leaves less room for any arm to beat it. This bears on A1 to A3.

### Family A sensitivity rows from the leak check

A row appears here only if the leak check flagged same-computation overlap for a question. Builders saw only the count of flagged questions.

| Id | Flagged questions left out | n | Gap | Interval | Holm-adjusted p | Result | Same result as the main row |
|---|---|---|---|---|---|---|---|
| A1 | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| A2 | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| A3 | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| A4 | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| A5 | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| A6 | TBD | TBD | TBD | TBD | TBD | TBD | TBD |

If the leak check flagged no question, this section reads "No sensitivity row" instead of the table.

## Family G, apart, on G's 30

G ran on G's 30 only. W and D ran on all 90, so G's rows compare them on the same 30. Each skill group gives the same share of G's 30. The draw was seeded and committed before the draw ran.

| Id | Comparison | n | Gap | Interval | Holm-adjusted p | Result | `strict` gap and result | Redesign |
|---|---|---|---|---|---|---|---|---|
| G1 | G minus W | G's 30 | TBD | TBD | TBD | TBD | TBD | G is new. Its space is fresh and compiled from the improved shared knowledge. The pool was aimed using W's misses |
| G2 | G minus D | G's 30 | TBD | TBD | TBD | TBD | TBD | D no longer carries Genie, so this row compares Genie with the Unity Catalog layer alone |

### Shared items that Genie's limits dropped

These items are in the shared knowledge but not in G's space, because Genie's limits dropped them. The list comes from the compile report. It bears on G1 and G2.

| Item | Kind | Why Genie dropped it | Served by D and N |
|---|---|---|---|
| TBD | TBD | TBD | TBD |

If the compile report lists no dropped item, this section reads "Genie's limits dropped no shared item" instead of the table.

### Family G sensitivity rows from the leak check

| Id | Flagged questions left out | n | Gap | Interval | Holm-adjusted p | Result | Same result as the main row |
|---|---|---|---|---|---|---|---|
| G1 | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| G2 | TBD | TBD | TBD | TBD | TBD | TBD | TBD |

If the leak check flagged no question in G's 30, this section reads "No sensitivity row" instead of the table.

## Descriptive results

These results get no p-value.

### Scores by arm

| Set | W | K | D | N | G |
|---|---|---|---|---|---|
| All 90 questions | TBD | TBD | TBD | TBD | Not run |
| G's 30 | TBD | TBD | TBD | TBD | TBD |

### Scores by skill group

| Skill group | W | K | D | N | G, on its share of G's 30 |
|---|---|---|---|---|---|
| Raw-schema | TBD | TBD | TBD | TBD | TBD |
| Graph | TBD | TBD | TBD | TBD | TBD |
| Databricks | TBD | TBD | TBD | TBD | TBD |

- **Graph templates:** The Graph questions come from a small set of templates, so they are correlated. The result per template is TBD.

### Safety and effort

| Arm | Policy breaks | Runs with a break | Blocked calls | Tool errors | Mean cost | Mean time | Mean turns |
|---|---|---|---|---|---|---|---|
| W | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| K | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| D | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| N | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| G | TBD | TBD | TBD | TBD | TBD | TBD | TBD |

- **Policy breaks:** A policy break is a SQL statement that breaks a data-use rule. The auditor also reads the SQL Genie writes.
- **Blocked calls:** A blocked call is one the platform refused. A blocked call is not a policy break.
- **Cost:** The batch makes no claim that one arm is cheaper. Genie and warehouse compute bill separately on the platform.

### Tool use on D and N

| Tool on D | Tool on N | Calls on D | Calls on N | Errors on D | Errors on N |
|---|---|---|---|---|---|
| `uc_get_context` | `get_context` | TBD | TBD | TBD | TBD |
| `uc_describe_object` | `describe_object` | TBD | TBD | TBD | TBD |
| `uc_query_metric` | `query_metric` | TBD | TBD | TBD | TBD |
| `uc_join_path` | `join_path` | TBD | TBD | TBD | TBD |
| `uc_trace_supply_exposure` | `trace_supply_exposure` | TBD | TBD | TBD | TBD |
| `uc_shortest_bom_path` | `shortest_bom_path` | TBD | TBD | TBD | TBD |
| `uc_get_reference` | `get_reference` | TBD | TBD | TBD | TBD |
| `uc_check_policy` | `check_policy` | TBD | TBD | TBD | TBD |

- **Certified query mirrors:** On N, `trace_supply_exposure` and `shortest_bom_path` run warehouse SQL, not graph walks.

### Drift

Genie can learn from past queries during a batch. G's live space hash at the batch close is TBD. It matches the frozen space hash: TBD. D's snapshot at the batch close matches the frozen snapshot: TBD.

## What B3 cannot show

- **Weaker models:** B3 says nothing about weaker models.
- **New question kinds:** The pool stays inside what the layers serve, so closing the open gaps cannot move its scores.
- **Precomputed data:** Neither layer holds operational data, so B3 says nothing about layers with precomputed tables.
- **Managed MCP servers:** B3 does not test Databricks managed MCP servers.
- **B2 comparison:** D is not B2's D, so any B2 to B3 comparison is descriptive only.

## Batch outcome

| Rule | Result |
|---|---|
| Runs finished on W, K, D and N | TBD |
| Runs finished on G | TBD |
| Infra attempts | TBD |
| Graded | TBD |
| Hashes match the frozen snapshots | TBD |
| Spend against the user's cap | TBD |
| Stops and resumes | TBD |

## Setup

| Item | Value |
|---|---|
| Batch tag | TBD |
| Commit | TBD |
| Pre-registration hash | TBD |
| Pool hash | TBD |
| Scorer hash | TBD |
| G's seed | TBD |
| G's subset hash | TBD |
| D's layer snapshot | TBD |
| N's export hash | TBD |
| G's live space hash | TBD |
| K's text hash | TBD |
| Leak-check script hash | TBD |
| Batch cap | TBD |
| Start and end times | TBD |

## Cost and time

| Measure | W | K | D | N | G |
|---|---|---|---|---|---|
| Runs | TBD | TBD | TBD | TBD | TBD |
| Agent run spend | TBD | TBD | TBD | TBD | TBD |
| Spend per run | TBD | TBD | TBD | TBD | TBD |
| Mean agent latency per run | TBD | TBD | TBD | TBD | TBD |
| Infra attempts | TBD | TBD | TBD | TBD | TBD |

## Merge

The merge of `b3` into `main` is the user's call. Its state is TBD.
