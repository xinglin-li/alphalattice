"""A judged strategy file through the daily update's own Task.

integration: the Task runner, the workspace's prices and factors, the data update and the
publication ledger are the product's own; only the price provider is recorded, and no model, score
or study exists here. The nightly journey asks the file in its own guarded process, over two days;
the cases that stop a day, or read a wrong answer, run the file's code in this one.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self, cast
from unittest.mock import Mock
from uuid import UUID

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.quant.sector_history import SectorHistory
from alphalattice.control.product_host.composition import (
    agent_tables,
    data_question,
    decision_advancement,
    portfolio_result_context,
    strategy_documents,
    strategy_file_daily,
    tool_calls,
)
from alphalattice.control.product_host.composition import (
    committee_materials as materials,
)
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.day_facts import day_ranks, told_industries
from alphalattice.control.product_host.composition.portfolio_operations_installs import (
    PortfolioOperationsInstalls,
)
from alphalattice.control.product_host.composition.portfolio_result_context import (
    dated_risk,
    factors_of_book,
    list_of_book,
    position_rows,
)
from alphalattice.control.product_host.composition.portfolio_updates import (
    PortfolioUpdateApplication,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceDecisionUpdate,
    publish_research_workspace_manifest,
    read_research_workspace_manifest,
    update_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.strategy_file_daily import (
    StrategyFileDays,
    keep_learned,
    running_file,
)
from alphalattice.control.product_host.data_preparation.left_out import listed_elsewhere
from alphalattice.control.product_host.limits.owner_limits import moved_since
from alphalattice.control.product_host.maintenance.data_update import (
    WorkspaceDataUpdateApplication,
    bind_existing_data_workspace,
    installed_data_update_binding,
)
from alphalattice.control.product_host.research_authoring import feature_activations
from alphalattice.control.product_host.research_authoring.feature_activations import (
    workspace_feature_catalog,
)
from alphalattice.control.product_host.storage.backup import WorkspaceBackups
from alphalattice.control.product_host.strategies import kept_tables
from alphalattice.control.task_control import file_list, strategy_file
from alphalattice.control.task_control.authored_file import keep, kept
from alphalattice.control.task_control.contracts import TaskLifecycle, TaskRecord
from alphalattice.control.task_control.file_list import read_list
from alphalattice.control.task_control.strategy_day import DayTable
from alphalattice.control.task_control.strategy_file import read_strategy
from alphalattice.control.task_control.strategy_guard import FAILED, StrategyRefused
from alphalattice.control.task_control.strategy_learning import Learns
from alphalattice.control.workspace_runtime.storage.readiness import WorkspaceReadinessRepository
from alphalattice.foundation.data_layer import history, history_runtime, log, project, tables
from alphalattice.foundation.data_layer.owner_limits import (
    OwnerLimits,
    change,
    open_again,
    standing,
)
from alphalattice.foundation.feature_engine.contracts import (
    FeatureBuildOutcome,
    FeatureBuildStatus,
)
from alphalattice.foundation.feature_engine.runtime import file_lists, strategy_training
from alphalattice.foundation.feature_engine.runtime import strategy_days as days_read
from alphalattice.foundation.feature_engine.runtime.service import FeatureFoundationService
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    closed_sessions,
    named_list,
    strategy_days,
)
from alphalattice.foundation.feature_engine.runtime.strategy_training import past_days
from alphalattice.foundation.market_data_ops.runtime.asked_names import AskedNames
from alphalattice.foundation.market_data_ops.sources.membership import (
    membership_events_for_transition,
)
from alphalattice.foundation.market_data_ops.storage import company_sectors, world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.listing_ids import ASKED
from alphalattice.investment.portfolio_strategy_lab.application import (
    decision_updates,
    strategy_trial,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioUpdatePublication,
    portfolio_update_positions,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_book import (
    PortfolioFileCheckpoint,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import LastBook
from alphalattice.investment.portfolio_strategy_lab.application.strategy_fits import (
    Fit,
    Learned,
    make_fit,
)
from alphalattice.investment.portfolio_strategy_lab.publication.portfolio_ledger import (
    PortfolioLedgerStore,
)
from alphalattice.investment.risk_research import front as risk_desk
from alphalattice.investment.risk_research.surfaces import decomposition
from alphalattice.kernel.clock import utc_now, wall_time_ns
from alphalattice.kernel.identity import blake3_digest, identity_blake3, tagged_blake3
from alphalattice.oversight.chief_risk_officer.decision.book_evidence import (
    BookSelector,
    PortfolioEvidenceReviewInputs,
    open_sealed_book,
)
from tests._support.identity_fixtures import fixture_digest
from tests._support.started_files import identities_read_no_source
from tests.integration.composition.test_strategy_judge_task import InThisProcess
from tests.integration.market_data_ops.runtime.test_asked_names import PROFILE, Source
from tests.portfolio_strategy_lab.local_web_support import admit_market_fixture
from tests.pytest_environment import closure_on_log
from tests.researcher_methodology_surface.real_workspace import SYMBOLS
from tests.researcher_methodology_surface.session_workspace import copy_workspace
from tests.workspace_maintenance.data_update_support import _activate, _formula
from tests.workspace_maintenance.local_data_provider import (
    recording_provider,
    unchanged_membership_source,
)

TEST_SOURCE = "src/alphalattice/control/product_host/composition/strategy_file_daily.py"

STRATEGY = "the-first-names"
BUILD_FAILED = "feature.materialization_failed"
THURSDAY, FRIDAY, MONDAY = date(2026, 7, 30), date(2026, 7, 31), date(2026, 8, 3)
MONDAY_EVENING = datetime(2026, 8, 3, 23, tzinfo=UTC)
EARLIER = utc_now() - MONDAY_EVENING
"""How far this machine's clock is set back: a day is read by when its factors were built, which
is that evening here, and by when its prices were learned, so both must lie on one clock."""
SOURCE = b"""name = "The first names"
universe = "us-current-index-research"
parts = 2
largest_name = 0.3


def positions(day):
    chosen = sorted(day.names)[: 2 + day.date.day % 2]
    return dict.fromkeys(chosen, 0.25)
"""


class Daily:
    """One workspace whose decisions a file makes, and the update that asks it."""

    def __init__(
        self,
        workspace: Path,
        source: bytes,
        learned_on: date | None = None,
        *,
        left_on_friday: int = 0,
    ) -> None:
        """`left_on_friday` names, the first ones, left the list that day; the file that runs was
        put to run before they came."""
        self.now = datetime(2026, 7, 31, 23, tzinfo=UTC)
        self.workspace = workspace
        manifest = bind_existing_data_workspace(workspace)
        market = MarketDataRepository(workspace)
        listed = market.load_universe_manifest(
            market.readiness.load("us-current-index-research").active_manifest_id
        )
        if left_on_friday:
            before, names = listed, sorted(listed.listings, key=lambda v: v.symbol)[left_on_friday:]
            listed = replace(before, listings=tuple(names), revision_sha256=fixture_digest("since"))
            _record_change(market, before, listed)
        self.listed = listed
        admit_market_fixture(workspace, manifest.workspace_id)
        closure_on_log(workspace)
        self.listings = {v.listing_id: v.symbol for v in listed.listings}
        self.strategy = read_strategy(source)
        self.keep()
        self.opened_on = None if learned_on is None else self.fitted(learned_on)
        self.store = PortfolioLedgerStore(workspace / "runtime" / "artifacts")
        self.file_days = StrategyFileDays(workspace, _machine)
        publish_research_workspace_manifest(
            workspace, manifest.with_bindings(decision_updates=(self._row(STRATEGY),))
        )

    def _row(self, runs_as: str) -> ResearchWorkspaceDecisionUpdate:
        """The file put to run now, on the book its judge's run ended with."""
        first, second = sorted(self.listings)[:2]
        learned = None if self.opened_on is None else keep_learned(self.workspace, self.opened_on)
        self.running = running_file(
            self.strategy,
            strategy_id=runs_as,
            entry="the-try",
            opening_hash=fixture_digest("the judge's document"),
            last=LastBook(
                date(2026, 7, 29),  # its holding, from Thursday's open, ended at Friday's
                2,
                ({first: 0.1}, {second: 0.2}),
                (0.4, 0.3),
                {first: self.listings[first], second: self.listings[second]},
            ),
            listings=self.listings,
            source_hash=self.listed.revision_sha256,
            now=self.now,
            learned=learned,
            ranks_across=read_list(self.strategy.universe) is not None,
        )
        self.store.publish_decision_checkpoint(self.running)
        return ResearchWorkspaceDecisionUpdate(
            strategy_package_id=runs_as,
            strategy_package_hash=self.strategy.hash,
            checkpoint_hash=self.running.content_hash,
            runs="STRATEGY_FILE",
        )

    def beside(self, runs_as: str, source: bytes) -> None:
        """Another file runs beside the one that runs, on the names of its own list ranked over
        the whole of it."""
        self.strategy = read_strategy(source)
        self.keep()
        manifest = read_research_workspace_manifest(self.workspace)
        rows = (*(manifest.decision_updates or ()), self._row(runs_as))
        publish_research_workspace_manifest(
            self.workspace, manifest.with_bindings(decision_updates=rows)
        )

    def replaced_by(self, runs_as: str, source: bytes) -> None:
        """Another file takes the place of the one that runs, after Thursday's session."""
        self.strategy = read_strategy(source)
        self.keep()
        manifest = read_research_workspace_manifest(self.workspace)
        [old] = manifest.decision_updates or ()
        rows = (old.model_copy(update={"closes_after": THURSDAY}), self._row(runs_as))
        publish_research_workspace_manifest(
            self.workspace, manifest.with_bindings(decision_updates=rows)
        )

    def keep(self) -> None:
        """The file's bytes as its check kept them."""
        (self.workspace / strategy_file.STRATEGY.checked).mkdir(parents=True, exist_ok=True)
        keep(self.workspace / strategy_file.STRATEGY.checked, self.strategy)

    def fitted(self, day: date) -> Learned:
        """What a judge's run that last learned on `day` ends with."""
        folder = self.workspace.parent / f"fit-{day}"
        folder.mkdir()
        learns, catalog = self.strategy.learns, workspace_feature_catalog(self.workspace)
        assert learns is not None
        ((asked, past),) = (
            (
                asked,
                make_fit(self.strategy, asked, past, folder, child=strategy_trial.StrategyChild),
            )
            for asked, past in past_days(
                *(self.workspace, catalog, learns, (day,), folder),
                now_us=world_reads.cutoff(_machine()),
                lived={},
            )
        )
        return Learned(asked.table.day, *past)

    def open(self, session: WorkspaceApplicationSession) -> Any:
        """The update as a Host composes it, with no model's owner behind it."""
        clock = lambda: self.now
        manifest = read_research_workspace_manifest(self.workspace)
        scoring = SimpleNamespace(packages={})
        updates = PortfolioUpdateApplication(
            application=SimpleNamespace(
                session=session,
                ledger=self.store,
                workspace=self.workspace,
                resolver=SimpleNamespace(
                    strategy_catalog_hash=fixture_digest("no installed strategy"),
                    installed_packages=dict,
                ),
            ),
            calibration=SimpleNamespace(scoring=scoring),
            manifest=manifest,
            clock=clock,
        )
        data = WorkspaceDataUpdateApplication(
            session=session,
            manifest=manifest,
            provider=recording_provider(),
            source_loader=unchanged_membership_source(SYMBOLS),
            clock=clock,
        )
        # The store dates what it learned by the machine's own clock, so a file is asked by it.
        return decision_advancement.DecisionAdvancementApplication(
            updates, data, file_days=self.file_days
        )


