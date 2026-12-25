"""How fresh and how whole a workspace's data are, for the Workbench's Data page: the day each kind
of it goes to, how many of the list's companies it covers, and which of them are not used."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, cast

from alphalattice.capabilities.portfolio_backtesting.active_metrics import (
    TRADING_SESSIONS_PER_YEAR,
)
from alphalattice.control.data_platform.readiness import latest_settled_us_session
from alphalattice.control.product_host.composition.company_name_display import (
    company_names,
    page_companies,
)
from alphalattice.control.product_host.composition.local_web_query import _optional
from alphalattice.control.product_host.data_preparation.left_out import set_aside
from alphalattice.evidence.alternative_evidence.storage import world_reads as filings
from alphalattice.foundation.feature_engine.runtime.strategy_days import closed_sessions
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.foundation.market_data_ops.storage import coverage
from alphalattice.interface.local_application.web import LocalWebError

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.portfolio_operations_core import (
        _PortfolioOperationsCore,
    )
    from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest
    from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository

_PROFILE: Final = "us-current-index-research"
_WHY: Final = {"MARKET_DATA": "prices", "BASE_FEATURES": "history", "SECTOR_REFERENCE": "sector"}
"""Why a company set aside is not used, by what its data must still prove."""
_YOUNG: Final = "insufficient_research_history"
"""The code of a company whose prices do not go back as far as a study needs."""


def read_workbench_data(
    operations: _PortfolioOperationsCore, query: Mapping[str, list[str]]
) -> dict[str, Any]:
    """The Data page's one read of what the workspace holds.

    Args:
        operations: The Host's operations: its market store, its Panel and its clock.
        query: The request's query, which names the language of the companies' names.

    Returns:
        The first and the last day with prices, how many sessions they hold and how many have
        closed since; each kind of data with how many of the list's companies it covers and the
        day it goes to; how many filings are held; and every company of the list, with why it is
        not used where it is not and the years of prices of one that has too few. Nothing but its
        status before the first prices are in.
    """
    if set(query) - {"language"}:
        raise LocalWebError("workbench.query_field_unknown")
    asked = _optional(query, "language")
    if asked not in {None, "en", "zh"}:
        raise LocalWebError("local_web.query_parameter_invalid:language")
    issues = operations.data_issues
    market, now = issues.market, issues.clock()
    record = market.readiness.load(_PROFILE)
    if record is None or record.active_manifest_revision is None:
        return {"status": "NOT_PREPARED"}
    used = market.load_universe_manifest_revision(record.active_manifest_revision)
    held = market.manifest_raw_range(used)
    if held is None:
        return {"status": "NOT_PREPARED"}
    first, through = held
    known_us = (now - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1)
    closed = closed_sessions(first, latest_settled_us_session(now), known_us=known_us)
    companies = _companies(operations, {one.symbol for one in used.listings}, asked or "en")
    checked = record.last_checked_at
    index = FeatureStateRepository(market.database, market_data=market).market_reference()
    port = filings.serving()
    filed = {} if port is None else filings.filed(port)
    read = {one["ticker"]: filed[one["ticker"]] for one in companies if one["ticker"] in filed}
    return {
        "status": "PREPARED",
        "since": first,
        "through": through,
        "closed": closed[-1],
        "sessions": sum(day <= through for day in closed),
        "late": sum(day > through for day in closed),
        "used": len(used.listings),
        "filings": sum(count for count, _ in read.values()),
        "kinds": [
            _kind("list", len(companies), None if checked is None else checked.replace(tzinfo=UTC)),
            *_market_kinds(market, used, through),
            _kind("filings", len(read), max((last for _, last in read.values()), default=None)),
            *([] if index is None else [_kind("index", None, cast(date, index["latest_session"]))]),
        ],
        "companies": companies,
    }


def _kind(kind: str, covered: int | None, through: date | datetime | None) -> dict[str, Any]:
    """One kind of data: how many companies it covers, None for the index, which stands for none of
    them, and the day it goes to, None where none was read."""
    return {"kind": kind, "covered": covered, "through": through}


def _market_kinds(
    market: MarketDataRepository, used: UniverseManifest, through: date
) -> list[dict[str, Any]]:
    """What the market store holds of the companies used, each kind counted where it reaches its own
    last day."""
    state = FeatureStateRepository(market.database, market_data=market)
    listings = [one.listing_id for one in used.listings]
    priced = [last for _, last in market.listing_raw_ranges(listings).values()]
    acted = list(coverage.actions_read_through(market, listings).values())
    acted_to = max(acted, default=None)
    sectors = state.current_sector_state(used)
    return [
        _kind("prices", priced.count(through), through),
        _kind("actions", 0 if acted_to is None else acted.count(acted_to), acted_to),
        _kind(
            "sectors",
            len(state.sector_classifications(listings)),
            None if sectors is None else sectors.sector_observed_at,
        ),
    ]


def _companies(
    operations: _PortfolioOperationsCore, used: set[str], language: str
) -> list[dict[str, Any]]:
    """Every company of the list by its symbol, with why one of them is not used."""
    issues, review = operations.data_issues, operations.review
    names = company_names(
        operations.workspace_session.workspace, None if review is None else review.registry
    )
    aside = set_aside(issues.market, issues.panel, names, issues.clock().date())
    unqualified = coverage.unqualified(issues.market, _PROFILE)
    source = issues.market.source_admission_manifest(market_profile_id=_PROFILE)
    rows = [
        {"listing_id": one.listing_id, "name": one.symbol}
        for one in (() if source is None else source.listings)
        if one.symbol in names
    ]
    shown = page_companies(cast(Any, rows), review, names, language)

    def why(symbol: str) -> dict[str, Any]:
        if symbol in used:
            return {"why": None}
        if symbol in aside:
            return {"why": _WHY[aside[symbol]]}
        code, observed = unqualified.get(symbol, ("", None))
        if code == _YOUNG and observed is not None:
            return {"why": "young", "years": round(observed / TRADING_SESSIONS_PER_YEAR, 1)}
        return {"why": "prices" if code else "history"}

    return [{"ticker": one, "name": shown.get(one, one), **why(one)} for one in sorted(names)]
