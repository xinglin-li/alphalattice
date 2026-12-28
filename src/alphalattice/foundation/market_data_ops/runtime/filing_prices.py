"""A named list's prices: read where the workspace holds them, downloaded where it does not."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from functools import partial
from itertools import groupby
from math import isclose
from pathlib import Path
from typing import Any

from alphalattice.capabilities.data.calendar import materialize_calendar_schedule
from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.data.universe import provider_symbol
from alphalattice.foundation.market_data_ops.publication.projection import (
    FeatureAdmissionBlocked,
    project_research_columns,
)
from alphalattice.foundation.market_data_ops.runtime.hydration import acquire_hydration
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    RawDailyBar,
)
from alphalattice.foundation.market_data_ops.sources.filing_price_binding import (
    FilingPriceCheck,
    FilingPriceCoverage,
    FilingPriceNeed,
    FilingPriceStatus,
    filing_price_coverage,
    filing_price_needs,
)
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ManifestListing,
    UniverseManifest,
)
from alphalattice.foundation.market_data_ops.sources.price_integrity import (
    SplitAdjustedPriceIntegrityError,
)
from alphalattice.foundation.market_data_ops.sources.providers import (
    DEFERRED_PROVIDER_CODES,
    HistoricalHydrationProvider,
    ProviderFetchError,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import (
    CorruptedPayload,
    sanitize_payload,
)
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository, RawMarket
from alphalattice.foundation.market_data_ops.storage.filing_lists import FilingLists
from alphalattice.foundation.market_data_ops.storage.filing_price_store import FilingPriceStore
from alphalattice.foundation.market_data_ops.storage.world import universe_lineage
from alphalattice.kernel import storage
from alphalattice.kernel.execution import ExecutionStopped, stop_reason

_CANDIDATE = "filing-price-candidate"
_UNUSABLE = {
    "data.adjusted_close_unavailable",
    "data.invalid_action_payload",
    SplitAdjustedPriceIntegrityError.code,
}
_UNSERVED = {"data.empty_payload", "data.provider_fetch_failed"}
_RANKED_BY = 277
"""The sessions kept before a security's first day on the list, to rank it by on that day and
never held or counted: one more than the most a factor reads."""
_RANKING = timedelta(days=_RANKED_BY * 3 // 2 + 10)
"""Days that surely hold the sessions a security is ranked by."""
_REFERENCE = "reference/{}"
_SOLD_BY = 10
"""The sessions after a security's last day on the list by which every book has sold it."""
_SAME_CLOSE = 1e-3
"""How near two reads of one close are; the smallest split moves it a hundred times as far."""


@dataclass(frozen=True)
class _Held:
    """A security the workspace holds: its listing, and the first session it has a price of."""

    listing: str
    first: date
    closes: Mapping[date, float]
    rows: tuple[FilingPriceCoverage, ...]
    split: date | None
    """Its newest split: what was read before it stands on another basis."""


@dataclass(frozen=True)
class _Plan:
    """What a list needs through the workspace's newest session, and what is already known."""

    store: FilingPriceStore
    through: date
    units: Mapping[str, tuple[FilingPriceNeed, ...]]
    history: Mapping[str, tuple[FilingPriceNeed, ...]]
    """What each needs of the list's own store: all its days, or those before the workspace's."""
    beside: Mapping[str, tuple[date, ...]]
    """The sessions around a security's days on the list: those it ranks by on its first, those
    between two stays, and the few after it leaves, on which it is sold. None is counted."""
    held: Mapping[str, _Held]
    receipts: Mapping[str, dict[str, Any]]

    def settled(self, unit: str, needs: Sequence[FilingPriceNeed]) -> dict[str, Any] | None:
        """The receipt that speaks of all these days on the basis the workspace's prices are on."""
        receipt, held = self.receipts.get(unit), self.held.get(unit)
        if receipt is None or not _settled(receipt, needs):
            return None
        if held is not None and held.split is not None:
            return receipt if str(held.split) <= receipt["read_through"] else None
        return receipt

    def owed(self) -> list[str]:
        """The securities to download: not settled for all the days the workspace lacks."""
        return [
            unit
            for unit in self.units
            if (self.beside[unit] or any(need.sessions for need in self.history[unit]))
            and self.settled(unit, self.history[unit]) is None
        ]


