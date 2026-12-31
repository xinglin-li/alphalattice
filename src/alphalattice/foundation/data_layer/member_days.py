"""What a SELECT asks of `member`: a list on days it names, or who joined or left over a span.

A past day's list is not a table that stands: it is worked out from a fund's filings for the days
the statement names (`past_members`). So those days are read from its parse tree first, and a form
they cannot be read from is refused with the line that gives the list, ready to run. The view that
stands has none of `FILING_COLUMNS`, so a form that is overlooked here is refused by its columns.
"""

from __future__ import annotations

import calendar
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from types import MappingProxyType
from typing import Any, Final

from alphalattice.capabilities.data.enums import UniverseIndex
from alphalattice.capabilities.data.errors import DataError

FILED: Final = "NASDAQ100"
"""The list a fund's filings are held for; the others are known from their first day in a store."""
FILING_COLUMNS: Final = frozenset(
    {
        "day",
        "basis",
        "change",
        "filed_on",
        "public_on",
        "filed_shares",
        "filed_value_usd",
        "filed_usd_per_share",
    }
)
_OBSERVED: Final = "observed"
_KNOWN: Final = "known"
_LINE_DAYS: Final = 30
"""How many days a refusal's line names at most, so that its words are never cut."""
_AN_EXAMPLE: Final = (date.fromisoformat("2020-06-30"), date.fromisoformat("2020-09-30"))


@dataclass(frozen=True)
class MemberAsked:
    """One list: on each of `days`, or what changed over a `span`, or who left since a day."""

    index: str
    days: tuple[date, ...] = ()
    span: tuple[date, date] | None = None
    left_since: date | None = None
    basis: str = _OBSERVED
    by_share: bool = False
    """Whether it reads what the fund's holding was worth by the share."""
    standing: bool = False
    """Whether it reads the view by itself with no past day, as whoever looks at what it holds."""


def member_asked(
    nodes: Sequence[Mapping[str, Any]], named: Iterable[str], held: Mapping[str, Collection[str]]
) -> MemberAsked | None:
    """What a statement asks of past lists, from the nodes of its parse tree, the views it names
    and the columns each view holds; None where it reads the store's own roster as it stands."""
    views = set(named)
    if "member" not in views:
        return None
    reads = [one for one in nodes if one["type"] == "SELECT_NODE" and _reads_member(one)]
    dated = [_is_dated(one, held) for one in reads]
    if not any(dated):
        if len(reads) == 1 and views == {"member"}:
            index = _pinned(reads[0]).get("index") or ""
            return _left_since(reads[0]) or MemberAsked(index, standing=True)
        if named_in := [one for one in reads if "name" in _columns(one, held)]:
            raise _without_names(named_in[0])
        return None
    asked = {_asked(one) for one in reads}
    if views != {"member"} or not all(dated) or None in asked:
        raise _refused(nodes, reads, beside=views != {"member"})
    first, *others = [one for one in asked if one is not None]
    if any((one.index, one.basis) != (first.index, first.basis) for one in others) or (
        others and any(one.span for one in (first, *others))
    ):
        raise _refused(nodes, reads)
    days = tuple(sorted({day for one in (first, *others) for day in one.days}))
    by_share = any(one.by_share for one in (first, *others))
    return MemberAsked(first.index, days, first.span, basis=first.basis, by_share=by_share)


_LISTS: Final = frozenset(one.value for one in UniverseIndex)


def _offered(index: str | None) -> str:
    """The list a line offered to be run names: one that is registered, never a statement's text."""
    return index if index in _LISTS else FILED


def changes_line(first: date, last: date) -> str:
    """The question that tells who joined or left the filed list between two days."""
    return (
        'alphalattice data ask "SELECT day, symbol, name, change FROM member'
        f" WHERE list = '{FILED}' AND day BETWEEN '{first}' AND '{last}' ORDER BY day, symbol\""
    )


