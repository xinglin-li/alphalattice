"""What a day's page says that its report does not: the book's result beside the S&P 500, the day
of its first one, each holding's industry, and why the day took a company in or let it go."""

from __future__ import annotations

from collections import Counter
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
    """The facts of an update a page says, alike in every language.

    Args:
        operations: The Host's operations: its saved books and its workspace.
        readback: The update as a delivery's parts hold it, its position rows made.

    Returns:
        `result` (`day_result`); `first`, the session that brings the first one; `picked`, the
        session its stocks were chosen on; `sectors` and `listed` (`day_sectors`); and `chosen`
        (`day_chosen`).
    """
    sectors, listed = day_sectors(operations, readback)
    return {
        "result": day_result(operations, readback["realized_performance"]),
        "first": first_result(readback),
        "picked": str(readback["schedule"]["formation_session"]),
        "sectors": sectors,
        "listed": listed,
        "chosen": day_chosen(operations, readback),
    }


def day_chosen(operations: _PortfolioOperationsCore, readback: Mapping[str, Any]) -> dict[str, Any]:
    """Why a day took companies in and let others go. A book trades in parts, one a day: each score
    chooses again who stands in the part due, and this makes the engine's own choice over the
    scores the update sealed.

    Args:
        operations: The Host's operations, whose History opens the update's checkpoint.
        readback: The update as a delivery's parts hold it.

    Returns:
        `rule`, how many each score `picks`, the rank past which one `leaves` and in how many
        `parts` the book trades; `ranks`, for each ticker whose part changed, the score's id and
        the rank by it, None where that day gave it none, under `in` or `out`; and `holds`, the
        same of every score that holds a ticker once the day is done. Empty for a book weighed as
        a whole and for an update that proposes nothing.
    """
    import numpy as np  # lazy: a day's first read alone

    from ....investment.portfolio_strategy_lab.policies.buffered_equal_weight import (  # lazy: too
        whole_book_hysteresis_selection,
    )
    from ....investment.portfolio_strategy_lab.policies.tranche_book import (  # lazy: too
        due_sleeves,
    )

    publication = readback["publication"]
    proposal = publication["pending_proposal"]
    if proposal is None:
        return {}
    checkpoint = operations._research_history().checkpoint(publication["checkpoint_hash"])
    if checkpoint.selected_book is not None:
        return {}
    recipe, axis, book = checkpoint.recipe, checkpoint.ordered_listing_ids, proposal["book"]
    due = due_sleeves(
        formation_index=book["next_position"] + recipe.review_phase, tranches=recipe.tranches
    )
    parts = proposal["input"].get("components") or (proposal["input"],)
    ranks: dict[str, dict[str, tuple[str, int | None]]] = {}
    holds: dict[str, list[tuple[str, int | None]]] = {}
    for at, (component, part) in enumerate(zip(recipe.components, parts, strict=True)):
        scored = {
            listing: score
            for listing, score, eligible in zip(
                part["ordered_listing_ids"], part["scores"], part["decision_eligible"], strict=True
            )
            if eligible and score is not None
        }
        order = sorted(scored, key=lambda listing: (-scored[listing], listing))
        rank = {listing: place for place, listing in enumerate(order, 1)}
        scores = np.asarray([scored.get(listing, np.nan) for listing in axis], dtype=np.float64)
        first, kept = at * recipe.tranches, set[str]()
        for sleeve in range(recipe.tranches):
            held = np.asarray(book["sleeves"][first + sleeve], dtype=np.float64)
            before = {axis[i] for i in np.flatnonzero(held)}
            if sleeve not in due:
                kept |= before
                continue
            chosen = whole_book_hysteresis_selection(
                scores=scores,
                decision_eligible=np.isfinite(scores),
                ordered_listing_ids=axis,
                previous_target_weights=held / held.sum() if held.any() else None,
                top_k=recipe.top_k,
                exit_rank=recipe.exit_rank,
            )
            now = {axis[i] for i in chosen}
            kept |= now
            for way, moved in (("in", now - before), ("out", before - now)):
                for listing in moved:
                    own = ranks.setdefault(readback["listing_labels"][listing], {})
                    own[way] = (component.component_id, rank.get(listing))
        for listing in kept:
            own = holds.setdefault(readback["listing_labels"][listing], [])
            own.append((component.component_id, rank.get(listing)))
    rule = {"picks": recipe.top_k, "leaves": recipe.exit_rank, "parts": recipe.tranches}
    return {"rule": rule, "ranks": ranks, "holds": holds}


def day_sectors(
    operations: _PortfolioOperationsCore, readback: Mapping[str, Any]
) -> tuple[dict[str, str], dict[str, float]]:
    """Each position's industry by its ticker, as the book's own strategy classified it on the
    session its weights were formed, and the part of the whole list's companies each industry is
    in percent; empty where the workspace keeps no such record."""
    from .company_name_display import position_names  # lazy: as on every read of a day
    from .portfolio_result_context import saved_portfolio_sectors  # lazy: as above

    book, application = (
        _book_of(operations, readback["realized_performance"]),
        operations.application,
    )
    if book is None or application is None or operations.workspace_manifest is None:
        return {}, {}
    known = saved_portfolio_sectors(
        workspace=operations.workspace_session.workspace,
        manifest=operations.workspace_manifest,
        program=application.ledger.load_program(book.program_hash),
        session=date.fromisoformat(str(readback["schedule"]["formation_session"])),
    )["by_listing"]
    held = {
        row["name"]: known[row["listing_id"]]
        for row in position_names(readback)
        if known.get(row["listing_id"])
    }
    companies = Counter(filter(None, known.values()))
    return held, {sector: 100 * n / len(known) for sector, n in companies.items()}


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
