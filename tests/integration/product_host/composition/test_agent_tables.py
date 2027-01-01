"""What the Host hands an agent's blocks and keeps of theirs (composition.agent_tables)."""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import replace
from datetime import date
from types import SimpleNamespace
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from alphalattice.control.product_host.composition import agent_tables
from alphalattice.foundation.data_layer import history, sql_read, table_rows, tables
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.root import create_data_root
from alphalattice.foundation.market_data_ops.storage.duckdb import RawMarket
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
)
from alphalattice.kernel import storage
from alphalattice.kernel.storage import hold
from alphalattice.protocols.plugin_contract.readers import (
    ModelOrigin,
    NotHeld,
    TableBars,
    TableColumn,
)

TEST_SOURCE = "src/alphalattice/control/product_host/composition/agent_tables.py"
DAYS = [date(2026, 11, 25), date(2026, 11, 27), date(2026, 11, 30)]
"""Three sessions in a row, Thanksgiving between the first two."""


@pytest.fixture
def host(tmp_path, monkeypatch):
    """A log and data root as the Host holds them, and prices of two shares and SPY."""
    root = tmp_path / "data"
    create_data_root(root)
    asked: list[str] = []

    def read_table(*, statement: str, to: Any, at_most: int, **_: Any) -> dict[str, Any]:
        asked.append(statement)
        names = ("SPY",) if "symbol IN ('SPY')" in statement else ("KO", "SPY", "NVDA")
        rows = [(day, name) for day in DAYS for name in names]
        held = {
            "day": pa.array([day for day, _ in rows]),
            "symbol": [name for _, name in rows],
            "total_return": [0.01 * at for at in range(len(rows))],
            "traded": pa.array([1000 * at for at in range(len(rows))]),
        }
        if "AS traded, close" in statement:
            held["close"] = [float(at) if at != 3 else None for at in range(len(rows))]
        pq.write_table(pa.table(held), to)
        columns = [{"name": name, "known": 0, "hides": []} for name in held]
        columns[-1]["known"] = None
        return {"rows": len(rows), "columns": columns, "through": "2026-11-30", "notes": ["a note"]}

    goal = SimpleNamespace(goal_id="goal-1")
    goals = SimpleNamespace(
        attributed_goal=lambda sent: goal if sent is not None and sent.goal_id else None
    )
    with HostLog.open(root) as log:
        log.record("workspace.created", ("workspace", "w1"), {"name": "w1"}, workspace="w1")
        monkeypatch.setattr(history, "opened_log", lambda: (log, "w1"))
        monkeypatch.setattr(history, "data_root", lambda: root)
        monkeypatch.setattr(history, "read_table", read_table)
        monkeypatch.setattr(agent_tables, "free_floor_shortfall", lambda _root: 0)
        yield SimpleNamespace(
            goals=goals,
            asked=asked,
            root=root,
            workspace_session=SimpleNamespace(workspace=root / "workspace"),
        )


def _where() -> tuple[HostLog, Any, str]:
    log, workspace = history.opened_log()
    return log, history.data_root(), workspace


