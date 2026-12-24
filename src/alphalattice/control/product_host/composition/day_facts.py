"""What a day's page says that its report does not: the book's result beside the S&P 500, and
the day of its first one."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID

from alphalattice.control.workspace_runtime.database import open_workspace_database
from alphalattice.foundation.feature_engine.producers.reference_data import SPY_REFERENCE_ID
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.foundation.market_data_ops.publication.projection import project_research_columns
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.kernel import storage

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.portfolio_operations_core import (
        _PortfolioOperationsCore,
    )
    from alphalattice.control.product_host.publication.portfolio_research import (
        PortfolioResearchPipelineManifest,
    )

_DIGITS: Final = 6
_SETTLES_WITHIN: Final = 10  # calendar days, as the sealed benchmark reads past its last formation


def day_facts(operations: _PortfolioOperationsCore, readback: Mapping[str, Any]) -> dict[str, Any]:
    """The two facts of an update a page says, alike in every language.

    Args:
        operations: The Host's operations: its saved books and its workspace.
        readback: The update as a delivery's parts hold it, its position rows made.

    Returns:
        `result` (`day_result`), and `first`, the session that brings the first one.
    """
    return {
        "result": day_result(operations, readback["realized_performance"]),
        "first": first_result(readback),
    }


def first_result(readback: Mapping[str, Any]) -> str:
    """The session whose close brings the book's first result: the one that ends the holding
    entered before this day's, or this day's own where it is the first."""
    entered = readback["publication"]["active_entry"]
    schedule = readback["schedule"] if entered is None else entered["entry"]["schedule"]
    return str(schedule["holding_end_session"])


def day_result(
    operations: _PortfolioOperationsCore, performance: Mapping[str, Any]
) -> dict[str, object] | None:
    """What the book came to beside the index since it was first held.

    Args:
        operations: The Host's operations: its saved books and its workspace.
        performance: The update's `realized_performance`.

    Returns:
        `result_beside_index` over the settled days, at the cost the book was run at; None before
        the first has settled, for a workspace that no longer holds the book, and for a book run
        at a cost the record keeps no returns for.
    """
    book, application = _book_of(operations, performance), operations.application
    if book is None or application is None:
        return None
    result = application.ledger.load_result(book.result_hash)
    economics = application.ledger.load_economics(result.economic_ledger_hash)
    lane = performance["cost_lanes"].get(_cost_of(economics))
    if lane is None:
        return None
    settled = lane["series"]
    return result_beside_index(
        settled, index_returns(operations.workspace_session.workspace, settled)
    )


def book_cost(operations: _PortfolioOperationsCore, book_task_id: str) -> str | None:
    """The cost a side a saved book was run at, in basis points as the lanes are named; None for
    a book the workspace no longer holds."""
    application = operations.application
    book = _book_of(operations, {"source_book_task_id": book_task_id})
    if book is None or application is None:
        return None
    result = application.ledger.load_result(book.result_hash)
    return _cost_of(application.ledger.load_economics(result.economic_ledger_hash))


def _cost_of(economics: Any) -> str:
    return f"{Decimal(economics.cost_bps_per_side).normalize():f}"


def replayed_days(
    replayed: Sequence[Mapping[str, Any]], sessions: Sequence[date]
) -> list[dict[str, Any]]:
    """A book's replay as settled days are listed: each session's holding opens at the next one and
    ends at the one after, so the last two sessions have not ended.

    Args:
        replayed: The replay's rows in order: a session and its net return.
        sessions: The sessions the prices hold, in order.
    """
    known = [day.isoformat() for day in sessions]
    following = dict(zip(known, pairwise(known[1:]), strict=False))
    return [
        {
            "formation_session": row["session"],
            "entry_session": following[row["session"]][0],
            "holding_end_session": following[row["session"]][1],
            "net_simple_return": row["net_simple_return"],
        }
        for row in replayed
        if row["session"] in following
    ]


def _book_of(
    operations: _PortfolioOperationsCore, performance: Mapping[str, Any]
) -> PortfolioResearchPipelineManifest | None:
    """The saved book the update extends; None where it names none, or the workspace no longer
    holds it."""
    task = performance["source_book_task_id"]
    if operations.application is None or task is None:
        return None
    return operations.application.pipeline.find_for_task(UUID(task))


def _index(workspace: Path) -> tuple[MarketDataRepository, str] | None:
    """The prices and the index fund's listing in them; None in a workspace without it."""
    market = MarketDataRepository(workspace)
    if not market.path.is_file():
        return None
    reference = FeatureStateRepository(workspace, market_data=market).market_reference(
        SPY_REFERENCE_ID
    )
    return None if reference is None else (market, str(reference["listing_id"]))


