"""Keep and restore Alpha's digest-bound array parts."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.foundation.data_layer.array_uses import (
    admitted,
    is_let_go,
    layout_use,
    let_go,
    name_use,
    released,
)
from alphalattice.foundation.data_layer.history_runtime import (
    _array_reader,
    _held_log,
    _once,
    flush,
    held,
    open_first,
)
from alphalattice.foundation.data_layer.log import HostLog, uuid7
from alphalattice.foundation.data_layer.root import (
    MappedBody,
    data_root,
    mapped_body,
)
from alphalattice.kernel.identity import is_blake3

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.arrays import Described


def parquet_body(table: Any) -> Callable[[], bytes]:
    """A part's Zstandard Parquet encode, run only when the part owner finds no kept body."""

    def body() -> bytes:
        import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy and Parquet

        return arrays.parquet_bytes(table)

    return body


def _alpha_part_link(read: Callable[..., Any], content_hash: str, layout: str) -> Any:
    """The checked relation and array profile, read together from the log. A part made again in
    other bytes after its first body was let go has a relation to each, of the same values: the
    newest whose body stands is the part's, else the newest."""
    rows = read(
        "SELECT a.artifact_id, u.artifact_id, b.content_digest, b.body_state,"
        " b.type_id = (SELECT definition_id FROM definition_name"
        " WHERE family = 'artifact_type' AND name = 'array'), b.shape"
        " FROM artifact a JOIN definition_name d ON d.definition_id = a.type_id"
        " LEFT JOIN event_artifact u ON u.seq = a.produced_seq AND u.role = 'used'"
        " LEFT JOIN artifact b ON b.artifact_id = u.artifact_id"
        " WHERE d.family = 'artifact_type' AND d.name = 'alpha_part'"
        " AND a.content_digest = ? AND json_extract(a.shape, '$.layout') = ?"
        " ORDER BY b.body_state = 'present' DESC, a.produced_seq DESC",
        (content_hash, layout),
    )
    if not rows:
        return None
    if any(
        row[1] is None
        or row[2] is None
        or row[3] not in ("present", "collected")
        or row[4] != 1
        or row[5] is None
        for row in rows
    ):
        raise DataError(
            "the Alpha part's array relation is invalid", code="data_layer.part_invalid"
        )
    return rows[0]


def _related(read: Callable[..., Any], content_hash: str, layout: str) -> set[str]:
    """The digests of every body a part was kept as."""
    return {
        str(digest)
        for (digest,) in read(
            "SELECT b.content_digest FROM artifact a"
            " JOIN definition_name d ON d.definition_id = a.type_id"
            " JOIN event_artifact u ON u.seq = a.produced_seq AND u.role = 'used'"
            " JOIN artifact b ON b.artifact_id = u.artifact_id"
            " WHERE d.family = 'artifact_type' AND d.name = 'alpha_part'"
            " AND a.content_digest = ? AND json_extract(a.shape, '$.layout') = ?",
            (content_hash, layout),
        )
    }


def _one_part(
    read: Callable[..., Any], content_hash: str, layout: str, kept: str, digest: str
) -> bool:
    """Whether the body kept for a part is the one named, or another the part was kept as."""
    return kept == digest or {kept, digest} <= _related(read, content_hash, layout)


def _standing(read: Callable[..., Any], link: Any) -> Any:
    """The relation, refused as let go when its body was."""
    if link is not None and link[3] == "collected":
        raise let_go(read, str(link[1]), str(link[2]))
    return link


def _alpha_part_body(read: Callable[..., Any], content_hash: str, layout: str) -> str | None:
    link = _alpha_part_link(read, content_hash, layout)
    return None if link is None else str(link[2])


type AlphaParts = dict[tuple[str, str], tuple[str, Path]]

_ALPHA_PARTS: ContextVar[tuple[Path, AlphaParts] | None] = ContextVar("alpha_parts", default=None)


@contextmanager
def collect_alpha_parts(folder: Path) -> Iterator[AlphaParts]:
    """Stage one child's parts in its call folder, with no writable log."""
    parts: AlphaParts = {}
    token = _ALPHA_PARTS.set((folder, parts))
    try:
        yield parts
    finally:
        _ALPHA_PARTS.reset(token)


