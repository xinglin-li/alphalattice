"""A workspace's factor rows, read from the lake as its choices name them.

`reading` opens one consistent look at the catalog, in the Host on its own session and in any other
process on the catalog attached read-only. `ValueRows.relation` is then one query of a catalog's
rows for the listings asked, each under the workspace's own id: a catalog of one part reads that
part's rows, and a layered one has a row where every part of it holds one. A research input reads
what its workspace read when it was frozen; one an earlier release froze, from its own file. A part
no build wrote yet, and rows of a catalog that is installed no more, answer nothing.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Sequence
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any, Final

import pyarrow as pa

from alphalattice.control.workspace_runtime.database import table_columns
from alphalattice.foundation.data_layer import inputs
from alphalattice.foundation.data_layer.factor_view import Part
from alphalattice.foundation.data_layer.history_runtime import catalog_session, log_reader
from alphalattice.foundation.data_layer.store import CHOICES, feature_table
from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer
from alphalattice.foundation.feature_engine.storage import earlier_inputs, lake_values
from alphalattice.foundation.feature_engine.storage.earlier_rows import ROWS, EarlierRows
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.world import world_listing
from alphalattice.kernel import storage

_NAMES: Final = "feature_listing_names"
"""A question's listings: each `named` by the workspace, and its `world` id."""
_CUTOFFS: Final = "feature_cutoff_texts"
"""The text of each cutoff set a question's rows name."""
_DERIVED: Final = "SELECT table_name FROM duckdb_tables() WHERE database_name = 'lake'"


