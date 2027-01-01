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

from alphalattice.capabilities.portfolio_backtesting.active_metrics import TRADING_SESSIONS_PER_YEAR
from alphalattice.capabilities.quant.level_paths import YEAR_OF_SESSIONS, swing_and_fall
from alphalattice.protocols.plugin_contract.readers import (
    BookNow,
    Course,
    Filing,
    MarketQuote,
    NotHeld,
    PriceWindows,
    courses_through,
    further,
)
from alphalattice.protocols.plugin_contract.tool import (
    AnswerWarning,
    Figure,
    Lack,
    Say,
    Subject,
    Told,
    ending_first,
)

type Array = NDArray[np.float64]

YEAR: Final = YEAR_OF_SESSIONS
"""The sessions counted where no day is named; and those a swing and its deepest fall are taken
over, as an opened company's page does."""
TRADED: Final = 20
"""The sessions the money traded a day is the mean of, as on that page."""
FALL: Final = -0.05
"""A bad day: a loss of a twentieth or more."""
MONTHS: Final = 20
"""The fewest whole months that have a worst twentieth."""
MONTH: Final = 21
_GAP: Final = np.timedelta64(5, "D")
"""The longest the market is closed for: a first open this near a day follows its close."""
FEW: Final = 63
"""The sessions below which a return says little."""


def holdings_question(
    names: Sequence[str],
    *,
    since: str | None = None,
    until: str | None = None,
    amount: float | None = None,
) -> bool:
    """Whether the question asks only for the book's delivered positions."""
    return (
        len(names) == 1
        and names[0].strip().casefold() == "book"
        and since is None
        and until is None
        and amount is None
    )


def answer(
    *,
    names: Sequence[str],
    say: Say,
    courses: Callable[[Sequence[str]], tuple[Course, ...] | PriceWindows],
    book_now: Callable[[], BookNow],
    last_filings: Callable[[str], tuple[Filing, ...]],
    since: str | None = None,
    until: str | None = None,
    amount: float | None = None,
    market_quote: Callable[..., MarketQuote | None] | None = None,
) -> Told:
    """What has become of each thing named, side by side over the days all of them have.

    Args:
        names: One to five of them.
        say: The tool's words in the language asked.
        courses: What a dollar in each came to.
        book_now: The research positions selected for this answer.
        last_filings: A company's last filings.
        since: The day to count from, at its close; the last 252 sessions where left out.
        until: The ending close; the newest one where left out.
        amount: Dollars put in at that close.
        market_quote: The local close of a single name on an asked-about market, where applicable.
    """
    if holdings_question(names, since=since, until=until, amount=amount):
        try:
            delivered = book_now()
        except NotHeld as error:
            if str(error) == "analysis.nothing_at_work":
                key = (
                    "holdings_none"
                    if error.said.get("next_action") == "BEGIN_A_FIRST_USE"
                    else "holdings_none_held"
                )
                raise NotHeld(str(error), **(error.said | {"detail": say(key)})) from error
            raise
        return _holdings_only(delivered, say)
    end = {} if until is None else {"since": since, "until": until}
    if len(names) == 1 and market_quote is not None and (quote := market_quote(names[0], **end)):
        return _quote(quote, say, until=until)
    found = courses(names)
    if isinstance(found, PriceWindows):
        return _price_only(found, amount, say, until=until)
    if until is not None:
        found = courses_through(found, since, until)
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
    index = _index_since(own[0], base) if base >= 0 else {}
    for original, one in zip(found, own, strict=True):
        figures = _since(one, base, amount) if base >= 0 else {}
        if figures and one.kind != "INDEX":
            figures |= index
        if not figures:  # no close so far back, or no company of a Sector has one at both ends
            day = shared[base] if asked is None else asked
            lacks.append(Lack(one.name, "return", f"a close by {day}", int(one.known().sum())))
        earliest = max(base, 0) if until is not None else 0
        if earliest <= turn < last and np.isfinite(came := one.path(turn, last)[-1]):
            days = shared[turn].item(), shared[-1].item()
            figures["return_this_year"] = Figure(float(came) - 1.0, *days, last - turn)
        else:
            needs, has = f"a close by {new_year}", int(one.known().sum())
            lacks.append(Lack(one.name, "return_this_year", needs, has))
        window = one.on(shared[earliest:]) if until is not None else one
        moves, short = _moves(window, bounded=until is not None)
        if until is None:
            swing, history = _swing_at_market(original)
        else:
            swing, history = _relative_volatility(window.daily(), window.sessions)
        subjects.append(
            Subject(one.name, one.title, figures | moves | swing, {"volatility_history": history})
        )
        lacks += short
    held = (
        _held(book_now)
        if until is None and any(one.kind in {"SHARE", "BOOK"} for one in own)
        else None
    )
    subjects = [
        Subject(
            told.name,
            told.title,
            told.figures | (_holding_figures(held) if one.kind == "BOOK" and held else {}),
            facts | told.facts,
        )
        for one, told in zip(own, subjects, strict=True)
        for facts in [_facts(one, held, last_filings, until=until)]
    ]
    late = further(found, shared[-1])
    return Told(
        sentence=ending_first(
            say,
            _sentence(own, subjects, base, asked, say, bounded=until is not None),
            shared[-1].item(),
            until,
        ),
        basis="OPEN_TO_OPEN" if opens else "CLOSE_TO_CLOSE",
        subjects=subjects,
        lacks=lacks,
        deceives=_deceives(own, subjects, base, asked, late, say),
        following=_following(own, held, base) if until is None else {},
        warnings=_live_history(own, shared[-1].item(), say),
    )


