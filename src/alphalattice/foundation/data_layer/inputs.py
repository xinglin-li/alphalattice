"""The research-input door: a bound Factor input's files, kept once per machine under blobs/.

A research-input file (a binding's market database, its Parquet panels and manifests) is one
artifact of type `research_input`: its bytes under blobs/<artifact_id>, a minted id, with the BLAKE3
of those bytes as `content_digest`, the seal a backup proves and never a key; equal bytes reuse the
one artifact. A binding's manifest, the canonical JSON list of [relative path, member digest] in
path order, is one more such file. The binding itself is a relation with no body, of type
`research_input_binding`, whose `content_digest` is its 0.2.7 `binding_hash` and whose shape names
its manifest's digest, as an Alpha part's relation is (history.keep_alpha_part). Each
workspace that binds it holds the relation, the manifest and each member (`artifact.held`, as
arrays are held), and a deleted workspace's holds go with it (project.py), so StorePort.collect
takes a body once no workspace binds it, past the age rule (data_layer.governance), and the
views' links to it (`drop_views`).

Write order is the array door's: a body is linked or copied beside its place
(blobs/.<artifact_id>.<pid>.staging) and synced, its profile recorded, and on commit renamed; a
crash's staged body is settled by StorePort's start (`arrays.settle`), as an array's is.

A binding is read as a folder (`view`): each member hard-linked at its relative path under
views/<workspace_id>/research-inputs/, on the data root's own volume, made on a miss and never
backed up; a copy's binding and workspace are read from that place as they were from the old.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable, Collection, Iterable, Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import TYPE_CHECKING, Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo, stage_digest
from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceSecurityError
from alphalattice.capabilities.domain_contracts.persistence import (
    DURABLE_REPLACE_DELAYS,
    replace_with_retry,
)
from alphalattice.capabilities.domain_contracts.waits import PROMPT_WAIT_SECONDS, wait_until
from alphalattice.control.workspace_runtime.content_store import staging_directory
from alphalattice.control.workspace_runtime.paths import is_link_like, resolve_confined
from alphalattice.control.workspace_runtime.verified_facts import (
    sealed_file_holds,
    verified_file_digest,
)
from alphalattice.foundation.data_layer import arrays
from alphalattice.foundation.data_layer.array_uses import DOCUMENT
from alphalattice.foundation.data_layer.arrays import (
    STAGED,
    _making,
    _settled,
    _staged,
    _unplaced,
    _writing,
)
from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.governance import SCRIPT, TABLE
from alphalattice.foundation.data_layer.log import drop as drop_lock
from alphalattice.foundation.data_layer.log import hold as hold_lock
from alphalattice.foundation.data_layer.panel_catalog import PART_KIND, panel_reconciliation
from alphalattice.foundation.data_layer.project import UNIVERSE_TEXT, uuid7
from alphalattice.foundation.data_layer.root import (
    copy_body,
    make_body_directory,
    publish_body,
    stage_body_copy,
    stage_sealed_copy,
    sync_body,
)
from alphalattice.kernel import storage
from alphalattice.kernel.identity import (
    FileDigestTrust,
    Sealed,
    blake3_digest,
    blake3_filename,
    blake3_from_filename,
    integrity_blake3,
    is_blake3,
    seal_bytes,
    seal_file,
    tagged_blake3,
)

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.log import HostLog

type _LegacyPanelProof = tuple[str, str, str, None]
type _LegacyPanelPath = Callable[[str, str, _LegacyPanelProof], Path]

INPUT: Final = "research_input"
BINDING: Final = "research_input_binding"
VIEWS: Final = Path("views") / "research-inputs"
"""Under the data root: views/<workspace_id>/research-inputs/, each workspace's kept bindings."""
DOOR: Final = Path("research-inputs") / ".door"
"""In a workspace whose folder is on another volume than the data root, where no link reaches: the
door's own folder, `blobs/<artifact_id>` holding the bodies of the bindings that workspace keeps
(its own files under a second name, or an equal body on that volume linked again) and `views/`
the folder they are read as. The log names each such body's place, its shape's `place`."""
CARRIED: Final = Path("research-inputs") / "carried"
"""In a workspace copy: the bindings its workspace holds, each manifest as <binding_hash>.json and
each body by its digest, which the copy's Host keeps on its own root at its open."""
_ANCHOR: Final = "market_catalog_anchor"
"""The table of a binding's sealed index naming the catalog snapshot and cutoff of its selection
(market_snapshots.ANCHOR, written in the transaction that read them)."""
_PANEL_MANIFESTS: Final = "source/artifacts/feature-panel/manifests"
"""Where a binding's folder holds its Feature panel's manifest, <panel_snapshot_hash>.json."""
_MEANING: Final = {
    INPUT: "One file of a bound Factor input, kept once by its bytes.",
    BINDING: "A bound Factor input: its binding hash and its manifest's digest.",
    TABLE: "A table an agent's blocks made, kept once by its bytes.",
    SCRIPT: "A script an agent ran, or what one printed, kept once by its bytes.",
}


def _confined(relative: str) -> str:
    """A member's path under `research-inputs/`, refused by name when it could leave its binding
    on any host: absolute, rooted or drive-bound, or stepping up, in POSIX or Windows syntax (a
    backslash is a separator on Windows), before anything is looked up, linked or logged."""
    for form in (PurePosixPath(relative), PureWindowsPath(relative)):
        if not relative or form.is_absolute() or form.anchor or ".." in form.parts:
            raise DataError(
                f"a research input path leaves its binding: {relative}",
                code="data_layer.input_invalid",
            )
    return relative


def kept(
    root: Path, read: Any, binding_hash: str, holder: str | None = None, *, door: Path | None = None
) -> bool:
    """Whether this data root keeps the binding where `holder` (a workspace id) reads it, or a
    reader the log does not know through the door its folder carries (`door`): its relation, its
    manifest and every member's body present (none collected)."""
    try:
        place = _reading_place(read, binding_hash, holder, door)
        _listed(root, read, binding_hash, place, door=door if place != holder else None)
    except DataError:
        return False
    return True


def keep_binding(
    root: Path,
    log: HostLog,
    binding_hash: str,
    files: Iterable[tuple[str, Path]],
    *,
    workspace: str | None = None,
    durable: bool = True,
    legacy_panel_path: _LegacyPanelPath | None = None,
    sealed_files: Mapping[Path, Sealed] | None = None,
    documents: Collection[str] = (),
) -> None:
    """Keep each file at its relative path with the binding's manifest and relation; the
    workspace named (its id on the log) holds them all (`hold`), so a copy of it carries the
    binding. Kept with no workspace, nothing holds them: they go by the age rule unless a
    workspace that binds them holds them first.

    The files `documents` names are kept as the log keeps a document, one body under its digest,
    and the binding has no file of them: its relation names them by the digests its own document
    lists. A binding first kept with files of them keeps those, and so does one kept with no
    workspace, since a document is kept for the workspace that holds it.

    A binding kept again keeps what it kept and records nothing twice, so a repeated call (a
    resumed upgrade step) finishes its own incomplete writes and changes nothing it finished."""
    laid_out = sorted((_confined(relative), path) for relative, path in files)
    first = _manifest_digest(log.read, binding_hash) is None
    if documents and workspace is not None and (first or _cited(log.read, binding_hash)):
        for path in (path for relative, path in laid_out if relative in documents):
            body = path.read_bytes()
            arrays.keep_packed(root, log, body, use=DOCUMENT, workspace=workspace, durable=False)
        laid_out = [one for one in laid_out if one[0] not in documents]
    place = _keeping_place(root, log.read, workspace)
    door = _door(log.read, place) if place is not None else None
    if door is not None:
        _settle_door(log.read, door / "blobs")
    listed = []
    placed_private: set[Path] = set()
    document = f"{blake3_filename(binding_hash)}/manifest.json"
    for relative, path in laid_out:
        private = None if sealed_files is None else sealed_files.get(path)
        if private is not None:
            if path in placed_private:
                # A pooled name can refer to the same private stage already moved into Data.
                listed.append([relative, private.digest])
                continue
            digest = private.digest
        elif relative == document:
            digest = _binding_document_digest(path, binding_hash)
        else:
            digest = verified_file_digest(path)
        size = path.stat().st_size if private is None else private.stamp[2]
        digest = _keep(root, log, INPUT, size, digest, path, place, private=private)
        if private is not None:
            placed_private.add(path)
        listed.append([relative, digest])
    manifest = canonical(listed)
    # Written beside the views (on the door's volume for a door), never under blobs/, whose
    # every file a backup copies.
    name = f".{uuid7()}.manifest"
    staged = (door or root) / VIEWS.parent / name
    staged.parent.mkdir(parents=True, exist_ok=True)
    staged.write_bytes(manifest)
    try:
        minted = tagged_blake3(integrity_blake3(manifest))  # the bytes just written, in hand
        # `manifest_held` proves the kept member list by these very bytes: the stage reuses it.
        stage_digest(("input-members", minted), manifest, lambda _: minted)
        sealed = _keep(root, log, INPUT, len(manifest), minted, staged, place)
    finally:
        staged.unlink(missing_ok=True)
    binding_document = next((path for relative, path in laid_out if relative == document), None)
    refs = {}
    if binding_document is not None:
        own = {relative for relative, _path in laid_out}
        refs = _refs(log.read, binding_hash, binding_document, own)
    _relate(log, binding_hash, sealed, refs)
    if workspace is not None:
        hold(root, log, binding_hash, workspace, legacy_panel_path=legacy_panel_path)
    if durable:
        log.flush()


