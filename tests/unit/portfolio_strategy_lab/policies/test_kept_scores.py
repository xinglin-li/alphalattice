"""Where each company stood by the scores a saved book was chosen by."""

import operator
from datetime import date
from types import SimpleNamespace

import numpy as np
import pytest

from alphalattice.investment.portfolio_strategy_lab.policies.installed_strategies import (
    FROZEN_RESEARCH_BOOK_RECIPES,
)
from alphalattice.investment.portfolio_strategy_lab.policies.kept_scores import (
    book_recipe,
    ranks_on,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/policies/kept_scores.py"

MONDAY, TUESDAY = date(2026, 12, 21), date(2026, 12, 22)


@pytest.mark.proves("portfolio_strategy_lab.a_company_ranks_as_the_engine_ranked_it")
def test_the_best_is_first_a_tie_follows_the_listings_and_none_is_none():
    """The scores of two days stand on lists of their own; a company of neither column is passed
    over without moving the places of the others."""
    scored = {
        "TREND": {
            MONDAY: (("d", "b", "a", "c"), np.array([0.5, 0.9, 0.5, np.nan])),
            TUESDAY: (("a", "x", "b"), np.array([0.1, 0.3, 0.2])),
        }
    }
    columns = {"a": 0, "b": 1, "c": 2, "d": 3}
    ranks = ranks_on(scored, columns, [MONDAY, None, TUESDAY])["TREND"]
    assert ranks.tolist() == [[2, 1, 0, 3], [0, 0, 0, 0], [3, 2, 0, 0]]


@pytest.mark.proves("portfolio_strategy_lab.a_company_ranks_as_the_engine_ranked_it")
def test_a_book_a_policy_of_ones_own_weighed_has_no_recipe_of_ours(monkeypatch):
    """The engine ranked none of its companies for it."""
    # the owner's comparison lists the moves this checkout keeps, which no unit test may read
    monkeypatch.setattr(f"{book_recipe.__module__}.recipe_hashes_match", operator.eq)
    authority, ours = SimpleNamespace(components=()), FROZEN_RESEARCH_BOOK_RECIPES[0]
    assert book_recipe(authority, ours.recipe_hash) == ours
    assert book_recipe(authority, "blake3:" + "0" * 64) is None
