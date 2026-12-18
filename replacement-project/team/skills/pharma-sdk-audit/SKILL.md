---
name: pharma-sdk-audit
description: Review custom semantic-pharma cloud clients, polling, retry loops and infrastructure operations for direct replacement by a supported public SDK.
---

Start at replacement-project/08-sdk-review.md. Pick one operation and trace its production callers, installed package version, request construction, retry behavior, result handling and tests. Inspect package source or metadata offline. Leave uncertain service behavior explicitly unverified.

Classify the code as native SDK use, duplicate transport, missing SDK coverage or project policy. Identify an exact public SDK method for a proposed deletion. Check credentials, scopes, continuation hosts, timeouts, cancellation, idempotency, partial failures and resource ownership as applicable. A driver for queries may have no provisioning API.

Propose a public or synthetic fixture that can falsify equivalence. Include the current outcome and the proposed outcome for a successful operation and a failure. Preserve query IDs, retry attribution, governance and teardown protections. Prefer deleting the old transport and migrating callers together. Avoid a second client abstraction.

Return file and symbol, supported version, evidence, remaining domain rules, recommendation, risk and smallest verification task. Flag unapproved dependencies and live validation separately. Do not install packages or contact services during an offline review.
