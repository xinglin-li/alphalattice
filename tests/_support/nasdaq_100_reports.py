"""The recorded filings of the Nasdaq-100 at development size: its companies' own reports, as read
behind a first use."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from time import time_ns
from typing import Any
from unittest.mock import patch

from tests._support import nasdaq_100
from tests._support.development_universe import OBSERVED_AT
from tests.alternative_evidence_desk.sec_fixture_transport import SecFixtureTransport


class Reports(SecFixtureTransport):
    """The recorded filings, for every company of the list, on the three days before it began."""

    def get(self, url: str, *, maximum_bytes: int) -> Any:
        response = super().get(url, maximum_bytes=maximum_bytes)
        if url.endswith("company_tickers.json"):
            issuers = {
                str(at): {"cik_str": 9_300_000 + at, "ticker": one.symbol, "title": one.symbol}
                for at, one in enumerate(nasdaq_100.TRADED)
            }
            return response.model_copy(update={"content": json.dumps(issuers).encode()})
        if "/submissions/" not in url:
            return response
        cik, days = Path(url).stem.removeprefix("CIK"), range(1, 4)
        recent = {
            "accessionNumber": [f"{cik}-26-{day:06d}" for day in days],
            "filingDate": [(OBSERVED_AT - timedelta(days=d)).date().isoformat() for d in days],
            "acceptanceDateTime": [(OBSERVED_AT - timedelta(days=d)).isoformat() for d in days],
            "form": ["8-K"] * 3,
            "items": ["2.02"] * 3,
            "reportDate": [(OBSERVED_AT - timedelta(days=d)).date().isoformat() for d in days],
            "primaryDocument": [f"filing{day}.htm" for day in days],
        }
        document = json.dumps({"filings": {"recent": recent}})
        return response.model_copy(update={"content": document.encode()})

    def close(self) -> None:
        """The reports' reader ends its connection; nothing is open here."""


@contextmanager
def recorded_machine(behind: int) -> Iterator[Callable[[], int]]:
    """Within it this process dates what it learns `behind` nanoseconds before its machine does,
    by the clock it gives, and the work behind a first use reads the recorded reports."""
    from alphalattice.control.product_host.composition import (
        reported_figures_task,
        years_behind_task,
    )
    from alphalattice.foundation.data_layer import history_runtime, log, project

    def dated() -> int:
        return time_ns() - behind

    reports = tuple(nasdaq_100.filings())
    with (
        patch.object(log, "wall_time_ns", dated),
        patch.object(history_runtime, "wall_time_ns", dated),
        patch.object(project, "wall_time_ns", dated),
        patch.object(years_behind_task, "shipped_fund_filings", lambda _: reports),
        patch.object(
            reported_figures_task, "workspace_files_transport", lambda *_, **__: Reports()
        ),
    ):
        yield dated


@contextmanager
def before(as_of: datetime, root: Path) -> Iterator[None]:
    """Within it this process's Host, on the data root `root`, learns each thing in the hour
    before the moment it serves, where its clock stands still: a strategy asks what was known of
    its list then. A Host that opens a home again goes on after the last moment its log holds."""
    from alphalattice.foundation.data_layer.root import sqlite_read_only_uri

    begins = int((as_of - timedelta(hours=1)).timestamp() * 1e9)
    if (held := root / "machine/log.sqlite").is_file():
        with closing(sqlite3.connect(sqlite_read_only_uri(held), uri=True)) as con:
            (last,) = con.execute("SELECT max(recorded_us) FROM event").fetchone()
        begins = max(begins, ((last or 0) + 1) * 1000)
    with recorded_machine(time_ns() - begins):
        yield
