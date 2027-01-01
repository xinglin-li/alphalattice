"""Dated fund membership and the companies that have left a named list, in `price`.

A named list's filings bring prices the workspace's own do not reach, each under a listing no other
read takes. Once some stand here, market_past.sql says which of them are pieces of which company,
as a strategy's judge takes them.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.member_days import (
    FILED,
    MEMBERS_WERE_PUBLIC,
    MemberAsked,
)
from alphalattice.foundation.data_layer.root import schema_text, statements
from alphalattice.kernel import storage
from alphalattice.markets import market

_NUMBERED: Final = r"\.([A-Z]{2}[A-Z0-9]{9}[0-9]|[0-9-]{20}/.+)$"
"""What `company` adds to a symbol another company has today: the earlier one's number, or the
filing that names it where it has none."""


SHARED_NASDAQ_FILINGS: Final = "filing-source/NASDAQ-100"
"""The name of the checked QQQ source held once in the Host's universe log."""
RENEWED_ISINS: Final = {
    "US8125781026": "US81181C1045",
    "BMG5876H1051": "US5738741041",
    "GB00BZ09BD16": "US0494681010",
    "US5128071082": "US5128073062",
    "US4385161066": "US4385162056",
    "CA8849038085": "CA8849038812",
}
"""The ISIN that a company of these lists came under, by the one it had: a split or a new home
gives it another while it stays. Each pair was read by both names, since a symbol can pass on."""
_TEST_ON_REPORT_DAYS: Final = (
    "On such a day a test would know already who leaves later: test on the reports' own days, each"
    " quarter's end."
)
_NAMES_SAID: Final = 90
"""How many names that left a note tells, all of them for the reports that ship."""
_NEAR: Final = timedelta(days=5)
"""How long after a quarter's last session its last day can come."""
_DAYS_SAID: Final = 12
"""How many days a note names, so that an answer never drops it for its length."""


def _filings(con: Any) -> list[dict[str, Any]]:
    """The filings of the shared source as they are laid here, the earliest first. Each security
    carries the `symbol` of the last report that has it, under which its prices stand today."""
    (records,) = storage.first(
        con.execute(
            "SELECT list(spec ORDER BY version) FROM log.definition"
            " WHERE family = 'universe' AND name = ? AND version > 1",
            [SHARED_NASDAQ_FILINGS],
        )
    )
    filings = sorted(map(json.loads, records or ()), key=lambda spec: str(spec["report_day"]))
    last = {key: _as_filed(source) for spec in filings for key, source in _positions(spec).items()}
    for spec in filings:
        for key, source in _positions(spec).items():
            source["symbol"] = last[key]
    return filings


def _renamed(filings: list[dict[str, Any]], days: Collection[str]) -> list[str]:
    """What is said of the companies that a report of one of these days has under another symbol
    than today's."""
    until: dict[tuple[str, str], str] = {}
    shown = set()
    for spec in filings:
        for source in _held(spec):
            if (was := _as_filed(source)) != (now := source["symbol"]):
                until[now, was] = spec["report_day"]
                if spec["report_day"] in days:
                    shown.add((now, was))
    told = ", ".join(f"{now} was {was} up to {until[now, was]}" for now, was in sorted(shown))
    return [f"A symbol is the one a company's prices stand under today: {told}."] if told else []


def filed_stays(con: Any) -> tuple[list[date], list[dict[str, Any]], list[str]]:
    """The days of the filed reports, one row for each stay of a company in them, from the first
    report that has it to the first that has it no more, and what is said of their symbols."""
    filings = _filings(con)
    days = [date.fromisoformat(spec["report_day"]) for spec in filings]
    ended: list[dict[str, Any]] = []
    open_stays: dict[str, dict[str, Any]] = {}
    for day, spec in zip(days, filings, strict=True):
        held = _positions(spec)
        for key in open_stays.keys() - held.keys():
            ended.append(open_stays.pop(key) | {"until": day})
        for key, source in held.items():
            since = open_stays[key]["since"] if key in open_stays else day
            named = {"symbol": source["symbol"], "name": source["issuer"]}
            open_stays[key] = {"list": FILED, "since": since, "until": None, **named}
    stays = [*ended, *open_stays.values()]
    return days, stays, _renamed(filings, {spec["report_day"] for spec in filings})


def filed_days(con: Any, symbols: Collection[str]) -> dict[str, list[date]]:
    """The report days on which each of these symbols was filed as in the list."""
    found: dict[str, list[date]] = {}
    for spec in _filings(con):
        for source in _held(spec):
            if (symbol := source["symbol"]) in symbols:
                found.setdefault(symbol, []).append(date.fromisoformat(spec["report_day"]))
    return found