def carry(
    read: Any,
    root: Path,
    workspace: str,
    copy: Path,
    *,
    legacy_panel_path: _LegacyPanelPath | None = None,
) -> int:
    """Write each binding `workspace` holds into its copy `copy` under CARRIED: its manifest as
    <binding_hash>.json and each body by its digest, linked where the volume allows. Returns the
    bindings the copy now carries. An equal manifest is kept and a different one is refused."""
    rows = read(
        "SELECT a.content_digest FROM live_ref l JOIN artifact a ON a.artifact_id = l.artifact_id"
        " WHERE l.root_kind = 'workspace' AND l.root_id = ? AND a.body_state <> 'collected'"
        " AND a.type_id = (SELECT definition_id FROM definition_name"
        " WHERE family = 'artifact_type' AND name = ?) ORDER BY a.content_digest",
        (workspace, BINDING),
    )
    folder = copy / CARRIED
    for (binding_hash,) in rows:
        listed = _listed(root, read, binding_hash, _reading_place(read, binding_hash, workspace))
        make_body_directory(folder)
        for _relative, digest, body in listed:
            placed = partial(_place, target=folder / digest.partition(":")[2], digest=digest)
            _use_body(binding_hash, body, placed)
        _carry_legacy_panels(
            folder, binding_hash, [(name, path) for name, _, path in listed], legacy_panel_path
        )
        manifest = canonical([[relative, digest] for relative, digest, _ in listed])
        _carry_manifest(folder / f"{blake3_filename(binding_hash)}.json", manifest, binding_hash)
    return len(rows)


def _legacy_panel_proofs(
    binding_hash: str, files: Iterable[tuple[str, Path]]
) -> list[tuple[str, _LegacyPanelProof]]:
    """Read the legacy proofs already sealed in the binding's own manifest."""
    manifest = f"{blake3_filename(binding_hash)}/manifest.json"
    document = next((path for name, path in files if name == manifest), None)
    if document is None:
        return []
    payload = json.loads(_use_body(binding_hash, document, Path.read_bytes))
    source = payload.get("panel_source_workspace_id") if isinstance(payload, dict) else None
    if source is None:
        return []
    proofs = []
    for content, metadata, digest, artifact in payload["panel_parts"]:
        if artifact is not None:
            continue
        if not all(is_blake3(value) for value in (content, metadata, digest)):
            raise DataError("a legacy Panel part has no seal", code="data_layer.input_invalid")
        proofs.append((source, (content, metadata, digest, None)))
    return proofs


def _carry_legacy_panels(
    folder: Path,
    binding_hash: str,
    files: list[tuple[str, Path]],
    legacy_panel_path: _LegacyPanelPath | None,
) -> None:
    """Carry exact legacy bytes alongside the binding, outside its worker-facing member list."""
    for source, proof in _legacy_panel_proofs(binding_hash, files):
        if legacy_panel_path is None:
            raise DataError(
                f"No verifier for legacy Panel part {proof[0]}", code="data_layer.input_invalid"
            )
        body = legacy_panel_path(binding_hash, source, proof)
        digest = proof[2]
        target = folder / digest.partition(":")[2]
        _use_body(binding_hash, body, partial(_place, target=target, digest=digest))
        if not sealed_file_holds(target, digest):
            raise DataError(
                f"Invalid carried legacy Panel part {proof[0]}", code="data_layer.input_invalid"
            )


def held_legacy_panel_body(root: Path, read: Any, binding_hash: str, digest: str) -> Path | None:
    """The legacy body Data keeps with this exact binding, at its staged name until its commit
    places it: its reader opens it, now and later, through `use_kept_body`."""
    relation, found = _known(read, BINDING, binding_hash), _known(read, INPUT, digest)
    if relation is None or found is None or found[1] != "present":
        return None
    if not read(
        "SELECT 1 FROM live_ref r JOIN live_ref p ON p.root_id = r.root_id"
        " JOIN workspace w ON w.workspace_id = r.root_id AND w.status = 'active'"
        " WHERE r.root_kind = 'workspace' AND p.root_kind = 'workspace'"
        " AND r.artifact_id = ? AND p.artifact_id = ?",
        (relation[0], found[0]),
    ):
        return None
    return _body(root, read, INPUT, digest)


def market_selection_window(
    *, cutoff_us: int, universe: str, first: str, last: str, snapshot: int, recipes: dict[str, str]
) -> dict[str, Any]:
    """The window a version 3 binding's market selection records: the cutoff and catalog snapshot
    of its sealed index, its panel's universe, its first and last session and its recipes. A bind
    records it (`factor_inputs`) and a copy's open derives it again from the binding's own files
    (`import_carried`), so the two record one window."""
    spec = {"market_catalog_snapshot": snapshot, "recipes": recipes}
    return {
        "cutoff_us": cutoff_us,
        "universe": universe,
        "valid_from": first,
        "valid_to": last,
        "spec": spec,
    }


def _sealed_selection(
    root: Path, read: Any, binding_hash: str, files: list[tuple[str, Path]]
) -> dict[str, Any] | None:
    """The market selection a carried binding names, its id and window derived from the binding's
    own verified files and never from anything carried beside them: its document names the id,
    snapshot, sessions and recipes; its sealed index's anchor the cutoff, under the same snapshot;
    its panel's manifest, a file of it or the document it names, the universe. None for a binding
    naming none; a document of another binding, an index of another snapshot, or a selection its
    files do not hold is refused by name."""
    found = dict(files)
    binding_name = blake3_filename(binding_hash)
    document = found.get(f"{binding_name}/manifest.json")
    bundle = json.loads(document.read_bytes()) if document is not None else {}
    if not isinstance(bundle, dict) or bundle.get("market_selection_id") is None:
        return None

    def refuse(what: str) -> DataError:
        return DataError(
            f"the research input {binding_hash} {what}", code="data_layer.input_invalid"
        )

    if bundle.get("binding_hash") != binding_hash:
        raise refuse("holds the document of another binding")
    unheld = "names a selection its files do not hold"
    try:
        index = found[f"{binding_name}/source/market-data.duckdb"]
        panel_name = blake3_filename(bundle["panel_snapshot_hash"])
        name = f"{_PANEL_MANIFESTS}/{panel_name}.json"
        panel = found.get(f"{binding_name}/{name}")
        if panel is not None:
            manifest = panel.read_bytes()
        else:
            cited = dict(bundle["files"])[name.removeprefix("source/")]
            manifest = arrays.read_packed(root, read, cited, packed_only=True).tobytes()
        universe = str(json.loads(manifest)["safe_summary"]["lineage"]["manifest_revision"])
        sessions = [str(session) for session in bundle["sessions"]]
        recipes = {
            "feature_panel": str(bundle["panel_snapshot_hash"]),
            "execution_outcome": str(bundle["outcome_snapshot_hash"]),
        }
    except (KeyError, TypeError, ValueError, DataError) as error:
        raise refuse(unheld) from error
    import duckdb  # lazy: a copy's open reads an index only for a binding naming a selection

    try:
        with closing(storage.connect(str(index), read_only=True)) as connection:
            anchors = connection.execute(f"SELECT snapshot_id, cutoff_us FROM {_ANCHOR}").fetchall()
    except duckdb.ConnectionException:
        raise  # another connection of this process holds the file: it says nothing of its content
    except duckdb.Error as error:
        raise refuse(unheld) from error
    if len(anchors) != 1 or anchors[0][0] != bundle.get("market_catalog_snapshot"):
        raise refuse("seals the index of another selection")
    window = market_selection_window(
        cutoff_us=int(anchors[0][1]),
        universe=universe,
        first=min(sessions),
        last=max(sessions),
        snapshot=int(anchors[0][0]),
        recipes=recipes,
    )
    return {"selection_id": str(bundle["market_selection_id"])} | window


