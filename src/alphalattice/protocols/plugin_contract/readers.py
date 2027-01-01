"""What the Host's readers hand a tool, one form for each reader a declaration can name."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from functools import reduce
from itertools import pairwise
from typing import Any, Final, Literal

import numpy as np
from numpy.typing import NDArray

LEAST: Final = 60
"""The fewest sessions two things are set side by side over."""
CLOSED: Final = 5
"""The most days the market is closed for: a first open this near a day follows its close."""


class NotHeld(ValueError):
    """What a reader was asked for is not held here; its words are the code that says why."""

    def __init__(self, code: str, **said: Any) -> None:
        """Refuse by a code, with what the refusal says beside it."""
        super().__init__(code)
        self.said = said
        """What the refusal says beside its code: the name asked, the nearest that stand."""


def validate_until(until: str, since: str | None, newest: date) -> date:
    """Check the requested end before selecting any historical figures."""
    try:
        end = date.fromisoformat(until)
    except ValueError as error:
        raise NotHeld("analysis.day_invalid", asked=until) from error
    if since is not None:
        try:
            start = date.fromisoformat(since)
        except ValueError as error:
            raise NotHeld("analysis.day_invalid", asked=since) from error
        if end < start:
            raise NotHeld("analysis.until_before_since", until=until, since=since)
    if end > newest:
        raise NotHeld("analysis.until_after_close", until=until, newest=newest.isoformat())
    return end


@dataclass(frozen=True, slots=True)
class MarketQuote:
    """One completed daily quote, in the source's own unit."""

    symbol: str
    market: str
    day: date
    through: date
    ends_at: datetime
    price: float
    currency: str
    scale: float
    basis: str
    day_ends: str


@dataclass(frozen=True, slots=True)
class PriceWindow:
    """An asked share's raw closes from one fallback source over the requested sessions."""

    symbol: str
    source: str
    closes: tuple[tuple[date, float], ...]


@dataclass(frozen=True, slots=True)
class PriceWindows:
    """Raw price windows for all the shares explicitly asked for."""

    shares: tuple[PriceWindow, ...]


@dataclass(frozen=True, slots=True)
class CurrencyMark:
    """One exact FX day in USD per native unit, checked independently against H.10."""

    day: date
    yahoo_usd_per_unit: float | None
    h10_usd_per_unit: float | None
    relative_difference: float | None
    h10_source: str


@dataclass(frozen=True, slots=True)
class MatchedShare:
    """One listing's returns over the same pair cutoffs, in local money and in USD."""

    name: str
    title: str
    market: str
    currency: str
    closed_at: datetime
    native_return: float
    usd_return: float | None
    usd_close: float | None
    issuer_id: str | None
    rate_checks: tuple[CurrencyMark, ...]


@dataclass(frozen=True, slots=True)
class MarketComparison:
    """The two listings' observation window, on the first listing's UTC close clock."""

    first_cutoff: datetime
    cutoff: datetime
    pairs: int
    shares: tuple[MatchedShare, MatchedShare]
    correlation: float | None
    gap_usd: float | None
    sessions: NDArray[np.datetime64]
    usd_worth: NDArray[np.float64]
    """The paired return series, with both legs advanced and only dated USD marks."""
    last_day: date | None = None
    """The last session date on the first listing?s clock for a historical window."""


@dataclass(frozen=True, slots=True)
class KeptDirection:
    """One of `kept_directions()`, the newest first: what the person said of how research should
    go, those they took back included."""

    id: str
    said: str
    """The person's own words."""
    said_at: str
    goal_id: str | None
    """The goal it was said in; None outside one."""
    taken_back_at: str | None
    """When the person took it back; None while it stands."""


