"""One strategy takes another's place: what the workspace's manifest says after each step."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition.plain_refusals import explain
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceDecisionUpdate,
    ResearchWorkspaceManifest,
    ResearchWorkspaceTakeover,
    publish_research_workspace_manifest,
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.strategy_activation import StrategyActivation
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.investment.portfolio_strategy_lab.application.file_book import (
    PortfolioFileCheckpoint,
)
from tests._support.identity_fixtures import fixture_digest
from tests._support.scheduled_workspaces import BOOK, BOTH_ROWS, DRAFTED, book, drafted, workspace

TEST_SOURCE = "src/alphalattice/control/product_host/composition/strategy_activation.py"
pytestmark = pytest.mark.proves("product_host.one_strategy_takes_anothers_place_in_one_write")
LAST, RUN = date(2026, 9, 8), UUID(int=5)
"""The replaced strategy's last session, and the run whose book it stands on."""


def _taken(*replaced: str) -> ResearchWorkspaceTakeover:
    at = datetime(2026, 9, 9, 21, tzinfo=UTC)
    return ResearchWorkspaceTakeover(replaced=replaced, closes_after=LAST, approved_at=at)


def _owner(root: Path, *rows: ResearchWorkspaceDecisionUpdate) -> StrategyActivation:
    """The activation owner over a real manifest file, its two strategies installed."""
    held = {**BOTH_ROWS, "decision_updates": rows}
    publish_research_workspace_manifest(
        root, workspace(research_strategies=(drafted("ACTIVE"),), **held)
    )
    installed = (BOOK, DRAFTED, "other")
    package = {n: SimpleNamespace(package_hash=fixture_digest(n)) for n in installed}
    checkpoint = SimpleNamespace(
        book_task_id=RUN, activated_at=None, epoch_start=LAST, epoch_end=date(2028, 1, 3)
    )
    owner: StrategyActivation = object.__new__(StrategyActivation)
    for name, value in {
        "session": SimpleNamespace(workspace=root, mutation_gate=WorkspaceMutationGate()),
        "manifest": lambda: read_research_workspace_manifest(root),
        "packages": lambda: package,
        "ledger": SimpleNamespace(load_decision_checkpoint=lambda _: checkpoint),
        "hold": lambda _: None,
        "clock": lambda: datetime(2026, 9, 9, 21, tzinfo=UTC),
        "owes": lambda _: False,
        "updating": lambda: None,
    }.items():
        setattr(owner, name, value)
    return owner


def _closed(row: ResearchWorkspaceDecisionUpdate) -> ResearchWorkspaceDecisionUpdate:
    return row.model_copy(update={"closes_after": LAST})


def test_a_replaced_strategy_closes_and_comes_back_with_its_own_book(tmp_path: Path) -> None:
    """The one that closes does not run, and still stands to settle; brought back on the same
    book it goes on where it left off, and the other closes in that same write."""
    owner = _owner(tmp_path, _closed(book(BOOK, "first")), book(DRAFTED, "second"))
    assert owner.running() == (DRAFTED,)
    assert owner._state(BOOK) | {"horizon": None} == {
        "status": "CLOSING",
        "closes_after": LAST.isoformat(),
        "book_task_id": str(RUN),
        "activated_at": None,
        "first_forward_session": LAST.isoformat(),
        "horizon": None,
    }
    assert owner.continues(RUN) == (BOOK, LAST) and owner.continues(UUID(int=6)) is None
    answer = owner.resume(BOOK, lambda _: _taken(DRAFTED))
    assert (answer["status"], answer["replaced"]) == ("ACTIVATED", [DRAFTED])
    assert owner.running() == (BOOK,)
    back, closing = owner.manifest().decision_updates or ()
    assert (back.checkpoint_hash, back.closes_after) == (fixture_digest("first"), None)
    assert back.takeover == _taken(DRAFTED) and closing.closes_after == LAST


