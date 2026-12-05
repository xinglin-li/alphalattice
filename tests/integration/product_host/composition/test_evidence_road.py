"""The evidence-review road walked by the real Host over a published development book.

Integration: the road's walk issues the review's real operations to the Host's operation owner,
admits real Tasks through its dispatcher and records its events in the Host's log; a unit test
cannot hold Task Control's joins, the owners' REUSED_EXACT or the log's events together.
"""

from __future__ import annotations

import contextvars
import json
import os
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition.roads import FILING, Roads, folder_answer
from alphalattice.evidence.alternative_evidence.runtime.task_adapter import (
    AlternativeEvidenceDocumentTaskAdapter,
)
from alphalattice.interface.local_application.dispatcher import LocalBackgroundDispatcher
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from tests.alternative_evidence_desk.planted_corpus import _NOW, review_store
from tests.alternative_evidence_desk.review_dossiers import _submission, answer_body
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
    rerun = _run(service, wait_seconds=1, road_id=answer["road_id"])  # held: its briefs again
    again = _run(service, wait_seconds=1, **_inputs(service, "analysts"))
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
    assert _run(second, wait_seconds=1, road_id=stopped["road_id"])["step"] == "briefs"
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


def _answer_the_briefs(service: Any, held: dict[str, Any]) -> list[Path]:
    """Each Analyst's answer, written to its bundle's answer file by the planted analyst."""
    from tests.alternative_evidence_desk.planted_corpus import _CitingActor

    adapter = service.review.evidence_task_adapter
    task = UUID(held["evidence"]["prepared_task_id"])
    actor = _CitingActor()
    folders = []
    for bundle in held["analyst_bundles"]:
        packet = adapter.prepared_packet(task, now=service.review.clock(), unit_id=bundle["unit"])
        folder = Path(bundle["bundle_directory"])
        answer = actor(packet=packet).answer.model_dump(mode="json")
        (folder / "answer.json").write_text(json.dumps(answer), encoding="utf-8")
        folders.append(folder)
    return folders


def _submit(service: Any, folder: Path) -> dict[str, Any]:
    """The bundle's answer sent by its route, as `bundle submit` sends it."""
    answer = json.loads((folder / "answer.json").read_text("utf-8"))
    return _execute(
        service, "AGENT_ANSWER_SUBMIT", bundle_directory=str(folder), agent_answer=answer
    )


def _received(service: Any, road_id: str) -> int:
    """How many answers the road's inbox recorded, each content once."""
    ledger = service.session.operations.roads.ledger
    rows = ledger._log().read(
        "SELECT COUNT(*) FROM event WHERE type = 'road.answer' AND subject_id = ?", (road_id,)
    )
    return int(rows[0][0])


_MOVED_ON = "blake3:" + "0" * 64
"""A review the book's newest read names once today's dossier has moved on: never the road's."""


def _settled(service: Any, road_id: str, step: str) -> Any:
    """The road's checkpoint once the Host's own Tasks and wakes moved it to `step`."""
    ledger = service.session.operations.roads.ledger
    for _turn in range(12):
        service.drain()
        service.session.activity.drain_wakes()
        state = ledger.read(road_id)
        if state.ended is not None or (state.checkpoint and state.checkpoint[2] == step):
            return state
    return ledger.read(road_id)


