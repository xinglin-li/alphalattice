"""The proof of which factor rows a scope reads over each prefix of its history."""

from __future__ import annotations

from datetime import date

import pytest

from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from tests._support.factor_writes import factor_write
from tests._support.history_fixtures import workspace_recorded

DAYS = (date(2024, 12, 30), date(2024, 12, 31), date(2025, 1, 2), date(2025, 1, 3))
SCOPE = ("listing-a", "listing-b")
CATALOG = FeatureCatalog.load()
FACTORS = CATALOG.factor_ids[:3]


def write(feature, listing, days, source, began_us):
    """Build a listing's rows of these days from sources named `source`."""
    part = CATALOG.binding.catalog_hash
    sent = factor_write(listing, days, part, CATALOG.factor_ids, source=source)
    feature.values.persist([sent], began_us=began_us)


@pytest.fixture
def feature(tmp_path):
    """Two listings' rows over the turn of a year."""
    workspace = tmp_path / "ws"
    workspace.mkdir()
    with workspace_recorded("prefix", workspace):
        repository = FeatureStateRepository(workspace)
        for listing in SCOPE:
            write(repository, listing, DAYS, "first", 1)
        yield repository


def proofs(feature, ends=DAYS, *, scope=SCOPE, factors=FACTORS, start=DAYS[0]):
    """The proofs of these prefixes of the shipped catalog's rows."""
    return feature.feature_source_prefix_proofs(
        listing_ids=scope,
        catalog_hash=CATALOG.binding.catalog_hash,
        start=start,
        ends=ends,
        factor_ids=factors,
    )


@pytest.mark.proves("feature_engine.source_prefix_proof_tells_changed_rows_apart")
def test_a_row_worked_out_again_moves_the_proofs_that_reach_it(feature):
    """A day before it keeps its proof, within its year and in one closed since."""
    before = proofs(feature)
    write(feature, SCOPE[1], DAYS[3:], "corrected", 2)
    tail = proofs(feature)
    assert (tail[:3], tail[3] == before[3]) == (before[:3], False)
    write(feature, SCOPE[0], DAYS[1:2], "corrected", 3)
    closed = proofs(feature)
    assert closed[0] == before[0]
    assert not set(closed[1:]) & {*tail, *before}


@pytest.mark.proves("feature_engine.source_prefix_proof_tells_changed_rows_apart")
def test_a_row_that_was_not_there_moves_the_proof(feature):
    """A day no row stands for changes nothing."""
    ends = (DAYS[3], date(2025, 1, 6))
    before = proofs(feature, ends)
    write(feature, SCOPE[0], ends[1:], "first", 2)
    after = proofs(feature, ends)
    assert (after[0] == before[0], after[1] == before[1]) == (True, False)


@pytest.mark.proves("feature_engine.source_prefix_proof_tells_changed_rows_apart")
def test_a_proof_is_of_its_scope_factors_and_first_day_in_no_order(feature):
    """Prefixes asked together, one twice, are proved as each alone."""
    whole = proofs(feature)
    turned = proofs(feature, DAYS[::-1], scope=SCOPE[::-1], factors=FACTORS[::-1])
    assert turned == whole[::-1]
    assert proofs(feature, (DAYS[3], DAYS[0], DAYS[3])) == (whole[3], whole[0], whole[3])
    assert [proofs(feature, (day,))[0] for day in DAYS] == list(whole)
    others = [
        proofs(feature, scope=SCOPE[:1]),
        proofs(feature, factors=FACTORS[:1]),
        proofs(feature, DAYS[1:], start=DAYS[1]),
    ]
    assert not {one for found in others for one in found} & set(whole)


@pytest.mark.proves("feature_engine.source_prefix_proof_tells_changed_rows_apart")
@pytest.mark.parametrize(
    "asked",
    [
        pytest.param({"scope": ()}, id="no-listing"),
        pytest.param({"scope": SCOPE[:1] * 2}, id="a-listing-twice"),
        pytest.param({"factors": ()}, id="no-factor"),
        pytest.param({"factors": FACTORS[:1] * 2}, id="a-factor-twice"),
        pytest.param({"factors": ("unknown",)}, id="an-unknown-factor"),
        pytest.param({"ends": ()}, id="no-day"),
        pytest.param({"start": DAYS[2]}, id="a-day-before-the-first"),
    ],
)
def test_a_request_that_names_no_prefix_is_refused(feature, asked):
    """It is refused before a row is read."""
    with pytest.raises(ValueError, match=r"source_prefix_request_invalid|unknown factor"):
        proofs(feature, **asked)
