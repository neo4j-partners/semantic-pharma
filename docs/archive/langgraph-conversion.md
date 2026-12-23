# The LangGraph conversion plan

**Status:** This plan of 2026-12-16 is closed. A new harness under `src/pharma_eval/` took its place, and the old agent code is deleted.

**Full plan:** Run `git show 9b10972f:docs/langgraph-conversion.md`. Its task table still shows every task as open.

## What the code does today

- The agent is built by `build_agent` in [graph.py](../../src/pharma_eval/graph.py). It uses LangChain's `create_agent`, which runs on LangGraph, with middleware for the call limits.
- The model is called through `ChatOpenAI` against a Databricks AI Gateway route, set up in [gateway.py](../../src/pharma_eval/gateway.py). Each request gets a fresh token, and the client does not retry.
- MLflow records each run in a local tracking database.
- LangSmith tracing is switched off.
- Each run manifest records a hash of `uv.lock`.

## Where the result differs from the plan

- The plan did not save graph state. The harness saves it with a LangGraph SQLite checkpointer.
- The plan included a paired live comparison of the old loop and the new one. No such comparison is recorded, and the old loop is deleted.
- The harness has no Anthropic client, so no model is called through the Anthropic API.

[evaluation.md](../evaluation.md) describes the harness as it is now.
