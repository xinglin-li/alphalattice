"""An older store's audits, its sources' answers and its remedies, read once they are events."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import nullcontext
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import pytest

from alphalattice.foundation.data_layer.store_move import Moving
from alphalattice.foundation.market_data_ops.storage.company_audits import CompanyAudits
from alphalattice.foundation.market_data_ops.storage.company_audits_move import moved_family
from tests._support.old_stores import AUDITS, COMPANY_AUDITS, into, keep_rows, taken

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/company_audits_move.py"
pytestmark = pytest.mark.proves("market_data_ops.an_older_stores_audits_stand_as_they_stood")
NAMES = ["made", "taken-on", "beside", "window"]
DAY = date(2026, 7, 31)


def older(rows: dict[str, list[tuple[object, ...]]], *made_as: str) -> Any:
    """An older store with these rows, whose series revisions name some of its audits."""
    store = duckdb.connect()
    keep_rows(store, COMPANY_AUDITS, rows)
    store.execute("CREATE TABLE provider_adjusted_series_revision (source_receipt_hash VARCHAR)")
    for name in made_as:
        store.execute("INSERT INTO provider_adjusted_series_revision VALUES (?)", [name])
    return store


@pytest.fixture
def moving(tmp_path: Path) -> Iterator[Moving]:
    """A store whose revisions name the audits as they were made, and one no list held."""
    with into(tmp_path / "one", older(AUDITS, "made", "beside")) as at:
        yield at


def carried(moving: Moving) -> CompanyAudits:
    """The store taken in, its rows and its events saying the same."""
    moving.folder.mkdir(exist_ok=True)
    family = moved_family()
    family.carry(moving)
    assert all(was == now for was, now in family.proof(moving))
    family.take(moving)
    return CompanyAudits("w")


def test_an_audit_is_told_whole_once_and_reads_as_it_did_for_each_list(moving: Moving) -> None:
    audits = carried(moving)
    found = {one.receipt_hash: one for one in audits.named(NAMES)}
    assert {*found} == {*NAMES}
    was = {str(row[0]): row for row in AUDITS["action_audit_receipt"]}
    for name, one in found.items():
        assert (one.listing_id, one.provider, one.manifest_revision) == was[name][1:4]
        assert one.max_adjusted_close_difference_bps == was[name][12]
    assert found["taken-on"].content() == found["made"].content()
    whole = audits._read(
        "SELECT receipt_hash FROM company_audit WHERE +workspace_id = ?1 AND said_seq = audit_seq"
    )
    assert {str(name) for (name,) in whole} == {"made", "beside", "window"}
    assert [(company, day) for company, day, _ in audits.provisional(["listing-aapl"])] == [
        ("listing-aapl", DAY)
    ]
    assert not audits.execute("proposal", "refresh", at_us=2**60)
    so_far = taken(moving, moved_family())
    audits.execute("next", "refresh", at_us=2**60)
    assert taken(moving, moved_family()) == so_far + 1


def test_a_store_that_names_no_audit_as_made_has_each_told_whole(tmp_path: Path) -> None:
    with into(tmp_path / "one", older(AUDITS)) as moving:
        audits = carried(moving)
        assert {one.receipt_hash for one in audits.named(NAMES)} == {*NAMES}
        bound = "SELECT 1 FROM company_audit WHERE +workspace_id = ?1 AND said_seq <> audit_seq"
        assert not audits._read(bound)


def test_a_store_kept_in_the_middle_of_an_hour_says_nothing_new(moving: Moving) -> None:
    """The backup of a store that had only the first of two companies' audits of one hour."""
    carried(moving)
    so_far = taken(moving, moved_family())
    rows = AUDITS["action_audit_receipt"]
    part = older({**AUDITS, "action_audit_receipt": rows[:1]}, "made")
    assert taken(replace(moving, source=lambda: nullcontext(part)), moved_family()) == so_far


def test_the_audits_of_the_companies_asked_about_stay_apart(tmp_path: Path) -> None:
    rows = AUDITS["action_audit_receipt"]
    of_asked = older({"action_audit_receipt": [("asked", *rows[0][1:3], "alone", *rows[0][4:])]})
    with into(tmp_path / "one", older(AUDITS, "made")) as moving:
        audits = carried(replace(moving, asked=lambda: nullcontext(of_asked)))
        asked = CompanyAudits("w", asked=True)
        names = [*NAMES, "asked"]
        assert [one.receipt_hash for one in asked.named(names)] == ["asked"]
        assert {one.receipt_hash for one in audits.named(names)} == {*NAMES}
