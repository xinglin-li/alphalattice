"""A company's figures as a question reads them, from cuts of the SEC's real files."""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from alphalattice.evidence.alternative_evidence.sources.figure_points import points
from alphalattice.evidence.alternative_evidence.sources.reported_figures import (
    RULE,
    Figures,
    figures,
    notices,
)
from alphalattice.evidence.alternative_evidence.storage.company_figures import admit_figures
from alphalattice.evidence.alternative_evidence.storage.filing_notices import Name, bind_issuers
from alphalattice.foundation.data_layer import create_data_root, sql_read
from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.store import StorePort, as_columns, stage
from alphalattice.interface.local_application import search_docs
from tests._support.history_fixtures import open_store_fixture, read_apart
from tests.alternative_evidence_desk.sec_company_files import SEC_COMPANY_FILES

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/storage/company_figures.py"
SHARES = {
    one: str(uuid.UUID(int=n)) for n, one in enumerate(("AAPL", "APP", "GOOG", "GOOGL", "XOM"), 1)
}
SPLITS = {"AAPL": (date(2020, 8, 31), 4.0), "GOOG": (date(2022, 7, 18), 20.0)}
SPLITS |= {"GOOGL": SPLITS["GOOG"], "XOM": (date(2026, 6, 1), 2.0)}
"""Apple's and Alphabet's as they were, and one Exxon never had."""
MARKET = str(uuid.UUID(int=99))
SINCE, EARLIER = date(2004, 8, 19), date(2001, 1, 2)
"""A share's first day as a first reading gave it, and as a later one did: both rows are kept."""
READ = datetime(2026, 12, 25, 12, tzinfo=UTC)


def company(*numbers: str) -> Figures:
    """A company's figures from the files of each SEC number it has had."""
    said = [p for one in numbers for p in points(SEC_COMPANY_FILES[one]["companyfacts"], RULE)]
    listed = (SEC_COMPANY_FILES[one]["submissions"]["filings"]["recent"] for one in numbers)
    return figures(said, [notice for page in listed for notice in notices(page)])


@pytest.fixture
def port(tmp_path: Path) -> Iterator[StorePort]:
    """Five shares of four companies, with `SPLITS`."""
    create_data_root(tmp_path / "data")
    with HostLog.open(tmp_path / "data") as log:
        for name, spec in (("SEC_EDGAR", {}), ("display", {"daily_price_basis": "unadjusted"})):
            key = {"family": "provider", "name": name, "version": 1, "spec": spec}
            text = canonical(key | {"text": f"The {name} provider."}).decode()
            log.record("definition.registered", ("definition", f"provider/{name}"), key, text=text)
        with closing(open_store_fixture(tmp_path / "data", log)) as opened:
            seen = {"source_observed_at": READ}
            bar = dict.fromkeys(("open", "high", "low", "close", "volume"), 1.0)
            split = {"kind": "split", "action_id": "s", "provisional": False}
            split |= {"provenance": "fixture"} | seen
            each = [({"listing_id": SHARES[one]}, day, by) for one, (day, by) in SPLITS.items()]
            for table, rows in (
                ("market", [{"market_id": MARKET, "mic": "XNAS", "valid_from": SINCE}]),
                ("listing", [{"listing_id": o, "market_id": MARKET} for o in SHARES.values()]),
                (
                    "provider_symbol",
                    [
                        {"listing_id": one, "symbol": symbol, "valid_from": SINCE}
                        for symbol, one in SHARES.items()
                    ],
                ),
                ("raw_bar", [one | bar | seen | {"session_date": day} for one, day, _ in each]),
                (
                    "corporate_action",
                    [one | split | {"effective_date": day, "ratio": by} for one, day, by in each],
                ),
            ):
                lineage = log.require_lineage("provider", "display")
                with stage(opened.root, table, lineage, pa.table(as_columns(rows))) as staged:
                    opened.commit(staged)
            yield opened


def ask(port: StorePort, statement: str) -> list[tuple[Any, ...]]:
    with read_apart(port) as session:
        found: list[tuple[Any, ...]] = session.execute(statement).fetchall()
        return found


