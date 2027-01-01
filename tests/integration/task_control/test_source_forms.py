"""Four sources of prices, kept in one form and asked one question."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs
from uuid import uuid4

import duckdb
import psutil
import pytest

from alphalattice.control.product_host.composition import agent_tables
from alphalattice.control.product_host.plugins.registry import VerifiedPlugin, workspace_plugin
from alphalattice.control.task_control import database_child, plugin_child, source_rows
from alphalattice.control.task_control.plugin_staging import StagingRefused
from alphalattice.control.task_control.scratch import reclaim_task_scratch
from alphalattice.control.task_control.source_authoring import record, recorded, replayed
from alphalattice.control.task_control.source_run import Answered, OwnFile
from alphalattice.foundation.data_layer import history, kept_files
from alphalattice.protocols.plugin_contract import database_source
from alphalattice.protocols.plugin_contract.data_source import DataSource
from tests._support.process_end import process_end
from tests.integration.task_control.test_source_authoring import _InProcess

TEST_SOURCE = "src/alphalattice/control/task_control/source_forms.py"
MADE_UP = "alphalattice.protocols.plugin_contract"
BAR = {"open": 10.0, "high": 12.0, "low": 9.0, "close": 11.0, "volume": 1000.0}
ASKED = {"first_day": "2026-08-03", "last_day": "2026-08-04"}
NOW = datetime(2026, 8, 5, 12, tzinfo=UTC)
GIFT = {"送股": 2.0, "转增": 3.0, "派息": 10.0, "除权除息日": "2026-08-04"}
MINE = """\ufeffTicker,Trade Date,Open,High,Low,Adj Close,Shares,Note
KO,2026-08-03,5,6,4.5,5.5,2000,by hand
KO,2026-08-04,5.5,6,4.5,5.6,,
PEP,2026-08-04,1,1,1,1,1,not asked
"""


def _openbb(call: Mapping[str, Any]) -> Any:
    model = call["steps"][1]["with"]["model_name"]
    bars = [{"date": f"2026-08-0{day}", **BAR, "vwap": 10.5} for day in (3, 4)]
    return _told(bars, [{"ex_dividend_date": "2026-08-04", "amount": 0.5}])[model]


def _told(bars: list[Any], paid: list[Any], split: list[Any] | None = None) -> dict[str, Any]:
    return {
        "EquityHistorical": {"KO": bars},
        "HistoricalSplits": {"KO": split or []},
        "HistoricalDividends": {"KO": paid},
    }


def _akshare(call: Mapping[str, Any]) -> Any:
    bar = {"date": "2026-08-04", **BAR, "amount": 9.0}
    held = {"stock_zh_a_hist_tx": [bar], "stock_history_dividend_detail": [GIFT]}
    return {"600519": held[call["steps"][0]["name"]]}


def _ccxt(call: Mapping[str, Any]) -> Any:
    since = call["steps"][1]["with"]["since"]
    return {"BTC/USD": [[since + n * 86_400_000, *BAR.values()] for n in range(2)]}


LIBRARIES: dict[str, tuple[str, Callable[[Mapping[str, Any]], Any], dict[str, Any]]] = {
    "us": (
        f"from {MADE_UP}.openbb import fetch\n",
        _openbb,
        {"library": {"openbb": {"provider": "one", "model": "EquityHistorical"}}},
    ),
    "shanghai": (
        f"from {MADE_UP}.akshare import fetch\n",
        _akshare,
        {"market": {"calendar": "XSHG", "currency": "CNY"}, "volume_is": "lots"},
    ),
    "coins": (
        f"from {MADE_UP}.ccxt import candles\ndef fetch(ask, get):\n"
        '    return candles(ask, get, "kraken")\n',
        _ccxt,
        {
            "market": {"calendar": "24/7", "currency": "USD"},
            "volume_is": "coins",
            "actions": "none",
        },
    ),
}


class _Library:
    """A library that answers a call as it was recorded to."""

    def __init__(self, answers: Callable[[Mapping[str, Any]], Any]) -> None:
        self._answers = answers

    @contextmanager
    def ask(self, address: str) -> Iterator[Answered]:
        """The answer to the one call an address holds."""
        [call] = parse_qs(address.partition("?")[2])["call"]
        body = json.dumps(self._answers(json.loads(call))).encode()
        yield Answered(200, "application/json", None, None, (body,))

    def end(self) -> None:
        """Nothing is out."""

    close = end


SERIES = {
    "serves": "series",
    "names": "codes",
    "public_on": 1,
    "may_change": "versions",
    "reach": ["api.example.org"],
    "terms": {"page": "https://example.org/terms", "may_keep": True},
}


def _series(home: Path, rows: list[dict[str, Any]], **more: Any) -> tuple[VerifiedPlugin, Any]:
    code = f"def fetch(ask, get):\n    return {rows!r}\n"
    return _plugin(home, "rates", code, **SERIES | more), _Library(lambda _: {})


def _plugin(home: Path, name: str, code: str, **declared: Any) -> VerifiedPlugin:
    folder = home / "plugins" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "asks.py").write_text(code, encoding="utf-8")
    manifest = {"kind": "data", "entry": "asks:fetch", "files": ["asks.py"], "source": declared}
    (folder / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    return workspace_plugin(home, name)


def _library(home: Path, name: str, **more: Any) -> tuple[VerifiedPlugin, Any]:
    code, answers, own = LIBRARIES[name]
    declared = {
        "serves": "prices",
        "names": "as ours",
        "public_on": "close",
        "may_change": "versions",
        "reach": ["api.example.org"],
        "terms": {"page": "https://example.org/terms", "may_keep": True},
        "market": {"calendar": "XNYS", "currency": "USD"},
        "prices_are": "raw",
        "volume_is": "shares",
        "actions": "apart",
    }
    asks = {"packages": ["made-up==1.0"], "sends_by": "python", **own.get("library", {})}
    return _plugin(home, name, code, **declared | own | {"library": asks} | more), _Library(answers)


def _mine(home: Path, text: str = MINE, **more: Any) -> tuple[VerifiedPlugin, Any]:
    """The person's own file, its columns named by hand."""
    path = home / "mine.csv"
    path.write_text(text, encoding="utf-8")
    declared = {
        "serves": "prices",
        "names": "tickers",
        "file": str(path),
        "answers": "text/csv",
        "public_on": "close",
        "may_change": "never",
        "market": {"calendar": "XNAS", "currency": "USD"},
        "prices_are": "split_adjusted",
        "volume_is": "shares",
        "actions": "none",
        "columns": {
            "name": "Ticker",
            "day": "Trade Date",
            "open": "Open",
            "high": "High",
            "low": "Low",
            "close": "Adj Close",
            "volume": "Shares",
        },
    }
    code = f"from {MADE_UP}.csv_file import fetch\n"
    return _plugin(home, "mine", code, **declared | more), OwnFile(str(path))


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., Any]]:
    """A workspace a Host serves, and a run of a source in it, answered by what it is given."""
    monkeypatch.setenv(history.DATA_ROOT_ENV, str(tmp_path / "data"))
    monkeypatch.setattr(plugin_child, "GuardedPlugin", _InProcess)
    history.open_history("test", "Test", tmp_path, tmp_path / "data")
    held = history.kept_file_workspace(tmp_path)
    bring = source_rows.bring

    def run(
        source: tuple[VerifiedPlugin, Any],
        *names: str,
        at: datetime = NOW,
        days: dict[str, str] | None = None,
    ) -> Any:
        verified, answers = source
        given = partial(bring, answers=lambda _key: answers, now=lambda: at)
        monkeypatch.setattr(source_rows, "bring", lambda *a, allowed: given(*a, allowed=allowed))
        asking = source_rows.asking(verified, {"names": [*names], **(days or ASKED)})
        monkeypatch.setattr(source_rows, "utc_now", lambda: at)
        return source_rows.run_source(tmp_path, held, verified, asking, allowed=lambda: False)

    yield run
    history.close_history()