@dataclass(frozen=True)
class DatedName:
    """One security of a named list, and where its prices stand."""

    listing_id: str
    """What it is called by over the whole list: the workspace's own listing where it holds it."""
    ticker: str
    issuer: str
    older: str | None
    """The list's own listing with its prices from before the workspace's, where some were read."""
    held_from: date | None
    """The first session of the workspace's own prices of it; None where it holds none."""


@dataclass(frozen=True)
class DatedList:
    """A named list on each session, by the filing in force, with each name's price or none."""

    members: Mapping[date, tuple[str, ...]]
    names: Mapping[str, DatedName]
    unpriced: Mapping[str, frozenset[date]]
    """A name's member sessions without a price, by its listing."""
    unasked: int
    """How many of its securities, the market reference among them, were never asked for yet."""
    owed: int
    """How many are not settled: those, and each read before a split that is known by now."""
    reference: str | None
    """The list's own listing the market reference's older bars stand under."""
    waits: Mapping[str, bool] = field(default_factory=dict)
    """Each name `owed`, by its listing, and whether it was never asked for."""


def manifest_at(
    store: MarketDataRepository, active: UniverseManifest, known_us: int
) -> UniverseManifest:
    """The workspace's list as it was at a moment: the `active` one, or the one it stood on then,
    where another has taken its place since."""
    with store.database.read_transaction(bind_relations=False) as connection:
        replaced = storage.first(
            connection.execute(
                "SELECT prior_manifest_revision FROM manifest_transition"
                " WHERE market_profile_id = ? AND lifecycle = 'ACTIVATED'"
                " AND prior_manifest_revision IS NOT NULL AND activated_at > make_timestamp(?)"
                " ORDER BY activated_at LIMIT 1",
                [active.profile.market_profile_id, known_us],
            )
        )
    return active if replaced is None else store.load_universe_manifest_revision(replaced[0])


