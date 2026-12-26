"""The one adapter every declared agent app answers through, in its guarded child."""

from pydantic import JsonValue

from alphalattice.protocols.plugin_contract.agent_host import project_guarded_host


def project(params: dict[str, JsonValue], _context: object) -> dict[str, JsonValue]:
    """Answer an admitted request with the projections of the app's own declaration."""
    return project_guarded_host(params)