@pytest.mark.proves("product_host.a_table_goes_through_the_host_and_comes_back")
def test_a_kept_table_comes_back_as_it_was_made(host, monkeypatch):
    rows = agent_tables.rows_of(host, "SELECT * FROM price")
    assert (rows.through, rows.notes) == ("2026-11-30", ("a note",))
    assert {*DAYS} <= {*rows.sessions.tolist()}, "each of its days is a session"
    assert [rows.columns[one].known for one in ("total_return", "traded")] == [0, None]
    made = dict(rows.columns) | {
        "after_5": TableColumn(np.r_[np.nan, np.arange(8.0)], 5, 5, ("shares_today",)),
        "sector": TableColumn(np.array(["Energy", None, "Utilities"] * 3, dtype=object)),
        "score": TableColumn(
            np.arange(9.0), hides=("told_by_file",), made_by=ModelOrigin(DAYS[0], "Reader")
        ),
    }
    kept = agent_tables.keep_table(host, "mine", made, rows.steps, rows.through)
    assert (kept.kept, kept.moved) == ("SEVEN_DAYS", False)
    back = agent_tables.rows_of(host, "MINE")
    assert (back.name, back.steps, back.through) == ("MINE", rows.steps, rows.through)
    for name, one in made.items():
        same = back.columns[name]
        assert (same.known, same.spans, same.hides) == (one.known, one.spans, one.hides)
        assert same.made_by == one.made_by
        np.testing.assert_array_equal(same.values, one.values)
    again = agent_tables.keep_table(host, "mine", made, rows.steps, rows.through, always=True)
    assert (again.kept, again.moved) == ("ALWAYS", False)
    monkeypatch.setattr(table_rows, "AT_ONCE", 2)  # the same rows, laid out otherwise in the file
    before = tables.held(*_where(), "mine").body.read_bytes()
    turned = agent_tables.keep_table(host, "mine", made, rows.steps, rows.through)
    assert tables.held(*_where(), "mine").body.read_bytes() != before
    assert turned.moved is False
    other = dict(rows.columns)
    assert agent_tables.keep_table(host, "mine", other, rows.steps, rows.through).moved is True
    assert not list((host.root / "staging").iterdir())

    # What a person's own returns were said to be the best of stays with those very rows.
    again = {name: replace(one, values=one.values.copy()) for name, one in rows.columns.items()}
    told = [agent_tables.tries_told(host, of, n) for of, n in ((rows.columns, 6), (again, 2))]
    assert [*told, agent_tables.tries_told(host, again, None)] == [6, 6, 6]
    assert agent_tables.tries_told(host, {"day": rows.columns["day"]}, None) == 1


@pytest.mark.proves("product_host.a_table_goes_through_the_host_and_comes_back")
def test_prices_stop_where_none_came_for_five_sessions_to_the_end():
    """Four sessions without one are no stop, nor is a gap that ends, nor a name never held; and
    days the market has no price on are no sessions without one."""
    returns = np.zeros((17, 5))
    returns[8:, 0] = returns[11:, 1] = returns[4:12, 2] = returns[:, 3] = returns[15:] = np.nan
    market = np.r_[np.zeros(15), np.nan, np.nan]
    bars = TableBars(returns, returns, market, 0)
    assert agent_tables._ends(bars).tolist() == [7, -1, -1, -1, -1, 14]
    assert agent_tables._ends(replace(bars, returns=returns[:, 4:], traded=returns[:, 4:])) is None
    assert agent_tables._ends(replace(bars, market=np.full(17, np.nan))) is None


@pytest.mark.proves("product_host.a_table_goes_through_the_host_and_comes_back")
def test_a_whole_number_beyond_double_precision_stays_whole(host, monkeypatch):
    asked = (
        "SELECT DATE '2026-11-25' AS day, 'KO' AS symbol, sum(n) AS whole, 1.5::DOUBLE AS plain"
        " FROM (VALUES (9007199254740992::BIGINT), (1::BIGINT)) AS x(n)"
    )

    def sql(*, statement, to, at_most, factors, cutoff_us=None, **options):
        assert cutoff_us is None
        with storage.memory() as connection:
            return sql_read.table(
                connection, statement=statement, file=to, at_most=at_most, **options
            )

    monkeypatch.setattr(history, "read_table", sql)
    fresh = agent_tables.rows_of(host, asked)
    assert int(fresh.columns["whole"].values[0]) == 9007199254740993
    assert fresh.columns["plain"].values[0] == 1.5
    legacy = agent_tables.rows_of(host, asked, exact=False)
    agent_tables.keep_table(host, "older", legacy.columns, legacy.steps, legacy.through)
    agent_tables.keep_table(host, "newer", fresh.columns, fresh.steps, fresh.through)
    original = tables.held(*_where(), "older")
    older = agent_tables.rows_of(host, "older")
    newer = agent_tables.rows_of(host, "newer")
    assert older.columns["whole"].values[0] == 9007199254740992.0
    assert int(newer.columns["whole"].values[0]) == 9007199254740993
    again = agent_tables.rows_of(host, older.steps["from"], exact=older.steps.get("exact", False))
    assert not agent_tables.keep_table(
        host, "older", again.columns, older.steps, older.through
    ).moved
    assert tables.held(*_where(), "older").content == original.content


