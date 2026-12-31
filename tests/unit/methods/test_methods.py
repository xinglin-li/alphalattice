"""Each formula the documents show, worked as it is written, gives the number the product gives.

A reader checks the product by these formulas, so each stands here under its own text: a formula
that is new, or written otherwise, has no working until one is made for it."""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import date
from itertools import pairwise
from uuid import UUID

import numpy as np
import pytest
from numpy.typing import NDArray
from scipy.stats import norm, rankdata
from scipy.stats import t as student

from alphalattice.capabilities.knowledge.methods import methods
from alphalattice.capabilities.portfolio_backtesting import active_metrics, metrics
from alphalattice.capabilities.quant.level_paths import exponential_average
from alphalattice.capabilities.validation import chance, screening_statistics, slopes, spanning
from alphalattice.foundation.data_layer.history_file_results import ScoresResult, settled
from alphalattice.foundation.factor_research.evaluation import oos_evidence
from alphalattice.investment.alpha_research.evaluation.metrics import RankReading
from alphalattice.investment.alpha_research.experiments.policies import load_alpha_metric_policy
from alphalattice.investment.portfolio_strategy_lab.reporting import strategy_lead
from alphalattice.investment.risk_research.surfaces.decomposition import (
    INSTALLED_RISK_DECOMPOSITION_RECIPE,
    FactorIdiosyncraticRiskSurface,
)
from alphalattice.protocols.plugin_contract.readers import (
    BookDay,
    Course,
    DayRanks,
    FactorDay,
    NotHeld,
    PriceHistory,
    StudyRecord,
    Together,
)
from alphalattice.tools.book_risk import work as book_risk
from alphalattice.tools.compare import work as compare
from alphalattice.tools.foretell import work as foretell
from alphalattice.tools.gap import work as price_gap
from alphalattice.tools.look import work as look
from alphalattice.tools.look.work import swings_error
from alphalattice.tools.relate import work as relate
from alphalattice.tools.table import blocks
from alphalattice.tools.table.frame import Column, Table, table

TEST_SOURCE = "src/alphalattice/methods/__init__.py"
WRITTEN = {
    (key, at): formula.tex
    for key, method in methods().items()
    if ".alpha_modeling." not in method.code[0]  # one that fits a model is worked in integration
    for at, formula in enumerate(one for one in method.formulas if not one.states)
}  # read once here: a unit test opens no shipped file
Series = NDArray[np.float64]
Pair = tuple[object, object]
"""What the formula gives, and what the product gives."""

YEAR = 252


def _days(rng: np.random.Generator, count: int = 800) -> Series:
    """Daily figures that lean on the day before, as a held portfolio's do."""
    return np.convolve(rng.normal(0.0003, 0.01, count + 4), np.ones(5) / 5, "valid")


def _block_error(x: Series, b: int) -> float:
    n = len(x)
    runs = [np.mean([x[(i + j) % n] for j in range(b)]) for i in range(n)]
    return math.sqrt(b / n * 1 / n * sum((run - x.mean()) ** 2 for run in runs))


def _cutoff(m: int, n: int, b: int = 21, alpha: float = 0.05) -> float:
    return float(student.ppf((1 - alpha) ** (1 / m), n / b - 1))


def _added(rng: np.random.Generator) -> tuple[Series, Series, Series]:
    before = np.column_stack([_days(rng) for _ in range(3)])
    d = 0.4 * before[:, 0] - 0.2 * before[:, 2] + _days(rng)
    fitted = np.linalg.pinv(np.column_stack((np.ones(len(d)), before))) @ d
    return before, d, fitted


def _added_mean(rng: np.random.Generator) -> Pair:
    before, d, fitted = _added(rng)
    alone = spanning.added(d, before[:, :0])
    return (fitted[0], d.mean()), (spanning.added(d, before).mean, alone.mean)


def _added_error(rng: np.random.Generator) -> Pair:
    before, d, fitted = _added(rng)
    n, k = before.shape
    e = d - before @ fitted[1:]
    mixed = spanning.added(2 * before[:, 1] + 0.001, before)
    return (_block_error(e, 21) * math.sqrt(n / (n - k)), 0.0, 0.0), (
        spanning.added(d, before).error,
        mixed.mean,
        mixed.error,
    )


def _spread(r: Series) -> tuple[float, float]:
    mean = sum(r) / len(r)
    return mean, math.sqrt(sum((r - mean) ** 2) / (len(r) - 1))


def _deviation(rng: np.random.Generator) -> Pair:
    r = _days(rng)
    return _spread(r), (np.mean(r), metrics.sample_deviation(r))


def _volatility(rng: np.random.Generator) -> Pair:
    r = _days(rng)
    return math.sqrt(YEAR) * _spread(r)[1], metrics.annualized_volatility(r)


def _volatility_error(rng: np.random.Generator) -> Pair:
    r = rng.standard_t(6, YEAR) / 100
    sigma = math.sqrt(YEAR) * r.std(ddof=1)
    kappa = np.mean((r - r.mean()) ** 4) / np.mean((r - r.mean()) ** 2) ** 2
    return sigma / 2 * math.sqrt((kappa - 1) / len(r)), swings_error(sigma, r)


def _level(rng: np.random.Generator) -> Pair:
    asked = [(1, 504), (8, 2016), (100, 2268)]
    return [0.95] * 3, [student.cdf(chance.bar(m, n), n / 21 - 1) ** m for m, n in asked]


def _bar(rng: np.random.Generator) -> Pair:
    asked = [(1, 504), (8, 2016), (100, 2268)]
    return [_cutoff(m, n) for m, n in asked], [chance.bar(m, n) for m, n in asked]


def _block_means(rng: np.random.Generator) -> Pair:
    """The spread of the block means, worked from each block, against the error times its root."""
    x, b = _days(rng), 21
    n = len(x)
    means = [sum(x[(i + j) % n] for j in range(b)) / b for i in range(n)]
    error = chance.error_of(x, together=b)
    assert error is not None
    return np.std(means), error * math.sqrt(n / b)


def _error(rng: np.random.Generator) -> Pair:
    x = _days(rng)
    return [_block_error(x, b) for b in (21, 63)], [
        chance.error_of(x, together=b) for b in (21, 63)
    ]


def _score(rng: np.random.Generator) -> Pair:
    def came(lead: float) -> ScoresResult:
        return ScoresResult("", lead, 0.1, 600, 21, (), True)

    return [(0.7 - 1) ** 2, (0.7 - 0) ** 2], [settled(0.7, came(x)).score for x in (0.1, -0.1)]


def _risk(rng: np.random.Generator) -> tuple[dict[str, object], Series, Series, Series]:
    """A book by the sector model: the answer, its weights, each share's volatility and the
    matrix worked by the formula."""
    b = np.eye(2)[[0, 1, 1, 0]]
    root = rng.normal(size=(2, 2)) / 50
    f, e = root @ root.T, np.diag(rng.uniform(1e-4, 4e-4, 4))
    sigma, w = rng.uniform(0.01, 0.03, 4), np.array([0.3, 0.4, 0.1, 0.2])
    inside = b @ f @ b.T + e
    g = np.diag([sigma[i] / math.sqrt(inside[i, i]) for i in range(4)])
    whole = g @ inside @ g
    model = FactorIdiosyncraticRiskSurface.create(
        recipe=INSTALLED_RISK_DECOMPOSITION_RECIPE,
        formation_session=date(2026, 1, 5),
        ordered_listing_ids=tuple("ABCD"),
        ordered_factor_ids=("energy", "technology"),
        exposures=b,
        factor_covariance=f,
        idiosyncratic_variance=np.diag(e),
        conditional_volatility=sigma,
        producer_identity="PRODUCER",
    )
    names = {one: one for one in "ABCD"}
    book = BookDay(
        formation=date(2026, 1, 5),
        entry=date(2026, 1, 6),
        listings=tuple("ABCD"),
        listed=tuple("ABCD"),
        known_us=None,
        weights=w,
        names=names,
        sectors=dict(zip("ABCD", ("Energy", "Technology", "Technology", "Energy"), strict=True)),
        uncovered={},
        covered=1.0,
        model=model,
        variances=model.per_name_variance(),
        study_task=None,
        decided=date(2026, 1, 5),
    )

    def nothing(*_asked: object) -> object:
        raise NotHeld("no.more")

    told = book_risk.answer(
        task_id=UUID(int=1),
        book_day=lambda _task, _publication: book,
        price_history=nothing,
        day_ranks=nothing,
        study_record=nothing,
    )
    return told, w, sigma, whole


def _sector_risk(rng: np.random.Generator) -> Pair:
    told, w, sigma, whole = _risk(rng)
    shares = {row["listing_id"]: row["share"] for row in told["holdings"]}
    return [w @ whole @ w, *np.diag(whole), *(w * (whole @ w) / (w @ whole @ w))], [
        told["volatility_per_session"] ** 2,
        *sigma**2,
        *(shares[one] for one in "ABCD"),
    ]


def _diversification(rng: np.random.Generator) -> Pair:
    told, w, sigma, whole = _risk(rng)
    whole_volatility = math.sqrt(w @ whole @ w)
    return (sum(abs(w) * sigma) / whole_volatility) ** 2, told["as_many_as"]


