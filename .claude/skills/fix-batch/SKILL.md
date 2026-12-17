---
name: fix-batch
description: Rules for a fix batch, where several agents fix a long list of review findings with separate builders and reviewers. Use when planning, briefing, building or reviewing a fix batch.
---

# Fix batches

A builder writes the code and a separate reviewer accepts or rejects it.

- Confirm each finding in the code before you fix it. Drop a finding that does not hold, and say so in the review.
- Group fixes by module into clusters of about 400 changed lines. The reviewer reads each cluster as one unit. A bug fix and a cleanup never share a cluster.
- A cleanup that changes no behavior has a test that passes before and after the change. The review checks that no behavior moved.
- Rebase the cluster on the current staging branch before you ask for review. Run the tests for every file the cluster touches. A change that another cluster made must still be there.
- The reviewer runs mutants only where behavior changed, and logs only major and minor findings.
- A fix that needs a design choice waits in a parked list until the user decides. List every live check, deploy and approval the user must give at the start of the batch.