class ValueRows:
    """One look at a workspace's factor rows."""

    def __init__(
        self,
        cursor: Any,
        workspace: str,
        layer: FeatureCatalogLayer,
        *,
        root: Path,
        read: Any,
        later: Collection[str] = (),
    ) -> None:
        """Take a cursor on the lake inside a transaction, the installed catalog's layer, the
        data root with its log's read (`HostLog.read`), and the builds that came after the moment
        the choices are read as of, where one is given."""
        self.cursor = cursor
        self.workspace = workspace
        self._layer, self._root, self._read = layer, root, read
        self._absent = (*lake_values.unrecorded(cursor, read), *later)
        self._made = frozenset(cursor.execute(_DERIVED).fetchnumpy()["table_name"].tolist())

    def any(self) -> bool:
        """Whether the workspace reads any factor row at all."""
        found = self.cursor.execute(
            f"SELECT 1 FROM lake.derived.{CHOICES} WHERE workspace_id = ? LIMIT 1",
            [self.workspace],
        )
        return storage.first(found) is not None

    def outside(self, listings: Sequence[str]) -> bool:
        """Whether the workspace reads a row of a part the installed catalog does not hold."""
        held = ", ".join(f"'{part}'" for part in self._layer.part_hashes)
        found = self.cursor.execute(
            f"SELECT 1 FROM lake.derived.{CHOICES} WHERE workspace_id = ?"
            f" AND replaced_by IS NULL AND recipe_key NOT IN ({held})"
            " AND listing_id::VARCHAR IN (SELECT unnest(?)) LIMIT 1",
            [self.workspace, list(listings)],
        )
        return storage.first(found) is not None

    def relation(
        self,
        catalog_hash: str,
        listings: Sequence[str],
        within: tuple[date, date],
        factors: Sequence[str] = (),
        *,
        row_hash: bool = False,
        cutoffs: bool = False,
        build: bool = False,
    ) -> str | None:
        """The query of a catalog's rows of these listings in a span of sessions, both ends in it.

        Args:
            catalog_hash: The installed catalog or one of its parts.
            listings: The workspace's ids of the listings.
            within: The first and the last session.
            factors: The factors to read; with none, and neither of the two below, the choices
                alone are read.
            row_hash: Also the hash of a row's values: of a layered catalog its parts' hashes, the
                base first, which `layered_row_hash` makes one of.
            cutoffs: Also the text of a row's input cutoffs; of one part's rows only.
            build: Also the build that chose a row, by its event; of one part's rows only.

        Returns:
            A query without parameters: `listing_id`, `session_date`, `input_digest` and what was
            asked. None when a part has no row yet.

        Raises:
            ValueError: The catalog is not installed, or a layered one's cutoffs or builds are
                asked.
        """
        parts = self._parts(catalog_hash)
        if len(parts) > 1 and (cutoffs or build):
            raise ValueError("a layered catalog's cutoffs and builds are its parts'")
        if not listings or not {feature_table(part) for part, _ in parts} <= self._made:
            return None
        self._name(listings)
        wanted, rows = set(factors), []
        for part, axis in parts:
            held = [name for name in axis if name in wanted]
            beside = ["row_hash"] if row_hash else []
            beside += ["cutoff_set_hash", "receipt"] if cutoffs else []
            rows.append(self._part(part, [*beside, *held], within))
        named = f"JOIN {_NAMES} n ON n.world::UUID = p0.listing_id"
        joined = "".join(
            f" JOIN ({query}) p{at} USING (listing_id, session_date)"
            for at, query in enumerate(rows[1:], start=1)
        )
        digests, hashes = (
            " || '|' || ".join(f"p{at}.{name}" for at in range(len(rows)))
            for name in ("input_digest", "row_hash")
        )
        columns = ["n.named AS listing_id", "p0.session_date", f"{digests} AS input_digest"]
        if row_hash:
            columns.append(f"{hashes} AS row_hash")
        if cutoffs:
            self._register_cutoffs(rows[0])
            columns.append("t.input_cutoffs_json")
            joined += f" JOIN {_CUTOFFS} t ON t.cutoff_set_hash = p0.cutoff_set_hash"
        if build:
            columns.append("p0.build")
        columns += [f'"{name}"' for name in factors]
        return f"SELECT {', '.join(columns)} FROM ({rows[0]}) p0 {named}{joined}"

    def _parts(self, catalog_hash: str) -> list[tuple[str, tuple[str, ...]]]:
        layer = self._layer
        if catalog_hash == layer.catalog.binding.catalog_hash:
            return [(one.binding.catalog_hash, tuple(one.factor_ids)) for one in layer.parts]
        if catalog_hash in layer.part_hashes:
            return [(catalog_hash, tuple(layer.part(catalog_hash).factor_ids))]
        raise ValueError("feature.catalog_binding_mismatch")

    def asked(self) -> tuple[Part, ...]:
        """The rows of every listing the workspace reads of each installed part, for a statement
        in another process (`factor_view`), the base first; not a part it reads no row of."""
        chosen = {
            part.binding.catalog_hash: self._standing(part.binding.catalog_hash, ())
            for part in self._layer.parts
            if feature_table(part.binding.catalog_hash) in self._made
        }
        if not chosen:
            return ()
        any_row = " UNION ALL ".join(
            f"(SELECT '{name}' AS part FROM ({rows}) LIMIT 1)" for name, rows in chosen.items()
        )
        read = set(self.cursor.execute(any_row).fetchnumpy()["part"])
        return tuple(
            Part(tuple(part.factor_ids), chosen[name], self._standing(name, tuple(part.factor_ids)))
            for part in self._layer.parts
            if (name := part.binding.catalog_hash) in read
        )

    def of_parts(
        self, parts: Iterable[str], listings: Sequence[str], within: tuple[date, date]
    ) -> str | None:
        """The query of the choices alone of several installed parts, as `relation` gives one's:
        `part`, `listing_id`, `session_date` and `build`; None when none of them has a row yet."""
        rows = [
            f"SELECT '{part}' AS part, * FROM ({self._part(part, (), within)})"
            for part in parts
            if feature_table(part) in self._made and part in self._layer.part_hashes
        ]
        if not listings or not rows:
            return None
        self._name(listings)
        return (
            "SELECT p.part, n.named AS listing_id, p.session_date, p.build"
            f" FROM ({' UNION ALL '.join(rows)}) p"
            f" JOIN {_NAMES} n ON n.world::UUID = p.listing_id"
        )

    def _name(self, listings: Sequence[str]) -> None:
        """Lay the workspace's ids of these listings beside the world's, for the next query."""
        ids = list(dict.fromkeys(listings))
        self.cursor.register(
            _NAMES, pa.table({"world": [world_listing(one) for one in ids], "named": ids})
        )

    def _part(self, part: str, columns: Sequence[str], within: tuple[date, date]) -> str:
        query = self._standing(part, columns, within)
        return f"{query} AND c.listing_id IN (SELECT world::UUID FROM {_NAMES})"

    def _standing(
        self, part: str, columns: Sequence[str], within: tuple[date, date] | None = None
    ) -> str:
        query = lake_values.standing(part, columns, self._absent, within=within)
        for value in (self.workspace, part):
            query = query.replace("?", f"'{value}'", 1)
        return query

    def _register_cutoffs(self, rows: str) -> None:
        """The texts of the cutoff sets these rows name, from the receipts of the builds that
        wrote them: listings share their sessions' sets, so few bodies hold them all."""
        wanted = self.cursor.sql(
            f"SELECT cutoff_set_hash, any_value(receipt) AS receipt FROM ({rows}) GROUP BY ALL"
        ).to_arrow_table()
        texts = lake_values.cutoff_texts(self._root, self._read, wanted)
        self.cursor.register(_CUTOFFS, texts)