@dataclass(frozen=True, slots=True)
class BookDay:
    """`book_day(task, publication_hash)`: the published book beside its day's risk model."""

    formation: date
    """The session the model stands at."""
    entry: date
    """The session the positions are for."""
    listings: tuple[str, ...]
    """The model's own order, which `weights` follows."""
    listed: tuple[str, ...]
    """Who was on the list the book was chosen from, by the update's own record: those a model
    scored, or those of the list a strategy file names. Empty where the record names nobody."""
    known_us: int | None
    """The moment, in microseconds, the book's day is read at; None where no record holds it."""
    weights: NDArray[np.float64]
    """The book's weights, zero for a name the model does not cover."""
    names: Mapping[str, str]
    """Each listing's name as the update's own positions print it."""
    sectors: Mapping[str, str]
    """Each listing's Sector on that day; empty where none is held of it."""
    uncovered: Mapping[str, float]
    """The weight of each held listing the model does not cover: it has no Sector there, or no
    return for a session up to this day."""
    covered: float
    """The part of the book's weight the model covers."""
    model: Any
    """The day's risk model, which the risk desk's front weighs a book under."""
    variances: NDArray[np.float64]
    """What the model says of each listing alone: the variance of its return in one session."""
    study_task: str | None
    """The saved study the update goes on from, which `study_record` reads."""
    decided: date
    """The session at whose close the book was chosen. The model stands at an earlier one where the
    returns up to this day are not all held."""
    factors: str | None = None
    """The catalog of the factors the book was made with, by its hash; None where no record of the
    book's own holds it."""
    both_lists: bool = False
    """Whether the model is fitted on the list a strategy file names and the workspace's own
    together, for a list of few companies has too few of an industry."""


@dataclass(frozen=True, slots=True)
class FundDays:
    """What a dollar in a fund came to on each session of the fund's own exchange."""

    sessions: tuple[date, ...]
    worth: NDArray[np.float64]
    """At each session's open, dividends put back in; NaN on one without a price."""


@dataclass(frozen=True, slots=True)
class PriceHistory:
    """`price_history(listings, through)`: what a dollar came to, from the first price held."""

    sessions: tuple[date, ...]
    """The sessions of the listings' own exchange."""
    worth: NDArray[np.float64]
    """One row a session and one column a listing: a dollar's worth at the session's open, its
    dividends put back in; NaN where the listing has no price."""
    index: NDArray[np.float64]
    """The same of the fund that holds the S&P 500, SPY; NaN where it has no price, and
    throughout where none is held."""
    calendar: NDArray[np.datetime64] | None = None
    """The exchange's sessions, including any without a price."""
    fund: FundDays | None = None
    """The same fund on its own exchange's sessions, some of which are none of `sessions`; None
    where none is held."""


@dataclass(frozen=True, slots=True)
class DayRanks:
    """`day_ranks(day, listings, known_us, factors)`: where each of a list's names stood on each
    factor of a catalog at a day's close, as known at a moment."""

    listings: tuple[str, ...]
    factors: tuple[str, ...]
    ranks: NDArray[np.float64]
    """One row a listing and one column a factor, from 0 to 1 inside the name's Sector."""


@dataclass(frozen=True, slots=True)
class StudyRecord:
    """`study_record(task)`: what a study's model expected of its book, and what came."""

    sessions: tuple[date, ...]
    expected: NDArray[np.float64]
    """The volatility the model gave the book for each session's holding."""
    came: NDArray[np.float64]
    """The book's return over that holding, after costs."""


@dataclass(frozen=True, slots=True, order=True)
class ModelOrigin:
    """The model named for a score and the last day it could have read about."""

    knowledge_ends: date
    model: str

    def wire(self) -> dict[str, str]:
        """The two fields saved in a table card."""
        return {"model": self.model, "knowledge_ends": self.knowledge_ends.isoformat()}

    @classmethod
    def read(cls, fields: Mapping[str, str]) -> ModelOrigin:
        """Read the two fields of a declaration or a saved card."""
        return cls(date.fromisoformat(fields["knowledge_ends"]), fields["model"])


