"""The markets this release knows, each one file, and the one reader of them.

A market is `<id>.json`: its calendar and zone, the currency its prices are written in and their
scale, the sessions of its year, the fund that stands for it, how each source writes its symbols and
what that source's prices are, its lot, band, settlement and fees, each with the day it began and
its official page, and how far the product goes with it. Whoever needs one of these asks `market`
with the exchange's code of the listing or the list in hand; nothing else names a calendar, a zone
or that fund, so the next market is a file.

A rule nobody proved is null with why, and what needs it is refused by name. A sealed definition
holds the values it was made with and never this file's: a file that changes moves no seal.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, Literal, get_args
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

type Reach = Literal["asked about", "compared", "held"]
"""How far the product goes with a market: each step holds the ones before it."""


@dataclass(frozen=True, slots=True)
class Rule:
    """What a market asks of a trade from a day on; the value is None where nobody proved it."""

    value: float | None
    since: date | None
    """The day it began; None where it held before every day here."""
    page: str
    """The official page it was read on."""
    why: str | None = None
    """Why there is no value."""


@dataclass(frozen=True, slots=True)
class Source:
    """How a source of prices writes a market's symbols, and what its prices are."""

    suffix: str
    """What it adds to every symbol of the market."""
    class_mark: str
    """What it writes between a symbol and its share class."""
    prices: Literal["split_adjusted", "unadjusted"]
    page: str


@dataclass(frozen=True, slots=True)
class Market:
    """One market, as its file declares it."""

    id: str
    """The ISO 10383 code of its main exchange, or ours where a market is no exchange."""
    name: Mapping[str, str]
    """By language."""
    mics: tuple[str, ...]
    """Every exchange code of its listings, its own first: they share one calendar."""
    calendar: str
    """Its calendar's code in the exchange_calendars package."""
    zone: ZoneInfo
    """Where its day is counted."""
    currency: str
    quote_scale: float
    """How much of the currency a price of 1 is: a hundredth where prices are written in pence."""
    annual_sessions: int
    """What a daily figure is scaled to a year by."""
    year_sessions: int
    """One year of history, counted back in its sessions."""
    reference: str | None
    """The fund that stands for the market beside a share; None where none does."""
    sources: Mapping[str, Source]
    rules: Mapping[str, tuple[Rule, ...]]
    """Each rule in the order its values began."""
    reach: Reach

    def rule(self, name: str, on: date) -> float:
        """What a rule is on a day.

        Args:
            name: One of `rules`.
            on: The day asked about.

        Returns:
            Its value then.

        Raises:
            ValueError: `market.rule_unknown`, naming the market, the rule and why: nobody proved
                it, or it began later.
        """
        held = [one for one in self.rules.get(name, ()) if one.since is None or one.since <= on]
        if held and held[-1].value is not None:
            return held[-1].value
        why = held[-1].why if held else f"it says nothing of {name} on {on}"
        raise ValueError(f"market.rule_unknown: {self.id} {name}: {why}")


def _market(path: Path) -> tuple[Market, bool]:
    """One file, read and checked, and whether it is the market of a listing that names none."""
    said: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    unnamed = said.pop("of_the_unnamed", False)
    said["zone"] = ZoneInfo(said["zone"])
    said["mics"] = tuple(said["mics"])
    said["name"] = MappingProxyType(said["name"])
    said["sources"] = MappingProxyType({one: Source(**its) for one, its in said["sources"].items()})
    said["rules"] = MappingProxyType(
        {
            one: tuple(
                Rule(**{**row, "since": row["since"] and date.fromisoformat(row["since"])})
                for row in rows
            )
            for one, rows in said["rules"].items()
        }
    )
    market = Market(**said)
    rules = [(one, row) for one, rows in market.rules.items() for row in rows]
    wrong = {
        "id": market.id != path.stem or market.mics[:1] != (market.id,),
        "name": set(market.name) != {"en", "zh-CN"} or not all(market.name.values()),
        "currency": re.fullmatch("[A-Z]{3}", market.currency) is None,
        "quote_scale": not market.quote_scale > 0,
        "annual_sessions": not 0 < market.annual_sessions <= 366,
        "year_sessions": not 0 < market.year_sessions <= 366,
        "sources": not market.sources,
        "reach": market.reach not in get_args(Reach.__value__),
    } | {f"rules.{one}": not row.page or (row.value is None) != bool(row.why) for one, row in rules}
    if named := [field for field, bad in wrong.items() if bad]:
        raise ValueError(f"does not hold in {', '.join(named)}")
    return market, bool(unnamed)


def declared_markets(folder: Path) -> tuple[Mapping[str, Market], Market]:
    """Every market a folder declares, by each of its exchange codes, and the one of a listing that
    names none.

    Raises:
        ValueError: A file does not read, lacks a field or breaks its form, or two name one
            exchange; the file and the field are named.
    """
    found: dict[str, Market] = {}
    unnamed = []
    for path in sorted(one for one in folder.iterdir() if one.suffix == ".json"):
        try:
            market, of_the_unnamed = _market(path)
            if taken := found.keys() & set(market.mics):
                raise ValueError(f"names {', '.join(sorted(taken))}, which another file has")
        except (KeyError, TypeError, ValueError, ZoneInfoNotFoundError) as error:
            raise ValueError(f"The market's file {path.name} is refused: {error}") from error
        found |= dict.fromkeys(market.mics, market)
        unnamed += [market] * of_the_unnamed
    if len(unnamed) != 1:
        raise ValueError("One market's file, and one alone, says of_the_unnamed")
    return MappingProxyType(found), unnamed[0]


MARKETS, _OF_THE_UNNAMED = declared_markets(Path(__file__).parent)
"""The markets of this release, by exchange code."""


def market(mic: str | None) -> Market:
    """The market of a listing or a list, by its exchange's code.

    Args:
        mic: The ISO 10383 code, as `world.market` has it; None for a listing written before
            listings named their market.

    Returns:
        Its declaration.

    Raises:
        ValueError: `market.undeclared`, naming the code: this release has no file for it.
    """
    if mic is None:
        return _OF_THE_UNNAMED
    if (found := MARKETS.get(mic)) is None:
        raise ValueError(f"market.undeclared: {mic}")
    return found


__all__: Final = ["MARKETS", "Market", "Rule", "Source", "declared_markets", "market"]
