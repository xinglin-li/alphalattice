"""A judged strategy file put to work by the question and the swap an installed strategy has.

integration: the Host, its question, the person's click, the start's Task, the machine's ledger and
the workspace's market are the product's own. A file that runs through is answered in this
process: that a judgement asks the file's own guarded one is `test_strategy_judge_task`'s.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest

from alphalattice.capabilities.domain_contracts.host_stop import checkpoint, stop_requested
from alphalattice.capabilities.domain_contracts.waits import wait_until
from alphalattice.control.product_host.composition import (
    data_question,
    strategy_activation,
    strategy_activation_task,
    strategy_documents,
    strategy_file_daily,
    strategy_file_start,
)
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.research_history import ResearchHistory
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceDecisionUpdate,
    ResearchWorkspaceTakeover,
    read_research_workspace_manifest,
    update_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.strategy_activation import Opening
from alphalattice.control.product_host.composition.strategy_activation_task import (
    StrategyActivationCommand,
)
from alphalattice.control.product_host.composition.strategy_file_daily import StrategyFileDays
from alphalattice.control.product_host.composition.strategy_judge_task import StrategyJudgeCommand
from alphalattice.control.product_host.research_authoring.feature_activations import (
    workspace_feature_catalog,
)
from alphalattice.control.task_control import file_list
from alphalattice.control.task_control.strategy_day import DayTable
from alphalattice.control.task_control.strategy_file import read_strategy
from alphalattice.control.workspace_runtime.network_access import NETWORK_SWITCH
from alphalattice.foundation.data_layer.history_file_results import year_shown
from alphalattice.foundation.data_layer.history_file_tries import ledger
from alphalattice.foundation.feature_engine.runtime import file_lists
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    LIST,
    sessions_held,
    workspace_manifest,
)
from alphalattice.foundation.market_data_ops.storage import coverage, world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.listing_ids import ASKED
from alphalattice.interface.local_application.cli_contract import worded
from alphalattice.interface.local_application.client import LocalResearchClient
from alphalattice.investment.portfolio_strategy_lab.application import strategy_trial
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioDecisionCheckpoint,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_book import (
    PortfolioFileCheckpoint,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_fits import Learned
from alphalattice.investment.portfolio_strategy_lab.application.strategy_run import FileRun
from alphalattice.investment.portfolio_strategy_lab.publication.portfolio_ledger import (
    PortfolioLedgerStore,
)
from alphalattice.investment.portfolio_strategy_lab.reporting import (
    strategy_watch as strategy_watch_figures,
)
from alphalattice.kernel.clock import utc_now
from tests._support.asked_persons import EARLIER_TERMS, Agent, click, starts
from tests._support.identity_fixtures import fixture_digest
from tests._support.judged_strategies import ENTRY, EQUAL, Fund, finished, judge, written
from tests._support.judged_strategies import served as served
from tests._support.started_files import (
    FRIDAY_EVENING,
    HALF,
    asked,
    deploy,
    identities_read_no_source,
    judged,
    say_yes,
    yes_to,
)
from tests.integration.composition.test_strategy_judge_task import (
    BEST,
    LEARNER,
    InThisProcess,
    answers_here,
)
from tests.integration.product_host.composition.test_strategy_file_daily import InProcess
from tests.portfolio_strategy_lab.host_requests import _json
from tests.portfolio_strategy_lab.synthetic_numerical import build_numerical
from tests.workspace_maintenance.data_update_support import data_update_session

TEST_SOURCE = "src/alphalattice/control/product_host/composition/strategy_file_start.py"
pytestmark = pytest.mark.proves("product_host.a_judged_file_goes_to_work_by_the_same_yes")


def _answers(day: DayTable, _held: Mapping[str, float], _asked: int) -> dict[str, float]:
    """What `EQUAL` answers, for each file of these cases: they differ by their bytes."""
    return dict.fromkeys(day.names, 1 / len(day.names))


def _half(day: DayTable, _held: Mapping[str, float], _asked: int) -> dict[str, float]:
    some = list(day.names)[::2]
    return dict.fromkeys(some, 1 / len(some))


@pytest.mark.proves("product_host.only_a_first_use_starts_a_file_not_judged")
@pytest.mark.parametrize(
    ("ran", "first", "trial"),
    [
        pytest.param(("a book",), date(2026, 8, 3), "try", id="something-has-run-here"),
        pytest.param((), None, "try", id="no-first-use-is-open"),
        pytest.param((), date(2026, 8, 3), None, id="no-try-of-it-is-entered"),
    ],
)
def test_the_example_waits_for_its_judgement_but_for_a_first_uses_one_start(
    monkeypatch: pytest.MonkeyPatch, ran: tuple[str, ...], first: date | None, trial: str | None
) -> None:
    """Asked for again once anything has run, once the first use has closed, or never entered, it
    starts as any other file does: judged."""
    goal = None if first is None else Mock(declaration=Mock(target_date=first))
    host = Mock()
    host.goals.first_use.return_value = goal
    host.activations.manifest.return_value = Mock(decision_updates=ran)
    monkeypatch.setattr(strategy_file_start, "ledger", lambda: (None, []))
    monkeypatch.setattr(strategy_file_start, "newest_try", lambda *_: trial)
    with pytest.raises(ValueError, match=r"^strategy_deploy\.not_judged:strongest-twenty$"):
        strategy_file_start.example_opening(host)


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Runs answered in this process, and no first daily after a start."""
    answers_here(monkeypatch, _answers)
    monkeypatch.setattr(strategy_activation_task, "first_update", lambda *_: {})


