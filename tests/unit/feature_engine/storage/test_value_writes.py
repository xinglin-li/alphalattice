"""What a build's writes become: value rows a part, and the receipts of what they were made from."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from alphalattice.foundation.feature_engine.storage.contracts import (
    FeatureMaterializationWrite,
    FeatureRowIdentity,
)
from alphalattice.foundation.feature_engine.storage.value_writes import batch, ineligible_spans
from alphalattice.foundation.market_data_ops.storage.world import world_listing

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/storage/value_writes.py"
DAYS = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 5), date(2024, 1, 8)]
FACTORS = ("momentum", "beta")


def write(listing="US:A", part="part", *, factor_ids=None, facts=(), cutoff="c"):
    """A listing's write over the days, its last factor without a value on the first."""
    values = {name: np.arange(4.0) + at for at, name in enumerate(FACTORS)}
    values["beta"][0] = np.nan
    names = tuple(
        FeatureRowIdentity(day, f"{{{cutoff}}}", cutoff, f"row-{day}", f"{listing}-{day}")
        for day in DAYS
    )
    columns = ["session_date", "factor_id", "reason"]
    return FeatureMaterializationWrite(
        listing_id=listing,
        catalog_hash=part,
        rows=pd.DataFrame({"listing_id": listing, "session_date": DAYS} | values),
        ineligibility=pd.DataFrame(list(facts), columns=columns),
        raw_input_hash="raw",
        action_set_hash_value="actions",
        market_reference_revision="spy",
        idempotency_key=f"{listing}-{part}",
        factor_ids=factor_ids,
        row_identities=names,
    )


@pytest.mark.proves("feature_engine.a_build_says_what_it_read_and_where_no_value_stood")
def test_a_part_has_one_table_of_its_listings_rows():
    """A row is named by its world listing, its session and its sources, and a missing value is a
    NaN and no null."""
    parts, _ = batch(
        [write(), write("US:B"), write(part="added")], dict.fromkeys(("part", "added"), FACTORS)
    )
    assert [(part, len(rows)) for part, rows in parts] == [("part", 8), ("added", 4)]
    rows = parts[0].rows
    assert set(rows.column("listing_id").to_pylist()) == {
        world_listing("US:A"),
        world_listing("US:B"),
    }
    assert rows.column("input_digest").to_pylist()[:2] == ["US:A-2024-01-02", "US:A-2024-01-03"]
    assert rows.column("beta").null_count == 0
    assert np.isnan(rows.column("beta")[0].as_py())


@pytest.mark.proves("feature_engine.a_build_says_what_it_read_and_where_no_value_stood")
def test_receipts_say_which_factors_were_worked_out_and_hold_a_cutoff_set_once():
    """All of a part's factors are named by none, and a set two writes name stands with the
    first."""
    sent = [
        write(),
        write("US:B", factor_ids=["beta"]),
        write("US:C", factor_ids=FACTORS, cutoff="d"),
    ]
    _, receipts = batch(sent, {"part": FACTORS})
    told = receipts.select(["listing_id", "factor_ids", "cutoffs"]).to_pylist()
    assert [row["factor_ids"] for row in told] == [None, ["beta"], None]
    assert [[one["cutoff_set_hash"] for one in row["cutoffs"]] for row in told] == [
        ["c"],
        [],
        ["d"],
    ]
    assert len(set(receipts.column("receipt_hash").to_pylist())) == 3


@pytest.mark.proves("feature_engine.a_build_says_what_it_read_and_where_no_value_stood")
def test_a_span_without_a_value_ends_with_its_reason_or_its_run_of_sessions():
    """Its sessions are the listing's own, whatever days lie between them."""
    told = [(0, "beta", "short"), (1, "beta", "short"), (2, "beta", "flat"), (3, "beta", "flat")]
    told += [(0, "momentum", "short"), (2, "momentum", "short")]
    facts = pd.DataFrame(
        [(DAYS[at], name, reason) for at, name, reason in told],
        columns=["session_date", "factor_id", "reason"],
    ).sample(frac=1, random_state=1)
    found = [
        (
            one["factor_id"],
            one["reason"],
            DAYS.index(one["first_session"]),
            DAYS.index(one["last_session"]),
        )
        for one in ineligible_spans(facts, DAYS, ["beta", "momentum"])
    ]
    assert found == [
        ("beta", "short", 0, 1),
        ("beta", "flat", 2, 3),
        ("momentum", "short", 0, 0),
        ("momentum", "short", 2, 2),
    ]


@pytest.mark.proves("feature_engine.a_build_says_what_it_read_and_where_no_value_stood")
@pytest.mark.parametrize(
    ("fact", "refusal"),
    [
        pytest.param((date(2024, 1, 4), "beta", "short"), "outside rebuilt range", id="session"),
        pytest.param((DAYS[0], "size", "short"), "outside rebuilt factor scope", id="factor"),
    ],
)
def test_a_fact_of_no_row_of_the_write_is_refused(fact, refusal):
    """A record never tells of a session or factor its build did not work out."""
    sent = [write(facts=[fact])]
    with pytest.raises(ValueError, match=refusal):
        batch(sent, {"part": FACTORS})


@pytest.mark.proves("feature_engine.a_build_says_what_it_read_and_where_no_value_stood")
def test_receipts_are_typed_when_no_factor_lacked_a_value():
    """An empty list of spans is still a list of spans."""
    _, receipts = batch([write()], {"part": FACTORS})
    assert pa.types.is_list(receipts.schema.field("ineligible").type)
    assert receipts.column("ineligible").to_pylist() == [[]]