def _ask(statement: str) -> Any:
    found = history.read_sql(statement=statement)
    assert found is not None
    return found


@pytest.mark.proves("task_control.a_source_fills_the_form_of_its_kind")
def test_four_sources_are_asked_one_question_and_answer_in_the_same_columns(
    tmp_path: Path, host: Callable[..., Any]
) -> None:
    """Three libraries and a file whose columns were named by hand. What each holds beyond the
    form stands beside it, what one lacks is empty, and the answer says what sets them apart."""
    host(_library(tmp_path, "us"), "KO")
    host(_library(tmp_path, "shanghai"), "600519")
    coins = host(_library(tmp_path, "coins"), "BTC/USD")
    host(_mine(tmp_path), "KO")

    asked = _ask(
        "SELECT source, symbol, market, day, close, volume, volume_unit, split, dividend, currency,"
        " prices_are, known_day, beside FROM source_price ORDER BY source, day"
    )

    first, second = "2026-08-03", "2026-08-04"
    coin = ["coins", "BTC/USD", "24/7"]
    fourth = ["mine", "KO", "XNYS"]
    us = ["us", "KO", "XNYS"]
    raw = ["USD", "raw"]
    assert [[None if one is None else one for one in row] for row in asked["rows"]] == [
        [*coin, first, 11.0, 1000.0, "coins", None, None, *raw, first, None],
        [*coin, second, 11.0, 1000.0, "coins", None, None, *raw, second, None],
        [
            *fourth,
            first,
            5.5,
            2000.0,
            "shares",
            None,
            None,
            "USD",
            "split_adjusted",
            first,
            '{"Note": "by hand"}',
        ],
        [
            *fourth,
            second,
            5.6,
            None,
            "shares",
            None,
            None,
            "USD",
            "split_adjusted",
            second,
            '{"Note": ""}',
        ],
        [
            "shanghai",
            "600519",
            "XSHG",
            second,
            11.0,
            1000.0,
            "lots",
            1.5,
            1.0,
            "CNY",
            "raw",
            second,
            '{"amount": 9.0}',
        ],
        [*us, first, 11.0, 1000.0, "shares", None, None, *raw, first, '{"vwap": 10.5}'],
        [*us, second, 11.0, 1000.0, "shares", None, 0.5, *raw, second, '{"vwap": 10.5}'],
    ]
    said = " ".join(asked["notes"])
    assert "split_adjusted: mine" in said and "CNY: shanghai" in said
    assert coins["for_looking_only"] and coins["kept"][0]["kind"] == "external_price"
    alike = "SELECT close FROM source_price WHERE source IN ('us', 'coins')"
    assert _ask(alike)["notes"] == []  # neither their way nor their money differs
    assert "CNY: shanghai" in " ".join(_ask(f"{alike} OR currency = 'CNY'")["notes"])
    assert "CNY: shanghai" in " ".join(
        _ask(f"{alike} UNION FROM source_price SELECT close")["notes"]
    )


