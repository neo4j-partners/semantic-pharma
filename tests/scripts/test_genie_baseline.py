"""Rule 4 of docs/b3/briefs/r4-genie-learning.md: the canonical read-back hash
[seq S1, S3]. Each read is built from the SDK's GenieSpace type. No live call."""

import importlib
import json
from pathlib import Path
from types import ModuleType

import pytest
from databricks.sdk.service.dashboards import GenieSpace

TEXT = {"id": "t1", "content": ["Revenue is net of returns."]}
TABLE = {"identifier": "pharma.core.product"}


def _inner(text: object = TEXT, table: object = TABLE, stamp: str = "1") -> object:
    tables = {"tables": [table]}
    return {"instructions": {"text": [text], "stamp": stamp}, "data_sources": tables}


def _read(inner: object, seconds: int = 1) -> GenieSpace:
    stamp, body = f"1970-01-01T00:00:0{seconds}Z", json.dumps(inner)
    read = {"space_id": "s1", "title": "t", "etag": "e", "update_time": stamp}
    return GenieSpace.from_dict(read | {"serialized_space": body})


def _reversed(node: object) -> object:
    """The same JSON with every key order reversed, at every level."""
    if isinstance(node, dict):
        return {key: _reversed(node[key]) for key in reversed(node)}
    return [_reversed(item) for item in node] if isinstance(node, list) else node


@pytest.fixture
def baseline(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "scripts" / "live"))
    return importlib.import_module("genie_baseline")


def test_key_order_and_volatile_fields_keep_the_hash(
    baseline: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keys reordered at both levels, and volatile fields at both levels changed
    and dropped by their paths, give the same hash."""
    paths = [("update_time",), ("serialized_space", "instructions", "stamp")]
    volatile = tuple(baseline.Volatile(path, "GenieSpace") for path in paths)
    monkeypatch.setattr(baseline, "VOLATILE", volatile)
    first = _read(_inner())
    flipped = GenieSpace.from_dict(_reversed(first.as_dict()))  # type: ignore[arg-type]
    flipped.serialized_space = json.dumps(_reversed(_inner()))
    assert flipped.serialized_space != first.serialized_space
    reads = (first, flipped, _read(_inner(stamp="2"), seconds=2))
    assert len({baseline.space_sha256(read) for read in reads}) == 1


@pytest.mark.parametrize(
    "edit",
    [_inner(text=TEXT | {"content": ["Gross."]}), _inner(table={"identifier": "x"})],
)
def test_an_edit_changes_the_hash(baseline: ModuleType, edit: object) -> None:
    """A changed instruction or table gives another hash."""
    hashes = {baseline.space_sha256(_read(inner)) for inner in (edit, _inner())}
    assert len(hashes) == 2


def test_the_kept_fields_count_and_a_bare_read_raises(baseline: ModuleType) -> None:
    """VOLATILE is empty, so a changed update_time changes the hash. A read with
    no serialized_space raises instead of hashing the metadata alone."""
    assert baseline.VOLATILE == ()
    later, first = _read(_inner(), 2), _read(_inner())
    assert baseline.space_sha256(later) != baseline.space_sha256(first)
    with pytest.raises(ValueError, match="no serialized_space"):
        baseline.canonical(GenieSpace(space_id="s1", title="t"))
