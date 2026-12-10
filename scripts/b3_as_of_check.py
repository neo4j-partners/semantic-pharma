"""Check that every question file in a folder has the data manifest's as-of date.

K's prompt holds one as-of date, so every question file it reads must carry the
date of the data. Each `*.yaml` file directly in the folder loads with
load_questions, and its top-level as_of must equal Manifest.as_of. The manifest
loads with pharma_semantic.shared.manifest, the model scripts/questions/question_set.py
wrote the files' as_of from.

The folder is sealed, so the script prints one fixed line and nothing from the
files: no names, ids, text, dates or loader error messages.

Exit codes: 0 pass, 1 a file differs or has an empty as_of, 2 a file or the
manifest can't be read or the folder has no question file.

Usage: uv run python scripts/b3_as_of_check.py <question folder> <manifest>
"""

import sys
from collections.abc import Sequence
from pathlib import Path

from pharma_eval.questions import QuestionSetError, load_questions
from pharma_semantic.shared.manifest import load_manifest

EXIT_PASS = 0
EXIT_DIFFER = 1
EXIT_ERROR = 2


def check(folder: Path, manifest: Path) -> tuple[int, str]:
    """Return the exit code and the one line to print."""
    unreadable = 0
    try:
        as_of: str | None = load_manifest(manifest).as_of
    except (OSError, ValueError):
        as_of, unreadable = None, 1
    dates = []
    for path in sorted(folder.glob("*.yaml")):
        try:
            dates.append(load_questions(path).as_of)
        except QuestionSetError:
            unreadable += 1
    if unreadable or not dates:
        return EXIT_ERROR, f"as-of check ERROR: {unreadable} files unreadable"
    differ = sum(1 for date in dates if not date or date != as_of)
    if differ:
        return EXIT_DIFFER, f"as-of check FAIL: {differ} files differ"
    return EXIT_PASS, f"as-of check pass: {len(dates)} files"


def main(argv: Sequence[str]) -> int:
    if len(argv) != 2:
        sys.stderr.write(__doc__.strip().splitlines()[-1] + "\n")
        return EXIT_ERROR
    code, line = check(Path(argv[0]), Path(argv[1]))
    sys.stdout.write(line + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
