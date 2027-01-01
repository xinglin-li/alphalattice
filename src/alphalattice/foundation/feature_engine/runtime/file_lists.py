"""Who is on the list a file names, on each day, as known on that day.

Every list but the workspace's own is taken from it: a name the workspace does not hold has no
price and no factor here, so it is told apart and counted (`absent`) and never asked for. An index
is the store's dated members, and an industry the names of that industry as known on the day;
before the first day the store knows either for, the first it knows stands in, as it does for the
workspace's own list, and an index says from which day on it was known (`known_from`). Names
written by hand are the same on every day, and may be of no list here: the fund the workspace
holds as its market, or a name whose prices were fetched because a question or a file named it.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from functools import partial
from itertools import batched, groupby
from typing import TYPE_CHECKING, Any, Final, NamedTuple

import numpy as np

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.runtime_resources import message_entries
from alphalattice.control.task_control.file_list import LEAST_NAMES, FileList, Form
from alphalattice.foundation.feature_engine.runtime.past_rows import ReadAt
from alphalattice.foundation.market_data_ops.sources.membership import MembershipEpoch
from alphalattice.foundation.market_data_ops.storage import (
    company_sectors,
    coverage,
    world_companies,
    world_reads,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.listing_ids import world_listing
from alphalattice.foundation.market_data_ops.storage.market_moments import markets_at
from alphalattice.foundation.market_data_ops.storage.world_companies import IndexDays, Unlisted

if TYPE_CHECKING:
    import pyarrow as pa

    from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest
    from alphalattice.markets import Market

type Members = Mapping[date, tuple[str, ...]]

TRADED_OVER: Final = 21
"""The sessions, ended the day before, over which the money traded says who is largest."""
_CALENDAR: Final = 3
"""Calendar days read for each of those sessions: past every weekend and holiday."""
NOT_HELD: Final = "strategy_judge.list_not_held"


class Lacks(NamedTuple):
    """Names that lack something on some of their days, by listing: two of one symbol are two."""

    days: Mapping[str, int]
    called: Mapping[str, str] = {}
    """What each is called where it is said."""

    @property
    def names(self) -> tuple[str, ...]:
        """What they are called, in order."""
        return tuple(sorted(self.called.get(one, one) for one in self.days))


@dataclass(frozen=True, eq=False)
class NamedList:
    """The days of a list a file names, and how its names are ranked."""

    members: Members
    """Who of the workspace's names is on it, by day."""
    absent: Mapping[str, int]
    """Each company of it the workspace does not hold, by its listing or by its name where it has
    none here, with on how many of the days."""
    across: bool = False
    """Whether a name is ranked across the whole list, and not inside its industry."""
    known_from: date | None = None
    """The first of the days that has an index's own members, where the first known stand in on
    others; None where every day has its own, or none has."""
    stood_in: int = 0
    """On how many of the days the first known stand in."""
    called: Mapping[str, str] = field(default_factory=dict)
    """What an absent listing is called, or one a hand wrote."""
    roster_held: bool = True
    """Whether the workspace holds a list of the index: without one, a company the store has no
    listing of is not known to be missing."""
    at: ReadAt | None = None
    """The moments its days were read at, for whoever reads more of them."""
    venue: Market | None = None
    """The venue where this list uses a calendar of its own."""
    unpriced: Lacks | None = None
    """Which of its names have no price on some of their days, where they were priced as they were
    read."""
    companies: tuple[str, ...] = ()
    """Which of the names a hand wrote are companies and no funds: whoever wrote them knew that
    they are still here."""
    came_later: frozenset[date] = frozenset()
    """The days before the store first knew a name of it that a hand wrote. They were never this
    workspace's own view of that list, so they are read as known now."""
    ranked: bool = True
    """Whether each day of it needs `LEAST_NAMES`: a list made by rule does, and one by hand that a
    model ranks. A strategy's by hand needs one name a day."""

    @property
    def not_held(self) -> Lacks:
        """The companies of it the workspace does not hold."""
        return Lacks(self.absent, self.called)

    @property
    def union(self) -> frozenset[str]:
        """Every listing on it on any day."""
        return frozenset(name for names in self.members.values() for name in names)

    def epoch(self, day: date) -> MembershipEpoch:
        """A day's members, with their one identity."""
        return MembershipEpoch(day, day, self.members[day])


