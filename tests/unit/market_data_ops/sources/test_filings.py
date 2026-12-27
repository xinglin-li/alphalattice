"""The fund filings that come with the product."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from alphalattice.foundation.market_data_ops.sources import filings
from alphalattice.foundation.market_data_ops.sources.filings import (
    NASDAQ_100_LIST,
    shipped_fund_filings,
)

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/sources/filings.py"


@pytest.mark.proves("market_data_ops.a_shipped_list_says_how_many_it_holds")
def test_a_shipped_filing_names_each_position_and_shows_one_cut_short(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The positions a filing was made with are counted apart from its rows, so a lost row leaves a
    number without a member, which the list's admission refuses."""
    filed = {"form": "NPORT-P", "filing_url": "https://example.invalid", "public_day": "2019-08-28"}
    rows = [["AAPL", "US0378331005"], ["MSFT", "US5949181045"]]
    shipped = {
        "columns": ["ticker", "isin"],
        "filings": [
            filed
            | {"accession": "whole", "report_day": "2019-06-28", "positions": 2}
            | {"members": rows},
            filed
            | {"accession": "cut", "report_day": "2019-07-31", "positions": 2}
            | {"members": rows[:1]},
        ],
    }
    (tmp_path / "nasdaq-100-filings.json").write_text(json.dumps(shipped), "utf-8")
    monkeypatch.setattr(filings.resources, "files", lambda _package: tmp_path)
    whole, cut = shipped_fund_filings(NASDAQ_100_LIST)
    assert (whole.report_day, whole.public_day) == (date(2019, 6, 28), date(2019, 8, 28))
    assert [member.source["ticker"] for member in whole.members] == ["AAPL", "MSFT"]
    assert tuple(member.source_key for member in whole.members) == whole.expected_positions
    assert tuple(member.source_key for member in cut.members) != cut.expected_positions
