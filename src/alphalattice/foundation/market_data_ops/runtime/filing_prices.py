"""A named list's prices: read where the workspace holds them, downloaded where it does not."""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time
from decimal import Decimal
from itertools import groupby
from pathlib import Path
from typing import Any

from alphalattice.capabilities.data.calendar import materialize_calendar_schedule
from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.data.universe import provider_symbol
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
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.filing_lists import FilingLists
from alphalattice.foundation.market_data_ops.storage.filing_price_store import FilingPriceStore
from alphalattice.foundation.market_data_ops.storage.world import universe_lineage
from alphalattice.kernel.execution import ExecutionStopped, stop_reason

_CANDIDATE = "filing-price-candidate"
_UNUSABLE = {
    "data.adjusted_close_unavailable",
    "data.invalid_action_payload",
    SplitAdjustedPriceIntegrityError.code,
}
_UNSERVED = {"data.empty_payload", "data.provider_fetch_failed"}


@dataclass(frozen=True)
class _Plan:
    """What a list needs through the workspace's newest session, and what is already known."""

    store: FilingPriceStore
    through: date
    units: Mapping[str, tuple[FilingPriceNeed, ...]]
    history: Mapping[str, tuple[FilingPriceNeed, ...]]
    held: Mapping[str, tuple[str, tuple[FilingPriceCoverage, ...]]]
    receipts: Mapping[str, dict[str, Any]]

    def owed(self) -> list[str]:
        """The securities to download: neither held nor settled for all their days."""
        return [
            unit
            for unit in self.units
            if unit not in self.held and not _settled(self.receipts.get(unit), self.history[unit])
        ]


class FilingPrices:
    """The prices of one workspace's named lists, over the days each security was a member."""

    def __init__(
        self,
        database: Path,
        manifest: UniverseManifest,
        provider: HistoricalHydrationProvider,
    ) -> None:
        """Bind the lists to the workspace's active members and its own market provider."""
        profile = manifest.profile
        if profile.provider != provider.name or profile.currency != "USD":
            raise ValueError("Named filing prices need the workspace's USD market provider.")
        if profile.daily_price_basis != "split_adjusted":
            raise ValueError("Named filing prices need a split-adjusted market profile.")
        self._database = database
        self._manifest = manifest
        self._provider = provider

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
            needs, receipt = plan.history[unit], plan.receipts.get(unit)
            coverage, bars, actions = self._download(needs, max(plan.through, provider_through))
            if receipt is not None and _days(kept := _kept(receipt, coverage)) > _days(coverage):
                coverage, bars, actions = kept, {}, ()
            member = {session for row in coverage for session in row.covered}
            plan.store.settle(
                unit,
                needs,
                [_recorded(row) for row in coverage],
                [bars[session] for session in sorted(member & bars.keys())],
                [action for action in actions if action.effective_date in member],
                proved=bool(member),
                observed_at=observed_at,
                version=1 if receipt is None else receipt["version"] + 1,
            )
        return self.coverage(list_name, start, through)

    def coverage(self, list_name: str, start: date, through: date) -> dict[str, Any]:
        """The list's member days with a price by year, and each day without one by its reason."""
        plan = self._plan(list_name, start, through)
        years: dict[str, dict[str, int]] = defaultdict(lambda: {"covered": 0, "total": 0})
        missing, listings = [], {}
        for unit, needs in plan.units.items():
            receipt = plan.receipts.get(unit)
            listing = None
            if unit in plan.held:
                listing, rows = plan.held[unit]
            elif receipt is not None and _settled(receipt, needs):
                rows = tuple(_reread(need, receipt) for need in needs)
                listing = receipt["listing_id"]
            else:
                rows = _unread(needs, FilingPriceStatus.NOT_ACQUIRED)
            proof = _proof(rows)
            if listing is not None and proof is not None:
                listings[unit] = {"listing_id": listing, "proof": proof}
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
        }

    def _plan(self, list_name: str, start: date, through: date) -> _Plan:
        workspace = world_reads.workspace_id(self._database)
        if workspace is None or not world_reads.writes_to_world(self._database):
            raise DataError(
                "Open the named list's workspace Host before reading its prices.",
                code="data_layer.history_unavailable",
            )
        filings = FilingLists(self._database).revisions(list_name)
        repository = MarketDataRepository(self._database.parent)
        held = repository.manifest_raw_range(self._manifest)
        universe = universe_lineage(workspace, f"filings/{list_name}")
        if held is None or universe is None:
            raise DataError(
                "The workspace holds no prices yet; prepare it before a named list.",
                code="market_data_ops.filing_membership_unavailable",
            )
        # A list never knows a session the workspace does not.
        through = min(through, held[1])
        sessions = _sessions(min(start, *(filing.report_day for _, filing in filings)), through)
        needs = _by_unit(filing_price_needs(filings, sessions, start, through))
        if not needs:
            raise DataError(
                f"{list_name} has no public fund filing through {through}.",
                code="market_data_ops.filing_membership_unavailable",
            )
        first = min(session for session, _ in filings)
        history = _by_unit(filing_price_needs(filings, sessions, first, through))
        store = FilingPriceStore(workspace, universe, self._manifest.profile)
        return _Plan(
            store, through, needs, history, self._held(repository, needs, through), store.receipts()
        )

    def _held(
        self,
        repository: MarketDataRepository,
        units: Mapping[str, Sequence[FilingPriceNeed]],
        through: date,
    ) -> dict[str, tuple[str, tuple[FilingPriceCoverage, ...]]]:
        """The securities the workspace holds, each proved by a filed close, with their coverage."""
        named = {item.provider_symbol: item.listing_id for item in self._manifest.listings}
        candidates = {
            unit: [named[ticker] for ticker in _tickers(needs) if ticker in named]
            for unit, needs in units.items()
        }
        listings = sorted({listing for found in candidates.values() for listing in found})
        if not listings:
            return {}
        first = min(_first_session(needs) for needs in units.values())
        market = repository.raw_market(listings, first=first, through=through)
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
                rows = filing_price_coverage(
                    units[unit],
                    closes[listing],
                    market.actions[listing],
                    absent=FilingPriceStatus.NOT_HELD,
                )
                if any(row.check.status == FilingPriceStatus.VERIFIED for row in rows):
                    held[unit] = listing, rows
                    break
        return held

    def _download(
        self, needs: Sequence[FilingPriceNeed], provider_through: date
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
            series = self._series(ticker, _first_session(needs), provider_through)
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
        """One ticker's bars and actions; None where they do not stand on one basis."""
        profile = self._manifest.profile
        candidate = ManifestListing(_CANDIDATE, ticker, profile.market, ticker)
        scope = UniverseManifest(_CANDIDATE, profile, (candidate,), "")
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
        return {bar.session_date: bar for bar in batch.bars}, batch.actions


def _sessions(first: date, last: date) -> list[date]:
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
