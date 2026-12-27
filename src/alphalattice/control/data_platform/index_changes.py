"""When an index's own change is taken without asking the person.

A person who said yes to a daily update that covers the index's own changes is not stopped by
each of them. A list is read once a trading day. A change is taken when two trading days read the
same list and none between them read another, it is of the size an index moves in one day, and
every company that joined stands in the SEC's own list of tickers. A day whose list could not be
read neither counts nor breaks. Where no company joins or leaves, as when one enters a second
index, there is nothing to answer and one reading is enough. Anything else is the person's.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from functools import partial
from typing import Final, Literal, NamedTuple

RULE: Final = "index-change-rule/1"
MOST_SHARE: Final = 0.15
"""The most that joined, and the most that left, of the approved list. The Nasdaq-100 moved eleven
companies on 2008-12-22 and the Dow four of its thirty in 1999, the most either has since 1991."""
MOST_COMPANIES: Final = 15
LEAST_KEPT: Final = 0.9
"""What a list keeps of its approved length: a page that lost rows is no change of the index."""
MOST_DAYS: Final = 5
"""The trading days a change may be read and not settled; then the person is asked, once."""

type IndexOwes = Literal["", "READING", "PUBLICATION"]
"""What a data update now settles of an index's own change: the reading it waits for, of a trading
day whose data is ready, or the publication of a list whose companies stayed; else nothing."""

_SHARE_CLASS: Final = re.compile(r"[./]")
_LEGAL_FORM: Final = re.compile(
    r"\b(the|inc|incorporated|corp|corporation|co|company|plc|ltd|limited|group|holdings?|"
    r"class [a-c])\b|[^a-z0-9 ]"
)


@dataclass(frozen=True)
class IndexYes:
    """The person's yes that covers an index's own changes, while it stands.

    Attributes:
        given_at: When they gave it.
        settings_hash: The setting of the daily update that keeps it.
    """

    given_at: datetime
    settings_hash: str


class Reading(NamedTuple):
    """The list a trading day's update read, by its membership's fingerprint."""

    session: date
    fingerprint: str


@dataclass(frozen=True)
class IndexChangeTaken:
    """What an index's own change is taken under without asking, by which rule.

    Attributes:
        rule: The rule that took it.
        read_on: The trading days that read the same list, the first one first.
        yes_at: When the person said yes to a daily update that covers such changes; None where
            no company joins or leaves, which needs no yes.
        settings_hash: The setting of the daily update that keeps their yes, where one is needed.
    """

    rule: str
    read_on: tuple[date, ...]
    yes_at: datetime | None = None
    settings_hash: str | None = None


class IndexTaken(NamedTuple):
    """A change of the list that a data update made active, as its maintenance cycle recorded it.

    Attributes:
        session: The trading day whose update took it.
        transition_id: The membership transition it activated.
        joined: The tickers that joined.
        left: The tickers that left.
        names: Each of those companies' name, by its ticker, where a reading kept it.
        under: The rule it was taken under; None where the person approved this very change.
    """

    session: date
    transition_id: str
    joined: tuple[str, ...]
    left: tuple[str, ...]
    names: Mapping[str, str]
    under: IndexChangeTaken | None


class IndexReading(NamedTuple):
    """A change of the index that one trading day's update read while no one was asked.

    Attributes:
        session: The trading day whose update read it.
        joined: The tickers the index took in.
        left: The tickers it dropped.
        read_on: The trading days that read this very change in turn, the first one first.
        settled: Whether the next update takes it; else it waits for another reading.
        names: Each of those companies' name, by its ticker.
    """

    session: date
    joined: tuple[str, ...]
    left: tuple[str, ...]
    read_on: tuple[date, ...]
    settled: bool
    names: Mapping[str, str]


@dataclass(frozen=True)
class Listed:
    """The SEC's number of each company by its ticker: in its list as it stands now, and in the
    copy the workspace kept from its own first use."""

    now: Mapping[str, str]
    before: Mapping[str, str]


@dataclass(frozen=True)
class IndexRule:
    """What the rule asks of the Host: the yes that stands now, and the SEC's numbers, read only
    where a list differs from the approved one; None where the SEC's list cannot be read."""

    yes: Callable[[], IndexYes | None]
    listed: Callable[[], Listed | None]


