"""What a source brought, as the one form of its kind has it.

A source hands over rows in the few columns its kind has (`DataSource.row`). Here they fill the
forms of `observation_forms`: a price fills `external_price`, and a split or a dividend told with it
a form of its own; a series that says what it counts fills `macro_release`. Whose rows they were is
from then on one column of theirs. A series that says no unit fills no form and keeps its own
columns.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final
from zoneinfo import ZoneInfo

from alphalattice.foundation.data_layer.observation_forms import (
    MarketSessions,
    Refused,
    checked_rows,
    public_from,
    subject_of,
)
from alphalattice.kernel import storage
from alphalattice.protocols.plugin_contract.data_source import DataSource

if TYPE_CHECKING:
    import pyarrow as pa

PRICE: Final = "external_price"
SPLIT: Final = "external_split"
DIVIDEND: Final = "external_dividend"
SERIES: Final = "macro_release"
_PRICES: Final = ("open", "high", "low", "close", "volume")
_SAID: Final = {
    "public_after_read": "its day had not closed, or it was not public, when it was read",
    "no_session": "its market was closed that day",
    "bar_not_a_day": "only a day's bar is taken: its `bar` is another length, or its day has an "
    "hour; give a day's bars, each with the day alone",
    "key_twice": "it is given twice",
    "price_range": "its open and close are not between its low and its high, or one is no price",
    "macro_value": "its value is out of range, or its unit is none of the form's",
    "needs_currency": "its currency is no code in capitals, such as USD",
    "split_ratio_range": "a split is new shares for one old share, above 0",
    "dividend_amount": "a dividend is an amount a share, 0 or more",
    "time_zone_missing": "it says an hour and no zone; declare `zone`",
    "time_invalid": "its clock skipped that hour that day",
}
"""Why a form refuses a row, in the words of whoever wrote the source; else the rule's own name."""
_NAMES: Final = {
    "date": "day",
    "source_id": "name",
    "split_ratio": "split",
    "amount": "dividend",
    "actual": "value",
    "public_at": "public",
}
"""A form's column by the name a source's rows have it under."""


@dataclass(slots=True)
class Filled:
    """What one run's rows came to."""

    tables: dict[str, pa.Table] = field(default_factory=dict)
    """The rows of each form filled, by its name; empty for a kind no form describes."""
    refused: list[dict[str, Any]] = field(default_factory=list)
    """Each row left out: its `name` and `day`, what it `held` in the source's columns that the rule
    reads, the rule (`why`) and what it `says`."""
    without_value: int = 0
    """How many rows the source gave with no value in them."""

    def left_out(self) -> dict[str, Any]:
        """What an answer says of the rows that are not in it, each rule with its first row."""
        first: dict[str, dict[str, Any]] = {}
        for one in self.refused:
            first.setdefault(one["why"], one)
        counts = Counter(one["why"] for one in self.refused)
        told = [one | {"rows": counts[why]} for why, one in first.items()]
        return ({"refused": told} if told else {}) | (
            {"without_value": self.without_value} if self.without_value else {}
        )

    def faults(self) -> list[dict[str, Any]]:
        """The rows left out by a fault of the source's own: not one that lacks a value, nor one
        of a day still open when it was read."""
        return [
            one
            for one in self.refused
            if one["why"] != "public_after_read"
            and (one["why"] in _SAID or one["why"][:3] != "no_")
        ]


def fills_a_form(source: DataSource) -> bool:
    """Whether a form describes the source's kind of rows as it declares them."""
    return source.serves == "prices" or source.unit is not None or "unit" in source.columns


def filled(
    source: DataSource,
    provider: str,
    table: pa.Table,
    calendar: Any,
    *,
    read_at: datetime,
    run: str,
) -> Filled:
    """A run's rows in the forms of their kind.

    Args:
        source: What the source declares.
        provider: Its name.
        table: Its rows, as its child staged them (`source_child.staged_schema`).
        calendar: Its market's sessions; None for a series.
        read_at: When it was read.
        run: The run's id: the version of each row that names no release of its own.
    """
    found = Filled()
    if not fills_a_form(source):
        return found
    fill = _Fill(source, provider, table, calendar, read_at, run, found)
    fill.prices() if source.serves == "prices" else fill.series()
    return found


