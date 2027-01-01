"""The Nasdaq-100 at development size: a list with sectors of one and two names, a company that has
traded for just as long as the example reads and one a session short of it, served offline, with
the years behind it: its fund's quarterly reports, and a company that left in the middle of them."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import date, datetime
from itertools import pairwise
from typing import Final

from alphalattice.capabilities.domain_contracts.ranked_history import RANKED_SESSIONS
from alphalattice.foundation.market_data_ops.sources.filings import FilingMember, FundFiling
from alphalattice.foundation.market_data_ops.sources.manifest import (
    UniverseManifest,
    build_current_index_acquisition_manifest,
)
from alphalattice.foundation.market_data_ops.sources.providers import HydrationEvidence
from alphalattice.foundation.market_data_ops.sources.universe import (
    NASDAQ_100_STANDARD,
    CurrentUniverseBootstrap,
    ResearchWhitelistStandard,
)
from tests._support import development_universe as development
from tests._support.development_universe import AS_OF, OBSERVED_AT, DevelopmentProvider, Listing

SECTORS: Final = {
    "Technology": ("NTA", "NTB", "NTC", "NTD", "NTE", "NTF"),
    "Healthcare": ("NHA", "NHB", "NHC", "NHD", "NHE", "NHF"),
    "Energy": ("NEA", "NEB"),
    "Basic Materials": ("NMA",),
}
SMALL: Final = frozenset({"NEA", "NEB", "NMA"})
"""The names whose sector has fewer than five."""
YOUNG, NEWEST = "NTF", "NYA"
"""One listed after the list's first prices and old enough to be ranked; one that is not."""
ENTRY: Final = date(2026, 8, 3)
"""The day the first positions are for: the Monday after the prices end."""
LEFT: Final = frozenset({"NEB", "NTE"})
"""The companies held from the first day that have left the list by that Tuesday's evening: one of
a sector of two names and one of a sector of six."""
SWAPPED: Final = date(2026, 8, 6)
"""The Thursday from which the index lists one company in another's place."""
JOINED: Final = Listing("NTG", "NASDAQ100", "Technology", price=88.0)
OUT: Final = "NTD"
"""The company it takes in that day and the one it drops, both of its largest sector."""
IN_TWO: Final = date(2026, 8, 10)
"""The Monday from which one of its companies is in a second index too."""
GROWING: Final = "NHF"
"""One that has every factor for the first time on that Tuesday, its 277th session."""
BEGAN: Final = {YOUNG: RANKED_SESSIONS, NEWEST: RANKED_SESSIONS - 1, GROWING: 275}
"""The sessions each has traded for."""
STANDARD: Final = replace(NASDAQ_100_STANDARD, minimum_factor_listings=10)
LISTINGS: Final = (
    *(
        Listing(symbol, "NASDAQ100", sector, price=40.0 + 7 * place)
        for sector, symbols in SECTORS.items()
        for place, symbol in enumerate(symbols)
    ),
    Listing(NEWEST, "NASDAQ100", "Healthcare"),
)
GONE: Final = Listing("NGO", "NASDAQ100", "Technology", price=90.0)
"""A company that left the list in the middle of the years behind, and is in no list since."""
GONE_ON: Final = date(2023, 3, 31)
"""The last quarter's end a report names it at."""
SERVED_FROM: Final = date(2018, 6, 1)
"""The first session the market source serves."""
TRADED: Final = (*LISTINGS, JOINED, GONE)
"""Every company with prices here: the list's own, the one that joins later, the one that left."""


class Nasdaq100Provider(DevelopmentProvider):
    """The development provider, with the days its two young companies began to trade."""

    def _served(self, item: Listing, index: int) -> bool:
        last = self.sessions.index(AS_OF)
        return index > last - BEGAN.get(item.symbol, last + 1) and super()._served(item, index)

    def fetch_hydration(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ) -> HydrationEvidence:
        """A company's whole history in one answer, as the market source gives it."""
        named = {"listing_id": listing_id, "provider_symbol": provider_symbol}
        rows = self.fetch_daily((provider_symbol,), start=start, end=end)[provider_symbol]
        return HydrationEvidence(
            tuple(rows),
            self.fetch_action_history(**named, start=start, end=end),
            self.fetch_adjusted_close_history(**named, start=start, end=end),
        )


def provider(*, clock: Callable[[], datetime] = lambda: OBSERVED_AT) -> Nasdaq100Provider:
    sessions = development.calendar_sessions(SERVED_FROM)
    rows = (len(TRADED) + 1) * len(sessions)
    return Nasdaq100Provider(clock=clock, sessions=sessions, listings=TRADED, row_cap=rows)


def filings() -> Iterator[FundFiling]:
    """The fund's report for each quarter's end since 2019, of who was listed and traded then,
    public two months later."""
    source = provider()
    closes = {
        symbol: {bar.session: bar.close for bar in source.bars_for(symbol)}
        for symbol in source.by_symbol
    }
    ends = [day for day, after in pairwise(source.sessions) if day.month != after.month]
    for end in (day for day in ends if day.month % 3 == 0 and day.year >= 2019):
        public = next((day for day in source.sessions if (day - end).days >= 59), None)
        if public is None:
            return
        held = [
            {
                "ticker": symbol,
                "as_filed_ticker": symbol,
                "isin": f"ISIN-{symbol}",
                "issuer": f"{symbol} Inc",
                "filed_shares": "1000",
                "filed_value_usd": str(1000 * days[end]),
            }
            for symbol, days in closes.items()
            if end in days and symbol != JOINED.symbol and (symbol != GONE.symbol or end <= GONE_ON)
        ]
        yield FundFiling(
            f"filed-{end}",
            "NPORT-P",
            f"https://example.invalid/{end}",
            end,
            public,
            None,
            tuple(str(at) for at in range(1, len(held) + 1)),
            tuple(FilingMember(str(at), row) for at, row in enumerate(held, 1)),
        )


def source_loader(
    *, observed_at: datetime, standard: ResearchWhitelistStandard
) -> CurrentUniverseBootstrap:
    """The list as the index's own page gives it that day, asked for by its standard."""
    assert standard.construction_rule == NASDAQ_100_STANDARD.construction_rule
    day = observed_at.date()
    listed = [one for one in LISTINGS if one.symbol not in LEFT or day <= ENTRY]
    if day >= SWAPPED:
        listed = [JOINED if one.symbol == OUT else one for one in listed]
    if day >= IN_TWO:
        listed = [replace(listed[0], index="NASDAQ100 SP500"), *listed[1:]]
    return development.bootstrap(observed_at, listings=listed, standard=STANDARD)


def settled_source_loader(
    *, observed_at: datetime, standard: ResearchWhitelistStandard
) -> CurrentUniverseBootstrap:
    """The same list on every day, for a road that is about something else than its changes."""
    assert standard.construction_rule == NASDAQ_100_STANDARD.construction_rule
    return development.bootstrap(observed_at, listings=LISTINGS, standard=STANDARD)


def manifest(observed_at: datetime) -> UniverseManifest:
    """The settled list as its first preparation binds it: known before any workspace holds one."""
    from alphalattice.control.product_host.maintenance.data_update import PROFILE

    listed = settled_source_loader(observed_at=observed_at, standard=STANDARD)
    return build_current_index_acquisition_manifest(PROFILE, listed)