@dataclass
class Swap:
    live: LocalPortfolioWebSession
    old: str = ""
    question: dict[str, Any] = field(default_factory=dict)
    trials: dict[str, str] = field(default_factory=dict)
    """The try of each file, by the strategy it runs as."""

    def stopped_before(self, owner: Any, step: str, *, first: bool) -> list[str]:
        """What runs, once the Host has stopped before a step of the yes or, after an earlier
        stop, of the start the next Host goes on with."""
        with pytest.MonkeyPatch.context() as cut:
            reached = _cut(cut, owner, step)
            if first:
                click(self.live, self.question, yes_to(self.question))
            else:
                self.live = _served_again(self.live.workspace)
            assert reached.wait(120), step
            running = _running(self.live.workspace)
            shown = _json(self.live, "/api/workbench/strategies")["strategies"]
            at_work = [one["key"] for one in shown if one["state"] == "in_use"]
            assert at_work == [self.trials[name] for name in running], step
            assert not [one for one in shown if one["state"] == "stopped"], "none has stopped yet"
            self.live.stop()
        return running


@pytest.fixture
def swap(
    quick: None, served: Callable[[str], LocalPortfolioWebSession], monkeypatch: pytest.MonkeyPatch
) -> Iterator[Swap]:
    """One file at work and the question about another, on a Host of the test's own."""
    monkeypatch.delenv(NETWORK_SWITCH, raising=False)
    live = served("cut")
    live.clock = lambda: FRIDAY_EVENING
    live.start()
    on = Swap(live)
    try:
        judged(live, "equal", EQUAL)
        judged(live, "half", HALF)
        first = asked(live, "equal")
        on.old = say_yes(live, first)["activation_result"]["strategy_package_id"]
        on.question = asked(live, "half")
        files = [question["terms"]["file"] for question in (first, on.question)]
        on.trials = {file["runs_as"]: file["trial"] for file in files}
        yield on
    finally:
        on.live.stop()


def test_a_swap_cut_before_its_one_write_leaves_the_old_strategy_running(swap: Swap) -> None:
    """Before the kept prices are opened, before the new one's book is kept and before the one
    write: each next Host goes on with the same start by itself, as far as the next stop. The
    prices are run through once, and every later Host reads what they came to then."""
    steps = [
        (StrategyJudgeCommand, "open_the_year"),
        (PortfolioLedgerStore, "publish_decision_checkpoint"),
        (strategy_activation, "update_research_workspace_manifest"),
    ]
    with pytest.MonkeyPatch.context() as counted:
        ran = Mock(wraps=strategy_trial.go_on_to_now)
        counted.setattr(strategy_trial, "go_on_to_now", ran)
        for number, (owner, step) in enumerate(steps):
            assert swap.stopped_before(owner, step, first=number == 0) == [swap.old], step
        live = swap.live = _served_again(swap.live.workspace)
        live.dispatcher.drain_for_tests(timeout=300)
    assert ran.call_count == 1
    new = swap.question["terms"]["file"]
    assert _running(live.workspace) == [new["runs_as"]]
    owner = live.operations.activations
    assert owner is not None
    [row] = [v for v in owner.manifest().decision_updates or () if v.closes_after is None]
    book = owner.ledger.load_running_book(row.checkpoint_hash)
    assert isinstance(book, PortfolioFileCheckpoint)
    through = date.fromisoformat(new["year"][1])
    agreed = new["trial"], through, new["list_revision"]
    assert book.opening_hash == year_shown(ledger()[0], *agreed)


def test_a_swap_cut_after_its_one_write_ends_with_the_whole_answer(swap: Swap) -> None:
    """The new strategy runs from the write on. The next Host ends the start, and its answer still
    says what was replaced and what the opened prices came to."""
    new = swap.question["terms"]["file"]["runs_as"]
    assert swap.stopped_before(StrategyActivationCommand, "_store", first=True) == [new]
    live = swap.live = _served_again(swap.live.workspace)
    live.dispatcher.drain_for_tests(timeout=300)
    ended = live.operations.status(starts(live)[-1].task_id, wait_seconds=0.0)
    assert ended["lifecycle"] == "SUCCEEDED", ended
    answer = ended["activation_result"]
    assert (answer["strategy_package_id"], answer["replaced"]) == (new, [swap.old])
    assert answer["kept_shut"]["last"] == "2026-07-29"
    assert _running(live.workspace) == [new]


def _served_again(workspace: Path) -> LocalPortfolioWebSession:
    live = data_update_session(workspace, read_research_workspace_manifest(workspace))
    live.clock = lambda: FRIDAY_EVENING
    live.start()
    return live


def _cut(patch: pytest.MonkeyPatch, owner: Any, step: str) -> Event:
    """Hold a start before `step` until its Host stops, and say when it got there."""
    reached = Event()

    def held(*_args: Any, **_named: Any) -> None:
        reached.set()
        wait_until(lambda _: stop_requested(), timeout=120, what=f"the Host's stop at {step}")
        checkpoint()

    patch.setattr(owner, step, held)
    return reached


