"""Tests for the names a list's sectors are bound to Panels by."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from alphalattice.foundation.feature_engine.storage import repositories
from alphalattice.foundation.market_data_ops.storage.company_sectors import Answer

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/storage/repositories.py"
REVISION = "blake3:15133fa9a9188306c1557595fd1dee691937eadcdbb072385ea36fc95f10c0b2"
RECEIPT = "blake3:0d5e721bd4c7c52eb36621002f99d3915fed76edb28e30a05a2d304b8a66b4d4"
"""What 0.3.2 named these two answers of this list."""


@pytest.mark.proves("feature_engine.a_lists_sectors_keep_their_revision")
@pytest.mark.parametrize("order", [1, -1], ids=["in-order", "backwards"])
def test_the_same_sectors_come_to_the_revision_an_earlier_release_gave_them(order: int) -> None:
    """In whatever order they are read, a sector whose key its source does not say among them."""
    answers = {
        "listing-a": ("fixture", Answer("listing-a", "Energy", "energy", "A", "a" * 64, "b" * 64)),
        "listing-b": ("fixture", Answer("listing-b", "Health Care", None, "B", "c" * 64, "d" * 64)),
    }
    a_list = SimpleNamespace(revision_sha256="0" * 64)
    taken = repositories._sector_evidence(a_list, dict([*answers.items()][::order]))
    assert (taken.sector_revision, taken.receipt_hash) == (REVISION, RECEIPT)
