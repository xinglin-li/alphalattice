"""A named list's own prices, kept beside the workspace's market and never in its selection."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict
from datetime import date, datetime
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.store import OBSERVED, StorePort
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    RawDailyBar,
)
from alphalattice.foundation.market_data_ops.sources.filing_price_binding import FilingPriceNeed
from alphalattice.foundation.market_data_ops.sources.manifest import MarketProfile
from alphalattice.foundation.market_data_ops.storage.listing_ids import world_listing
from alphalattice.foundation.market_data_ops.storage.world import (
    CALENDARS,
    LATEST,
    PROVIDERS,
    _arrow,
    market_of,
    world_action,
)
from alphalattice.kernel import storage

_RECEIPT = "filing_price_receipt"
FILING: Final = "filing"
"""Before a workspace's id in the name of a listing no default reads."""


class FilingPriceStore:
    """One list's settled securities: each with its own listing, which no default reads."""

    def __init__(self, workspace: str, universe: str, market: MarketProfile) -> None:
        """Bind the list's receipts and listings to its workspace and the open Host's store."""
        port = history.store()
        if port is None:
            raise _unavailable("market store")
        self._port: StorePort = port
        self._market = market
        self._list = f"{workspace}/{universe}/"

    def receipts(self, *, known_us: int = LATEST) -> dict[str, dict[str, Any]]:
        """Each settled security's last receipt written by the moment `known_us`, by its unit."""
        rows = self._port.log.read(
            "SELECT d.spec, d.version FROM definition d JOIN event e ON e.seq = d.registered_seq"
            " WHERE d.family = ? AND instr(d.name, ?) = 1 AND e.recorded_us <= ?"
            " ORDER BY d.version",
            (_RECEIPT, self._list, known_us),
        )
        found = [json.loads(spec) | {"version": version} for spec, version in rows]
        return {receipt["unit"]: receipt for receipt in found}

    def listing(self, unit: str) -> str:
        """The id the market readers take for a security of the list, as they take a workspace's."""
        return f"{FILING}/{self._list}{unit}"

    def settle(
        self,
        unit: str,
        needs: Sequence[FilingPriceNeed],
        coverage: Sequence[Mapping[str, Any]],
        bars: Sequence[RawDailyBar],
        actions: Sequence[CorporateActionEvent],
        *,
        proved: bool,
        observed_at: datetime,
        version: int,
        read_through: date,
        still: Callable[[], None],
    ) -> None:
        """Publish a security's verified sessions, then its receipt, which says through which
        session its splits were read.

        One can be `proved` without `bars`, by the prices already kept. `still` raises where they
        may no longer be kept: it is asked in the writer's own turn, before the first row and
        again right before the commit, so a stop until then leaves no receipt.

        A stop between the two leaves the security unsettled; its next publish finds the same rows.
        """
        port = self._port
        with port.admitting():
            still()
            if bars:
                self._publish(unit, needs, bars, actions, observed_at)
                still()
            listing = self.listing(unit) if proved else None
            spec = {"unit": unit, "listing_id": listing, "coverage": list(coverage)}
            spec["read_through"] = read_through.isoformat()
            port.after_commit(
                lambda: _defined(
                    _RECEIPT,
                    self._list + unit,
                    "A named list's settled prices for one security.",
                    spec,
                    version=version,
                )
            )

    def _publish(
        self,
        unit: str,
        needs: Sequence[FilingPriceNeed],
        bars: Sequence[RawDailyBar],
        actions: Sequence[CorporateActionEvent],
        observed_at: datetime,
    ) -> None:
        market, port = self._market, self._port
        provider = _defined(
            "provider", market.provider, f"The {market.provider} market data provider.", {}
        )
        mic = market_of(market.calendar_id)
        listing = world_listing(self.listing(unit))
        if not self._registered(listing):
            # A reader finds a listing's provider by its symbol, whose key names no listing: a
            # ticker here would take the row of the workspace's own. With no alias, a read of
            # every listing leaves this one out.
            symbol = {"listing_id": listing, "symbol": self.listing(unit), "valid_to": None}
            symbol |= {"valid_from": bars[0].session_date, "lifecycle_state": "ACTIVE"}
            port.publish("provider_symbol", provider, _arrow([symbol]))
            calendars = _defined("provider", CALENDARS, PROVIDERS[CALENDARS], {})
            row = {
                "listing_id": listing,
                "market_id": port.market_id(mic, calendars),
                "currency": market.currency,
                "issuer_name": needs[0].issuer if needs else unit,
                "first_session": bars[0].session_date,
            }
            port.publish("listing", provider, _arrow([row]))
        prices = [asdict(bar) | {"listing_id": listing, OBSERVED: observed_at} for bar in bars]
        for row in prices:
            del row["provider"]
        port.publish("raw_bar", provider, _arrow(prices))
        if actions:
            rows = [
                world_action(
                    (
                        listing,
                        action.provider,
                        action.effective_date,
                        action.action_kind,
                        action.new_shares_per_old_share,
                        action.cash_amount,
                        action.provisional,
                        action.provenance,
                        "ACTIVE",
                        observed_at,
                    ),
                    listing,
                    market.currency,
                    source_payload_digest=None,
                )
                for action in actions
            ]
            port.publish("corporate_action", provider, _arrow(rows))

    def _registered(self, listing: str) -> bool:
        with self._port.writing() as lake:  # it sees what the open block has not committed yet
            found = lake.execute(
                "SELECT 1 FROM lake.world.listing WHERE listing_id = ? LIMIT 1", (listing,)
            )
            return storage.first(found) is not None


def _defined(family: str, name: str, text: str, spec: dict[str, Any], *, version: int = 1) -> str:
    identity: str | None = history.define(family, name, text, spec, version=version)
    if identity is None:
        raise _unavailable("market log")
    return identity


def _unavailable(part: str) -> DataError:
    return DataError(f"The Host's {part} is not open.", code="data_layer.history_unavailable")
