"""A record is told with the code's own numbers, and what we work out by hand is the library's."""

from __future__ import annotations

import contextlib
import io
import re
from collections.abc import Callable

import numpy as np
import pytest
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform
from scipy.stats import spearmanr
from statsmodels.regression.linear_model import OLS
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.sandwich_covariance import cov_hac

from alphalattice.capabilities.knowledge.known import known_sources
from alphalattice.capabilities.knowledge.methods import method_told, methods, numbers_of
from alphalattice.capabilities.validation import screening_statistics as ours
from alphalattice.tools.book_risk import work as book_risk
from alphalattice.tools.look.work import swings_error

TEST_SOURCE = "src/alphalattice/capabilities/knowledge/methods.py"
METHODS, SOURCES = methods(), known_sources()  # read once here: a unit test opens no shipped file


@pytest.mark.proves("knowledge.a_method_is_told_and_worked_as_its_record_says")
def test_a_record_is_told_with_the_numbers_the_code_has_now(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A changed constant changes the words, a paper is written out with where it opens, a part is
    named, and no place in the code is told."""
    told = method_told("value-at-risk", "zh")
    assert "1.6449" in told["how"] and told["name"] == METHODS["value-at-risk"].name.zh
    assert told["sources"][0]["address"] == SOURCES["riskmetrics"].address
    assert told["parts"] == [{"id": "sector-factor-risk", "name": "行业因子风险模型"}]
    assert told["checked"][0]["again"] and "code" not in told
    monkeypatch.setattr(book_risk, "ONE_IN_TWENTY", 2.0)
    assert "2.0000" in method_told("value-at-risk")["how"]


def _mean_over_time(rng: np.random.Generator) -> float:
    """The largest gap of our t of a mean over days that follow each other from statsmodels'."""
    gaps = []
    for days, least in ((60, 0), (252, 4), (756, 20)):
        path = np.convolve(rng.normal(0.02, 0.1, days + 4), np.ones(5) / 5, "valid")
        told = ours.newey_west_mean_test(path, minimum_lag=least)
        fit = OLS(path, np.ones(days)).fit()
        error = np.sqrt(cov_hac(fit, nlags=told.lag, use_correction=False)[0, 0])
        gaps.append(abs(told.t_stat - path.mean() / error))
    return float(max(gaps))


def _false_findings(rng: np.random.Generator) -> float:
    gaps = []
    for tests in (1, 2, 53, 200):
        chances = rng.random(tests) ** 4
        told = ours.benjamini_yekutieli(tuple((f"{i:03}", float(p)) for i, p in enumerate(chances)))
        theirs = multipletests(chances, method="fdr_by")[1]
        gaps.append(np.abs([told[f"{i:03}"] for i in range(tests)] - theirs).max())
    return float(max(gaps))


def _ranks(rng: np.random.Generator) -> float:
    gaps = []
    for _ in range(20):
        scores, came = rng.integers(0, 40, 300).astype(float), rng.normal(size=300)
        told = ours.spearman_rank_correlation(scores, came)
        assert told is not None
        gaps.append(abs(told - spearmanr(scores, came).statistic))
    return float(max(gaps))


def _groups(rng: np.random.Generator) -> float:
    """How many of ten made-up books are grouped otherwise than by SciPy's average linkage."""
    names, other = tuple(f"N{i:02}" for i in range(30)), 0
    each = np.full(len(names), 1 / len(names))
    for _ in range(10):
        forces = rng.normal(size=(252, 6))[:, rng.integers(0, 6, len(names))]
        came = forces * rng.uniform(0.3, 1.2, len(names)) + rng.normal(size=(252, len(names)))
        worth = np.vstack([np.ones(len(names)), np.cumprod(1 + came * 0.01, axis=0)])
        known, tie, _ = book_risk._ties(worth)
        held = book_risk.Held(names, names, ("A",) * len(names), each)
        told = {frozenset(one["names"]) for one in book_risk.groups(known, tie, held, each)}
        apart = 1 - tie
        np.fill_diagonal(apart, 0)
        cut = fcluster(
            linkage(squareform(apart, checks=False), "average"), 1 - book_risk.ALIKE, "distance"
        )
        found = [np.flatnonzero(cut == one) for one in np.unique(cut)]
        other += told != {frozenset(names[i] for i in one) for one in found if len(one) > 1}
    return float(other)


@pytest.mark.proves("knowledge.a_method_is_told_and_worked_as_its_record_says")
@pytest.mark.parametrize(
    ("record", "gap"),
    [
        ("mean-over-overlapping-days", _mean_over_time),
        ("false-discovery-rate", _false_findings),
        ("rank-correlation", _ranks),
        ("correlation-groups", _groups),
    ],
    ids=["statsmodels' cov_hac", "statsmodels' fdr_by", "SciPy's spearmanr", "SciPy's linkage"],
)
def test_our_own_workings_are_the_libraries_own(
    record: str, gap: Callable[[np.random.Generator], float]
) -> None:
    """What a record says was held against a library is held against it here, on made-up numbers."""
    assert METHODS[record].library
    assert gap(np.random.default_rng(1226)) < 1e-9


@pytest.mark.proves("knowledge.a_method_is_told_and_worked_as_its_record_says")
@pytest.mark.parametrize(
    ("degrees", "least", "most"),
    [(None, 0.95, 1.03), (6, 0.85, 0.98)],
    ids=["normal returns", "returns with fat tails"],
)
def test_the_error_of_a_volatility_is_the_scatter_of_made_up_years(
    degrees: int | None, least: float, most: float
) -> None:
    """The error told of one year is as wide as the volatility of such years scatters: nearly so
    for normal returns, and somewhat too narrow for those with large days."""
    rng, shape = np.random.default_rng(1226), (4000, 252)
    years = rng.normal(size=shape) if degrees is None else rng.standard_t(degrees, size=shape)
    swings = years.std(axis=1, ddof=1)
    told = [
        swings_error(float(swing), year)
        for swing, year in zip(swings[:250], years[:250], strict=True)
    ]
    assert least < float(np.mean(told)) / float(swings.std()) < most


EXAMPLES = {key: one.example for key, one in METHODS.items() if one.example}


@pytest.mark.proves("knowledge.a_method_is_told_and_worked_as_its_record_says")
@pytest.mark.parametrize("record", [*EXAMPLES], ids=str)
def test_an_example_prints_what_its_record_says(record: str) -> None:
    """Its lines run as they stand, the numbers of the recipe in them are the code's, and each
    number of its words in either language is one that they hold or print."""
    assert _strays(record) == []


@pytest.mark.proves("knowledge.a_method_is_told_and_worked_as_its_record_says")
def test_an_example_does_not_outlive_the_number_it_was_worked_with(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The constant moved and the lines did not."""
    monkeypatch.setattr(book_risk, "ONE_IN_TWENTY", 2.0)
    assert _strays("value-at-risk") == ["quantile"]


def _strays(record: str) -> list[str]:
    """What of an example is not so: a line it does not print, a number of the recipe that is not
    the code's, a number of its words that its lines neither hold nor print."""
    example, said = EXAMPLES[record], io.StringIO()
    held: dict[str, object] = {}
    with contextlib.redirect_stdout(said):
        exec("\n".join(example.run), held)
    odd = [] if said.getvalue().splitlines() == [*example.prints] else [said.getvalue()]
    now = numbers_of(record)
    odd += [name for name in example.numbers if held[name] != pytest.approx(now[name], rel=1e-9)]
    shown = "\n".join((*example.run, *example.prints))
    for language in ("en", "zh"):
        told = method_told(record, language)["example"]
        numbers = re.findall(r"\d+(?:\.\d+)?", f"{told['given']} {told['means']}")
        odd += [f"{language}: {one}" for one in numbers if not _stands(one, shown)]
    return odd


def _stands(number: str, shown: str) -> bool:
    """Whether a number of the words is in what is run or printed, as it is or as a fraction."""
    held = {float(one) for one in re.findall(r"\d+(?:\.\d+)?", shown)}
    return any(abs(float(number) * by - one) < 1e-9 for by in (1.0, 0.01) for one in held)
