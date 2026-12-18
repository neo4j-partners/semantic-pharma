"""Approved live action: check that the ic_goal arm principals are in an allowed
group, on the benchmark warehouse.

The core.ic_goal row filter passes rows only to members of the FIELD_SALES or
COMP_ANALYST group. The script takes no argument. It calls guard.require_ready()
first, then loads the settings and refuses any endpoint but the benchmark
warehouse before it signs in. It takes the two group names from ResourceNames,
as the compile step does. For FIELD_SALES and then COMP_ANALYST, it signs in as
the role's principal and runs one is_account_group_member statement over both
group names. It reads only.

It prints one line per role with the principal's name, the two group names and
true, false or the error. It writes the same lines with a time stamp to a log in
the scratch folder ic_goal_members/.

Exit codes: 0 when both roles gave true. 1 when the guard or the warehouse check
refuses, a setting is missing, a role failed or a role gave false.
"""

import contextlib
import sys
from datetime import UTC, datetime

# Python puts this script's folder on sys.path, so guard imports by its bare
# name. Mypy's package bases name it scripts.live.guard instead.
import guard  # type: ignore[import-not-found]

from pharma_eval.agent.config import WAREHOUSE_HTTP_PATH, load_harness_config
from pharma_eval.agent.principals import resolve_application_ids
from pharma_eval.agent.sql_backends import databricks_backend
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import load_principals
from pharma_eval.warehouse.sql import SqlExecutionError
from pharma_infra.core.context import Context
from pharma_semantic.databricks.common import sql_str
from pharma_semantic.shared.tool_contract import TIMEOUT_S
from pharma_settings import EnvFileError
from pharma_settings.roles import Role

BENCH_WAREHOUSE_ID = "581c0f2b3ff0030c"
CONFIG = guard.ROOT / "eval" / "config"
OUT_DIR = guard.SCRATCH / "ic_goal_members"
ROLES = (Role.FIELD_SALES, Role.COMP_ANALYST)


def main() -> None:
    guard.require_ready()
    try:
        names = Context.create(dry_run=False, assume_yes=False).resources
        endpoint = load_harness_config(CONFIG / "harness.yaml").databricks_endpoint()
    except (ConfigError, EnvFileError) as err:
        sys.exit(f"ic_goal check refused: {err}")
    if endpoint.http_path != WAREHOUSE_HTTP_PATH.format(BENCH_WAREHOUSE_ID):
        sys.exit(f"ic_goal check refused: the endpoint is not {BENCH_WAREHOUSE_ID}")
    try:
        principals = load_principals(CONFIG / "principals.yaml")
        principals = resolve_application_ids(principals, roles=ROLES)
    except ConfigError as err:
        sys.exit(f"ic_goal check refused: {err}")
    groups = [names.group(role) for role in ROLES]
    checks = (f"is_account_group_member({sql_str(group)})" for group in groups)
    statement = "SELECT " + " OR ".join(checks)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    log_path = OUT_DIR / f"ic_goal_members_{datetime.now(UTC):%Y%m%dT%H%M%SZ}.log"
    results = []
    with (
        contextlib.closing(databricks_backend(endpoint)) as backend,
        log_path.open("a") as log,
    ):
        for role in ROLES:
            principal = principals[role]
            try:
                rows = backend.execute(statement, principal, 1, TIMEOUT_S).rows
                result = "true" if rows == [[True]] else "false"
            except (SqlExecutionError, InfraError) as err:
                # Driver errors can name the host or the client id.
                text = str(err)
                for value in filter(None, (endpoint.host, principal.application_id)):
                    text = text.replace(value, "<hidden>")
                result = f"error: {text}"
            line = f"{role} {principal.name} groups={','.join(groups)} {result}"
            print(line)
            log.write(f"{datetime.now(UTC).isoformat(timespec='seconds')} {line}\n")
            results.append(result)
    sys.exit(0 if results == ["true", "true"] else 1)


if __name__ == "__main__":
    main()