def _carry_manifest(target: Path, manifest: bytes, binding_hash: str) -> None:
    """Rename a complete sibling under a per-manifest hold, even on a linkless volume."""
    if not target.exists(follow_symlinks=False):
        staged = target.with_name(f".{uuid7()}{STAGED}")
        lock = target.with_name(f".{target.name}.lock")
        try:
            sealed = seal_bytes(staged, manifest)
            held = wait_until(
                lambda _: hold_lock(lock),
                timeout=5.0,
                what=f"carry publisher for {target}",
                max_interval=PROMPT_WAIT_SECONDS,  # taken within a quarter second of its release
            )
            try:
                if not target.exists(follow_symlinks=False):
                    publish_body(staged, target, sealed=sealed)
                    return
            finally:
                drop_lock(held, lock)
        finally:
            staged.unlink(missing_ok=True)
    if target.read_bytes() != manifest:
        raise DataError(
            f"a carried research input manifest differs: {binding_hash}",
            code="data_layer.input_invalid",
        )


def import_carried(
    root: Path,
    log: HostLog,
    folder: Path,
    *,
    workspace: str,
    check: Callable[[str, Mapping[str, Path]], object] | None = None,
    verify_legacy_panel: Callable[[Path, _LegacyPanelProof], object] | None = None,
) -> int:
    """Keep the bindings a copy carries (`folder / CARRIED`) on `log`, held by `workspace`, then
    remove what it carried: the copy's Host does at its open. A manifest not named by a binding
    hash, a member whose digest is not a BLAKE3 seal or whose path leaves its binding, and a body
    whose bytes are not its digest are each refused by name before anything is kept. So is a
    binding naming a market selection that its owner's `check` (factor_inputs'
    `carried_binding_check`, given each path under the binding and its body) refuses, or that no
    check verifies, or whose own files do not hold it (`_sealed_selection`); the selection derived
    from them is then recorded under its id. Returns the bindings kept."""
    carried = folder / CARRIED
    kept = []
    for name in sorted(n for n in os.listdir(carried) if n.endswith(".json")):
        binding_hash = blake3_from_filename(name.removesuffix(".json"))
        if binding_hash is None:
            raise DataError(
                f"a carried research input is not named by its binding: {name}",
                code="data_layer.input_invalid",
            )
        files = []
        for relative, digest in json.loads((carried / name).read_bytes()):
            if not is_blake3(digest):
                raise DataError(
                    f"a carried file of the research input {binding_hash} has no seal: {digest}",
                    code="data_layer.input_invalid",
                )
            body = carried / digest.partition(":")[2]
            if verified_file_digest(body) != digest:
                raise DataError(
                    f"a carried file of the research input {binding_hash} is not its bytes",
                    code="data_layer.input_invalid",
                )
            files.append((_confined(str(relative)), body))
        kept.append((binding_hash, files))
    legacy_bodies: dict[str, Path] = {}
    for binding_hash, files in kept:
        for _, proof in _legacy_panel_proofs(binding_hash, files):
            digest = proof[2]
            body = carried / digest.partition(":")[2]
            if verify_legacy_panel is None:
                raise DataError(
                    f"No verifier for legacy Panel part {proof[0]}", code="data_layer.input_invalid"
                )
            try:
                verify_legacy_panel(body, proof)
            except (ValueError, OSError) as error:
                raise DataError(
                    f"Invalid carried legacy Panel part {proof[0]}",
                    code="data_layer.input_invalid",
                ) from error
            legacy_bodies[digest] = body
    # Every selection is read before the first check: bindings share an index's body, and a check
    # leaves the index open where a Host of this process keeps what it opens.
    named = [
        (*one, window)
        for one in kept
        if (window := _sealed_selection(root, log.read, *one)) is not None
    ]
    for binding_hash, files, _window in named:
        if check is None:
            raise DataError(
                f"the research input {binding_hash} names a market selection nothing verifies",
                code="data_layer.input_invalid",
            )
        folder_of = f"{blake3_filename(binding_hash)}/"
        check(
            binding_hash,
            {
                relative.removeprefix(folder_of): body
                for relative, body in files
                if relative.startswith(folder_of)
            },
        )
    for digest, path in legacy_bodies.items():
        _keep(root, log, INPUT, path.stat().st_size, digest, path, None)
    for binding_hash, files in kept:
        keep_binding(root, log, binding_hash, files, workspace=workspace, durable=False)
    for _hash, _files, window in named:
        _adopt_selection(log, workspace, window)
    log.flush()
    shutil.rmtree(carried, ignore_errors=True)
    return len(kept)


def _adopt_selection(log: HostLog, workspace: str, window: dict[str, Any]) -> None:
    """Record a carried binding's market selection on `log`, made by `workspace`, under the id
    the binding names, so its verified read finds it (`world_reads.market_selection_held`); its
    universe registered first, as a selection's is. A log that holds the id already keeps it."""
    selection = window["selection_id"]
    if log.read("SELECT 1 FROM selection WHERE selection_id = ?", (selection,)):
        return
    universe = window.get("universe")
    if universe is not None and not log.read(
        "SELECT 1 FROM definition WHERE family = 'universe' AND name = ? AND version = 1",
        (universe,),
    ):
        key = {"family": "universe", "name": universe, "version": 1}
        body = key | {"spec": {}, "status": "standard", "owner": "host", "text": UNIVERSE_TEXT}
        log.record(
            "definition.registered",
            ("definition", f"universe/{universe}"),
            key,
            text=json.dumps(body, sort_keys=True),
            node="host",
        )
    log.record(
        "selection.made",
        ("selection", selection),
        {name: window.get(name) for name in ("cutoff_us", "universe", "valid_from", "valid_to")}
        | {"spec": window.get("spec", {})},
        workspace=workspace,
        node="host",
    )


def members(
    root: Path,
    read: Any,
    binding_hash: str,
    holder: str | None = None,
    *,
    generation: Collection[str] | None = None,
    door: Path | None = None,
) -> list[tuple[str, Path]]:
    """A kept binding's files where `holder` (a workspace id) reads it (`_reading_place`, through
    `door` for a reader the log does not know), or in the pool `root` of a verified backup
    generation, whose file set `generation` names: each digest resolves only to a body that file
    set lists. Each relative path and the body holding its bytes, in path order."""
    place = None if generation is not None else _reading_place(read, binding_hash, holder, door)
    listed = _listed(root, read, binding_hash, place, generation=generation, door=door)
    return [(relative, body) for relative, _digest, body in listed]


