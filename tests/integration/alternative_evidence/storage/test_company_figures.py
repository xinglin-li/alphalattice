"""A company's figures as a question reads them, from cuts of the SEC's real files."""

from __future__ import annotations

import re
import time
import uuid
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pyarrow as pa
import pytest

from alphalattice.evidence.alternative_evidence.sources.figure_points import Point, points
from alphalattice.evidence.alternative_evidence.sources.reported_figures import (
    RULE,
    Figures,
    Notice,
    figures,
    notices,
)
from alphalattice.evidence.alternative_evidence.storage.company_figures import (
    admit_figures,
    standing,
    told_twice,
)
from alphalattice.evidence.alternative_evidence.storage.filing_notices import (
    Name,
    admit_notices,
    bind_issuers,
)
from alphalattice.foundation.data_layer import create_data_root, sql_read
from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.store import StorePort, as_columns, stage
from alphalattice.foundation.data_layer.world_tables import WORLD
from alphalattice.foundation.market_data_ops.publication.projection import is_share_split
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
SPUN_OFF = ("AAPL", (date(2023, 1, 4), 1.281))
"""A part of the company given away, as a source tells it: GE's ratio, on a day of Apple's."""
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
def port(tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[StorePort]:
    """Five shares of four companies, with `SPLITS` and `SPUN_OFF`, from a source whose prices
    stand as the test asks, or unadjusted."""
    basis = getattr(request, "param", "unadjusted")
    create_data_root(tmp_path / "data")
    with HostLog.open(tmp_path / "data") as log:
        for name, spec in (("SEC_EDGAR", {}), ("display", {"daily_price_basis": basis})):
            key = {"family": "provider", "name": name, "version": 1, "spec": spec}
            text = canonical(key | {"text": f"The {name} provider."}).decode()
            log.record("definition.registered", ("definition", f"provider/{name}"), key, text=text)
        with closing(open_store_fixture(tmp_path / "data", log)) as opened:
            seen = {"source_observed_at": READ}
            bar = dict.fromkeys(("open", "high", "low", "close", "volume"), 1.0)
            split = {"kind": "split", "action_id": "s", "provisional": False}
            split |= {"provenance": "fixture"} | seen
            told = [*SPLITS.items(), SPUN_OFF]
            each = [({"listing_id": SHARES[one]}, day, by) for one, (day, by) in told]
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


def in_new_york(moment: datetime) -> str:
    return moment.astimezone(ZoneInfo("America/New_York")).date().isoformat()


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
@pytest.mark.parametrize("port", ["unadjusted", "split_adjusted"], indirect=True)
def test_a_share_figure_stands_beside_the_prices_of_today(port: StorePort) -> None:
    """What was public before a split moves by it once, though the share is bound from two days, and
    nothing public after, whether the source's prices carry the split or not; a part given away
    moves nothing. Apple's earnings are a quarter of what was printed, Exxon's shares twice it."""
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
    # The view's own rule parts from the prices' on no ratio, a whole one or a part given away.
    declared = WORLD["reported_figure"].declared
    assert declared is not None and declared.view is not None
    rule = re.search(r"(len\(list_filter\(range.*?\)\) > 0)", str(declared.view.statement), re.S)
    assert rule is not None
    ratios = [4.0, 1.5, 1.05, 1 / 8, 0.333333, 250.0, 1.281, 1.253, 1.589, 1.128, 1.998, 0.9535]
    asked = f"SELECT ratio, {rule[1]} FROM (SELECT unnest({ratios}::DOUBLE[]) AS ratio) a"
    assert dict(ask(port, asked)) == {one: is_share_split(one) for one in ratios}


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


@pytest.mark.proves("alternative_evidence.a_question_reads_what_was_public_that_day")
def test_how_far_a_companys_figures_reach_is_told_beside_its_reports(port: StorePort) -> None:
    """With its notices and no figure, all its reports are without one; read, none is, and its
    first figure a share is dated. A share bound to no company is left out."""
    (apple,) = bind_issuers(port, [{("listing", SHARES["AAPL"]): SINCE}], fetched_at=READ)
    listed = notices(SEC_COMPANY_FILES["AAPL"]["submissions"]["filings"]["recent"])
    admit_notices(port, {apple: listed}, fetched_at=READ)
    periodic = [one for one in listed if one.form in ("10-Q", "10-K")]
    asked = [SHARES["AAPL"], SHARES["XOM"]]
    last = max(periodic, key=lambda one: one.public_at)
    since = {"form": last.form, "count": len(periodic), "latest": in_new_york(last.public_at)}
    none = {"newest_figure": None, "first_of_shares": None, "without_figures": since}
    assert standing(port, asked) == {SHARES["AAPL"]: none}
    read = company("AAPL")
    admit_figures(port, apple, read, fetched_at=READ)
    (after,) = standing(port, asked).values()
    assert after == {
        "newest_figure": in_new_york(max(r.public_at for r in read.rows)),
        "first_of_shares": in_new_york(
            min(r.public_at for r in read.rows if r.point.unit in ("shares", "USD/shares"))
        ),
        "without_figures": None,
    }


@pytest.mark.proves("alternative_evidence.a_question_reads_what_was_public_that_day")
def test_a_figure_with_two_values_is_told_with_both_and_their_reports(port: StorePort) -> None:
    """Under Armour's years: the tag that held its goods alone was given the whole in the next
    report. A change of a hundredth or less is a rounding, and a share's figure is left out."""
    (issuer,) = bind_issuers(port, [{("listing", SHARES["AAPL"]): SINCE}], fetched_at=READ)
    days = [datetime(2016, 2, 22, tzinfo=UTC), datetime(2018, 2, 28, tzinfo=UTC)]
    filed = [Notice(str(at.year), "10-K", "", None, at, at.date()) for at in days]

    def said(figure: str, year: int, unit: str, *values: float) -> list[Point]:
        span = date(year, 1, 1), date(year, 12, 31)
        return [
            Point(figure, *span, value, unit, "SalesRevenueNet", one.accession, one.form)
            for value, one in zip(values, filed, strict=True)
        ]

    points = [
        *said("revenue", 2014, "USD", 100.0, 150.0),
        *said("revenue", 2015, "USD", 3_825_691_000.0, 3_963_313_000.0),
        *said("net_income", 2015, "USD", 1000.0, 1001.0),
        *said("earnings_per_share", 2015, "USD/shares", 4.0, 1.0),
    ]
    admit_figures(port, issuer, figures(points, filed), fetched_at=READ)
    asked = ["revenue", "net_income"]
    found = told_twice(port, [SHARES["AAPL"]], asked, [2015])
    assert (found["companies"], found["periods"]) == (1, 2)
    first, second = found["shown"]
    assert (first["end"], second["end"]) == ("2015-12-31", "2014-12-31"), "the year asked is first"
    assert first["earlier"] == {
        "value": 3_825_691_000.0,
        "form": "10-K",
        "day": "2016-02-22",
        "tag": "SalesRevenueNet",
    }
    assert (first["later"]["value"], first["later"]["day"]) == (3_963_313_000.0, "2018-02-28")
    assert told_twice(port, [], asked)["periods"] == 2, "of every company where none is named"
    assert told_twice(port, [SHARES["XOM"]], asked)["shown"] == []


@pytest.mark.proves("alternative_evidence.a_question_reads_what_was_public_that_day")
def test_a_report_without_figures_is_told_though_another_of_its_moment_has_them(
    port: StorePort,
) -> None:
    (apple,) = bind_issuers(port, [{("listing", SHARES["AAPL"]): SINCE}], fetched_at=READ)
    at = datetime(2018, 2, 28, tzinfo=UTC)
    both = [Notice(one, "10-Q", "", None, at, at.date()) for one in ("read", "unread")]
    admit_notices(port, {apple: both}, fetched_at=READ)
    span = date(2017, 10, 1), date(2017, 12, 31)
    point = Point("revenue", *span, 5.0, "USD", "Revenues", "read", "10-Q")
    admit_figures(port, apple, figures([point], both), fetched_at=READ)
    (reach,) = standing(port, [SHARES["AAPL"]]).values()
    assert reach["without_figures"] == {"form": "10-Q", "count": 1, "latest": "2018-02-28"}