def test_a_file_and_an_installed_strategy_take_each_others_place(tmp_path: Path) -> None:
    """Both ways it is one write: a file runs by its judged bytes, beside no installed package,
    and each comes back on its own book."""
    owner = _owner(tmp_path, book(BOOK, "first"))
    judged = fixture_digest("the judged bytes")
    opened = SimpleNamespace(
        strategy_id="mine-1", file_hash=judged, content_hash=fixture_digest("its book")
    )
    owner.ledger.publish_decision_checkpoint = lambda _: None
    answer = owner.start_file("mine-1", lambda _at: opened, lambda _: _taken(BOOK))
    assert answer["replaced"] == [BOOK] and owner.running() == ("mine-1",)
    assert owner._state(BOOK)["status"] == "CLOSING" and owner.continues(RUN) == (BOOK, LAST)
    owner.resume(BOOK, lambda _: _taken("mine-1"))
    assert owner.running() == (BOOK,) and owner.continues(judged) == ("mine-1", LAST)
    # Judged again on other rows of the table they read, the same bytes begin a record of their own.
    owner.ledger.load_running_book = lambda _: Mock(PortfolioFileCheckpoint, entry="the-try")
    assert owner.continues(judged, trial="the-try") == ("mine-1", LAST)
    assert owner.continues(judged, trial="another") is None
    owner.resume("mine-1", lambda _: _taken(BOOK))
    [file] = [v for v in owner.manifest().decision_updates or () if v.runs]
    assert (file.checkpoint_hash, file.closes_after) == (opened.content_hash, None)


@pytest.mark.parametrize("refused", ["the-terms", "not-closing"])
def test_a_refused_swap_leaves_the_manifest_as_it_was(tmp_path: Path, refused: str) -> None:
    owner = _owner(tmp_path, book(BOOK, "first"), book(DRAFTED, "second"))
    before: ResearchWorkspaceManifest = owner.manifest()

    def moved(_book: object) -> ResearchWorkspaceTakeover:
        raise ValueError("strategy_deploy.terms_changed")

    with pytest.raises(ValueError, match=r"terms_changed|not_active"):
        owner.resume(BOOK, moved if refused == "the-terms" else lambda _: _taken(DRAFTED))
    assert owner.manifest() == before


def test_no_start_writes_while_a_daily_update_is_bound_to_the_rows(tmp_path: Path) -> None:
    """A running update could not go on once the rows its plan names had moved: the start or stop
    is refused before it writes, naming the update, and goes through once that has ended."""
    owner = _owner(tmp_path, _closed(book(BOOK, "first")), book(DRAFTED, "second"))
    before = owner.manifest()
    owner.updating = lambda: RUN
    with pytest.raises(ValueError, match=rf"strategy_activation\.update_unfinished:{RUN}"):
        owner.resume(BOOK, lambda _: _taken(DRAFTED))
    with pytest.raises(ValueError, match=rf"strategy_activation\.update_unfinished:{RUN}"):
        owner.start_file("mine-1", lambda _at: None, lambda _: _taken(DRAFTED))
    with pytest.raises(ValueError, match=rf"strategy_activation\.update_unfinished:{RUN}"):
        owner.deactivate(DRAFTED)
    assert owner.manifest() == before
    way = explain(f"strategy_activation.update_unfinished:{RUN}")
    assert str(RUN) in way["detail"] and way["next_requests"]["task"]["task_id"] == str(RUN)
    owner.updating = lambda: None
    assert owner.resume(BOOK, lambda _: _taken(DRAFTED))["status"] == "ACTIVATED"


def test_one_stop_ends_whatever_runs_and_says_no_daily_follows(tmp_path: Path) -> None:
    """Named or not, the stop ends what runs; the replaced one stays to settle, and with nothing
    left to stop it says so. What comes back then needs no one's place."""
    owner = _owner(tmp_path, _closed(book(BOOK, "first")), book(DRAFTED, "second"))
    answer = owner.deactivate()
    assert answer["stopped"] == [DRAFTED] and "no daily update" in str(answer["detail"])
    assert owner.running() == () and owner._state(BOOK)["status"] == "CLOSING"
    with pytest.raises(ValueError, match=r"strategy_activation\.not_active"):
        owner.deactivate()
    assert owner.resume(BOOK)["replaced"] == [] and owner.running() == (BOOK,)
    assert owner.deactivate(BOOK)["stopped"] == [BOOK] and not owner.manifest().decision_updates


