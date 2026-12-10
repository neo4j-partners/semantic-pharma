"""The P4 join path rule of docs/b3/tool-contract.md, over the JoinPath rows.

``from`` and ``to`` are each a concept name or a full table name, matched after
trimming and without case. A concept matches a path at the end where it is the
path's from or to concept. A table matches a path at either end when one of the
path's steps reads it. A concept never resolves to a table list.
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import pairwise, permutations

from pharma_semantic.neo4j.graph import Row
from pharma_semantic.shared.knowledge_policy import split_column

MAX_CHAIN = 3
NO_JOIN_PATH = "no approved join path"


class NoJoinPathError(ValueError):
    """The shared knowledge holds no approved path or chain for the request."""


def _fold(name: str) -> str:
    return name.strip().casefold()


def _tables(path: Row) -> set[str]:
    return {_fold(split_column(step)[0]) for step in path["steps"]}


def _at(name: str, path: Row, end: str) -> bool:
    """Whether ``name`` matches ``path`` at its ``end``, the from or to concept."""
    return name == _fold(path[end]) or name in _tables(path)


def _matches(name: str, path: Row) -> bool:
    return _at(name, path, "from_concept") or _at(name, path, "to_concept")


def _direct(start: str, end: str, path: Row) -> bool:
    """``start`` at one end of the path and ``end`` at the other."""
    return (_at(start, path, "from_concept") and _at(end, path, "to_concept")) or (
        _at(start, path, "to_concept") and _at(end, path, "from_concept")
    )


def _linked(chain: Sequence[Row]) -> bool:
    return all(_tables(a) & _tables(b) for a, b in pairwise(chain))


def choose_paths(start: str, end: str, paths: Sequence[Row]) -> tuple[list[Row], bool]:
    """The paths the P4 rule picks, and whether they form a chain.

    Every direct path, sorted by name. Else the chain of 2 or 3 paths with the
    fewest paths, and on a tie the smallest tuple of path names. Names sort by
    code point, and a chain never uses a path twice. Raises ``NoJoinPathError``
    when there is neither, or when ``start`` and ``end`` fold to the same name.
    """
    start, end = _fold(start), _fold(end)
    if start == end:
        raise NoJoinPathError(NO_JOIN_PATH)
    ordered = sorted(paths, key=lambda p: p["name"])
    direct = [p for p in ordered if _direct(start, end, p)]
    if direct:
        return direct, False
    for size in range(2, MAX_CHAIN + 1):
        for chain in permutations(ordered, size):
            if (
                _matches(start, chain[0])
                and _matches(end, chain[-1])
                and _linked(chain)
            ):
                # permutations of name-sorted paths come in name-tuple order.
                return list(chain), True
    raise NoJoinPathError(NO_JOIN_PATH)
