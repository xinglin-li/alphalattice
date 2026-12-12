"""Canonical content hashes of Arrow columns and tables, bit for bit ``canonical_hash``.

``canonical_hash`` states an identity as the tagged BLAKE3 digest of one canonical JSON
document. When the document's bulk is the rows of an Arrow table or the
values of one column, building those rows as Python objects and encoding them
one value at a time is where a verification spends its time. The functions
here emit the same document -- the same bytes, proved by the parity test --
from the Arrow columns directly, and hand anything they cannot encode exactly
to the general encoder rather than approximating it.

The rules reproduced are those of the canonical encoder
(``json.JSONEncoder(sort_keys=True, separators=(",", ":"), default=str)``
over ``Table.to_pylist()`` values): object keys sorted, no whitespace, ints
as decimal integers, booleans as ``true``/``false``, nulls as ``null``,
floats as ``float.__repr__`` with ``NaN``/``Infinity``/``-Infinity`` for the
non-finite values, strings ASCII-escaped, and dates as ``str(date)``. Any
other column type, and any string the fast path cannot quote verbatim, is
encoded by the general encoder itself.

``canonical_hash_with_rows`` hashes one payload whose one large member is a
table's rows as objects, ``canonical_hash_with_row_lists`` one whose rows are
positional lists in column order; ``canonical_hash_with_values`` one whose
large member is a column's values; ``canonical_row_hashes`` hashes every row
of a table on its own, for a store that seals and re-verifies one identity per
row.

``arrow_table_content_hash`` is no canonical document's hash: it names a table's
logical content (each column's validity and valid values in row order), so equal
rows hash equal whatever their batch layout or the bytes an exporter leaves under
a null slot.
"""

from __future__ import annotations

import struct
from collections.abc import Callable, Iterable, Mapping, Sequence
from itertools import accumulate, pairwise
from json.encoder import encode_basestring_ascii
from typing import Literal

import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.capabilities.domain_contracts.bounded_memo import (
    StageBlake3,
    stage_blake3_digest,
    stage_blake3_slice_digests,
    stage_canonical_digest,
)
from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.kernel.identity import (
    canonical_hash,
    canonical_json,
    change_xxh3_128_hex,
    identity_blake3,
    integrity_blake3,
    tagged_blake3,
    tagged_identity_blake3_values,
)

_PLAIN_ASCII = r"^[\x20\x21\x23-\x5b\x5d-\x7e]*$"
"""Printable ASCII without the double quote and the backslash: the strings the
canonical encoder emits verbatim between two quotes."""
_PLAIN_UTF8 = r'^[^\x00-\x1f"\\]*$'


def _quoted(strings: pa.Array) -> pa.Array:
    """JSON string literals of a string array whose members are all plain ASCII."""

    return pc.binary_join_element_wise('"', strings, '"', "")


def _rewrite_float_text(
    text: pa.Array, mask: pa.Array, rewrite: Callable[[pa.Array], pa.Array]
) -> pa.Array:
    if not pc.any(mask).as_py():
        return text
    return pc.replace_with_mask(text, mask, rewrite(pc.filter(text, mask)))


def _small_float_text(text: pa.Array) -> pa.Array:
    """Put Arrow's two extra fixed-point decades into scientific notation."""
    text = pc.replace_substring_regex(text, r"^(-?)0\.00000([1-9])([0-9]*)$", r"\1\2.\3e-06")
    text = pc.replace_substring_regex(text, r"^(-?)0\.0000([1-9])([0-9]*)$", r"\1\2.\3e-05")
    text = pc.replace_substring_regex(text, r"\.e-", "e-")
    return pc.replace_substring_regex(text, r"e-([789])$", r"e-0\1")


def _large_float_text(text: pa.Array) -> pa.Array:
    """Expand exponents 10 through 15 without rounding the shortest decimal."""
    # At exponent 10 at most six more digits fit in a binary64's 17-digit
    # decimal representation. Six places suffice throughout this range.
    fixed = pc.cast(pc.cast(text, pa.decimal128(22, 6)), pa.string())
    return pc.replace_substring_regex(fixed, r"(\.[0-9]*?)0+$", r"\1")


