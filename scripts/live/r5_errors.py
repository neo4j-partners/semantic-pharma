"""The R5 tool-error summary of the smoke pass's run records.

Usage: uv run python scripts/live/r5_errors.py

It takes no argument. It reads eval/results/b3-smoke/runs.jsonl with read_runs
and prints, per arm and tool, ``<arm> <tool> calls=<n> errors=<n>`` from each
record's tool_uses, then per arm ``<arm> runs=<n> failed=<n>``, where a failed run
is a record with a non-empty failure. The last line names every arm and tool
with an error or a failed run, or says ``no tool errors``. Only called tools
appear. It prints no answer text, SQL, question id, row value or key.

``summarize`` also returns the counts the lines come from, so r5.py reads them
and never parses a line: per arm and tool the calls and errors, and per arm the
runs (every record), the finished runs (no infra_error) and the failed runs.

Exit codes: 0 for no tool errors, 1 for any tool error or failed run, 2 when the
file is missing or a record can't be read.
"""

import sys
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from pharma_eval.records import Arm, read_runs

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "eval/results/b3-smoke/runs.jsonl"


@dataclass(frozen=True)
class ErrorSummary:
    """The summary lines, whether no tool errored and no run failed, and the
    counts the lines come from."""

    lines: tuple[str, ...]
    ok: bool
    calls: Mapping[tuple[Arm, str], int]
    errors: Mapping[tuple[Arm, str], int]
    runs: Mapping[Arm, int]
    finished: Mapping[Arm, int]
    failed: Mapping[Arm, int]


def summarize(path: Path) -> ErrorSummary:
    """The summary of the records in path. A missing or bad file raises."""
    records = read_runs(path)
    calls, errors = Counter[tuple[Arm, str]](), Counter[tuple[Arm, str]]()
    runs, finished, failed = Counter[Arm](), Counter[Arm](), Counter[Arm]()
    for record in records:
        runs[record.arm] += 1
        finished[record.arm] += record.infra_error is None
        failed[record.arm] += bool(record.failure)
        for use in record.tool_uses:
            calls[record.arm, use.tool] += 1
            errors[record.arm, use.tool] += use.is_error
    arms = [arm for arm in Arm if arm in runs]
    tools = sorted(calls, key=lambda key: (arms.index(key[0]), key[1]))
    lines = [f"{a} {t} calls={calls[a, t]} errors={errors[a, t]}" for a, t in tools]
    lines += [f"{a} runs={runs[a]} failed={failed[a]}" for a in arms]
    bad = [f"{a} {t}" for a, t in tools if errors[a, t]]
    bad += [f"{a} failed runs" for a in arms if failed[a]]
    lines.append(f"tool errors: {', '.join(bad)}" if bad else "no tool errors")
    return ErrorSummary(tuple(lines), not bad, calls, errors, runs, finished, failed)


def main() -> None:
    try:
        summary = summarize(RUNS)
    except (OSError, ValueError, KeyError, TypeError) as error:
        # Only the error's type: its text can quote a record.
        print(f"r5_errors: cannot read {RUNS}: {type(error).__name__}")
        sys.exit(2)
    print("\n".join(summary.lines))
    sys.exit(0 if summary.ok else 1)


if __name__ == "__main__":
    main()