@dataclass(frozen=True, slots=True)
class TableColumn:
    """One column of a table, and what its card says of it."""

    values: NDArray[Any]
    known: int | None = 0
    """Sessions after the row's day before its value was known; None where it is not said."""
    spans: int = 0
    """How many sessions an outcome runs over."""
    hides: tuple[str, ...] = ()
    """What misleads in it, by the word that says so."""
    made_by: ModelOrigin | None = None
    whole_precision: int | None = None
    """Precision of a scale-zero decimal column kept exactly, including its missing rows."""
    in_shares: float | None = None
    """The power of a later split its values stand in: 1 for a price in today's shares, -1 for a
    count of shares, 0 where no later split changes them; None where nothing shows it."""
    stopped: NDArray[np.float64] | None = None
    """Of a return ahead, for the rows without one because the prices of their share stop first,
    what it would be had that share lost everything, less the market where it is; NaN elsewhere."""

    @property
    def number(self) -> bool:
        """Whether it holds numbers."""
        return self.whole_precision is not None or self.values.dtype.kind in "fiub"


@dataclass(frozen=True, slots=True)
class TableRows:
    """`table_rows(source)`: the rows a table begins from."""

    columns: Mapping[str, TableColumn] | None
    """None for a table whose rows are gone: `steps` makes them again."""
    sessions: NDArray[np.datetime64]
    """Every session of the exchange from a month and more before the first row's day, where what
    the row returned began, to today's, or to the last row's."""
    steps: Mapping[str, Any]
    """What makes it: `from`, a SELECT or a file, and `do`, every step since."""
    through: str | None
    """The newest day a price was held of when it was read; None of a file."""
    name: str | None = None
    """The name it is kept under; None of a statement or a file."""
    notes: tuple[str, ...] = ()
    by_the_price_traded: str | None = None
    """Its statement with a floor on `close` put on the price as it was traded that day, where that
    alone leaves no later split a say in which rows it has."""
    listing_matches: Mapping[str, tuple[str, ...]] | None = None
    """Listing keys for each symbol the caller asked to resolve."""
    market_advanced: bool = False
    """A saved market table predates a later market admission."""
    market_from_seq: int | None = None
    """The earliest save of any market rows reused in this table."""


@dataclass(frozen=True, slots=True)
class TablePriceInspection:
    """Raw close, traded volume and recorded actions on a single exchange calendar."""

    listings: tuple[str | None, ...]
    close: NDArray[np.float64]
    volume: NDArray[np.float64]
    actions: NDArray[np.bool_] | None
    """True where an active corporate action applies, None without an action record."""


@dataclass(frozen=True, slots=True)
class TableDataCase:
    """A current data case or a dated exclusion that applies to the table's scope."""

    symbol: str
    first: date
    last: date
    reason: str
    kind: Literal["open", "set_aside"]
    case_token: str | None = None


@dataclass(frozen=True, slots=True)
class TableBars:
    """`table_bars(...)`: each share's days as the prices hold them, a row a session and a column a
    name, NaN where one has no price."""

    returns: NDArray[np.float64]
    traded: NDArray[np.float64]
    """The money traded."""
    market: NDArray[np.float64]
    """SPY's return, a number a session."""
    at: int
    """The row of the first day asked for: the rows before it are days before."""
    priced: NDArray[np.bool_] | None = None
    """Whether a close stands, including a listing's first close with no return yet."""
    sessions: NDArray[np.datetime64] | None = None
    """The exchange calendar used for the requested price coverage."""
    through: str | None = None
    """The last session in the requested window with a market close."""
    market_exits: Mapping[str, date] | None = None
    """Stored delisting dates by listing identity, when those identities were requested."""
    worth: NDArray[np.float64] | None = None
    """Closing levels with dividends by listing identity, NaN where a close is absent."""
    ends: NDArray[np.int64] | None = None
    """For each name whose prices stop the row of its last one, -1 for any other, and after them
    the last row the market has a price on; None where none stops."""
    inspection: TablePriceInspection | None = None
    coverage: Callable[[Sequence[str], date, date, int], TableBars] | None = None
    """Read coverage from the same held listing prices, retaining its own calendar bounds."""


