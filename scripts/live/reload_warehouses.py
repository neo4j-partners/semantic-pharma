"""Approved live action: reload both warehouses.

The script calls guard.require_ready() and then guard.require_data(), and loads
nothing when either refuses or the Fabric driver's libssl is not OpenSSL 3. So a
reload only loads data/ when it is the version contracts/tables.json pins. It
then loads the settings and refuses the shared warehouse 1ad956697a680c71
before any write. It runs ``pharma-load databricks``, then ``pharma-load
fabric``, then ``pharma-load verify`` for both platforms, each with the repo's
data/manifest.json and that command's other defaults. A step
that exits nonzero stops the script with exit 1 before the next step.

It prints one line per step and last the verify result.
"""

import sys

# Python puts this script's folder on sys.path, so guard imports by its bare
# name. Mypy's package bases name it scripts.live.guard instead.
import guard  # type: ignore[import-not-found]

from pharma_infra.core.openssl import require_openssl3
from pharma_infra.databricks.warehouse import SHARED_WAREHOUSE_ID
from pharma_load.cli import main as pharma_load
from pharma_load.config import ConfigError, DatabricksSqlSettings
from pharma_semantic.shared.cli_common import load_settings

COMMANDS = ("databricks", "fabric", "verify")


def main() -> None:
    guard.require_ready()
    guard.require_data()
    require_openssl3()
    print("guard passed")
    load_settings("reload_warehouses")
    try:
        warehouse_id = DatabricksSqlSettings.from_env().warehouse_id
    except ConfigError as err:
        sys.exit(f"reload refused: {err}")
    if warehouse_id == SHARED_WAREHOUSE_ID:
        sys.exit(f"reload refused: {warehouse_id} is the shared warehouse")
    print(f"warehouse {warehouse_id}")
    manifest = guard.ROOT / "data" / "manifest.json"
    for command in COMMANDS:
        argv = [command, "--manifest", str(manifest)]
        print(f"pharma-load {' '.join(argv)}", flush=True)
        if code := pharma_load(argv):
            sys.exit(f"reload stopped: pharma-load {command} exited {code}")
    print("done: both warehouses loaded, verify passed")


if __name__ == "__main__":
    main()
