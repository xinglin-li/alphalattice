"""Which rows of a kept table a strategy's check, its judge and its day may use, or why none
(strategies.kept_tables)."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import date, timedelta
from functools import partial
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from alphalattice.capabilities.data import market_days
from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import (
    agent_tables,
    strategy_documents,
    tool_calls,
)
from alphalattice.control.product_host.composition.strategy_scorecards import rule_said
from alphalattice.control.product_host.strategies import kept_tables
from alphalattice.control.task_control.authored_file import keep_beside
from alphalattice.control.task_control.strategy_file import STRATEGY, StrategyFile, read_strategy
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.task_control.strategy_rule import Rule, text
from alphalattice.foundation.data_layer import governance, history, return_series, tables
from alphalattice.foundation.data_layer import history_file_tries as tries
from alphalattice.foundation.data_layer.history_file_results import (
    BOOK_MEASURES,
    FileResult,
    record_result,
)
from alphalattice.foundation.data_layer.log import HostLog, define_in
from alphalattice.foundation.feature_engine.runtime import strategy_tables
from alphalattice.markets import market
from alphalattice.protocols.plugin_contract.readers import TableColumn
from tests._support.history_fixtures import FILE_ENTRY
from tests.integration.product_host.composition.test_agent_tables import DAYS
from tests.integration.product_host.composition.test_agent_tables import host as host

pytestmark = pytest.mark.proves("product_host.a_strategy_uses_only_the_rows_it_was_judged_on")
TEST_SOURCE = "src/alphalattice/control/product_host/strategies/kept_tables.py"
ACTOR = ("agent", "claude-code")
LAST = DAYS[-1]


class Prices:
    """What a statement over the market's views answers: a score a name a day, through a day."""

    def __init__(self) -> None:
        self.days, self.names, self.off, self.asked = DAYS[:2], ("KO", "NVDA"), 0.0, []
        self.broken = False
        self.corrected: dict[date, float] = {}
        self.borne: dict[str, Any] = {}

    def read(self, *, statement: str, to: Any, at_most: int, **how: Any) -> dict[str, Any]:
        self.asked.append(how.get("cutoff_us"))
        if self.broken:
            raise DataError("no column score", code="experience.sql_refused")
        rows = [(day, name) for day in self.days for name in self.names]
        held = {
            "day": pa.array([day for day, _ in rows]),
            "symbol": [name for _, name in rows],
            "score": [self.corrected.get(day, self.off) + at for at, (day, _) in enumerate(rows)],
        }
        pq.write_table(pa.table(held), to)
        columns = [{"name": name, "known": 0, "hides": []} for name in held]
        through = self.days[-1].isoformat()
        return {"rows": len(rows), "columns": columns, "through": through, "notes": []}


@pytest.fixture
def prices(host: Any, monkeypatch: pytest.MonkeyPatch) -> Prices:
    """The market's answers, and whose the symbols are: the market knows none, unless told."""
    found = Prices()
    monkeypatch.setattr(history, "read_table", found.read)
    monkeypatch.setattr(kept_tables, "bearers", lambda *_: found.borne)
    monkeypatch.setattr(tries, "opened_log", history.opened_log)
    host.remake_table = partial(tool_calls.remake_table, host)
    log, _, workspace = opened()
    kept = {"storage": "inline", "table": None, "measures": [], "keep": "forever"}
    with log.unit() as con:  # as a Host defines it at its open
        text = "A trial's monthly returns."
        define_in(log, con, "artifact_type", return_series.TYPE, text, kept, workspace=workspace)
    return found


def kept(
    host: Any,
    name: str = "T",
    source: str = "SELECT 1",
    sealed: tuple[str, int] | None = None,
    **other: TableColumn,
) -> None:
    """A table kept as a question keeps one, some of its columns others."""
    rows = agent_tables.rows_of(host, "SELECT * FROM price")
    steps = {"from": source, "do": []}
    columns = dict(rows.columns) | other
    agent_tables.keep_table(host, name, columns, steps, rows.through, sealed=sealed)


def file(columns: str = '{"T": ["score"]}', within: int = 0) -> StrategyFile:
    source = text(Rule("T", "score", names=1, keep=1), file="mine", within=within)
    return read_strategy(source.replace('{"T": ["score"]}', columns).encode())


