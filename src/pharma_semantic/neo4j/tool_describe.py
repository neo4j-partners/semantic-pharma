"""Arm N describe_object: one graph row in revision 3's P2 shape.

Contract pair P2 of docs/b3/tool-contract.md. The shaper lives in the shared
``tags_constraints`` module, so arm D's ``uc_describe`` calls the same code
(dbx-layer-11 rule 10).
"""

from __future__ import annotations

from pharma_semantic.shared.tags_constraints import TYPES, object_description

__all__ = ["TYPES", "object_description"]
