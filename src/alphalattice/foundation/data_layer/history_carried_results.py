"""Carry the execution outcomes, Portfolio results and Data Operations surface chunks a
workspace keeps into its copy."""

from __future__ import annotations

import base64
import json
import os
from collections.abc import Callable, Mapping
from contextlib import ExitStack, closing, nullcontext
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.history_execution_outcomes import (
    read_execution_outcome,
    write_execution_outcome,
)
from alphalattice.foundation.data_layer.history_portfolio_results import (
    read_portfolio_result,
    write_portfolio_result,
)
from alphalattice.foundation.data_layer.history_runtime import (
    _array_reader,
    _lifecycle,
    _open,
    flush,
    holding,
    own_root,
    store,
    workspace_folder_key,
)
from alphalattice.foundation.data_layer.history_surfaces import (
    ALPHA_PUBLICATION_KINDS,
    SURFACE_KINDS,
    prove_alpha_publication_metadata,
    read_surface_chunk,
    restore_alpha_publication_schema,
    write_alpha_publication_chunk,
    write_surface_chunk,
)
from alphalattice.foundation.data_layer.panel_catalog import (
    PART_KIND,
    PanelStorageBinding,
    _array_seal_as,
    panel_carried_locators,
    publish_panel_part,
    record_panel_reconciliation,
)
from alphalattice.foundation.data_layer.panel_storage import open_panel_catalog_part
from alphalattice.foundation.data_layer.root import (
    PlaceCarried,
    data_root,
    duckdb_session,
    make_body_directory,
    mapped_body,
    publish_body,
    write_carried,
)
from alphalattice.kernel.identity import (
    SealingOutput,
    blake3_filename,
    blake3_from_filename,
    is_blake3,
)

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.log import HostLog
    from alphalattice.foundation.data_layer.store import StorePort

CARRIED_RESULTS: Final = Path("runtime") / "carried-results"
"""Where a workspace's copy carries the catalog results its workspace keeps, one Parquet file per
result under its type's folder, its profile in the file's metadata."""

_CARRIED_TABLES: Final = {
    "execution_outcome": None,
    PART_KIND: "panel",
    "portfolio_benchmark": "series",
    "portfolio_execution_series": "series",
    "portfolio_report_holding": "holding",
    **dict.fromkeys(SURFACE_KINDS, "surface"),
}
_CARRIED_PROFILE: Final = b"alphalattice.profile"

type CarriedCheck = Callable[[Path, str, Any, Any], object]
"""A result owner's proof that a carried body is the one its digest names, given the copy's
workspace folder, the digest, the carried profile and rows; it raises when it is not."""


def carry_results(
    workspace: Path, copy: Path, *, root: Path | None = None, place: PlaceCarried = write_carried
) -> int:
    """Write the execution outcomes, Portfolio results and surface chunks the catalog (`root`'s
    when named) keeps for `workspace` into its copy `copy` (`CARRIED_RESULTS`); the Host that
    opens the copy (`open_history`) admits them onto its own catalog. `place` is asked for each
    result's file. Returns the results carried."""
    where = data_root() if root is None else root
    log = holding()
    if log is not None and Path(_open["root"]) == Path(where):
        return _carry_results(workspace, copy, place)
    if not (where / "machine" / "log.sqlite").is_file():
        return 0
    with own_root(where):
        return _carry_results(workspace, copy, place)


def _carry_results(workspace: Path, copy: Path, place: PlaceCarried) -> int:
    with _array_reader() as (_, read):
        known = read(
            "SELECT workspace_id FROM workspace WHERE folder = ? AND status = 'active'",
            (workspace_folder_key(workspace),),
        )
        rows = (
            read(
                "SELECT d.name, a.content_digest, a.artifact_id, a.shape FROM live_ref l"
                " JOIN artifact a ON a.artifact_id = l.artifact_id"
                " JOIN definition_name d ON d.definition_id = a.type_id"
                " WHERE l.root_kind = 'workspace' AND l.root_id = ? AND a.body_state = 'present'"
                " AND d.family = 'artifact_type'"
                f" AND d.name IN ({', '.join('?' * len(_CARRIED_TABLES))})"
                " AND (d.name <> ? OR json_extract(a.shape, '$.body_bytes') IS NOT NULL)"
                " ORDER BY d.name, a.content_digest",
                (str(known[0][0]), *_CARRIED_TABLES, PART_KIND),
            )
            if known
            else []
        )
        for kind, digest, artifact, shape in rows:
            if kind == PART_KIND:
                _place_panel_part(read, workspace, copy, digest, artifact, shape, place)
    for kind, digest, _, shape in rows:
        if kind != PART_KIND:
            target = copy / CARRIED_RESULTS / kind / f"{blake3_filename(digest)}.parquet"
            place(target, (digest, shape), partial(_carry_result, kind, digest, shape, target))
    return len(rows)


