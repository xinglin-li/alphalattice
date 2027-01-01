"""Whether a company's prices may be used in a workspace, in the lake's table `listing_quality`.

A workspace's checks refuse a company and take it in again; each change is a version of its row. A
company that was never refused has none: one with prices is ready, one without has none yet. So a
daily update writes nothing here.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Final, NamedTuple

import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.log import define_in
from alphalattice.foundation.data_layer.store import StorePort, stage
from alphalattice.kernel import storage

from .listing_ids import world_listing

TABLE: Final = "listing_quality"
SOURCE: Final = "workspace-checks"
"""The source of its rows, as the log registers it: the workspace's own checks."""
_SOURCE_TEXT: Final = "What a workspace's own checks said of a company's prices."
READY: Final = "READY"
UNREADY: Final = "DATA_UNREADY"
INELIGIBLE: Final = "QUALITY_INELIGIBLE"
UNDER_REVIEW: Final = "LISTING_REQUIRES_REVIEW"
VALIDATED: Final = "validated raw payload"
"""Why a company that was refused is ready again."""
NO_PRICE: Final = "no validated bar yet"
"""Why one with no price and no row is not used."""
NOT_KEPT: Final = "market_data.listing_quality_not_kept"
_SCHEMA: Final = pa.schema(
    [
        ("workspace_id", pa.string()),
        ("listing_id", pa.string()),
        ("judgement", pa.string()),
        ("summary", pa.string()),
        ("observed_at", pa.timestamp("us", tz="UTC")),
    ]
)


class Judged(NamedTuple):
    """One judgement of a company, by the workspace's own id of its listing."""

    listing_id: str
    judgement: str
    summary: str
    observed_at: datetime
    """In UTC, whether it says so or not."""


def record(workspace_id: str, judged: Sequence[Judged]) -> None:
    """Write the judgements, one for each company, in one admission; one that says what stands adds
    nothing. What the checks say last stands, also where they say it at the moment of the judgement
    before, as a refusal and its lifting in one step do: the lake orders by the moment, so the later
    one is told a microsecond after. Nothing is written where this process holds no Host's store."""
    port = history.store()
    if port is not None and judged:
        listings, states, summaries, at = zip(*judged, strict=True)
        utc = pa.array([one.replace(tzinfo=None) for one in at], pa.timestamp("us"))
        said = pa.table([listings, states, summaries, utc], names=Judged._fields)
        rows = rows_of(workspace_id, said)
        with storage.cursor(port.lake) as cursor:
            standing = cursor.sql(
                "SELECT CAST(listing_id AS VARCHAR) AS listing_id, observed_at AS stands"
                f" FROM {TABLE}_latest WHERE workspace_id = ?"
                " AND listing_id IN (SELECT unnest(?::UUID[]))",
                params=[workspace_id, list(map(world_listing, listings))],
            ).to_arrow_table()
        if dropped := admit(port, workspace_id, later_than(rows, standing)):
            raise ValueError(f"{NOT_KEPT}: {dropped}")


def later_than(rows: pa.Table, standing: pa.Table) -> pa.Table:
    """The rows, each later than the judgement of its company that stands: `standing` names a
    `listing_id` and when it was judged, `stands`."""
    told = rows.join(standing, "listing_id")
    said, stands = told["observed_at"], told["stands"].cast(_SCHEMA.field("observed_at").type)
    after = pc.add(stands, pa.scalar(timedelta(microseconds=1), pa.duration("us")))
    at = pc.if_else(pc.fill_null(pc.greater(after, said), False), after, said)
    place = told.schema.get_field_index("observed_at")
    return told.set_column(place, "observed_at", at).select(_SCHEMA.names).cast(_SCHEMA)


def rows_of(
    workspace_id: str, judged: pa.Table, named: Callable[[str], str] = world_listing
) -> pa.Table:
    """Judgements, in the columns of `Judged`, as rows of the table: by the lake's ids of the
    listings, which `named` gives, and in UTC, which their times are."""
    ids = map(named, judged["listing_id"].to_numpy(zero_copy_only=False))
    listings = pa.array(ids, pa.string())
    said = judged.set_column(judged.schema.get_field_index("listing_id"), "listing_id", listings)
    whose = pa.repeat(pa.scalar(workspace_id), len(judged))
    return said.add_column(0, "workspace_id", whose).select(_SCHEMA.names).cast(_SCHEMA)


def admit(port: StorePort, workspace_id: str, rows: pa.Table) -> dict[str, int]:
    """Write rows of the table to `port`'s lake; how many it did not keep, by why: `older` than
    the judgement that stands, `equal_time` with another, or none the checks say."""
    with port.log.unit() as con:
        provider = define_in(
            port.log, con, "provider", SOURCE, _SOURCE_TEXT, workspace=workspace_id
        )
    with stage(port.root, TABLE, provider, rows) as staged:
        return port.commit(staged).dropped


def refused(workspace_id: str, listings: Sequence[str]) -> dict[str, tuple[str, str]]:
    """The judgement and the reason of each of `listings` that stands refused; none where this
    process holds no Host's store."""
    port = history.store()
    if port is None or not listings:
        return {}
    ids = {world_listing(one): one for one in listings}
    with storage.cursor(port.lake) as cursor:
        found = cursor.execute(
            f"SELECT CAST(listing_id AS VARCHAR) AS id, judgement, summary FROM {TABLE}_latest"
            f" WHERE workspace_id = ? AND judgement <> '{READY}'"
            " AND listing_id IN (SELECT unnest(?::UUID[]))",
            [workspace_id, list(ids)],
        ).fetchnumpy()
    rows = zip(*(found[name].tolist() for name in ("id", "judgement", "summary")), strict=True)
    return {ids[listing]: (judged, summary) for listing, judged, summary in rows}


def lift(workspace_id: str, validated: Mapping[str, datetime]) -> None:
    """Take in again each refused company whose prices were validated, by when they were."""
    standing = refused(workspace_id, list(validated))
    record(workspace_id, [Judged(one, READY, VALIDATED, validated[one]) for one in standing])


__all__ = [
    "INELIGIBLE",
    "NOT_KEPT",
    "NO_PRICE",
    "READY",
    "SOURCE",
    "TABLE",
    "UNDER_REVIEW",
    "UNREADY",
    "Judged",
    "admit",
    "later_than",
    "lift",
    "record",
    "refused",
    "rows_of",
]