def _running(workspace: Path) -> list[str]:
    """The strategies that decide the next session, by the manifest as it stands on disk."""
    rows = read_research_workspace_manifest(workspace).decision_updates or ()
    return [row.strategy_package_id for row in rows if row.closes_after is None]


def _the_pages_read_its_day(
    live: LocalPortfolioWebSession, trial: str, day: str, state: str = "in_use"
) -> None:
    """Every page that shows a day knows the file by its try and its own name, and none asks for a
    model behind it."""
    listed = _json(live, "/api/workbench/strategies")["strategies"]
    [strategy] = [one for one in listed if one["key"] == trial]
    assert strategy["state"] == state
    tried = _json(live, f"/api/workbench/try?trial={trial}")
    assert strategy["since_written"] == tried["since_written"], "as its try says it"
    today = _json(live, f"/api/workbench/today?book={trial}")
    runs = state == "in_use"
    assert (today["status"], today["date"], today["running"]) == ("TODAY", day, runs)
    assert (today["book_task_id"], today["strategy"]) == (trial, strategy["name"])
    assert today["file"] is strategy["file"] is True
    held = _json(live, f"/api/workbench/companies?book={trial}")
    assert held["date"] == day and any(row["now"] > 0 for row in held["rows"])
    told = {row["ticker"]: row["sector"] for row in held["rows"]}
    assert any(told.values()), "the industries the file was told"
    assert {row["ticker"]: row["sector"] for row in today["holdings"]} == told
    update = today["selector"]["update_task_id"]
    ran = _json(live, f"/api/workbench/history?day={update}")["days"][update]
    assert (ran["book"], ran["file"], ran["unreadable"]) == (trial, True, None)
    assert _json(live, "/api/research-update/automation").get("status") != "REFUSED"


@pytest.fixture(scope="class")
def live(
    served: Callable[[str], LocalPortfolioWebSession],
) -> Iterator[LocalPortfolioWebSession]:
    """The Host of `TestOnOneHost`, on the evening of its last prices. A Host of another case
    closes the process's one history when it stops, so none stands beside it."""
    with pytest.MonkeyPatch.context() as setting:
        setting.delenv(NETWORK_SWITCH, raising=False)
        service = served("deployed")
        service.clock = lambda: FRIDAY_EVENING
        service.start()
        try:
            yield service
        finally:
            service.stop()


