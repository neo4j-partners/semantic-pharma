"""Approved live action: check arm G's live Genie space against its pin.

Usage: uv run python scripts/live/genie_hash.py

It takes no argument. The lead runs it before G's block of the batch and again
at the batch close, the two G checks of pre-registration 3. It calls
guard.require_ready() first, then reads the space in PHARMA_GENIE_SPACE_ID once
with ``get_space(space_id, include_serialized_space=True)``. It writes nothing
and calls no model.

The check is R5's ``genie_probe`` of r5_probes.py against PINNED_SHA256, the
read-back hash re-pinned by seq's ruling seq-b3-r5-attempt2-genie-ruling.md. It
prints one last line, ``genie read-back pass: hash equal`` with exit 0 or
``genie read-back FAIL: <reason>`` with exit 1. A different hash names both
hashes' first 8 characters and the space's ``update_time``. A failed read names
the error's type only, because its text can name the space. The space id never
prints.
"""

import sys

# Python puts this script's folder on sys.path, so these import by their bare
# names. Mypy's package bases name them scripts.live.<name> instead.
import guard  # type: ignore[import-not-found]
import r5_probes  # type: ignore[import-not-found]
from databricks.sdk.service.dashboards import GenieSpace

from pharma_eval.agent.config import DATABRICKS_ENV_DEFAULTS
from pharma_infra.core.context import Context, InfraError

SPACE_ENV = DATABRICKS_ENV_DEFAULTS["genie_space_id_env"]
PINNED_SHA256 = "d428dfd1f9a19fa75d0b189f9289810b50308aae456db42fc17b598e13002d0c"


def _refuse(reason: str) -> None:
    sys.exit(f"genie hash refused: {reason}")


def main() -> None:
    if sys.argv[1:]:
        _refuse("the script takes no arguments")
    if not PINNED_SHA256.startswith(r5_probes.PINNED_PREFIX):
        raise ValueError(f"PINNED_SHA256 does not start with {r5_probes.PINNED_PREFIX}")
    guard.require_ready()
    ctx = Context.create(dry_run=False, assume_yes=False)
    try:
        ctx.require_env(SPACE_ENV)
    except InfraError as err:
        _refuse(str(err))
    space_id: str = ctx.get(SPACE_ENV)

    def read_space() -> GenieSpace:
        return ctx.workspace().genie.get_space(space_id, include_serialized_space=True)

    found = r5_probes.genie_probe(read_space, PINNED_SHA256)
    if found.ok:
        print(f"genie read-back pass: {found.reason}")
        sys.exit(0)
    print(f"genie read-back FAIL: {found.reason}")
    sys.exit(1)


if __name__ == "__main__":
    main()
