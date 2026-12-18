"""Keep and read the Data Operations surfaces' sealed chunks in the catalog.

A surface's chunk (a Risk return block, a tradability decision or execution block, a session mark
block) is one artifact of its kind's type, its content_digest the chunk's own content_hash, its rows
in the kind's results table (schema/surfaces.sql). The digest names one artifact on the machine,
so a chunk a second store or workspace names is the same rows, held by that workspace and never
written or proved again. Whether a chunk is admitted is the log's to say: a chunk no artifact names
is not in the catalog, and its store reads what it kept before.

A catalog gains the tables at its first admission of a surface chunk, as it gains a feature set's:
they are not catalog.sql's, so a catalog made before them, by 0.2.10 or earlier, opens unchanged.
"""

from __future__ import annotations

import base64
import json
import weakref
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack, closing
from datetime import date
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.foundation.data_layer.history_alpha_arrays import (
    hold_alpha_part,
    read_alpha_part_table,
)
from alphalattice.foundation.data_layer.history_runtime import (
    _array_reader,
    _hold_existing_result,
    _once,
    _open,
    _record_result_count,
    _result_writer,
    catalog_projection,
    recording,
)
from alphalattice.foundation.data_layer.log import uuid7
from alphalattice.foundation.data_layer.root import mapped_body, schema_text, statements
from alphalattice.kernel import storage
from alphalattice.kernel.identity import integrity_blake3, tagged_blake3

ALPHA_CANDIDATE_SCORE: Final = "alpha_current_candidate_score"
ALPHA_CANDIDATE_SNAPSHOT_KIND: Final = b"AlphaCurrentCandidateScoreChunk"
ALPHA_SELECTED_SCORE: Final = "alpha_current_selected_score"
ALPHA_SECTOR_EMA: Final = "alpha_sector_ema"
ALPHA_PUBLICATION_KINDS: Final = frozenset(
    {ALPHA_CANDIDATE_SCORE, ALPHA_SELECTED_SCORE, ALPHA_SECTOR_EMA}
)

SURFACE_KINDS: Final = {
    "risk_return": (("formation_session", "listing_id"), "A sealed Risk return chunk."),
    "tradability_decision": (
        ("formation_session", "listing_id"),
        "A sealed tradability decision chunk.",
    ),
    "tradability_execution": (
        ("formation_session", "listing_id"),
        "A sealed tradability execution chunk.",
    ),
    "session_mark": (("session_date", "listing_id"), "A sealed session mark chunk."),
    ALPHA_CANDIDATE_SCORE: (
        ("formation_session", "listing_id"),
        "Sealed scores from a current Alpha candidate.",
    ),
    ALPHA_SELECTED_SCORE: (
        ("formation_session", "listing_id"),
        "Sealed scores from a current Alpha decision.",
    ),
    ALPHA_SECTOR_EMA: (("formation_session", "sector_id"), "A sealed Sector EMA surface."),
}
"""Each surface kind's row key and meaning."""

_TABLE_BY_KIND: Final = {
    **{kind: kind for kind in SURFACE_KINDS},
    ALPHA_CANDIDATE_SCORE: "alpha_current_score",
    ALPHA_SELECTED_SCORE: "alpha_current_score",
}
SURFACE_TABLES: Final = tuple(sorted(set(_TABLE_BY_KIND.values())))


def _kind(kind: str) -> tuple[tuple[str, ...], str]:
    return SURFACE_KINDS[kind]  # a store names its own kind: any other is a defect


def _profile(read: Callable[..., Any], kind: str, content_hash: str) -> Any:
    rows = read(
        "SELECT a.artifact_id, a.body_state, a.shape FROM artifact a JOIN definition d"
        " ON d.definition_id = a.type_id AND d.version = a.type_version"
        " WHERE d.family = 'artifact_type' AND d.name = ? AND a.content_digest = ?",
        (kind, content_hash),
    )
    if len(rows) > 1:
        raise DataError(
            f"the {kind} digest names several artifacts", code="data_layer.surface_incomplete"
        )
    return rows[0] if rows else None


