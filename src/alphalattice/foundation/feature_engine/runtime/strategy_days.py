"""A strategy's days: what may be known of a list's names at each day's close.

The live day and every past one go through one projection, and each day is read as it was known
at one moment: its members, prices, corporate actions and sectors are the versions the machine's
history held then, and a factor row written since is given back or refused (`past_rows`). A day
the workspace lived through is read at the moment its book was made, or without a book at the
next open when its factor values were built by then. Any other day, one the workspace was off for
included, is made from the history as fetched, read at the request's own moment, and its revisions
say so.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from datetime import UTC, date, datetime, timedelta
from functools import partial
from itertools import batched, groupby
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, NamedTuple, Self

import numpy as np

from alphalattice.capabilities.data.calendar import load_calendar_schedule
from alphalattice.capabilities.data.errors import DataError, DataQualityError
from alphalattice.capabilities.data.market_days import session_clocks
from alphalattice.capabilities.validation.screening_statistics import sector_ranks
from alphalattice.control.task_control.file_list import OWN_LIST, FileList
from alphalattice.control.task_control.strategy_day import DayTable, FloatArray, measured_sectors
from alphalattice.foundation.data_layer.list_updates import published_hours
from alphalattice.foundation.feature_engine.producers.reference_data import MarketReference
from alphalattice.foundation.feature_engine.runtime.file_lists import (
    NOT_HELD,
    NamedList,
    market_then,
    members_of,
)
from alphalattice.foundation.feature_engine.runtime.own_prices import (
    BEFORE,
    OwnPrices,
    without_builds,
)
from alphalattice.foundation.feature_engine.runtime.past_rows import (
    Builds,
    ReadAt,
    Written,
    builds,
    built_by,
    holds_rows,
    past_rows,
    rows_held,
    written_since,
)
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.foundation.market_data_ops.storage import company_sectors, world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.market_moments import MarketAt, markets_at
from alphalattice.kernel.identity import identity_blake3, tagged_blake3
from alphalattice.markets import Market

if TYPE_CHECKING:
    import pandas as pd
    from numpy.typing import NDArray

    from alphalattice.capabilities.quant.sector_history import SectorHistory
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
    from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
    from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest
    from alphalattice.foundation.market_data_ops.sources.membership import MembershipSchedule

RETURNS: Final = 252
"""How many scheduled sessions' returns a day holds, its own the last."""
LIST: Final = OWN_LIST
"""The workspace's own list, whose names a day holds."""
_BATCH: Final = 64
"""Sessions of factor rows read at once."""
_NEXT_OPEN: Final = timedelta(days=14)
"""How long after a session another surely opens."""
_EPOCH: Final = datetime.fromtimestamp(0, UTC)


@dataclass(frozen=True, slots=True)
class DayRevisions:
    """Which version of each input a day was read from."""

    known_us: int
    """The moment, in microseconds: its members, prices, corporate actions and sectors are the
    versions known then."""
    lived: bool
    """Whether the workspace made a book that day or held the day's factor values by the next
    open; if not, the day is made from the history as fetched."""
    members: str
    definitions: str
    """The factor definitions' catalog."""
    code: str
    """The factors' code."""


@dataclass(frozen=True, slots=True, eq=False)
class StrategyDay:
    """One day's table with the versions it was read from."""

    table: DayTable
    listings: tuple[str, ...]
    """The market's own listing behind each of the table's names, in their order."""
    revisions: DayRevisions


class ListOver(NamedTuple):
    """Which list, and who was on it on each session of a span, as one identity: what is read of
    a list carries it, so that two readings can be told to be of one list."""

    universe: str
    members: str

    @classmethod
    def of(
        cls, universe: str, members: Mapping[date, Collection[str]], sessions: Sequence[date]
    ) -> Self:
        """The list `universe`, whose `members` are named for each of `sessions`."""
        known: dict[frozenset[str], str] = {}  # a list changes on few of its days
        lines = []
        for session in sessions:
            named = frozenset(members[session])
            if named not in known:
                known[named] = _digest(sorted(named))
            lines.append(f"{session} {known[named]}")
        return cls(universe, _digest(lines))


def _digest(lines: Sequence[str]) -> str:
    return tagged_blake3(identity_blake3("\n".join(lines).encode()))


def lived_days(record: Mapping[str, Any] | None) -> dict[date, int]:
    """The moment each day's first book was made, from the workspace's forward record
    (`history.read_forward_record`), which says of a day when its book came too late to count. Of a
    day published before the record began only its own files say when, so it is not one of them.
    `strategy_days` finds the moment of a day lived through without one."""
    lived: dict[date, int] = {}
    for chain in (record or {}).get("records", ()):
        for day in chain["days"]:
            unproven = {"BOOK_RECORDED_AFTER_ENTRY_OPEN", "PUBLISHED_BEFORE_THE_RECORD_BEGAN"}
            if day.get("reason") not in unproven and day["status"] != "CORRECTION":
                session = date.fromisoformat(day["formation_session"])
                booked = datetime.fromisoformat(day["booked_at"]) - _EPOCH
                known = booked // timedelta(microseconds=1)
                lived[session] = min(known, lived.get(session, known))
    return lived