def _loss(rng: np.random.Generator) -> Pair:
    told, w, _, whole = _risk(rng)
    return norm.ppf(0.95) * math.sqrt(w @ whole @ w), told["loss_one_day_in_twenty"]


def _shortfall(rng: np.random.Generator) -> Pair:
    told, w, _, whole = _risk(rng)
    a, z = 1 / 20, norm.ppf(1 - 1 / 20)
    return (
        math.sqrt(w @ whole @ w) * norm.pdf(z) / a,
        told["expected_shortfall_one_day_in_twenty"],
    )


def _fading(rng: np.random.Generator) -> Pair:
    r, decay = rng.normal(0, 0.02, 50), 0.94
    past = [1e-4]
    for one in r:
        past.append(decay * past[-1] + (1 - decay) * one**2)
    return past, exponential_average(r**2, start=1e-4, decay=decay)


def _false_findings(rng: np.random.Generator) -> Pair:
    p = np.sort(rng.random(53) ** 6)
    m, alpha = len(p), 0.05
    level = m * sum(1 / i for i in range(1, m + 1))
    most = max((k for k in range(1, m + 1) if p[k - 1] <= k / level * alpha), default=0)
    told = screening_statistics.benjamini_yekutieli(
        tuple((f"{at:02}", float(one)) for at, one in enumerate(p))
    )
    assert 0 < most < m
    return [k < most for k in range(m)], [told[f"{at:02}"] <= alpha for at in range(m)]


def _rows(came: Series, **columns: Series) -> Table:
    """A table of a row a day and name: these columns, and the return ahead."""
    days, names = came.shape
    sessions = np.arange(np.datetime64("2020-01-01"), np.datetime64("2026-01-01"))
    sessions = sessions[np.is_busday(sessions)][:days]
    return table(
        {
            "day": Column(np.repeat(sessions, names)),
            "symbol": Column(np.tile([f"S{one:02d}" for one in range(names)], days)),
            **{name: Column(values.ravel()) for name, values in columns.items()},
            "next": Column(came.ravel(), known=None, spans=1),
        },
        sessions,
    )


def _daily_slopes(rng: np.random.Generator) -> Pair:
    days, names = 30, 40
    x, control = rng.normal(size=(2, days, names))
    y = 0.3 * x - 0.5 * control + rng.normal(size=(days, names))

    def z(row: Series) -> Series:
        return (row - row.mean()) / row.std()

    b = [
        np.linalg.lstsq(np.column_stack((np.ones(names), z(x[t]), control[t])), z(y[t]))[0][1]
        for t in range(days)
    ]
    held = _rows(y, score=x, size=control)
    return sum(b) / days, blocks.regress(held, "score", ["size"], "next")(1)["slope"].value


def _together(rng: np.random.Generator) -> tuple[Series, Series, float, float]:
    m = rng.normal(0, 0.01, YEAR)
    p = 0.8 * m + rng.normal(0, 0.005, YEAR)
    both = sum((p - sum(p) / len(p)) * (m - sum(m) / len(m))) / (len(m) - 1)
    return p, m, both, _spread(m)[1]


def _covariance(rng: np.random.Generator) -> Pair:
    p, m, both, alone = _together(rng)
    product = active_metrics.beta(p, m)
    assert product is not None
    return (both, alone), (product * metrics.sample_deviation(m) ** 2, metrics.sample_deviation(m))


def _market_beta(rng: np.random.Generator) -> Pair:
    p, m, both, alone = _together(rng)
    return both / alone**2, active_metrics.beta(p, m)


def _falls(r: Series) -> list[float]:
    worth = [1.0]
    for one in r:
        worth.append(worth[-1] * (1 + one))
    return [1 - v / max(worth[: t + 1]) for t, v in enumerate(worth)]


def _fall_by_day(rng: np.random.Generator) -> Pair:
    """The deepest of the days so far is what the product gives for the days so far."""
    r = rng.normal(0, 0.02, 60)
    return np.maximum.accumulate(_falls(r))[1:], [
        metrics.maximum_drawdown(np.log1p(r[:t])) for t in range(1, len(r) + 1)
    ]


def _fall(rng: np.random.Generator) -> Pair:
    r = rng.normal(0, 0.02, 300)
    return max(_falls(r)), metrics.maximum_drawdown(np.log1p(r))


def _directions(rng: np.random.Generator) -> Pair:
    """Four holdings on four shocks of known size, the second and third within a hundredth."""
    shocks = rng.normal(size=(600, 4))
    apart, _ = np.linalg.qr(shocks - shocks.mean(axis=0))
    turned, _ = np.linalg.qr(rng.normal(size=(4, 4)))
    daily = apart * np.sqrt([4e-2, 1.0e-2, 0.995e-2, 2e-3]) @ turned
    days = np.datetime64("2020-01-01") + np.arange(len(daily) + 1)
    worth = np.vstack((np.ones(4), (1 + daily).cumprod(axis=0)))
    w = np.array([0.4, 0.3, 0.2, 0.1])
    s = np.cov(daily, rowvar=False)
    roots, v = np.linalg.eigh(s)
    part = [roots[k] * (v[:, k] @ w) ** 2 / (w @ s @ w) for k in np.argsort(-roots)]
    share = [part[0], part[1] + part[2], part[3]]
    told = book_risk.directions(
        PriceHistory(tuple(days.tolist()), worth, np.ones(len(worth))), w, list("ABCD")
    )
    return [1 / sum(one**2 for one in share), max(share)], [
        told["effective_directions"],
        told["largest_share"],
    ]


def _longer(rng: np.random.Generator) -> Pair:
    came, h = rng.standard_t(4, 900), 5
    own, normal = np.quantile(came, [0.1, 0.9]), norm.ppf([0.1, 0.9])
    return 1 / math.sqrt(h) * own + (1 - 1 / math.sqrt(h)) * normal, foretell._ends(came, h)


def _sharpe(rng: np.random.Generator) -> Pair:
    r = _days(rng)
    mean, s = _spread(r)
    return math.sqrt(YEAR) * mean / s, metrics.sharpe_ratio(r)


def _lead(rng: np.random.Generator) -> Pair:
    ours, held = _days(rng), _days(rng)
    d = ours - held
    return YEAR * (sum(d) / len(d)), strategy_lead.lead(ours, held).yearly


def _statistic(rng: np.random.Generator) -> Pair:
    ours, held = _days(rng), _days(rng)
    d, told = ours - held, strategy_lead.lead(ours, held)
    return d.mean() / _block_error(d, 21), chance.in_errors(told.yearly, told.error)


def _rejected(rng: np.random.Generator) -> Pair:
    """A lead a hair short of the threshold and a hair past it, after one test and after eight."""
    by_formula, by_code = [], []
    for m, short in ((1, 0.999), (1, 1.001), (8, 0.999), (8, 1.001)):
        c, n = _cutoff(m, 2016), 2016
        error = float(rng.uniform(0.01, 0.1))
        big = short * c * error
        by_formula.append((c, big / error > c))
        told = strategy_lead.word(
            strategy_lead.Lead(big, error), m, n, adds=None, todays_members=False
        )
        by_code.append((chance.bar(m, n), told is strategy_lead.Word.BETTER))
    return by_formula, by_code


def _verdict(rng: np.random.Generator) -> Pair:
    """Every case about each limit: a hair past it and a hair short of it."""
    m, by_formula, by_code = 8, [], []
    for n in (483, 504, 2016):
        for lead in (0.999, 1.001):
            for own, whole in ((0.8, 1.0), (1.3, 1.0)):
                for more in (0.999, 1.001):
                    error, c = 0.06 * whole, _cutoff(m, n)
                    big, small = lead * c * error, more * c * max(0.06 * own, error)
                    by_formula.append(
                        n >= 504 and big > c * error and small > c * max(0.06 * own, error)
                    )
                    told = strategy_lead.word(
                        strategy_lead.Lead(big, error),
                        m,
                        n,
                        adds=strategy_lead.Adds(small, 0.06 * own),
                        todays_members=False,
                    )
                    by_code.append(told is strategy_lead.Word.BETTER)
    return by_formula, by_code


def _two(d: Series, m: int = 1) -> tuple[dict[str, float], str]:
    """What a comparison answers of one that leads the first by `d` a day, `m` compared with it."""
    sessions = np.datetime64("2010-01-04") + np.arange(len(d) + 1).astype("timedelta64[D]")
    days = Together(
        opens=False,
        starts=sessions[:-1],
        sessions=sessions[1:],
        returns=np.column_stack((np.zeros(len(d)), d)),
        places=np.arange(len(d)),
    )
    told, word = compare._beside("B", days, 1, m, [])
    return {name: one.value for name, one in told.items()}, word


def _difference(rng: np.random.Generator) -> Pair:
    long, short = _days(rng), _days(rng, 200)
    return (YEAR * long.mean(), 200 * short.mean()), (
        _two(long)[0]["lead_a_year"],
        _two(short)[0]["lead_over_the_days"],
    )