def _admitted(kind: str, content_hash: str) -> tuple[str, str] | None:
    """The artifact and profile a chunk digest names, or None for a legacy body."""
    with _array_reader() as (_root, read):
        profile = _profile(read, kind, content_hash)
    if profile is None:
        return None
    if profile[1] != "present":
        raise DataError(f"the {kind} body was collected", code="data_layer.surface_collected")
    return str(profile[0]), profile[2]


_TABLES_HELD: weakref.WeakSet[Any] = weakref.WeakSet()  # the StorePorts whose lake has them


def _tables(port: Any) -> None:
    """Make the surfaces' tables on a catalog that lacks them, in one commit; a port asks once."""
    if port in _TABLES_HELD:
        return
    held = storage.first(
        port.lake.execute(
            "SELECT count(*) FROM duckdb_tables() WHERE database_name = 'lake'"
            " AND schema_name = 'results' AND table_name IN ("
            + ", ".join("?" for _ in SURFACE_TABLES)
            + ")",
            SURFACE_TABLES,
        )
    )[0]
    if held != len(SURFACE_TABLES):
        with storage.transaction(port.lake):
            for sql in statements(schema_text("surfaces.sql")):
                port.lake.execute(sql).complete()
    _TABLES_HELD.add(port)


def _register(log: Any, kind: str) -> None:
    if log.read("SELECT 1 FROM definition WHERE family = 'artifact_type' AND name = ?", (kind,)):
        return
    key = {"family": "artifact_type", "name": kind, "version": 1}
    spec = {
        "storage": "table",
        "table": f"results.{_TABLE_BY_KIND[kind]}",
        "measures": ["n_obs"],
        "keep": "while_active",
    }
    body = key | {"spec": spec, "status": "standard", "owner": "host", "text": _kind(kind)[1]}
    log.record(
        "definition.registered",
        ("definition", "artifact_type/" + kind),
        key,
        text=json.dumps(body, sort_keys=True),
        node="host",
    )


def write_surface_chunk(
    kind: str, content_hash: str, table: Any, *, capacity: Callable[[int], None] | None = None
) -> str:
    """Admit one sealed chunk's rows, as `write_surface_chunks` admits a run of them."""
    return write_surface_chunks(kind, [(content_hash, table)], capacity=capacity)[0]


def write_surface_chunks(
    kind: str,
    chunks: Sequence[tuple[str, Any]],
    *,
    capacity: Callable[[int], None] | None = None,
    held_hashes: set[str] | None = None,
) -> list[str]:
    """Admit sealed chunks' rows, each `(content_hash, table)`, through the Host's StorePort in
    one commit, each held by its workspace; the artifact naming each, in order.

    A chunk already admitted is held and not written again. The log names a new chunk and records
    every hold only once its rows are committed (`StorePort.after_commit`): a refusal before
    that, by the disk floor, by `capacity` (which admits the staged bytes) or by the commit,
    leaves nothing named or held, so a later read or write admits the chunk again.
    When supplied, held_hashes receives the identities whose existing rows were held.
    """
    return _write_surface_chunks(
        kind,
        [(content_hash, table, {}) for content_hash, table in chunks],
        capacity=capacity,
        held_hashes=held_hashes,
    )


def write_alpha_publication_chunk(
    kind: str, content_hash: str, table: Any, *, identity: Mapping[str, Any] | None
) -> str:
    """Admit a sealed current Alpha body directly from Arrow."""
    profile = {
        "storage_version": 1,
        "schema": base64.b64encode(table.schema.serialize()).decode("ascii"),
        "row_count": table.num_rows,
        "identity": None if identity is None else dict(identity),
    }
    return _write_surface_chunks(kind, [(content_hash, table, profile)], capacity=None)[0]


def keep_alpha_publication_chunk(
    kind: str,
    content_hash: str,
    table: Any,
    *,
    identity: Mapping[str, Any] | None,
    legacy_path: Path,
    legacy_layout: str | None = None,
) -> None:
    """Keep a pre-existing representation or admit a single new Arrow body."""
    if hold_surface_chunk(kind, content_hash):
        return
    if legacy_layout is not None and hold_alpha_part(content_hash, legacy_layout):
        return
    if not legacy_path.is_file():
        write_alpha_publication_chunk(kind, content_hash, table, identity=identity)