def _integral_float_text(text: pa.Array) -> pa.Array:
    return pc.binary_join_element_wise(pc.replace_substring_regex(text, r"\.$", ""), ".0", "")


def _nonfinite_float_text(text: pa.Array) -> pa.Array:
    return pc.replace_substring(pc.replace_substring(text, "inf", "Infinity"), "nan", "NaN")


def float64_json_values(values: pa.Array) -> pa.Array:
    """Encode a non-null binary64 column with the canonical JSON float spelling.

    Arrow and CPython choose the nearest shortest round-tripping decimal,
    preferring an even last digit on a tie. Adjust the decimal point, exponent
    spelling and special values to the Python JSON wire using Arrow kernels.
    """
    text = pc.cast(values, pa.string())
    magnitude = pc.abs(values)
    small = pc.and_(pc.greater_equal(magnitude, 1e-9), pc.less(magnitude, 1e-4))
    large = pc.and_(pc.greater_equal(magnitude, 1e10), pc.less(magnitude, 1e16))
    integral = pc.and_(pc.less(magnitude, 1e16), pc.equal(values, pc.trunc(values)))
    text = _rewrite_float_text(text, small, _small_float_text)
    text = _rewrite_float_text(text, large, _large_float_text)
    text = _rewrite_float_text(text, integral, _integral_float_text)
    return _rewrite_float_text(text, pc.invert(pc.is_finite(values)), _nonfinite_float_text)


def _cell_json(column: pa.ChunkedArray, *, ensure_ascii: bool = True) -> pa.Array | None:
    """The JSON text of every cell of one column, ``null`` for nulls; None if unsupported."""

    array = column.combine_chunks()
    kind = array.type
    if pa.types.is_boolean(kind):
        cells = pc.if_else(array, "true", "false")
    elif pa.types.is_integer(kind):
        cells = pc.cast(array, pa.string())
    elif kind == pa.float64() and not ensure_ascii and not array.null_count:
        cells = float64_json_values(array)
    elif pa.types.is_floating(kind):
        # ``float.__repr__`` per value is the floor, and no value pays more: a
        # null or non-finite value is written over its placeholder by mask
        # (null stays null, then ``null``) rather than dispatched one by one.
        finite = pc.fill_null(pc.is_finite(array), False)
        if array.null_count == 0 and pc.all(finite).as_py():
            cells = pa.array(list(map(float.__repr__, array.to_pylist())), pa.string())
        else:
            shown = pc.if_else(finite, array, pa.scalar(0.0, kind)).to_pylist()
            special = pc.if_else(
                pc.is_nan(array),
                "NaN",
                pc.if_else(pc.greater(array, 0), "Infinity", "-Infinity"),
            )
            cells = pc.if_else(
                finite, pa.array(list(map(float.__repr__, shown)), pa.string()), special
            )
    elif pa.types.is_string(kind) or pa.types.is_large_string(kind):
        text = pc.cast(array, pa.string()) if pa.types.is_large_string(kind) else array
        plain = pc.match_substring_regex(text, _PLAIN_ASCII if ensure_ascii else _PLAIN_UTF8)
        if pc.all(pc.fill_null(plain, True)).as_py():
            cells = _quoted(text)
        elif ensure_ascii:
            cells = pa.array(
                [
                    None if value is None else encode_basestring_ascii(value)
                    for value in text.to_pylist()
                ],
                pa.string(),
            )
        else:
            dictionary = pc.dictionary_encode(text)
            values = pa.array(
                [
                    canonical_json(value, ensure_ascii=False)
                    for value in dictionary.dictionary.to_numpy(zero_copy_only=False)
                ],
                pa.string(),
            )
            cells = pc.take(values, dictionary.indices)
    elif pa.types.is_date(kind):
        cells = _quoted(_iso_dates(array))
    elif kind == pa.timestamp("us") and not ensure_ascii:
        cells = _quoted(pc.replace_substring_regex(pc.cast(array, pa.string()), r"\.000000$", ""))
    else:
        return None
    return pc.fill_null(cells, "null")


