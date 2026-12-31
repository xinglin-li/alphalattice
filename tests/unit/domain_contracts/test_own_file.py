"""A path written where a name stands is told from every name, and reaches the Host whole."""

from __future__ import annotations

from pathlib import Path

import pytest

from alphalattice.capabilities.domain_contracts.own_file import own_file, with_whole_paths

TEST_SOURCE = "src/alphalattice/capabilities/domain_contracts/own_file.py"
pytestmark = pytest.mark.proves("domain_contracts.a_path_is_told_from_a_name")


@pytest.mark.parametrize(
    "name", ["NVDA", "BRK.B", "BRK/B", "0700.HK", "Meta Platforms", "sector:Technology", "SPY"]
)
def test_no_name_is_taken_for_a_file(name):
    assert own_file(name) is None


@pytest.mark.parametrize(
    ("name", "path", "parts"),
    [
        ("mine.csv", "mine.csv", ()),
        ("C:/a b/Mine.CSV:Adj Close", "C:/a b/Mine.CSV", ("Adj Close",)),
        ("rows.parquet:NVDA:close:worth", "rows.parquet", ("NVDA", "close", "worth")),
        ("book.xlsx", "book.xlsx", ()),
    ],
    ids=["alone", "a_column", "all_parts", "not_read"],
)
def test_a_file_is_told_by_its_ending_and_what_is_meant_of_it(name, path, parts):
    own = own_file(name)
    assert own is not None
    assert (own.path, own.parts) == (Path(path), parts)


def test_a_request_carries_the_whole_path_from_its_callers_folder(tmp_path):
    asked = {"operation": "ANALYZE_GAP", "pair": ["mine.csv:close", "NVDA"], "names": None}
    sent = with_whole_paths(asked, tmp_path)
    assert sent["pair"] == [f"{tmp_path / 'mine.csv'}:close", "NVDA"]
    assert asked["pair"][0] == "mine.csv:close"
    whole = {"names": (f"{tmp_path / 'mine.csv'}",)}
    assert with_whole_paths(whole, tmp_path / "other")["names"] == [*whole["names"]]
    (tmp_path / "mine.csv").write_text("day,close", encoding="utf-8")
    for source, read in (
        ("mine.csv", str(tmp_path / "mine.csv")),
        ("SELECT close FROM mine.csv", "SELECT close FROM mine.csv"),
        ("kept", "kept"),
    ):
        assert with_whole_paths({"rows_from": source}, tmp_path) == {"rows_from": read}