def read_alpha_publication_chunk(
    kind: str,
    content_hash: str,
    *,
    legacy_path: Callable[[], Path],
    legacy_layout: str | None = None,
) -> Any:
    """Read a committed body or decode its pre-catalog representation in place."""
    table = read_surface_chunk(kind, content_hash)
    if table is not None:
        return table
    if legacy_layout is not None:
        return read_alpha_part_table(content_hash, legacy_layout, legacy_path=legacy_path)
    with mapped_body(legacy_path()) as body:
        return body.read()


def _write_surface_chunks(
    kind: str,
    chunks: Sequence[tuple[str, Any, dict[str, Any]]],
    *,
    capacity: Callable[[int], None] | None,
    held_hashes: set[str] | None = None,
) -> list[str]:
    import pyarrow as pa  # lazy: the optional data extra, as DuckDB

    from alphalattice.foundation.data_layer.store import stage  # lazy: the data extra

    _kind(kind)
    with _once:
        log, root, port = _result_writer(None)
        _tables(port)
        _register(log, kind)
        named: dict[str, str] = {}
        held: dict[str, str] = {}  # artifacts another store or workspace already named
        minted: list[tuple[str, str, Any, dict[str, Any]]] = []
        for content_hash, table, descriptor in chunks:
            if content_hash in named:
                continue
            profile = _profile(log.read, kind, content_hash)
            if profile is not None and profile[1] != "present":
                raise DataError(
                    f"the {kind} body was collected", code="data_layer.surface_collected"
                )
            if profile is not None:
                if descriptor and json.loads(profile[2]) != descriptor:
                    raise DataError(
                        f"the {kind} seal changed", code="data_layer.surface_incomplete"
                    )
                named[content_hash] = str(profile[0])
                held[content_hash] = str(profile[0])
                continue
            named[content_hash] = uuid7()
            minted.append((named[content_hash], content_hash, table, descriptor))
        if minted:
            rows = pa.concat_tables(
                [
                    _surface_admission_rows(kind, artifact, table)
                    for artifact, _hash, table, _descriptor in minted
                ]
            )
            if kind in ALPHA_PUBLICATION_KINDS:
                port.publish_results({_TABLE_BY_KIND[kind]: rows})
            else:
                with stage(root, kind, None, rows) as staged:
                    if capacity is not None:
                        capacity(
                            (root / "staging" / staged.admission_id / f"{kind}.parquet")
                            .stat()
                            .st_size
                        )
                    port.commit(staged)

        def publish() -> None:
            for artifact in held.values():
                _hold_existing_result(log, artifact)
            if not minted:
                return
            version = log.read(
                "SELECT max(version) FROM definition WHERE family = 'artifact_type' AND name = ?",
                (kind,),
            )
            log.record_set(
                [
                    (
                        "artifact.produced",
                        ("artifact", artifact),
                        {
                            "type": kind,
                            "type_version": int(version[0][0]),
                            "identity_kind": "content",
                            "storage": "table",
                            "meaning": _kind(kind)[1],
                            "content_digest": content_hash,
                            **({"shape": descriptor} if descriptor else {}),
                            "row_count": table.num_rows,
                            "held": _open["workspace"] is not None,
                        },
                        _open["workspace"],
                    )
                    for artifact, content_hash, table, descriptor in minted
                ],
                node="host",
            )
            log.flush()
            for artifact, _hash, table, _descriptor in minted:
                _record_result_count(log, artifact, table.num_rows)

        port.after_commit(publish)
        if held_hashes is not None:
            held_hashes.update(held)
        return [named[content_hash] for content_hash, _table, _descriptor in chunks]


def _surface_admission_rows(kind: str, artifact: str, table: Any) -> Any:
    import pyarrow as pa  # lazy: the optional data extra

    rows = table.append_column("artifact_id", pa.repeat(pa.scalar(artifact), table.num_rows))
    if kind in ALPHA_PUBLICATION_KINDS:
        rows = rows.append_column("body_ordinal", pa.array(range(table.num_rows), type=pa.int64()))
    return rows


