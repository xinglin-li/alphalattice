"""One day of a strategy's book held to the limits its owner set (`owner_limits`).

The strategy decides as it would with no limit at all. What it asks for is then held to the limits
here, once at the close for the estimate and once at the next open on that open's prices, for an
installed strategy and a file alike. Nothing is sold for a limit: a name or a Sector that is past
one already is only not added to, and the day names it.

The order is the day's own. Past the deepest fall nothing is bought, so no other limit on what is
held can be met. Else one name is held to its limit first, and what it gives up goes to the others
as `within_limit` shares it out. The sales come next, all cut alike to the day's trading. What a
Sector has room for is then known, and its purchases are cut alike to it. The purchases left are
cut alike to the day's trading. What nobody may buy stays cash.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Annotated, Final, NamedTuple

import numpy as np
from pydantic import Field

from alphalattice.capabilities.portfolio_backtesting.contracts import BoolArray, FloatArray
from alphalattice.capabilities.portfolio_backtesting.execution import TOLERANCE
from alphalattice.capabilities.portfolio_backtesting.name_limit import within_limit
from alphalattice.foundation.data_layer.owner_limits import Limit, OwnerLimits

type Share = Annotated[float, Field(ge=-TOLERANCE, le=1.0 + TOLERANCE)]


class Settled(NamedTuple):
    """One holding of a strategy's book that is over."""

    entered: date
    ended: date
    net_return: float


@dataclass(frozen=True, slots=True)
class Fall:
    """How far a book stands under its highest value, both read on settled days."""

    share: Annotated[float, Field(gt=0.0, le=1.0)]
    since: date
    """The day of the highest value."""
    through: date
    """The last settled day."""


@dataclass(frozen=True, slots=True)
class Changed:
    """What one limit changed of one name's share on a day."""

    limit: Limit
    listing_id: str
    asked: Share
    """What it would have been without this limit."""
    given: Share


@dataclass(frozen=True, slots=True)
class HeldPast:
    """A name or a Sector that was past its limit before the day, and is only not added to."""

    limit: Limit
    name: str
    """The listing, or the Sector's name."""
    share: Share


@dataclass(frozen=True, slots=True)
class DayLimits:
    """What a day was held to, and what that changed: sealed with the day's proposal, so its
    settlement is held to the same, whatever is set later."""

    limits: OwnerLimits
    fall: Fall | None = None
    """Only of a book past the deepest fall, for which nothing is bought."""
    sectors: tuple[tuple[str, str], ...] = ()
    """The Sector of each name held or asked for, where one Sector is limited."""
    unknown: tuple[str, ...] = ()
    """The names among them whose Sector nobody knows, each counted as a Sector of its own."""
    changed: tuple[Changed, ...] = ()
    past: tuple[HeldPast, ...] = ()
    issuers: Annotated[tuple[tuple[str, str], ...], Field(exclude_if=lambda value: not value)] = ()
    """Listing-to-issuer links where the book has more than one listing of the issuer."""

    @property
    def met(self) -> tuple[Limit, ...]:
        """The limits that changed the day or held a name back, in the order they are shown."""
        met = {one.limit for one in self.changed} | {one.limit for one in self.past}
        if self.fall is not None:
            met.add("deepest_fall")
        return tuple(limit for limit in _ORDER if limit in met)


_ORDER: Final[tuple[Limit, ...]] = (
    "deepest_fall",
    "largest_name",
    "largest_sector",
    "traded_a_day",
)


@dataclass(frozen=True, slots=True)
class DayRules:
    """What a day of one strategy is to be held to, before anything is asked."""

    limits: OwnerLimits
    fall: Fall | None = None
    sectors: Mapping[str, str] = field(default_factory=dict)
    """The Sector of every name that has a known one, where one Sector is limited."""
    issuers: Mapping[str, str] = field(default_factory=dict)
    """The issuer links a proposal admitted, kept for its settlement."""


class _Step(NamedTuple):
    limit: Limit
    before: FloatArray
    after: FloatArray


type _OneName = Callable[[FloatArray], FloatArray]
"""What the strategy's own rule makes of the day under a most for each name."""


class HeldToLimits(NamedTuple):
    """A day's target under the limits, and what each of them changed."""

    target: FloatArray
    steps: tuple[_Step, ...]

    def changed(self, axis: Sequence[str]) -> tuple[Changed, ...]:
        """Every name whose share a limit changed, limit by limit."""
        return tuple(
            Changed(
                limit=step.limit,
                listing_id=axis[int(at)],
                asked=float(step.before[at]),
                given=float(step.after[at]),
            )
            for step in self.steps
            for at in np.flatnonzero(np.abs(step.after - step.before) > TOLERANCE)
        )


