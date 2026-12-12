"""A Panel's seal is the digest of its canonical Arrow stream, whatever reads feed it."""

from __future__ import annotations

import numpy as np
import pyarrow as pa
import pytest

from alphalattice.foundation.data_layer import panel_catalog

TEST_SOURCE = "src/alphalattice/foundation/data_layer/panel_catalog.py"

SEALED = ("blake3:4a69150f92e9ad309c5b0233fc9a88a02d6b3461ba5f15e7def5abe0091f31c8", 284816, 10007)
"""The fixed table's digest, stream bytes and rows, as the seal before its C-buffered form wrote
them: a stored Panel's digest stays what it was."""


def _fixed_table() -> pa.Table:
    """Ten thousand rows over each column kind a Panel stores, with nulls in every column; each
    value is exact on every platform, as a math library's last bit is not."""
    index = np.arange(10_007)

    def every(step: int) -> np.ndarray:
        return (index % step) == 0

    return pa.table(
        {
            "session": pa.array((index // 50).astype("datetime64[D]"), pa.date32()),
            "listing": pa.array([f"L{i % 50:03d}" for i in range(len(index))], mask=every(13)),
            "value": pa.array((index % 97) * 0.25 - 3.0, mask=every(7)),
            "count": pa.array(index % 11, pa.int64(), mask=every(5)),
            "held": pa.array(index % 3 == 0, mask=every(17)),
        }
    )


@pytest.mark.parametrize("read_rows", [1_000, 4_096, 65_536])
@pytest.mark.proves("data_layer.a_panel_seal_is_its_canonical_stream_at_any_read_size")
def test_a_panel_seal_is_the_same_digest_at_any_read_size(read_rows):
    """Reads of any size, fewer or more rows than a canonical batch, seal to the digest a
    stored Panel already carries."""
    rows = _fixed_table()
    assert panel_catalog._stream_seal(rows.schema, rows.to_reader(read_rows)) == SEALED


@pytest.mark.proves("data_layer.a_panel_seal_is_its_canonical_stream_at_any_read_size")
def test_an_admitted_table_seals_to_the_digest_its_verification_reads():
    """The admission seal of a whole table, whatever its chunks, is the stored digest."""
    rows = _fixed_table()
    rechunked = pa.Table.from_batches(rows.to_batches(max_chunksize=3_001), rows.schema)
    assert panel_catalog._array_seal(rechunked) == SEALED[:2]
