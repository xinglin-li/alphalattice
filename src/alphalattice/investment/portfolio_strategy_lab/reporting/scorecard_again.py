"""A kept scorecard held against the one its file comes to when it is run once more.

Every fact is compared exactly, as JSON keeps it, and what is not compared is named. The parts a
scorecard is made of (`_PARTS`) gain a fact from one version of the judge to the next: one the
kept scorecard does not have was not said then, which is no difference. Anywhere else, as among
the names of a book, one more is one that was not there.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from typing import Any, Final, NamedTuple

type _Path = tuple[str | int, ...]

_PARTS: Final = frozenset(
    {
        (),
        *(
            (part,)
            for part in (
                *("span", "strategy", "held_list", "lead", "daily", "days_read"),
                *("ranking", "first_names", "lately", "names_read", "days_left_out"),
                "before_it",
            )
        ),
    }
)
"""Where a scorecard's own fields stand, rather than names, days or years."""
_MOMENT: Final = "read_from"
"""What names the moment and the versions a run was read by: they are asked for, never found."""


class Held(NamedTuple):
    """What the two scorecards came to."""

    differs: list[dict[str, Any]]
    """Each fact that differs, with where it first does, what was `kept` there and what it is
    `again`, and in how many places it differs."""
    not_compared: list[dict[str, str]]
    """Each fact left out, and `why`."""


def held_against(kept: Mapping[str, Any], again: Mapping[str, Any]) -> Held:
    """Compare a kept scorecard with the one worked out again.

    Args:
        kept: The scorecard as it was kept.
        again: What the same file came to, read at the same moment by the same factors.
    """
    found: dict[str, dict[str, Any]] = {}
    left_out: list[dict[str, str]] = []
    theirs = json.loads(json.dumps(again))
    for path, was, now in _unequal(_without(kept), _without(theirs), ()):
        if was is _ABSENT and path[:-1] in _PARTS:
            left_out.append({"field": _named(path), "why": "the kept result does not say it"})
            continue
        fact, at = _named(path[:2]), _place(path, kept)
        shown = {"kept": None if was is _ABSENT else was, "again": None if now is _ABSENT else now}
        one = found.setdefault(fact, {"field": fact, **({"at": at} if at else {}), **shown})
        one["places"] = one.get("places", 0) + 1
    return Held(list(found.values()), left_out)


class _Absent:
    """A fact one of the two does not have."""


_ABSENT: Final = _Absent()


def _without(scorecard: Mapping[str, Any]) -> dict[str, Any]:
    return {name: fact for name, fact in scorecard.items() if name != _MOMENT}


def _unequal(kept: Any, again: Any, path: _Path) -> Iterator[tuple[_Path, Any, Any]]:
    """Each place where the two differ, in the kept one's order."""
    if isinstance(kept, dict) and isinstance(again, dict):
        for name in (*kept, *(name for name in again if name not in kept)):
            yield from _unequal(kept.get(name, _ABSENT), again.get(name, _ABSENT), (*path, name))
    elif isinstance(kept, list) and isinstance(again, list):
        for at in range(max(len(kept), len(again))):
            was, now = (one[at] if at < len(one) else _ABSENT for one in (kept, again))
            yield from _unequal(was, now, (*path, at))
    elif type(kept) is not type(again) or kept != again:
        yield path, kept, again


def _named(path: Sequence[str | int]) -> str:
    return ".".join(part for part in path if isinstance(part, str))


def _place(path: _Path, kept: Mapping[str, Any]) -> str:
    """Where in a fact the two first differ: the day of a day's return, else the rest of the way."""
    if path[0] == "daily" and isinstance(at := path[-1], int):
        days = kept["daily"]["sessions"]
        return str(days[at]) if at < len(days) else str(at)
    return ".".join(str(part) for part in path[2:])


__all__ = ["Held", "held_against"]