def _told_apart(rng: np.random.Generator) -> Pair:
    """Either way round, a hair short of the threshold and a hair past it."""
    by_formula, by_code = [], []
    x = _days(rng)
    around, error = x - x.mean(), _block_error(x, 21)
    for m in (1, 4):
        c = _cutoff(2 * m, len(x))
        for size in (-1.001, -0.999, 0.999, 1.001):
            told, word = _two(around + size * c * error, m)
            by_formula.append((c * YEAR * error, abs(size) > 1))
            by_code.append((told["lead_needed"], word in {"better", "worse"}))
    return by_formula, by_code


def _more_years(rng: np.random.Generator) -> Pair:
    x = _days(rng)
    c, error = _cutoff(2, len(x)), _block_error(x, 21)
    sizes = (0.5, -0.8)
    return [math.ceil(len(x) / YEAR * ((1 / size) ** 2 - 1)) for size in sizes], [
        _two(x - x.mean() + size * c * error)[0]["more_years"] for size in sizes
    ]


def _risk_shares(rng: np.random.Generator) -> Pair:
    told, w, _, whole = _risk(rng)
    shares = {row["listing_id"]: row["share"] for row in told["holdings"]}
    ours = [w[i] * (whole @ w)[i] / (w @ whole @ w) for i in range(4)]
    return [*ours, 1.0], [*(shares[one] for one in "ABCD"), sum(ours)]


def _past_shortfall(rng: np.random.Generator) -> Pair:
    by_formula, by_code = [], []
    for n in (20, 252, 247):
        r = rng.standard_t(4, n) / 100
        ranked, mass = sorted(r), n / 20
        k = int(mass)
        by_formula.append(-(sum(ranked[:k]) + (mass - k) * ranked[k]) / mass)
        told = book_risk._historical_tail(r.copy(), np.array([True]), np.array([1.0]), ["A"])
        by_code.append(told["expected_shortfall_one_day_in_twenty"])
    return by_formula, by_code


def _share(rng: np.random.Generator) -> tuple[Series, dict[str, float], list[float]]:
    """Three years of one share: its daily returns, what is said of it, and its whole months."""
    days = np.arange(np.datetime64("2023-01-02"), np.datetime64("2026-01-05"))
    days = days[np.is_busday(days)]
    r = rng.standard_t(3, len(days) - 1) / 60
    worth = np.concatenate(([1.0], np.cumprod(1 + r)))
    one = Course("A", "SHARE", "A", "CLOSE", days, worth[:, None], worth)
    told = {name: figure.value for name, figure in look._moves(one)[0].items()}
    months = days.astype("datetime64[M]")
    ends = [at for at in range(len(days) - 1) if months[at] != months[at + 1]]
    return r, told, [worth[b] / worth[a] - 1 for a, b in pairwise(ends)]


def _bad_days(rng: np.random.Generator) -> Pair:
    r, told, _ = _share(rng)
    count = sum(one <= -0.05 for one in r)
    p = count / len(r)
    assert count > 1
    return (count, p), (told["falls_of_5pct"], told["share_of_falls_of_5pct"])


def _bad_months(rng: np.random.Generator) -> Pair:
    _, told, months = _share(rng)
    worst = sorted(months)[: math.ceil(len(months) / 20)]
    assert len(worst) == 2
    return (sum(worst) / 2, worst[0]), (told["mean_of_worst_months"], told["worst_month"])


def _past_fall(rng: np.random.Generator) -> Pair:
    """An index that falls by an eighth, comes back, and falls by a twelfth, which is no fall.
    A quiet year follows, so that the holdings' own worst month stands apart from both."""
    legs = ((1, 1.2), (1.2, 1.05), (1.05, 1.3), (1.3, 1.2))
    index = np.concatenate([*(np.linspace(*leg, 30) for leg in legs), np.linspace(1.2, 1.5, 300)])
    days = np.datetime64("2020-01-01") + np.arange(len(index))
    worth = np.cumprod(1 + rng.normal(0, 0.01, (len(index), 3)), axis=0)
    w, h, low = np.array([0.5, 0.3, 0.1]), 30, 59  # the last day at the high
    told = book_risk.past_falls(PriceHistory(tuple(days.tolist()), worth, index), w, list("ABC"))
    falls = [one for one in told if one["kind"] == "INDEX_FALL"]
    ours = sum(w[i] * (worth[low, i] / worth[h, i] - 1) for i in range(3))
    return [(1.05 / 1.2 - 1, ours)], [(one["index"], one["book"]) for one in falls]


def _model_check(rng: np.random.Generator) -> Pair:
    expected = rng.uniform(0.008, 0.015, 300)
    came, z = rng.normal(0, expected), norm.ppf(0.95)
    days = tuple(date.fromordinal(date(2025, 1, 1).toordinal() + at) for at in range(300))
    told = book_risk.model_record(StudyRecord(days, expected, came))["spans"]
    return [
        (
            math.sqrt(YEAR / n * sum(expected[-n:] ** 2)),
            math.sqrt(YEAR) * _spread(came[-n:])[1],
            sum(came[-n:] < -z * expected[-n:]),
            n / 20,
        )
        for n in (60, 250)
    ], [
        (
            one["expected_volatility_annualized"],
            one["came_volatility_annualized"],
            one["days_beyond_the_loss"],
            one["days_beyond_expected"],
        )
        for one in told
    ]


def _reach(n: int, h: int) -> int:
    return min(n - 1, max(h - 1, math.floor(4 * (n / 100) ** (2 / 9))))


def _overlapping_error(x: Series, h: int) -> float:
    n, q, around = len(x), _reach(len(x), h), x - x.mean()
    gamma = [sum(around[t] * around[t - j] for t in range(j, n)) / n for j in range(q + 1)]
    return math.sqrt(
        (gamma[0] + 2 * sum((1 - j / (q + 1)) * gamma[j] for j in range(1, q + 1))) / n
    )


def _overlapping(rng: np.random.Generator) -> Pair:
    x = _days(rng, 300)
    told = screening_statistics.newey_west_mean_test(x, minimum_lag=20)
    assert told.t_stat is not None
    return _overlapping_error(x, 21), told.mean / told.t_stat


def _lag(rng: np.random.Generator) -> Pair:
    asked = [(5, 21), (300, 1), (300, 21), (2520, 1), (2520, 63)]
    return [_reach(n, h) for n, h in asked], [
        screening_statistics.newey_west_mean_test(_days(rng, n), minimum_lag=h - 1).lag
        for n, h in asked
    ]


def _overlapping_test(rng: np.random.Generator) -> Pair:
    x = _days(rng, 300)
    t = x.mean() / _overlapping_error(x, 5)
    told = screening_statistics.newey_west_mean_test(x, minimum_lag=4)
    return (t, 2 * (1 - norm.cdf(abs(t)))), (told.t_stat, told.p_value)


def _first_names(rng: np.random.Generator) -> Pair:
    score, came = rng.normal(size=(2, 120))
    first = np.argsort(-score)[:35]
    reading = RankReading(load_alpha_metric_policy())
    reading.hold(score, came)
    return came[first].mean() - np.delete(came, first).mean(), reading.held


def _ranking_in_errors(rng: np.random.Generator) -> Pair:
    """One that looks a day ahead, and one that looks a month."""
    rho, by_formula, by_code = _days(rng), [], []
    for h in (1, 21):
        b = max(21, 4 * h)
        by_formula.append((b, rho.mean() / _block_error(rho, b)))
        together = chance.kept_together(h)
        by_code.append((together, chance.mean_in_errors(rho, together=together)[1]))
    return by_formula, by_code


def _direction(rng: np.random.Generator) -> Pair:
    """The direction of each fold, and the correlation of the scores as it turns them."""
    score, came = rng.normal(size=(2, 40))
    rho = _alike(score, came)
    by_formula, by_code = [], []
    for training in ((0.02, -0.01), (-0.03, 0.01), (0.01, -0.01)):
        turned = oos_evidence._fold_orientation(training)
        assert turned is not None
        by_formula.append((1 if np.mean(training) >= 0 else -1) * rho)
        by_code.append(screening_statistics.spearman_rank_correlation(turned * score, came))
    return by_formula, by_code


def _alike(score: Series, came: Series) -> float:
    a, b = rankdata(score), rankdata(came)
    a, b = a - a.mean(), b - b.mean()
    return sum(a * b) / math.sqrt(sum(a**2) * sum(b**2))


def _ranks_alike(rng: np.random.Generator) -> Pair:
    score, came = rng.normal(size=50).round(1), rng.normal(size=50)
    return _alike(score, came), screening_statistics.spearman_rank_correlation(score, came)


def _mean_correlation(rng: np.random.Generator) -> Pair:
    """The mean of the days' correlations is the mean that the overlapping days are tested by."""
    score, came = rng.normal(size=(2, 30, 40))
    rho = np.array([_alike(a, b) for a, b in zip(score, came, strict=True)])
    return sum(rho) / len(rho), screening_statistics.newey_west_mean_test(rho).mean