class FilingPrices:
    """The prices of one workspace's named lists, over the days each security was a member."""

    def __init__(
        self,
        database: Path,
        manifest: UniverseManifest,
        provider: HistoricalHydrationProvider | None = None,
        *,
        known_us: int = world_reads.LATEST,
        still: Callable[[], None] = lambda: None,
    ) -> None:
        """Bind the lists to the workspace's active members and its own market provider, which a
        reader of what is held needs none of. Such a reader reads the filings, the receipts and
        both sides' prices and actions as known at the moment `known_us`. A writer keeps no
        security once `still` raises (`FilingPriceStore.settle`)."""
        profile = manifest.profile
        if (
            provider is not None and profile.provider != provider.name
        ) or profile.currency != "USD":
            raise ValueError("Named filing prices need the workspace's USD market provider.")
        if profile.daily_price_basis != "split_adjusted":
            raise ValueError("Named filing prices need a split-adjusted market profile.")
        self._database = database
        self._manifest = manifest
        self._provider = provider
        self._known_us, self._still = known_us, still
        self._market = MarketDataRepository(database.parent, cutoff_us=known_us)
        # Its prices and corporate actions are read at the moment too, as its members are.
        self._market.market_reads = partial(self._market.market_reads, cutoff_us=known_us)

    def raw_market(self, listings: Sequence[str], *, first: date, through: date) -> RawMarket:
        """The prices and actions of the workspace's listings and of the list's own."""
        return self._market.raw_market(listings, first=first, through=through)

    def acquire(
        self,
        list_name: str,
        start: date,
        through: date,
        *,
        provider_through: date,
        observed_at: datetime,
    ) -> dict[str, Any]:
        """Download what the list needs and the workspace does not hold, newest members first.

        Each security is settled by itself, so a stopped download goes on where it stood, and
        for all its days on the list, so one series and one basis answers whatever days are asked.
        `provider_through` is the last session the provider serves: a later split is read there.
        """
        plan = self._plan(list_name, start, through)
        for unit in plan.owed():
            if reason := stop_reason():
                raise ExecutionStopped(reason)
            needs, receipt, held = plan.history[unit], plan.receipts.get(unit), plan.held.get(unit)
            read_through = max(plan.through, provider_through)
            beside = plan.beside[unit]
            first = min((*beside[:1], _first_session(needs)))
            coverage, bars, actions = self._download(needs, first, read_through)
            if held is not None and not _one_basis(bars, held):
                continue  # its daily settles the split first: it is asked for again then
            if (
                receipt is not None
                and plan.settled(unit, ()) is not None
                and _days(kept := _kept(receipt, coverage)) > _days(coverage)
            ):
                coverage, bars, actions = kept, {}, ()
            member = {session for row in coverage for session in row.covered}
            if member or not any(need.sessions for need in needs):
                proved = coverage[-1].check.status == FilingPriceStatus.VERIFIED
                since = beside[0] if proved and beside else min(member, default=date.max)
                member |= {session for session in beside if session >= since and session in bars}
            plan.store.settle(
                unit,
                needs,
                [_recorded(row) for row in coverage],
                [bars[session] for session in sorted(member & bars.keys())],
                [action for action in actions if action.effective_date in member],
                proved=bool(member),
                observed_at=observed_at,
                version=1 if receipt is None else receipt["version"] + 1,
                read_through=read_through,
                still=self._still,
            )
        return self.coverage(list_name, start, through)

    def acquire_reference(
        self, symbol: str, list_name: str, start: date, before: date, *, observed_at: datetime
    ) -> str | None:
        """The listing of the older reference bars, or None until the source has a bar."""
        workspace = self._opened()
        universe = universe_lineage(workspace, f"filings/{list_name}")
        assert universe is not None  # its filings were admitted first
        store = FilingPriceStore(workspace, universe, self._manifest.profile)
        unit = _REFERENCE.format(symbol)
        receipt = store.receipts().get(unit)
        if receipt is not None and receipt["listing_id"] is not None:
            return str(receipt["listing_id"])
        bars, actions = self._series(symbol, start, before) or ({}, ())
        older = [bars[session] for session in sorted(bars) if session < before]
        if not older:
            return None
        store.settle(
            unit,
            (),
            [],
            older,
            [action for action in actions if action.effective_date < before],
            proved=True,
            observed_at=observed_at,
            version=1 if receipt is None else receipt["version"] + 1,
            read_through=before,
            still=self._still,
        )
        return store.listing(unit)

    def coverage(self, list_name: str, start: date, through: date) -> dict[str, Any]:
        """The list's member days with a price by year, each day without one by its reason, and
        how many securities are `owed`: never asked for yet, or read before a split."""
        return self._told(list_name, self._plan(list_name, start, through))

    def dated(self, list_name: str, start: date, through: date, *, reference: str) -> DatedList:
        """The list on each session, each name by the listing the workspace holds it under, and
        the market `reference` its factors read, by its symbol."""
        plan = self._plan(list_name, start, through)
        told = self._told(list_name, plan)
        members: dict[date, list[str]] = defaultdict(list)
        names, listings = {}, {}
        for unit, needs in plan.units.items():
            found = told["listings"].get(unit, {})
            held = plan.held.get(unit)
            listing = found.get("listing_id") or plan.store.listing(unit)
            listings[unit] = listing
            names[listing] = DatedName(
                listing,
                _tickers(needs)[0],
                needs[0].issuer,
                found.get("older_listing_id") if held else found.get("listing_id"),
                None if held is None else held.first,
            )
            for need in needs:
                for session in need.sessions:
                    members[session].append(listing)
        unpriced: dict[str, set[date]] = defaultdict(set)
        for row in told["missing"]:
            unit = row["isin"] or f"{row['accession']}/{row['source_key']}"
            for need in plan.units[unit]:
                if (need.position.accession, need.source_key) == (
                    row["accession"],
                    row["source_key"],
                ):
                    unpriced[listings[unit]] |= _reread(need, {"coverage": [row]}).missing.keys()
        receipt = plan.receipts.get(_REFERENCE.format(reference))
        reference_listing = None if receipt is None else receipt["listing_id"]
        unread = reference_listing is None
        return DatedList(
            {session: tuple(sorted(named)) for session, named in sorted(members.items())},
            names,
            {listing: frozenset(days) for listing, days in unpriced.items()},
            sum(unit not in plan.receipts for unit in plan.owed()) + unread,
            len(plan.owed()) + unread,
            reference_listing,
            {listings[unit]: unit not in plan.receipts for unit in plan.owed()},
        )

    def _told(self, list_name: str, plan: _Plan) -> dict[str, Any]:
        years: dict[str, dict[str, int]] = defaultdict(lambda: {"covered": 0, "total": 0})
        missing, listings = [], {}
        for unit, needs in plan.units.items():
            receipt = plan.receipts.get(unit)
            held = plan.held.get(unit)
            own = needs if held is None else _before(needs, held.first)
            older = receipt if plan.settled(unit, own) is not None else None
            if older is not None:
                rows = tuple(_reread(need, older) for need in own)
            else:
                late = receipt is not None and held is not None and _settled(receipt, own)
                reason = FilingPriceStatus.ANOTHER_BASIS if late else FilingPriceStatus.NOT_ACQUIRED
                rows = _unread(own, reason)
            before = None if older is None else older["listing_id"]
            listing = before
            if held is not None:
                rows, listing = _joined(needs, rows, held), held.listing
            proof = _proof(rows)
            if listing is not None and proof is not None:
                listings[unit] = {
                    "listing_id": listing,
                    "older_listing_id": None if held is None else before,
                    "held_from": None if held is None else held.first.isoformat(),
                    "ticker": _tickers(needs)[0],
                    "proof": proof,
                }
            for row in rows:
                for session in row.need.sessions:
                    year = years[str(session.year)]
                    year["total"] += 1
                    year["covered"] += session not in row.missing
                if row.missing:
                    missing.append(
                        {
                            "issuer": row.need.issuer,
                            "tickers": list(row.need.tickers),
                            "isin": row.need.position.isin,
                        }
                        | _recorded(row)
                    )
        return {
            "list": list_name,
            "through": str(plan.through),
            "by_year": dict(sorted(years.items())),
            "missing": missing,
            "listings": listings,
            "owed": len(plan.owed()),
        }

    def _opened(self) -> str:
        workspace: str | None = world_reads.workspace_id(self._database)
        if workspace is None or not world_reads.writes_to_world(self._database):
            raise DataError(
                "Open the named list's workspace Host before reading its prices.",
                code="data_layer.history_unavailable",
            )
        return workspace

    def _plan(self, list_name: str, start: date, through: date) -> _Plan:
        workspace = self._opened()
        filings = FilingLists(self._database).revisions(list_name, known_us=self._known_us)
        held = self._market.manifest_raw_range(self._manifest)
        universe = universe_lineage(workspace, f"filings/{list_name}")
        if held is None or universe is None:
            raise DataError(
                "The workspace holds no prices yet; prepare it before a named list.",
                code="market_data_ops.filing_membership_unavailable",
            )
        # A list never knows a session the workspace does not.
        through = min(through, held[1])
        sessions = exchange_sessions(
            min(start, *(filing.report_day for _, filing in filings)), through
        )
        needs = _by_unit(filing_price_needs(filings, sessions, start, through))
        if not needs:
            raise DataError(
                f"{list_name} has no public fund filing through {through}.",
                code="market_data_ops.filing_membership_unavailable",
            )
        first = min(session for session, _ in filings)
        history = _by_unit(filing_price_needs(filings, sessions, first, through))
        earlier = exchange_sessions(first - _RANKING, through)
        beside = {unit: _around(earlier, rows) for unit, rows in history.items()}
        holds = self._held(needs, earlier[0], through)
        for unit, held in holds.items():
            history[unit] = _before(history[unit], held.first)
            beside[unit] = tuple(session for session in beside[unit] if session < held.first)
        store = FilingPriceStore(workspace, universe, self._manifest.profile)
        receipts = store.receipts(known_us=self._known_us)
        return _Plan(store, through, needs, history, beside, holds, receipts)

    def _held(
        self,
        units: Mapping[str, Sequence[FilingPriceNeed]],
        first: date,
        through: date,
    ) -> dict[str, _Held]:
        """The securities the workspace holds, each proved by a filed close, with their coverage."""
        named = {item.provider_symbol: item.listing_id for item in self._manifest.listings}
        candidates = {
            unit: [named[ticker] for ticker in _tickers(needs) if ticker in named]
            for unit, needs in units.items()
        }
        listings = sorted({listing for found in candidates.values() for listing in found})
        if not listings:
            return {}
        market = self.raw_market(listings, first=first, through=through)
        closes = {
            listing: dict(
                zip(
                    bars["session_date"].to_numpy().astype("datetime64[D]").tolist(),
                    bars["close"].to_numpy().tolist(),
                    strict=True,
                )
            )
            for listing, bars in market.bars.items()
        }
        held = {}
        for unit, found in candidates.items():
            for listing in found:
                if not closes[listing]:
                    continue
                rows = filing_price_coverage(
                    units[unit],
                    closes[listing],
                    market.actions[listing],
                    absent=FilingPriceStatus.NOT_HELD,
                )
                if any(row.check.status == FilingPriceStatus.VERIFIED for row in rows):
                    splits = (
                        action.effective_date
                        for action in market.actions[listing]
                        if action.action_kind == "SPLIT"
                    )
                    held[unit] = _Held(
                        listing,
                        min(closes[listing]),
                        closes[listing],
                        rows,
                        max(splits, default=None),
                    )
                    break
        return held

    def _download(
        self, needs: Sequence[FilingPriceNeed], first: date, provider_through: date
    ) -> tuple[
        tuple[FilingPriceCoverage, ...],
        Mapping[date, RawDailyBar],
        Sequence[CorporateActionEvent],
    ]:
        """The series that prices the most of the security's days, of those its tickers serve."""
        nothing = _unread(needs, FilingPriceStatus.NO_VERIFIED_LISTING)
        best: tuple[
            tuple[FilingPriceCoverage, ...],
            Mapping[date, RawDailyBar],
            Sequence[CorporateActionEvent],
        ] = (nothing, {}, ())
        if not any(need.position.close() for need in needs):
            return best
        for ticker in _tickers(needs):
            series = self._series(ticker, first, provider_through)
            if series is None:
                coverage = _unread(needs, FilingPriceStatus.NO_ACTION_DATA)
                found: tuple[Mapping[date, RawDailyBar], Sequence[CorporateActionEvent]] = {}, ()
            else:
                found = series
                closes = {session: bar.close for session, bar in found[0].items()}
                coverage = filing_price_coverage(needs, closes, found[1])
            if best[0] is nothing or _days(coverage) > _days(best[0]):
                best = coverage, *found
            if not any(row.missing for row in coverage):
                break
        return best

    def _series(
        self, ticker: str, first: date, through: date
    ) -> tuple[Mapping[date, RawDailyBar], Sequence[CorporateActionEvent]] | None:
        """One ticker's bars and actions; None where they do not stand on one basis, or where no
        return can be read of them, as of a split and a dividend on one day."""
        profile = self._manifest.profile
        candidate = ManifestListing(_CANDIDATE, ticker, profile.market, ticker)
        scope = UniverseManifest(_CANDIDATE, profile, (candidate,), "")
        assert self._provider is not None
        try:
            evidence = acquire_hydration(
                self._provider,
                listing_id=_CANDIDATE,
                provider_symbol=ticker,
                start=first,
                end=through,
            )
            batch = sanitize_payload(
                scope, self._provider.name, {ticker: evidence.daily_rows}, (ticker,)
            )
        except CorruptedPayload:
            return None
        except ProviderFetchError as error:
            if error.retryable or error.code in DEFERRED_PROVIDER_CODES:
                raise
            if error.code in _UNSERVED:
                return {}, ()
            if error.code in _UNUSABLE:
                return None
            raise
        if set(evidence.actions) != set(batch.actions):
            return None
        try:
            project_research_columns(
                batch.bars, batch.actions, daily_price_basis=profile.daily_price_basis
            )
        except FeatureAdmissionBlocked:
            return None
        return {bar.session_date: bar for bar in batch.bars}, batch.actions


