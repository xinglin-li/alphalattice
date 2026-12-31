"""The one answer to whether a strategy at work does as its history promised: which history and
which days it reads, and that a promise is worked out once."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock
from uuid import UUID

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import (
    strategy_documents,
    strategy_watch,
)
from alphalattice.control.product_host.verdicts import index_days
from alphalattice.interface.local_application.cli_contract import ANSWER_LANGUAGE, worded
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioDecisionCheckpoint,
)
from alphalattice.investment.portfolio_strategy_lab.publication.portfolio_ledger import (
    PortfolioLedgerStore,
)
from tests._support.every_day_calendar import every_day
from tests._support.identity_fixtures import fixture_digest
from tests.unit.portfolio_strategy_lab.application.test_file_book import _running

TEST_SOURCE = "src/alphalattice/control/product_host/composition/strategy_watch.py"
JUDGED = 300
"""The sessions of the history, each a day of the calendar here."""
BEGAN = date(2026, 9, 1)
MARKET = 0.0003
HISTORY = np.random.default_rng(1).normal(0.0004, 0.007, JUDGED)


def day_of(at: int) -> str:
    return (BEGAN + timedelta(days=at)).isoformat()


def forward(at: int, ahead: float = 0.0, status: str = "FORWARD") -> dict[str, Any]:
    """A day of the forward record, counted from the one the strategy went to work."""
    return {
        "formation_session": day_of(at),
        "entry_session": day_of(at + 1),
        "holding_end_session": day_of(at + 2),
        "status": status,
        "booked_at": f"{day_of(at)}T21:00:00+00:00",
        "net_returns": {"5": MARKET + ahead, "10": -1.0},
    }


class Desk:
    """A workspace with one strategy at work, the parts the answer joins given to it."""

    def __init__(self, workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.workspace, self.days = workspace, [forward(at) for at in range(30)]
        self.changed(fixture_digest("package"))
        self.series = Mock(
            return_value=[
                {"session": day_of(at), "net_simple_return": MARKET + float(one)}
                for at, one in zip(range(-JUDGED, 40), [*HISTORY, *[9.0] * 40], strict=True)
            ]
        )
        self.unpriced: set[str] = set()
        self.refused: dict[str, Any] = {}
        self.record: dict[str, Any] = {"status": "AVAILABLE"}
        monkeypatch.setattr(
            "alphalattice.control.product_host.composition.strategy_board.book_series", self.series
        )
        monkeypatch.setattr(PortfolioLedgerStore, "load_running_book", lambda *_: self.book)
        monkeypatch.setattr(strategy_watch, "book_cost", lambda *_: "5")
        monkeypatch.setattr(index_days, "closed_sessions", every_day)
        monkeypatch.setattr(strategy_watch, "index_returns", self._index)

    def _index(self, _: Path, days: Sequence[dict[str, Any]]) -> dict[str, float]:
        asked = [day["formation_session"] for day in days]
        return {day: MARKET for day in asked if day not in self.unpriced}

    def changed(self, package: str) -> None:
        """Another package of the same name put to work, on a book of its own."""
        self.book: Any = PortfolioDecisionCheckpoint.model_construct(
            content_hash=fixture_digest(f"book of {package}"),
            book_task_id=UUID(int=1),
            package=SimpleNamespace(package_hash=package, strategy_id="trend"),
            epoch_start=BEGAN,
            epoch_end=date.max,
        )

    def operations(self) -> Any:
        store = PortfolioLedgerStore.for_workspace(self.workspace)
        row = SimpleNamespace(
            strategy_package_id="trend",
            strategy_package_hash=self.book.runs_bytes,
            checkpoint_hash=self.book.content_hash,
        )
        records = [{"chain": self.book.history_hash, "days": self.days}]
        return SimpleNamespace(
            automation=SimpleNamespace(refused_days=lambda: self.refused),
            activations=SimpleNamespace(
                running=lambda: ("trend",),
                ledger=store,
                manifest=lambda: SimpleNamespace(decision_updates=(row,)),
            ),
            workspace_session=SimpleNamespace(workspace=self.workspace),
            _research_history=lambda: SimpleNamespace(
                forward_record=lambda: {"records": records} | self.record
            ),
        )

    def ask(self, named: str | None = None) -> dict[str, Any]:
        request = SimpleNamespace(strategy_package_id=named)
        call: Any = SimpleNamespace(operations=self.operations(), request=request)
        return strategy_watch.route(call)

    def one(self, named: str | None = None) -> dict[str, Any]:
        (found,) = self.ask(named)["strategies"]
        return found


@pytest.fixture
def desk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Desk]:
    yield Desk(tmp_path, monkeypatch)


@pytest.mark.proves("product_host.a_strategy_at_work_is_read_by_the_page_and_the_agent_alike")
def test_only_the_forward_days_count_and_every_other_is_said(desk: Desk) -> None:
    """A day in the middle that nobody reviewed, one published late, one still open, and one the
    index has no price for: the days on both sides of each go on as if side by side."""
    whole = desk.one("trend")
    desk.days[10] |= {"status": "NO_REVIEW"}
    desk.days[11] |= {"status": "BACKFILLED"}
    desk.days.insert(12, forward(11, status="CORRECTION"))
    desk.days.append(forward(30, status="OUTCOME_NOT_YET_SETTLED"))
    desk.unpriced.add(day_of(5))

    said = desk.one("trend")

    assert whole["days"] == {"counted": 30, "needed": 20, "last": day_of(30), "not_counted": {}}
    assert said["days"] == {
        "counted": 27,
        "needed": 20,
        "last": day_of(30),
        "not_counted": {
            "BACKFILLED": 1,
            "NO_BENCHMARK": 1,
            "NO_REVIEW": 1,
            "OUTCOME_NOT_YET_SETTLED": 1,
        },
    }
    assert [day["day"] for day in said["course"]] == [
        day["day"]
        for day in whole["course"]
        if day["day"] not in {day_of(at) for at in (6, 11, 12)}
    ]
    assert "course" not in desk.one() and desk.one()["state"] == "USUAL"


@pytest.mark.proves("product_host.a_strategy_at_work_is_read_by_the_page_and_the_agent_alike")
def test_warning_tells_its_raised_day_estimated_start_and_recent_range(desk: Desk) -> None:
    """After a bad month the range can recover while the original warning is still active."""
    desk.days = [
        forward(
            i, -0.02 if 18 <= i < 39 else 0.0005, status="NO_REVIEW" if i in {52, 57} else "FORWARD"
        )
        for i in range(65)
    ]
    during = desk.days
    desk.days = during[:39]
    shortfall = desk.one("trend")
    desk.days = during
    answer = desk.ask("trend")
    (said,) = answer["strategies"]

    assert said["state"] == shortfall["state"] == "BELOW_ITS_HISTORY"
    raised = said["alarm"]["spoke_on"]
    assert raised == shortfall["alarm"]["spoke_on"] and raised != said["below_since"]
    assert shortfall["warning"].get("recent_range") is None
    assert said["last_month"]["days"] == 21
    assert (said["last_month"]["from"], said["days"]["last"]) == (day_of(43), day_of(65))
    start = said["below_since"]
    assert said["warning"] == {
        "raised": f"Warning threshold first crossed on {raised} in settled results",
        "estimated_start": worded("workbench.page.watch_estimated_start", slots={"day": start}),
        "recent_range": worded("workbench.page.watch_recent_in_range"),
    }
    assert answer["in_words"] == [
        worded("workbench.page.watch_warning_evidence"),
        worded("workbench.page.watch_estimate_evidence"),
    ]

    token = ANSWER_LANGUAGE.set("zh")
    try:
        chinese = desk.one()
        assert chinese["warning"]["raised"] == worded(
            "workbench.page.watch_below", slots={"day": raised}
        )
        assert chinese["warning"]["recent_range"] == worded("workbench.page.watch_recent_in_range")
    finally:
        ANSWER_LANGUAGE.reset(token)


@pytest.mark.proves("product_host.a_strategy_at_work_is_read_by_the_page_and_the_agent_alike")
def test_a_promise_is_sealed_as_the_strategy_goes_to_work_and_reads_no_day_after_it(
    desk: Desk,
) -> None:
    """The replay goes on past that day with returns nobody could promise. A price corrected before
    the first watch moves nothing; a changed package begins again with its own."""
    strategy_watch.seal_promise(desk.operations(), "trend")
    desk.unpriced = {day_of(at) for at in range(-JUDGED, -100)}
    desk.series.return_value = []
    first = desk.one()

    assert first == desk.one() and desk.series.call_count == 1
    assert first["history"] == {
        "first": day_of(-JUDGED),
        "last": day_of(-2),  # its holding ended on the day the strategy went to work
        "sessions": JUDGED - 1,
    }
    assert (first["benchmark"], first["began"]) == ("SP500_WITH_DIVIDENDS", BEGAN.isoformat())
    assert first["since_work"]["usual"]["middle"] == pytest.approx(
        np.expm1(30 * np.log1p(HISTORY[:-1]).mean()), abs=1e-6
    )
    desk.changed(fixture_digest("another package"))
    strategy_watch.seal_promise(desk.operations(), "trend")  # it promises nothing and still starts
    changed = desk.one()
    assert desk.series.call_count == 3
    assert (changed["runs"], changed["state"]) == (
        fixture_digest("another package"),
        "NOT_READABLE",
    )


@pytest.mark.proves("product_host.a_strategy_at_work_is_read_by_the_page_and_the_agent_alike")
def test_a_file_is_measured_against_its_list_from_its_judged_days_and_those_its_start_opened(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both parts of its history are one, and its forward days stand beside the same list."""

    def kept(first: int, last: int) -> str:
        at = range(first, last)
        daily = {
            "sessions": [day_of(one - JUDGED) for one in at],
            "strategy": [MARKET + float(HISTORY[one]) for one in at],
            "list": [MARKET] * len(at),
        }
        return strategy_documents.publish(desk.workspace, {"daily": daily})

    judged, opened = kept(0, 200), kept(200, JUDGED)
    desk.book = _running(opening_hash=opened, activated_at=datetime(2026, 9, 1, tzinfo=UTC))
    monkeypatch.setattr(strategy_watch, "ledger", lambda: ("the log", "w"))
    monkeypatch.setattr(strategy_watch, "file_result", lambda *_: SimpleNamespace(scorecard=judged))
    held = Mock(return_value={day_of(at): MARKET for at in range(30)})
    monkeypatch.setattr(strategy_watch.strategy_trial, "list_returns", held)

    said = desk.one()

    assert (said["state"], said["benchmark"]) == ("USUAL", "ITS_LIST_HELD")
    assert said["history"] == {
        "first": day_of(-JUDGED),
        "last": day_of(-1),
        "sessions": JUDGED,
    }
    assert held.call_args.args == (desk.workspace, BEGAN, date.fromisoformat(day_of(31)))
    booked = datetime.combine(BEGAN, datetime.min.time(), UTC) + timedelta(hours=21)
    assert held.call_args.kwargs["lived"][BEGAN] == int(booked.timestamp()) * 1_000_000

    held.side_effect = DataError("no price of a name", code="strategy_judge.list_cannot_be_held")
    unread = desk.one()
    assert (unread["state"], unread["reason"]["failure_code"]) == (
        "NOT_READABLE",
        "strategy_judge.list_cannot_be_held",
    )