@dataclass(frozen=True, slots=True)
class FactorDay:
    """One of `table_factors(days)`: where each name stood on each factor held here at a close."""

    day: date
    names: tuple[str, ...]
    ranks: NDArray[np.float64]
    """One row a name and one column a factor, from 0 to 1 inside the name's Sector."""


@dataclass(frozen=True, slots=True)
class TableKept:
    """`keep_table(...)`: what became of a table's rows."""

    kept: Literal["ALWAYS", "SEVEN_DAYS", "NOT_KEPT"]
    """`NOT_KEPT`: the disk is nearly full."""
    moved: bool | None
    """Whether the same steps gave other rows than when it was last made; None where nothing of
    that time is left to compare."""


@dataclass(frozen=True, slots=True)
class Course:
    """`courses(names)`: one thing asked for by name, and what a dollar in it came to, a row a
    session: at each close, or, with the book or a strategy among the names, at each open, since
    that is when it trades. Every one of an ask is on the same clock."""

    name: str
    """As the front knows it: `NVDA`, `SPY`, `book`, `strategy:<name>`, `sector:<name>` or a
    file's path."""
    kind: Literal["SHARE", "INDEX", "BOOK", "STRATEGY", "SECTOR", "FILE"]
    title: str
    """Its name in the language asked."""
    clock: Literal["CLOSE", "OPEN"]
    sessions: NDArray[np.datetime64]
    """From its first price to its last, every session of the market between them."""
    worth: NDArray[np.float64]
    """A dollar's worth with its dividends put back in, a column for each company of a Sector and
    one for anything else; NaN where one has no price."""
    index: NDArray[np.float64]
    """The same of SPY over the same sessions; NaN on one it has no price for."""
    price: NDArray[np.float64] | None = None
    """A share's price in today's shares then, its dividends left out."""
    traded: NDArray[np.float64] | None = None
    """The money traded in it, in dollars."""
    sector: str | None = None
    """A share's industry."""
    lived: date | None = None
    """The first day a strategy was held for real; its days before are a replay."""
    cost: str | None = None
    """What a strategy's days bear, in basis points a side. Two books of one strategy may differ."""
    members: tuple[str, ...] = ()
    """A Sector's companies by symbol, a column of `worth` each."""
    listing: str | None = None
    """The listing a share's or the index's prices are of. It stays where the symbol changes."""
    market: date | None = None
    """The market's last session here. A share that stopped trading ends before it."""
    listed: bool = True
    """Whether an index list here holds a share; of one that none holds no Sector is known."""
    todays_members: bool = False
    """Whether a strategy was tested on its list as it is today, read back over the past."""
    judged: bool = False
    """Whether a strategy's days are those its own judge gave its one verdict on."""
    open_to: date | None = None
    """The last day it is read to, where the latest year stays closed until a strategy is put to
    work: beside a file that was judged and is not at work, or a curve somebody hands over. None
    where every day held is read."""
    own: Mapping[str, Any] | None = None
    """How a person's own file was read, where it is one: its column, step, days and what was left
    out."""

    @property
    def by_day(self) -> bool:
        """Whether it has a row a session; a person's file may have one a week or a month."""
        return self.own is None or self.own["a_row_is"] == "DAY"

    def known(self) -> NDArray[np.bool_]:
        """The sessions it has a price on, of a Sector one of its companies."""
        return np.asarray(np.isfinite(self.worth).any(axis=1))

    def path(self, first: int, last: int) -> NDArray[np.float64]:
        """What a dollar put in at one row came to by each row to another; NaN on a session with no
        price, and on all of them where nothing has one at both ends. In a Sector it is put in its
        companies in equal parts, those with a price at both ends, and left: one with no price on a
        session between stands at its last."""
        span = self.worth[first : last + 1]
        span = span[:, np.isfinite(span[[0, -1]]).all(axis=0)]
        priced = np.isfinite(span)
        rows = np.arange(len(span))[:, None]
        held = np.maximum.accumulate(np.where(priced, rows, 0), axis=0)
        came = np.full(len(span), np.nan)
        seen = priced.any(axis=1)
        stood = np.take_along_axis(span, held, axis=0) / span[:1]
        came[seen] = stood[seen].mean(axis=1)
        return came

    def daily(self) -> NDArray[np.float64]:
        """Each session's return, a Sector's its companies' plain mean; NaN where nothing has a
        price on it and on the session before."""
        came = self.worth[1:] / self.worth[:-1] - 1.0
        known = np.isfinite(came)
        total = np.where(known, came, 0.0).sum(axis=1)
        whole = known.any(axis=1)
        found = np.full(len(came), np.nan)
        return np.divide(total, known.sum(axis=1), out=found, where=whole)

    def without(self, symbol: str) -> Course | None:
        """A Sector with one of its companies left out; None where no other is in it."""
        kept = [at for at, one in enumerate(self.members) if one != symbol]
        if not kept:
            return None
        members = tuple(self.members[at] for at in kept)
        return replace(self, worth=self.worth[:, kept], members=members)

    def on(self, sessions: NDArray[np.datetime64]) -> Course:
        """The same over some of its sessions."""
        _, rows, _ = np.intersect1d(self.sessions, sessions, return_indices=True)
        return replace(
            self,
            sessions=self.sessions[rows],
            worth=self.worth[rows],
            index=self.index[rows],
            price=None if self.price is None else self.price[rows],
            traded=None if self.traded is None else self.traded[rows],
        )