def fall_now(
    settled: Sequence[Settled],
    *,
    opened: date | None,
    deepest: float | None,
    before: Fall | None = None,
) -> Fall | None:
    """The fall of a book past the `deepest` its owner lets it have, read on its settled days;
    None while it may buy. A book that has passed it stays so until the person's yes, though what
    it still holds may rise again.

    Args:
        settled: What each holding came to after costs, oldest first, since the strategy began to
            work; its value then is 1.
        opened: The settled day the person last let it buy again from: its highest value begins
            anew there.
        deepest: The limit; None is no limit.
        before: The fall the day before was held to. It stands under the same limit or a narrower
            one, and is over where the limit was made wider than it, or where the person's yes came
            since it began, though the day before was already under way when it came.
    """
    if deepest is None or not settled:
        return None
    if before is not None and (
        before.share <= deepest + TOLERANCE or (opened is not None and opened > before.since)
    ):
        before = None
    days = [settled[0].entered, *(one.ended for one in settled)]
    value: FloatArray = np.cumprod([1.0, *(1.0 + one.net_return for one in settled)])
    first = 0
    if opened is not None:
        first = max((at for at, day in enumerate(days) if day <= opened), default=0)
    highest = first + int(np.argmax(value[first:]))
    share = 1.0 - float(value[-1] / value[highest])
    if share <= deepest + TOLERANCE:
        return before
    return Fall(share=min(share, 1.0), since=days[highest], through=days[-1])


def most_of_a_name(limits: OwnerLimits, asked: FloatArray, held: FloatArray) -> FloatArray | None:
    """The most each name may be on a day: the owner's limit, or what is held of it already where
    that is more and the strategy keeps it; None where one name has no limit. A name past the
    limit that the strategy reduces is given nothing back of what the others give up. So an
    installed strategy's own cap on a name holds too: it asks for none past it, and the owner's
    limit is met only where it is the narrower."""
    if limits.largest_name is None:
        return None
    return np.maximum(limits.largest_name, np.minimum(asked, held))


def shared_out(asked: FloatArray, most: FloatArray) -> FloatArray:
    """A whole book's shares with no name past its `most`: what each gives up goes to the others
    in proportion until they are full, and the rest stays cash."""
    names = np.flatnonzero(asked > 0.0)
    within = within_limit(
        {str(at): float(asked[at]) for at in names},
        largest_name=1.0,
        most={str(at): float(most[at]) for at in names},
        part=1.0,
        elsewhere={},
    )
    given: FloatArray = np.zeros_like(asked)
    for at, share in within.shares.items():
        given[int(at)] = share
    return given


def hold_to_limits(
    rules: DayRules,
    *,
    axis: Sequence[str],
    asked: FloatArray,
    held: FloatArray,
    available: BoolArray,
    one_name: _OneName,
) -> HeldToLimits:
    """Hold what a strategy asks for on a day to its owner's limits.

    Args:
        rules: What the day is held to.
        axis: The listings the shares are of.
        asked: The strategy's whole book as it asks for it.
        held: The whole book before the day trades, on the same prices.
        available: Where an order can be made. Elsewhere what is held stays, and what was asked is
            kept as it was asked.
        one_name: The day again with a most for each name, by the strategy's own rule; asked only
            where a name is past it.
    """
    limits, steps = rules.limits, list[_Step]()
    wanted: FloatArray = np.where(available, asked, held)

    def step(limit: Limit, after: FloatArray) -> FloatArray:
        if np.abs(after - wanted).max(initial=0.0) <= TOLERANCE:
            return wanted
        steps.append(_Step(limit, wanted, after))
        return after

    if rules.fall is not None:
        wanted = step("deepest_fall", np.minimum(wanted, held))
    elif (most := most_of_a_name(limits, wanted, held)) is not None and (
        wanted > most + TOLERANCE
    ).any():
        wanted = step("largest_name", np.where(available, one_name(most), held))
    if limits.traded_a_day is not None:
        sold = np.maximum(held - wanted, 0.0)
        if (cut := _cut(float(sold.sum()), limits.traded_a_day)) < 1.0:
            wanted = step("traded_a_day", np.where(sold > 0.0, held - sold * cut, wanted))
    if limits.largest_name is not None and rules.issuers:
        wanted = step("largest_name", _issuers_held(rules, axis, wanted, held))
    if limits.largest_sector is not None:
        wanted = step("largest_sector", _sectors_held(rules, axis, wanted, held))
    if limits.traded_a_day is not None:
        bought = np.maximum(wanted - held, 0.0)
        if (cut := _cut(float(bought.sum()), limits.traded_a_day)) < 1.0:
            wanted = step("traded_a_day", np.where(bought > 0.0, held + bought * cut, wanted))
    return HeldToLimits(np.where(available, wanted, asked) if steps else asked, tuple(steps))