def filed_members(con: Any, asked: MemberAsked) -> tuple[list[dict[str, Any]], list[str]]:
    """The rows and the notes of the filed list: as observed around each day asked, as published
    by its close, or what changed over a span. Each filing is read once, whatever the days."""
    filings = _filings(con)
    schedules = {date.fromisoformat(spec["report_day"]): spec for spec in filings}
    if not schedules:
        raise not_held(
            "No fund filing of this list is laid here yet. The first question of it by"
            " `alphalattice data ask` lays them"
        )
    if asked.span is not None:
        return _dated_changes(schedules, sorted(schedules), *asked.span)
    told = [_on_a_day(filings, schedules, day, asked.basis) for day in asked.days]
    if not any(one.rows for one in told):
        raise not_held(" ".join(dict.fromkeys(note for one in told for note in one.notes)))
    rows = [row for one in told for row in one.rows]
    notes = told[0].notes if len(told) == 1 else _notes_of_days(asked, told, schedules)
    renamed = _renamed(filings, {str(row["filed_on"]) for row in rows})
    return rows, [_priced(rows, filings), *renamed, *notes]


def _priced(rows: list[dict[str, Any]], filings: list[dict[str, Any]]) -> str:
    """That every row has its price, with the names a price source may hold nothing of any more:
    whoever looks for one of them elsewhere finds none and leaves it out."""
    last = filings[-1]
    still = {source["symbol"] for source in _held(last)}
    asked = {row["symbol"] for row in rows}
    gone = sorted(asked - still)
    said = (
        "Every row has a price, filed_usd_per_share: what a share was worth on the day in filed_on,"
        " also of a company that has left the market since and of which a price source may have"
        " nothing."
    )
    if not gone:
        return said
    more = f" and {len(gone) - _NAMES_SAID} more" if len(gone) > _NAMES_SAID else ""
    return (
        f"{said} {len(gone)} of these {len(asked)} are no longer in the last report, of"
        f" {last['report_day']}: {', '.join(gone[:_NAMES_SAID])}{more}."
    )


@dataclass(frozen=True)
class _DayTold:
    """One day's rows with what is said of them alone: how many names two filings disagree on, and
    whether the last filing stands in for a later day."""

    day: date
    rows: list[dict[str, Any]]
    notes: list[str]
    unsure: int = 0
    stands_in: bool = False
    same_as: date | None = None


def _on_a_day(
    filings: list[dict[str, Any]], schedules: dict[date, dict[str, Any]], day: date, basis: str
) -> _DayTold:
    days = sorted(schedules)
    first_source = f"First observed schedule: {_schedule(schedules[days[0]])}."
    known = max(
        (spec for spec in filings if spec["first_session"] <= day.isoformat()),
        key=lambda spec: (spec["known_us"], spec["accession"]),
        default=None,
    )
    public = (
        f"Last schedule public by the {day} close: {_schedule(known)}."
        if known
        else f"No schedule was public by the {day} close. {first_source}"
    )
    if basis == "known":
        if known is None:
            return _DayTold(day, [], [public])
        reported = date.fromisoformat(known["report_day"])
        rows = [_member_row(one, day, reported, None, basis, known) for one in _held(known)]
        return _DayTold(day, rows, [public, first_source])

    early = max((one for one in days if one <= day), default=None)
    late = min((one for one in days if one >= day), default=None)
    if late is not None and day < late <= day + _NEAR and _no_session_between(day, late):
        spec = schedules[late]
        rows = [_member_row(one, day, late, None, basis, spec) for one in _held(spec)]
        same = f"No session lies between {day} and {late}: the holdings are {_schedule(spec)}."
        told = [same, MEMBERS_WERE_PUBLIC, public, first_source]
        return _DayTold(day, rows, told, same_as=late)
    if early is None:
        outside = f"Nasdaq-100 membership on {day} is outside the observed history."
        return _DayTold(day, [], [f"{outside} {first_source}"])

    before = schedules[early]
    if late is None:
        rows = [_member_row(one, day, early, None, basis, before) for one in _held(before)]
        stand_in = (
            f"The last observed QQQ holdings are a stand-in for {day}: {_schedule(before)}. "
            "There is no later schedule held to confirm that date."
        )
        told = [stand_in, MEMBERS_WERE_PUBLIC, public, first_source]
        return _DayTold(day, rows, told, stands_in=True)
    after = schedules[late]
    held = _positions(before)
    steady = held.keys() & _positions(after).keys()
    rows = [_member_row(held[key], day, early, None, basis, before) for key in sorted(steady)]
    if early == late:
        observed = f"Observed QQQ holdings: {_schedule(before)}."
        return _DayTold(day, rows, [observed, MEMBERS_WERE_PUBLIC, public, first_source])
    notes = [
        f"The rows occur in both QQQ schedules: {_schedule(before)} and {_schedule(after)}."
        f" {_TEST_ON_REPORT_DAYS}",
        public,
        first_source,
    ]
    changes = _changes(before, after, day)
    for change in ("joined", "left"):
        names = [f"{row['name']} ({row['symbol']})" for row in changes if row["change"] == change]
        if names:
            notes.append(f"Observed {change} between {early} and {late}: {', '.join(names)}.")
    return _DayTold(day, rows, notes, unsure=len(changes))


