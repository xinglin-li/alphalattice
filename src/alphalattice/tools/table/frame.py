"""The table every block takes and gives, and the card it carries.

A row is a share on a session. A column says when its value was known, counted in sessions after
the row's own close, and how many sessions it runs over. What is known after the row can be the
outcome of a question and never what drives it; a column whose form does not say when it was known
is `None` there, and can be described and no more. So is every column of a table where nothing
says when its rows were chosen, since a later day may have chosen them: `known` of its `day` and
its `symbol` says that of the rows.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

from alphalattice.protocols.plugin_contract.readers import ModelOrigin, NotHeld
from alphalattice.protocols.plugin_contract.readers import TableColumn as Column

type Array = NDArray[Any]
type Panel = NDArray[np.float64]
"""Values by session, the oldest first, and by name."""

NAME: Final = "symbol"
DAY: Final = "day"
BY_A_FILE: Final = "told_by_file"
"""Said of a file's own column, whose day of being known a question may tell."""
OF_A_FILE: Final = "of_a_file"
"""Said of one made from such a column, whose day follows from it."""
LIST_FROM: Final = 30
"""The fewest names that are read as a list: five groups of six on one day."""


class Shape(StrEnum):
    """What a table is of, which decides what its rows are set beside."""

    ONE = "ONE"
    """One share: a day is set beside its other days."""
    SEVERAL = "SEVERAL"
    """A few: each beside the others, on the days they share."""
    LIST = "LIST"
    """Many: each name beside the others of its day."""


@dataclass(frozen=True)
class Table:
    """Rows of shares by session, in the order of their days and then their names."""

    columns: Mapping[str, Column]
    sessions: Array
    """Every session of the exchange from its first day to its last, whether or not a row is."""
    names: Array
    """Each name once, in order."""
    places: tuple[Array, Array]
    """Each row's session and its name, by their place in the two."""
    calendar: Array
    """The exchange's sessions from its first day on, as far as they were given."""
    dropped: Mapping[str, int] = field(default_factory=dict)
    """Rows left out on the way, by the reason."""

    @property
    def shape(self) -> Shape:
        """What it is of, by how many names it holds."""
        if len(self.names) == 1:
            return Shape.ONE
        return Shape.LIST if len(self.names) >= LIST_FROM else Shape.SEVERAL

    @property
    def rows(self) -> int:
        """How many rows it has."""
        return len(self.columns[DAY].values)

    def column(self, name: str) -> Column:
        """A column by its name, refused with the nearest where there is none."""
        if name not in self.columns:
            raise NotHeld("table.column_unknown", asked=name, columns=sorted(self.columns))
        return self.columns[name]

    def known(self, name: str) -> int | None:
        """How many sessions after its row's close a column's value was known, and the row chosen;
        None where nothing says it of either."""
        latest = 0
        for one in (DAY, NAME, name):
            known = self.column(one).known
            if known is None:
                return None
            latest = max(latest, known)
        return latest

    def made_by(self, names: Sequence[str]) -> ModelOrigin | None:
        """The latest declared knowledge date among inputs and the keys choosing the rows."""
        origins = (self.column(name).made_by for name in (*names, DAY, NAME))
        return max((one for one in origins if one is not None), default=None)

    def driver(self, name: str) -> Column:
        """A column that may drive: known at the close of its own row."""
        found, known = self.column(name), self.known(name)
        if known is None:
            raise NotHeld("table.driver_unsaid", asked=name)
        if known > 0:
            raise NotHeld("table.driver_known_later", asked=name, sessions=known)
        return found

    def outcome(self, name: str) -> Column:
        """A column that is a return ahead."""
        found = self.column(name)
        if not found.spans:
            raise NotHeld("table.no_outcome", asked=name)
        return found

    def stopped(self, name: str) -> Panel | None:
        """Where a return ahead is missing because the prices of the share stop first, what it
        would be had the share lost everything, by session and name, and NaN elsewhere; None where
        no row of it is, or a kept table did not say."""
        stopped = self.column(name).stopped
        if stopped is None or not np.isfinite(stopped).any():
            return None
        found: Panel = np.full((len(self.sessions), len(self.names)), np.nan)
        found[self.places] = stopped
        return found

    def panel(self, name: str) -> Panel:
        """A column of numbers by session and name, NaN where no row stands."""
        found: Panel = np.full((len(self.sessions), len(self.names)), np.nan)
        found[self.places] = self.column(name).values
        return found

    def labels(self, name: str) -> NDArray[np.int64]:
        """A column of words by session and name, each word as its place in their order; -1 where
        no row stands or none is given."""
        return self.labelled(name)[0]

    def labelled(self, name: str) -> tuple[NDArray[np.int64], Array]:
        """The word codes and the labels they name."""
        values = self.column(name).values
        told = np.array([one is not None and one != "" for one in values], dtype=bool)
        found = np.full((len(self.sessions), len(self.names)), -1, dtype=np.int64)
        days, names = self.places
        labels, codes = np.unique(values[told].astype(str), return_inverse=True)
        found[days[told], names[told]] = codes
        return found, labels

    def with_panels(self, new: Mapping[str, tuple[Panel, Column]]) -> Table:
        """The same rows with new columns, each read from its panel and carded as given."""
        read = {
            name: replace(card, values=panel[self.places]) for name, (panel, card) in new.items()
        }
        return replace(self, columns={**self.columns, **read})


def table(columns: Mapping[str, Column], sessions: Array) -> Table:
    """A table of its rows in one order, refused where it is not a share on a session, or where
    two rows are of the same.

    Args:
        columns: Its columns, `symbol` and `day` among them.
        sessions: The exchange's sessions, over at least the days of the rows.
    """
    missing = [one for one in (NAME, DAY) if one not in columns]
    if missing:
        raise NotHeld("table.no_key", asked=missing[0], columns=sorted(columns))
    days = columns[DAY].values.astype("datetime64[D]")
    names = columns[NAME].values.astype(str)
    if not len(days):
        raise NotHeld("table.empty")
    dated, kept = ~np.isnat(days), np.isin(days, sessions)
    order = np.lexsort((names, days))
    order = order[kept[order]]
    if not len(order):
        raise NotHeld("table.empty")
    days, names = days[order], names[order]
    twice = (days[1:] == days[:-1]) & (names[1:] == names[:-1])
    if twice.any():
        at = int(np.argmax(twice))
        raise NotHeld("table.rows_twice", asked=str(names[at]), day=str(days[at]))
    read = {name: replace(one, values=one.values[order]) for name, one in columns.items()}
    read[DAY] = replace(read[DAY], values=days)
    read[NAME] = replace(read[NAME], values=names)
    span = sessions[(sessions >= days[0]) & (sessions <= days[-1])]
    left_out = {"not_a_session": int((dated & ~kept).sum()), "no_day": int((~dated).sum())}
    out = {reason: rows for reason, rows in left_out.items() if rows}
    held, own = np.unique(names, return_inverse=True)
    onward = sessions[sessions >= days[0]]
    return Table(read, span, held, (np.searchsorted(span, days), own), onward, out)


def hidden(found: Table, names: Sequence[str]) -> tuple[str, ...]:
    """What misleads in what is made of the columns named, each word once."""
    words = (word for name in names for word in found.column(name).hides)
    return tuple(dict.fromkeys(OF_A_FILE if word == BY_A_FILE else word for word in words))


__all__ = [
    "BY_A_FILE",
    "DAY",
    "LIST_FROM",
    "NAME",
    "OF_A_FILE",
    "Array",
    "Column",
    "Panel",
    "Shape",
    "Table",
    "hidden",
    "table",
]
