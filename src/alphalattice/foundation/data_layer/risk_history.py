"""Admission and projected reads for sealed historical Risk covariance."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo
from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.control.workspace_runtime.verified_facts import file_proof_version
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.backup import catalog_archive_sources
from alphalattice.foundation.data_layer.log import read_committed_log, uuid7
from alphalattice.foundation.data_layer.result_receipts import (
    ResultReceiptFrontier,
    read_result_receipts,
)
from alphalattice.foundation.data_layer.root import data_root
from alphalattice.kernel.identity import Stamp

if TYPE_CHECKING:
    import numpy as np
    import pyarrow as pa
    from numpy.typing import NDArray

_RISK_FORMATION = "risk_covariance_formation"
_COVARIANCE_TABLES = ("results.risk_covariance_cell", "results.risk_covariance_order")
_COVARIANCE_ORDER_CACHE_ENTRIES = 8
_COVARIANCE_ORDER_CACHE_BYTES = 8_388_608
_writing = Lock()


@dataclass(frozen=True, slots=True)
class _CovarianceOrder:
    names: pa.Array
    original_listing_ranks: NDArray[np.int32]
    packed_positions: NDArray[np.intp]
    row_ranks: NDArray[np.int32]
    column_ranks: NDArray[np.int32]

    @property
    def retained_bytes(self) -> int:
        return int(self.names.nbytes) + sum(
            column.nbytes
            for column in (
                self.original_listing_ranks,
                self.packed_positions,
                self.row_ranks,
                self.column_ranks,
            )
        )


_covariance_orders = BoundedMemo[tuple[str, ...], _CovarianceOrder](
    capacity=_COVARIANCE_ORDER_CACHE_ENTRIES,
    byte_capacity=_COVARIANCE_ORDER_CACHE_BYTES,
    retained_size_estimate=lambda axis, order: (
        order.retained_bytes + axis.__sizeof__() + sum(name.__sizeof__() for name in axis)
    ),
)


def _covariance_order(listings: tuple[str, ...]) -> _CovarianceOrder:
    """Order original packed coordinates against the exact UUID strings once per axis."""
    import numpy as np  # lazy: Risk admission needs the optional data extra
    import pyarrow as pa  # lazy: only catalog admission builds the Arrow rows

    if (held := _covariance_orders.get(listings)) is not None:
        return held
    names = sorted(range(len(listings)), key=listings.__getitem__)
    ranks = np.empty(len(listings), dtype=np.int32)
    ranks[names] = np.arange(len(listings), dtype=np.int32)
    row, column = np.tril_indices(len(listings))
    row_ranks, column_ranks = ranks[row], ranks[column]
    positions = np.lexsort((column_ranks, row_ranks))
    order = _CovarianceOrder(
        names=pa.array([listings[index] for index in names], pa.string()),
        original_listing_ranks=ranks,
        packed_positions=positions,
        row_ranks=row_ranks[positions],
        column_ranks=column_ranks[positions],
    )
    _covariance_orders[listings] = order
    return order


def covariance_chunk_versions(
    chunks: Sequence[tuple[str, str]],
) -> tuple[tuple[object, ...] | None, ...]:
    """Observe each chunk's own profiles and physical files for a proof."""
    root = data_root()
    catalog = root / "machine" / "catalog.sqlite"
    try:
        profiles = tuple(
            tuple(sorted(_held_covariance_profiles(root, chunk_hash, axis_hash).items()))
            for chunk_hash, axis_hash in chunks
        )
        packed_only = tuple((str(root),) if not profile else None for profile in profiles)
        if not any(profiles):
            return packed_only
        # The identity and the archive's metadata come from the one catalog this process holds.
        with history.held_catalog(root) as held:
            if held is None:
                return packed_only
            native, catalog_identity = held
            archive = catalog_archive_sources(catalog, _COVARIANCE_TABLES, native=native)
        if catalog_identity is None or archive is None:
            return packed_only
        tables, by_artifact = archive
        physical = tuple(
            value.hex() if isinstance(value, bytes) else value for value in catalog_identity
        )
        stamps: dict[str, Stamp | None] = {}
        versions: list[tuple[object, ...] | None] = []
        for profile, packed in zip(profiles, packed_only, strict=True):
            if not profile:
                versions.append(packed)
                continue
            files = [by_artifact.get(formation[0]) for _, formation in profile]
            if any(not paths for paths in files):
                versions.append(None)
                continue
            names = sorted({name for paths in files if paths for name in paths})
            for name in names:
                if name not in stamps:
                    try:
                        _, stamps[name] = file_proof_version(root / name)
                    except OSError:
                        stamps[name] = None
            sources = tuple((name, stamps[name]) for name in names)
            versions.append(
                (str(root), profile, tables, physical, sources)
                if all(stamp is not None for _, stamp in sources)
                else None
            )
        return tuple(versions)
    except (DataError, OSError, sqlite3.Error, KeyError, TypeError, ValueError):
        return (None,) * len(chunks)  # the ordinary chunk check owns its refusal


