"""The reading surface the Host opens at start: views.sql over the log in DuckDB, and `compare`."""

from __future__ import annotations

import csv
import errno
import itertools
import json
import math
import shutil
import sqlite3
import statistics
import uuid
import weakref
from contextlib import closing, nullcontext
from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition.portfolio_updates import record_forward_days
from alphalattice.control.product_host.composition.research_history import as_of_us
from alphalattice.foundation.data_layer import (
    asking,
    create_data_root,
    history,
    market_health,
    reading,
    return_series,
    sql_read,
    taken,
)
from alphalattice.foundation.data_layer import history_forward_record as forward_record
from alphalattice.foundation.data_layer import lessons as lessons_owner
from alphalattice.foundation.data_layer import log as log_module
from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.factor_view import Factors
from alphalattice.foundation.data_layer.log import HostLog, envelope, uuid7
from alphalattice.foundation.data_layer.member_days import FILING_COLUMNS
from alphalattice.foundation.data_layer.project import lineage, recipe_key
from alphalattice.foundation.data_layer.reading import compare, reading_session
from alphalattice.foundation.data_layer.store import as_columns, stage
from alphalattice.foundation.feature_engine.storage.lake_values import (
    BUILT,
    RECEIPTS,
    PartRows,
    publish,
    told_after,
)
from alphalattice.foundation.feature_engine.storage.value_reads import ValueRows
from alphalattice.interface.local_application.answers import ResearchHistoryAnswer
from tests._support.history_fixtures import open_store_fixture
from tests.integration.data_layer import test_project as project_fixture
from tests.integration.data_layer.analytics_view_values import EXPECTED
from tests.integration.data_layer.test_project import (
    AGENT,
    PERSON,
    T0,
    _aftermath,
    _define,
    _research,
)

TEST_SOURCE = "src/alphalattice/foundation/data_layer/reading.py"


@pytest.mark.proves("data_layer.daily_market_health_counts_catalog_failures")
@pytest.mark.parametrize(
    ("bars", "actions", "expected"),
    [
        pytest.param([("l1", 0), ("l2", 0)], ["split"], (0, 0, 0, 0, 0), id="fresh"),
        pytest.param([("l1", -1), ("l2", 0)], [], (1, 0, 0, 0, 0), id="one-name-stale"),
        pytest.param([("l1", -1), ("l2", -1), ("asked", 0)], [], (2, 0, 0, 0, 0), id="stale"),
        pytest.param([("l1", 0), ("l2", 0), (None, 0)], [], (0, 1, 0, 0, 0), id="null-key"),
        pytest.param([("l1", 0), ("l1", 0), ("l2", 0)], [], (0, 0, 1, 0, 0), id="duplicate-key"),
        pytest.param([("l1", 0), ("l2", 0)], ["UNKNOWN"], (0, 0, 0, 1, 0), id="invalid-value"),
        pytest.param([("l1", 0), ("l2", 0), ("orphan", 0)], [], (0, 0, 0, 0, 1), id="orphan"),
    ],
)
def test_daily_market_health_counts_the_named_catalog_failures(
    monkeypatch, bars, actions, expected
):
    """The Daily projection distinguishes five bounded checks on generated world rows; a list
    is as fresh as its own names, whatever other company has the day's price."""
    import duckdb

    day = date(2026, 8, 3)
    connection = duckdb.connect(config={"threads": 1})
    reader = reading.CatalogReader(connection)
    monkeypatch.setattr(market_health, "catalog_projection", reader.projection)
    try:
        connection.execute("ATTACH ':memory:' AS lake").complete()
        connection.execute("CREATE SCHEMA lake.world").complete()
        connection.execute(
            "CREATE TABLE lake.world.raw_bar "
            "(provider_id VARCHAR, listing_id VARCHAR, session_date DATE, version_id VARCHAR)"
        ).complete()
        connection.execute(
            "CREATE VIEW raw_bar_latest AS SELECT * FROM lake.world.raw_bar"
        ).complete()
        connection.execute(
            "CREATE TABLE lake.world.listing AS SELECT unnest(['l1', 'l2', 'asked']) AS listing_id"
        ).complete()
        connection.execute(
            "CREATE TABLE lake.world.corporate_action (effective_date DATE, kind VARCHAR)"
        ).complete()
        for listing, offset in bars:
            connection.execute(
                "INSERT INTO lake.world.raw_bar VALUES ('source', ?, ?, 'v1')",
                (listing, day + timedelta(days=offset)),
            ).complete()
        for action in actions:
            connection.execute(
                "INSERT INTO lake.world.corporate_action VALUES (?, ?)", (day, action)
            ).complete()
        results = market_health.market_health(day, ("l1", "l2"))
    finally:
        reader.close()
    assert tuple(row["id"] for row in results) == (
        "source_freshness",
        "not_null",
        "unique",
        "accepted_values",
        "relationships",
    )
    assert tuple(row["count"] for row in results) == expected
    assert tuple(row["status"] for row in results) == tuple(
        "PASS" if count == 0 else "FAIL" for count in expected
    )


@pytest.fixture(scope="module")
def analytics_log(tmp_path_factory):
    """A fixed Host-written research log, shared by all four complete-view cases."""
    root = tmp_path_factory.mktemp("analytics") / "data"
    sequence = itertools.count(1)
    ids = SimpleNamespace(UUID=uuid.UUID, uuid4=lambda: uuid.UUID(int=next(sequence) << 64))
    minted = itertools.count(1)  # the artifact and recipe ids the history mints, in order

    def uuid7():
        return str(uuid.UUID(int=next(minted)))

    with (
        patch.object(log_module, "wall_time_ns", lambda: T0 * 1000),
        patch.object(log_module, "uuid", ids),
        patch.object(project_fixture, "uuid", ids),
        patch.object(project_fixture, "uuid7", uuid7),
    ):
        create_data_root(root)
        with HostLog.open(root, now_us=T0) as log:
            _research(log)
            prediction = {
                "target": {"what": "synthetic"},
                "horizon_us": T0 + 86_400_000_000,
                "confidence": 0.6,
                "trial_id": "t1",
            }
            log.record(
                "prediction.registered",
                ("prediction", "p1"),
                prediction,
                text="Synthetic prediction.",
                **AGENT,
            )
            log.record(
                "prediction.scored",
                ("prediction", "p1"),
                {"score": 0.16, "metric": "brier", "metric_version": 1},
                **AGENT,
            )
            log.record(
                "agent.turn",
                phase="completed",
                span="1234567890abcdef",
                started_us=T0 - 1_000_000,
                attrs={"gen_ai.usage.input_tokens": 10, "gen_ai.usage.output_tokens": 2},
                **AGENT,
            )
            log.flush()
    return root


@pytest.mark.parametrize(
    ("view", "order"),
    [
        pytest.param("decision_scorecard", "prediction_id", id="decision-scorecard"),
        pytest.param("agent_daily", "day,actor_id", id="agent-daily"),
        pytest.param("node_io", "day,node", id="node-io"),
        pytest.param("experience", "trial_id", id="experience"),
    ],
)
@pytest.mark.proves("data_layer.analytics_views_preserve_values")
@pytest.mark.proves("data_layer.experience_reads_without_bodies")
def test_experience_returns_each_trial_with_its_measures_and_no_body(
    bare, analytics_log, view, order
):
    """DuckDB reads every analytics value and experience remains complete without bodies."""
    if view == "experience":
        session = reading_session(bare)
        assert session is not None, "the reading views need DuckDB's sqlite extension"
        with closing(session):
            rows = session.execute(
                "SELECT trial_id, outcome, method, body_state, len(measures)"
                " FROM experience ORDER BY 1"
            ).fetchall()
            assert rows == [
                ("t1", "completed", "price_momentum", "present", 4),  # its name since the rename
                ("t2", "completed", "price_momentum", "never_stored", 3),
                ("t3", "completed", "price_momentum", "collected", 3),
            ]
            view_rows = session.execute(
                "SELECT * FROM experience ORDER BY registered_at DESC, trial_id"
            ).fetchall()
            names = [column[0] for column in session.description]
            trials = reading.experience(session, limit=50)
            assert trials == [dict(zip(names, row, strict=True)) for row in view_rows]
            assert (
                reading.experience(
                    session,
                    goal="g1",
                    hypothesis="h1",
                    method="price_momentum",
                    workspace="w1",
                    limit=2,
                )
                == trials[:2]
            )
            assert reading.experience(session, goal="absent", limit=50) == []
            own = reading.study_measures(session, workspace="w1", metrics=["sharpe_ratio"])
            assert own == {None: {"sharpe_ratio": 0.9}}  # its trials ran in no Task
            assert reading.study_measures(session, workspace="w2", metrics=["sharpe_ratio"]) == {}
            collected = next(trial for trial in trials if trial["trial_id"] == "t3")
            assert collected["body_state"] == "collected" and len(collected["measures"]) == 3
            assert collected["goal_conclusions"] == ["The goal's conclusion."]
            assert collected["goal_lessons"] == ["The goal's lesson."]
            spread = "SELECT n FROM approach_spread WHERE metric = 'sharpe_ratio' ORDER BY n"
            assert [r[0] for r in session.execute(spread).fetchall()] == [1, 2]
            assert session.execute("SELECT trials FROM search_size").fetchall() == [(3,)]
            assert session.execute("SELECT count(*) FROM span WHERE type = 'trial'").fetchone() == (
                3,
            )
    session = reading_session(analytics_log)
    assert session is not None, "the reading views need DuckDB's sqlite extension"
    with closing(session):
        rows = session.execute(f"SELECT * FROM {view} ORDER BY {order}").fetchall()
        actual = {"columns": [column[0] for column in session.description], "rows": rows}
    expected = deepcopy(EXPECTED[view])
    if view == "experience":
        with closing(sqlite3.connect(analytics_log / "machine" / "log.sqlite")) as con:
            method = lineage(con, "method", "momentum")
            universe = lineage(con, "universe", "sp500")
        assert method is not None and universe is not None
        columns = expected["columns"]
        for row in expected["rows"]:
            params = json.loads(row[columns.index("params")])
            row[columns.index("recipe_key")] = recipe_key(method, 1, params)
            row[columns.index("universe_id")] = universe
    assert json.loads(json.dumps(actual, default=lambda value: value.isoformat())) == expected


@pytest.fixture(scope="module")
def bare(tmp_path_factory):
    """The reference history's data root with every artifact body removed: the inline bodies
    deleted from the log and the root's Parquet and blob folders emptied."""
    root = tmp_path_factory.mktemp("bare") / "data"
    create_data_root(root)
    with HostLog.open(root, now_us=T0) as log:
        artifacts = _research(log)
        _aftermath(root, log, artifacts)
        log.record("conclusion.drawn", ("goal", "g1"), text="The goal's conclusion.", **AGENT)
        log.record("lesson.recorded", ("goal", "g1"), text="The goal's lesson.", **AGENT)
    with closing(sqlite3.connect(root / "machine" / "log.sqlite")) as con, con:
        con.execute("DELETE FROM artifact_body")
    for folder in ("data", "blobs"):
        shutil.rmtree(root / folder)
        (root / folder).mkdir()
    return root