def worth_line(symbols: Iterable[str], days: Iterable[date]) -> str:
    """The question that tells what a share of each of these filed symbols was worth by the day."""
    names = ", ".join(f"'{one}'" for one in symbols)
    said = ", ".join(f"'{day}'" for day in days)
    return (
        'alphalattice data ask "SELECT day, symbol, filed_usd_per_share FROM member'
        f" WHERE list = '{FILED}' AND symbol IN ({names}) AND day IN ({said})"
        ' ORDER BY symbol, day"'
    )


def line_of(index: str | None, days: Iterable[date], *, known: bool = False) -> str:
    """The command that writes a list on each of these days to a file: as filed of the day, or as
    it was `known` by its close."""
    basis = f" AND basis = '{_KNOWN}'" if known else ""
    said = ", ".join(f"'{day}'" for day in days)
    return (
        'alphalattice data take "SELECT day, symbol, name, filed_shares, filed_value_usd,'
        " filed_usd_per_share, filed_on, public_on FROM member"
        f" WHERE list = '{_offered(index)}' AND day IN ({said}){basis} ORDER BY day, symbol\""
    )


def _without_names(select: Mapping[str, Any]) -> DataError:
    """The refusal of today's list asked with its companies' names, which another view holds."""
    index = _offered(_pinned(select).get("index"))
    return DataError(
        "`member` gives a name with a past day only. Today's list with its names is"
        ' `alphalattice data ask "SELECT symbol, name FROM member JOIN company USING (symbol)'
        f" WHERE list = '{index}' AND until IS NULL ORDER BY symbol\"`",
        code="experience.sql_refused",
    )


def _refused(
    nodes: Sequence[Mapping[str, Any]],
    reads: Sequence[Mapping[str, Any]],
    *,
    beside: bool = False,
) -> DataError:
    """The refusal of a form no days can be read from, with the line for the days it speaks of:
    those it pins or names, or each quarter's end between the two it names. No line is offered
    where the statement does not say of which basis its list is."""
    pinned = {day for one in reads for day in (_pinned(one).get("days") or ())}
    spoken = pinned or {day for one in nodes if (day := _literal_day(one)) is not None}
    if not pinned and len(spoken) == 2:
        spoken = {*_quarter_ends(min(spoken), max(spoken))} or spoken
    said = [_text(one) for one in nodes]  # also what a join's own condition compares with
    index = next((text for text in said if text in _LISTS), None)
    if (basis := _basis_of(nodes, reads)) is None:
        return DataError(
            "a past day's list is as filed of the day or as it was known by its close, and this"
            " statement leaves open which. Ask for one: basis = 'observed' or basis = 'known'",
            code="experience.sql_refused",
        )
    line = line_of(index, sorted(spoken or _AN_EXAMPLE)[:_LINE_DAYS], known=basis == _KNOWN)
    why = (
        "a past day's list is read alone: its symbols are that day's, and prices stand under"
        " today's"
        if beside
        else "a past day's list is read by its days, each named"
    )
    return DataError(
        f"{why}. `{line}` writes it to a file. day BETWEEN two dates, with the column"
        " `change`, tells who joined or left",
        code="experience.sql_refused",
    )


def _basis_of(nodes: Sequence[Mapping[str, Any]], reads: Sequence[Mapping[str, Any]]) -> str | None:
    """The one basis that every past list of a statement holds to, said or left to the usual one;
    None where they differ, or where anything but that it equals one of them is said of it."""
    bases, equal, shown = set(), 0, 0
    for select in reads:
        said = {
            _text(sides[1 - at])
            for condition in (select["where_clause"], *_join_conditions(select["from_table"]))
            for one in _conjuncts(condition)
            if one["type"] == "COMPARE_EQUAL"
            for sides in [_sides(one)]
            for at in (0, 1)
            if _column(sides[at]) == "basis"
        }
        equal += len(said)
        bases |= said or {_OBSERVED}
        parts = [select[key] for key in ("select_list", "group_expressions", "modifiers")]
        shown += sum(_column(one) == "basis" for one in _own(parts))
    spoken = sum(_column(one) == "basis" for one in nodes)
    if spoken != equal + shown or len(bases) != 1:
        return None
    (basis,) = bases
    return basis if basis in {_OBSERVED, _KNOWN} else None


