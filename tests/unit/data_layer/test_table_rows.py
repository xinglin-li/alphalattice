"""Rows written as a table's Parquet, up to what a table may take (data_layer.table_rows)."""

from __future__ import annotations

import pyarrow as pa
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import table_rows

TEST_SOURCE = "src/alphalattice/foundation/data_layer/table_rows.py"


@pytest.mark.proves("data_layer.a_files_rows_are_written_up_to_a_tables_size")
def test_every_batch_is_written_until_the_table_is_too_large(tmp_path):
    batch = pa.record_batch({"x": [1.0, 2.0], "y": ["a", None]})
    three = iter([batch] * 3)
    to = tmp_path / "rows.parquet"
    assert table_rows.write(lambda: next(three, None), batch.schema, to, 10**6) == 6
    assert table_rows.read(to).equals(pa.Table.from_batches([batch] * 3))
    with pytest.raises(DataError, match="its 2 columns; name fewer columns or fewer") as refused:
        table_rows.write(lambda: batch, batch.schema, to, 10)
    assert refused.value.failure.code == "table.too_large"


@pytest.mark.proves("data_layer.a_files_rows_are_written_up_to_a_tables_size")
def test_a_tables_size_is_its_whole_files(tmp_path):
    """What is written as it closes counts too."""
    batch = pa.record_batch({f"column_{at}": [1.0] for at in range(50)})
    to = tmp_path / "rows.parquet"
    one = iter([batch])
    table_rows.write(lambda: next(one, None), batch.schema, to, 10**6)
    whole, one = to.stat().st_size, iter([batch])
    with pytest.raises(DataError) as refused:
        table_rows.write(lambda: next(one, None), batch.schema, to, whole - 1)
    assert refused.value.failure.code == "table.too_large"
