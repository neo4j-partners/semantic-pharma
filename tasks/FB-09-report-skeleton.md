---
id: FB-09
type: tool
size: s
allowed_paths: [docs/b3/b3-report.md]
---
# B3 report skeleton

## Goal
Write `docs/b3/b3-report.md`, an outline for B3's executive report in the shape of `docs/runs/mb1-report.md`. It is a stand-alone document with terms defined and tables. The driver fills in every number after the batch. Read `docs/b3/b3-improved.md`, section "R8, report and merge", and write a section for each item there:

- Family A, then family G apart with its n, with the redesign beside every row.
- D's arm description: P1's content sits in reference tables that B3 loads into Unity Catalog from the shared knowledge, not in native Unity Catalog features.
- The list of shared items that Genie's limits dropped, beside G1 and G2.
- A place for any sensitivity row from the leak check, beside its family.
- N's mirrors of the two certified query tools run warehouse SQL, not graph walks.

Every number is `TBD`. Every table has its columns and row labels, with `TBD` cells. Don't copy any numbers, question ids or question text from other reports.

## Rules
- Never read, guess at or ask about the B3 question pool, its answers or any run results.
- No em dashes. One claim per sentence.

## Done when
- `docs/b3/b3-report.md` exists, covers every R8 item above, and holds no number other than section numbers, arm counts and dates from `b3-improved.md`.
- Only `docs/b3/b3-report.md` changed.
