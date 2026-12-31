"""The JSON documents of a workspace's stores, brought from its folder onto the log: each body
once under its digest, under the name its file had and, where it is looked for by what it is
about, under that name too (`named_files`).

A store whose place is kept itself reads the log from then on. A frozen input names its documents
by their digests and keeps the files it was bound with, so nothing of one is touched.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from itertools import batched, zip_longest
from pathlib import Path
from typing import Final

import pyarrow as pa

from alphalattice.foundation.data_layer import arrays, kept_files
from alphalattice.foundation.data_layer.array_uses import DOCUMENT
from alphalattice.foundation.data_layer.named_files import about_name
from alphalattice.foundation.data_layer.store_move import (
    Digest,
    MovedFamily,
    Moving,
    beside,
    digest,
    documents,
)

TOGETHER: Final = 64
"""How many documents are compared at a time: their bodies stand side by side in memory."""
_ROWS: Final = pa.schema([(name, pa.string()) for name in ("name", "also", "digest")])
_BODIES: Final = pa.schema([("name", pa.string()), ("also", pa.string()), ("body", pa.binary())])

type _Laid = Iterator[tuple[str | None, ...]]


@dataclass(frozen=True, slots=True)
class DocumentStore:
    """One store of documents in a workspace."""

    place: Path
    """Its folder in the workspace."""
    about: Mapping[str, str | None]
    """Its categories, and the field each one's documents are looked for by, if any."""
    first_stands: frozenset[str] = frozenset()
    """The categories whose names are not the identity of what they name: the first one written
    stands, and another is no fault."""


@dataclass(frozen=True, slots=True)
class MovedDocuments:
    """The stores whose documents move together."""

    name: str
    stores: tuple[DocumentStore, ...]

    @property
    def folders(self) -> tuple[str, ...]:
        """The workspace's folders they leave."""
        return tuple((one.place / each).as_posix() for one in self.stores for each in one.about)

    def family(self) -> MovedFamily:
        """The family they move in, folders alone."""
        steps = self.carry, self.proof, self.take
        return MovedFamily(self.name, self.folders, *steps, on_log=True)

    def _old(self, moving: Moving) -> Iterator[tuple[str, str | None, bytes]]:
        """Each document in the folder, its name, its second name where it has one, and its bytes;
        then each store's place, which says that its files are on the log. Where the first stands,
        as after an older backup is restored beside the log, one the log has is not asked for."""
        log = moving.port().log
        for store in self.stores:
            for category, field in store.about.items():
                folder = (store.place / category).as_posix()
                for path, body in documents(moving.home, folder):
                    name = f"{folder}/{path.name}"
                    if category in store.first_stands and kept_files.digest_of(
                        log.read, moving.workspace_id, name
                    ):
                        continue
                    also = None if field is None else about_name(name, str(json.loads(body)[field]))
                    yield name, also, body
        for store in self.stores:
            yield store.place.as_posix(), None, json.dumps({"store": store.place.name}).encode()

    def _laid(self, moving: Moving) -> _Laid:
        """What was laid down: each name, its second name, and the digest of its kept body."""
        yield from zip(*moving.kept(self.name).to_pydict().values(), strict=True)

    def carry(self, moving: Moving) -> None:
        """Keep each body on the log, held by the workspace and named by nobody, and lay down its
        names. The bodies are written here since none may be while the lake's writer is held, as it
        is when the take is rehearsed."""
        root, log, whose = moving.port().root, moving.port().log, moving.workspace_id
        rows = []
        for name, also, body in self._old(moving):
            kept = arrays.keep_packed(root, log, body, use=DOCUMENT, workspace=whose, durable=False)
            rows.append((name, also, kept))
        log.flush()
        moving.keep(self.name, _table(rows, _ROWS))

    def proof(self, moving: Moving) -> Iterator[tuple[Digest, Digest]]:
        """The folder's documents, their names and bytes, and those laid down, as the log gives
        each body back by its digest."""
        root, log = moving.port().root, moving.port().log
        now = (
            (name, also, kept_files.document(root, log.read, str(kept)))
            for name, also, kept in self._laid(moving)
        )
        parts = batched(self._old(moving), TOGETHER), batched(now, TOGETHER)
        for old, new in zip_longest(*parts, fillvalue=()):
            with beside(old=_table(old, _BODIES), new=_table(new, _BODIES)) as both:
                yield digest(both, "SELECT * FROM old"), digest(both, "SELECT * FROM new")

    def take(self, moving: Moving) -> None:
        """Name each in the workspace. One the log has already is the same bytes: a name is its
        document's identity. A stop leaves the folder's documents alone in use, and none of these
        named."""
        log, whose = moving.port().log, moving.workspace_id
        with log.unit():
            for name, also, kept in self._laid(moving):
                held = kept_files.digest_of(log.read, whose, str(name))
                if held not in {None, kept}:
                    raise ValueError(f"the log keeps another document as {name}")
                names = [str(one) for one in (name, also) if one is not None]
                kept_files.adopt(log, whose, names, str(kept))


def _table(rows: Iterable[tuple[object, ...]], schema: pa.Schema) -> pa.Table:
    named = [dict(zip(schema.names, row, strict=True)) for row in rows]
    return pa.Table.from_pylist(named, schema=schema)


__all__ = ["DocumentStore", "MovedDocuments"]