def _no_session_between(day: date, late: date) -> bool:
    """Whether nothing was traded after a day up to a later one, so that what was held at the end
    of the later is what was held at that day's close."""
    from alphalattice.capabilities.data.market_days import session_after  # lazy: the calendar

    return session_after(market(None), day) > late


def _notes_of_days(
    asked: MemberAsked, told: list[_DayTold], schedules: dict[date, dict[str, Any]]
) -> list[str]:
    """What is said of several days at once: which filing each row is of, and every day of which
    something is not known."""
    days = sorted(schedules)
    empty = [str(one.day) for one in told if not one.rows]
    unsure = [f"{one.day} ({one.unsure})" for one in told if one.unsure]
    later = [str(one.day) for one in told if one.stands_in]
    same = [f"{one.day} ({one.same_as})" for one in told if one.same_as]
    by_close = "Each day has the last schedule public by its close."
    around = (
        "filed_on is the day of the schedule a row is from, and public_on the day it was"
        f" published. {MEMBERS_WERE_PUBLIC}"
    )
    return [
        by_close if asked.basis == "known" else around,
        *(
            [
                "These days have the schedule of the day beside them, with no session between:"
                f" {_some(same)}."
            ]
            if same
            else []
        ),
        *(
            [
                "Between two schedules only the names in both are told. Those that joined or left"
                " between them are not in the rows, since the day they did is not filed, for these"
                f" days, with how many: {_some(unsure)}. {_TEST_ON_REPORT_DAYS}"
            ]
            if unsure
            else []
        ),
        *(
            [
                f"Not known, and so without a row: {_some(empty)}. The first schedule is of"
                f" {days[0]}, public {schedules[days[0]]['public_day']}."
            ]
            if empty
            else []
        ),
        *(
            [f"After the last schedule, of {days[-1]}, its holdings stand in for {_some(later)}."]
            if later
            else []
        ),
    ]


def _some(days: list[str]) -> str:
    """Days in words, no more than an answer has room for."""
    rest = f" and {len(days) - _DAYS_SAID} more" if len(days) > _DAYS_SAID else ""
    return ", ".join(days[:_DAYS_SAID]) + rest


def not_held(why: str) -> DataError:
    return DataError(why, code="experience.no_member_history")


def _dated_changes(
    schedules: dict[date, Any], days: list[date], first: date, last: date
) -> tuple[list[dict[str, Any]], list[str]]:
    rows: list[dict[str, Any]] = []
    notes = (
        [f"First observed schedule: {_schedule(schedules[days[0]])}."] if first < days[0] else []
    )
    for early, late in pairwise(days):
        if first <= late <= last:
            before, after = schedules[early], schedules[late]
            notes.append(f"Observed changes between {_schedule(before)} and {_schedule(after)}.")
            rows.extend(_changes(before, after, late))
    if not rows and not notes:
        notes.append("There are no observed changes with a later schedule day in this span.")
    return rows, notes


def _schedule(spec: dict[str, Any]) -> str:
    return (
        f"{spec['report_day']} (public {spec['public_day']}, {spec['form']} "
        f"{spec['accession']}, {spec['filing_url']})"
    )


def _as_filed(source: dict[str, str]) -> str:
    return source.get("as_filed_ticker") or source["ticker"]


def _held(spec: dict[str, Any]) -> Iterable[dict[str, str]]:
    return _positions(spec).values()


def _positions(spec: dict[str, Any]) -> dict[str, dict[str, str]]:
    """A report's positions by what links them to another report: the last ISIN of each company."""
    # Securities without a published ISIN cannot be linked across two schedules.
    return {
        RENEWED_ISINS.get(isin := source.get("isin", ""), isin)
        or f"{spec['accession']}/{key}": source
        for key, source in ((one["source_key"], one["source"]) for one in spec["positions"])
    }