def _iso_dates(dates: pa.Array) -> pa.Array:
    """``str(date)`` of every date: ``%04d-%02d-%02d``, from the calendar fields.

    Assembled from ``year``/``month``/``day`` rather than ``strftime``, which
    formats one element at a time and costs more than the rest of the row.
    """

    def padded(values: pa.Array, width: int) -> pa.Array:
        return pc.utf8_lpad(pc.cast(values, pa.string()), width, "0")

    year = padded(pc.year(dates), 4)
    month = padded(pc.month(dates), 2)
    day = padded(pc.day(dates), 2)
    return pc.binary_join_element_wise(year, "-", month, "-", day, "")


def _joined(rows: pa.Array, *, encoding: str = "ascii") -> bytes:
    """All rows concatenated with ``,`` between them."""

    if len(rows) == 0:
        return b""
    offsets = pa.array([0, len(rows)], pa.int32())
    whole = pc.binary_join(pa.ListArray.from_arrays(offsets, rows), ",")
    return str(whole[0].as_py()).encode(encoding)


def _chunked(column: pa.Array | pa.ChunkedArray) -> pa.ChunkedArray:
    return column if isinstance(column, pa.ChunkedArray) else pa.chunked_array([column])


def utf8_value_hashes(column: pa.Array | pa.ChunkedArray) -> list[str | None]:
    """Apply the kernel digest to each UTF-8 byte range, retaining null slots."""
    large = pa.types.is_large_string(column.type)
    assert large or pa.types.is_string(column.type)
    offset_type: Literal["q", "i"] = "q" if large else "i"
    digests: list[str | None] = []
    for chunk in _chunked(column).chunks:
        if len(chunk) == 0:
            continue
        validity, positions, body = chunk.buffers()
        assert positions is not None
        first, last = chunk.offset, chunk.offset + len(chunk)
        bounds = memoryview(positions).cast(offset_type)[first : last + 1].tolist()
        data = memoryview(body if body is not None else b"")
        if validity is None or chunk.null_count == 0:
            digests.extend(stage_blake3_slice_digests(data, list(pairwise(bounds))))
            continue
        mask = memoryview(validity).cast("B")
        kept = [bool(mask[i >> 3] & (1 << (i & 7))) for i in range(first, last)]
        # Only valid slots are hashed, as one batch; a null slot's bytes are never read.
        hashed = iter(
            stage_blake3_slice_digests(
                data, [(bounds[i], bounds[i + 1]) for i, valid in enumerate(kept) if valid]
            )
        )
        digests.extend(next(hashed) if valid else None for valid in kept)
    return digests


def _values_json(column: pa.ChunkedArray) -> bytes | None:
    """``[v,v,...]``: the column's values as one JSON list; None if the type is unsupported."""

    cells = _cell_json(column)
    if cells is None:
        return None
    return b"[" + _joined(cells) + b"]"


def _row_objects(table: pa.Table) -> pa.Array | None:
    """``{...}`` per row: each row as a sorted-key object; None if any column is unsupported."""

    names = list(table.schema.names)
    if not names or len(set(names)) != len(names):
        return None
    parts: list[object] = []
    for position, name in enumerate(sorted(names)):
        cells = _cell_json(table.column(name))
        if cells is None:
            return None
        parts.append(("{" if position == 0 else ",") + encode_basestring_ascii(name) + ":")
        parts.append(cells)
    parts.append("}")
    return pc.binary_join_element_wise(*parts, "")


def _rows_json(table: pa.Table) -> bytes | None:
    """``[{...},{...}]``: every row as a sorted-key object; None if any column is unsupported."""

    rows = _row_objects(table)
    if rows is None:
        return None
    return b"[" + _joined(rows) + b"]"


