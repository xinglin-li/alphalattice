"""A name's factor values made from its own prices, by the code the daily's are made by.

No daily build makes them for a company of a dated list before the workspace saw that list, nor
for a name written by hand that is on no list here. Nothing of them is kept: whoever reads such a
day makes them again from the prices as they were known at its moment.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any, Final

from alphalattice.foundation.feature_engine.producers.base_materializer import (
    BaseFeatureMaterializer,
)
from alphalattice.foundation.feature_engine.producers.factors.catalog import (
    default_extension_kernel_registry,
)
from alphalattice.foundation.feature_engine.producers.reference_data import MarketReference
from alphalattice.foundation.feature_engine.runtime.service import (
    catalog_reads_as_traded,
    feature_source_frame,
)
from alphalattice.foundation.feature_engine.storage.repositories import FeatureSourceInputs
from alphalattice.foundation.market_data_ops.storage.listing_ids import ASKED
from alphalattice.markets import market

if TYPE_CHECKING:
    import pandas as pd
    import pyarrow as pa

    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
    from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
    from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest

BEFORE: Final = timedelta(days=1095)
"""How far before the first day asked the prices are read that its factors look back over."""


def without_builds(manifest: UniverseManifest, listings: Collection[str]) -> frozenset[str]:
    """Those of `listings` no daily build makes the factors of: the names that were asked about,
    and the fund the workspace holds as its market."""
    reference = MarketReference.spy(manifest).listing_id
    return frozenset(one for one in listings if one == reference or one.startswith(ASKED))


@dataclass(frozen=True)
class OwnPrices:
    """What the factors of a name are made with besides its own prices and actions."""

    catalog: FeatureCatalog
    basis: Any
    """The convention the source's daily prices come in."""
    reference: tuple[pa.Table, Sequence[CorporateActionEvent]]
    """The market reference the factors read: its prices and its actions."""
    closed: Callable[[date, date], Sequence[date]]
    """The sessions closed between two days, by the moment the prices are read at."""

    def values(
        self, listing: str, bars: pa.Table, actions: Sequence[CorporateActionEvent]
    ) -> pd.DataFrame:
        """A name's factor values on each session from its first price to its last, one column a
        factor."""
        sessions = self.closed(bars["session_date"][0].as_py(), bars["session_date"][-1].as_py())
        block = BaseFeatureMaterializer(
            self.catalog, kernel_registry=default_extension_kernel_registry()
        ).materialize_listing(
            listing_id=listing,
            projected_bars=self._frame(listing, bars, actions, sessions),
            market_bars=self._frame(str(market(None).reference), *self.reference, None),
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


__all__ = ["BEFORE", "OwnPrices", "without_builds"]
