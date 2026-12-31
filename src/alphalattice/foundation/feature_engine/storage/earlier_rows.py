"""The factor rows an earlier release kept in a workspace's own store, and what told of them.

Each question is one statement, so a long list costs no more of them than a short one; rows come a
catalog part and year at a time, and no more than that is held. A backup of those releases held the
receipts alone: a table such a store lacks reads as an empty one."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from typing import Any, Final

import pyarrow as pa

from alphalattice.foundation.feature_engine.storage.lake_values import READ_ROWS, in_runs
from alphalattice.foundation.market_data_ops.storage.world import world_listing
from alphalattice.kernel import storage

TABLES: Final = (
    "feature_daily_current",
    "feature_daily_revision",
    "feature_catalog_current",
    "feature_input_cutoff_set",
    "feature_ineligibility_run",
    "feature_materialization_receipt",
)
REASON: Final = "factor_id, reason, first_session, last_session"
_ROWS: Final = "feature_daily_current"
_NONE: Final = {
    "feature_ineligibility_run": "(SELECT '' AS listing_id, '' AS catalog_hash, '' AS factor_id,"
    " '' AS reason, DATE '1970-01-01' AS first_session, DATE '1970-01-01' AS last_session"
    " WHERE false)",
    "feature_input_cutoff_set": "(SELECT '' AS cutoff_set_hash, '' AS input_cutoffs_json"
    " WHERE false)",
}
"""What a table a backup left out reads as."""


class EarlierRows:
    """What a store of an earlier release says of the installed catalog's parts."""

    def __init__(self, store: Any, parts: Mapping[str, Sequence[str]]) -> None:
        """`parts`: the factors of each part."""
        self._store, self._parts = store, parts
        self._named = ", ".join(f"'{part}'" for part in parts)
        (names,) = storage.first(
            store.execute(
                "SELECT list(table_name) FROM duckdb_tables() WHERE schema_name = 'main'"
                " AND database_name = current_database()"
                " AND table_name IN (SELECT unnest(?::VARCHAR[]))",
                [list(TABLES)],
            )
        )
        self._tables = frozenset(names or ())

    def __bool__(self) -> bool:
        """Whether the store has any of the tables; one of a workspace never built has none."""
        return bool(self._tables)

    def _table(self, name: str) -> str:
        return name if name in self._tables else _NONE[name]

    def receipts(self) -> pa.Table:
        """The receipts as a build's (`RECEIPTS`), but for their cutoff sets, and their hour."""
        runs = self._table("feature_ineligibility_run")
        return self._store.sql(
            "SELECT r.catalog_hash AS part, r.listing_id, r.range_start AS first_session,"
            " r.range_end AS last_session, r.receipt_hash, r.raw_input_hash, r.action_set_hash,"
            " r.market_reference_revision, r.idempotency_key, r.coverage_summary_json AS coverage,"
            " NULL::VARCHAR[] AS factor_ids, coalesce((SELECT list({'factor_id': i.factor_id,"
            " 'reason': i.reason, 'first_session': i.first_session, 'last_session': i.last_session}"
            f" ORDER BY i.factor_id, i.first_session) FROM {runs} i"
            " WHERE i.listing_id = r.listing_id AND i.catalog_hash = r.catalog_hash"
            " AND i.first_session <= r.range_end AND i.last_session >= r.range_start), [])"
            " AS ineligible, epoch_us(r.observed_at) AS began"
            " FROM feature_materialization_receipt r"
            f" WHERE r.work_status = 'COMPLETED' AND r.catalog_hash IN ({self._named})"
        ).to_arrow_table()

    def cutoffs(self) -> pa.Table:
        """The text of each cutoff set."""
        return self._store.sql(
            "SELECT cutoff_set_hash, input_cutoffs_json"
            f" FROM {self._table('feature_input_cutoff_set')}"
        ).to_arrow_table()

    def reasons(self) -> pa.Table:
        """Why a factor had no value: each run of sessions of a listing and part."""
        return self._store.sql(
            f"SELECT listing_id, catalog_hash AS part, {REASON}"
            f" FROM {self._table('feature_ineligibility_run')}"
            f" WHERE catalog_hash IN ({self._named})"
        ).to_arrow_table()

    def kept(self, *, values: bool = True) -> Iterator[tuple[str, int, pa.Table]]:
        """Every row as it stands, or what names it alone."""
        return self._by_year("d.row_hash, d.cutoff_set_hash", "", values=values)

    def built(self) -> Iterator[tuple[str, int, pa.Table]]:
        """The rows, each with the receipt it was worked out under and the hour of it: the newest
        that read what the row names, of those that wrote its day."""
        return self._by_year(
            "r.receipt_hash AS input_digest, d.row_hash, d.cutoff_set_hash,"
            " epoch_us(r.observed_at) AS began",
            " JOIN feature_materialization_receipt r"
            " ON r.listing_id = d.listing_id AND r.catalog_hash = d.catalog_hash"
            " AND d.session_date BETWEEN r.range_start AND r.range_end"
            " AND r.work_status = 'COMPLETED' WHERE true"
            " QUALIFY row_number() OVER (PARTITION BY d.catalog_hash, d.listing_id, d.session_date"
            " ORDER BY r.raw_input_hash = d.raw_input_hash DESC, r.observed_at DESC,"
            " r.receipt_hash) = 1",
        )

    def _by_year(
        self, told: str, chosen: str, *, values: bool = True
    ) -> Iterator[tuple[str, int, pa.Table]]:
        if _ROWS not in self._tables:
            return
        parts = self._parts if values else {}
        factors = dict.fromkeys(name for names in parts.values() for name in names)
        read = "".join(f', d."{name}"' for name in factors)
        rows = self._store.sql(
            f"SELECT d.catalog_hash || ' ' || year(d.session_date) AS place, d.listing_id,"
            f" d.session_date, {told}{read} FROM (FROM {_ROWS} WHERE catalog_hash IN"
            f" ({self._named})) d{chosen} ORDER BY place"
        )
        with rows.to_arrow_reader(READ_ROWS) as reader:
            for place, found in in_runs(reader, "place"):
                part, _, year = place.partition(" ")
                others = factors.keys() - set(parts.get(part, ()))
                yield part, int(year), _named(found.drop_columns(["place", *others]))


def _named(rows: pa.Table) -> pa.Table:
    """The rows with the world's id of each listing."""
    known = rows["listing_id"].combine_chunks().dictionary_encode()
    names = known.dictionary.to_numpy(zero_copy_only=False)
    ids = pa.array(map(world_listing, names), pa.string()).take(known.indices)
    return rows.set_column(rows.column_names.index("listing_id"), "listing_id", ids)


__all__ = ["REASON", "TABLES", "EarlierRows"]
