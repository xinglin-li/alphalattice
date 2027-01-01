"""One half of the shipped pair as a file, beside the installed book of the same rule.

integration: the file runs in its own guarded process, as it does when it is judged.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from alphalattice.capabilities.portfolio_backtesting.segments import (
    run_portfolio_walk_forward_segment,
)
from alphalattice.control.task_control.strategy_authoring import STARTS, answer
from alphalattice.control.task_control.strategy_child import StrategyChild
from alphalattice.control.task_control.strategy_day import DayTable
from alphalattice.control.task_control.strategy_file import read_strategy
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import (
    PartAnswer,
    StrategyBook,
)
from alphalattice.investment.portfolio_strategy_lab.application.tranche_book_execution import (
    CappedSleeveBookProvider,
    TrancheFormationInputs,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/strategy_book.py"

DAYS, NAMES = 120, 110


@pytest.mark.proves("portfolio_strategy_lab.one_half_of_the_pair_as_a_file_is_the_same_book")
def test_one_half_of_the_pair_as_a_file_holds_what_the_installed_book_holds(
    tmp_path: Path,
) -> None:
    """The same scores, both books opened from nothing on the same day, no limit on one name:
    the file's shares are the installed book's choice for each part, and so is every weight."""
    rng = np.random.default_rng(1223)
    names = tuple(f"N{number:03d}" for number in range(NAMES))
    days = tuple(date(2025, 1, 1) + timedelta(days=number) for number in range(DAYS))
    scores = rng.normal(size=(DAYS, NAMES))
    for day in range(1, DAYS):  # a score mostly keeps its place from day to day
        scores[day] = 0.95 * scores[day - 1] + 0.31 * scores[day]
    scores[rng.random(scores.shape) < 0.02] = np.nan
    market = SimpleNamespace(
        formation_sessions=days,
        ordered_listing_ids=names,
        member=np.ones(scores.shape, dtype=bool),
        tradable=np.ones(scores.shape, dtype=bool),
        execution_available=np.ones(scores.shape, dtype=bool),
        realized_simple_returns=rng.normal(3e-4, 0.02, scores.shape),
        close_moves=rng.normal(0, 0.01, scores.shape),
        leaves=np.zeros(scores.shape, dtype=bool),
        capacity_evidence_available=False,
        paper=None,
        sector_exposure_matrix=np.zeros((1, NAMES)),
        equal_weight_sector_exposure=np.zeros(1),
    )
    installed = CappedSleeveBookProvider(
        top_k=35,
        exit_rank=70,
        tranches=3,
        aggregate_name_cap=1.0,
        aggregate_cap_start_formation=0,
        formations=tuple(
            TrancheFormationInputs(
                formation_session=day,
                scores=row,
                decision_eligible=np.isfinite(row),
                risk_allocation=None,
                causal_rank_return_curve=None,
            )
            for day, row in zip(days, scores, strict=True)
        ),
        ordered_listing_ids=names,
    )
    strategy = read_strategy(STARTS["momentum"].encode())
    kept: list[PartAnswer] = []

    with StrategyChild(strategy.source, tmp_path) as child:

        def ask(index: int, held: Mapping[str, float]) -> dict[str, float]:
            nothing = np.empty((NAMES, 0))
            table = DayTable(
                day=days[index],
                names=names,
                sectors=(None,) * NAMES,
                factor_ids=("mom_252_21",),
                factors=scores[index][:, None],
                ranks=scores[index][:, None],
                sessions=(days[index],) * 252,  # every name has traded for its year
                returns=np.zeros((252, NAMES)),
                score_ids=(),
                scores=nothing,
            )
            return answer(strategy, child, table, held)

        book = StrategyBook(
            market, parts=strategy.parts, largest_name=1.0, ask=ask, kept=kept.append
        )
        paths = [
            run_portfolio_walk_forward_segment(
                workspace=market,
                decision_provider=provider,
                start_index=0,
                stop_index=DAYS,
                entry_observer=heard,
            )
            for provider, heard in ((installed, None), (book, book.filled))
        ]

    assert strategy.parts == 3
    assert {len(day.asked) for day in kept} == {35}
    np.testing.assert_allclose(
        paths[1].executed_weights, paths[0].executed_weights, rtol=0, atol=1e-12
    )
    np.testing.assert_allclose(
        paths[1].gross_simple_returns, paths[0].gross_simple_returns, rtol=0, atol=1e-12
    )
    assert len({tuple(day.asked) for day in kept}) > DAYS / 2, "the book must change names"
