"""Which training set of a recipe stays held however old it is."""

from datetime import date
from types import SimpleNamespace

import pytest

from alphalattice.investment.alpha_research.scores.training_set_ends import newest_of_each_recipe

TEST_SOURCE = "src/alphalattice/investment/alpha_research/scores/training_set_ends.py"


@pytest.mark.proves("alpha_research.the_newest_set_of_each_recipe_stays")
def test_the_newest_set_of_each_recipe_is_the_latest_vintages_and_of_one_the_latest_sessions():
    """Another recipe's newer set changes nothing, and the order they are read in neither."""

    def prepared(recipe, vintage, day, digest):
        plan = SimpleNamespace(
            component_recipe_hash=recipe,
            vintage=vintage,
            training_sessions=(date(2024, 1, 2), date(2025, 6, day)),
        )
        return SimpleNamespace(plan=plan, array_file_hash=digest)

    sets = [
        prepared("fast", "2025-10", 2, "newest"),
        prepared("fast", "2025-10", 1, "shorter"),
        prepared("fast", "2025-07", 9, "older"),
        prepared("slow", "2025-04", 1, "slow's own"),
    ]
    assert newest_of_each_recipe(sets) == newest_of_each_recipe(reversed(sets))
    assert newest_of_each_recipe(sets) == {"newest", "slow's own"}