def _carry_result(kind: str, digest: str, shape: str, target: Path) -> None:
    result_table = _CARRIED_TABLES[kind]
    if result_table is None:
        profile, table = None, read_execution_outcome(digest)
    elif result_table == "surface":
        profile, table = None, read_surface_chunk(kind, digest)
        if kind in ALPHA_PUBLICATION_KINDS:
            profile = json.loads(shape)
            prove_alpha_publication_metadata(kind, digest, table, profile)
    else:
        profile, table = read_portfolio_result(kind, digest, result_table=result_table)
    _write_carried_result(target, profile, table)


def carry_panel_parts(root: Path, workspace: Path, copy: Path, artifacts: tuple[str, ...]) -> None:
    """Add the Data-held parts named by the carried bindings to the existing result carrier."""
    if not artifacts:
        return
    local = holding() is not None and Path(_open["root"]) == root
    with nullcontext() if local else own_root(root), _array_reader() as (_, read):
        for artifact in artifacts:
            found = read(
                "SELECT a.content_digest, a.shape FROM artifact a"
                " JOIN definition_name d ON d.definition_id = a.type_id"
                " WHERE a.artifact_id = ? AND a.body_state = 'present'"
                " AND d.family = 'artifact_type' AND d.name = ?",
                (artifact, PART_KIND),
            )
            if not found:
                raise DataError(
                    f"a kept binding has a missing Panel part {artifact}",
                    code="data_layer.input_missing",
                )
            digest, shape = found[0]
            _place_panel_part(read, workspace, copy, digest, artifact, shape)


def _place_panel_part(
    read: Callable[..., Any],
    workspace: Path,
    copy: Path,
    digest: str,
    artifact: str,
    shape: str,
    place: PlaceCarried = write_carried,
) -> None:
    binding = PanelStorageBinding(artifact, int(json.loads(shape)["catalog_snapshot"]))
    # A part's file names its locators, which a later reconciliation adds to.
    sources = panel_carried_locators(read, binding)
    target = copy / CARRIED_RESULTS / PART_KIND / f"{blake3_filename(digest)}.parquet"
    write = partial(_carry_panel_part, workspace, binding, digest, sources, target)
    place(target, (digest, shape, *sources), write)


def _carry_panel_part(
    workspace: Path,
    binding: PanelStorageBinding,
    digest: str,
    sources: list[PanelStorageBinding],
    target: Path,
) -> None:
    part = open_panel_catalog_part(workspace, binding, digest)
    with part.value_reader() as ((_, _, body_digest), rows):
        if target.exists():
            table, locators, seal = _read_carried_panel_part(target, digest)
            if (
                tuple(sources) != locators
                or seal != body_digest
                or _array_seal_as(table, body_digest)[0] != body_digest
            ):
                raise DataError(
                    f"Invalid carried Panel part {target.name}",
                    code="data_layer.carried_result_invalid",
                )
            return
        profile = {
            "locators": [source.to_payload() for source in sources],
            "schema": base64.b64encode(part.schema.serialize()).decode("ascii"),
            "body_digest": body_digest,
        }
        _write_carried_result(target, profile, rows(None))


def _write_carried_result(target: Path, profile: object, table: Any) -> None:
    import pyarrow.parquet as pq  # lazy: the data extra

    metadata = {_CARRIED_PROFILE: json.dumps(profile, sort_keys=True).encode()}
    make_body_directory(target.parent)
    staged = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    with SealingOutput(staged) as output:
        pq.write_table(table.replace_schema_metadata(metadata), output, compression="zstd")
        sealed = output.seal()
    publish_body(staged, target, sealed=sealed)


def carried_result_files(copy: Path) -> list[Path]:
    """The result files `copy` carries (`carry_results`), in order, each under its type's folder."""
    carried = copy / CARRIED_RESULTS
    if not carried.is_dir():
        return []
    return sorted(path for kind in carried.iterdir() for path in kind.iterdir())


def carried_panel_files(copy: Path) -> list[Path]:
    """List the Panel bodies a copy still needs to admit."""
    folder = copy / CARRIED_RESULTS / PART_KIND
    return sorted(folder.iterdir()) if folder.is_dir() else []


