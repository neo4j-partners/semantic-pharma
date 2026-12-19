# M3 · Question utilities

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| M3.1 Refresh question caller inventory | | 25 min | XS | Utility imports, config literals and historical references have a current disposition. |
| M3.2 Migrate validation and leak scanning | | 55 min | S | Validation and leak checks use active inputs and maintained definitions. |
| M3.3 Verify batch config and question parity | | 40 min | S | Offline tests preserve frozen fixtures and reject unsafe or invalid inputs. |

## Scope and dependencies

**Blocked** pending passing 6R and separate retirement approval. Proposed 120-minute implementation estimate for residual work before [7D](7D-downstream-callers.md). Use the [caller inventory](../../10-caller-ownership.md), [cutover review](../../13-cutover-review.md) and [migration map](../../05-migration.md). Run in parallel with M1, M2 and M4.

Own [question utilities](../../../scripts/questions/), [question loading](../../../src/pharma_eval/questions.py), associated question script tests and active batch configuration references assigned by the integration owner. Preserve the frozen B3 record and retain the `r5_calls.py` generator interface used by M1 and historical caller work. M4 owns the historical R5 and Genie scripts and their tests.

## M3.1 Refresh question caller inventory

- [ ] Pin the candidate SHA. Scan imports, hard-coded prompt paths, schema and shingle helpers, and old module strings in batch config and tests. Cross-check the scanner targets against actual prompt construction and native tool inputs. Return evidence only if the owned paths and acceptance checks already pass.

## M3.2 Migrate validation and leak scanning

- [ ] Update [leak scanning](../../../scripts/questions/leak_scan.py), [question set validation](../../../scripts/questions/question_set.py) and [similarity](../../../scripts/questions/similarity.py) to maintained schemas, prompt inputs and shared definitions. Reuse surviving domain logic. Move any remaining role imports in [question loading](../../../src/pharma_eval/questions.py) to the SDK-free settings package.
- [ ] Exercise a synthetic seeded overlap in the active prompt or tool inputs. Confirm the scanner reports the matching location without printing the sensitive phrase. Include a clean control and a missing scan target. Distinguish static scan evidence from generated prompts and live outputs in the result.

## M3.3 Verify batch config and question parity

- [ ] Inspect stale module strings in [frozen B3 config](../../../eval/config/batches/b3.yaml) and [batch config tests](../../../tests/scripts/test_b2_batch_config.py). Preserve frozen input bytes and historical command meaning. Check that [batch config parsing](../../../scripts/questions/batch_config.py) resolves active command routes and refuses retired targets in active configurations.
- [ ] Run [question script tests](../../../tests/scripts/) for validation, scenario similarity, leak scan, batch config and R5 input generation with retired imports blocked. Verify fixture counts and stable input identities with historical fixtures held at their pin.

## Acceptance and handoff

Send 7D the active prompt and tool input inventory, test outcomes, frozen record pins, and changed paths or evidence-only disposition. Give M1 and M4 confirmation that the active R5 generator interface remains usable. Hold for leaks, broken active commands or unexpected fixture changes. Reproduce historical validation from its own locked checkout if comparison fails.