def _risk_covariance_profiles(
    read: Callable[..., Any], chunk_hash: str, axis_hash: str
) -> dict[str, tuple[str, str, int, str]]:
    rows = read(
        "SELECT valid_from, artifact_id, body_state, row_count,"
        " json_extract(shape, '$.matrix_hash') FROM artifact"
        " WHERE content_digest = ? AND json_extract(shape, '$.axis_hash') = ?"
        " AND type_id = (SELECT definition_id FROM definition_name"
        " WHERE family = 'artifact_type' AND name = ?)",
        (chunk_hash, axis_hash, _RISK_FORMATION),
    )
    profiles = {
        str(day): (str(identity), str(state), int(count), str(seal))
        for day, identity, state, count, seal in rows
    }
    if len(profiles) != len(rows):
        raise DataError(
            "the Risk chunk repeats a formation profile",
            code="risk_research.covariance_chunk_identity_invalid",
        )
    return profiles


def _held_covariance_profiles(
    root: Path, chunk_hash: str, axis_hash: str
) -> dict[str, tuple[str, str, int, str]]:
    log = history.holding() if root == data_root() else None
    if log is not None:
        return _risk_covariance_profiles(log.read, chunk_hash, axis_hash)
    if not (root / "machine" / "catalog.sqlite").is_file():
        return {}
    with read_committed_log(root) as connection:
        return _risk_covariance_profiles(
            lambda sql, args: connection.execute(sql, args).fetchall(), chunk_hash, axis_hash
        )


def _coordinate_counts(
    cursor: Any, root: Path, identities: Sequence[str], frontier: ResultReceiptFrontier
) -> list[tuple[str, int, int]]:
    order, cell = "risk_covariance_order", "risk_covariance_cell"
    proved = read_result_receipts(cursor, root, {order: identities, cell: identities}, frontier)
    counts = {
        artifact: (proved[order, artifact].rows, proved[cell, artifact].rows)
        for artifact in identities
        if (order, artifact) in proved and (cell, artifact) in proved
    }
    missing = [artifact for artifact in identities if artifact not in counts]
    if missing:
        with span("read", "result_body_rows"):
            present = cursor.execute(
                """
                SELECT a.artifact_id,
                    (SELECT count(*) FROM lake.results.risk_covariance_order o
                     WHERE o.artifact_id = a.artifact_id),
                    (SELECT count(*) FROM lake.results.risk_covariance_cell c
                     WHERE c.artifact_id = a.artifact_id)
                FROM unnest(?::VARCHAR[]) AS a(artifact_id)
                """,
                (missing,),
            ).fetchall()
        counts.update({artifact: (orders, cells) for artifact, orders, cells in present})
    return [(artifact, *counts[artifact]) for artifact in identities]