@pytest.mark.proves("data_layer.a_class_read_is_cut_at_its_known_time")
@pytest.mark.parametrize(
    ("width", "cut", "members", "states", "sharpe_n", "unknown_then"),
    [
        pytest.param("recipe", None, ["t1", "t2"], ["completed"] * 2, 2, [], id="recipe-now"),
        pytest.param(
            "method_version", None, ["t1", "t2", "t3"], ["completed"] * 3, 3, [], id="version-now"
        ),
        pytest.param("method", None, ["t1", "t2", "t3"], ["completed"] * 3, 3, [], id="method-now"),
        pytest.param(
            "method",
            "t3",
            ["t1", "t2", "t3"],
            ["completed", "completed", "running"],
            2,
            [],
            id="cut-before-t3-ended",
        ),
        pytest.param(
            "method_version", "t1", ["t1"], ["running"], 0, ["t2", "t3"], id="cut-before-t1-ended"
        ),
    ],
)
def test_a_class_read_returns_its_members_and_spread_as_known_at_its_cutoff(
    analytics_log, width, cut, members, states, sharpe_n, unknown_then
):
    """A class read cut at a known time holds only what was known then: its trials, their states,
    their end's fields and their measures; a trial registered later is refused by name."""
    with closing(sqlite3.connect(analytics_log / "machine" / "log.sqlite")) as con:
        ended = dict(
            con.execute(
                "SELECT t.trial_id, e.recorded_us FROM trial t JOIN event e ON e.seq = t.ended_seq"
            ).fetchall()
        )
    session = reading_session(analytics_log)
    assert session is not None, "the reading views need DuckDB's sqlite extension"
    cutoff = None if cut is None else ended[cut] - 1
    with closing(session):
        read = reading.experience_class(session, trial="t1", width=width, cutoff_us=cutoff)
        for later in unknown_then:
            with pytest.raises(DataError, match="as known then") as refused:
                reading.experience_class(session, trial=later, width=width, cutoff_us=cutoff)
            assert refused.value.failure.code == "experience.trial_unknown"
    assert [m["trial_id"] for m in read["members"]] == members
    assert [m["state_then"] for m in read["members"]] == states
    ended_then = [state == "completed" for state in states]
    for field in ("result_artifact", "ended_seq"):  # set at the end, so unknown before it
        assert [m[field] is not None for m in read["members"]] == ended_then
    sharpe = [row for row in read["spread"] if row["metric"] == "sharpe" and row["dims"] == "{}"]
    assert [row["n"] for row in sharpe] == ([sharpe_n] if sharpe_n else [])
    assert read["search"]["trials"] == len(members)
    assert sum(len(m["measures"]) > 0 for m in read["members"]) == states.count("completed")


@pytest.fixture(scope="module")
def dated_log(tmp_path_factory):
    """The reference research in w1 (three ended trials, t1 reviewed), then w2's goal, a fact of
    w1's recorded now that happens in 2030, a running trial t4 whose completion and a conclusion
    were imported with no knowledge time of their own, a fact of no workspace imported so too
    and, last, one more conclusion: with the instants a date's read is asked at."""
    root = tmp_path_factory.mktemp("dated") / "data"
    create_data_root(root)
    with HostLog.open(root, now_us=T0) as log:
        _research(log)
        log.record("workspace.created", ("workspace", "w2"), {"name": "w2"})
        log.record("goal.set", ("goal", "g2"), {"title": "g2"}, **PERSON | {"workspace": "w2"})
        later = 1_893_456_000_000_000  # 2030-01-01, UTC
        log.record("conclusion.drawn", ("trial", "t2"), text="Due.", occurred_us=later, **AGENT)
        imported = envelope("conclusion.drawn", ("trial", "t2"), text="Old.", **AGENT)
        log.append(imported | {"legacy": 1}, "Old.")
        (recipe,) = log.read("SELECT recipe_key FROM trial WHERE trial_id = 't1'")
        registered = {
            "selection_id": "s1",
            "recipe_key": recipe[0],
            "seeds": [],
            "product_version": "x",
        }
        log.record("trial.registered", ("trial", "t4"), registered, **AGENT)
        log.record("trial", ("trial", "t4"), phase="started", span="4" * 16, **AGENT)
        ended = envelope(
            "trial", ("trial", "t4"), phase="completed", span="4" * 16, started_us=T0, **AGENT
        )
        log.append(ended | {"legacy": 1})
        apart = envelope("conclusion.drawn", ("goal", "g1"), text="Imported.")  # no workspace
        log.append(apart | {"legacy": 1}, "Imported.")
        log.record("conclusion.drawn", ("trial", "t3"), text="Last.", **AGENT)
        log.flush()
    with closing(sqlite3.connect(root / "machine" / "log.sqlite")) as con:
        at = dict(
            con.execute(
                "SELECT 'created', occurred_us FROM event WHERE type = 'workspace.created'"
                " AND subject_id = 'w1' UNION ALL SELECT 'end', max(recorded_us) FROM event"
                " UNION ALL SELECT 't3-ended', e.recorded_us FROM trial t"
                " JOIN event e ON e.seq = t.ended_seq WHERE t.trial_id = 't3'"
            ).fetchall()
        )
    return root, at


def _iso(us: int) -> str:
    return datetime.fromtimestamp(us / 1e6, UTC).isoformat()


@pytest.mark.proves("data_layer.a_date_read_holds_only_what_was_known_then")
@pytest.mark.parametrize(
    ("asked", "workspace", "refused", "t3", "later"),
    [
        pytest.param(lambda at: _iso(at["end"]), "w1", None, "completed", 1, id="the-last-record"),
        pytest.param(
            lambda at: _iso(at["end"])[:10], "w1", None, "completed", 1, id="a-date-to-its-end"
        ),
        pytest.param(
            lambda at: "2999-01-01T00:00:00+00:00", "w1", None, "completed", 1, id="later-is-now"
        ),
        pytest.param(
            lambda at: _iso(at["t3-ended"] - 1), "w1", None, "running", 0, id="before-t3-ended"
        ),
        pytest.param(
            lambda at: _iso(at["created"] - 1),
            "w1",
            "history.before_first_fact",
            None,
            0,
            id="before-the-first-fact",
        ),
        pytest.param(
            lambda at: _iso(at["end"]),
            "w9",
            "history.workspace_unknown",
            None,
            0,
            id="no-such-workspace",
        ),
        pytest.param(
            lambda at: "2026-11-14T10:00:00",
            "w1",
            "research_history.as_of_invalid",
            None,
            0,
            id="a-time-without-its-offset",
        ),
    ],
)
def test_a_date_read_holds_what_the_workspace_knew_tried_and_decided_then(
    dated_log, asked, workspace, refused, t3, later
):
    """A date's read holds the workspace's facts recorded and happened by then, each trial in its
    state then, never another workspace's, one of no workspace or one with no known time; a time
    before its first fact, an unknown workspace or a time without its offset is refused by name."""
    root, at = dated_log
    session = reading_session(root)
    assert session is not None, "the reading views need DuckDB's sqlite extension"
    now = datetime.fromtimestamp(at["end"] / 1e6 + 1, UTC)
    with closing(session):
        try:
            cut = as_of_us(asked(at), now)
            read = reading.as_of(session, workspace=workspace, cutoff_us=cut)
            code = read.get("failure_code")
        except DataError as error:
            code = error.failure.code
        except ValueError as error:
            code = str(error)
    assert code == refused
    if refused == "history.before_first_fact":  # named with the time to ask again from
        assert read["first_fact_at"] == _iso(at["created"])
    if refused:
        return
    page = {"entries": [], "blocked_entries": [], "next_cursor": None, "verification": "LOG"}
    ResearchHistoryAnswer.model_validate({"status": "AVAILABLE", **page, "as_of_us": cut, **read})
    known = {row["type"]: row["facts"] for row in read["known"]}
    # what was recorded after t3 ended, when known; never w2's goal, nor the fact due in 2030
    assert (known.get("conclusion.drawn", 0), known["goal.set"]) == (later, 1)
    assert "workspace.created" not in known
    with closing(sqlite3.connect(root / "machine" / "log.sqlite")) as con:
        (apart,) = con.execute(  # facts of no workspace: no step's start, nothing imported
            "SELECT count(*) FROM event WHERE workspace_id IS NULL AND NOT legacy"
            " AND (phase IS NULL OR phase <> 'started')"
            " AND recorded_us <= ?1 AND occurred_us <= ?1",
            (cut,),
        ).fetchone()
    assert read["machine_wide_facts"] == apart > 0
    # t4's imported completion decides nothing: it runs, as its own events say
    assert {t["trial_id"]: t["state"] for t in read["tried"]["items"]} == {
        "t1": "completed",
        "t2": "completed",
        "t3": t3,
        **({"t4": "running"} if later else {}),
    }
    assert [d["type"] for d in read["decided"]["items"]] == ["review.completed"] * later
    assert read["produced"]["artifacts"] > 0
    missing = {"failure_code": "history.knowledge_time_missing", "rows": 2}  # counted, not shown
    assert read["refused_rows"] == [missing] * later


def _brief_log(log, crowd=0):
    """Two goals of one method: g1's three trials (the shared research) and g2's one, then `crowd`
    more of g2's and, when crowded, g1's t9 last; two decisions of one kind on g2 and one of
    another, lessons on g2, on g1's trial (as its review has already) and on g1 for another method,
    and a conclusion on g1's trial; returns the seq of g2's newer decision of its kind."""
    _research(log)
    log.record("goal.set", ("goal", "g2"), {"title": "Momentum elsewhere"}, **AGENT)
    log.record("hypothesis.stated", ("hypothesis", "h2"), {"goal_id": "g2"}, text="H2", **AGENT)
    (recipe,) = log.read("SELECT recipe_key FROM trial WHERE trial_id = 't1'")
    registered = {"goal_id": "g2", "hypothesis_id": "h2", "selection_id": "s1"}
    registered |= {"recipe_key": recipe[0], "seeds": [7], "product_version": "0.2.8"}
    log.record("trial.registered", ("trial", "t4"), registered, **AGENT)
    for n in range(crowd):  # g2's own trials, filling the class's first page
        log.record("trial.registered", ("trial", f"c{n:03}"), registered, **AGENT)
    if crowd:  # a later trial of another goal, past the first page
        late = registered | {"goal_id": "g1", "hypothesis_id": "h1"}
        log.record("trial.registered", ("trial", "t9"), late, **AGENT)
    for kind, chosen, why in (("universe", "sp400", "First"), ("horizon", "21d", "Monthly")):
        decided = {"kind": kind, "chosen": chosen, "alternatives": ["x"], "goal_id": "g2"}
        log.record("decision.made", ("decision", f"d-{kind}"), decided, text=why, **AGENT)
    decided = {"kind": "universe", "chosen": "sp500", "alternatives": ["sp400"], "goal_id": "g2"}
    newer = log.record(
        "decision.made", ("decision", "d-universe-2"), decided, text="Wider", **AGENT
    )
    log.record("lesson.recorded", ("goal", "g2"), text="Check the universe first.", **AGENT)
    log.record("lesson.recorded", ("trial", "t1"), text="Mind the spread.", **AGENT)
    other = {"method": "reversal"}
    log.record("lesson.recorded", ("goal", "g1"), other, text="Not this method.", **AGENT)
    log.record("conclusion.drawn", ("trial", "t1"), text="It paid in 2015-2024.", **AGENT)
    log.flush()
    return newer


MONTHS = [f"{2015 + i // 12}-{i % 12 + 1:02}" for i in range(24)]
WALSH = {  # three mutually orthogonal, zero-mean patterns: their correlations are exactly 0
    "w1": [0.01, -0.01] * 12,
    "w2": [0.01, 0.01, -0.01, -0.01] * 6,
    "w3": ([0.01] * 4 + [-0.01] * 4) * 3,
}


