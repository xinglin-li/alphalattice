"""The range each thing named will likely end in, its swing and the money traded in it, with how
often such ranges held."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import date
from functools import reduce
from math import sqrt
from typing import Any, Final

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from numpy.typing import NDArray
from scipy.special import ndtri

from alphalattice.capabilities.quant.level_paths import exponential_average
from alphalattice.investment.risk_research.contracts import DEFAULT_EWMA_DECAY
from alphalattice.protocols.plugin_contract.readers import Course, Forecast, further
from alphalattice.protocols.plugin_contract.tool import Figure, Lack, Say, Subject, Told

type Array = NDArray[np.float64]

SPANS: Final = {"day": 1, "week": 5, "month": 21}
CHANCE: Final = 0.8
"""How often a range is meant to hold."""
ENDS: Final = ((1.0 - CHANCE) / 2.0, (1.0 + CHANCE) / 2.0)
NORMAL: Final = ndtri(ENDS)
"""The same two ends of the normal curve, in volatilities."""
BEGIN: Final = 63
"""The sessions the swing begins from, as the risk model's does."""
TAIL: Final = 252
"""The sessions the ends of a range are read from."""
_NEEDS: Final = f"{BEGIN + TAIL} daily returns"
"""What a range needs of the days before it."""
USED: Final = 500
"""The most returns a range is worked out from."""
WINDOW: Final = 2520
"""The most sessions looked back on, ten years, whatever the span."""
FEWEST: Final = 10
"""The fewest spans looked back on that say how often a range held."""
METHOD: Final = "fading_swing_own_ends"
"""The way a range is worked out: `_range`. Another takes its place by the marks alone, so each
range is kept with the name of the one that made it."""
LUCK: Final = 2.0
"""The errors past which the share of ranges that held differs from the chance aimed at."""
RISEN: Final = 5
"""The last sessions whose moves are set beside the swing before them."""
GROWN: Final = 1.8
"""How many times that swing they are from where on it is said to have risen."""
LARGE: Final = 1.35
"""How many times that swing the middle one of them is too, so that one jump is no rise: it leaves
the range too wide, not too narrow. Of made-up prices whose swing never changed 1% are said to have
risen, of those with fat tails 2%, and of those whose swing grew two and a half times 59%."""
LATE: Final = 5
"""The sessions a thing with no close on its settling day has to find one."""
SAID: Final = 5
"""The earlier ranges told in full."""


