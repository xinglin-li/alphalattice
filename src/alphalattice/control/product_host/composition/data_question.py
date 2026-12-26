"""A question put to the data in one SELECT, and what one may read."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any, Protocol

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition.company_name_display import company_names
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.world_companies import admit_companies
from alphalattice.interface.local_application.cli_contract import refusal_words
from alphalattice.interface.local_application.failure_codes import public_failure

if TYPE_CHECKING:
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )

    from .application_session import WorkspaceApplicationSession
    from .evidence_review_application import EvidenceReviewApplication
    from .operation_route_families import WorkspaceOperationCall


class QuestionHost(Protocol):
    """What a question needs of the Host: its workspace, and the names its reviews know."""

    @property
    def workspace_session(self) -> WorkspaceApplicationSession:
        """The session that holds the workspace."""
        ...

    @property
    def review(self) -> EvidenceReviewApplication | None:
        """The reviews, whose register names companies; None where none is open."""
        ...


def told(operations: QuestionHost) -> str | None:
    """Tell world what the workspace alone knows, where it changed: its prices' basis, its
    companies' names and its index lists. A statement reads world and nothing else. While another
    writer has world it is not waited for: what an answer must then say of these facts."""
    opened, review = history.opened_log(), operations.review
    if opened is None:
        return None
    workspace = operations.workspace_session.workspace
    known = admit_companies(
        MarketDataRepository(workspace).path,
        opened[1],
        company_names(workspace, None if review is None else review.registry),
    )
    if known is None or "waits_since" not in known:
        return None
    if (since := known["waits_since"]) is None:
        return "The companies' names and index lists are not recorded yet: ask again in a minute."
    at = datetime.fromtimestamp(since / 1e6, UTC).strftime("%Y-%m-%d %H:%M UTC")
    return (
        f"The companies' names and index lists here are of {at}; a newer change waits to"
        " be recorded. Do not take a name or a list as settled: ask again in a minute."
    )


def read_surface(operations: QuestionHost) -> dict[str, object]:
    """What a SELECT may read here, as it stands (`history.read_surface`)."""
    try:
        found = history.read_surface(waits=partial(told, operations))
    except DataError as error:
        return refused(public_failure(error, "experience.history_unavailable"))
    return refused("experience.history_unavailable") if found is None else found


def read_sql(
    request: PortfolioResearchOperationRequest, operations: QuestionHost
) -> dict[str, object]:
    """One agent SELECT over the registered views, read only (`history.read_sql`); refused by
    name, with the reader's own words on the statement."""
    assert request.experience_statement is not None
    try:
        found = history.read_sql(
            statement=request.experience_statement, waits=partial(told, operations)
        )
    except DataError as error:  # the read's own code, or the history unavailable
        return refused_in_words(error)
    return refused("experience.history_unavailable") if found is None else found


def refused_in_words(error: DataError) -> dict[str, Any]:
    """A statement's or a taken table's refusal, with its owner's words on what to change."""
    code = public_failure(error, "experience.history_unavailable")
    body = refused(code)
    if code.startswith("data_take.") or code in {
        "experience.sql_invalid",
        "experience.sql_unreadable",
        "experience.sql_off_the_surface",
        "experience.sql_refused",
        "experience.sql_busy",
        "experience.sql_too_long",
        "experience.sql_too_large",
    }:
        said = error.failure.message
        body["statement_error"] = said
        body["detail"] = f"{refusal_words(code)['detail'].rstrip('.')}: {said}."
    return body


def route(call: WorkspaceOperationCall[QuestionHost]) -> dict[str, object]:
    """Serve a question to the data, or the list of what one may read."""
    if call.request.operation == "DATA_SHOW":
        return read_surface(call.operations)
    return read_sql(call.request, call.operations)