def read_surface_chunk(kind: str, content_hash: str, columns: list[str] | None = None) -> Any:
    """The admitted chunk's rows in key order, or None when no artifact names the digest."""
    profile = _admitted(kind, content_hash)
    if profile is None:
        return None
    artifact, descriptor = profile
    if kind in ALPHA_PUBLICATION_KINDS:
        table = restore_alpha_publication_schema(
            _rows(kind, artifact, None), json.loads(descriptor)
        )
        return table if columns is None else table.select(columns)
    return _rows(kind, artifact, columns)


def held_adv20(formation: date, listings: Sequence[str]) -> tuple[date | None, dict[str, float]]:
    """Read the latest causal ADV20 session through formation for the held listing set.

    Agreement across overlapping chunks counts once. Missing, contradictory, and invalid values
    leave a gap at that session.
    """
    from duckdb import CatalogException  # lazy: the optional data extra

    query = """
        WITH latest AS (
            SELECT max(formation_session) AS session
            FROM lake.results.tradability_decision
            WHERE formation_session <= ? AND observed_through <= formation_session
        )
        SELECT latest.session, decision.listing_id,
            CASE WHEN min(causal_adv20) = max(causal_adv20)
                AND bool_and(causal_adv20 IS NOT NULL AND isfinite(causal_adv20)
                    AND causal_adv20 > 0)
                THEN min(causal_adv20) END AS adv20
        FROM latest LEFT JOIN lake.results.tradability_decision AS decision
          ON decision.formation_session = latest.session
         AND decision.observed_through <= latest.session
         AND decision.listing_id IN (SELECT unnest(?::VARCHAR[]))
        GROUP BY latest.session, decision.listing_id
    """
    try:
        with catalog_projection("held-adv20", query, (formation, list(listings))) as result:
            if result is None:
                return None, {}
            table = result.to_arrow_table()
    except CatalogException:  # older catalogs can lack this surface
        return None, {}
    measured = table.select(["listing_id", "adv20"]).drop_null()
    return table["session"][0].as_py(), dict(
        zip(measured["listing_id"].to_numpy(), measured["adv20"].to_numpy(), strict=True)
    )


def restore_alpha_publication_schema(table: Any, profile: Mapping[str, Any]) -> Any:
    """Restore the admitted Arrow schema and reject a missing or different body extent."""
    import pyarrow as pa  # lazy: the optional data extra

    try:
        if profile["storage_version"] != 1 or table.num_rows != int(profile["row_count"]):
            raise ValueError("publication body extent differs")
        schema = pa.ipc.read_schema(
            pa.BufferReader(base64.b64decode(profile["schema"], validate=True))
        )
        if set(table.schema.names) != set(schema.names):
            raise ValueError("publication body columns differ")
        return table.select(schema.names).cast(schema)
    except (ValueError, TypeError, KeyError, pa.ArrowException) as error:
        raise DataError(
            "the Alpha publication body differs from its seal", code="data_layer.surface_incomplete"
        ) from error


def prove_alpha_publication_metadata(
    kind: str, content_hash: str, table: Any, profile: Mapping[str, Any]
) -> None:
    """Bind the storage metadata to the carried publication's semantic name."""
    identity = profile["identity"]
    if kind == ALPHA_SECTOR_EMA:
        valid = identity is None
    else:
        metadata = table.schema.metadata or {}
        valid = isinstance(identity, dict) and (
            (
                kind != ALPHA_CANDIDATE_SCORE
                or metadata.get(b"alphalattice.snapshot_kind") == ALPHA_CANDIDATE_SNAPSHOT_KIND
            )
            and metadata.get(b"alphalattice.content_hash") == content_hash.encode()
            and metadata.get(b"alphalattice.metadata_hash")
            == canonical_hash(
                identity | {"content_hash": content_hash, "row_count": table.num_rows}
            ).encode()
        )
    if not valid:
        raise DataError(
            "the Alpha publication body differs from its seal", code="data_layer.surface_incomplete"
        )


