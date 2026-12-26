"""How each thing named has done since a day, how it moves, and what its bad days have cost."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import date
from functools import reduce
from itertools import pairwise
from math import ceil, sqrt
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray
from scipy.stats import kurtosis, percentileofscore

from alphalattice.capabilities.quant.level_paths import swing_and_fall
from alphalattice.protocols.plugin_contract.readers import BookNow, Course, Filing, NotHeld
from alphalattice.protocols.plugin_contract.tool import Figure, Lack, Say, Subject, Told

type Array = NDArray[np.float64]

YEAR: Final = 252
"""The sessions counted where no day is named; and those a swing and its deepest fall are taken
over, as an opened company's page does."""
TRADED: Final = 20
"""The sessions the money traded a day is the mean of, as on that page."""
FALL: Final = -0.05
"""A bad day: a loss of a twentieth or more."""
MONTHS: Final = 20
"""The fewest whole months that have a worst twentieth."""
_GAP: Final = np.timedelta64(5, "D")
"""The longest the market is closed for: a first open this near a day follows its close."""
FEW: Final = 63
"""The sessions below which a return says little."""


def answer(
    *,
    names: Sequence[str],
    say: Say,
    courses: Callable[[Sequence[str]], tuple[Course, ...]],
    book_now: Callable[[], BookNow],
    last_filings: Callable[[str], tuple[Filing, ...]],
    since: str | None = None,
    amount: float | None = None,
) -> Told:
    """What has become of each thing named, side by side over the days all of them have.

    Args:
        names: One to five of them.
        say: The tool's words in the language asked.
        courses: What a dollar in each came to.
        book_now: What the strategy at work holds.
        last_filings: A company's last filings.
        since: The day to count from, at its close; the last 252 sessions where left out.
        amount: Dollars put in at that close.
    """
    found = courses(names)
    shared = reduce(np.intersect1d, [one.sessions for one in found])
    # from the first day all of them have a price on to the last
    priced = np.flatnonzero(np.all([one.on(shared).known() for one in found], axis=0))
    if len(priced) < 2:
        raise NotHeld("analysis.no_day_in_common")
    shared = shared[priced[0] : priced[-1] + 1]
    priced -= priced[0]
    own = [one.on(shared) for one in found]
    opens, last = own[0].clock == "OPEN", len(shared) - 1
    asked = None if since is None else _day(since, shared[-1])
    if asked is None:
        base = int(priced[priced <= max(0, last - YEAR)][-1])
    elif (base := _base(shared, priced, asked, opens)) == last:
        raise NotHeld("analysis.no_close_since", asked=since)
    new_year = np.datetime64(shared[-1].astype("datetime64[Y]"), "D") - np.timedelta64(1, "D")
    turn = _base(shared, priced, new_year, opens)
    lacks: list[Lack] = []
    if base < 0 and len(own) > 1:
        base = 0  # side by side, over the days all have
    subjects = []
    for one in own:
        figures = _since(one, base, amount) if base >= 0 else {}
        if not figures:  # no close so far back, or no company of a Sector has one at both ends
            day = shared[base] if asked is None else asked
            lacks.append(Lack(one.name, "return", f"a close by {day}", int(one.known().sum())))
        if 0 <= turn < last and np.isfinite(came := one.path(turn, last)[-1]):
            days = shared[turn].item(), shared[-1].item()
            figures["return_this_year"] = Figure(float(came) - 1.0, *days, last - turn)
        else:
            needs, has = f"a close by {new_year}", int(one.known().sum())
            lacks.append(Lack(one.name, "return_this_year", needs, has))
        moves, short = _moves(one)
        subjects.append(Subject(one.name, one.title, figures | moves, {}))
        lacks += short
    held = _held(book_now) if any(one.kind in {"SHARE", "BOOK"} for one in own) else None
    subjects = [
        Subject(told.name, told.title, told.figures | _of_the_book(one, held), facts)
        for one, told in zip(own, subjects, strict=True)
        for facts in [_facts(one, held, last_filings)]
    ]
    late = [one for one in found if one.sessions[-1] > shared[-1]]
    return Told(
        sentence=_sentence(own, subjects, base, asked, say),
        basis="OPEN_TO_OPEN" if opens else "CLOSE_TO_CLOSE",
        subjects=subjects,
        lacks=lacks,
        deceives=_deceives(own, subjects, base, asked, bool(late), say),
        following=_following(own, held, base),
    )