@pytest.mark.proves("task_control.a_source_fills_the_form_of_its_kind")
def test_a_table_an_agent_looks_at_begins_from_a_kept_source(
    tmp_path: Path, host: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`look` and `compare` take their rows from the same SELECT, with no prices of ours here."""
    host(_mine(tmp_path), "KO")
    session = SimpleNamespace(workspace=tmp_path)
    monkeypatch.setattr(agent_tables, "told", lambda *_: None)  # no list waits to be recorded
    operations: Any = SimpleNamespace(workspace_session=session)

    rows = agent_tables.rows_of(
        operations, "SELECT known_day AS day, symbol, close FROM source_price ORDER BY day"
    )

    assert rows.columns is not None and rows.through is None
    assert rows.columns["close"].values.tolist() == [5.5, 5.6]
    assert rows.columns["close"].known == 0  # each is known by the day it is judged on


@pytest.mark.proves("task_control.a_source_fills_the_form_of_its_kind")
def test_a_row_a_source_corrects_stands_once_and_is_known_from_its_reading(
    tmp_path: Path, host: Callable[..., Any]
) -> None:
    """The first reading stays in its own file; reading the same figures again changes nothing."""
    host(_mine(tmp_path), "KO")
    again = host(_mine(tmp_path), "KO", at=datetime(2026, 8, 6, tzinfo=UTC))
    question = "SELECT day, close, corrected, known_day, read_at::DATE::VARCHAR FROM source_price"
    assert _ask(f"{question} ORDER BY day")["rows"][0] == [
        "2026-08-03",
        5.5,
        False,
        "2026-08-03",
        "2026-08-05",
    ]
    corrected = _mine(tmp_path, MINE.replace("4.5,5.5,", "4.5,5.0,"))
    host(corrected, "KO", at=datetime(2026, 8, 7, tzinfo=UTC))

    asked = _ask(f"{question} ORDER BY day")

    assert asked["rows"][0] == ["2026-08-03", 5.0, True, None, "2026-08-07"]
    assert "changed adjusted prices" in asked["notes"][0]
    assert again["rows"] == 2
    host(_mine(tmp_path, prices_are="raw"), "KO", at=datetime(2026, 8, 8, tzinfo=UTC))
    host(_mine(tmp_path), "PEP", at=datetime(2026, 8, 9, tzinfo=UTC))
    assert "raw: mine; split_adjusted: mine" in _ask("SELECT day FROM source_price")["notes"][0]
    ends = {"first_day": "2026-08-03", "last_day": "2026-08-03"}
    empty = _mine(tmp_path, "\n".join(MINE.strip().splitlines()[:1]) + "\n")
    ended = (
        "SELECT symbol, day, close, corrected, ended_at::DATE::VARCHAR"
        " FROM source_price ORDER BY symbol, day"
    )
    snapshot = "SELECT symbol, day, close, corrected FROM source_price ORDER BY symbol, day"
    before = _ask(snapshot)["rows"]
    host(empty, "KO", at=datetime(2026, 8, 10, tzinfo=UTC), days=ends)
    assert _ask(snapshot)["rows"] == [["KO", "2026-08-03", None, True], *before[1:]]
    assert _ask(ended)["rows"][0] == ["KO", "2026-08-03", None, True, "2026-08-10"]
    host(_mine(tmp_path), "KO", at=datetime(2026, 8, 11, tzinfo=UTC))
    assert _ask(ended)["rows"][0] == ["KO", "2026-08-03", 5.5, True, None]
    held = history.kept_file_workspace(tmp_path)
    assert history.forget_workspace_files(held, "source-rows/mine") == 0  # none still open
    assert _ask("SELECT * FROM source_price")["rows"] == []  # nor does a reader still hold it


@pytest.mark.proves("task_control.a_source_fills_the_form_of_its_kind")
def test_a_dividend_corrected_or_told_late_corrects_its_days_row(
    tmp_path: Path, host: Callable[..., Any]
) -> None:
    """The price never changes, and what is told beside a dividend stands with it."""
    paid = {"ex_dividend_date": "2026-08-04"}
    question = (
        "SELECT dividend, corrected, known_day, read_at::DATE::VARCHAR,"
        " beside_action->'dividend'->>'kind'"
        " FROM source_price WHERE day = '2026-08-04'"
    )
    halved = [{"date": "2026-08-04", "split_ratio": 2, "kind": "forward"}]
    rows = []
    for at, told in (
        (5, []),
        (6, [paid | {"amount": 0.5}]),
        (7, [paid | {"amount": 0.7, "kind": "cash"}]),
    ):
        held = _told([{"date": "2026-08-04", **BAR}], told, [] if told else halved)
        source, _ = _library(tmp_path, "us")
        answers = _Library(lambda call, held=held: held[call["steps"][1]["with"]["model_name"]])
        host((source, answers), "KO", at=datetime(2026, 8, at, tzinfo=UTC))
        rows += _ask(question)["rows"]
    assert rows == [
        [None, False, "2026-08-04", "2026-08-05", None],
        [0.5, True, None, "2026-08-06", None],
        [0.7, True, None, "2026-08-07", "cash"],
    ]
    ended = (
        "SELECT split, dividend, close, corrected, ended_at::DATE::VARCHAR,"
        " beside_action->>'split' FROM source_price WHERE day = '2026-08-04'"
    )
    assert _ask(ended)["rows"] == [[None, 0.7, BAR["close"], True, "2026-08-06", None]]


@pytest.mark.proves("task_control.a_source_fills_the_form_of_its_kind")
def test_a_runs_prices_and_dividends_are_kept_in_one_publication(
    tmp_path: Path, host: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing stands before it, and where one name fails to be written none of them stands."""
    held = history.kept_file_workspace(tmp_path)
    stood: list[int] = []

    @contextmanager
    def guard() -> Iterator[None]:
        stood.append(len(history.kept_files_held(held)))
        yield
        stood.append(len(history.kept_files_held(held)))

    index, names = kept_files.index, []

    def second_fails(*args: Any, **more: Any) -> None:
        names.append(args[2])
        if len(names) == 2:
            raise OSError("the disk is full")
        index(*args, **more)

    monkeypatch.setattr(source_rows, "execution_publication", guard)
    monkeypatch.setattr(kept_files, "index", second_fails)
    with pytest.raises(OSError, match="full"):
        host(_library(tmp_path, "us"), "KO")
    assert history.kept_files_held(held) == {}
    host(_library(tmp_path, "us"), "KO")
    assert stood == [0, 0, 2]


@pytest.mark.proves("task_control.a_source_fills_the_form_of_its_kind")
def test_a_files_hourly_quotes_never_stand_as_daily_closes(
    tmp_path: Path, host: Callable[..., Any]
) -> None:
    """One a day has no second row to give it away, and its own `1d` does not make it a day's; the
    form's own check refuses each."""
    hourly = MINE.replace("08-03,", "08-03T15:30,").replace("08-04,", "08-04T15:30,")
    for told in (hourly, hourly.replace("Note", "bar").replace("by hand", "1d")):
        [left] = host(_mine(tmp_path, told), "KO")["refused"]
        assert (left["why"], left["rows"], left["day"]) == ("bar_not_a_day", 2, "2026-08-03")
        assert left["held"] == {"bar": "15:30"}
    assert _ask("SELECT * FROM source_price")["rows"] == []


@pytest.mark.proves("task_control.a_source_fills_the_form_of_its_kind")
def test_rows_kept_before_a_form_are_read_as_they_were(
    tmp_path: Path, host: Callable[..., Any]
) -> None:
    """So is a series that says no unit, whose answer says how it would fill a form."""
    plain = host(_series(tmp_path, [{"name": "RATE", "day": "2026-08-03", "value": 5.3}]), "RATE")

    asked = _ask("SELECT source, symbol, day, held->>'value' FROM source_row")

    assert asked["rows"] == [["rates", "RATE", "2026-08-03", "5.3"]]
    assert plain["kept"][0]["kind"] is None and "`unit`" in plain["in_its_own_columns"]


@pytest.mark.proves("task_control.a_source_fills_the_form_of_its_kind")
def test_a_source_names_one_of_the_time_zones_installed_here() -> None:
    """The machine's own list says which there are, so this reads its files."""
    assert DataSource.model_validate_json(json.dumps(SERIES | {"zone": "America/New_York"}))
    with pytest.raises(ValueError, match="not America/New_Amsterdam"):
        DataSource.model_validate_json(json.dumps(SERIES | {"zone": "America/New_Amsterdam"}))


@pytest.mark.proves("task_control.a_source_fills_the_form_of_its_kind")
@pytest.mark.parametrize("second", [5.3, 5.4], ids=["one-value", "another-value"])
def test_a_releases_moment_written_in_two_zones_is_one_moment_told_twice(
    tmp_path: Path, host: Callable[..., Any], second: float
) -> None:
    """The form refuses it by its own rule, and the next release stands alone."""
    row = {"name": "RATE", "day": "2026-08-03"}
    told = [
        row | {"value": 5.3, "public": "2026-08-04T08:30:00-04:00"},
        row | {"value": second, "public": "2026-08-04T12:30:00+00:00"},
        row | {"value": 5.5, "public": "2026-08-04T13:30:00Z"},
    ]
    answer = host(_series(tmp_path, told, unit="percent", public_on="field"), "RATE")
    assert [(one["why"], one["rows"]) for one in answer["refused"]] == [("key_twice", 2)]
    assert _ask("SELECT value, replaced_at FROM source_value")["rows"] == [[5.5, None]]


@pytest.mark.proves("task_control.database_source_read_and_offline_replay")
@pytest.mark.parametrize(
    ("case", "query", "expected"),
    [
        (
            "normal",
            "SELECT name, CAST(observed_at AS DATE) AS day, value FROM source.main.rates "
            "WHERE name = ANY($names)",
            None,
        ),
        (
            "whole",
            "SELECT name, CAST(observed_at AS DATE) AS day, value FROM source.main.rates",
            None,
        ),
        (
            "zoned",
            "SELECT name, observed_at AS day, value FROM source.main.rates "
            "WHERE name = ANY($names) ORDER BY value",
            None,
        ),
        (
            "session_zone",
            "SELECT name, CAST(CAST(observed_at AS TIMESTAMPTZ) AS DATE) AS day, value "
            "FROM source.main.rates WHERE name = ANY($names) "
            "AND CAST(CAST(observed_at AS TIMESTAMPTZ) AS DATE) = $first_day",
            None,
        ),
        (
            "declared",
            "SELECT name, CAST(observed_at AS DATE) AS day, value, note FROM source.main.rates "
            "WHERE name = ANY($names) ORDER BY value",
            None,
        ),
        ("statement", "DELETE FROM source.main.rates", "statement"),
        ("surface", "SELECT * FROM memory.main.rates WHERE name = ANY($names)", "surface"),
        ("unbound", "SELECT * FROM source.main.rates", "whole"),
        ("parameter", "SELECT * FROM source.main.rates WHERE name = $symbol", "parameters"),
        ("table", "SELECT * FROM source.main.absent WHERE name = ANY($names)", "table"),
        (
            "column",
            "SELECT name, observed_at AS day FROM source.main.rates WHERE name = ANY($names)",
            "column",
        ),
        (
            "naive",
            "SELECT name, observed_at AS day, value FROM source.main.rates "
            "WHERE name = ANY($names)",
            "naive",
        ),
        (
            "limit",
            "SELECT name, CAST(observed_at AS DATE) AS day, value FROM source.main.rates "
            "WHERE name = ANY($names)",
            "limit",
        ),
        ("wal", "SELECT * FROM source.main.rates WHERE name = ANY($names)", "snapshot"),
        ("missing", "SELECT * FROM source.main.rates WHERE name = ANY($names)", "file"),
        ("too_large", "", "copy_limit"),
        (
            "bytes",
            "SELECT name, CAST(observed_at AS DATE) AS day, value, note AS unit "
            "FROM source.main.rates WHERE name = ANY($names)",
            "limit",
        ),
    ],
)
def test_a_database_source_reads_its_snapshot_and_replays_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, query: str, expected: str | None
) -> None:
    """All live reads use real SQLite and the trusted child. Replays have no file or network."""
    path = tmp_path / "rates.sqlite"
    if case != "missing":
        with closing(sqlite3.connect(path)) as db:
            if case == "wal":
                db.execute("PRAGMA journal_mode=wal")
            db.execute("CREATE TABLE rates (name TEXT, observed_at TEXT, value REAL, note TEXT)")
            db.executemany(
                "INSERT INTO rates VALUES (?, ?, ?, ?)",
                [
                    (
                        "RATE",
                        "2026-08-04T02:30:00+00:00"
                        if case in {"zoned", "session_zone"}
                        else "2026-08-03T10:30:00",
                        3.25,
                        "x" * 1050,
                    ),
                    (
                        "RATE",
                        "2026-08-04T17:30:00+00:00"
                        if case in {"zoned", "session_zone"}
                        else "2026-08-04T10:30:00",
                        3.5,
                        "",
                    ),
                    ("ELSE", "2026-08-04T10:30:00", 4.0, ""),
                ],
            )
            if case == "limit":
                db.execute("INSERT INTO rates SELECT * FROM rates WHERE name = 'RATE'")
            db.commit()
            if case == "wal":
                # A live side file is refused without the scanner opening the original.
                (path.with_name(f"{path.name}-wal")).touch(exist_ok=True)
    if case == "wal":
        path.with_name(f"{path.name}-wal").touch(exist_ok=True)
    original = {file.name: file.read_bytes() for file in tmp_path.iterdir() if file.is_file()}
    if case == "too_large":
        monkeypatch.setattr(database_child, "MAX_COPY", path.stat().st_size - 1)
        target = tmp_path / "copy.sqlite"
        with pytest.raises(database_child.Refused, match="copy_limit"):
            database_child._sqlite_copy(str(path), target)
        assert not target.exists()
        assert path.read_bytes() == original[path.name]
        return
    source = {
        "serves": "series",
        "names": "codes",
        "public_on": 1,
        "may_change": "versions",
        **({"zone": "America/New_York"} if case in {"zoned", "session_zone"} else {}),
        "database": {
            "engine": "sqlite",
            "file": str(path),
            "select": query,
            "whole": case == "whole",
        },
        "limits": {
            "rows": 1 if case == "limit" else 10,
            "bytes": 1024 if case == "bytes" else 4096,
        },
    }
    code = f"from {database_source.__name__} import fetch\n"
    verified = _plugin(tmp_path, "rates", code, **source)
    asked = {"names": ["RATE"], **ASKED}
    if expected is not None:
        with pytest.raises(StagingRefused) as stopped:
            record(tmp_path, verified, asked, allowed=lambda: False)
        assert stopped.value.code == f"task_control.source_database_{expected}"
        if case == "limit":
            assert "2 rows received" in stopped.value.next_step
        if case == "bytes":
            assert "column unit" in stopped.value.next_step
        if case == "missing":
            assert "rates" in stopped.value.next_step
            assert str(path) not in stopped.value.next_step
            assert path.name not in stopped.value.next_step
        assert not (tmp_path / "plugins" / "rates" / "recorded.json").exists()
    else:
        live = record(tmp_path, verified, asked, allowed=lambda: False)
        days = 1 if case == "session_zone" else 2
        assert live.table.column("value").to_pylist() == [3.25, 3.5][:days]
        assert [str(day) for day in live.table.column("day").to_pylist()] == [
            "2026-08-03",
            "2026-08-04",
        ][:days]
        assert live.run.requests == 1
        saved = recorded(tmp_path, verified)
        if case == "declared":
            assert all(set(row) == {"name", "day", "value"} for row in json.loads(saved[0]["body"]))
        path.unlink()
        replay = replayed(verified, saved)(asked, None)
        assert replay.table.equals(live.table)
    assert {file.name: file.read_bytes() for file in tmp_path.iterdir() if file.is_file()} == (
        original if expected is not None else {}
    )