def _rows(kind: str, artifact: str, columns: list[str] | None) -> Any:
    alpha = kind in ALPHA_PUBLICATION_KINDS
    order = "body_ordinal" if alpha else ", ".join(_kind(kind)[0])
    excluded = "artifact_id, body_ordinal" if alpha else "artifact_id"
    selected = (
        f"* EXCLUDE ({excluded})"
        if columns is None
        else ", ".join('"' + name.replace('"', '""') + '"' for name in columns)
    )
    table_name = _TABLE_BY_KIND[kind]
    query = (
        f"SELECT {selected} FROM lake.results.{table_name} WHERE artifact_id = ? ORDER BY {order}"
    )
    with catalog_projection(kind, query, (artifact,)) as result:
        if result is None:
            raise DataError(
                "the surface catalog is unavailable", code="data_layer.history_unavailable"
            )
        table = result.to_arrow_table()
    if table.num_rows == 0:
        raise DataError(f"the {kind} body is not in the catalog", code="data_layer.surface_missing")
    return table


# contract: remove the file codecs only when pre-catalog surface chunks no longer open,
# and the Parquet preimage when no accepted tradability identity commits its bytes.
def read_legacy_surface_chunk(path: Path, columns: list[str], *, verify_bytes: bool = False) -> Any:
    """Decode the declared columns from a pre-catalog surface body, without admitting it."""
    import pyarrow.parquet as pq  # lazy: the optional data extra, as DuckDB

    source: Any = path
    if verify_bytes:
        import pyarrow as pa  # lazy: only the verified legacy bytes need an Arrow buffer

        from alphalattice.control.workspace_runtime.verified_facts import (  # lazy: file seal
            verified_bytes,
        )

        content, _ = verified_bytes(path)
        source = pa.BufferReader(content)
    return pq.read_table(source, columns=columns).combine_chunks()


def read_legacy_tradability_chunk(
    path: Path, payload_digest: str, validate_metadata: Callable[[dict[bytes, bytes]], None]
) -> Any | None:
    """Decode a proved pre-catalog tradability body, or None if the byte seal fails."""
    import pyarrow.parquet as pq  # lazy: the optional data extra, as DuckDB

    from alphalattice.control.workspace_runtime.verified_facts import (  # lazy: legacy byte proof
        file_read_stamp,
        verified_file_digest,
    )

    with ExitStack() as opened:
        try:
            handle = opened.enter_context(path.open("rb"))
            stamp = file_read_stamp(handle)
            if verified_file_digest(path, handle=handle) != payload_digest:
                return None
        except OSError:
            return None
        with closing(pq.ParquetFile(handle)) as body:
            validate_metadata(body.schema_arrow.metadata or {})
            table = body.read().replace_schema_metadata(None)
        return table if file_read_stamp(handle) == stamp else None


def legacy_surface_payload_digest(table: Any, metadata: dict[bytes, bytes]) -> str:
    """Hash the original zstd Parquet preimage of a tradability chunk without saving it."""
    import pyarrow as pa  # lazy: the optional data extra, as DuckDB
    import pyarrow.parquet as pq  # lazy: only the archived identity uses Parquet bytes

    buffer = pa.BufferOutputStream()
    pq.write_table(table.replace_schema_metadata(metadata), buffer, compression="zstd")
    return tagged_blake3(integrity_blake3(buffer.getvalue().to_pybytes()))


def surface_rows(
    kind: str,
    content_hash: str,
    rows: int,
    stored: Callable[[], Any],
    columns: list[str] | None = None,
) -> Any:
    """A chunk's rows in key order: the catalog's, held for the Host's workspace as its store
    names them, or, for a chunk no artifact names, those `stored` proves from the Parquet a 0.2.10
    workspace keeps, admitted under the same identity while a Host records when they are the
    `rows` its reference declares, so every later read, under this name or another, takes the
    catalog's rows. The caller judges the count."""
    profile = _admitted(kind, content_hash)
    if profile is not None:
        artifact, _descriptor = profile
        _hold(artifact)
        return _rows(kind, artifact, columns)
    table = stored()
    if table.num_rows == rows and recording():
        write_surface_chunk(kind, content_hash, table)
    return table if columns is None else table.select(columns)


def _hold(artifact: str) -> None:
    if recording():
        with _once:
            log, _root, _port = _result_writer(None)
            _hold_existing_result(log, artifact)


def hold_surface_chunk(kind: str, content_hash: str) -> bool:
    """Hold an admitted chunk for the Host's workspace; False when no artifact names it."""
    profile = _admitted(kind, content_hash)
    if profile is None:
        return False
    _hold(profile[0])
    return True