def members_of(
    of: FileList,
    own: Members,
    known: Mapping[date, int],
    market: MarketDataRepository,
    manifest: UniverseManifest,
    closed: Callable[..., tuple[date, ...]],
    *,
    now_us: int,
    standing: Collection[str] = (),
) -> NamedList:
    """The days of the list `of` names.

    Args:
        of: The list.
        own: The workspace's own list on each of the days.
        known: The moment each day is known at, in microseconds.
        market: The workspace's market.
        manifest: Its list now.
        closed: The sessions closed by a moment (`strategy_days.closed_sessions`).
        now_us: The request's own moment, in microseconds.
        standing: The listings a book that runs on it is kept by (`coverage.by_ticker`).

    Raises:
        DataError: `strategy_judge.list_not_held`: the store holds no index or industry of the
            name, with those it holds.
    """
    if of.form is Form.NAMES:
        held = coverage.by_ticker(of.names, market, manifest, standing)
        listings = sorted({*held.values()})
        stood = _there({*known.values(), now_us}, market, listings, max(known))
        later = frozenset(day for day in own if not stood[now_us] <= stood[known[day]])
        there = {day: stood[now_us if day in later else known[day]] for day in own}
        named = by_names(own, held, of.names, there)
        return replace(named, came_later=later, companies=companies_of(named))
    if of.form is Form.INDEX:
        return _index(own, known, of.value, market)
    if of.form is Form.INDUSTRY:
        return by_industry(own, industries_on(own, known, market), of.value)
    moments = groupby(own, key=known.__getitem__)
    members: dict[date, tuple[str, ...]] = {}
    for known_us, alike in moments:
        days = {day: own[day] for day in alike}
        first, last = min(days), max(days)
        scheduled = closed(traded_from(first), last, known_us=known_us)
        store = market_then(market.database, known_us)
        listings = sorted({name for names in days.values() for name in names})
        bars = store.raw_market(listings, first=scheduled[0], through=scheduled[-1]).bars
        members |= by_largest(days, scheduled, bars, of.count)
    return NamedList(members, {})


def market_then(workspace: Any, known_us: int) -> MarketDataRepository:
    """The workspace's market, its bars and corporate actions too, as known at a moment."""
    store = MarketDataRepository(workspace, cutoff_us=known_us)
    store.market_reads = partial(store.market_reads, cutoff_us=known_us)
    return store


def require_enough(named: NamedList) -> None:
    """Refuse a list with too few names on one of its days.

    Raises:
        DataError: `strategy_judge.list_too_short`, with the day.
    """
    day, fewest = min(
        ((day, len(names)) for day, names in named.members.items()), key=lambda one: one[1]
    )
    if fewest < (least := LEAST_NAMES if named.ranked else 1):
        message = message_entries()["strategy_judge.list_too_short.detail"]
        form = "one" if fewest == 1 else "words"
        raise DataError(
            message[form]["en"].format(fewest=fewest, day=day.isoformat(), minimum=least),
            code="strategy_judge.list_too_short",
        )


def traded_from(first: date) -> date:
    """A day early enough for the sessions before `first` that say who was largest on it."""
    return first - timedelta(days=_CALENDAR * TRADED_OVER)


def by_names(
    own: Members,
    held: Mapping[str, str],
    names: Sequence[str],
    there: Mapping[date, Collection[str]],
) -> NamedList:
    """The names written by hand, by the listing each is `held` under: the same on every day, but
    for one the store did not know (`there`)."""
    members, absent = {}, dict[str, int]()
    for day in own:
        on = [name for name in names if held.get(name) in there[day]]
        members[day] = tuple(sorted(held[name] for name in on))
        for name in set(names).difference(on):
            absent[name] = absent.get(name, 0) + 1
    called = {held[name]: name for name in names if name in held}
    return NamedList(members, absent, called=called, ranked=False)


def companies_of(named: NamedList) -> tuple[str, ...]:
    """Which names of a list by hand are companies, and no funds."""
    funds = world_companies.funds(named.called)
    return tuple(name for listing, name in named.called.items() if listing not in funds)


def by_industry(own: Members, sectors: Mapping[date, Mapping[str, str]], value: str) -> NamedList:
    """The names of one industry, by each name's industry on a day."""
    held = {industry for of_day in sectors.values() for industry in of_day.values()}
    _require(value, held, "industry")
    return NamedList(
        {
            day: tuple(name for name in names if sectors[day].get(name) == value)
            for day, names in own.items()
        },
        {},
    )