def strategy_days(
    workspace: Path,
    catalog: FeatureCatalog,
    days: Sequence[date],
    *,
    now_us: int,
    lived: Mapping[date, int],
    on: NamedList | None = None,
) -> Iterator[StrategyDay]:
    """Each of `days`, in their order, with `catalog`'s factors, as known at its moment
    (`moments`).

    Args:
        workspace: The workspace's folder.
        catalog: The factors each day holds.
        days: Closed sessions.
        now_us: The request's own moment, in microseconds.
        lived: The moment of each day's own book (`lived_days`).
        on: The list a file names (`named_list`), whose names the days hold; None for the
            workspace's own.

    Raises:
        DataError: A day is no closed session, has no factor values, or can no longer be read
            as it was known; the refusal names the day and the input.
    """
    for read in _days_read(workspace, catalog, days, now_us=now_us, lived=lived, on=on):
        yield read.on(read.ready.run.members)


def read_day(
    workspace: Path,
    catalog: FeatureCatalog,
    day: date,
    *,
    now_us: int,
    besides: Collection[str] = (),
    of: Market | None = None,
    later: bool = False,
) -> DayRead:
    """One closed session as known at the moment `strategy_days` reads it at, read once for every
    list: the names of the workspace's own on that day, and those `besides`, by their listings.
    `later` reads it as known now, for a list the store learned a name of since that moment
    (`NamedList.came_later`).

    Raises:
        DataError: As `strategy_days`.
    """
    market = MarketDataRepository(workspace)
    known = (
        {day: now_us} if later else read_at(workspace, (day,), now_us=now_us, lived={}, of=of).known
    )
    manifest = workspace_manifest(market, of=of)
    own = (
        _members(market, manifest, (day,), known[day])
        if of is None
        else NamedList({day: tuple(item.listing_id for item in manifest.listings)}, {}, venue=of)
    )
    members = own.members[day] if isinstance(own, NamedList) else own.members(day)
    everyone = tuple(sorted({*members, *besides}))
    since = frozenset((day,)) if later else frozenset[date]()
    on = NamedList({day: everyone}, {}, venue=of, came_later=since)
    (read,) = _days_read(workspace, catalog, (day,), now_us=now_us, lived={}, on=on)
    return replace(read, own=own)


def _days_read(
    workspace: Path,
    catalog: FeatureCatalog,
    days: Sequence[date],
    *,
    now_us: int,
    lived: Mapping[date, int],
    on: NamedList | None,
) -> Iterator[DayRead]:
    market = MarketDataRepository(workspace)
    venue = None if on is None else on.venue
    manifest = workspace_manifest(market, of=venue)
    begins, _through = _held(market, manifest)
    feature = FeatureStateRepository(market.database, installed_catalog=catalog)
    known = _moments(market, days, now_us=now_us, lived=lived, of=venue)
    known |= {day: (now_us, False) for day in known if on is not None and day in on.came_later}
    asked = groupby(days, key=lambda day: known[day][0])
    for batch in batched(((at, tuple(own)) for at, own in asked), world_reads.MOMENTS):
        runs, refused = _until_refused(
            _Run.of(market, manifest, begins, own, moment, on) for moment, own in batch
        )
        if runs:
            yield from _read(market, manifest, feature, runs, known, now_us)
        if refused is not None:
            raise refused


