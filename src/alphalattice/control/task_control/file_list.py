"""The list a file's `universe` line names: the workspace's own, or one taken from it.

A line names one list, in one form:

    us-current-index-research    the workspace's own list
    index: SP500                 an index the store holds, by its name there
    industry: Technology         one industry, by its name there
    names:                       followed by 30 to 400 tickers written by hand
    largest: 200                 those most money was traded in over the 21 sessions before a day
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from alphalattice.markets import Market, market_of_names

OWN_LIST: Final = "us-current-index-research"
"""The workspace's own list."""
LEAST_NAMES: Final = 30
"""The fewest names a day's list may have: a ranking of fewer says nothing."""
MOST_NAMES: Final = 400
"""The most names a line holds."""
FORMS: Final = (
    f'"{OWN_LIST}", "index: SP500", "industry: Technology" or "largest: 200";'
    f" for a list by hand, write names: followed by {LEAST_NAMES} to {MOST_NAMES} tickers"
)
"""Each form, as a refusal shows it."""
_SHOWN: Final = 5
"""How many names written by hand a sentence says."""
_TICKER: Final = re.compile(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)?")
_HONG_KONG_TICKER: Final = re.compile(r"[0-9]{4,5}\.HK")


class Form(StrEnum):
    """How a line names its list."""

    INDEX = "index"
    INDUSTRY = "industry"
    NAMES = "names"
    LARGEST = "largest"


@dataclass(frozen=True, slots=True)
class FileList:
    """A list that is not the workspace's own, as a file names it."""

    form: Form
    value: str
    """What stands after the colon, in its one spelling."""

    @property
    def line(self) -> str:
        """The line in its one spelling, which is what the list is called."""
        return f"{self.form}: {self.value}"

    @property
    def shown(self) -> str:
        """The line as a sentence says it: many names by the first of them and how many they are."""
        if len(self.names) <= _SHOWN:
            return self.line
        return f"{self.form}: {', '.join(self.names[:_SHOWN])}, … ({len(self.names)})"

    @property
    def names(self) -> tuple[str, ...]:
        """The names written by hand."""
        return tuple(self.value.split(", ")) if self.form is Form.NAMES else ()

    @property
    def venue(self) -> Market | None:
        """The declared market for exchange-suffixed names, or the workspace's own."""
        if not any(_HONG_KONG_TICKER.fullmatch(name) for name in self.names):
            return None
        return market_of_names(self.names)

    @property
    def count(self) -> int:
        """How many of the largest."""
        return int(self.value) if self.form is Form.LARGEST else 0

    @property
    def chosen_today(self) -> bool:
        """Whether today's knowledge chose its names: a hand, or today's industries."""
        return self.form in {Form.NAMES, Form.INDUSTRY}


def read_list(line: str) -> FileList | None:
    """The list a line names; None for the workspace's own, and for a bare name of any other.

    Raises:
        ValueError: The line is of no form, with what is wrong in it.
    """
    form, colon, value = (part.strip() for part in line.partition(":"))
    if not colon:
        return None
    if form not in set(Form):
        raise ValueError(f"has no form called {form!r}: write {FORMS}")
    if not value or not value.isprintable():
        raise ValueError(f"names nothing after its colon: write {FORMS}")
    if form == Form.LARGEST:
        if not value.isdecimal() or int(value) < LEAST_NAMES:
            raise ValueError(f"asks for a whole number of names, {LEAST_NAMES} at least")
        value = str(int(value))
    elif form == Form.NAMES:
        value = ", ".join(_names(value))
    elif len(value) > 80 or "," in value:
        raise ValueError(f"names one {form}, and no more")
    found = FileList(Form(form), value)
    _ = found.venue
    return found


def _names(value: str) -> list[str]:
    """Names in their one order and spelling: BRK-B for a US share class, 0700.HK in Hong Kong."""
    names = sorted({_ticker(name.upper()) for name in re.split(r"[\s,]+", value) if name})
    if wrong := [
        name for name in names if not (_TICKER.fullmatch(name) or _HONG_KONG_TICKER.fullmatch(name))
    ]:
        raise ValueError(f"has {wrong[0]!r}, which is no ticker")
    if not LEAST_NAMES <= len(names) <= MOST_NAMES:
        raise ValueError(
            f"names {len(names)}: a list has {LEAST_NAMES} names at least, and a line"
            f" {MOST_NAMES} at most"
        )
    return names


def _ticker(name: str) -> str:
    """Keep an exchange suffix and normalize Hong Kong's leading zero to its quoted spelling."""
    if _HONG_KONG_TICKER.fullmatch(name):
        return f"{int(name.removesuffix('.HK')):04d}.HK"
    return name.replace(".", "-")


__all__ = ["FORMS", "LEAST_NAMES", "OWN_LIST", "FileList", "Form", "read_list"]