@pytest.mark.parametrize("beside", ["started-as-it-asked", "moved"])
def test_a_stop_that_names_none_of_several_touches_none(tmp_path: Path, beside: str) -> None:
    """It chooses among what is bound as it writes: one started since it was sent counts, and so
    does one whose package has changed, which its name alone still ends."""
    owner = _owner(tmp_path, book(BOOK, "first"))
    both = (book(BOOK, "first"), book(DRAFTED, "second"))
    if beside == "moved":
        both = (
            both[0],
            both[1].model_copy(update={"strategy_package_hash": fixture_digest("changed")}),
        )
    gate = owner.session.mutation_gate

    @contextmanager
    def held() -> Iterator[None]:
        with gate.hold():
            now = owner.manifest()
            publish_research_workspace_manifest(tmp_path, now.with_bindings(decision_updates=both))
            yield

    owner.session = SimpleNamespace(workspace=tmp_path, mutation_gate=SimpleNamespace(hold=held))
    answer = owner.deactivate()
    assert answer["failure_code"] == "strategy_activation.strategy_package_required"
    assert answer["strategy_package_ids"] == [BOOK, DRAFTED]
    assert owner.manifest().decision_updates == both
    owner.session = SimpleNamespace(workspace=tmp_path, mutation_gate=gate)
    assert owner.deactivate(DRAFTED)["stopped"] == [DRAFTED]


def test_a_kept_workspace_that_runs_two_keeps_both(tmp_path: Path) -> None:
    """Each of the two still takes its own newer book, and one goes only where it is named."""
    old = _closed(book(BOOK, "first"))
    owner = _owner(tmp_path, old, book(DRAFTED, "second"), book("other", "third"))
    owner._alone(DRAFTED)
    owner._alone("other")
    owner.resume(BOOK, lambda _: _taken("other"))
    assert owner.running() == tuple(sorted((BOOK, DRAFTED)))


@pytest.mark.parametrize(
    ("asked", "horizon", "goes_on"),
    [
        pytest.param(date(2027, 9, 8), date(2028, 1, 3), True, id="within-a-year"),
        pytest.param(date(2027, 9, 10), date(2028, 1, 3), False, id="past-a-year"),
        pytest.param(date(2026, 12, 1), date(2026, 11, 30), False, id="past-its-models"),
    ],
)
def test_a_return_past_a_daily_updates_limit_begins_a_new_record(
    tmp_path: Path, asked: date, horizon: date, goes_on: bool
) -> None:
    """It goes on only as far as an update catches up by itself, a year's gap, and its models
    reach."""
    owner = _owner(tmp_path, _closed(book(BOOK, "first")))
    owner.clock = lambda: datetime(asked.year, asked.month, asked.day, 21, tzinfo=UTC)
    owner.ledger.load_decision_checkpoint("").epoch_end = horizon
    assert (owner.continues(RUN) is not None) is goes_on


def test_a_start_cut_after_its_write_is_answered_as_done(tmp_path: Path) -> None:
    """Run again, its Task finds the row its own yes wrote; another yes finds nothing done."""
    taken = _taken(BOOK)
    row = book(DRAFTED, "second").model_copy(update={"takeover": taken})
    owner = _owner(tmp_path, _closed(book(BOOK, "first")), row)
    before = owner.manifest()
    answer = owner.started(DRAFTED, taken.approved_at) or {}
    assert (answer["status"], answer["replaced"]) == ("ACTIVATED", [BOOK])
    assert owner.started(DRAFTED, taken.approved_at + timedelta(seconds=1)) is None
    assert owner.started(BOOK, taken.approved_at) is None and owner.manifest() == before


def test_a_second_strategy_starts_only_in_the_firsts_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the person's yes to a swap, no second one starts beside the one that runs."""
    owner = _owner(tmp_path, _closed(book(BOOK, "first")), book(DRAFTED, "second"))
    before = owner.manifest()
    owner._alone(DRAFTED)  # its own newer book is no second strategy
    way = explain(f"strategy_activation.another_runs:{BOOK}")
    assert f"alphalattice strategy deploy {BOOK}" in way["detail"]
    assert way["next_requests"]["deploy"]["strategy_name"] == BOOK
    monkeypatch.setenv("ALPHALATTICE_SHELL", "powershell")
    words = explain("strategy_activation.another_runs:the person's a..b")["detail"]
    named = words.partition("`alphalattice strategy deploy ")[2].partition("`")[0]
    assert named in ('"the person\'s a..b"', "'the person''s a..b'")  # PowerShell reads both alike
    with pytest.raises(ValueError, match=rf"strategy_activation\.another_runs:{BOOK}"):
        owner.resume(BOOK)
    assert owner.manifest() == before


def test_an_earlier_releases_manifest_reads_as_it_was_sealed(tmp_path: Path) -> None:
    """A row without the swap's fields keeps its bytes, so no kept workspace's identity moves."""
    owner = _owner(tmp_path, book(BOOK, "first"), book(DRAFTED, "second"))
    rows = owner.manifest().model_dump(mode="json")["decision_updates"]
    assert all({"takeover", "closes_after"}.isdisjoint(row) for row in rows)
