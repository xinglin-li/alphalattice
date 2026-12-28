"""The days of a named list from before the workspace held it, on each day's own members.

A day's names are those of the public filing in force, up to the first day the workspace saw the
list itself. Each name's prices are the list's own older ones, then the workspace's: two reads of
one source on one basis, joined as one series. Its factor values are made from that series when a
day is read, by the code the daily's are made by, and nothing of them is kept. No sector is known
for those days, so a day of the whole list has none and no rank inside one; for a part of it that
a file names, the first industry known of each company stands in.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import numpy as np

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.validation.screening_statistics import sector_ranks
from alphalattice.control.task_control.strategy_day import (
    DayTable,
    FloatArray,
    measured_sectors,
)
from alphalattice.foundation.feature_engine.producers.base_materializer import (
    BaseFeatureMaterializer,
)
from alphalattice.foundation.feature_engine.producers.factors.catalog import (
    default_extension_kernel_registry,
)
from alphalattice.foundation.feature_engine.producers.reference_data import MarketReference
from alphalattice.foundation.feature_engine.runtime.file_lists import NamedList
from alphalattice.foundation.feature_engine.runtime.service import (
    catalog_reads_as_traded,
    feature_source_frame,
)
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    RETURNS,
    DayRevisions,
    StrategyDay,
    close_returns,
    closed_sessions,
    workspace_manifest,
)
from alphalattice.foundation.feature_engine.storage.repositories import FeatureSourceInputs
from alphalattice.foundation.market_data_ops.runtime.filing_prices import (
    DatedList,
    FilingPrices,
    manifest_at,
)
from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository, RawMarket
from alphalattice.foundation.market_data_ops.storage.market_moments import MarketAt, markets_at

if TYPE_CHECKING:
    import pandas as pd
    import pyarrow as pa
    from numpy.typing import NDArray

    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog


MEMBERS_KNOWN: Final = date(2019, 8, 29)
"""The first session the Nasdaq-100's members are known for: the one after a fund that holds the
index first filed them in public."""


REFERENCE_NOT_IN: Final = "strategy_judge.reference_not_in_yet"


@dataclass(frozen=True)
class DatedMarket:
    """A named list on its days, with the joined prices and actions of each name."""

    listed: DatedList
    market: RawMarket
    """Each name's prices and actions under the listing the list calls it by."""
    reference: tuple[pa.Table, tuple[CorporateActionEvent, ...]]
    """The market reference the factors read, joined alike."""
    catalog: FeatureCatalog
    basis: Any
    known_us: int
    symbols: Mapping[str, str]
    """The workspace's own symbol of each of its listings read here."""
    called: Mapping[str, str]
    """What a file calls each name on every day."""
    _factors: dict[str, pd.DataFrame] = field(default_factory=dict)

    @classmethod
    def read(
        cls,
        workspace: Path,
        catalog: FeatureCatalog,
        list_name: str,
        first: date,
        through: date,
        *,
        known_us: int,
        besides: Collection[str] = (),
    ) -> DatedMarket:
        """The list from `first` to `through`, its prices from as far back as they were read, and
        those of the workspace's listings `besides`, all as known at the moment `known_us`."""
        store = MarketDataRepository(workspace)
        manifest = manifest_at(store, workspace_manifest(store), known_us)
        prices = FilingPrices(store.path, manifest, known_us=known_us)
        listed = prices.dated(list_name, first, through, reference="SPY")
        if listed.reference is None:
            raise DataError(
                "The earlier SPY reference prices have not arrived yet.",
                code=REFERENCE_NOT_IN,
            )
        spy = MarketReference.spy(manifest).listing_id
        asked = {spy, listed.reference, *besides}
        asked |= {name.listing_id for name in listed.names.values() if name.held_from}
        asked |= {name.older for name in listed.names.values() if name.older}
        start = first - timedelta(days=3 * 365)
        market = prices.raw_market(sorted(asked), first=start, through=through)
        own = {
            listing: _joined(
                market,
                name.older,
                listing if name.held_from is not None else None,
            )
            for listing, name in listed.names.items()
        } | {one: _joined(market, None, one) for one in besides if one not in listed.names}
        joined = RawMarket(
            {listing: bars for listing, (bars, _) in own.items() if bars is not None},
            {listing: actions for listing, (_, actions) in own.items()},
            market.revision,
        )
        whole, acted = _joined(market, listed.reference, spy)
        assert whole is not None  # the workspace was prepared with it
        symbols = {item.listing_id: item.symbol for item in manifest.listings}
        if left := [one for one in besides if one not in symbols and one not in listed.names]:
            held = markets_at(store.path, [known_us], left, through, through)
            symbols |= {} if held is None else held[0].symbols
        return cls(
            listed,
            joined,
            (whole, acted),
            catalog,
            manifest.profile.daily_price_basis,
            known_us,
            symbols,
            _called(listed, symbols),
        )

    def days(
        self,
        asked: Sequence[date],
        on: NamedList | None = None,
        industries: Mapping[date, Mapping[str, str]] | None = None,
    ) -> Iterator[StrategyDay]:
        """Each of `asked`, in their order, with the factors of the names listed that day, or of
        those of them on the part of the list a file names, with their `industries` of the day."""
        if not asked:
            return
        scheduled = closed_sessions(
            asked[0] - timedelta(days=RETURNS * 3 // 2 + 30), asked[-1], known_us=self.known_us
        )
        place = {session: at for at, session in enumerate(scheduled)}
        members = self.listed.members if on is None else on.members
        listings = tuple(sorted({name for day in asked for name in members[day]}))
        column = {listing: at for at, listing in enumerate(listings)}
        returns = close_returns(
            self._closes(listings), listings, scheduled, split_prices=self.basis == "split_adjusted"
        )
        called = self.called
        factors = [self._values(listing, scheduled) for listing in listings]
        ids = tuple(self.catalog.factor_ids)
        for day in asked:
            order = tuple(sorted(members[day], key=called.__getitem__))
            columns = [column[listing] for listing in order]
            last = place[day] + 1
            own = np.stack([factors[at][last - 1] for at in columns])
            across = on is not None and on.across
            of_day = {} if industries is None else industries[day]
            sectors = tuple(of_day.get(listing) for listing in order)
            yield StrategyDay(
                DayTable(
                    day=day,
                    names=tuple(called[listing] for listing in order),
                    sectors=sectors,
                    factor_ids=ids,
                    factors=own,
                    ranks=sector_ranks(
                        own, ("",) * len(order) if across else measured_sectors(sectors)
                    ),
                    sessions=scheduled[last - RETURNS : last],
                    returns=returns[last - RETURNS : last, columns],
                    score_ids=(),
                    scores=np.empty((len(order), 0)),
                ),
                order,
                DayRevisions(
                    known_us=self.known_us,
                    lived=False,
                    members="filing",
                    definitions=self.catalog.binding.catalog_hash,
                    code=self.catalog.binding.formula_implementation_hash,
                ),
            )

    def priced(self, listing: str, sessions: NDArray[np.datetime64]) -> NDArray[np.bool_]:
        """On which of `sessions` a name has a price."""
        bars = self.market.bars.get(listing)
        if bars is None:
            return np.zeros(len(sessions), dtype=np.bool_)
        return np.isin(sessions, bars["session_date"].to_numpy())

    def _closes(self, listings: Sequence[str]) -> MarketAt:
        tables = [
            (at, self.market.bars[one])
            for at, one in enumerate(listings)
            if one in self.market.bars
        ]
        return MarketAt(
            symbols={},
            sessions=np.concatenate([bars["session_date"].to_numpy() for _, bars in tables]),
            columns=np.concatenate([np.full(bars.num_rows, at) for at, bars in tables]),
            prices=np.concatenate([bars["close"].to_numpy() for _, bars in tables]),
            actions=self.market.actions,
        )

    def _values(self, listing: str, scheduled: Sequence[date]) -> FloatArray:
        """A name's factor values on each scheduled session, missing where it has no bar."""
        ids = list(self.catalog.factor_ids)
        bars = self.market.bars.get(listing)
        if bars is None or not bars.num_rows:
            return np.full((len(scheduled), len(ids)), np.nan)
        if (made := self._factors.get(listing)) is None:
            made = self._factors[listing] = self._made(listing, bars)
        values: FloatArray = made.reindex(list(scheduled)).to_numpy(dtype=float)
        return values

    def _made(self, listing: str, bars: pa.Table) -> pd.DataFrame:
        first, last = bars["session_date"][0].as_py(), bars["session_date"][-1].as_py()
        sessions = closed_sessions(first, last, known_us=self.known_us)
        own = self._frame(listing, bars, self.market.actions[listing], sessions)
        block = BaseFeatureMaterializer(
            self.catalog, kernel_registry=default_extension_kernel_registry()
        ).materialize_listing(
            listing_id=listing,
            projected_bars=own,
            market_bars=self._frame("SPY", *self.reference, None),
            sessions=sessions,
        )
        return block.values.set_index("session_date")[list(self.catalog.factor_ids)]

    def _frame(
        self,
        listing: str,
        bars: pa.Table,
        actions: Sequence[CorporateActionEvent],
        sessions: Sequence[date] | None,
    ) -> pd.DataFrame:
        return feature_source_frame(
            FeatureSourceInputs(
                listing_id=listing,
                bars=bars,
                actions=tuple(actions),
                adjusted_close=None,
                daily_price_basis=self.basis,
                allow_missing_adjusted=sessions is not None,
                as_traded=catalog_reads_as_traded(self.catalog) and sessions is not None,
                raw_hash="",
                action_hash="",
            ),
            sessions=sessions,
        )


def _joined(
    market: RawMarket, older: str | None, own: str | None
) -> tuple[pa.Table | None, tuple[CorporateActionEvent, ...]]:
    """One name's bars and actions: the older ones, and from the workspace's first session of it
    the workspace's."""
    import pyarrow as pa  # lazy: joined only where a dated list is read
    import pyarrow.compute as pc  # lazy: as above

    parts = [market.bars[one] for one in (older, own) if one is not None]
    parts = [bars for bars in parts if bars.num_rows]
    if not parts:
        return None, ()
    if len(parts) == 1:
        held = older if own is None or not market.bars[own].num_rows else own
        assert held is not None
        return parts[0], tuple(market.actions[held])
    assert older is not None and own is not None
    before, after = parts
    begins = after["session_date"][0].as_py()
    before = before.filter(pc.less(before["session_date"], begins))
    actions = (
        *(one for one in market.actions[older] if one.effective_date < begins),
        *(one for one in market.actions[own] if one.effective_date >= begins),
    )
    named = pa.array([own]).dictionary_encode().cast(before["listing_id"].type)
    before = before.set_column(
        before.column_names.index("listing_id"),
        "listing_id",
        pc.take(named, pa.array(np.zeros(before.num_rows, dtype=np.int32))),
    )
    return pa.concat_tables([before, after.cast(before.schema)]), tuple(
        replace(one, listing_id=own) for one in actions
    )


def _called(listed: DatedList, symbols: Mapping[str, str]) -> Mapping[str, str]:
    """What a file calls each name: the workspace's own symbol, else its ticker, with its
    security's number beside it where two share one."""
    called: dict[str, str] = {}
    taken = {symbol for listing, symbol in symbols.items() if listing in listed.names}
    for listing, name in sorted(listed.names.items()):
        if listing in symbols:
            called[listing] = symbols[listing]
            continue
        ticker = name.ticker
        called[listing] = (
            ticker if ticker not in taken else f"{ticker}.{listing.rsplit('/', 1)[-1]}"
        )
        taken.add(called[listing])
    return called


__all__ = ["MEMBERS_KNOWN", "REFERENCE_NOT_IN", "DatedMarket"]
