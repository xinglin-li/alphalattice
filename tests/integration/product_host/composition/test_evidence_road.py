"""The evidence-review road walked by the real Host over a published development book.

Integration: the road's walk issues the review's real operations to the Host's operation owner,
admits real Tasks through its dispatcher and records its events in the Host's log; a unit test
cannot hold Task Control's joins, the owners' REUSED_EXACT or the log's events together.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from alphalattice.control.product_host.composition.roads import Roads
from alphalattice.evidence.alternative_evidence.runtime.task_adapter import (
    AlternativeEvidenceDocumentTaskAdapter,
)
from alphalattice.interface.local_application.dispatcher import LocalBackgroundDispatcher
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from tests.alternative_evidence_desk.planted_corpus import _NOW, review_store
from tests.alternative_evidence_desk.review_http_support import (
    _raise_interruption,
    build_authority,
    start_service,
)
from tests.portfolio_strategy_lab.local_web_support import TEST_PACKAGE

_BOOK, _PREPARATION = "portfolio_public_development_replay", "alternative_evidence.scoped_refresh"

TEST_SOURCE = "src/alphalattice/control/product_host/composition/evidence_road.py"


@pytest.fixture(autouse=True)
def _review_store(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Every review here runs on the Host's store, with the planted models."""
    with review_store(tmp_path_factory.mktemp("review-store")):
        yield


@pytest.fixture
def host(tmp_path: Path, http_book: Any) -> Iterator[Any]:
    """Start Hosts on one workspace and clock, each stopped at the test's end."""
    workspace, report = http_book
    authority = build_authority(tmp_path=tmp_path, report=report, model_authority_admitted=False)
    now, started = [_NOW], []

    def start() -> Any:
        started.append(start_service(workspace, authority, tmp_path, clock=lambda: now[0]))
        started[-1].now = now
        return started[-1]

    yield start
    for service in started:
        if service.session.web is not None:
            service.session.stop()