@dataclass(frozen=True, slots=True)
class FrozenInput:
    """A research input as its own kept documents say it is, resolved once as its view is made and
    carried by the view's paths (`InputPath`)."""

    binding_hash: str
    known_us: int | None
    """The last moment it knows of, in microseconds: the earlier of its Panel's hour and the
    cutoff of its market selection; None where neither is said."""
    held_us: int | None
    """The cutoff of its market selection: what was in the workspace by then is in the input, also
    what came after its Panel. None where it was given no selection: its copy says what it holds."""
    copy_us: int | None
    """That cutoff where the selection was made of its copy, whose market values world then holds
    exactly; None where the input reads its own index or its own tables."""
    panel: Mapping[str, Any]
    """The document of the Panel it is sealed with; empty where that is gone."""
    workspace: str | None
    """The active workspace that holds it."""
    home: Path | None
    """That workspace's folder, as the log records it."""
    store: str | None
    """The digest its member list names its copy of the store by; None where it lists none."""

    @property
    def moment_us(self) -> int:
        """When its dated reads, and the clean-up of what they read, are as of.

        Raises:
            DataError: `world_reads.input_moment_unknown` where none is known: a copy is never
                read as of now.
        """
        if self.known_us is None:
            raise DataError(
                f"nothing here says when the research input {self.binding_hash} was frozen, so what"
                " was known then cannot be told from what came later: bring the input up to date"
                " and use its new version",
                code=MOMENT_UNKNOWN,
            )
        return self.known_us


class InputPath(Path):
    """A place in a research input's view, and every path made from it, with the input it is of.
    Sent to another process it is its name alone, and is resolved there."""

    frozen: FrozenInput

    @classmethod
    def of(cls, path: Path, frozen: FrozenInput) -> InputPath:
        """The path, carrying the input."""
        made = cls(path)
        made.frozen = frozen
        return made

    def with_segments(self, *segments: str | os.PathLike[str]) -> InputPath:
        """Each path made from this one carries the same input."""
        return InputPath.of(Path(*segments), self.frozen)

    def __reduce__(self) -> tuple[type[Path], tuple[str]]:
        """Its name."""
        return Path, (str(self),)


