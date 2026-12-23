"""Check who owns everything a run of several live deploy calls would change.

One ``pharma-dbx deploy`` call checks only the domains and the Genie space it
selects. A script that deploys phase by phase calls ``check_deploy_owners``
first, so a refusal comes before its first change and not between two phases.
Governed tags carry no marker, so nothing here checks them.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import partial

from databricks.sdk.errors import DatabricksError

from pharma_infra.core.context import Context, InfraConfigError, InfraError
from pharma_infra.databricks.catalogs import CheckedTarget, check_catalog
from pharma_infra.databricks.federation import check_foreign_catalog
from pharma_semantic.databricks import cli
from pharma_semantic.databricks.deploy_live import ClientConfigError
from pharma_semantic.shared.errors import ConfigError

NOTHING_CHANGED = "Nothing was changed."


def check_deploy_owners(ctx: Context, calls: Sequence[Sequence[str]]) -> None:
    """Raise unless this deployment owns every object the run would change.

    ``calls`` holds the arguments of each ``pharma-dbx`` deploy call of the run.
    The check covers the domains and the Genie space those calls select, and the
    three catalogs, because the metadata phase writes comments or tags in each
    one. An object that does not exist passes. The error lists every object that
    is unmarked, belongs to another deployment or cannot be read. For a failed
    read it names the error type and never the platform's own text.
    """
    names = ctx.resources
    catalogs: tuple[tuple[str, Callable[[], CheckedTarget]], ...] = (
        *(
            (f"catalog {name}", partial(check_catalog, ctx, name))
            for name in (names.data_catalog, names.semantic_catalog)
        ),
        (
            f"foreign catalog {names.foreign_catalog}",
            partial(check_foreign_catalog, ctx),
        ),
    )
    found = [_catalog_refusal(what, check) for what, check in catalogs]
    refusals = [text for text in (*found, *_deploy_refusals(calls)) if text]
    if refusals:
        raise InfraError("\n".join([*refusals, NOTHING_CHANGED]))


def _catalog_refusal(what: str, check: Callable[[], CheckedTarget]) -> str:
    try:
        return check().refusal
    except InfraConfigError:
        raise
    except (DatabricksError, InfraError, OSError, ValueError) as err:
        return f"{what} could not be read ({type(err).__name__})."


def _deploy_refusals(calls: Sequence[Sequence[str]]) -> list[str]:
    try:
        return [refusal.public_text for refusal in cli.owner_refusals(calls)]
    except ClientConfigError as err:
        reason = type(err.__cause__).__name__
        return [f"the Databricks client could not be configured ({reason})."]
    except ConfigError as err:
        # The missing deployment ID error already ends with the closing line.
        return [str(err).removesuffix(NOTHING_CHANGED).rstrip()]
    except OSError as err:
        return [f"the deploy inputs could not be read ({type(err).__name__})."]