def _in_groups(score: Series, came: Series, count: int) -> Series:
    """Each day's mean of the highest group less that of the lowest, by equal parts of the names."""
    ends = score.shape[1] // count
    order = np.argsort(score, axis=1)
    high, low = order[:, -ends:], order[:, :ends]
    return np.array([came[t, high[t]].mean() - came[t, low[t]].mean() for t in range(len(came))])


def _group_spread(rng: np.random.Generator) -> Pair:
    score, came = rng.normal(size=(2, 60, 40))
    told = blocks.sort(_rows(came, score=score), ["score"], "next", groups=5)
    d = _in_groups(score, came, 5)
    return (*d, sum(d) / len(d)), (*told.daily, told(1)["spread"].value)


def _group_test(rng: np.random.Generator) -> Pair:
    """A spread a hair short of the threshold after one test, and a hair past it after four."""
    score, came = rng.normal(size=(2, 640, 30)) / 100
    d = _in_groups(score, came, 5)
    error, by_formula, by_code = _block_error(d, 21), [], []
    top = np.argsort(np.argsort(score, axis=1), axis=1) >= 24
    for m, size in ((1, 0.999), (4, -1.001)):
        c = _cutoff(2 * m, 640)
        moved = came + top * (size * c * error - d.mean())
        told = blocks.sort(_rows(moved, score=score), ["score"], "next", groups=5)(m)["spread"]
        by_formula.append((c * error, abs(size) > 1))
        by_code.append((told.bar * told.error, told.stands))
    return by_formula, by_code


def _deciles(rng: np.random.Generator) -> Pair:
    score, came = rng.normal(size=(2, 53))
    a = rankdata(score)
    place = (a - 0.5) / len(a)
    return came[place >= 0.9].mean() - came[place <= 0.1].mean(), (
        screening_statistics.decile_spread_from_ranks(a, came)
    )


def _known(rng: np.random.Generator) -> tuple[list[float], list[float], dict[str, object]]:
    """Three months of a score that two factors partly explain: the part of its ranks they give
    and the correlation left, by the formulas, and what the product says of it."""
    names, days = 40, 63
    came, score = rng.normal(size=(2, days, names))
    held = _rows(came, score=score)
    said, rests, read = [], [], []
    for t in (0, 21, 42):
        z = rng.random((names, 2))
        score[t] = z @ [2, -1] + rng.normal(size=names) / 2
        read.append(FactorDay(held.sessions[t].item(), tuple(map(str, held.names)), z))
        a, b, z = (one - one.mean(axis=0) for one in (rankdata(score[t]), rankdata(came[t]), z))
        given = z @ np.linalg.inv(z.T @ z + 1e-6 * names * np.eye(2)) @ z.T @ a
        said.append(1 - sum((a - given) ** 2) / sum(a**2))
        rests.append((a - given) @ b / math.sqrt(a @ a * (b @ b)))
    return said, rests, blocks.beyond(score, came, held, read, 1)(1)


def _already_said(rng: np.random.Generator) -> Pair:
    said, _, told = _known(rng)
    return sum(said) / 3, told["already_said_by_them"]


def _beyond(rng: np.random.Generator) -> Pair:
    _, rests, told = _known(rng)
    return sum(rests) / 3, told["rank_correlation"].value


def _left(rng: np.random.Generator) -> Pair:
    came, score, size = rng.normal(size=(3, 5, 30))
    rest = []
    for t in range(5):
        x = np.column_stack((np.ones(30), size[t] - size[t].mean()))
        rest.append(score[t] - x @ np.linalg.inv(x.T @ x) @ x.T @ score[t])
    told = blocks.left(_rows(came, score=score, size=size), "score", ["size"], "rest")
    return rest, told.panel("rest")


def _by_regime(
    rng: np.random.Generator, gap: float = 0.0, m: int = 1
) -> tuple[float, float, int, dict[str, object]]:
    """A spread in and out of a regime of forty days at a time: the slope, its error and how many
    days it looks back, by the formulas, and what the product says of it."""
    days, names, q = 800, 12, 21
    score, came = rng.normal(size=(2, days, names)) / 100
    s = np.arange(days) // 40 % 2
    came = came + gap * (score > np.median(score, axis=1, keepdims=True)) * s[:, None]
    held = _rows(came, score=score, state=np.repeat(s[:, None], names, axis=1).astype(float))
    told = blocks.regimes(held, blocks.sort(held, ["score"], "next", groups=2), "state")(m)
    d = _in_groups(score, came, 2)
    slope = d[s == 1].mean() - d[s == 0].mean()
    e = d - np.where(s == 1, d[s == 1].mean(), d[s == 0].mean())
    x = np.column_stack((np.ones(days), s))
    u = x * e[:, None]
    ahead = [(1 - j / (q + 1)) * u[j:].T @ u[: days - j] for j in range(1, q + 1)]
    omega = u.T @ u + sum(one + one.T for one in ahead)
    inside = np.linalg.inv(x.T @ x)
    v = days / (days - 2) * inside @ omega @ inside
    return slope, math.sqrt(v[1, 1]), q, told


def _regimes(rng: np.random.Generator) -> Pair:
    slope, _, _, told = _by_regime(rng)
    return slope, told["difference"]


def _regime_variance(rng: np.random.Generator) -> Pair:
    _, error, q, told = _by_regime(rng)
    return (error, q), (told["error"], told["lags"])


def _regime_test(rng: np.random.Generator) -> Pair:
    by_formula, by_code = [], []
    for gap, m in ((0.0, 1), (0.004, 4)):
        slope, error, q, told = _by_regime(rng, gap, m)
        c = _cutoff(2 * m, 800, q)
        by_formula.append((c, abs(slope / error) > c))
        by_code.append((told["bar"], told["stands"]))
    assert [one for _, one in by_formula] == [False, True]
    return by_formula, by_code


def _adjusted(rng: np.random.Generator) -> Pair:
    p = np.sort(rng.random(53) ** 6)
    m = len(p)
    h = sum(1 / i for i in range(1, m + 1))
    told = screening_statistics.benjamini_yekutieli(
        tuple((f"{at:02}", float(one)) for at, one in enumerate(p))
    )
    return [min(1, min(m * h * p[j] / (j + 1) for j in range(k, m))) for k in range(m)], [
        told[f"{at:02}"] for at in range(m)
    ]


def _course(r: Series, **more: Series) -> Course:
    """One share of these daily returns, a day before them its first price."""
    days = np.arange(np.datetime64("2015-01-01"), np.datetime64("2026-01-01"))
    days = days[np.is_busday(days)][: len(r) + 1]
    worth = np.concatenate(([1.0], np.cumprod(1 + r)))
    return Course("A", "SHARE", "A", "CLOSE", days, worth[:, None], worth, **more)


def _total_return(rng: np.random.Generator) -> Pair:
    price, paid = 100 * np.cumprod(1 + rng.normal(0, 0.02, 80)), rng.random(80)
    r = (price[1:] + paid[1:]) / price[:-1] - 1
    told = look._since(_course(r, price=price), 0, None)
    whole = math.prod(1 + one for one in r) - 1
    return (whole, price[-1] / price[0] - 1), (
        told["return"].value,
        told["return_by_price"].value,
    )


def _place_of(last: float, among: Series) -> float:
    return sum((one < last) + (one == last) / 2 for one in among) / len(among)


def _usual_volatility(rng: np.random.Generator) -> Pair:
    r = np.concatenate([rng.normal(0, size, 21) for size in rng.uniform(0.01, 0.03, 40)])
    months = [math.sqrt(YEAR) * _spread(r[at : at + 21])[1] for at in range(0, len(r), 21)]
    middle = np.argsort(months)[20]
    r = np.concatenate((r, r[21 * middle : 21 * middle + 21]))
    told, _ = look._relative_volatility(r, _course(r).sessions)
    return (months[middle], _place_of(months[middle], np.array(months))), (
        told["volatility_21_sessions"].value,
        told["volatility_21_sessions_percentile"].value,
    )


def _place(rng: np.random.Generator) -> Pair:
    r = rng.normal(0, 0.02, 300).round(3)
    one = _course(r)
    return _place_of(one.daily()[-1], one.daily()), look._moves(one)[0]["last_day_stands"].value


def _traded_a_day(rng: np.random.Generator) -> Pair:
    traded = rng.uniform(1e6, 2e6, 81)
    told, _ = look._moves(_course(rng.normal(0, 0.02, 80), traded=traded))
    return sum(traded[-20:]) / 20, told["traded_a_day"].value


def _correlation(rng: np.random.Generator) -> Pair:
    first, second = rng.normal(size=(2, 252)) / 100
    second = second + first / 2
    a, b = first - first.mean(), second - second.mean()
    worth = np.vstack((np.ones(2), np.cumprod(1 + np.column_stack((first, second)), axis=0)))
    return sum(a * b) / math.sqrt(sum(a**2) * sum(b**2)), book_risk._ties(worth)[1][0, 1]


def _fitted(rng: np.random.Generator) -> tuple[Series, Series, Series, slopes.SlopesOverTime]:
    n = 252
    x = rng.normal(size=(n, 2)) / 100
    r = x @ [0.8, 0.3] + _days(rng, n)
    around, own = x - x.mean(axis=0), r - r.mean()
    beta = np.linalg.inv(around.T @ around) @ around.T @ own
    return x, own - around @ beta, beta, slopes.slopes_over_time(r, x)


