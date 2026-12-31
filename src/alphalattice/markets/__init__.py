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
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, Literal, get_args
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

type Reach = Literal["asked about", "compared", "held"]
"""How far the product goes with a market: each step holds the ones before it."""

type DayEnd = Literal["exchange_close", "midnight"]
type PriceBasis = Literal["split_adjusted", "unadjusted", "as_traded", "indicative", "vendor_chain"]
type SessionCount = Literal["annual_sessions", "year_sessions"]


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
    prices: PriceBasis
    page: str
    suffixes: tuple[str, ...] = ()
    instrument_type: str | None = None
    zero_volume_missing: bool = False
    half_day_before_auction: bool = False
    """Whether its close of a session that ends early was found to come from before the closing
    auction, when it was compared with the exchange's own."""

    def matches(self, symbol: str) -> bool:
        """Whether this declaration admits the spelling for a source lookup."""
        return any(
            suffix and len(symbol) > len(suffix) and symbol.endswith(suffix)
            for suffix in (self.suffix, *self.suffixes)
        )


@dataclass(frozen=True, slots=True)
class Closures:
    """The weekdays an exchange said it is closed on in one year, for the years its calendar in the
    exchange_calendars package does not record yet; a year the package records is the package's."""

    year: int
    page: str
    """The exchange's own notice."""
    published: date
    days: tuple[date, ...]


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
    currency: str | None
    """The declared quote currency, or None where the source must name it per instrument."""
    quote_scale: float
    """How much of the currency a price of 1 is: a hundredth where prices are written in pence."""
    annual_sessions: int | None
    """What a daily figure is scaled to a year by."""
    year_sessions: int | None
    """One year of history, counted back in its sessions."""
    reference: str | None
    """The fund that stands for the market beside a share; None where none does."""
    sources: Mapping[str, Source]
    rules: Mapping[str, tuple[Rule, ...]]
    """Each rule in the order its values began."""
    reach: Reach
    day_ends: DayEnd = "exchange_close"
    sessions_why: str | None = None
    paper_capital: float | None = None
    """Native money at the start of a book that buys whole lots."""
    listing_terms: str | None = None
    """The exchange workbook a native list needs at each refresh."""
    closures: tuple[Closures, ...] = ()
    """The years announced since the calendar's package was made, the earliest first."""

    def session_count(self, name: SessionCount) -> int:
        """Return a proved count or name the market and the missing convention."""
        value = self.annual_sessions if name == "annual_sessions" else self.year_sessions
        if value is None:
            raise ValueError(f"market.rule_unknown: {self.id} {name}: {self.sessions_why}")
        return value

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
    said["sources"] = MappingProxyType(
        {
            one: Source(**{**its, "suffixes": tuple(its.get("suffixes", ()))})
            for one, its in said["sources"].items()
        }
    )
    said["rules"] = MappingProxyType(
        {
            one: tuple(
                Rule(**{**row, "since": row["since"] and date.fromisoformat(row["since"])})
                for row in rows
            )
            for one, rows in said["rules"].items()
        }
    )
    said["closures"] = tuple(
        Closures(
            row["year"],
            row["page"],
            date.fromisoformat(row["published"]),
            tuple(map(date.fromisoformat, row["days"])),
        )
        for row in said.get("closures", ())
    )
    market = Market(**said)
    rules = [(one, row) for one, rows in market.rules.items() for row in rows]
    wrong = {
        "id": market.id != path.stem or market.mics[:1] != (market.id,),
        "name": set(market.name) != {"en", "zh-CN"} or not all(market.name.values()),
        "currency": (
            market.reach != "asked about"
            if market.currency is None
            else re.fullmatch("[A-Z]{3}", market.currency) is None
        ),
        "quote_scale": not market.quote_scale > 0,
        "paper_capital": market.paper_capital is not None and not market.paper_capital > 0,
        "listing_terms": market.listing_terms is not None
        and (
            urlsplit(market.listing_terms).scheme != "https"
            or not urlsplit(market.listing_terms).hostname
        ),
        "day_ends": market.day_ends not in get_args(DayEnd.__value__),
        "sources": not market.sources
        or any(
            source.prices not in get_args(PriceBasis.__value__)
            for source in market.sources.values()
        ),
        "reach": market.reach not in get_args(Reach.__value__),
        "closures": any(
            urlsplit(row.page).scheme != "https"
            or not row.days
            or list(row.days) != sorted({*row.days})
            or any(day.year != row.year or day.weekday() > 4 for day in row.days)
            for row in market.closures
        ),
    } | {f"rules.{one}": not row.page or (row.value is None) != bool(row.why) for one, row in rules}
    for field in get_args(SessionCount.__value__):
        value = getattr(market, field)
        wrong[field] = (
            market.reach != "asked about" or not market.sessions_why
            if value is None
            else not 0 < value <= 366
        )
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

_VENUE_SYMBOL = re.compile(r"[A-Z0-9][A-Z0-9.=-]{0,23}")


def asked_market(symbol: str) -> Market | None:
    """A declared source route for this spelling, still subject to its chart's metadata."""
    if _VENUE_SYMBOL.fullmatch(symbol):
        for mic, of in MARKETS.items():
            source = of.sources.get("yfinance")
            if mic == of.id and source and source.matches(symbol):
                return of
    return None


def market_of_names(symbols: Collection[str]) -> Market:
    """Require one declared market, with one conflicting symbol of each on a mixed list."""
    seen: dict[str, tuple[Market, str]] = {}
    for symbol in sorted(symbols):
        venue = asked_market(symbol) or market(None)
        seen.setdefault(venue.id, (venue, symbol))
    if len(seen) > 1:
        evidence = ", ".join(f"{symbol} ({venue.id})" for venue, symbol in seen.values())
        raise ValueError(f"market.several: {evidence}")
    return next((venue for venue, _ in seen.values()), market(None))


def holding_market(venue: Market) -> Market:
    """A prepared list is admitted only where the exchange declares held execution."""
    if venue.reach != "held":
        raise ValueError(f"market.list_not_held: {venue.id} can be {venue.reach}")
    return venue


def market_file(venue: Market) -> Path:
    """The installed file whose declaration supplied this market."""
    return Path(__file__).with_name(f"{venue.id}.json")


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


__all__: Final = [
    "MARKETS",
    "Closures",
    "DayEnd",
    "Market",
    "PriceBasis",
    "Rule",
    "SessionCount",
    "Source",
    "asked_market",
    "declared_markets",
    "market",
]