def _row_lists(table: pa.Table, *, ensure_ascii: bool = True) -> pa.Array | None:
    """``[...]`` per row: each row as a list of its cells in column order; None if unsupported.

    The document the canonical encoder writes for a row given as a tuple or
    list (``["2024-06-25","LISTING","hash"]``) rather than as an object; the
    positional shape a store uses when it seals one identity per row and
    then hashes the sequence of those identities.
    """

    if not table.schema.names:
        return None
    parts: list[object] = []
    for position, name in enumerate(table.schema.names):
        cells = _cell_json(table.column(name), ensure_ascii=ensure_ascii)
        if cells is None:
            return None
        parts.append("[" if position == 0 else ",")
        parts.append(cells)
    parts.append("]")
    return pc.binary_join_element_wise(*parts, "")


def _row_lists_json(table: pa.Table) -> bytes | None:
    """``[[...],[...]]``: every row as a positional list; None if any column is unsupported."""

    rows = _row_lists(table)
    if rows is None:
        return None
    return b"[" + _joined(rows) + b"]"


def canonical_utf8_row_list_wire(table: pa.Table, *, ensure_ascii: bool = False) -> bytes:
    """A canonical UTF-8 JSON list of positional rows from supported Arrow columns."""
    rows = _row_lists(table, ensure_ascii=ensure_ascii)
    if rows is None:
        raise ValueError("arrow_identity.column_has_no_utf8_row_encoder")
    return b"[" + _joined(rows, encoding="utf-8") + b"]"


def canonical_utf8_row_list_wires(table: pa.Table, counts: Sequence[int]) -> list[bytes]:
    """`canonical_utf8_row_list_wire` of each consecutive group of ``counts`` rows, from one
    encoding pass over the whole table."""
    rows = _row_lists(table, ensure_ascii=False)
    if rows is None:
        raise ValueError("arrow_identity.column_has_no_utf8_row_encoder")
    offsets = pa.array(np.concatenate(([0], np.cumsum(counts, dtype=np.int64))), pa.int32())
    joined = pc.binary_join(pa.ListArray.from_arrays(offsets, rows), ",")
    _, ends, data = joined.buffers()
    bounds: npt.NDArray[np.int32] = np.frombuffer(ends, np.int32)[
        joined.offset : joined.offset + len(joined) + 1
    ]
    text = data.to_pybytes() if data is not None else b""
    return [
        b"[" + text[start:end] + b"]"
        for start, end in zip(bounds[:-1].tolist(), bounds[1:].tolist(), strict=True)
    ]


def _document(payload: Mapping[str, object], key: str, encoded: bytes) -> bytes:
    """The canonical object of ``payload`` with ``encoded`` in place of member ``key``."""

    members = {**payload, key: None}
    if any(not isinstance(name, str) for name in members):
        raise ValueError("arrow_identity.member_names_must_be_strings")
    pieces = []
    for name in sorted(members):
        value = encoded if name == key else canonical_json(payload[name]).encode("utf-8")
        pieces.append(encode_basestring_ascii(name).encode("utf-8") + b":" + value)
    return b"{" + b",".join(pieces) + b"}"


def canonical_hash_with_rows(payload: Mapping[str, object], *, key: str, table: pa.Table) -> str:
    """``canonical_hash({**payload, key: table.to_pylist()})``, from the columns.

    ``key`` names the member that carries the table's rows (a list of one
    object per row, keys sorted); the other members of ``payload`` are encoded
    by the canonical encoder as always.
    """
    if key in payload:
        raise ValueError("arrow_identity.rows_member_already_present")
    encoded = _rows_json(table)
    if encoded is None:
        general: str = canonical_hash({**payload, key: table.to_pylist()})
        return general
    return tagged_blake3(identity_blake3(_document(payload, key, encoded)))