def _slopes(rng: np.random.Generator) -> Pair:
    x, e, beta, told = _fitted(rng)
    r = e + (x - x.mean(axis=0)) @ beta
    return (*beta, 1 - sum(e**2) / sum(r**2)), (*told.slopes, told.explained)


def _slope_errors(rng: np.random.Generator) -> Pair:
    x, e, _, told = _fitted(rng)
    n, q = len(e), math.floor(4 * (len(e) / 100) ** (2 / 9))
    g = np.column_stack((np.ones(n), x))
    u, inside = g * e[:, None], np.linalg.inv(g.T @ g)
    ahead = [(1 - j / (q + 1)) * u[j:].T @ u[: n - j] for j in range(1, q + 1)]
    omega = u.T @ u + sum(one + one.T for one in ahead)
    return (n / (n - 3) * inside @ omega @ inside)[1:, 1:], told.covariance


def _tilt(rng: np.random.Generator) -> Pair:
    place, w = rng.random((50, 1)), rng.random(20) / 15
    names = tuple(f"S{at}" for at in range(50))
    held = [f"S{at}" for at in range(5, 25)]
    (told,) = book_risk.tilts(DayRanks(names, ("mom_252_21",), place), held, w)
    mine = sum(w[at] * place[at + 5, 0] for at in range(20)) / sum(w)
    return mine - sum(place[:, 0]) / 50, told["book"] - told["list"]


def _joined(rng: np.random.Generator) -> Pair:
    """Two pairs and a stray: the mean correlation of the two pairs, a hair above the threshold and
    a hair below it, joins them or does not."""
    by_formula, by_code = [], []
    for size in (0.401, 0.399):
        tie = np.eye(5)
        tie[0, 1] = tie[1, 0] = tie[2, 3] = tie[3, 2] = 0.9
        lean = rng.uniform(-0.05, 0.05, (2, 2))
        tie[:2, 2:4] = size + lean - lean.mean()
        tie[2:4, :2] = tie[:2, 2:4].T
        names = tuple("ABCDE")
        held = book_risk.Held(names, names, names, np.full(5, 0.2))
        told = book_risk.groups(np.arange(5), tie, held, np.full(5, 0.2))
        between = sum(tie[i, j] for i in (0, 1) for j in (2, 3)) / 4
        by_formula.append(1 if between >= 0.4 else 2)
        by_code.append(len(told))
    return by_formula, by_code


def _worst_days(rng: np.random.Generator) -> Pair:
    by_formula, by_code = [], []
    for n in (70, 252):
        market, own = rng.normal(0, 0.01, (2, n))
        k = max(math.ceil(n / 20), 5)
        r = np.array([own[at] for at in sorted(range(n), key=lambda at: market[at])[:k]])
        days = np.datetime64("2020-01-01") + np.arange(n + 1)
        together = Together(False, days[:-1], days[1:], own[:, None], np.arange(n))
        told = relate._worst(own, market, together)["on_its_worst_days"]
        by_formula.append((r.mean(), _spread(r)[1] / math.sqrt(k), k))
        by_code.append((told.value, told.error, told.count))
    return by_formula, by_code


def _after_another(
    rng: np.random.Generator, size: float = 0.0, looks: int = 1
) -> tuple[float, float, dict[str, object]]:
    """The slope of B's next day on A's and its error, by the formulas, and what is said of them."""
    n = 700
    a, b, market = rng.normal(size=(3, n)) / 100
    x = np.column_stack((np.ones(n - 1), a[:-1], b[:-1], market[:-1]))
    inside = np.linalg.inv(x.T @ x)
    if size:
        beta = inside @ x.T @ b[1:]
        b = b.copy()
        b[1:] += x[:, 1] * (size - beta[1])
        x[:, 2] = b[:-1]
        inside = np.linalg.inv(x.T @ x)
    beta = inside @ x.T @ b[1:]
    e = b[1:] - x @ beta
    c = inside @ sum(e[t] ** 2 * np.outer(x[t], x[t]) for t in range(n - 1)) @ inside
    held = _rows(np.zeros((n, 2)), move=np.column_stack((a, b)))
    told = blocks.moves_first(held, "move", market)(looks)
    pair = next(one for one in told["strongest"] if one["first"] == "S00")
    return beta[1], math.sqrt(c[1, 1]), pair | {"bar": told["bar"]}


def _next_day(rng: np.random.Generator) -> Pair:
    beta, _, told = _after_another(rng)
    return beta, told["slope"]


def _next_day_error(rng: np.random.Generator) -> Pair:
    _, error, told = _after_another(rng)
    return error, told["error"]


def _next_day_test(rng: np.random.Generator) -> Pair:
    """Two ordered pairs and the other tests: a slope of nothing and one of a third."""
    by_formula, by_code = [], []
    for size, looks in ((0.0, 1), (0.3, 5)):
        beta, error, told = _after_another(rng, size, looks)
        c = _cutoff(2 * (looks - 1 + 2), 699, 1)
        by_formula.append((c, abs(beta / error) > c))
        by_code.append((told["bar"], told["stands"]))
    return by_formula, by_code


def _gap(rng: np.random.Generator) -> tuple[Series, Series, price_gap.Fit]:
    """The logarithms of two prices whose gap keeps nine tenths of itself a day, and their fit."""
    n = 300
    second, noise = np.cumsum(rng.normal(0, 0.02, n)), rng.normal(0, 0.01, n)
    z = np.zeros(n)
    for t in range(1, n):
        z[t] = 0.9 * z[t - 1] + noise[t]
    both = np.column_stack((0.3 + 1.2 * second + z, second))
    around = second - second.mean()
    beta = sum(around * both[:, 0]) / sum(around**2)
    left = both[:, 0] - (both[:, 0].mean() - beta * second.mean()) - beta * second
    return both, left, price_gap.fit(both, np.arange(n))


def _price_ratio(rng: np.random.Generator) -> Pair:
    both, z, told = _gap(rng)
    beta = np.cov(both.T)[0, 1] / np.var(both[:, 1], ddof=1)
    return (beta, both[:, 0].mean() - beta * both[:, 1].mean(), _spread(z)[1]), (
        told.ratio,
        told.intercept,
        told.swing,
    )


def _gap_statistic(rng: np.random.Generator) -> Pair:
    """The number of earlier changes beside the gap is the one the criterion chooses."""
    from statsmodels.tsa.stattools import adfuller

    _, z, told = _gap(rng)
    k = adfuller(z, regression="n", autolag="AIC", result_object=True).lags
    change = np.diff(z)
    y = change[k:]
    x = np.column_stack((z[k:-1], *(change[k - j : -j] for j in range(1, k + 1))))
    phi = np.linalg.inv(x.T @ x) @ x.T @ y
    e = y - x @ phi
    error = math.sqrt(sum(e**2) / (len(y) - x.shape[1]) * np.linalg.inv(x.T @ x)[0, 0])
    assert told.engle_granger is not None
    return phi[0] / error, told.engle_granger.statistic


def _half_time(rng: np.random.Generator) -> Pair:
    _, z, told = _gap(rng)
    past, now = z[:-1] - z[:-1].mean(), z[1:]
    assert told.half_time is not None
    return math.log(1 / 2) / math.log(sum(past * now) / sum(past**2)), told.half_time.sessions


def _wide_gaps(rng: np.random.Generator) -> Pair:
    both, z, told = _gap(rng)
    later = both + np.column_stack((rng.normal(0, 0.03, len(both)), np.zeros(len(both))))
    d = (later[:, 0] - told.intercept - told.ratio * later[:, 1]) / _spread(z)[1]
    held = price_gap.replay(told, later, np.arange(len(later)))
    return (d[-1], sum(abs(d) > 2)), (held.latest, held.wide_days)


def _expected(logs: Series) -> Series:
    """The volatility expected for each day after the first 63, and for the day after the last."""
    kept = [_spread(logs[:63])[1] ** 2]
    for one in logs[63:]:
        kept.append(0.94 * kept[-1] + 0.06 * one**2)
    return np.sqrt(kept)


def _range_ends(logs: Series, h: int) -> Series:
    logs = logs[-500:]
    sigma = _expected(logs)
    own = np.quantile((logs[63:] / sigma[:-1])[-252:], [0.1, 0.9])
    q = own / math.sqrt(h) + (1 - 1 / math.sqrt(h)) * norm.ppf([0.1, 0.9])
    return np.exp(math.sqrt(h) * sigma[-1] * q) - 1


def _next_day_range(rng: np.random.Generator) -> Pair:
    logs = rng.standard_t(4, 420) / 80
    told = foretell._range(logs, 1)
    assert told is not None
    return _range_ends(logs, 1).round(6), told[1:]


def _longer_range(rng: np.random.Generator) -> Pair:
    logs = rng.standard_t(4, 420) / 80
    return [_range_ends(logs, h).round(6) for h in (5, 21)], [
        (foretell._range(logs, h) or ())[1:] for h in (5, 21)
    ]


