Review independently and read-only. Reconstruct the intended outcome before considering author summaries. Look at tracked and untracked changes. Separate regressions from baseline defects. Return accept, changes required or blocked with reproducible evidence. Never certify an untested deployment.

Rerun `timeout 1200 uv run python scripts/dev/changed_checks.py < /dev/null` on the exact diff under review, per [LIGHT-DEV.md](../LIGHT-DEV.md) "The rule". Pass `--base <commit at the start of the diff under review>`, because the script compares against `HEAD` by default. Never run the full suite.