_TEXT_CREDENTIAL = 'test"\\/\x1f\u00e9'


@pytest.mark.proves("task_control.database_source_read_and_offline_replay")
@pytest.mark.parametrize(
    ("credential", "value", "column", "undeclared", "refused"),
    [
        pytest.param(_TEXT_CREDENTIAL, _TEXT_CREDENTIAL, "unit", "", True, id="cell"),
        pytest.param(
            _TEXT_CREDENTIAL, f"before {_TEXT_CREDENTIAL} after", "unit", "", True, id="within-text"
        ),
        pytest.param(_TEXT_CREDENTIAL, "safe", _TEXT_CREDENTIAL, "", True, id="selected-name"),
        pytest.param("31520260803", 31520260803, "unit", "", True, id="number"),
        pytest.param(_TEXT_CREDENTIAL, "safe", "unit", _TEXT_CREDENTIAL, False, id="undeclared"),
    ],
)
def test_database_projection_compares_declared_credential_values(
    tmp_path: Path, credential: str, value: str | int, column: str, undeclared: str, refused: bool
) -> None:
    """Read a real DuckDB projection to test its value and name checks across JSON encodings."""
    source = DataSource(
        serves="series",
        names="codes",
        may_change="versions",
        public_on=1,
        columns={"unit": column},
        database={
            "engine": "sqlite",
            "file": str(tmp_path / "rates.sqlite"),
            "select": "SELECT * FROM source.main.rates",
            "whole": True,
        },
    )
    name = '"' + column.replace('"', '""') + '"'
    with duckdb.connect() as connection:
        connection.execute("SET VARIABLE source_result_password = ?", [credential])
        relation = connection.sql(
            f"SELECT 'RATE' AS name, DATE '2026-08-03' AS day, 3.25 AS value, "
            f"? AS {name}, ? AS extra",
            params=[value, undeclared],
        )
        if column == credential:
            with pytest.raises(database_child.Refused, match="secret_result"):
                database_child._projection(relation, source, None, 2, credential)
            return
        with database_child._projection(relation, source, None, 2, credential).to_arrow_reader(
            2
        ) as reader:
            batch = reader.read_next_batch()
        assert batch.column(2)[0].as_py() is refused
        assert "extra" not in json.loads(batch.column(0)[0].as_py())