def _price_only(found: PriceWindows, amount: float | None, say: Say, *, until: str | None) -> Told:
    """Describe what the prices did, with the source's close and its actual days."""
    subjects, sentences = [], []
    for share in found.shares:
        days, values = zip(*share.closes, strict=True)
        close = np.asarray(values, dtype=np.float64)
        first, last, count = days[0], days[-1], len(days) - 1
        came = close[-1] / close[0] - 1.0
        low, high = _deepest(close)
        figures = {
            "return_by_price": Figure(came, first, last, count),
            "last_price": Figure(close[-1], last=last),
            "deepest_fall_since": Figure(
                close[low] / close[high] - 1.0, days[high], days[low], low - high
            ),
        }
        if count > 1:
            daily = close[1:] / close[:-1] - 1.0
            figures["volatility_annualized"] = Figure(
                float(daily.std(ddof=1) * np.sqrt(YEAR)), first, last, count
            )
        if amount is not None:
            figures["worth_by_price"] = Figure(amount * (1.0 + came), first, last, count)
        subjects.append(
            Subject(
                share.symbol,
                share.symbol,
                figures,
                {
                    "source": share.source,
                    "first_day": str(first),
                    "last_day": str(last),
                    "price_basis": "regular_session_last_trade",
                    "dividends_included": False,
                    "available": "next_morning",
                },
            )
        )
        sentences.append(
            say(
                "fallback_return", name=share.symbol, came=_percent(came), price=f"{close[-1]:,.2f}"
            )
        )
    first = str(found.shares[0].closes[0][0])
    last = str(found.shares[0].closes[-1][0])
    sentences.append(say("fallback_basis", first=first, last=last))
    sentence = ending_first(say, " ".join(sentences), found.shares[0].closes[-1][0], until)
    return Told(sentence, "CLOSE_TO_CLOSE", subjects)