def _join_conditions(source: Any) -> Iterator[Mapping[str, Any]]:
    if isinstance(source, Mapping) and source.get("type") == "JOIN":
        if source.get("condition") is not None:
            yield source["condition"]
        yield from _join_conditions(source.get("left"))
        yield from _join_conditions(source.get("right"))


def _tables(source: Any) -> Iterator[Mapping[str, Any]]:
    """The tables a FROM reads itself, through its joins and not inside its subqueries."""
    if not isinstance(source, Mapping):
        return
    if source.get("type") == "BASE_TABLE":
        yield source
    elif source.get("type") == "JOIN":
        yield from _tables(source.get("left"))
        yield from _tables(source.get("right"))


def _reads_member(select: Mapping[str, Any]) -> bool:
    return any(one["table_name"].lower() == "member" for one in _tables(select["from_table"]))


def _own(value: Any) -> Iterator[Mapping[str, Any]]:
    """The nodes of one SELECT without those of a SELECT inside it."""
    if isinstance(value, list):
        for one in value:
            yield from _own(one)
    elif isinstance(value, Mapping):
        if value.get("type") == "SELECT_NODE":
            return
        yield value
        for one in value.values():
            yield from _own(one)


def _columns(
    select: Mapping[str, Any], held: Mapping[str, Collection[str]] = MappingProxyType({})
) -> set[str]:
    """The columns of `member` one SELECT names: those that carry its name, and those that stand
    bare where no view beside it has them and nothing beside it but a view could."""
    tables = [*_tables(select["from_table"])]
    beside = [name for one in tables if (name := one["table_name"].lower()) != "member"]
    told = _only_tables(select["from_table"]) and held.keys() >= {*beside}
    others = {column for one in beside for column in held.get(one, ())}
    called = {
        (one.get("alias") or one["table_name"]).lower()
        for one in tables
        if one["table_name"].lower() == "member"
    }
    renamed = {one["alias"].lower() for one in select["select_list"] if one.get("alias")}
    read = set()
    for key, part in select.items():
        for one in _own(part) if key != "cte_map" else ():
            if names := one.get("column_names"):
                *before, column = (name.lower() for name in names)
                sorts_a_new_name = key == "modifiers" and column in renamed
                bare = told and not before and column not in others and not sorts_a_new_name
                if bare or (before and before[-1] in called):
                    read.add(column)
    return read


def _only_tables(source: Mapping[str, Any]) -> bool:
    if source.get("type") == "JOIN":
        return _only_tables(source["left"]) and _only_tables(source["right"])
    return source.get("type") == "BASE_TABLE"


def _is_dated(select: Mapping[str, Any], held: Mapping[str, Collection[str]]) -> bool:
    """Whether a SELECT over `member` reads what only a past day's list has, or looks for a past
    day of the filed list between the days the store saw a company come and go."""
    read = _columns(select, held)
    if read & FILING_COLUMNS:
        return True
    bounds = {_column(one) for one in _own(select["where_clause"])}
    return _pinned(select).get("index") == FILED and {"since", "until"} <= bounds


def _asked(select: Mapping[str, Any]) -> MemberAsked | None:
    """What a SELECT over `member` alone pins; None where it pins no list, or no day of it, or a
    span whose changes it does not say it wants."""
    if select["from_table"].get("type") != "BASE_TABLE":
        return None
    pins = _pinned(select)
    if (index := pins.get("index")) is None or (basis := pins["basis"]) is None:
        return None
    whole = any(one.get("class") == "STAR" for one in select["select_list"])
    by_share = whole or "filed_usd_per_share" in _columns(select)
    if days := pins.get("days"):
        return MemberAsked(index, days, basis=basis, by_share=by_share)
    span = pins.get("span")
    if span is None or basis != _OBSERVED or "change" not in _columns(select):
        return None
    return MemberAsked(index, span=span, by_share=by_share)


