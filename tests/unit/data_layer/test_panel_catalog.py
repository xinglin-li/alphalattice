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


UNCUT = ("blake3:021b21a94ed7c3672badfea8f8c02d2235820d74d6a5a66a68e8deefb5353cb4", 1685400, 70001)
"""The null-free table's digest, stream bytes and rows fed as one chunk: the canonical seal, as
the seal wrote it before every feed reached it."""


def _null_free_table() -> pa.Table:
    """Seventy thousand rows whose text column holds no null and values of uneven length, so a
    canonical batch's values seldom end on the stream's padding boundary."""
    index = np.arange(70_001)
    return pa.table(
        {
            "session": pa.array((index // 50).astype("datetime64[D]"), pa.date32()),
            "listing": pa.array([f"L{i % 997:04d}-{'x' * (i % 5)}" for i in range(len(index))]),
            "value": pa.array((index % 97) * 0.25 - 3.0),
        }
    )


def _own(rows: pa.Table) -> pa.RecordBatch:
    """The rows in buffers of their own, as a reader hands over each read (a slice is a view)."""
    return rows.take(pa.array(np.arange(rows.num_rows))).combine_chunks().to_batches()[0]


def _uneven(rows: pa.Table) -> list[pa.RecordBatch]:
    """The rows fed in cuts of repeating, uneven sizes, each its own buffers."""
    cuts, at, fed = (1, 4_095, 3, 2_000, 3_901, 65_536), 0, []
    while at < rows.num_rows:
        for cut in cuts:
            if at < rows.num_rows:
                fed.append(_own(rows.slice(at, cut)))
                at += cut
    return fed


def _hidden_under_a_null(rows: pa.Table, row: int) -> pa.Table:
    """The rows with `row`'s text null, its span left holding other bytes, as a reader may hand
    it."""
    values = rows.column(1).to_pylist()
    values[row] = "ZZ-hidden"
    text = pa.array(values)
    valid = np.ones(rows.num_rows, dtype=bool)
    valid[row] = False
    bits = pa.array(valid).buffers()[1]
    hidden = pa.Array.from_buffers(text.type, len(text), [bits, *text.buffers()[1:]], 1)
    return rows.set_column(1, rows.field(1), hidden)


@pytest.mark.parametrize(
    "feed", ["4096", "1000", "uneven", "own buffers per read", "hidden bytes under a null"]
)
@pytest.mark.proves("data_layer.a_panel_seal_is_its_canonical_stream_at_any_read_size")
def test_a_text_column_without_nulls_seals_as_one_chunk_whatever_feeds_it(feed):
    """requirement: a null-free text column's seal is its one-chunk digest under any feed."""
    rows = _null_free_table()
    if feed == "hidden bytes under a null":  # the row after an unaligned batch: its bytes unseen
        hidden = _hidden_under_a_null(rows, 4_096)
        text = [
            None if row == 4_096 else value for row, value in enumerate(rows["listing"].to_pylist())
        ]
        cleared = rows.set_column(1, rows.field(1), pa.array(text))  # the null's span empty
        assert panel_catalog._stream_seal(rows.schema, hidden.to_batches()) == (
            panel_catalog._stream_seal(rows.schema, cleared.to_batches())
        )
        return
    batches = {
        "4096": lambda: rows.to_batches(max_chunksize=4_096),
        "1000": lambda: rows.to_batches(max_chunksize=1_000),
        "uneven": lambda: _uneven(rows),
        "own buffers per read": lambda: [  # as a database reader hands them over
            _own(rows.slice(at, 65_536)) for at in range(0, rows.num_rows, 65_536)
        ],
    }[feed]()
    assert panel_catalog._stream_seal(rows.schema, batches) == UNCUT


@pytest.mark.proves("data_layer.a_panel_seal_is_its_canonical_stream_at_any_read_size")
def test_a_table_seals_as_a_digest_stored_from_its_cuts_and_never_as_another():
    """requirement: a table's earlier cut seal is accepted as stored; any other digest is not."""
    rows = pa.Table.from_batches(_uneven(_null_free_table()))
    earlier = panel_catalog._feed_cut_seal(rows.schema, rows.to_batches(max_chunksize=65_536))
    assert earlier[0] != UNCUT[0]
    assert panel_catalog._array_seal_as(rows, earlier[0]) == earlier[:2]
    assert panel_catalog._array_seal_as(rows, UNCUT[0]) == UNCUT[:2]
    assert panel_catalog._array_seal_as(rows, SEALED[0]) == UNCUT[:2]  # refused by its reader


@pytest.mark.proves("data_layer.a_panel_seal_is_its_canonical_stream_at_any_read_size")
def test_a_seal_carries_at_most_two_batches_however_many_rows_follow_empty():
    """requirement: empty rows fed behind an unaligned batch never pile up in the seal."""
    rows = _null_free_table().slice(0, 4_097)
    one = {n: rows.column(n).combine_chunks().slice(0, 1) for n in ("session", "value")}
    empty = pa.table(
        {**{n: pa.concat_arrays([one[n]] * 100) for n in one}, "listing": pa.array([""] * 100)}
    ).select(rows.schema.names)

    def peak(reads: int) -> int:
        """The most Arrow memory the seal holds over `reads` reads of 100 empty rows."""
        before, high = pa.total_allocated_bytes(), [0]

        def feed():
            yield _own(rows)
            for _ in range(reads):
                high[0] = max(high[0], pa.total_allocated_bytes())
                yield _own(empty)

        panel_catalog._stream_seal(rows.schema, feed())
        return high[0] - before

    assert peak(1_500) - peak(500) < 1024 * 1024  # two canonical batches, not 100,000 more rows


@pytest.mark.proves("data_layer.a_panel_seal_is_its_canonical_stream_at_any_read_size")
def test_the_lookahead_copies_only_the_rows_it_reads():
    """requirement: a batch owed no bytes copies nothing; one owed a few masks only its rows."""
    text = [None if row % 7 == 0 else f"listing-{row:06d}" * 4 for row in range(4_096)]
    following = pa.chunked_array([pa.array(text)])
    pool = pa.default_memory_pool()

    def copied(limit: int) -> tuple[bytes, int]:
        before = pool.total_bytes_allocated()
        return panel_catalog._following_bytes(
            following, limit
        ), pool.total_bytes_allocated() - before

    assert copied(0) == (b"", 0)
    found, cost = copied(3)
    assert found == b"lis" and cost < following.nbytes // 64  # the leading rows, not the batch


@pytest.mark.proves("data_layer.a_panel_seal_is_its_canonical_stream_at_any_read_size")
def test_an_empty_feed_seals_as_no_rows():
    """requirement: an input with no rows seals to the same digest fed nothing or an empty batch."""
    rows = _null_free_table().slice(0, 0)
    assert panel_catalog._stream_seal(rows.schema, rows.to_batches()) == panel_catalog._stream_seal(
        rows.schema, []
    )


@pytest.mark.proves("data_layer.a_panel_seal_is_its_canonical_stream_at_any_read_size")
def test_an_admitted_table_seals_to_the_digest_its_verification_reads():
    """The admission seal of a whole table, whatever its chunks, is the stored digest."""
    rows = _fixed_table()
    rechunked = pa.Table.from_batches(rows.to_batches(max_chunksize=3_001), rows.schema)
    assert panel_catalog._array_seal(rechunked) == SEALED[:2]
