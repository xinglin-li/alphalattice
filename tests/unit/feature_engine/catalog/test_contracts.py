"""Which price methods a Feature catalog may state."""

from __future__ import annotations

import pytest

from alphalattice.foundation.feature_engine.catalog.contracts import (
    ADJUSTED_CLOSE_METHOD,
    catalog_payload_shaped,
)

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/catalog/contracts.py"
KEYS = ("stable_id", "observation_clock", "factors", "maintenance_policy")


@pytest.mark.proves("feature_engine.a_catalog_states_a_known_price_method")
@pytest.mark.parametrize(
    ("stated", "shaped"),
    [
        pytest.param({"adjusted_close_method": ADJUSTED_CLOSE_METHOD}, True, id="installed"),
        pytest.param({}, True, id="an-earlier-release"),
        pytest.param({"adjusted_close_method": "another"}, False, id="unknown"),
        pytest.param({"adjusted_close_method": None}, False, id="stated-empty"),
        pytest.param({"price_method": ADJUSTED_CLOSE_METHOD}, False, id="another-key"),
    ],
)
def test_a_catalog_states_the_installed_price_method_or_none(
    stated: dict[str, object], shaped: bool
) -> None:
    """A catalog states the installed adjusted-close method or, as an earlier release's, no such
    key; any other method, an empty one included, is not a catalog's shape."""
    assert catalog_payload_shaped(dict.fromkeys(KEYS) | stated) is shaped