@pytest.mark.proves("data_layer.a_class_read_gives_its_effective_n")
@pytest.mark.parametrize(
    ("series", "cut_before", "members", "pairs", "n"),
    [
        pytest.param({}, None, 0, 0, None, id="no-series"),
        pytest.param({"t1": "w1"}, None, 1, 0, None, id="one-series"),
        pytest.param({"t1": "w1", "t2": "w1", "t3": "w1"}, None, 3, 3, 1.0, id="identical"),
        pytest.param({"t1": "w1", "t2": "w2", "t3": "w3"}, None, 3, 3, 3.0, id="independent"),
        pytest.param({"t1": "w1", "t2": "w1", "t3": "w3:6"}, None, 3, 1, 1.0, id="short-overlap"),
        pytest.param({"t1": "w1", "t2": "w2", "t3": "w3"}, "t3", 2, 1, 2.0, id="known-later"),
    ],
)
def test_a_class_read_gives_the_effective_n_of_its_members_kept_series(
    tmp_path, series, cut_before, members, pairs, n
):
    """A class's effective N is rho + (1 - rho) * M over the members' kept monthly series known
    at the cut, pairs with under 12 common months left out, and none below two series; a member
    with no goal is a member like any other."""
    root = tmp_path / "data"
    create_data_root(root)
    kept = {"storage": "inline", "table": None, "measures": [], "keep": "forever"}
    recorded = {}
    with HostLog.open(root) as log:
        _research(log)
        (recipe,) = log.read("SELECT recipe_key FROM trial WHERE trial_id = 't1'")
        goalless = {"selection_id": "s1", "recipe_key": recipe[0], "seeds": [7]}
        goalless["product_version"] = "0.2.8"  # no hypothesis and no task: its goal is none
        log.record("trial.registered", ("trial", "t0"), goalless, **AGENT)
        _define(log, "artifact_type", return_series.TYPE, text="Kept returns.", spec=kept)
        for trial, pattern in series.items():
            name, _, length = pattern.partition(":")
            months = MONTHS[: int(length or 24)]
            (recipe,) = log.read("SELECT recipe_key FROM trial WHERE trial_id = ?", (trial,))
            produced, body = return_series.produced(
                trial, recipe[0], months, WALSH[name][: len(months)], 1
            )
            recorded[trial] = log.record(
                "artifact.produced", ("artifact", uuid7()), produced, body=body, **AGENT
            )
        log.flush()
        cutoff = None
        if cut_before is not None:
            (at,) = log.read("SELECT recorded_us FROM event WHERE seq = ?", (recorded[cut_before],))
            cutoff = at[0] - 1
    session = reading_session(root)
    assert session is not None, "the reading views need DuckDB's sqlite extension"
    with closing(session):
        read = reading.experience_class(session, trial="t1", width="method", cutoff_us=cutoff)
    assert [m["trial_id"] for m in read["members"]] == ["t1", "t2", "t3", "t0"]
    assert read["search"]["trials"] == 4
    found = read["effective_n"]
    assert (found["members_with_series"], found["pairs"]) == (members, pairs)
    assert found["n"] == (None if n is None else pytest.approx(n))


@pytest.mark.proves("data_layer.a_brief_fits_its_budget_in_priority_order")
@pytest.mark.parametrize(
    ("budget", "cut", "crowd", "decisions", "lessons", "similar", "omitted"),
    [
        pytest.param(
            2000,
            False,
            0,
            ["d-universe-2", "d-horizon"],
            ["Check the universe first."],
            ["t3", "t2", "t1"],
            [0, 2, 0],
            id="all-fit",
        ),
        pytest.param(
            2000,
            False,
            200,
            ["d-universe-2", "d-horizon"],
            ["Check the universe first."],
            ["t9", "t3", "t2", "t1"],
            [0, 2, 0],
            id="own-trials-crowd-the-class",
        ),
        pytest.param(
            200,
            False,
            0,
            ["d-universe-2", "d-horizon"],
            ["Check the universe first."],
            [],
            [0, 2, 3],
            id="experiences-left-out",
        ),
        pytest.param(
            100, False, 0, ["d-universe-2", "d-horizon"], [], [], [0, 3, 3], id="lessons-left-out"
        ),
        pytest.param(
            2000,
            True,
            0,
            ["d-horizon", "d-universe"],
            ["Costs matter."],
            ["t3", "t2", "t1"],
            [0, 0, 0],
            id="known-before-the-newer-decision",
        ),
    ],
)
def test_a_brief_fits_decisions_then_lessons_then_similar_experiences_to_its_budget(
    tmp_path, budget, cut, crowd, decisions, lessons, similar, omitted
):
    """A brief takes the goal's current decision per kind, then its lessons as they stand, then
    other goals' trials of its method, each whole while it fits the budget, as known at its cut;
    a goal unknown then is refused by name."""
    root = tmp_path / "data"
    create_data_root(root)
    with HostLog.open(root) as log:
        newer = _brief_log(log, crowd)
        (at,) = log.read("SELECT recorded_us FROM event WHERE seq = ?", (newer,))
        cutoff = at[0] - 1 if cut else None
        known = lessons_owner.for_opening(log, "g2", cutoff_us=cutoff, limit=500)
    session = reading_session(root)
    assert session is not None, "the reading views need DuckDB's sqlite extension"
    with closing(session):
        read = reading.brief(session, goal="g2", budget=budget, cutoff_us=cutoff, lessons=known)
        with pytest.raises(DataError, match="as known then") as refused:
            reading.brief(session, goal="g9", cutoff_us=cutoff)
        if budget == 100:
            held = {"experience_id": "recorded", "conclusion": "Long conclusion " * 100}
            bounded = reading.brief(
                session, goal="g2", budget=budget, recorded=([held], 2), lessons=known
            )
            assert bounded["parts"][-1] == {
                "part": "experiences",
                "items": [],
                "omitted": omitted[-1] + 2,
            }
            assert bounded["source_counts"]["recorded_experiences"] == 2
    assert refused.value.failure.code == "experience.goal_unknown"
    parts = {part["part"]: part for part in read["parts"]}
    assert list(parts) == ["decisions", "lessons", "experiences"]
    assert [d["decision_id"] for d in parts["decisions"]["items"]] == decisions
    assert [n["text"] for n in parts["lessons"]["items"]] == lessons
    assert [e["trial_id"] for e in parts["experiences"]["items"]] == similar
    assert [part["omitted"] for part in read["parts"]] == omitted
    assert read["used"] <= budget


ALTERNATING = [0.01 if t % 2 == 0 else -0.01 for t in range(1, 260)]


def _world(root, returns, sessions=260, *, older=False):
    """A world of four listings of universe sp500, each `returns[i](t)` a day from 2024-01-01 at
    a price of 100; the fourth left the universe in June and rose half a day, so it shows only if
    membership at the cutoff is ignored. The returns stand in the stored closes and dividends, or
    for an `older` workspace in the provider's adjusted closes, and the other series is noise.
    Returns the log's moments just before and after it was admitted, and the universe id."""
    with HostLog.open(root) as log:
        for family, name in (("provider", "yf"), ("universe", "sp500")):
            key = {"family": family, "name": name, "version": 1}
            text = canonical(key | {"text": f"The {name} {family}."}).decode()
            log.record("definition.registered", ("definition", f"{family}/{name}"), key, text=text)
        before = log.clock()
        universe = log.require_lineage("universe", "sp500")
        provider = log.require_lineage("provider", "yf")
        port = open_store_fixture(root, log)
        try:
            listings = [str(uuid.UUID(int=i + 1)) for i in range(4)]
            daily = [*returns, lambda t: 0.5]
            bars, paid, prices = [], [], dict.fromkeys(listings, 100.0)
            for t in range(sessions):
                day = (date(2024, 1, 1) + timedelta(days=t)).isoformat()
                for listing, rule in zip(listings, daily, strict=True):
                    dividend = 1.0 if t == 40 and not older else 0.0
                    if t:
                        prices[listing] = (prices[listing] - dividend) * (1 + rule(t))
                    if dividend:
                        paid.append(
                            {"listing_id": listing, "effective_date": day, "kind": "dividend"}
                            | {"action_id": day, "amount": dividend, "provisional": False}
                            | {"provenance": "fixture", "source_observed_at": "2024-11-01"}
                        )
                    closes = (prices[listing], 50.0 + t % 7)
                    close, adjusted = reversed(closes) if older else closes
                    bars.append(
                        {"listing_id": listing, "session_date": day, "close": close}
                        | {"adjusted_close": adjusted, "source_observed_at": "2024-11-01"}
                    )
            members = [
                {"universe_id": universe, "listing_id": listing, "valid_from": "2023-01-01"}
                | {"valid_to": "2024-06-01" if listing == listings[3] else None}
                for listing in listings
            ]
            tables = (("raw_bar", bars), ("corporate_action", paid), ("universe_member", members))
            for table, rows in filter(lambda each: each[1], tables):
                with stage(root, table, provider, pa.table(as_columns(rows))) as staged:
                    port.commit(staged)
        finally:
            port.close()
        return before, log.clock(), universe


@pytest.mark.proves("data_layer.market_condition_is_measured_at_its_cutoff")
@pytest.mark.parametrize(
    ("returns", "sessions", "known", "vol", "trend", "dispersion", "older"),
    [
        pytest.param(
            [lambda t: 0.001] * 3, 260, True, 0.0, 1.001**252 - 1, 0.0, False, id="steady"
        ),
        pytest.param(
            [lambda t: 0.001] * 3, 260, True, 0.0, 1.001**252 - 1, 0.0, True, id="older-workspace"
        ),
        pytest.param(
            [lambda t: ALTERNATING[t - 1]] * 3,
            260,
            True,
            statistics.stdev(ALTERNATING[-63:]) * math.sqrt(252),
            math.prod(1 + r for r in ALTERNATING[-252:]) - 1,
            0.0,
            False,
            id="alternating",
        ),
        pytest.param(
            [lambda t: 0.01, lambda t: -0.01, lambda t: 0.0],
            260,
            True,
            0.0,
            0.0,
            0.01,
            False,
            id="members-cancel-out",
        ),
        pytest.param([lambda t: 0.001] * 3, 30, True, None, None, 0.0, False, id="too-few"),
        pytest.param(
            [lambda t: 0.001] * 3, 260, False, None, None, None, False, id="known-after-cutoff"
        ),
    ],
)
def test_a_markets_condition_is_measured_from_what_world_knew_at_the_cutoff(
    tmp_path, monkeypatch, returns, sessions, known, vol, trend, dispersion, older
):
    """A market's condition at a cutoff is its members' equal-weighted volatility over 63
    sessions, return over 252 and cross-sectional dispersion over 21, dividends included, from
    members and bars known then, and a Host records it on a new selection of that cutoff."""
    root = tmp_path / "data"
    create_data_root(root)
    before, after, universe = _world(root, returns, sessions, older=older)
    session = reading_session(root)
    assert session is not None, "the reading views need DuckDB's sqlite extension"
    with closing(session):
        cutoff = after if known else before
        found = reading.market_condition(
            session, universe=universe, cutoff_us=cutoff, metric_version=1 if older else 2
        )
    expected = {"market_vol_63d": vol, "market_return_252d": trend}
    expected["market_dispersion_21d"] = dispersion
    assert found == {
        name: None if value is None else pytest.approx(value, abs=1e-12)
        for name, value in expected.items()
    }
    history.close_history()  # the process's own root, if a test before this one took it
    monkeypatch.setenv(history.DATA_ROOT_ENV, str(root))
    asks = partial(bool, older)
    released = weakref.ref(asks)
    history.open_history("w1", "one", tmp_path / "workspace", root, provider_series=asks)
    del asks
    try:
        made = history.selection({"cutoff_us": cutoff, "universe": "sp500"}, actor=AGENT["actor"])
        history.flush()
    finally:
        history.close_history()
    assert released() is None  # a closed workspace's reader goes with its history
    with closing(sqlite3.connect(root / "machine" / "log.sqlite")) as con:
        recorded = dict(
            con.execute(
                "SELECT l.name, m.value FROM artifact a JOIN measure m USING (artifact_id)"
                " JOIN definition_lineage l ON l.definition_id = m.metric_id"
                " WHERE a.selection_id = ?",
                (made,),
            ).fetchall()
        )
        versions = con.execute(
            "SELECT DISTINCT m.metric_version, d.version, d.relation FROM artifact a"
            " JOIN measure m USING (artifact_id) JOIN definition_version d"
            " ON d.definition_id = m.metric_id AND d.version = m.metric_version"
            " WHERE a.selection_id = ?",
            (made,),
        ).fetchall()
    assert recorded == found
    assert versions == [(1, 1, None) if older else (2, 2, "not_comparable")]