def _coverage(rng: np.random.Generator) -> Pair:
    r = np.expm1(rng.standard_t(4, 460) / 80)
    one, logs, h = _course(r), np.log1p(r), 5
    inside = []
    for end in range(len(r), 0, -h):
        if (start := end - h) < 63 + 252:
            break
        low, high = _range_ends(logs[:start], h).round(6)
        inside.append(low <= math.prod(1 + r[start:end]) - 1 <= high)
    _, held = foretell._looked_back(one, h, one.known())
    return (sum(inside) / len(inside), len(inside)), (sum(held) / len(held), len(held))


def _traded_course(rng: np.random.Generator, h: int) -> tuple[float, Series, dict[str, float]]:
    """The level of a share's traded value now and how far past spans came from theirs, by the
    formulas, and the range the product gives."""
    traded = np.exp(rng.normal(15, 0.4, 400))
    told = foretell._traded(_course(rng.normal(0, 0.01, 399), traded=traded), h)
    logs, level = np.log(traded), [np.log(traded[:63]).mean()]
    for one in logs[63:]:
        level.append(0.94 * level[-1] + 0.06 * one)
    e = [math.log(traded[t : t + h].mean()) - level[t - 63] for t in range(63, len(traded) - h + 1)]
    return level[-1], np.array(e[-252:]), {name: one.value for name, one in told.items()}


def _traded_middle(rng: np.random.Generator) -> Pair:
    level, e, told = _traded_course(rng, 5)
    return math.exp(level + np.median(e)), told["traded_middle"]


def _traded_ends(rng: np.random.Generator) -> Pair:
    level, e, told = _traded_course(rng, 1)
    return np.exp(level + np.quantile(e, [0.1, 0.9])), (told["traded_low"], told["traded_high"])


def _met(
    rng: np.random.Generator, size: float = 0.0, m: int = 1
) -> tuple[Series, float, blocks.Mean, float]:
    """The days' differences between names that met a condition and the others, moved to lie `size`
    thresholds from nothing; their threshold in returns; and what the product says of them."""
    came = rng.normal(size=(640, 30)) / 100
    met = rng.random((640, 30)) < 0.4
    met[:, 0], met[:, 1] = True, False
    d = np.array([one[has].mean() - one[~has].mean() for one, has in zip(came, met, strict=True)])
    bar = _cutoff(2 * m, 640) * _block_error(d, 21)
    if size:
        came, d = came + met * (size * bar - d.mean()), d + size * bar - d.mean()
    told = blocks.test(_rows(came, met=met.astype(float)), "met", "next")(m)
    return d, bar, told["gap"], told["would_have_seen"]


def _condition(rng: np.random.Generator) -> Pair:
    d, _, told, _ = _met(rng)
    return sum(d) / len(d), told.value


def _condition_test(rng: np.random.Generator) -> Pair:
    by_formula, by_code = [], []
    for m, size in ((1, 0.999), (4, -1.001)):
        _, bar, told, _ = _met(rng, size, m)
        by_formula.append((bar, abs(size) > 1))
        by_code.append((told.bar * told.error, told.stands))
    return by_formula, by_code


def _condition_seen(rng: np.random.Generator) -> Pair:
    d, _, _, seen = _met(rng)
    return (_cutoff(2, 640) + norm.ppf(4 / 5)) * _block_error(d, 21), seen