class InputRows(ValueRows):
    """One look at the rows a research input an earlier release froze keeps in its own file
    (`earlier_inputs`), by the questions a workspace's are asked."""

    def __init__(self, store: Any, layer: FeatureCatalogLayer) -> None:
        """Take a connection to the input's file inside a transaction, and the installed
        catalog's layer: a part whose factors the file has no column of has no row in it."""
        self.cursor, self._layer = store, layer
        parts = {one.binding.catalog_hash: tuple(one.factor_ids) for one in layer.parts}
        self._rows = EarlierRows(store, parts)
        there = {name for name, _ in table_columns(store, ROWS)}
        self._made = frozenset(feature_table(one) for one in parts if there.issuperset(parts[one]))

    def _part(self, part: str, columns: Sequence[str], within: tuple[date, date]) -> str:
        return self._rows.asked(part, columns, within, names=_NAMES)

    def _register_cutoffs(self, rows: str) -> None:
        self.cursor.register(_CUTOFFS, self._rows.cutoffs())


def _later(database: Path, read: Any, by_us: int | None) -> tuple[str, ...]:
    """The builds a read does not count: of a research input's copy those begun after its moment,
    or after an earlier one that is asked for, else those told of after the moment asked for."""
    if (of := world_reads.frozen(database)) is not None:
        return inputs.factors_unread(read, of.moment_us, by_us)
    return () if by_us is None else lake_values.told_after(read, by_us)


@contextmanager
def reading(
    database: Path, layer: FeatureCatalogLayer, *, by_us: int | None = None
) -> Iterator[ValueRows | None]:
    """A look at the factor rows of the workspace in `database`, as it read them at a moment where
    one is given, and of a research input's copy never later than its own; None while the machine
    keeps no catalog, no build of any workspace wrote one, or the log does not know the
    workspace."""
    database = world_reads.placed(database)
    if earlier_inputs.holds(database, world_reads.frozen(database)):
        with earlier_inputs.opened(database) as store:
            yield InputRows(store, layer)
        return
    workspace = world_reads.workspace(database)
    with log_reader() as (root, read), catalog_session() as cursor:
        if (
            workspace is None
            or cursor is None
            or storage.first(cursor.execute(f"{_DERIVED} AND table_name = ?", [CHOICES])) is None
        ):
            yield None
            return
        with storage.transaction(cursor) as snapshot:
            snapshot.discard()  # a read: it ends in ROLLBACK
            later = _later(database, read, by_us)
            yield ValueRows(cursor, workspace, layer, root=root, read=read, later=later)


__all__ = ["InputRows", "ValueRows", "reading"]