@pytest.mark.proves("data_layer.a_class_read_splits_its_effect_by_market_condition")
@pytest.mark.parametrize(
    ("cut", "newest", "bands"),
    [
        pytest.param(False, 1, [(1, "low", 3, 2.6 / 3), (1, "high", 2, 2.5)], id="now"),
        pytest.param(True, 1, [(1, "low", 3, 2.6 / 3), (1, "high", 1, 2.0)], id="before-s3"),
        pytest.param(
            False,
            2,
            [(1, "low", 3, 2.6 / 3), (1, "high", 1, 2.0), (2, "low", 1, 3.0)],
            id="s3-under-version-2",
        ),
    ],
)
def test_a_class_read_splits_each_effect_by_its_members_market_condition(
    tmp_path, cut, newest, bands
):
    """A class read bands each headline effect by the terciles of its members' condition as known at
    its cut, each version of a condition metric among its own kind."""
    root = tmp_path / "data"
    create_data_root(root)
    with HostLog.open(root) as log:
        _research(log)
        for metric, (spec, words) in reading.CONDITION_METRICS.items():
            _define(log, "metric", metric, text=words, spec=spec)
            _define(log, "metric", metric, 2, text=words, spec=spec, relation="not_comparable")
        kind = {"storage": "none", "table": None, "keep": "forever"}
        kind["measures"] = sorted(reading.CONDITION_METRICS)
        _define(log, "artifact_type", reading.CONDITION_TYPE, text="Condition.", spec=kind)
        (recipe,) = log.read("SELECT recipe_key FROM trial WHERE trial_id = 't1'")
        for selection, trial, sharpe in (("s2", "t5", 2.0), ("s3", "t6", 3.0)):
            window = {"cutoff_us": int(sharpe), "universe": "sp500"}  # a window of its own
            log.record("selection.made", ("selection", selection), window, **AGENT)
            project_fixture._trial(log, trial, recipe[0], sharpe, "none", selection)
        seqs = {}
        for selection, vol in (("s1", 0.1), ("s2", 0.2), ("s3", 0.3)):
            values = dict.fromkeys(reading.CONDITION_METRICS) | {"market_vol_63d": vol}
            version = newest if selection == "s3" else 1
            produced, result = reading.condition_events(selection, "u", 1, values, 1, version)
            artifact = ("artifact", uuid7())
            seqs[selection] = log.record("artifact.produced", artifact, produced, **AGENT)
            log.record("result.recorded", artifact, result, **AGENT)
        log.flush()
        (at,) = log.read("SELECT recorded_us FROM event WHERE seq = ?", (seqs["s3"],))
    session = reading_session(root)
    assert session is not None, "the reading views need DuckDB's sqlite extension"
    with closing(session):
        read = reading.experience_class(
            session, trial="t1", width="method", cutoff_us=at[0] - 1 if cut else None
        )
    sharpe = [
        (row["condition_version"], row["band"], row["n"], pytest.approx(row["mean"]))
        for row in read["by_condition"]
        if row["condition"] == "market_vol_63d" and row["metric"] == "sharpe"
    ]
    assert sharpe == bands
    assert {row["condition"] for row in read["by_condition"]} == {"market_vol_63d"}


@pytest.mark.proves("data_layer.experience_reads_without_bodies")
def test_compare_converts_an_older_metric_version_to_the_newer(tmp_path):
    """Two artifacts that share no version of a metric compare after the older one's values are
    converted through the newer version's registered conversion."""
    root = tmp_path / "data"
    create_data_root(root)
    with HostLog.open(root, now_us=T0) as log:
        log.record("workspace.created", ("workspace", "w1"), {"name": "main"})
        conversion = {"scale": 2.0, "offset": 0.0}
        text = "Sharpe on another scale."
        _define(
            log, "metric", "sharpe", 2, text=text, relation="convertible", conversion=conversion
        )
        meaning = {"type": "backtest", "type_version": 1, "identity_kind": "content"}
        meaning["storage"] = "none"
        sides = {"a": [["sharpe", 1, {}, 0.5]], "b": [["sharpe", 2, {}, 1.5]]}
        for side, measures in sides.items():
            log.record(
                "artifact.produced",
                ("artifact", side),
                meaning | {"meaning": side, "content_digest": f"blake3:{side}"},
                **AGENT,
            )
            log.record("result.recorded", ("artifact", side), {"measures": measures}, **AGENT)
        log.flush()
    with closing(sqlite3.connect(root / "machine" / "log.sqlite")) as con:
        (row,) = compare(con, "a", "b")
    assert (row["version"], row["a"], row["b"], row["diff"]) == (2, 1.0, 1.5, 0.5)
    assert row["relation"] == "convertible"


def _market(
    root, *, basis="unadjusted", splits=(("2026-12-02", 4.0),), return_gaps=False, ip_dispute=False
):
    """A world of shares under the names a person asks by, over four sessions: SPLT split four for
    one before the last, or as `splits` say, its prices as traded; NEWN was OLDN once and has a
    split to come; two listings have had DUPL and one trades still; HELD has passed to a listing
    with no price yet; LATE listed on the last session; NONE has no price; and MUTE's provider has
    not said what its prices carry. Filings fetched under OLDN, for each DUPL and on a day not
    kept, one of them older than the name its company has, and a document a person brought. SPLT's
    own are `FILED`, beside the sessions of `CLOSES`."""
    days = ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"]
    shares = {one: str(uuid.UUID(int=n + 1)) for n, one in enumerate(MARKET)}
    prices = {
        "SPLT": [80.0, 100.0, 26.0, 27.0],
        "NEWN": [10.0, 11.0, 11.0, 12.1],
        "DUPL": [5.0, 5.0, 5.0, 5.0],
        "gone": [9.0, 9.0],
        "ended": [6.0, 6.0, 6.0, 6.0],
        "LATE": [None, None, None, 7.0],
    }
    actions = [
        *(("SPLT", day, "split", ratio, None) for day, ratio in splits),
        ("NEWN", days[2], "dividend", None, 1.0),
        ("NEWN", "2026-12-10", "split", 2.0, None),
    ]
    provider_name = "raw"
    if ip_dispute:
        days = ["2026-12-04", "2026-12-07", "2026-12-08", "2026-12-09"]
        prices["SPLT"] = [32.73, 32.05, 32.28, 32.14]
        provider_name = "yfinance"
    market = str(uuid.UUID(int=99))
    friday = "2026-11-27"
    if return_gaps:
        prices["SPLT"][2] = prices["NEWN"][2] = None
        actions += [
            ("SPLT", days[2], "dividend", None, 2.0),
            ("SPLT", days[3], "split", 2.0, None),
            ("SPLT", days[3], "dividend", None, 1.0),
        ]
    with HostLog.open(root) as log:
        for family, name, spec in (
            ("provider", provider_name, {"daily_price_basis": basis}),
            ("provider", "mute", {}),
            ("provider", "display", {}),
            ("provider", "SEC_EDGAR", {}),
            ("provider", "ISSUER_RECORDED", {}),
            ("universe", "index-list/SP500", {}),
            ("scheme", "sectors", {}),
        ):
            key = {"family": family, "name": name, "version": 1, "spec": spec}
            text = canonical(key | {"text": f"The {name} {family}."}).decode()
            log.record("definition.registered", ("definition", f"{family}/{name}"), key, text=text)
        raw, mute, display, sec, brought = (
            log.require_lineage("provider", name)
            for name in (provider_name, "mute", "display", "SEC_EDGAR", "ISSUER_RECORDED")
        )
        listed = log.require_lineage("universe", "index-list/SP500")
        seen = {"source_observed_at": "2026-12-04"}

        def bar(share, day, close):
            named = {"listing_id": shares[share], "session_date": day, "volume": 100.0}
            return named | dict.fromkeys(("open", "high", "low", "close"), close) | seen

        def alias(share, symbol, since):
            return {"listing_id": shares[share], "symbol": symbol, "valid_from": since}

        def document(n, source, symbol, filed, title, fetched=None):
            named = {"provider_id": source}
            named |= {"doc_id": str(uuid.UUID(int=200 + n)), "entity_id": symbol, "title": title}
            return (
                named
                | {"source_ref": f"{n}/a", "doc_digest": f"{n:064x}", "byte_count": 1}
                | {"media_type": "text/html", "document_type": "10-Q", "published_at": filed}
                | {"published_precision": "DATE", "available_at": filed}
                | {"availability_basis": "SOURCE_STATED", "right_of_use": "fixture"}
                | {"retrieved_at": fetched}
            )

        written = [
            (
                "raw_bar",
                raw,
                [
                    bar(share, day, close)
                    for share, closes in prices.items()
                    for day, close in zip(days, closes, strict=False)
                    if close is not None
                ]
                + ([bar("SPLT", friday, 60.0)] if return_gaps else []),
            ),
            ("raw_bar", mute, [bar("MUTE", days[0], 3.0)]),
            (
                "corporate_action",
                raw,
                [
                    {"listing_id": shares[share], "effective_date": day, "kind": kind}
                    | {"action_id": f"{kind}-{day}", "ratio": ratio, "amount": amount}
                    | {"provisional": False}
                    | {"provenance": "fixture"}
                    | seen
                    for share, day, kind, ratio, amount in actions
                ],
            ),
            (
                "provider_symbol",
                display,
                [
                    alias(one, "IP" if ip_dispute and one == "SPLT" else one, days[0])
                    for one in MARKET
                    if one not in ("gone", "ended")
                ]
                + [alias("gone", "DUPL", "2020-01-02"), alias("ended", "HELD", "2020-01-02")],
            ),
            (
                "provider_symbol",
                raw,
                [
                    alias("NEWN", "OLDN", "2020-01-02") | {"valid_to": days[0]},
                    alias("ended", "HELD", "2020-01-02") | {"valid_to": days[3]},
                    alias("HELD", "HELD", days[3]) | {"valid_to": None},
                ],
            ),
            (
                "evidence_doc",
                sec,
                [
                    document(1, sec, "OLDN", "2026-08-03", "Before its name", "2026-08-10")
                    | {
                        "accepted_at": "2026-08-04T00:30:00Z"
                    },  # shown that evening, as an insider's trade is
                    document(2, sec, "NEWN", "2026-12-02", "After it", "2026-12-03")
                    | {
                        "accepted_at": "2026-12-01T23:30:00Z"
                    },  # 18:30 in New York: shown the next working day
                    document(3, sec, "DUPL", "2021-02-01", "The first of the name", "2021-03-01"),
                    document(5, sec, "DUPL", "2021-06-01", "Older than its name", "2026-12-03"),
                    document(6, sec, "NEWN", "2021-07-01", "Its fetch day not kept"),
                    *(
                        document(20 + n, sec, "SPLT", day, title, days[3]) | {"accepted_at": at}
                        for n, (title, day, at, _) in enumerate(FILED)
                    ),
                ],
            ),
            (
                "evidence_doc",
                brought,
                [document(4, brought, "NEWN", "2026-12-02", "A person's own")],
            ),
            (
                "market",
                raw,
                [{"market_id": market, "mic": "XNYS", "valid_from": days[0]}],
            ),
            (
                "session",
                raw,
                [
                    {"market_id": market, "session_date": at[:10]}
                    | {"close_utc": at, "half_day": at in CLOSES[1:2]}
                    for at in CLOSES
                ],
            ),
            (
                "listing",
                raw,
                [
                    {"listing_id": shares[one], "market_id": market}
                    | {"issuer_name": f"{one.title()} Company"}
                    for one in MARKET
                ],
            ),
            (
                "universe_member",
                raw,
                [
                    {"universe_id": listed, "listing_id": shares[one], "valid_from": days[3]}
                    for one in ("NEWN", "LATE")
                ],
            ),
        ]
        port = open_store_fixture(root, log)
        try:
            for table, provider, rows in written:
                with stage(root, table, provider, pa.table(as_columns(rows))) as staged:
                    port.commit(staged)
        finally:
            port.close()


