"""Record the ``db.info()`` id of each Aura instance under the scratch folder.

``pharma-neo build`` and ``pharma-neo reset`` wipe an instance only when its
database id equals the id they are given. This module reads each id and writes it
to its own file, ``aura-1.dbid`` for the scored instance and ``aura-2.dbid`` for
the dev instance, at mode 600. It prints no id and quotes no driver message.

A read that fails, or two instances that reach the same database, removes the
files of the instances it read and raises, so a stale id never stays behind.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from neo4j.exceptions import DriverError, Neo4jError

from pharma_infra.core.context import REPO_DIR, Context, InfraError
from pharma_infra.neo4j.aura_instances import BOTH, AuraInstance
from pharma_semantic.neo4j.config import Neo4jSettings, SettingsError
from pharma_semantic.neo4j.graph import connect
from pharma_semantic.neo4j.reset import DB_ID_QUERY
from pharma_settings import FILE_MODE
from pharma_settings.neo4j_instance import INSTANCE_VAR

DIR_MODE = 0o700
GITDIR_PREFIX = "gitdir:"

Reader = Callable[[Mapping[str, str], AuraInstance], str]


def main_checkout(repo_dir: Path = REPO_DIR) -> Path:
    """The root of the main checkout, also when ``repo_dir`` is a linked worktree.

    A linked worktree has a ``.git`` file that reads ``gitdir: <main>/.git/
    worktrees/<name>``. The folder beside the main checkout is the scratch folder
    for every worktree, so the default does not move with the worktree.
    """
    marker = repo_dir / ".git"
    if marker.is_dir():
        return repo_dir
    try:
        text = marker.read_text(encoding="utf-8").strip()
    except OSError as err:
        raise InfraError(f"{repo_dir} is not a git checkout: {err.strerror}") from err
    if not text.startswith(GITDIR_PREFIX):
        raise InfraError(f"{marker} is not a gitdir pointer. Set SCRATCH")
    gitdir = Path(text.removeprefix(GITDIR_PREFIX).strip())
    if not gitdir.is_absolute():
        gitdir = repo_dir / gitdir
    gitdir = gitdir.resolve()
    if gitdir.parent.name != "worktrees" or gitdir.parent.parent.name != ".git":
        raise InfraError(
            f"{marker} does not point into a worktrees folder. Set SCRATCH"
        )
    return gitdir.parents[2]


def scratch_dir(env: Mapping[str, str], repo_dir: Path = REPO_DIR) -> Path:
    """SCRATCH from the environment, else the folder beside the main checkout."""
    named = env.get("SCRATCH", "")
    if named:
        return Path(named)
    root = main_checkout(repo_dir)
    return root.parent / f"{root.name}-scratch"


def read_db_id(env: Mapping[str, str], instance: AuraInstance) -> str:
    """The ``db.info()`` id of one instance. A failed read raises InfraError.

    The error names the instance and the kind of failure, never the driver message,
    which can hold the address.
    """
    try:
        settings = Neo4jSettings.from_env({**env, INSTANCE_VAR: instance.label})
        with connect(settings) as graph:
            rows = graph.read(DB_ID_QUERY)
    except (SettingsError, Neo4jError, DriverError, OSError) as err:
        raise InfraError(
            f"{instance.label}: the id read failed ({type(err).__name__})"
        ) from None
    if len(rows) != 1 or not rows[0].get("id"):
        raise InfraError(f"{instance.label}: db.info() did not return one id")
    return str(rows[0]["id"])


def _write_private(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(text + "\n")
    path.chmod(FILE_MODE)


def _recorded_id(path: Path) -> str:
    """The id kept in ``path``, or empty when the file is absent."""
    try:
        return path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""
    except OSError as err:
        raise InfraError(f"Could not read {path.name} ({err.strerror})") from err


def _reached_id(ctx: Context, other: AuraInstance, read: Reader) -> str:
    """The id the other instance's settings reach, or empty when it cannot be
    read. An instance that cannot be read is not the database just read."""
    try:
        return read(ctx.env, other)
    except InfraError:
        return ""


def _refuse_the_others_database(
    ctx: Context,
    folder: Path,
    taken: set[str],
    selected: Mapping[AuraInstance, str],
    read: Reader,
) -> None:
    """Raise when an instance that is not selected reaches, or has recorded, one
    of the ids just read."""
    for other in (i for i in BOTH if i not in selected):
        reached = _reached_id(ctx, other, read)
        kept = _recorded_id(folder / other.dbid_file)
        if taken & {reached, kept}:
            raise InfraError(
                f"The {other.label} instance has the same database id. "
                "Check the selectors"
            )


def record_ids(
    ctx: Context,
    instances: Sequence[AuraInstance],
    *,
    read: Reader = read_db_id,
    repo_dir: Path = REPO_DIR,
) -> int:
    """Write each instance's database id to its file under the scratch folder.

    Raises InfraError, with the files of these instances removed, when a read
    fails or when two of them reach the same database. With one instance it also
    reads the other, when it can, and refuses an id that matches. It writes the
    files of the selected instances only.
    """
    folder = scratch_dir(ctx.env, repo_dir)
    paths = {i: folder / i.dbid_file for i in instances}
    names = ", ".join(p.name for p in paths.values())
    if ctx.dry_run:
        ctx.log(f"[dry-run] Would read db.info() and write {names} in {folder}")
        return 0

    def stop(reason: str) -> InfraError:
        for path in paths.values():
            path.unlink(missing_ok=True)
        return InfraError(f"{reason}. No id file kept")

    try:
        ids = {i: read(ctx.env, i) for i in instances}
    except InfraError as err:
        raise stop(f"A read failed: {err}") from err
    if len(set(ids.values())) != len(ids):
        raise stop("Both selectors reach the same database")
    try:
        _refuse_the_others_database(ctx, folder, set(ids.values()), ids, read)
    except InfraError as err:
        raise stop(str(err)) from err
    try:
        folder.mkdir(mode=DIR_MODE, parents=True, exist_ok=True)
        for instance, path in paths.items():
            _write_private(path, ids[instance])
    except OSError as err:
        raise stop(f"Could not write the id files ({err.strerror})") from err
    ctx.log(f"Recorded {names} in {folder}")
    return 0