@pytest.mark.proves("product_host.a_road_admits_each_finished_step_once")
def test_four_analyst_answers_at_once_are_accepted_and_the_road_goes_on_to_the_cro(
    host: Any, admitted: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Analysts' answers sent at once are each ACCEPTED, none meets a busy workspace, and the
    road files them and prepares the CRO's bundle with no agent call after the last."""
    from alphalattice.control.product_host.composition import evidence_road
    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        PortfolioResearchOperations,
    )

    given: list[list[str]] = []
    publishing: list[dict[str, Any]] = []
    continued = evidence_road.review_continue

    def checked(*args: Any, answers: Any = None, **kwargs: Any) -> Any:
        given.append(sorted(str(folder) for folder in answers))  # never a folder search
        final = continued(*args, answers=answers, **kwargs)
        if final.get("status") == "REVIEW_PUBLISHED":  # the filing the ending walk took
            publishing.extend(final.get("receipts") or [])
        return final

    monkeypatch.setattr(evidence_road, "review_continue", checked)
    service = host()
    _sub_agents_read(service)
    answer = _run(service, **_inputs(service, "inbox"))
    assert answer["status"] == "JUDGEMENT", answer
    folders = _answer_the_briefs(service, answer["checkpoint"])
    sends = [folders[n % len(folders)] for n in range(4)]  # the seed's book has one unit
    with ThreadPoolExecutor(len(sends)) as each:
        sent = list(each.map(lambda folder: _submit(service, folder), sends))
    assert [one["status"] for one in sent] == ["ACCEPTED"] * len(sends), sent
    state = _settled(service, answer["road_id"], "analyses")
    assert state.checkpoint is not None and state.checkpoint[1:3] == ("JUDGEMENT", "analyses")
    assert _received(service, answer["road_id"]) == len(folders)
    cro = Path(state.checkpoint[3]["cro_bundle"]["bundle_directory"])
    book = answer["checkpoint"]["book"]["result_hash"]
    code, dossier = service.request(f"/api/cro/dossier?result_hash={book}")
    assert code == 200, dossier
    review = answer_body(dossier["dossier"], _submission().model_dump(mode="json"))
    (cro / "answer.json").write_text(json.dumps(review), encoding="utf-8")
    execute, moving = PortfolioResearchOperations.execute, [True]

    def moved_on(operations: Any, request: Any, **kwargs: Any) -> Any:
        body = execute(operations, request, **kwargs)
        newest = request.result_hash and not request.review_publication_hash  # by book alone
        if moving[0] and request.operation == "EVIDENCE_CRO" and newest:
            return {**body, "review_publication_hash": _MOVED_ON}  # the book's newest is another
        return body

    monkeypatch.setattr(PortfolioResearchOperations, "execute", moved_on)
    received = _execute(
        service, "AGENT_ANSWER_SUBMIT", bundle_directory=str(cro), agent_answer=review
    )
    assert received["status"] == "ACCEPTED", received
    ended = _settled(service, answer["road_id"], "publication")
    assert service.evidence_cro(book)["review_publication_hash"] == _MOVED_ON  # by book alone
    moving[0] = False
    assert (ended.ended, (ended.ended_refs or {}).get("status")) == ("ENDED", "REVIEW_PUBLISHED")
    view = service.evidence_cro(book)
    assert view["state"] == "REVIEW_PUBLISHED"
    published = (ended.ended_refs or {}).get("publication") or {}
    assert published.get("review_publication_hash") == view["review_publication_hash"], published
    # The ending walk took the CRO's REUSED_EXACT receipt: no Task to read back, its own hash.
    (receipt,) = [one for one in publishing if one.get("agent_role") == "CRO"]
    assert receipt["task_id"] is None, receipt
    assert receipt["review_publication_hash"] == published["review_publication_hash"], receipt
    registry = service.session.operations.workspace_session.task_control_registry
    (task,) = [t for t in registry.tasks() if t.task_kind == "chief_risk_officer.portfolio_review"]
    status = _execute(service, "STATUS", task_id=task.task_id)
    assert status["artifact"]["artifact_hash"] == published["review_publication_hash"], status
    # A filing that waits on its Task is walked again at that Task's end, with the same folders.
    filed = [one for n, one in enumerate(given) if n == 0 or one != given[n - 1]]
    assert filed == [sorted(str(folder) for folder in folders), [str(cro)]], given


