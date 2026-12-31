"""What a person is told of a data fault: the companies it kept from being chosen, in one place.

A fault that a rule settles stands in the record alone. A person hears of one only where it changed
their result: a company that could not be judged on the session, and so was not bought, was sold or
stayed held without a new judgement. One sentence each says which company, what was done and why,
with no fault code; the page, the report and the agent's answer all read it from here.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from datetime import date
from itertools import product
from pathlib import Path
from typing import Any, Final, Protocol

from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo
from alphalattice.foundation.feature_engine.contracts import PanelSourceExclusion
from alphalattice.foundation.feature_engine.inputs.contracts import (
    quarantine_qualification_domain,
)
from alphalattice.foundation.feature_engine.runtime.strategy_days import workspace_manifest
from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository
from alphalattice.foundation.market_data_ops.runtime.universe_onboarding import (
    listing_outcome_category,
)
from alphalattice.foundation.market_data_ops.storage import coverage, world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    market_store,
)
from alphalattice.foundation.market_data_ops.storage.listing_markets import (
    listing_market,
    own_market,
)
from alphalattice.interface.local_application.message_catalog import catalog_words

_WHY: Final = {
    "MARKET_DATA": "data.left_out.prices",
    "BASE_FEATURES": "data.left_out.history",
    "SECTOR_REFERENCE": "data.left_out.sector",
}
"""Why a company could not be judged, by what its data must still prove."""
_DONE: Final = {
    "SOLD": "data.left_out.sold",
    "KEPT": "data.left_out.kept",
    "LEFT_OUT": "data.left_out.not_chosen",
}
"""The sentence for what was done with a company, in the order they are said: what changed a holding
first."""
_HELD: BoundedMemo[tuple[object, ...], dict[str, str]] = BoundedMemo(
    capacity=4, cache_id="product_host.set_aside"
)
"""What the last sessions asked of could not judge, by their store as it was last written."""


_LISTED: BoundedMemo[tuple[object, ...], dict[str, dict[str, str]]] = BoundedMemo(
    capacity=2, cache_id="product_host.listed"
)
"""The workspace's list and the roster admitted from it, by their store as it was last written."""
_PROFILE: Final = "us-current-index-research"


def listed(market: MarketDataRepository) -> dict[str, str]:
    """The ticker of every company of the workspace's list, by its listing; none before there is
    a list."""
    return {} if market_store(market) is None else dict(_rosters(market).get("list", {}))


def listed_elsewhere(workspace: Path, names: Collection[str]) -> dict[str, str]:
    """The ticker of each of a file's list that the workspace's own list does not name, by its
    listing: a name a hand wrote, or a company of another market."""
    market = MarketDataRepository(workspace)
    if not (names := {*names} - listed(market).keys()):
        return {}
    of = listing_market(names)
    profile = workspace_manifest(market, of=None if of == own_market(_PROFILE) else of).profile
    return coverage.symbols_of(names, market, profile)


def _rosters(market: MarketDataRepository) -> dict[str, dict[str, str]]:
    """The list a workspace's source named and the roster admitted from it, each listing with its
    ticker; proved once until the market store or the Host's catalogue is written."""
    key = (str(market.path), *coverage.written(market))
    if (held := _LISTED.get(key)) is None:
        source = market.source_admission_manifest(market_profile_id=_PROFILE)
        readiness, admitted = market.readiness.load(_PROFILE), None
        if readiness is not None and readiness.active_manifest_revision is not None:
            admitted = market.load_universe_manifest_revision(readiness.active_manifest_revision)
        held = _LISTED[key] = {
            name: {item.listing_id: item.symbol for item in roster.listings}
            for name, roster in (("list", source), ("admitted", admitted))
            if roster is not None
        }
    return held


