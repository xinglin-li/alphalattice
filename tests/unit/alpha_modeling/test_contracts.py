"""A key's arrays are hashed once per distinct content."""

from __future__ import annotations

import numpy as np
import pytest

from alphalattice.capabilities.alpha_modeling import contracts

TEST_SOURCE = "src/alphalattice/capabilities/alpha_modeling/contracts.py"


@pytest.mark.proves("alpha_modeling.a_keys_arrays_are_hashed_once_per_distinct_content")
def test_equal_arrays_are_hashed_once_and_keep_their_own_hashes(monkeypatch) -> None:
    """requirement: arrays of one key that hold equal bytes, a strided view among them, are
    hashed once; equal bytes under another dtype or shape are hashed apart; every array keeps
    the hash it would have alone."""
    grid = np.arange(24, dtype=np.float64).reshape(4, 6)
    repeated = grid.copy()  # a distinct array holding equal bytes
    strided = np.asfortranarray(grid)  # equal content, another memory layout
    other_dtype = grid.view(np.int64)  # the same bytes read as another dtype
    reshaped = grid.reshape(6, 4)  # the same bytes in another shape
    distinct = grid + 1.0
    arrays = (grid, repeated, strided, other_dtype, reshaped, distinct)
    alone = tuple(contracts.alpha_model_array_content_hash(value) for value in arrays)
    hashed = []
    original = contracts.alpha_model_array_content_hash

    def counted(value):
        hashed.append(value.shape)
        return original(value)

    monkeypatch.setattr(contracts, "alpha_model_array_content_hash", counted)
    assert contracts.alpha_model_array_content_hashes(arrays) == alone
    assert len(hashed) == 4  # grid, other_dtype, reshaped, distinct


@pytest.mark.proves("alpha_modeling.a_keys_arrays_are_hashed_once_per_distinct_content")
def test_the_batch_keeps_no_copy_of_a_strided_panel_and_compares_bytes() -> None:
    """requirement: the batch keeps the caller's arrays as given: hashing a factor-last panel's
    strided slices holds at most one slice's scratch at a time, never a second panel; equality
    is the bytes', so NaN matches its own pattern and 0.0 differs from -0.0."""
    import tracemalloc

    panel = np.random.default_rng(7).normal(size=(64, 64, 24))  # factor-last, as stacked
    slices = tuple(np.moveaxis(panel, -1, 0))  # 24 distinct strided views
    one = slices[0].nbytes
    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        hashes = contracts.alpha_model_array_content_hashes(slices)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert hashes == tuple(contracts.alpha_model_array_content_hash(value) for value in slices)
    assert peak < 3 * one, (peak, one)  # a kept copy of each would be 24 slices
    nan = np.array([np.nan, 1.0])
    assert len(set(contracts.alpha_model_array_content_hashes((nan, nan.copy())))) == 1
    zero = np.array([0.0])
    signed = contracts.alpha_model_array_content_hashes((zero, -zero))
    assert signed[0] != signed[1]