class TestOnOneHost:
    @pytest.mark.usefixtures("quick")
    def test_a_yes_refused_once_the_kept_prices_are_open_leaves_nothing_running(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The question says the prices kept shut open once, the next one says since when they
        have been open, and one about a version changed from it that the year was looked at."""
        owner = live.operations.activations
        assert owner is not None
        card = judged(live, "refused", EQUAL)
        first = asked(live, "refused")
        for fact in (card["span"]["last"], "too short to tell", "opens, once", "nothing stops"):
            assert fact in first["words"], first["words"]
        assert first["terms"]["version"] == card["file"]
        before = owner.manifest().decision_updates
        with monkeypatch.context() as halfway:
            refusal = ValueError("strategy_activation.configuration_changed")
            halfway.setattr(owner.ledger, "publish_decision_checkpoint", Mock(side_effect=refusal))
            refused = say_yes(live, first)
        assert refused["failure_code"] == "strategy_activation.configuration_changed", refused
        assert owner.running() == () and owner.manifest().decision_updates == before
        again = asked(live, "strategies/refused.py")
        assert "have been open since" in again["words"] and "opens, once" not in again["words"]
        written(live, "after-it", EQUAL, "after = 1\n")
        changed = {"changed_from": "refused", "strategy_change": "nothing it holds"}
        later = finished(live, judge(live, "after-it", **ENTRY, **changed))["scorecard"]
        assert later["kept_shut"]["seen"] and "opened" not in later["kept_shut"]
        seen = asked(live, "after-it")
        assert "opens, once" in seen["words"] and "was already looked at" in seen["words"]
        assert "这一年已经看过" in seen["words_zh"]
        assert "already looked at" not in again["words"]

    def test_a_judged_file_goes_to_work_and_its_first_daily_follows_the_yes(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The start shows what the prices kept shut came to, and the first daily update follows
        the yes and publishes the file's positions."""
        answers_here(monkeypatch, _answers)
        identities_read_no_source(monkeypatch)
        monkeypatch.setattr(strategy_file_daily, "StrategyChild", InProcess)
        # The store dates what it learned by this machine's clock, so the file is asked by it too.
        monkeypatch.setattr(StrategyFileDays, "known_us", lambda *_: world_reads.cutoff(utc_now()))
        owner = live.operations.activations
        assert owner is not None
        card = judged(live, "equal", EQUAL)
        question = asked(live, "equal")
        started = say_yes(live, question)["activation_result"]
        shown = started["kept_shut"]
        assert (started["status"], shown["last"]) == ("ACTIVATED", "2026-07-29")
        assert (
            shown["first"] > card["span"]["last"]
            and f"{shown['list']:+.1%}" in shown["in_words"]["en"]
        )
        equal = started["strategy_package_id"]
        assert owner.running() == (equal,)
        daily = live.operations.status(UUID(started["update"]["run"]["task_id"]), wait_seconds=0.0)
        assert daily["lifecycle"] == "SUCCEEDED", daily
        updates = live.operations.research_updates
        assert updates is not None
        published = updates.readback(UUID(daily["task_id"]))
        assert published["strategy_package_id"] == equal
        decided = published["publication"]["pending_proposal"]
        assert decided["schedule"]["entry_session"] == question["terms"]["enters_on"]
        assert sum(weight > 0 for weight in decided["estimated_weights"]) > 1
        _the_pages_read_its_day(live, card["trial"], decided["schedule"]["entry_session"])
        folder = live.session.workspace / "strategies"
        (folder / "copied.py").write_bytes((folder / "equal.py").read_bytes())
        for same in ("equal", "copied"):
            own = deploy(live, same)
            assert own["failure_code"] == "strategy_activation.already_active", own
        owner.deactivate()
        assert owner.running() == ()
        day = decided["schedule"]["entry_session"]
        _the_pages_read_its_day(live, card["trial"], day, "stopped")

    def test_a_file_is_watched_from_its_yes_by_the_days_it_was_judged_on_and_those_it_opened(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """What the start keeps is what the watch reads: the promise stands once the yes has ended,
        and the first day that counts is told beside the file's own list over the same holding."""
        answers_here(monkeypatch, _half)
        monkeypatch.setattr(strategy_activation_task, "first_update", lambda *_: {})
        # The workspace holds two years, a few days short of a promise's own year of history.
        monkeypatch.setattr(strategy_watch_figures, "A_YEAR", 200)
        owner = live.operations.activations
        assert owner is not None
        card = judged(live, "watched", HALF)
        started = say_yes(live, asked(live, "watched"))["activation_result"]
        named = started["strategy_package_id"]
        (row,) = (
            one
            for one in owner.manifest().decision_updates or ()
            if one.strategy_package_id == named
        )
        book = owner.ledger.load_running_book(row.checkpoint_hash)
        sealed = owner.ledger.strategy_promise(book.history_hash)
        assert sealed is not None
        assert (sealed.first.isoformat(), sealed.last.isoformat()) == (
            card["span"]["first"],
            started["kept_shut"]["last"],
        )
        history = card["span"]["sessions"] + started["kept_shut"]["sessions"]
        assert sealed.promise.sessions == history
        # The workspace's prices end as it starts, so the day lies on holdings they still have.
        settled = {
            "formation_session": "2026-07-28",
            "entry_session": "2026-07-29",
            "holding_end_session": "2026-07-30",
            "status": "FORWARD",
            "booked_at": "2026-07-28T21:00:00+00:00",
            "net_returns": {"5": 0.01, "10": 0.009},
        }
        record = {"records": [{"chain": book.history_hash, "days": [settled]}]}
        monkeypatch.setattr(
            ResearchHistory, "forward_record", lambda _: {"status": "AVAILABLE"} | record
        )

        watch = {"operation": "STRATEGY_WATCH", "strategy_package_id": named}
        (said,) = Agent(live).send(**watch)["strategies"]

        assert (said["state"], said["benchmark"]) == ("TOO_FEW_DAYS", "ITS_LIST_HELD"), said
        assert (
            said["days"]["counted"] == 1 and said["history"]["sessions"] == sealed.promise.sessions
        )
        opened = strategy_documents.read(live.session.workspace, book.opening_hash)["daily"]
        own = opened["list"][opened["sessions"].index("2026-07-28")]
        assert said["course"][0]["excess"] == pytest.approx(0.01 - own, abs=1e-6)
        owner.deactivate()
        assert owner.running() == ()

    @pytest.mark.usefixtures("quick")
    def test_another_file_takes_its_place_until_it_comes_back_on_its_own_book(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """While an update is under way nothing changes places. Then the one replaced closes after
        its last session, and by the same question it goes on with the book it had."""
        owner = live.operations.activations
        assert owner is not None
        judged(live, "old", EQUAL)
        old = say_yes(live, asked(live, "old"))["activation_result"]["strategy_package_id"]
        judged(live, "new", HALF)
        with monkeypatch.context() as busy:  # an update is bound to the rows as they stand
            busy.setattr(owner, "updating", lambda: UUID(int=7))
            waits = deploy(live, "new")["failure_code"]
        assert waits == f"strategy_activation.update_unfinished:{UUID(int=7)}"
        swapped = say_yes(live, asked(live, "new"))["activation_result"]
        assert swapped["replaced"] == [old] and owner.running() == (swapped["strategy_package_id"],)
        rows = {row.strategy_package_id: row for row in owner.manifest().decision_updates or ()}
        assert rows[old].closes_after == date(2026, 7, 30)

        back = asked(live, "old")
        assert back["terms"]["record"] == "GOES_ON" and back["terms"]["file"]["year"] is None
        assert "kept_shut" not in say_yes(live, back)["activation_result"]
        assert owner.running() == (old,)
        [row] = [v for v in owner.manifest().decision_updates or () if v.strategy_package_id == old]
        assert row.checkpoint_hash == rows[old].checkpoint_hash
        owner.deactivate()
        assert owner.running() == ()

    @pytest.mark.usefixtures("quick")
    @pytest.mark.parametrize("when", ["before-the-yes", "during-the-start"])
    def test_a_yes_holds_for_the_names_its_list_had(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch, when: str
    ) -> None:
        """The list takes a new version with a name less under the same name. A yes given on the one
        before starts nothing, even where it changes once the start is under way; the next question
        is about the new version, and its book opens on those names."""
        owner = live.operations.activations
        assert owner is not None
        judged(live, when, EQUAL)
        question = asked(live, when)
        store = strategy_file_start.MarketDataRepository
        read, read_version = (
            store.current_quality_filtered_research_manifest,
            store.load_universe_manifest_revision,
        )
        before = read(live.operations.data_issues.market, market_profile_id=LIST)
        assert before is not None
        after = replace(before, listings=before.listings[1:], revision_sha256=fixture_digest(when))
        versions = {one.revision_sha256: one for one in (before, after)}

        def changed() -> None:
            monkeypatch.setattr(
                store, "current_quality_filtered_research_manifest", lambda *_, **__: after
            )
            monkeypatch.setattr(
                store,
                "load_universe_manifest_revision",
                lambda own, version: versions.get(version) or read_version(own, version),
            )

        if when == "before-the-yes":
            changed()
            late = click(live, question, "approve")
            assert late["failure_code"] == "strategy_deploy.terms_changed", late
        else:
            opens = StrategyJudgeCommand.open_the_year
            with monkeypatch.context() as under_way:
                under_way.setattr(
                    StrategyJudgeCommand,
                    "open_the_year",
                    lambda *given: (opens(*given), changed())[0],
                )
                refused = say_yes(live, question)
            assert refused["failure_code"] == "strategy_deploy.terms_changed", refused
        assert owner.running() == ()

        started = say_yes(live, asked(live, when))["activation_result"]
        [row] = [v for v in owner.manifest().decision_updates or () if v.closes_after is None]
        assert row.strategy_package_id == started["strategy_package_id"]
        book = owner.ledger.load_running_book(row.checkpoint_hash)
        assert isinstance(book, PortfolioFileCheckpoint)
        assert book.source_hashes == (after.revision_sha256,)
        terms = question["terms"]["file"]
        opened = [
            year_shown(ledger()[0], terms["trial"], date.fromisoformat(terms["year"][1]), each)
            for each in (before.revision_sha256, after.revision_sha256)
        ]
        assert book.opening_hash == opened[1] != opened[0]
        assert (opened[0] is None) is (when == "before-the-yes")
        owner.deactivate()

    @pytest.mark.usefixtures("quick")
    def test_a_yes_to_a_file_changed_since_starts_nothing_and_one_starts_it_once(
        self,
        live: LocalPortfolioWebSession,
    ) -> None:
        """The file is edited, checked and judged again under an open question. The old yes is about
        bytes that are no longer the file's; the new one starts the new bytes, and sent again it
        starts nothing more."""
        owner = live.operations.activations
        assert owner is not None
        judged(live, "changed", EQUAL)
        old = asked(live, "changed")
        card = judged(live, "changed", HALF)
        late = click(live, old, "approve")
        assert late["failure_code"] == "strategy_deploy.terms_changed", late
        assert owner.running() == ()
        new = asked(live, "changed")
        assert new["terms"]["version"] == card["file"] != old["terms"]["version"]
        say_yes(live, new)
        assert owner.running() == (new["terms"]["file"]["runs_as"],)
        before = len(starts(live))
        assert click(live, new, "approve")["failure_code"] == "door.decision_not_pending"
        assert len(starts(live)) == before
        owner.deactivate()

    @pytest.mark.usefixtures("quick")
    def test_a_file_and_an_installed_strategy_change_places_with_the_schedule(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Each takes the other's place by one yes, the installed one on its own book again; the
        schedule goes with the one that runs, and both records stay."""
        owner, automation = live.operations.activations, live.operations.automation
        assert owner is not None and automation is not None
        sealed = build_numerical().checkpoint
        name, run = sealed.package.strategy_id, uuid4()
        own = PortfolioDecisionCheckpoint.create(
            **{k: getattr(sealed, k) for k in type(sealed).model_fields if k != "content_hash"}
            | {"purpose": "PERSON_ACTIVATED_FORWARD_RESEARCH"}
            | {"activated_at": FRIDAY_EVENING, "book_task_id": run}
        )
        owner.ledger.publish_decision_checkpoint(own)

        def opening(_name: str, _book: object = None, *, asked: bool = False) -> Opening:
            """What it opens with once its book is read: here, that it goes on with its own."""
            back = owner.continues(run)
            assert back == (name, rows[name].closes_after)
            decides_on, enters_on, closes_after, behind = owner.first_days(back[1])
            return Opening(
                *(run, own.package.package_hash, LIST, decides_on, enters_on, closes_after),
                *("GOES_ON", back[1], behind),
                past=(
                    "strategy_deploy.past_of_a_book",
                    {"first": "2023-01-03", "last": "2026-07-22", "earned": "+10.0%"},
                ),
            )

        monkeypatch.setattr(owner, "packages", lambda: {name: own.package})
        monkeypatch.setattr(owner, "opening", opening)
        monkeypatch.setattr(type(automation.wake), "set_next_due", lambda _wake, _due: None)
        _, manifest = update_research_workspace_manifest(
            live.workspace,
            lambda now: now.with_bindings(
                decision_updates=(
                    ResearchWorkspaceDecisionUpdate(
                        strategy_package_id=name,
                        strategy_package_hash=own.package.package_hash,
                        checkpoint_hash=own.content_hash,
                    ),
                )
            ),
            gate=owner.gate,
        )
        owner.hold(manifest)
        automation.installed = (name,)
        automation.configure(enabled=True, package_ids=(name,), chosen_by="HUMAN")

        judged(live, "scheduled", EQUAL)
        question = asked(live, "scheduled")
        file, moved = question["terms"]["file"]["runs_as"], automation.settings()
        assert question["terms"]["replaces"] == [name] and moved is not None
        assert question["terms"]["schedule"] == moved.content_hash
        assert say_yes(live, question)["activation_result"]["replaced"] == [name]
        rows = {v.strategy_package_id: v for v in owner.manifest().decision_updates or ()}
        assert owner.running() == automation.settings().package_ids == (file,)
        assert rows[name].closes_after is not None and rows[file].takeover.schedule is not None
        for enabled in (False, True):  # the person's own switch takes a file as any strategy
            automation.configure(
                enabled=enabled, package_ids=(file,) if enabled else (), chosen_by="HUMAN"
            )

        back = asked(live, name)
        assert (back["terms"]["record"], back["terms"]["replaces"]) == ("GOES_ON", [file])
        assert set(back["terms"]) == EARLIER_TERMS
        assert say_yes(live, back)["activation_result"]["replaced"] == [file]
        kept = {v.strategy_package_id: v for v in owner.manifest().decision_updates or ()}
        assert owner.running() == automation.settings().package_ids == (name,)
        assert {each: row.checkpoint_hash for each, row in kept.items()} == {
            name: own.content_hash,
            file: rows[file].checkpoint_hash,
        }
        assert kept[file].closes_after is not None
        book = owner.ledger.load_running_book(rows[file].checkpoint_hash)
        assert isinstance(book, PortfolioFileCheckpoint)
        assert book.entry == question["terms"]["file"]["trial"]
        assert owner.ledger.load_decision_checkpoint(own.content_hash) == own
        automation.configure(enabled=False, package_ids=(), chosen_by="HUMAN")
        owner.deactivate()

    @pytest.mark.usefixtures("quick")
    def test_a_file_that_learns_goes_to_work_with_what_it_had_learned(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The run through the prices kept shut makes the fits due in them, and the running book
        names what the last of them returned."""
        monkeypatch.setattr(strategy_trial, "FileRun", partial(FileRun, child=InThisProcess))
        monkeypatch.setattr(strategy_trial, "StrategyChild", InThisProcess)
        # Its two years of prices hold the past this file learns from only with fewer kept shut.
        monkeypatch.setattr(strategy_trial, "open_until", lambda held: held - timedelta(days=60))
        owner = live.operations.activations
        assert owner is not None
        card = judged(live, "learns", BEST, above=LEARNER)
        started = say_yes(live, asked(live, "learns"))["activation_result"]

        [row] = [v for v in owner.manifest().decision_updates or () if v.closes_after is None]
        assert row.strategy_package_id == started["strategy_package_id"]
        book = owner.ledger.load_running_book(row.checkpoint_hash)
        assert isinstance(book, PortfolioFileCheckpoint) and book.learned is not None
        learned = Learned.read(
            strategy_documents.read(live.session.workspace, book.learned.document)
        )
        assert (
            learned.due
            == learned.fit.due
            == book.learned.due
            > date.fromisoformat(card["span"]["last"])
        )
        owner.deactivate()

    @pytest.mark.parametrize(
        ("body", "ended", "code"),
        [
            pytest.param(EQUAL, False, "strategy_deploy.not_judged", id="no-scorecard"),
            pytest.param(
                "    return dict.fromkeys(day.names, 1.0)\n",
                True,
                "strategy_deploy.file_did_not_run",
                id="failed-its-judgement",
            ),
        ],
    )
    def test_a_file_without_a_result_is_refused_with_the_command_that_judges_it(
        self, live: LocalPortfolioWebSession, body: str, ended: bool, code: str
    ) -> None:
        name = code.rpartition(".")[2]
        if ended:
            judged(live, name, body)
        else:
            written(live, name, body)
        answer = deploy(live, name)
        assert answer["failure_code"].partition(":")[0] == code, answer
        judge_it = {"operation": "STRATEGY_JUDGE", "strategy_file": name}
        assert judge_it in answer["next_requests"].values(), answer

    @pytest.mark.usefixtures("quick")
    def test_a_file_on_a_list_of_its_own_runs_beside_one_on_the_workspaces(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Its question says what the list comes to today; the yes runs it beside what runs, with
        its own book, and its page names the list. Once the list falls short nothing is started."""
        for rule in (file_list, file_lists):
            monkeypatch.setattr(rule, "LEAST_NAMES", 3)
        owner = live.operations.activations
        assert owner is not None
        judged(live, "own", EQUAL)
        own = say_yes(live, asked(live, "own"))["activation_result"]["strategy_package_id"]
        judged(live, "largest", EQUAL, universe="largest: 4")
        told = Agent(live).send(operation="STRATEGY_JUDGE", strategy_file="largest")
        assert (
            "beside" in told["in_words"][-1] and "strategy deploy largest" in told["in_words"][-1]
        )
        question = asked(live, "largest")
        assert "largest: 4" in question["words"] and "comes to 4 companies, 4" in question["words"]
        assert "whole capital" in question["words"] and "4 家公司" in question["words_zh"]
        assert set(question["choices"]) == {f"replace_{own}", "beside", "NO"}
        assert "Running now: own." in question["words"] and own not in question["words"]
        assert question["choices"][f"replace_{own}"]["en"] == "Yes: in place of own."
        started = say_yes(live, question, "beside")["activation_result"]
        beside = started["strategy_package_id"]
        assert started["replaced"] == [] and set(owner.running()) == {own, beside}
        rows = {v.strategy_package_id: v for v in owner.manifest().decision_updates or ()}
        books = [
            owner.ledger.load_running_book(rows[name].checkpoint_hash) for name in (own, beside)
        ]
        assert [book.ranks_across for book in books] == [False, True]
        assert books[0].initial_book != books[1].initial_book
        shown = _json(live, "/api/workbench/strategies")["strategies"]
        named = {one["runs_as"]: one["against"] for one in shown if one["forward"]}
        assert "largest: 4" in named[beside] and "largest" not in named[own]
        today = _json(live, "/api/workbench/today")
        assert {row["strategy_package_id"] for row in today["at_work"]} == {own, beside}
        reason = "\u6362\u624b\u8d85\u8fc7\u7ea6\u5b9a\u4e0a\u9650"
        route = "/api/strategy/deactivate"
        unnamed = _json(live, route, method="POST", payload={"change_reason": reason})
        assert unnamed["failure_code"] == "strategy_activation.strategy_package_required", unnamed
        assert set(owner.running()) == {own, beside} == set(unnamed["strategy_package_ids"])
        assert unnamed["detail"].startswith("Several strategies are at work")
        relays = {"question": "Shall I stop it?", "words": "Yes, stop it."}
        stop = {"operation": "STRATEGY_DEACTIVATE", "strategy_package_id": beside}
        stopped = Agent(live).send(relays, **stop, change_reason=reason)
        assert (stopped["status"], stopped["stop_reason"]) == ("DEACTIVATED", reason)
        assert stopped["stop_reason_by"] == "AGENT", "the person said yes, and no reason"
        record = stopped["stop_record_id"]
        assert owner.running() == (own,)
        client = LocalResearchClient(live.workspace)
        show = {"operation": "RESEARCH_STRATEGY_READBACK", "strategy_package_id": beside}
        stopped = client.request(show)
        assert (stopped["status"], stopped["stop_reason"]) == ("INACTIVE", reason)
        assert stopped["stop_reason_by"] == "AGENT"
        assert stopped["stop_record_id"] == record
        found = client.request({"operation": "RECORD_LIST", "record_words": reason})
        assert record in {row["id"] for row in found["entries"]}
        entry = client.request({"operation": "RECORD_SHOW", "record_id": record})
        assert entry["conclusion"] == f"As your agent put it: {reason}"
        page = _json(live, "/api/workbench/strategies?language=zh")
        [card] = [row for row in page["strategies"] if row["runs_as"] == beside]
        told = {field["value"]: field["name"] for field in card["read"]}
        assert told[reason].endswith("\uff08\u7531\u667a\u80fd\u4f53\u8f6c\u8ff0\uff09")
        repeated = _json(live, route, method="POST", payload={"strategy_package_id": beside})
        assert repeated["failure_code"] == "strategy_activation.not_active"
        automation = live.operations.automation
        assert automation is not None
        daily = SimpleNamespace(
            content_hash=fixture_digest("daily"), enabled=True, package_ids=(), rows=None
        )
        monkeypatch.setattr(automation, "settings", lambda: daily)
        agent, relayed = Agent(live), {"operation": "STRATEGY_DEPLOY", "strategy_name": "largest"}
        [waits] = agent.send(**relayed)["person_questions"]
        assert "stay off the schedule" in waits["words"]
        back = {"question": None, "words": "Beside it.", "question_id": waits["question_id"]}
        both = agent.send(back, **relayed, strategy_beside=True, strategy_replaced=own)
        assert both["failure_code"] == "strategy_deploy.which_goes" and owner.running() == (own,)
        off = {"strategy_off_schedule": True}
        alone = agent.send(back, **relayed, **off, strategy_replaced=own)
        assert alone["failure_code"] == "strategy_deploy.off_schedule_beside"
        assert "task_id" in agent.send(back, **relayed, **off, strategy_beside=True)
        live.dispatcher.drain_for_tests(timeout=300)
        assert set(owner.running()) == {own, beside}, "stopped, it starts again by the same yes"
        running = client.request(show)
        assert running["status"] == "ACTIVE" and "stop_reason" not in running
        rows = {v.strategy_package_id: v for v in owner.manifest().decision_updates or ()}
        assert waits["terms"]["schedule"] == daily.content_hash
        assert rows[beside].takeover.schedule is None, "the schedule stands as it stood"
        again = owner.ledger.load_running_book(rows[beside].checkpoint_hash)
        assert (again.universe, again.ranks_across) == (books[1].universe, True)
        judged(live, "short", HALF, universe="largest: 4")
        monkeypatch.setattr(file_lists, "LEAST_NAMES", 5)
        refused = deploy(live, "short")
        assert refused["failure_code"] == "strategy_deploy.list_falls_short", refused
        assert "4 names" in refused["detail"] and set(owner.running()) == {own, beside}
        filtered = "sk-" + "a" * 24
        last = {"strategy_package_id": beside, "change_reason": filtered}
        ended = _json(live, route, method="POST", payload=last)
        assert ended["status"] == "DEACTIVATED" and ended["stop_reason_withheld"]
        notice = worded("strategy_activation.stop_reason_withheld")
        assert notice and notice in ended["detail"] and filtered not in str(ended)
        assert "stop_reason" not in ended and "stop_record_missing" not in ended
        current = client.request(show)
        assert current["status"] == "INACTIVE" and "stop_reason" not in current
        assert current["stop_record_id"] == ended["stop_record_id"] != record
        latest = client.request(
            {"operation": "RECORD_SHOW", "record_id": current["stop_record_id"]}
        )
        assert latest.get("conclusion") is None and filtered not in str(latest)
        historical = client.request({"operation": "RECORD_SHOW", "record_id": record})
        assert historical["conclusion"] == f"As your agent put it: {reason}"
        page = _json(live, "/api/workbench/strategies?language=zh")
        [card] = [row for row in page["strategies"] if row["runs_as"] == beside]
        assert all(field["value"] != reason for field in card["read"])

    @pytest.mark.usefixtures("quick")
    def test_a_file_on_a_fund_of_no_list_goes_to_work_on_its_own_prices(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Its start reads the fund where its prices stand, by one id, which its book keeps when a
        list takes the fund in later; and the day's update is told to bring them."""
        folder, owner = live.session.workspace, live.operations.activations
        assert owner is not None
        fund = Fund(folder, "AAA")
        monkeypatch.setattr(data_question, "market_provider", lambda *_: fund)
        judged(live, "fund", EQUAL.replace("1 /", "0.2 /"), universe="names: BBB, QQQ")
        file = strategy_file_start.named_file(live.operations, "fund")
        assert file is not None
        terms = strategy_file_start.file_opening(live.operations, file)
        taken = ResearchWorkspaceTakeover(
            replaced=(), closes_after=terms.closes_after, approved_at=utc_now()
        )
        start = (live.operations, file, lambda _: taken, terms.list_revision)
        started = strategy_file_start.start_file(*start)
        assert started["status"] == "ACTIVATED", started

        updates = live.operations.updates
        assert updates is not None
        book = updates.running(started["strategy_package_id"])
        [apart] = [one for one in book.ordered_listing_ids if one.startswith(ASKED)]
        assert updates.names_apart() == ("QQQ",)
        market = MarketDataRepository(folder)
        listed = coverage.tickers(market, workspace_manifest(market))
        assert {apart, listed["BBB"]} <= set(book.ordered_listing_ids)
        monkeypatch.setattr(coverage, "tickers", lambda *_: listed | {"QQQ": "of a list by now"})
        names = partial(coverage.by_ticker, ["QQQ"], market, workspace_manifest(market))
        assert names(book.ordered_listing_ids) == {"QQQ": apart} != names()
        ask = Mock()
        monkeypatch.setattr(strategy_file_daily, "ask_for_day", ask)
        day = Mock(through=sessions_held(folder)[1])
        StrategyFileDays(folder, utc_now).ask(
            *(book, Mock(pending=None), day),
            known_us=world_reads.cutoff(utc_now()),
            source="the day's",
            factors=workspace_feature_catalog(folder).binding.catalog_hash,
            last=None,
        )
        assert ask.call_args.args[1].table.names == ("BBB", "QQQ")
        observer = live.operations.observer
        assert observer is not None
        with monkeypatch.context() as unavailable:
            unavailable.setattr(observer, "returned", lambda *_: None)
            ended = _json(
                live,
                "/api/strategy/deactivate",
                method="POST",
                payload={
                    "strategy_package_id": started["strategy_package_id"],
                    "change_reason": "Funds moved",
                },
            )
        assert ended["status"] == "DEACTIVATED" and ended["stop_record_missing"]
        notice = worded("strategy_activation.stop_record_missing")
        assert notice and ended["detail"].endswith(notice)
        assert "stop_reason" not in ended and "stop_record_id" not in ended
        assert started["strategy_package_id"] not in owner.running()

    @pytest.mark.usefixtures("quick")
    def test_a_file_edited_since_its_check_is_another_strategy(
        self, live: LocalPortfolioWebSession
    ) -> None:
        """The bytes as they stand were never checked, so nothing is asked about them."""
        judged(live, "edited", EQUAL)
        path = live.session.workspace / "strategies/edited.py"
        path.write_bytes(path.read_bytes() + b"# since\n")
        assert deploy(live, "edited")["failure_code"] == "strategy_file.not_checked"
        assert read_strategy(path.read_bytes()).name == "edited"

    @pytest.mark.usefixtures("quick")
    def test_a_file_is_not_asked_about_on_prices_that_end_too_early(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Its run could not reach the last session, so the way on is the data's own update."""
        judged(live, "early", EQUAL)
        monday = datetime(2026, 8, 3, 23, tzinfo=UTC)
        monkeypatch.setattr(live.operations.activations, "clock", lambda: monday)
        answer = deploy(live, "early")
        assert answer["failure_code"] == "strategy_deploy.prices_behind", answer
        assert {"operation": "DATA_UPDATE_PLAN"} in answer["next_requests"].values()
