"""Each formula the documents show, worked as it is written, gives the number the product gives.

A reader checks the product by these formulas, so each stands here under its own text: a formula
that is new, or written otherwise, has no working until one is made for it."""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import date
from uuid import UUID

import numpy as np
import pytest
from numpy.typing import NDArray
from scipy.stats import norm
from scipy.stats import t as student

from alphalattice.capabilities.knowledge.methods import methods
from alphalattice.capabilities.portfolio_backtesting import active_metrics, metrics
from alphalattice.capabilities.quant.level_paths import exponential_average
from alphalattice.capabilities.validation import chance, screening_statistics, spanning
from alphalattice.foundation.data_layer.history_file_results import ScoresResult, settled
from alphalattice.investment.portfolio_strategy_lab.reporting import strategy_lead
from alphalattice.investment.risk_research.surfaces.decomposition import (
    INSTALLED_RISK_DECOMPOSITION_RECIPE,
    FactorIdiosyncraticRiskSurface,
)
from alphalattice.protocols.plugin_contract.readers import BookDay, NotHeld, PriceHistory
from alphalattice.tools.book_risk import work as book_risk
from alphalattice.tools.foretell import work as foretell
from alphalattice.tools.look.work import swings_error
from alphalattice.tools.table import blocks
from alphalattice.tools.table.frame import Column, table

TEST_SOURCE = "src/alphalattice/methods/__init__.py"
WRITTEN = {
    (key, at): formula.tex
    for key, method in methods().items()
    for at, formula in enumerate(method.formulas)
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


def _added(rng: np.random.Generator) -> Pair:
    before = np.column_stack([_days(rng) for _ in range(3)])
    d = 0.4 * before[:, 0] - 0.2 * before[:, 2] + _days(rng)
    n, k = before.shape
    beta = np.linalg.pinv(np.column_stack((np.ones(n), before)))[1:] @ d
    e = d - before @ beta
    a = d.mean() - sum(beta[j] * before[:, j].mean() for j in range(k))
    told = spanning.added(d, before)
    mixed = spanning.added(2 * before[:, 1] + 0.001, before)
    return (a, _block_error(e, 21) * math.sqrt(n / (n - k)), 0.0, 0.0), (
        told.mean,
        told.error,
        mixed.mean,
        mixed.error,
    )


def _volatility(rng: np.random.Generator) -> Pair:
    r = _days(rng)
    s = math.sqrt(sum((r - r.mean()) ** 2) / (len(r) - 1))
    return math.sqrt(YEAR) * s, metrics.annualized_volatility(r)


def _volatility_error(rng: np.random.Generator) -> Pair:
    r = rng.standard_t(6, YEAR) / 100
    sigma = math.sqrt(YEAR) * r.std(ddof=1)
    kappa = np.mean((r - r.mean()) ** 4) / np.mean((r - r.mean()) ** 2) ** 2
    return sigma / 2 * math.sqrt((kappa - 1) / len(r)), swings_error(sigma, r)


def _bar(rng: np.random.Generator) -> Pair:
    asked = [(1, 504), (8, 2016), (100, 2268)]
    return [_cutoff(m, n) for m, n in asked], [chance.bar(m, n) for m, n in asked]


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
        weights=w,
        names=names,
        sectors=dict(zip("ABCD", ("Energy", "Technology", "Technology", "Energy"), strict=True)),
        uncovered={},
        covered=1.0,
        model=model,
        variances=model.per_name_variance(),
        study_task=None,
    )

    def nothing(*_asked: object) -> object:
        raise NotHeld("no.more")

    told = book_risk.answer(
        task_id=UUID(int=1),
        book_day=lambda _task: book,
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
    sessions = np.arange(np.datetime64("2026-01-01"), np.datetime64("2026-02-12"))
    sessions = sessions[np.is_busday(sessions)][:days]
    held = table(
        {
            "day": Column(np.repeat(sessions, names)),
            "symbol": Column(np.tile([f"S{one:02d}" for one in range(names)], days)),
            "score": Column(x.ravel()),
            "size": Column(control.ravel()),
            "next": Column(y.ravel(), known=None, spans=1),
        },
        sessions,
    )
    return sum(b) / days, blocks.regress(held, "score", ["size"], "next")(1)["slope"].value


def _market_beta(rng: np.random.Generator) -> Pair:
    m = rng.normal(0, 0.01, YEAR)
    p = 0.8 * m + rng.normal(0, 0.005, YEAR)
    covariance = np.mean((p - p.mean()) * (m - m.mean()))
    return covariance / np.mean((m - m.mean()) ** 2), active_metrics.beta(p, m)


def _fall(rng: np.random.Generator) -> Pair:
    r = rng.normal(0, 0.02, 300)
    v = np.concatenate(([1.0], np.exp(np.cumsum(r))))
    return min(v[t] / max(v[: t + 1]) - 1 for t in range(len(v))), -metrics.maximum_drawdown(r)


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
    s = math.sqrt(sum((r - r.mean()) ** 2) / (len(r) - 1))
    return math.sqrt(YEAR) * r.mean() / s, metrics.sharpe_ratio(r)


def _lead(rng: np.random.Generator) -> Pair:
    ours, held = _days(rng), _days(rng)
    d = ours - held
    return YEAR / len(d) * sum(d), strategy_lead.lead(ours, held).yearly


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
                        adds=strategy_lead.Lead(small, 0.06 * own),
                        todays_members=False,
                    )
                    by_code.append(told is strategy_lead.Word.BETTER)
    return by_formula, by_code