def test_the_last_row_of_a_table_that_ended_counts_until_the_file_lets_it_go(
    host: Any, prices: Prices, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The table's rows end before the days it is asked for: without `rows_within` its newest
    stands on them, and with none allowed older than the day none does. Their age is counted in
    the sessions of the market the file's list is of, to the last that market has a price on."""
    kept(host)
    workspace = host.workspace_session.workspace
    hong_kong, later = market("XHKG"), LAST + timedelta(days=40)
    held = {None: LAST, "XHKG": later}
    monkeypatch.setattr(
        kept_tables, "sessions_held", lambda _, *, of=None: (DAYS[0], held[of and of.id])
    )
    monkeypatch.setattr(kept_tables, "ledger", lambda: opened()[::2])
    contents = checked(host, file())
    members, called = {LAST: ("a", "b")}, {"a": "KO", "b": "NVDA"}
    aged = read_strategy(file().source.replace(b"rows_within = 0", b"rows_within = 9"))

    shares = [
        kept_tables.of_a_try(workspace, one, contents).missed(members, called)["T"].share
        for one in (file(), aged)
    ]

    assert shares == [1.0, 0.0]
    abroad = replace(file(), universe="names: 0005.HK, 0700.HK")
    counted = Mock()
    monkeypatch.setattr(kept_tables, "TableDays", counted)
    kept_tables.of_a_try(workspace, abroad, contents)
    theirs = market_days.sessions(hong_kong, DAYS[0], later)
    assert counted.call_args.kwargs["sessions"].tolist() == theirs.tolist()


def opened() -> tuple[HostLog, Any, str]:
    log, workspace = history.opened_log()
    return log, history.data_root(), workspace


def checked(host: Any, strategy: StrategyFile) -> dict[str, str]:
    """What a check of the file bound, kept beside its bytes."""
    log, root, workspace = opened()
    found = kept_tables.bind(log.read, root, workspace, strategy)
    bound = {name: one.content for name, one in found.items()}
    folder = host.workspace_session.workspace / STRATEGY.checked
    keep_beside(folder, strategy, repr(bound).replace("'", '"').encode())
    return bound


def judged(host: Any, strategy: StrategyFile, *, first: date = DAYS[0]) -> str:
    """A try of the file entered on the rows its check bound, judged through the second day."""
    log, _, workspace = opened()
    checked(host, strategy)
    bound = kept_tables.entered(host.workspace_session.workspace, strategy)
    window = dict(FILE_ENTRY.window) | {
        "valid_from": first.isoformat(),
        "valid_to": DAYS[1].isoformat(),
    }
    entry = replace(FILE_ENTRY, file=strategy.hash, tables=bound, window=window)
    return tries.enter(log, workspace, entry, actor=ACTOR).trial_id


def deployed(host: Any, strategy: StrategyFile, *lacked: str, first: date = DAYS[0]) -> str:
    """A judged try with its verdict, which names the companies of its list the table lacked."""
    trial = judged(host, strategy, first=first)
    log, _, workspace = opened()
    tries.start(
        *(log, workspace, trial, strategy.hash),
        judge=FILE_ENTRY.judge,
        costs=FILE_ENTRY.costs,
        actor=ACTOR,
    )
    said = {"trial": trial, "tables": {"T": {"without": dict.fromkeys(lacked, 1)}}}
    digest = strategy_documents.publish(host.workspace_session.workspace, said)
    result = FileResult(
        *(
            digest,
            0.03,
            0.01,
            {who: dict.fromkeys(BOOK_MEASURES, 0.1) for who in ("strategy", "list")},
        ),
        years=[(2024, {"strategy": 0.1, "list": 0.1})],
        months=["2024-12"],
        monthly_returns=[0.02],
        sessions=504,
        tells=True,
    )
    record_result(log, workspace, trial, result, actor=ACTOR)
    return trial


@pytest.mark.parametrize(
    ("table", "columns", "code", "said"),
    [
        (None, '{"T": ["score"]}', "strategy.table_unknown", "T"),
        ({}, '{"T": ["rank"]}', "strategy.table_column_unknown", "rank"),
        (
            {"word": TableColumn(np.array(["a"] * 4, dtype=object))},
            *('{"T": ["word"]}', "strategy.table_column_unknown", "word holds no numbers"),
        ),
        (
            {"after_5": TableColumn(np.arange(4.0), 5, 5)},
            *('{"T": ["after_5"]}', "strategy.table_looks_ahead", "after_5 runs 5 sessions ahead"),
        ),
        (
            {"score": TableColumn(np.arange(4.0), None)},
            *('{"T": ["score"]}', "strategy.table_known_unsaid", "when score was known"),
        ),
        (
            {"symbol": TableColumn(np.array(["KO"] * 4, dtype=object))},
            *('{"T": ["score"]}', "strategy.table_rows_twice", f"two rows of KO on {DAYS[0]}"),
        ),
    ],
    ids=["no-table", "no-column", "words", "a-return-ahead", "known-unsaid", "two-rows-a-day"],
)
def test_a_check_refuses_what_no_day_may_read(
    host: Any, prices: Prices, table: Any, columns: str, code: str, said: str
) -> None:
    """By the table's name, before the file is asked for any day."""
    if table is not None:
        kept(host, **table)
    log, root, workspace = opened()
    with pytest.raises((StrategyRefused, DataError)) as refused:
        kept_tables.bind(log.read, root, workspace, file(columns))
    error = refused.value
    assert (error.code if isinstance(error, StrategyRefused) else error.failure.code) == code
    assert said in str(error)


def test_a_check_refuses_a_company_under_two_symbols_as_the_judge_does(
    host: Any, prices: Prices
) -> None:
    kept(host)
    checked(host, file())
    prices.borne = {name: [(date.min, "one")] for name in prices.names}
    with pytest.raises(DataError, match="two rows of") as refused:
        checked(host, file())
    assert refused.value.failure.code == "strategy.table_rows_twice"


@pytest.mark.parametrize(
    ("exchange", "listed"),
    [("XHKG", "names: 0005.HK, 0700.HK"), ("XNYS", "names: BRK-B, SPY")],
)
def test_a_table_of_positions_names_a_holding_as_its_exchange_does(
    host: Any, exchange: str, listed: str
) -> None:
    """A Hong Kong name keeps its suffix, and a share class its dash."""
    _, root, workspace = opened()
    rows = agent_tables.rows_of(host, "SELECT * FROM price")
    names = np.resize(
        ["00700.HK", "0005.HK"] if exchange == "XHKG" else ["BRK.B", "SPY"],
        len(rows.columns["symbol"].values),
    )
    given = TableColumn(np.ones(len(names)))
    kept(host, "Seen", symbol=TableColumn(names), weight=given, given=given)
    folder = host.workspace_session.workspace
    folder.mkdir(exist_ok=True)
    made = kept_tables.new_by_positions(
        folder, "seen", {}, "Seen", "weight", root=root, ident=workspace
    )
    assert made["status"] == "WRITTEN", made
    written = read_strategy((folder / STRATEGY.shown("seen")).read_bytes())
    assert written.universe == listed


def listed(day: str, **symbols: str) -> dict[str, Any]:
    """A version of the workspace's list as it is registered: each company with its symbol."""
    listings = [
        {"listing_id": one, "symbol": symbol, "provider_symbol": symbol.replace(".", "-")}
        for one, symbol in symbols.items()
    ]
    profile = {"manifest_as_of": day, "calendar_id": "XNYS_XNAS"}
    return {"profile": profile, "listings": listings}


def registered(*versions: dict[str, Any]) -> int:
    """The workspace's list in its versions, each known from its own moment; the moment before the
    last."""
    log, _, workspace = opened()
    name, before = f"{workspace}/us-current-index-research", 0
    for at, spec in enumerate(versions, 1):
        before = log.clock()
        with log.unit() as con:
            words = "The workspace's list."
            define_in(log, con, "universe", name, words, spec, workspace=workspace, version=at)
    return before


@pytest.mark.parametrize(
    ("by_day", "x"),
    [
        pytest.param(False, [(date.min, "two")], id="the-markets-views-name-it-alike-on-all-days"),
        pytest.param(
            True,
            [(date(2018, 1, 2), "one"), (date(2020, 7, 1), None), (date(2024, 9, 3), "two")],
            id="a-file-has-the-symbol-of-the-day",
        ),
    ],
)
def test_a_symbol_is_the_companys_that_bore_it_as_the_lists_were_known_then(
    host: Any, by_day: bool, x: list[tuple[date, str | None]]
) -> None:
    """X was one company's until July 2020, and is another's now, first seen here in 2024; Q's
    first one left the list. The rows were made before a third company took X."""
    made_us = registered(
        listed("2018-01-02", one="X", two="Y", berk="BRK.B", gone="Q"),
        listed("2020-07-01", one="Z", two="Y", berk="BRK.B", after="Q"),
        listed("2024-09-03", one="Z", two="X", berk="BRK.B", after="Q"),
        listed("2025-01-02", one="Z", two="W", three="X", berk="BRK.B"),
    )
    log, _, workspace = opened()
    rows = strategy_tables.KeptRows(
        *("T", "blake3:t", ("score",), np.array([DAYS[0]] * 4, dtype="datetime64[D]")),
        *(np.array(["X", "Y", "BRK-B", "Q"], dtype=object), np.ones((4, 1)), 0),
        by_day=by_day,
        named_us=made_us,
    )

    found = strategy_tables.bearers(log.read, workspace, rows, (), {})

    first = date(2018, 1, 2)
    q = [(first, "gone"), (date(2020, 7, 1), "after")] if by_day else [(date.min, "after")]
    berk = [(first if by_day else date.min, "berk")]
    y = [(first, "two"), (date(2024, 9, 3), None)] if by_day else [(first, "two")]
    assert found == {"X": x, "Y": y, "BRK-B": berk, "Q": q}


def test_a_file_s_row_of_a_day_between_two_owners_is_nobody_s_at_check_judge_and_work(
    host: Any, prices: Prices, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One gives up KO on the second day, and two, NVDA until then, is first seen with it on the
    third: the second day's row of KO is not two's, which has its own as NVDA."""
    monkeypatch.setattr(kept_tables, "bearers", strategy_tables.bearers)
    monkeypatch.setattr(kept_tables, "sessions_held", lambda _, *, of=None: (DAYS[0], LAST))
    registered(
        listed(str(DAYS[0]), one="KO", two="NVDA"),
        listed(str(DAYS[1]), one="Z", two="NVDA"),
        listed(str(DAYS[2]), one="Z", two="KO"),
    )
    prices.days = DAYS
    kept(host, source="D:/mine.csv")
    trial = deployed(host, file())  # its check found no company twice on a day
    members, called = {day: ("one", "two") for day in DAYS}, {"one": "Z", "two": "KO"}
    contents = tries.entry_of(opened()[0], trial).params["tables"]
    judge = kept_tables.of_a_try(host.workspace_session.workspace, file(), contents)

    known_us = opened()[0].clock()
    kept(host, source="D:/mine.csv", sealed=(LAST.isoformat(), known_us))
    work = kept_tables.of_the_day(host, file(), trial, LAST, known_us)

    for tables_read in (judge, work):
        assert tables_read is not None
        assert tables_read.missed(members, called)["T"].names == {"Z": 2}


def test_a_judge_takes_the_rows_the_check_bound_and_no_newer(host: Any, prices: Prices) -> None:
    """Other rows under the name stop it with both, until the file is checked again; the same rows
    made again do not. The body a try is entered on is held from that moment."""
    kept(host)
    first = checked(host, file())
    kept(host)
    workspace = host.workspace_session.workspace
    assert kept_tables.entered(workspace, file())["T"].content == first["T"]

    prices.off = 1.0
    kept(host)
    with pytest.raises(StrategyRefused, match=r"strategy\.table_moved") as moved:
        kept_tables.entered(workspace, file())
    second = checked(host, file())
    trial = judged(host, file())

    assert all(one["T"].rpartition(":")[2][:12] in str(moved.value) for one in (first, second))
    log, root, ident = opened()
    made = tables.held(log, root, ident, "T")
    held_by = "SELECT root_id FROM live_ref WHERE artifact_id = ? AND root_kind = 'pin'"
    assert [tuple(row) for row in log.read(held_by, (made.artifact,))] == [(trial,)]
    assert not tables.pinned(log.read, made.artifact)
    assert tries.entry_of(log, trial).params["tables"] == second


def test_a_table_let_go_between_the_check_and_the_judge_says_how_to_go_on(
    host: Any, prices: Prices
) -> None:
    kept(host)
    checked(host, file())
    log, root, ident = opened()
    made = tables.held(log, root, ident, "T")
    log.record("artifact.collected", ("artifact", made.artifact), workspace=ident)
    made.body.unlink()

    with pytest.raises(StrategyRefused, match=r"strategy\.table_let_go"):
        kept_tables.entered(host.workspace_session.workspace, file())


def test_a_try_holds_its_rows_for_thirty_days_and_one_that_passed_for_good(
    host: Any, prices: Prices
) -> None:
    kept(host)
    lost = judged(host, file())
    passed = judged(host, file(within=1))
    log, root, ident = opened()
    made = tables.held(log, root, ident, "T")
    for trial, strategy in ((lost, file()), (passed, file(within=1))):
        run = {"judge": FILE_ENTRY.judge, "costs": FILE_ENTRY.costs}
        tries.start(log, ident, trial, strategy.hash, **run, actor=ACTOR)
        tries.fail(log, ident, trial, tries.FileFault.REFUSED_ANSWER, actor=ACTOR)

    def holds() -> int:
        ((count,),) = log.read(
            "SELECT count(*) FROM live_ref WHERE artifact_id = ? AND root_kind = 'pin'",
            (made.artifact,),
        )
        return int(count)

    governance.let_go_judged(log, log.clock() - governance.JUDGED // timedelta(microseconds=1))
    before = holds()
    kept_tables.keep_for_good(tries.entry_of(log, passed).params["tables"])
    governance.let_go_judged(log, log.clock() + 1)

    assert (before, holds(), tables.pinned(log.read, made.artifact)) == (2, 1, True)


def test_two_strategies_on_one_table_ask_for_its_day_once(host: Any, prices: Prices) -> None:
    """The first makes it from what was known when the update sealed its inputs; the other, asked at
    the same moment, takes what it made. Both read the day's own row."""
    kept(host)
    asked = {deployed(host, one): one for one in (file(), file(within=1))}
    prices.days, prices.asked = DAYS, []

    def day(trial: str, known_us: int = 77) -> Any:
        return kept_tables.of_the_day(host, asked[trial], trial, LAST, known_us)

    with ThreadPoolExecutor(2) as both:
        found = list(both.map(day, asked))

    assert prices.asked == [77]
    assert found[0].contents == found[1].contents
    log, root, ident = opened()
    made = tables.found(log.read, root, ident, "T", sealed=(LAST.isoformat(), 77))
    assert (made.through, made.content) == (LAST.isoformat(), found[0].contents["T"])
    assert made.blocks is not None

    day(next(iter(asked)), 78)  # another update of that day, sealed since, reads for itself
    day(next(iter(asked)))
    assert prices.asked == [77, 78]
    assert tables.found(log.read, root, ident, "T", sealed=(LAST.isoformat(), 78)) is not None


def _past(prices: Prices) -> None:
    prices.days, prices.off = DAYS, 1.0


def _stands_still(prices: Prices) -> None:
    prices.days = DAYS[:2]


def _breaks(prices: Prices) -> None:
    prices.days, prices.broken = DAYS, True


@pytest.mark.parametrize(
    ("since", "source", "code", "said"),
    [
        (_past, "SELECT 1", "strategy.table_changed_its_past", "was judged, and"),
        (_stands_still, "SELECT 1", "strategy.table_not_of_the_day", f"its last is {DAYS[1]}"),
        (_breaks, "SELECT 1", "strategy.table_not_built", "no column score"),
        (_past, "D:/mine.csv", "strategy.table_has_no_recipe", "from a file or a script"),
    ],
    ids=["another-past", "no-row-of-the-day", "cannot-be-made", "no-steps"],
)
def test_a_day_whose_table_is_not_right_is_not_asked(
    host: Any,
    prices: Prices,
    since: Callable[[Prices], None],
    source: str,
    code: str,
    said: str,
) -> None:
    """The strategy's day waits by a name that says which table and why, and the table stays the one
    its name stood for."""
    kept(host, source=source)
    trial = deployed(host, file())
    stood = checked(host, file())
    since(prices)
    with pytest.raises(DataError, match=said) as refused:
        kept_tables.of_the_day(host, file(), trial, LAST, 77)
    assert refused.value.failure.code == code
    assert checked(host, file()) == stood


def test_a_changed_past_is_told_by_both_bodies_and_the_first_day_it_differs_on(
    host: Any, prices: Prices
) -> None:
    """A row corrected on the first day holds a file judged over it, and none judged from the
    second day on, which read the newer row."""
    kept(host)
    held = deployed(host, file())
    free = deployed(host, file(within=1), first=DAYS[1])
    was = checked(host, file())["T"]
    prices.days, prices.corrected = DAYS, {DAYS[0]: 5.0}

    with pytest.raises(DataError) as refused:
        kept_tables.of_the_day(host, file(), held, LAST, 77)
    assert checked(host, file())["T"] == was
    going_on = kept_tables.of_the_day(host, file(within=1), free, LAST, 77)

    assert going_on is not None
    told = str(refused.value)
    assert all(one.rpartition(":")[2][:12] in told for one in (was, going_on.contents["T"]))
    assert f"differs from {DAYS[0]} on" in told


@pytest.mark.parametrize("lacked", [(), ("GONE",)], ids=["none-lacked", "one-lacked"])
def test_each_side_of_the_comparison_reads_the_lists_once(
    host: Any, prices: Prices, monkeypatch: pytest.MonkeyPatch, lacked: tuple[str, ...]
) -> None:
    """For its rows and the names the judged table lacked together, with the listings of the older
    prices as each side knew them, and the day asks no more."""
    kept(host)
    trial = deployed(host, file(), *lacked)
    monkeypatch.setattr(kept_tables, "bearers", strategy_tables.bearers)
    prices.days, asked, read = DAYS, [], HostLog.read

    def counted(log: HostLog, sql: str, *given: Any) -> Any:
        asked.append("$.listings" in sql)
        return read(log, sql, *given)

    older: list[int] = []
    monkeypatch.setattr(history, "older_listings", lambda at: older.append(at) or {})
    monkeypatch.setattr(HostLog, "read", counted)
    assert kept_tables.of_the_day(host, file(), trial, LAST, 77) is not None
    assert sum(asked) == 2
    assert len(older) == 2 and older[-1] == 77


def test_a_past_members_symbol_that_passed_on_since_changes_no_past(
    host: Any, prices: Prices, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The company that left is called by its number once another has its symbol, and the listing of
    its older prices says it is the one the file was judged on."""
    kept(host)
    trial = deployed(host, file())
    monkeypatch.setattr(kept_tables, "bearers", strategy_tables.bearers)
    monkeypatch.setattr(
        history,
        "older_listings",
        lambda moment: {"NVDA.US" if moment == 77 else "NVDA": ["filing/US"]},
    )
    prices.days, prices.names = DAYS, ("KO", "NVDA.US")

    found = kept_tables.of_the_day(host, file(), trial, LAST, 77)
    assert found is not None and SimpleNamespace(**found.known).T == 0


def test_a_split_since_moves_no_past_and_a_new_name_is_no_other_row(
    host: Any, prices: Prices, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rows that differ in their last digits alone are the ones that were judged, and a company that
    joined the list since brings its past with it. One that was on the list then, and had no row,
    would have been ranked by the past it has now."""
    kept(host)
    trial, gap = deployed(host, file()), deployed(host, file(within=1), "NEW")
    read = prices.read

    def later(**asked: Any) -> dict[str, Any]:
        told = read(**asked)
        rows = pq.read_table(asked["to"]).to_pylist()
        rows = [row | {"score": row["score"] * (1 + 1e-13)} for row in rows]
        rows += [{"day": day, "symbol": "NEW", "score": 9.0} for day in DAYS]
        pq.write_table(pa.Table.from_pylist(rows), asked["to"])
        return told

    prices.days = DAYS
    monkeypatch.setattr(history, "read_table", later)
    found = kept_tables.of_the_day(host, file(), trial, LAST, 77)
    assert found is not None and SimpleNamespace(**found.known).T == 0

    with pytest.raises(DataError, match="was judged, and") as refused:
        kept_tables.of_the_day(host, file(within=1), gap, LAST, 77)
    assert refused.value.failure.code == "strategy.table_changed_its_past"


@pytest.mark.parametrize(("names", "says"), [(1, "the 1 name with"), (20, "the 20 names with")])
def test_a_rule_is_said_with_the_form_its_count_takes(names: int, says: str) -> None:
    said = rule_said(asdict(Rule("T", "score", names=names, keep=max(names, 5))))
    assert says in said["en"] and f"前 {names} 只" in said["zh-CN"]