@pytest.fixture
def admitted(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each Task any Host's dispatcher admits, by its kind."""
    submit, kinds = LocalBackgroundDispatcher.submit, []

    def counted(dispatcher: Any, command: Any) -> Any:
        submission = submit(dispatcher, command)
        if submission.admitted:
            kinds.append(command.command_kind)
        return submission

    monkeypatch.setattr(LocalBackgroundDispatcher, "submit", counted)
    return kinds


def _execute(service: Any, operation: str, **fields: Any) -> dict[str, Any]:
    request = PortfolioResearchOperationRequest(operation=operation, **fields)
    return service.session.operations.execute(request, caller="EXTERNAL_AUTOMATION")


def _run(service: Any, wait_seconds: int = 20, **fields: Any) -> dict[str, Any]:
    return _execute(service, "ROAD_RUN", wait_seconds=wait_seconds, **fields)


def _sub_agents_read(service: Any) -> None:
    """The person's standing choice that sub-agents read the Analysts' bundles."""
    choice = PortfolioResearchOperationRequest(
        operation="ANALYST_READS_SET", analyst_reads_mode="SUBAGENTS", analyst_reads_bundles=8
    )
    answer = service.session.operations.execute(choice, caller="HUMAN")
    assert answer["status"] != "REFUSED", answer


def _inputs(service: Any, folder: str, **more: Any) -> dict[str, Any]:
    return {
        "road": "evidence-review",
        "road_inputs": {
            "strategy_package_id": TEST_PACKAGE.strategy_id,
            "bundle_directory": str(service.tmp_path / folder),
            **more,
        },
    }


@pytest.mark.proves("product_host.a_road_admits_each_finished_step_once")
def test_an_approved_road_walks_to_the_analysts_with_each_task_admitted_once(
    host: Any, admitted: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The road admits the book and one preparation, answers once at the Analysts' briefs,
    admits nothing again, and hears each Task's start."""
    freed: list[bool] = []
    monkeypatch.setattr(Roads, "place_freed", lambda _owner: freed.append(True))
    service = host()
    _sub_agents_read(service)
    with ThreadPoolExecutor(2) as both:  # two approvals at once are one road
        answer, twin = both.map(lambda _: _run(service, **_inputs(service, "analysts")), "ab")
    assert twin["road_id"] == answer["road_id"]
    assert (answer["status"], answer["step"]) == ("JUDGEMENT", "briefs"), answer
    assert answer["checkpoint"]["analyst_bundles"], answer
    assert answer["checkpoint"]["evidence"]["prepared_task_id"], answer  # the owner's reference
    assert admitted == [_BOOK, _PREPARATION]
    service.session.operations.observer.drain_wakes()
    assert freed, "a Task's start reaches the roads the queue refused"
    rerun = _run(service, road_id=answer["road_id"])
    again = _run(service, **_inputs(service, "analysts"))
    assert {rerun["road_id"], again["road_id"]} == {answer["road_id"]}
    assert {rerun["checkpoint_seq"], again["checkpoint_seq"]} == {answer["checkpoint_seq"]}
    assert admitted == [_BOOK, _PREPARATION]


@pytest.mark.proves("product_host.a_road_admits_each_finished_step_once")
def test_two_decisions_sent_at_once_for_one_checkpoint_bind_one(host: Any) -> None:
    """Of two decisions sent at once for one checkpoint, one binds and the other is refused."""
    service = host()
    _sub_agents_read(service)
    answer = _run(service, **_inputs(service, "decisions"))
    assert answer["status"] == "JUDGEMENT", answer
    decided = {"road_id": answer["road_id"], "road_checkpoint": answer["checkpoint_seq"]}
    with ThreadPoolExecutor(2) as both:  # two decisions at once: one binds, one is refused
        sent = list(
            both.map(
                lambda read: _run(service, road_decision={"read": read}, **decided),
                ("dispatched", "something else"),
            )
        )
    moved = [one for one in sent if one.get("failure_code") == "road.checkpoint_moved"]
    assert len(moved) == 1, sent


@pytest.mark.proves("product_host.a_road_admits_each_finished_step_once")
def test_a_changed_evidence_date_admits_only_the_preparation(
    host: Any, admitted: list[str]
) -> None:
    """A road approved two hours later with that time's preparation reuses the book's run and
    admits only its own preparation."""
    service = host()
    first = _run(service, **_inputs(service, "first"))
    assert first["status"] in {"PERSON_DECISION", "JUDGEMENT"}, first
    service.now[0] = _NOW + timedelta(hours=2)
    result_hash = first["checkpoint"]["book"]["result_hash"]
    preview = _execute(service, "EVIDENCE_PREVIEW", result_hash=result_hash)
    prepare = preview["next_requests"]["prepare"]
    assert prepare["evidence_as_of"] == service.now[0].isoformat()
    captured = {key: prepare[key] for key in ("evidence_as_of", "preparation_binding_hash")}
    later = _run(service, **_inputs(service, "later", **captured))
    assert later["road_id"] != first["road_id"]
    assert later["step"] == "briefs", later
    assert admitted == [_BOOK, _PREPARATION, _PREPARATION]


@pytest.mark.proves("product_host.a_road_admits_each_finished_step_once")
def test_a_restarted_host_walks_its_road_on_without_admitting_finished_work(
    host: Any, admitted: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Host that stops with the road's preparation left for recovery walks the road again at
    its next start: the start resumes that Task, and the walk joins it and admits nothing."""
    first = host()
    with monkeypatch.context() as patch:
        patch.setattr(AlternativeEvidenceDocumentTaskAdapter, "verify_stage", _raise_interruption)
        stopped = _run(first, **_inputs(first, "restart"))
        first.drain()
    assert (stopped["status"], stopped["step"]) == ("REFUSED", "preparation"), stopped
    assert admitted == [_BOOK, _PREPARATION]
    first.session.stop()

    second = host()
    assert second.session.resumed_task_ids
    second.drain()
    second.session.activity.drain_wakes()  # the start's replay, then the resumed Task's end
    second.session.activity.drain_wakes()
    held = second.session.operations.roads.ledger.read(stopped["road_id"]).checkpoint
    assert held is not None and held[2] == "briefs", held
    assert _run(second, road_id=stopped["road_id"])["step"] == "briefs"
    assert admitted == [_BOOK, _PREPARATION]


@pytest.mark.proves("product_host.a_cancelled_road_ends_cancelled")
def test_a_cancelled_road_ends_cancelled_and_its_book_is_reused(
    host: Any, admitted: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancel while the preparation runs ends the road CANCELLED and asks its Task to stop; a
    road approved again reuses the book's run."""
    service = host()
    entered, release = threading.Event(), threading.Event()
    execute_stage = AlternativeEvidenceDocumentTaskAdapter.execute_stage

    def held(adapter: Any, **stage: Any) -> Any:
        entered.set()
        release.wait(60)
        return execute_stage(adapter, **stage)

    monkeypatch.setattr(AlternativeEvidenceDocumentTaskAdapter, "execute_stage", held)
    try:
        running = _run(service, wait_seconds=1, **_inputs(service, "cancel"))
        assert entered.wait(60)
        running = _run(service, wait_seconds=1, road_id=running["road_id"])
        assert running["status"] == "STILL_RUNNING", running
        with service.session.operations.roads._road_lock(running["road_id"]):
            started = time.monotonic()  # another walk holds the road: each call keeps its bound
            waited = _run(service, wait_seconds=1, road_id=running["road_id"])
            decided = _run(
                service,
                wait_seconds=1,
                road_id=running["road_id"],
                road_decision={"read": "dispatched"},
                road_checkpoint=1,
            )
            assert time.monotonic() - started < 6
        assert waited["status"] == "STILL_RUNNING", waited
        assert decided.get("failure_code") == "road.checkpoint_moved", decided  # judged at once
        cancelled = _execute(service, "ROAD_CANCEL", road_id=running["road_id"])
    finally:
        release.set()
    assert cancelled["cancelled_task_id"] == running["running_task_id"]
    service.drain()
    ended = _run(service, road_id=running["road_id"])
    assert (ended["status"], ended["outcome"]) == ("ENDED", "CANCELLED")
    woken = _run(service, road_id=running["road_id"], wake_thread="codex-thread-1")
    assert (woken["status"], woken["outcome"]) == ("ENDED", "CANCELLED")
    assert service.session.operations.roads.ledger.unended() == []  # a wake starts no road
    monkeypatch.undo()
    again = _run(service, **_inputs(service, "cancel"))
    assert again["road_id"] != running["road_id"]
    assert admitted.count(_BOOK) == 1, admitted


@pytest.mark.proves("product_host.a_refused_step_stops_its_road")
def test_a_refusal_the_road_does_not_own_stops_it_at_refused(
    host: Any, admitted: list[str]
) -> None:
    """A strategy the workspace does not hold is refused at the book, with its code and the
    way to run the road again, which answers that one refusal at once while it holds."""
    service = host()
    answer = _run(service, **_inputs(service, "unknown", strategy_package_id="no-such-strategy"))
    assert (answer["status"], answer["step"]) == ("REFUSED", "book"), answer
    assert answer["failure_code"]
    assert answer["next_requests"]["run"] == {"operation": "ROAD_RUN", "road_id": answer["road_id"]}
    started = time.monotonic()
    again = _run(service, road_id=answer["road_id"])
    assert time.monotonic() - started < 10  # the walk's answer, not the call's 20 s bound
    assert again == answer
    rows = service.session.operations.roads.ledger._log().read(
        "SELECT type FROM event WHERE subject_id = ? ORDER BY seq", (answer["road_id"],)
    )
    assert [row[0] for row in rows].count("road.checkpoint") == 1
    assert admitted == []


@pytest.mark.proves("product_host.a_cancelled_road_ends_cancelled")
def test_a_cancel_and_a_wake_on_one_road_never_leave_a_wake_after_its_end(
    host: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cancel that has read its road while a wake reads and records on it either commits
    first, or after the wake's record: no wake is ever recorded after the road's end."""
    from alphalattice.control.product_host.composition.roads import RoadLedger

    service = host()
    entered, release = threading.Event(), threading.Event()
    execute_stage = AlternativeEvidenceDocumentTaskAdapter.execute_stage

    def held(adapter: Any, **stage: Any) -> Any:
        entered.set()
        release.wait(60)
        return execute_stage(adapter, **stage)

    monkeypatch.setattr(AlternativeEvidenceDocumentTaskAdapter, "execute_stage", held)
    roads = service.session.operations.roads
    cancel_read, wake_read = threading.Event(), threading.Event()
    read, approve = RoadLedger.read, RoadLedger.approve

    def reading(ledger: Any, road_id: str) -> Any:
        if threading.current_thread().name == "road-cancel" and not cancel_read.is_set():
            cancel_read.set()  # the cancel is at its read: the wake reads and records now
            wake_read.wait(2)
        return read(ledger, road_id)

    def approved(ledger: Any, *args: Any, road_id: str | None = None, **kwargs: Any) -> Any:
        if road_id is not None:
            wake_read.set()
            time.sleep(0.3)  # the cancel's end would land here, were it not ordered
        return approve(ledger, *args, road_id=road_id, **kwargs)

    try:
        running = _run(service, wait_seconds=1, **_inputs(service, "wake-cancel"))
        assert entered.wait(60)
        monkeypatch.setattr(RoadLedger, "read", reading)
        monkeypatch.setattr(RoadLedger, "approve", approved)
        cancel = threading.Thread(target=roads.cancel, args=(running["road_id"],))
        cancel.name = "road-cancel"
        cancel.start()
        assert cancel_read.wait(30)
        _run(service, wait_seconds=1, road_id=running["road_id"], wake_thread="codex-thread-2")
        cancel.join(30)
    finally:
        release.set()
    rows = roads.ledger._log().read(
        "SELECT type FROM event WHERE subject_id = ? ORDER BY seq", (running["road_id"],)
    )
    kinds = [row[0] for row in rows]
    assert kinds[-1] == "road.ended", kinds
    service.drain()