@dataclass(frozen=True, slots=True)
class OwnDays:
    """One course out of a person's own file, on the exchange's sessions."""

    sessions: NDArray[np.datetime64]
    """From its first day to its last, every session between them."""
    worth: NDArray[np.float64]
    """What a dollar in it came to; NaN on a session it has no row for."""
    price: NDArray[np.float64] | None
    traded: NDArray[np.float64] | None
    read: Mapping[str, Any]
    """How it was read (`Course.own`)."""


def courses_through(found: Sequence[Course], since: str | None, until: str) -> tuple[Course, ...]:
    """Keep the original trading clocks and only sessions through the requested day."""
    newest = max(one.sessions[-1] for one in found).item()
    end = np.datetime64(validate_until(until, since, newest), "D")
    kept = tuple(one.on(one.sessions[one.sessions <= end]) for one in found)
    if not all(len(one.sessions) for one in kept):
        raise NotHeld("analysis.no_day_in_common")
    return kept


@dataclass(frozen=True, slots=True)
class Forecast:
    """One of `said_ranges(of)`: the range a return was said to end in, and how surely. It is
    counted from the said day's close, so a split or a dividend before it settles moves nothing."""

    of: str
    """What it is of: a listing, or a Sector as the front knows it."""
    name: str
    """The name it went by that day: `NVDA`, `SPY` or `sector:<name>`."""
    said: date
    """The session at whose close it was said."""
    settles: date
    """The session at whose close it is marked."""
    sessions: int
    low: float
    high: float
    chance: float
    """How often such a range is meant to hold."""
    method: str
    """The way it was worked out, by the name its tool gives it."""