def answer(
    *,
    names: Sequence[str],
    say: Say,
    courses: Callable[[Sequence[str]], tuple[Course, ...]],
    said_ranges: Callable[[str], tuple[Forecast, ...]],
    session_after: Callable[[date, int], date],
    keep: Callable[[Forecast], Forecast | None],
    ahead: str = "day",
) -> Told:
    """Where each thing named will likely end, all from the last close that those still trading
    have; one that stopped trading before it, from its own last.

    Args:
        names: One to five of them.
        say: The tool's words in the language asked.
        courses: What a dollar in each came to.
        said_ranges: The ranges said here before of a listing or a Sector.
        session_after: The exchange's session so many after a day.
        keep: Writes a range down, and gives back the one that stands: the first said of its thing,
            day and span. None where the market has opened since, and none was said before.
        ahead: How far: `day`, `week` or `month`.
    """
    sessions, found = SPANS[ahead], courses(names)
    trade = [
        one.sessions[-1]
        for one in found
        if one.kind != "FILE" and one.sessions[-1] == (one.market or one.sessions[-1])
    ]
    close = min(trade) if trade else max(one.sessions[-1] for one in found)
    # one whose first close comes after has no day before it to say a range from
    # a person's file has a clock of its own, and is told from its own last day
    late = [one for one in found if one.kind != "FILE" and one.sessions[0] > close]
    lacks = [Lack(one.name, "range", _NEEDS, 0) for one in late]
    begins = [one for one in found if one not in late]
    own = [
        one if one.kind == "FILE" else one.on(one.sessions[one.sessions <= close]) for one in begins
    ]
    ahead_of = further([one for one in found if one.kind != "FILE"], close)
    subjects: list[Subject] = []
    begun: dict[str, list[str]] = {}  # by last close, those the market has opened on since
    for one, whole in zip(own, begins, strict=True):
        day, of = one.sessions[-1].item(), one.listing or one.name
        settles = session_after(day, sessions)
        priced = whole.known()  # read once: one's own sessions are the first of these
        known = priced[: len(one.sessions)]
        figures, short = _foretold(one, sessions, known)
        kept = one.kind != "FILE"  # nothing of a person's file is written down
        earlier = said_ranges(of) if kept else ()
        facts: dict[str, Any] = {"settles": settles.isoformat()}
        if "low" in figures:
            ends = figures["low"].value, figures["high"].value
            own_range = Forecast(of, one.name, day, settles, sessions, *ends, CHANCE, METHOD)
            stands = keep(own_range) if kept else None
            if stands is None and kept:
                begun.setdefault(day.isoformat(), []).append(one.title)
            elif stands is not None:  # what was said first is what it is held to
                figures |= _priced(one, stands.low, stands.high, figures)
            facts["method"] = {"name": (stands or own_range).method, "how": say("method")}
            facts["kept"] = stands is not None
        # by the market's days, so one said at a share's very last price is seen to its end too
        since = whole.market or whole.sessions[-1].item()
        rows = np.flatnonzero(priced)
        days = whole.sessions[rows]
        marks = [
            (said, _marked(said, whole, rows, days, session_after))
            for said in earlier
            if said.said < since
        ]
        settled = [
            (said.said, mark["held"])
            for said, mark in marks
            if said.sessions == sessions and mark["state"] == "SETTLED"
        ]
        if settled:
            share = sum(held for _, held in settled) / len(settled)
            figures["held_since"] = Figure(
                share, settled[-1][0], whole.sessions[-1].item(), len(settled)
            )
        facts["said_before"] = [mark for _, mark in marks[:SAID]]
        lacks += short
        subjects.append(Subject(one.name, one.title, figures, facts))
    return Told(
        sentence=_sentence(own, subjects, say),
        basis="CLOSE_TO_CLOSE",
        subjects=subjects,
        lacks=lacks,
        deceives=[
            say("begun", title=reduce(lambda a, b: say("also", a=a, b=b), titles), day=day)
            for day, titles in begun.items()
        ]
        + ([say("late", day=str(close), **ahead_of)] if ahead_of else [])
        + _deceives(own, subjects, say),
        following={
            f"a_{span}_ahead": {
                "operation": "ANALYZE_FORETELL",
                "names": [one.name for one in own],
                "ahead": span,
            }
            for span in SPANS
            if span != ahead
        }
        | ({"the_newest_prices": {"operation": "DATA_UPDATE_PLAN"}} if begun else {}),
    )


def _foretold(
    one: Course, sessions: int, known: NDArray[np.bool_]
) -> tuple[dict[str, Figure], list[Lack]]:
    """One thing's range, its volatility and the money traded over the sessions ahead, and how
    often the same way held on its last ones; and what it has too few days for."""
    daily, last = one.daily(), len(one.sessions) - 1
    seen = np.isfinite(daily)
    came, needs = np.log1p(daily[seen])[-USED:], BEGIN + TAIL
    if (has := len(came)) < needs:
        return {}, [Lack(one.name, "range", _NEEDS, has)]
    if (found := _range(came, sessions)) is None:
        return {}, [Lack(one.name, "range", "a price that moves", has)]
    swing, low, high = found
    rests = one.sessions[1:][seen][-USED:][0].item(), one.sessions[last].item(), has
    figures = {"volatility_over_the_span": Figure(swing, *rests)}
    figures |= _priced(one, low, high, {"low": Figure(low, *rests), "high": Figure(high, *rests)})
    begun, held = _looked_back(one, sessions, known)
    lacks = []
    if len(held) >= FEWEST:
        share = sum(held) / len(held)
        error = sqrt(share * (1.0 - share) / len(held))
        first = one.sessions[begun].item()
        figures["held_before"] = Figure(share, first, rests[1], len(held), error)
    else:
        lacks.append(Lack(one.name, "held_before", f"{FEWEST} spans to look back on", len(held)))
    if one.traded is not None:
        figures |= _traded(one, sessions)
    return figures, lacks