MARKET = ("SPLT", "NEWN", "DUPL", "gone", "LATE", "NONE", "MUTE", "HELD", "ended")
CLOSES = (
    "2026-11-25T21:00:00Z",
    "2026-11-27T18:00:00Z",  # the half day after Thanksgiving
    *(f"2026-{day}T21:00:00Z" for day in ("11-30", "12-01", "12-02", "12-03")),
)
FILED = (
    ("1, at 09:00", "2026-11-25", "2026-11-25T14:00:00Z", "2026-11-25"),
    ("2, at 16:05", "2026-11-25", "2026-11-25T21:05:00Z", "2026-11-27"),
    ("3, a half day's 12:30", "2026-11-27", "2026-11-27T17:30:00Z", "2026-11-27"),
    ("4, a half day's 13:05", "2026-11-27", "2026-11-27T18:05:00Z", "2026-11-30"),
    ("5, Friday at 18:00", "2026-11-30", "2026-11-27T23:00:00Z", "2026-11-30"),
    ("6, a date alone", "2026-11-30", None, "2026-12-01"),
    ("7, after the last session here", "2026-12-03", "2026-12-03T21:05:00Z", None),
)
"""Filings by title: the day each is dated, when it was accepted, and the first of `CLOSES` that had
heard of it."""


@pytest.fixture(scope="module")
def price_gap_reader(tmp_path_factory):
    root = tmp_path_factory.mktemp("price-gaps")
    create_data_root(root)
    _market(root, return_gaps=True)
    with closing(asking.statement_reader(root)) as reader:
        yield reader


@pytest.fixture(scope="module")
def agent_reader(tmp_path_factory):
    """A data root with a log, a workspace whose folder only the Host holds and a market,
    the reading process answering its agents' statements, and a real CSV and Parquet beside it."""
    folder = tmp_path_factory.mktemp("agent-sql")
    root = folder / "data"
    create_data_root(root)
    _market(root)
    with HostLog.open(root) as log:  # a folder outside every place the path screen knows
        log.record("workspace.created", ("workspace", "w1"), {"folder": PRIVATE, "name": "w1"})
    with closing(sqlite3.connect(root / "machine" / "log.sqlite")) as con:
        held = con.execute("SELECT folder FROM workspace WHERE workspace_id = 'w1'").fetchone()
    assert held == (PRIVATE,), "the Host holds the private folder the agent must never read"
    (folder / "plain.csv").write_text("a\n1\n", encoding="utf-8")
    pq.write_table(pa.table({"a": [1]}), folder / "plain.parquet")
    reader = asking.statement_reader(root, folder / "ws")
    try:
        yield folder, reader
    finally:
        reader.close()


OFF = "experience.sql_off_the_surface"
REFUSED = "experience.sql_refused"
PRIVATE = "Z:/elsewhere/secret-workspace"


def _the_register_holds_every_line(agent_reader, tmp_path) -> None:
    """The register holds each view's columns as they stand, with a line for every one, and each
    question it offers is answered; before any price was prepared, the market says so."""
    folder, reader = agent_reader
    shown = reader.read("surface")
    assert shown["market"]["price"]["rows"] == 13
    assert shown["market"]["price"]["last_day"] == "2026-12-03"
    root = folder / "data"
    with closing(sql_read.lock(reading_session(root), root)) as session:
        for name, view in sql_read.VIEWS.items():
            stands = [column for column, *_ in session.execute(f"DESCRIBE {name}").fetchall()]
            laid = {"name", *FILING_COLUMNS} if name == "member" else ()
            assert stands == [one for one in view["columns"] if one not in laid], name
            assert all((view["line"], *view["columns"].values())), name
        said = Mock(wraps=session.execute)
        sql_read.described(SimpleNamespace(execute=said, sql=session.sql))
        asked = [one for call in said.call_args_list for one in call.args[0].split(";\n")]
        for name in shown["market"]:  # all in one statement pass the memory a session has
            assert sum(one.endswith(f" FROM {name}") for one in asked) == 1, name
    for view in (*shown["market"].values(), *shown["sources"].values()):
        for ask in view["asks"]:
            statement = ask["statement"]
            past = " member " in statement and (" day " in statement or "until >=" in statement)
            unlaid = pytest.raises(DataError, match=r"is not held|No fund filing of this list")
            with unlaid if past else nullcontext():  # a past list, which this store has not laid
                assert reader.read("sql", statement=statement)["columns"], ask
    late = {"waits": lambda: "a newer name waits"}
    assert reader.read("surface", **late)["notes"] == ["a newer name waits"]
    for view, told in (("company", ["a newer name waits"]), ("experience", [])):
        read = reader.read("sql", statement=f"SELECT count(*) FROM {view}", **late)
        assert read["notes"] == told, view

    create_data_root(tmp_path / "data")
    empty = asking.statement_reader(tmp_path / "data")
    try:
        with pytest.raises(DataError, match=sql_read.NO_MARKET):
            empty.read("sql", statement="SELECT * FROM price")
        assert {view["rows"] for view in empty.read("surface")["market"].values()} == {0}
        _market(tmp_path / "data")  # the first prices come while the reader stands
        assert empty.read("surface")["market"]["price"]["rows"] == 13
    finally:
        empty.close()


@pytest.mark.proves("data_layer.a_table_begins_from_every_row_of_a_statement")
def test_a_statement_is_written_whole_with_when_each_column_was_known(agent_reader):
    """In the store's staging, and nowhere else a table's file may go."""
    folder, reader = agent_reader
    (folder / "data" / "staging").mkdir(exist_ok=True)
    to = folder / "data" / "staging" / "rows.parquet"
    ahead = "lead(close) OVER (PARTITION BY symbol ORDER BY day) AS next"
    asked = {"file": to, "at_most": 10**6}
    told = reader.read("table", statement=f"SELECT day, symbol, close, {ahead} FROM price", **asked)
    assert (told["rows"], told["through"]) == (13, "2026-12-03")
    assert [(one["name"], one["known"], one["hides"]) for one in told["columns"]] == [
        ("day", 0, []),
        ("symbol", 0, []),
        ("close", 0, ["shares_today"]),
        ("next", None, ["shares_today"]),
    ]
    assert pq.read_table(to).num_rows == 13
    for day, known in (("known_day", 0), ("public_day", None)):  # its own day's close is too early
        filed = f"SELECT symbol, {day} AS day, 1.0 AS filed FROM filing WHERE symbol IS NOT NULL"
        told = reader.read("table", statement=filed, **asked)
        assert [one["known"] for one in told["columns"]] == [known] * 3
    for statement, more, code in (
        ("SELECT * FROM experience", {}, "data_take.history_view"),
        ("SELECT * FROM price", {"file": folder / "beside.parquet"}, REFUSED),
        ("SELECT * FROM price", {"at_most": 100}, "table.too_large"),
        ("SELECT * FROM raw_bar_latest", {}, OFF),
    ):
        with pytest.raises(DataError) as refused:
            reader.read("table", statement=statement, **asked | more)
        assert refused.value.failure.code == code


@pytest.mark.proves(
    "data_layer.a_table_begins_from_every_row_of_a_statement",
    "data_layer.an_agent_statement_reads_one_select_with_nothing_in_reach",
)
@pytest.mark.parametrize(
    "order", [1, -1, None], ids=["as-they-came", "the-last-recorded-first", "a-disputed-split"]
)
def test_close_as_traded_puts_back_the_splits_that_it_can(tmp_path, order):
    """Known splits multiply in date order and a disputed split leaves the earlier price empty."""
    create_data_root(tmp_path)
    splits = (("2026-12-01", 1.01), ("2026-12-02", 1.02), ("2026-12-03", 1.03))
    held = splits[::order] if order is not None else (("2026-12-07", 1.118),)
    _market(tmp_path, basis="split_adjusted", splits=held, ip_dispute=order is None)
    with closing(reading_session(tmp_path)) as session:
        if order is not None:
            assert 1.01 * 1.02 * 1.03 != 1.03 * 1.02 * 1.01
            asked = "SELECT close_as_traded FROM price WHERE symbol = 'SPLT' ORDER BY day LIMIT 1"
            assert session.execute(asked).fetchone() == (80.0 * (1.01 * 1.02 * 1.03),)
            return
        asked = "SELECT close, close_as_traded FROM price WHERE symbol = 'IP' ORDER BY day LIMIT 2"
        answer = sql_read.answer(session, statement=asked, root=tmp_path)
    assert answer["rows"] == [[32.73, None], [32.05, 32.05]]
    assert any(
        "IP" in note and "2026-12-07" in note and "1.118" in note for note in answer["notes"]
    )