def _collected_alpha_part(content_hash: str, layout: str) -> tuple[str, Path] | None:
    collected = _ALPHA_PARTS.get()
    return None if collected is None else collected[1].get((content_hash, layout))


def keep_collected_alpha_parts(parts: AlphaParts) -> None:
    """The Host keeps a successful child's parts through the ordinary array door, each for the use
    its layout says."""
    for (content_hash, layout), (digest, path) in parts.items():
        with mapped_body(path) as body:  # held while the part is kept, and no longer
            kept = keep_alpha_part(
                content_hash,
                layout,
                lambda digest=digest, body=body: _proved_alpha_part(digest, body),
                durable=False,
            )
        with _array_reader() as (_root, read):
            same = _one_part(read, content_hash, layout, kept, digest)
        if not same:
            raise DataError(
                "the Alpha part changed during the child call", code="data_layer.part_invalid"
            )
    if parts:
        flush()


def _read_collected_alpha_part(digest: str, path: Path) -> memoryview:
    """A staged part's bytes, proved from its mapping, as a value of their own."""
    with mapped_body(path) as body:
        return memoryview(_proved_alpha_part(digest, body).tobytes())


def _proved_alpha_part(digest: str, body: MappedBody) -> memoryview:
    """A staged part's bytes as a view of its mapping, once they prove its recorded digest."""
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    payload = memoryview(body.view()).toreadonly()
    if arrays.packed_digest(payload) != digest:
        raise DataError("the staged Alpha part body changed", code="data_layer.part_invalid")
    return payload


def _collect_alpha_part(
    folder: Path,
    parts: AlphaParts,
    content_hash: str,
    layout: str,
    body: Callable[[], bytes | memoryview],
    capacity: Callable[[int], None] | None,
    described: Described | None,
    when_written: Callable[[str], None] | None,
) -> str:
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    key = (content_hash, layout)
    if key in parts:
        return parts[key][0]
    kept = _kept_unless_let_go(content_hash, layout)
    if kept is not None:
        # Preserve the first body even when a later fit serialized it differently.
        digest, payload = kept
    else:
        payload = body()
        digest = arrays.packed_digest(payload) if described is None else described.content_digest
        if capacity is not None:
            capacity(len(payload))
    path = folder / f"alpha-part-{len(parts)}"
    if path.write_bytes(payload) != len(payload):
        path.unlink(missing_ok=True)
        raise DataError("the staged Alpha part is incomplete", code="data_layer.part_invalid")
    parts[key] = (digest, path)
    if kept is None and when_written is not None:
        when_written(digest)
    return digest


def keep_alpha_part(
    content_hash: str,
    layout: str,
    body: Callable[[], bytes | memoryview],
    *,
    use: str | None = None,
    capacity: Callable[[int], None] | None = None,
    durable: bool = True,
    upgrade_owner: tuple[HostLog, Path, str | None] | None = None,
    when_written: Callable[[str], None] | None = None,
) -> str:
    """Relate a body to its unchanged content and layout identities and return its digest. The
    body already related to the pair is held and linked, with `body` never called; else, one let go
    included, `body()` is encoded once and kept. `use` is what it is kept for where the layout does
    not say it (`layout_use`). The optional writer proof names only a newly written body of the
    supplied value; callers use it only after a successful keep."""
    return _keep_alpha_part(
        content_hash,
        layout,
        body,
        capacity,
        durable,
        upgrade_owner,
        use=use,
        when_written=when_written,
    )