def left_out(
    market: MarketDataRepository,
    panel: PanelStateRepository,
    names: Mapping[str, str],
    session: date,
    *,
    sold: Collection[str] = (),
    held: Collection[str] = (),
) -> list[dict[str, Any]]:
    """The sentences a session's result needs, none when every company could be judged.

    Args:
        market: The workspace's market store, whose source roster names each listing.
        panel: The Panel's state, which dates each company it set aside.
        names: Each current member's company name, by its symbol; none known leaves the symbols.
        session: The session the result was formed on; one made ready before any result reads
            the day it is read.
        sold: The symbols the result sold.
        held: The symbols the result holds.

    Returns:
        Each sentence in English, with its message, reason and companies for a page in another
        language, their symbols and what was done with them.
    """
    return _sentences(set_aside(market, panel, names, session).items(), names, sold, held)


def not_in_the_list(
    companies: Iterable[tuple[str, str, Sequence[str], str | None]],
) -> list[dict[str, Any]]:
    """The companies a list was asked for and does not have, one sentence for each reason, once
    the list is made; each is given by its symbol, state, quality reasons and failure code."""
    catalog, said = catalog_words(), defaultdict[str, list[str]](list)
    for symbol, state, reasons, code in companies:
        if (kind := listing_outcome_category(state, reasons, code)) is None:
            continue
        check = f"asked_names.check.{(code or '').rpartition('.')[2]}"
        if check in catalog:
            why = check
        elif (code or "").startswith("data.sanitizer."):
            why = "asked_names.check.unnamed"
        else:
            why = _NOT_LISTED.get(code or kind) or _NOT_LISTED.get(kind, "data.left_out.prices")
        said[why].append(symbol)
    return [
        {
            "words": catalog["data.left_out.not_in_list"]["en"].format(
                reason=catalog[why]["en"], companies=", ".join(sorted(symbols))
            ),
            "message": "data.left_out.not_in_list",
            "why": why,
            "companies": sorted(symbols),
            "done": "NOT_IN_LIST",
            "symbols": sorted(symbols),
        }
        for why, symbols in sorted(said.items())
    ]


_NOT_LISTED: Final = {
    "data.empty_payload": "data.left_out.no_prices",
    "data.provider_timeout": "data.left_out.no_answer",
    "ACQUISITION_FAILURE": "data.left_out.not_read",
    "HISTORY_INELIGIBLE": "data.left_out.short",
}
"""Why a company is not in a list, by what its fetch ended with or else by its kind; a check of
ours that refused what came is said by its own words."""


class Bind(Protocol):
    """A list that a maintenance cycle made active, and the Task whose step did."""

    @property
    def manifest_revision(self) -> str:
        """The list, by its revision."""

    @property
    def owner_task(self) -> str | None:
        """The Task, or None where the record names none."""


def left_out_by_update(
    market: MarketDataRepository, binds: Iterable[Bind], task: str, before: str
) -> list[dict[str, Any]]:
    """The sentence of an update that made a list active without a company it began with, which an
    admission had set aside, in the form of `left_out`; none for any other update.

    The record does not prove which company the update itself left out, or why, so the sentence
    names none and says where to look.

    Args:
        market: The workspace's market store, which holds each list by its revision.
        binds: Every list a cycle made active, in the order recorded.
        task: The update's Task.
        before: The list that the update's own plan began from, by its revision.
    """
    decisions, aside, stands = world_reads.decisions(market.path), set[str](), set[str]()
    for revision in dict.fromkeys(one.manifest_revision for one in binds if one.owner_task == task):
        admitted = [
            json.loads(one.document) for one in decisions.admissions(manifest_revision=revision)
        ]
        aside.update(*(one["quarantined_listing_ids"] for one in admitted))
        stands = set().union(*(one["admitted_listing_ids"] for one in admitted))
    if not aside or not stands:
        return []
    try:
        began = market.load_universe_manifest_revision(before).listings
        gone = (aside & {one.listing_id for one in began}) - stands
    except ValueError as error:  # a list still being stored is no reason to refuse the answer
        if str(error) != "market_data_ops.universe_manifest_publish_pending":
            raise
        gone = aside - stands
    if not gone:
        return []
    return [
        {
            "words": catalog_words()["data.left_out.perhaps_by_update"]["en"],
            "message": "data.left_out.perhaps_by_update",
            "why": None,
            "companies": [],
            "done": "PERHAPS_LEFT_OUT",
            "symbols": [],
        }
    ]