def read_risk_covariance(
    chunk_hash: str,
    axis_hash: str,
    sessions: Sequence[str],
    matrix_hashes: Sequence[str],
    listings: Sequence[str],
    *,
    root: Path | None = None,
    retry_unadmitted: bool = False,
) -> Any | None:
    """Project sealed Risk coordinates, leaving an unadmitted resume for its packed reader."""
    import numpy as np  # lazy: Risk projection needs the optional data extra

    where = data_root() if root is None else root.resolve()
    profiles = _held_covariance_profiles(where, chunk_hash, axis_hash)
    if not profiles:
        return None

    row, col = np.tril_indices(len(listings))
    width = len(row)
    ids = []
    for day, seal in zip(sessions, matrix_hashes, strict=True):
        profile = profiles.get(day)
        if profile is None or profile[1:] != ("present", width, seal):
            raise DataError(
                f"the held Risk formation at {day} differs from its declaration",
                code="risk_research.covariance_chunk_tampered",
            )
        ids.append(profile[0])

    with history.catalog_session(where, with_receipt_frontier=True) as (cursor, frontier):
        if cursor is None:
            raise DataError(
                "the catalog holding this Risk chunk is unavailable",
                code="risk_research.covariance_chunk_incomplete",
            )
        result = cursor.sql(
            """
            SELECT slot.ordinality AS formation, i.position AS row, j.position AS col, c.value
            FROM unnest(?::VARCHAR[]) WITH ORDINALITY AS slot(artifact_id, ordinality)
            JOIN lake.results.risk_covariance_cell c USING (artifact_id)
            JOIN lake.results.risk_covariance_order i
              ON i.artifact_id = c.artifact_id AND i.listing_id = c.listing_i
            JOIN lake.results.risk_covariance_order j
              ON j.artifact_id = c.artifact_id AND j.listing_id = c.listing_j
            WHERE i.listing_id = list_extract(?::UUID[], i.position + 1)
              AND j.listing_id = list_extract(?::UUID[], j.position + 1)
            ORDER BY formation, row, col
            """,
            params=(ids, list(listings), list(listings)),
        ).to_arrow_table()
        if (
            retry_unadmitted
            and not len(result)
            and len(profiles) == len(ids)
            and all(
                order == cells == 0
                for _, order, cells in _coordinate_counts(cursor, where, ids, frontier)
            )
        ):
            return None

    if (
        len(result) != len(ids) * width
        or not np.array_equal(
            result["formation"].to_numpy(), np.repeat(np.arange(1, len(ids) + 1), width)
        )
        or not np.array_equal(result["row"].to_numpy(), np.tile(row, len(ids)))
        or not np.array_equal(result["col"].to_numpy(), np.tile(col, len(ids)))
    ):
        raise DataError(
            "the stored Risk coordinates do not cover the declared lower triangles",
            code="risk_research.covariance_chunk_tampered",
        )
    return result["value"].to_numpy().reshape(len(ids), width)


def risk_covariance_held(chunk_hash: str, axis_hash: str, workspace_id: str) -> int:
    """How many formations of this chunk and axis the workspace already holds."""
    log = history.holding()
    if log is None:
        return 0
    rows = log.read(
        "SELECT count(*) FROM artifact a JOIN live_ref r USING (artifact_id)"
        " WHERE a.content_digest = ? AND json_extract(a.shape, '$.axis_hash') = ?"
        " AND a.body_state = 'present' AND r.root_kind = 'workspace' AND r.root_id = ?"
        " AND a.type_id = (SELECT definition_id FROM definition_name"
        " WHERE family = 'artifact_type' AND name = ?)",
        (chunk_hash, axis_hash, workspace_id, _RISK_FORMATION),
    )
    return int(rows[0][0])


def unregistered_risk_listings(listings: Sequence[str]) -> list[str] | None:
    """List missing world listings, or None when there is no catalog to inspect."""
    with history.catalog_session() as cursor:
        if cursor is None:
            return None
        missing = cursor.execute(
            "SELECT unnest(?::UUID[]) EXCEPT SELECT listing_id FROM lake.world.listing",
            (list(listings),),
        ).fetchall()
    return sorted(str(row[0]) for row in missing)


def require_risk_listings(listings: Sequence[str]) -> None:
    """Refuse Risk coordinates whose world listing the catalog has never held."""
    unknown = unregistered_risk_listings(listings)
    if unknown is None:
        raise DataError("the Risk catalog is unavailable", code="data_layer.history_unavailable")
    if unknown:
        raise DataError(
            f"The Risk formation names {len(unknown)} unregistered world listings "
            f"(first listing ID {unknown[0]}). Admit their market data through the workspace "
            "before running the Risk study again.",
            code="data_layer.lineage_unregistered",
        )


