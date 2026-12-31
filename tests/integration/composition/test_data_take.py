"""A table taken through the Host's route by the statements' own process, whole or not at all.

A real reading process, its log and its catalog write the file, so no unit test can prove it.
"""

from __future__ import annotations

import csv
import json
import os
import re
import threading
import time
from collections.abc import Iterable, Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from importlib.resources import files
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final, cast

import duckdb
import pandas as pd
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import agent_tables, data_question, data_take
from alphalattice.control.product_host.composition.data_question import Brought
from alphalattice.control.product_host.research_authoring.feature_activations import (
    workspace_feature_catalog,
)
from alphalattice.foundation.data_layer import (
    create_data_root,
    history,
    history_runtime,
    past_members,
    sql_read,
)
from alphalattice.foundation.data_layer.member_days import FILED as FILED_LIST
from alphalattice.foundation.data_layer.member_days import MemberAsked
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer
from alphalattice.foundation.market_data_ops.sources.filings import (
    NASDAQ_100_LIST,
    shipped_fund_filings,
)
from alphalattice.protocols.plugin_contract.readers import NotHeld
from alphalattice.script import tables
from tests.integration.data_layer.test_reading import _market, _values
from tests.workspace_maintenance.data_update_support import _activate, _formula

TEST_SOURCE = "src/alphalattice/control/product_host/composition/data_take.py"
FIELDS = ("table_names", "table_list", "table_fields", "table_format", "first_day", "last_day")
SLOW = "SELECT range AS n, sha256(repeat(range::VARCHAR, 3000)) AS h FROM range(5000000)"
"""A table that takes minutes, its first rows written at once."""


@pytest.fixture
def host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> Iterator[Any]:
    """An open Host's history over four sessions of prices, and its workspace, whose list holds the
    companies asked."""
    today = {"OLDN": "NEWN"}
    monkeypatch.setattr(
        data_take,
        "bring",
        lambda names, *_: {one: Brought(today.get(one, one), True) for one in names},
    )
    create_data_root(tmp_path / "data")
    _market(tmp_path / "data", return_gaps=getattr(request, "param", False))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    history.open_history("w1", "Workspace", workspace, tmp_path / "data")
    try:
        yield SimpleNamespace(
            review=None,
            goals=SimpleNamespace(clock=lambda: datetime(2026, 12, 4, 23, tzinfo=UTC)),
            workspace_session=SimpleNamespace(workspace=workspace.resolve()),
        )
    finally:
        history.close_history()


def _take(host: Any, **given: str) -> dict[str, Any]:
    blank = dict.fromkeys((*FIELDS, "sql"))
    request = SimpleNamespace(**(blank | given))
    call = SimpleNamespace(request=request, operations=host, caller="HUMAN")
    return data_take.route(cast(Any, call))


@pytest.mark.proves("composition.a_dated_index_question_uses_its_filings")
def test_a_new_workspace_asks_the_index_filings(tmp_path: Path) -> None:
    """An empty Host's real reader must see the shared filing before any workspace list exists."""
    data = tmp_path / "data"
    create_data_root(data)
    workspace = tmp_path / "empty"
    workspace.mkdir()
    host = SimpleNamespace(
        review=None,
        goals=SimpleNamespace(clock=lambda: datetime(2026, 12, 31, 12, tzinfo=UTC)),
        workspace_session=SimpleNamespace(workspace=workspace),
        execute=lambda *_a, **_k: pytest.fail("membership reads no prices"),
    )
    questions = sql_read.SURFACE["market"]["member"]["asks"]
    statement = questions[0][1]
    known_then, changed, left_since = (
        next(sql for asked, sql in questions if asked.startswith(began))
        for began in (
            "Which Nasdaq-100 holdings were publicly",
            "Who joined",
            "Which companies have left",
        )
    )

    def ask(sql: str) -> dict[str, Any]:
        request = SimpleNamespace(operation="DATA_ASK", sql=sql)
        return data_question.read_sql(cast(Any, request), host, caller="HUMAN")

    history.open_history("first", "Fresh", workspace, data)
    try:
        observed = ask(statement)
        assert len(observed["rows"]) == 102
        assert any(symbol == "AAPL" and "Apple" in name for symbol, name in observed["rows"])
        said = " ".join(observed["notes"])
        days = ("2020-12-31", "2021-03-31", "2021-03-15", "2021-02-26")
        assert all(day in said for day in days)
        assert ask(statement + ", name")["rows"] == observed["rows"]
        counted = statement.replace("symbol, name", "count(*)").removesuffix(" ORDER BY symbol")
        assert ask(counted)["rows"] == [[102]]
        filed = ask(
            statement.replace(
                "symbol, name", "filed_on, filed_shares, filed_value_usd, filed_usd_per_share"
            ).replace("ORDER BY", "AND symbol = 'AAPL' ORDER BY")
        )
        [[filed_on, shares, worth, per_share]] = filed["rows"]
        assert filed_on == "2020-12-31"
        assert Decimal(per_share) == (Decimal(worth) / Decimal(shares)).quantize(
            Decimal("0.00000001")
        )
        assert all("No company here" not in note for note in filed["notes"])
        known = ask(known_then)
        assert known["rows"] == observed["rows"]
        said = " ".join(known["notes"])
        assert "2020-12-31" in said and "2021-03-31" not in said

        changes = ask(changed)
        assert {row[3] for row in changes["rows"]} == {"joined", "left"}
        unavailable = ask(left_since)
        assert unavailable["failure_code"] == "experience.no_member_history"
        said = unavailable["statement_error"]
        assert "S&P 500" in said and "2019-01-01" in said
        assert not unavailable.get("rows")
    finally:
        history.close_history()

    another = tmp_path / "second"
    another.mkdir()
    host.workspace_session.workspace = another
    history.open_history("second", "Fresh", another, data)
    try:
        assert ask(statement)["rows"] == observed["rows"]
        log = history.opened_log()
        assert log is not None
        [[versions]] = log[0].read(
            "SELECT count(*) FROM definition WHERE name = 'filing-source/NASDAQ-100'"
        )
        assert versions == 31  # the stable name and its 30 shipped schedules
    finally:
        history.close_history()