def keep_packed_alpha_part(
    layout: str,
    payload: bytes | memoryview | Callable[[], bytes],
    *,
    use: str | None = None,
    capacity: Callable[[int], None] | None = None,
    durable: bool = True,
    prefer_retained: Callable[[], str | None] | None = None,
) -> str:
    """Name a packed part by its own bytes, running a supplied encoder once.

    The optional predecessor decision runs only when the exact bytes are not already linked.
    It can name a proved predecessor that remains held under the same layout.
    """
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    with span("serialize", "alpha_frozen_block_encode") if callable(payload) else nullcontext():
        packed = payload() if callable(payload) else payload
        with span("hash", "alpha_packed"):
            described = arrays.describe_packed(packed)
        digest = described.content_digest
    if prefer_retained is not None and alpha_part_body_digest(digest, layout) is None:
        retained = prefer_retained()
        if retained is not None:

            def missing() -> bytes:
                raise DataError("the Alpha part is missing", code="data_layer.part_missing")

            if keep_alpha_part(retained, layout, missing, use=use, durable=durable) != retained:
                raise DataError("the retained Alpha part changed", code="data_layer.part_invalid")
            return retained
    kept = _keep_alpha_part(
        digest, layout, lambda: packed, capacity, durable, None, use=use, described=described
    )
    if kept != digest:
        raise DataError("the packed Alpha part changed", code="data_layer.part_invalid")
    return digest


def _keep_alpha_part(
    content_hash: str,
    layout: str,
    body: Callable[[], bytes | memoryview],
    capacity: Callable[[int], None] | None,
    durable: bool,
    upgrade_owner: tuple[HostLog, Path, str | None] | None,
    *,
    use: str | None,
    described: Described | None = None,
    when_written: Callable[[str], None] | None = None,
) -> str:
    use = use or layout_use(layout)
    if use is not None or upgrade_owner is None:  # a body of an earlier version may not say it
        use = admitted(use)
    collected = _ALPHA_PARTS.get()
    if collected is not None and upgrade_owner is None:
        return _collect_alpha_part(
            *collected, content_hash, layout, body, capacity, described, when_written
        )

    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    if upgrade_owner is None:
        open_first()
    with _once:
        if upgrade_owner is not None:
            log, root, workspace = upgrade_owner
        else:
            with _held_log() as found:
                current = found
            log, workspace, root = current if current is not None else (held(), None, data_root())
        link = _alpha_part_link(log.read, content_hash, layout)
        if link is not None and link[3] == "present":
            return _hold_link(log, root, workspace, link, durable, use)
        if described is None:
            described = arrays.describe_packed(body())
        digest = arrays._keep(
            root, log, described, workspace, False, capacity, use=use, when_written=when_written
        )
        if link is not None:  # one let go: a relation that names this very body stands again
            link = _alpha_part_link(log.read, content_hash, layout)
            if link[3] == "present":
                return _hold_link(log, root, workspace, link, durable, use)
        _relate(log, workspace, content_hash, layout, described.artifact_id)
        if durable:
            log.flush()
        return digest


def _relate(
    log: HostLog, workspace: str | None, content_hash: str, layout: str, artifact: str
) -> None:
    """Record that a part's content and layout identities use the array `artifact`."""
    name = "alpha_part"
    versions = log.read(
        "SELECT version FROM definition_current WHERE family = 'artifact_type' AND name = ?",
        (name,),
    )
    if not versions:
        key = {"family": "artifact_type", "name": name, "version": 1}
        definition = key | {
            "spec": {"storage": "none", "table": None, "measures": [], "keep": "while_active"},
            "status": "standard",
            "owner": "host",
            "text": "An Alpha part's content and layout identities and the array it uses.",
        }
        log.record(
            "definition.registered",
            ("definition", "artifact_type/" + name),
            key,
            text=json.dumps(definition, sort_keys=True),
            node="host",
        )
        version = 1
    else:
        version = int(versions[0][0])
    log.record(
        "artifact.produced",
        ("artifact", uuid7()),
        {
            "type": name,
            "type_version": version,
            "identity_kind": "content",
            "storage": "none",
            "meaning": "An Alpha part's content and layout identities.",
            "content_digest": content_hash,
            "shape": {"layout": layout},
            "used": [artifact],
            "held": workspace is not None,
        },
        workspace=workspace,
        node="host",
    )


def _hold_link(
    log: HostLog, root: Path, workspace: str | None, link: Any, durable: bool, use: str | None
) -> str:
    """The first body for a semantic identity stays authoritative: it and its relation are held
    here, its file present. Its bytes are proved where they are read (`read_alpha_part`)."""
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    with arrays._writing:
        if not arrays.in_place(root, log.read, str(link[1]), str(link[2])):
            raise DataError("the Alpha part is missing", code="data_layer.part_missing")
        arrays._hold(log, str(link[1]), workspace)
        if use is not None:
            name_use(log, str(link[1]), use, workspace)
    arrays._hold(log, str(link[0]), workspace)
    if durable:
        log.flush()
    return str(link[2])


