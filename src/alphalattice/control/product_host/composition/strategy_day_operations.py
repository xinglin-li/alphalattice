"""The strategy-days operation: a span exported for research, its refusals in words."""

from __future__ import annotations

from datetime import date
from threading import Lock
from typing import TYPE_CHECKING, Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition.plain_refusals import (
    NO_LIST_YET,
    no_list_yet,
    refused,
)
from alphalattice.control.product_host.research_authoring.feature_activations import (
    workspace_feature_catalog,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.feature_engine.runtime.strategy_day_export import export_days
from alphalattice.foundation.feature_engine.runtime.strategy_days import lived_days
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.kernel.clock import utc_now

if TYPE_CHECKING:
    from .operation_route_families import WorkspaceOperationCall
    from .portfolio_research_operations import PortfolioResearchOperations

_ONE_EXPORT: Final = Lock()
"""An export removes what a stopped one left, so two never write at once."""


def route(call: WorkspaceOperationCall[PortfolioResearchOperations]) -> dict[str, Any]:
    """Export the span a request names; one that cannot be given is refused with what is in its
    way."""
    request, workspace = call.request, call.operations.workspace_session.workspace
    try:
        first, last = (
            date.fromisoformat(str(day)) for day in (request.first_day, request.last_day)
        )
    except ValueError:  # 30 February
        return refused("strategy_days.day_invalid")
    try:
        with _ONE_EXPORT:
            return export_days(
                workspace,
                workspace_feature_catalog(workspace),
                first=first,
                last=last,
                now_us=world_reads.cutoff(utc_now()),
                lived=lived_days(history.read_forward_record()),
            )
    except DataError as error:
        code = public_failure(error, "strategy_days.export_failed")
        if code == NO_LIST_YET:
            return no_list_yet(workspace)
        return refused(code) | {"detail": error.failure.message}


__all__ = ["route"]