def _priced(one: Course, low: float, high: float, rests: Mapping[str, Figure]) -> dict[str, Figure]:
    """The two ends of a range, and beside them the prices they put on the last close."""
    ends, last = {"low": low, "high": high}, one.sessions[-1].item()
    found = {
        name: replace(rests[name], value=end) if name in rests else Figure(end, last=last)
        for name, end in ends.items()
    }
    if one.price is not None:
        close = float(one.price[-1])
        found |= {
            f"{name}_price": Figure(close * (1 + end), last=last) for name, end in ends.items()
        }
    return found


def _range(came: Array, sessions: int) -> tuple[float, float, float] | None:
    """The method: from the last `USED` log returns, the volatility over the sessions ahead and
    the two ends of the return; None where the price never moved."""
    came = came[-USED:]
    start = float(np.var(came[:BEGIN], ddof=1))
    past = np.square(came[BEGIN:])
    swing = np.sqrt(exponential_average(past, start=start, decay=DEFAULT_EWMA_DECAY))
    if not swing.all():
        return None
    over = float(swing[-1]) * sqrt(sessions)
    low, high = np.expm1(_ends((came[BEGIN:] / swing[:-1])[-TAIL:], sessions) * over)
    return over, round(float(low), 6), round(float(high), 6)  # as it is kept, so it reads alike


def _looked_back(one: Course, sessions: int, known: NDArray[np.bool_]) -> tuple[int, list[bool]]:
    """The row the first span looked back on begins at, and whether the range held on each. They
    are spans of the exchange's sessions, from the last close back over `WINDOW` of them or to
    where the days before are too few, and none overlaps another; each range is worked out from
    the days before its own alone. One that lacks a price on any of its sessions is passed."""
    daily, last = one.daily(), len(one.sessions) - 1
    seen, logs = np.isfinite(daily), np.log1p(daily)
    first, held = last, []
    for row in range(last - sessions, max(-1, last - WINDOW - 1), -sessions):
        came = logs[:row][seen[:row]]
        if len(came) < BEGIN + TAIL or (found := _range(came, sessions)) is None:
            break
        if known[row : row + sessions + 1].all():
            first = row
            held.append(found[1] <= _moved(one, row, row + sessions) <= found[2])
    return first, held


def _moved(one: Course, begun: int, at: int) -> float:
    """What came of a range said at one row by another, looked back on or said here alike: the
    return of what was bought at the first and left."""
    return float(one.path(begun, at)[-1]) - 1.0


def _ends(moves: Array, sessions: int) -> Array:
    """The two ends of a range, in volatilities: those the moves themselves had, and over a longer
    span closer to the normal curve's, as a sum of many days comes to look."""
    own = np.quantile(moves, ENDS)
    kept = 1.0 / sqrt(sessions)
    return np.asarray(kept * own + (1.0 - kept) * NORMAL)


def _traded(one: Course, sessions: int) -> dict[str, Figure]:
    """The money traded a day over the sessions ahead: the fading average of its log, and beside
    it how far the last `TAIL` spans came from what that average said."""
    assert one.traded is not None
    seen = np.isfinite(one.traded)
    traded, dates = np.maximum(one.traded[seen], 1.0)[-USED:], one.sessions[seen][-USED:]
    logs = np.log(traded)
    level = exponential_average(
        logs[BEGIN:], start=float(logs[:BEGIN].mean()), decay=DEFAULT_EWMA_DECAY
    )
    spans = np.log(sliding_window_view(traded[BEGIN:], sessions).mean(axis=1))
    missed = (spans - level[: len(spans)])[-TAIL:]
    low, middle, high = np.exp(level[-1] + np.quantile(missed, (ENDS[0], 0.5, ENDS[1])))
    days = dates[0].item(), dates[-1].item(), len(traded)
    return {
        "traded_middle": Figure(float(middle), *days),
        "traded_low": Figure(float(low), *days),
        "traded_high": Figure(float(high), *days),
    }