@dataclass(frozen=True, slots=True)
class Together:
    """Several courses over the sessions every one of them has a return for (`together`)."""

    opens: bool
    """Whether a return runs from open to open, or from close to close."""
    starts: NDArray[np.datetime64]
    """The session each return counts from, the last before its own."""
    sessions: NDArray[np.datetime64]
    returns: NDArray[np.float64]
    """One row a session and one column a course, in the order asked."""
    places: NDArray[np.int64]
    """Where each session stands among all that any of them has."""
    apart: float = 1.0
    """How many sessions a return runs over: more than one where a person's file has a row a week
    or a month, and the others are told over its rows (`by_rows`)."""

    @property
    def spanned(self) -> int:
        """How many sessions the returns run over in all."""
        return round(len(self.sessions) * self.apart)

    def rows_of(self, sessions: int) -> int:
        """How many returns run over so many sessions."""
        return max(1, round(sessions / self.apart))

    @property
    def left_out(self) -> int:
        """How many sessions between the first and the last one of them has no return for."""
        return int(self.places[-1] - self.places[0]) + 1 - len(self.places)

    def after(self, day: str | None) -> Together:
        """Those since the close of a day, or since the first open after it; all with no day.

        Raises:
            NotHeld: No such day, none after it, or fewer than `LEAST`.
        """
        kept = self
        if day is not None:
            try:
                asked = np.datetime64(date.fromisoformat(day))
            except ValueError as error:
                raise NotHeld("analysis.day_invalid", asked=day) from error
            begins = self.sessions
            if self.opens or self.apart > 1.0:
                begins = self.starts + np.timedelta64(0 if self.opens else CLOSED, "D")
            kept = self._rows(begins > asked)
            if not len(kept.sessions):
                raise NotHeld("analysis.no_close_since", asked=day)
        if (has := kept.spanned) < LEAST:
            raise NotHeld("analysis.too_few_days", has=has, needs=LEAST)
        return kept

    def hides(self, found: Sequence[Course], since: str | None) -> list[tuple[str, dict[str, Any]]]:
        """What these days and the things themselves hide from a reader: the key of a tool's word
        for it, and what fills its places."""
        hidden: list[tuple[str, dict[str, Any]]] = []
        begun, ended = self.starts[0], self.sessions[-1]
        if since is not None:
            near = np.timedelta64(CLOSED if self.opens else 0, "D")
            if begun - np.datetime64(date.fromisoformat(since)) > near:
                hidden.append(("shorter", {"asked": since, "day": str(begun)}))
        if late := further(found, ended):
            hidden.append(("late", {"day": str(ended), **late}))
        if closed := [one.open_to for one in found if one.open_to is not None]:
            hidden.append(("closed", {"day": str(min(closed))}))
        if self.left_out:
            hidden.append(("left_out", {"days": self.left_out}))
        if any(one.kind == "SECTOR" for one in found):
            hidden.append(("todays_list", {}))
        for one in found:
            if one.kind in {"BOOK", "STRATEGY"}:
                whose = {"title": one.title, "bps": one.cost}
                lived = {} if one.lived is None else {"day": str(one.lived)}
                hidden.append(("lived" if lived else "replayed", whose | lived))
                if one.todays_members:
                    hidden.append(("todays_members", {"title": one.title}))
        return hidden

    def last(self, count: int) -> Together:
        """The last so many of them."""
        return self._rows(slice(-count, None))

    def _rows(self, rows: Any) -> Together:
        return replace(
            self,
            starts=self.starts[rows],
            sessions=self.sessions[rows],
            returns=self.returns[rows],
            places=self.places[rows],
        )


def further(found: Sequence[Course], ended: np.datetime64) -> dict[str, str]:
    """Which of these have prices after the last day they are told over, each with its own last day;
    empty where none has."""
    late = [f"{one.title} ({one.sessions[-1]})" for one in found if one.sessions[-1] > ended]
    return {"further": ", ".join(late)} if late else {}


def together(found: Sequence[Course]) -> Together:
    """The returns of several courses on the same sessions, each from the session before it. A
    session one of them has no price for takes its own return and the next one with it, so no
    return ever spans two sessions.

    Raises:
        NotHeld: There is no session all of them have a return for.
    """
    every = reduce(np.union1d, [one.sessions for one in found])
    table = np.full((len(every), len(found)), np.nan)
    for column, one in enumerate(found):
        at = np.searchsorted(every, one.sessions)
        priced = np.isfinite(one.worth)
        whole = (np.diff(at) == 1) & (priced[1:] & priced[:-1]).any(axis=1)
        table[at[1:][whole], column] = one.daily()[whole]
    places = np.flatnonzero(np.isfinite(table).all(axis=1))
    if not len(places):
        raise NotHeld("analysis.no_day_in_common")
    opens = found[0].clock == "OPEN"
    return Together(opens, every[places - 1], every[places], table[places], places)