def _day(since: str, last: np.datetime64) -> np.datetime64:
    try:
        day = np.datetime64(date.fromisoformat(since))
    except ValueError as error:
        raise NotHeld("analysis.day_invalid", asked=since) from error
    if day >= last:
        raise NotHeld("analysis.no_close_since", asked=since)
    return day


def _base(
    sessions: NDArray[np.datetime64], priced: NDArray[np.intp], asked: np.datetime64, opens: bool
) -> int:
    """The row to count from, of those all have a price on: the day's own close or the last before
    it, or the first open after that close; -1 where there is none so far back."""
    after = int(np.searchsorted(sessions[priced], asked, side="right"))
    if not opens:
        return int(priced[after - 1]) if after else -1
    return -1 if after == 0 and sessions[0] - asked > _GAP else int(priced[after])


def _since(one: Course, base: int, amount: float | None) -> dict[str, Figure]:
    """What it came to since a close, and SPY over the same days."""
    last = len(one.sessions) - 1
    path = one.path(base, last)
    if not np.isfinite(path[-1]):
        return {}
    low, high = _deepest(path)

    def rests(value: float, first: int = 0, end: int = last - base) -> Figure:
        days = one.sessions[base + first], one.sessions[base + end]
        return Figure(float(value), days[0].item(), days[1].item(), end - first)

    found = {
        "return": rests(path[-1] - 1.0),
        "deepest_fall_since": rests(path[low] / path[high] - 1.0, high, low),
    }
    if one.price is not None:
        found["return_by_price"] = rests(one.price[last] / one.price[base] - 1.0)
        found["last_price"] = Figure(float(one.price[last]), last=one.sessions[last].item())
    if one.kind != "INDEX" and np.isfinite(one.index[[base, last]]).all():
        found["index_return"] = rests(one.index[last] / one.index[base] - 1.0)
    if amount is not None:
        found["worth"] = rests(amount * path[-1])
        if one.price is not None:
            found["worth_by_price"] = rests(amount * one.price[last] / one.price[base])
    return found


def _deepest(path: Array) -> tuple[int, int]:
    """The row a path fell deepest to, and the row of its high before that."""
    low = int(np.nanargmin(path / np.fmax.accumulate(path)))
    return low, int(np.nanargmax(path[: low + 1]))