def exchange_sessions(first: date, last: date) -> list[date]:
    """The exchange's sessions, from the one a first day in a holiday belongs to."""
    schedule = materialize_calendar_schedule(
        ("XNYS",),
        start=date(first.year - 1, 1, 1),
        end=last,
        as_of_timestamp=datetime.combine(last, time.max, UTC),
    )
    dates = schedule.column("session_date").to_numpy()
    days: list[date] = dates.astype("datetime64[D]").tolist()
    return days[bisect_right(days, first) - 1 :]


def _around(sessions: Sequence[date], needs: Sequence[FilingPriceNeed]) -> tuple[date, ...]:
    """The sessions around a security's days on the list, from those it ranks by on its first to
    those it is sold on after its last."""
    member = {session for need in needs for session in need.sessions}
    if not member:
        return ()
    first, last = bisect_left(sessions, min(member)), bisect_left(sessions, max(member))
    span = sessions[max(0, first - _RANKED_BY) : last + _SOLD_BY + 1]
    return tuple(session for session in span if session not in member)


def _before(needs: Iterable[FilingPriceNeed], first: date) -> tuple[FilingPriceNeed, ...]:
    """The same filings, each with its sessions before the workspace's own first."""
    return tuple(
        replace(need, sessions=need.sessions[: bisect_left(need.sessions, first)]) for need in needs
    )


