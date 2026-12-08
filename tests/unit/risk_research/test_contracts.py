"""The default covariance recipe has a stable field-based identity."""

import pytest

from alphalattice.investment.risk_research.contracts import default_covariance_recipe

TEST_SOURCE = "src/alphalattice/investment/risk_research/contracts.py"


@pytest.mark.proves("risk_research.default_covariance_recipe_keeps_its_seal")
def test_the_default_covariance_recipe_seal_does_not_move() -> None:
    """The default covariance recipe keeps its recorded field-based seal."""

    assert default_covariance_recipe().recipe_hash == (
        "blake3:e906218c4b571387c8cb014200987b62d23295a2a19cb3791f08a81eabe35c00"
    )
