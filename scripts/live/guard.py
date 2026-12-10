"""The checks every live script makes before it loads credentials.

A live script calls require_ready() first and loads credentials only after it
returns. It refuses, with exit 1 and the reason, when anything under
scripts/live/ has a local change, so a live run always uses committed scripts.

require_data() ties data/ to its manifest and the committed pin. It recomputes
each table and knowledge file hash with the writer's own hashing, checks the
hashes combine to the manifest's manifest_hash, and checks that hash is the one
contracts/tables.json pins. A refusal names the first differing file and never
prints a hash.

SCRATCH is the folder beside the checkout where the live scripts write their
logs and results, outside git. LIVE_ENV_FILE, the live env file the user writes
there, holds the benchmark IDs. The live scripts check its path and never read it.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import BaseModel, ValidationError

from pharma_data.spec import TABLES
from pharma_data.writer import MANIFEST_NAME, manifest_hash, table_hash
from pharma_semantic.shared.manifest import Manifest, load_manifest

ROOT = Path(__file__).resolve().parents[2]
SCRATCH = ROOT.parent / f"{ROOT.name}-scratch"
LIVE_ENV_FILE = SCRATCH / "b3-live.env"
DATA = ROOT / "data"
PINNED = ROOT / "contracts" / "tables.json"


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    ).stdout.strip()


def failures() -> list[str]:
    found = []
    if git("status", "--porcelain", "--", "scripts/live"):
        found.append("scripts/live/ has a local change")
    return found


def require_ready() -> None:
    found = failures()
    if found:
        sys.exit("live script refused: " + "; ".join(found))


class _Pin(BaseModel):
    manifest_hash: str


def _refuse(failure: str) -> NoReturn:
    sys.exit(f"live script refused: {failure}")


def _file_hashes(manifest: Manifest, source: Path) -> list[str]:
    """Each table and knowledge file's hash, recomputed the way the writer does.
    Refuses at the first file that differs from its manifest entry."""
    specs = {spec.path: spec for spec in TABLES}
    if differ := sorted(set(specs) ^ {entry.path for entry in manifest.tables}):
        _refuse(f"{differ[0]} is not both a table spec and an entry in {source}")
    files = [(e.path, e.content_hash, specs.get(e.path)) for e in manifest.tables]
    files += [(k.path, k.content_hash, None) for k in manifest.knowledge]
    hashes = []
    for rel, expected, spec in files:
        path = DATA / rel
        try:
            got = (
                table_hash(spec, pq.read_table(path))
                if spec
                else hashlib.sha256(path.read_bytes()).hexdigest()
            )
        except (OSError, ValueError, KeyError, pa.ArrowException):
            _refuse(f"{path} cannot be hashed")
        if got != expected:
            _refuse(f"{path} does not match {source}")
        hashes.append(got)
    return hashes


def require_data() -> None:
    """Refuse unless data/, its manifest and the committed pin agree."""
    source = DATA / MANIFEST_NAME
    try:
        manifest = load_manifest(source)
    except (OSError, ValueError):
        _refuse(f"{source} cannot be read")
    if manifest_hash(_file_hashes(manifest, source)) != manifest.manifest_hash:
        _refuse(f"{source}: the file hashes do not combine to its manifest_hash")
    try:
        pin = _Pin.model_validate_json(PINNED.read_bytes())
    except (OSError, ValidationError):
        _refuse(f"{PINNED} cannot be read")
    if pin.manifest_hash != manifest.manifest_hash:
        _refuse(f"{PINNED} pins another manifest_hash than {source}")
