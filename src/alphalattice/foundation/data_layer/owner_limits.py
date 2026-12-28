"""The limits the owner of the money sets on the book of every strategy at work.

Each is optional and none is set at first. The log alone keeps them: a change is an event with its
value, who made it, when, and the words the person was shown, and what stands is the last event of
each. A strategy whose book fell past the deepest fall buys nothing until the person opens it
again, which is an event too.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Any, Final, Literal, NamedTuple, Self, get_args

from alphalattice.foundation.data_layer.log import HostLog, define_in

type Limit = Literal["largest_name", "largest_sector", "traded_a_day", "deepest_fall"]
LIMITS: Final[tuple[Limit, ...]] = get_args(Limit.__value__)
"""The four, in the order they are shown."""

SET: Final = "limits.set"
"""The event of one limit's change; its subject is the workspace's limit, by its name."""
OPENED_AGAIN: Final = "limits.opened_again"
"""The event of the person's yes to a strategy that had stopped buying; its subject is the
strategy."""
_DEFINITIONS: Final = {
    SET: (
        "The owner of the money set, changed or removed one limit on every strategy's book.",
        {
            "work": False,
            "subject": "limit",
            "required": ["value", "was"],
            "text": "none",
            "durable": True,
        },
    ),
    OPENED_AGAIN: (
        "The person let a strategy buy again after its book fell past the deepest fall.",
        {
            "work": False,
            "subject": "strategy",
            "required": ["through", "fall", "since"],
            "text": "none",
            "durable": True,
        },
    ),
}
_STANDING: Final = (
    "SELECT e.subject_id, e.attrs, e.actor_kind, e.actor_id, e.occurred_us FROM event e"
    " JOIN (SELECT max(seq) AS seq FROM event WHERE type = 'limits.set' AND workspace_id = ?"
    " GROUP BY subject_id) newest ON newest.seq = e.seq"
)
_OPENED: Final = (
    "SELECT json_extract(attrs, '$.through') FROM event WHERE type = 'limits.opened_again'"
    " AND workspace_id = ? AND subject_id = ? ORDER BY seq DESC LIMIT 1"
)


@dataclass(frozen=True, slots=True)
class OwnerLimits:
    """What stands of the four, each a share of one strategy's book; None is not set."""

    largest_name: float | None = None
    """The most one name may be."""
    largest_sector: float | None = None
    """The most the names of one Sector may be together."""
    traded_a_day: float | None = None
    """The most that may be bought in a day, and the most that may be sold."""
    deepest_fall: float | None = None
    """How far the book may fall from its highest value; past it nothing is bought."""

    def __post_init__(self) -> None:
        """Refuse what is no share of a book, and a fall that leaves nothing of it."""
        shares = (self.largest_name, self.largest_sector, self.traded_a_day)
        if any(one is not None and not 0.0 < one <= 1.0 for one in shares) or (
            self.deepest_fall is not None and not 0.0 < self.deepest_fall < 1.0
        ):
            raise ValueError("owner_limits.value")

    def __bool__(self) -> bool:
        """Whether any is set."""
        return any(getattr(self, limit) is not None for limit in LIMITS)

    def after(self, changes: Mapping[Limit, float | None]) -> Self:
        """These with `changes` made; a limit whose value is None is removed."""
        return replace(self, **changes)

    def loosened(self, changes: Mapping[Limit, float | None]) -> tuple[Limit, ...]:
        """Those of `changes` that are the person's yes alone: a limit set for the first time, made
        wider or removed. A standing one made narrower is not among them."""
        return tuple(
            limit
            for limit, value in changes.items()
            if (was := getattr(self, limit)) is None or value is None or value > was
        )


class LimitChange(NamedTuple):
    """The last change of one limit."""

    limit: Limit
    value: float | None
    """None where it was removed."""
    was: float | None
    by: Literal["person", "agent"]
    who: str
    """The program whose agent made it, or how the person's yes came."""
    at_us: int
    shown: str | None
    """The words the person was shown and said yes to; None where an agent made it narrower."""