def import_carried_panel_parts(root: Path, log: HostLog, folder: Path, *, workspace: str) -> int:
    """Admit proved Panel bodies and record their local locators before bindings open."""
    with _lifecycle:
        files = carried_panel_files(folder)
        if not files:
            return 0
        from alphalattice.foundation.data_layer.store import StorePort  # lazy: the copy's writer

        with ExitStack() as opened:
            port = store()
            if port is None:
                owner = duckdb_session(root)
                if owner is None:
                    raise DataError(
                        "Host data root is unavailable", code="data_layer.history_unavailable"
                    )
                opened.callback(owner.close)
                port = opened.enter_context(closing(StorePort.open(root, log, owner=owner)))
            for path in files:
                _admit_carried_panel_part(port, path, workspace=workspace)
            log.flush()
        for path in files:
            path.unlink()
        return len(files)


def _admit_carried_panel_part(port: StorePort, path: Path, *, workspace: str) -> None:
    digest = blake3_from_filename(path.stem)
    if digest is None or path.suffix != ".parquet":
        raise DataError(
            f"Invalid carried Panel part {path.name}", code="data_layer.carried_result_invalid"
        )
    table, locators, body_digest = _read_carried_panel_part(path, digest)
    admission = publish_panel_part(
        port, table, content_hash=digest, workspace=workspace, carried_digest=body_digest
    )
    destination = PanelStorageBinding(admission.artifact_id, admission.catalog_snapshot)
    for source in locators:
        record_panel_reconciliation(port, source, destination, digest)


def _read_carried_panel_part(
    path: Path, digest: str
) -> tuple[Any, tuple[PanelStorageBinding, ...], str]:
    import pyarrow as pa  # lazy: carries read the exact registered Arrow schema

    try:
        with mapped_body(path) as body:  # released before the carry's files go
            table = body.read()
        profile = json.loads((table.schema.metadata or {})[_CARRIED_PROFILE])
        schema = pa.ipc.read_schema(
            pa.BufferReader(base64.b64decode(profile["schema"], validate=True))
        )
        if not table.schema.equals(schema) or (schema.metadata or {}).get(
            b"alphalattice.chunk_hash"
        ) != digest.encode("ascii"):
            raise ValueError("the carried schema or logical name changed")
        locators = tuple(PanelStorageBinding.from_payload(value) for value in profile["locators"])
        body_digest = profile["body_digest"]
        if not locators or not is_blake3(body_digest):
            raise ValueError("the carried locator or byte seal is missing")
    except (AttributeError, KeyError, OSError, TypeError, ValueError, pa.ArrowException) as error:
        raise DataError(
            f"Invalid carried Panel part {path.name}: {error}",
            code="data_layer.carried_result_invalid",
        ) from error
    return table.cast(schema), locators, body_digest


def _import_carried_results(
    folder: Path, checks: Mapping[str, CarriedCheck], *, root: Path, log: HostLog, workspace: str
) -> None:
    """Admit the results a copy carries (`carry_results`) onto this Host's catalog, held by its
    workspace, each once its owner's check proves its rows are the ones its digest names; the
    files go once the log has committed every admission. A file of a type the carry does not
    write, not named by a digest, with no check here, or whose check refuses it, is refused by
    name."""
    import_carried_panel_parts(root, log, folder, workspace=workspace)
    files = carried_result_files(folder)
    if not files:
        return
    for path in files:
        kind, digest = path.parent.name, blake3_from_filename(path.stem)
        check = checks.get(kind)
        alpha = kind in ALPHA_PUBLICATION_KINDS
        if (
            kind not in _CARRIED_TABLES
            or path.suffix != ".parquet"
            or digest is None
            or check is None
        ):
            raise DataError(
                f"the copy carries {path.name} under {kind}, which no result here is",
                code="data_layer.carried_result_invalid",
            )
        with mapped_body(path) as body:  # released before the carry's files go
            table = body.read()
        profile = json.loads((table.schema.metadata or {}).get(_CARRIED_PROFILE, b"null"))
        body = table.replace_schema_metadata(None)
        try:
            if alpha:
                body = restore_alpha_publication_schema(body, profile)
                prove_alpha_publication_metadata(kind, digest, body, profile)
            check(folder, digest, profile, body)
        except Exception as error:  # each owner refuses by its own error
            raise DataError(
                f"the copy carries {path.name} under {kind}, whose rows it does not name ({error})",
                code="data_layer.carried_result_invalid",
            ) from error
        result_table = _CARRIED_TABLES[kind]
        if result_table is None:
            write_execution_outcome(digest, body)
        elif alpha:
            write_alpha_publication_chunk(kind, digest, body, identity=profile["identity"])
        elif result_table == "surface":
            write_surface_chunk(kind, digest, body)
        else:
            write_portfolio_result(kind, digest, profile, body, result_table=result_table)
    flush()  # the admissions and holds are durable before their files go, the log's guard alone
    for path in files:
        path.unlink()
