"""A table's content hash, read from its logical values in memory."""

from __future__ import annotations

import numpy as np
import pyarrow as pa
import pytest

from alphalattice.capabilities.domain_contracts import arrow_identity, bounded_memo
from alphalattice.kernel.identity import blake3_digest

TEST_SOURCE = "src/alphalattice/capabilities/domain_contracts/arrow_identity.py"
MASK = pa.array([True, False, True, False]).buffers()[1]


def _with_bytes_under_nulls(kind: pa.DataType, cells: bytes, offsets: bytes = b"") -> pa.Array:
    """Four cells, the second and fourth null, over exactly the buffers given."""
    buffers = [MASK, pa.py_buffer(offsets), pa.py_buffer(cells)] if offsets else None
    return pa.Array.from_buffers(kind, 4, buffers or [MASK, pa.py_buffer(cells)])


ROWS = pa.table(
    {
        "x": pa.array(range(10)),
        "s": pa.array([str(i) if i % 3 else None for i in range(10)]),
        "t": pa.array([None] * 10, pa.timestamp("us")),
        "b": pa.array([True, None] * 5),
        "d": pa.array(["a", "b"] * 5).dictionary_encode(),
    }
)
INTS = np.array([1, 2, 3, 4], "<i8").tobytes(), np.array([1, 99, 3, -7], "<i8").tobytes()
TEXT = np.array([0, 2, 2, 4, 4], "<i4").tobytes(), np.array([0, 2, 5, 7, 9], "<i4").tobytes()
# form: two tables with equal rows, read as two exporters or layouts give them
EQUAL = {
    "integers, other bytes under nulls": (
        pa.table({"x": _with_bytes_under_nulls(pa.int64(), INTS[0])}),
        pa.table({"x": _with_bytes_under_nulls(pa.int64(), INTS[1])}),
    ),
    "text, other bytes under nulls": (
        pa.table({"s": _with_bytes_under_nulls(pa.string(), b"abcd", TEXT[0])}),
        pa.table({"s": _with_bytes_under_nulls(pa.string(), b"abXYZcdQQ", TEXT[1])}),
    ),
    "two batch layouts": (ROWS, pa.Table.from_batches(ROWS.to_batches(max_chunksize=3))),
    "a slice and its copy": (
        ROWS.slice(2, 5),
        pa.Table.from_pylist(ROWS.slice(2, 5).to_pylist(), schema=ROWS.schema),
    ),
}
DIFFERENT = {
    "a null against a zero": (pa.table({"x": [0, None]}), pa.table({"x": [0, 0]})),
    "one value": (pa.table({"x": [1, 2]}), pa.table({"x": [1, 3]})),
    "the column's name": (pa.table({"x": [1]}), pa.table({"y": [1]})),
}

FORMS = [*EQUAL, *DIFFERENT]


@pytest.mark.proves("domain_contracts.arrow_content_hash_reads_logical_values")
@pytest.mark.parametrize("form", FORMS, ids=FORMS)
def test_a_table_hashes_its_rows_never_the_bytes_they_lie_in(form, monkeypatch):
    """Equal rows hash equal whatever an exporter left under a null or how the rows are batched."""
    left, right = EQUAL.get(form) or DIFFERENT[form]
    hashed = arrow_identity.arrow_table_content_hash
    assert (hashed(left) == hashed(right)) is (form in EQUAL)
    if form == "two batch layouts":
        with right.to_reader(max_chunksize=2) as reader:
            assert hashed(reader, row_count=len(right)) == hashed(left)
        with (
            right.to_reader(max_chunksize=2) as reader,
            pytest.raises(ValueError, match="do not cover the claimed row count"),
        ):
            hashed(reader, row_count=len(right) - 1)
        hashes = []
        values = list(range(2048))
        table = pa.table({"x": values})
        batches = pa.Table.from_batches(table.to_batches(max_chunksize=512))

        def observed(wire):
            if len(wire) >= 4096:
                hashes.append(bytes(wire))
            return blake3_digest(wire)

        monkeypatch.setattr(bounded_memo, "blake3_digest", observed, raising=False)
        with bounded_memo.stage_digests():
            first = hashed(table)
            mints = len(hashes)
            assert mints > 0
            assert hashed(batches) == first
            assert len(hashes) == mints
            values[100] = -1
            assert hashed(pa.table({"x": values})) != first
            assert len(hashes) == mints + 1
            canonical = arrow_identity.canonical_hash_with_values
            column_digest = canonical({"axis": "x"}, key="values", column=table["x"])
            mints = len(hashes)
            assert canonical({"axis": "x"}, key="values", column=batches["x"]) == column_digest
            assert len(hashes) == mints