def percent(share: float) -> str:
    """A share of a book as it is said, without a place it does not have."""
    return f"{round(100.0 * share, 2):g}%"


def exactly(share: float) -> str:
    """A limit as it was set, with every place it has: what the person agrees to is this value."""
    return f"{Decimal(repr(share)).scaleb(2).normalize():f}%"


def standing(log: HostLog, workspace: str) -> tuple[OwnerLimits, tuple[LimitChange, ...]]:
    """What is set now, and the last change of each limit that was ever set."""
    changes = {change.limit: change for change in map(_change, log.read(_STANDING, (workspace,)))}
    last = tuple(changes[limit] for limit in LIMITS if limit in changes)
    return OwnerLimits(**{one.limit: one.value for one in last}), last


def change(
    log: HostLog,
    workspace: str,
    changes: Mapping[Limit, float | None],
    *,
    agreed: OwnerLimits,
    by: tuple[Literal["person", "agent"], str],
    shown: str | None,
) -> OwnerLimits:
    """Record each of `changes` as an event, or none of them.

    Args:
        log: The Host's log.
        workspace: Whose limits they are.
        changes: The new value of each limit, None to remove it.
        agreed: What stood when they were worded; another stands now where they were changed since.
        by: Who made them, and by which program or road.
        shown: The words the person said yes to.

    Raises:
        ValueError: `owner_limits.changed_since`: other limits stand than `agreed`; or
            `owner_limits.person_only`: an agent sets, widens or removes one.
    """
    kind, who = by
    with log.unit() as con:
        now, _ = standing(log, workspace)
        if now != agreed:
            raise ValueError("owner_limits.changed_since")
        if kind == "agent" and now.loosened(changes):
            raise ValueError("owner_limits.person_only")
        after = now.after(changes)
        for limit, value in changes.items():
            if value == getattr(now, limit):
                continue
            define_in(log, con, "event_type", SET, *_DEFINITIONS[SET], workspace=workspace)
            said = {"value": value, "was": getattr(now, limit)}
            log.record(
                SET,
                ("limit", limit),
                said if shown is None else said | {"shown": shown},
                workspace=workspace,
                actor=(kind, who),
            )
    return after


def opened_again(log: HostLog, workspace: str, strategy: str) -> date | None:
    """The settled day the person last let a strategy buy again from; None if never."""
    found: Sequence[Any] = log.read(_OPENED, (workspace, strategy))
    return date.fromisoformat(found[0][0]) if found else None


def open_again(
    log: HostLog,
    workspace: str,
    strategy: str,
    *,
    through: date,
    fall: float,
    since: date,
    who: str,
    shown: str,
) -> None:
    """Record the person's yes to a strategy that had stopped buying: its highest value begins
    anew from the settled day `through`. The same yes twice is one event."""
    with log.unit() as con:
        last = opened_again(log, workspace, strategy)
        if last is not None and last >= through:
            return
        told = _DEFINITIONS[OPENED_AGAIN]
        define_in(log, con, "event_type", OPENED_AGAIN, *told, workspace=workspace)
        said = {
            "through": through.isoformat(),
            "fall": fall,
            "since": since.isoformat(),
            "shown": shown,
        }
        actor = ("person", who)
        log.record(OPENED_AGAIN, ("strategy", strategy), said, workspace=workspace, actor=actor)


def _change(row: Sequence[Any]) -> LimitChange:
    limit, attrs, kind, who, at_us = row
    said = json.loads(attrs)
    return LimitChange(limit, said["value"], said["was"], kind, who, at_us, said.get("shown"))


__all__ = [
    "LIMITS",
    "OPENED_AGAIN",
    "SET",
    "Limit",
    "LimitChange",
    "OwnerLimits",
    "change",
    "exactly",
    "open_again",
    "opened_again",
    "percent",
    "standing",
]
