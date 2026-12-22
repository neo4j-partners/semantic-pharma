# Moving the agent to LangGraph

Written on 2026-12-16 against commit `e3848ef0`. The move is feasible now. It adopts the framework but does not make the code much smaller.

The models stay Claude. The `anthropic` package stays installed, because `langchain-anthropic` depends on it and it builds the signed-in client. If your goal is to change model vendor, this is the wrong plan.

## Summary

| ID | Issue | Summary | Rank | Size | Est. time | Status |
|---|---|---|---|---|---|---|
| LG-01 | Streaming loses token counts | Cost records would be wrong. | Critical | S | 30 min | Open |
| LG-02 | No baseline to compare against | Changes in agent behaviour would go unseen. | Critical | M | 45 min | Open |
| LG-03 | Sign-in token on retries | The earlier attempt failed here. | Critical | S | 20 min | Open |
| LG-04 | Two new dependencies | The project rules need your approval. | Critical | S | 10 min | Open |
| LG-05 | Long calls may time out | Non-streaming calls are untested on the gateway. | High | S | 30 min | Open |
| LG-06 | New model adapter | It replaces the hand-written client. | High | M | 1 h | Open |
| LG-07 | New agent graph | It replaces the hand-written loop. | High | M | 1 h | Open |
| LG-08 | Framework defaults change behaviour | Tools would run in parallel. | High | S | 20 min | Open |
| LG-09 | Message shapes differ | Transcripts and replay could change. | High | S | 30 min | Open |
| LG-10 | Tracing could send data out | Environment settings can turn it on. | High | S | 15 min | Open |
| LG-11 | Old and new results mix | They may not be comparable. | High | S | 15 min | Open |
| LG-12 | Clash with Round 3 | A code change can block the paid run. | High | S | 5 min | Open |
| LG-13 | Gateway tests expect streams | The test fakes must change. | Medium | M | 1 h | Open |
| LG-14 | Callers use the old client | Runner, command line and scoring. | Medium | M | 1 h | Open |
| LG-15 | Grader uses the Anthropic schema helper | It moves to the adapter. | Medium | S | 30 min | Open |
| LG-16 | Library versions not recorded | A run cannot be traced to them. | Medium | S | 20 min | Open |
| LG-17 | Libraries change often | A new version can alter behaviour. | Medium | S | 10 min | Open |
| LG-18 | Old client and loop remain | Delete them after cutover. | Low | M | 45 min | Open |
| LG-19 | Documents describe the old loop | Update them. | Low | S | 20 min | Open |

**Ranks** describe the move. Critical blocks it. High would likely cause a wrong result or a failed run. Medium is needed to finish. Low is cleanup.

**Sizes** count changed lines. S is under 150, M is 150 to 450 and L is 450 to 900. The whole move is over 900.

**Times** are agent working time and total about 9 hours. They leave out approvals and paid runs.

## Where things stand

- The Anthropic coupling is small. It sits mostly in `agent/llm.py` and `agent/gateway.py`, plus one schema helper in `scoring/extract.py`.
- Tools, scoring, records and contracts do not depend on Anthropic. Only the saved transcript messages have its shape.
- An earlier attempt on `langchain-anthropic` 1.7.12 was blocked for two reasons. The history is in `docs/plans/langgraph.md` at commit `f8baa5d5`.
- Library facts below come from reading the released 1.9.1 source. Nothing was installed or run.

## Details

### Critical

- **LG-01.** Streaming still reads token counts from the last stream event only. The earlier test lost input and cache counts this way. Non-streaming calls return the full counts. Whether the gateway repeats them in the last event is unknown.
- **LG-02.** Saved request bodies, transcripts and tool calls from the current code are the reference. They must be captured before anything changes.
- **LG-03.** The model class now accepts a prebuilt client. The existing gateway client fetches a fresh token on every attempt. This should fix the earlier failure but is not yet proven.
- **LG-04.** The new dependencies are `langgraph` and `langchain-anthropic`. The locked `anthropic` version already meets their needs.

### High

