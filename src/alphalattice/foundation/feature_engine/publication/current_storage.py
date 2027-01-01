"""A layered catalog's row hash, and the refusal of a workspace too old to open."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from alphalattice.capabilities.data.errors import DataError
from alphalattice.kernel.identity import identity_blake3, tagged_blake3


def refuse_before_0_2_7(tables: Mapping[str, str]) -> None:
    """Refuse by name a workspace a release before 0.2.7 last opened, from its tables (each name
    and its type): it still holds a table 0.2.7 retired at its open (the ineligibility rows, now a
    view, or the year seals, now year facts), and 0.2.8 upgrades only from 0.2.7."""
    retired = [
        n for n in ("feature_ineligibility", "feature_year_seal") if tables.get(n) == "BASE TABLE"
    ]
    if retired:
        raise DataError(
            "This workspace was last opened by a release before 0.2.7, which retired its "
            f"{retired[0]} table; open it with 0.2.7 first, then with this release.",
            code="feature_storage.workspace_before_0_2_7",
        )


def layered_row_hash(catalog_hash: str, part_row_hashes: Sequence[str]) -> str:
    """A layered catalog's row identity: its parts' row identities, the base first.

    Each part's row hash binds that part's catalog, cutoffs and values, so the composed row
    changes exactly when one of its parts does.

    Args:
        catalog_hash: The layered catalog.
        part_row_hashes: Each part's row hash, in the layer's order.

    Returns:
        The composed row's hash.
    """
    return tagged_blake3(
        identity_blake3("|".join(("FeatureLayeredRow", catalog_hash, *part_row_hashes)).encode())
    )


__all__ = [
    "layered_row_hash",
    "refuse_before_0_2_7",
]
