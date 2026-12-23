"""Databricks SDK client for deploying SQL and semantic metadata."""

from __future__ import annotations

import contextlib
import dataclasses
import logging
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

from databricks.sdk import WorkspaceClient
from databricks.sdk.common.types.fieldmask import FieldMask
from databricks.sdk.errors import (
    Aborted,
    DatabricksError,
    NotFound,
    PermissionDenied,
    ResourceConflict,
)
from databricks.sdk.service.dashboards import GenieSpace
from databricks.sdk.service.domains import Domain
from databricks.sdk.service.sql import (
    ExecuteStatementRequestOnWaitTimeout,
    StatementResponse,
    StatementState,
)
from databricks.sdk.service.tags import TagPolicy, Value

from pharma_semantic.databricks.pages import MAX_DOMAIN_DESCRIPTION, TAG_POLICY_PATH
from pharma_semantic.shared.errors import ConfigError
from pharma_settings.ownership import (
    DEPLOYMENT_ID_VAR,
    Ownership,
    judge,
    marker,
    refusal,
    with_marker,
)
from pharma_settings.resources import DEFAULT_NAMES, same_workspace_path

log = logging.getLogger("pharma_semantic.databricks.deploy")


WAREHOUSE_VAR = "WAREHOUSE_ID"
GENIE_SPACE_VAR = "GENIE_SPACE_ID"
OWNED_SECTIONS = frozenset({"domains", "genie"})
"""Sections whose objects carry the ownership marker in their description."""


_WAITING = frozenset({StatementState.PENDING, StatementState.RUNNING})
_DOMAIN_FIELDS = frozenset(f.name for f in dataclasses.fields(Domain))
_DOMAIN_REQUIRED = frozenset(
    f.name
    for f in dataclasses.fields(Domain)
    if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING
)
_DOMAIN_SERVER_FIELDS = frozenset(
    {"create_time", "update_time", "effective_draft", "name", "domain_id"}
)
"""Domain fields a request body must not carry. ``domain_id`` goes in the query."""
_TAG_POLICY_FIELDS = frozenset(f.name for f in dataclasses.fields(TagPolicy))
_TAG_POLICY_SERVER_FIELDS = frozenset({"create_time", "update_time", "id"})
"""TagPolicy fields a request body must not carry."""


class DeployError(Exception):
    """A deploy step failed, or the deploy cannot start."""


class DeployConfigError(DeployError, ConfigError):
    """The deploy cannot start: a variable or the client config is missing."""


class ClientConfigError(DeployConfigError):
    """The SDK client cannot be set up. The text holds the SDK's own message."""


def _sdk_message(action: str, exc: DatabricksError) -> str:
    code = f" [{exc.error_code}]" if exc.error_code else ""
    return f"{action} failed: {type(exc).__name__}{code}: {exc}"


@contextlib.contextmanager
def _sdk_errors(action: str) -> Iterator[None]:
    """Turn an SDK error into a ``DeployError`` that names the call."""
    try:
        yield
    except DatabricksError as exc:
        raise DeployError(_sdk_message(action, exc)) from exc


def _already_exists(exc: DatabricksError) -> bool:
    """A 409 or an ALREADY_EXISTS code. ``Aborted`` is a conflict of another kind."""
    return isinstance(exc, ResourceConflict) and not isinstance(exc, Aborted)


def require_warehouse(variables: dict[str, str]) -> str:
    warehouse = variables.get(WAREHOUSE_VAR, "")
    if not warehouse:
        raise DeployConfigError(
            f"live deploy needs --var {WAREHOUSE_VAR}=<warehouse id>"
        )
    return warehouse


def has_owner(section: str, path: str) -> bool:
    """Whether an API step creates or updates an object that carries the
    ownership marker: a domain or the Genie space."""
    return section in OWNED_SECTIONS and path != TAG_POLICY_PATH


def domain_request(body: dict[str, Any]) -> tuple[str, Domain]:
    """The domain id and the SDK ``Domain`` for a compiled domain body."""
    fields = dict(body)
    domain_id = fields.pop("domain_id", None)
    if not domain_id:
        raise DeployError("domain body has no domain_id")
    unknown = sorted(set(fields) - _DOMAIN_FIELDS)
    if unknown:
        raise DeployError(
            f"domain {domain_id}: fields not in the SDK Domain: {unknown}"
        )
    server = sorted(set(fields) & _DOMAIN_SERVER_FIELDS)
    if server:
        raise DeployError(f"domain {domain_id}: fields set by the server: {server}")
    missing = sorted(_DOMAIN_REQUIRED - set(fields))
    if missing:
        raise DeployError(f"domain {domain_id}: missing required fields {missing}")
    return domain_id, Domain(**fields)