def by_rows(found: Sequence[Course]) -> Together:
    """Several courses over the rows of the person's files among them that have fewer than one a
    session: each is held from one such row to the next, as the record itself was read. What
    happened between two rows is seen of none.

    Raises:
        NotHeld: There are no two rows in a run that all of them have a price on.
    """
    coarse = [one for one in found if not one.by_day]
    rows = reduce(np.intersect1d, [one.sessions[one.known()] for one in coarse])
    priced = np.ones(len(rows), dtype=np.bool_)
    for one in found:
        priced &= np.isin(rows, one.sessions[one.known()])
    ends = np.flatnonzero(priced[1:] & priced[:-1]) + 1
    if not len(ends):
        raise NotHeld("analysis.no_day_in_common")
    table = np.empty((len(ends), len(found)))
    for column, one in enumerate(found):
        at = np.searchsorted(one.sessions, rows[priced])
        came = [one.path(int(a), int(b))[-1] - 1.0 for a, b in pairwise(at)]
        table[:, column] = np.asarray(came)[np.cumsum(priced)[ends] - 2]
    starts, sessions = rows[ends - 1], rows[ends]
    clock = coarse[0].sessions
    over = np.searchsorted(clock, sessions) - np.searchsorted(clock, starts)
    whole = np.isfinite(table).all(axis=1)
    if not whole.any():
        raise NotHeld("analysis.no_day_in_common")
    return Together(
        False, starts[whole], sessions[whole], table[whole], ends[whole], float(over[whole].mean())
    )


@dataclass(frozen=True, slots=True)
class AtWork:
    """One strategy at work beside others (`BookNow.at_work`)."""

    strategy: str
    package: str
    day: date | None = None
    """The session its newest delivered positions are for; None before its first."""
    holdings: int | None = None
    waits: str = ""
    """What its next day waits for, or why its day cannot be read, in words."""


@dataclass(frozen=True, slots=True)
class BookNow:
    """`book_now()`: the latest delivered holdings of the workspace or its running strategy."""

    day: date
    """The session the positions are for."""
    task: str
    """The dated update that published them."""
    weights: Mapping[str, float]
    """Each holding's weight by its ticker, the largest first."""
    strategy: str = ""
    in_use: bool = True
    position_basis: Literal["CONDITIONAL_ESTIMATE", "OBSERVED_RESEARCH_ENTRY"] | None = None
    readback_operation: Literal["RESEARCH_UPDATE_READBACK", "PORTFOLIO_UPDATE_READBACK"] | None = (
        None
    )
    other_running: tuple[tuple[str, str], ...] = ()
    stopped_on: date | None = None
    has_settled: bool = False
    delivery_notes: tuple[str, ...] = ()
    at_work: tuple[AtWork, ...] = ()
    """With several strategies at work, each of them, the one that has run longest first."""


@dataclass(frozen=True, slots=True)
class Filing:
    """`last_filings(ticker)`: one filing the workspace holds."""

    form: str
    public: date
    """The day it was public."""
    period: date | None
    """The end of the period it reports on."""
    title: str


__all__ = [
    "LEAST",
    "AtWork",
    "BookDay",
    "BookNow",
    "Course",
    "DayRanks",
    "Filing",
    "Forecast",
    "FundDays",
    "MarketQuote",
    "NotHeld",
    "OwnDays",
    "PriceHistory",
    "StudyRecord",
    "Together",
    "by_rows",
    "further",
    "together",
]