def by_largest(
    own: Members, scheduled: Sequence[date], bars: Mapping[str, pa.Table], count: int
) -> dict[date, tuple[str, ...]]:
    """The `count` names of each day most money was traded in, over the sessions before it."""
    listings = sorted({name for names in own.values() for name in names})
    column = {name: at for at, name in enumerate(listings)}
    axis = np.asarray(scheduled, dtype="datetime64[D]")
    traded = np.zeros((len(axis), len(listings)))
    for name in listings:
        if (table := bars.get(name)) is None or not table.num_rows:
            continue
        sessions = table.column("session_date").to_numpy().astype("datetime64[D]")
        rows = np.minimum(np.searchsorted(axis, sessions), len(axis) - 1)
        on = axis[rows] == sessions
        money = table.column("close").to_numpy() * table.column("volume").to_numpy()
        traded[rows[on], column[name]] = np.nan_to_num(money[on].astype(np.float64))
    place = {session: row for row, session in enumerate(scheduled)}
    members = {}
    for day, names in own.items():
        row, lanes = place[day], [column[name] for name in names]
        worth = traded[max(row - TRADED_OVER, 0) : row, lanes].sum(axis=0)
        first = sorted(zip(-worth, names, strict=True))[:count]
        members[day] = tuple(sorted(name for money, name in first if money < 0))
    return members


def known_listings(
    market: MarketDataRepository, listings: Sequence[str], known_us: int
) -> frozenset[str]:
    """Which of `listings` the store knew by a moment, with a provider of its prices."""
    return _there({known_us}, market, listings, date.min)[known_us]


def _there(
    asked: Collection[int], market: MarketDataRepository, listings: Sequence[str], last: date
) -> dict[int, frozenset[str]]:
    """Which of `listings` the store knew by each of the moments, with a provider of its prices."""
    at = dict.fromkeys(asked, frozenset[str]())
    if not listings:
        return at
    for moments in batched(sorted(at), world_reads.MOMENTS):
        held = markets_at(market.path, moments, listings, last, last)
        if held is None:
            raise DataError(
                "this machine's market history is not open here, so no day can be read as it was"
                " known",
                code="strategy_days.history_not_open",
            )
        for moment, seen in zip(moments, held, strict=True):
            at[moment] = frozenset(seen.symbols.keys() & seen.actions.keys())
    return at


def _index(
    own: Members, known: Mapping[date, int], value: str, market: MarketDataRepository
) -> NamedList:
    """An index's dated members, as the store and the workspace's own list of it say them."""
    _require(value, world_companies.indexes(), "index")
    held = {world_listing(name): name for names in own.values() for name in names}
    dated = world_companies.index_days(value, known)
    return by_index(own, held, dated, world_companies.unlisted(market.path, value))


def by_index(
    own: Members, held: Mapping[str, str], dated: IndexDays, roster: Unlisted | None
) -> NamedList:
    """An index's `dated` members, of those the workspace holds on a day (`held`, its own by the
    store's listings). A company the store has no listing of is absent on the days whose members
    are read from the workspace's list of the index (`roster`), which names it, or from a later
    one; nothing says it was in before."""
    members, absent = {}, dict[str, int]()
    if roster is not None:
        read = [dated.read_from[day] for day in own]
        days = sum(of >= roster.day and at >= roster.read_us for of, at in read)
        absent = dict.fromkeys(roster.symbols, days) if days else {}
    for day, names in own.items():
        on = set(names)
        found = {one: held.get(one) for one in dated.members[day]}
        members[day] = tuple(sorted(name for name in found.values() if name in on))
        for one, name in found.items():
            if name not in on:
                absent[one] = absent.get(one, 0) + 1
    return NamedList(
        members,
        absent,
        known_from=dated.known_from,
        stood_in=dated.stood_in,
        called=dated.symbols,
        roster_held=roster is not None,
    )


def industries_on(
    own: Members, known: Mapping[date, int], market: MarketDataRepository
) -> dict[date, Mapping[str, str]]:
    """Each name's industry on each day, as known at its moment."""
    listings = sorted({name for names in own.values() for name in names})
    held = company_sectors.at(market.path, listings, sorted({known[day] for day in own}))
    found: dict[date, Mapping[str, str]] = {}
    for known_us, alike in groupby(own, key=known.__getitem__):
        days = tuple(alike)
        names = frozenset(name for day in days for name in own[day])
        for rows, sectors in held[known_us].history(names).slices(days):
            found |= dict.fromkeys(days[rows], sectors)
    return found


def _require(value: str, held: Collection[str], what: str) -> None:
    """Refuse an index or an industry that is not one by the store's own name, letter for letter:
    a list written two ways would be two lists to the record."""
    if value not in held:
        stands = ", ".join(sorted(held)) or "none yet"
        raise DataError(
            f"the workspace holds no {what} {value!r}; it holds {stands}", code=NOT_HELD
        )


__all__ = [
    "NOT_HELD",
    "TRADED_OVER",
    "Lacks",
    "NamedList",
    "by_index",
    "by_industry",
    "by_largest",
    "by_names",
    "companies_of",
    "industries_on",
    "known_listings",
    "market_then",
    "members_of",
    "require_enough",
    "traded_from",
]