def canonical_hash_with_row_lists(
    payload: Mapping[str, object], *, key: str, table: pa.Table
) -> str:
    """``canonical_hash({**payload, key: [tuple(row) for row in rows]})``, from the columns.

    ``key`` names the member that carries the table's rows as positional lists
    in column order (the encoder writes a tuple and a list the same way); the
    other members of ``payload`` are encoded by the canonical encoder as
    always.
    """
    if key in payload:
        raise ValueError("arrow_identity.rows_member_already_present")
    encoded = _row_lists_json(table)
    if encoded is None:
        general: str = canonical_hash(
            {**payload, key: [tuple(row.values()) for row in table.to_pylist()]}
        )
        return general
    return tagged_blake3(identity_blake3(_document(payload, key, encoded)))


def canonical_hash_with_values(
    payload: Mapping[str, object], *, key: str, column: pa.Array | pa.ChunkedArray
) -> str:
    """``canonical_hash({**payload, key: column.to_pylist()})``, from the column.

    ``key`` names the member that carries the column's values as a list.
    """
    if key in payload:
        raise ValueError("arrow_identity.values_member_already_present")
    chunked = _chunked(column)
    encoded = _values_json(chunked)
    if encoded is None:
        return stage_canonical_digest({**payload, key: chunked.to_pylist()})
    return stage_blake3_digest(_document(payload, key, encoded))


def canonical_row_hashes(table: pa.Table) -> list[str]:
    """``[canonical_hash(row) for row in table.to_pylist()]``, from the columns.

    One identity per row, each the hash of that row as a sorted-key object;
    the rows of a table with a column the fast path cannot encode go through
    the general encoder one by one, as before.
    """
    rows = _row_objects(table)
    if rows is None:
        with span("materialize", "canonical_python_rows"):
            materialized = table.to_pylist()
        return [canonical_hash(row) for row in materialized]
    _, offsets, body = rows.buffers()
    assert rows.null_count == 0 and offsets is not None
    bounds = memoryview(offsets).cast("i")[rows.offset : rows.offset + len(rows) + 1]
    data = memoryview(body if body is not None else b"")
    return tagged_identity_blake3_values(data[start:end] for start, end in pairwise(bounds))


def canonical_value_group_items(column: pa.ChunkedArray, lengths: Sequence[int]) -> pa.Array:
    """Encode the comma-separated canonical JSON items of each consecutive group."""
    offsets = tuple(accumulate(lengths, initial=0))
    if offsets[-1] != len(column):
        raise ValueError("Arrow group lengths do not cover the column")
    cells = _cell_json(column)
    if cells is None:
        raise ValueError("Arrow group column has no canonical value encoder")
    return pc.binary_join(pa.ListArray.from_arrays(pa.array(offsets, type=pa.int32()), cells), ",")


def _ipc_table_buffer(table: pa.Table) -> pa.Buffer:
    with pa.BufferOutputStream() as stream:
        with pa.ipc.new_stream(stream, table.schema) as writer:
            writer.write_table(table.combine_chunks())
        return stream.getvalue()


def arrow_ipc_table_digest(table: pa.Table) -> str:
    """The persisted Factor target digest of the original Arrow IPC stream."""
    return tagged_blake3(integrity_blake3(memoryview(_ipc_table_buffer(table))))


def arrow_ipc_table_change_hash(table: pa.Table) -> str:
    """The original local change digest of an already ordered Arrow table."""
    return change_xxh3_128_hex(memoryview(_ipc_table_buffer(table)))