def _one_basis(bars: Mapping[date, RawDailyBar], held: _Held) -> bool:
    """Whether a series goes on as the workspace's own does, by the session they first share."""
    shared = min((session for session in bars if session in held.closes), default=None)
    if shared is None:
        return True  # nothing of it was served, or it ended before the workspace's began
    return isclose(bars[shared].close, held.closes[shared], rel_tol=_SAME_CLOSE)


def _joined(
    needs: Sequence[FilingPriceNeed], older: Sequence[FilingPriceCoverage], held: _Held
) -> tuple[FilingPriceCoverage, ...]:
    """A held security's coverage: the list's own store before the workspace's first session of
    it, and the workspace after. A filing from before that session is proved by the older part,
    which goes on as the workspace's own prices do."""
    rows = []
    for need, before, own in zip(needs, older, held.rows, strict=True):
        after = {day: why for day, why in own.missing.items() if day >= held.first}
        check = own.check
        if check.session < held.first:
            check = before.check
            if check.status == FilingPriceStatus.VERIFIED:
                after = {
                    day: FilingPriceStatus.NOT_HELD
                    for day in need.sessions
                    if day >= held.first and day not in held.closes
                }
        rows.append(FilingPriceCoverage(need, check, {**before.missing, **after}))
    return tuple(rows)


