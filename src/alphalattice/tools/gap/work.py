"""The fitted gap between two adjusted price series and what happened after the fit."""

from __future__ import annotations

import warnings
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from math import isfinite, log

import numpy as np
from numpy.typing import NDArray

from alphalattice.protocols.plugin_contract import tool as tool_contract
from alphalattice.protocols.plugin_contract.readers import (
    Course,
    MatchedShare,
    NotHeld,
)
from alphalattice.protocols.plugin_contract.tool import Figure, Lack, Say, Subject, Told

type FloatArray = NDArray[np.float64]
type Places = NDArray[np.int64]

_LEVEL = 0.05
_WIDE = 2
_CLOSE_WITHIN = 3
_NO_HALF_TIME_WINDOW = 63
_MINIMUM_DAYS = 756
_STILL_DAYS = 10


@dataclass(frozen=True, slots=True)
class TestResult:
    """The statistic and p-value reported by the library."""

    statistic: float
    p_value: float


@dataclass(frozen=True, slots=True)
class HalfTime:
    """Sessions to halve the fitted gap, with a 95% interval."""

    sessions: float
    low: float
    high: float | None


@dataclass(frozen=True, slots=True)
class Fit:
    """Only prices from the first half enter these figures."""

    intercept: float
    ratio: float
    swing: float
    engle_granger: TestResult | None
    adf: TestResult
    kpss: TestResult
    verdict: str
    half_time: HalfTime | None


@dataclass(frozen=True, slots=True)
class Replay:
    """The fixed gap in the second half, expressed in the first half's usual swings."""

    latest: float
    wide_days: int
    episodes: int
    closed: int
    ratio_broke: bool


def fit(log_prices: FloatArray, places: Places) -> Fit:
    """Fit log first on log second and test the remainder, on the supplied sessions."""
    from statsmodels.regression.linear_model import OLS  # lazy: only a gap fit
    from statsmodels.tools import sm_exceptions  # lazy: diagnostic tests
    from statsmodels.tsa.stattools import adfuller, coint, kpss  # lazy: diagnostic tests

    own, beside = log_prices.T
    design = np.column_stack((np.ones(len(beside)), beside))
    model = OLS(own, design, missing="raise", hasconst=True).fit()
    intercept, ratio = map(float, model.params)
    gap = np.asarray(model.resid, dtype=np.float64)
    swing = float(np.std(gap, ddof=1))
    if swing <= np.finfo(gap.dtype).eps * max(1.0, float(np.max(np.abs(own)))):
        raise _CoincidentPrices

    with warnings.catch_warnings():
        # KPSS reports the table's boundary p-value outside its tabulated range.
        warnings.simplefilter("ignore", sm_exceptions.InterpolationWarning)
        warnings.simplefilter("ignore", sm_exceptions.CollinearityWarning)
        eg_stat, eg_p, _ = coint(own, beside, trend="c", autolag="aic", return_results=False)
        adf = adfuller(gap, regression="c", autolag="AIC", result_object=True)
        kpss_result = kpss(gap, regression="c", nlags="auto", result_object=True)

    engle_granger = None
    verdict = "cannot_tell"
    if isfinite(eg_stat) and isfinite(eg_p):
        engle_granger = TestResult(float(eg_stat), float(eg_p))
        agrees = sum((eg_p < _LEVEL, adf.pvalue < _LEVEL, kpss_result.pvalue >= _LEVEL))
        verdict = {0: "does_not_return", 3: "returns"}.get(agrees, verdict)
    return Fit(
        intercept,
        ratio,
        swing,
        engle_granger,
        TestResult(float(adf.statistic), float(adf.pvalue)),
        TestResult(float(kpss_result.statistic), float(kpss_result.pvalue)),
        verdict,
        _half_time(gap, places),
    )


def _half_time(gap: FloatArray, places: Places) -> HalfTime | None:
    """Fit the first-order coefficient on consecutive sessions only."""
    from statsmodels.regression.linear_model import OLS  # lazy: only a gap fit

    adjacent = np.diff(places) == 1
    lag = gap[:-1][adjacent]
    if len(lag) < 3 or np.ptp(lag) == 0.0:
        return None
    design = np.column_stack((np.ones(len(lag)), lag))
    model = OLS(gap[1:][adjacent], design, missing="raise", hasconst=True).fit()
    coefficient = float(model.params[1])
    if not 0.0 < coefficient < 1.0:
        return None
    lower, upper = map(float, model.conf_int(alpha=_LEVEL)[1])
    if not (isfinite(lower) and isfinite(upper)):
        return None
    half = log(0.5)
    return HalfTime(
        half / log(coefficient),
        half / log(lower) if lower > 0.0 else 0.0,
        half / log(upper) if upper < 1.0 else None,
    )