def arrow_table_content_hash(
    table: pa.Table | pa.RecordBatchReader, *, row_count: int | None = None
) -> str:
    """A table's logical content: each field's name, type and nullability, then each column's
    validity and its valid values in row order, never a buffer's bytes as they lie.

    Equal rows hash equal whatever their batch layout, slice offsets, padding or the bytes under a
    null slot, which an exporter need not clear. Fixed-width values hash their little-endian
    bytes with every null slot zeroed, booleans one byte each, text and binary their lengths and
    bytes, and a dictionary its decoded values; a nested type is refused by name.
    A reader hashes those same values batch by batch with its claimed row count.
    """
    if isinstance(table, pa.Table):
        batches: Iterable[pa.Table | pa.RecordBatch] = (table,)
        row_count = len(table)
    else:
        batches = table
        if row_count is None:
            raise ValueError("Arrow stream content requires its claimed row count")
    schema = table.schema
    columns = [(StageBlake3(), StageBlake3(), StageBlake3()) for _ in schema]
    seen = 0
    for batch in batches:
        if batch.schema != schema:
            raise ValueError("Arrow batch schema differs from its content claim")
        seen += len(batch)
        for column, states in zip(batch.columns, columns, strict=True):
            chunks = column.chunks if isinstance(column, pa.ChunkedArray) else (column,)
            for chunk in chunks:
                _column_content(chunk, *states)
    if seen != row_count:
        raise ValueError("Arrow batches do not cover the claimed row count")
    digest = StageBlake3()
    digest.update(b"ArrowTableContentV1\0")
    digest.update(struct.pack("<Q", row_count))
    for field, states in zip(schema, columns, strict=True):
        digest.update(canonical_json([field.name, str(field.type), field.nullable]).encode())
        for part in states:
            digest.update(part.digest())
    return digest.tagged_digest()


def _column_content(
    chunk: pa.Array, valid: StageBlake3, lengths: StageBlake3, values: StageBlake3
) -> None:
    """Add one chunk's validity, value lengths and valid values to the column's three streams."""
    if pa.types.is_dictionary(chunk.type):
        chunk = chunk.dictionary_decode()
    present = np.asarray(chunk.is_valid().to_numpy(zero_copy_only=False), dtype=np.bool_)
    valid.update(present.view(np.uint8))
    kind = chunk.type
    if not len(chunk):
        return
    if pa.types.is_boolean(kind):
        values.update(np.asarray(chunk.fill_null(False).to_numpy(zero_copy_only=False), np.uint8))
    elif width := _byte_width(kind):
        start = chunk.offset * width
        cells: npt.NDArray[np.uint8] = np.frombuffer(
            chunk.buffers()[1], np.uint8, len(chunk) * width, start
        )
        if not present.all():
            rows = cells.reshape(len(chunk), width).copy()
            rows[~present] = 0
            cells = rows.reshape(-1)
        values.update(np.ascontiguousarray(cells))
    elif _binary_like(kind):  # a null slot reads as empty, whatever its offsets held
        texts = chunk.fill_null(pa.scalar(b"" if _is_binary(kind) else "", kind))
        wide = pa.types.is_large_string(kind) or pa.types.is_large_binary(kind)
        step = np.dtype("<i8" if wide else "<i4")
        bounds: npt.NDArray[np.int64] = np.frombuffer(
            texts.buffers()[1], step, len(texts) + 1, texts.offset * step.itemsize
        ).astype(np.int64)
        lengths.update(np.diff(bounds).astype("<i8").view(np.uint8))
        if bounds[-1] > bounds[0]:
            values.update(memoryview(texts.buffers()[2])[int(bounds[0]) : int(bounds[-1])])
    elif not pa.types.is_null(kind):  # an all-null column holds its validity alone
        raise ValueError(f"arrow_identity.content_type_unsupported:{kind}")


def _byte_width(kind: pa.DataType) -> int:
    """The bytes of one value of a primitive of whole bytes (integers, floats, temporal types,
    decimals, fixed binary); 0 for any other type."""
    try:
        return int(kind.byte_width)
    except (AttributeError, ValueError):  # no fixed width, or narrower than a byte
        return 0


def _is_binary(kind: pa.DataType) -> bool:
    return bool(pa.types.is_binary(kind) or pa.types.is_large_binary(kind))


def _binary_like(kind: pa.DataType) -> bool:
    """Text or binary of variable length, held as offsets into one data buffer."""
    return _is_binary(kind) or pa.types.is_string(kind) or pa.types.is_large_string(kind)


__all__ = [
    "arrow_table_content_hash",
    "canonical_hash_with_row_lists",
    "canonical_hash_with_rows",
    "canonical_hash_with_values",
    "canonical_row_hashes",
    "canonical_value_group_items",
    "float64_json_values",
    "utf8_value_hashes",
]