def _by_unit(needs: Iterable[FilingPriceNeed]) -> dict[str, tuple[FilingPriceNeed, ...]]:
    """Each security's filings, in the order given."""
    units: dict[str, list[FilingPriceNeed]] = defaultdict(list)
    for need in needs:
        units[need.unit].append(need)
    return {unit: tuple(rows) for unit, rows in units.items()}


def _tickers(needs: Sequence[FilingPriceNeed]) -> list[str]:
    return list(dict.fromkeys(provider_symbol(name) for need in needs for name in need.tickers))


def _first_session(needs: Iterable[FilingPriceNeed]) -> date:
    return min(min((need.position.report_session, *need.sessions)) for need in needs)


def _days(coverage: Iterable[FilingPriceCoverage]) -> int:
    return sum(len(row.covered) for row in coverage)


def _unread(
    needs: Iterable[FilingPriceNeed], reason: FilingPriceStatus
) -> tuple[FilingPriceCoverage, ...]:
    return tuple(
        FilingPriceCoverage(
            need,
            FilingPriceCheck(need.position.report_session, need.position.close(), None, reason),
            dict.fromkeys(need.sessions, reason),
        )
        for need in needs
    )


def _settled(receipt: Mapping[str, Any] | None, needs: Iterable[FilingPriceNeed]) -> bool:
    """Whether a receipt speaks of every session these filings need."""
    if receipt is None:
        return False
    rows = {(row["accession"], row["source_key"]): row["sessions"] for row in receipt["coverage"]}
    for need in needs:
        known = rows.get((need.position.accession, need.source_key))
        if known is None:
            return False
        if need.sessions and not (
            known and known[0] <= str(need.sessions[0]) and known[1] >= str(need.sessions[-1])
        ):
            return False
    return True


