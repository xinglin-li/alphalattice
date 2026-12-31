"""How many listings' writes one commit of a factor build holds."""

from __future__ import annotations

from collections.abc import Sequence

from alphalattice.foundation.feature_engine.storage.contracts import FeatureMaterializationWrite

_ADMITTED_WRITES = 8
_ADMITTED_COLUMN_WRITES = 64


def _admitted_writes(factor_count: int) -> int:
    """How many listings' writes one commit holds for an axis this wide.

    Each commit writes a file a part and its choices beside them, so more listings a commit are
    fewer files, for one more listing block of rows held until it. A column catalog's row holds
    one value, so its commits take eight times as many listings.

    Args:
        factor_count: The width of the catalog's factor axis.

    Returns:
        The writes a commit holds.
    """
    return _ADMITTED_COLUMN_WRITES if factor_count == 1 else _ADMITTED_WRITES


_ADMITTED_CELLS = 939_456
"""The cells a held group may reach before its count bound applies: a year of sessions over eight
listings of the 466-name axis. A first build's listing block holds two years or more, so it
publishes at the count bound as before; a Daily's group holds each listing's new sessions only,
so the whole build publishes its closure, proofs and admission once."""


def _held_cells(writes: Sequence[FeatureMaterializationWrite], factor_count: int) -> list[int]:
    """Each write's held cells: its rows at the catalog's full width, which every write's frame
    carries whatever factor subset it rebuilt."""
    return [len(write.rows) * factor_count for write in writes]


def group_complete(writes: Sequence[FeatureMaterializationWrite], factor_count: int) -> bool:
    """Whether a build publishes its held group now: past its count bound and its cell budget.

    Args:
        writes: The group the build holds, the newest last.
        factor_count: The width of the catalog's factor axis.

    Returns:
        True once the group holds both bounds' worth of writes.
    """
    return (
        len(writes) >= _admitted_writes(factor_count)
        and sum(_held_cells(writes, factor_count)) >= _ADMITTED_CELLS
    )


__all__ = ["group_complete"]
