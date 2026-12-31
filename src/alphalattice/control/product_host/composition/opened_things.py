"""What a try and a factor hold when a person opens them on a page, beside their own figures: the
companies, each by its name in the reader's language and its industry.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Final

import numpy as np

from alphalattice.control.product_host.composition.company_name_display import (
    company_names,
    page_companies,
)
from alphalattice.control.product_host.composition.local_web_query import named
from alphalattice.control.product_host.composition.strategy_judge_task import read_opened_try
from alphalattice.control.product_host.research_authoring.feature_activations import (
    workspace_feature_catalog,
)
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.interface.local_application.cli_contract import BROWSER_LANGUAGE
from alphalattice.interface.local_application.message_catalog import factor_formula
from alphalattice.interface.local_application.web import LocalWebError

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.portfolio_operations_core import (
        _PortfolioOperationsCore,
    )

_PROFILE: Final = "us-current-index-research"
_ENDS: Final = 10
"""How many companies are named at each end of a factor."""
_LOOKBACK: Final = timedelta(days=14)
"""How far before the last day with prices a factor's newest day may lie."""


def read_workbench_try(
    operations: _PortfolioOperationsCore, query: Mapping[str, list[str]]
) -> dict[str, object]:
    """The try the query names, opened (`read_opened_try`), the companies its book held last under
    their names."""
    answer = read_opened_try(query, operations.workspace_session.workspace)
    book: Any = answer.get("last_book")
    if book is not None:
        shown = _companies(operations, {one["listing_id"]: one["ticker"] for one in book["names"]})
        book["names"] = [one | shown[one["listing_id"]] for one in book["names"]]
    return answer


def read_workbench_factor(
    operations: _PortfolioOperationsCore, query: Mapping[str, list[str]]
) -> dict[str, object]:
    """Where a factor puts the companies of the list on the newest day it was worked out for.

    Args:
        operations: The Host's operations: its market store and its reviews' registry.
        query: The request's query, which names the factor.

    Returns:
        How it is worked out (`formula`), and the newest day it holds a value on (`session`), how
        many companies have one, and the ten with the highest and the ten with the lowest, each
        from its own end; without that day where the workspace holds no value of it.
    """
    if set(query) - {"factor"}:
        raise LocalWebError("workbench.query_field_unknown")
    factor, market = named(query, "factor"), operations.data_issues.market
    catalog = workspace_feature_catalog(operations.workspace_session.workspace)
    if factor not in catalog.factor_ids:
        raise LocalWebError("local_web.query_parameter_invalid:factor")
    formula = next(one.formula for one in catalog.factors if one.factor_id == factor)
    said: dict[str, object] = {"factor": factor, "formula": factor_formula(factor, formula)}
    nothing = {"status": "NO_VALUES", **said}
    record = market.readiness.load(_PROFILE)
    if record is None or record.active_manifest_revision is None:
        return nothing
    used = market.load_universe_manifest_revision(record.active_manifest_revision)
    held = market.manifest_raw_range(used)
    if held is None:
        return nothing
    symbols = {one.listing_id: one.symbol for one in used.listings}
    state = FeatureStateRepository(market.database, market_data=market, installed_catalog=catalog)
    of: dict[str, Any] = {
        "listing_ids": tuple(symbols),
        "catalog_hash": catalog.binding.catalog_hash,
    }
    days = state.feature_sessions(**of, start=held[1] - _LOOKBACK, end=held[1])
    if not days:
        return nothing
    rows = state.feature_rows(**of, factor_ids=(factor,), start=days[-1], end=days[-1])
    names = rows["listing_id"].to_numpy(zero_copy_only=False).astype(str)
    values = rows[factor].to_numpy(zero_copy_only=False).astype(float)
    held_by = np.flatnonzero(~np.isnan(values))
    stands = held_by[np.lexsort((names[held_by], values[held_by]))]
    lowest, highest = (
        [(str(names[at]), float(values[at])) for at in ends]
        for ends in (stands[:_ENDS], stands[::-1][:_ENDS])
    )
    shown = _companies(operations, {one: symbols[one] for one, _ in {*lowest, *highest}})
    return {
        "status": "FACTOR",
        **said,
        "session": days[-1].isoformat(),
        "companies": len(stands),
        "highest": [shown[one] | {"value": value} for one, value in highest],
        "lowest": [shown[one] | {"value": value} for one, value in lowest],
    }


def _companies(
    operations: _PortfolioOperationsCore, symbols: Mapping[str, str]
) -> dict[str, dict[str, Any]]:
    """Each listing as a page says it: its ticker, its name in the reader's language and the
    industry it is in today, None where none is on record."""
    market, review = operations.data_issues.market, operations.review
    names = company_names(
        operations.workspace_session.workspace, None if review is None else review.registry
    )
    rows = [{"listing_id": listing, "name": symbol} for listing, symbol in symbols.items()]
    shown = page_companies(rows, review, names, BROWSER_LANGUAGE.get() or "en")
    state = FeatureStateRepository(market.database, market_data=market)
    sectors = state.sector_classifications(tuple(symbols))
    return {
        listing: {
            "ticker": symbol,
            "name": shown.get(symbol, symbol),
            "sector": sectors.get(listing),
        }
        for listing, symbol in symbols.items()
    }


__all__ = ["read_workbench_factor", "read_workbench_try"]