def _kept(
    receipt: Mapping[str, Any], coverage: Iterable[FilingPriceCoverage]
) -> tuple[FilingPriceCoverage, ...]:
    """What a receipt already proved, with each day it does not speak of as `coverage` has it.

    `coverage` is newest first. A filing whose own price now differs still cuts the stay before it.
    """
    spoken = {(row["accession"], row["source_key"]): row["sessions"] for row in receipt["coverage"]}
    rows: list[FilingPriceCoverage] = []
    for fresh in coverage:
        need = fresh.need
        if (known := spoken.get((need.position.accession, need.source_key))) is None:
            rows.append(fresh)
            continue
        row = _reread(need, receipt)
        missing = dict(row.missing)
        for session in need.sessions:
            if not (known and known[0] <= str(session) <= known[1]):
                missing[session] = fresh.missing.get(session, FilingPriceStatus.NOT_SERVED)
            elif (
                rows
                and rows[-1].check.status == FilingPriceStatus.PRICE_DIFFERS
                and session >= rows[-1].check.session
            ):
                missing[session] = FilingPriceStatus.PRICE_DIFFERS
        rows.append(replace(row, missing=missing))
    return tuple(rows)


def _proof(rows: Iterable[FilingPriceCoverage]) -> dict[str, Any] | None:
    """The newest filed close that says which security a listing is, beside the listing's own;
    None where none of these filings does."""
    proved = [row for row in rows if row.check.status == FilingPriceStatus.VERIFIED]
    if not proved:
        return None
    check: dict[str, Any] = _recorded(max(proved, key=lambda row: row.check.session))["check"]
    return check


def _recorded(row: FilingPriceCoverage) -> dict[str, Any]:
    """A filed position's coverage as kept: its sessions' ends, and the runs without a price."""
    need, check = row.need, row.check
    runs = []
    for reason, days in groupby(need.sessions, key=row.missing.get):
        if reason is not None:
            run = list(days)
            runs.append([str(run[0]), str(run[-1]), reason.value])
    return {
        "accession": need.position.accession,
        "source_key": need.source_key,
        "sessions": [str(need.sessions[0]), str(need.sessions[-1])] if need.sessions else [],
        "check": {
            "session": str(check.session),
            "status": check.status.value,
            "filed_close_usd": _text(check.filed_close_usd),
            "served_close_usd": _text(check.served_close_usd),
        },
        "missing": runs,
    }


def _reread(need: FilingPriceNeed, receipt: Mapping[str, Any]) -> FilingPriceCoverage:
    """A settled position's coverage over the sessions now asked for."""
    key = need.position.accession, need.source_key
    row = next(r for r in receipt["coverage"] if (r["accession"], r["source_key"]) == key)
    check = FilingPriceCheck(
        need.position.report_session,
        need.position.close(),
        None if (served := row["check"]["served_close_usd"]) is None else Decimal(served),
        FilingPriceStatus(row["check"]["status"]),
    )
    missing = {
        session: FilingPriceStatus(reason)
        for first, last, reason in row["missing"]
        for session in need.sessions
        if first <= str(session) <= last
    }
    return FilingPriceCoverage(need, check, missing)


def _text(value: object | None) -> str | None:
    return None if value is None else str(value)
