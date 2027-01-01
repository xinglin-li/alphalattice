"""Host-owned ephemeral client discovery; neither a Task nor artifact authority."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from tempfile import NamedTemporaryFile

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.persistence import replace_with_retry
from alphalattice.control.product_host.plugins.registry import verified_agent_host_profiles
from alphalattice.interface.local_application.cli import call_option_fields
from alphalattice.interface.local_application.cli_contract import WORKBENCH_LINK_PATH
from alphalattice.interface.local_application.client import (
    LocalResearchClientError,
    LocalResearchConnection,
    workspace_connection_key,
)
from alphalattice.interface.local_application.web import LocalWebApplication
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.files import resolved_path


def publish_client_connection(
    connection: LocalResearchConnection, *, serving_host: dict[str, object] | None = None
) -> LocalResearchConnection:
    """Atomically publish an exact local connection beside the data root's lock.

    The publishing Host holds its data root's lock, so no other Host serves on that root: a
    record already under this workspace's key is a stopped Host's, whichever workspace identity
    it named (a workspace recreated at the same path), and this publication retires it.

    Args:
        connection: Explicit live service connection metadata.
        serving_host: Optional observer provenance, captured before discovery is published.

    Raises:
        OSError: Temporary write, fsync or atomic replacement fails; temporary cleanup is attempted.
            A stopped Host's reader holding the record past every retry raises
            ``ReplaceBlockedConflict`` (``catalog.replace_blocked``), an OSError; the record is
            unchanged.
    """
    connection = replace(connection, workspace=str(resolved_path(connection.workspace)))
    path = connection.path(Path(connection.workspace))
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix=".client-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(connection.to_json().encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        if serving_host is not None:
            serving_host.update(
                instance=connection.instance,
                pid=os.getpid(),
                started_at=utc_now().isoformat(),
                memory=spawn.held_memory(),
            )
        replace_with_retry(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return connection


def remove_client_connection(connection: LocalResearchConnection) -> None:
    """Remove local connection metadata only when it still names this service instance.

    Unknown, changed or unreadable metadata is retained; cleanup does not strand writer-lease
    shutdown.

    Args:
        connection: Exact service connection whose instance may be cleaned up.
    """
    root = Path(connection.workspace)
    try:
        path = connection.path(root)
        if path.exists() and LocalResearchConnection.read(root).instance == connection.instance:
            path.unlink()
    except (LocalResearchClientError, OSError):
        # Preserve unknown/changed metadata without stranding the writer lease.
        # A later client still has to authenticate to a live service instance.
        return


def _tool_fields(name: str) -> tuple[str, ...]:
    from alphalattice.interface.local_application.mcp_stdio import tool_history_fields  # lazy: MCP

    return tool_history_fields(name)


def workspace_web(workspace: Path, instance: str | None) -> LocalWebApplication:
    """Bind discovery identity and closing recovery to the actual workspace."""
    web = LocalWebApplication(
        external_workspace_id=workspace_connection_key(workspace),
        workspace=workspace,
        native_hosts=verified_agent_host_profiles(),
        call_option_fields=call_option_fields,
        mcp_tool_fields=_tool_fields,
    )
    if instance is not None:
        web.external_instance = instance
    web.route("POST", WORKBENCH_LINK_PATH, external_client=True, traced=False, control=True)(
        web.workbench_link
    )
    return web
