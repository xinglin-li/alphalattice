"""Every payout a source lists stands, but one that it lists twice.

The library that reads the source drops one of two nearly equal payouts close together: it takes
the second for a slip of the list. So it also dropped a bond fund's second payout of December,
which is January's, paid early. `as_listed` sets its answer beside the source's own list, and the
payer's own rhythm decides (`told_twice`). A payout left out is named by the one it repeats, in
that one's record (`naming`), so an answer can say it (`named_in`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from itertools import pairwise
from typing import Any, Final, NamedTuple
from zoneinfo import ZoneInfo

import numpy as np

from .contracts import CorporateActionEvent

NEAR: Final = timedelta(days=17)
"""How close two payouts stand of which the library drops one."""
ALIKE: Final = 0.08
"""How far, of the first, the second's amount may lie from it for the same."""
APART: Final = timedelta(days=60)
"""A payer whose payouts before and after two such stand further off than this pays each quarter or
less often, so the second is the first told twice. Of the 464 payers of two stock lists and fifty
funds since December 2016 it finds 3, each a share that pays by the quarter or the half-year; the
library also dropped 116 payouts of 32 funds that pay by the month."""
OBSERVED: Final = "provider-observation"
_REPEATED: Final = f"{OBSERVED}; listed again "


class Repeat(NamedTuple):
    """A payout that is the one before it told again."""

    day: date
    amount: float


@dataclass
class Listed:
    """The payouts of one source answer, as it lists them itself."""

    paid: dict[date, float] = field(default_factory=dict)
    left: dict[date, float] = field(default_factory=dict)
    """What part of a price before each payout its adjusted close keeps for it."""

    def hear(self, document: Any) -> None:
        """Take the payouts of a daily chart; one that is no such chart holds none."""
        try:
            (answer,) = document["chart"]["result"]
            events = answer["events"]["dividends"].values()
            zone = ZoneInfo(answer["meta"]["exchangeTimezoneName"])
            days = [date_in(zone, one) for one in answer["timestamp"]]
            closes = answer["indicators"]["quote"][0]["close"]
            adjusted = answer["indicators"]["adjclose"][0]["adjclose"]
        except (KeyError, TypeError, ValueError, IndexError):
            return
        with np.errstate(divide="ignore", invalid="ignore"):  # a close of nought tells nothing
            kept = np.array(adjusted, float) / np.array(closes, float)
        place = {day: at for at, day in enumerate(days)}
        for one in events:
            at = place.get(day := date_in(zone, one["date"]))
            if at is None or not one["amount"]:
                continue
            before, since = (part[np.isfinite(part)] for part in (kept[:at], kept[at:]))
            self.paid[day] = float(one["amount"])
            # On the answer's first day there is no price before it to take anything off.
            self.left[day] = float(before[-1] / since[0]) if before.size and since.size else 1.0


def date_in(zone: ZoneInfo, moment: float) -> date:
    """The day of a moment, in seconds, where the exchange stands."""
    return datetime.fromtimestamp(moment, zone).date()


def close_pairs(paid: Mapping[date, float]) -> list[tuple[date, date]]:
    """Each payout with the next, where that comes within `NEAR` and is `ALIKE`."""
    return [
        (one, other)
        for one, other in pairwise(sorted(paid))
        if other - one <= NEAR and abs(paid[other] / paid[one] - 1.0) < ALIKE
    ]


def paid_in(actions: Iterable[CorporateActionEvent]) -> dict[date, float]:
    """The payouts among a listing's actions, by their days."""
    return {
        one.effective_date: one.cash_amount
        for one in actions
        if one.action_kind == "CASH_DIVIDEND" and one.cash_amount
    }


def told_twice(paid: Mapping[date, float]) -> dict[date, date]:
    """Each payout that is the one before it told again, with that one: both the payout before the
    two and the one after them are further off than `APART`. Where neither is known, as in a window
    of a few days, nothing is told twice."""
    found = {}
    for one, other in close_pairs(paid):
        away = [one - day for day in paid if day < one] + [
            day - other for day in paid if day > other
        ]
        if away and min(away) > APART:
            found[other] = one
    return found


def new_close_pair(
    found: Iterable[CorporateActionEvent], held: Iterable[CorporateActionEvent]
) -> bool:
    """Whether a few days' payouts hold one, not held yet, that makes a close pair with another.
    Those days need not hold the payouts before and after the two, by which `told_twice` decides:
    the payer's whole history does. One that it left out is new each time those days hold it."""
    came, known = paid_in(found), paid_in(held)
    new = came.keys() - known.keys()
    return any(not new.isdisjoint(pair) for pair in close_pairs(known | came))


def as_listed(frame: Any, listed: Listed) -> tuple[Any, dict[date, Repeat]]:
    """The library's daily frame with the payouts of `listed` that it dropped put back and those
    told twice left out, its adjusted closes with them; and what was left out, by the payout it
    repeats. Of payouts that stand alone the library's word is taken."""
    twice = told_twice(listed.paid)
    pairs = close_pairs(listed.paid)
    repeats = {}
    place = {moment.date(): at for at, moment in enumerate(frame.index)}
    amounts = frame["Dividends"].to_numpy(float, copy=True)
    adjusted = frame["Adj Close"].to_numpy(float, copy=True)
    changed = False
    for one, other in pairs:
        if one not in place or other not in place:
            continue
        # The source may list a payout in pounds beside prices in pence, and adjust by as little:
        # the one the library kept says so.
        units = [amounts[place[day]] / listed.paid[day] for day in (one, other)]
        unit = next((each for each in units if each), 1.0)
        if other in twice:
            repeats[one] = Repeat(other, float(listed.paid[other] * unit))
        for day in (one, other):
            at, stands = place[day], day not in twice
            if stands == bool(amounts[at]):
                continue
            changed = True
            amounts[at] = listed.paid[day] * unit if stands else 0.0
            left = 1.0 - (1.0 - listed.left[day]) * unit
            adjusted[:at] *= left if stands else 1.0 / left
    if not changed:
        return frame, repeats
    return frame.assign(**{"Dividends": amounts, "Adj Close": adjusted}), repeats


def each_once(frame: Any) -> tuple[Any, dict[date, Repeat]]:
    """A frame of all of a payer's payouts as the source lists them, without those told twice; and
    these, by the payout each repeats."""
    if "Dividends" not in frame:
        return frame, {}
    days = [moment.date() for moment in frame.index]
    amounts = frame["Dividends"].to_numpy(float, copy=True)
    paid = {day: amount for day, amount in zip(days, amounts.tolist(), strict=True) if amount > 0}
    if not (twice := told_twice(paid)):
        return frame, {}
    amounts[[at for at, day in enumerate(days) if day in twice]] = 0.0
    return frame.assign(Dividends=amounts), {
        one: Repeat(day, paid[day]) for day, one in twice.items()
    }


def naming(repeat: Repeat | None) -> str:
    """How a payout's record says where it came from, and what repeats it."""
    if repeat is None:
        return OBSERVED
    return f"{_REPEATED}{repeat.day.isoformat()} {repeat.amount!r}"


def named_in(record: str) -> Repeat | None:
    """The payout that `naming` named; None in any other record."""
    if not record.startswith(_REPEATED):
        return None
    day, amount = record.removeprefix(_REPEATED).split(" ")
    return Repeat(date.fromisoformat(day), float(amount))