@dataclass(frozen=True)
class Judged:
    """What the rule says of a change.

    Attributes:
        verdict: TAKE it, WAIT for the next trading day's reading, or ASK the person.
        why: Why it is asked: `many`, `shrank`, `renamed`, `unlisted`, `unsettled` or `unread`;
            nothing where no yes covers it.
        renamed: Each company that only changed its ticker, by its old ticker and its new one.
        unlisted: The tickers that joined and stand in no list of the SEC.
    """

    verdict: Literal["TAKE", "WAIT", "ASK"]
    why: Literal["", "many", "shrank", "renamed", "unlisted", "unsettled", "unread"] = ""
    renamed: tuple[tuple[str, str], ...] = ()
    unlisted: tuple[str, ...] = ()


def judge(
    approved: Mapping[str, str],
    read: Mapping[str, str],
    days: Sequence[Reading],
    listed: Callable[[], Listed | None],
    *,
    covered: bool = True,
) -> Judged:
    """What to do with a list that differs from the approved one.

    Args:
        approved: Each company of the approved list, its name by its ticker.
        read: Each company of the list as it was read now, its name by its ticker.
        days: What each trading day read since the approved list was last read, the newest last.
        listed: Reads the SEC's numbers, or None where its list could not be read; asked only
            where a company joined.
        covered: Whether the person's yes covers the index's own changes.
    """
    joined, left = sorted(set(read) - set(approved)), sorted(set(approved) - set(read))
    if not joined and not left:
        return Judged("TAKE")
    known = listed() if joined and (left or covered) else Listed(now={}, before={})
    renamed = tuple(
        (old, new)
        for new in joined
        for old in left
        if _one_company((old, approved[old]), (new, read[new]), known)
    )
    asked = partial(Judged, "ASK", renamed=renamed)
    if covered and len(read) < LEAST_KEPT * len(approved):
        return asked("shrank")
    if covered and max(len(joined), len(left)) > min(MOST_SHARE * len(approved), MOST_COMPANIES):
        return asked("many")
    if renamed or not covered:
        return asked("renamed" if renamed else "")
    alike = len(days) > 1 and days[-1].fingerprint == days[-2].fingerprint
    if not alike or known is None:
        why: Literal["unread", "unsettled"] = "unread" if alike else "unsettled"
        return Judged("ASK", why) if len(days) >= MOST_DAYS else Judged("WAIT")
    if unlisted := tuple(symbol for symbol in joined if _ticker(symbol) not in known.now):
        return Judged("ASK", "unlisted", unlisted=unlisted)
    return Judged("TAKE")


def renames_said(renamed: Sequence[tuple[str, str]]) -> tuple[str, ...]:
    """Each company that only changed its ticker, with what a yes does to a holding of it."""
    return tuple(
        f"{old} is now {new}; with a yes a position held as {old} exits, and {new} enters only if "
        "a strategy picks it"
        for old, new in renamed
    )


def _ticker(symbol: str) -> str:
    """A ticker as the SEC spells it: a class of shares after a hyphen."""
    return _SHARE_CLASS.sub("-", symbol)


def _one_company(old: tuple[str, str], new: tuple[str, str], listed: Listed | None) -> bool:
    """Whether a ticker that joined is the company of one that left: by the SEC's number, which a
    company keeps when it changes its name too, and by the name where a number is not known."""
    before = None if listed is None else listed.before.get(_ticker(old[0]))
    now = None if listed is None else listed.now.get(_ticker(new[0]))
    if before is not None and now is not None:
        return before == now
    names = [_LEGAL_FORM.sub("", name.lower()).split() for _, name in (old, new)]
    return bool(names[0]) and names[0] == names[1]