@pytest.mark.proves("data_layer.an_agent_statement_reads_one_select_with_nothing_in_reach")
@pytest.mark.parametrize(
    ("statement", "code", "words"),
    [
        pytest.param(
            "SELECT close, volume, round(total_return, 4) FROM price WHERE symbol = 'SPLT'"
            " ORDER BY day",
            None,
            [[20.0, 400.0, None], [25.0, 400.0, 0.25], [26.0, 100.0, 0.04], [27.0, 100.0, 0.0385]],
            id="a-split-after-the-bar",
        ),
        pytest.param(
            "SELECT close_as_traded FROM price WHERE symbol = 'SPLT' ORDER BY day",
            None,
            [[80.0], [100.0], [26.0], [27.0]],
            id="what-a-share-cost-on-its-day",
        ),
        pytest.param(
            "SELECT count(*), any_value(former_symbols), any_value(name),"
            " round(max(total_return), 4), last(close ORDER BY day) FROM price JOIN company"
            " USING (symbol) WHERE symbol = 'NEWN'",
            None,
            [[4, "OLDN", "Newn Company", 0.1, 12.1]],
            id="renamed-with-a-dividend-and-a-split-to-come",
        ),
        pytest.param(
            "SELECT p.symbol, count(*), min(close), name FROM price p JOIN company USING (symbol)"
            " WHERE symbol IN ('DUPL', 'LATE') GROUP BY ALL ORDER BY 1",
            None,
            [["DUPL", 4, 5.0, "Dupl Company"], ["LATE", 1, 7.0, "Late Company"]],
            id="one-symbol-of-two-listings",
        ),
        pytest.param(
            "SELECT symbol, name, known_since IS NOT NULL FROM company WHERE first_day IS NULL"
            " AND symbol NOT IN (SELECT symbol FROM price) ORDER BY 1",
            None,
            [["HELD", "Held Company", True], ["NONE", "None Company", True]],
            id="a-company-without-prices-one-under-a-name-passed-on",
        ),
        pytest.param(
            "SELECT symbol, public_day, title FROM filing WHERE symbol IS DISTINCT FROM 'SPLT'"
            " ORDER BY public_day",
            None,
            [
                [None, "2021-02-01", "The first of the name"],
                ["DUPL", "2021-06-01", "Older than its name"],
                [None, "2021-07-01", "Its fetch day not kept"],
                ["NEWN", "2026-08-03", "Before its name"],
                ["NEWN", "2026-12-02", "After it"],
            ],
            id="a-filing-follows-the-company-it-was-fetched-for",
        ),
        pytest.param(
            "SELECT title, public_day, known_day FROM filing WHERE symbol = 'SPLT' ORDER BY title",
            None,
            [[title, day, known] for title, day, _, known in FILED],
            id="a-filing-is-judged-from-the-first-close-that-had-heard-of-it",
        ),
        pytest.param(
            "SELECT count(*) FROM price WHERE symbol = 'MUTE'", None, [[0]], id="no-basis-no-price"
        ),
        pytest.param(
            "SELECT list, symbol, since, until FROM member ORDER BY symbol",
            None,
            [["SP500", one, "2026-12-03", None] for one in ("LATE", "NEWN")],
            id="a-list-known-from-a-day",
        ),
        pytest.param(
            "WITH t AS (SELECT * FROM experience) SELECT count(*) AS trials FROM t",
            None,
            [[0]],
            id="a-cte-over-a-view",
        ),
        pytest.param(
            "WITH a AS (SELECT 1 AS n), B AS (SELECT n + 1 AS n FROM A) SELECT (SELECT max(n) FROM"
            " a), n FROM (WITH RECURSIVE r AS (SELECT n FROM b UNION ALL SELECT n + 1 FROM r WHERE"
            " n < 3) SELECT max(n) AS n FROM r)",
            None,
            [[1, 3]],
            id="ctes-in-their-scope",
        ),
        pytest.param("the register", None, None, id="the-register"),
        pytest.param(
            "price gap",
            None,
            ("SPLT", "2026-12-03", "2026-12-01", 2.0, 8 * (27.0 + 2) / 100.0 - 1),
            id="split-gap",
        ),
        pytest.param(
            "price gap",
            None,
            ("NEWN", "2026-12-03", "2026-12-01", 1.0, (12.1 + 1) / 11.0 - 1),
            id="dividend-gap",
        ),
        pytest.param(
            "price gap",
            None,
            ("SPLT", "2026-11-30", "2026-11-27", 0.0, 80.0 / 60.0 - 1),
            id="ordinary-weekend",
        ),
        pytest.param("annual swing", None, None, id="annual-swing"),
        pytest.param(
            "SELECT * FROM (WITH market_share AS (SELECT 1) SELECT * FROM market_share),"
            " market_share",
            OFF,
            "market_share is off",
            id="a-cte-beside-its-scope",
        ),
        pytest.param(
            "WITH market_share AS (SELECT * FROM market_share) SELECT * FROM market_share",
            OFF,
            "market_share is off",
            id="a-cte-of-its-own-name",
        ),
        pytest.param(
            "WITH RECURSIVE raw_bar_latest AS (SELECT count(*) AS n FROM raw_bar_latest UNION ALL"
            " SELECT n + 1 FROM raw_bar_latest WHERE n < 3) SELECT * FROM raw_bar_latest",
            OFF,
            "raw_bar_latest is off",
            id="a-recursive-ctes-first-half",
        ),
        pytest.param("SELECT * FROM range(1500)", None, [[n] for n in range(1000)], id="row-bound"),
        pytest.param("SELECT * FROM prices", OFF, "read `price`", id="nearest-view"),
        pytest.param("SELECT * FROM raw_bar_latest", OFF, "read `price`", id="an-inner-view"),
        pytest.param(
            "SELECT * FROM factor",
            "experience.sql_names_no_workspace",
            "this question names none",
            id="factors-of-no-workspace",
        ),
        pytest.param(
            "SELECT clos FROM price", REFUSED, "the nearest is close", id="nearest-column"
        ),
        pytest.param(
            "SELECT day FROM price WHERE ticker = 'A'", REFUSED, "nearest is symbol", id="also"
        ),
        pytest.param("SELECT nosuch(day) FROM price", REFUSED, "nosuch", id="no-function"),
        pytest.param("SELECT symbol, max(day) FROM price", REFUSED, "GROUP BY", id="no-group"),
        pytest.param(
            "SELECT symbol, count(*) days FROM price GROUP BY symbol",
            "experience.sql_unreadable",
            "line 1, at days: days is a word of the language; to use it as a name, write AS days",
            id="a-reserved-name",
        ),
        pytest.param(
            "SELECT symbol,\n day close volume FROM price",
            "experience.sql_unreadable",
            "line 2, at volume: a comma is missing before it",
            id="a-missing-comma",
        ),
        pytest.param(
            "SELECT day FROM price WHERE day > 2026-12-01",
            REFUSED,
            "a date stands in quotes: write '2026-12-01'",
            id="a-date-without-quotes",
        ),
        pytest.param(
            'SELECT day FROM price WHERE symbol = "SPLT"', REFUSED, "single quotes", id="a-text"
        ),
        pytest.param("SELECT folder FROM log.workspace", OFF, "workspace is off", id="host-only"),
        pytest.param(
            "SELECT * FROM query('SELECT folder FROM log.workspace')", OFF, "query is", id="query"
        ),
        pytest.param("SUMMARIZE log.workspace", OFF, "SUMMARIZE", id="summarize"),
        pytest.param("SELECT count(*) FROM lake.world.raw_bar", OFF, "raw_bar is", id="lake-table"),
        pytest.param("SELECT path FROM duckdb_databases()", OFF, "duckdb_databases", id="engine"),
        pytest.param(
            "SELECT current_setting('extension_directory')", OFF, "current_setting", id="setting"
        ),
        pytest.param(
            "SELECT * FROM read_csv('{folder}/plain.csv')", OFF, "read_csv", id="read-csv"
        ),
        pytest.param(
            "SELECT 1; SELECT 2",
            "experience.sql_invalid",
            "`SELECT 1` and then `SELECT 2`",
            id="two",
        ),
        pytest.param(
            "INSERT INTO log.event VALUES (1)",
            "experience.sql_invalid",
            "INSERT; nothing is written",
            id="insert",
        ),
        pytest.param("ATTACH ':memory:' AS other", "experience.sql_invalid", "ATTACH", id="attach"),
        pytest.param(
            "COPY (SELECT 1) TO '{folder}/out.csv'", "experience.sql_invalid", "COPY", id="copy"
        ),
        pytest.param("PRAGMA version", "experience.sql_invalid", "PRAGMA", id="pragma"),
        pytest.param(
            "SET enable_external_access = true", "experience.sql_invalid", "SET", id="set"
        ),
        pytest.param("SELECT * FROM read_csv('{folder}/plain.csv')", "locked", None, id="lock-csv"),
        pytest.param(
            "SELECT * FROM read_parquet('{folder}/plain.parquet')",
            "locked",
            None,
            id="lock-parquet",
        ),
        pytest.param(
            "SELECT 1 + INTERVAL 1 DAY + DATE '2026-12-01' + 'x'::DATE",
            REFUSED,
            "its words are withheld",
            id="engine-words-withheld",
        ),
    ],
)
def test_an_agent_statement_is_one_select_answered_with_no_file_network_or_path(
    agent_reader, tmp_path, request, statement, code, words
):
    """requirement: the reading process answers one SELECT over the registered views, a price in
    today's shares under today's symbol, and refuses all else by what to change, giving no path."""
    if statement == "the register":
        _the_register_holds_every_line(agent_reader, tmp_path)
        return
    if statement == "price gap":
        reader = request.getfixturevalue("price_gap_reader")
        symbol, day, since, dividend, total_return = words
        where = f"FROM price WHERE symbol = '{symbol}' AND day = '{day}'"
        answered = reader.read("sql", statement=f"SELECT dividend, total_return {where}")
        assert answered["rows"] == [[dividend, total_return]]
        assert answered["notes"] == [sql_read.ONE_DAYS]
        aggregate = reader.read("sql", statement=f"SELECT max(total_return) AS level {where}")
        assert aggregate["notes"] == [sql_read.ONE_DAYS]
        own = reader.read("sql", statement=f"SELECT sum(close) AS total_return {where}")
        assert own["notes"] == [], "this alias does not read the daily return"
        assert "since" in reader.read("surface")["market"]["price"]["columns"]
        dated = reader.read("sql", statement=f"SELECT since {where}")
        assert dated["rows"] == [[since]]
        return
    if statement == "annual swing":
        reader = request.getfixturevalue("price_gap_reader")
        annual = next(
            ask["statement"]
            for ask in reader.read("surface")["market"]["price"]["asks"]
            if "a_year" in ask["statement"]
        )
        swing = reader.read("sql", statement=annual.replace("'TSLA'", "'SPLT'"))
        weekend = 80.0 / 60.0 - 1
        tuesday = 100.0 / 80.0 - 1
        assert swing["rows"] == [
            [pytest.approx(statistics.stdev([weekend, tuesday]) * math.sqrt(252))]
        ]
        return
    folder, reader = agent_reader
    asked = statement.format(folder=folder.as_posix())
    if code == "locked":  # the agents' session itself, past the surface: external access is off
        root = folder / "data"
        with closing(sql_read.lock(reading_session(root), root)) as session:
            with pytest.raises(duckdb.PermissionException, match="disabled by configuration"):
                session.execute(asked)
            with pytest.raises(duckdb.InvalidInputException, match="locked"):
                session.execute("SET enable_external_access = true")
        return
    if code is None:
        read = reader.read("sql", statement=asked)
        assert read["rows"] == words
        assert read["truncated"] == ("range(1500)" in asked)
        daily_notes = read["notes"].count(sql_read.ONE_DAYS)
        assert daily_notes == int("total_return" in asked)
        list_notes = [note for note in read["notes"] if note != sql_read.ONE_DAYS]
        assert bool(list_notes) == ("FROM member" in asked), "a list says from when it is known"
        return
    with pytest.raises(DataError) as refused:
        reader.read("sql", statement=asked)
    said = str(refused.value)
    assert refused.value.failure.code == code and words in said, said
    assert folder.as_posix().lower() not in said.replace("\\", "/").lower(), said
    assert "secret-workspace" not in said, said