def replay(model: Fit, log_prices: FloatArray, places: Places) -> Replay:
    """Count later swings and closures across the fitted middle, using the first ratio."""
    own, beside = log_prices.T
    distance = (own - model.intercept - model.ratio * beside) / model.swing
    wide = np.abs(distance) > _WIDE
    horizon = _CLOSE_WITHIN * model.half_time.sessions if model.half_time else _NO_HALF_TIME_WINDOW
    sign = np.sign(distance)
    gaps = np.diff(places) != 1
    ends = np.r_[0, np.flatnonzero((sign[1:] != sign[:-1]) | gaps) + 1, len(distance)]
    episodes = closed = 0
    ratio_broke = False
    for start, stop in pairwise(ends):
        wide_span = wide[start:stop]
        if not wide_span.any():
            continue
        breach = int(start + np.argmax(wide_span))
        crosses = stop < len(distance) and not gaps[stop - 1]
        last = int(stop if crosses else stop - 1)
        elapsed = int(places[last] - places[breach])
        if elapsed >= horizon or crosses:
            episodes += 1
            closed += int(crosses and elapsed <= horizon)
        ratio_broke |= elapsed >= horizon
    return Replay(float(distance[-1]), int(wide.sum()), episodes, closed, ratio_broke)


class _CoincidentPrices(ValueError):
    """The fitted gap has no measurable movement."""


def answer(
    *,
    pair: Sequence[str],
    say: Say,
    courses: Callable[..., tuple[Course, ...]],
    pair_look: Callable[[tuple[str, str]], int],
    market_comparison: tool_contract.MarketComparisonReader | None = None,
) -> Told:
    """Whether a gap closes and how the original ratio held in the later years."""
    asked = tuple(name.strip() for name in pair)
    _check_names(asked)
    if (
        market_comparison is not None
        and (aligned := market_comparison(asked, whole_history=True)) is not None
    ):
        first, second = aligned.shares
        looks = pair_look((first.name, second.name))
        synopsis = tool_contract.market_comparison_answer(aligned, say, statistic="gap_usd")
        try:
            prices = _covered_prices(aligned.shares, aligned.sessions, aligned.usd_worth)
            study = _gap_study(aligned.shares, prices, asked[1], looks, say)
        except NotHeld as error:
            return replace(
                synopsis,
                lacks=(
                    Lack(
                        first.name,
                        "gap_now",
                        say("cross_market_gap_needed"),
                        int(error.said.get("has", 0)),
                        why=str(error),
                    ),
                ),
            )
        return replace(
            study,
            sentence=f"{synopsis.sentence} {study.sentence}",
            subjects=tuple(
                replace(subject, facts=subject.facts | paired.facts)
                for subject, paired in zip(study.subjects, synopsis.subjects, strict=True)
            ),
        )
    found = courses(asked, every=True, least_days=_MINIMUM_DAYS)
    if len(found) != 2 or (found[0].listing and found[0].listing == found[1].listing):
        raise NotHeld("analysis.gap_same_name", asked=asked[1])
    looks = pair_look((found[0].name, found[1].name))
    return _gap_study(found, _common_prices(found), asked[1], looks, say)


def _gap_study(
    found: Sequence[Course | MatchedShare],
    prices: tuple[NDArray[np.datetime64], FloatArray, Places, int],
    second_name: str,
    looks: int,
    say: Say,
) -> Told:
    days, log_prices, places, omitted = prices
    middle = len(days) // 2
    try:
        model = fit(log_prices[:middle], places[:middle])
    except _CoincidentPrices as error:
        raise NotHeld("analysis.gap_coincident", asked=second_name) from error
    later = replay(model, log_prices[middle:], places[middle:])
    return _told(found, days, middle, omitted, looks, model, later, say)


def _check_names(names: tuple[str, ...]) -> None:
    """Refuse unsupported input before any reader brings prices."""
    if len(names) > 2:
        raise NotHeld("analysis.gap_third_name", asked=names[2], next_step="relate")
    if len(names) < 2 or not all(names):
        raise NotHeld("analysis.gap_two_names")
    for name in names:
        key = name.casefold()
        if key == "book" or key.startswith(("sector:", "strategy:", "list:")):
            raise NotHeld("analysis.gap_named_price", asked=name, next_step="compare")
    if names[0].casefold() == names[1].casefold():
        raise NotHeld("analysis.gap_same_name", asked=names[1])


