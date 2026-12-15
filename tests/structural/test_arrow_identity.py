"""The Arrow-native canonical hashes are the canonical encoder's hashes, bit for bit.

``arrow_identity`` is used where an identity is verified on every read of an
artifact, so its only requirement is parity: whatever ``canonical_hash`` says
of the Python rows, the Arrow path must say of the columns, and whatever it
cannot encode exactly it must hand back to the general encoder.
"""

from __future__ import annotations

import itertools
import math
import random
from datetime import date, datetime, timedelta

import pyarrow as pa
import pytest

from alphalattice.capabilities.domain_contracts.arrow_identity import (
    canonical_hash_with_row_lists,
    canonical_hash_with_rows,
    canonical_hash_with_values,
    canonical_row_hashes,
    canonical_utf8_row_list_wire,
    canonical_utf8_row_list_wires,
    utf8_value_hashes,
)
from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digests
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.kernel.identity import blake3_digest, canonical_json

_SPECIAL_FLOATS = (
    0.0,
    -0.0,
    1.0,
    -1.0,
    0.1,
    1e-7,
    5e-324,
    1e16,
    9.999999999999998e15,
    1e21,
    1.7976931348623157e308,
    math.nan,
    math.inf,
    -math.inf,
)
_SPECIAL_STRINGS = (
    "",
    "plain",
    'quote"d',
    "back\\slash",
    "tab\tnew\nline",
    "é中\U0001f600",
    "\x00\x1f\x7f",
)


