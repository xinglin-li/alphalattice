"""Claude Code's native declaration, settings and observation projections."""

from __future__ import annotations

import json
from typing import Any

from alphalattice.protocols.plugin_contract.agent_host import (
    HOST_REQUEST,
    Configure,
    Describe,
    HostProfile,
    HostReply,
    Normalize,
    Probe,
    Session,
    Wake,
)


def project(params: dict[str, Any], _context: object) -> dict[str, Any]:
    """Answer one request using the admitted provider profile and material."""
    request = HOST_REQUEST.validate_json(json.dumps(params["request"]))
    profile = HostProfile.model_validate_json(json.dumps(params["profile"]))
    if profile.host_id != "claude-code":
        raise ValueError("invalid Claude Code profile")
    value: dict[str, Any]
    if isinstance(request, Describe):
        value = profile.model_dump(mode="json")
    elif isinstance(request, Probe):
        value = {
            "ready": profile.probe_ready(
                declaration=request.declaration, session_bound=request.session_bound
            )
        }
    elif isinstance(request, Session):
        value = {
            "session_id": request.session_id,
            "pins": profile.role_pins(request.role_header or ""),
        }
    elif isinstance(request, Configure):
        value = request.projection(profile)
    elif isinstance(request, Normalize):
        value = request.projection(profile.telemetry)
    else:
        assert isinstance(request, Wake)
        value = {"supported": False}
    answer: dict[str, Any] = HostReply(
        operation=request.operation, host_id=profile.host_id, value=value
    ).model_dump(mode="json")
    return answer