def _common_prices(
    found: tuple[Course, ...],
) -> tuple[NDArray[np.datetime64], FloatArray, Places, int]:
    """Use the shared part of the two exchange clocks, leaving invalid prices out by day."""
    first, second = found
    all_days, one, two = np.intersect1d(
        first.sessions, second.sessions, assume_unique=True, return_indices=True
    )
    prices = np.column_stack((first.worth[one, 0], second.worth[two, 0]))
    return _covered_prices(found, all_days, prices)


def _covered_prices(
    found: Sequence[Course | MatchedShare], all_days: NDArray[np.datetime64], prices: FloatArray
) -> tuple[NDArray[np.datetime64], FloatArray, Places, int]:
    """Keep the complete observations needed by the pair's fit."""
    priced = np.isfinite(prices) & (prices > 0.0)
    for column, course in enumerate(found):
        known = prices[:, column][priced[:, column]]
        if len(known) >= _STILL_DAYS and np.ptp(known) == 0.0:
            raise NotHeld("analysis.gap_still", asked=course.name)
        priced[:, column] &= ~_stale(prices[:, column])
    places = np.flatnonzero(priced.all(axis=1))
    omitted = len(all_days) - len(places)
    if omitted and 10 * omitted >= len(all_days):
        raise NotHeld("analysis.gap_coverage", has=len(places), omitted=omitted, days=len(all_days))
    if len(places) < _MINIMUM_DAYS:
        raise NotHeld("analysis.too_few_days", has=len(places), needs=_MINIMUM_DAYS)
    return all_days[places], np.log(prices[places]), places, omitted


def _stale(prices: FloatArray) -> NDArray[np.bool_]:
    """Remove the repeated observations of an unchanged price lasting two weeks."""
    stale = np.zeros(len(prices), dtype=np.bool_)
    equal = np.r_[False, prices[1:] == prices[:-1], False]
    edges = np.flatnonzero(equal[1:] != equal[:-1]) + 1
    for start, stop in zip(edges[::2], edges[1::2], strict=True):
        if stop - start >= _STILL_DAYS:
            stale[start:stop] = True
    return stale


def _told(
    found: Sequence[Course | MatchedShare],
    days: NDArray[np.datetime64],
    middle: int,
    omitted: int,
    looks: int,
    model: Fit,
    later: Replay,
    say: Say,
) -> Told:
    """Give the sentence first and attach each figure to the period that produced it."""
    first, second = found
    date_range = {"first": str(days[0]), "last": str(days[-1])}
    state = "ratio_broke" if later.ratio_broke else model.verdict
    sentence = say(
        state,
        one=first.title,
        other=second.title,
        fixed=str(days[middle - 1]),
        **date_range,
    )

    def estimated(value: float) -> Figure:
        return Figure(value, days[0].item(), days[middle - 1].item(), middle)

    def observed(value: float, count: int = len(days) - middle) -> Figure:
        return Figure(value, days[middle].item(), days[-1].item(), count)

    figures = {
        "ratio": estimated(model.ratio),
        "gap_now": Figure(later.latest, days[-1].item(), days[-1].item(), 1),
        "wide_days": observed(float(later.wide_days)),
    }
    for name, test in (
        ("engle_granger", model.engle_granger),
        ("adf", model.adf),
        ("kpss", model.kpss),
    ):
        if test is None:
            continue
        figures[f"{name}_statistic"] = estimated(test.statistic)
        figures[f"{name}_p_value"] = estimated(test.p_value)
    lacks: list[Lack] = []
    facts: dict[str, object] = {
        "verdict": model.verdict,
        "ratio_broke": later.ratio_broke,
        "common_days": len(days),
        "omitted_days": omitted,
        "pairs_looked_at": looks,
    }
    if model.half_time is None:
        lacks.append(Lack(first.name, "half_time", say("half_time_needed"), middle))
    else:
        half = model.half_time
        facts["half_time"] = {"sessions": half.sessions, "low": half.low, "high": half.high}
        if later.episodes:
            figures["closed_within"] = observed(later.closed / later.episodes, later.episodes)
    return Told(
        sentence=sentence,
        basis="CLOSE_TO_CLOSE",
        subjects=(
            Subject(first.name, first.title, figures, facts),
            Subject(second.name, second.title, {}),
        ),
        lacks=lacks,
        deceives=(say("chosen_after_looking", looks=looks),),
        warnings=(
            ({"code": "engle_granger_unavailable", "detail": say("engle_granger_unavailable")},)
            if model.engle_granger is None
            else ()
        ),
    )
