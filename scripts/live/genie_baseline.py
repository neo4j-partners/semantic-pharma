"""The stable read-back hash of a Genie space [seq S1, S3].

Rule 4 of docs/b3/briefs/r4-genie-learning.md. fresh_genie.py prints it as the
baseline, and R5 and the batch close recompute it from a fresh
``get_space(space_id, include_serialized_space=True)`` and compare. The
canonical form is the SDK's ``GenieSpace.as_dict()`` with ``serialized_space``
parsed from its JSON string, the VOLATILE paths dropped at both levels and every
key sorted. Only the hash leaves this module.
"""

import hashlib
import json
from typing import NamedTuple

from databricks.sdk.service.dashboards import GenieSpace


class Volatile(NamedTuple):
    """A field that changes without an edit: its path and the SDK type it is on.
    A path into the space's configuration starts with ``serialized_space``."""

    path: tuple[str, ...]
    sdk_type: str


# Only fields that change without an edit. In databricks-sdk 0.170.0 none does,
# so none is dropped. GenieSpace.create_time is set at the create.
# GenieSpace.update_time is "Time when the Genie space was last modified", and
# GenieSpace.etag makes an update fail "if the space has been modified since",
# so both change only with an edit. The SDK has no type for the serialized_space
# JSON. A wrong list is fixed in a follow-up branch [seq S2].
VOLATILE: tuple[Volatile, ...] = ()


def canonical(space: GenieSpace) -> str:
    """The read-back as sorted JSON. A read with no serialized_space raises."""
    if space.serialized_space is None:
        raise ValueError("the read-back has no serialized_space")
    body: dict[str, object] = space.as_dict()
    body["serialized_space"] = json.loads(space.serialized_space)
    for field in VOLATILE:
        _drop(body, field.path)
    return json.dumps(body, sort_keys=True, separators=(",", ":"))


def space_sha256(space: GenieSpace) -> str:
    """The sha256 of the canonical form, the value R5 compares."""
    return hashlib.sha256(canonical(space).encode()).hexdigest()


def _drop(node: object, path: tuple[str, ...]) -> None:
    *parents, last = path
    for key in parents:
        node = node.get(key) if isinstance(node, dict) else None
    if isinstance(node, dict):
        node.pop(last, None)