KNOWLEDGE: Final = files("alphalattice.foundation.resources") / "knowledge"
QUARTERS: Final = [
    date(year, month, last)
    for year in range(2020, 2026)
    for month, last in ((3, 31), (6, 30), (9, 30), (12, 31))
][:23]
"""Every quarter's end from 2020 to September 2025."""
FILED: Final = (
    "SELECT day, symbol, name, filed_shares, filed_value_usd, filed_usd_per_share, filed_on,"
    " public_on FROM member WHERE list = 'NASDAQ100' AND day {} ORDER BY day, symbol, name"
)


def _in(days: Iterable[date]) -> str:
    return "IN (" + ", ".join(f"DATE '{day}'" for day in days) + ")"


@pytest.fixture(scope="class")
def dated(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    """An open Host with an empty workspace and no price, so whatever is read is the filings'."""
    data = tmp_path_factory.mktemp("data") / "root"
    create_data_root(data)
    workspace = tmp_path_factory.mktemp("work")
    host = SimpleNamespace(
        review=None,
        goals=SimpleNamespace(clock=lambda: datetime(2026, 12, 31, 12, tzinfo=UTC)),
        workspace_session=SimpleNamespace(workspace=workspace),
        execute=lambda *_a, **_k: pytest.fail("membership reads no prices"),
    )

    def ask(sql: str) -> dict[str, Any]:
        request = SimpleNamespace(operation="DATA_ASK", sql=sql)
        return data_question.read_sql(cast(Any, request), host, caller="HUMAN")

    history.open_history("dated", "Fresh", workspace, data)
    try:
        yield SimpleNamespace(ask=ask, take=lambda sql: _take(host, sql=sql))
    finally:
        history.close_history()


def _written(taken: dict[str, Any]) -> list[list[str]]:
    assert "file" in taken, taken
    with open(taken["file"], encoding="utf-8", newline="") as file:
        return list(csv.reader(file))


@pytest.mark.proves("composition.a_dated_index_question_uses_its_filings")
def test_each_company_that_came_under_a_new_isin_is_one_and_the_same() -> None:
    """These are all the next-door reports' rows that share a symbol and not an ISIN. A list's
    reader joins these by name and no other: look at one more before it is added, since a symbol
    can pass on."""
    found, renewed = {}, {}
    for before, after in pairwise(shipped_fund_filings(NASDAQ_100_LIST)):
        held = {one.source["ticker"]: one.source for one in before.members}
        for now in (one.source for one in after.members):
            was = held.get(now["ticker"])
            if was is not None and was["isin"] != now["isin"]:
                found[str(after.report_day), now["ticker"]] = (was["issuer"], now["issuer"])
                renewed[was["isin"]] = now["isin"]
    assert renewed == past_members.RENEWED_ISINS
    assert found == {
        ("2020-12-31", "SGEN"): ("Seattle Genetics, Inc.", "Seagen, Inc."),
        ("2021-06-30", "MRVL"): ("Marvell Technology Group Ltd.", "Marvell Technology, Inc."),
        ("2022-12-31", "TEAM"): ("Atlassian Corp.", "Atlassian Corp."),
        ("2024-12-31", "LRCX"): ("Lam Research Corp.", "Lam Research Corp."),
        ("2026-06-30", "HON"): ("Honeywell International Inc.", "Honeywell International Inc."),
        ("2026-06-30", "TRI"): ("Thomson Reuters Corp.", "Thomson Reuters Corp."),
    }


@pytest.mark.proves("composition.a_dated_index_question_uses_its_filings")
def test_a_symbol_that_passed_to_another_company_joins_no_two() -> None:
    """The older company left, the newer one joined, and two that share a symbol both stand."""
    reports = {
        "2024-03-31": {"US0000000001": "Older Co."},
        "2024-06-30": {"US0000000002": "Newer Co."},
        "2024-09-30": {"US0000000002": "Newer Co.", "US0000000003": "Another Co."},
    }
    specs = [
        {
            **dict.fromkeys(("form", "filing_url"), ""),
            **dict.fromkeys(("report_day", "public_day", "first_session", "known_us"), day),
            "accession": day,
            "positions": [
                {"source_key": isin, "source": {"isin": isin, "ticker": "SAME", "issuer": name}}
                for isin, name in held.items()
            ],
        }
        for day, held in reports.items()
    ]
    with duckdb.connect() as con:
        con.execute("CREATE SCHEMA log")
        con.execute("CREATE TABLE log.definition (family TEXT, name TEXT, version INT, spec TEXT)")
        for version, spec in enumerate(specs, 2):
            row = ["universe", past_members.SHARED_NASDAQ_FILINGS, version, json.dumps(spec)]
            con.execute("INSERT INTO log.definition VALUES (?, ?, ?, ?)", row)

        def told(**asked: Any) -> set[tuple[str, str | None]]:
            rows, _ = past_members.filed_members(con, MemberAsked(FILED_LIST, **asked))
            return {(row["name"], row["change"]) for row in rows}

        with pytest.raises(DataError, match=r"joined .*Newer Co.*left .*Older Co"):
            told(days=(date(2024, 5, 15),))
        assert told(days=(date(2024, 9, 30),)) == {("Newer Co.", None), ("Another Co.", None)}
        assert told(span=(date(2024, 4, 1), date(2024, 6, 30))) == {
            ("Older Co.", "left"),
            ("Newer Co.", "joined"),
        }


@pytest.mark.proves("composition.a_dated_index_question_uses_its_filings")
class TestTheListOfPastDays:
    def test_one_file_of_many_days_holds_what_each_day_says(self, dated: Any) -> None:
        """The first question asked here is the file's, so the take lays the filings itself."""
        taken = dated.take(FILED.format(_in(QUARTERS)))
        columns, *rows = _written(taken)
        assert taken["rows"] == len(rows) and (taken["first_day"], taken["last_day"]) == (
            "2020-03-31",
            "2025-09-30",
        )
        single = [dated.ask(FILED.format(f"= DATE '{day}'")) for day in QUARTERS]
        assert columns == single[0]["columns"]
        assert all(taken["columns"].values())
        plain = [
            ["" if one is None else str(one) for one in row]
            for each in single
            for row in each["rows"]
        ]
        assert rows == plain
        assert {row[7] for row in rows if row[0] == "2020-06-30"} == {"2020-08-26"}

    def test_a_name_that_no_source_has_any_more_is_told_its_price_is_in_the_file(
        self, dated: Any
    ) -> None:
        """An agent that finds no close for a name drops it, with its price in the last column."""
        told = dated.take(FILED.format(_in(QUARTERS)))
        first = told["notes"][0]
        assert "filed_usd_per_share" in first
        gone = {"ALXN", "ANSS", "ATVI", "CERN", "CTXS", "MXIM", "SGEN", "SPLK", "WBA", "XLNX"}
        assert gone <= {one.strip(" .") for one in first.split(":")[-1].split(",")}
        assert "AAPL" not in first and len(first) < 900
        assert (
            "filed_usd_per_share"
            in dated.ask(
                "SELECT symbol FROM member WHERE list = 'NASDAQ100' AND day = '2020-06-30'"
            )["notes"][0]
        )

    @pytest.mark.parametrize("day", ["2022-12-30", "2024-03-28"], ids=["weekend", "good-friday"])
    def test_a_quarters_last_session_has_the_list_filed_of_the_quarters_end(
        self, dated: Any, day: str
    ) -> None:
        """No session lies between them, so the report of the 31st is of that session's close."""
        filed = f"{day[:-2]}31"
        of_day, of_end = (dated.ask(FILED.format(f"= '{one}'"))["rows"] for one in (day, filed))
        assert [row[1:] for row in of_day] == [row[1:] for row in of_end]
        assert {row[6] for row in of_day} == {filed}
        eve = dated.ask(FILED.format("= '2022-12-29'"))
        assert {row[6] for row in eve["rows"]} == {"2022-09-30"}
        assert "2022-12-31" in " ".join(eve["notes"])

    def test_a_look_at_what_the_table_holds_shows_the_filed_list(self, dated: Any) -> None:
        """An agent looks before it asks: told of nothing, it stops there."""
        told = dated.ask(
            "SELECT list, COUNT(*) AS rows, MIN(since), MAX(until), COUNT(DISTINCT symbol)"
            " FROM member GROUP BY list"
        )
        [[index, stays, first, last, symbols]] = told["rows"]
        assert (index, first, last) == ("NASDAQ100", "2019-06-30", "2026-09-30")
        assert stays >= symbols > 150
        said = " ".join(told["notes"])
        assert "30 reports" in said and "no observed roster" not in said
        [line] = re.findall(r'`alphalattice data take "(.+?)"`', said)
        assert len({row[0] for row in _written(dated.take(line))[1:]}) == 30

        few = dated.ask("SELECT * FROM member LIMIT 5")
        assert len(few["rows"]) == 5 and few["notes"] == told["notes"]
        last_filed = {row[1] for row in dated.ask(FILED.format("= '2026-09-30'"))["rows"]}
        now = "SELECT symbol, name FROM member WHERE list = 'NASDAQ100' AND until IS NULL"
        assert {row[0] for row in dated.ask(now)["rows"]} == last_filed

    def test_a_test_is_offered_the_list_of_the_day_and_told_what_came_later(
        self, dated: Any
    ) -> None:
        """A change of the index is announced before it takes effect: with the list of the report
        published last, 22 of 27 tests answered another question. The fund's shares came later."""
        entry = json.loads(
            (KNOWLEDGE / "data" / "an-index-list-has-dates.json").read_text(encoding="utf-8")
        )
        offered = entry["call"]["fields"]["sql"]
        register = sql_read.SURFACE["market"]["member"]["asks"]
        [example] = [sql for asked, sql in register if "backtest" in asked]
        looked = dated.ask("SELECT * FROM member LIMIT 5")
        [line] = re.findall(r'`alphalattice data take "(.+?)"`', " ".join(looked["notes"]))
        for asked in (offered, example):  # nothing in them came out after the day
            columns, *rows = _written(dated.take(asked))
            assert not {"filed_shares", "filed_value_usd"} & {*columns}
            assert rows and all(row[columns.index("filed_on")] == row[0] for row in rows)
        for asked in (line, FILED.format("= '2020-06-30'")):
            taken = dated.take(asked)
            assert all(row[6] == row[0] < row[7] for row in _written(taken)[1:])
            said = " ".join(taken["notes"])
            assert "stand in for the index's own list" in said
            [known] = {*re.findall(r"AND basis = '\w+'", said)}
            older = _written(dated.take(asked.replace(" ORDER BY", f" {known} ORDER BY")))[1:]
            assert older and all(row[7] <= row[0] for row in older)

    def test_a_day_between_two_reports_is_told_to_be_none_to_test_on(self, dated: Any) -> None:
        """Its rows leave out who was to leave later, which that day did not know."""
        between, end = (
            dated.ask(FILED.format(f"= '{day}'")) for day in ("2020-08-14", "2020-06-30")
        )
        several = dated.take(FILED.format("IN ('2020-06-30', '2020-08-14')"))
        told = "know already who leaves later"
        assert all(told in " ".join(one["notes"]) for one in (between, several))
        assert told not in " ".join(end["notes"])
        assert {row[1] for row in between["rows"]} < {row[1] for row in end["rows"]}

    def test_a_list_nobody_holds_is_not_told_from_one_that_is_filed(self, dated: Any) -> None:
        """Two lists set against each other need both; one of them has no row here."""
        told = dated.ask(
            "SELECT symbol FROM member WHERE list = 'NASDAQ100' EXCEPT"
            " SELECT symbol FROM member WHERE list = 'SP500'"
        )
        assert not told.get("rows")

    def test_a_company_under_a_new_isin_has_neither_left_nor_joined(self, dated: Any) -> None:
        """Lam Research split its shares between two reports that both have it."""
        between = dated.ask(FILED.format("= DATE '2024-11-15'"))
        assert "LRCX" in {row[1] for row in between["rows"]}
        assert "LRCX" not in str([note for note in between["notes"] if "Observed" in note])
        told = dated.ask(
            "SELECT day, symbol, change FROM member WHERE list = 'NASDAQ100'"
            " AND day BETWEEN '2019-07-01' AND '2026-12-31'"
        )
        left, joined = (
            {(day, symbol) for day, symbol, change in told["rows"] if change == one}
            for one in ("left", "joined")
        )
        assert not left & joined and len(told["rows"]) == len(left) + len(joined)
        # One of them did leave, three years after its new number, and is told once.
        assert [day for day, symbol in left if symbol == "SGEN"] == ["2023-12-31"]
        assert ("2024-12-31", "DLTR") in left

    def test_who_left_the_filed_list_is_told_by_its_changes(self, dated: Any) -> None:
        refused = dated.ask(
            "SELECT symbol FROM member WHERE list = 'NASDAQ100' AND until >= DATE '2025-01-01'"
        )
        [line] = re.findall(r'`alphalattice data ask "(.+?)"`', refused["statement_error"])
        assert {"joined", "left"} == {row[3] for row in dated.ask(line)["rows"]}

    def test_every_question_the_register_puts_to_a_past_list_is_answered(self, dated: Any) -> None:
        asks = sql_read.SURFACE["market"]["member"]["asks"]
        past = [sql for _, sql in asks if " day " in sql]
        assert len(past) == 7
        for sql in past:
            assert dated.ask(sql)["rows"], sql

    @pytest.mark.parametrize(
        ("further", "kept"),
        [
            ("symbol IN ('AAPL', 'MSFT')", lambda row: row[1] in {"AAPL", "MSFT"}),
            (
                "name LIKE 'A%' AND NOT symbol = 'AAPL'",
                lambda row: row[2][0] == "A" and row[1] != "AAPL",
            ),
            (
                "(symbol = 'AAPL' OR filed_usd_per_share > 1000)",
                lambda row: row[1] == "AAPL" or Decimal(row[5]) > 1000,
            ),
        ],
        ids=["some-symbols", "a-part-of-a-name", "one-or-the-other"],
    )
    def test_a_day_takes_any_further_condition(self, dated: Any, further: str, kept: Any) -> None:
        whole = dated.ask(FILED.format("= DATE '2020-06-30'"))["rows"]
        asked = dated.ask(FILED.format(f"= '2020-06-30' AND {further}"))
        assert asked["rows"] == [row for row in whole if kept(row)] != []
        assert not any("No company here" in note for note in asked["notes"])

    def test_several_days_are_counted_and_set_side_by_side(self, dated: Any) -> None:
        counted = dated.ask(
            "SELECT day, count(*) AS n FROM member WHERE list = 'NASDAQ100'"
            f" AND day {_in(QUARTERS[:3])} GROUP BY day ORDER BY day"
        )
        assert [row[1] for row in counted["rows"]] == [103, 103, 103]
        left = dated.ask(
            "WITH early AS (SELECT symbol FROM member WHERE list = 'NASDAQ100'"
            " AND day = '2020-06-30')"
            " SELECT symbol FROM early EXCEPT SELECT symbol FROM member"
            " WHERE list = 'NASDAQ100' AND day = '2025-06-30' ORDER BY symbol"
        )
        symbols = {
            day: {row[1] for row in dated.ask(FILED.format(f"= DATE '{day}'"))["rows"]}
            for day in ("2020-06-30", "2025-06-30")
        }
        assert {row[0] for row in left["rows"]} == symbols["2020-06-30"] - symbols["2025-06-30"]

    @pytest.mark.parametrize("door", ["ask", "take"])
    def test_a_filed_price_says_that_a_split_is_still_in_it(self, dated: Any, door: str) -> None:
        """Apple's shares were split four for one between these two days."""
        days = _in([date(2020, 6, 30), date(2020, 9, 30)])
        asked = f"SELECT day, {{}} FROM member WHERE list = 'NASDAQ100' AND day {days}"
        asked += " AND symbol = 'AAPL' ORDER BY day"
        before, after = dated.ask(asked.format("filed_usd_per_share"))["rows"]
        assert Decimal(before[1]) > 3 * Decimal(after[1])
        told = getattr(dated, door)
        assert any("split" in note for note in told(asked.format("filed_usd_per_share"))["notes"])
        assert not any("split" in note for note in told(asked.format("name"))["notes"])

    def test_what_is_not_known_of_a_day_is_said_and_not_filled(self, dated: Any) -> None:
        """A day between two filings, one before the first of them and one after the last."""
        days = [date(2019, 1, 31), date(2020, 5, 15), date(2026, 12, 15)]
        taken = dated.take(FILED.format(_in(days)))
        rows = _written(taken)[1:]
        assert {row[0]: row[6] for row in rows} == {
            "2020-05-15": "2020-03-31",
            "2026-12-15": "2026-09-30",
        }
        between = dated.ask(FILED.format("= DATE '2020-05-15'"))["rows"]
        assert len([row for row in rows if row[0] == "2020-05-15"]) == len(between) < 103
        said = " ".join(taken["notes"])
        assert all(day in said for day in ("2019-01-31", "2020-05-15 (", "2026-12-15"))
        alone = dated.ask(FILED.format("= DATE '2019-01-31'"))
        assert alone["failure_code"] == "experience.no_member_history"
        assert "2019-06-30" in alone["statement_error"]

    @pytest.mark.parametrize(
        ("of", "days", "filed_on"),
        [
            (
                "day BETWEEN DATE '2020-05-01' AND DATE '2020-12-31'",
                ["2020-06-30", "2020-09-30", "2020-12-31"],
                "2020-06-30",
            ),
            (
                "basis = 'known' AND day >= '2020-06-01' AND day <= '2020-09-30'",
                ["2020-06-30", "2020-09-30"],
                "2020-03-31",
            ),
            (
                "since <= DATE '2021-03-31' AND (until IS NULL OR until > DATE '2021-03-31')",
                ["2021-03-31"],
                "2021-03-31",
            ),
        ],
        ids=["a-span-of-days", "a-span-as-known", "by-since-and-until"],
    )
    @pytest.mark.parametrize("door", ["ask", "take"])
    def test_a_form_of_the_list_alone_is_offered_the_line_for_its_days(
        self, dated: Any, door: str, of: str, days: list[str], filed_on: str
    ) -> None:
        told = getattr(dated, door)
        refused = told(f"SELECT symbol FROM member WHERE list = 'NASDAQ100' AND {of}")
        assert refused["failure_code"] == "experience.sql_refused"
        [line] = re.findall(r'`alphalattice data take "(.+?)"`', refused["statement_error"])
        rows = _written(dated.take(line))[1:]
        assert sorted({row[0] for row in rows}) == days
        assert min(row[6] for row in rows) == filed_on

    @pytest.mark.parametrize(
        "statement",
        [
            "SELECT m.symbol, p.close FROM member m JOIN price p ON p.symbol = m.symbol"
            " AND p.day = m.day WHERE m.list = 'NASDAQ100' AND m.day = DATE '2021-03-31'",
            "SELECT count(filed_shares) FROM member JOIN company USING (symbol)"
            " WHERE list = 'NASDAQ100' AND day = DATE '2020-06-30'",
            "SELECT m.symbol FROM member m LEFT JOIN company c ON c.symbol = m.symbol"
            " AND m.basis = 'known' WHERE m.list = 'NASDAQ100' AND m.day = '2021-03-31'",
            "SELECT m.symbol FROM member m JOIN company c USING (symbol)"
            """ WHERE m.list = 'X"; data stop; "' AND m.day = DATE '2021-03-31'""",
            "SELECT symbol FROM member WHERE list = 'NASDAQ100' AND day = '2021-03-31'"
            " AND basis <> 'known'",
            "SELECT symbol FROM member WHERE list = 'NASDAQ100' AND day = '2021-03-31' EXCEPT"
            " SELECT symbol FROM member WHERE list = 'NASDAQ100' AND until IS NULL",
            "SELECT m.symbol FROM member m JOIN member n USING (symbol) WHERE n.basis = 'known'"
            " AND m.list = 'NASDAQ100' AND m.day = DATE '2021-03-31'",
            "SELECT symbol FROM member WHERE list = 'NASDAQ100' AND day BETWEEN '2021-03-01'"
            " AND '2021-12-31' AND (basis = 'known' OR basis = 'observed')",
            "SELECT symbol FROM member WHERE list = 'NASDAQ100' AND day = '2021-03-31'"
            " AND basis = 'known' AND basis = 'observed'",
            "SELECT symbol FROM member WHERE list = 'NASDAQ100' AND day = '2021-03-31'"
            " AND NOT basis = 'observed'",
            "SELECT symbol FROM (SELECT * FROM member WHERE list = 'NASDAQ100'"
            " AND day = '2021-03-31') WHERE basis = 'known'",
        ],
        ids=[
            "prices",
            "bare",
            "known-in-the-join",
            "ends-the-line",
            "not-known",
            "then-and-now",
            "beside-itself",
            "one-or-the-other",
            "both",
            "denied",
            "from-outside",
        ],
    )
    @pytest.mark.parametrize("door", ["ask", "take"])
    def test_of_any_other_form_nothing_is_guessed_and_both_lines_are_there(
        self, dated: Any, door: str, statement: str
    ) -> None:
        """A line made from somebody's conditions would answer another question than theirs."""
        refused = getattr(dated, door)(statement)
        assert refused["failure_code"] == "experience.sql_refused"
        said = refused["statement_error"]
        assert "2021" not in said and "stop" not in said and len(refused["detail"]) < 900
        lines = re.findall(r'`alphalattice data take "(.+?)"`', said)
        filed_on = [
            {row[6] for row in _written(dated.take(line.replace("YYYY-MM-DD", "2020-06-30")))[1:]}
            for line in lines
        ]
        assert filed_on == [{"2020-06-30"}, {"2020-03-31"}]

    def test_a_company_that_changed_its_symbol_is_told(self, dated: Any) -> None:
        """Its row has the symbol its prices stand under today, which that day did not know."""
        then = dated.ask(FILED.format("= '2020-06-30'"))
        assert [row[2] for row in then["rows"] if row[1] == "META"] == ["Facebook, Inc."]
        stays = dated.ask("SELECT symbol, since, until FROM member WHERE symbol IN ('FB', 'META')")
        assert stays["rows"] == [["META", "2019-06-30", None]]
        for told in (then, stays, dated.take(FILED.format(_in(QUARTERS)))):
            assert any("META was FB up to 2022-03-31" in note for note in told["notes"])
        later = dated.ask(FILED.format("= '2025-06-30'"))
        assert not any(" was FB" in note for note in later["notes"])


@pytest.mark.proves("composition.a_dated_index_question_uses_its_filings")
@pytest.mark.parametrize(
    "statement",
    [
        "SELECT symbol, close FROM price JOIN member USING (symbol)"
        " WHERE list = 'SP500' AND day = {}",
        "SELECT symbol, name FROM company JOIN member USING (symbol) WHERE list = 'SP500'",
        "WITH moved AS (SELECT symbol, close AS change FROM price WHERE day = {})"
        " SELECT symbol, change FROM moved JOIN member USING (symbol) WHERE list = 'SP500'",
    ],
    ids=["the-prices-of-a-day", "the-names-of-companies", "a-column-of-its-own"],
)
def test_the_list_of_today_stands_beside_other_views_as_it_did(host: Any, statement: str) -> None:
    """What a past day's list has beside it takes no bare name from the view it is joined to."""
    last = "(SELECT max(day) FROM price)"
    found = data_question.read_sql(
        cast(Any, SimpleNamespace(operation="DATA_ASK", sql=statement.format(last))),
        host,
        caller="HUMAN",
    )
    assert "failure_code" not in found, found
    assert found["rows"]


@pytest.mark.proves("composition.a_dated_index_question_uses_its_filings")
def test_todays_list_has_its_names_and_a_name_that_left_is_told_where_it_stands(host: Any) -> None:
    def ask(sql: str) -> dict[str, Any]:
        request = cast(Any, SimpleNamespace(operation="DATA_ASK", sql=sql))
        return data_question.read_sql(request, host, caller="HUMAN")

    named = ask("SELECT symbol, name FROM member WHERE list = 'SP500' AND until IS NULL")
    assert named["rows"] and all(row[1] for row in named["rows"])
    today = ask("SELECT max(since) FROM member WHERE list = 'SP500'")["rows"][0][0]
    dated = ask(f"SELECT * FROM member WHERE list = 'SP500' AND day = '{today}'")
    held = {row[dated["columns"].index("symbol")] for row in dated["rows"]}
    assert held == {row[0] for row in named["rows"]}
    refused = ask("SELECT m.name FROM member m JOIN price p USING (symbol) WHERE m.list = 'SP500'")
    [line] = re.findall(r'`alphalattice data ask "(.+?)"`', refused["statement_error"])
    assert ask(line)["rows"]

    whole = ask("SELECT list, count(*) FROM member GROUP BY list ORDER BY list")
    assert [row[0] for row in whole["rows"]] == ["NASDAQ100", "SP500"]
    found = history.read_sql(
        statement="SELECT day, close FROM price WHERE symbol = 'ATVI'",
        waits=lambda: None,
        factors=lambda: None,
    )
    assert found is not None
    [line] = re.findall(r'`alphalattice data ask "(.+?)"`', " ".join(found["notes"]))
    worth = ask(line)["rows"]
    assert len(worth) > 10 and all(row[1] == "ATVI" and Decimal(row[2]) > 0 for row in worth)


@pytest.mark.proves("composition.every_door_asks_the_factors_of_its_own_workspace")
def test_every_door_asks_the_factors_of_its_own_workspace(
    host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The list of what stands, an answer, a file and a table read the values this workspace chose;
    a table as of a day before they were told is refused, and a workspace with none is told so."""
    monkeypatch.setattr(history, "data_root", lambda: tmp_path / "data")
    assert agent_tables.rows_of(host, "SELECT symbol, day, close FROM price").columns
    shipped = FeatureCatalogLayer.over(FeatureCatalog.load()).parts[0]
    began_us = time.time_ns() // 1000
    keys = [("SPLT", "2026-12-02"), ("SPLT", "2026-12-03")]
    values = {name: dict.fromkeys(keys, 0.25) for name in shipped.factor_ids}
    _values(history.store(), "w1", shipped.binding.catalog_hash, values, began_us=1)
    statement = "SELECT symbol, day, mom_252_21 FROM factor ORDER BY day"

    shown = cast(Any, data_question.read_surface(host))["market"]["factor"]
    assert shown["rows"] == 2 and "Formula: logarithm of (" in shown["columns"]["mom_252_21"]
    asked = SimpleNamespace(operation="DATA_ASK", sql=statement)
    answer = cast(Any, data_question.read_sql(cast(Any, asked), host))
    assert answer["rows"] == [[*key, 0.25] for key in keys]
    asked.sql = "SELECT exp(mom_252_21) - 1 AS rise FROM factor LIMIT 1"
    assert cast(Any, data_question.read_sql(cast(Any, asked), host))["rows"] == [
        [pytest.approx(0.284, abs=1e-3)]
    ]
    assert "the machine's values, which its workspaces share" in answer["notes"][0]
    taken = _take(host, sql=statement)
    assert taken["rows"] == 2 and answer["notes"][0] in taken["notes"]
    assert [*agent_tables.rows_of(host, statement).columns["mom_252_21"].values] == [0.25, 0.25]
    with pytest.raises(NotHeld) as early:
        agent_tables.rows_of(host, statement, known_us=began_us)
    assert early.value.args[0] == "experience.no_factor_values"

    _activate(workspace := host.workspace_session.workspace, _formula("my_rule", "close / open"))
    asked.sql = "SELECT my_rule FROM factor WHERE my_rule IS NOT NULL"
    waiting = cast(Any, data_question.read_sql(cast(Any, asked), host))
    assert waiting["failure_code"] == "experience.sql_refused"
    assert waiting["statement_error"].startswith("my_rule ")
    own = FeatureCatalogLayer.over(workspace_feature_catalog(workspace)).parts[-1]
    mine = {name: dict.fromkeys(keys[1:], 0.5) for name in own.factor_ids}
    _values(history.store(), "w1", own.binding.catalog_hash, mine, began_us=2)
    answer = cast(Any, data_question.read_sql(cast(Any, asked), host))
    assert answer["rows"] == [[0.5]]
    assert answer["notes"][0].startswith("my_rule: this workspace's own")

    asked.sql = statement
    (another := tmp_path / "another").mkdir()
    host.workspace_session.workspace = another
    refused = cast(Any, data_question.read_sql(cast(Any, asked), host))
    assert refused["failure_code"] == "experience.no_factor_values"
    assert "prepare its data first" in refused["statement_error"]


def _standing(host: Any) -> list[str]:
    folder = host.workspace_session.workspace / "output" / "taken"
    return sorted(one.name for one in folder.iterdir()) if folder.is_dir() else []


@pytest.mark.proves("composition.a_table_is_taken_whole_through_the_host")
@pytest.mark.parametrize(
    ("host", "interior"),
    [(False, False), (True, True)],
    ids=["outside-span", "interior-gap"],
    indirect=["host"],
)
def test_a_table_asked_by_names_is_told_once_and_says_what_it_lacks(
    host, monkeypatch, interior
) -> None:
    """The register is told once what the workspace knows, for every read of the take; a company
    without a price is named, and the line the answer prints opens the file."""
    if interior:
        _a_take_names_a_company_with_an_interior_gap(host)
        return
    done: list[str] = []
    monkeypatch.setattr(data_question, "market_store", lambda _: object())  # it has prices
    monkeypatch.setattr(data_question, "tell_names", lambda *_: done.append("told"))

    answer = _take(host, table_names="SPLT, OLDN, HELD", table_fields="close")

    assert done == ["told"]
    assert "('SPLT', 'NEWN', 'HELD')" in answer["statement"] and answer["rows"] == 8
    assert answer["notes"][-1].endswith("1 of the companies asked, so the table lacks them: HELD.")
    held: dict[str, Any] = {}
    exec(answer["open_with"], held)
    rows = list(held["rows"])
    assert rows[-1] == {"symbol": "SPLT", "day": "2026-12-03", "close": "27.0"}
    with Path(answer["file"]).open(encoding="utf-8", newline="") as opened:
        assert next(csv.reader(opened)) == list(answer["columns"]) == ["symbol", "day", "close"]


def _a_take_names_a_company_with_an_interior_gap(host) -> None:
    """The take names a company with bars around the requested day and none on it."""
    asked = {"table_fields": "close", "first_day": "2026-12-02", "last_day": "2026-12-02"}
    answer = _take(host, table_names="SPLT, DUPL", **asked)

    with Path(answer["file"]).open(encoding="utf-8", newline="") as exported:
        assert list(csv.DictReader(exported)) == [
            {"symbol": "DUPL", "day": "2026-12-02", "close": "5.0"}
        ]
    assert any("SPLT" in note and "DUPL" not in note for note in answer["notes"])

    empty = _take(host, table_names="SPLT", **asked)
    assert empty["failure_code"] == "data_take.empty"
    assert "SPLT" in empty["detail"]


@pytest.mark.proves("composition.a_table_is_taken_whole_through_the_host")
@pytest.mark.parametrize("linked", ["output", "output/taken"])
def test_nothing_is_written_or_removed_through_a_link(host, tmp_path, linked: str) -> None:
    """A folder link below the workspace, a junction on Windows, leads a take nowhere."""
    elsewhere = tmp_path / "elsewhere"
    left = elsewhere / "taken" / ".table-20261225T160102000001.csv.partial"
    left.parent.mkdir(parents=True)
    left.write_text("another workspace's", encoding="utf-8")
    link = host.workspace_session.workspace / linked
    link.parent.mkdir(exist_ok=True)
    target = elsewhere if linked == "output" else left.parent
    if os.name == "nt":
        __import__("_winapi").CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)

    answer = _take(host, sql="SELECT 1 AS n")

    assert (answer["status"], answer["failure_code"]) == ("REFUSED", "data_take.folder_is_a_link")
    assert [one.name for one in left.parent.iterdir()] == [left.name]


@pytest.mark.proves("composition.a_table_is_taken_whole_through_the_host")
def test_a_take_stopped_while_it_writes_leaves_no_file_and_the_next_one_answers(host) -> None:
    """The Host's stop ends the reading process in the middle of the file."""
    said: list[dict[str, Any]] = []
    asks = threading.Thread(target=lambda: said.append(_take(host, sql=SLOW)))
    asks.start()
    waited = threading.Event()
    folder = host.workspace_session.workspace / "output" / "taken"
    while asks.is_alive() and not any(folder.glob(".take-*.partial/answer.*")):
        waited.wait(0.02)
    assert asks.is_alive(), said

    history_runtime.stop_statements()
    asks.join(30)

    assert [one["failure_code"] for one in said] == ["experience.sql_busy"]
    assert not any(name.startswith("table-") for name in _standing(host))
    history_runtime.release_log_reader()  # as a Host that starts again finds it
    answer = _take(host, sql="SELECT 1 AS n")
    assert answer["rows"] == 1 and _standing(host) == [Path(answer["file"]).name]


ODD = 2**53 + 1
"""The first whole number a float does not hold."""


@pytest.mark.proves("script.no_number_is_rounded_on_either_road")
def test_no_number_is_rounded_whether_it_comes_in_rows_or_in_a_file(tmp_path: Path) -> None:
    """Each type a SELECT gives, beside another value and beside a missing one, in value and in
    type."""
    whole, wide = f"{ODD}::HUGEINT", f"{2**70 + 1}::HUGEINT"
    expected = {
        whole: (ODD, "int64", "Int64"),
        wide: (2**70 + 1, "object", "object"),
        f"{ODD}::UHUGEINT": (ODD, "int64", "Int64"),
        f"-{ODD}::BIGINT": (-ODD, "int64", "Int64"),
        f"{2**64 - 1}::UBIGINT": (2**64 - 1, "object", "object"),
        "'12345678901.2345'::DECIMAL(15,4)": (12345678901.2345, "float64", "float64"),
        "'12345678901234567890.0123456789'::DECIMAL(30,10)": (
            Decimal("12345678901234567890.0123456789"), "object", "object"),
        f"[{whole}, NULL]": ([ODD, None], "object", "object"),
    }  # fmt: skip
    chosen = ", ".join(f'{one} AS "{at}"' for at, one in enumerate(expected))
    con, file = duckdb.connect(), tmp_path / "taken.parquet"

    for beside in ("1", "NULL"):
        others = ", ".join("[1]" if one.startswith("[") else beside for one in expected)
        statement = f"SELECT {chosen} UNION ALL SELECT {others}"
        asked = json.loads(json.dumps(sql_read.answer(con, statement=statement, root=tmp_path)))
        sql_read.take(con, statement=statement, file=file, parquet=True)
        for made_of in (asked, {"file": str(file)}):
            table = tables.table(made_of).sort_values("0", ascending=False)
            for at, (exact, alone, missing) in enumerate(expected.values()):
                kind = alone if beside == "1" else missing
                column = table[str(at)]
                first = [*column.iloc[0]] if isinstance(exact, list) else column.iloc[0]
                assert (str(column.dtype), first) == (kind, exact), (at, beside)
                assert type(first) is type(exact) or not isinstance(first, Decimal)
                if at < len(expected) - 1:
                    assert column.iloc[1] == 1 if beside == "1" else pd.isna(column.iloc[1])


@pytest.mark.proves("composition.a_table_is_taken_whole_through_the_host")
def test_a_capped_data_ask_keeps_its_whole_result_through_the_take_owner(host) -> None:
    request = SimpleNamespace(
        operation="DATA_ASK", sql="SELECT range AS n FROM range(1004) ORDER BY n"
    )
    folder = host.workspace_session.workspace / "output" / "taken"
    folder.mkdir(parents=True, exist_ok=True)
    personal = folder / ".table-20261225T160102000001.parquet.partial"
    personal.write_bytes(b"the person's own file")
    answer = data_question.read_sql(cast(Any, request), host, caller="HUMAN")
    assert personal.read_bytes() == b"the person's own file"
    assert answer["summary"].startswith("1,004 rows found. 1,000 shown.")
    assert (answer["total_rows"], answer["shown_rows"], len(answer["rows"])) == (1004, 1000, 1000)
    whole = answer["whole_table"]
    file = Path(whole["path"])
    assert whole["columns"] == ["n"] and whole["rows"] == 1004
    assert file.parent == host.workspace_session.workspace / "output" / "taken"
    with duckdb.connect() as con:
        kept = con.read_parquet(str(file)).fetchall()
    assert kept[:1000] == [tuple(row) for row in answer["rows"]]
    assert kept[-1] == (1003,)


@pytest.mark.proves("composition.a_table_is_taken_whole_through_the_host")
@pytest.mark.parametrize(
    ("statement", "total"),
    [
        ("SELECT 0 AS n UNION ALL SELECT 1 UNION ALL SELECT 2", 3),
        ("SELECT i % 9 AS n FROM range(200000) t(i) GROUP BY n", 9),
        ("FROM range(400) t(n) UNION ALL FROM range(400, 1000) t(n)", 1000),
        ("FROM range(400) t(n) UNION ALL FROM range(400, 1001) t(n)", 1001),
        ("SELECT 1 AS n WHERE false", 0),
    ],
    ids=["three of one row", "nine groups", "the limit", "the limit and one", "none"],
)
def test_an_answer_ends_where_its_stream_does(tmp_path: Path, statement: str, total: int) -> None:
    """The database gives the rows that are ready, often fewer than are asked for."""
    file = tmp_path / "whole.parquet"
    with duckdb.connect() as session:
        told = sql_read.answer(
            session, statement=statement, root=tmp_path, count_all=True, file=file
        )
    assert sorted(told["rows"]) == [[one] for one in range(min(total, 1000))]
    assert told["truncated"] is file.is_file() is (total > 1000)
    if told["truncated"]:
        assert duckdb.read_parquet(str(file)).fetchall() == [(one,) for one in range(total)]


@pytest.mark.proves("composition.a_table_is_taken_whole_through_the_host")
def test_a_capped_answer_past_the_file_bound_counts_without_writing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sql_read, "TAKEN_ROWS", 4)
    file = tmp_path / "answer.parquet"
    with duckdb.connect() as session:
        told = sql_read.answer(
            session,
            statement="SELECT range FROM range(7)",
            root=tmp_path,
            rows=2,
            count_all=True,
            file=file,
        )
    assert told["total_rows"] == 7 and told["shown_rows"] == 2
    assert told["file_issue"] == {"code": "data_take.too_many_rows", "row_limit": 4}
    assert not file.exists()

    file.write_bytes(b"another answer")
    with duckdb.connect() as session:
        told = sql_read.answer(
            session,
            statement="SELECT range FROM range(4)",
            root=tmp_path,
            rows=2,
            count_all=True,
            file=file,
        )
    assert told["file_issue"] == {"code": "data_take.not_written"}
    assert file.read_bytes() == b"another answer"