@pytest.mark.proves("product_host.a_table_goes_through_the_host_and_comes_back")
def test_a_table_being_made_is_held_from_a_hosts_start(host, monkeypatch):
    """A start clears the staging nobody holds, and may run beside the first question."""
    read, held = history.read_table, []

    def read_table(*, to: Any, **how: Any) -> dict[str, Any]:
        held.append(hold(to.parent.with_suffix(".lock")) is None)
        return read(to=to, **how)

    monkeypatch.setattr(history, "read_table", read_table)
    agent_tables.rows_of(host, "SELECT * FROM price")
    assert held == [True]
    assert not list((host.root / "staging").iterdir())


@pytest.mark.proves("product_host.a_table_goes_through_the_host_and_comes_back")
def test_a_table_kept_without_the_hash_of_its_rows_is_compared_by_its_body(host, monkeypatch):
    """As one kept by an earlier build is; with its body gone too, nothing says that it moved."""
    rows = agent_tables.rows_of(host, "SELECT * FROM price")
    made = dict(rows.columns) | {
        "after_5": TableColumn(np.r_[np.nan, np.arange(8.0)], 5, 5),
        "sector": TableColumn(np.array(["Energy", None, "Utilities"] * 3, dtype=object)),
    }
    agent_tables.keep_table(host, "mine", made, rows.steps, rows.through)
    held = tables.held

    def again(columns: dict[str, TableColumn], **gone: Any) -> bool | None:
        with monkeypatch.context() as patch:
            asked = iter([gone | {"content": None}])
            patch.setattr(tables, "held", lambda *of: replace(held(*of), **next(asked, {})))
            patch.setattr(tables, "require_name", lambda *_: None)
            return agent_tables.keep_table(host, "mine", columns, rows.steps, rows.through).moved

    assert again(made) is False
    assert again(made, body=None) is None
    assert again(dict(rows.columns)) is True


@pytest.mark.proves("product_host.a_table_goes_through_the_host_and_comes_back")
def test_a_table_that_cannot_be_read_or_kept_says_why(host, monkeypatch, tmp_path):
    rows = agent_tables.rows_of(host, "WITH a AS (SELECT 1) SELECT * FROM price")
    agent_tables.keep_table(host, "mine", rows.columns, rows.steps, None)
    for ask, code in (
        (lambda: agent_tables.rows_of(host, "yours"), "table.unknown"),
        (lambda: agent_tables.rows_of(host, "D:/no such/file.csv"), "table.file_missing"),
        (lambda: agent_tables.rows_of(host, "what rose most?"), "table.source_unreadable"),
        (
            lambda: agent_tables.keep_table(host, "mine", rows.columns, {"from": "x"}, None),
            "table.name_taken",
        ),
        (
            lambda: agent_tables.keep_table(host, "../x", rows.columns, rows.steps, None),
            "table.name_invalid",
        ),
    ):
        with pytest.raises(NotHeld) as refused:
            ask()
        assert str(refused.value) == code
    path = tmp_path / "it's mine" / "surprises.csv"
    path.parent.mkdir()  # a quote in its folder's name is part of the path and ends nothing
    path.write_text("Ticker,Date,surprise\nKO,2026-11-30,0.5\nKO,2026-11-27,\n", encoding="utf-8")
    own = agent_tables.rows_of(host, str(path))
    assert set(own.columns) == {"symbol", "day", "surprise"}
    assert (own.columns["surprise"].known, own.through) == (None, None)
    np.testing.assert_array_equal(own.columns["surprise"].values, [0.5, np.nan])
    assert own.sessions[0] <= np.datetime64("2026-10-27"), "where a month's return began"
    path.write_text("Date,ret\n1993-01-29,0.5\n1993-02-26,0.1\n", encoding="utf-8")
    assert str(agent_tables.rows_of(host, str(path)).sessions[0]) == "1993-01-04"
    path.write_text("Date,ret\n1992-12-31,0.5\n1993-01-29,0.1\n", encoding="utf-8")
    with pytest.raises(NotHeld, match=r"table\.before_calendar") as refused:
        agent_tables.rows_of(host, str(path))
    assert refused.value.said == {"asked": "1992-12-31", "first": "1993-01-04"}
    monkeypatch.setattr(agent_tables, "free_floor_shortfall", lambda _root: 1)
    assert agent_tables.keep_table(host, "full", rows.columns, rows.steps, None).kept == "NOT_KEPT"
    monkeypatch.setattr(agent_tables, "AT_MOST", 10)
    monkeypatch.setattr(agent_tables, "free_floor_shortfall", lambda _root: 0)
    with pytest.raises(NotHeld, match=r"table\.too_large"):
        agent_tables.keep_table(host, "full", rows.columns, rows.steps, None)


