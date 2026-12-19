# Archive: superseded scope records

These records are superseded. On 2026-12-19 Ryan ruled that the agent's tool is the only scope boundary. See [Q16 in more-questions.md](../questions/more-questions.md#q16-the-step-h-audit-refused-303-extra-rows-the-snowflake-reader-can-reach-through-public-approve-them).

The agent's SQL tool limits the agent to SELECT on the four Q1 tables. The tool is `TableScope`, `sql_guard` and `SemanticFence`. The reader's grant audits, the exception rows and the proofs that the reader can reach nothing else are dropped on both platforms. No run reads or checks the reader's grants any more.

The files stay here as a record of the earlier design. Nothing in them is a gate or an open task.

- [exception-rows-q10.md](exception-rows-q10.md): the Snowflake PUBLIC exception rows for Q10 (a).
- [exception-rows-q10c.md](exception-rows-q10c.md): the step h rows for Q10 (c) and Q16.
- [q10c-role-expansion-design.md](q10c-role-expansion-design.md): the Q10 (c) role expansion design.
- [exception-rows-azure.md](exception-rows-azure.md): the Azure exception rows for Q12 and Q13.
