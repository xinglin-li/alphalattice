"""From which session a company listed after its list's first prices is measured in the Panel."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Final

EVERY_FACTOR: Final = 277
"""The most sessions back the last close of the month thirteen before stands, which a factor chosen
by the calendar's months reads: a company with that many has every factor."""


def grown_on(observed: Mapping[str, Sequence[date]], calendar: Sequence[date]) -> dict[str, date]:
    """The first session each company is measured on: any, where its prices begin with the list's
    own, else the one it has every factor from."""
    begins = min((sessions[0] for sessions in observed.values() if sessions), default=calendar[0])
    grown = {}
    for listing_id, sessions in observed.items():
        if not sessions or sessions[0] <= begins:
            grown[listing_id] = calendar[0]
        else:
            whole = len(sessions) >= EVERY_FACTOR
            grown[listing_id] = sessions[EVERY_FACTOR - 1] if whole else date.max
    return grown


def spans_begun_anew(
    calendar: Sequence[date],
    spans: Sequence[tuple[date, date]],
    members: Sequence[tuple[str, ...]],
    grown: Mapping[str, date],
) -> tuple[list[tuple[date, date]], list[tuple[str, ...]]]:
    """Each span of a calendar and its members, begun anew on each session one of them grows."""
    begins = [first for first, _last in spans]
    cuts = sorted({*begins, *(day for day in grown.values() if calendar[0] < day <= calendar[-1])})
    split = []
    for cut, following in zip(cuts, [*cuts[1:], None], strict=True):
        last = spans[-1][1] if following is None else calendar[bisect_left(calendar, following) - 1]
        split.append(((cut, last), members[bisect_right(begins, cut) - 1]))
    return [span for span, _ in split], [held for _, held in split]


__all__ = ["EVERY_FACTOR", "grown_on", "spans_begun_anew"]