WORKED: dict[str, tuple[tuple[str, Callable[[np.random.Generator], Pair]], ...]] = {
    "added-to-earlier-files": (
        (
            (
                r"a = \begin{cases} \bar{d} - \sum_j \beta_j \bar{d}_j & \lVert e - \bar{e} "
                r"\rVert > \varepsilon \lVert d - \bar{d} \rVert \\ 0 & \lVert e - \bar{e} "
                r"\rVert \le \varepsilon \lVert d - \bar{d} \rVert \end{cases} \qquad "
                r"\mathrm{se}(a) = \mathrm{se}_b(e) \sqrt{\frac{n}{n - k}}"
            ),
            _added,
        ),
    ),
    "annualized-volatility": (
        (r"\sigma = \sqrt{N}\, s", _volatility),
        (r"\mathrm{se}(\sigma) = \frac{\sigma}{2} \sqrt{\frac{\kappa - 1}{n}}", _volatility_error),
    ),
    "bar-for-tries": (
        (
            r"c_m = F_{t_\nu}^{-1}\!\left((1 - \alpha)^{1/m}\right), \qquad \nu = \frac{n}{b} - 1",
            _bar,
        ),
    ),
    "block-error": (
        (
            (
                r"\mathrm{se} = \sqrt{\frac{b}{n} \cdot \frac{1}{n} \sum_{i=1}^{n} "
                r"\left(\bar{x}_i - \bar{x}\right)^2}"
            ),
            _error,
        ),
    ),
    "chance-score": ((r"(p - o)^2", _score),),
    "diversification-ratio": (
        (r"N = \left( \frac{\sum_i |w_i| \sigma_i}{\sigma_p} \right)^2", _diversification),
    ),
    "ewma-volatility": ((r"\sigma_{t+1}^2 = \lambda \sigma_t^2 + (1 - \lambda) r_t^2", _fading),),
    "expected-shortfall": ((r"\mathrm{ES}=\sigma\,\phi(z)/a", _shortfall),),
    "false-discovery-rate": (
        (r"p_{(k)} \le \frac{k}{m \sum_{i=1}^{m} 1/i}\, \alpha", _false_findings),
    ),
    "fama-macbeth-regression": (
        (
            (
                r"z_t(y_{it}) = a_t + b_t z_t(x_{it}) + c_t^{\mathsf{T}} Z_{it} + e_{it}, "
                r"\qquad \bar b = \frac{1}{T}\sum_{t=1}^{T} b_t"
            ),
            _daily_slopes,
        ),
    ),
    "market-beta": ((r"\beta = \frac{\mathrm{cov}(r_p, r_m)}{\mathrm{var}(r_m)}", _market_beta),),
    "maximum-drawdown": ((r"\min_t \left( \frac{V_t}{\max_{s \le t} V_s} - 1 \right)", _fall),),
    "principal-directions": (
        (
            r"N = \frac{1}{\sum_g P_g^2}, \qquad "
            r"P_g = \frac{\sum_{k \in g} \lambda_k (v_k^{\top} w)^2}{w^{\top} S w}",
            _directions,
        ),
    ),
    "range-over-a-longer-span": (
        (
            (
                r"q_h = \frac{1}{\sqrt{h}}\, q_{\mathrm{own}} + \left(1 - "
                r"\frac{1}{\sqrt{h}}\right) q_{\mathrm{normal}}"
            ),
            _longer,
        ),
    ),
    "sector-factor-risk": (
        (
            (
                r"\Sigma = G \left( B F B^{\top} + E \right) G, \qquad G_{ii} = "
                r"\frac{\sigma_i}{\sqrt{(B F B^{\top} + E)_{ii}}}"
            ),
            _sector_risk,
        ),
    ),
    "sharpe-ratio": ((r"S = \sqrt{N}\, \frac{\bar{r}}{s}", _sharpe),),
    "strategy-lead": (
        (r"L = \frac{N}{n} \sum_{t=1}^{n} d_t", _lead),
        (r"n \ge n^*, \qquad L > c_m E, \qquad A > c_m \max(E_A, E)", _verdict),
    ),
    "value-at-risk": ((r"\mathrm{VaR} = z\, \sigma", _loss),),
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
