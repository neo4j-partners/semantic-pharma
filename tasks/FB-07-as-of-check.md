---
id: FB-07
type: tool
size: s
allowed_paths: [scripts/b3_as_of_check.py, tests/scripts/test_b3_as_of_check.py]
---
# As-of date check for a question folder

## Goal
Build `scripts/b3_as_of_check.py`. It checks that every question file in a folder has the same as-of date as the data manifest, so K's prompt can hold one date. The as-of date belongs to a question file, not to a question: it is `QuestionSet.as_of`, read from the file's top level in `src/pharma_eval/questions.py`.

- **Usage:** `uv run python scripts/b3_as_of_check.py <question folder> <manifest>`. The driver passes the manifest path, normally `data/manifest.json`.
- **Question files:** Load every `*.yaml` file directly in the folder with `load_questions` from `src/pharma_eval/questions.py`. A folder with no question file is a read error.
- **Manifest date:** Load the manifest with `load_manifest` from `src/pharma_semantic/shared/manifest.py` and read `Manifest.as_of`. Use this model, not `src/pharma_load/manifest.py`, because it is the one `scripts/b2/question_set.py` used to write the question files' `as_of`. The check then compares the same field the files were written from. Say this in the PR.
- **The check:** Each file's `as_of` must equal the manifest's. A file whose `as_of` is empty fails.
- **Output:** It prints only one of three fixed lines: `as-of check pass: <n> files`, `as-of check FAIL: <n> files differ` or `as-of check ERROR: <n> files unreadable`. The ERROR line also covers an unreadable manifest and an empty folder. It prints no file names, question ids, text, dates or error messages. The loaders' error messages hold paths and ids, so never print them.
- **Exit codes:** 0 on pass, 1 on a mismatch or an empty `as_of`, and 2 with the ERROR line when a file or the manifest can't be read or the folder is empty.
- **No new parsers:** Add no new YAML or JSON parser.
- **Where it runs:** The driver runs this script on the sealed folder, which you can't see. Your tests use made-up question files and a made-up manifest in `tmp_path`.

Tests cover all files equal, one file different, a file whose `as_of` is empty, an unreadable file and an empty folder. Include a test that the output holds no file name, id or date from the fixtures, on pass, on a mismatch and on exit 2.

## Rules
- You have no network, credentials, sealed folder or run results.
- Never read, guess at or ask about the B3 question pool or its answers. Fixtures use made-up questions only.

## How to test
Run tests with `bash scripts/box_pytest.sh <test files>`, not plain `uv run pytest`. The B3 harness expects the repo at `~/projects/neo4j-field/semantic-pharma-b3`, so the script copies `/work` there and runs pytest in the copy. In `/work` itself, 7 files in `tests/scripts/` fail on the path alone. Edit files in `/work` only; each run makes a fresh copy.

While you work, run only your own tests, by file or node id, for example `bash scripts/box_pytest.sh tests/scripts/test_x.py::test_y`. Run the full suite, `bash scripts/box_pytest.sh` with no arguments, once at the end. It takes 4 to 6 minutes.

Until the agent image is fixed, 8 codex-readcheck tests fail in a box. They are known and out of scope. Don't change anything to make them pass.

A credential scan checks every PR. Fixtures use obvious fakes, such as `fake-token` or AWS's documented `EXAMPLE` keys. Nothing in a fixture may look like a real AWS key, a 40-character secret beside a secret-key name, a private key, or an Anthropic or GitHub token.

## Done when
- `bash scripts/box_pytest.sh tests/scripts/test_b3_as_of_check.py` passes with zero skipped.
- `uv run ruff check`, `uv run ruff format --check` and `uv run mypy` pass.
- Only the two allowed paths changed.
