"""A window of the kept observation history stands in the frozen block of its values."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.workspace_runtime import content_store
from alphalattice.foundation.data_layer import history
from alphalattice.investment.alpha_research.inputs.frozen_price_volume import (
    FrozenPriceVolumeInputs,
)
from alphalattice.investment.alpha_research.publication import workspace_history
from alphalattice.investment.alpha_research.publication.artifacts import (
    AlphaCurrentArtifactReadbackError,
    AlphaCurrentArtifactStore,
)

TEST_SOURCE = "src/alphalattice/investment/alpha_research/publication/workspace_history.py"


def _sessions(count):
    return tuple(date(2026, 1, 1) + timedelta(days=index) for index in range(count))


def _publish(store, columns, *, stable, scope="slot", first=0):
    return store.publish_workspace_observation_history(
        scope_hash=canonical_hash(scope),
        selection_hash=canonical_hash("selection"),
        dependency_prefix_hash=canonical_hash("prefix"),
        formation_sessions=_sessions(first + len(next(iter(columns.values()))))[first:],
        ordered_listing_ids=("A", "B"),
        stable_session_count=stable,
        columns=columns,
        capacity=lambda _bytes: None,
    )


PRICES = ("open", "high", "low", "close", "volume")


def _observed(count):
    """The columns a day keeps, and the same values as a result freezes them."""
    base = np.arange(count * 2, dtype=np.float64).reshape(count, 2) + 7.0
    prices = {name: base + step for step, name in enumerate(PRICES)}
    formulas = {"close_to_close": base / 3.0, "momentum": base / 7.0}
    kept = {f"ohlcv::{name}": values for name, values in prices.items()}
    kept |= {f"formula::{name}": values for name, values in formulas.items()}
    kept |= {"observations::close_to_close": base / 3.0, "raw_simple": base / 11.0}
    frozen = FrozenPriceVolumeInputs(
        formation_sessions=_sessions(count), ordered_listing_ids=("A", "B"),
        sector_by_listing_id={"A": "Technology", "B": "Technology"},
        **prices, formula_values=formulas,
        market_context_values=np.ones((count, 3)), sector_trend_values=np.ones((count, 1)),
        source_binding_hash=canonical_hash("frozen"),
    )  # fmt: skip
    return kept, frozen


def _frozen_blocks(store, inputs):
    snapshot = store.publish_frozen_observations(inputs, disposition="SYNTHETIC_INPUT_QA")
    return snapshot.array_blocks


@pytest.mark.proves("alpha_research.a_window_names_the_frozen_block_of_its_values")
def test_a_window_names_the_frozen_block_that_holds_its_values(tmp_path, recording_history):
    """A whole window writes only the column its block lacks and reads back to the bit; one bit
    apart, or not whole, it keeps a body of its own; and each head's own bodies are proved."""
    store = AlphaCurrentArtifactStore(tmp_path)
    slot = canonical_hash("slot")
    columns, frozen = _observed(60)
    before = _publish(store, columns, stable=50)  # a head written while no block stood
    assert all(part.block_hash is None and part.own_hash is None for part in before.parts)
    blocks = _frozen_blocks(store, frozen)
    assert _publish(store, columns, stable=50) == before
    apart, _ = _observed(60)
    apart["formula::momentum"] = apart["formula::momentum"].copy()
    apart["formula::momentum"][30, 1] = np.nextafter(apart["formula::momentum"][30, 1], 9e9)
    head = _publish(store, apart, stable=50, scope="new")
    assert [part.block_hash for part in head.parts] == [blocks[0], None, None, None]
    named, own = head.parts[0], before.parts[0]
    assert named.own_columns == ("raw_simple",)
    assert named.content_hash == own.content_hash  # the same values, wherever they stand
    with content_store.verified_array_read_scope():
        loaded = store.load_workspace_observation_history(canonical_hash("new"))
        held = content_store._VERIFIED_ARRAY_SCOPE.get().values()
        assert not any(size for _, size in held)  # no block stays beside the columns
    assert loaded[0] == head
    assert {name: values.tobytes() for name, values in loaded[1].items()} == {
        name: values.tobytes() for name, values in apart.items()
    }
    assert store.load_workspace_observation_history(slot)[0] == before

    # The same sessions, whole for the head before and in a block for this one: each is proved.
    later = {name: values[21:] for name, values in _observed(62)[0].items()}
    moved = _publish(store, later, stable=29, first=21)
    assert store.load_workspace_observation_history(slot)[0] == moved
    assert moved.parts[0].content_hash == before.parts[1].content_hash
    assert moved.parts[0].block_hash == blocks[1]
    layout = workspace_history._part_category(before.column_names, (21, 2))
    history.alpha_part_body_path(before.parts[1].content_hash, layout).unlink()
    with pytest.raises(AlphaCurrentArtifactReadbackError, match="history_missing"):
        store.load_workspace_observation_history(slot)