@pytest.mark.proves("alternative_evidence.a_question_reads_what_was_public_that_day")
def test_each_day_reads_the_value_that_was_public_by_then(port: StorePort) -> None:
    """AppLovin's second quarter of 2024, restated a year later; read twice, it is there once."""
    names: dict[Name, date] = {("listing", SHARES["APP"]): SINCE}
    (issuer,) = bind_issuers(port, [names], fetched_at=READ)
    read = company("APP")
    started = time.perf_counter()
    admitted = admit_figures(port, issuer, read, fetched_at=READ)
    print(f"{admitted.rows} figures in {time.perf_counter() - started:.2f} s")
    assert (admitted.rows, admitted.dropped) == (len(read.rows), {})
    assert admit_figures(port, issuer, read, fetched_at=READ).rows == 0
    quarter = (
        "SELECT value FROM figure WHERE symbol = 'APP' AND figure = 'revenue'"
        " AND period_start = '2024-04-01' AND period_end = '2024-06-30'"
    )
    then = " AND public_at <= '{0}' AND (until IS NULL OR until > '{0}')"
    days = ["2024-08-07 17:04:17", "2024-08-07 17:04:18", "2025-08-06 17:12:48"]
    known = [ask(port, quarter + then.format(at)) for at in days]
    assert known == [[], [(1_080_119_000.0,)], [(1_080_119_000.0,)]]
    assert ask(port, quarter + " AND until IS NULL") == [(711_015_000.0,)]

    written = search_docs.requests()["commands"]["data ask"]["figures"]  # each entry's example runs
    told = {name: ask(port, one["example"].replace("AAPL", "APP")) for name, one in written.items()}
    assert len(told) == 29 and all(told[one] for one in ("revenue", "net_income", "net_margin"))


@pytest.mark.proves("alternative_evidence.a_question_reads_what_was_public_that_day")
def test_a_table_of_figures_is_known_from_the_first_close_after_each(port: StorePort) -> None:
    """Most are public after 16:00; and one picked for standing today was picked by what came."""
    (app,) = bind_issuers(port, [{("listing", SHARES["APP"]): SINCE}], fetched_at=READ)
    admit_figures(port, app, company("APP"), fetched_at=READ)
    asked = "SELECT symbol, known_day AS day, value, until FROM figure WHERE figure = 'revenue'"
    with read_apart(port) as session:
        for statement, known in (
            (asked, [0, 0, 0, None]),
            (f"{asked} AND until IS NULL", [None] * 4),
        ):
            to = port.root / "staging" / "rows"
            told = sql_read.table(session, statement=statement, file=to, at_most=10**7)
            assert [one["known"] for one in told["columns"]] == known


@pytest.mark.proves("alternative_evidence.a_question_reads_what_was_public_that_day")
def test_a_share_figure_stands_beside_the_prices_of_today(port: StorePort) -> None:
    """What was public before a split moves by it once, though the share is bound from two days, and
    nothing public after: Apple's earnings a share are a quarter of what was printed, a count of
    Exxon's shares twice it. No dollar moves."""
    for symbol in ("AAPL", "GOOGL", "XOM"):
        for since in (SINCE, EARLIER):
            names: dict[Name, date] = {("listing", SHARES[symbol]): since}
            (issuer,) = bind_issuers(port, [names], fetched_at=READ)
        admit_figures(port, issuer, company(symbol), fetched_at=READ)
    moved = ask(
        port,
        "SELECT DISTINCT m.symbol, f.unit, round(f.value / r.value, 9) FROM figure f"
        " JOIN market_share m USING (symbol)"
        " JOIN issuer_binding_latest b ON b.value = CAST(m.listing_id AS VARCHAR)"
        " JOIN reported_figure_latest r ON r.issuer_id = b.issuer_id AND r.figure = f.figure"
        " AND r.period_start = f.period_start AND r.period_end = f.period_end"
        " WHERE f.until IS NULL ORDER BY ALL",
    )
    assert moved == [
        ("AAPL", "USD", 1.0),
        ("AAPL", "USD/shares", 0.25),
        ("AAPL", "USD/shares", 1.0),
        ("GOOGL", "USD", 1.0),
        ("GOOGL", "shares", 1.0),
        ("XOM", "USD", 1.0),
        ("XOM", "shares", 2.0),
    ]


@pytest.mark.proves("alternative_evidence.a_question_reads_what_was_public_that_day")
def test_two_shares_of_one_company_read_the_same_figures(port: StorePort) -> None:
    """Alphabet reports once; a question of either share has all of it, each value one time, though
    the shares were bound to it from two days."""
    for since in (SINCE, EARLIER):
        names: dict[Name, date] = {("listing", SHARES[one]): since for one in ("GOOG", "GOOGL")}
        (issuer,) = bind_issuers(port, [names], fetched_at=READ)
    admit_figures(port, issuer, company("GOOGL"), fetched_at=READ)
    each = "SELECT * EXCLUDE symbol FROM figure WHERE symbol = '{}' ORDER BY ALL"
    first, second = (ask(port, each.format(one)) for one in ("GOOG", "GOOGL"))
    assert first == second and len(first) == len(company("GOOGL").rows)