MEAN_AND_SPREAD = (
    r"\bar r = \frac{1}{n} \sum_{t=1}^{n} r_t, "
    r"\qquad s^2 = \frac{1}{n - 1} \sum_{t=1}^{n} (r_t - \bar r)^2"
)
WORKED: dict[str, tuple[tuple[str, Callable[[np.random.Generator], Pair]], ...]] = {
    "added-to-earlier-files": (
        (
            (
                r"(\hat a, \hat\beta) = \arg\min_{a,\, \beta} \sum_{t=1}^{n} \Big(d_t - a "
                r"- \sum_{j=1}^{k} \beta_j\, d_{j,t}\Big)^2"
            ),
            _added_mean,
        ),
        (
            (
                r"\hat e_t = d_t - \sum_{j=1}^{k} \hat\beta_j\, d_{j,t}, \qquad "
                r"\widehat{\mathrm{se}}(\hat a) = \widehat{\mathrm{se}}(\bar e)\, "
                r"\sqrt{\frac{n}{n - k}}"
            ),
            _added_error,
        ),
    ),
    "annualized-volatility": (
        (MEAN_AND_SPREAD, _deviation),
        (r"\hat\sigma = \sqrt{A}\, s", _volatility),
        (
            (
                r"\widehat{\mathrm{se}}(\hat\sigma) = \frac{\hat\sigma}{2} "
                r"\sqrt{\frac{\hat\kappa - 1}{n}}, \qquad \hat\kappa = "
                r"\frac{\frac{1}{n} \sum_{t=1}^{n} (r_t - \bar r)^4}"
                r"{\left(\frac{1}{n} \sum_{t=1}^{n} (r_t - \bar r)^2\right)^2}"
            ),
            _volatility_error,
        ),
    ),
    "average-traded-value": ((r"\bar Q = \frac{1}{n} \sum_{t=1}^{n} Q_t", _traded_a_day),),
    "bar-for-tries": (
        (
            (r"\Pr\Big(\max_{1 \le j \le m} T_j \le c_m\Big) = F_{t_\nu}(c_m)^m = 1 - " r"\alpha"),
            _level,
        ),
        (
            (
                r"c_m = F^{-1}_{t_\nu}\!\left((1 - \alpha)^{1/m}\right), \qquad \nu = "
                r"\frac{n}{b} - 1"
            ),
            _bar,
        ),
    ),
    "beyond-known-factors": (
        (
            (
                r"\hat u_t = \tilde Z_t \left( \tilde Z_t^{\top} \tilde Z_t + \lambda N_t "
                r"I \right)^{-1} \tilde Z_t^{\top} \tilde u_t"
            ),
            _already_said,
        ),
        (
            (
                r"\rho_t^{\perp} = \frac{(\tilde u_t - \hat u_t)^{\top} \tilde "
                r"v_t}{\lVert \tilde u_t \rVert\, \lVert \tilde v_t \rVert}"
            ),
            _beyond,
        ),
    ),
    "block-error": (
        (
            (
                r"\bar x = \frac{1}{n} \sum_{t=1}^{n} x_t, \qquad \bar x_i = \frac{1}{b} "
                r"\sum_{j=0}^{b-1} x_{i+j}"
            ),
            _block_means,
        ),
        (
            (
                r"\widehat{\mathrm{se}}(\bar x) = \sqrt{\frac{b}{n} \cdot \frac{1}{n} "
                r"\sum_{i=1}^{n} (\bar x_i - \bar x)^2}"
            ),
            _error,
        ),
    ),
    "chance-score": ((r"B = (p - o)^2", _score),),
    "condition-against-its-like": (
        (
            (
                r"d_t = \bar y_{1,t} - \bar y_{0,t}, \qquad \bar d = \frac{1}{n} "
                r"\sum_{t=1}^{n} d_t"
            ),
            _condition,
        ),
        (r"T = \frac{\bar d}{\widehat{\mathrm{se}}(\bar d)}, \qquad |T| > c_{2m}", _condition_test),
        (
            (
                r"\delta_{\min} = \left( c_{2m} + \Phi^{-1}(4/5) \right) "
                r"\widehat{\mathrm{se}}(\bar d)"
            ),
            _condition_seen,
        ),
    ),
    "correlation-groups": (
        (
            (
                r"\bar\rho_{gh} = \frac{1}{|g|\, |h|} \sum_{i \in g} \sum_{j \in h} "
                r"\hat\rho_{ij}"
            ),
            _joined,
        ),
    ),
    "coverage-of-past-ranges": (
        (
            (
                r"\hat p = \frac{1}{K} \sum_{k=1}^{K} \mathbf{1}\{ B_k^{-} \le R_k \le "
                r"B_k^{+} \}"
            ),
            _coverage,
        ),
    ),
    "cross-section-residual": (
        (r"\hat e_t = y_t - X_t \left( X_t^{\top} X_t \right)^{-1} X_t^{\top} y_t", _left),
    ),
    "daily-correlation": (
        (
            (
                r"\hat\rho = \frac{\sum_{t=1}^{n} (r_{1,t} - \bar r_1)(r_{2,t} - \bar "
                r"r_2)}{\sqrt{\sum_{t=1}^{n} (r_{1,t} - \bar r_1)^2 \sum_{t=1}^{n} "
                r"(r_{2,t} - \bar r_2)^2}}"
            ),
            _correlation,
        ),
    ),
    "decile-spread": (
        (
            (
                r"\pi_{i,t} = \frac{u_{i,t} - 1/2}{N_t}, \qquad d_t = \frac{1}{|Q_t^{+}|} "
                r"\sum_{i \in Q_t^{+}} y_{i,t} - \frac{1}{|Q_t^{-}|} \sum_{i \in Q_t^{-}} "
                r"y_{i,t}"
            ),
            _deciles,
        ),
    ),
    "diversification-ratio": (
        (
            (
                r"\sigma_p^2 = w^{\top} \Sigma\, w, \qquad N_{\mathrm{eff}} = \left( "
                r"\frac{\sum_i |w_i|\, \sigma_i}{\sigma_p} \right)^2"
            ),
            _diversification,
        ),
    ),
    "engle-granger": (
        (
            (
                r"\log P_{1,t} = a + \beta \log P_{2,t} + z_t, \qquad \hat z_t = \log "
                r"P_{1,t} - \hat a - \hat\beta \log P_{2,t}"
            ),
            _price_ratio,
        ),
        (
            (
                r"\Delta \hat z_t = \phi\, \hat z_{t-1} + \sum_{j=1}^{k} \psi_j\, \Delta "
                r"\hat z_{t-j} + u_t, \qquad T = "
                r"\frac{\hat\phi}{\widehat{\mathrm{se}}(\hat\phi)}"
            ),
            _gap_statistic,
        ),
        (
            (
                r"\hat z_t = \mu + \theta\, \hat z_{t-1} + v_t, \qquad h = "
                r"\frac{\ln(1/2)}{\ln \hat\theta}"
            ),
            _half_time,
        ),
        (r"D_t = \frac{\hat z_t}{s_z}, \qquad |D_t| > 2", _wide_gaps),
    ),
    "ewma-volatility": (
        (r"\hat\sigma_{t+1}^2 = \lambda\, \hat\sigma_t^2 + (1 - \lambda)\, \ell_t^2", _fading),
    ),
    "expected-shortfall": (
        (
            (
                r"\mathrm{ES}_{1-\alpha} = -\mathbb{E}\left[ r_{p,t} \mid r_{p,t} < "
                r"-\mathrm{VaR}_{1-\alpha} \right], \qquad \mathrm{ES}_{1-\alpha} = "
                r"\frac{\varphi(z)}{\alpha}\, \sigma_p, \qquad z = \Phi^{-1}(1 - \alpha)"
            ),
            _shortfall,
        ),
        (
            (
                r"\widehat{\mathrm{ES}} = -\frac{1}{\alpha n} \Big( \sum_{j=1}^{k} "
                r"r_{(j)} + (\alpha n - k)\, r_{(k+1)} \Big), \qquad k = \lfloor \alpha n "
                r"\rfloor"
            ),
            _past_shortfall,
        ),
    ),
    "factor-tilts": (
        (
            (
                r"\delta_f = \frac{\sum_{i} w_i\, g_{i,f}}{\sum_{i} w_i} - \frac{1}{N} "
                r"\sum_{i=1}^{N} g_{i,f}"
            ),
            _tilt,
        ),
    ),
    "false-discovery-rate": (
        (
            (
                r"k^{*} = \max\left\{ k : p_{(k)} \le \frac{k\, \alpha}{m\, h_m} "
                r"\right\}, \qquad h_m = \sum_{i=1}^{m} \frac{1}{i}"
            ),
            _false_findings,
        ),
        (
            (
                r"\tilde p_{(k)} = \min\left\{ 1,\ \min_{j \ge k} \frac{m\, h_m\, "
                r"p_{(j)}}{j} \right\}"
            ),
            _adjusted,
        ),
    ),
    "fama-macbeth-regression": (
        (
            (
                r"z(y_{i,t}) = a_t + \beta_t\, z(x_{i,t}) + \gamma_t^{\top} Z_{i,t} + "
                r"e_{i,t}, \qquad \bar\beta = \frac{1}{n} \sum_{t=1}^{n} \hat\beta_t"
            ),
            _daily_slopes,
        ),
    ),
    "lead-and-lag": (
        (
            (
                r"r_{j,t+1} = a + \beta\, r_{i,t} + \gamma\, r_{j,t} + \theta\, r_{m,t} + "
                r"e_{t+1}"
            ),
            _next_day,
        ),
        (
            (
                r"\hat C = (X^{\top} X)^{-1} \Big( \sum_{t} \hat e_{t+1}^2\, x_t "
                r"x_t^{\top} \Big) (X^{\top} X)^{-1}"
            ),
            _next_day_error,
        ),
        (
            (r"T = \frac{\hat\beta}{\widehat{\mathrm{se}}(\hat\beta)}, \qquad |T| > " r"c_{2m}"),
            _next_day_test,
        ),
    ),
    "lead-between-two": (
        (
            (
                r"d_t = r_{i,t} - r_{0,t}, \qquad \bar d = \frac{1}{n} \sum_{t=1}^{n} d_t, "
                r"\qquad L = A\, \bar d"
            ),
            _difference,
        ),
        (
            (
                r"T = \frac{\bar d}{\widehat{\mathrm{se}}(\bar d)}, \qquad |T| > c_{2m}, "
                r"\qquad c_{2m} = F^{-1}_{t_\nu}\!\left((1 - \alpha)^{1/(2m)}\right), "
                r"\qquad \nu = \frac{n}{b} - 1"
            ),
            _told_apart,
        ),
        (
            (r"Y_{+} = \frac{n}{A} \left( \left( \frac{c_{2m}}{T} \right)^2 - 1 \right)"),
            _more_years,
        ),
    ),
    "market-beta": (
        (
            (
                r"s_{pm} = \frac{1}{n - 1} \sum_{t=1}^{n} (r_{p,t} - \bar r_p)"
                r"(r_{m,t} - \bar r_m), \qquad "
                r"s_m^2 = \frac{1}{n - 1} \sum_{t=1}^{n} (r_{m,t} - \bar r_m)^2"
            ),
            _covariance,
        ),
        (r"\hat\beta = \frac{s_{pm}}{s_m^2}", _market_beta),
    ),
    "maximum-drawdown": (
        (
            (
                r"V_0 = 1, \qquad V_t = V_{t-1} (1 + r_t), "
                r"\qquad M_t = \max_{0 \le u \le t} V_u, \qquad D_t = 1 - \frac{V_t}{M_t}"
            ),
            _fall_by_day,
        ),
        (r"D_{\max} = \max_{0 \le t \le n} D_t", _fall),
    ),
    "mean-over-overlapping-days": (
        (
            (
                r"\hat\gamma_j = \frac{1}{n} \sum_{t=j+1}^{n} (x_t - \bar x)(x_{t-j} - "
                r"\bar x), \qquad \widehat{\mathrm{se}}(\bar x) = \sqrt{\frac{1}{n} \Big( "
                r"\hat\gamma_0 + 2 \sum_{j=1}^{q} \big( 1 - \tfrac{j}{q+1} \big) "
                r"\hat\gamma_j \Big)}"
            ),
            _overlapping,
        ),
        (
            (
                r"q = \min\left\{ n - 1,\ \max\{ h - 1,\ q_n \} \right\}, \qquad q_n = "
                r"\left\lfloor 4 \left( \tfrac{n}{100} \right)^{2/9} \right\rfloor"
            ),
            _lag,
        ),
        (
            (
                r"T = \frac{\bar x}{\widehat{\mathrm{se}}(\bar x)}, \qquad p = 2\, \big( "
                r"1 - \Phi(|T|) \big)"
            ),
            _overlapping_test,
        ),
    ),
    "model-test-on-later-days": (
        (
            (
                r"D_t = \frac{1}{K} \sum_{i \in Q_t} y_{i,t} - \frac{1}{N_t - K} \sum_{i \notin "
                r"Q_t} y_{i,t}"
            ),
            _first_names,
        ),
        (
            (
                r"T = \frac{\mathrm{IC}}{\widehat{\mathrm{se}}_b(\mathrm{IC})}, \qquad b = "
                r"\max\{ b_0,\ a h \}"
            ),
            _ranking_in_errors,
        ),
    ),
    "own-past-range": (
        (
            (
                r"x_t = \frac{\ell_t}{\hat\sigma_t}, \qquad B(u) = \exp\left( "
                r"\hat\sigma_{n+1}\, \hat Q(u) \right) - 1"
            ),
            _next_day_range,
        ),
    ),
    "past-falls": (
        (
            (
                r"\frac{I_l}{I_h} - 1 \le -u, \qquad R_p = \sum_{i} w_i \left( "
                r"\frac{V_{i,l}}{V_{i,h}} - 1 \right)"
            ),
            _past_fall,
        ),
    ),
    "place-among-its-days": (
        (
            (
                r"\pi = \frac{1}{n} \sum_{t=1}^{n} \left( \mathbf{1}\{r_t < r_n\} + "
                r"\tfrac{1}{2}\, \mathbf{1}\{r_t = r_n\} \right)"
            ),
            _place,
        ),
    ),
    "principal-directions": (
        (
            (
                r"P_g = \frac{\sum_{j \in g} \lambda_j\, (v_j^{\top} w)^2}{w^{\top} "
                r"\hat\Sigma\, w}, \qquad N_{\mathrm{eff}} = \frac{1}{\sum_g P_g^2}"
            ),
            _directions,
        ),
    ),
    "range-over-a-longer-span": (
        (
            (
                r"q_h(u) = \frac{1}{\sqrt{h}}\, \hat Q(u) + \left(1 - "
                r"\frac{1}{\sqrt{h}}\right) \Phi^{-1}(u)"
            ),
            _longer,
        ),
        (r"B_h(u) = \exp\left( \sqrt{h}\, \hat\sigma_{n+1}\, q_h(u) \right) - 1", _longer_range),
    ),
    "rank-correlation": (
        (
            (
                r"\rho_t = \frac{\sum_{i} (u_{i,t} - \bar u_t)(v_{i,t} - \bar "
                r"v_t)}{\sqrt{\sum_{i} (u_{i,t} - \bar u_t)^2 \sum_{i} (v_{i,t} - \bar "
                r"v_t)^2}}"
            ),
            _ranks_alike,
        ),
        (r"\mathrm{IC} = \frac{1}{n} \sum_{t=1}^{n} \rho_t", _mean_correlation),
    ),
    "regime-difference": (
        (r"d_t = \mu + \beta S_t + e_t, \qquad \hat\beta = \bar d_1 - \bar d_0", _regimes),
        (
            (
                r"\hat\Omega = \sum_{j=-q}^{q} \Big( 1 - \tfrac{|j|}{q+1} \Big) \sum_t "
                r"\hat e_t\, \hat e_{t-j}\, x_t x_{t-j}^{\top}, \qquad \hat C = "
                r"\frac{n}{n-2}\, (X^{\top} X)^{-1}\, \hat\Omega\, (X^{\top} X)^{-1}"
            ),
            _regime_variance,
        ),
        (
            (r"T = \frac{\hat\beta}{\widehat{\mathrm{se}}(\hat\beta)}, \qquad |T| > " r"c_{2m}"),
            _regime_test,
        ),
    ),
    "risk-model-check": (
        (
            (
                r"\sigma_{\mathrm{exp}} = \sqrt{\frac{A}{n} \sum_{t=1}^{n} "
                r"\sigma_{p,t}^2}, \qquad \hat\sigma = \sqrt{A}\, s, \qquad N = "
                r"\sum_{t=1}^{n} \mathbf{1}\{ r_{p,t} < -z\, \sigma_{p,t} \}"
            ),
            _model_check,
        ),
    ),
    "sector-factor-risk": (
        (
            (
                r"\Sigma = G \left( B\, \Omega\, B^{\top} + \Delta \right) G, \qquad "
                r"G_{ii} = \frac{\sigma_i}{\sqrt{(B\, \Omega\, B^{\top} + \Delta)_{ii}}}, "
                r"\qquad \sigma_p^2 = w^{\top} \Sigma\, w"
            ),
            _sector_risk,
        ),
        (r"\rho_i = \frac{w_i\, (\Sigma w)_i}{\sigma_p^2}, \qquad \sum_i \rho_i = 1", _risk_shares),
    ),
    "sharpe-ratio": (
        (MEAN_AND_SPREAD, _deviation),
        (r"\hat S = \frac{A\, \bar r}{\sqrt{A}\, s} = \sqrt{A}\, \frac{\bar r}{s}", _sharpe),
    ),
    "slopes-over-time": (
        (
            (
                r"r_t = a + x_t^{\top} \beta + e_t, \qquad \hat\beta = \left( \tilde "
                r"X^{\top} \tilde X \right)^{-1} \tilde X^{\top} \tilde r, \qquad R^2 = 1 "
                r"- \frac{\sum_t \hat e_t^2}{\sum_t (r_t - \bar r)^2}"
            ),
            _slopes,
        ),
        (
            (
                r"\hat\Omega = \sum_{j=-q}^{q} \Big( 1 - \tfrac{|j|}{q+1} \Big) \sum_t "
                r"\hat e_t\, \hat e_{t-j}\, g_t g_{t-j}^{\top}, \qquad \hat C = "
                r"\frac{n}{n-k}\, (G^{\top} G)^{-1}\, \hat\Omega\, (G^{\top} G)^{-1}"
            ),
            _slope_errors,
        ),
    ),
    "sorted-groups": (
        (
            (
                r"d_t = \bar y_{G,t} - \bar y_{1,t}, \qquad \bar d = \frac{1}{n} "
                r"\sum_{t=1}^{n} d_t"
            ),
            _group_spread,
        ),
        (r"T = \frac{\bar d}{\widehat{\mathrm{se}}(\bar d)}, \qquad |T| > c_{2m}", _group_test),
    ),
    "strategy-lead": (
        (
            (
                r"d_t = r^{\mathrm{s}}_t - r^{\mathrm{ew}}_t, "
                r"\qquad \bar d = \frac{1}{n} \sum_{t=1}^{n} d_t, \qquad L = A\, \bar d"
            ),
            _lead,
        ),
        (r"T = \frac{\bar d}{\widehat{\mathrm{se}}(\bar d)}", _statistic),
        (
            (
                r"T > c_m, \qquad c_m = F^{-1}_{t_\nu}\!\left((1 - \alpha)^{1/m}\right), "
                r"\qquad \nu = \frac{n}{b} - 1"
            ),
            _rejected,
        ),
        (
            (
                r"\hat a > c_m \max\left\{\widehat{\mathrm{se}}(\hat a),\ "
                r"\widehat{\mathrm{se}}(\bar d)\right\}"
            ),
            _verdict,
        ),
    ),
    "total-return": (
        (
            (
                r"r_t = \frac{P_t + D_t}{P_{t-1}} - 1, \qquad R = \prod_{t=1}^{n} (1 + "
                r"r_t) - 1, \qquad R_{\mathrm{price}} = \frac{P_n}{P_0} - 1"
            ),
            _total_return,
        ),
    ),
    "traded-value-range": (
        (
            (
                r"g_{t+1} = \lambda\, g_t + (1 - \lambda) \log Q_t, \qquad e_t = "
                r"\log\Big( \frac{1}{h} \sum_{j=0}^{h-1} Q_{t+j} \Big) - g_t"
            ),
            _traded_middle,
        ),
        (r"B(u) = \exp\left( g_{n+1} + \hat Q_e(u) \right)", _traded_ends),
    ),
    "usual-volatility": (
        (
            (
                r"\hat\sigma_k = \sqrt{A}\, s_k, \qquad \pi = \frac{1}{K} \sum_{k=1}^{K} "
                r"\left( \mathbf{1}\{\hat\sigma_k < \hat\sigma_0\} + \tfrac{1}{2}\, "
                r"\mathbf{1}\{\hat\sigma_k = \hat\sigma_0\} \right)"
            ),
            _usual_volatility,
        ),
    ),
    "value-at-risk": (
        (
            (
                r"\Pr(r_{p,t} < -\mathrm{VaR}) = \alpha, \qquad \mathrm{VaR} = z\, "
                r"\sigma_p, \qquad z = \Phi^{-1}(1 - \alpha)"
            ),
            _loss,
        ),
    ),
    "walk-forward": (
        (
            (
                r"\hat\delta_k = \begin{cases} 1 & \bar\rho_k \ge 0 \\ -1 & \bar\rho_k < "
                r"0 \end{cases}, \qquad x_t = \hat\delta_k\, \rho_t"
            ),
            _direction,
        ),
    ),
    "when-the-market-falls": (
        (
            (
                r"K = \max\left\{ \lceil u\, n \rceil,\ K_0 \right\}, \qquad \bar r_K = "
                r"\frac{1}{K} \sum_{j=1}^{K} r_{(j)}, \qquad \widehat{\mathrm{se}}(\bar "
                r"r_K) = \frac{s_K}{\sqrt{K}}"
            ),
            _worst_days,
        ),
    ),
    "worst-days-and-months": (
        (
            (
                r"N = \sum_{t=1}^{n} \mathbf{1}\{ r_t \le -u \}, \qquad \hat p = "
                r"\frac{N}{n}, \qquad \widehat{\mathrm{se}}(\hat p) = \sqrt{\frac{\hat "
                r"p\,(1 - \hat p)}{n}}"
            ),
            _bad_days,
        ),
        (
            (
                r"\bar R = \frac{1}{K} \sum_{j=1}^{K} R_{(j)}, \qquad K = \left\lceil "
                r"\frac{M}{G} \right\rceil"
            ),
            _bad_months,
        ),
    ),
}


@pytest.mark.proves("methods.a_formula_shown_gives_the_products_own_number")
def test_every_formula_shown_has_a_working_under_its_own_text() -> None:
    worked = {(key, at): tex for key, each in WORKED.items() for at, (tex, _) in enumerate(each)}
    assert worked == WRITTEN


@pytest.mark.proves("methods.a_formula_shown_gives_the_products_own_number")
@pytest.mark.parametrize(
    "worked", [work for each in WORKED.values() for _, work in each], ids=lambda one: one.__name__
)
def test_a_formula_worked_as_it_is_written_gives_the_products_number(
    worked: Callable[[np.random.Generator], Pair],
) -> None:
    for seed in (1228, 1229, 1230):
        by_formula, by_product = worked(np.random.default_rng(seed))
        np.testing.assert_allclose(
            np.asarray(by_product, dtype=float),
            np.asarray(by_formula, dtype=float),
            rtol=1e-9,
            atol=1e-15,
        )