@pytest.mark.proves("product_host.a_table_goes_through_the_host_and_comes_back")
def test_the_bars_stand_a_row_a_session_with_the_days_around_them(host, monkeypatch):
    bars = agent_tables.bars_of(host, ["KO", "NVDA"], DAYS[1], DAYS[1], before=1, ahead=2)
    assert (bars.at, bars.returns.shape) == (1, (4, 2))
    np.testing.assert_allclose(bars.returns[:3], [[0.0, 0.02], [0.03, 0.05], [0.06, 0.08]])
    np.testing.assert_allclose(bars.market[:3], [0.01, 0.04, 0.07])
    assert np.isnan(bars.returns[3]).all()
    assert "BETWEEN DATE '2026-11-25' AND DATE '2026-12-01'" in host.asked[-1]

    counted = agent_tables.bars_of(
        host, ["KO", "NVDA"], DAYS[0], DAYS[1], ahead=2, include_prices=True
    )
    assert counted.sessions.tolist() == [*DAYS, date(2026, 12, 1)]
    assert counted.through == "2026-11-30"
    assert counted.priced.tolist() == [[True, True], [False, True], [True, True], [False, False]]

    import duckdb  # lazy: the named roster uses the store's provider aliases

    active = {"listing-one": "NVDA", "listing-two": "META"}
    manifest = SimpleNamespace(
        revision_sha256="revision",
        listings=[SimpleNamespace(listing_id=key, symbol=name) for key, name in active.items()],
    )
    with duckdb.connect() as connection:
        connection.register(
            "aliases",
            pa.table(
                {
                    "listing_id": [*active, "listing-two", "listing-two"],
                    "provider_symbol": ["NVDA", "META", "FB", "NVDA"],
                    "provider": ["fixture"] * 4,
                    "effective_from": pa.nulls(4, type=pa.date32()),
                    "effective_to": pa.nulls(4, type=pa.date32()),
                    "lifecycle_state": ["ACTIVE"] * 4,
                }
            ),
        )
        source = SimpleNamespace(
            research_listing_sources=lambda _: dict.fromkeys(active, "revision"),
            market_reads=lambda **_: nullcontext((connection, {"mappings": "aliases"})),
        )
        monkeypatch.setattr(agent_tables, "MarketDataRepository", lambda _: source)
        monkeypatch.setattr(agent_tables, "workspace_manifest", lambda _: manifest)
        named = agent_tables.rows_of(
            host,
            "list",
            roster_days=DAYS,
            roster_names=["META"],
            resolve_names=["FB", "META", "NVDA", "UNKNOWN"],
        )
        assert named.columns["listing_id"].values.tolist() == ["listing-two"] * len(DAYS)
        assert named.listing_matches == {
            "FB": ("listing-two",),
            "META": ("listing-two",),
            "NVDA": ("listing-one", "listing-two"),
            "UNKNOWN": (),
        }
        with pytest.raises(NotHeld, match=r"table\.coverage_keys_differ"):
            agent_tables.rows_of(host, "list", roster_days=DAYS, roster_names=["NVDA"])

        def recorded_prices(workspace, listings, first, through, *, asked_for):
            assert workspace == host.workspace_session.workspace
            assert (listings, first, through, asked_for) == (["listing-two"], DAYS[0], DAYS[-1], ())
            return {
                "listing-two": SimpleNamespace(
                    sessions=np.array([DAYS[0], DAYS[-1]], dtype="datetime64[D]"),
                    total_return=np.array([1.0, 1.2]),
                )
            }

        monkeypatch.setattr(agent_tables, "listing_prices", recorded_prices)
        keyed = agent_tables.bars_of(
            host,
            ["listing-two"],
            DAYS[0],
            DAYS[-1],
            include_prices=True,
            listing_ids=["listing-two"],
        )
        np.testing.assert_allclose(keyed.worth[:, 0], [1.0, np.nan, 1.2])
        raw_reads = []

        def raw_market(listings, *, first, through):
            raw_reads.append((listings, first, through))
            if "unbound" in listings:
                raise ValueError("listing has no provider mapping")
            if "missing-key" in listings:
                raise KeyError("missing-key")
            return RawMarket(
                bars={
                    "listing-two": pa.table(
                        {
                            "session_date": [DAYS[0], DAYS[-1]],
                            "close": [100.0, 50.0],
                            "volume": [1000, 1300],
                        }
                    )
                },
                actions={"listing-two": (SimpleNamespace(effective_date=date(2026, 11, 28)),)},
                revision="retained",
            )

        source.raw_market = raw_market
        monkeypatch.setattr(agent_tables, "market_store", lambda market: market)
        inspection = agent_tables.bars_of(
            host,
            ["listing-two"],
            DAYS[1],
            DAYS[-1],
            before=1,
            listing_ids=["listing-two"],
            inspect_prices=True,
        )
        assert raw_reads == [(("listing-two",), DAYS[0], DAYS[-1])]
        assert inspection.inspection.actions[:, 0].tolist() == [False, False, True]
        assert inspection.priced[:, 0].tolist() == [True, False, True]
        np.testing.assert_allclose(inspection.inspection.close[:, 0], [100, np.nan, 50])

        def projected(market, read):
            assert market is source
            held = read()
            assert held.bars["listing-two"].column("session_date").to_pylist() == [DAYS[-1]]
            return {
                "listing-two": SimpleNamespace(
                    sessions=np.array([DAYS[-1]], dtype="datetime64[D]"),
                    total_return=np.array([1.2]),
                )
            }

        monkeypatch.setattr(agent_tables, "project_held_prices", projected)
        raw_reads.clear()

        def ranges(listings, *, through):
            assert (listings, through) == (["unbound"], DAYS[-1])
            return {}

        source.listing_raw_ranges = ranges
        shared = agent_tables.bars_of(
            host,
            ["listing-two", "unbound"],
            DAYS[0],
            DAYS[-1],
            listing_ids=["listing-two", "unbound"],
            inspect_prices=True,
            share_coverage=True,
            coverage_only=["unbound"],
        )
        covered = shared.coverage(["listing-two", "unbound"], DAYS[1], DAYS[-1], 0)
        np.testing.assert_allclose(covered.worth[:, 0], keyed.worth[1:, 0])
        assert np.isnan(covered.worth[:, 1]).all()
        assert covered.through == keyed.through
        assert raw_reads == [(("listing-two",), DAYS[0], DAYS[-1])]
        for unavailable in ("unbound", "missing-key"):
            with pytest.raises(NotHeld, match=r"table\.coverage_prices_not_held"):
                agent_tables.bars_of(
                    host,
                    [unavailable],
                    DAYS[0],
                    DAYS[-1],
                    listing_ids=[unavailable],
                    inspect_prices=True,
                )


@pytest.mark.proves("product_host.a_table_goes_through_the_host_and_comes_back")
def test_a_look_is_counted_in_its_goal_or_else_its_session(host):
    def looked(**sent: str) -> int:
        token = REQUEST_PROVENANCE.set(RequestProvenance(vendor="codex", **sent))
        try:
            return agent_tables.look_ahead(host, 5)
        finally:
            REQUEST_PROVENANCE.reset(token)

    in_goal = [looked(session=one, goal_id="goal-1") for one in ("a", "b")]
    assert (in_goal, looked(session="a"), looked(session="b")) == ([1, 2], 1, 1)
    assert agent_tables.look_ahead(host, 5) == 1