def tag_policy_request(body: dict[str, Any]) -> TagPolicy:
    """The SDK ``TagPolicy`` for a compiled tag policy body. Its allowed
    ``values`` become SDK ``Value`` objects."""
    tag_key = body.get("tag_key")
    if not tag_key:
        raise DeployError("tag policy body has no tag_key")
    unknown = sorted(set(body) - _TAG_POLICY_FIELDS)
    if unknown:
        raise DeployError(
            f"tag policy {tag_key}: fields not in the SDK TagPolicy: {unknown}"
        )
    server = sorted(set(body) & _TAG_POLICY_SERVER_FIELDS)
    if server:
        raise DeployError(f"tag policy {tag_key}: fields set by the server: {server}")
    fields = dict(body)
    if "values" in fields:
        fields["values"] = [Value.from_dict(v) for v in fields["values"]]
    return TagPolicy(**fields)


@dataclass
class LiveClient:
    """Applies the steps to a workspace. ``workspace`` is a ``WorkspaceClient``.

    ``sleep`` and ``clock`` drive the statement polling, so tests can fake time.
    After a Genie step, ``genie_space_id`` holds the space id and
    ``genie_action`` says whether the space was created or updated.
    ``running_statement`` holds the id of the statement ``execute_sql`` is
    polling, so a Ctrl-C handler can cancel it with ``cancel_running``.

    ``deployment_id`` is this deployment's ID. A domain or a Genie space that
    exists is updated only when the marker in its description holds that ID.
    A new one gets the marker. Without the ID both steps fail.
    """

    workspace: WorkspaceClient
    variables: dict[str, str]
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    poll_initial: float = 1.0
    poll_max: float = 10.0
    statement_timeout: float = 1800.0
    strict_genie_target: bool = False
    deployment_id: str | None = None
    warehouse_id: str = field(init=False)
    genie_space_id: str | None = field(default=None, init=False)
    genie_action: str | None = field(default=None, init=False)
    running_statement: str | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        self.warehouse_id = require_warehouse(self.variables)

    def execute_sql(self, section: str, sql: str) -> None:
        api = self.workspace.statement_execution
        self.running_statement = None
        with _sdk_errors("statement"):
            response = api.execute_statement(
                statement=sql,
                warehouse_id=self.warehouse_id,
                wait_timeout="50s",
                on_wait_timeout=ExecuteStatementRequestOnWaitTimeout.CONTINUE,
            )
            response = self._wait(response)
        self.running_statement = None
        status = response.status
        state = status.state if status else None
        if state == StatementState.SUCCEEDED:
            return
        message = "no message"
        sql_state = ""
        if status is not None:
            if status.error and status.error.message:
                message = status.error.message
            if status.sql_state:
                sql_state = f" (SQLSTATE {status.sql_state})"
        label = state.value if state else "no state"
        raise DeployError(f"statement {label}: {message}{sql_state}")

    def _wait(self, response: StatementResponse) -> StatementResponse:
        """Poll until the statement leaves PENDING and RUNNING."""
        api = self.workspace.statement_execution
        deadline = self.clock() + self.statement_timeout
        delay = self.poll_initial
        while response.status and response.status.state in _WAITING:
            statement_id = response.statement_id
            if statement_id is None:
                raise DeployError("statement is still running but has no id")
            self.running_statement = statement_id
            if self.clock() >= deadline:
                api.cancel_execution(statement_id)
                raise DeployError(
                    f"statement {statement_id} did not finish in "
                    f"{self.statement_timeout:.0f}s and was canceled"
                )
            self.sleep(delay)
            delay = min(delay * 2, self.poll_max)
            response = api.get_statement(statement_id)
        return response

    def cancel_running(self) -> None:
        """Cancel the statement ``execute_sql`` was polling when it stopped.

        A Ctrl-C stops the polling but leaves the statement running on the
        warehouse. A statement still in the first blocking call has no id yet,
        so there is nothing to cancel.
        """
        statement_id, self.running_statement = self.running_statement, None
        if statement_id is None:
            return
        with _sdk_errors("cancel"):
            self.workspace.statement_execution.cancel_execution(statement_id)

    def call_api(
        self,
        section: str,
        method: str,
        path: str,
        body: dict[str, Any],
        update_method: str | None,
        update_path: str | None,
    ) -> None:
        if path == TAG_POLICY_PATH:
            self._upsert_tag_policy(body)
            return
        match section:
            case "domains":
                self._upsert_domain(body)
            case "genie":
                self._upsert_genie(body)
            case _:
                self._rest(method, path, body, update_method, update_path)

    def check_target(self, section: str, body: dict[str, Any]) -> None:
        """Raise unless this step may write its domain or Genie space. Only reads.

        An object that is missing may be created. An object that exists must
        carry this deployment's marker.
        """
        if section == "domains":
            self._domain_target(body)
        else:
            self._genie_target(body)

    def _own_id(self) -> str:
        if self.deployment_id is None:
            raise DeployConfigError(
                f"deploying domains or the Genie space needs {DEPLOYMENT_ID_VAR}"
            )
        return self.deployment_id

    def _require_owned(self, what: str, description: str | None) -> None:
        own_id = self._own_id()
        verdict = judge(description, own_id)
        if verdict.ownership is not Ownership.OWNED:
            raise DeployError(refusal(what, "description", verdict, own_id))

    def _marked(self, description: str | None) -> str:
        own_id = self._own_id()
        return with_marker(description, own_id) if description else marker(own_id)

    def _domain_target(self, body: dict[str, Any]) -> tuple[str, Domain, Domain | None]:
        """The domain id, the marked domain to write, and the existing domain
        when there is one. An existing domain that is not ours raises."""
        domain_id, compiled = domain_request(body)
        domain = dataclasses.replace(
            compiled, description=self._marked(compiled.description)
        )
        if len(domain.description or "") > MAX_DOMAIN_DESCRIPTION:
            raise DeployError(
                f"domain {domain_id}: the description with the ownership marker is "
                f"over {MAX_DOMAIN_DESCRIPTION} characters"
            )
        try:
            existing = self.workspace.domains.get_domain(f"domains/{domain_id}")
        except NotFound:
            return domain_id, domain, None
        except DatabricksError as exc:
            raise DeployError(_sdk_message(f"get domain {domain_id}", exc)) from exc
        self._require_owned(f"domain {domain_id}", existing.description)
        return domain_id, domain, existing

    def _upsert_domain(self, body: dict[str, Any]) -> None:
        """Get the domain by id and check its owner. Create it when it is missing,
        else update the fields that differ. A domain that already matches is left
        alone."""
        domain_id, domain, existing = self._domain_target(body)
        api = self.workspace.domains
        if existing is None:
            with _sdk_errors(f"create domain {domain_id}"):
                api.create_domain(domain, domain_id=domain_id)
            return
        changed = sorted(
            key
            for key in body
            if key != "domain_id" and getattr(existing, key) != getattr(domain, key)
        )
        if changed:
            with _sdk_errors(f"update domain {domain_id}"):
                api.update_domain(f"domains/{domain_id}", domain, FieldMask(changed))

    def _get_tag_policy(self, tag_key: str) -> TagPolicy | None:
        """The governed tag, or None when it does not exist."""
        try:
            return self.workspace.tag_policies.get_tag_policy(tag_key)
        except NotFound:
            return None
        except DatabricksError as exc:
            raise DeployError(_sdk_message(f"get tag policy {tag_key}", exc)) from exc

    def _upsert_tag_policy(self, body: dict[str, Any]) -> None:
        """Get the governed tag by key. Create it when it is missing, else
        update the fields that differ. A tag that already matches is left alone.

        Governed tags are account level, so another workspace's deploy can
        create the tag between the lookup and the create. A create that fails
        because the tag already exists looks the tag up again and updates it.

        A description is documentation only. When the only difference is the
        description and the caller may not update the tag, deploy logs a warning
        and goes on. Any other difference, such as the allowed values, must be
        updated, so a refused update fails the step.
        """
        policy = tag_policy_request(body)
        tag_key = policy.tag_key
        api = self.workspace.tag_policies
        existing = self._get_tag_policy(tag_key)
        if existing is None:
            try:
                api.create_tag_policy(policy)
                return
            except DatabricksError as exc:
                if not _already_exists(exc):
                    raise DeployError(
                        _sdk_message(f"create tag policy {tag_key}", exc)
                    ) from exc
            existing = self._get_tag_policy(tag_key)
            if existing is None:
                raise DeployError(
                    f"tag policy {tag_key}: create said it exists, "
                    "but it cannot be found"
                )
        changed = sorted(
            key
            for key in body
            if key != "tag_key" and getattr(existing, key) != getattr(policy, key)
        )
        if not changed:
            return
        action = f"update tag policy {tag_key}"
        try:
            api.update_tag_policy(tag_key, policy, ",".join(changed))
        except PermissionDenied as exc:
            if changed != ["description"]:
                raise DeployError(_sdk_message(action, exc)) from exc
            log.warning(
                "%s. Only the description differs, so deploy goes on with "
                "the existing description.",
                _sdk_message(action, exc),
            )
        except DatabricksError as exc:
            raise DeployError(_sdk_message(action, exc)) from exc

    def _genie_parent(self, body: dict[str, Any]) -> str | None:
        parent_path: str | None = body.get("parent_path")
        if parent_path == "{{PARENT_PATH}}":
            return self.variables.get("PARENT_PATH")
        return parent_path

    def _genie_target(self, body: dict[str, Any]) -> str | None:
        """The ID of the space to update, or None to create one.

        The space is the one named by ``GENIE_SPACE_ID``, or the one space with
        the same title and parent path. A space that is not ours raises, and so
        does a ``GENIE_SPACE_ID`` that does not exist.
        """
        title, parent_path = body["title"], self._genie_parent(body)
        with _sdk_errors("genie space"):
            space_id = self.variables.get(GENIE_SPACE_VAR) or self._find_space(
                title, parent_path
            )
            if not space_id:
                self._own_id()
                return None
            space = self.workspace.genie.get_space(space_id)
        if self.strict_genie_target:
            self._verify_genie_target(space, space_id, title, parent_path)
        self._require_owned(f"Genie space {space_id!r}", space.description)
        return space_id

    def _upsert_genie(self, body: dict[str, Any]) -> None:
        """Update this deployment's space, or create it when there is none."""
        api = self.workspace.genie
        space_id = self._genie_target(body)
        description = self._marked(body.get("description"))
        with _sdk_errors("genie space"):
            if space_id:
                api.update_space(
                    space_id,
                    description=description,
                    serialized_space=body["serialized_space"],
                    warehouse_id=body["warehouse_id"],
                )
                self.genie_action = "updated"
            else:
                space = api.create_space(
                    body["warehouse_id"],
                    body["serialized_space"],
                    title=body["title"],
                    description=description,
                    parent_path=self._genie_parent(body),
                )
                space_id = space.space_id
                self.genie_action = "created"
        self.genie_space_id = space_id

    @staticmethod
    def _verify_genie_target(
        space: GenieSpace, space_id: str, title: str, parent_path: str | None
    ) -> None:
        """Check the selected space's metadata before updating it."""
        if space.space_id != space_id:
            raise DeployError(
                f"Genie lookup for {space_id!r} returned ID {space.space_id!r}."
            )
        if space.title != title:
            raise DeployError(
                f"Genie space {space_id!r} has title {space.title!r}. "
                f"Expected {title!r}."
            )
        if not parent_path and title == DEFAULT_NAMES.genie_title:
            raise DeployError(
                f"Genie space {space_id!r} uses the default title {title!r}. "
                "Set GENIE_PARENT_PATH or pass --var PARENT_PATH=<folder> "
                "to verify its parent before updating."
            )
        if parent_path and (
            not space.parent_path
            or not same_workspace_path(space.parent_path, parent_path)
        ):
            raise DeployError(
                f"Cannot verify the configured parent {parent_path!r} for Genie "
                f"space {space_id!r}. Reported parent is {space.parent_path!r}."
            )

    def _find_space(self, title: str, parent_path: str | None) -> str | None:
        """Resolve a unique title and parent, or return None to create a space."""
        api = self.workspace.genie
        choose_id = f"Set PHARMA_GENIE_SPACE_ID or pass --var {GENIE_SPACE_VAR}=<id>."
        matches: list[str] = []
        token: str | None = None
        while True:
            page = api.list_spaces(page_token=token)
            for space in page.spaces or []:
                if space.title != title:
                    continue
                if self.strict_genie_target and not (space.parent_path and parent_path):
                    raise DeployError(
                        f"Cannot verify the parent for Genie space {space.space_id!r} "
                        f"titled {title!r}. {choose_id}"
                    )
                if space.parent_path and not same_workspace_path(
                    space.parent_path, parent_path or ""
                ):
                    continue
                if not space.space_id:
                    raise DeployError(
                        f"A Genie space titled {title!r} has no ID. {choose_id}"
                    )
                matches.append(space.space_id)
            token = page.next_page_token
            if not token:
                break
        if len(matches) > 1:
            raise DeployError(
                f"{len(matches)} Genie spaces are titled {title!r}: "
                f"{', '.join(matches)}. {choose_id}"
            )
        if matches and self.strict_genie_target and title == DEFAULT_NAMES.genie_title:
            raise DeployError(
                f"An existing Genie space uses the default title {title!r}. "
                f"{choose_id} To create a space, configure a deployment-specific title."
            )
        return matches[0] if matches else None

    def _rest(
        self,
        method: str,
        path: str,
        body: dict[str, Any],
        update_method: str | None,
        update_path: str | None,
    ) -> None:
        """Send the create call. When the object already exists, send the same body
        to the update path."""
        api = self.workspace.api_client
        try:
            api.do(method, path, body=body)
        except DatabricksError as exc:
            if not (update_method and update_path and _already_exists(exc)):
                raise DeployError(_sdk_message(f"{method} {path}", exc)) from exc
            with _sdk_errors(f"{update_method} {update_path}"):
                api.do(update_method, update_path, body=body)


def workspace_client(profile: str | None) -> WorkspaceClient:
    """Build the SDK client from a config profile, or from the environment."""
    try:
        return WorkspaceClient(profile=profile)
    except ValueError as exc:
        raise ClientConfigError(
            f"cannot configure the Databricks client: {exc}"
        ) from exc