@pytest.mark.proves("product_host.a_road_admits_each_finished_step_once")
def test_an_answer_received_and_not_filed_is_filed_by_the_start_replay(
    host: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An Analyst's answer the road received but did not file, as when the Host stops first, is
    filed by the Host's start replay from the road's ledger, with no second send."""
    from alphalattice.control.product_host.composition.workspace_activity import (
        WorkspaceActivity,
    )

    service = host()
    _sub_agents_read(service)
    answer = _run(service, **_inputs(service, "replay-inbox"))
    assert answer["status"] == "JUDGEMENT", answer
    folders = _answer_the_briefs(service, answer["checkpoint"])
    roads = service.session.operations.roads
    with monkeypatch.context() as patch:  # the wake thread never files it
        patch.setattr(WorkspaceActivity, "queue_road_advance", lambda *_: None)
        assert [_submit(service, folder)["status"] for folder in folders] == ["ACCEPTED"]
        service.session.activity.drain_wakes()
    assert roads.ledger.read(answer["road_id"]).checkpoint[2] == "briefs"
    service.session.activity.replay_wakes()  # what a restarted Host runs at its start
    state = _settled(service, answer["road_id"], "analyses")
    assert state.checkpoint is not None and state.checkpoint[1:3] == ("JUDGEMENT", "analyses")
    assert _received(service, answer["road_id"]) == len(folders)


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


@pytest.mark.proves("product_host.a_road_admits_each_finished_step_once")
def test_a_late_replay_moves_no_answer_back_and_the_filing_names_its_submitter(
    host: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A resend of an earlier answer whose way to the inbox overlaps its correction's acceptance
    is acknowledged and moves nothing back, and the road files the folder's answer under the
    Session that sent it."""
    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        PortfolioResearchOperations,
    )
    from alphalattice.control.product_host.composition.workspace_activity import (
        WorkspaceActivity,
    )
    from alphalattice.interface.local_application.cli_contract import (
        REQUEST_PROVENANCE,
        RequestProvenance,
    )

    service = host()
    _sub_agents_read(service)
    answer = _run(service, **_inputs(service, "replay-order"))
    (folder,) = _answer_the_briefs(service, answer["checkpoint"])
    first = json.loads((folder / "answer.json").read_text("utf-8"))
    second = json.loads(json.dumps(first))
    second["findings"][0]["summary"] += " Restated."
    roads, sent = service.session.operations.roads, RequestProvenance("codex", "thread-a1")
    with monkeypatch.context() as patch:  # the road files nothing until the replay below
        patch.setattr(WorkspaceActivity, "queue_road_advance", lambda *_: None)
        token = REQUEST_PROVENANCE.set(sent)
        try:
            assert _submit(service, folder)["status"] == "ACCEPTED"
            receive, observed, corrected = Roads.receive, threading.Event(), threading.Event()

            def overlapped(owner: Any, *args: Any, **kwargs: Any) -> Any:
                if threading.current_thread().name == "late-resend":
                    observed.set()  # the first answer, sent again, is on its way to the inbox
                    corrected.wait(30)
                return receive(owner, *args, **kwargs)

            patch.setattr(Roads, "receive", overlapped)
            late: list[dict[str, Any]] = []

            def resent() -> None:
                late.append(
                    _execute(
                        service,
                        "AGENT_ANSWER_SUBMIT",
                        bundle_directory=str(folder),
                        agent_answer=first,
                    )
                )

            resend = threading.Thread(
                target=contextvars.copy_context().run, args=(resent,), name="late-resend"
            )
            resend.start()
            assert observed.wait(30)
            (folder / "answer.json").write_text(json.dumps(second), encoding="utf-8")
            assert _submit(service, folder)["status"] == "ACCEPTED"
            corrected.set()
            resend.join(30)
        finally:
            REQUEST_PROVENANCE.reset(token)
    assert late and late[0]["status"] == "ACCEPTED", late
    held = roads.ledger.read(answer["road_id"])
    key = os.path.normcase(os.path.abspath(folder))
    assert held.inbox[key] == folder_answer(str(folder))[1]
    sender = held.submitters[key]
    assert (sender["agent_vendor"], sender["agent_session"]) == ("codex", "thread-a1"), sender
    stamped: list[Any] = []
    execute = PortfolioResearchOperations.execute

    def observed(operations: Any, request: Any, **kwargs: Any) -> Any:
        if FILING.get() and request.operation == "AGENT_ANSWER_SUBMIT":
            stamped.append(REQUEST_PROVENANCE.get())  # the Session the filing runs under
        return execute(operations, request, **kwargs)

    monkeypatch.setattr(PortfolioResearchOperations, "execute", observed)
    service.session.activity.replay_wakes()
    state = _settled(service, answer["road_id"], "analyses")
    assert state.checkpoint is not None and state.checkpoint[1:3] == ("JUDGEMENT", "analyses")
    assert stamped and None not in stamped  # no filing ran without its submitter
    assert {(run.vendor, run.session) for run in stamped} == {("codex", "thread-a1")}


@pytest.mark.proves("product_host.a_road_admits_each_finished_step_once")
def test_an_answer_a_held_gate_refused_to_file_is_filed_when_the_gate_is_let_go(
    host: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A filing that met a held workspace gate on both attempts leaves the road held with the
    answer kept, and the gate's release alone, with no other event, files it."""
    from alphalattice.control.product_host.composition import host_answer_submission

    service = host()
    _sub_agents_read(service)
    answer = _run(service, **_inputs(service, "gate-release"))
    folders = _answer_the_briefs(service, answer["checkpoint"])
    monkeypatch.setattr(host_answer_submission, "SUBMISSION_WAIT_SECONDS", 1.0)
    held, let_go = threading.Event(), threading.Event()

    def writer() -> None:  # a foreground writer that holds the gate past both filings' bounds
        with service.session.activity.gate.hold():
            held.set()
            let_go.wait(60)

    foreground = threading.Thread(target=writer, name="foreground-writer")
    foreground.start()
    assert held.wait(30)
    try:
        assert [_submit(service, folder)["status"] for folder in folders] == ["ACCEPTED"]
        service.session.activity.drain_wakes()
        state = service.session.operations.roads.ledger.read(answer["road_id"])
        assert state.checkpoint is not None and state.checkpoint[1:3] == ("JUDGEMENT", "briefs")
    finally:
        let_go.set()
        foreground.join(30)
    state = _settled(service, answer["road_id"], "analyses")
    assert state.checkpoint is not None and state.checkpoint[1:3] == ("JUDGEMENT", "analyses")
