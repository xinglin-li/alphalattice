"""A person's own CSV, read as a source's rows."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from alphalattice.protocols.plugin_contract import csv_file
from alphalattice.protocols.plugin_contract.data_source import ASKS_FILE, Ask

TEST_SOURCE = "src/alphalattice/protocols/plugin_contract/csv_file.py"
ASKED = Ask(names=("KO",), first_day=date(2026, 8, 3), last_day=date(2026, 8, 4))


class _File:
    """What a run gives `fetch` for a file: its text, and what its columns are called."""

    def __init__(self, text: str) -> None:
        self.source = self
        self.columns = {"name": "Ticker"}
        self._text = text

    def __call__(self, address: str) -> str:
        assert address == ASKS_FILE
        return self._text


@pytest.mark.proves("plugin_contract.a_persons_file_is_read_as_it_is_written")
def test_a_files_rows_are_those_asked_for_each_cell_as_it_stands_there() -> None:
    """A day written another way is handed on, so that the run can name it."""
    lines = ["\ufeffTicker,day,Close", "KO,2026-08-02,1", "KO,2026-08-03,2", "KO,8/4/2026,3"]
    lines += ["PEP,2026-08-03,4", "KO,2026-08-05,5"]
    rows: list[dict[str, Any]] = csv_file.fetch(ASKED, _File("\n".join(lines)))
    assert rows == [
        {"Ticker": "KO", "day": "2026-08-03", "Close": "2"},
        {"Ticker": "KO", "day": "8/4/2026", "Close": "3"},
    ]
    with pytest.raises(ValueError, match="its first line has no Ticker"):
        csv_file.fetch(ASKED, _File("Symbol,day\nKO,2026-08-03\n"))