@pytest.mark.proves("product_host.a_strategy_at_work_is_read_by_the_page_and_the_agent_alike")
def test_a_file_put_to_work_from_cash_is_measured_from_its_judged_days_alone(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The example's start keeps a book of cash and no days, and its past is what it was judged
    on."""
    daily = {
        "sessions": [day_of(at - JUDGED) for at in range(JUDGED)],
        "strategy": [MARKET + float(one) for one in HISTORY],
        "list": [MARKET] * JUDGED,
    }
    judged = strategy_documents.publish(desk.workspace, {"daily": daily})
    cash = strategy_documents.publish(desk.workspace, {"trial": "t", "last_book": {"days": 1}})
    desk.book = _running(opening_hash=cash, activated_at=datetime(2026, 9, 1, tzinfo=UTC))
    monkeypatch.setattr(strategy_watch, "ledger", lambda: ("the log", "w"))
    monkeypatch.setattr(strategy_watch, "file_result", lambda *_: SimpleNamespace(scorecard=judged))
    monkeypatch.setattr(
        strategy_watch.strategy_trial,
        "list_returns",
        Mock(return_value={day_of(at): MARKET for at in range(30)}),
    )

    said = desk.one()

    assert said["state"] == "USUAL", said
    assert said["history"] == {
        "first": day_of(-JUDGED),
        "last": day_of(-1),
        "sessions": JUDGED,
    }


@pytest.mark.proves("product_host.a_strategy_at_work_is_read_by_the_page_and_the_agent_alike")
def test_a_price_the_index_lacks_leaves_out_the_holdings_it_ends_or_opens_and_moves_no_other(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The index is read over each holding's own days: over the days it holds instead, two holdings
    would stand beside another two days of it."""
    lacks = day_of(-50)
    asked: list[tuple[str, str, str]] = []

    def index(_: Path, days: Sequence[dict[str, Any]]) -> dict[str, float]:
        own = [(d["formation_session"], d["entry_session"], d["holding_end_session"]) for d in days]
        asked.extend(own)
        return {one[0]: MARKET for one in own if lacks not in one[1:]}

    monkeypatch.setattr(strategy_watch, "index_returns", index)

    said = desk.one()

    assert said["history"]["sessions"] == JUDGED - 1 - 2
    assert (day_of(-52), day_of(-51), lacks) in asked and (day_of(-51), lacks, day_of(-49)) in asked


@pytest.mark.proves("product_host.a_strategy_at_work_is_read_by_the_page_and_the_agent_alike")
def test_without_the_forward_record_each_strategy_at_work_still_stands_with_the_reason(
    desk: Desk,
) -> None:
    desk.record = {"status": "REFUSED", "failure_code": "data_layer.history_unavailable"}

    said = desk.one()

    assert (said["strategy_package_id"], said["began"]) == ("trend", BEGAN.isoformat())
    assert (said["state"], said["reason"]["failure_code"]) == (
        "NOT_READABLE",
        "data_layer.history_unavailable",
    )


@pytest.mark.proves("product_host.a_strategy_at_work_is_read_by_the_page_and_the_agent_alike")
@pytest.mark.parametrize(
    ("change", "why"),
    [
        pytest.param({"series": HISTORY[:100]}, "history_too_short", id="under-a-year"),
        pytest.param({"unpriced": True}, "benchmark_missing", id="no-index"),
        pytest.param({"task": None}, "history_missing", id="no-book"),
        pytest.param({"cost": "7"}, "cost_not_recorded", id="another-cost"),
    ],
)
def test_what_cannot_be_read_is_said_with_its_reason(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, change: dict[str, Any], why: str
) -> None:
    """No figure stands beside a reason, and the reason has its words and a way on."""
    if "series" in change:
        desk.series.return_value = desk.series.return_value[-140:]
    if "unpriced" in change:
        desk.unpriced = {day_of(at) for at in range(-JUDGED, 60)}
    if "task" in change:
        desk.book = desk.book.model_copy(update={"book_task_id": None})
    if "cost" in change:
        monkeypatch.setattr(strategy_watch, "book_cost", lambda *_: change["cost"])

    said = desk.one("trend")

    assert (said["state"], said["reason"]["failure_code"]) == (
        "NOT_READABLE",
        f"strategy_watch.{why}",
    )
    assert said["reason"]["detail"] and said["reason"]["next_action"]
    assert said.keys() == {"strategy_package_id", "runs", "began", "state", "reason"}
    assert desk.ask("another")["failure_code"] == "strategy_watch.not_at_work"
    desk.refused = {"another": {"outcome": {}}, "trend": {"outcome": {"failure_code": "a.b"}}}
    assert desk.one("trend") == said | {"refused_day": desk.refused["trend"]}  # its day's own


@pytest.mark.proves("product_host.a_strategy_at_work_is_read_by_the_page_and_the_agent_alike")
def test_a_strategy_is_asked_for_by_the_name_it_was_given(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A running file goes by its name and the start of its bytes' hash, and its name alone finds
    it, or its place; one that only stands here is told how it goes to work."""
    runs_as = "mine-0123456789ab"
    operations = desk.operations()
    operations.activations.running = lambda: ("mine-again-0123456789ab", runs_as)
    (row,) = operations.activations.manifest().decision_updates
    row.strategy_package_id = runs_as
    monkeypatch.setattr(desk, "operations", lambda: operations)
    for name in ("mine", "strategies/mine.py", runs_as):
        assert desk.one(name)["strategy_package_id"] == runs_as

    file = desk.workspace / "strategies" / "idle.py"
    file.parent.mkdir(exist_ok=True)
    file.write_text("", encoding="utf-8")
    idle = desk.ask("idle")
    assert idle["failure_code"] == "strategy_watch.file_not_at_work:idle"
    assert idle["next_commands"]["put_to_work"].endswith("strategy deploy idle")
    for nobody in ("min", "../idle", "0123456789ab"):
        assert desk.ask(nobody)["failure_code"] == "strategy_watch.not_at_work"
