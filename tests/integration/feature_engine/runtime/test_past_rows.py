"""When a workspace's factor builds count, and what they say of days no row is held for."""

from __future__ import annotations

from datetime import date

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer
from alphalattice.foundation.feature_engine.runtime.past_rows import (
    builds,
    built_by,
)
from alphalattice.foundation.feature_engine.storage.value_store import FeatureValueStore
from tests._support.factor_writes import factor_write
from tests._support.history_fixtures import workspace_recorded
from tests.feature_engine.panel_workspace import extended_formula_layer

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/runtime/past_rows.py"
MONDAY, TUESDAY = date(2026, 8, 3), date(2026, 8, 4)
FIRST, SECOND = 10, 30  # the moments, in microseconds
SHIPPED = FeatureCatalog.load()


def built(folder, *writes: tuple[int, str, FeatureCatalog, date]):
    """The database of the workspace in `folder` once each of these builds, by when it began,
    wrote a listing's row of a catalog on a day."""
    database = folder / "market-data.duckdb"
    for began, listing, catalog, day in writes:
        sent = factor_write(
            listing, [day], catalog.binding.catalog_hash, catalog.factor_ids, source=str(began)
        )
        FeatureValueStore(database, FeatureCatalogLayer.over(catalog)).persist(
            [sent], began_us=began
        )
    return database


@pytest.fixture
def folder(tmp_path):
    """A workspace this process's Host holds open."""
    workspace = tmp_path / "ws"
    workspace.mkdir()
    with workspace_recorded("past", workspace):
        yield workspace


@pytest.mark.proves("feature_engine.a_build_counts_once_a_record_shows_it_done")
def test_a_build_is_published_by_the_first_record_that_shows_it_done(folder) -> None:
    """An update that ends at or after a build's start shows it done, and so does a panel begun
    later, never one begun with it; a build that nothing shows done is published now. Asked of one
    company and one catalog's factors, neither another company's builds nor other factors' count."""
    other = FeatureCatalogLayer.over(extended_formula_layer(SHIPPED)[0]).columns[0]
    database = built(
        folder,
        (10, "its own", SHIPPED, MONDAY),
        (30, "another", SHIPPED, MONDAY),
        (50, "its own", other, MONDAY),
    )
    read = {SHIPPED.binding.catalog_hash}
    begun = (10, 20, 30)
    alone = builds(database, 99, published=(), panels=begun)
    both = builds(database, 99, published=(30, 40), panels=begun)
    own = builds(database, 99, published=(30, 40), panels=begun, of=(read, {"its own"}))

    assert dict(zip(*alone[:2], strict=True)) == {10: 20, 30: 99, 50: 99}
    assert dict(zip(*both[:2], strict=True)) == {10: 20, 30: 30, 50: 99}
    assert dict(zip(*own[:2], strict=True)) == {10: 20}


@pytest.mark.proves("feature_engine.a_day_with_no_row_is_known_by_its_builds")
def test_a_day_has_the_rows_its_builds_wrote_by_its_own_moment(folder) -> None:
    """A build begun after a day's moment says nothing of it."""
    database = built(
        folder,
        (FIRST, "A", SHIPPED, MONDAY),
        (SECOND, "A", SHIPPED, TUESDAY),
        (SECOND, "B", SHIPPED, TUESDAY),
        (SECOND, "B", SHIPPED, MONDAY),
    )
    part = SHIPPED.binding.catalog_hash

    told = built_by(
        database, listing_ids="AB", parts=(part,), known={MONDAY: FIRST, TUESDAY: SECOND}
    )

    assert told == {
        FIRST: {("A", part): (MONDAY,)},
        SECOND: {("A", part): (TUESDAY,), ("B", part): (TUESDAY,)},
    }


@pytest.mark.proves("feature_engine.a_day_with_no_row_is_known_by_its_builds")
@pytest.mark.parametrize(
    "days",
    [
        pytest.param((), id="no-build"),
        pytest.param((MONDAY, None), id="a-part-has-none"),
        pytest.param((MONDAY, TUESDAY), id="another-days"),
    ],
)
def test_a_day_no_build_is_kept_for_is_refused_by_name(folder, days) -> None:
    """Each part of the catalog has its own build, so a day needs one of every part."""
    layer = FeatureCatalogLayer.over(extended_formula_layer(SHIPPED)[0])
    writes = [(FIRST, "A", part, day) for part, day in zip(layer.parts, days, strict=False) if day]
    database = built(folder, *writes)
    with pytest.raises(DataError, match="2026-08-03") as refused:
        built_by(database, listing_ids="A", parts=layer.part_hashes, known={MONDAY: FIRST})

    assert refused.value.failure.code == "feature.past_row_unavailable"