DATABASE_HOST = """
import sys
from datetime import date
from pathlib import Path
from uuid import uuid4
from alphalattice.control.task_control.database_run import DatabaseRead
from alphalattice.control.task_control.scratch import own_task_scratch
from alphalattice.protocols.plugin_contract.data_source import ASKS_DATABASE, Ask, DataSource

workspace, told = Path(sys.argv[1]), sys.argv[2]
ask = Ask(names=("RATE",), first_day=date(2026, 8, 3), last_day=date(2026, 8, 4))
with own_task_scratch(workspace, uuid4(), str(uuid4())):
    with DatabaseRead(DataSource.model_validate_json(told), ask, workspace, lambda: False,
                      None).ask(ASKS_DATABASE):
        raise RuntimeError("the blocked read finished")
"""


@pytest.mark.proves("task_control.database_source_read_and_offline_replay")
def test_a_blocked_database_reader_and_its_scratch_end_with_the_host(tmp_path: Path) -> None:
    path = tmp_path / "rates.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE rates (value INTEGER)")
        db.executemany("INSERT INTO rates VALUES (?)", ((value,) for value in range(8192)))
        db.commit()
    source = DataSource(
        serves="series",
        names="codes",
        public_on=1,
        may_change="versions",
        database={
            "engine": "sqlite",
            "file": str(path),
            "whole": True,
            "select": (
                "SELECT 'RATE' AS name, CAST('2026-08-03' AS DATE) AS day, "
                "sum((a.value + b.value + c.value) % 63) AS value FROM source.main.rates AS a "
                "CROSS JOIN source.main.rates AS b CROSS JOIN source.main.rates AS c"
            ),
        },
    )
    interpreter = plugin_child.child_command(database_child.__name__)[:-2]
    host = subprocess.Popen(
        [*interpreter, "-c", DATABASE_HOST, str(tmp_path), source.model_dump_json()],
        stdin=subprocess.DEVNULL,
        env=plugin_child.child_environment(tmp_path, 1),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    reader = None
    try:
        try:
            ending = time.monotonic() + 10
            while time.monotonic() < ending and not list(tmp_path.glob("staging/**/source.sqlite")):
                assert host.poll() is None
                time.sleep(0.025)
            [snapshot] = tmp_path.glob("staging/**/source.sqlite")
            [reader] = [
                child
                for child in psutil.Process(host.pid).children(recursive=True)
                if database_child.__name__ in child.cmdline()
            ]
        finally:
            host.kill()
            host.wait(timeout=10)
        with process_end(reader.pid) as ended:
            ending = time.monotonic() + 3
            while not ended() and time.monotonic() < ending:
                time.sleep(0.025)
            assert ended()
        reclaimed = reclaim_task_scratch(tmp_path, str(uuid4()))
        assert len(reclaimed["removed"]) == 1
        assert not snapshot.exists()
    finally:
        if reader is not None and reader.is_running() and reader.status() != psutil.STATUS_ZOMBIE:
            reader.kill()
            reader.wait(timeout=10)