def index_sessions(workspace: Path) -> tuple[date, ...]:
    """The sessions the index fund holds a price for; none in a workspace without it."""
    index = _index(workspace)
    return () if index is None else index[0].raw_bar_sessions(index[1])


def index_returns(workspace: Path, days: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    """The index's return over each day given, by its formation session, in one read.

    The index is the fund SPY with its dividends, from the workspace's own prices, read here and
    never stored: the sealed benchmark's figures (`build_portfolio_benchmark_surface`) without the
    lineage a sealed input names, so nothing else is loaded and nothing is hashed. A day whose
    sessions the index does not hold is not named.
    """
    index = _index(workspace) if days else None
    if index is None:
        return {}
    market, listing = index
    with closing(open_workspace_database(market.path, read_only=True)) as store:
        (basis,) = storage.first(  # as every manifest of the profile reads it
            store.execute(
                "SELECT daily_price_basis FROM market_profile"
                " WHERE market_profile_id = 'us-current-index-research'"
            )
        ) or (None,)
    if basis is None:
        return {}
    formed = [date.fromisoformat(day["formation_session"]) for day in days]
    held = market.raw_market(
        (listing,), first=min(formed), through=max(formed) + timedelta(days=_SETTLES_WITHIN)
    )
    bars = held.bars[listing]
    if not bars.num_rows:
        return {}
    dates = bars.column("session_date")
    first, last = dates[0].as_py(), dates[-1].as_py()
    prices = project_research_columns(
        bars,
        [action for action in held.actions[listing] if first <= action.effective_date <= last],
        daily_price_basis=basis,
    )
    assert prices is not None  # it has bars
    opens, dividends = prices.open_split_adjusted.tolist(), prices.dividends.tolist()
    sessions = [str(day) for day in prices.sessions]
    ended = {
        one: (opens[at + 2] + dividends[at + 2]) / opens[at + 1] - 1.0
        for at, one in enumerate(zip(sessions, sessions[1:], sessions[2:], strict=False))
    }
    asked = {
        (day["formation_session"], day["entry_session"], day["holding_end_session"]) for day in days
    }
    return {one[0]: ended[one] for one in sorted(asked & ended.keys())}


def result_beside_index(
    settled: Sequence[Mapping[str, Any]], index: Mapping[str, float]
) -> dict[str, list[dict[str, Any]]] | None:
    """Our net result and the index's over the settled days, each compounded from the first open.

    Args:
        settled: The days in order, as an update's `realized_performance` lists them.
        index: The index's return over each of them (`index_returns`).

    Returns:
        One point a day held (`line`), under that day, what both came to with it as fractions,
        after the session before the first; a day the index has no price for is left out of both.
        None when no day counts, as on a first day.
    """
    days = [day for day in settled if day["formation_session"] in index]
    if not days:
        return None
    ours = theirs = 1.0
    line: list[dict[str, Any]] = [{"date": days[0]["formation_session"], "ours": 0.0, "index": 0.0}]
    for day in days:
        ours *= 1.0 + day["net_simple_return"]
        theirs *= 1.0 + index[day["formation_session"]]
        line.append(
            {
                "date": day["entry_session"],
                "ours": round(ours - 1.0, _DIGITS),
                "index": round(theirs - 1.0, _DIGITS),
            }
        )
    return {"line": line}