def write_risk_covariance(
    chunk_hash: str,
    axis_hash: str,
    sessions: Sequence[str],
    matrix_hashes: Sequence[str],
    listings: Sequence[str],
    packed: Any,
    *,
    workspace_id: str | None = None,
) -> None:
    """Admit exact lower-triangle cells and their ordered listing axis in one snapshot."""
    import numpy as np  # lazy: Risk admission needs the optional data extra
    import pyarrow as pa  # lazy: only catalog admission builds the Arrow rows

    names = {
        "storage": "table",
        "table": "results.risk_covariance_cell",
        "measures": [],
        "keep": "while_active",
    }
    history.define(
        "artifact_type", _RISK_FORMATION, "One sealed historical Risk covariance.", names
    )
    with _writing:
        port = history.store()
        opened = history.opened_log()
        if port is None or opened is None:
            raise DataError(
                "open the Host's history before admitting Risk history",
                code="data_layer.history_unavailable",
            )
        log, workspace = opened
        workspace = workspace_id or workspace
        require_risk_listings(listings)
        existing = _risk_covariance_profiles(log.read, chunk_hash, axis_hash)
        width = packed.shape[1]
        version = log.read(
            "SELECT version FROM definition_current WHERE family = 'artifact_type' AND name = ?",
            (_RISK_FORMATION,),
        )[0][0]
        identities = []
        with log.unit():
            for day, seal in zip(sessions, matrix_hashes, strict=True):
                profile = existing.get(day)
                if profile is None:
                    identity = uuid7()
                    log.record(
                        "artifact.produced",
                        ("artifact", identity),
                        {
                            "type": _RISK_FORMATION,
                            "type_version": int(version),
                            "identity_kind": "content",
                            "storage": "table",
                            "meaning": "Sealed covariance for one Risk formation.",
                            "content_digest": chunk_hash,
                            "shape": {"axis_hash": axis_hash, "matrix_hash": seal},
                            "valid_from": day,
                            "valid_to": day,
                            "row_count": width,
                            "held": True,
                        },
                        workspace=workspace,
                        node="host",
                    )
                else:
                    identity, state, count, recorded = profile
                    if (state, count, recorded) != ("present", width, seal):
                        raise DataError(
                            f"the stored Risk formation at {day} differs from its declaration",
                            code="risk_research.covariance_chunk_identity_invalid",
                        )
                    if not log.read(
                        "SELECT 1 FROM live_ref WHERE artifact_id = ?"
                        " AND root_kind = 'workspace' AND root_id = ?",
                        (identity, workspace),
                    ):
                        log.record(
                            "artifact.held",
                            ("artifact", identity),
                            {},
                            workspace=workspace,
                            node="host",
                        )
                identities.append(identity)
        log.flush()

        held = set()
        if existing:
            ids = [profile[0] for profile in existing.values()]
            with history.catalog_session(with_receipt_frontier=True) as (cursor, frontier):
                if cursor is None:
                    raise DataError(
                        "the Risk catalog is unavailable", code="data_layer.history_unavailable"
                    )
                counts = _coordinate_counts(cursor, port.root, ids, frontier)
            for identity, order_count, cell_count in counts:
                if order_count == cell_count == 0:
                    continue  # the profile survived an interrupted first admission
                if (order_count, cell_count) != (len(listings), width):
                    raise DataError(
                        "the stored Risk formation has incomplete coordinates",
                        code="risk_research.covariance_chunk_identity_invalid",
                    )
                held.add(identity)
        pending = sorted(
            (index for index, identity in enumerate(identities) if identity not in held),
            key=identities.__getitem__,
        )
        if not pending:
            return
        coordinates = _covariance_order(tuple(listings))
        if coordinates.packed_positions.size != width:
            raise pa.ArrowInvalid("Risk covariance width does not match its listing axis")
        ids = pa.array([identities[index] for index in pending], type=pa.string())
        groups = np.arange(len(pending), dtype=np.int32)
        values = packed[np.asarray(pending, dtype=np.intp)[:, None], coordinates.packed_positions]
        cells = pa.table(
            {
                "artifact_id": pa.DictionaryArray.from_arrays(np.repeat(groups, width), ids),
                "listing_i": pa.DictionaryArray.from_arrays(
                    np.tile(coordinates.row_ranks, len(pending)), coordinates.names
                ),
                "listing_j": pa.DictionaryArray.from_arrays(
                    np.tile(coordinates.column_ranks, len(pending)), coordinates.names
                ),
                "value": values.ravel(),
            }
        )
        order = pa.table(
            {
                "artifact_id": pa.DictionaryArray.from_arrays(
                    np.repeat(groups, len(listings)), ids
                ),
                "position": np.tile(np.arange(len(listings), dtype=np.int32), len(pending)),
                "listing_id": coordinates.names.take(
                    np.tile(coordinates.original_listing_ranks, len(pending))
                ),
            }
        )
        port.publish_results({"risk_covariance_cell": cells, "risk_covariance_order": order})