def _left_since(select: Mapping[str, Any]) -> MemberAsked | None:
    """Who left a list since a day, which a store tells from its first day of that list on."""
    if select["from_table"].get("type") != "BASE_TABLE":
        return None
    index = _pinned(select).get("index")
    for one in _conjuncts(select["where_clause"]):
        if one["type"] == "COMPARE_GREATERTHANOREQUALTO" and _column(one["left"]) == "until":
            day = _literal_day(one["right"])
            return MemberAsked(index, left_since=day) if index and day else None
    return None


def _pinned(select: Mapping[str, Any]) -> dict[str, Any]:
    """The list, the days or the span and the basis that every row of a SELECT must have."""
    found: dict[str, Any] = {"basis": _OBSERVED}
    lowest = highest = None
    for one in _conjuncts(select["where_clause"]):
        kind, sides = one["type"], _sides(one)
        column = _column(sides[0]) if sides else None
        if column is None and kind == "COMPARE_EQUAL":
            sides = sides[::-1]
            column = _column(sides[0])
        if column == "list" and kind == "COMPARE_EQUAL":
            found["index"] = _text(sides[1])
        elif column == "basis":
            said = _text(sides[1]) if kind == "COMPARE_EQUAL" else None
            found["basis"] = said if said in {_OBSERVED, _KNOWN} else None
        elif column == "day":
            days = [_literal_day(side) for side in sides[1:]]
            if None in days:
                continue
            if kind in {"COMPARE_EQUAL", "COMPARE_IN"}:
                found["days"] = tuple(sorted({day for day in days if day is not None}))
            elif kind == "COMPARE_BETWEEN":
                lowest, highest = days
            elif kind == "COMPARE_GREATERTHANOREQUALTO":
                (lowest,) = days
            elif kind == "COMPARE_LESSTHANOREQUALTO":
                (highest,) = days
    if lowest is not None and highest is not None and lowest <= highest:
        found["span"] = (lowest, highest)
    return found


def _conjuncts(condition: Mapping[str, Any] | None) -> Iterator[Mapping[str, Any]]:
    """The conditions a row must meet every one of."""
    if condition is None:
        return
    if condition["type"] == "CONJUNCTION_AND":
        for one in condition["children"]:
            yield from _conjuncts(one)
    else:
        yield condition


def _sides(one: Mapping[str, Any]) -> list[Any]:
    """What a comparison sets side by side, what it asks about first."""
    if one["type"] == "COMPARE_IN":
        return list(one.get("children") or ())
    if one["type"] == "COMPARE_BETWEEN":
        return [one["input"], one["lower"], one["upper"]]
    return [one["left"], one["right"]] if one.get("class") == "COMPARISON" else []


def _column(value: Mapping[str, Any] | None) -> str | None:
    names = (value or {}).get("column_names")
    return names[-1].lower() if names else None


def _text(value: Mapping[str, Any]) -> str | None:
    """A text as it is written, also one that is said to be a date."""
    while value.get("type") == "OPERATOR_CAST":
        value = value["child"]
    literal = value.get("literal") or {}
    return literal["text"] if literal.get("kind") == "STRING" else None


def _literal_day(value: Mapping[str, Any]) -> date | None:
    try:
        return date.fromisoformat(_text(value) or "")
    except ValueError:
        return None


def _quarter_ends(first: date, last: date) -> Iterator[date]:
    for year in range(first.year, last.year + 1):
        for month in range(3, 13, 3):
            day = date(year, month, calendar.monthrange(year, month)[1])
            if first <= day <= last:
                yield day


__all__ = [
    "FILED",
    "FILING_COLUMNS",
    "MemberAsked",
    "changes_line",
    "line_of",
    "member_asked",
    "worth_line",
]