def kept_alpha_part(content_hash: str, layout: str) -> tuple[str, memoryview] | None:
    """The packed-body digest and verified packed body linked to a content and layout pair, from
    one lookup of the typed relation; None when none is linked, so a caller that checks before it
    reads asks once."""
    staged = _collected_alpha_part(content_hash, layout)
    if staged is not None:
        return staged[0], _read_collected_alpha_part(*staged)

    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    with _array_reader() as (root, read):
        link = _standing(read, _alpha_part_link(read, content_hash, layout))
        if link is None:
            return None
        digest, artifact, shape = str(link[2]), str(link[1]), link[5]
        asked = False

        def profile(sql: str, args: tuple[Any, ...]) -> list[Any]:
            nonlocal asked
            if asked:  # the body was not there: the log says whether it was let go since
                return cast(list[Any], read(sql, args))
            asked = True
            if args != (digest, arrays.TYPE):
                raise DataError("the Alpha array profile changed", code="data_layer.part_invalid")
            return [(artifact, "present", shape)]

        return digest, arrays.read_packed(root, profile, digest, packed_only=True)


def _kept_unless_let_go(content_hash: str, layout: str) -> tuple[str, memoryview] | None:
    """`kept_alpha_part` for a writer, which makes one that was let go again."""
    try:
        return kept_alpha_part(content_hash, layout)
    except DataError as error:
        if not is_let_go(error):
            raise
        return None


def read_alpha_part(content_hash: str, layout: str) -> memoryview:
    """Resolve the typed Alpha part relation and read its verified packed body."""
    kept = kept_alpha_part(content_hash, layout)
    if kept is None:
        raise DataError("the Alpha part is missing", code="data_layer.part_missing")
    return kept[1]


def read_alpha_part_table(
    content_hash: str, layout: str, *, legacy_path: Callable[[], Path] | None = None
) -> Any:
    """Decode a held legacy Parquet part in its original row and column order."""
    import pyarrow as pa  # lazy: the Host's data extra
    import pyarrow.parquet as pq  # lazy: as above

    kept = kept_alpha_part(content_hash, layout)
    if kept is not None:
        return pq.read_table(pa.BufferReader(kept[1]))
    if legacy_path is not None:
        with mapped_body(legacy_path()) as body:
            return body.read()
    raise DataError("the Alpha part is missing", code="data_layer.part_missing")


def hold_alpha_part(content_hash: str, layout: str, *, also: str | None = None) -> bool:
    """Hold an already-linked Alpha body for the publishing workspace without encoding it, for the
    use its layout says and for one it is named for now (`also`): the end of neither takes it."""
    with _once:
        with _held_log() as found:  # released before a held body is waited for
            current = found
        if current is None:
            return False
        log, workspace, root = current
        link = _alpha_part_link(log.read, content_hash, layout)
        if link is None or link[3] != "present":
            return False
        _hold_link(log, root, workspace, link, also is None, layout_use(layout))
        if also is not None:
            name_use(log, str(link[1]), also, workspace)
            log.flush()
        return True


def read_alpha_observation_part(
    content_hash: str, layout: str, *, legacy_path: Callable[[], Path]
) -> tuple[tuple[int, int], dict[str, Any]]:
    """Read the linked observation part or its original in-place legacy body."""
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy and Parquet

    kept = kept_alpha_part(content_hash, layout)
    try:
        return arrays.read_observation_columns(
            legacy_path() if kept is None else kept[1], content_hash
        )
    except FileNotFoundError as error:
        raise DataError("the Alpha part is missing", code="data_layer.part_missing") from error


def alpha_part_body_digest(content_hash: str, layout: str) -> str | None:
    """The packed-body digest linked to a content and layout pair, if upgraded."""
    staged = _collected_alpha_part(content_hash, layout)
    if staged is not None:
        return staged[0]
    with _array_reader() as (_root, read):
        return _alpha_part_body(read, content_hash, layout)


