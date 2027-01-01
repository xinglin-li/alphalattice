"""Factor rows made, written again or set aside by hand, for a test that is not of their build."""

from __future__ import annotations

from collections.abc import Collection, Iterator, Sequence
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.store import CHOICES
from alphalattice.foundation.feature_engine.panels.materialization_identity import cutoff_set_hash
from alphalattice.foundation.feature_engine.storage.contracts import (
    FeatureMaterializationWrite,
    FeatureRowIdentity,
)
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.world import world_listing
from alphalattice.kernel.clock import wall_time_ns


def factor_write(
    listing: str,
    days: Sequence[date],
    part: str,
    factors: Sequence[str],
    *,
    source: str = "",
    **said: Any,
) -> FeatureMaterializationWrite:
    """A listing's rows of a catalog part on `days`, each factor 1.0, named by the sources
    `source` stands for; `said` replaces what the write says of itself."""
    values = {"listing_id": listing, "session_date": list(days)} | dict.fromkeys(factors, 1.0)
    return FeatureMaterializationWrite(
        **{
            "listing_id": listing,
            "catalog_hash": part,
            "rows": pd.DataFrame(values),
            "ineligibility": pd.DataFrame(columns=["session_date", "factor_id", "reason"]),
            "raw_input_hash": f"raw{source}",
            "action_set_hash_value": "actions",
            "market_reference_revision": "spy",
            "idempotency_key": f"{listing}{part}{source}",
            "row_identities": tuple(
                FeatureRowIdentity(day, "{}", "c", f"row{day}{source}", f"{listing}{day}{source}")
                for day in days
            ),
        }
        | said
    )


def write_again(
    feature: FeatureStateRepository, part: str, listing: str, days: Sequence[date], source: str
) -> None:
    """Build a listing's rows of these days again, from other sources: the same values, and so
    the same row hashes."""
    asked = {"listing_ids": (listing,), "catalog_hash": part}
    held = feature.feature_rows(
        **asked, start=min(days), end=max(days), cutoffs=True, row_hashes=True
    )
    rows = held.filter(pc.is_in(held["session_date"], pa.array(days, pa.date32()))).to_pandas()
    texts, hashes = rows.pop("input_cutoffs_json"), rows.pop("row_hash")
    names = tuple(
        FeatureRowIdentity(day, text, cutoff_set_hash(text), row_hash, f"{day}{source}")
        for day, text, row_hash in zip(rows["session_date"], texts, hashes, strict=True)
    )
    factors = [name for name in rows.columns if name not in ("listing_id", "session_date")]
    sent = factor_write(
        listing, days, part, factors, source=source, rows=rows, row_identities=names
    )
    feature.values.persist([sent], began_us=wall_time_ns() // 1000)


@contextmanager
def rows_set_aside(
    workspace: Path, listings: Collection[str] | None = None, after: date = date.min
) -> Iterator[None]:
    """The workspace without the factor rows it reads of `listings`, of every one by default,
    on the days after `after`: the open Host's lake names another workspace for them."""
    port = history.store()
    assert port is not None, "a Host holds the store the rows stand in"
    own = world_reads.workspace(MarketDataRepository(workspace).database.path)
    of = "session_date > ?"
    if listings is not None:
        of += f" AND listing_id IN ({', '.join(repr(world_listing(one)) for one in listings)})"

    def move(whose: str | None, to: str | None) -> None:
        port.lake.execute(
            f"UPDATE lake.derived.{CHOICES} SET workspace_id = ? WHERE workspace_id = ? AND {of}",
            (to, whose, after),
        ).complete()

    move(own, "set aside")
    try:
        yield
    finally:
        move("set aside", own)


__all__ = ["factor_write", "rows_set_aside", "write_again"]