BASE, OWN = ("blake3:" + letter * 64 for letter in "ab")
"""The part of a catalog every workspace has, and the part of one's own factor."""


def _values(port, workspace, part, values, *, began_us):
    """A build of one part: each factor's value by share and day."""
    keys = [*dict.fromkeys(key for given in values.values() for key in given)]
    told = [
        f"{part[-1]}{share}{day}{[v[share, day] for v in values.values()]}" for share, day in keys
    ]
    listing = {one: str(uuid.UUID(int=n + 1)) for n, one in enumerate(MARKET)}
    rows = {
        "listing_id": [listing[share] for share, _ in keys],
        "session_date": pa.array([date.fromisoformat(day) for _, day in keys]),
        "input_digest": told,
        "row_hash": told,
        "cutoff_set_hash": ["c"] * len(keys),
    }
    rows |= {name: [given[key] for key in keys] for name, given in values.items()}
    text = dict.fromkeys(
        ("receipt_hash", "raw_input_hash", "action_set_hash", "market_reference_revision"), "{}"
    )
    text |= {
        "part": part,
        "coverage": "{}",
        "idempotency_key": "k",
        "cutoffs": [],
        "ineligible": [],
    }
    text |= {"first_session": date(2026, 11, 30), "last_session": date(2026, 12, 3)}
    receipts = pa.Table.from_pylist(
        [text | {"listing_id": one} for one in sorted(set(rows["listing_id"]))], RECEIPTS
    )
    publish(port, workspace, [PartRows(part, pa.table(rows))], receipts, began_us=began_us)


@pytest.fixture(scope="module")
def factors_asked(tmp_path_factory):
    """The market with two workspaces' factor values: both chose NEWN's; w2 chose another value of
    SPLT's; w1 has a factor of its own and, later, a corrected value of SPLT's last day; none has a
    row on 2 December. What each workspace's Host hands down, w1's also as it read before."""
    root = tmp_path_factory.mktemp("factors-asked") / "data"
    create_data_root(root)
    _market(root)
    days = ("2026-11-30", "2026-12-01", "2026-12-03")

    def momentum(splt):
        by_day = [*(("SPLT", *one) for one in zip(days, splt, strict=True)), ("NEWN", days[2], 7.0)]
        return {(share, day): value for share, day, value in by_day}

    def layer(*parts):
        made = [
            SimpleNamespace(binding=SimpleNamespace(catalog_hash=part), factor_ids=names)
            for part, names in parts
        ]
        return SimpleNamespace(parts=made)

    given = {}
    with HostLog.open(root) as log:
        port = open_store_fixture(root, log)
        ours = layer((BASE, ("momentum",)), (OWN, ("my_rule",)))

        def asked(workspace, held, lines, own=(), seen_us=None):
            later = () if seen_us is None else told_after(log.read, seen_us)
            rows = ValueRows(port.lake, workspace, held, root=root, read=log.read, later=later)
            return Factors(rows.asked(), {one: f"What {one} is." for one in lines}, frozenset(own))

        try:
            _values(port, "w1", BASE, {"momentum": momentum([1.0, 2.0, 3.0])}, began_us=1)
            _values(port, "w1", OWN, {"my_rule": {("SPLT", days[2]): 0.5}}, began_us=2)
            _values(port, "w2", BASE, {"momentum": momentum([1.0, 2.0, 30.0])}, began_us=3)
            ((before,),) = log.read("SELECT max(occurred_us) FROM event WHERE type = ?", (BUILT,))
            _values(port, "w1", BASE, {"momentum": {("SPLT", days[2]): 3.5}}, began_us=4)
            named = ("momentum", "my_rule", "my_next")
            given["w1"] = asked("w1", ours, named, ("my_rule", "my_next"))
            given["w1 before"] = asked("w1", ours, named, ("my_rule", "my_next"), before)
            given["w2"] = asked("w2", layer((BASE, ("momentum",))), ("momentum",))
            given["w3"] = asked("w3", layer((BASE, ("momentum",))), ("momentum",))
        finally:
            port.close()
    with closing(asking.statement_reader(root)) as reader:
        yield reader, given


_OF_SPLT = "SELECT day, momentum FROM factor WHERE symbol = 'SPLT' ORDER BY day"
_SHARED = "momentum: the machine's values, which its workspaces share, as this one chose them"
_GAP = "on 3 days from 2026-11-30 to 2026-12-03; none on 1 trading day between: 2026-12-02"


@pytest.mark.proves("data_layer.a_workspace_asks_its_own_factor_values")
@pytest.mark.parametrize(
    ("workspace", "statement", "last", "words"),
    [
        pytest.param("w1", _OF_SPLT, ["2026-12-03", 3.5], [_SHARED, _GAP], id="its-newest"),
        pytest.param("w2", _OF_SPLT, ["2026-12-03", 30.0], [_SHARED, _GAP], id="another-choice"),
        pytest.param("w1 before", _OF_SPLT, ["2026-12-03", 3.0], [_GAP], id="as-known-then"),
        pytest.param(
            "w1",
            "SELECT day, my_rule FROM factor WHERE my_rule IS NOT NULL",
            ["2026-12-03", 0.5],
            ["my_rule: this workspace's own, on 2026-12-03 alone"],
            id="a-factor-of-its-own",
        ),
        pytest.param(
            "w1",
            "SELECT f.momentum, p.close FROM factor f JOIN price p USING (symbol, day)"
            " WHERE symbol = 'NEWN'",
            [7.0, 12.1],
            [_SHARED],
            id="beside-the-price",
        ),
        pytest.param(
            "w2",
            "SELECT my_rule FROM factor",
            "experience.sql_refused",
            "`factor` has symbol, day, known_since, momentum",
            id="another-workspaces-factor",
        ),
        pytest.param(
            "w1",
            "SELECT my_next FROM factor",
            "experience.sql_refused",
            "my_next is a factor of this workspace with no value here yet",
            id="not-worked-out-yet",
        ),
        pytest.param(
            "w3", _OF_SPLT, "experience.no_factor_values", "prepare its data first", id="no-value"
        ),
    ],
)
def test_a_workspace_asks_the_factor_values_it_chose(
    factors_asked, workspace, statement, last, words
):
    """Its own choice as it stands or stood, whose the values are and the days with none; never
    another's, and an empty table for no name it lacks."""
    reader, given = factors_asked
    if isinstance(last, str):
        with pytest.raises(DataError) as refused:
            reader.read("sql", statement=statement, factors=given[workspace])
        assert refused.value.failure.code == last and words in str(refused.value)
        return
    read = reader.read("sql", statement=statement, factors=given[workspace])
    assert read["rows"][-1] == last
    said = " ".join(read["notes"])
    assert all(one in said for one in words) and "were told on 20" in said, said
    assert not reader.read("sql", statement="SELECT max(day) FROM price")["notes"]


@pytest.mark.proves("data_layer.a_workspace_asks_its_own_factor_values")
def test_the_register_shows_a_workspace_its_own_factors(factors_asked):
    """What one may ask is said for the workspace that asks, every column of it with its line, and
    a table that begins from it knows its values at their day's close."""
    reader, given = factors_asked
    shown = reader.read("surface", factors=given["w1"])["market"]["factor"]
    assert (shown["rows"], shown["first_day"], shown["last_day"]) == (4, "2026-11-30", "2026-12-03")
    assert shown["columns"]["my_rule"] == "What my_rule is."
    whole = reader.read("sql", statement="SELECT * FROM factor", factors=given["w1"])
    assert whole["columns"] == [*shown["columns"]]
    assert (
        "my_rule" not in reader.read("surface", factors=given["w2"])["market"]["factor"]["columns"]
    )
    assert "factor" not in reader.read("surface")["market"]
    statement = "SELECT symbol, day, momentum, known_since FROM factor"
    file = reader.root / "staging" / "asked.parquet"
    asked = {"statement": statement, "file": file, "at_most": 10**6, "factors": given["w1 before"]}
    told = reader.read("table", **asked, cutoff_us=2 * 10**15)
    known = [(one["name"], one["known"]) for one in told["columns"]]
    assert known == [("symbol", 0), ("day", 0), ("momentum", 0), ("known_since", None)]
    assert 3.0 in pq.read_table(file)["momentum"].to_pylist()


@pytest.mark.proves("data_layer.a_statement_is_taken_to_the_one_folder")
@pytest.mark.parametrize(
    ("statement", "code", "held"),
    [
        pytest.param(
            "SELECT symbol, day, close, total_return, volume * 2 AS volume FROM price"
            " WHERE symbol = 'SPLT' ORDER BY day; -- the split one",
            None,
            [["SPLT", "2026-11-30", "20.0", ""], ["SPLT", "2026-12-01", "25.0", "0.25"]],
            id="csv",
        ),
        pytest.param(
            "SELECT symbol, name FROM company ORDER BY symbol", None, None, id="without-a-day"
        ),
        pytest.param("SELECT * FROM price ORDER BY symbol, day", "parquet", None, id="parquet"),
        pytest.param(
            "SELECT * FROM experience", "data_take.history_view", "data ask", id="the-history"
        ),
        pytest.param(
            "SELECT * FROM price WHERE day = '2026-12-06'",
            "data_take.empty",
            "to 2026-12-03, on trading days",
            id="no-session",
        ),
        pytest.param(
            "SELECT * FROM range(5000001)", "data_take.too_many_rows", "5,000,000", id="too-long"
        ),
        pytest.param("SELECT clos FROM price", REFUSED, "the nearest is close", id="a-column"),
        pytest.param("SELECT 1 AS n", "data_take.not_written", "MB free", id="no-room"),
        pytest.param("SELECT * FROM '{taken}/other.csv'", OFF, "off the surface", id="a-file"),
        pytest.param(
            "SELECT * FROM read_csv('{taken}/other.csv')", OFF, "off the surface", id="read-csv"
        ),
    ],
)
def test_a_whole_table_is_written_where_no_statement_reads(
    agent_reader, statement, code, held
) -> None:
    """The reading process writes what the SELECT answers, every row, to the folder it was given
    and to no other; the register's line follows a column the statement did not make itself."""
    _folder, reader = agent_reader
    taken = reader.taken
    taken.mkdir(parents=True, exist_ok=True)
    (taken / "other.csv").write_text("a\n1\n", encoding="utf-8")
    asked = statement.format(taken=taken.as_posix())
    parquet = code == "parquet"
    file = taken / "none" / "x.csv" if held == "MB free" else taken / "x.csv"
    if code is not None and not parquet:
        with pytest.raises(DataError) as refused:
            reader.read("take", statement=asked, file=file, parquet=False)
        assert refused.value.failure.code == code and held in str(refused.value)
        return
    said = reader.read("take", statement=asked, file=file, parquet=parquet)
    answered = reader.read("sql", statement=asked)
    lines = said["columns"]
    assert list(lines) == answered["columns"] and said["rows"] == len(answered["rows"])
    if parquet:
        assert pq.read_table(file).num_rows == said["rows"] == 13
        return
    with file.open(encoding="utf-8", newline="") as opened:
        header, *rows = csv.reader(opened)
    assert header == answered["columns"]
    assert rows == [["" if cell is None else str(cell) for cell in row] for row in answered["rows"]]
    if held is None:
        assert said["first_day"] is said["last_day"] is None
        return
    assert [row[:4] for row in rows[:2]] == held
    assert (said["first_day"], said["last_day"]) == ("2026-11-30", "2026-12-03")
    assert lines["close"] == sql_read.VIEWS["price"]["columns"]["close"] and lines["volume"] is None