def _marked(
    said: Forecast,
    one: Course,
    rows: NDArray[np.intp],
    days: NDArray[np.datetime64],
    session_after: Callable[[date, int], date],
) -> dict[str, Any]:
    """An earlier range beside what came, as the prices say it now."""
    told: dict[str, Any] = {
        "said": said.said.isoformat(),
        "settles": said.settles.isoformat(),
        "low": said.low,
        "high": said.high,
        "state": "OPEN",
    }
    begun = int(np.searchsorted(days, np.datetime64(said.said)))
    at = int(np.searchsorted(days, np.datetime64(said.settles)))
    latest = session_after(said.settles, LATE)
    if at == len(days):  # it has had no price since; the market's own days say whether it is late
        late = (one.market or days[-1].item()) >= latest
        return told | ({"state": "NOT_SETTLED"} if late else {})
    came = _moved(one, int(rows[begun]), int(rows[at]))
    if days[at].item() > latest or days[begun].item() != said.said or not np.isfinite(came):
        return told | {"state": "NOT_SETTLED"}
    held = said.low <= came <= said.high
    return told | {"state": "SETTLED", "came": round(came, 6), "held": held}


def _off(share: float, count: int) -> bool:
    """Whether the share of ranges that held is further from the chance aimed at than luck is."""
    return abs(share - CHANCE) > LUCK * sqrt(CHANCE * (1.0 - CHANCE) / count)


def _risen(one: Course) -> float | None:
    """How many times the swing before them the returns of the last `RISEN` sessions are, where
    that is a rise and each of these sessions has one."""
    daily = one.daily()
    if not np.isfinite(daily[-RISEN:]).all():
        return None
    came = np.log1p(daily[np.isfinite(daily)])[-USED:]
    before, last = came[:-RISEN], came[-RISEN:]
    start = float(np.var(before[:BEGIN], ddof=1))
    past = np.square(before[BEGIN:])
    swing = np.sqrt(exponential_average(past, start=start, decay=DEFAULT_EWMA_DECAY))[-1]
    times = float(np.sqrt(np.mean(np.square(last))) / swing) if swing > 0 else 0.0
    return times if times >= GROWN and np.median(np.abs(last)) >= LARGE * swing else None


def _percent(value: float) -> str:
    return f"{100 * value:+.1f}%"


def _sentence(own: Sequence[Course], told: Sequence[Subject], say: Say) -> str:
    """Each one's range and how such ranges held, a sentence each."""
    parts = []
    for one, subject in zip(own, told, strict=True):
        figures = subject.figures
        if "low" not in figures:
            parts.append(say("one_untold", title=one.title))
            continue
        words = {
            "title": one.title,
            "day": one.sessions[-1].item().isoformat(),
            "settles": subject.facts["settles"],
            "low": _percent(figures["low"].value),
            "high": _percent(figures["high"].value),
        }
        if "low_price" in figures:
            words |= {
                "low_price": f"{figures['low_price'].value:,.2f}",
                "high_price": f"{figures['high_price'].value:,.2f}",
            }
        key = "one_priced" if "low_price" in figures else "one"
        before = figures.get("held_before")
        count = 0 if before is None else before.count or 0
        held = 0 if before is None else round(before.value * count)
        if before is not None and _off(before.value, count):
            said = say(f"{key}_off", **words, share=f"{before.value:.0%}", held=held, count=count)
        else:
            said = say(key, **words)
            if before is not None:
                said = say("held", said=said, held=held, count=count)
        if (times := _risen(one)) is not None:
            said = say("risen", said=said, times=f"{times:.1f}")
        parts.append(said)
    return say("end", said=reduce(lambda a, b: say("then", a=a, b=b), parts))


def _deceives(own: Sequence[Course], told: Sequence[Subject], say: Say) -> list[str]:
    """What would mislead a reader of these very figures."""
    found = [say("direction")]
    if days := [str(one.facts["settles"]) for one in told if "low" in one.figures]:
        found.append(say("news", settles=max(days)))
    if any(one.kind == "SECTOR" for one in own):
        found.append(say("todays_list"))
    return found