def _random_table(rng: random.Random, rows: int) -> pa.Table:
    def a_float() -> float | None:
        roll = rng.random()
        if roll < 0.05:
            return None
        if roll < 0.15:
            return rng.choice(_SPECIAL_FLOATS)
        return rng.uniform(-1e6, 1e6) * 10 ** rng.randint(-12, 12)

    def a_string() -> str | None:
        roll = rng.random()
        if roll < 0.05:
            return None
        if roll < 0.15:
            return rng.choice(_SPECIAL_STRINGS)
        return "".join(rng.choice("abcdef0123456789-_") for _ in range(rng.randint(0, 12)))

    def a_date() -> date | None:
        if rng.random() < 0.05:
            return None
        return date(1970, 1, 1) + timedelta(days=rng.randint(-40_000, 40_000))

    def a_bool() -> bool | None:
        return None if rng.random() < 0.05 else rng.random() < 0.5

    def an_int() -> int | None:
        return None if rng.random() < 0.05 else rng.randint(-(2**62), 2**62)

    return pa.table(
        {
            "zeta_float": pa.array([a_float() for _ in range(rows)], pa.float64()),
            "alpha_text": pa.array([a_string() for _ in range(rows)], pa.string()),
            "mid_date": pa.array([a_date() for _ in range(rows)], pa.date32()),
            "flag": pa.array([a_bool() for _ in range(rows)], pa.bool_()),
            "count": pa.array([an_int() for _ in range(rows)], pa.int64()),
            "small": pa.array(
                [None if v is None else v % 100 for v in [an_int() for _ in range(rows)]],
                pa.int16(),
            ),
            "wide_text": pa.array([a_string() for _ in range(rows)], pa.large_string()),
        }
    )


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_row_and_value_hashes_equal_the_canonical_encoder(seed: int) -> None:
    """Row and value hashes equal the canonical encoder."""

    rng = random.Random(seed)
    for rows in (0, 1, 2, 17, 500):
        table = _random_table(rng, rows)
        payload = {"identity": {"kind": "x", "n": rows}, "schema": str(table.schema)}
        assert canonical_hash_with_rows(payload, key="rows", table=table) == canonical_hash(
            {**payload, "rows": table.to_pylist()}
        )
        for name in table.schema.names:
            column = table.column(name)
            assert canonical_hash_with_values(
                payload, key="values", column=column
            ) == canonical_hash({**payload, "values": column.to_pylist()})
        chunked = pa.concat_tables([table, table]).column("zeta_float")
        assert chunked.num_chunks == 2 or rows == 0
        assert canonical_hash_with_values(payload, key="values", column=chunked) == (
            canonical_hash({**payload, "values": chunked.to_pylist()})
        )
        # One identity per row: the hash of that row as the encoder's sorted-key
        # object, including over a table of two chunks.
        doubled = pa.concat_tables([table, table])
        timestamps = (None, datetime(2026, 1, 2), datetime(2026, 1, 2, microsecond=123_000))
        typed = doubled.append_column(
            "observed",
            pa.array(
                [timestamps[index % len(timestamps)] for index in range(doubled.num_rows)],
                type=pa.timestamp("us"),
            ),
        )
        assert (
            canonical_utf8_row_list_wire(typed)
            == canonical_json(
                [tuple(row.values()) for row in typed.to_pylist()], ensure_ascii=False
            ).encode()
        )
        # One pass over consecutive groups writes each group's own wire, an empty group's too.
        cuts = sorted(rng.randrange(typed.num_rows + 1) for _ in range(3))
        counts = [b - a for a, b in itertools.pairwise([0, *cuts, typed.num_rows])]
        starts = [0, *itertools.accumulate(counts)][:-1]
        assert canonical_utf8_row_list_wires(typed, counts) == [
            canonical_utf8_row_list_wire(typed.slice(start, count))
            for start, count in zip(starts, counts, strict=True)
        ]
        assert canonical_row_hashes(doubled) == [canonical_hash(row) for row in doubled.to_pylist()]
        # Each UTF-8 value's own tagged digest, a null slot kept: over two chunks, and a slice.
        for name in ("alpha_text", "wide_text"):
            for column in (doubled.column(name), doubled.column(name).slice(rows // 2, rows)):
                assert utf8_value_hashes(column) == [
                    None if value is None else blake3_digest(value.encode("utf-8"))
                    for value in column.to_pylist()
                ]
        # Inside a stage a chunk holding a value its wire memo holds (4 KiB or more) takes the
        # stage digest for every value, its short ones too: each is its own digest, a null kept.
        mixed = pa.array(["x" * 5000, None, "short", "y" * 4096, "z" * 4095], pa.string())
        with stage_digests():
            assert utf8_value_hashes(mixed) == [
                None if value is None else blake3_digest(value.encode("utf-8"))
                for value in mixed.to_pylist()
            ]
        # Rows as positional lists in column order, the shape a store hashes
        # when its identity is a sequence of per-row tuples.
        assert canonical_hash_with_row_lists(payload, key="rows", table=doubled) == canonical_hash(
            {**payload, "rows": [tuple(row.values()) for row in doubled.to_pylist()]}
        )


def _batched_row_encoder_hash(payload: dict[str, object], table: pa.Table, batch_rows: int) -> str:
    """The UI branch's chunk hash before the merge (2026-09-21): the rows streamed through
    the canonical encoder a batch at a time, under the same three sorted keys."""

    from blake3 import blake3

    from alphalattice.capabilities.domain_contracts.identity import canonical_json

    digest = blake3()
    digest.update(f'{{"identity":{canonical_json(payload["identity"])},"rows":['.encode())
    for offset in range(0, table.num_rows, batch_rows):
        rows = canonical_json(table.slice(offset, batch_rows).to_pylist())
        digest.update(("," if offset else "").encode() + rows[1:-1].encode())
    digest.update(f'],"schema":{canonical_json(str(table.schema))}}}'.encode())
    return "blake3:" + digest.hexdigest()


@pytest.mark.parametrize("seed", [3, 11])
def test_the_three_chunk_encoders_state_one_identity(seed: int) -> None:
    """The three chunk encoders state one identity."""

    assert canonical_hash({"z": 2, "a": 1}) == (
        "blake3:1c1d6f2bd82e6466f9482fa166602fc422a5724c5e5363131c0a143e2986b3fa"
    )
    rng = random.Random(seed)
    for rows in (0, 1, 7, 2_050):
        table = _random_table(rng, rows)
        if rows:
            table = pa.concat_tables([table, table.slice(0, 1)])  # two chunks in every column
        payload = {"identity": {"kind": "score", "n": rows}, "schema": str(table.schema)}
        general = canonical_hash({**payload, "rows": table.to_pylist()})
        assert canonical_hash_with_rows(payload, key="rows", table=table) == general
        assert _batched_row_encoder_hash(payload, table, batch_rows=1024) == general
        assert _batched_row_encoder_hash(payload, table, batch_rows=3) == general


def test_unsupported_columns_fall_back_to_the_general_encoder() -> None:
    table = pa.table(
        {
            "stamp": pa.array([1, 2], pa.timestamp("us")),
            "text": pa.array(["x", "y"]),
        }
    )
    payload = {"identity": 1}
    assert canonical_hash_with_rows(payload, key="rows", table=table) == canonical_hash(
        {**payload, "rows": table.to_pylist()}
    )
    assert canonical_hash_with_values(payload, key="values", column=table.column("stamp")) == (
        canonical_hash({**payload, "values": table.column("stamp").to_pylist()})
    )
    duplicated = pa.Table.from_arrays([pa.array([1]), pa.array([2])], names=["same", "same"])
    assert canonical_hash_with_rows(payload, key="rows", table=duplicated) == canonical_hash(
        {**payload, "rows": duplicated.to_pylist()}
    )
    for fallback in (table, duplicated):
        assert canonical_row_hashes(fallback) == [
            canonical_hash(row) for row in fallback.to_pylist()
        ]


def test_the_rows_member_is_the_one_the_caller_names() -> None:
    with pytest.raises(ValueError, match="rows_member_already_present"):
        canonical_hash_with_rows({"rows": 1}, key="rows", table=pa.table({"a": [1]}))
    with pytest.raises(ValueError, match="values_member_already_present"):
        canonical_hash_with_values({"values": 1}, key="values", column=pa.array([1]))
