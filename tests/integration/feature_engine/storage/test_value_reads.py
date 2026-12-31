"""A workspace's factor rows as its readers ask them, on a real catalog."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pyarrow as pa
import pytest

from alphalattice.foundation.data_layer import create_data_root
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.feature_engine.storage.lake_values import RECEIPTS, PartRows, publish
from alphalattice.foundation.feature_engine.storage.value_reads import ValueRows
from alphalattice.foundation.market_data_ops.storage.world import world_listing
from tests._support.history_fixtures import open_store_fixture

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/storage/value_reads.py"
BASE, ADDED, WHOLE = ("blake3:" + letter * 64 for letter in "abc")
NAMES = ["US:B", "US:A"]
DAYS = [date(2023, 12, 29), date(2024, 1, 2), date(2024, 1, 3)]
SPAN = (DAYS[0], DAYS[-1])


def catalog(name, *factors):
    """What a reader asks of a catalog: its hash and its factors."""
    return SimpleNamespace(binding=SimpleNamespace(catalog_hash=name), factor_ids=factors)


PARTS = (catalog(BASE, "momentum", "beta"), catalog(ADDED, "quality"))
LAYER = SimpleNamespace(
    catalog=catalog(WHOLE, "momentum", "beta", "quality"),
    parts=PARTS,
    part_hashes=(BASE, ADDED),
    part={BASE: PARTS[0], ADDED: PARTS[1]}.__getitem__,
)


def built(part, days=DAYS, **factors) -> tuple[PartRows, list[dict]]:
    """Every name's rows of a part on some days, and their receipts."""
    keys = [(name, day) for name in NAMES for day in days]
    rows = {
        "listing_id": [world_listing(name) for name, _ in keys],
        "session_date": [day for _, day in keys],
        "input_digest": [f"{part[7]}{name}{day}" for name, day in keys],
        "row_hash": [f"{part[7]}-{name}-{day}" for name, day in keys],
        "cutoff_set_hash": [f"cut{day}" for _, day in keys],
    }
    rows |= {name: [value] * len(keys) for name, value in factors.items()}
    texts = [{"cutoff_set_hash": f"cut{day}", "input_cutoffs_json": f'{{"{day}"}}'} for day in days]
    told = {"part": part, "first_session": days[0], "last_session": days[-1]}
    held = zip(NAMES, (texts, []), strict=True)  # a body holds a set once, with its first receipt
    return PartRows(part, pa.table(rows)), [
        told | {"listing_id": name, "cutoffs": sets} for name, sets in held
    ]


@pytest.fixture
def look(tmp_path):
    """Builds of a workspace, then a look at what it reads."""
    create_data_root(tmp_path / "data")
    with HostLog.open(tmp_path / "data") as log:
        port = open_store_fixture(tmp_path / "data", log)

        def built_and_read(*builds):
            for began, one in enumerate(builds):
                parts, told = zip(*one, strict=True)
                receipts = pa.Table.from_pylist([row for rows in told for row in rows], RECEIPTS)
                publish(port, "w1", parts, receipts, began_us=began)
            return ValueRows(port.lake, "w1", LAYER, root=port.root, read=log.read)

        yield built_and_read
        port.close()


def table(look, *asked, **wanted):
    """The rows a relation gives, by name and day."""
    query = look.relation(*asked, **wanted)
    return look.cursor.sql(f"{query} ORDER BY listing_id, session_date").to_arrow_table()


@pytest.mark.proves("feature_engine.a_workspace_reads_the_rows_it_chose")
def test_a_part_answers_for_the_listings_and_sessions_asked(look):
    """Each row stands under the workspace's own id, and no other listing or day is given."""
    found = look([built(BASE, momentum=1.0, beta=2.0)])
    rows = table(found, BASE, ["US:A"], (DAYS[1], DAYS[2]), ["beta"], row_hash=True)
    assert rows.column_names == ["listing_id", "session_date", "input_digest", "row_hash", "beta"]
    assert rows.column("listing_id").to_pylist() == ["US:A"] * 2
    assert rows.column("session_date").to_pylist() == DAYS[1:]
    assert rows.column("beta").to_pylist() == [2.0, 2.0]


@pytest.mark.proves("feature_engine.a_workspace_reads_the_rows_it_chose")
def test_a_layered_catalog_has_a_row_where_every_part_does(look):
    """Its values are its parts', and so are its hashes, the base's first."""
    found = look([built(BASE, momentum=1.0, beta=2.0)], [built(ADDED, DAYS[1:], quality=3.0)])
    rows = table(found, WHOLE, NAMES, SPAN, ["quality", "momentum"], row_hash=True)
    assert rows.column("session_date").to_pylist() == DAYS[1:] * 2
    assert set(
        zip(*(rows.column(name).to_pylist() for name in ("quality", "momentum")), strict=True)
    ) == {(3.0, 1.0)}
    assert rows.column("row_hash")[0].as_py() == f"a-US:A-{DAYS[1]}|b-US:A-{DAYS[1]}"


@pytest.mark.proves("feature_engine.a_workspace_reads_the_rows_it_chose")
def test_a_rows_cutoffs_come_from_the_build_that_wrote_it(look):
    """Whichever of two builds that was."""
    found = look([built(BASE, DAYS[:2], beta=1.0)], [built(BASE, DAYS[2:], beta=1.0)])
    rows = table(found, BASE, NAMES, SPAN, cutoffs=True)
    assert rows.column("input_cutoffs_json").to_pylist() == [f'{{"{day}"}}' for day in DAYS] * 2


@pytest.mark.proves("feature_engine.a_workspace_reads_the_rows_it_chose")
def test_what_no_build_wrote_answers_nothing(look):
    """A part without a row leaves the catalog without one, and a catalog that is installed no
    more is refused."""
    found = look([built(BASE, momentum=1.0, beta=2.0)])
    assert found.relation(WHOLE, NAMES, SPAN) is None
    assert found.relation(BASE, [], SPAN) is None
    with pytest.raises(ValueError, match="catalog_binding_mismatch"):
        found.relation("blake3:" + "d" * 64, NAMES, SPAN)
