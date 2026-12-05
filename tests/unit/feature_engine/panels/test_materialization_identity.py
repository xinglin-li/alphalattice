import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from alphalattice.foundation.feature_engine.panels.feature_closure_coordinator import (
    feature_row_identities,
)
from alphalattice.foundation.feature_engine.panels.materialization_identity import (
    feature_row_content_hash,
    feature_source_values_hash,
)

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/panels/materialization_identity.py"


@pytest.mark.proves("feature_engine.materialized_source_identity_binds_missing_positions")
def test_the_source_identity_distinguishes_missing_and_zero_at_each_session():
    sessions = (date(2026, 1, 2), date(2026, 1, 5))
    zero_then_missing = pd.DataFrame({"session_date": sessions, "close": [0.0, np.nan]})
    missing_then_zero = pd.DataFrame({"session_date": sessions, "close": [np.nan, 0.0]})
    zeroes = pd.DataFrame({"session_date": sessions, "close": [0.0, 0.0]})
    first = feature_source_values_hash(zero_then_missing, ("session_date", "close"))
    assert first == feature_source_values_hash(zero_then_missing.copy(), ("close",))
    assert first != feature_source_values_hash(missing_then_zero, ("close",))
    assert first != feature_source_values_hash(zeroes, ("close",))


@pytest.mark.proves("feature_engine.buffer_row_identities_preserve_the_canonical_wire")
def test_binary64_feature_rows_keep_their_recorded_hashes():
    factor_ids = ("é-last", "a-first")
    cutoffs = {"é-last": "記録", "a-first": None}
    edges = [0.0, -0.0, np.nan, np.inf, -np.inf, 1e-9, 1e-6, 1e-5, 1e-4, 1e10, 1e15, 1e16]
    samples = np.random.default_rng(82).integers(0, 2**64, 512, dtype=np.uint64).view(np.float64)
    scalars = np.concatenate(
        [edges, np.nextafter(edges, 0.0), np.nextafter(edges, np.inf), samples]
    )
    session = date(2026, 1, 2)
    rows = pd.DataFrame(
        {
            "listing_id": '株-"a"',
            "session_date": session,
            "input_cutoffs_json": json.dumps(cutoffs),
            factor_ids[0]: scalars,
            factor_ids[1]: scalars[::-1],
        }
    )
    actual = feature_row_identities(
        rows, catalog_hash="catalog", factor_ids=factor_ids, cutoff_sets={}
    )
    expected = [
        feature_row_content_hash(
            listing_id='株-"a"',
            session_date=session,
            catalog_hash="catalog",
            input_cutoffs=cutoffs,
            factor_ids=factor_ids,
            values=values,
        )
        for values in zip(scalars.tolist(), scalars[::-1].tolist(), strict=True)
    ]
    assert [identity.row_hash for identity in actual] == expected