def _machine() -> datetime:
    return utc_now() - EARLIER


def _record_change(market: MarketDataRepository, before: Any, since: Any) -> None:
    """The list's journal goes on: `before` until Thursday, and from Friday on `since`."""
    profile = before.profile.market_profile_id
    known = datetime(2026, 7, 30, 23, tzinfo=UTC)  # after Thursday's close
    ids, left = ({v.listing_id for v in m.listings} for m in (before, since))
    market.append_membership_events(
        membership_events_for_transition(
            market_profile_id=profile,
            current_listing_ids=ids,
            next_listing_ids=left,
            effective_session=FRIDAY,
            observed_at=known,
            decided_at=known,
            authority="feature_input_gateway",
            reference_hash=fixture_digest("the decision"),
            manifest_revision=since.revision_sha256,
            first_sequence=len(market.membership_events(profile)) + 1,
        )
    )


@contextmanager
def _host(daily: Daily) -> Iterator[WorkspaceApplicationSession]:
    """The workspace's writer with this machine's history open, as a Host's start opens it."""
    with WorkspaceApplicationSession.acquire(daily.workspace) as session:
        known = read_research_workspace_manifest(daily.workspace).workspace_id
        session.open_history(str(known), daily.workspace, _machine)
        try:
            yield session
        finally:
            history.close_history()


def _admitted(app: Any, strategy: str = STRATEGY) -> UUID:
    """The day's update planned and admitted."""
    planned = app.plan(strategy)
    assert planned["status"] == "PLANNED", planned
    task: UUID = app.admit(app.prepare(planned["update_plan_hash"])).task_id
    return task


def _run(app: Any, strategy: str = STRATEGY) -> TaskRecord:
    """The day's update planned, admitted and run until it ends or stops."""
    task = _admitted(app, strategy)
    app.execute(task)
    return _task(app, task)


def _task(app: Any, task: UUID) -> TaskRecord:
    record: TaskRecord = app.session.task_control_registry.task(task)
    return record


def _published(app: Any, strategy: str = STRATEGY) -> dict[str, Any]:
    """The day's publication, once its update has ended well."""
    published: dict[str, Any] = _read(app, strategy)["publication"]
    return published


def _read(app: Any, strategy: str = STRATEGY) -> dict[str, Any]:
    """What a reader is given of the day, once its update has ended well."""
    task = _run(app, strategy)
    assert task.lifecycle is TaskLifecycle.SUCCEEDED, task.failure_code
    read: dict[str, Any] = app.readback(task.task_id)
    return read


@pytest.fixture
def daily(qualified: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Daily]:
    """A copy of a prepared workspace that a file of the given bytes runs in, on a machine whose
    history is new."""
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(tmp_path / "data"))
    earlier = EARLIER // timedelta(microseconds=1) * 1000
    for part in (log, history_runtime, project):
        monkeypatch.setattr(part, "wall_time_ns", lambda: wall_time_ns() - earlier)
    return lambda *of, **more: Daily(copy_workspace(qualified, tmp_path / "workspace"), *of, **more)


def _risk(daily: Daily, read: dict[str, Any]) -> dict[str, Any]:
    """The risk of a day's positions as the workspace stands."""
    publication = PortfolioUpdatePublication.model_validate(read["publication"])
    earlier = tuple(map(PortfolioUpdatePublication.model_validate, read["history"]))
    positions = portfolio_update_positions(publication, earlier)
    manifest = read_research_workspace_manifest(daily.workspace)
    return dated_risk(daily.workspace, manifest, None, read, positions)


def _fitted_over(monkeypatch: pytest.MonkeyPatch, sessions: int) -> None:
    """The risk model is fitted on as many sessions as this workspace has prices for."""
    installed = decomposition.INSTALLED_RISK_DECOMPOSITION_RECIPE
    values = installed.model_dump(mode="json", exclude={"recipe_hash"}) | {
        "factor_fit_sessions": sessions,
    }
    recipe = decomposition.RiskDecompositionRecipe(**values, recipe_hash=fixture_digest(values))
    monkeypatch.setattr(decomposition, "INSTALLED_RISK_DECOMPOSITION_RECIPE", recipe)


def _worker_died(_: object, request: Any, **_more: object) -> FeatureBuildOutcome:
    """What a build answers whose worker process ended early."""
    blocked = FeatureBuildStatus.BLOCKED
    return FeatureBuildOutcome(blocked, request.request_hash, None, {}, failure_code=BUILD_FAILED)


def _two_days(daily: Daily) -> tuple[dict[str, Any], dict[str, Any]]:
    """Friday's update, and Monday's by a Host that started since."""
    with _host(daily) as session:
        friday = _published(daily.open(session))
    daily.now = MONDAY_EVENING
    with _host(daily) as session:
        app = daily.open(session)
        # An installed strategy beside it looks through every ended day for an input of its own.
        assert app.calibration.additional_input(fixture_digest("a model's input")) is None
        return friday, _published(app)


@pytest.mark.proves("product_host.a_file_runs_in_the_daily_with_no_model_behind_it")
def test_a_file_holds_what_it_asks_for_over_two_dailies(daily: Callable[[bytes], Daily]) -> None:
    """The first Daily opens on the judge's last book, whose last holding ended on Friday, and asks
    for Thursday and Friday in turn. Monday's fills Friday's answer at the open, as it was
    sealed, ends what Thursday's held, and asks the other part for Monday."""
    friday, monday = _two_days(daily(SOURCE))

    def settled(day: dict[str, Any], phase: str) -> list[str]:
        return [event["proposal_hash"] for event in day["events"] if event["phase"] == phase]

    asked = friday["pending_proposal"]
    assert asked["schedule"]["formation_session"] == FRIDAY.isoformat()
    assert asked["input"]["kind"] == "FileDayAnswer" and asked["input"]["part"] == 1
    assert [share for _, share in asked["input"]["asked"]] == [0.25] * 3
    assert monday["parent_hash"] == friday["content_hash"]
    assert monday["observed_through"] == MONDAY.isoformat()
    assert settled(monday, "ENTRY_SETTLED") == [asked["content_hash"]]
    assert settled(monday, "OUTCOME_SETTLED") == settled(friday, "ENTRY_SETTLED") != []
    assert monday["pending_proposal"]["input"]["part"] == 0
    assert 0.2 < max(monday["book"]["weights"]) <= 0.3  # both parts hold it, within its limit