def alpha_part_body_path(content_hash: str, layout: str) -> Path:
    """The linked array's source path for the existing sealed-source verifier."""
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    staged = _collected_alpha_part(content_hash, layout)
    if staged is not None:
        return staged[1]
    with _array_reader() as (root, read):
        link = _standing(read, _alpha_part_link(read, content_hash, layout))
        if link is None:
            raise DataError("the Alpha part is missing", code="data_layer.part_missing")
        arrays.in_place(root, read, str(link[1]), str(link[2]))
        return root / "blobs" / str(link[1])


def _held_alpha_parts(read: Callable[..., Any], workspace: str) -> dict[tuple[str, str], set[str]]:
    """The Alpha part relations `workspace` holds with their present, held array bodies, read in
    one query: each content and layout pair to its bodies' digests."""
    rows = read(
        "SELECT a.content_digest, json_extract(a.shape, '$.layout'), b.content_digest"
        " FROM live_ref l JOIN artifact a ON a.artifact_id = l.artifact_id"
        " JOIN definition_name d ON d.definition_id = a.type_id"
        " JOIN event_artifact u ON u.seq = a.produced_seq AND u.role = 'used'"
        " JOIN artifact b ON b.artifact_id = u.artifact_id"
        " JOIN live_ref body ON body.artifact_id = b.artifact_id"
        " AND body.root_kind = 'workspace' AND body.root_id = l.root_id"
        " WHERE l.root_kind = 'workspace' AND l.root_id = ?"
        " AND d.family = 'artifact_type' AND d.name = 'alpha_part' AND b.body_state = 'present'",
        (workspace,),
    )
    held: dict[tuple[str, str], set[str]] = {}
    for content, layout, digest in rows:
        held.setdefault((str(content), str(layout)), set()).add(str(digest))
    return held


def _import_alpha_parts(root: Path, log: HostLog, folder: Path, workspace: str) -> None:
    """Restore carried Alpha content/layout relations after the carried arrays are admitted. The
    relations stay in the copy and are read at every start; one `workspace` already holds with
    the same body is not read again."""
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    source = folder / arrays.CARRIED / "alpha-parts.json"
    if source.is_symlink():
        raise DataError("carried Alpha part relations are a link", code="data_layer.part_invalid")
    try:
        payload = source.read_bytes()
    except FileNotFoundError:
        return
    except OSError as error:
        raise DataError(
            "carried Alpha part relations are unreadable", code="data_layer.part_invalid"
        ) from error
    try:
        rows = json.loads(payload)
        if not isinstance(rows, list):
            raise ValueError("not a list")
        held, ended = _held_alpha_parts(log.read, workspace), released(log.read, workspace)
        seen: set[tuple[str, str]] = set()
        for row in rows:
            if not isinstance(row, list) or len(row) != 3:
                raise ValueError("not a part relation")
            content, layout, digest = row
            if (
                not isinstance(content, str)
                or not isinstance(digest, str)
                or any(not is_blake3(v) for v in (content, digest))
                or not isinstance(layout, str)
                or not layout
                or (content, layout) in seen
            ):
                raise ValueError("invalid or duplicate part relation")
            seen.add((content, layout))
            if digest in held.get((content, layout), ()):
                continue  # admitted at an earlier start: this workspace holds it and its body
            known = arrays.profile(log.read, digest)
            if known is not None and known["body_state"] == "present" and digest in ended:
                continue  # let go since: the relation stands, and nothing holds the body for it
            if known is not None and known["body_state"] == "collected":
                link = _alpha_part_link(log.read, content, layout)
                if link is None:
                    _relate(log, workspace, content, layout, known["artifact_id"])
                elif link[3] == "collected":
                    arrays._hold(log, str(link[0]), workspace)
                elif (content, layout) not in held:
                    _hold_link(log, root, workspace, link, True, layout_use(layout))
                continue
            body = arrays.read_packed(root, log.read, digest, packed_only=True)
            kept = keep_alpha_part(
                content, layout, lambda body=body: body, upgrade_owner=(log, root, workspace)
            )
            if not _one_part(log.read, content, layout, kept, digest):
                raise ValueError("part relation differs from the held one")
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        raise DataError(
            "carried Alpha part relations are invalid", code="data_layer.part_invalid"
        ) from error