def set_aside(
    market: MarketDataRepository,
    panel: PanelStateRepository,
    names: Mapping[str, str],
    session: date,
) -> dict[str, str]:
    """The companies a session could not judge, by symbol, each with what its data must still prove;
    read once until the market store or the Host's catalogue is written.

    Args:
        market: The workspace's market store, whose source roster names each listing.
        panel: The Panel's state, which dates each company it set aside.
        names: Each current member's company name, by its symbol; none known reads every listing.
        session: The session asked of.

    Returns:
        Each symbol with its domain: MARKET_DATA, BASE_FEATURES or SECTOR_REFERENCE.
    """
    key = (str(market.path), *coverage.written(market), session, frozenset(names))
    if (held := _HELD.get(key)) is None:
        held = _HELD[key] = _read_aside(market, panel, names, session)
    return dict(held)


def _read_aside(
    market: MarketDataRepository,
    panel: PanelStateRepository,
    names: Mapping[str, str],
    session: date,
) -> dict[str, str]:
    rosters = _rosters(market)
    if "admitted" not in rosters:
        return {}
    # A company set aside may stand outside the admitted roster; its source roster names it.
    both = {**rosters.get("list", {}), **rosters["admitted"]}
    symbols = {one: symbol for one, symbol in both.items() if not names or symbol in names}
    return {
        symbols[row.listing_id]: _domain(row.reason_codes)
        for row in _exclusions(panel, symbols, (session,))
    }


def _domain(reasons: Iterable[str]) -> str:
    return quarantine_qualification_domain(
        tuple(code for code in reasons if not code.startswith("LEGACY_"))
    )


def _exclusions(
    panel: PanelStateRepository, symbols: Mapping[str, str], sessions: Sequence[date]
) -> tuple[PanelSourceExclusion, ...]:
    return panel.panel_source_exclusions(
        market_profile_id=_PROFILE, sessions=sessions, listing_ids=tuple(sorted(symbols))
    )


def exclusions_in(
    panel: PanelStateRepository, symbols: Mapping[str, str], sessions: Sequence[date]
) -> tuple[tuple[str, date, date, str], ...]:
    """The same dated source exclusions, with their inclusive bounds, in one read."""
    return tuple(
        (symbols[row.listing_id], row.first_session, row.last_session, _domain(row.reason_codes))
        for row in _exclusions(panel, symbols, sessions)
    )


def _sentences(
    aside: Iterable[tuple[str, str]],
    names: Mapping[str, str],
    sold: Collection[str],
    held: Collection[str],
) -> list[dict[str, Any]]:
    """One sentence for each thing done and its reason, however many companies share it."""
    said: dict[tuple[str, str], list[str]] = defaultdict(list)
    for symbol, domain in aside:
        done = "SOLD" if symbol in sold else "KEPT" if symbol in held else "LEFT_OUT"
        said[done, domain].append(symbol)
    catalog, sentences = catalog_words(), []
    for done, domain in product(_DONE, _WHY):
        if symbols := sorted(said.get((done, domain), ())):
            companies = [names.get(symbol, symbol) for symbol in symbols]
            reason = catalog[_WHY[domain]]["en"]
            sentences.append(
                {
                    "words": catalog[_DONE[done]]["en"].format(
                        reason=reason, companies=", ".join(companies)
                    ),
                    "message": _DONE[done],
                    "why": _WHY[domain],
                    "companies": companies,
                    "done": done,
                    "symbols": symbols,
                }
            )
    return sentences