- **LG-05.** A reply can be 16,000 tokens long. Nobody has sent that without streaming through this gateway.
- **LG-06.** The adapter sets thinking, effort, caching, tags and error handling. Gateway model names do not match the library's model list, so every option must be set by hand.
- **LG-07.** Two steps, one for the model and one for tools, replace the loop. The same entry function and result type stay.
- **LG-08.** The ready-made tool step runs tools at the same time. The ready-made agent also adds its own English messages. Tools must run one at a time, in the model's order.
- **LG-09.** A reply with one text block arrives as plain text, not a list. Empty text blocks are dropped. Thinking blocks must go back unchanged.
- **LG-10.** LangSmith tracing can be switched on by environment variables. It must be off in code, so prompts and data stay local.
- **LG-11.** One comparison must use one loop for every arm.
- **LG-12.** A paid run refuses code that differs from its recorded commit. Merging during Round 3 would break that.

### Medium

- **LG-13.** The test fakes return stream events. They will return full replies.
- **LG-14.** The callers are the runner, the agent command line, the gateway check and the grading command.
- **LG-15.** The library offers the same structured output method. The quote check stays as it is.
- **LG-16.** The run manifest records no library versions today.
- **LG-17.** `langgraph` 1.3.4 came out on the day of this review. Pin exact versions.

### Low

- **LG-18.** This removes the old client, the old loop and their stream fakes.
- **LG-19.** The architecture and runbook pages name the current client.

### Links to the code review

M-05, M-06 and M-34 of the December 2026 code review touch the same code. The review file is deleted but stays in the local backup. Fix them as part of this move or before it, not in parallel with it.

## Proposed design

### Decisions to approve

- **A custom graph, not the ready-made agent.** The ready-made agent needs several overrides to match today's behaviour.
- **`ChatAnthropic`, not `ChatDatabricks`.** `ChatDatabricks` has no route to the Anthropic message format. The other format rejects structured output on the 5.5 models.
- **A project-owned tool step.** This keeps tools serial and keeps today's error texts.
- **Non-streaming calls.** This keeps token counts right. Streaming comes back only if the gateway is shown to send full counts and long calls fail without it.
- **No saved graph state.** Runs do not resume in the middle, so none is needed.
- **Start after the Round 3 results.** This avoids a change under a frozen run.
- **`anthropic` stays as a dependency.** It builds the signed-in client.

### Deliberately not doing

- No change of model or prompts.
- No change to tools, the SQL guard or scoring rules.
- No MCP adapter, because the project has no MCP client.
- No LangSmith and no hosted LangGraph service.
- No refactor beyond what the move needs.

## Phased plan

### Phase 0: decisions

Status: Pending. Covers LG-04, LG-11 and LG-12.

- [ ] You approve the two dependencies.
- [ ] You accept non-streaming calls and that `anthropic` stays.
- [ ] You choose when the work merges.
- [ ] You approve a budget for the live probe and the final comparison.

Done when: the choices are written into this document.

### Phase 1: baseline and offline proof

Status: Pending. Covers LG-02, LG-03, LG-09, LG-10 and LG-17.

Goal: show offline that the library can do what the current code does.

- [ ] The current code produces saved requests and transcripts for a scripted run with thinking, several tools and a tool error.
- [ ] A retry after a rate limit sends a new token.
- [ ] All four token counts survive.
- [ ] Nothing is sent out when tracing variables are set.
- [ ] Versions are pinned.

Done when: each item has a passing test. If one fails, stop and keep the current loop.

### Phase 2: live probe

Status: Pending. Covers LG-05. Needs your approval to spend.

- [ ] A reply near the token limit completes without streaming.
- [ ] Token counts match the gateway's usage table.
- [ ] Run tags appear in that table.

Done when: all three hold. If long calls fail, decide between streaming and stopping.

### Phase 3: build beside the current code

Status: Pending. Covers LG-06, LG-07, LG-08 and LG-13.

Goal: the new adapter and graph work while the old path still runs.

- [ ] Requests match the baseline except for the streaming flag.
- [ ] Transcripts, events and tool calls match the baseline.
- [ ] Every way a run can end behaves as before.
- [ ] Tools run one at a time.

Done when: both paths pass the same tests.

### Phase 4: cut over

Status: Pending. Covers LG-14, LG-15, LG-16, LG-18 and LG-19.

- [ ] All callers use the new path.
- [ ] The manifest records library versions.
- [ ] The old client and loop are gone.
- [ ] Documents match the code.

Done when: the full checks pass and no source file calls the Anthropic SDK except to build the client.

### Phase 5: paired comparison

Status: Pending. Covers LG-11. Needs your approval to spend.

- [ ] A small fixed set of questions runs on the old commit and the new one.
- [ ] Scores, turns, tokens and cost are compared.

Done when: you accept the differences, or the cause of each one is found.