def frozen(
    root: Path, read: Any, binding_hash: str, holder: str | None, *, door: Path | None = None
) -> FrozenInput:
    """The research input `holder` reads as a binding, from the documents kept of it.

    Raises:
        DataError: `data_layer.input_missing` for a binding that is not kept here.
    """
    place = _reading_place(read, binding_hash, holder, door)
    manifest = _manifest_digest(read, binding_hash)
    if manifest is None:
        raise _not_kept(binding_hash)
    key = (str(root), manifest)
    if (sealed := _SEALED.get(key)) is None:
        copied = door if place not in (None, holder) else None
        sealed = _SEALED[key] = _sealed(root, read, binding_hash, manifest, place, copied)
    chosen, panel, store = sealed
    cutoffs = read(_CHOSEN, (chosen, holder, binding_hash))
    held = min((int(at) for at, _ in cutoffs), default=None)
    hours = [] if held is None else [held]
    if (hour := panel.get("knowledge_cutoff_at")) is not None:
        known = datetime.fromisoformat(hour)  # one without a zone is in UTC
        known = known if known.tzinfo is not None else known.replace(tzinfo=UTC)
        hours.append((known - _EPOCH) // timedelta(microseconds=1))
    owner = read("SELECT folder, status FROM workspace WHERE workspace_id = ?", (holder,))
    folder, status = owner[0] if owner else (None, None)
    return FrozenInput(
        binding_hash=binding_hash,
        known_us=min(hours, default=None),
        held_us=held,
        copy_us=next((int(at) for at, of_copy in cutoffs if of_copy), None),
        panel=panel,
        workspace=holder if status == "active" else None,
        home=Path(folder) if folder else None,
        store=store,
    )


def _not_kept(binding_hash: str) -> DataError:
    return DataError(
        f"the research input {binding_hash} is not kept", code="data_layer.input_missing"
    )


def _sealed(
    root: Path, read: Any, binding_hash: str, manifest: str, place: str | None, door: Path | None
) -> tuple[str | None, Mapping[str, Any], str | None]:
    """The market selection an input's own document names, the document of its Panel, and the
    digest of its copy of the store. Each document is proved in the stage under the slot its other
    readers prove it by, so none is hashed twice."""
    name = blake3_filename(binding_hash)

    def document(digest: str | None, slot: str, of: str | None) -> Any:
        body = _body(root, read, INPUT, digest, place, door=door) if digest else None
        if body is None:
            return None
        payload = _use_body(binding_hash, body, Path.read_bytes)
        if stage_digest((slot, of), payload, blake3_digest) != digest:
            raise DataError(
                f"a document of the research input {binding_hash} is not its kept bytes",
                code="data_layer.input_invalid",
            )
        return json.loads(payload)

    listed = document(manifest, "input-members", manifest)
    if listed is None:
        raise _not_kept(binding_hash)
    members = dict(listed)
    own = members.get(f"{name}/manifest.json")
    bundle = document(own, "input-binding", binding_hash) or {}
    panel: Any = None
    if (snapshot := bundle.get("panel_snapshot_hash")) is not None:
        relative = f"{_PANEL_MANIFESTS}/{blake3_filename(snapshot)}.json"
        kept = members.get(f"{name}/{relative}")
        panel = document(kept, "input-document", kept)
        cited = dict(bundle.get("files", ())).get(relative.removeprefix("source/"))
        if panel is None and cited is not None and _document(read, cited) is not None:
            panel = json.loads(arrays.read_packed(root, read, cited, packed_only=True).tobytes())
    store = members.get(f"{name}/source/market-data.duckdb")
    return bundle.get("market_selection_id"), panel or {}, store


_SEALED: BoundedMemo[tuple[str, str], tuple[str | None, Mapping[str, Any], str | None]] = (
    BoundedMemo(capacity=8, cache_id="data_layer.input_documents")
)
"""What the documents of the inputs last read say, by the data root and the digest of the
binding's member list, which names each document by its own digest: they never change."""


def moments(
    root: Path, read: Any, workspace: str | None = None
) -> list[tuple[str, str, int | None]]:
    """Each research input a workspace holds, or each of one workspace's: the workspace, the
    binding and its moment (`FrozenInput.known_us`); None where nothing kept of it says one."""
    found: list[tuple[str, str, int | None]] = []
    for holder, binding in read(_HELD, (workspace,)):
        try:
            at = frozen(root, read, str(binding), str(holder)).known_us
        except DataError:
            at = None
        found.append((str(holder), str(binding), at))
    return found


FACTORS_BUILT: Final = "feature.built"
FACTOR_PARTS_ENDED: Final = "feature.parts_ended"


def factors_unread(read: Any, moment_us: int, asked_us: int | None = None) -> tuple[str, ...]:
    """The builds of factor rows a research input of this moment does not read, and the ends of
    parts: those begun after it, or after an earlier one that is asked for. The builds of the run
    that made its Panel began at the Panel's hour and were told of when they were done, so an input
    takes a build by its beginning."""
    rows = read(
        "SELECT event_id FROM event WHERE type IN (?, ?)"
        " AND coalesce(attrs ->> 'began_us', occurred_us) > ?",
        (
            FACTORS_BUILT,
            FACTOR_PARTS_ENDED,
            moment_us if asked_us is None else min(asked_us, moment_us),
        ),
    )
    return tuple(str(event) for (event,) in rows)


_HELD: Final = """
SELECT DISTINCT r.root_id, a.content_digest FROM live_ref r JOIN artifact a USING (artifact_id)
WHERE r.root_kind = 'workspace' AND (?1 IS NULL OR r.root_id = ?1) AND a.type_id =
  (SELECT definition_id FROM definition_name
   WHERE family = 'artifact_type' AND name = 'research_input_binding')
ORDER BY 1, 2
"""


_CHOSEN: Final = (
    "SELECT cutoff_us, json_extract(spec, '$.binding_hash') IS NOT NULL FROM selection"
    " WHERE selection_id = ?1 OR workspace_id = ?2 AND json_extract(spec, '$.binding_hash') = ?3"
    " ORDER BY made_seq"
)
"""The cutoffs of the market selections an input was given: the one its document names, and the one
its workspace made of its copy."""
_EPOCH: Final = datetime.fromtimestamp(0, UTC)
MOMENT_UNKNOWN: Final = "world_reads.input_moment_unknown"


def _binding_document_digest(path: Path, binding_hash: str) -> str:
    """The binding document's digest through the trust record, read off one open file: the
    bytes it names are held in the stage under the slot `manifest_held` proves them by, so the
    stage's read-back of the binding it just kept hashes nothing again."""
    kept: list[bytes] = []
    with path.open("rb") as handle:
        digest = verified_file_digest(path, handle=handle, kept=kept)
    if kept:
        stage_digest(("input-binding", binding_hash), kept[-1], lambda _: digest)
    return digest


def manifest_held(root: Path, read: Any, binding_hash: str, payload: bytes) -> bool:
    """Prove a binding document against the immutable member seal in the log's relation."""
    digest = _manifest_digest(read, binding_hash)
    present = [
        place for _a, state, place in _bodies(read, INPUT, digest or "") if state == "present"
    ]
    body = next((b for p in present if (b := _body(root, read, INPUT, str(digest), p))), None)
    if body is None:
        return False
    listed = _use_body(binding_hash, body, Path.read_bytes)
    if stage_digest(("input-members", digest), listed, blake3_digest) != digest:
        return False
    wanted = f"{blake3_filename(binding_hash)}/manifest.json"
    actual = stage_digest(("input-binding", binding_hash), payload, blake3_digest)
    return [seal for name, seal in json.loads(listed) if name == wanted] == [actual]


def _manifest_digest(read: Any, binding_hash: str) -> str | None:
    """The digest of the manifest the binding's relation names, if the relation is known."""
    relation = read(
        "SELECT json_extract(shape, '$.manifest') FROM artifact WHERE content_digest = ?"
        " AND body_state <> 'collected' AND type_id = (SELECT definition_id FROM definition_name"
        " WHERE family = 'artifact_type' AND name = ?) ORDER BY produced_seq DESC LIMIT 1",
        (binding_hash, BINDING),
    )
    return str(relation[0][0]) if relation else None


def _listed(
    root: Path,
    read: Any,
    binding_hash: str,
    place: str | None = None,
    *,
    generation: Collection[str] | None = None,
    door: Path | None = None,
) -> list[tuple[str, str, Path]]:
    """A kept binding's manifest at `place` (None: the data root; a door, read through `door`
    when named), or in a verified generation's pool: each relative path, its digest and its body,
    in path order. A door's manifest lies in a person's folder: it is read only as the bytes its
    seal names, each path confined to its binding, before any member is looked up. A door a
    reader's folder carries (`door`) holds a member only as the bytes its digest names."""
    copied = door is not None and place is not None
    digest = _manifest_digest(read, binding_hash)
    held = {"generation": generation, "door": door}
    manifest = _body(root, read, INPUT, digest, place, **held) if digest else None
    if manifest is None:
        raise DataError(
            f"the research input {binding_hash} is not kept", code="data_layer.input_missing"
        )
    _cited_bodies(read, binding_hash, generation)
    payload = _use_body(binding_hash, manifest, Path.read_bytes)
    if place is not None and stage_digest(("input-members", digest), payload, blake3_digest) != (
        digest
    ):
        raise DataError(
            f"the research input {binding_hash} at its door is not its kept manifest",
            code="data_layer.input_invalid",
        )
    found = []
    for relative, digest in json.loads(payload):
        relative = _confined(str(relative)) if place is not None else relative
        body = _body(root, read, INPUT, digest, place, **held)
        if body is None:
            raise DataError(
                f"a file of the research input {binding_hash} is gone",
                code="data_layer.input_missing",
            )
        if copied and not _use_body(binding_hash, body, partial(_sealed_as, digest=str(digest))):
            raise DataError(
                f"a file of the research input {binding_hash} at its door is not its kept bytes",
                code="data_layer.input_invalid",
            )
        found.append((str(relative), str(digest), body))
    return found


def view(
    root: Path, read: Any, binding_hash: str, holder: str, *, door: Path | None = None
) -> InputPath:
    """The `research-inputs/` folder of the workspace `holder` names (its id on the log), where
    the binding reads as it was bound: each member linked at its relative path, its binding's
    folder made whole beside its place and renamed in, so a reader never sees a part of one. A
    copy's identities (its binding, its workspace) are read from this place, as from the old. A
    reader the log does not know reads a door's binding through the door its own folder carries
    (`door`), and its view is made there, never in another workspace's folder. The folder carries
    the input itself (`frozen`): its readers ask nothing of its documents again."""
    of = partial(InputPath.of, frozen=frozen(root, read, binding_hash, holder, door=door))
    place = _reading_place(read, binding_hash, holder, door)
    copied = door if place not in (None, holder) else None  # a reader's folder's door, verified
    door = (copied or _door(read, place)) if place is not None else None
    folder = (door or root) / VIEWS.parent / holder / VIEWS.name  # a door mirrors the root
    binding_name = blake3_filename(binding_hash)
    if copied is None and (folder / binding_name).is_dir():
        return of(folder)
    found = _listed(root, read, binding_hash, place, door=copied)
    if copied is not None:  # every path of the view inside the reader's folder, before any use
        for path in (folder / binding_name, *(folder / r for r, _d, _b in found)):
            _confine(copied, path)
        # A copied view is the binding only once each verified member is held there.
        if (folder / binding_name).is_dir():
            if _established(folder, binding_hash, found):
                return of(folder)
            shutil.rmtree(folder / binding_name)
    digests = {relative: digest for relative, digest, _held in found}
    folder.mkdir(parents=True, exist_ok=True)
    with staging_directory(folder) as staged:  # each reader's own: two threads may both make it
        for relative, _digest, body in found:
            target = staged / PurePosixPath(relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            _use_body(binding_hash, body, partial(_link, target))
        for shared in (p for p in staged.iterdir() if p.name != binding_name):  # pooled databases
            for relative, path in folder_files(shared):
                place = folder / shared.name / relative
                if place.exists():  # another binding placed it: the same bytes, or refused
                    if not _holds(place, path, digests[f"{shared.name}/{relative}"]):
                        raise DataError(
                            f"a pooled file of the research input {binding_hash} is not its kept"
                            " bytes",
                            code="data_layer.input_invalid",
                        )
                    continue
                place.parent.mkdir(parents=True, exist_ok=True)
                try:
                    replace_with_retry(
                        path, place, delays=DURABLE_REPLACE_DELAYS, settled=place.is_file
                    )
                except OSError:  # another reader placed the same body first
                    if not place.is_file():
                        raise
        (staged / binding_name).mkdir(parents=True, exist_ok=True)
        # A scanner that opens a fresh link by its name here holds the folder against its rename
        # (Windows refuses a folder whose member is open), for an instant: the shared retry waits
        # it out, and ends at once when another reader placed the same folder first.
        try:
            replace_with_retry(
                staged / binding_name,
                folder / binding_name,
                delays=DURABLE_REPLACE_DELAYS,
                settled=(folder / binding_name).is_dir,
            )
        except OSError:
            if not (folder / binding_name).is_dir():
                raise
    return of(folder)


def _established(folder: Path, binding_hash: str, found: list[tuple[str, str, Path]]) -> bool:
    """Whether the view in `folder` holds each verified member's bytes at its path (`_holds`),
    and its binding's folder holds no other file."""
    binding_name = blake3_filename(binding_hash)
    own = {relative for relative, _d, _b in found if relative.startswith(f"{binding_name}/")}
    try:
        present = {f"{binding_name}/{name}" for name, _ in folder_files(folder / binding_name)}
        return present == own and all(
            _use_body(binding_hash, b, partial(_holds, folder / r, digest=d)) for r, d, b in found
        )
    except OSError:
        return False


def _holds(path: Path, body: Path, digest: str) -> bool:
    """Whether `path` holds a verified member's bytes: its very body, or bytes its digest
    names."""
    return path.is_file() and (path.samefile(body) or sealed_file_holds(path, digest))


def _confine(door: Path, path: Path) -> None:
    """Refuse `path` by name unless it lies in the workspace folder that carries `door` with no
    link-like part that could lead out of it (`resolve_confined`), before anything there is
    read, removed or placed."""
    workspace = door.parent.parent
    try:
        resolve_confined(
            workspace, path.relative_to(workspace).as_posix(), reject_existing_hardlink=False
        )
    except (ValueError, WorkspaceSecurityError) as error:
        raise DataError(
            f"a research input view leaves its workspace: {path}", code="data_layer.input_invalid"
        ) from error


def folder_files(source: Path) -> Iterable[tuple[str, Path]]:
    """Every file under `source` by its relative POSIX path, refusing a link-like folder or file
    (`is_link_like`: a symbolic link, or a Windows junction or other reparse point) before the
    walk descends into it or reads it."""

    def refuse(error: OSError) -> None:
        raise error

    for parent, folders, names in os.walk(source, onerror=refuse):
        for name in folders:
            if is_link_like(Path(parent, name)):
                raise DataError(
                    "a research input folder is a link", code="data_layer.input_invalid"
                )
        for name in names:
            path = Path(parent, name)
            if is_link_like(path):
                raise DataError("a research input file is a link", code="data_layer.input_invalid")
            yield path.relative_to(source).as_posix(), path


def keep_file(root: Path, log: HostLog, kind: str, source: Path, digest: str) -> None:
    """Keep one file of a kind once by its bytes, in place before this returns."""
    _keep(root, log, kind, source.stat().st_size, digest, source, require_digest=True)
    log.flush()


def kept_file(read: Any, kind: str, digest: str) -> str:
    """The artifact whose body a kept file of these bytes is."""
    known = _known(read, kind, digest)
    if known is None or known[1] != "present":
        raise DataError("a kept file is no longer there", code="data_layer.input_missing")
    return known[0]


def let_go_file(log: HostLog, kind: str, digest: str, size: int) -> str:
    """The artifact a file of these bytes is, or one named for it whose body is not here."""
    known = _known(log.read, kind, digest)
    if known is not None:
        return known[0]
    artifact = uuid7()
    with log.unit():
        version = _type_version(log, kind, "blob")
        attrs = _profile(kind, version, digest, size)
        log.record("artifact.produced", ("artifact", artifact), attrs, node="host")
        log.record("artifact.collected", ("artifact", artifact), {})
    return artifact


def _profile(kind: str, version: int, digest: str, size: int) -> dict[str, Any]:
    """The attributes of a kept file's `artifact.produced`."""
    return {
        "type": kind,
        "type_version": version,
        "identity_kind": "content",
        "storage": "blob",
        "meaning": _MEANING[kind],
        "size_bytes": size,
        "content_digest": digest,
        "held": False,
    }


def _type_version(log: HostLog, name: str, storage: str) -> int:
    versions = log.read(
        "SELECT version FROM definition_current WHERE family = 'artifact_type' AND name = ?",
        (name,),
    )
    if versions:
        return int(versions[0][0])
    key = {"family": "artifact_type", "name": name, "version": 1}
    definition = key | {
        "spec": {"storage": storage, "table": None, "measures": [], "keep": "while_active"},
        "status": "standard",
        "owner": "host",
        "text": _MEANING[name],
    }
    log.record(
        "definition.registered",
        ("definition", "artifact_type/" + name),
        key,
        text=json.dumps(definition, sort_keys=True),
        node="host",
    )
    return 1


def _bodies(read: Any, kind: str, digest: str) -> list[tuple[str, str, str | None]]:
    """Each artifact of `kind` a digest names, newest first: its id, its body's state and its
    place (the workspace whose door holds it, or None for the data root's blobs/)."""
    rows = read(
        "SELECT artifact_id, body_state, json_extract(shape, '$.place') FROM artifact"
        " WHERE content_digest = ? AND type_id = (SELECT definition_id FROM definition_name"
        " WHERE family = 'artifact_type' AND name = ?) ORDER BY produced_seq DESC",
        (digest, kind),
    )
    return [(str(row[0]), str(row[1]), None if row[2] is None else str(row[2])) for row in rows]


def _known(read: Any, kind: str, digest: str, place: str | None = None) -> tuple[str, str] | None:
    """The newest artifact of `kind` a digest names at `place` (None: the data root)."""
    found = [(a, state) for a, state, held in _bodies(read, kind, digest) if held == place]
    return found[0] if found else None


def _door(read: Any, place: str) -> Path | None:
    """The door's folder in the workspace `place` names, as the log records its folder."""
    rows = read("SELECT folder FROM workspace WHERE workspace_id = ?", (place,))
    return Path(rows[0][0]) / DOOR if rows and rows[0][0] else None


def _path(
    root: Path, read: Any, artifact: str, place: str | None, door: Path | None = None
) -> Path | None:
    """Where an artifact's body lies: under the data root's blobs/, or its workspace's door (or
    `door`, a copy of it a reader's folder carries)."""
    if place is None:
        return root / "blobs" / artifact
    door = door or _door(read, place)
    return None if door is None else door / "blobs" / artifact


def housed_body(read: Any, artifact: str) -> Path | None:
    """The body a workspace's door holds for an artifact (`DOOR`), or None for any other: what
    the collector removes in place of blobs/<artifact_id>."""
    rows = read(
        "SELECT json_extract(shape, '$.place') FROM artifact WHERE artifact_id = ?", (artifact,)
    )
    return _path(Path(), read, artifact, str(rows[0][0])) if rows and rows[0][0] else None


def _body(
    root: Path,
    read: Any,
    kind: str,
    digest: str,
    place: str | None = None,
    *,
    generation: Collection[str] | None = None,
    door: Path | None = None,
) -> Path | None:
    if generation is not None:  # only a body the verified generation lists, wherever it lay
        held = [a for a, _s, _p in _bodies(read, kind, digest) if f"blobs/{a}" in generation]
        return root / "blobs" / held[0] if held else None
    known = _known(read, kind, digest, place)
    present = known is not None and known[1] == "present"
    target = _path(root, read, known[0], place, door) if known is not None and present else None
    if target is None:
        return None
    if door is not None and place is not None:  # a door a reader's folder carries: read inside it
        _confine(door, target)
    staged = _unplaced.get(target)
    if staged is not None and staged.is_file():
        return staged
    # A door lies in the person's folder: a body gone from it is not kept, never read past.
    return target if place is None or target.is_file() else None


def _settled_place(body: Path) -> Path:
    """Where a body found at `body` stands once its commit has run: `.<artifact_id>.<pid>.staging`
    moves to its artifact's name, and a body in its place stays."""
    staged = body.name.endswith(STAGED)
    return body.with_name(body.name[1:].split(".", 1)[0]) if staged else body


def use_kept_body[Used](body: Path, use: Callable[[Path], Used]) -> Used:
    """`use` on a kept body by the path it was found at. Until its commit, which may run on
    another thread at any moment, a body stands only under its staged name; then only in its
    settled place. So a staged name is used first and, once it is gone, the settled place; each
    place is tried once."""
    settled = _settled_place(body)
    try:
        return use(body)
    except FileNotFoundError:
        if settled == body or body.exists():  # gone, or `use` misses a file of its own
            raise
    return use(settled)


def _use_body[Used](binding_hash: str, body: Path, use: Callable[[Path], Used]) -> Used:
    """`use_kept_body` for a body `_body` found for the binding: the one way this module reads,
    opens, hashes or links one. A body gone from its places refuses the binding by name."""
    try:
        return use_kept_body(body, use)
    except FileNotFoundError as error:
        if body.exists() or _settled_place(body).exists():
            raise
        raise DataError(
            f"a file of the research input {binding_hash} is gone", code="data_layer.input_missing"
        ) from error


def _link(target: Path, body: Path) -> None:
    os.link(body, target)


def _sealed_as(body: Path, digest: str) -> bool:
    """Whether a body holds its digest's bytes; one that is not there is missing, not altered."""
    held = sealed_file_holds(body, digest)
    if not held and not body.exists():
        raise FileNotFoundError(body)
    return held


def _reading_place(
    read: Any, binding_hash: str, holder: str | None, door: Path | None = None
) -> str | None:
    """Where `holder` reads a binding: its own door when that keeps the binding's manifest (a
    workspace on another volume than the data root), else the data root. A reader the log does
    not know as a workspace (none, or a copy before its Host opens it) reads the data root while
    that keeps the binding, else the door whose manifest body it reaches: through `door`, the
    copy of a door its folder carries, when named. So does a known workspace whose own door does
    not keep it (a copy of a folder on another volume, opened by its Host) when `door` is named."""
    digest = _manifest_digest(read, binding_hash)
    places = [p for _a, state, p in _bodies(read, INPUT, digest or "") if state == "present"]
    if holder is not None and holder in places:
        return holder
    if None in places or (holder is not None and door is None and _door(read, holder)):
        return None
    doors = (place for place in places if place is not None)
    return next((p for p in doors if _body(Path(), read, INPUT, str(digest), p, door=door)), None)


def _keeping_place(root: Path, read: Any, workspace: str | None) -> str | None:
    """Where a bind for `workspace` keeps its bodies: that workspace's door when its folder is on
    another volume than the data root, where no link reaches, so the bodies are its own files
    under a second name; else, and with no workspace or no folder of it, the data root."""
    door = _door(read, workspace) if workspace is not None else None
    return workspace if door is not None and on_another_volume(door.parent.parent, root) else None


def on_another_volume(folder: Path, root: Path) -> bool:
    """Whether a workspace's folder is on another volume than the data root `root`, where no
    link reaches."""
    try:
        return folder.stat().st_dev != root.stat().st_dev
    except FileNotFoundError:  # a workspace recorded with no folder now
        return False


def _settle_door(read: Any, blobs: Path) -> None:
    """Each body a crash left staged in a door's blobs/: moved into place when its profile was
    committed, else removed, as `arrays.settle` does under the data root's blobs/. A body this
    process staged for a profile not yet committed (`_unplaced`) is no crash's: it stays."""
    names = sorted(os.listdir(blobs)) if blobs.is_dir() else []
    for staged in (blobs / n for n in names if n.startswith(".") and n.endswith(STAGED)):
        artifact = staged.name[1:].split(".", 1)[0]
        target = blobs / artifact
        if _unplaced.get(target) == staged:
            continue
        recorded = read(
            "SELECT 1 FROM artifact WHERE artifact_id = ? AND body_state = 'present'", (artifact,)
        )
        if recorded and not target.exists():
            publish_body(staged, target, synced=True)
        else:
            staged.unlink(missing_ok=True)


def _near(read: Any, kind: str, digest: str, source: Path, root: Path) -> Path:
    """An equal body already kept on `source`'s volume, to link from, so a volume holds one file
    record of it; else `source` itself."""
    volume = source.stat().st_dev
    for artifact, state, place in _bodies(read, kind, digest):
        body = _path(root, read, artifact, place) if state == "present" else None
        # A door whose workspace folder is gone holds no body to link from.
        if body is not None and body.is_file() and body.stat().st_dev == volume:
            return body
    return source


def _keep(
    root: Path,
    log: HostLog,
    kind: str,
    size: int,
    digest: str,
    source: Path,
    place: str | None = None,
    *,
    require_digest: bool = False,
    private: Sealed | None = None,
) -> str:
    """One body at `place`: the artifact its bytes already are there, or a new one placed on
    commit, under the data root's blobs/ or, at a workspace's door, linked from an equal body
    on that volume where one is kept."""
    with _writing:
        known = _known(log.read, kind, digest, place)
        if known is not None and known[1] == "present":
            return digest
        version = _type_version(log, kind, "blob")
        artifact = uuid7()
        target = _path(root, log.read, artifact, place)
        if target is None:
            raise DataError(f"the workspace {place} has no folder", code="data_layer.input_missing")
        if place is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
            if private is None:
                source = _near(log.read, kind, digest, source, root)
        _making[:] = [staged := _staged(target)]
        seal: str | Sealed = digest
        try:
            if private is not None:
                seal = _move_private_input(source, staged, private)
            else:
                try:
                    # A hard link shares the source's access. A flush needs a writable handle.
                    source.open("r+b", buffering=0).close()
                    os.link(source, staged)
                except OSError:  # A read-only source or unavailable link gets a writable copy.
                    if require_digest:
                        seal = stage_sealed_copy(source, staged)
                        if seal.digest != digest:
                            raise DataError(
                                f"Invalid kept body {digest}", code="data_layer.input_invalid"
                            ) from None
                    else:
                        stage_body_copy(source, staged)
                else:
                    sync_body(staged)
                    if require_digest and not sealed_file_holds(staged, digest):
                        raise DataError(
                            f"Invalid kept body {digest}", code="data_layer.input_invalid"
                        )
        except BaseException:
            staged.unlink(missing_ok=True)
            raise
        _unplaced[target] = staged
        _making.clear()
        attrs = _profile(kind, version, digest, size)
        attrs |= {"shape": {"place": place}} if place is not None else {}
        try:
            log.record(
                "artifact.produced",
                ("artifact", artifact),
                attrs,
                node="host",
                committed=lambda done: _settled(
                    target,
                    staged,
                    seal=seal,
                    committed=done,
                    carried=isinstance(seal, Sealed),
                ),
            )
        except BaseException:
            del _unplaced[target]
            raise
        return digest


def _check_private_input(path: Path, digest: str) -> Sealed:
    seal = seal_file(path)
    if seal.digest != digest:
        raise DataError(f"Invalid kept body {digest}", code="data_layer.input_invalid")
    return seal


def _move_private_input(source: Path, staged: Path, seal: Sealed) -> Sealed:
    """Carry the writer's exact private file to the admission's place on its volume."""
    if FileDigestTrust.stamp(source) != seal.stamp:
        seal = _check_private_input(source, seal.digest)
    try:
        replace_with_retry(source, staged)
    except OSError:
        copied = stage_sealed_copy(source, staged)
        if copied.digest != seal.digest:
            raise DataError(
                f"Invalid kept body {seal.digest}", code="data_layer.input_invalid"
            ) from None
        return copied
    stamp = FileDigestTrust.stamp(staged)
    if not stamp[1] or stamp[:4] != seal.stamp[:4]:
        return _check_private_input(staged, seal.digest)
    return Sealed(seal.digest, stamp)


def _refs(
    read: Any, binding_hash: str, document: Path, laid_out: Collection[str]
) -> dict[str, Any]:
    """What the kept binding document says the binding needs beside its own files: the documents
    it names and has no file of, which the log keeps, and the Panel parts it was bound to."""
    payload = json.loads(document.read_bytes())
    if not isinstance(payload, dict):
        return {}
    source = f"{blake3_filename(binding_hash)}/source/"
    named = [d for name, d in payload.get("files", ()) if f"{source}{name}" not in laid_out]
    cited = [digest for digest in dict.fromkeys(named) if _document(read, digest) is not None]
    return ({"documents": cited} if cited else {}) | _panel_refs(payload)


def _document(read: Any, digest: str) -> str | None:
    """The artifact of the document a digest names, while the log keeps its body."""
    known = arrays.profile(read, digest)
    held = known is not None and known["body_state"] == "present"
    return str(known["artifact_id"]) if known is not None and held else None


def _cited(read: Any, binding_hash: str) -> list[str]:
    """The digests of the documents a binding's relation names (`_refs`)."""
    rows = read(
        "SELECT json_extract(shape, '$.documents') FROM artifact WHERE content_digest = ?"
        " AND body_state <> 'collected' AND type_id = (SELECT definition_id FROM definition_name"
        " WHERE family = 'artifact_type' AND name = ?) ORDER BY produced_seq DESC LIMIT 1",
        (binding_hash, BINDING),
    )
    return [str(one) for one in json.loads(rows[0][0])] if rows and rows[0][0] else []


def _cited_bodies(
    read: Any, binding_hash: str, generation: Collection[str] | None = None
) -> list[str]:
    """The artifacts of the documents a binding names, each still kept, and in the verified
    `generation` where one is named; a document gone refuses the binding by name."""
    found = [_document(read, digest) for digest in _cited(read, binding_hash)]
    if None in found or (
        generation is not None and any(f"blobs/{one}" not in generation for one in found)
    ):
        raise DataError(
            f"a document of the research input {binding_hash} is gone",
            code="data_layer.input_missing",
        )
    return [one for one in found if one is not None]


def _panel_refs(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Project the admitted Panel dependencies from the kept binding document."""
    if "panel_parts" not in payload:
        return {}
    artifacts = []
    legacy = []
    for content, _metadata, _digest, artifact in payload["panel_parts"]:
        if artifact is None:
            legacy.append(content)
        else:
            artifacts.append(artifact)
    return {
        "panel_artifacts": artifacts,
        "legacy_panel_parts": legacy,
        "panel_source_workspace_id": payload["panel_source_workspace_id"],
    }


def carried_panel_artifacts(read: Callable[..., Any], workspace: str) -> tuple[str, ...]:
    """Return the local Data admissions named by the workspace's kept bindings."""
    rows = read(
        "SELECT DISTINCT p.value, a.body_state FROM live_ref l"
        " JOIN artifact b ON b.artifact_id = l.artifact_id"
        " JOIN json_each(b.shape, '$.panel_artifacts') p"
        " LEFT JOIN artifact a ON a.artifact_id = p.value"
        " WHERE l.root_kind = 'workspace' AND l.root_id = ? AND b.body_state <> 'collected'"
        " AND b.type_id = (SELECT definition_id FROM definition_name"
        " WHERE family = 'artifact_type' AND name = ?) ORDER BY p.value",
        (workspace, BINDING),
    )
    return tuple(dict.fromkeys(_kept_panel_artifact(read, key, state) for key, state in rows))


def _kept_panel_artifact(read: Callable[..., Any], artifact: str, state: str | None) -> str:
    if state == "present":
        return artifact
    reconciled = panel_reconciliation(read, artifact)
    if reconciled is None or not read(
        "SELECT 1 FROM artifact a JOIN definition_name d ON d.definition_id = a.type_id"
        " WHERE a.artifact_id = ? AND a.body_state = 'present' AND a.content_digest = ?"
        " AND d.family = 'artifact_type' AND d.name = ?",
        (reconciled.destination.artifact_id, reconciled.content_hash, PART_KIND),
    ):
        raise DataError(
            f"a kept binding has a missing Panel part {artifact}",
            code="data_layer.input_missing",
        )
    return reconciled.destination.artifact_id


def _relate(log: HostLog, binding_hash: str, manifest: str, panel_refs: dict[str, Any]) -> None:
    """The binding's relation, once: its 0.2.7 identity and its manifest's digest, with no body."""
    if _known(log.read, BINDING, binding_hash) is not None:
        return
    used = next(iter(_bodies(log.read, INPUT, manifest)), None)
    log.record(
        "artifact.produced",
        ("artifact", uuid7()),
        {
            "type": BINDING,
            "type_version": _type_version(log, BINDING, "none"),
            "identity_kind": "content",
            "storage": "none",
            "meaning": _MEANING[BINDING],
            "content_digest": binding_hash,
            "shape": {"manifest": manifest, **panel_refs},
            "used": [used[0]] if used else [],
            "held": False,
        },
        node="host",
    )


def _place(source: Path, target: Path, digest: str) -> None:
    """Link a retained member, or publish a durable staged copy. Keep an equal member."""
    if sealed_file_holds(target, digest):
        return
    try:
        os.link(source, target)
    except OSError:  # Cross-volume links and old incomplete targets need a staged copy.
        copy_body(source, target, equal_to_digest=digest)


def hold(
    root: Path,
    log: HostLog,
    binding_hash: str,
    workspace: str,
    *,
    legacy_panel_path: _LegacyPanelPath | None = None,
) -> None:
    """The workspace's hold on a kept binding, each once (`artifact.held`): its relation, its
    manifest, every member and every document it names, so no body of a binding a workspace names
    is collected."""
    relation = _known(log.read, BINDING, binding_hash)
    if relation is None:
        raise DataError("a kept binding has no relation", code="data_layer.input_missing")
    place = _reading_place(log.read, binding_hash, workspace)
    listed = _listed(root, log.read, binding_hash, place)
    digests = [_manifest_digest(log.read, binding_hash), *(digest for _r, digest, _b in listed)]
    artifacts = [relation[0]]
    artifacts += [found[0] for d in digests if d and (found := _known(log.read, INPUT, d, place))]
    artifacts += _cited_bodies(log.read, binding_hash)
    for source, proof in _legacy_panel_proofs(
        binding_hash, [(name, path) for name, _, path in listed]
    ):
        digest = proof[2]
        found = _known(log.read, INPUT, digest)
        if found is None or found[1] != "present":
            if legacy_panel_path is None:
                raise DataError(
                    f"No verifier for legacy Panel part {proof[0]}", code="data_layer.input_invalid"
                )
            body = legacy_panel_path(binding_hash, source, proof)
            _keep(root, log, INPUT, body.stat().st_size, digest, body, require_digest=True)
            found = _known(log.read, INPUT, digest)
            if found is None or found[1] != "present":
                raise DataError(
                    f"Missing kept legacy Panel part {proof[0]}", code="data_layer.input_missing"
                )
        artifacts.append(found[0])
    panel = log.read(
        "SELECT p.value, a.body_state FROM artifact binding,"
        " json_each(binding.shape, '$.panel_artifacts') p"
        " LEFT JOIN artifact a ON a.artifact_id = p.value WHERE binding.artifact_id = ?",
        (relation[0],),
    )
    artifacts.extend(_kept_panel_artifact(log.read, artifact, state) for artifact, state in panel)
    wanted = list(dict.fromkeys(artifacts))
    held = {
        str(row[0])
        for row in log.read(
            "SELECT artifact_id FROM live_ref WHERE root_kind = 'workspace' AND root_id = ?"
            " AND artifact_id IN (SELECT value FROM json_each(?))",
            (workspace, json.dumps(wanted)),
        )
    }
    log.record_set(
        [
            ("artifact.held", ("artifact", artifact), {}, workspace)
            for artifact in wanted
            if artifact not in held
        ]
    )


def drop_views(root: Path, read: Any) -> int:
    """Remove each view of a binding this root no longer keeps (its bodies collected), and each
    pooled database no binding left in that view lists: a view's links would keep the collected
    bytes. A view of a kept binding stays: on the data root, and in each workspace's door, where
    the binding is kept at that door. Returns the folders removed."""
    removed, bases = 0, [(root, None)]
    rows = read("SELECT workspace_id, folder FROM workspace WHERE folder IS NOT NULL")
    bases += [(Path(folder) / DOOR, str(workspace)) for workspace, folder in rows]
    places: list[tuple[Path, str | None]] = []
    for base, place in bases:
        views = base / VIEWS.parent
        for found in sorted(views.iterdir()) if views.is_dir() else []:
            if (found / VIEWS.name).is_dir():
                places.append((found / VIEWS.name, place))
    for holder, place in places:
        listed: set[str] = set()
        for folder in sorted(holder.iterdir()):
            binding_hash = blake3_from_filename(folder.name)
            if binding_hash is None:
                continue
            try:
                listed |= {rel for rel, _digest, _body in _listed(root, read, binding_hash, place)}
            except DataError:  # not kept there: its bodies collected
                shutil.rmtree(folder)
                removed += 1
        pooled = holder / "databases"
        for database in sorted(pooled.iterdir()) if pooled.is_dir() else []:
            names = {f"databases/{database.name}/{body.name}" for body in database.iterdir()}
            if not names & listed:
                shutil.rmtree(database)
                removed += 1
    return removed