@pytest.mark.proves("product_host.a_file_runs_in_the_daily_with_no_model_behind_it")
def test_a_day_whose_features_a_dead_worker_left_half_built_goes_on_to_its_positions(
    quick: Callable[[bytes], Daily], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Friday's decision stands when Monday's update stops in its features before it bound a
    list: Monday is planned again a second later, by a Host that found it so, and ends in its
    positions. The stopped update ends, names the one in its place and keeps its reason."""
    here = quick(SOURCE)
    with _host(here) as session:
        friday = _published(here.open(session))
    here.now = MONDAY_EVENING
    with pytest.MonkeyPatch.context() as dying, _host(here) as session:
        dying.setattr(FeatureFoundationService, "build", _worker_died)
        app = here.open(session)
        stopped = _run(app)
        assert not app.data.bound_the_list(stopped, app._cycle_owner)
    here.now += timedelta(seconds=1)
    with _host(here) as session:
        app = here.open(session)
        monday = _published(app)
        ended, registry = _task(app, stopped.task_id), session.task_control_registry
        [did] = {v.successor_task_id for v in registry.recovery_links(ended.task_id)} - {None}

    assert (stopped.lifecycle, stopped.failure_code) == (TaskLifecycle.BLOCKED, BUILD_FAILED)
    assert (ended.lifecycle, ended.failure_code) == (TaskLifecycle.CANCELLED, BUILD_FAILED)
    assert registry.task(did).lifecycle is TaskLifecycle.SUCCEEDED
    assert monday["parent_hash"] == friday["content_hash"]
    assert monday["observed_through"] == MONDAY.isoformat()
    assert monday["pending_proposal"]["input"]["asked"]


@pytest.mark.proves("product_host.a_file_runs_in_the_daily_with_no_model_behind_it")
def test_a_daily_opens_on_the_book_a_judged_run_ends_with_that_evening() -> None:
    """On Friday evening a judged run's last holding is the one that ended at Friday's open: asked
    on Wednesday, filled on Thursday. A book of another day is refused."""

    def opened(asked: date) -> date:
        running = running_file(
            read_strategy(SOURCE),
            strategy_id=STRATEGY,
            entry="the-try",
            opening_hash=fixture_digest("the judge's document"),
            last=LastBook(asked, 1, ({"A": 0.1}, {}), (0.4, 0.5), {"A": "A"}),
            listings={"A": "A"},
            source_hash=fixture_digest("the list"),
            now=datetime(2026, 7, 31, 23, tzinfo=UTC),
        )
        filled: date = running.initial_book.schedule.entry_session
        return filled

    assert opened(date(2026, 7, 29)) == THURSDAY
    for asked in (date(2026, 7, 28), THURSDAY):
        with pytest.raises(ValueError, match=r"portfolio_update\.file_run_ended_earlier"):
            opened(asked)


LEARNS = SOURCE.replace(
    b"\n\ndef positions(day):\n",
    b"""fit_every = 21


def fit(day):
    _, y = day.learn(sessions=60, ahead=5)
    return float(y.mean())


def positions(day):
    assert isinstance(day.model, float)
""",
)


@pytest.mark.proves("product_host.a_running_file_goes_on_learning")
def test_a_file_learns_again_between_two_dailies(daily: Callable[..., Daily]) -> None:
    """Friday is asked with what the judged run ended with. Monday is 21 sessions after that fit:
    the fit due then returns the bytes a judge's run does, though it read them at another moment."""
    sessions = closed_sessions(date(2026, 6, 1), FRIDAY, known_us=world_reads.cutoff(_machine()))
    here = daily(LEARNS, sessions[-21])
    friday, monday = _two_days(here)

    first, then = (day["pending_proposal"]["input"] for day in (friday, monday))
    assert first["asked"] and then["asked"], (first, then)
    assert first["learned"]["fitted"] == first["learned"]["due"] == sessions[-21].isoformat()
    now = Learned.read(strategy_documents.read(here.workspace, then["learned"]["document"]))
    judged = here.fitted(MONDAY)
    assert (now.due, now.model) == (MONDAY, judged.model) and now.model != here.opened_on.model
    assert replace(now.fit, key=None) == replace(judged.fit, key=None)
    assert then["learned"]["fitted"] == then["learned"]["due"] == MONDAY.isoformat()


@pytest.mark.proves("product_host.a_running_file_goes_on_learning")
def test_a_hong_kong_file_refits_after_the_july_holiday(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The next quarter's fit reads the first closed Hong Kong session after July 1."""
    previous, expected = date(2024, 6, 28), date(2024, 7, 2)
    names = ", ".join(f"{number:04d}.HK" for number in range(1, 31))
    strategy = SimpleNamespace(universe=f"names: {names}", learns=Learns("quarter", 8, 1))
    learned = Learned(previous, Fit(previous, blake3_digest(b"fit")), b"fit")
    past = Mock(return_value=iter(()))
    monkeypatch.setattr(strategy_trial, "past_days", past)
    now_us = world_reads.cutoff(datetime(2024, 7, 2, 12, tzinfo=UTC))
    strategy_trial.learn_by(
        tmp_path, None, strategy, learned, expected, tmp_path, now_us=now_us, lived={}
    )

    assert tuple(past.call_args.args[3]) == (expected,)


class InProcess:
    """The file's code run here: what it is asked and may answer, with no guard and no process."""

    def __init__(self, source: bytes, _scratch: Path) -> None:
        self.file: dict[str, Any] = {}
        self.model: bytes | None = None
        self.fit_seconds = 0.0
        exec(compile(source, "strategy", "exec"), self.file)  # the test's own source

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def shares(self, day: DayTable, held: Mapping[str, float]) -> list[tuple[object, object]]:
        model = None if self.model is None else float(self.model)
        asked = SimpleNamespace(names=day.names, date=day.day, held=held, model=model)
        return list(self.file["positions"](asked).items())

    def fit(self, day: DayTable, _past: object) -> bytes:
        learn = lambda **_: (None, np.array([0.5]))
        try:
            return str(self.file["fit"](SimpleNamespace(date=day.day, learn=learn))).encode()
        except ArithmeticError as error:
            raise StrategyRefused(FAILED, repr(error)) from error


@pytest.fixture
def quick(daily: Callable[..., Daily], monkeypatch: pytest.MonkeyPatch) -> Callable[..., Daily]:
    """The same workspace, its file asked in this process, under identities that read no source."""
    for asker in (strategy_file_daily, strategy_trial):
        monkeypatch.setattr(asker, "StrategyChild", InProcess)
    identities_read_no_source(monkeypatch)
    return daily


@pytest.mark.proves("product_host.a_running_file_goes_on_learning")
def test_a_daily_whose_fit_fails_asks_with_the_one_before_it(quick: Callable[..., Daily]) -> None:
    """The fit due on Friday fails: the file is asked with the one before it all the same, and
    the day says when the last fit was due and what went wrong. A file that learns is not put to
    run without what it learned."""
    sessions = closed_sessions(date(2026, 6, 1), FRIDAY, known_us=world_reads.cutoff(_machine()))
    learns = b"    _, y = day.learn(sessions=60, ahead=5)\n"
    here = quick(LEARNS.replace(learns, learns + b"    1 / (day.date.day - 31)\n"), sessions[-22])
    with _host(here) as session:
        answer = _published(here.open(session))["pending_proposal"]["input"]

    learned = answer["learned"]
    now = Learned.read(strategy_documents.read(here.workspace, learned["document"]))
    assert answer["asked"] and (now.fit, now.model) == (here.opened_on.fit, here.opened_on.model)
    assert (learned["fitted"], learned["due"]) == (sessions[-22].isoformat(), FRIDAY.isoformat())
    assert "ZeroDivisionError" in learned["failed"]
    with pytest.raises(ValueError, match=r"portfolio_update\.file_learned_unnamed"):
        running_file(
            here.strategy,
            strategy_id=STRATEGY,
            entry="the-try",
            opening_hash=here.running.opening_hash,
            last=LastBook(FRIDAY, 2, ({}, {}), (0.5, 0.5), {}),
            listings=here.listings,
            source_hash=here.running.source_hashes[0],
            now=here.now,
        )


def asking(
    workspace: Path, source: bytes, monkeypatch: pytest.MonkeyPatch, learned: Learned | None = None
) -> Callable[..., Any]:
    """The question a running file of these bytes is asked on Friday with the factors named, in a
    workspace with no market: its day is the factors' definition itself."""
    strategy = read_strategy(source)
    (workspace / strategy_file.STRATEGY.checked).mkdir(parents=True)
    keep(workspace / strategy_file.STRATEGY.checked, strategy)
    running = running_file(
        strategy,
        strategy_id=STRATEGY,
        entry="the-try",
        opening_hash=fixture_digest("the judge's document"),
        last=LastBook(date(2026, 7, 29), 1, ({"A": 0.1}, {}), (0.4, 0.5), {"A": "A"}),
        listings={"A": "A"},
        source_hash=fixture_digest("the list"),
        now=datetime(2026, 7, 31, 23, tzinfo=UTC),
        learned=None if learned is None else keep_learned(workspace, learned, failed=None),
    )
    line, observed = (
        SimpleNamespace(**of) for of in ({"pending": None, "book": None}, {"through": FRIDAY})
    )
    monkeypatch.setattr(
        *(strategy_file_daily, "read_day"),
        lambda _, factors, *__, **___: SimpleNamespace(
            own=(), listings=(), holds=set, on=lambda _own: factors
        ),
    )
    monkeypatch.setattr(
        strategy_file_daily, "ask_for_day", lambda _, day, *__, learned, **___: (day, learned)
    )
    ask = StrategyFileDays(workspace, utc_now).ask
    return lambda factors: ask(
        *(running, line, observed), known_us=1, source="held", factors=factors, last=None
    )


@pytest.mark.proves("product_host.a_running_file_goes_on_learning")
def test_two_books_that_learn_at_once_keep_their_own_past_days(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While one book's fit has its past days on the disk, another of the same workspace makes its
    own from beginning to end: the first still has its table, whole."""
    model, tables = b"0.5", []
    before = Learned(THURSDAY, Fit(THURSDAY, blake3_digest(model)), model)
    ask = asking(tmp_path, LEARNS, monkeypatch, before)
    factors = workspace_feature_catalog(tmp_path).binding.catalog_hash

    def learn(*given: Any, **_: Any) -> Any:
        tables.append(given[-1] / "past.table")
        with tables[-1].open("xb") as table:
            table.write(b"%d" % len(tables))
        mine, whole = tables[-1], tables[-1].read_bytes()
        if len(tables) == 1:
            ask(factors)
        assert mine.read_bytes() == whole
        return SimpleNamespace(made=[], on=lambda _: model)

    monkeypatch.setattr(strategy_file_daily, "learn_by", learn)

    _, (learnt, used) = ask(factors)

    assert (learnt.due, used, len(tables)) == (THURSDAY, model, 2)
    assert not [left for table in tables for left in table.parent.parent.iterdir()]


@pytest.mark.proves("product_host.a_files_day_is_answered_once")
def test_a_day_has_the_factors_it_names_whatever_is_on_now_or_is_not_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One that began with a person's own factor still has it once that factor is off; one whose
    definition is no longer kept is refused by name, never asked with today's."""
    ask = asking(tmp_path, SOURCE, monkeypatch)
    _activate(tmp_path, _formula("since", "close / lag(close, 5) - 1"))
    begun = workspace_feature_catalog(tmp_path)
    _activate(tmp_path)

    (day, _) = ask(begun.binding.catalog_hash)

    assert day.factor_ids == begun.factor_ids and "since" in day.factor_ids
    assert "since" not in workspace_feature_catalog(tmp_path).factor_ids
    with pytest.raises(ValueError, match="panel_binding_mismatch"):
        ask(fixture_digest("a definition no one keeps"))


class Killed(BaseException):
    """The process is gone in the middle of a stage."""


@pytest.mark.proves("product_host.a_files_day_is_answered_once")
def test_a_daily_with_a_short_clearing_calendar_keeps_its_previous_book(
    quick: Callable[[bytes], Daily], monkeypatch: pytest.MonkeyPatch
) -> None:
    here = quick(SOURCE)
    kept = here.running

    def short_calendar(**_asked):
        raise DataError(
            "The recorded XHKG settlement calendar ends on 2026-07-31.",
            code="data.snapshot_incomplete",
        )

    monkeypatch.setattr(decision_advancement, "advance_decision_state", short_calendar)
    with _host(here) as session:
        app = here.open(session)
        task = _run(app)
        assert (task.lifecycle, task.failure_code) == (
            TaskLifecycle.BLOCKED,
            "data.snapshot_incomplete",
        )
        assert here.store.load_running_book(kept.content_hash) == kept
        assert not app.updates.history(kept.content_hash)
        detail = app.readback(task.task_id)["failure_cause"]["detail"]
        assert all(word in detail for word in ("XHKG", "2026-07-31", "resume"))


@pytest.mark.proves("product_host.a_files_day_is_answered_once")
@pytest.mark.parametrize(
    ("owner", "step", "asked", "turned_on"),
    [
        pytest.param(
            decision_advancement,
            "advance_decision_state",
            [THURSDAY],
            None,
            id="after-its-answer-is-sealed",
        ),
        pytest.param(
            decision_advancement.DecisionAdvancementApplication,
            "_commit",
            [THURSDAY, THURSDAY],
            None,
            id="before-its-answer-is-sealed",
        ),
        pytest.param(
            decision_advancement.DecisionAdvancementApplication,
            "_commit",
            [THURSDAY, THURSDAY],
            "since",
            id="before-it-is-sealed-and-a-factor-is-on-since",
        ),
    ],
)
def test_a_stopped_day_goes_on_with_one_answer(
    quick: Callable[[bytes], Daily],
    monkeypatch: pytest.MonkeyPatch,
    owner: Any,
    step: str,
    asked: list[date],
    turned_on: str | None,
) -> None:
    """Killed in Thursday's session, the same update goes on when the Host is back: a sealed answer
    is not asked again, and one asked again is asked as when the update sealed its inputs, with
    the factors it began with, though the clock has moved on and a person has turned one on."""
    here, answers, goes_on = quick(SOURCE), [], getattr(owner, step)
    here.now = datetime.combine(THURSDAY, here.now.timetz())
    ask, shares, columns = StrategyFileDays.ask, InProcess.shares, []

    def seen(child: InProcess, day: DayTable, held: Mapping[str, float]) -> Any:
        columns.append(day.factor_ids)
        return shares(child, day, held)

    def counted(*args: Any, **more: Any) -> Any:
        answers.append(ask(*args, **more))
        return answers[-1]

    def killed(*args: Any, **more: Any) -> Any:
        here.now += timedelta(minutes=5)
        if step == "advance_decision_state" or str(args[2]).startswith("asked_"):
            raise Killed
        return goes_on(*args, **more)

    monkeypatch.setattr(StrategyFileDays, "ask", counted)
    monkeypatch.setattr(InProcess, "shares", seen)
    with pytest.MonkeyPatch.context() as dying:
        dying.setattr(owner, step, killed)
        with _host(here) as session:
            app = here.open(session)
            task = _admitted(app)
            with pytest.raises(Killed):
                app.execute(task)
    with _host(here) as session:
        if turned_on is not None:
            _activate(here.workspace, _formula(turned_on, "close / lag(close, 5) - 1"))
            since = installed_data_update_binding(here.workspace)
            update_research_workspace_manifest(
                here.workspace,
                lambda now: now.with_bindings(data_update=since),
                gate=session.mutation_gate,
            )
        app = here.open(session)
        app.execute(task)
        published = app.readback(task)["publication"]
        receipts = session.task_control_registry.stage_receipts(task)
        [had] = [one.observed_at for one in receipts if one.stage_id == "update_inputs"]
        assert app.inputs_known_at(published["content_hash"], THURSDAY) == had
        assert had < datetime.fromisoformat(published["published_at"]), "before it was decided"
        assert app.inputs_known_at(fixture_digest("no update's"), THURSDAY) is None
        assert app.inputs_known_at(published["content_hash"], FRIDAY) is None

    assert [answer.formation_session for answer in answers] == asked
    assert published["pending_proposal"]["input"]["content_hash"] == answers[-1].content_hash
    assert answers[0] == answers[-1]
    assert len(columns) == len(asked) and len(set(columns)) == 1 and turned_on not in columns[0]
    on_now = workspace_feature_catalog(here.workspace).factor_ids
    assert turned_on is None or turned_on in on_now


LARGEST = SOURCE.replace(b"us-current-index-research", b"largest: 4")


def _answers_of(app: Any, strategy: str) -> list[dict[str, Any]]:
    """What a file's update sealed for each day, oldest first."""
    return _sealed_for(app, _run(app, strategy).task_id)


def _sealed_for(app: Any, update: UUID) -> list[dict[str, Any]]:
    task = _task(app, update)
    assert task.lifecycle is TaskLifecycle.SUCCEEDED, task.failure_code
    return [day["pending_proposal"]["input"] for day in app.readback(update)["history"]]


@pytest.mark.proves("product_host.a_file_runs_each_day_on_the_list_it_names")
def test_two_files_on_two_lists_are_asked_from_one_read_of_a_day(
    quick: Callable[..., Daily], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Thursday, which no update decided in time, and Friday are asked of a file on the
    workspace's list and of one on the four largest. Each day is read once for both, and each file
    is given the very table its judge would give it."""
    for rule in (file_list, file_lists):
        monkeypatch.setattr(rule, "LEAST_NAMES", 3)
    here, read = quick(SOURCE), []
    here.beside("the-largest", LARGEST)
    read_day = strategy_file_daily.read_day

    def counted(*of: Any, **more: Any) -> Any:
        read.append(of[2])
        return read_day(*of, **more)

    monkeypatch.setattr(strategy_file_daily, "read_day", counted)
    with _host(here) as session:
        app = here.open(session)
        own, largest = (_answers_of(app, name) for name in (STRATEGY, "the-largest"))
        assert read == [THURSDAY, FRIDAY]
        of, catalog = read_list("largest: 4"), workspace_feature_catalog(here.workspace)
        assert of is not None
        for answer, day in zip(largest, (THURSDAY, FRIDAY), strict=True):
            now_us = answer["known_us"]
            as_judged = named_list(
                *(here.workspace, of, (day,)), now_us=now_us, lived={}, across=True
            )
            (table,) = strategy_days(
                *(here.workspace, catalog, (day,)), now_us=now_us, lived={}, on=as_judged
            )
            assert answer["day_hash"] == tagged_blake3(identity_blake3(table.table.message(0, {})))
            assert {name for name, _ in answer["asked"]} <= set(as_judged.members[day])
            assert (answer["judged_on"]["line"], answer["judged_on"]["held"]) == ("largest: 4", 4)
    assert not [answer for answer in own if "judged_on" in answer]
    assert [answer["known_us"] for answer in own] == [answer["known_us"] for answer in largest]
    assert own[-1]["day_hash"] != largest[-1]["day_hash"]


@pytest.mark.proves("product_host.a_file_runs_each_day_on_the_list_it_names")
@pytest.mark.parametrize("first", [STRATEGY, "with-a-fund"], ids=("own-list", "written-list"))
def test_a_name_the_store_learned_after_a_day_was_read_stops_no_file(
    quick: Callable[..., Daily], monkeypatch: pytest.MonkeyPatch, first: str
) -> None:
    """Days read before the store knew a fund one file names are read for that file as known now,
    for the other as known then; each book is told of over its own list, as its file read it."""
    here = quick(SOURCE)
    line = ", ".join((*SYMBOLS[:3], "VTI")).encode()
    here.beside("with-a-fund", SOURCE.replace(b"us-current-index-research", b"names: " + line))
    with _host(here) as session:
        then = world_reads.cutoff(_machine())
        AskedNames(here.workspace, PROFILE).fetch(
            ("VTI",), Source(), through=FRIDAY, observed_at=_machine()
        )
        built = days_read.builds
        monkeypatch.setattr(
            *(days_read, "builds"),
            lambda *of, **more: (made := built(*of, **more))._replace(published=made.began),
        )
        monkeypatch.setattr(
            *(days_read, "moments"),
            lambda _, days, *, now_us, lived, **_more: {
                day: (lived.get(day, min(now_us, then)), True) for day in days
            },
        )
        app = here.open(session)
        order = sorted((STRATEGY, "with-a-fund"), key=lambda name: name != first)
        tasks = {name: _run(app, name).task_id for name in order}
        answers = {name: _sealed_for(app, task) for name, task in tasks.items()}
        held = ASKED + AskedNames(here.workspace, PROFILE).listing_id("VTI")
        of, catalog = (
            read_list(f"names: {line.decode()}"),
            workspace_feature_catalog(here.workspace),
        )
        assert of is not None
        for name, days in answers.items():
            for answer, day in zip(days, (THURSDAY, FRIDAY), strict=True):
                asked = {"now_us": answer["known_us"], "lived": {}}
                named = (
                    None
                    if name == STRATEGY
                    else named_list(*(here.workspace, of, (day,)), **asked, across=True)
                )
                (read,) = strategy_days(here.workspace, catalog, (day,), **asked, on=named)
                assert answer["day_hash"] == tagged_blake3(
                    identity_blake3(read.table.message(0, {}))
                )
                assert (read.revisions.known_us == then) is (name == STRATEGY)
                assert (held in read.listings) is (name != STRATEGY)
            # Friday's, the last read above, is what the book is told on
            body = app.readback(tasks[name])
            published = PortfolioUpdatePublication.model_validate(body["publication"])
            listed, known_us = list_of_book(here.workspace, body, published, FRIDAY)
            assert {*listed} == {*read.listings} and known_us == read.revisions.known_us
            sectors, names = told_industries(here.workspace, body, FRIDAY.isoformat())
            assert {*names} == {*read.listings} and {*sectors} >= {*body["listing_labels"]}
            made_with = factors_of_book(app, body)
            assert made_with == catalog.binding.catalog_hash
            with_its_own = (FRIDAY, listed, known_us, made_with)
            ranks = day_ranks(SimpleNamespace(workspace_session=here), *with_its_own)
            assert {*ranks.listings} == {*read.listings}
            monkeypatch.setattr(  # a factor turned on since is no part of that day
                *(feature_activations, "workspace_feature_catalog"),
                Mock(side_effect=AssertionError("today's factors")),
            )
            again = day_ranks(SimpleNamespace(workspace_session=here), *with_its_own)
            assert again.factors == ranks.factors == catalog.factor_ids
            np.testing.assert_array_equal(again.ranks, ranks.ranks)
            elsewhere = listed_elsewhere(here.workspace, listed)
            assert elsewhere == ({} if name == STRATEGY else {held: "VTI"})


@pytest.mark.proves("product_host.a_file_runs_each_day_on_the_list_it_names")
def test_a_company_that_leaves_the_list_is_sold_on_the_day_it_left(
    quick: Callable[..., Daily], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Friday's list is without the company the file asked for on Thursday and buys at Friday's
    open. The book is asked on Friday's list alone, which says that it is another one, and no new
    verdict is asked for."""
    for rule in (file_list, file_lists):
        monkeypatch.setattr(rule, "LEAST_NAMES", 3)
    here = quick(SOURCE, left_on_friday=1)
    everyone = SOURCE.replace(b"us-current-index-research", b"largest: 30")
    here.beside("everyone", everyone)
    monkeypatch.setattr(
        MarketDataRepository,
        "current_quality_filtered_research_manifest",
        lambda *_, **__: here.listed,
    )
    with _host(here) as session:
        app = here.open(session)
        thursday, friday = _answers_of(app, "everyone")
        book = _read(app, "everyone")["publication"]["book"]
        names = app.updates.running("everyone").ordered_listing_ids
    (gone,) = {name for name, _ in thursday["asked"]} - here.listings.keys()
    assert friday["asked"] and gone not in {name for name, _ in friday["asked"]}
    assert dict(zip(names, book["weights"], strict=True))[gone] > 0, "it was bought at the open"
    held = [day["judged_on"]["held"] for day in (thursday, friday)]
    assert held == [len(here.listings) + 1, len(here.listings)]
    assert thursday["judged_on"]["members"] != friday["judged_on"]["members"]


@pytest.mark.proves("product_host.a_file_runs_each_day_on_the_list_it_names")
def test_a_backup_brings_a_file_back_on_the_list_it_runs_on(
    quick: Callable[..., Daily], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Restored on another folder, its book, how its list is ranked, its bytes and the days it was
    asked for with their lists are what they were."""
    for rule in (file_list, file_lists):
        monkeypatch.setattr(rule, "LEAST_NAMES", 3)
    here, restored = quick(SOURCE), tmp_path / "elsewhere" / "restored"
    here.beside("the-largest", LARGEST)
    workspace_id = read_research_workspace_manifest(here.workspace).workspace_id
    backups = WorkspaceBackups(here.workspace, workspace_id=workspace_id, root=tmp_path / "backups")
    with _host(here) as session:
        app = here.open(session)
        asked = _answers_of(app, "the-largest")
        backups.create(reason="REQUEST")
    assert backups.restore(restored)["status"] == "RESTORED"

    rows = read_research_workspace_manifest(restored).decision_updates or ()
    (row,) = (one for one in rows if one.strategy_package_id == "the-largest")
    store = PortfolioLedgerStore(restored / "runtime" / "artifacts")
    book = store.load_running_book(row.checkpoint_hash)
    assert book == here.running and book.ranks_across
    checked = restored / strategy_file.STRATEGY.checked
    assert kept(checked, book.file_hash, strategy_file.STRATEGY) == read_strategy(LARGEST)
    days = [day.pending_proposal for day in store.decision_history(book.content_hash)]
    told = [day.input.model_dump(mode="json") for day in days if day is not None]
    assert told == asked and {day["judged_on"]["line"] for day in told} == {"largest: 4"}


@pytest.mark.proves("product_host.a_file_runs_each_day_on_the_list_it_names")
def test_a_file_that_learns_is_fitted_on_the_list_it_is_asked_on(
    quick: Callable[..., Daily], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fit due on Friday reads the past days of the four largest, ranked over the whole list,
    as the judge's own did."""
    for rule in (file_list, file_lists):
        monkeypatch.setattr(rule, "LEAST_NAMES", 3)
    read, over = [], strategy_training.named_list

    def seen(*of: Any, **more: Any) -> Any:
        found = over(*of, **more)
        read.append((of[1].line, more["across"], {len(day) for day in found.members.values()}))
        return found

    monkeypatch.setattr(strategy_training, "named_list", seen)
    sessions = closed_sessions(date(2026, 6, 1), FRIDAY, known_us=world_reads.cutoff(_machine()))
    learns = LEARNS.replace(b"us-current-index-research", b"largest: 4")
    here = quick(learns, sessions[-22])
    with _host(here) as session:
        answer = _published(here.open(session))["pending_proposal"]["input"]
    assert answer["learned"]["fitted"] == FRIDAY.isoformat() and answer["asked"]
    assert answer["judged_on"]["held"] == 4
    assert read == [("largest: 4", True, {4})]


@pytest.mark.proves("product_host.a_file_runs_each_day_on_the_list_it_names")
@pytest.mark.parametrize(
    ("line", "source", "came", "through", "again"),
    [
        pytest.param("us-current-index-research", "held", None, FRIDAY, True, id="own-list"),
        pytest.param("index: SP500", "held", None, FRIDAY, True, id="the-same-index-list"),
        pytest.param("index: SP500", "held", FRIDAY, FRIDAY, False, id="a-newer-index-list"),
        pytest.param("largest: 40", "held", FRIDAY, FRIDAY, True, id="no-index"),
        pytest.param("largest: 40", "moved", None, FRIDAY, False, id="other-inputs"),
        pytest.param("largest: 40", "held", None, MONDAY, False, id="a-day-not-read-yet"),
    ],
)
def test_a_day_read_for_one_file_serves_the_next_while_nothing_it_is_read_from_moved(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    line: str,
    source: str,
    came: date | None,
    through: date,
    again: bool,
) -> None:
    """A file is asked at the moment the day was read at for the one before it. An index list that
    came since is known from its own moment: the store is told of it first."""
    told: list[str] = []
    days = StrategyFileDays(tmp_path, _machine, tell_lists=lambda: told.append("told"))
    earlier = world_reads.cutoff(_machine())
    held: Any = SimpleNamespace(holds=lambda _: True, listings=())
    days._sealed = strategy_file_daily._Sealed("held", "factors", earlier, {(None, FRIDAY): held})
    monkeypatch.setattr(
        strategy_file_daily,
        "list_told_on",
        lambda _, known_us: came if known_us > earlier else THURSDAY,
    )
    if came is None:
        monkeypatch.setattr(strategy_file_daily, "list_told_on", lambda *_: THURSDAY)
    running = Mock(spec=PortfolioFileCheckpoint, universe=line)

    known_us = days.known_us(running, source, through)

    assert (known_us == earlier) is again and known_us >= earlier
    assert told == ["told"] * line.startswith("index")


@pytest.mark.proves("product_host.a_file_runs_each_day_on_the_list_it_names")
@pytest.mark.parametrize(
    ("line", "least", "code"),
    [
        pytest.param("largest: 4", 5, "list_too_short", id="under-the-floor"),
        pytest.param("names: {}, {}, {}, GONE", 3, "list_not_prepared", id="a-name-delisted"),
        pytest.param("industry: Nowhere", 3, "list_not_held", id="nobody-in-the-industry"),
    ],
)
def test_a_list_that_falls_short_keeps_the_book_and_is_never_filled(
    quick: Callable[..., Daily], monkeypatch: pytest.MonkeyPatch, line: str, least: int, code: str
) -> None:
    """The file is not asked, what it holds stays, and the answer names what the list lacks."""
    monkeypatch.setattr(file_list, "LEAST_NAMES", 3)  # what a line may name at all
    monkeypatch.setattr(file_lists, "LEAST_NAMES", least)
    line = line.format(*sorted(SYMBOLS)[:3])
    here = quick(SOURCE)
    here.beside("its-own", SOURCE.replace(b"us-current-index-research", line.encode()))
    asked = Mock(side_effect=AssertionError("the file was asked"))
    monkeypatch.setattr(strategy_file_daily, "StrategyChild", asked)
    with _host(here) as session:
        app = here.open(session)
        read = _read(app, "its-own")
    friday = read["publication"]["pending_proposal"]
    answer = friday["input"]
    assert answer["no_answer"]["code"] == f"strategy_judge.{code}", answer["no_answer"]
    assert answer["asked"] is None and answer["judged_on"]["line"] == line
    assert "GONE" not in line or answer["judged_on"]["not_held"] == ["GONE"]
    held, kept = read["publication"]["book"]["weights"], friday["estimated_weights"]
    assert [weight > 0 for weight in held] == [weight > 0 for weight in kept] and any(kept)
    assert "was not asked" in read["html"] and "gave no answer" not in read["html"]


def _limited(**changes: float | None) -> None:
    """The person sets these limits on every strategy, whatever stands."""
    opened = _log()
    now, _ = standing(*opened)
    change(*opened, changes, agreed=now, by=("person", "workbench"), shown="Set it?")


def _log() -> tuple[log.HostLog, str]:
    opened = history_runtime.opened_log()
    assert opened is not None
    return opened


@pytest.mark.proves("product_host.a_day_is_held_to_the_limits_its_plan_bound")
def test_a_limit_set_while_a_day_is_planned_makes_it_planned_again(
    quick: Callable[[bytes], Daily],
) -> None:
    """The plan made before it is refused, and the next one is another; so it is when the person
    lets the strategy buy again after a fall, and the next one binds that day."""
    here = quick(SOURCE)
    here.now = datetime.combine(THURSDAY, here.now.timetz())
    with _host(here) as session:
        app = here.open(session)
        before = app.plan(STRATEGY)
        _limited(largest_name=0.1)
        with pytest.raises(ValueError, match=r"research_update\.binding_changed"):
            app.admit(app.prepare(before["update_plan_hash"]))
        _limited(deepest_fall=0.2)
        after = app.plan(STRATEGY)
        began = THURSDAY - timedelta(days=9)
        yes = {"who": "workbench", "shown": "May it buy again?"}
        open_again(*_log(), STRATEGY, through=THURSDAY, fall=0.3, since=began, **yes)
        with pytest.raises(ValueError, match=r"research_update\.binding_changed"):
            app.admit(app.prepare(after["update_plan_hash"]))
        last = app.plan(STRATEGY)
        bound = app.prepare(last["update_plan_hash"])
    assert bound.limits == OwnerLimits(largest_name=0.1, deepest_fall=0.2)
    assert bound.opened_again == THURSDAY
    assert {one["status"] for one in (before, after, last)} == {"PLANNED"}
    assert len({one["update_plan_hash"] for one in (before, after, last)}) == 3


@pytest.mark.proves("product_host.a_day_is_held_to_the_limits_its_plan_bound")
def test_a_day_stopped_before_its_seal_goes_on_under_its_own_limits(
    quick: Callable[[bytes], Daily], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Killed once its inputs were captured, the day is held to what its plan bound, though
    others were set before the Host came back, and says so while they differ. What is past it
    already is not sold for it."""
    here = quick(SOURCE)
    here.now = datetime.combine(THURSDAY, here.now.timetz())
    with monkeypatch.context() as dying:
        dying.setattr(StrategyFileDays, "ask", Mock(side_effect=Killed))
        with _host(here) as session:
            _limited(largest_name=0.1)
            app = here.open(session)
            task = _admitted(app)
            with pytest.raises(Killed):
                app.execute(task)
    with _host(here) as session:
        _limited(largest_name=None, traded_a_day=0.02)
        app = here.open(session)
        app.execute(task)
        sealed = app.readback(task)["publication"]["pending_proposal"]
        assert "from the next plan" in moved_since(sealed, "en")
        _limited(largest_name=0.1, traded_a_day=None)
        assert moved_since(sealed, "en") == ""
    day = sealed["limits"]
    assert (day["limits"]["largest_name"], day["limits"]["traded_a_day"]) == (0.1, None)
    assert {one["limit"] for one in day["changed"]} == {"largest_name"}
    held = {one["name"]: one["share"] for one in day["past"]}
    for one in day["changed"]:
        assert one["given"] <= max(0.1, held.get(one["listing_id"], 0.0)) + 1e-9 < one["asked"]


@pytest.mark.proves("product_host.a_file_runs_in_the_daily_with_no_model_behind_it")
def test_a_name_that_came_and_went_since_the_last_daily_can_be_held(
    quick: Callable[..., Daily], monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Friday evening Thursday is asked first, with the list of that day. A name on it then
    that has left since is bought at Friday's open all the same. The update settles that once.
    Which names came and went is read once, and again when the journal of them has moved."""
    here, settled, read = quick(SOURCE, left_on_friday=1), [], []
    monkeypatch.setattr(
        MarketDataRepository,
        "current_quality_filtered_research_manifest",
        lambda *_, **__: here.listed,
    )
    settle = decision_updates.settle_entry

    def counted(**given: Any) -> Any:
        settled.append(given["proposal"].schedule.formation_session)
        return settle(**given)

    monkeypatch.setattr(decision_updates, "settle_entry", counted)
    schedule = MarketDataRepository.membership_schedule

    def reading(*of: Any, sessions: list[date], **more: Any) -> Any:
        read.append(tuple(sessions))
        return schedule(*of, sessions=sessions, **more)

    monkeypatch.setattr(MarketDataRepository, "membership_schedule", reading)
    with _host(here) as session:
        app = here.open(session)
        events = MarketDataRepository.membership_events
        with monkeypatch.context() as journal:
            app.updates.running(STRATEGY)
            journal.setattr(
                MarketDataRepository, "membership_events", lambda *of: (*events(*of), "one more")
            )
            app.updates.running(STRATEGY)
        task = _admitted(app)
        app.execute(task)
        assert settled == [THURSDAY]
        assert read.count((THURSDAY, FRIDAY)) == 2
        newest = app.readback(task)
        weights = newest["publication"]["book"]["weights"]
        names = app.updates.running(STRATEGY).ordered_listing_ids
        # A review reads the newest of the update's books, which names the ones it replaced.
        (thursday,) = newest["update"]["replaced"]
        named = thursday["review_selector"]["update_publication_hash"]
        earlier = app.readback(task, publication_hash=named)

    held = {name for name, weight in zip(names, weights, strict=True) if weight > 0}
    assert len(held - here.listings.keys()) == 1
    assert thursday["entry_session"] == FRIDAY.isoformat()
    assert newest["update"]["entry_session"] == MONDAY.isoformat()
    # The replaced day, read by its own name, says which day stands in its place.
    assert earlier["update"]["entry_session"] == MONDAY.isoformat()
    assert earlier["update"]["replaced"] == [thursday]


@pytest.mark.proves("product_host.a_committee_sits_on_a_files_day")
def test_a_committee_reads_what_a_file_asked_for_and_what_it_changed(
    quick: Callable[[bytes], Daily],
) -> None:
    """No model scored its names. The floor lists each with its change, and its facts give the
    day's trades and their cost, what the file asked for, its own cap and its own bytes. The
    review opens the same positions, and says of time nothing an installed model's input would."""
    here = quick(SOURCE)
    with _host(here) as session:
        app = here.open(session)
        task = _run(app)
        held, said = _floor(app, task)
        body = app.readback(task.task_id)
        chosen = BookSelector(**position_rows(body)["review_selector"])
        reviewed = open_sealed_book(
            PortfolioEvidenceReviewInputs(
                *(None, None, None, None, "no report"),
                read_update=lambda *_: body,
                installed_temporal_statements=lambda *_: ("the installed model's input",),
            ),
            chosen,
        )

    assert reviewed.temporal_statements == ()
    assert reviewed.update_positions is not None
    assert sorted(w for w in reviewed.update_positions.weights if w) == sorted(
        row["weight"] for row in held if row["weight"]
    )

    assert [(row["name"], row["scores"]) for row in held if row["weight"]] == [
        ("BBB", {}),
        ("AAA", {}),
        ("CCC", {}),
    ]
    traded = 0.5 * sum(abs(row["change"]) for row in held)
    assert traded > 0.1 and said["turnover"]["t"] == pytest.approx(traded)
    assert said["turnover"]["c5"] > 0 and said["scoreless"]["cost"] == said["turnover"]["c5"]
    assert (said["asked"]["n"], said["asked"]["share"]) == (3, 0.75)
    assert said["caps"]["cap"] == 0.3 and said["weights"]["cap"].startswith("30%")
    assert said["caps"]["w"] == max(row["weight"] for row in held) == pytest.approx(0.25, abs=1e-3)
    assert said["bytes"]["same"] == "match"


def _floor(app: Any, task: TaskRecord) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """What a committee opened on an ended update would list, and what its facts are written from,
    each by its name."""
    assert task.lifecycle is TaskLifecycle.SUCCEEDED, task.failure_code
    body = app.readback(task.task_id)
    owners = SimpleNamespace(research_updates=app)
    body |= PortfolioOperationsInstalls._chosen_by(cast(Any, owners), body)
    held = materials.holdings(body)
    view = materials._view(body, held)
    said = [*materials._pm_values(body, view), *materials._alpha_values(held, view)]
    said += materials._risk_values(body, held, view)
    said += materials._cro_values(body, {}, held, view)
    written = {f["question"] for f in materials.facts(body, {}, held) if f["source"] != "absence"}
    assert {"PM.change", "ALPHA.held", "ALPHA.cost", "CRO.process", "CRO.rules"} <= written
    return held, {name: values for name, values in said if values is not None}


@pytest.mark.proves("product_host.a_file_at_fault_keeps_its_book")
def test_a_file_that_answers_wrongly_keeps_the_book_it_had(quick: Callable[[bytes], Daily]) -> None:
    """On Friday the file asks for a name the list does not have. What Thursday asked is settled
    at the open all the same, the day is sealed with its cause, and the book trades nothing. What
    another ask of the workspace keeps beside it stays."""
    on_friday = b"    if day.date.day == 31:\n        return {'NOBODY': 0.1}\n    chosen"
    here = quick(SOURCE.replace(b"    chosen", on_friday))
    other = here.workspace / "strategies/.asking/strategy-of-another"
    other.mkdir(parents=True)
    with _host(here) as session:
        app = here.open(session)
        task = _run(app)
        _, said = _floor(app, task)
        read = app.readback(task.task_id)
    friday, page = read["publication"], read["html"]

    answer = friday["pending_proposal"]["input"]
    assert "NOBODY" in said["silent"]["why"] and "asked" not in said
    assert answer["formation_session"] == FRIDAY.isoformat()
    assert answer["asked"] is None and "NOBODY" in answer["no_answer"]["words"]
    assert any(event["phase"] == "ENTRY_SETTLED" for event in friday["events"])
    held, kept = friday["book"]["weights"], friday["pending_proposal"]["estimated_weights"]
    assert [weight > 0 for weight in held] == [weight > 0 for weight in kept]
    assert other.is_dir()
    stands = read["stands_on_an_old_answer"]
    assert (stands["sessions"], stands["since"]) == (1, FRIDAY.isoformat())
    assert stands["answered"] == THURSDAY.isoformat() and "gave no answer on" in page


@pytest.mark.proves("product_host.a_file_at_fault_keeps_its_book")
def test_a_file_whose_bytes_are_lost_stops_by_name_and_its_days_still_open(
    quick: Callable[[bytes], Daily],
) -> None:
    """The kept bytes are gone: the update stops with its cause and publishes nothing. Once they
    are back the same update goes on, and its day reads the same without them."""
    here = quick(SOURCE)
    shutil.rmtree(here.workspace / strategy_file.STRATEGY.checked)
    with _host(here) as session:
        stopped = _run(here.open(session))
        here.keep()
        app = here.open(session)
        task = _run(app)
        friday = app.readback(task.task_id)["publication"]
        shutil.rmtree(here.workspace / strategy_file.STRATEGY.checked)
        again = here.open(session).readback(task.task_id)["publication"]

    assert stopped.lifecycle is TaskLifecycle.BLOCKED
    assert stopped.failure_code == "strategy_file.not_checked"
    assert task.lifecycle is TaskLifecycle.SUCCEEDED
    assert again == friday and friday["observed_through"] == FRIDAY.isoformat()


@pytest.mark.proves("product_host.a_files_settled_days_need_no_model")
def test_a_files_settled_days_are_read_with_no_model_behind_them(
    quick: Callable[[bytes], Daily],
) -> None:
    """Friday's day is read with what its book has earned so far, under the file's own name; it
    answered, so nothing is said of an old answer."""
    here = quick(SOURCE)
    with _host(here) as session:
        read = _read(here.open(session))
    earned = read["realized_performance"]
    assert (earned["strategy_package_id"], earned["source_book_task_id"]) == (STRATEGY, None)
    assert "stands_on_an_old_answer" not in read


@pytest.mark.proves("product_host.a_file_runs_in_the_daily_with_no_model_behind_it")
@pytest.mark.parametrize("since", ["Utilities", None], ids=("corrected", "withdrawn"))
def test_a_books_risk_keeps_the_sectors_it_was_chosen_by(
    quick: Callable[[bytes], Daily], monkeypatch: pytest.MonkeyPatch, since: str | None
) -> None:
    """A company's sector said since, or withdrawn, changes no risk of a book chosen before."""
    _fitted_over(monkeypatch, 126)
    here = quick(SOURCE)
    with _host(here) as session:
        read = _read(here.open(session))
        risk = _risk(here, read)
        assert not isinstance(risk, str), risk
        held = sorted(risk.shares)
        market = MarketDataRepository(here.workspace).path
        before = company_sectors.standing(market, held)
        company_sectors.tell(
            market,
            next(iter(before.values()))["scheme"],
            [company_sectors.Answer(one, since, None, one, *["0" * 64] * 2) for one in held[:1]],
            said_at=_machine() + timedelta(hours=1),
            from_session={held[0]: THURSDAY},
        )
        assert company_sectors.standing(market, held)[held[0]]["sector"] == since
        assert before[held[0]]["sector"] not in (since, None)

        assert _risk(here, read) == risk


@pytest.mark.proves("product_host.a_file_runs_in_the_daily_with_no_model_behind_it")
@pytest.mark.parametrize(
    ("line", "venue", "beside", "open_day", "closed_day"),
    (
        ("names: 0005.HK, 0700.HK", "XHKG", (), date(2026, 7, 3), date(2026, 7, 1)),
        ("names: AAPL, MSFT", None, ("workspace",), date(2026, 7, 1), date(2026, 7, 3)),
    ),
    ids=("hong-kong", "united-states"),
)
def test_a_file_books_risk_is_read_on_its_own_list_and_days(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    line: str,
    venue: str | None,
    beside: tuple[str, ...],
    open_day: date,
    closed_day: date,
) -> None:
    """A named book uses its exchange's sessions and includes the workspace list on that market."""
    needed = risk_desk.day_model()[1]
    names, day, asked_us = ("one", "two"), date(2026, 7, 31), 1_785_600_000_000_000
    asked = {"kind": "FileDayAnswer", "known_us": asked_us, "judged_on": {"line": line}}
    readback = {
        "publication": {"pending_proposal": {"input": asked | {"content_hash": "the answer"}}},
        "listing_labels": dict.fromkeys(names, ""),
    }
    met: dict[str, Any] = {}

    def returns(_: object, listings: Any, sessions: Any, *, known_us: int, of: Any) -> Any:
        met.update(
            listings=tuple(listings), sessions=sessions, known_us=known_us, of=of.id if of else None
        )
        return np.full((len(sessions), len(listings)), 0.001)

    here = portfolio_result_context
    monkeypatch.setattr(here, "sessions_held", lambda _, *, of: (date(2023, 1, 3), day))
    monkeypatch.setattr(here, "list_then", lambda *_, **__: SimpleNamespace(names=names))
    workspace_list = (
        Mock(return_value={day: beside})
        if beside
        else Mock(side_effect=AssertionError("another list"))
    )
    monkeypatch.setattr(here, "listed", workspace_list)
    manifest = SimpleNamespace(revision_sha256=fixture_digest("the names"))
    monkeypatch.setattr(here, "workspace_manifest", lambda *_, of: manifest)
    monkeypatch.setattr(here, "open_returns", returns)

    def sectors(_: object, listings: Any, *, known_us: int, **__: object) -> Any:
        met["sectors_known_us"] = known_us
        history = SectorHistory("then", dict.fromkeys(listings, "Banks"))
        return SimpleNamespace(sector_revision="then"), history

    monkeypatch.setattr(here, "sectors_of", sectors)
    monkeypatch.setattr(here, "dated_source", lambda *_: SimpleNamespace(authority=None))
    rows = [{"listing_id": name, "alias": name, "name": name} for name in names]
    monkeypatch.setattr(here, "holdings", lambda _: rows)
    schedule = SimpleNamespace(formation_session=day, entry_session=date(2026, 8, 3))
    held = SimpleNamespace(schedule=schedule, weights=(0.5, 0.4), position_hash="of that day")
    came = SimpleNamespace(
        variance=1e-4, systematic=5e-5, specific=5e-5, shares=np.full(len(names) + len(beside), 0.5)
    )
    monkeypatch.setattr(here.risk_desk, "day_risks", lambda days, *_: {days[0]: Mock()})
    monkeypatch.setattr(here.risk_desk, "book_risk", lambda _model, _weights: came)
    risk = here.date_risk(tmp_path, SimpleNamespace(), None, readback, held)

    assert risk["risk_status"] == "EVALUATED", risk
    assert risk["measured_on"] == [line, *([here.LIST] if beside else [])]
    assert (met["listings"], met["known_us"], met["of"]) == ((*names, *beside), asked_us, venue)
    assert met["sectors_known_us"] == asked_us
    assert len(met["sessions"]) == needed + 1 and met["sessions"][-1] == date(2026, 7, 30)
    assert closed_day not in met["sessions"]
    assert open_day in met["sessions"]


@pytest.mark.proves("product_host.a_file_runs_in_the_daily_with_no_model_behind_it")
def test_a_replaced_file_settles_what_it_decided_while_the_new_one_is_asked(
    quick: Callable[[bytes], Daily], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another file takes its place on Thursday evening. Thursday's finished update still reads the
    same; on Friday what the old file asked for on Thursday is entered under its own name, and
    only the new one is asked for Friday."""
    here, asked = quick(SOURCE), []
    evening, ask = here.now, StrategyFileDays.ask
    here.now = datetime.combine(THURSDAY, evening.timetz())
    with _host(here) as session:
        app = here.open(session)
        thursday = _run(app).task_id
        running = app.readback(thursday)
        published = running["publication"]
        risk = _risk(here, running)
    here.now = evening
    here.replaced_by("its-successor", SOURCE.replace(b"The first names", b"The same names"))

    def counted(days: Any, running: Any, *args: Any, **more: Any) -> Any:
        answer = ask(days, running, *args, **more)
        asked.append((running.strategy, answer.formation_session))
        return answer

    monkeypatch.setattr(StrategyFileDays, "ask", counted)
    with _host(here) as session:
        app = here.open(session)
        assert app.readback(thursday)["publication"] == published
        assert app.updates.closing() == (STRATEGY,) and app.updates.owes(STRATEGY)
        stopping, new = _read(app), _published(app, "its-successor")
        old = stopping["publication"]
        formed = old["book"]["schedule"]["formation_session"]
        told = told_industries(here.workspace, stopping, formed)
        assert _risk(here, stopping) == risk, "the day it was asked for, by the file's own way"
        manifest = read_research_workspace_manifest(here.workspace)
        rows = [r for r in manifest.decision_updates or () if r.strategy_package_id != STRATEGY]
        publish_research_workspace_manifest(
            here.workspace, manifest.with_bindings(decision_updates=tuple(rows))
        )
        assert _risk(here, stopping) == risk, "and once it is bound no more"
    weights = zip(stopping["listing_labels"], old["book"]["weights"], strict=True)

    assert asked == [("its-successor", day) for day in (THURSDAY, FRIDAY)]
    assert old["parent_hash"] == published["content_hash"] and old["pending_proposal"] is None
    assert formed == THURSDAY.isoformat()
    assert {listing for listing, weight in weights if weight > 0} <= told[0].keys(), (
        "as it was told"
    )
    entered = [e["proposal_hash"] for e in old["events"] if e["phase"] == "ENTRY_SETTLED"]
    assert entered == [published["pending_proposal"]["content_hash"]]
    assert new["pending_proposal"]["schedule"]["formation_session"] == FRIDAY.isoformat()


READS = b"""name = "The day's best"
universe = "us-current-index-research"
parts = 2
largest_name = 0.3
tables = {"Moves": ["move"]}
rows_within = 0


def positions(day):
    return dict.fromkeys(day.tables["Moves"]["move"].nlargest(2).index, 0.25)
"""
MOVES = "SELECT day, symbol, total_return AS move FROM price"


@pytest.mark.proves("product_host.a_file_reads_its_tables_as_made_for_its_day")
def test_a_file_is_asked_with_its_table_made_for_each_day(
    daily: Callable[..., Daily], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The update asks for Thursday and for Friday, and each day the file reads the table as its
    own steps make it for that day. A file beside it, whose table ends before them, waits by
    name, and the first one's day goes on."""
    monkeypatch.setattr(strategy_file_daily, "StrategyChild", InThisProcess)
    here, contents = daily(READS), {}
    here.beside("stands-still", READS.replace(b"Moves", b"Halted").replace(b"best", b"last"))
    host = SimpleNamespace(
        workspace_session=SimpleNamespace(workspace=here.workspace),
        goals=SimpleNamespace(attributed_goal=lambda _: None, clock=_machine),
        review=None,
    )
    host.remake_table = partial(tool_calls.remake_table, host)
    here.file_days = StrategyFileDays(
        here.workspace, _machine, partial(kept_tables.of_the_day, host)
    )
    window = {"first": "2023-01-03", "last": "2026-07-29"}
    judged = SimpleNamespace(params={"tables": contents}, **window)
    monkeypatch.setattr(kept_tables, "entry_of", lambda *_: judged)
    said = {"tables": {name: {"without": {}} for name in ("Moves", "Halted")}}
    verdict = SimpleNamespace(scorecard=strategy_documents.publish(here.workspace, said))
    monkeypatch.setattr(kept_tables, "file_result", lambda *_: verdict)
    admit = data_question.tell_names

    def without_lists(*of: Any) -> Any:  # the fixture's name no day they are of
        with monkeypatch.context() as listless:
            listless.setattr(WorkspaceReadinessRepository, "load", lambda *_: None)
            return admit(*of)

    monkeypatch.setattr(data_question, "tell_names", without_lists)
    with _host(here) as session:
        for name, of in (("Moves", ""), ("Halted", f" WHERE day < DATE '{THURSDAY}'")):
            rows = agent_tables.rows_of(host, MOVES + of)
            kept = agent_tables.keep_table(host, name, rows.columns, rows.steps, rows.through)
            assert kept.kept
            made = tables.held(*_where(), name)
            assert made is not None and made.content is not None
            contents[name] = made.content
        app = here.open(session)
        stopped = _run(app, "stands-still")
        friday = _published(app)
        for day in (THURSDAY, FRIDAY):
            log_, root, workspace = _where()
            made = "SELECT json_extract(attrs, '$.known_us') FROM event WHERE type = 'table.made'"
            its = " AND subject_id = 'moves' AND json_extract(attrs, '$.day') = ?"
            ((known_us,),) = log_.read(made + its, (day.isoformat(),))
            sealed = (day.isoformat(), known_us)
            of_day = tables.found(log_.read, root, workspace, "Moves", sealed=sealed)
            assert of_day is not None and of_day.body is not None
        read = tables.read_rows(of_day.body, of_day.card)

    assert stopped.failure_code == "strategy.table_not_of_the_day"
    assert stopped.lifecycle is TaskLifecycle.BLOCKED
    listed = np.isin(read["symbol"].values.astype(str), list(here.listings.values()))
    today = listed & (read["day"].values == np.datetime64(FRIDAY))
    order = np.argsort(-read["move"].values[today])[:2]
    asked = {here.listings[listing] for listing, _ in friday["pending_proposal"]["input"]["asked"]}
    assert asked == set(read["symbol"].values[today][order])


def _where() -> tuple[Any, Path, str]:
    opened = history.opened_log()
    assert opened is not None
    return opened[0], history.data_root(), opened[1]


@pytest.mark.proves("product_host.daily_names_the_workbook_execution_basis")
@pytest.mark.parametrize(
    "supplied", ["none", "complete", "missing", "newer", "catchup-missing", "catchup-complete"]
)
def test_daily_publication_names_the_workbook_basis(supplied):
    from alphalattice.foundation.causal_outcomes.execution.contracts import LocalQAMarketSnapshot
    from alphalattice.foundation.market_data_ops.storage.listing_terms import HeldListingTerms
    from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
        advance_decision_state,
    )
    from alphalattice.investment.portfolio_strategy_lab.application.lot_execution import one_lot
    from alphalattice.investment.portfolio_strategy_lab.reporting.static import (
        render_decision_update,
    )
    from tests.portfolio_strategy_lab.synthetic_numerical import (
        HASH,
        build_numerical,
        prepared_for,
        snapshot_for,
    )

    n = build_numerical()
    snapshot = snapshot_for(n, n.first)
    old, now = snapshot.through - timedelta(days=2), snapshot.through - timedelta(days=1)
    previous, prepared = None, prepared_for(n, n.first)
    entry_day = None
    if supplied.startswith("catchup"):
        previous = advance_decision_state(
            checkpoint=n.checkpoint,
            previous=None,
            prepared=prepared,
            observed=snapshot,
            plan_hash=HASH,
            published_at=datetime.combine(snapshot.through, time(23), tzinfo=UTC),
        )
        assert previous.pending_proposal is not None
        entry_day = previous.pending_proposal.schedule.entry_session
        snapshot = snapshot_for(n, n.sessions.index(entry_day) + 1)
        old, now = entry_day - timedelta(days=1), snapshot.through
        prepared = None
    first_file = HeldListingTerms(100, True, old, old, HASH, old)
    missing = HeldListingTerms(None, None, now, now, HASH, now)
    names = snapshot.ordered_listing_ids
    terms = {name: (first_file,) for name in names} if supplied != "none" else {}
    if supplied == "missing":
        terms[names[0]] = (missing,)
    elif supplied == "newer":
        terms[names[0]] += (missing,)
    elif supplied == "catchup-missing":
        terms[names[0]] = (
            HeldListingTerms(None, None, old, old, HASH, old),
            HeldListingTerms(200, False, now, now, HASH, now),
        )
    elif supplied == "catchup-complete":
        terms[names[0]] += (missing,)
    fields = {key: getattr(snapshot, key) for key in type(snapshot).model_fields}
    observed = LocalQAMarketSnapshot.create(**(fields | {"venue": "XHKG", "listing_terms": terms}))
    value = advance_decision_state(
        checkpoint=n.checkpoint,
        previous=previous,
        prepared=prepared,
        observed=observed,
        plan_hash=HASH,
        published_at=datetime.combine(snapshot.through, time(23), tzinfo=UTC),
    )
    if entry_day is not None:
        [entry] = [event for event in value.events if event.phase == "ENTRY_SETTLED"]
        assert entry.entry.schedule.entry_session == entry_day < observed.through
        assert one_lot(terms[names[0]], entry_day).shares == (
            1 if supplied == "catchup-missing" else 100
        )
    prefix = (value,) if previous is None else (previous, value)
    answer = PortfolioUpdateApplication.publication_body(
        SimpleNamespace(), n.checkpoint, value, prefix, task_id=UUID(int=1)
    )
    page = render_decision_update(n.checkpoint, prefix, sector_exclusions=None)
    if supplied in {"complete", "catchup-complete"}:
        assert value.workbook_coverage is None
        assert "workbook_terms_notice" not in answer
    else:
        assert value.workbook_coverage is not None
        expected = {"none": None, "catchup-missing": old}
        assert value.workbook_coverage.published == expected.get(supplied, now)
        assert n.checkpoint.listing_labels[0] in value.workbook_coverage.missing
        notice = answer["workbook_terms_notice"]
        assert set(notice) == {"en", "zh-CN"} and all(words in page for words in notice.values())
        assert all(word in notice["en"] for word in ("single shares", "stamp duty"))