def _member_row(
    source: dict[str, str],
    day: date,
    since: date,
    until: date | None,
    basis: str,
    filing: dict[str, Any],
) -> dict[str, Any]:
    shares = Decimal(raw_shares) if (raw_shares := source.get("filed_shares")) else None
    value = Decimal(raw_value) if (raw_value := source.get("filed_value_usd")) else None
    return {
        "list": "NASDAQ100",
        "symbol": source["symbol"],
        "name": source["issuer"],
        "since": since,
        "until": until,
        "day": day,
        "change": None,
        "basis": basis,
        "filed_on": date.fromisoformat(filing["report_day"]),
        "public_on": date.fromisoformat(filing["public_day"]),
        "filed_shares": shares,
        "filed_value_usd": value,
        "filed_usd_per_share": (
            (value / shares).quantize(Decimal("0.00000001"))
            if shares is not None and shares > 0 and value is not None
            else None
        ),
    }


def _changes(before: dict[str, Any], after: dict[str, Any], day: date) -> list[dict[str, Any]]:
    early, late = (date.fromisoformat(spec["report_day"]) for spec in (before, after))
    prior, later = _positions(before), _positions(after)
    return [
        _member_row(positions[key], day, early, late, "observed", filing) | {"change": change}
        for change, positions, other, filing in (
            ("joined", later, prior, after),
            ("left", prior, later, before),
        )
        for key in sorted(positions.keys() - other.keys())
    ]


def older_prices(con: Any) -> bool:
    """Whether a named list has brought prices from before the workspace's own."""
    asked = "SELECT count(*) FROM log.definition_lineage WHERE family = 'filing_price_receipt'"
    return bool(storage.first(con.execute(asked))[0])


def known_until(cutoff_us: int | None) -> str:
    """The moment what the log says of the market is read as known at, for the views to name."""
    moment = sys.maxsize if cutoff_us is None else cutoff_us
    return f"CREATE MACRO known_until() AS CAST({moment} AS BIGINT)"


def past_statements(con: Any) -> Iterator[str]:
    """What takes the place of the market's plain pieces where older prices stand."""
    if older_prices(con):
        yield from statements(schema_text("market_past.sql"))


def older_pieces(con: Any) -> dict[str, list[tuple[list[str], date | None]]]:
    """Each symbol of `price` that older prices stand under, with its older pieces, the newest
    first: the ids the market's readers take for the listing that holds it, and the day from which
    `price` shows a newer piece in its place (none where no newer one has a day)."""
    symbols, listings, ends = storage.first(
        con.execute(
            "SELECT list(symbol), list(held), list(before) FROM (SELECT m.symbol, m.before,"
            " list(DISTINCT a.symbol ORDER BY a.symbol) AS held FROM market_piece m"
            " JOIN market_alias a ON a.listing_id = m.listing_id AND NOT a.shown"
            " WHERE NOT m.own GROUP BY m.symbol, m.listing_id, m.before"
            " ORDER BY m.symbol, m.before DESC NULLS FIRST, held)"
        )
    )
    found: dict[str, list[tuple[list[str], date | None]]] = {}
    for symbol, held, before in zip(symbols or (), listings or (), ends or (), strict=True):
        found.setdefault(symbol, []).append((held, before))
    return found


def bore_before(
    con: Any, asked: Collection[str], *, prices: bool = False
) -> tuple[list[str], list[str]]:
    """The companies `price` calls by one of these symbols, or by one and a number beside it, and of
    each of those the days it bore the symbol alone: a question by it reads only today's bearer.
    A question over `prices` is told of one that has none here, as one whose prices did not pass."""
    told = con.execute(
        "SELECT list(symbol), list(first_day), list(last_day), list(plain) FROM (SELECT symbol,"
        " first_day, last_day, regexp_replace(symbol, $1, '') AS plain FROM company"
        " WHERE plain IN (SELECT unnest($2)) OR symbol IN (SELECT unnest($2)) ORDER BY symbol)",
        [_NUMBERED, [*asked]],
    )
    held, *days, plain = (one or [] for one in storage.first(told))
    said = [
        f"{was} was another company's symbol from {first} to {last}: its rows are {symbol}'s."
        for symbol, first, last, was in zip(held, *days, plain, strict=True)
        if symbol != was and was in asked
    ]
    return held, said + [
        f"No price of {symbol} stands here: `alphalattice data fetch {symbol}` says why."
        for symbol, first in zip(held, days[0], strict=True)
        if prices and first is None
    ]


__all__ = ["bore_before", "known_until", "older_pieces", "older_prices", "past_statements"]
