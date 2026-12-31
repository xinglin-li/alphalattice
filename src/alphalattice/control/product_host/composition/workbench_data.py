"""How fresh and how whole a workspace's data are, for the Workbench's Data page: the day each kind
of it goes to, how many of the list's companies it covers, and which of them are not used."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, cast

from alphalattice.capabilities.data import market_days
from alphalattice.capabilities.domain_contracts.ranked_history import RANKED_SESSIONS
from alphalattice.capabilities.portfolio_backtesting.active_metrics import (
    TRADING_SESSIONS_PER_YEAR,
)
from alphalattice.control.data_platform.readiness import latest_settled_us_session
from alphalattice.control.product_host.composition.company_name_display import (
    company_names,
    former_names,
    listed_companies,
)
from alphalattice.control.product_host.composition.local_web_query import _optional
from alphalattice.control.product_host.data_preparation.left_out import set_aside
from alphalattice.control.task_control.file_list import OWN_LIST
from alphalattice.evidence.alternative_evidence.storage import world_reads as filings
from alphalattice.foundation.feature_engine.runtime.strategy_days import closed_sessions
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.foundation.market_data_ops.storage import coverage
from alphalattice.foundation.market_data_ops.storage.listing_markets import own_market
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
    """The Data page's one read of what the workspace holds, worked out once until its market store
    or the Host's catalogue is written, a session closes, or another list of companies names them.

    Args:
        operations: The Host's operations: its market store, its Panel and its clock.
        query: The request's query, which names the language of the companies' names.

    Returns:
        The first and the last day with prices, how many sessions they hold and how many have
        closed since, with the first of those and the first day whose holdings need them, the
        session after it; each kind of data with how many of the list's companies it covers and
        the day it goes to; how many filings are held; and every company of the list, with why
        it is not used where it is not and the years of prices of one that has too few, or on a
        list that takes young companies the sessions it has traded and the first day it can be
        ranked. Before the first prices are in, its status alone. Beside either, what the person's
        own sources hold (`source_rows.kept_tables`).
    """
    if set(query) - {"language"}:
        raise LocalWebError("workbench.query_field_unknown")
    asked = _optional(query, "language")
    if asked not in {None, "en", "zh"}:
        raise LocalWebError("local_web.query_parameter_invalid:language")
    issues, review = operations.data_issues, operations.review
    now, language = issues.clock(), asked or "en"
    registry = None if review is None else review.registry
    key = (
        *("data", language, now.date(), latest_settled_us_session(now)),
        *(None if registry is None else registry.registry_hash, *coverage.written(issues.market)),
    )
    if (held := operations.todays.get(key)) is None:
        held = operations.readbacks.read(key, lambda: _composed(operations, now, language))
        operations.todays[key] = held
    plugins = operations.plugins  # what the person's own sources hold moves none of the above
    return held | {"sources": [] if plugins is None else plugins.kept_tables()}


def _composed(operations: _PortfolioOperationsCore, now: datetime, language: str) -> dict[str, Any]:
    market = operations.data_issues.market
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
    unpriced = [day for day in closed if day > through]
    companies = _companies(operations, used, language, closed)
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
        "sessions": len(closed) - len(unpriced),
        "late": len(unpriced),
        "missing": {"closes": unpriced[0], "holdings": _session_after(unpriced[0])}
        if unpriced
        else None,
        "used": sum(one["why"] is None for one in companies),
        "filings": sum(count for count, _ in read.values()),
        "kinds": [
            _kind("list", len(companies), None if checked is None else checked.replace(tzinfo=UTC)),
            *_market_kinds(market, used, through),
            _kind("filings", len(read), max((last for _, last in read.values()), default=None)),
            *([] if index is None else [_kind("index", None, cast(date, index["latest_session"]))]),
        ],
        "companies": companies,
    }


def _session_after(day: date, sessions: int = 1) -> date:
    """The session that many after a day; the next one holds what the day's close decides."""
    for _ in range(sessions):
        day = market_days.session_after(own_market(OWN_LIST), day)
    return day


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
    operations: _PortfolioOperationsCore,
    list_used: UniverseManifest,
    language: str,
    closed: Sequence[date],
) -> list[dict[str, Any]]:
    """Every company of the list by its symbol, with why one of them is not used: one the day set
    aside is not, though it stands in the list in use."""
    issues, review = operations.data_issues, operations.review
    used = {one.symbol for one in list_used.listings}
    asked = operations.workspace_session.workspace, None if review is None else review.registry
    names, former = company_names(*asked), former_names(*asked)
    aside = set_aside(issues.market, issues.panel, names, issues.clock().date())
    unqualified = coverage.unqualified(issues.market, _PROFILE)
    shown = dict(listed_companies(issues.market, review, names, language).values())

    def why(symbol: str) -> dict[str, Any]:
        if symbol in aside:
            return {"why": _WHY[aside[symbol]]}
        if symbol in used:
            return {"why": None}
        code, observed, read_to = unqualified.get(symbol, ("", None, None))
        if code == _YOUNG and observed is not None:
            if list_used.has_small_sectors and read_to is not None:
                since = sum(day > read_to for day in closed)
                ranked = _session_after(read_to, RANKED_SESSIONS - observed)
                return {"why": "new", "sessions": observed + since, "ranked_from": ranked}
            return {"why": "young", "years": round(observed / TRADING_SESSIONS_PER_YEAR, 1)}
        return {"why": "prices" if code else "history"}

    return [
        {"ticker": one, "name": shown.get(one, names[one])}
        | ({"former": former[one]} if one in former else {})
        | why(one)
        for one in sorted(names)
    ]