def _cut(total: float, most: float) -> float:
    """What brings `total` down to `most`; 1 where it is not past it."""
    return most / total if total > most + TOLERANCE else 1.0


def _issuer_names(rules: DayRules, axis: Sequence[str]) -> list[str]:
    """A stable issuer key for a linked listing, and a separate key for each other listing."""
    return [rules.issuers.get(one, f"listing/{one}") for one in axis]


def _issuers_held(
    rules: DayRules, axis: Sequence[str], wanted: FloatArray, held: FloatArray
) -> FloatArray:
    """Cut purchases across the listings of one issuer after the day's sales are limited."""
    assert rules.limits.largest_name is not None
    _, groups = np.unique(_issuer_names(rules, axis), return_inverse=True)
    bought = np.maximum(wanted - held, 0.0)
    stays = np.bincount(groups, np.minimum(wanted, held))
    prior = np.bincount(groups, held)
    requests = np.bincount(groups, bought)
    room = np.maximum(np.maximum(rules.limits.largest_name, prior) - stays, 0.0)
    over = requests > room + TOLERANCE
    fraction = np.divide(room, requests, out=np.ones_like(room), where=over)
    return np.where(over[groups] & (bought > 0.0), held + bought * fraction[groups], wanted)


def _sector_names(rules: DayRules, axis: Sequence[str]) -> list[str]:
    """Each name's Sector; one nobody knows is a Sector of its own, by its listing."""
    return [rules.sectors.get(listing, listing) for listing in axis]


def _sectors_held(
    rules: DayRules, axis: Sequence[str], wanted: FloatArray, held: FloatArray
) -> FloatArray:
    """The wanted book with every Sector's purchases cut alike to the room its limit leaves beside
    what stays held of it."""
    assert rules.limits.largest_sector is not None
    _, of = np.unique(_sector_names(rules, axis), return_inverse=True)
    bought = np.maximum(wanted - held, 0.0)
    stays, asked = np.bincount(of, np.minimum(wanted, held)), np.bincount(of, bought)
    room = np.maximum(rules.limits.largest_sector - stays, 0.0)
    over = asked > room + TOLERANCE
    cut = np.divide(room, asked, out=np.ones_like(room), where=over)
    return np.where(over[of] & (bought > 0.0), held + bought * cut[of], wanted)


def day_limits(
    rules: DayRules, kept: HeldToLimits, *, axis: Sequence[str], held: FloatArray, asked: FloatArray
) -> DayLimits:
    """The day's record of `rules` and of what they changed."""
    limits = rules.limits
    shown = np.flatnonzero((held > TOLERANCE) | (asked > TOLERANCE))
    past: list[HeldPast] = []
    if limits.largest_name is not None:
        if rules.issuers:
            names, groups = np.unique(_issuer_names(rules, axis), return_inverse=True)
            name_weights = np.bincount(groups, held)
        else:
            names, name_weights = axis, held
        past += (
            HeldPast(
                limit="largest_name",
                name=str(names[at]).removeprefix("listing/"),
                share=float(name_weights[at]),
            )
            for at in np.flatnonzero(name_weights > limits.largest_name + TOLERANCE)
        )
    sectors: tuple[tuple[str, str], ...] = ()
    unknown: tuple[str, ...] = ()
    if limits.largest_sector is not None:
        named, of = np.unique(_sector_names(rules, axis), return_inverse=True)
        together = np.bincount(of, held)
        past += (
            HeldPast(limit="largest_sector", name=str(named[at]), share=float(together[at]))
            for at in np.flatnonzero(together > limits.largest_sector + TOLERANCE)
        )
        names = [axis[int(at)] for at in shown]
        sectors = tuple((name, rules.sectors[name]) for name in names if name in rules.sectors)
        unknown = tuple(name for name in names if name not in rules.sectors)
    return DayLimits(
        limits=limits,
        fall=rules.fall,
        sectors=sectors,
        unknown=unknown,
        changed=kept.changed(axis),
        past=tuple(past),
        issuers=tuple(sorted(rules.issuers.items())),
    )


def rules_of(day: DayLimits) -> DayRules:
    """What a sealed day was held to, for its settlement."""
    return DayRules(day.limits, day.fall, dict(day.sectors), dict(day.issuers))


__all__ = [
    "Changed",
    "DayLimits",
    "DayRules",
    "Fall",
    "HeldPast",
    "HeldToLimits",
    "Settled",
    "day_limits",
    "fall_now",
    "hold_to_limits",
    "most_of_a_name",
    "rules_of",
    "shared_out",
]