class _Fill:
    """One run's rows on their way into their forms."""

    def __init__(
        self,
        source: DataSource,
        provider: str,
        table: pa.Table,
        calendar: Any,
        read_at: datetime,
        run: str,
        found: Filled,
    ) -> None:
        self.source, self.provider, self.calendar = source, provider, calendar
        self.table, self.read_at, self.run, self.found = table, read_at, run, found
        self.market = "" if calendar is None else str(calendar.name)

    def prices(self) -> None:
        """Bars, and the splits and dividends told with them or apart."""
        import pyarrow.compute as pc  # lazy: a run's rows

        source, table, days = self.source, self.table, self.table.column("day")
        assert source.market is not None and source.prices_are and source.volume_is
        always_open = self.calendar is not None and self.calendar.weekmask == "1111111"
        each = "coin" if source.volume_is == "coins" or always_open else "share"
        money = {
            "unit": f"currency_per_{each}",
            "currency": pc.fill_null(table.column("currency"), source.market.currency),
        }
        closes = self._closes(days)
        at_close = self._each(days, lambda day: (closes.get(day), "market_close"))
        public = at_close if source.public_on == "close" else self._each(days, self._after)
        none, acted = pc.is_null(table.column("close")), {}
        for one in _PRICES:
            none = pc.and_(none, pc.is_null(table.column(one)))
        if source.actions != "none":  # 0 is how many sources write that nothing happened
            acted = {
                one: pc.not_equal(pc.fill_null(table.column(one), 0.0), 0.0)
                for one in ("split", "dividend")
            }
            none = pc.and_(none, pc.or_(*acted.values()))  # a day told for its action alone
        bar = {
            "bar": pc.fill_null(table.column("bar"), "1d"),
            "closed_at": at_close[0],
            "prices_are": source.prices_are,
            "volume_unit": source.volume_is,
            **{one: table.column(one) for one in _PRICES},
        }
        whole = pc.invert(none) if acted else None
        self._fill(PRICE, whole, money | bar, public)
        if not acted:
            return
        beside = "beside_actions" if source.actions == "apart" else "beside"
        split, dividend = table.column("split"), table.column("dividend")
        happened = pc.and_(acted["split"], pc.not_equal(pc.fill_null(split, 1.0), 1.0))
        self._fill(SPLIT, happened, {"unit": "ratio", "split_ratio": split}, public, beside)
        self._fill(DIVIDEND, acted["dividend"], money | {"amount": dividend}, public, beside)

    def series(self) -> None:
        """Values, each of the release that gave it; a row with none is counted and left."""
        import pyarrow.compute as pc  # lazy: a run's rows

        source, table = self.source, self.table
        value = pc.is_valid(table.column("value"))
        self.found.without_value = pc.sum(pc.invert(value)).as_py() or 0
        said: dict[str, Any] = {"actual": table.column("value")}
        for one, always in (("unit", source.unit), ("currency", source.currency)):
            told = table.column(one)
            said[one] = told if always is None else pc.fill_null(told, always)
        if source.public_on == "field":  # each release of a day is a version of its own
            released = table.column("public")
            public = self._each(released, self._from)
            at = pc.fill_null(pc.cast(public[0], "string"), "")  # its moment, however it is written
            said["revision"] = pc.binary_join_element_wise(at, self.run, "@")
        else:
            public = self._each(table.column("day"), self._after)
        self._fill(SERIES, value, said, public)

    # ---- when a value was public ----

    def _closes(self, days: Any) -> dict[date, datetime]:
        """The moment each of these days closed on the source's market."""
        import pyarrow.compute as pc  # lazy: a run's rows

        if not len(days):
            return {}
        span = pc.min_max(days).as_py()
        closes = self.calendar.closes.loc[str(span["min"]) : str(span["max"])]
        return {day.date(): at.to_pydatetime() for day, at in closes.items()}

    def _after(self, day: date) -> tuple[datetime | None, str]:
        """A value public so many days after its own."""
        assert isinstance(self.source.public_on, int)
        return self._from(str(day + timedelta(days=self.source.public_on)))

    def _from(self, said: str) -> tuple[datetime | None, str]:
        """A value public when its source says; a word that breaks a rule gives it as the basis."""
        zone = self.source.zone if self.calendar is None else str(self.calendar.tz)
        try:
            return public_from(said, self.read_at, None if zone is None else ZoneInfo(zone))
        except ValueError as error:
            return None, str(error)

    def _each(
        self, column: Any, of: Callable[[Any], tuple[datetime | None, str]]
    ) -> tuple[Any, Any]:
        """`of` once for each different value of a column, back at every row of it."""
        import pyarrow as pa  # lazy: a run's rows

        coded = pa.chunked_array(column).combine_chunks().dictionary_encode()
        found = [of(one) for one in _values(coded.dictionary)]
        moments = pa.array([at for at, _ in found], pa.timestamp("us", "UTC"))
        bases = pa.array([basis for _, basis in found], pa.string())
        return moments.take(coded.indices), pa.DictionaryArray.from_arrays(coded.indices, bases)

    # ---- the form ----

    def _fill(
        self,
        form: str,
        which: Any,
        columns: Mapping[str, Any],
        public: tuple[Any, Any],
        beside: str = "beside",
    ) -> None:
        """Hand the rows `which` says, or all, to one form, and keep what it takes and refuses."""
        import pyarrow as pa  # lazy: a run's rows
        import pyarrow.compute as pc  # lazy: as above

        table = self.table
        where = self.market or self.provider
        coded = table.column("name").combine_chunks().dictionary_encode()
        ids = [str(subject_of(where, name)) for name in _values(coded.dictionary)]
        said = {
            "subject_id": pa.DictionaryArray.from_arrays(coded.indices, pa.array(ids, pa.string())),
            "date": table.column("day"),
            "source_id": table.column("name"),
            "market": self.market or None,
            "public_at": public[0],
            "public_basis": public[1],
            "provider": self.provider,
            "fetched_at": pa.scalar(self.read_at, pa.timestamp("us", "UTC")),
            "revision": self.run,
            "beside": table.column(beside),
            **columns,
        }
        always = {k: one for k, one in said.items() if isinstance(one, str | pa.Scalar)}
        whole = pa.table({k: one for k, one in said.items() if one is not None and k not in always})
        whole = whole if which is None else whole.filter(which)
        if not whole.num_rows:
            return
        first = pa.repeat(pa.scalar(0, pa.int8()), whole.num_rows)
        for name, one in always.items():  # said once, whatever the rows
            whole = whole.append_column(
                name, pa.DictionaryArray.from_arrays(first, pa.array([one]))
            )
        sessions = None
        if self.calendar is not None:
            sessions = MarketSessions(self.market, list(self._closes(whole.column("date"))))
        with storage.memory() as connection:
            stands, refused = checked_rows(connection, form, whole, sessions=sessions)
        if stands.num_rows:
            self.found.tables[form] = stands
        came = table if which is None or not refused else table.take(pc.indices_nonzero(which))
        self.found.refused += [self._told(one, whole, came) for one in refused]

    def _told(self, refused: Refused, whole: pa.Table, came: pa.Table) -> dict[str, Any]:
        """A refused row by its name and day, with what it held in the source's own columns as it
        `came`, or where it said nothing as it was read (`whole`)."""
        row, own = (
            {name: _values(one[name].slice(refused.row, 1))[0] for name in one.column_names}
            for one in (whole, came)
        )
        basis = row["public_basis"]  # a time that could not be read stands there by its fault
        why, reads = (basis, ("public_at",)) if basis in _SAID else (refused.why, refused.columns)
        ours = [_NAMES.get(one, one) for one in reads]
        part = {name for one in (*self.source.parts(), None) for name in self.source.row(one)}
        return {
            "name": row["source_id"],
            "day": str(row["date"]),
            "held": {
                self.source.columns.get(name) or name: _plain(
                    row.get(one) if own.get(name) is None else own[name]
                )
                for one, name in zip(reads, ours, strict=True)
                if name in part and name not in ("name", "day")
            },
            "why": why,
            "says": _SAID.get(why, why.replace("_", " ")),
        }


def _values(column: Any) -> list[Any]:
    """A short column's values, NaN where a number is missing."""
    listed: list[Any] = column.to_numpy(zero_copy_only=False).tolist()
    return listed


def _plain(value: Any) -> Any:
    if value != value:  # NaN alone is not equal to itself
        return None
    return str(value) if isinstance(value, date) else value


__all__ = ["DIVIDEND", "PRICE", "SERIES", "SPLIT", "Filled", "filled", "fills_a_form"]