@dataclass(frozen=True, slots=True)
class _Run:
    """Days one after another that were known at one moment."""

    days: tuple[date, ...]
    known_us: int
    scheduled: tuple[date, ...]
    """The sessions closed by the moment, from before the first day's returns to the last day."""
    members: MembershipSchedule | NamedList

    @classmethod
    def of(
        cls,
        market: MarketDataRepository,
        manifest: UniverseManifest,
        begins: date,
        days: tuple[date, ...],
        known_us: int,
        on: NamedList | None,
    ) -> _Run:
        scheduled = closed_sessions(
            days[0] - timedelta(days=RETURNS * 3 // 2 + 30),
            days[-1],
            known_us=known_us,
            of=None if on is None else on.venue,
        )
        if open_day := next((day for day in days if day not in scheduled), None):
            raise DataError(
                f"{open_day.isoformat()} is no session that had closed when it was read",
                code="strategy_days.not_a_closed_session",
            )
        if days[0] < begins:
            raise DataError(
                f"the workspace's prices begin on {begins.isoformat()}, after"
                f" {days[0].isoformat()}",
                code="strategy_days.no_factor_values",
            )
        members: MembershipSchedule | NamedList = (
            _members(market, manifest, days, known_us)
            if on is None
            else replace(on, members={day: on.members[day] for day in days})
        )
        return cls(days, known_us, scheduled, members)


def _until_refused[T](items: Iterable[T]) -> tuple[list[T], DataError | None]:
    """The items made before the first refusal, and it: a day refused in a batch takes none of
    the days before it along."""
    made: list[T] = []
    try:
        made.extend(items)
    except DataError as error:
        return made, error
    return made, None


def _read(
    market: MarketDataRepository,
    manifest: UniverseManifest,
    feature: FeatureStateRepository,
    runs: Sequence[_Run],
    known: Mapping[date, tuple[int, bool]],
    now_us: int,
) -> Iterator[DayRead]:
    """The runs' days: one read of the market and the sectors for all their moments, and one of
    factor rows for each stretch of days."""
    listings = tuple(sorted({name for run in runs for name in run.members.union}))
    moments = [run.known_us for run in runs]
    held = markets_at(
        market.path,
        moments,
        listings,
        min(run.scheduled[0] for run in runs),
        max(run.scheduled[-1] for run in runs),
    )
    if held is None:
        raise _not_kept()
    sectors = company_sectors.at(market.path, listings, moments)
    held_rows = holds_rows(feature.values)
    ready = (
        _Ready.of(run, at, sectors[run.known_us], manifest, listings)
        for run, at in zip(runs, held, strict=True)
    )
    made, refused = _until_refused(ready)
    asked = [(day, run) for run in made for day in run.run.days]
    apart = without_builds(manifest, listings)
    built = tuple(name for name in listings if name not in apart)
    own = _own_values(market, manifest, feature, runs, apart) if apart else {}
    # Where no row is held a stretch works each listing out from its whole history, so one does.
    for stretch in _stretches(asked, _BATCH if held_rows else len(asked)):
        # Closed before a day is handed out: a writer waits for every reader, and whoever asked
        # for the days may be long over each.
        with market.database.read_transaction(bind_relations=False) as connection:
            values, unread = _factor_values(
                feature, manifest, connection, stretch, built, now_us, held=held_rows
            )
        if apart:
            values = _beside(values, stretch, listings, built, own)
        for (day, run), factors in zip(stretch, values, strict=False):
            yield DayRead(day, run, factors, feature, listings, known[day][1])
        if unread is not None:
            raise unread
    if refused is not None:
        raise refused


@dataclass(frozen=True, slots=True)
class _Ready:
    """A run with what the market and the sectors held at its moment."""

    run: _Run
    symbols: Mapping[str, str]
    returns: FloatArray
    """By scheduled session and by each listing of the batch."""
    sectors: SectorHistory

    @classmethod
    def of(
        cls,
        run: _Run,
        market: MarketAt,
        sectors: company_sectors.SectorsAt,
        manifest: UniverseManifest,
        listings: Sequence[str],
    ) -> _Ready:
        own = run.members.union
        _named(market, own)
        split = _split_prices(manifest)
        returns = close_returns(market, listings, run.scheduled, split_prices=split)
        return cls(run, market.symbols, returns, sectors.history(frozenset(own)))

    def day(
        self,
        day: date,
        factors: FloatArray,
        feature: FeatureStateRepository,
        listings: Sequence[str],
        *,
        lived: bool,
    ) -> StrategyDay:
        """One of the run's days, from its factor values by each listing of the batch."""
        catalog = feature._resolve_installed_catalog()
        epoch = self.run.members.epoch(day)
        order = tuple(sorted(epoch.listing_ids, key=self.symbols.__getitem__))
        columns = np.searchsorted(listings, order)
        own = factors[columns]
        if not np.isfinite(own).any():
            raise DataError(
                f"the workspace holds no factor values on {day.isoformat()}",
                code="strategy_days.no_factor_values",
            )
        ((_, sector),) = self.sectors.slices((day,))
        named = tuple(sector.get(listing) or None for listing in order)
        members = self.run.members
        across = isinstance(members, NamedList) and members.across
        last = bisect_right(self.run.scheduled, day)
        return StrategyDay(
            DayTable(
                day=day,
                names=tuple(self.symbols[listing] for listing in order),
                sectors=named,
                factor_ids=tuple(catalog.factor_ids),
                factors=own,
                ranks=sector_ranks(own, ("",) * len(order) if across else measured_sectors(named)),
                sessions=self.run.scheduled[last - RETURNS : last],
                returns=self.returns[last - RETURNS : last, columns],
                score_ids=(),
                scores=np.empty((len(order), 0)),
            ),
            order,
            DayRevisions(
                known_us=self.run.known_us,
                lived=lived,
                members=epoch.membership_hash,
                definitions=catalog.binding.catalog_hash,
                code=catalog.binding.formula_implementation_hash,
            ),
        )


@dataclass(frozen=True, slots=True, eq=False)
class DayRead:
    """One closed session with all that was read of its names: the table of any list of them is
    taken from it, and nothing is read again."""

    day: date
    ready: _Ready
    factors: FloatArray
    """By each of `listings` and by factor."""
    feature: FeatureStateRepository
    listings: tuple[str, ...]
    lived: bool
    own: MembershipSchedule | NamedList | None = None
    """The workspace's own list on that day, where it was read for every list (`read_day`)."""

    def on(self, members: MembershipSchedule | NamedList) -> StrategyDay:
        """The day of one list, all of whose names were read."""
        ready = replace(self.ready, run=replace(self.ready.run, members=members))
        return ready.day(self.day, self.factors, self.feature, self.listings, lived=self.lived)

    def holds(self, names: Collection[str]) -> bool:
        """Whether each of `names`, by its listing, was read."""
        return set(names) <= set(self.listings)


type _Stretch = list[tuple[date, _Ready]]


def _stretches(days: _Stretch, batch: int) -> Iterator[_Stretch]:
    """The days in stretches one read of factor rows takes: rising, and none longer than
    `batch` sessions with the sessions between its days."""
    stretch: _Stretch = []
    for day, run in days:
        if stretch and not (
            stretch[-1][0] < day
            and len(stretch) < batch
            and day - stretch[0][0] < timedelta(days=batch * 3 // 2)
        ):
            yield stretch
            stretch = []
        stretch.append((day, run))
    if stretch:
        yield stretch


def closed_sessions(
    start: date, end: date, *, known_us: int, of: Market | None = None
) -> tuple[date, ...]:
    """Sessions all specified exchanges had closed, including early closes at their own hours."""
    moment = _EPOCH + timedelta(microseconds=known_us)
    if of is not None:
        return tuple(
            clock.day for clock in session_clocks(of, start, end) if clock.closes <= moment
        )
    try:
        schedule = load_calendar_schedule(("XNAS", "XNYS"), start=start, end=end)
        closed = schedule.closed(start=start, end=end, as_of_timestamp=moment)
    except DataQualityError as error:  # the calendar refuses to answer with nothing
        if error.failure.code != "data.snapshot_incomplete":
            raise
        return ()
    days, venues = np.unique(closed.column("session_date").to_numpy(), return_counts=True)
    return tuple(days[venues == 2].astype("datetime64[D]").tolist())


def known_at(
    workspace: Path,
    days: Sequence[date],
    *,
    now_us: int,
    lived: Mapping[date, int],
    of: Market | None = None,
) -> dict[date, int]:
    """The moment `strategy_days` reads each day at, in microseconds."""
    return dict(read_at(workspace, days, now_us=now_us, lived=lived, of=of).known)


def read_at(
    workspace: Path,
    days: Sequence[date],
    *,
    now_us: int,
    lived: Mapping[date, int],
    of: Market | None = None,
) -> ReadAt:
    """The same moments, with the builds that say so."""
    made, known = _moments_read(
        MarketDataRepository(workspace), days, now_us=now_us, lived=lived, of=of
    )
    return ReadAt({day: at for day, (at, _lived) in known.items()}, made)


def as_they_stood(
    workspace: Path,
    days: Sequence[date],
    *,
    now_us: int,
    lived: Mapping[date, int],
    of: Market | None = None,
) -> dict[str, int]:
    """How many of `days` are read as they stood then, and how many from the history as it was
    fetched later: which kind of evidence a run over them is."""
    known = _moments(MarketDataRepository(workspace), days, now_us=now_us, lived=lived, of=of)
    stood = sum(through for _, through in known.values())
    return {"as_they_stood": stood, "from_history": len(known) - stood}


def _moments(
    market: MarketDataRepository,
    days: Sequence[date],
    *,
    now_us: int,
    lived: Mapping[date, int],
    of: Market | None = None,
) -> dict[date, tuple[int, bool]]:
    return _moments_read(market, days, now_us=now_us, lived=lived, of=of)[1]


def _builds(database: Any, now_us: int) -> Builds:
    return builds(
        database.path,
        now_us,
        published=published_hours(database.workspace),
        panels=world_reads.panels(database.path).begun_hours(),
    )


def _moments_read(
    market: MarketDataRepository,
    days: Sequence[date],
    *,
    now_us: int,
    lived: Mapping[date, int],
    of: Market | None = None,
) -> tuple[Builds, dict[date, tuple[int, bool]]]:
    made = _builds(market.database, now_us)
    return made, moments(made, days, now_us=now_us, lived=lived, of=of)


def moments(
    made: Builds,
    days: Sequence[date],
    *,
    now_us: int,
    lived: Mapping[date, int],
    of: Market | None = None,
) -> dict[date, tuple[int, bool]]:
    """The moment each day is known at, in microseconds, and whether the workspace lived through
    it. A day with a book of its own (`lived`) is known at the book's moment, and another at the
    next session's open when a build that holds it (`made`) was published by then. The rest, one
    built later included, were never this workspace's own view: they are known now."""
    known = {day: (lived.get(day, now_us), day in lived) for day in days}
    first = int(made.published.min(initial=now_us))
    since = (_EPOCH + timedelta(microseconds=first)).date() - _NEXT_OPEN
    if unbooked := sorted(day for day in known if day >= since and day not in lived):
        start, end = unbooked[0], unbooked[-1] + _NEXT_OPEN
        if of is None:
            sessions, opens = _opens(start, end)
        else:
            clocks = session_clocks(of, start, end)
            sessions = np.asarray([clock.day for clock in clocks], dtype="datetime64[D]")
            opens = np.asarray([world_reads.cutoff(clock.opens) for clock in clocks])
        for day in unbooked:
            at = np.datetime64(day)
            opened = int(opens[sessions > at].min())
            if (made.published[(made.first <= at) & (at <= made.last)] <= opened).any():
                known[day] = (min(now_us, opened), True)
    return known


def _opens(start: date, end: date) -> tuple[NDArray[np.datetime64], NDArray[np.int64]]:
    """The two exchanges' sessions and their opens, in microseconds."""
    schedule = load_calendar_schedule(("XNAS", "XNYS"), start=start, end=end)
    table = schedule.closed(start=start, end=end, as_of_timestamp=datetime.max.replace(tzinfo=UTC))
    opens = table.column("session_open_timestamp").to_numpy()
    return table.column("session_date").to_numpy(), opens.astype("datetime64[us]").astype(np.int64)


def sessions_held(workspace: Path, *, of: Market | None = None) -> tuple[date, date]:
    """The first and the last session the workspace holds prices of its list for."""
    market = MarketDataRepository(workspace)
    return _held(market, workspace_manifest(market, of=of))


def own_list_since(workspace: Path) -> date:
    """The first session the workspace saw its list on; what came before it was told by others."""
    record = MarketDataRepository(workspace).universe_bootstrap(LIST)
    if record is None:
        raise _not_prepared()
    first: date = record.t0_session
    return first


def _held(market: MarketDataRepository, manifest: UniverseManifest) -> tuple[date, date]:
    held = market.manifest_raw_range(manifest)
    if held is None:
        raise _not_prepared()
    return held


def listed(
    workspace: Path,
    sessions: Sequence[date],
    *,
    now_us: int,
    lived: Mapping[date, int],
    at: ReadAt | None = None,
) -> dict[date, tuple[str, ...]]:
    """Who was on the workspace's list on each of `sessions`, in order, by the market's own
    listings: the names `strategy_days` gives those days. Their moments (`read_at`) are read where
    they are not given."""
    market = MarketDataRepository(workspace)
    at = at or read_at(workspace, sessions, now_us=now_us, lived=lived)
    return _listed(market, workspace_manifest(market), sessions, at.known)


def _listed(
    market: MarketDataRepository,
    manifest: UniverseManifest,
    sessions: Sequence[date],
    known: Mapping[date, int],
) -> dict[date, tuple[str, ...]]:
    members: dict[date, tuple[str, ...]] = {}
    for known_us, asked in groupby(sessions, key=known.__getitem__):
        days = tuple(asked)
        members |= _members(market, manifest, days, known_us).members_by_session(days)
    return members


def named_list(
    workspace: Path,
    of: FileList,
    sessions: Sequence[date],
    *,
    now_us: int,
    lived: Mapping[date, int],
    across: bool = False,
    standing: Collection[str] = (),
) -> NamedList:
    """The list a file names, on each of `sessions`, in order, as known at each one's moment, with
    those moments (`NamedList.at`) for whoever reads more of its days. `standing` are the listings
    a book that runs on it is kept by.

    Raises:
        DataError: `strategy_judge.list_not_held`: the store holds no such index or industry.
    """
    market = MarketDataRepository(workspace)
    venue = of.venue
    manifest = workspace_manifest(market, of=venue)
    at = read_at(workspace, sessions, now_us=now_us, lived=lived, of=venue)
    own = (
        _listed(market, manifest, sessions, at.known)
        if venue is None
        else dict.fromkeys(sessions, tuple(item.listing_id for item in manifest.listings))
    )
    closed = partial(closed_sessions, of=venue)
    found = members_of(
        of, own, at.known, market, manifest, closed, now_us=now_us, standing=standing
    )
    if found.came_later:
        at = at._replace(known={**at.known, **dict.fromkeys(found.came_later, now_us)})
    return replace(found, across=across, at=at, venue=venue)


def factors_held(
    workspace: Path,
    catalog: FeatureCatalog,
    listings: Sequence[str],
    sessions: Sequence[date],
    *,
    now_us: int,
    lived: Mapping[date, int],
    at: ReadAt | None = None,
    of: Market | None = None,
) -> NDArray[np.bool_]:
    """On which of `sessions`, in order, each listing of a list `of` a market had `catalog`'s
    factors at the moment `strategy_days` reads the day at. Those moments are read where they are
    not given `at` once for a list that holds the sessions. A name whose factors are made from its
    own prices (`without_builds`) has them on all: whoever asks knows the days it has a price
    on."""
    market = MarketDataRepository(workspace)
    held: NDArray[np.bool_] = np.ones((len(listings), len(sessions)), dtype=np.bool_)
    apart = without_builds(workspace_manifest(market, of=of), listings)
    if not (built := [name for name in listings if name not in apart]):
        return held
    parts = FeatureStateRepository(market.database, installed_catalog=catalog)
    at = at or read_at(workspace, sessions, now_us=now_us, lived=lived, of=of)
    held[[name not in apart for name in listings]] = rows_held(
        parts.values,
        listings=built,
        parts=tuple(parts._resolve_catalog_layer().part_hashes),
        known={day: at.known[day] for day in sessions},
        now_us=now_us,
        made=at.made,
    )
    return held


def require_built(
    workspace: Path,
    catalog: FeatureCatalog,
    listings: Collection[str],
    *,
    now_us: int,
    of: Market | None = None,
) -> bool:
    """Refuse names of a list `of` a market whose factors only a data update works out where none
    has yet, and answer whether a day of them is quickly read: a restored workspace has its builds
    alone.

    Raises:
        DataError: `strategy_days.factors_not_built`.
    """
    market = MarketDataRepository(workspace)
    if holds_rows(FeatureStateRepository(market.database, installed_catalog=catalog).values):
        return True
    if without_builds(workspace_manifest(market, of=of), listings).issuperset(listings):
        return True  # each name's are made from its own prices
    if not _builds(market.database, now_us).began.size:
        raise _factors_not_built()
    return False


def require_day(
    workspace: Path, catalog: FeatureCatalog, day: date, *, now_us: int, lived: Mapping[date, int]
) -> None:
    """Refuse a day of the workspace's list that cannot be asked, before anything is entered over
    it. Where only the builds are held a day takes a minute to work out, and is not tried.

    Raises:
        DataError: As `require_built` or `strategy_days`.
    """
    names = listed(workspace, (day,), now_us=now_us, lived=lived)[day]
    if require_built(workspace, catalog, names, now_us=now_us):
        next(strategy_days(workspace, catalog, (day,), now_us=now_us, lived=lived))


class ListThen(NamedTuple):
    """A list on one session, as a file was asked over it."""

    names: tuple[str, ...]
    """Who was on it, by listing."""
    known_us: int
    """The moment the session was read at."""


def list_then(
    workspace: Path, session: date, *, now_us: int, of: FileList | None = None
) -> ListThen:
    """Who was on a list on `session` for a file that was asked at `now_us`, and the moment that
    day was read at for it: the workspace's own list, or the one the file names. Nobody is on an
    index or an industry the store then held nobody of."""
    if of is None:
        at = read_at(workspace, (session,), now_us=now_us, lived={})
        return ListThen(
            listed(workspace, (session,), now_us=now_us, lived={}, at=at)[session],
            at.known[session],
        )
    try:
        named = named_list(workspace, of, (session,), now_us=now_us, lived={})
    except DataError as error:
        if error.failure.code != NOT_HELD:
            raise
        return ListThen((), now_us)
    assert named.at is not None  # `named_list` gives the moments it read
    return ListThen(tuple(named.members[session]), named.at.known[session])


def industries(
    workspace: Path, session: date, names: Collection[str], *, known_us: int
) -> dict[str, str | None]:
    """The sector of each of `names` on `session`, by its listing and as known at the moment: what
    `strategy_days` tells a file that day. None for a name of none."""
    own = tuple(sorted(names))
    ((_, named),) = sectors_over(workspace, own, known_us=known_us).slices((session,))
    return {listing: named.get(listing) or None for listing in own}


def sectors_over(workspace: Path, listings: Sequence[str], *, known_us: int) -> SectorHistory:
    """The sector of each of `listings` on every session, as known at the moment; one of none is
    left out."""
    sectors = company_sectors.at(MarketDataRepository(workspace).path, listings, (known_us,))
    return sectors[known_us].history(frozenset(listings))


def open_returns(
    workspace: Path,
    listings: Sequence[str],
    sessions: Sequence[date],
    *,
    known_us: int,
    of: Market | None = None,
) -> FloatArray:
    """Each session's return on each listing, from the open of the session before to its own, by
    the rules of a day's `returns` and as known at the moment."""
    market = MarketDataRepository(workspace)
    held = markets_at(market.path, [known_us], listings, sessions[0], sessions[-1], price="open")
    if held is None:
        raise _not_kept()
    _named(held[0], listings)
    return close_returns(
        held[0], listings, sessions, split_prices=_split_prices(workspace_manifest(market, of=of))
    )


def _members(
    market: MarketDataRepository, manifest: UniverseManifest, days: Sequence[date], known_us: int
) -> MembershipSchedule:
    return MarketDataRepository(market.database, cutoff_us=known_us).membership_schedule(
        LIST,
        sessions=days,
        fallback_listing_ids=tuple(item.listing_id for item in manifest.listings),
    )


def supports_sector_research(workspace: Path) -> bool:
    """Check the current quality-filtered list against the sector-study minimum."""
    listed = MarketDataRepository(workspace).current_quality_filtered_research_manifest(
        market_profile_id=LIST
    )
    return listed is None or not listed.has_small_sectors


def workspace_manifest(
    market: MarketDataRepository, *, of: Market | None = None
) -> UniverseManifest:
    """The list the workspace holds now, with its companies and their market.

    Raises:
        DataError: The workspace was not prepared.
    """
    profile = LIST if of is None else of.id
    readiness = market.readiness.load(profile)
    if readiness is None or readiness.active_manifest_id is None:
        if of is not None:
            raise DataError(
                f"The workspace has no prepared {of.id} list.",
                code="strategy_judge.list_not_prepared",
            )
        raise _not_prepared()
    return market.load_universe_manifest(readiness.active_manifest_id)


def _named(market: MarketAt, listings: Iterable[str]) -> None:
    """Refuse a listing the market held no symbol or no provider for at the moment."""
    for listing in listings:
        if listing not in market.symbols:
            raise DataError(
                f"listing {listing} had no symbol when the day was read",
                code="strategy_days.symbol_not_known",
            )
        if listing not in market.actions:
            raise ValueError("listing has no provider mapping")


def _split_prices(manifest: UniverseManifest) -> bool:
    return manifest.profile.daily_price_basis == "split_adjusted"


def close_returns(
    market: MarketAt, listings: Sequence[str], scheduled: Sequence[date], *, split_prices: bool
) -> FloatArray:
    """Each session's return on each listing close to close, or open to open where the market was
    read at its opens: what a share and its dividend were worth at the price for the price of the
    session before. A session without a price, and the one after it, has none."""
    axis = np.asarray(scheduled, dtype="datetime64[D]")
    prices = np.full((len(axis), len(listings)), np.nan)
    rows = np.searchsorted(axis, market.sessions)
    # A session one exchange alone traded, or another moment's, is none of these.
    on = axis[np.minimum(rows, len(axis) - 1)] == market.sessions
    prices[rows[on], market.columns[on]] = market.prices[on]
    prices[~(prices > 0.0)] = np.nan
    shares, cash = shares_and_cash(
        [market.actions.get(listing, ()) for listing in listings],
        scheduled,
        split_prices=split_prices,
    )
    returns = np.full_like(prices, np.nan)
    returns[1:] = (prices[1:] * shares[1:] + cash[1:]) / prices[:-1] - 1.0
    return returns


def shares_and_cash(
    actions: Sequence[Sequence[CorporateActionEvent]],
    scheduled: Sequence[date],
    *,
    split_prices: bool,
) -> tuple[FloatArray, FloatArray]:
    """What one share held into each session became by its splits, and the cash it paid. An
    action whose worth is not known leaves that session's return missing."""
    rows = {session: row for row, session in enumerate(scheduled)}
    shares = np.ones((len(scheduled), len(actions)))
    cash = np.zeros_like(shares)
    split = np.zeros(shares.shape, dtype=bool)
    for column, events in enumerate(actions):
        for event in events:
            row = rows.get(event.effective_date)
            if row is None:
                continue
            if event.action_kind == "SPLIT" and event.new_shares_per_old_share:
                split[row, column] = True
                if not split_prices:
                    shares[row, column] *= event.new_shares_per_old_share
            elif event.action_kind == "CASH_DIVIDEND" and event.cash_amount is not None:
                cash[row, column] += event.cash_amount
            else:
                cash[row, column] = np.nan
    cash[split & (cash != 0.0)] = np.nan  # paid on the old share or the new: not known
    return shares, cash


def _own_values(
    market: MarketDataRepository,
    manifest: UniverseManifest,
    feature: FeatureStateRepository,
    runs: Sequence[_Run],
    apart: frozenset[str],
) -> dict[tuple[int, str], pd.DataFrame]:
    """The factor values of the names no build makes them for (`without_builds`), by the moment
    their days are known at and by listing: made from their own prices as known then."""
    reference = MarketReference.spy(manifest).listing_id
    found = {}
    for run in runs:
        if not (names := sorted(run.members.union & apart)):
            continue
        held = market_then(market.database, run.known_us).raw_market(
            sorted({*names, reference}), first=run.days[0] - BEFORE, through=run.scheduled[-1]
        )
        prices = OwnPrices(
            feature._resolve_installed_catalog(),
            manifest.profile.daily_price_basis,
            (held.bars[reference], held.actions[reference]),
            partial(closed_sessions, known_us=run.known_us),
        )
        for name in names:
            if held.bars[name].num_rows:
                found[run.known_us, name] = prices.values(name, held.bars[name], held.actions[name])
    return found


def _beside(
    values: FloatArray,
    stretch: _Stretch,
    listings: Sequence[str],
    built: Sequence[str],
    own: Mapping[tuple[int, str], pd.DataFrame],
) -> FloatArray:
    """The stretch's factor values of all its `listings`: those `built`, and beside them each
    name's `own`."""
    whole = np.full((len(values), len(listings), values.shape[2]), np.nan)
    whole[:, np.searchsorted(listings, built)] = values
    days = [day for day, _ in stretch[: len(values)]]
    moments = np.array([run.run.known_us for _, run in stretch[: len(values)]])
    for (known_us, name), made in own.items():
        rows = np.flatnonzero(moments == known_us)
        whole[rows, listings.index(name)] = made.reindex([days[row] for row in rows]).to_numpy(
            dtype=float
        )
    return whole


def _factor_values(
    feature: FeatureStateRepository,
    manifest: UniverseManifest,
    connection: Any,
    stretch: _Stretch,
    listings: Sequence[str],
    now_us: int,
    *,
    held: bool,
) -> tuple[FloatArray, DataError | None]:
    """The stretch's factor values, by day, listing and factor, each day as the workspace held
    it at its moment; the days before the first refused one, and its refusal, if any. `held` is
    whether the workspace has any factor row (`holds_rows`)."""
    catalog = feature._resolve_installed_catalog()
    factor_ids = tuple(catalog.factor_ids)
    values = np.full((len(stretch), len(listings), len(factor_ids)), np.nan)
    if not listings:
        return values, None
    axis = np.asarray([day for day, _ in stretch], dtype="datetime64[D]")
    made = _builds(feature.database, now_us)
    if not held and not made.began.size:
        return values[:0], _factors_not_built()
    if held:
        stored = feature.feature_rows(
            catalog_hash=catalog.binding.catalog_hash,
            factor_ids=factor_ids,
            listing_ids=listings,
            start=stretch[0][0],
            end=stretch[-1][0],
        )
        sessions = stored.column("session_date").to_numpy().astype("datetime64[D]")
        rows = np.searchsorted(axis, sessions)
        asked = axis[rows] == sessions
        names = stored.column("listing_id").to_numpy(zero_copy_only=False)[asked]
        columns = np.searchsorted(np.asarray(listings, dtype=object), names)
        for lane, factor in enumerate(factor_ids):
            values[rows[asked], columns, lane] = stored.column(factor).to_numpy()[asked]
    known = {day: run.run.known_us for day, run in stretch}
    parts = feature._resolve_catalog_layer().part_hashes
    try:
        since = (
            written_since(
                feature.values,
                parts=parts,
                listing_ids=listings,
                known=known,
                made=made,
                now_us=now_us,
            )
            if held
            else built_by(feature.database.path, listing_ids=listings, parts=parts, known=known)
        )
    except DataError as error:
        return values[:0], error
    for run in dict.fromkeys(run.run for _, run in stretch):
        written = {
            part: sessions
            for part, sessions in since.get(run.known_us, {}).items()
            if part[0] in run.members.union
        }
        try:
            _give_back(
                *(values, axis, feature, manifest, connection, written, listings),
                made,
                run.known_us,
            )
        except DataError as error:
            first = next(row for row, (_, own) in enumerate(stretch) if own.run is run)
            return values[:first], error
    return values, None


def _give_back(
    values: FloatArray,
    axis: Any,
    feature: FeatureStateRepository,
    manifest: UniverseManifest,
    connection: Any,
    written: Written,
    listings: Sequence[str],
    made: Builds,
    known_us: int,
) -> None:
    """Put the rows written since the moment back into `values` as they stood at it."""
    if not written:
        return
    lanes = {
        factor: lane for lane, factor in enumerate(feature._resolve_installed_catalog().factor_ids)
    }
    reference = MarketReference.of(manifest).listing_id
    with world_reads.reading(feature._market_data.path) as world:
        if world is None:
            raise _not_kept()
        tables = world_reads.relations(
            known_us,
            known_us,
            sorted({reference, *(listing for listing, _part in written)}),
            workspace_id=world_reads.workspace_id(feature._market_data.path),
        )
        for listing, past in past_rows(
            feature,
            manifest,
            written,
            connection=connection,
            market=(world, tables),
            closed_sessions=partial(closed_sessions, known_us=known_us),
            made=made,
            moment_us=known_us,
        ):
            rows = np.searchsorted(axis, np.asarray(past.index, dtype="datetime64[D]"))
            column = int(np.searchsorted(listings, listing))
            for factor in past.columns:
                values[rows, column, lanes[factor]] = past[factor].to_numpy(dtype=np.float64)


def _not_prepared() -> DataError:
    return DataError(
        "the workspace is not prepared yet", code="strategy_days.workspace_not_prepared"
    )


def _factors_not_built() -> DataError:
    """A list with prices and no factor value of the installed catalog: an upgrade brings none of
    another catalog's, and a restored workspace has none, until a data update works them out."""
    return DataError(
        "this workspace has no factor values that this release reads; a data update works them out",
        code="strategy_days.factors_not_built",
    )


def _not_kept() -> DataError:
    return DataError(
        "this machine's market history is not open here, so no day can be read as it was known",
        code="strategy_days.history_not_open",
    )


def first_difference(kept: StrategyDay, read: StrategyDay) -> str | None:
    """Where a day read again first departs from the kept one: the field, the name, both values
    and both days' versions; None when their bytes are equal."""
    versions = "; ".join(
        f"{field.name} {getattr(kept.revisions, field.name)} then,"
        f" {getattr(read.revisions, field.name)} now"
        for field in fields(DayRevisions)
        if getattr(kept.revisions, field.name) != getattr(read.revisions, field.name)
    )
    found = _departure(kept.table, read.table)
    return None if found is None else f"{found} ({versions or 'the same versions'})"


def _departure(kept: DayTable, read: DayTable) -> str | None:
    if kept.day != read.day:
        return f"day: {kept.day} and {read.day}"
    for field in ("names", "factor_ids", "sessions"):
        one, other = getattr(kept, field), getattr(read, field)
        if one != other:
            alone = [value for value in (*one, *other) if (value in one) != (value in other)]
            return f"{field}: {f'{alone[0]} is in one alone' if alone else 'another order'}"
    for name, one, other in zip(kept.names, kept.sectors, read.sectors, strict=True):
        if one != other:
            return f"sector of {name}: {one} and {other}"
    for field, rows, columns in (
        ("factors", kept.names, kept.factor_ids),
        ("ranks", kept.names, kept.factor_ids),
        ("returns", kept.sessions, kept.names),
    ):
        one, other = getattr(kept, field), getattr(read, field)
        apart = np.argwhere((one != other) & ~(np.isnan(one) & np.isnan(other)))
        if len(apart):
            at = tuple(apart[0])
            return f"{field}, {rows[at[0]]} {columns[at[1]]}: {one[at]!r} and {other[at]!r}"
    return None


__all__ = [
    "LIST",
    "RETURNS",
    "DayRead",
    "DayRevisions",
    "StrategyDay",
    "close_returns",
    "closed_sessions",
    "factors_held",
    "first_difference",
    "known_at",
    "listed",
    "lived_days",
    "moments",
    "named_list",
    "open_returns",
    "own_list_since",
    "read_at",
    "read_day",
    "require_built",
    "require_day",
    "sectors_over",
    "sessions_held",
    "strategy_days",
    "workspace_manifest",
]