def _moves(one: Course) -> tuple[dict[str, Figure], list[Lack]]:
    """How it moves: its last day among all its days, its swing, its deepest fall and its bad days
    and months; and what it has too few days for."""
    came, days, count = one.daily(), one.sessions, len(one.sessions)
    seen = np.isfinite(came)
    daily, held = came[seen], int(seen.sum())
    last = days[-1].item()
    found, lacks = {}, []
    if held:
        first, bad = days[int(np.argmax(seen))].item(), daily <= FALL
        share = float(bad.mean())
        found = {
            "falls_of_5pct": Figure(float(bad.sum()), first, last, held),
            "share_of_falls_of_5pct": Figure(
                share, first, last, held, sqrt(share * (1.0 - share) / held)
            ),
        }
    if held and seen[-1]:
        stands = float(percentileofscore(daily, daily[-1], "mean")) / 100.0
        found["last_day"] = Figure(float(daily[-1]), days[-2].item(), last, 1)
        found["last_day_stands"] = Figure(stands, first, last, held)
    else:
        lacks += [Lack(one.name, name, "a price the session before", held) for name in _OF_A_DAY]
    begun = max(0, count - 1 - YEAR)
    year = one.path(begun, count - 1)
    swing, fall = swing_and_fall(year, YEAR)
    if swing is not None and fall is not None:
        low, high = _deepest(year)
        found["volatility_annualized"] = Figure(
            swing, days[begun].item(), last, YEAR, _swings_error(swing, year[1:] / year[:-1] - 1.0)
        )
        found["deepest_fall"] = Figure(
            -abs(fall), days[begun + high].item(), days[begun + low].item(), low - high
        )
    else:
        needs, has = f"{YEAR + 1} sessions in a row", int(np.isfinite(year).sum())
        lacks += [Lack(one.name, name, needs, has) for name in _OF_A_YEAR]
    ends = _month_ends(one)
    months = [
        (a, b, worth - 1.0)
        for a, b in pairwise(ends)
        if np.isfinite(worth := float(one.path(a, b)[-1]))
    ]
    if len(months) >= MONTHS:
        ordered = sorted(months, key=lambda month: month[2])
        a, b, worst = ordered[0]
        tail = [month[2] for month in ordered[: ceil(len(months) / MONTHS)]]
        found["worst_month"] = Figure(worst, days[a].item(), days[b].item(), len(months))
        found["mean_of_worst_months"] = Figure(
            float(np.mean(tail)), days[months[0][0]].item(), days[months[-1][1]].item(), len(tail)
        )
    else:
        lacks += [
            Lack(one.name, name, f"{MONTHS} whole months", len(months)) for name in _OF_MONTHS
        ]
    if one.traded is not None:
        kept = np.flatnonzero(np.isfinite(one.traded))[-TRADED:]
        mean = float(one.traded[kept].mean())
        found["traded_a_day"] = Figure(mean, days[kept[0]].item(), last, len(kept))
    return found, lacks


def _swings_error(swing: float, came: Array) -> float | None:
    """The error of a deviation, by how fat the returns' own tails are; None for a price that never
    moved, whose tails say nothing."""
    tails = float(kurtosis(came, fisher=False)) if np.ptp(came) > 0 else float("nan")
    return swing / 2.0 * sqrt(max(tails - 1.0, 0.0) / YEAR) if np.isfinite(tails) else None


_OF_A_DAY: Final = ("last_day", "last_day_stands")
_OF_A_YEAR: Final = ("volatility_annualized", "deepest_fall")
_OF_MONTHS: Final = ("worst_month", "mean_of_worst_months")


def _month_ends(one: Course) -> list[int]:
    """The rows each month but the last has its last price on: a whole month lies between two of
    them."""
    rows = np.flatnonzero(one.known())
    month = one.sessions[rows].astype("datetime64[M]")
    return [int(rows[at]) for at in np.flatnonzero(month[1:] != month[:-1])]


def _held(book_now: Callable[[], BookNow]) -> BookNow | None:
    try:
        return book_now()
    except NotHeld:
        return None


def _of_the_book(one: Course, held: BookNow | None) -> dict[str, Figure]:
    """How many companies the book holds, and the largest one's weight."""
    if one.kind != "BOOK" or held is None:
        return {}
    found = {"holdings": Figure(float(len(held.weights)), last=held.day)}
    if held.weights:
        found["largest_weight"] = Figure(max(held.weights.values()), last=held.day)
    return found


def _facts(
    one: Course, held: BookNow | None, last_filings: Callable[[str], tuple[Filing, ...]]
) -> dict[str, Any]:
    """What is told beside the numbers: of a share its Sector, its last filings and its place in
    the book, and of the book its largest holding."""
    if one.kind == "BOOK" and held is not None:
        largest = {"largest": next(iter(held.weights))} if held.weights else {}
        return largest | {"positions_for": held.day.isoformat()}
    if one.kind != "SHARE":
        return {}
    told: dict[str, Any] = {} if one.sector is None else {"sector": one.sector}
    told["filings"] = [
        {
            "form": filing.form,
            "public": filing.public.isoformat(),
            "period": None if filing.period is None else filing.period.isoformat(),
            "title": filing.title,
        }
        for filing in last_filings(one.name)
    ]
    if held is not None and (weight := held.weights.get(one.name)) is not None:
        told["in_the_book"] = {
            "weight": round(weight, 6),
            "rank": [*held.weights].index(one.name) + 1,
            "of": len(held.weights),
            "positions_for": held.day.isoformat(),
        }
    return told


