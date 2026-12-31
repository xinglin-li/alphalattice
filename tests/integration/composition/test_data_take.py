"""A table taken through the Host's route by the statements' own process, whole or not at all.

A real reading process, its log and its catalog write the file, so no unit test can prove it.
"""

from __future__ import annotations

import csv
import json
import os
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import duckdb
import pandas as pd
import pytest

from alphalattice.control.product_host.composition import agent_tables, data_question, data_take
from alphalattice.control.product_host.composition.data_question import Brought
from alphalattice.control.product_host.research_authoring.feature_activations import (
    workspace_feature_catalog,
)
from alphalattice.foundation.data_layer import create_data_root, history, history_runtime, sql_read
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer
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
    assert shown["rows"] == 2 and "Formula:" in shown["columns"]["mom_252_21"]
    asked = SimpleNamespace(operation="DATA_ASK", sql=statement)
    answer = cast(Any, data_question.read_sql(cast(Any, asked), host))
    assert answer["rows"] == [[*key, 0.25] for key in keys]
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