def _quote(one: MarketQuote, say: Say, *, until: str | None) -> Told:
    """Give the completed interval's price and source basis in the market's terms."""
    unit = "GBp" if (one.currency, one.scale) == ("GBP", 0.01) else one.currency
    basis = say(
        {
            "split_adjusted": "quote_split_adjusted",
            "unadjusted": "quote_as_traded",
            "as_traded": "quote_as_traded",
            "indicative": "quote_indicative",
            "vendor_chain": "quote_vendor_chain",
        }[one.basis]
    )
    exchange_close = one.day_ends == "exchange_close"
    sentence = say(
        "market_close" if exchange_close else "market_day_end",
        name=one.symbol,
        price=one.price,
        unit=unit,
        day=one.day,
        basis=basis,
    )
    caveats = [say("market_quote_only")]
    if until is None and one.day < one.through:
        caveats.insert(0, say("market_quote_missing", day=one.through))
    facts = {
        "market": one.market,
        "day": str(one.day),
        "closed_at" if exchange_close else "ended_at": one.ends_at.isoformat(),
        "through": str(one.through),
        "price": one.price,
        "quote_unit": unit,
        "quote_scale": one.scale,
        "currency": one.currency,
        "price_basis": one.basis,
    }
    return Told(
        ending_first(say, sentence, one.day, until),
        "CLOSE_TO_CLOSE" if exchange_close else "DAY_END",
        [Subject(one.symbol, one.symbol, {}, {"market_quote": facts})],
        deceives=caveats,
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
    """What it came to since a close."""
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
    if amount is not None:
        found["worth"] = rests(amount * path[-1])
        if one.price is not None:
            found["worth_by_price"] = rests(amount * one.price[last] / one.price[base])
    return found


def _index_since(one: Course, base: int) -> dict[str, Figure]:
    """SPY over the days of the answer, from its first close to its last, or to SPY's own last
    where that stands before."""
    if np.isnan(one.index[base]):
        return {}
    end = int(np.flatnonzero(np.isfinite(one.index))[-1])
    if end == base:
        return {}
    came = float(one.index[end] / one.index[base] - 1.0)
    days = one.sessions[base].item(), one.sessions[end].item()
    return {"index_return": Figure(came, *days, end - base)}


def _deepest(path: Array) -> tuple[int, int]:
    """The row a path fell deepest to, and the row of its high before that."""
    low = int(np.nanargmin(path / np.fmax.accumulate(path)))
    return low, int(np.nanargmax(path[: low + 1]))


def _moves(one: Course, *, bounded: bool = False) -> tuple[dict[str, Figure], list[Lack]]:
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
        from scipy.stats import percentileofscore  # lazy: only an answer

        stands = float(percentileofscore(daily, daily[-1], "mean")) / 100.0
        found["last_day"] = Figure(float(daily[-1]), days[-2].item(), last, 1)
        found["last_day_stands"] = Figure(stands, first, last, held)
        before = came[-1 - MONTH : -1]  # a session with no price among them leaves it untold
        swing = float(np.std(before, ddof=1)) if len(before) == MONTH else 0.0
        if swing > 0:
            began = days[-1 - MONTH].item()
            times = abs(float(daily[-1])) / swing
            found["last_day_in_swings"] = Figure(times, began, last, MONTH)
    else:
        lacks += [Lack(one.name, name, "a price the session before", held) for name in _OF_A_DAY]
    span = max(2, count - 1) if bounded else YEAR
    begun = max(0, count - 1 - span)
    year = one.path(begun, count - 1)
    swing, fall = swing_and_fall(year, span)
    if swing is not None and fall is not None:
        low, high = _deepest(year)
        found["volatility_annualized"] = Figure(
            swing, days[begun].item(), last, span, swings_error(swing, year[1:] / year[:-1] - 1.0)
        )
        found["deepest_fall"] = Figure(
            -abs(fall), days[begun + high].item(), days[begun + low].item(), low - high
        )
    else:
        needs, has = f"{span + 1} sessions in a row", int(np.isfinite(year).sum())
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
    if one.traded is not None and np.isfinite(one.traded).any():
        kept = np.flatnonzero(np.isfinite(one.traded))[-TRADED:]
        mean = float(one.traded[kept].mean())
        found["traded_a_day"] = Figure(mean, days[kept[0]].item(), last, len(kept))
    return found, lacks


def _swing_at_market(one: Course) -> tuple[dict[str, Figure], dict[str, Any]]:
    """Use the subject's own exchange sessions through the Host's market cutoff."""
    end = len(one.sessions)
    if one.market is not None:
        cutoff = np.datetime64(one.market)
        end = int(np.searchsorted(one.sessions, cutoff, side="right"))
        if end == 0 or one.sessions[end - 1] != cutoff:
            return {}, {"needed": MONTHS, "reason": "RECENT_MISSING_PRICE"}
    return _relative_volatility(one.daily()[: end - 1], one.sessions[:end])


def _relative_volatility(
    came: Array, days: NDArray[np.datetime64]
) -> tuple[dict[str, Figure], dict[str, Any]]:
    """Compare the last 21 sessions with earlier complete, non-overlapping blocks."""
    count = len(came) // MONTH
    if not count:
        return {}, {"complete": 0, "omitted": 0, "needed": MONTHS, "reason": "RECENT_TOO_SHORT"}
    windows = np.lib.stride_tricks.sliding_window_view(came[-count * MONTH :], MONTH)[::MONTH]
    complete = np.isfinite(windows).all(axis=1)
    usable = int(complete[:-1].sum())
    history: dict[str, Any] = {"complete": usable, "omitted": count - 1 - usable, "needed": MONTHS}
    if not complete[-1]:
        return {}, history | {"reason": "RECENT_MISSING_PRICE"}
    swings = np.std(windows[complete], axis=-1, ddof=1) * sqrt(TRADING_SESSIONS_PER_YEAR)
    recent = float(swings[-1])
    found = {
        "volatility_21_sessions": Figure(recent, days[-MONTH - 1].item(), days[-1].item(), MONTH)
    }
    if usable < MONTHS:
        return found, history | {"reason": "HISTORY_TOO_SHORT"}
    previous = swings[:-1]
    first_window = int(np.argmax(complete[:-1]))
    first = days[-count * MONTH - 1 + first_window * MONTH].item()
    last = days[-MONTH - 1].item()
    low, middle, high = map(float, np.quantile(previous, (0.25, 0.5, 0.75), method="linear"))
    for name, value in (
        ("usual_volatility_21_sessions", middle),
        ("volatility_21_sessions_q25", low),
        ("volatility_21_sessions_q75", high),
    ):
        found[name] = Figure(value, first, last, usable)
    if middle > 0:
        found["volatility_21_sessions_ratio"] = Figure(
            recent / middle, first, days[-1].item(), usable
        )
    below, above = int((previous < recent).sum()), int((previous > recent).sum())
    if min(below, above) >= 5:
        from scipy.stats import percentileofscore  # lazy: only an answer

        standing = float(percentileofscore(previous, recent, kind="mean", nan_policy="raise"))
        found["volatility_21_sessions_percentile"] = Figure(standing / 100.0, first, last, usable)
    return found, history | {"below": below, "above": above}


def swings_error(swing: float, came: Array) -> float | None:
    """The error of a deviation, by how fat the returns' own tails are; None for a price that never
    moved, whose tails say nothing."""
    from scipy.stats import kurtosis  # lazy: only an answer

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


def _holdings_only(held: BookNow, say: Say) -> Told:
    """Describe the positions the selected publication delivered."""
    line = "holdings_out_of_use"
    if held.in_use:
        line = "holdings_settled" if held.has_settled else "holdings_in_use"
    words = (
        _each_at_work(held, say)
        if held.at_work
        else [say(line, title=held.strategy, day=held.day, count=len(held.weights))]
    )
    if held.stopped_on is not None:
        words.append(say("holdings_stopped", day=held.stopped_on))
    if held.position_basis == "CONDITIONAL_ESTIMATE":
        words.append(say("holdings_proposed"))
    following = {
        f"other_strategy_{index}": {
            "operation": "RESEARCH_UPDATE_READBACK",
            "strategy_package_id": package,
        }
        for index, (package, _) in enumerate(held.other_running, 1)
    }
    if held.readback_operation:
        following["dated_positions"] = {"operation": held.readback_operation, "task_id": held.task}
    if held.readback_operation == "RESEARCH_UPDATE_READBACK":
        following["the_books_risk"] = {"operation": "BOOK_RISK", "task_id": held.task}
    return Told(
        sentence=" ".join((*words, *held.delivery_notes)),
        basis="POSITIONS",
        subjects=[Subject("book", held.strategy, _holding_figures(held), _holding_facts(held))],
        following=following,
    )


def _each_at_work(held: BookNow, say: Say) -> list[str]:
    """Every strategy at work with its day and what it waits for, that each stands by itself, and
    which of them the answer goes on to tell whole."""
    words = [say("holdings_several", count=len(held.at_work))]
    for one in held.at_work:
        if one.day is not None:
            words.append(
                say("holdings_settled", title=one.strategy, day=one.day, count=one.holdings)
            )
            if one.waits:
                words.append(say("holdings_put_off", title=one.strategy, why=one.waits))
        else:
            words.append(one.waits)
    return [*words, say("holdings_apart"), say("holdings_told", title=held.strategy)]


def _holding_figures(held: BookNow) -> dict[str, Figure]:
    """How many companies the book holds, and the largest one's weight."""
    found = {"holdings": Figure(float(len(held.weights)), last=held.day)}
    if held.weights:
        found["largest_weight"] = Figure(max(held.weights.values()), last=held.day)
    return found


def _holding_facts(held: BookNow) -> dict[str, Any]:
    largest = {"largest": next(iter(held.weights))} if held.weights else {}
    return largest | {
        "positions_for": held.day.isoformat(),
        "positions_strategy": held.strategy,
        "positions_in_use": held.in_use,
        "position_basis": held.position_basis,
        **(
            {"other_running_strategies": [title for _, title in held.other_running]}
            if held.other_running
            else {}
        ),
        **(
            {
                "strategies_at_work": [
                    {
                        "strategy": one.strategy,
                        "strategy_package_id": one.package,
                        "positions_for": None if one.day is None else one.day.isoformat(),
                        "holdings": one.holdings,
                        "waits": one.waits,
                    }
                    for one in held.at_work
                ]
            }
            if held.at_work
            else {}
        ),
        **({"stopped_on": held.stopped_on.isoformat()} if held.stopped_on is not None else {}),
    }


def _facts(
    one: Course,
    held: BookNow | None,
    last_filings: Callable[[str], tuple[Filing, ...]],
    *,
    until: str | None = None,
) -> dict[str, Any]:
    """What is told beside the numbers: of a share its Sector, its last filings and its place in
    the book, and of the book its largest holding."""
    if one.kind == "BOOK" and held is not None:
        return _holding_facts(held)
    if one.kind != "SHARE":
        return {}
    told: dict[str, Any] = {} if one.sector is None else {"sector": one.sector}
    if until is not None:
        return told
    filings = [
        {
            "form": filing.form,
            "public": filing.public.isoformat(),
            "period": None if filing.period is None else filing.period.isoformat(),
            "title": filing.title,
        }
        for filing in last_filings(one.name)
    ]
    if filings or one.listed:
        told["filings"] = filings
    if (
        held is not None
        and held.in_use
        and held.position_basis == "OBSERVED_RESEARCH_ENTRY"
        and (weight := held.weights.get(one.name)) is not None
    ):
        told["in_the_book"] = {
            "weight": round(weight, 6),
            "rank": [*held.weights].index(one.name) + 1,
            "of": len(held.weights),
            "positions_for": held.day.isoformat(),
            **({"strategy": held.strategy} if held.at_work else {}),
        }
    return told


def _percent(value: float, signed: bool = True) -> str:
    return f"{100 * value:{'+' if signed else ''}.1f}%"


def _sentence(
    own: Sequence[Course],
    told: Sequence[Subject],
    base: int,
    asked: np.datetime64 | None,
    say: Say,
    *,
    bounded: bool,
) -> str:
    """Each one's return and its swing, and the index's return, as one sentence. The days a swing
    is taken over are said once where the return is over the same, as it is between two asked days.
    Between two days close together a yearly swing tells nothing of what is usual, so it stays
    among the figures, with its count and its error."""
    sessions = own[0].sessions
    days = len(sessions) - 1 - base
    same = "_in_them" if bounded or (asked is None and days == YEAR) else ""
    swings = not bounded or days >= FEW

    def said(title: str, figures: Mapping[str, Figure], came: str) -> str:
        words = {"title": title}
        if came in figures:
            words["came"] = _percent(figures[came].value)
        if swings and "deepest_fall" in figures and came == "return":
            words["swing"] = _percent(figures["volatility_annualized"].value, signed=False)
            words["fall"] = _percent(figures["deepest_fall"].value)
        key = "one_" + "_".join([*words][1:] or ["untold"])
        return say(key + (same if "swing" in words else ""), **words)

    parts = [
        said(say("index") if of.kind == "INDEX" else one.title, one.figures, "return")
        for of, one in zip(own, told, strict=True)
    ]
    beside = next((one.figures for one in told if "index_return" in one.figures), None)
    if beside is not None:
        ended = beside["index_return"].last
        whose = "index" if ended == sessions[-1].item() else "index_to"
        parts.append(said(say(whose, day=str(ended)), beside, "index_return"))
    whole = reduce(lambda a, b: say("then", a=a, b=b), parts)
    if base < 0:
        return say("no_price_by", day=str(asked), said=whole)
    if asked is None:
        lately = say("lately", days=days, last=str(sessions[-1]), said=whole)
        moved = [_today(one, say) for one in told if "last_day_in_swings" in one.figures]
        if not moved:
            return lately
        today = reduce(lambda a, b: say("then", a=a, b=b), moved)
        return say("today_first", today=today, said=lately)
    return say("since", day=str(sessions[base]), said=whole)


def _today(one: Subject, say: Say) -> str:
    """Its last session's return beside the swing it had until then and beside all its days."""
    came, stands = one.figures["last_day"], one.figures["last_day_stands"].value
    return say(
        "today",
        title=one.title,
        came=_percent(came.value),
        day=str(came.last),
        times=f"{one.figures['last_day_in_swings'].value:.1f}",
        place=f"{min(99.9, max(0.1, 100 * stands)):.1f}",
    )


def _deceives(
    own: Sequence[Course],
    told: Sequence[Subject],
    base: int,
    asked: np.datetime64 | None,
    late: Mapping[str, str],
    say: Say,
) -> list[str]:
    """What would mislead a reader of these very figures."""
    sessions, found = own[0].sessions, []
    if len(sessions) - 1 - base < FEW and base >= 0:
        found.append(say("few_days", days=len(sessions) - 1 - base))
    if asked is not None and base == 0 and sessions[0] > asked:
        found.append(say("shorter", asked=str(asked), day=str(sessions[0])))
    if late:
        found.append(say("late", day=str(sessions[-1]), **late))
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


def _live_history(own: Sequence[Course], last: date, say: Say) -> list[AnswerWarning]:
    """Say when the live part of the period in the figures is under a calendar year."""
    boundary = last.year - 1, last.month, last.day
    return [
        {
            "code": "live_history_under_one_year",
            "detail": say("live_under_one_year", title=one.title, since=one.lived, through=last),
        }
        for one in own
        if one.lived is not None
        and one.lived <= last
        and (one.lived.year, one.lived.month, one.lived.day) > boundary
    ]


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
    if (
        held is not None
        and held.readback_operation == "RESEARCH_UPDATE_READBACK"
        and (
            any(one.kind == "BOOK" for one in own)
            or (
                held.in_use
                and held.position_basis == "OBSERVED_RESEARCH_ENTRY"
                and any(one.name in held.weights for one in own)
            )
        )
    ):
        found["the_books_risk"] = {"operation": "BOOK_RISK", "task_id": held.task}
    return found
