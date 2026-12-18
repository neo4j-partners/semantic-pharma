"""Check the data files against the manifest before a key is built from them.

A key records the manifest's hash, so the files it was computed from must be the
files that hash covers.
"""

from __future__ import annotations

from pathlib import Path

from pharma_data.spec import KNOWLEDGE_FILES, SPECS
from pharma_data.writer import manifest_hash
from pharma_load.content_hash import file_problem
from pharma_semantic.shared.manifest import Manifest


class DataMismatchError(ValueError):
    """A data file does not match the manifest. The message lists each one."""


def check_data(data: Path, manifest: Manifest) -> None:
    """Raise unless every file in the manifest holds the hash the manifest gives.

    The manifest hash is recomputed from the file hashes, and every table the
    golden queries read must be one the manifest lists.
    """
    problems: list[str] = []
    listed = {entry.path for entry in manifest.tables}
    problems += [
        f"{spec.key}: not in the manifest"
        for spec in SPECS.values()
        if spec.path not in listed
    ]
    problems += [
        f"knowledge {name}: not in the manifest"
        for name in KNOWLEDGE_FILES
        if manifest.knowledge_entry(name) is None
    ]
    for entry in manifest.tables:
        columns = [(column.name, column.type) for column in entry.columns]
        if problem := file_problem(
            entry.fq_name, data / entry.path, entry.content_hash, columns
        ):
            problems.append(problem)
    for item in manifest.knowledge:
        if problem := file_problem(
            f"knowledge {item.name}", data / item.path, item.content_hash
        ):
            problems.append(problem)
    hashes = [t.content_hash for t in manifest.tables]
    hashes += [k.content_hash for k in manifest.knowledge]
    if not problems and manifest_hash(hashes) != manifest.manifest_hash:
        problems.append(f"manifest hash {manifest.manifest_hash} does not cover them")
    if problems:
        raise DataMismatchError(
            f"{data} does not match its manifest:\n" + "\n".join(problems)
        )
