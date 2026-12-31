"""A strategy's file entered and judged through a running Host.

integration: the request, its Task, the file's guarded process, the machine's ledger and the
workspace's market are the product's own. A judgement that is stopped ends its Host or teaches its
workspace something, so each has a Host of its own; the others share one, held by their class. A
machine holds one Host at a time, and so do these tests, in any order.
That a run gone on answers as one nobody stopped, day by day, is `test_strategy_run`'s.
"""

from __future__ import annotations

import base64
import io
import json
import os
import pickle
import shlex
import shutil
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import ANY, Mock
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import numpy as np
import psutil
import pytest
import yaml
from threadpoolctl import threadpool_limits

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import waits
from alphalattice.capabilities.domain_contracts.host_stop import checkpoint, stop_requested
from alphalattice.control.product_host.composition import (
    data_question,
    strategy_documents,
    strategy_judge_task,
    strategy_scorecards,
)
from alphalattice.control.product_host.composition import (
    entry as application_entry,
)
from alphalattice.control.product_host.composition.goal_opening import could_first_say_it
from alphalattice.control.product_host.composition.goals import GoalApplication
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.research_authoring import earlier_strategy_tries
from alphalattice.control.product_host.research_authoring.feature_activations import (
    workspace_feature_catalog,
)
from alphalattice.control.product_host.strategies import kept_tables
from alphalattice.control.task_control import strategy_authoring
from alphalattice.control.task_control.authored_file import keep, kept
from alphalattice.control.task_control.strategy_child import ENDED, NO_ROOM, UNHELD, Exchange
from alphalattice.control.task_control.strategy_day import Day, DayTable, FitDay
from alphalattice.control.task_control.strategy_file import STRATEGY, read_strategy
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.workspace_runtime.content_store import (
    full_content_proof,
)
from alphalattice.control.workspace_runtime.storage.readiness import WorkspaceReadinessRepository
from alphalattice.foundation.data_layer import history, tables
from alphalattice.foundation.data_layer.history_file_results import (
    StrategyEntry,
    StrategySource,
    file_result,
)
from alphalattice.foundation.data_layer.history_file_tries import counted, ledger, tries_told
from alphalattice.foundation.feature_engine.runtime import strategy_days
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    LIST,
    closed_sessions,
    open_returns,
    sessions_held,
)
from alphalattice.foundation.market_data_ops.sources.contracts import RawDailyBar
from alphalattice.foundation.market_data_ops.sources.sanitization import SanitizedBatch
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application import cli, cli_contract, cli_profile, request_offers
from alphalattice.interface.local_application.answers import answer_problem
from alphalattice.interface.local_application.cli_contract import (
    ANSWER_LANGUAGE,
    refusal_words,
    worded,
    worded_refusal,
)
from alphalattice.interface.local_application.client import LocalResearchClient
from alphalattice.investment.portfolio_strategy_lab.application import model_trial, strategy_trial
from alphalattice.investment.portfolio_strategy_lab.application.dated_trial import DatedInputs
from alphalattice.investment.portfolio_strategy_lab.application.files_before import (
    Earlier,
    LedDays,
    before_it,
)
from alphalattice.investment.portfolio_strategy_lab.application.list_book import ListBookRefused
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import LastBook
from alphalattice.investment.portfolio_strategy_lab.application.strategy_fits import Learned
from alphalattice.investment.portfolio_strategy_lab.application.strategy_run import FileRun
from alphalattice.investment.portfolio_strategy_lab.reporting import strategy_scorecard
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import Word
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_scorecard import list_words
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.door import Door
from alphalattice.kernel.identity import blake3_digest, blake3_filename
from devtools.architecture.answer_continuations import saved_request_line
from tests._support.identity_fixtures import fixture_digest
from tests._support.judged_strategies import (
    ENTRY,
    EQUAL,
    SLOWLY,
    Fund,
    answered,
    began,
    finished,
    judge,
    script_asked_for_prices,
    stopped,
    written,
    written_model,
)
from tests._support.judged_strategies import served as served
from tests.integration.portfolio_strategy_lab.application.test_strategy_run import Answer, Child
from tests.integration.product_host.test_accepted_answer_conversation import open_goal
from tests.integration.task_control.test_strategy_authoring import Here
from tests.portfolio_strategy_lab.cli_support import _inprocess_cli
from tests.portfolio_strategy_lab.host_requests import _json
from tests.portfolio_strategy_lab.local_web_support import _cli
from tests.workspace_maintenance.data_update_support import data_update_session

TEST_SOURCE = "src/alphalattice/control/product_host/composition/strategy_judge_task.py"
QUESTION = "买过去一年涨得最多的\uff0c能不能跑赢\uff1f"
"""What the person asked, as they typed it."""


def answers_here(monkeypatch: pytest.MonkeyPatch, rule: Answer) -> list[Child]:
    """Every run from here on is answered by a rule in this process, for a claim that is not of
    the file's own process: one takes seconds to start, and a run takes two. The children, as they
    are started."""
    children: list[Child] = []

    def child(*_: object) -> Child:
        children.append(Child(rule))
        return children[-1]

    monkeypatch.setattr(strategy_trial, "FileRun", partial(FileRun, child=child))
    return children


def equal(day: DayTable, held: Mapping[str, float], asked: int) -> dict[str, float]:
    """What `EQUAL` and `SLOWLY` answer."""
    return dict.fromkeys(day.names, 1 / len(day.names))


@pytest.fixture(scope="class")
def live(
    served: Callable[[str], LocalPortfolioWebSession],
) -> Iterator[LocalPortfolioWebSession]:
    """The Host of `TestOnOneHost`."""
    service = served("judged")
    service.start()
    try:
        yield service
    finally:
        service.stop()


def sealed(live: LocalPortfolioWebSession, name: str, **said: Any) -> dict[str, Any]:
    """The whole document a file is judged into, its last book with it."""
    status = finished(live, judge(live, name, **ENTRY, **said))
    assert stopped(status) is None
    return document(live, status["scorecard"]["trial"])


def asking(live: LocalPortfolioWebSession, goal: str | None) -> LocalResearchClient:
    """An agent's own client, its requests made for a goal."""
    return LocalResearchClient(live.session.workspace, goal=goal)


def asked_at_once(
    live: LocalPortfolioWebSession,
    monkeypatch: pytest.MonkeyPatch,
    session: str | None,
    meanwhile: Callable[[], object] = lambda: None,
) -> Callable[..., dict[str, Any]]:
    """An agent session's requests to judge a file, each answered with no judging done: what the
    Host keeps and says around a try is under test, and `meanwhile` runs in the try's place. It
    stands at the Host's door for every request, since the door keeps the first handler it finds
    for an operation."""
    dispatch = Door.dispatch

    def judged(door: Door[Any, Any], operation: str, call: Any) -> Any:
        if operation != "STRATEGY_JUDGE":
            return dispatch(door, operation, call)
        meanwhile()
        return {"status": "JUDGED", "trial": "a-try"}

    monkeypatch.setattr(Door, "dispatch", judged)
    if session is not None:
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", session)

    def ask(goal: str | None = None, **more: Any) -> dict[str, Any]:
        request = {"operation": "STRATEGY_JUDGE", "strategy_file": "equal"} | more
        answer: dict[str, Any] = asking(live, goal).request(request)
        return answer

    return ask


def sentences(goal: str) -> list[str | None]:
    """The person's sentence in each revision of a goal, and one given later, in the log's order."""
    held = ledger()[0].read(
        "SELECT json_extract(attrs, '$.sentence') FROM event"
        " WHERE type IN ('goal.revised', 'goal.sentence_given') AND subject_id = ? ORDER BY seq",
        (goal,),
    )
    return [said for (said,) in held]


def research(live: LocalPortfolioWebSession, query: str) -> dict[str, Any]:
    """A research as the page reads it."""
    return _json(live, "/api/experience-research?" + query)


def document(live: LocalPortfolioWebSession, trial: str) -> dict[str, Any]:
    """The whole document a try was kept in."""
    result = file_result(ledger()[0], trial)
    assert result is not None
    return strategy_documents.read(live.session.workspace, result.scorecard)


def picked(day: DayTable, held: Mapping[str, float], asked: int) -> dict[str, float]:
    """A few names by the date, left alone on two days of three."""
    if held and day.day.day % 3:
        return dict(held)
    some = day.names[day.day.day % 4 :: 2]
    return dict.fromkeys(some, 1 / len(some))


LEARNER = """import numpy as np

fit_every = 84


def fit(day):
    x, y = day.learn(sessions=60, ahead=5)
    x = np.nan_to_num(x.to_numpy(), nan=0.5) - 0.5
    return np.linalg.solve(x.T @ x + np.eye(x.shape[1]), x.T @ (y.to_numpy() - y.mean()))


"""
BEST = (
    "    score = (day.ranks.fillna(0.5) - 0.5) @ day.model\n"
    "    return dict.fromkeys(score.nlargest(3, keep='all').index[:3], 0.2)\n"
)


RISE = (
    "SELECT day, symbol, round(sum(total_return) OVER twenty, 12) AS rise FROM price"
    " WINDOW twenty AS (PARTITION BY symbol ORDER BY day ROWS 19 PRECEDING)"
    " QUALIFY count(total_return) OVER twenty = 20"
)
"""What each name rose over twenty sessions, once it has traded for as many."""
BY_HAND = """name = "The same by hand"
universe = "us-current-index-research"
parts = 1
largest_name = 1.0


def positions(day):
    before, now = day.returns.index[-2:]
    if before.isocalendar()[:2] == now.isocalendar()[:2]:
        return day.held
    rise = day.returns.tail(20).sum(min_count=20).dropna().round(12)
    order = list(rise.sort_values(ascending=False, kind="stable").index)
    stay = [name for name in order[:5] if name in day.held]
    return dict.fromkeys((stay + [n for n in order if n not in stay])[:3], 0.25)
"""


MONTHLY = """name = "Two shares by the month"
universe = "names: AAA, BBB"
parts = 1
largest_name = 1.0


def positions(day):
    before, now = day.returns.index[-2:]
    if (before.year, before.month) == (now.year, now.month):
        return day.held
    return {"AAA": 0.6, "BBB": 0.4} if now.month % 2 else {"AAA": 0.2, "BBB": 0.5}
"""


LEANS = """import numpy as np

name = "Leans by all that is known of it"
universe = "names: {}"
parts = 1
largest_name = 1.0


def positions(day):
    (name,) = day.names
    known = np.tanh(day.factors.loc[name].fillna(3.0).to_numpy(dtype=float))
    return {{name: float(np.clip(0.5 + known.mean() + day.returns[name].iloc[-1], 0.0, 1.0))}}
"""


class InThisProcess(Exchange):
    """A file asked in this process, by the same messages and with one thread as its own child:
    for a claim that is not of that child, which takes seconds to start."""

    def _begin(self, folder: Path) -> None:
        self._file: dict[str, Any] = {}
        self._fitted: bytes | None = None

    def _line(self, message: bytes, seconds: float, longest: int) -> bytes:
        given = io.BytesIO(message)
        header = json.loads(given.readline())
        found: dict[str, Any] = {"seconds": 0.0}
        if "source" in header:
            exec(base64.b64decode(header["source"]), self._file)  # the test's own text
            return json.dumps({"id": 0, "result": found}).encode() + b"\n"
        block = bytearray(given.read(header["bytes"]))
        self._fitted = given.read(header.get("model", 0)) or self._fitted
        with threadpool_limits(1):
            if "past" in header:
                model = pickle.dumps(self._file["fit"](FitDay(header, block)), protocol=5)
                found["model"] = base64.b64encode(model).decode()
            else:
                fitted = self._fitted
                day = Day(header, block, (lambda: pickle.loads(fitted)) if fitted else None)
                found["shares"] = list(self._file["positions"](day).items())
        return json.dumps({"id": header["id"], "result": found}).encode() + b"\n"

    def _rest(self, seconds: float) -> bytes:
        return b""

    def _end(self) -> None:
        self._may_run = False