def _percent(value: float, signed: bool = True) -> str:
    return f"{100 * value:{'+' if signed else ''}.1f}%"


def _sentence(
    own: Sequence[Course], told: Sequence[Subject], base: int, asked: np.datetime64 | None, say: Say
) -> str:
    """Each one's return and its swing, and the index's return, as one sentence. The days a swing
    is taken over are said once where the return is over the same."""
    sessions = own[0].sessions
    days = len(sessions) - 1 - base
    same = "_in_them" if asked is None and days == YEAR else ""

    def said(title: str, figures: Mapping[str, Figure], came: str) -> str:
        words = {"title": title}
        if came in figures:
            words["came"] = _percent(figures[came].value)
        if "deepest_fall" in figures and came == "return":
            words["swing"] = _percent(figures["volatility_annualized"].value, signed=False)
            words["fall"] = _percent(figures["deepest_fall"].value)
        key = "one_" + "_".join([*words][1:] or ["untold"])
        return say(key + (same if "swing" in words else ""), **words)

    parts = [
        said(say("index") if one.name == "SPY" else one.title, one.figures, "return")
        for one in told
    ]
    beside = next((one.figures for one in told if "index_return" in one.figures), None)
    if beside is not None:
        parts.append(said(say("index"), beside, "index_return"))
    whole = reduce(lambda a, b: say("then", a=a, b=b), parts)
    if base < 0:
        return say("no_price_by", day=str(asked), said=whole)
    if asked is None:
        return say("lately", days=days, last=str(sessions[-1]), said=whole)
    return say("since", day=str(sessions[base]), said=whole)


def _deceives(
    own: Sequence[Course],
    told: Sequence[Subject],
    base: int,
    asked: np.datetime64 | None,
    late: bool,
    say: Say,
) -> list[str]:
    """What would mislead a reader of these very figures."""
    sessions, found = own[0].sessions, []
    if len(sessions) - 1 - base < FEW and base >= 0:
        found.append(say("few_days", days=len(sessions) - 1 - base))
    if asked is not None and base == 0 and sessions[0] > asked:
        found.append(say("shorter", asked=str(asked), day=str(sessions[0])))
    if late:
        found.append(say("late", day=str(sessions[-1])))
    if any(one.kind == "SECTOR" for one in own):
        found.append(say("todays_list"))
    for one in own:
        if one.kind in {"BOOK", "STRATEGY"}:
            whose = {"title": one.title, "bps": one.cost}
            lived = one.lived and one.lived.isoformat()
            found.append(say("lived", day=lived, **whose) if lived else say("replayed", **whose))
    months = [one.figures["worst_month"].count for one in told if "worst_month" in one.figures]
    if months:
        found.append(say("no_limit", months=months[0]))
    return found


def _following(own: Sequence[Course], held: BookNow | None, base: int) -> dict[str, dict[str, Any]]:
    """What to ask next."""
    found: dict[str, dict[str, Any]] = {}
    first, only = own[0], len(own) == 1
    if base < 0:
        day = first.sessions[0].item().isoformat()
        whole = {"operation": "ANALYZE_LOOK", "names": [first.name], "since": day}
        found["since_its_first_day"] = whole
    elif only and first.sector is not None:
        names = [first.name, f"sector:{first.sector}"]
        found["beside_its_sector"] = {"operation": "ANALYZE_COMPARE", "names": names}
    if held is not None and any(one.kind == "BOOK" or one.name in held.weights for one in own):
        found["the_books_risk"] = {"operation": "BOOK_RISK", "task_id": held.task}
    return found