@pytest.mark.proves("data_layer.a_statement_is_taken_to_the_one_folder")
def test_the_session_writes_to_no_other_folder(agent_reader, tmp_path, monkeypatch) -> None:
    """Restrict exports to their folder and place a complete file under a free name."""
    folder, _ = agent_reader
    root = folder / "data"
    with (
        closing(sql_read.lock(reading_session(root), root, tmp_path / "taken")) as session,
        pytest.raises(duckdb.PermissionException, match="disabled by configuration"),
    ):
        session.execute(f"COPY (SELECT 1) TO '{(tmp_path / 'x.csv').as_posix()}'")
    reader = agent_reader[1]
    reader.taken.mkdir(parents=True, exist_ok=True)
    statement = "SELECT i, uuid() AS nonce, i::HUGEINT AS big FROM range(1001) AS numbers(i)"
    file = reader.taken / "capped.parquet"
    said = reader.read("sql", statement=statement, count_all=True, file=file)
    assert said["truncated"] and (said["shown_rows"], said["total_rows"]) == (1000, 1001)
    assert said["rows"][0][2] == 0 and type(said["rows"][0][2]) is int
    assert said["whole_table"]["rows"] == 1001
    assert pq.read_table(file).column("nonce").to_pylist()[:1000] == [
        row[1] for row in said["rows"]
    ]

    outside = tmp_path / "outside.parquet"
    refused = reader.read("sql", statement=statement, count_all=True, file=outside)
    assert not outside.exists()
    assert len(refused["rows"]) == 1000
    assert refused["file_issue"] == {"code": "data_take.not_written"}

    def unsupported(_target, _source):
        raise OSError(errno.EOPNOTSUPP, "hard links are unsupported")

    with monkeypatch.context() as volume:
        volume.setattr(Path, "hardlink_to", unsupported)
        for collision in (False, True):
            folder = reader.taken / str(collision)
            with taken.staged(folder, parquet=True, wait_seconds=0) as table:
                if collision:
                    table.file.write_bytes(b"the existing file")
                table.staged.write_bytes(b"the complete table")
                published = table.name_it()
                assert published.read_bytes() == b"the complete table"
                if collision:
                    assert published != table.file
                    assert table.file.read_bytes() == b"the existing file"
                else:
                    assert published == table.file
            assert not table.staged.exists()


HOUR_US = 3_600_000_000


@pytest.fixture(scope="module")
def forward_log(tmp_path_factory):
    """One chain of research books in w1, its log's clock moved by hand: d1 and d2 booked and
    reviewed before their entries open and settled on consecutive sessions, d3 booked after its
    entry opened, d4 reviewed and never settled, d5 never reviewed, d6 reviewed after its holding
    ended, and d1 booked again after its outcome; with the moment before any outcome."""
    root = tmp_path_factory.mktemp("forward") / "data"
    create_data_root(root)
    sessions = {  # formation: (entry, holding end)
        "d1": ("2026-12-01", "2026-12-02", "2026-12-03"),
        "d2": ("2026-12-02", "2026-12-03", "2026-12-04"),
        "d3": ("2026-12-03", "2026-12-04", "2026-12-07"),
        "d4": ("2026-12-04", "2026-12-07", "2026-12-08"),
        "d5": ("2026-12-07", "2026-12-08", "2026-12-09"),
        "d6": ("2026-12-08", "2026-12-09", "2026-12-10"),
    }
    with HostLog.open(root) as log:
        log.record("workspace.created", ("workspace", "w1"), {"name": "w1"})
        start = log.clock()

        def book(day: str, publication: str, entry_open_us: int) -> None:
            forward_record.record_book(
                log,
                "w1",
                publication=publication,
                proposal="proposal-" + publication,
                chain="chain-1",
                formation_session=date.fromisoformat(sessions[day][0]),
                entry_open_us=entry_open_us,
                holding_end_open_us=start + 20 * HOUR_US,
            )

        def settle(day: str, publication: str, net: float) -> None:
            forward_record.record_outcome(
                log,
                "w1",
                proposal="proposal-" + publication,
                entry_session=date.fromisoformat(sessions[day][1]),
                holding_end_session=date.fromisoformat(sessions[day][2]),
                gross_return=net + 0.001,
                net_returns={5: net, 10: net - 0.001},
            )

        def published(day: str, net: float | None = None) -> SimpleNamespace:
            """d2's update publication as record_forward_days reads it: its book, or later the
            publication that settles it."""
            formed, entry, end = (date.fromisoformat(s) for s in sessions[day])
            at = datetime.fromtimestamp(0, UTC)
            schedule = SimpleNamespace(
                formation_session=formed,
                entry_open_at=at + timedelta(microseconds=start + 10 * HOUR_US),
                holding_end_open_at=at + timedelta(microseconds=start + 20 * HOUR_US),
            )
            settled = SimpleNamespace(
                phase="OUTCOME_SETTLED",
                proposal_hash="proposal-" + day,
                gross_return=None if net is None else net + 0.001,
                net_return_5bps=net,
                net_return_10bps=None if net is None else net - 0.001,
                entry=SimpleNamespace(
                    schedule=SimpleNamespace(entry_session=entry, holding_end_session=end)
                ),
            )
            return SimpleNamespace(
                review_name=day,
                checkpoint_hash="chain-1",
                pending_proposal=SimpleNamespace(content_hash="proposal-" + day, schedule=schedule)
                if net is None
                else None,
                events=() if net is None else (settled,),
            )

        for day in ("d1", "d4", "d5", "d6"):
            book(day, day, start + 10 * HOUR_US)
        for _ in range(2):  # a publish and its retry
            record_forward_days((log, "w1"), (published("d2"),))
        book("d3", "d3", start - HOUR_US)  # its entry had opened
        book("d1", "d1", start + 10 * HOUR_US)  # the same book again: registered once
        for day in ("d1", "d2", "d3", "d4", "never-booked"):
            forward_record.record_review(log, "w1", publication=day, review="review-" + day)
        log.clock(at_least=start + 30 * HOUR_US)  # every holding has ended
        forward_record.record_review(log, "w1", publication="d6", review="review-d6")
        reviews = ["review-d2", "review-d6", "review-never-booked"]
        assert forward_record.reviewed_publications(log, "w1", reviews) == {
            "review-d2": "d2",
            "review-d6": "d6",
        }
        assert forward_record.reviewed_publications(log, "another", reviews) == {}
        before = log.clock()
        for day, net in (("d1", 0.01), ("d3", -0.03), ("d5", 0.04), ("d6", 0.05)):
            settle(day, day, net)
        for _ in range(2):  # the settling publish and its retry
            record_forward_days((log, "w1"), (published("d2", 0.02),))
        settle("d1", "d1", 0.5)  # settled again: recorded once
        book("d1", "d1-corrected", start + 10 * HOUR_US)
        settle("d1", "d1-corrected", 0.6)
        log.flush()
    return root, before


@pytest.mark.proves("data_layer.a_forward_record_links_only_days_known_before_their_outcome")
@pytest.mark.parametrize(
    ("cut", "days", "periods"),
    [
        pytest.param(
            False,
            [
                ("2026-12-01", "FORWARD", None),
                ("2026-12-01", "CORRECTION", "d1"),
                ("2026-12-02", "FORWARD", None),
                ("2026-12-03", "BACKFILLED", "BOOK_RECORDED_AFTER_ENTRY_OPEN"),
                ("2026-12-04", "OUTCOME_NOT_YET_SETTLED", None),
                ("2026-12-07", "NO_REVIEW", None),
                ("2026-12-08", "BACKFILLED", "REVIEW_RECORDED_AFTER_HOLDING_END_OPEN"),
            ],
            [("2026-12-02", "2026-12-04", 2, {"5": 1.01 * 1.02 - 1, "10": 1.009 * 1.019 - 1})],
            id="now",
        ),
        pytest.param(
            True,
            [
                ("2026-12-01", "OUTCOME_NOT_YET_SETTLED", None),
                ("2026-12-02", "OUTCOME_NOT_YET_SETTLED", None),
                ("2026-12-03", "BACKFILLED", "BOOK_RECORDED_AFTER_ENTRY_OPEN"),
                ("2026-12-04", "OUTCOME_NOT_YET_SETTLED", None),
                ("2026-12-07", "NO_REVIEW", None),
                ("2026-12-08", "BACKFILLED", "REVIEW_RECORDED_AFTER_HOLDING_END_OPEN"),
            ],
            [],
            id="before-any-outcome",
        ),
    ],
)
def test_a_forward_record_links_only_days_known_before_their_outcome(
    forward_log, cut, days, periods
):
    """The log's own knowledge time, at any cut, decides each day; nothing is recorded twice."""
    root, before = forward_log
    session = reading_session(root)
    assert session is not None, "the reading views need DuckDB's sqlite extension"
    with closing(session):
        read = reading.forward_record(session, workspace="w1", cutoff_us=before if cut else None)
    (record,) = read["records"]
    assert [
        (d["formation_session"], d["status"], d.get("reason") or d.get("corrects"))
        for d in record["days"]
    ] == days
    assert [
        (p["start"], p["end"], p["sessions"], p["net_return"], "annualized_net_return" in p)
        for p in record["forward_periods"]
    ] == [(*p[:3], pytest.approx(p[3]), False) for p in periods]
    assert read["disclosure"] == reading.FORWARD_DISCLOSURE
    with closing(sqlite3.connect(root / "machine" / "log.sqlite")) as con:
        counts = dict(
            con.execute(
                "SELECT type, count(*) FROM event WHERE type IN"
                " ('prediction.registered', 'review.published', 'outcome.observed') GROUP BY type"
            ).fetchall()
        )
    assert counts == {"prediction.registered": 7, "review.published": 5, "outcome.observed": 6}
    with closing(sqlite3.connect(root / "machine" / "log.sqlite")) as con:
        (retried,) = con.execute(  # d2 published and settled twice: one book, one outcome
            "SELECT count(*), count(outcome_seq) FROM prediction"
            " WHERE json_extract(target, '$.publication') = 'd2'"
        ).fetchall()
    assert retried == (1, 1)


@pytest.mark.proves("data_layer.a_statement_is_taken_to_the_one_folder")
def test_a_failed_tail_leaves_the_read_preview(tmp_path):
    """The bounded first result survives an error later in the same DuckDB stream."""
    requested_batches = []
    with duckdb.connect(config={"threads": 1}) as session:

        class ObservedSession:
            def __getattr__(self, name):
                return getattr(session, name)

            def sql(self, statement):
                relation = session.sql(statement)

                def batch_reader(rows):
                    requested_batches.append(rows)
                    return relation.to_arrow_reader(rows)

                return SimpleNamespace(
                    columns=relation.columns, types=relation.types, to_arrow_reader=batch_reader
                )

        session.execute("CREATE VIEW price AS FROM range(2500001) AS source(i)")
        sql = (
            "SELECT CASE WHEN i < 2500000 THEN i ELSE error('tail unreadable') END AS i FROM price"
        )
        told = sql_read.answer(
            ObservedSession(),
            statement=sql,
            root=tmp_path,
            rows=1000,
            count_all=True,
            file=tmp_path / "staged.parquet",
        )
    assert requested_batches == [1001]
    assert told["rows"] == [[one] for one in range(1000)]
    assert told["truncated"] is True
    assert told["file_issue"]["code"] == "experience.sql_refused"
    assert "whole_table" not in told
