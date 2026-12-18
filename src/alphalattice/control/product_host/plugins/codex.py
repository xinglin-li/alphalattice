"""Project the Codex host's admitted plugin request."""

from pydantic import JsonValue

from alphalattice.protocols.plugin_contract.agent_host import project_guarded_host


def project(params: dict[str, JsonValue], _context: object) -> dict[str, JsonValue]:
    """Answer with the projections of the verified Codex descriptor."""
    return project_guarded_host("codex", params)