@pytest.mark.proves("composition.a_file_is_entered_judged_and_read_back_by_one_command")
@pytest.mark.parametrize(
    ("case", "requested", "expected"),
    [
        ("same-name", "old", "newer"),
        ("same-name", "strategies/old.py", "older"),
        ("renamed", "renamed.py", "older"),
        ("id", "older", "older"),
        ("foreign", "other-workspace-id", "strategy_judge.changed_from_unknown"),
        ("own", "current.py", "strategy_judge.changed_from_self"),
        ("gone-scorecard", None, "worse"),
        ("positive-lead", None, "ahead"),
        ("first", None, None),
        ("goal-and-loose", None, "failed"),
        ("long-report", None, "worse"),
    ],
    ids=[
        "same-name-newest",
        "qualified",
        "renamed",
        "id",
        "foreign",
        "own",
        "gone-scorecard",
        "positive-lead",
        "first",
        "goal-and-loose",
        "long-report",
    ],
)
def test_prior_strategy_tries_by_file_and_result(
    tmp_path: Path,
    case: str,
    requested: str | None,
    expected: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Resolve names against real workspace files and project retained ledger rows."""
    folder = tmp_path / "strategies"
    nested = folder / "variants"
    nested.mkdir(parents=True)
    (folder / "old.py").write_bytes(b"older content")
    (nested / "old.py").write_bytes(b"newer content")
    sources = [
        StrategySource("newer", blake3_digest(b"newer content"), 2, "failed"),
        StrategySource("older", blake3_digest(b"older content"), 1, "completed"),
    ]
    older = StrategyEntry("older", "loose", "more cash", "completed", 0.2, -0.08, 0.004, 1008)
    newer = StrategyEntry("newer", "goal", "less cash", "failed", 0.4, None, None, None)
    rows = [newer, older]
    if case == "renamed":
        (folder / "old.py").rename(folder / "renamed.py")
    if requested is not None:
        if case in {"foreign", "own"}:
            with pytest.raises(
                earlier_strategy_tries.EarlierTryRefused, match=str(expected)
            ) as refused:
                earlier_strategy_tries.predecessor(
                    tmp_path, sources, requested, "current", "current"
                )
            assert refused.value.code == expected
        else:
            (folder / "unrelated.py").write_bytes(b"unrelated")
            read = earlier_strategy_tries.verified_file_digest
            opened = []

            def only_named(path: Path) -> str:
                opened.append(path.relative_to(folder).as_posix())
                assert path.name != "unrelated.py"
                return read(path)

            monkeypatch.setattr(earlier_strategy_tries, "verified_file_digest", only_named)
            chosen = earlier_strategy_tries.predecessor(
                tmp_path, sources, requested, "current", "current"
            )
            assert chosen.trial == expected
            if case == "id":
                assert not opened
            if requested == "strategies/old.py":
                assert opened == ["old.py"]
        return
    limited = [older._replace(label="试" * 60, change="改" * 300) for _ in range(9)]
    selected = {
        "first": [],
        "gone-scorecard": [older],
        "positive-lead": [older._replace(lead=0.0001)],
        "goal-and-loose": rows,
        "long-report": limited,
    }[case]
    summary = earlier_strategy_tries.tried_before(selected)
    size = len(summary["tries"])
    assert size <= 5 and size + summary["omitted"] == len(selected)
    assert len(json.dumps(summary, ensure_ascii=False)) <= 1200
    if case == "long-report":
        assert 0 < size < 5
    if expected is None:
        assert summary["tries"] == []
    else:
        assert summary["tries"][0]["outcome"] == expected
        assert [one["chance"] for one in summary["tries"]] == [
            one.chance for one in selected[:size]
        ]


@pytest.mark.proves("composition.a_research_is_asked_once_for_the_persons_question")
@pytest.mark.parametrize(
    ("operation", "before", "asks"),
    [
        ("STRATEGY_JUDGE", (), True),
        ("EXPERIMENT_PLAN", ("EVIDENCE_PREVIEW", "PLAN"), True),
        ("EXPERIMENT_RUN", ("EXPERIMENT_PLAN",), False),
        ("STRATEGY_JUDGE", ("EXPERIMENT_CONTINUE",), False),
        ("PLAN", (), False),
        ("STATUS", (), False),
    ],
    ids=["a-judge", "after-others", "a-plans-run", "after-a-study", "no-flag", "no-try"],
)
def test_only_the_first_request_that_could_say_the_question_is_told_so(
    operation: str, before: tuple[str, ...], asks: bool
) -> None:
    assert could_first_say_it(operation, before) is asks


@pytest.mark.proves("composition.a_research_is_read_back_whole")
def test_the_strategy_strip_counts_strategy_files_only() -> None:
    common = {"asked_at": "2026-12-27", "word_today": "better"}
    files = [
        common | {"trial": "t1", "file": "strategy", "word_today": "cannot be told from luck"},
        common | {"trial": "t2", "file": "another strategy"},
        common | {"trial": "t3", "file": "model", "kind": "model"},
        common | {"trial": "t4", "method": "factor"},
    ]
    row = strategy_judge_task._row(
        {
            **dict.fromkeys(("goal_id", "title", "question", "began_at", "lesson")),
            "tries": files,
            "to_test": [],
            "tried": 4,
            "passed": 3,
            "passed_today": 3,
        },
        {"t1", "t2", "t3"},
    )
    assert (row.get("strategy_tests"), row.get("strategy_tests_passed_today")) == (2, 1)
    assert (row["tried"], row["passed_today"]) == (4, 3)


class TestOnOneHost:
    """Files that need no stop of their Host and leave its workspace as it was: they share one,
    which has ended before any other test begins."""

    @pytest.mark.proves("composition.a_file_is_entered_judged_and_read_back_by_one_command")
    @pytest.mark.parametrize(
        ("name", "edit", "code"),
        [
            pytest.param("absent", None, "strategy_check.file_absent", id="no-such-file"),
            pytest.param("edited", "# since\n", "strategy_file.not_checked", id="edited-since"),
            pytest.param(
                "listed", (LIST, "sp-100"), "strategy_judge.list_not_held", id="no-such-list"
            ),
            pytest.param(
                *("scored", ("day.names", "day.scores.index"), "strategy_judge.no_past_scores"),
                id="scores",
            ),
        ],
    )
    def test_a_file_that_cannot_be_entered_is_refused_by_name(
        self, live: LocalPortfolioWebSession, name: str, edit: Any, code: str
    ) -> None:
        """Nothing is entered, and the words say what to change."""
        if edit is not None:
            written(live, name, EQUAL)
            path = live.session.workspace / f"strategies/{name}.py"
            source = path.read_text("utf-8")
            source = source.replace(*edit) if isinstance(edit, tuple) else source + edit
            path.write_bytes(source.encode())
            if isinstance(edit, tuple):
                keep(
                    live.session.workspace / STRATEGY.checked,
                    read_strategy(source.encode()),
                )

        answer = judge(live, name, **ENTRY)

        assert (answer["status"], answer["failure_code"]) == ("REFUSED", code)
        assert "task_id" not in answer

    @pytest.mark.proves("composition.a_file_a_script_chose_is_judged_with_the_versions_it_beat")
    def test_a_file_a_script_chose_is_judged_with_the_versions_it_beat(
        self, live: LocalPortfolioWebSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Without the number nothing is entered, and 0 is one; with it, the file is judged as
        after so many, its answer says whose word that is, and the next file is not asked for it."""
        session = str(uuid4())
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", session)
        # this market's list names no source, as no real one does
        monkeypatch.setattr(data_question, "told", lambda *_: None)
        answers_here(monkeypatch, equal)
        client = asking(live, None)
        written(live, "chosen", f"    # by a script\n{EQUAL}")

        def judged(**more: object) -> Mapping[str, Any]:
            asked = {"operation": "STRATEGY_JUDGE", "strategy_file": "chosen"} | ENTRY
            return client.request(asked | more)

        def tried() -> int:
            return counted(ledger()[0]).files

        before, owed = tried(), "strategy_judge.script_tries_needed"
        script_asked_for_prices(session)
        assert judged()["failure_code"] == owed and tried() == before
        # an entry that is wrong for another reason has got past the question
        wrong = {"strategy_label": "a label\nof two lines"}
        assert judged(tried_in_scripts=0, **wrong)["failure_code"] != owed

        status = finished(live, judged(tried_in_scripts=500))
        assert stopped(status) is None
        card = status["scorecard"]
        assert card["files_tried"]["when_judged"] == before + 501 == tried()
        assert card["files_tried"]["in_scripts_as_agent_said"] == 500
        assert "500" in card["in_words"][-1]
        assert judged(**wrong)["failure_code"] != owed
        again = judged(tried_in_scripts=500)
        assert [one["code"] for one in again["warnings"]] == ["strategy_judge.same_comparison"]
        numberless = judged(another_comparison=True)
        assert numberless["failure_code"] == "strategy_judge.comparison_number_needed"
        assert tried() == before + 501
        assert "warnings" not in judged(tried_in_scripts=500, another_comparison=True)
        assert tried() == before + 1001

    @pytest.mark.proves("composition.a_file_is_entered_judged_and_read_back_by_one_command")
    def test_a_file_is_entered_judged_once_and_read_back(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Without its idea a new file is refused; with it, it is judged; the same bytes again, with
        or without an idea, show the scorecard they have and count once."""
        written(live, "equal", EQUAL)
        answers_here(monkeypatch, equal)

        unsaid = judge(live, "equal")
        missing_chance = judge(
            live,
            "equal",
            strategy_idea=ENTRY["strategy_idea"],
            strategy_label=ENTRY["strategy_label"],
        )
        assert missing_chance["failure_code"] == "strategy_judge.entry_needed"
        assert missing_chance["fields"] == [["strategy_chance"]]
        assert missing_chance["detail"] == str(worded("strategy_judge.missing_strategy_chance"))
        assert "next_action" not in missing_chance and "next_requests" not in missing_chance
        assert (
            refusal_words("strategy_judge.entry_needed")["detail"]
            == "The judgment is missing fields."
        )
        assert unsaid["fields"] == [["strategy_idea"], ["strategy_label"], ["strategy_chance"]]
        assert (
            "300" in unsaid["detail"] and "60" in unsaid["detail"] and "0 to 1" in unsaid["detail"]
        )

        from alphalattice.control.product_host.composition.strategy_judge_task import (
            missing_judgment_entry,
        )

        language = ANSWER_LANGUAGE.set("zh")
        try:
            assert refusal_words("strategy_judge.entry_needed")["detail"] == "此检验缺少必填字段。"
            whole = worded_refusal(missing_judgment_entry((None, None, None)))
            part = worded_refusal(missing_judgment_entry(("one idea", "one label", None)))
        finally:
            ANSWER_LANGUAGE.reset(language)
        assert "缺少想法" in whole["detail"] and "缺少标签" in whole["detail"]
        assert part["detail"] == "缺少概率\uff0c取值范围为 0 至 1。"
        assert part["fields"] == [["strategy_chance"]] and "next_action" not in part

        status = finished(live, judge(live, "equal", **ENTRY))
        again, bare = judge(live, "equal", **ENTRY), judge(live, "equal")

        assert unsaid["failure_code"] == "strategy_judge.entry_needed"
        assert stopped(status) is None
        card = status["scorecard"]
        assert card["word"] == "the span is too short to tell"
        assert card["files_tried"]["now"] == card["files_tried"]["when_judged"]
        assert card["span"]["sessions"] >= 70 and card["days_asked_again"] == 64
        assert abs(card["lead"]["yearly"]) < 0.1
        assert -1 < card["strategy"]["deepest_fall"] < 0 > card["held_list"]["deepest_fall"]
        assert "fell -" not in " ".join(card["in_words"])
        assert card["chance"] == {"given": 0.4, "not_scored": "span_too_short"}
        assert again == bare == card
        since = card["since_written"]
        assert (since["sessions"], since["judged"], since["needed"]) == (0, 0, 504)
        assert "at_costs" not in card  # a span too short for a word has no error to show
        kept = document(live, card["trial"])
        assert card["sp500"].keys() == {"yearly_return", "yearly_volatility", "deepest_fall"}
        beside = {"operation": "ANALYZE_COMPARE", "names": ["SPY", "strategy:equal"]}
        told = asking(live, None).request(beside)
        assert told.get("status") == "ANALYZE_COMPARE", told
        own = told["subjects"][1]
        assert own["figures"]["return"]["count"] == len(kept["daily"]["sessions"])
        assert "verdict" not in own and "lead_over_the_days" not in own["figures"]
        # one judged on another exchange names its own market's fund, and is read all the same
        there = {"venue": "XHKG", "index": "2800.HK", "annual_sessions": 246.0}
        charged = {"paper_capital": 1e6, "currency": "HKD", "charges": 9.5, "list_charges": 8.0}
        abroad = json.dumps(kept | there | {"costs": charged | {"cash_left_by_lots": 7.0}})
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(strategy_documents, "read", lambda *_: json.loads(abroad))
            shown, told = judge(live, "equal"), asking(live, None).request(beside)
        assert shown["index"] == "2800.HK" and "sp500" not in shown
        assert told["failure_code"] == "analysis.strategy_on_another_exchange"
        written(live, "equal", EQUAL + "\n# another file now\n")
        changed = asking(live, None).request(beside)
        assert changed["failure_code"] == "analysis.strategy_not_judged"
        written(live, "equal", EQUAL)
        for daily in ("traded_more", "largest_name", "largest_sector", "traded"):
            assert len(kept["daily"][daily]) == card["span"]["sessions"]
        # a copy that carries an older date adds no day
        copy = live.session.workspace / f"strategies/.checked/{blake3_filename(kept['file'])}.py"
        long_ago = utc_now() - timedelta(days=300)
        os.utime(copy, (long_ago.timestamp(), long_ago.timestamp()))
        assert judge(live, "equal")["since_written"] == since
        assert _json(live, f"/api/workbench/try?trial={card['trial']}")["since_written"] == since
        assert not (live.session.workspace / "strategies/.judging" / card["trial"]).exists()

    @pytest.mark.proves("composition.a_verdict_is_not_given_back_for_another_first_day")
    def test_a_verdict_is_not_given_back_once_earlier_years_are_in(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Asked by its name alone it says from when the file was judged and from when it would be
        now, with the read of the verdict it has; with its idea it is judged from there, as one
        more try. Each verdict is still read by its own id."""
        written(live, "earlier-years", EQUAL + "\n# judged before the earlier years came in\n")
        answers_here(monkeypatch, equal)
        whole = strategy_trial.judged_span

        def from_a_later_day(*args: Any, **more: Any) -> Any:
            span = whole(*args, **more)
            days = closed_sessions(span.first, span.last, known_us=more["now_us"])
            return replace(span, first=days[30])

        with monkeypatch.context() as before:
            before.setattr(strategy_trial, "judged_span", from_a_later_day)
            old = finished(live, judge(live, "earlier-years", **ENTRY))["scorecard"]
            assert judge(live, "earlier-years") == old

        bare = judge(live, "earlier-years")
        assert bare["failure_code"] == "strategy_judge.entry_needed"
        assert old["span"]["first"] in bare["detail"]
        shown = bare["next_requests"]["earlier_verdict"]
        assert shown == {"operation": "RECORD_SHOW", "record_id": old["trial"]}

        new = finished(live, judge(live, "earlier-years", **ENTRY))["scorecard"]
        assert new["trial"] != old["trial"]
        assert new["span"]["first"] < old["span"]["first"]
        assert new["span"]["first"] in bare["detail"]
        assert new["files_tried"]["now"] == old["files_tried"]["when_judged"] + 1
        assert judge(live, "earlier-years") == new
        assert asking(live, None).request(shown)["id"] == old["trial"]

    @pytest.mark.proves("composition.positions_by_day_are_a_strategy_by_two_commands")
    def test_positions_handed_over_by_day_are_the_strategy_that_would_hold_them(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """A person's file says two shares at each month's first, a day markets are often shut on:
        the book is, day for day, the one of a file that writes them itself, and pricing what its
        publisher said of it beside the verdict changes no day of it."""
        for child in ("FileRun", "StrategyChild"):
            here = partial(FileRun, child=InThisProcess) if child == "FileRun" else InThisProcess
            monkeypatch.setattr(strategy_trial, child, here)
        folder = live.session.workspace
        begins, through = sessions_held(folder)
        given = ["Date,Ticker,Weight"]
        for month in range(12 * begins.year, 12 * through.year + through.month):
            day = date(month // 12, month % 12 + 1, 1)
            shares = (0.6, 0.4) if day.month % 2 else (0.2, 0.5)
            given += [f"{day},aaa,{shares[0]}", f"{day},BBB,{shares[1]}"]
        handed = tmp_path / "positions.csv"
        handed.write_text("\n".join(given), encoding="utf-8")

        step = {"do": "positions", "of": "Weight"}
        asked = {"operation": "ANALYZE_TABLE", "rows_from": str(handed), "steps": [step]}
        laid = LocalResearchClient(folder).request(asked | {"save_as": "Seen"})
        assert laid["status"] == "ANALYZE_TABLE", laid
        new = ("strategy", "new", "seen", "--from-table", "Seen", "--weight", "weight")
        rule = cli_profile.rule_asked(cli.command_parser().parse_args(new))
        wrote = application_entry.plugin(folder, new[:2], "seen", start=None, rule=rule)
        assert wrote["status"] == "WRITTEN"
        log, ident = ledger()
        factors = workspace_feature_catalog(folder).factor_ids

        def bound(file: Any) -> dict[str, str]:
            named = kept_tables.bind(log.read, history.data_root(), ident, file)
            return {name: one.content for name, one in named.items()}

        checked = strategy_authoring.check_strategy(folder, "seen", factors, bind=bound, child=Here)
        assert checked["status"] == "PASSED", checked
        keep(folder / STRATEGY.checked, read_strategy(MONTHLY.encode()))
        (folder / "strategies" / "monthly.py").write_bytes(MONTHLY.encode())
        claim = {"source": "a post", "yearly": 0.9, "costs": 0, "tried": 40, "last": "2024-01-02"}
        ours = sealed(live, "seen", strategy_claim=claim | {"first": "2023-01-03"})
        theirs = sealed(live, "monthly")

        assert laid["found"][0]["names"] == 2 and laid["found"][0]["in_cash"] > 0
        assert ours["daily"] == theirs["daily"] and ours["span"] == theirs["span"]
        assert ours["last_book"]["parts"] == theirs["last_book"]["parts"]
        assert ours["tables"]["Seen"]["days_without_a_row"] == 0
        told, again = ours["claim"], ours["claim"]["priced_again"]
        assert {name: told[name] for name in claim} == claim and "claim" not in theirs
        assert [one["step"] for one in again["steps"]] == ["judged", "its_costs", "at_the_close"]
        assert again["steps"][0]["yearly_return"] == ours["strategy"]["yearly_return"]
        assert again["left_out"] == [{"step": "its_days", "why": "not_judged"}]
        assert ours["beside_its_average"] == theirs["beside_its_average"]
        assert ours["beside_its_average"]["changes"] > 1

        read = judge(live, "seen")
        # Two companies chosen by hand get no word, so no number of tries they would bear.
        assert read["claim"] == told and "tries_borne" not in read
        late = judge(live, "monthly", strategy_claim=claim)
        first, second = (one["files_tried"]["when_judged"] for one in (read, late))
        assert second - first == 1, "what a publisher tells is counted among no others"
        assert "strategy_judge.claim_told_late" in [one["code"] for one in late["warnings"]]
        # Asked again with another claim, the scorecard keeps the first and says where they part;
        # the mark counts the most tries that were told, and fewer told later take none away.
        for tried, most in ((400, 400), (2, 400)):
            asked = judge(live, "seen", strategy_claim=claim | {"tried": tried, "costs": 10})
            codes = {one["code"]: one["detail"] for one in asked["warnings"]}
            said = codes["strategy_judge.claim_told_otherwise"]
            parts = ("`tried` 40", f"{tried}", "`costs` 0", "10", f"counts {most} tries")
            assert all(part in said for part in parts) and "`last`" not in said, said
            standing = file_result(log, asked["trial"])
            assert standing is not None and standing.told == most
            assert asked["claim"] == told
        same = judge(live, "seen", strategy_claim=claim)  # a claim told again as it was
        assert not [one for one in same.get("warnings", ()) if "claim_told" in one["code"]]
        # A request that is refused leaves no count behind, as one that enters nothing is.
        written(live, "unentered", EQUAL, above="# never entered\n")
        never = judge(live, "unentered", strategy_claim=claim)
        assert never["failure_code"] == "strategy_judge.entry_needed", never
        unentered = read_strategy((folder / "strategies" / "unentered.py").read_bytes())
        assert tries_told(log, unentered.hash) == 1
        for untrue, code in (
            ({"first": "2024-06-03"}, "strategy_judge.claim_days_turned"),
            ({"public": "2999-01-01"}, "strategy_judge.claim_public_late"),
        ):
            refused = judge(live, "monthly", strategy_claim=claim | untrue)
            assert refused["failure_code"] == code, refused

    @pytest.mark.proves("composition.a_claim_is_priced_on_todays_list_by_the_same_file")
    def test_a_claim_over_a_list_nobody_joined_or_left_loses_nothing_to_todays(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Where each day had its own members the file is asked again on those of today. Here they
        are the same ones, so its book is the same book, day for day, and so is its list's."""

        def each_days_own(*asked: Any, **_: Any) -> DatedInputs:
            workspace, catalog, sessions, known_us, lived, *_held = asked
            days, on = strategy_trial.days_asked(workspace, catalog, sessions, known_us, lived)
            market = strategy_trial.read_list_market(
                strategy_trial.market_then(workspace, known_us),
                days.members.__getitem__,
                universe=days.universe,
                first=sessions[0],
                through=sessions[-1],
            )
            return DatedInputs(market, days, {"share": 1.0, "years": {}, "without": []}, on)

        span_first = iter([False])  # the years judged are those this workspace has prices of
        monkeypatch.setattr(strategy_trial, "is_dated", lambda _: next(span_first, True))
        monkeypatch.setattr(strategy_trial, "dated_inputs", each_days_own)
        children = answers_here(monkeypatch, picked)
        written(live, "over-its-own", EQUAL, above="# over each day's own members\n")
        claim = {"source": "a post", "yearly": 0.5, "costs": 30}
        again = sealed(live, "over-its-own", strategy_claim=claim)["claim"]["priced_again"]

        *_, at_the_close, todays = again["steps"]
        assert (at_the_close["step"], todays["step"]) == ("at_the_close", "todays_list")
        assert {**todays, "step": ""} == pytest.approx({**at_the_close, "step": ""})
        assert again["not_explained"] == pytest.approx(0.5 - todays["yearly_return"])
        assert len(children) == 3, "judged, asked again beside it, and asked on today's list"

    @pytest.mark.proves("composition.a_name_on_no_list_is_judged_on_its_own_prices")
    def test_a_fund_on_no_list_is_judged_as_a_listed_name_of_the_same_prices_is(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Its prices are asked for once, by the judgement itself, and its factors are made from
        them: a file that leans on both holds the same share of either on every day. A company
        chosen by hand is said to be one, and a fund is not."""
        for child in ("FileRun", "StrategyChild"):
            here = partial(FileRun, child=InThisProcess) if child == "FileRun" else InThisProcess
            monkeypatch.setattr(strategy_trial, child, here)
        folder = live.session.workspace
        fund = Fund(folder, "AAA")
        monkeypatch.setattr(data_question, "market_provider", lambda *_: fund)
        for file, name in (("fund", "QQQ"), ("company", "AAA")):
            source = LEANS.format(name).encode()
            keep(folder / STRATEGY.checked, read_strategy(source))
            (folder / "strategies" / f"{file}.py").write_bytes(source)

        apart, listed = sealed(live, "fund"), sealed(live, "company")

        assert [name for name, _ in fund.asked] == ["QQQ"]
        for book in ("strategy", "list"):
            assert apart["daily"][book] == pytest.approx(listed["daily"][book], abs=1e-12)
        assert 0 < apart["strategy"]["cash"] < 1
        assert (apart["judged_on"]["companies"], listed["judged_on"]["companies"]) == ([], ["AAA"])
        assert not apart["span"]["todays_members"] and not listed["span"]["todays_members"]
        ours, theirs = (list_words(one)[0] for one in (apart, listed))
        assert "funds alone" in ours and "one company" in theirs

    @pytest.mark.proves("composition.a_name_on_no_list_is_judged_on_its_own_prices")
    @pytest.mark.parametrize(
        ("name", "names", "answer"),
        [
            ("by-value", "AAA, BBB", "{day.factors.iloc[:, 0].fillna(0.0).idxmax(): 1.0}"),
            ("by-rank", "AAA, BBB", "{day.ranks.iloc[:, 0].fillna(0.0).idxmax(): 1.0}"),
            ("by-trend", "AAA", "{'AAA': float(day.returns['AAA'].tail(20).sum() > 0)}"),
        ],
        ids=["the-higher-of-two-by-a-value", "the-higher-by-its-rank", "one-held-while-it-rises"],
    )
    def test_one_or_two_names_by_hand_reach_a_verdict_however_they_are_chosen(
        self,
        live: LocalPortfolioWebSession,
        monkeypatch: pytest.MonkeyPatch,
        name: str,
        names: str,
        answer: str,
    ) -> None:
        """Each stands beside equal shares of its list, and beside its own average shares."""
        for child in ("FileRun", "StrategyChild"):
            here = partial(FileRun, child=InThisProcess) if child == "FileRun" else InThisProcess
            monkeypatch.setattr(strategy_trial, child, here)
        folder = live.session.workspace
        top = f"name = {name!r}\nuniverse = 'names: {names}'\nparts = 1\nlargest_name = 1.0\n"
        source = f"{top}\n\ndef positions(day):\n    return {answer}\n".encode()
        keep(folder / STRATEGY.checked, read_strategy(source))
        (folder / "strategies" / f"{name}.py").write_bytes(source)

        card = finished(live, judge(live, name, **ENTRY))["scorecard"]

        assert card["word"] == "the span is too short to tell", card
        assert card["held_list"]["names_held"] == len(names.split(", "))
        assert {"yearly", "error"} <= card["beside_its_average"]["lead"].keys()

    @pytest.mark.proves("composition.a_tables_column_is_a_strategy_by_one_command")
    def test_a_column_is_the_same_strategy_as_the_rule_written_by_hand(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Every day of the two books is one, though one read a kept table and the other the day's
        own returns, and the scorecard says the rule in both languages."""
        for child in ("FileRun", "StrategyChild"):
            here = partial(FileRun, child=InThisProcess) if child == "FileRun" else InThisProcess
            monkeypatch.setattr(strategy_trial, child, here)
        folder = live.session.workspace
        ask = {"operation": "ANALYZE_TABLE", "rows_from": RISE, "steps": [], "save_as": "Ranks"}
        with monkeypatch.context() as listless:  # the fixture's lists name no day they are of
            listless.setattr(WorkspaceReadinessRepository, "load", lambda *_: None)
            made = LocalResearchClient(folder).request(ask)
        assert made["status"] == "ANALYZE_TABLE", made
        rule = ("--names", "3", "--keep", "5", "--largest", "0.25")
        new = ("strategy", "new", "best", "--from-table", "Ranks", "--score", "rise", *rule)
        assert _cli(live, *new)[1]["data"]["status"] == "WRITTEN"
        assert _cli(live, "strategy", "check", "best")[1]["data"]["status"] == "PASSED"
        keep(folder / STRATEGY.checked, read_strategy(BY_HAND.encode()))
        (folder / "strategies" / "by-hand.py").write_bytes(BY_HAND.encode())

        goal = asking(live, None).request(
            {
                "operation": "GOAL_OPEN",
                "goal_declaration": {
                    "title": "Try the table's ranks.",
                    "objective": "Judge the rule on the declared rows.",
                    "kind": "RESEARCH",
                    "criteria": [{"criterion_id": "ranks", "text": "Read the ranks."}],
                    "search": {
                        "versions": 1,
                        "lead_that_matters": 1,
                        "ends_when": "The ranks have been judged.",
                        "names": ["best.py"],
                    },
                },
            }
        )["goal_id"]
        client = asking(live, goal)
        judgment = {"operation": "STRATEGY_JUDGE", "strategy_file": "best", **ENTRY}
        first = client.request(judgment)
        assert first["search"]["over_limit"] == first["search"]["versions_left"] == 0
        finished(live, first)
        read = client.request({"operation": "STATUS", "task_id": first["task_id"]})["search"]
        assert read["version_kind"] == "named_beforehand"
        ours, theirs = document(live, first["trial"]), sealed(live, "by-hand")
        again = judge(live, "best")  # it has ended, so its scorecard answers at once

        assert (again["status"], answer_problem("STRATEGY_JUDGE", again)) == ("JUDGED", None)
        assert again["tables"] == ours["tables"]
        assert again["rule"].items() >= ours["rule"].items() and again["rule"]["in_words"]["en"]
        assert ours["daily"]["strategy"] == pytest.approx(theirs["daily"]["strategy"], abs=1e-12)
        assert ours["last_book"]["parts"] == theirs["last_book"]["parts"]
        assert ours["tables"]["Ranks"]["days_without_a_row"] == 0
        log, workspace = ledger()
        kept_rows = tables.held(log, history.data_root(), workspace, "Ranks")
        assert kept_rows is not None and ours["tables"]["Ranks"]["content"] == kept_rows.content
        assert (ours["rule"]["names"], ours["rule"]["keep"], ours["rule"]["score"]) == (
            3,
            5,
            "rise",
        )
        assert "rule" not in theirs

        # Retain changed rows under the same steps, as when a table is updated.
        changed = ask | {
            "rows_from": RISE.replace("round(sum", "-round(sum"),
            "save_as": "NewRanks",
        }
        with monkeypatch.context() as listless:
            listless.setattr(WorkspaceReadinessRepository, "load", lambda *_: None)
            made = asking(live, None).request(changed)
        assert made["status"] == "ANALYZE_TABLE", made
        other = tables.held(log, history.data_root(), workspace, "NewRanks")
        assert other is not None and other.body is not None and other.content is not None
        assert other.content != kept_rows.content
        new_body = tmp_path / "ranks.parquet"
        shutil.copyfile(other.body, new_body)
        tables.keep(
            log,
            history.data_root(),
            workspace,
            "Ranks",
            source=new_body,
            steps=kept_rows.steps,
            card=other.card,
            content=other.content,
            rows=other.rows,
            through=other.through,
        )
        assert _cli(live, "strategy", "check", "best")[1]["data"]["status"] == "PASSED"
        refused = client.request(judgment)
        assert refused.get("failure_code") == "strategy_judge.search_overrun_reason_required", (
            refused
        )

        reason = "Check whether the opposite ranks change the result."
        extra = client.request(judgment | {"search_overrun_reason": reason})
        assert extra["trial"] != first["trial"]
        assert extra["search"]["over_limit"] == 1
        assert extra["search"]["overrun_reason"] == reason
        finished(live, extra)
        read = client.request({"operation": "STATUS", "task_id": extra["task_id"]})["search"]
        assert (read["over_limit"], read["version_kind"], read["overrun_reason"]) == (
            1,
            "after_a_result",
            reason,
        )
        search = research(live, f"goal_id={goal}")["search"]
        assert (search["versions_left"], search["over_limit"], search["owed"]) == (0, 1, [])

    @pytest.mark.proves("composition.a_file_is_entered_judged_and_read_back_by_one_command")
    def test_a_file_made_of_two_earlier_ones_is_told_whose_lead_it_has(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Three files that hold other names, then one that holds the mean of the best of them and
        the worst: of its lead almost nothing is its own, the best is named first with its half,
        and the page that opens it says the same. Each was set against those judged before it."""

        # A quarter each: three that made up the whole list would be told by a file that holds it.
        def every(start: int) -> Answer:
            return lambda day, held, asked: dict.fromkeys(
                day.names[start::4], min(0.2, 1 / len(day.names[start::4]))
            )

        def judged(name: str, rule: Answer) -> dict[str, Any]:
            written(live, name, EQUAL)
            answers_here(monkeypatch, rule)
            entered = ENTRY | {"strategy_label": name}
            card: dict[str, Any] = finished(live, judge(live, name, **entered))["scorecard"]
            return card

        cards = [judged(f"quarter-{at}", every(at)) for at in range(3)]
        led = [card["lead"]["yearly"] for card in cards]
        best, worst = led.index(max(led)), led.index(min(led))

        def joined(day: DayTable, held: Mapping[str, float], asked: int) -> dict[str, float]:
            both = [every(at)(day, held, asked) for at in (best, worst)]
            return {name: sum(one.get(name, 0.0) for one in both) / 2 for name in day.names}

        card = judged("joined", joined)
        found = card["before_it"]
        assert abs(found["yearly"]) < 0.01 < led[best]
        shown = found["shown_by"][0]
        assert (shown["trial"], shown["name"]) == (cards[best]["trial"], f"quarter-{best}")
        assert shown["yearly"] == pytest.approx(led[best] / 2, abs=0.01)
        assert not any(one["better"] for one in found["shown_by"])  # their span is too short
        before = [one["before_it"]["judged"] for one in (*cards, card)]
        assert before == list(range(before[0], before[0] + 4))
        opened = _json(live, f"/api/workbench/try?trial={card['trial']}")
        assert opened["before_it"] == found == judge(live, "joined")["before_it"]

        def on_few_days(own: LedDays, earlier: Sequence[Earlier]) -> dict[str, Any]:
            held = [(one, one.days) for one in earlier if one.days is not None]
            few = [one._replace(days=LedDays(*(part[:9] for part in days))) for one, days in held]
            return before_it(own, few)

        monkeypatch.setattr(strategy_judge_task, "before_it", on_few_days)
        apart = judged("apart", every(1))
        left = apart["before_it"]
        assert left["against"] == 0 and left["left_out"] >= 4
        assert len(left["left_out_files"]) == 3 and all(
            one["name"] for one in left["left_out_files"]
        )
        opened = _json(live, f"/api/workbench/try?trial={apart['trial']}")
        assert opened["before_it"] == left

    @pytest.mark.proves("product_host.the_first_uses_example_is_entered_whatever_its_years")
    @pytest.mark.parametrize(
        ("through", "enough", "first"),
        [
            pytest.param(date(2018, 6, 29), False, "2018-06-29", id="before-its-members"),
            pytest.param(date(2021, 6, 30), False, "2019-08-29", id="too-few"),
            pytest.param(date(2025, 12, 23), True, "2020-08-28", id="enough"),
        ],
    )
    def test_the_first_uses_example_is_entered_whatever_its_years(
        self,
        live: LocalPortfolioWebSession,
        monkeypatch: pytest.MonkeyPatch,
        through: date,
        enough: bool,
        first: str,
    ) -> None:
        """A first use on an early date has its example entered over the years there are; that
        they are too few for a judgement is said, and stops nothing."""
        workspace, entered = live.session.workspace, []
        monkeypatch.setattr(strategy_judge_task, "sessions_held", lambda _: (through, through))
        monkeypatch.setattr(
            strategy_judge_task,
            "enter",
            lambda _log, _held, entry, *, actor: (
                entered.append(entry) or SimpleNamespace(trial_id="try-1")
            ),
        )
        assert strategy_judge_task.enter_example(workspace, strategy_authoring.example()) == "try-1"
        assert strategy_judge_task.example_has_years(workspace) is enough
        assert entered[0].window["valid_from"] == first
        assert entered[0].window["valid_to"] <= through.isoformat()

    @pytest.mark.proves("composition.a_file_is_entered_judged_and_read_back_by_one_command")
    def test_a_list_held_from_any_day_earns_what_it_earned_beside_a_judged_file(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """What a strategy at work is watched against. Both are renewed on the first session of a
        month, so from the second one on both hold the same shares and pay the same."""
        written(live, "beside", EQUAL, above="# beside its list\n")
        answers_here(monkeypatch, equal)
        judged = sealed(live, "beside")
        daily = dict(zip(judged["daily"]["sessions"], judged["daily"]["list"], strict=True))
        renewed = next(day for day in daily if day[:7] == sorted({day[:7] for day in daily})[2])

        since = strategy_trial.list_returns(
            live.session.workspace,
            date.fromisoformat(renewed),
            date.fromisoformat(judged["span"]["prices_through"]),
            now_us=world_reads.cutoff(utc_now()),
            lived={},
        )

        assert since == pytest.approx({day: one for day, one in daily.items() if day >= renewed})

    @pytest.mark.proves("composition.a_file_is_entered_judged_and_read_back_by_one_command")
    def test_a_judged_file_keeps_its_model_and_names_what_was_not_said(
        self,
        live: LocalPortfolioWebSession,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The model is its Session's own reading. An answer is never held back for what its agent
        left out."""
        answers_here(monkeypatch, equal)
        monkeypatch.setattr(GoalApplication, "session_model", lambda *_: "opus")
        written(live, "silent", EQUAL, above="# silent\n")
        written(live, "told", EQUAL, above="# told\n")

        silent = judge(live, "silent", **(ENTRY | {"strategy_label": "source try"}))
        parent = finished(live, silent)["scorecard"]["trial"]
        monkeypatch.setattr(
            strategy_authoring,
            "check_strategy",
            lambda *_, **__: {"status": "PASSED", "universe": LIST},
        )
        checked = application_entry.plugin(live.session.workspace, ("strategy", "check"), "told")
        assert any(one["label"] == "source try" for one in checked["tried_before"]["tries"])
        dropped = [{"idea": "Hold ten names.", "why": "The list has too few."}]
        more = {"changed_from": "silent.py", "strategy_considered": dropped}
        unsaid = judge(live, "told", **ENTRY, **more, person_sentence=QUESTION)
        assert unsaid["changed_from"]["trial"] == parent
        assert unsaid["changed_from"]["entered_at"].endswith("+00:00")
        assert any(
            one["label"] == "source try" and one["chance"] == ENTRY["strategy_chance"]
            for one in unsaid["tried_before"]["tries"]
        )
        finished(live, unsaid)

        strategy_path = live.session.workspace / STRATEGY.shown("silent")
        entered_source = strategy_path.read_bytes()
        strategy_path.write_bytes(
            entered_source + b"\n# An edit whose bytes have not been entered.\n"
        )
        written(live, "retry", EQUAL, above="# a new version for the named research\n")
        named_goal = open_goal(live, "Compare a strategy with its earlier try")
        monkeypatch.setattr(cli_contract, "shell", lambda: "posix")
        cli_workspace = ["--workspace", str(live.session.workspace), "--view", "full"]
        capsys.readouterr()
        cli.main(
            [
                *cli_workspace,
                "--goal",
                named_goal,
                "strategy",
                "judge",
                "retry",
                "--idea",
                str(ENTRY["strategy_idea"]),
                "--label",
                str(ENTRY["strategy_label"]),
                "--chance",
                str(ENTRY["strategy_chance"]),
                "--changed-from",
                "silent.py",
                "--considered",
                json.dumps(dropped),
            ],
            serve=lambda _: 99,
        )
        edited = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert edited["failure_code"] == "strategy_judge.changed_from_unknown"
        nearest = edited["data"]["nearest_tries"]
        assert next(one for one in nearest if one["trial"] == parent) == {
            "name": read_strategy(entered_source).name,
            "trial": parent,
            "entered_at": unsaid["changed_from"]["entered_at"],
            "outcome": next(
                one["outcome"]
                for one in unsaid["tried_before"]["tries"]
                if one["label"] == "source try"
            ),
        }
        predecessor = nearest[0]["trial"]
        offer = edited["next_requests"]["judge"]
        assert offer == {
            "operation": "STRATEGY_JUDGE",
            "strategy_file": "retry",
            **ENTRY,
            "changed_from": predecessor,
            "strategy_considered": dropped,
        }
        retry = shlex.split(edited["next_commands"]["judge"])
        assert retry[retry.index("strategy") :][:3] == ["strategy", "judge", "retry"]
        assert retry[retry.index("--changed-from") + 1] == predecessor
        assert "--sentence" not in retry
        carried_goal = retry[retry.index("--goal") + 1]
        assert carried_goal == named_goal
        cli.main([*cli_workspace, *retry[retry.index("--goal") :]], serve=lambda _: 99)
        replayed = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert not replayed.get("failure_code"), replayed
        approved = replayed["data"]
        assert approved["changed_from"]["trial"] == predecessor
        [(saved_goal, saved_parent)] = ledger()[0].read(
            "SELECT h.goal_id, json_extract(t.context, '$.parent')"
            " FROM trial t JOIN hypothesis h USING (hypothesis_id) WHERE t.trial_id = ?",
            (approved["trial"],),
        )
        assert (saved_goal, saved_parent) == (named_goal, predecessor)
        finished(live, approved)
        strategy_path.write_bytes(entered_source)

        assert silent["not_given"] == ["--considered"] and unsaid["not_given"] == ["--change"]
        assert "`--considered " in silent["detail"] and "`--change`" not in silent["detail"]
        assert "`--change`" in unsaid["detail"] and "`--considered " not in unsaid["detail"]
        assert "question_missing" not in silent
        assert "goal open --sentence" in unsaid["question_missing"], "no goal is there to keep it"
        [(model, said)] = ledger()[0].read(
            "SELECT t.model, e.attrs FROM trial t JOIN hypothesis h USING (hypothesis_id)"
            " JOIN event e ON e.seq = h.stated_seq WHERE t.trial_id = ?",
            (unsaid["trial"],),
        )
        assert (model, json.loads(said)["considered"]) == ("opus", dropped)
        goal = open_goal(live, "Two versions")
        own = asking(live, goal).request(
            {"operation": "STRATEGY_JUDGE", "strategy_file": "silent", **ENTRY, **more}
        )
        assert own["failure_code"] == "strategy_judge.changed_from_self"
        more["strategy_change"] = "was one, now two"
        first, second = (
            asking(live, goal).request(
                {
                    "operation": "STRATEGY_JUDGE",
                    "strategy_file": name,
                    **ENTRY,
                    **(more | {"changed_from": source}),
                }
            )
            for name, source in (("silent", "told.py"), ("told", "silent.py"))
        )
        assert first["status"] != "REFUSED"
        assert second["failure_code"] == "data_layer.file_change_repeated"
        assert "'was one, now two'" in second["detail"] and parent in second["detail"]

    @pytest.mark.proves("composition.a_judged_version_says_what_its_question_still_asks")
    def test_a_judged_version_says_what_its_question_still_asks(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Where a version is read back stand how many the question has, what the person asked in
        their own words and the command its end is written by. A copy knows the version it was
        changed from, and a closed question asks for nothing."""
        answers_here(monkeypatch, equal)
        goal = open_goal(live, "Eight versions")
        workspace, agent = live.session.workspace, asking(live, goal)
        written(live, "base", EQUAL, above="# the first of eight\n")
        strategy_authoring.new_strategy(workspace, "copy", {}, start="base")
        copied = (workspace / "strategies/copy.py").read_bytes()
        keep(workspace / STRATEGY.checked, read_strategy(copied))

        def version(name: str, **more: Any) -> tuple[dict[str, Any], dict[str, Any]]:
            asked = {"operation": "STRATEGY_JUDGE", "strategy_file": name}
            sent = agent.request(asked | ENTRY | more)
            finished(live, sent)
            return sent, agent.request({"operation": "STATUS", "task_id": sent["task_id"]})

        sent, first = version("base", person_sentence=QUESTION)

        def half_in_cash(day: DayTable, held: Mapping[str, float], asked: int) -> dict[str, float]:
            return dict.fromkeys(day.names, 0.5 / len(day.names))

        answers_here(monkeypatch, half_in_cash)
        label = {"strategy_label": "the second"}
        copy, second = version("copy", strategy_change="Half the names.", **label)

        assert "question_missing" not in sent and sentences(goal)[-1] == QUESTION
        for count, read in enumerate((first, second), 1):
            assert f": {count}." in read["detail"] and QUESTION in read["detail"]
            assert "the person's to ask" in read["detail"], "a list that cannot tell opens no other"
            assert not read.get("next_action"), "another version, or the end, is the agent's choice"
            assert f"goal show {goal} --save-declaration" in read["next_commands"]["close"]
            tries = read["question_tries"]
            assert (tries["limit"], tries["left"]) == (12, 12 - count)
            assert f": {count} of 12." in tries["in_words"][0]
            [answer] = read["scorecard"]["direction"]["changes"]
            assert (answer["change"], answer["tries"]) == ("wait", 0)
            assert {"account", "change"} < read["next_commands"].keys(), "neither is chosen for it"
            assert "?" not in read["detail"].replace(QUESTION, ""), "nothing is asked for the agent"
        assert copy["not_given"] == ["--considered"], "its change was from the file it came from"
        assert "warnings" not in first["scorecard"]
        card = second["scorecard"]
        assert card["strategy"]["cash"] == pytest.approx(0.5)
        assert card["warnings"] == [
            {
                "code": "strategy_judge.cash_held",
                "detail": (
                    f"This version averaged 50.0% in cash over {card['span']['sessions']} trading "
                    "sessions. The version it was based on averaged 0.0% in cash. The difference "
                    "in cash exposure contributes to the differences in return and volatility."
                ),
            }
        ]
        assert "warnings" not in document(live, card["trial"])
        lines = research(live, f"goal_id={goal}")["tries"]
        assert lines[1]["changed_from"] == lines[0]["trial"]
        code, printed = _cli(live, "--goal", goal, "task", "show", copy["task_id"])
        assert (code, printed["next_commands"]) == (0, second["next_commands"]), "at its head"
        parent = file_result(ledger()[0], first["scorecard"]["trial"])
        assert parent is not None
        read_document = strategy_documents.read
        read_digests: list[str] = []

        def read_scorecard(path: Path, digest: str) -> dict[str, Any]:
            read_digests.append(digest)
            return read_document(path, digest)

        with monkeypatch.context() as scope:
            scope.setattr(strategy_documents, "read", read_scorecard)
            again = agent.request({"operation": "STRATEGY_JUDGE", "strategy_file": "copy"})
        assert (again["status"], again["detail"]) == ("JUDGED", second["detail"])
        assert again["warnings"] == card["warnings"]
        assert read_digests and parent.scorecard not in read_digests
        assert _cli(live, "goal", "abandon", goal, "--reason", "Superseded")[0] == 0
        ended = asking(live, None).request({"operation": "STATUS", "task_id": copy["task_id"]})
        assert not ended.get("detail") and not ended.get("next_commands")

    @pytest.mark.proves("composition.a_judged_version_says_what_its_question_still_asks")
    def test_a_judged_file_says_what_can_be_done_with_it_and_never_which(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Whatever its word, its causes and its tries left, the same two commands stand beside
        each other, each sent as it stands: a copy for one change, and the act that asks for an
        account. A spent limit is a figure, and the nearest try is named."""
        answers_here(monkeypatch, equal)
        costly = {"cause": "costs", "points": -0.03, "facts": {"traded": 12.0}}
        answer = {"change": "trade_less", "answers": "costs", "tries": 1}
        found = {"short_by": 0.04, "causes": [costly], "changes": [answer]}
        monkeypatch.setattr(strategy_scorecard, "direction", lambda *_: found)
        monkeypatch.setattr(strategy_scorecards, "TRIES", 2)
        goal, workspace = open_goal(live, "Followed by its answers"), live.session.workspace
        agent = asking(live, goal)
        written(live, "follow", EQUAL, above="# followed by its answers\n")

        def judged(name: str, **more: Any) -> dict[str, Any]:
            asked = {"operation": "STRATEGY_JUDGE", "strategy_file": name}
            finished(live, agent.request(asked | ENTRY | more))
            return agent.request(asked)

        def follows(read: dict[str, Any], name: str) -> dict[str, Any]:
            command = shlex.split(read["next_commands"][name])
            return _cli(live, "--goal", goal, *command[command.index("strategy") :])[1]

        first = judged("follow")
        assert first["question_tries"]["left"] == 1
        assert follows(first, "change")["data"]["status"] == "WRITTEN"
        copied = (workspace / "strategies/follow-2.py").read_bytes()
        keep(workspace / STRATEGY.checked, read_strategy(copied))
        last = judged("follow-2", strategy_change="Nothing yet.", strategy_label="the second")

        assert last["question_tries"]["left"] == 0
        assert last["question_tries"]["highest_lead"]["trial"] in {first["trial"], last["trial"]}
        assert last["next_commands"].keys() == first["next_commands"].keys()
        # The prices here end before today, so the account asks for a newer day before the person.
        assert follows(last, "account")["failure_code"] == "strategy_deploy.prices_behind"
        held = live.operations.goals.store.head(UUID(goal))
        said = [
            strategy_scorecards.beside_its_question(
                workspace,
                last["trial"],
                {"word_today": word.value, "direction": told},
                held,
                {"next_commands": {}},
            )
            for word in Word
            for told in (found, {"short_by": 0.0, "causes": [], "changes": []})
        ]
        assert all(one == said[0] for one in said)
        assert said[0]["next_commands"].keys() == {"account", "change"}

    @pytest.mark.proves("composition.a_judged_version_says_what_its_question_still_asks")
    def test_a_question_asked_in_one_command_ends_with_what_it_taught(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The two commands a judged version offers close its question though no agent opened a
        goal: the file to fill has a place for the lesson, which holds the tries it rests on."""
        answers_here(monkeypatch, equal)
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "asked-in-one-command")
        written(live, "alone", EQUAL, above="# one version\n")
        agent = asking(live, None)
        asked = {"operation": "STRATEGY_JUDGE", "strategy_file": "alone"}
        sent = agent.request(asked | ENTRY | {"person_sentence": QUESTION})
        finished(live, sent)
        goal = sent["attributed_goal_id"]
        offered = agent.request({"operation": "STATUS", "task_id": sent["task_id"]})
        close = request_offers.split(offered["next_commands"]["close"], request_offers.shell())
        assert close is not None
        command = close[close.index("goal") :]
        assert command[:4] == ["goal", "show", goal, "--save-declaration"]
        page = Path(command[4])
        assert page.parent == live.session.workspace / "output" / goal
        assert page.name.startswith("ending-") and page.suffix == ".yaml"

        assert _cli(live, *command)[0] == 0
        ending = yaml.safe_load(page.read_text("utf-8"))
        (lesson,) = ending["goal_submission"]["taught"]["lessons"]
        assert lesson["tries"] == [
            one["trial"] for one in research(live, f"goal_id={goal}")["tries"]
        ]
        lesson["lesson"] = "持有全部已经够好。"
        ending["goal_submission"] |= {"outcome": "ACHIEVED", "summary": "没有跑赢。"}
        for one in ending["goal_submission"]["criteria"]:
            one["answer"] = "MET"
        page.write_text(json.dumps(ending), "utf-8")
        code, closed = _cli(live, *saved_request_line(page))
        assert (code, closed["status"]) == (0, "COMPLETE"), closed
        assert [one["lesson"] for one in closed["data"]["taught"]] == [lesson["lesson"]]

    @pytest.mark.proves("composition.a_research_is_asked_once_for_the_persons_question")
    def test_a_session_that_opened_no_goal_is_told_once_how_to_say_the_question(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The first answer names the option, a later version brings the person's sentence, and the
        page of the work has it while no answer repeats it."""
        ask = asked_at_once(live, monkeypatch, "opened-no-goal")

        first, second = ask(), ask()
        said = [ask(person_sentence=QUESTION), ask(person_sentence="Not that.")]

        assert "--sentence" in first["question_missing"]
        works = {one["attributed_goal_id"] for one in (first, second, *said)}
        assert len(works) == 1
        assert not [one for one in (second, *said) if "question_missing" in one]
        assert QUESTION not in json.dumps([first, second, said], ensure_ascii=False)
        assert _json(live, f"/api/workbench/record?id={works.pop()}")["sentence"] == QUESTION

    @pytest.mark.proves("composition.a_research_is_asked_once_for_the_persons_question")
    def test_two_requests_at_once_are_told_once_between_them(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Neither has been answered when the other begins."""
        both = Barrier(2)
        ask = asked_at_once(live, monkeypatch, "two-at-once", lambda: both.wait(30))
        asking(live, None).request({"operation": "PLAN", "spec": {}})  # opens the goal

        with ThreadPoolExecutor(2) as pool:
            answers = list(pool.map(lambda _: ask(), range(2)))

        assert len({one["attributed_goal_id"] for one in answers}) == 1
        assert sum("question_missing" in one for one in answers) == 1

    @pytest.mark.proves("composition.a_research_is_asked_once_for_the_persons_question")
    def test_a_first_request_that_brings_the_question_opens_its_work_with_it(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The opening itself says it: no second one of the same goal follows."""
        answer = asked_at_once(live, monkeypatch, "said-at-once")(person_sentence=QUESTION)

        assert "question_missing" not in answer
        assert sentences(answer["attributed_goal_id"]) == [QUESTION]

    @pytest.mark.proves("composition.a_research_is_asked_once_for_the_persons_question")
    def test_a_research_opened_without_the_question_takes_it_from_a_later_request(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An agent that opened its goal in its own words says the person's with its first try;
        the first sentence brought stands."""
        goal = open_goal(live, "Opened by its agent")
        ask = asked_at_once(live, monkeypatch, None)

        answers = [ask(goal, person_sentence=said) for said in (QUESTION, "Not that.")]

        assert {one["attributed_goal_id"] for one in answers} == {goal}
        assert not [one for one in answers if "question_missing" in one]
        assert sentences(goal) == [None, QUESTION]

    @pytest.mark.proves("composition.a_research_is_asked_once_for_the_persons_question")
    def test_a_request_refused_for_its_closed_goal_does_not_repeat_the_question(
        self, live: LocalPortfolioWebSession, tmp_path: Path
    ) -> None:
        """The request it offers again has no sentence, in the answer and in its saved copy."""
        goal = open_goal(live, "Closed before the request")
        assert _cli(live, "goal", "abandon", goal, "--reason", "Superseded")[0] == 0
        saved = tmp_path / "answer.json"
        line = ("strategy", "judge", "equal", "--sentence", QUESTION, "--output", str(saved))

        code, answer = _cli(live, "--goal", goal, *line)

        assert (code, answer["data"]["failure_code"]) == (2, "goal.closed_open_a_follow_up")
        assert answer["data"]["next_requests"]["retry"]["strategy_file"] == "equal"
        assert QUESTION not in json.dumps(answer, ensure_ascii=False)
        assert QUESTION not in json.dumps(json.loads(saved.read_text("utf-8")), ensure_ascii=False)

    @pytest.mark.proves("composition.a_loose_file_is_a_work_of_its_own")
    def test_a_loose_file_is_found_again_by_its_id(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A file judged for no goal is a work of its own: its id opens its scorecard's words
        and its report, and one its own fault stopped says what to change."""
        written(live, "alone", EQUAL, above="# alone\n")
        written(live, "faulty", "    return dict.fromkeys(day.names, 2.0)\n")
        wrong = finished(live, judge(live, "faulty", **ENTRY))["scorecard"]
        answers_here(monkeypatch, equal)
        card = finished(live, judge(live, "alone", **ENTRY))["scorecard"]

        rows = _json(live, "/api/workbench/record?kind=backtest")["entries"]
        assert {card["trial"], wrong["trial"]} <= {row["id"] for row in rows}
        asked = [
            {"operation": "RECORD_SHOW", "record_id": one["trial"][-8:]} for one in (card, wrong)
        ]
        found, failed = (asking(live, None).request(one) for one in asked)
        page = asking(live, None).request(asked[0] | {"record_export": True})["html"]

        assert found["conclusion"] == " ".join(card["in_words"][:2])
        assert (found["state"], found["word"]) == ("finished", "short")
        assert (failed["state"], failed["word"]) == ("stopped", "none")
        assert (failed["reason"], failed["stopped"]["go_on"]) == (
            wrong["failed"]["what"],
            wrong["failed"]["change"],
        )
        assert f"ID {card['trial'][-8:]}" in page and card["in_words"][2] in page

    @pytest.mark.proves("composition.a_research_is_read_back_whole")
    def test_two_researches_that_share_a_file_each_show_it(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An agent asks a file for one goal and the bare command for another: it is judged once and
        is a try of both, and what the page reads of a goal is what the agent reads."""
        answers_here(monkeypatch, equal)
        written(live, "shared", EQUAL, above="# asked twice\n")
        calm, fast = (open_goal(live, title) for title in ("Calm names", "Fast names"))
        asked = {"operation": "STRATEGY_JUDGE", "strategy_file": "shared"}

        first = finished(live, asking(live, calm).request(asked | ENTRY))["scorecard"]
        again = asking(live, fast).request(asked)
        read = {goal: research(live, f"goal_id={goal}") for goal in (calm, fast)}

        assert again["trial"] == first["trial"]
        (one,), (other,) = (found["tries"] for found in read.values())
        assert (one["tried_before"], other["tried_before"]) == (False, True)
        led = first["lead"]["yearly"] * first["span"]["sessions"] / 252  # of less than a year
        for line in (one, other):
            assert (line["trial"], line["state"]) == (first["trial"], "completed")
            assert (line["from"], line["to"]) == (first["span"]["first"], first["span"]["last"])
            assert line["word"] == first["word"]
            assert line["lead"] == {"over_the_span": pytest.approx(led)}
            assert line["deepest_fall"] == first["strategy"]["deepest_fall"]
            assert (line["label"], line["idea"]) == ("hold the list", ENTRY["strategy_idea"])
            assert line["name"] == line["label"]  # no other version has it
            assert (line["number"], line["number_in_all"]) == (
                1,
                first["files_tried"]["when_judged"],
            )
        found = read[calm]
        assert (found["title"], found["tried"], found["passed"]) == ("Calm names", 1, 0)
        told = asking(live, fast).request({"operation": "EXPERIENCE_RESEARCH", "goal_id": calm})
        assert told == found
        held = asking(live, None).request({"operation": "GOAL_SHOW", "goal_id": calm})["goal"]
        plainer = held["declaration"] | {"objective": "Do calm names lose less?"}
        named = {"goal_id": calm, "goal_hash": held["goal_hash"], "goal_declaration": plainer}
        asking(live, None).request(
            {"operation": "GOAL_REVISE", "change_reason": "Say it plainly"} | named
        )
        assert research(live, f"goal_id={calm}")["question"] == plainer["objective"]
        early = "experience_known_at=2020-01-01T00:00:00Z"
        assert (
            research(live, f"goal_id={fast}&{early}")["failure_code"] == "experience.goal_unknown"
        )
        loose = research(live, early)
        assert (loose["title"], loose["began_at"], loose["tries"]) == (None, None, [])

        rows = _json(live, "/api/workbench/researches")["researches"]
        listed = {row["goal_id"]: row for row in rows}
        assert {goal: listed[goal]["tried"] for goal in (calm, fast)} == {calm: 1, fast: 1}
        assert listed[calm]["best"] is None  # a span too short to tell has no mark to stand on
        assert listed[calm]["tries"] == [
            {name: found["tries"][0][name] for name in ("number", "trial", "state", "word_today")}
        ]
        opened = _json(live, f"/api/workbench/try?trial={first['trial']}")
        assert opened["days"][0] == first["span"]["first"]
        assert len(opened["came_to"]["strategy"]) == first["span"]["sessions"]
        assert (opened["says"]["parts"], opened["said_before"]) == (1, None)
        assert opened["at_work"] is False
        written(live, "alone", EQUAL, above="# asked for no goal\n")
        alone = finished(live, judge(live, "alone", **ENTRY))["scorecard"]
        beside = f"/api/workbench/compare?trial={first['trial']}&trial="
        compared = _json(live, beside + alone["trial"])
        assert [one["trial"] for one in compared["tries"]] == [first["trial"], alone["trial"]]
        assert compared["days"] == opened["days"] and compared["same_span"] is True
        assert _json(live, beside + "none")["failure_code"] == "experience.trial_unknown"
        unknown = _json(live, "/api/workbench/try?trial=none")
        assert unknown["failure_code"] == "experience.trial_unknown"

    @pytest.mark.proves("composition.a_research_is_read_back_whole")
    def test_a_research_ends_by_citing_what_it_tried(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A research of judged files alone is offered its own tries as its evidence, one in which
        nothing passed too; it cites no other's, and one that judged nothing is told to."""
        answers_here(monkeypatch, equal)
        written(live, "cited", EQUAL, above="# cited as evidence\n")
        tried, empty = (open_goal(live, title) for title in ("Hold them all", "Not begun"))

        def sent(goal: str) -> dict[str, Any]:
            answer = {"criterion_id": "read", "answer": "NOT_MET", "evidence": []}
            said = {"outcome": "NOT_ACHIEVED", "summary": "No lead.", "criteria": [answer]}
            asked = {"operation": "GOAL_SUBMIT", "goal_id": goal, "goal_submission": said}
            return asking(live, None).request(asked)

        nothing = sent(empty)
        assert (nothing["status"], nothing["next_action"]) == (
            "INCOMPLETE",
            "JUDGE_A_FILE_FOR_THIS_RESEARCH",
        )
        assert not any(name.startswith("attach:") for name in nothing["next_requests"])

        log, workspace = history.opened_log()
        for ahead in (5, 21):
            tables.look(log, workspace, tried, ahead)
        file = {"operation": "STRATEGY_JUDGE", "strategy_file": "cited"} | ENTRY
        card = finished(live, asking(live, tried).request(file))["scorecard"]
        tables.look(log, workspace, tried, 5)  # after it: said of none before it
        (line,) = research(live, f"goal_id={tried}")["tries"]
        assert line["looked_before"].startswith("Before this file, this goal took 2 looks")
        said = {"statement_id": "next", "kind": "HYPOTHESIS", "disposition": "OPEN"}
        said |= {"attribution": "Agent", "text": "Hold half of them."}
        noted = {"operation": "GOAL_NOTE", "goal_id": tried, "goal_statement": said}
        asking(live, None).request(noted | {"change_reason": "What to try next"})
        bare = sent(tried)
        assert bare["detail"] == worded("goal.cite_its_tries")
        offered = bare["next_requests"]["complete"]
        (its_tries,) = offered["goal_submission"]["references"]
        shown = asking(live, None).request({"operation": "GOAL_SHOW", "goal_id": tried})
        assert shown["next_requests"]["complete"]["goal_submission"]["references"] == [its_tries]

        done = asking(live, None).request(offered)

        assert (done["status"], done["outcome"]) == ("COMPLETE", "NOT_ACHIEVED")
        whole = asking(live, None).request({"operation": "RECORD_SHOW", "record_id": tried})
        assert (whole["state"], whole["conclusion"]) == ("finished", "No lead.")
        assert [one["kind"] for one in whole["rests_on"]] == ["try"]  # each on its own line once
        span = card["span"]
        assert whole["span"] == {"from": span["first"], "to": span["last"]}
        assert len(whole["lists"]) == 1
        assert whole["best"] is None  # a span this short tells nothing
        assert [one["idea"] for one in whole["to_test"]] == ["Hold half of them."]
        written(live, "after", EQUAL, above="# moves the bar of every try\n")
        finished(live, judge(live, "after", **ENTRY))
        held = asking(live, None).request({"operation": "GOAL_SHOW", "goal_id": tried})
        assert [one["state"] for one in held["references"]] == ["VERIFIED_READBACK"]

    @pytest.mark.proves("composition.a_research_is_read_back_whole")
    def test_a_research_is_told_only_of_what_its_offered_ending_leaves_open(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """regression (12-26): beside a form that cited the try, an agent read that the try's own
        stage had no evidence. It looked for more and left the research open."""
        answers_here(monkeypatch, equal)
        written(live, "filled", EQUAL, above="# fills the stage it is asked for\n")
        goal = open_goal(live, "What its form fills")
        agent = asking(live, goal)
        held = agent.request({"operation": "GOAL_SHOW", "goal_id": goal})["goal"]
        stages = {"purpose": "NEW_RESEARCH", "comparison_design": "One file, one past."}
        stages |= {"required_stages": ["ALPHA", "RISK"]}
        asking(live, None).request(
            {"operation": "GOAL_REVISE", "goal_id": goal, "goal_hash": held["goal_hash"]}
            | {"goal_declaration": held["declaration"] | {"research": stages}}
            | {"change_reason": "Name its stages"}
        )
        finished(
            live, agent.request({"operation": "STRATEGY_JUDGE", "strategy_file": "filled"} | ENTRY)
        )

        shown = asking(live, None).request({"operation": "GOAL_SHOW", "goal_id": goal})
        form = shown["next_requests"]["complete"]
        (cited,) = form["goal_submission"]["references"]
        ending = {"criterion_id": "read", "answer": "MET", "evidence": [cited["reference_id"]]}
        form["goal_submission"] |= {
            "outcome": "ACHIEVED",
            "summary": "Read.",
            "criteria": [ending],
            "taught": {"nothing_new": "One file says little."},
        }
        done = asking(live, None).request(form)
        after = asking(live, None).request({"operation": "GOAL_SHOW", "goal_id": goal})

        assert (cited["stage"], done["status"]) == ("ALPHA", "COMPLETE"), done.get("missing")
        assert shown["gaps"] == after["gaps"]
        assert [gap["stage"] for gap in after["gaps"]] == ["RISK"]

    @pytest.mark.proves("composition.a_search_conclusion_names_its_judged_version")
    def test_a_search_conclusion_names_its_judged_version(
        self,
        live: LocalPortfolioWebSession,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A real CLI opens, judges and closes a goal against its live ledger and sealed record."""
        answers_here(monkeypatch, equal)
        full_span = strategy_trial.judged_span

        def short_span(*args, **kwargs):
            span = full_span(*args, **kwargs)
            days = closed_sessions(
                span.last - timedelta(days=20), span.last, known_us=kwargs["now_us"]
            )
            return replace(span, first=days[0])

        monkeypatch.setattr(strategy_trial, "judged_span", short_span)
        filename = "search-registered"
        written(live, filename, EQUAL, above="# search declared before the file ran\n")
        form = tmp_path / "search.json"
        form.write_text(
            json.dumps(
                {
                    "title": "Which version answered?",
                    "objective": "Compare named versions.",
                    "kind": "RESEARCH",
                    "criteria": [{"criterion_id": "find", "text": "Read the version."}],
                    "search": {
                        "versions": 2,
                        "lead_that_matters": 1,
                        "ends_when": "The versions have run.",
                        "names": [f"{filename}.py", "search-still-owed"],
                    },
                }
            ),
            encoding="utf-8",
        )
        code, opened, _ = _inprocess_cli(
            live.workspace, "goal", "open", "--file", str(form), capsys=capsys
        )
        assert code == 0, opened
        goal = opened["data"]["goal_id"]
        code, judged, _ = _inprocess_cli(
            live.workspace,
            "--goal",
            goal,
            "strategy",
            "judge",
            filename,
            "--idea",
            "Hold them all.",
            "--label",
            "Equal",
            "--chance",
            "0.5",
            "--considered",
            "[]",
            "--search-overrun-reason",
            "The first version still fits.",
            capsys=capsys,
        )
        assert (code, judged["status"]) == (3, "ADMITTED"), judged
        sent = judged["data"]
        assert sent["search"]["versions_left"] == 1
        assert "overrun_reason" not in sent["search"]
        finished(live, sent)
        read = asking(live, goal).request({"operation": "STATUS", "task_id": sent["task_id"]})
        assert read["search"]["owed"] == ["search-still-owed"]
        assert read["search"]["versions_left"] == 1
        assert read["search"]["version_kind"] == "named_beforehand"

        reader = asking(live, None)
        shown = reader.request({"operation": "GOAL_SHOW", "goal_id": goal})
        declaration = dict(shown["goal"]["declaration"])
        search = declaration.pop("search")
        revised = reader.request(
            {
                "operation": "GOAL_REVISE",
                "goal_id": goal,
                "goal_hash": shown["goal"]["goal_hash"],
                "goal_declaration": declaration,
                "change_reason": "Restate the declaration.",
            }
        )
        assert revised["status"] == "GOAL_SAVED", revised
        current = reader.request({"operation": "GOAL_SHOW", "goal_id": goal})
        assert current["goal"]["declaration"]["search"] == search
        ending = current["next_requests"]["complete"]
        submission = ending["goal_submission"]
        (cited,) = submission["references"]
        submission |= {
            "outcome": "ACHIEVED",
            "summary": "The first version was measured.",
            "criteria": [
                {"criterion_id": "find", "answer": "MET", "evidence": [cited["reference_id"]]}
            ],
            "considered": [],
            "taught": {"nothing_new": "The first result is already known."},
        }
        turn = asking(live, None).request(ending)
        (missing,) = turn["missing"]
        assert missing["code"] == "goal.search_rests_on_required"
        assert missing["tries"] == [{"file": filename, "trial": sent["trial"]}]

        ending["goal_submission"]["rests_on"] = sent["trial"]
        form.write_text(json.dumps(ending), encoding="utf-8")
        code, closed, _ = _inprocess_cli(live.workspace, *saved_request_line(form), capsys=capsys)
        assert (code, closed["status"]) == (0, "COMPLETE"), closed
        conclusion = closed["data"]["search_conclusion"]
        assert (conclusion["rests_on"], conclusion["file"]) == (sent["trial"], filename)
        assert conclusion["version_kind"] == "named_beforehand"
        assert conclusion["meets_lead"] is False
        assert filename in conclusion["sentence"]
        saved = asking(live, None).request({"operation": "GOAL_SHOW", "goal_id": goal})
        assert saved.get("search_conclusion") == conclusion

    @pytest.mark.proves("composition.a_research_is_read_back_whole")
    def test_a_try_judged_in_another_folder_is_said_to_be_there(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """A copied folder shares its original's history and holds the scorecards of its own day:
        a try judged since, or whose scorecard is damaged, is one line that says which, a
        comparison leaves it out by name, and the others stand."""
        answers_here(monkeypatch, equal)
        kept_in = "artifacts/strategy-judge"
        tried = []
        for name in ("before", "beside", "since"):
            written(live, name, EQUAL, above=f"# {name} the copy\n")
            tried.append(finished(live, judge(live, name, **ENTRY))["scorecard"]["trial"])
            if name == "beside":
                shutil.copytree(live.session.workspace / kept_in, tmp_path / kept_in)

        listed = strategy_judge_task.read_researches(tmp_path, live.operations.goals.store)

        rows = cast("list[dict[str, Any]]", listed["researches"])
        states = {one["trial"]: one["state"] for row in rows for one in row["tries"]}
        assert [states[trial] for trial in tried] == ["completed", "completed", "unreadable"]
        loose = strategy_judge_task._one_research(tmp_path, None, None, ())["tries"]
        (line,) = (one for one in loose if one["trial"] == tried[2])
        assert line["why"] == worded("strategy_judge.scorecard_elsewhere") and "word" not in line
        assert (line["label"], line["idea"]) == ("hold the list", ENTRY["strategy_idea"])
        assert strategy_judge_task.read_compared(tried[:2], tmp_path)["status"] == "COMPARED"
        alone = strategy_judge_task.read_compared(tried[1:], tmp_path)
        assert (alone["status"], alone["trial"]) == ("REFUSED", tried[2])
        assert str(alone["failure_code"]).startswith("content_store.artifact_missing")
        beside = cast("dict[str, Any]", strategy_judge_task.read_compared(tried, tmp_path))
        assert [one["trial"] for one in beside["tries"]] == tried[:2]
        assert [one["trial"] for one in beside["lost"]] == [tried[2]]
        since = file_result(ledger()[0], tried[2])
        assert since is not None
        lost = strategy_documents.store(tmp_path).artifact_path(
            category=strategy_documents.CATEGORY, content_hash=since.scorecard, extension="json"
        )
        lost.write_bytes(b"{}")
        with full_content_proof():
            loose = strategy_judge_task._one_research(tmp_path, None, None, ())["tries"]
        (line,) = (one for one in loose if one["trial"] == tried[2])
        assert (line["state"], "word" in line) == ("damaged", False)
        assert line["why"] == worded("strategy_judge.scorecard_unreadable")

    @pytest.mark.proves("composition.a_file_is_entered_judged_and_read_back_by_one_command")
    def test_a_file_that_answers_wrongly_ends_its_try_with_what_to_change(
        self,
        live: LocalPortfolioWebSession,
    ) -> None:
        """The Task has done its work: the file did not run, and the scorecard says on which day."""
        written(live, "doubled", "    return dict.fromkeys(day.names, 1.0)\n")

        card = finished(live, judge(live, "doubled", **ENTRY))["scorecard"]
        assert card["word"] == "did not run"
        assert card["chance"] == {"given": 0.4, "not_scored": "did_not_run"}
        assert card["failed"]["code"] == "task_control.strategy_borrows"
        assert card["span"]["first"] in card["failed"]["what"]

    @pytest.mark.proves("composition.a_file_is_entered_judged_and_read_back_by_one_command")
    def test_what_is_refused_before_a_day_is_asked_counts_no_try(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The Task says why, nothing of the run is kept and its question is told of the version it
        was shown alone. Once what it lacked is there the same request is its first try, on the
        prices of its own day."""
        answers_here(monkeypatch, equal)
        goal = open_goal(live, "A price of its list is missing")
        agent = asking(live, goal)

        def version(name: str) -> tuple[dict[str, Any], dict[str, Any]]:
            asked = {"operation": "STRATEGY_JUDGE", "strategy_file": name}
            sent = agent.request(asked | ENTRY | {"strategy_label": name})
            return sent, finished(live, sent) if "task_id" in sent else sent

        def told(read: dict[str, Any]) -> tuple[int, int, int]:
            found = research(live, f"goal_id={goal}")
            return read["question_tries"]["left"], found["tried"], len(found["tries"])

        for name in ("shown", "early"):
            written(live, name, EQUAL, above=f"# {name}\n")
        version("shown")
        before = counted(ledger()[0]).files
        with monkeypatch.context() as lacking:
            lack = Mock(side_effect=ListBookRefused("AAA has no price"))
            lacking.setattr(strategy_trial, "hold_the_list", lack)
            entered, status = version("early")
        assert "strategy_judge.list_cannot_be_held" in (stopped(status) or [])
        assert counted(ledger()[0]).files == before
        assert not (live.session.workspace / f"strategies/.judging/{entered['trial']}").exists()
        _, again = version("shown")
        assert ": 1." in again["detail"] and told(again) == (11, 1, 2)

        repaired = world_reads.cutoff(utc_now())
        sent, _ = version("early")
        _, judged = version("early")
        assert sent["trial"] == judged["trial"] == entered["trial"]
        assert document(live, judged["trial"])["read_from"]["known_us"] >= repaired
        assert counted(ledger()[0]).files == before + 1
        assert ": 2." in judged["detail"] and told(judged) == (10, 2, 2)

    @pytest.mark.proves("composition.a_file_a_script_chose_is_judged_with_the_versions_it_beat")
    @pytest.mark.parametrize("begun", [False, True], ids=["this-release", "an-earlier-one"])
    def test_a_file_refused_before_a_data_update_is_judged_after_it(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch, begun: bool
    ) -> None:
        """Before any factor value is worked out nothing is entered and no try is counted. A try an
        earlier release had begun by then is begun anew. Either way the same line is judged after
        the update, on the factors of that moment, as one try."""
        answers_here(monkeypatch, equal)
        name = "begun-before" if begun else "asked-before"
        written(live, name, EQUAL, above=f"# {name}\n")
        updated_us = 0
        read = strategy_trial.strategy_days

        def by_then(*asked: Any, now_us: int, **of: Any) -> Any:
            if now_us < updated_us:  # what the update made was not known yet
                raise DataError("no values then", code="strategy_days.no_factor_values")
            return read(*asked, now_us=now_us, **of)

        monkeypatch.setattr(strategy_trial, "strategy_days", by_then)
        before = counted(ledger()[0]).files
        numbers, days = np.empty(0, np.int64), np.empty(0, "datetime64[D]")
        none = strategy_days.Builds(numbers, numbers, days, days)
        with monkeypatch.context() as earlier:
            earlier.setattr(strategy_days, "holds_rows", lambda _values: False)
            earlier.setattr(strategy_days, "builds", lambda *_a, **_of: none)
            if begun:
                earlier.setattr(strategy_trial, "require_first_day", lambda *_a, **_k: None)
            answer = judge(live, name, **ENTRY)
            if begun:
                assert "strategy_days.factors_not_built" in stopped(finished(live, answer))
        if not begun:
            assert (answer["status"], answer["failure_code"]) == (
                "REFUSED",
                "strategy_days.factors_not_built",
            )
            assert "task_id" not in answer and "trial" not in answer
        assert counted(ledger()[0]).files == before + begun

        updated_us = world_reads.cutoff(utc_now())
        judged = finished(live, judge(live, name, **ENTRY))

        assert stopped(judged) is None
        trial = judged["scorecard"]["trial"]
        assert document(live, trial)["read_from"]["known_us"] >= updated_us
        assert counted(ledger()[0]).files == before + 1

    @pytest.mark.proves("composition.a_model_is_judged_by_the_command_that_judges_a_strategy")
    def test_a_model_that_knows_what_follows_ranks_it_without_a_fault(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Its answers here are what each name earns from the next open over five sessions, worked
        out from the opens themselves: a session early or late and the ranking is not 1; it is one
        more of the files tried, one line of its research and one row of the models' page."""
        answers_here(monkeypatch, equal)
        written(live, "before", EQUAL, above="# the file before\n")
        before = finished(live, judge(live, "before", **ENTRY))["scorecard"]
        workspace = live.session.workspace
        now_us = world_reads.cutoff(utc_now())
        sessions = closed_sessions(*sessions_held(workspace), known_us=now_us)
        place = {day: at for at, day in enumerate(sessions)}
        store = MarketDataRepository(workspace)
        ready = store.readiness.load(LIST)
        assert ready is not None and ready.active_manifest_id is not None
        held = store.load_universe_manifest(ready.active_manifest_id).listings
        listed = sorted(held, key=lambda one: one.listing_id)
        lane = {one.symbol: at for at, one in enumerate(listed)}
        listings = tuple(one.listing_id for one in listed)
        returns = open_returns(workspace, listings, sessions, known_us=now_us)

        def foresees(day: DayTable, held: object, asked: int) -> dict[str, float]:
            at = place[day.day]
            earned = np.prod(1.0 + returns[at + 2 : at + 7], axis=0) - 1.0
            return {name: float(earned[lane[name]]) for name in day.names}

        monkeypatch.setattr(model_trial, "model_child", lambda *_: Child(foresees))
        written_model(live, "foresight", "    return day.ranks.iloc[:, 0]\n")
        goal = open_goal(live, title="What a model is worth")
        asked = {
            "operation": "STRATEGY_JUDGE",
            "strategy_file": "foresight",
        }

        status = finished(live, asking(live, goal).request(asked | ENTRY))
        assert stopped(status) is None
        card = status["scorecard"]
        (line,) = research(live, f"goal_id={goal}")["tries"]

        assert card["ranking"] == {"mean": pytest.approx(1.0)}
        assert (card["kind"], card["ahead"], card["word"]) == ("model", 5, before["word"])
        assert card["files_tried"]["when_judged"] == before["files_tried"]["now"] + 1
        assert (card["chance"], card["days_asked_again"]) == (before["chance"], 64)
        last, through = (date.fromisoformat(card["span"][at]) for at in ("last", "prices_through"))
        assert place[through] - place[last] == 6
        assert card["days_left_out"] == {"too_few_names": 0, "no_order": 0}
        measure = {"metric": "ic_mean", "value": pytest.approx(1.0), "horizon_sessions": 5}
        assert (line["kind"], line["measure"], line["lately"]) == ("model", measure, line["lately"])
        opened = _json(live, f"/api/workbench/try?trial={card['trial']}")
        assert opened == {
            "status": "TRY",
            "trial": card["trial"],
            "since_written": card["since_written"],
        }
        beside = f"/api/workbench/compare?trial={before['trial']}&trial={card['trial']}"
        assert _json(live, beside)["failure_code"] == "experience.trial_unknown"  # it holds no book
        models = _json(live, "/api/workbench/models?language=en")["models"]
        assert [(one["trial"], one["goal"], one["name"]) for one in models] == [
            (card["trial"], goal, "foresight")
        ]
        assert (models[0]["ic"], models[0]["standing"]) == (pytest.approx(1.0), "short")
        assert judge(live, "foresight", file_kind="model") == card
        assert not (workspace / "models/.judging" / card["trial"]).exists()

    @pytest.mark.proves("composition.a_model_is_judged_by_the_command_that_judges_a_strategy")
    def test_only_the_kind_asked_for_is_judged_and_a_models_fault_ends_its_try(
        self, live: LocalPortfolioWebSession
    ) -> None:
        """An ambiguous name enters nothing. The explicit model path judges just that file."""
        written(live, "one-strategy", EQUAL)
        written(live, "stray", EQUAL)
        written_model(live, "stray", '    return {"NOT-LISTED": 1.0}\n')
        written_model(live, "one-model", "    return day.ranks.iloc[:, 0]\n")
        before = counted(ledger()[0]).files

        refused = [
            judge(live, name, **ENTRY, **kind)["failure_code"]
            for name, kind in (
                ("strategies/one-model.py", {}),
                ("one-strategy", {"file_kind": "model"}),
            )
        ]
        ambiguous = judge(live, "stray", **ENTRY)
        entered = counted(ledger()[0]).files
        card = finished(live, judge(live, "models/stray.py", **ENTRY))["scorecard"]

        assert refused == ["strategy_check.file_absent", "model_check.file_absent"]
        assert ambiguous["failure_code"] == "strategy_judge.file_ambiguous"
        assert ambiguous["files"] == ["strategies/stray.py", "models/stray.py"]
        assert entered == before
        assert (card["kind"], card["word"]) == ("model", "did not run")
        assert "NOT-LISTED" in card["failed"]["what"] and card["failed"]["change"]

    @pytest.mark.proves("composition.a_file_is_entered_judged_and_read_back_by_one_command")
    @pytest.mark.parametrize("start", ["hold-the-list", "momentum"])
    def test_a_file_to_start_from_is_judged_as_it_was_written(
        self, live: LocalPortfolioWebSession, start: str
    ) -> None:
        """The guide's three steps in their order, with nothing edited between them: each file is
        written, passes its check, here in this process, and is judged in its own. The third, which
        learns, needs five years of days before its first: another file learns below."""
        workspace = live.session.workspace
        factors = workspace_feature_catalog(workspace).factor_ids

        strategy_authoring.new_strategy(workspace, start, dict.fromkeys(factors, ""), start=start)
        checked = strategy_authoring.check_strategy(workspace, start, factors, child=Here)
        card = finished(live, judge(live, start, **ENTRY))["scorecard"]

        assert checked["status"] == "PASSED"
        assert "failed" not in card and card["file"] == checked["hash"]
        assert card["span"]["last"] < card["span"]["prices_through"] == card["kept_shut"]["after"]

    @pytest.mark.proves("composition.a_file_is_entered_judged_and_read_back_by_one_command")
    @pytest.mark.parametrize(
        ("code", "detail"),
        [
            pytest.param(NO_ROOM, "no file at {}", id="no-memory-free"),
            pytest.param(UNHELD, "no file at {}", id="memory-not-held"),
            pytest.param(ENDED, "it ended at its start, and again there", id="ended-twice"),
        ],
    )
    def test_a_computer_that_cannot_run_the_file_leaves_its_try_open(
        self,
        live: LocalPortfolioWebSession,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        code: str,
        detail: str,
    ) -> None:
        """Refused before the file is given to its process: the Task says why and there is no
        scorecard. The same command judges it once the computer can. Only where a process ended
        is told beside the code: any other refusal's text may be the file's own, with a path."""

        def unfit(*_: object) -> Child:
            raise StrategyRefused(code, detail.format(tmp_path / "their-own.csv"))

        name = code.rpartition("_")[2]
        written(live, name, EQUAL + f"    # {name}\n")
        monkeypatch.setattr(strategy_trial, "FileRun", partial(FileRun, child=unfit))
        first = judge(live, name, **ENTRY)
        refused = finished(live, first)
        answers_here(monkeypatch, equal)
        again = judge(live, name)

        assert (refused["lifecycle"], "scorecard" in refused) == ("BLOCKED", False)
        assert refused["failure_code"] == code
        told = refused.get("failure_cause") or {}
        assert told.get("detail") == (detail if code == ENDED else None)
        assert code == ENDED or "their-own" not in json.dumps([refused, again])
        assert again["trial"] == first["trial"]
        assert "failed" not in finished(live, again)["scorecard"]

    @pytest.mark.proves("composition.a_judged_run_goes_on_to_the_last_session")
    def test_a_judged_run_goes_on_through_the_days_it_was_kept_from(
        self, live: LocalPortfolioWebSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """From the book sealed with its scorecard it goes on to the last session held, and ends
        with the book of the same file judged with no day shut. Its kept answers are of the
        factors it names, so a start after those have changed asks every day again."""
        workspace = live.session.workspace
        answers_here(monkeypatch, picked)
        written(live, "shut", EQUAL)
        written(live, "whole", EQUAL)
        judged = sealed(live, "shut")
        monkeypatch.setattr(strategy_trial, "open_until", lambda held: held)
        whole = LastBook.read(sealed(live, "whole")["last_book"])
        last = LastBook.read(judged["last_book"])

        gone_on = strategy_trial.go_on_to_now(
            workspace,
            workspace_feature_catalog(workspace),
            kept(workspace / STRATEGY.checked, judged["file"], STRATEGY),
            last,
            tmp_path,
            now_us=world_reads.cutoff(utc_now()),
            lived={},
        )

        assert gone_on is not None
        gone, read_from = gone_on
        begun = json.loads((tmp_path / "answers.jsonl").read_bytes().splitlines()[0])
        assert read_from == {
            "known_us": begun["known_us"],
            "market": read_from["market"],
            **{made: begun["run"][made] for made in ("definitions", "code")},
        }
        assert last.session < gone.last.session == whole.session
        assert gone.last.days == whole.days == last.days + len(gone.path.gross_simple_returns)
        assert gone.last.symbols == whole.symbols
        assert gone.last.cash == pytest.approx(whole.cash)
        for part, alone in zip(gone.last.names, whole.names, strict=True):
            assert part == pytest.approx(alone)

    @pytest.mark.proves("composition.a_file_that_learns_is_judged_as_one_try")
    def test_a_file_that_learns_is_one_try_and_learns_on_the_same_bytes(
        self, live: LocalPortfolioWebSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Judged with a fit every four months, it adds one file to those tried and says how often
        it learned. Taken on past its shut days, or asked on a live one, it learns the same bytes.
        """
        # Asked in this process: that two of a file's own learn the same is `test_strategy_child`'s.
        monkeypatch.setattr(strategy_trial, "FileRun", partial(FileRun, child=InThisProcess))
        monkeypatch.setattr(strategy_trial, "StrategyChild", InThisProcess)
        monkeypatch.setattr(strategy_trial, "open_until", lambda held: held - timedelta(days=60))
        workspace = live.session.workspace
        written(live, "learns", BEST, above=LEARNER)
        judged = sealed(live, "learns")
        card = judge(live, "learns")
        before = Learned.read(strategy_documents.read(workspace, judged["learned"]["in_use"]))

        strategy = kept(workspace / STRATEGY.checked, judged["file"], STRATEGY)
        catalog, now_us = workspace_feature_catalog(workspace), world_reads.cutoff(utc_now())
        last = LastBook.read(judged["last_book"])
        gone_on = strategy_trial.go_on_to_now(
            *(workspace, catalog, strategy, last, tmp_path),
            now_us=now_us,
            lived={},
            learned=before,
        )
        assert gone_on is not None
        gone, _ = gone_on
        assert gone.learned is not None
        live_day = strategy_trial.learn_by(
            *(workspace, catalog, strategy, before, gone.learned.due, tmp_path),
            now_us=now_us,
            lived={},
        )

        fits, sessions = judged["learned"]["fits"], judged["span"]["sessions"]
        assert card["files_tried"]["now"] == card["files_tried"]["when_judged"]
        assert card["learned"]["times"] == len(fits) >= 2 and card["learned"]["failed"] == []
        assert f"It learned {len(fits)} times, the last on {fits[-1]['due']}." in card["in_words"]
        days, made = ({"as_they_stood": 0, "from_history": n} for n in (sessions, len(fits)))
        assert (card["days_read"], card["fits_read"]) == (days, made)
        assert fits[0]["due"] == judged["span"]["first"] and before.fit.document() == fits[-1]
        assert len({fit["model"] for fit in fits}) == len(fits)
        assert last.session < gone.learned.fit.due <= gone.last.session
        assert live_day.learned() == gone.learned and len(live_day.made) == 1


@pytest.fixture
def own(
    served: Callable[[str], LocalPortfolioWebSession],
) -> Iterator[LocalPortfolioWebSession]:
    """A Host on a workspace of the test's own."""
    service = served("own")
    service.start()
    try:
        yield service
    finally:
        service.stop()


def until_the_stop(day: DayTable, held: Mapping[str, float], asked: int) -> dict[str, float]:
    """The same for nine days. The tenth has no answer: it waits for the Host's stop, which ends
    the run there on a machine of any speed."""
    if asked > 9:
        waits.wait_until(lambda _: stop_requested(), timeout=60, what="the Host's stop")
        checkpoint()
    return equal(day, held, asked)


def as_left_alone(whole: Mapping[str, Any]) -> dict[str, Any]:
    """A scorecard's document less what is a run's own: its file and the moment it began."""
    return {**whole, "file": None, "read_from": whole["read_from"] | {"known_us": None}}


def as_judged_next(alone: Mapping[str, Any]) -> dict[str, Any]:
    """The document of a file that answers the same and has its verdict after `alone`, stopped on
    its way or not: nothing of its own, and all of its lead shown by that one."""
    first = alone["before_it"]
    assert (first["judged"], first["shown_by"]) == (0, [])
    led = pytest.approx(first["yearly"])
    shown = {"trial": ANY, "name": ENTRY["strategy_label"], "yearly": led}
    before = {"yearly": 0.0, "error": 0.0, "judged": 1, "against": 1, "shown_by": [shown]}
    return as_left_alone(alone) | {"before_it": before}


def learned(workspace: Path, inside: date) -> None:
    """The workspace holds one more session, and another close on a session of the span."""
    store = MarketDataRepository(workspace)
    ready = store.readiness.load(LIST)
    assert ready is not None and ready.active_manifest_id is not None
    manifest = store.load_universe_manifest(ready.active_manifest_id)
    _, through = sessions_held(workspace)
    listing = manifest.listings[0].listing_id
    held = store.raw_market([listing], first=inside, through=through).bars[listing].to_pylist()
    prices = ("session_date", "open", "high", "low", "close", "volume")
    corrected, newest = (
        RawDailyBar(listing, manifest.profile.provider, *(bar[name] for name in prices))
        for bar in (held[0], held[-1])
    )
    later = replace(newest, session_date=through + timedelta(days=7 - through.weekday()))
    bars = (replace(corrected, close=corrected.low), later)
    store.apply_validated_batch(
        manifest,
        SanitizedBatch(manifest.profile.provider, bars, ()),
        ingestion_id="learned",
        observed_at=utc_now(),
    )
    assert sessions_held(workspace)[1] == later.session_date


@pytest.mark.proves("composition.a_stopped_judgement_goes_on_under_its_own_try")
@pytest.mark.parametrize("words", [{}, ENTRY], ids=["alone", "with-its-idea"])
def test_a_cancelled_judgement_goes_on_where_it_stood(
    own: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch, words: dict[str, Any]
) -> None:
    """A cancelled judgement leaves its try open. Though another session and a corrected price are
    in since, and earlier years that cannot be judged, the command, alone or with its idea, goes on
    from the kept answers at the moment they began, to the scorecard of the file left alone."""
    read, moments = strategy_trial.strategy_days, set[int]()

    def reads(*args: Any, now_us: int, **known: Any) -> Any:
        moments.add(now_us)
        return read(*args, now_us=now_us, **known)

    monkeypatch.setattr(strategy_trial, "strategy_days", reads)
    written(own, "alone", EQUAL)
    written(own, "stopped", SLOWLY, above="import time\n")

    first = judge(own, "stopped", **ENTRY)
    answers = answered(own, first)
    cancel = {"task_id": first["task_id"]}
    _json(own, "/api/cancel", method="POST", payload=cancel)
    cancelled = finished(own, first)
    begun, days = began(answers), len(answers.read_bytes().splitlines()) - 1
    asked = answers_here(monkeypatch, equal)
    alone = sealed(own, "alone")
    learned(own.session.workspace, date.fromisoformat(alone["span"]["last"]))
    asked.clear()
    moments.clear()

    def refuses(*_: Any, **__: Any) -> Any:
        raise DataError("a factor lacks the earlier years", code="strategy_judge.list_not_prepared")

    with monkeypatch.context() as since:
        since.setattr(strategy_trial, "judged_span", refuses)
        again = judge(own, "stopped", **words)
    status = finished(own, again)
    whole = document(own, first["trial"])

    assert (cancelled["lifecycle"], "scorecard" in cancelled) == ("CANCELLED", False)
    assert again["trial"] == first["trial"] and again["task_id"] != first["task_id"]
    assert stopped(status) is None
    assert whole["read_from"]["known_us"] == begun and moments == {begun}
    assert len(asked[0].asked) == alone["span"]["sessions"] - days, "it went on, and did not begin"
    assert as_left_alone(whole) == as_judged_next(alone)


@pytest.mark.proves("composition.a_stopped_judgement_goes_on_under_its_own_try")
def test_a_judgement_whose_process_is_ended_goes_on_by_itself(
    own: LocalPortfolioWebSession,
) -> None:
    """Someone ends the file's process in the middle. Nobody asks again: the same Task starts it
    once more, asks no answered day again, and ends in the scorecard of a run left alone."""
    written(own, "alone", EQUAL)
    alone = sealed(own, "alone")
    written(own, "ended", SLOWLY, above="import time\n")
    admitted = judge(own, "ended", **ENTRY)
    answers = answered(own, admitted)
    (process,) = (
        one
        for one in psutil.Process().children(recursive=True)
        if any("strategy_guard" in part for part in one.cmdline())
    )
    process.kill()
    days = len(answers.read_bytes().splitlines()) - 1
    status = finished(own, admitted)

    assert 0 < days < alone["span"]["sessions"]
    assert stopped(status) is None
    assert as_left_alone(document(own, admitted["trial"])) == as_judged_next(alone)


@pytest.mark.proves("composition.a_stopped_judgement_goes_on_under_its_own_try")
def test_a_host_started_again_goes_on_with_the_judgement_it_was_stopped_in(
    own: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The workspace learns more and the Host ends, both in the middle. The next Host resumes the
    Task by itself, under the same try and from the answers that were kept, and it ends in the
    scorecard of a file that answers the same and was left alone."""
    workspace = own.session.workspace
    written(own, "unstopped", EQUAL)
    written(own, "restarted", EQUAL)
    answers_here(monkeypatch, equal)
    alone = sealed(own, "unstopped")
    answers_here(monkeypatch, until_the_stop)
    admitted = judge(own, "restarted", **ENTRY)
    answers = answered(own, admitted)
    learned(workspace, date.fromisoformat(alone["span"]["last"]))
    own.stop()
    begun, days = began(answers), len(answers.read_bytes().splitlines()) - 1

    asked = answers_here(monkeypatch, equal)
    second = data_update_session(workspace, own.workspace_manifest)
    second.start()
    try:
        status = finished(second, admitted)
        whole = document(second, admitted["trial"])
    finally:
        second.stop()

    assert second.resumed_task_ids == (UUID(admitted["task_id"]),)
    assert stopped(status) is None
    assert whole["read_from"]["known_us"] == begun
    assert len(asked[0].asked) == alone["span"]["sessions"] - days, "it went on, and did not begin"
    assert as_left_alone(whole) == as_judged_next(alone)


@pytest.mark.proves("composition.a_stopped_judgement_goes_on_under_its_own_try")
@pytest.mark.parametrize(
    "code",
    ["feature.past_row_unavailable", "strategy_days.sector_not_kept"],
    ids=["a-factor", "a-sector"],
)
def test_a_stopped_run_waits_for_the_moment_it_began_at(
    own: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    """While the store cannot give a value back as it stood then, the Task is blocked by that name,
    nothing is read at a later moment, and the try keeps its answers. Once it can, the run goes on
    from them."""

    def stops(day: DayTable, held: Mapping[str, float], asked: int) -> dict[str, float]:
        if asked > 9:
            raise StrategyRefused(NO_ROOM, "not now")
        return equal(day, held, asked)

    read, moments = strategy_trial.strategy_days, set[int]()
    written(own, "moved", EQUAL + f"    # {code}\n")
    answers_here(monkeypatch, stops)
    first = judge(own, "moved", **ENTRY)
    finished(own, first)
    answers = answered(own, first)
    begun, kept_answers = began(answers), answers.read_bytes()

    def moved(*args: Any, now_us: int, **known: Any) -> Any:
        moments.add(now_us)
        raise DataError("moved since", code=code)

    monkeypatch.setattr(strategy_trial, "strategy_days", moved)
    asked = answers_here(monkeypatch, equal)
    blocked = finished(own, judge(own, "moved"))
    waited = answers.read_bytes()
    monkeypatch.setattr(strategy_trial, "strategy_days", read)
    whole = finished(own, judge(own, "moved"))["scorecard"]

    assert (stopped(blocked) or [])[:2] == ["BLOCKED", code]
    assert moments == {begun} and waited == kept_answers
    assert (whole["trial"], whole["read_from"]["known_us"]) == (first["trial"], begun)
    days = len(kept_answers.splitlines()) - 1
    assert len(asked[-2].asked) == whole["span"]["sessions"] - days, "it went on from its answers"


@pytest.mark.proves("composition.a_judged_run_goes_on_to_the_last_session")
def test_the_prices_kept_from_a_file_are_opened_once_and_its_scorecard_says_when(
    live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It runs on once, at its own moment and on the factors it was judged on; asked for again it
    is read back as it ended, for another version of its list it runs anew, and one mark says
    when they were first shown."""
    ran = answers_here(monkeypatch, equal)
    written(live, "opened", EQUAL)
    card = finished(live, judge(live, "opened", **ENTRY))["scorecard"]
    assert "opened" not in card["kept_shut"]
    log, workspace = ledger()
    standing = file_result(log, card["trial"])
    assert standing is not None
    assert card["kept_shut"]["reading"] == "READING_UNAVAILABLE"
    through = card["kept_shut"]["through"]
    occurred = int(live.operations.dispatcher.clock().timestamp() * 1_000_000)
    sequence = log.record(
        "host.request",
        attrs={
            "operation": "DATA_ASK",
            "call_inputs": json.dumps(
                {"values": {"sql": f"SELECT day FROM price WHERE day = DATE '{through}'"}}
            ),
        },
        phase="completed",
        workspace=workspace,
        trace=uuid4().hex,
        span=uuid4().hex[:16],
        occurred_us=occurred,
        started_us=occurred,
    )
    [(record_id,)] = log.read("SELECT event_id FROM event WHERE seq = ?", (sequence,))
    after_read = judge(live, "opened")
    assert after_read["kept_shut"]["reading"] == "COULD_HAVE_READ"
    assert after_read["kept_shut"]["record_id"] == record_id
    assert after_read.get("word_today") == card.get("word_today")
    assert "opened" not in after_read["kept_shut"]
    judging, judged_with = live.operations.judge_task, len(ran)
    named, changed = fixture_digest("its-list"), fixture_digest("its-list-changed")
    first, once = judging.open_the_year(card["trial"], standing.scorecard, named)
    opened_with = len(ran)
    assert opened_with > judged_with and once["sessions"] > 20
    judged_on, read_from = document(live, card["trial"])["read_from"], once["read_from"]
    assert read_from["known_us"] > judged_on["known_us"]
    assert [read_from[made] for made in ("definitions", "code")] == [
        judged_on[made] for made in ("definitions", "code")
    ]
    assert judging.open_the_year(card["trial"], standing.scorecard, named) == (first, once)
    assert len(ran) == opened_with, "no day of it is asked again"
    other, anew = judging.open_the_year(card["trial"], standing.scorecard, changed)
    assert len(ran) > opened_with and other != first
    assert (once["list_revision"], anew["list_revision"]) == (named, changed)
    marks = log.read(
        "SELECT count(*) FROM event WHERE type = 'strategy_file.year_opened' AND subject_id = ?",
        (card["trial"],),
    )
    assert marks[0][0] == 1
    assert judge(live, "opened")["kept_shut"]["opened"] >= card["kept_shut"]["through"]


@pytest.mark.proves("composition.a_file_is_entered_judged_and_read_back_by_one_command")
@pytest.mark.parametrize(
    ("zone", "entered", "told"),
    [
        pytest.param("America/New_York", "2026-12-30T20:00-05:00", "2026-12-30", id="evening"),
        pytest.param("America/New_York", "2026-12-30T11:00-05:00", "2026-12-30", id="that-day"),
        pytest.param("Asia/Shanghai", "2026-12-31T08:00+08:00", "2026-12-31", id="shanghai"),
    ],
)
def test_a_files_first_day_is_the_persons_and_its_sessions_the_exchanges(
    monkeypatch: pytest.MonkeyPatch, zone: str, entered: str, told: str
) -> None:
    """Asked after New York's close of 12-31: that session counts and the 30th's never does."""
    own = strategy_judge_task
    monkeypatch.setattr(own, "own_day", lambda at: at.astimezone(ZoneInfo(zone)).date())
    monkeypatch.setattr(own, "ledger", lambda: (None, "workspace"))
    monkeypatch.setattr(own, "first_entered", lambda *_: datetime.fromisoformat(entered))
    monkeypatch.setattr(own, "utc_now", lambda: datetime.fromisoformat("2026-12-31T20:00-05:00"))

    for venue in (None, "XNYS"):
        since = own.days_since("blake3:a", venue=venue)
        assert since == (date.fromisoformat(told), 1, False, date(2026, 12, 30))
