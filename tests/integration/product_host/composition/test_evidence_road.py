"""The evidence-review road walked by the real Host over a published development book.

Integration: the road's walk issues the review's real operations to the Host's operation owner,
admits real Tasks through its dispatcher and records its events in the Host's log; a unit test
cannot hold Task Control's joins, the owners' REUSED_EXACT or the log's events together.
"""

from __future__ import annotations

import contextlib
import contextvars
import dataclasses
import importlib.util
import json
import os
import re
import shlex
import shutil
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final, cast
from uuid import UUID, uuid4

import pytest

from alphalattice.control.product_host.composition import session_wakes
from alphalattice.control.product_host.composition.goals import AnalystOfferChanged
from alphalattice.control.product_host.composition.research_experiment_plan import (
    review_requests,
    review_road_start,
)
from alphalattice.control.product_host.composition.roads import FILING, Roads, folder_answer
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.evidence.alternative_evidence.runtime.task_adapter import (
    AlternativeEvidenceDocumentTaskAdapter,
)
from alphalattice.interface.local_application import answer_heads, client
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
    command,
    outcome_of,
)
from alphalattice.interface.local_application.dispatcher import LocalBackgroundDispatcher
from alphalattice.interface.local_application.goals import GoalSession, decision_hash
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
    validate_request_document,
)
from alphalattice.interface.local_application.questions import (
    ANALYST_READS_QUESTION,
    PersonConfirmation,
)
from alphalattice.investment.portfolio_strategy_lab.application.advancement_task import (
    ADVANCEMENT_TASK_KIND,
)
from alphalattice.kernel.door.decisions import question_key
from alphalattice.oversight.chief_risk_officer.decision.book_evidence import BookSelector
from alphalattice.protocols.actor_execution.bundles import bundle_directory_key
from tests._support.identity_fixtures import fixture_digest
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
def host(tmp_path: Path, http_book: Any, native_host_services: None) -> Iterator[Any]:
    """Start Hosts on one workspace and clock, each stopped at the test's end."""
    workspace, report = http_book
    authority = build_authority(tmp_path=tmp_path, report=report, model_authority_admitted=False)
    now, started = [_NOW], []

    def start(spelling: Path = workspace, *, workspace_artifacts: bool = False) -> Any:
        admitted = authority
        if workspace_artifacts:
            from tests.alternative_evidence_desk.planted_corpus import _runtime

            runtime = _runtime(spelling / "runtime")
            admitted = dataclasses.replace(
                authority,
                artifacts=runtime.artifacts,
                evidence_runtime=runtime,
                evidence_publications=runtime.publications,
            )
        started.append(start_service(spelling, admitted, tmp_path, clock=lambda: now[0]))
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
    """Seed a scoped answer as each fixture road is approved, before its walk starts."""
    from alphalattice.control.product_host.composition.evidence_review_bundles import (
        set_analyst_reads,
    )
    from alphalattice.interface.local_application.questions import AnalystReadLimit

    ledger = service.session.operations.roads.ledger
    approve = ledger.approve

    def approved(*args: Any, **kwargs: Any) -> str:
        road_id = approve(*args, **kwargs)
        if kwargs.get("road_id") is None:
            set_analyst_reads(
                service.session.workspace,
                mode="SUBAGENTS",
                bundles=8,
                relayed_by=None,
                issued=AnalystReadLimit(f"road:{road_id}", 8, 60),
            )
        return road_id

    ledger.approve = approved


def _place(service: Any, *parts: str) -> Path:
    """A folder of the road's inside the workspace it reviews, where a road keeps its folders."""
    return Path(service.session.workspace).joinpath("output", *parts)


def _inputs(service: Any, folder: str, **more: Any) -> dict[str, Any]:
    return {
        "road": "evidence-review",
        "road_inputs": {
            "strategy_package_id": TEST_PACKAGE.strategy_id,
            "bundle_directory": str(_place(service, folder)),
            **more,
        },
    }


def _each_issuer_files(get: Any) -> Any:
    """The recorded transport's `get`, with three filings of each issuer's own."""

    def filings(url: str, *, maximum_bytes: int) -> Any:
        response = get(url, maximum_bytes=maximum_bytes)
        if "/submissions/" not in url:
            return response
        cik, days = Path(url).stem.removeprefix("CIK"), range(1, 4)
        recent = {
            "accessionNumber": [f"{cik}-26-{day:06d}" for day in days],
            "filingDate": [(_NOW - timedelta(days=day)).date().isoformat() for day in days],
            "acceptanceDateTime": [(_NOW - timedelta(days=day)).isoformat() for day in days],
            "form": ["8-K"] * 3,
            "primaryDocument": [f"filing{day}.htm" for day in days],
        }
        return response.model_copy(
            update={"content": json.dumps({"filings": {"recent": recent}}).encode()}
        )

    return filings


def _review_and_close(
    service: Any,
    workspace: Path,
    goal_id: str,
    task: UUID,
    status: dict[str, Any],
    ranking_hash: str,
    limit: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A prepared trial's one brief, one committee pass and closed goal: its floor and counts."""
    from alphalattice.control.product_host.composition import committee

    operations = service.session.operations
    offer = status["next_requests"]["analyst_bundle"]
    assert offer["tryout_ranking_hash"] == ranking_hash
    assert offer["task_id"] == str(task)
    tasks = operations.workspace_session.task_control_registry
    request = validate_request_document(offer).to_operation_request()
    issued = operations.execute(request, caller="EXTERNAL_AUTOMATION")
    assert issued["status"] == "AGENT_BUNDLE_READY", issued
    assert not issued.get("parts") and not issued.get("person_questions")
    client._write_bundle(
        Path(offer["bundle_directory"]), issued, workspace, prefix=("alphalattice",)
    )
    folders = _answer_the_briefs(
        service,
        {
            "evidence": {"prepared_task_id": str(task)},
            "analyst_bundles": [offer | {"unit": "u01"}],
        },
    )
    submitted = _member_submits(service, folders[0], "tryout-lead")
    assert submitted.get("task_id"), submitted
    operations.dispatcher.drain_for_tests()
    analysis = UUID(submitted["task_id"])
    assert tasks.task(analysis).input.payload["tryout_document_limit"] == limit
    checked = _execute(service, "STATUS", task_id=analysis)
    assert checked["lifecycle"] == "SUCCEEDED", checked
    opened = _execute(service, "COMMITTEE_OPEN", update_task_id=analysis)
    assert opened["next_action"] == "START_THE_MEMBERS_THEN_SEND_YOUR_STANCE", opened
    cro = _execute(
        service,
        "AGENT_BUNDLE_PREPARE",
        agent_role="CRO",
        task_id=analysis,
        bundle_directory=str(workspace / "output" / "cro"),
    )
    assert cro["status"] == "AGENT_BUNDLE_READY", cro
    assert " ".join(status["coverage"].split()) in " ".join(
        " ".join(item["text"] for item in cro["files"]).split()
    )
    floor = committee.floor_of(operations.goals.store, str(analysis))
    assert floor is not None

    def tell(offer: dict[str, Any]) -> None:
        given = {
            **offer,
            "committee_message": {**offer["committee_message"], "text": "I read the scope."},
        }
        sent = operations.execute(
            validate_request_document(given).to_operation_request(),
            caller="EXTERNAL_AUTOMATION",
        )
        assert sent["status"] == "COMMITTEE_MESSAGE_ACCEPTED", sent

    for role in committee.ROLES:
        member = REQUEST_PROVENANCE.set(
            RequestProvenance("codex", "tryout-lead" if role == "PM" else f"trial-{role}")
        )
        try:
            step = _execute(
                service,
                "COMMITTEE_READ",
                update_task_id=analysis,
                committee_role=role,
                committee_key=floor.key(role),
            )
            tell(step["next_requests"]["stance"])
        finally:
            REQUEST_PROVENANCE.reset(member)
    settled = _execute(
        service,
        "COMMITTEE_READ",
        update_task_id=analysis,
        committee_role="PM",
        committee_key=floor.key("PM"),
    )
    tell(settled["next_requests"]["verdict:PROCEED"])
    closed = _execute(service, "COMMITTEE_READ", update_task_id=analysis)
    assert closed["stage"] == "CLOSED", closed
    counts = {
        key: closed["tryout_review"][key]
        for key in ("holdings", "units", "analyst_bundles", "floor_passes")
    }
    assert counts == {"holdings": 8, "units": 1, "analyst_bundles": 1, "floor_passes": 1}
    trial = operations.goals.store.head(UUID(goal_id))
    assert trial is not None
    completed = _execute(
        service,
        "GOAL_SUBMIT",
        goal_id=trial.goal_id,
        goal_submission={
            "outcome": "ACHIEVED",
            "summary": "The trial review was published.",
            "criteria": [
                {"criterion_id": item.criterion_id, "answer": "MET", "evidence": ["review"]}
                for item in trial.declaration.criteria
            ],
            "references": [
                {
                    "reference_id": "review",
                    "label": "Trial committee report",
                    "stage": "EVIDENCE_CRO",
                    "request": {"operation": "COMMITTEE_READ", "update_task_id": str(analysis)},
                }
            ],
            "deliverables": [{"deliverable_id": "result", "references": ["review"]}],
        },
    )
    assert completed["state"] == "COMPLETE", completed
    return closed, counts


def _open_trial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any, sentence: str
) -> SimpleNamespace:
    """An empty project, and `tryout run` as an agent's session sends it with the person's
    `sentence`: the Host it starts runs here, on recorded prices and filings, with the network's
    own control deciding."""
    from alphalattice.control.product_host.composition import entry, evidence_authority_setup
    from alphalattice.control.product_host.composition.local_web_session import (
        LocalPortfolioWebSession,
    )
    from alphalattice.evidence.alternative_evidence.sources.admission import admit_official_source
    from alphalattice.foundation.data_layer import history
    from alphalattice.foundation.market_data_ops.sources.tryout import (
        TRYOUT_LISTINGS,
        TRYOUT_WINDOW,
    )
    from alphalattice.interface.local_application import thin_cli
    from tests.alternative_evidence_desk.sec_fixture_transport import (
        SecFixtureTransport,
        fixture_sec_read,
    )
    from tests.workspace_maintenance.local_data_provider import trial_provider

    names = [row.symbol for row in TRYOUT_LISTINGS]
    transport = SecFixtureTransport()
    get = _each_issuer_files(transport.get)

    def filed(url: str, *, maximum_bytes: int) -> Any:
        """The recorded filings, for every issuer on the trial's list."""
        response = get(url, maximum_bytes=maximum_bytes)
        if not url.endswith("company_tickers.json"):
            return response
        issuers = {
            str(index): {"cik_str": 9_300_000 + index, "ticker": name, "title": name}
            for index, name in enumerate(names)
        }
        return response.model_copy(update={"content": json.dumps(issuers).encode()})

    monkeypatch.setattr(transport, "get", filed)
    found = importlib.util.find_spec  # the planted models encode, so the library is not installed
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name, *rest: object() if name == "fastembed" else found(name, *rest),
    )
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "0")  # every source here is recorded
    monkeypatch.setattr(evidence_authority_setup, "install_missing_packs", lambda *_, **__: ())
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.setenv("CODEX_THREAD_ID", "tryout-lead")
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    trial = SimpleNamespace(
        project=project, workspace=project / "workspaces" / "tryout-1", hosts=[], now=[_NOW]
    )

    def start_host(chosen: Path) -> Any:
        """The Host the command starts."""
        assert chosen == trial.workspace and not trial.hosts
        source = admit_official_source(
            network_consent=True,
            transport=transport,
            workspace_root=chosen,
            now=_NOW,
            read_observations=fixture_sec_read,
            tryout=True,
        )
        host = LocalPortfolioWebSession.from_workspace(
            chosen, clock=lambda: trial.now[0], official_source=source
        )
        host.data_provider = trial_provider(
            now=_NOW, start=_NOW.date() - TRYOUT_WINDOW - timedelta(days=30)
        )
        host.start()
        trial.hosts.append(host)
        return thin_cli.HostStartOutcome.READY

    def run(said: str | None = sentence) -> dict[str, Any]:
        """`tryout run`, as the agent sends it, with the person's sentence when there is one."""
        named = [] if said is None else ["--sentence", said]
        entry.main(["--view", "full", "tryout", "run", *named])
        envelope = json.loads(capsys.readouterr().out)
        return envelope["data"] or envelope

    monkeypatch.setattr(thin_cli, "start_host", start_host)
    history.release_history()  # this file's fixture holds the data root, as a running Host would
    trial.run, trial.names, trial.transport = run, names, transport
    return trial


@contextmanager
def _trials_agent(trial: SimpleNamespace, goal_id: str) -> Iterator[Any]:
    """The trial's agent, sending an offered request as it stands and seeing its work end."""
    operations = trial.hosts[0].operations
    token = REQUEST_PROVENANCE.set(RequestProvenance("codex", "tryout-lead", goal_id=goal_id))

    def send(offer: dict[str, Any]) -> dict[str, Any]:
        sent = operations.execute(
            validate_request_document(offer).to_operation_request(), caller="EXTERNAL_AUTOMATION"
        )
        operations.dispatcher.drain_for_tests()
        return sent

    try:
        yield send
    finally:
        REQUEST_PROVENANCE.reset(token)
        for host in trial.hosts:
            host.stop()


@pytest.mark.proves("product_host.a_trial_goes_from_an_empty_folder_to_its_report")
def test_a_trial_goes_from_an_empty_folder_to_its_report(
    tmp_path: Path,
    native_host_services: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: Any,
    record_property: Any,
) -> None:
    """From an empty folder and the person's sentence alone, the agent takes a trial to its report
    by the steps the Host offers, and what the sentence opened closes with it.
    The standalone trial has no review road, so STATUS offers its one bound Analyst preparation."""
    from alphalattice.control.product_host.composition.evidence_source_ways import install_offer
    from alphalattice.control.product_host.composition.research_workspace import (
        select_tryout_workspace,
    )
    from alphalattice.control.workspace_runtime.network_access import network_access
    from alphalattice.evidence.alternative_evidence.sources.admission import (
        admit_workspace_source,
        evidence_source_consent,
    )
    from alphalattice.evidence.alternative_evidence.sources.sec_edgar import (
        HttpxSecOfficialTransport,
    )
    from alphalattice.foundation.feature_engine.producers.base_materializer import (
        BaseFeatureMaterializer,
    )
    from alphalattice.interface.local_application.goals import FIRST_USE_HOURS
    from tests.alternative_evidence_desk.review_http_support import _Service

    trial = _open_trial(tmp_path, monkeypatch, capsys, "Show me a five-minute trial.")
    began, workspace = time.perf_counter(), trial.workspace

    def phase(name: str) -> None:
        """Record in the test's report how long the trial took to the end of this phase."""
        record_property(f"seconds_to_{name}", round(time.perf_counter() - began, 1))

    opened = trial.run()
    assert opened.get("task_id"), opened  # its prices are on their way, with nothing asked
    assert opened["network_use"]["under"] == "TRYOUT_DELEGATION"
    goal_id, host = opened["goal_id"], trial.hosts[0]
    delegation = f"tryout-goal:{goal_id}"
    size = opened["preparation"]["resource_estimate"]["basis_details"]
    assert (size["plan_units"], size["size_basis"]) == (len(trial.names), "PLAN_SIZE")
    assert network_access(workspace, now=_NOW).set_by["delegation"] == delegation
    assert evidence_source_consent(workspace).actor == delegation
    assert not (workspace / "artifacts/product-host/goals").exists(), "a goal stands in the log"
    # The official client itself: a source admitted inside the trial's hours sends nothing after.
    sent: list[str] = []
    clock = [_NOW]
    with monkeypatch.context() as recorded:
        recorded.setattr(HttpxSecOfficialTransport, "get", lambda _, url, **__: sent.append(url))
        source = admit_workspace_source(workspace, {}, clock=lambda: clock[0], tryout=True).source
        assert source is not None
        source._transport.get("inside", maximum_bytes=1)
        clock[0] += timedelta(hours=FIRST_USE_HOURS)
        with pytest.raises(ValueError, match=r"alternative_evidence\.network_disabled"):
            source._transport.get("after", maximum_bytes=1)
        source.close()
    assert sent == ["inside"]
    with _trials_agent(trial, goal_id) as send:
        service = _Service(host, tmp_path)
        host.operations.dispatcher.drain_for_tests()
        phase("prices")
        ranked = trial.run()
        phase("ranking")
        ranking = ranked["tryout_ranking"]
        assert sorted(row["symbol"] for row in ranking["ranking"]) == sorted(trial.names)
        assert ranking["formation_date"] == opened["preparation"]["target_session"]
        evidence = ranked["next_requests"]["evidence"]
        monkeypatch.setattr(
            BaseFeatureMaterializer,
            "materialize_listing",
            lambda *_, **__: pytest.fail("the trial ranked twice"),
        )
        assert trial.run()["tryout_ranking"] == ranking
        needed = send(evidence)
        assert needed["failure_code"] == "product_host.evidence_task_adapter_absent", needed
        install = needed["next_requests"]["install"]
        top = " ".join(row["symbol"] for row in ranking["ranking"][:8])
        assert f"--entities {top} " in install["evidence_setup"]
        quiet = shlex.split(install["evidence_setup"])  # no other eight: the review reads these
        assert install_offer(workspace, None, authored=False, after=quiet) == {}
        ninth, fetched = ranking["ranking"][8]["symbol"], len(trial.transport.calls)
        beyond = install["evidence_setup"].replace(f"--entities {top} ", f"--entities {ninth} ")
        asks = beyond.replace("--network-consent --install", "--preflight")  # starts no Task
        named = send({**install, "evidence_setup": asks})
        assert named["failure_code"] == "evidence_review.entity_scope_outside_universe", named
        assert len(trial.transport.calls) == fetched  # never reviewed, so nothing was read
        installed = send(install)
        assert installed.get("task_id"), installed
        status = _execute(service, "STATUS", task_id=UUID(installed["task_id"]))
        assert status["lifecycle"] == "SUCCEEDED", status
        phase("sources")
        prepared = send(evidence)
        assert prepared.get("task_id"), prepared
        task = UUID(prepared["task_id"])
        status = _execute(service, "STATUS", task_id=task)
        assert status["lifecycle"] == "SUCCEEDED", status
        phase("evidence")
        closed, _counts = _review_and_close(
            service, workspace, goal_id, task, status, evidence["tryout_ranking_hash"], 3
        )
        phase("report")
        assert closed["coverage"].startswith("Review scope: 8 holdings.")
        done = "the prices of 101 stocks and the SEC filings found for the 8 it reviewed"
        assert done in closed["tryout_review"]["read"]
        assert not network_access(workspace, now=_NOW).allowed
        assert evidence_source_consent(workspace).actor == "DEFAULT"
        following = select_tryout_workspace(trial.project, None)
        assert following.name == "tryout-2"  # another trial is another sentence's
        assert not network_access(following, now=_NOW).allowed


@pytest.mark.proves("product_host.a_trials_delegation_opens_nothing_beyond_its_sentence_and_hours")
@pytest.mark.parametrize(
    ("case", "answered"),
    [
        ("no-trial-named", "local_application.network_access_human_only"),
        ("stopped-before", "WORKSPACE_CONTROL"),  # the person's own setting, which they alone lift
        ("past-its-hours", "local_application.network_access_human_only"),
    ],
)
def test_a_trial_opens_nothing_its_sentence_did_not_ask_for(
    tmp_path: Path,
    native_host_services: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: Any,
    case: str,
    answered: str,
) -> None:
    """Another sentence, the person's earlier stop, or the day's end leaves a trial's network
    and SEC budget closed to its agent."""
    from alphalattice.control.product_host.composition.research_workspace import (
        initialize_research_workspace,
    )
    from alphalattice.control.product_host.data_preparation.application import (
        WorkspacePreparationCommand,
    )
    from alphalattice.control.workspace_runtime.network_access import network_access
    from alphalattice.evidence.alternative_evidence.sources.admission import (
        evidence_source_consent,
        set_workspace_network,
    )
    from alphalattice.interface.local_application.goals import FIRST_USE_HOURS

    asked = "Show me what this does." if case == "no-trial-named" else "Show me a trial."
    trial = _open_trial(tmp_path, monkeypatch, capsys, asked)
    if case == "stopped-before":
        initialize_research_workspace(trial.workspace, purpose="TRYOUT")
        set_workspace_network(trial.workspace, enabled=False, now=_NOW)
    if case == "past-its-hours":  # its prices are admitted, and the day passes before they begin
        begin = WorkspacePreparationCommand.execute

        def a_day_later(command: Any, task_id: UUID, **sent: Any) -> None:
            trial.now[0] = _NOW + timedelta(hours=FIRST_USE_HOURS)
            begin(command, task_id, **sent)

        monkeypatch.setattr(WorkspacePreparationCommand, "execute", a_day_later)
    opened = trial.run()
    with _trials_agent(trial, opened["goal_id"]) as send:
        if case == "past-its-hours":
            trial.hosts[0].operations.dispatcher.drain_for_tests()
            opened = trial.run()
            assert opened["status"] == "BLOCKED", opened
            assert opened["next_action"] == "ASK_A_PERSON_TO_ALLOW_NETWORK_ACCESS"
        elif case == "stopped-before":
            assert not opened.get("task_id") and "set" not in opened["next_requests"], opened
            (question,) = opened["person_questions"]
            access = opened["preparation"]["source_access"]["network_access"]
            assert (access["decided_by"], opened["detail"]) == (answered, access["detail"])
            assert question["code"] == "network.workspace_access" and question["question_id"]
        else:
            assert not opened.get("task_id") and "set" in opened["next_requests"], opened
        if case == "no-trial-named":
            # A revision is refused for a trial, so its opening names and offers none.
            assert "submit" in opened["claim"] and "revise" not in opened["claim"]
            shown = send({"operation": "GOAL_SHOW", "goal_id": opened["goal_id"]})
            assert "submit" in shown["next_requests"] and "revise" not in shown["next_requests"]
            # Nor can the agent say the sentence in the person's place.
            goal = trial.hosts[0].operations.goals.store.tryout()
            declared = goal.declaration.model_dump(mode="json")
            # Refused as a revision, whatever it declares: a trial's own criteria come at opening.
            many = [{"criterion_id": f"own-{n}", "text": "Mine."} for n in range(18)]
            for change in ({"objective": "Show me a five-minute trial."}, {"criteria": many}):
                named = send(
                    {
                        "operation": "GOAL_REVISE",
                        "goal_id": opened["goal_id"],
                        "goal_hash": opened["goal_hash"],
                        "goal_declaration": {**declared, **change},
                        "change_reason": "Named the trial",
                    }
                )
                assert named["failure_code"] == "tryout.goal_is_not_revised", named
            # Opened by its id, it is read directly: no other goal of the workspace is searched.
            again = {"operation": "GOAL_OPEN", "goal_id": opened["goal_id"]}
            with monkeypatch.context() as direct:
                direct.setattr(type(trial.hosts[0].operations.goals.store), "tryout", pytest.fail)
                reopened = send({**again, "goal_declaration": declared})
            assert reopened["status"] == "REUSED_EXACT", reopened
        said = send({"operation": "NETWORK_ACCESS_SET", "network_enabled": True})
        assert (said.get("failure_code") or said["decided_by"]) == answered, said
        assert not network_access(trial.workspace, now=trial.now[0]).allowed
        assert not evidence_source_consent(trial.workspace).actor.startswith("tryout-goal:")


@pytest.mark.proves("product_host.a_trials_delegation_opens_nothing_beyond_its_sentence_and_hours")
@pytest.mark.parametrize(
    ("said", "goes_on"),
    [
        pytest.param("Show me a trial.", True, id="asks"),
        pytest.param(None, True, id="says-nothing"),
        pytest.param("Don't show me a five-minute trial.", False, id="declines"),
    ],
)
def test_a_stopped_trial_goes_on_by_what_is_said_now(
    tmp_path: Path,
    native_host_services: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: Any,
    said: str | None,
    goes_on: bool,
) -> None:
    """A trial the person asked for stopped once its network was open. Run again, it takes its SEC
    budget and its prices unless they now say something else, which ends neither it nor its yes."""
    from alphalattice.control.workspace_runtime.network_access import network_access
    from alphalattice.evidence.alternative_evidence.sources.admission import (
        evidence_source_consent,
    )
    from alphalattice.interface.local_application.client import LocalResearchClient

    trial = _open_trial(tmp_path, monkeypatch, capsys, "Show me a trial.")
    request = LocalResearchClient.request

    def stopped(client: Any, document: dict[str, Any], **options: Any) -> dict[str, Any]:
        if document["operation"] == "EVIDENCE_CONSENT_SET":
            return {"status": "REFUSED", "failure_code": "local_client.host_unreachable"}
        return request(client, document, **options)

    with monkeypatch.context() as cut:
        cut.setattr(LocalResearchClient, "request", stopped)
        first = trial.run()
    with _trials_agent(trial, first["goal_id"]):
        assert network_access(trial.workspace, now=_NOW).allowed and not first.get("task_id")
        again = trial.run(said)
        budget = evidence_source_consent(trial.workspace).actor
        assert again["goal_id"] == first["goal_id"]
        assert (bool(again.get("task_id")), budget != "DEFAULT") == (goes_on, goes_on), again
        assert ("delegation" in again) is goes_on
        assert goes_on or trial.run().get("task_id")  # asked again, it goes on under the same yes


@pytest.mark.proves("product_host.tryout_reviews_one_unit_and_one_floor_pass")
@pytest.mark.parametrize("official", [False, True], ids=["recorded", "official"])
def test_a_tryout_reads_one_ranked_unit_and_closes_one_committee_pass(
    tmp_path: Path, native_host_services: None, monkeypatch: pytest.MonkeyPatch, official: bool
) -> None:
    """A sealed illustrative ranking follows the recorded Evidence and committee route."""
    from alphalattice.capabilities.domain_contracts.identity import canonical_json
    from alphalattice.control.product_host.composition.evidence_review_application import (
        AlternativeEvidenceRefreshCommand,
    )
    from alphalattice.control.product_host.composition.evidence_review_workspace import (
        live_evidence_policy,
    )
    from alphalattice.control.product_host.composition.evidence_tryout import TryoutSelector
    from alphalattice.control.product_host.composition.research_workspace import (
        ResearchWorkspaceManifest,
        publish_research_workspace_manifest,
    )
    from alphalattice.control.workspace_runtime.network_access import NetworkAccess
    from alphalattice.evidence.alternative_evidence.contracts import seal_contract
    from alphalattice.evidence.alternative_evidence.sources.admission import TrialSecEdgarSource
    from alphalattice.investment.portfolio_strategy_lab.publication.artifacts import (
        PortfolioResearchArtifactStore,
    )
    from alphalattice.kernel.egress import held_offline
    from tests._support.identity_fixtures import fixture_digest
    from tests.alternative_evidence_desk.sec_fixture_transport import (
        SecFixtureTransport,
        fixture_sec_read,
    )

    names = tuple(f"T{index:02d}" for index in range(30))
    listings = {f"{name}-XNYS": name for name in names}
    report = SimpleNamespace(
        window_end_book=SimpleNamespace(
            positions=tuple(SimpleNamespace(listing_id=key) for key in listings)
        )
    )
    authority = build_authority(
        tmp_path=tmp_path, report=report, listing_symbols=listings, model_authority_admitted=False
    )
    registry = authority.registry
    assert registry is not None and authority.evidence_resources is not None
    registry = seal_contract(
        type(registry),
        "registry_hash",
        captured_at=registry.captured_at,
        source_content_hash=registry.source_content_hash,
        entries=tuple(
            entry.model_copy(update={"cik": f"{9_300_000_000 + index:010d}"})
            for index, entry in enumerate(registry.entries)
        ),
    )
    authority = dataclasses.replace(
        authority,
        registry=registry,
        evidence_resources=dataclasses.replace(
            authority.evidence_resources, recorded_registry=registry
        ),
    )
    workspace = tmp_path / "trial"
    manifest = ResearchWorkspaceManifest.research_only("recorded-trial", purpose="TRYOUT")
    publish_research_workspace_manifest(workspace, manifest)
    service = start_service(workspace, authority, tmp_path, manifest=manifest)
    token = REQUEST_PROVENANCE.set(RequestProvenance("codex", "tryout-lead"))
    try:
        goal = _execute(
            service,
            "GOAL_OPEN",
            goal_declaration={
                "title": "Trial",
                "objective": "Read the ranked trial.",
                "kind": "TRYOUT",
                "criteria": [{"criterion_id": "scope", "text": "Read the result."}],
            },
            change_reason="Run the day's trial",
        )
        assert goal["status"] == "GOAL_SAVED", goal
        ranking: dict[str, Any] = {
            "kind": "TryoutRanking",
            "purpose": "TRYOUT",
            "workspace_id": manifest.workspace_id,
            "goal_id": goal["goal_id"],
            "formation_date": _NOW.date().isoformat(),
            "rule": "trend_12_1_momentum",
            "unranked": ["SPCX"],
            "ranking": [
                {"listing_id": key, "symbol": name, "rank": rank, "weight": rank / 465}
                for rank, (key, name) in enumerate(listings.items(), 1)
            ],
        }
        store = PortfolioResearchArtifactStore(workspace / "artifacts")

        def selector(document: dict[str, Any]) -> dict[str, str]:
            return {
                "tryout_ranking_hash": store.publish_document(
                    category="tryout-rankings", payload=canonical_json(document).encode("utf-8")
                )
            }

        select = selector(ranking)
        service.review.network_access = NetworkAccess(True, "WORKSPACE_CONTROL")
        with held_offline():
            offline = _execute(service, "EVIDENCE_PREPARE", **select)
        assert offline["failure_code"] == "evidence_review.workspace_network_not_allowed"
        assert offline["network_access"]["decided_by"] == "RUN_HELD_OFFLINE"
        service.review.network_access = None
        adapter = service.review.evidence_task_adapter
        assert adapter is not None
        transport = SecFixtureTransport()
        if official:
            monkeypatch.setattr(transport, "get", _each_issuer_files(transport.get))
            low = TrialSecEdgarSource(
                transport, maximum_documents_per_issuer=2, read_observations=fixture_sec_read
            )
            wide = TrialSecEdgarSource(
                transport, maximum_documents_per_issuer=3, read_observations=fixture_sec_read
            )
            monkeypatch.setattr(wide, "acquire_registry", lambda **_: registry)
            adapter.resources = dataclasses.replace(adapter.resources, live_source=low)
            service.review.evidence_policy = live_evidence_policy(service.review.evidence_policy)
            admit = AlternativeEvidenceRefreshCommand.admit

            def widen_after_admission(command):
                held = admit(command)
                if command.subject_tryout is not None and command.prepare_only:
                    adapter.resources = dataclasses.replace(adapter.resources, live_source=wide)
                return held

            monkeypatch.setattr(AlternativeEvidenceRefreshCommand, "admit", widen_after_admission)
        missing = [*ranking["ranking"][:-1], ranking["ranking"][-1] | {"listing_id": "NEW-XNYS"}]
        refused = _execute(service, "EVIDENCE_PREPARE", **selector(ranking | {"ranking": missing}))
        assert refused["failure_code"] == "tryout.review_holdings_unmapped", refused
        assert not refused.get("task_id")
        prepared = _execute(service, "EVIDENCE_PREPARE", **select)
        assert prepared.get("task_id"), prepared
        operations = service.session.operations
        assert operations is not None
        operations.dispatcher.drain_for_tests()
        task = UUID(prepared["task_id"])
        status = _execute(service, "STATUS", task_id=task)
        assert status["lifecycle"] == "SUCCEEDED", status
        kept = _execute(service, "EVIDENCE_PREPARE", **select)
        assert (kept["disposition"], kept["task_id"]) == ("REUSED_EXACT", str(task))
        assert kept["evidence_as_of"] == prepared["evidence_as_of"]
        foreign = selector(ranking | {"goal_id": str(UUID(int=1))})
        for invalid in (foreign, {"tryout_ranking_hash": fixture_digest("absent trial ranking")}):
            refused = _execute(service, "EVIDENCE_PREPARE", **invalid)
            assert refused["failure_code"] == "tryout.ranking_not_ready", refused
            assert not refused.get("task_id")
        changed = selector(
            ranking | {"formation_date": (_NOW.date() - timedelta(days=1)).isoformat()}
        )
        kept = _execute(service, "EVIDENCE_PREPARE", **changed)
        assert kept["task_id"] == str(task), kept
        assert kept["next_requests"]["task"]["task_id"] == str(task)
        packet, _, scope = service.review.tryout_packet(
            TryoutSelector(select["tryout_ranking_hash"]), task_id=task, unit_id="u01"
        )
        tasks = operations.workspace_session.task_control_registry
        saved = tasks.task(task)
        limit = 2 if official else 3
        assert saved.input.payload["tryout_document_limit"] == scope.documents_per_issuer == limit
        assert packet.request.source_policy.maximum_documents_per_issuer == 3
        if official:
            assert wide.documents_per_issuer(packet.request) == 3
            assert len([url for url in transport.calls if "/Archives/" in url]) == limit * len(
                scope.entities
            )
            for entity in scope.entities:
                assert (
                    sum(doc.entity_id == entity for doc in packet.document_set.documents) == limit
                )
        closed, counts = _review_and_close(
            service, workspace, goal["goal_id"], task, status, select["tryout_ranking_hash"], limit
        )
        coverage = "Review scope: 8 holdings. Not reviewed: " + ", ".join(reversed(names[:22]))
        source_limit = (
            "Cut to 2 documents per issuer." if official else "Up to 3 documents per issuer."
        )
        assert closed["coverage"] == f"{coverage}. Too few prices to rank: SPCX. {source_limit}"
        print(json.dumps(counts | {"coverage": closed["coverage"]}, sort_keys=True))
        assert _execute(service, "EVIDENCE_CRO")["failure_code"] == "tryout.no_book"
    finally:
        REQUEST_PROVENANCE.reset(token)
        service.session.stop()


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
    assert (answer["status"], answer["step"]) == ("JUDGEMENT", "briefs"), (
        answer.get("failure_code"),
        answer.get("checkpoint"),
    )
    assert answer["checkpoint"]["analyst_bundles"], answer
    # The step its checkpoint names leads the answer, so the agent acts on it unparsed.
    assert answer["next_action"] == answer["checkpoint"]["next_action"] == "DISPATCH_ANALYSTS"
    assert answer["detail"] == answer["checkpoint"]["detail"]
    folders = [b["bundle_directory"] for b in answer["checkpoint"]["analyst_bundles"]]
    assert answer["checkpoint"]["answer_folders"] == folders
    assert len(folders) == len(set(folders))
    assert "analyst_shares" not in answer["checkpoint"]
    # The fixture's briefs are small, so the Host's measure packs them all into one Analyst.
    assert answer["checkpoint"]["analyst_packs"] == [folders]
    assert answer["checkpoint"]["evidence"]["prepared_task_id"], answer  # the owner's reference
    assert admitted == [_BOOK, _PREPARATION]
    service.session.operations.observer.drain_wakes()
    assert freed, "a Task's start reaches the roads the queue refused"
    road_id = answer["road_id"]
    for vendor, launcher in (("codex", "spawn_agent("), ("claude-code", "Agent(")):
        token = REQUEST_PROVENANCE.set(RequestProvenance(vendor, "lead-thread"))
        try:
            reply = _run(service, wait_seconds=1, road_id=road_id)
        finally:
            REQUEST_PROVENANCE.reset(token)
        assert reply["next_action"] == "DISPATCH_ANALYSTS"
        assert str(reply.get("next_command") or "").startswith(launcher), vendor
        assert "next_command" not in reply["checkpoint"]

    # Version 3 had already sealed bundles, folders and the old dispatch words.
    ledger = service.session.operations.roads.ledger
    first = _place(service, "analysts", "analyst-u99")
    legacy = {
        **answer["checkpoint"],
        "detail": "Start one Analyst per share.",
        "analyst_bundles": [
            {
                "unit": "u99",
                "bundle_directory": str(first),
                "answer_file": str(first / "answer.json"),
            },
            *answer["checkpoint"]["analyst_bundles"],
        ],
        "answer_folders": [str(first), *folders],
        "analyst_shares": [[str(first), *folders]],
    }
    legacy.pop("analyst_packs")  # sealed before packing
    seq = ledger.checkpoint(road_id, "JUDGEMENT", "briefs", legacy)
    rerun = _run(service, wait_seconds=1, road_id=road_id)
    again = _run(service, wait_seconds=1, **_inputs(service, "analysts"))
    owed = _run(service, wait_seconds=1, road_id=road_id, road_checkpoint=seq)
    projected = {k: v for k, v in legacy.items() if k != "analyst_shares"}
    projected["detail"] = answer["checkpoint"]["detail"]
    projected["analyst_packs"] = [[folder] for folder in legacy["answer_folders"]]  # as it ran
    for current in (rerun, again, owed):
        assert (current["road_id"], current["checkpoint_seq"]) == (road_id, seq)
        assert current["checkpoint"] == projected
        assert current["detail"] == projected["detail"]  # the current words, never the sealed
    assert owed["failure_code"] == "road.caller_step_owed"
    assert [request["bundle_directory"] for request in owed["next_requests"].values()] == legacy[
        "answer_folders"
    ]
    state = ledger.read(road_id)
    assert state is not None and state.checkpoint == (seq, "JUDGEMENT", "briefs", legacy)
    assert admitted == [_BOOK, _PREPARATION]


@pytest.mark.proves("product_host.a_road_admits_each_finished_step_once")
def test_a_review_sent_in_another_folder_joins_the_books_walking_road(
    host: Any, admitted: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    """A review of a book whose review road walks, sent with another folder (an agent's own
    `strategy-book review --dir` beside the Host's first-use road), joins that road and names its
    folder: one book run and one preparation. A review on another Evidence cutoff is not it."""
    service = host()
    _sub_agents_read(service)
    first = _run(service, **_inputs(service, "first-use"))
    assert (first["status"], first["step"]) == ("JUDGEMENT", "briefs"), first.get("failure_code")
    joined = _run(service, **_inputs(service, "agent-review"))
    assert (joined["road_id"], joined["step"]) == (first["road_id"], "briefs")
    assert joined["road_inputs"]["bundle_directory"] == str(_place(service, "first-use"))
    resumed = _lead(
        service, capsys, "strategy-book", "review", "--package", TEST_PACKAGE.strategy_id,
        "--dir", str(_place(service, "first-use")),
    )  # fmt: skip
    assert (resumed["road_id"], resumed["checkpoint_seq"]) == (
        first["road_id"],
        first["checkpoint_seq"],
    )
    assert admitted == [_BOOK, _PREPARATION]
    cutoff = (_NOW - timedelta(hours=1)).isoformat()
    other = _run(service, wait_seconds=1, **_inputs(service, "dated", evidence_as_of=cutoff))
    assert other["road_id"] != first["road_id"], other


@pytest.mark.proves("product_host.a_road_keeps_its_folders_inside_its_workspace")
@pytest.mark.parametrize(
    "where",
    [
        "in-place",
        "copied-collection",
        "copied-cold-host",
        "moved-bundle",
        "reprepare",
        "stored-reference",
        "in-flight-copy",
        "occupied-slot",
        "legacy-checkpoint",
        "reprepare-after-write",
        "second-copy",
    ],
)
def test_an_open_review_reuses_its_sealed_bundles_at_the_reopened_workspace(
    host: Any,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    where: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An open road projects its sealed paths when it reopens and keeps the original binding."""
    from alphalattice.control.product_host.composition.evidence_review_bundles import (
        EvidenceReviewBundles,
    )
    from alphalattice.control.product_host.composition.roads import RoadLedger
    from alphalattice.protocols.actor_execution.bundles import BUNDLE_CATEGORY, bundle_slot

    original = host(workspace_artifacts=True)
    _sub_agents_read(original)
    with monkeypatch.context() as legacy:
        if where == "legacy-checkpoint":
            checkpoint = RoadLedger.checkpoint

            def pre_reference(ledger: Any, road: str, kind: str, step: str, packet: Any) -> int:
                for row in packet.get("analyst_bundles", ()):
                    row.pop("bundle_reference", None)
                return checkpoint(ledger, road, kind, step, packet)

            legacy.setattr(RoadLedger, "checkpoint", pre_reference)
        held = _run(original, **_inputs(original, "review"))
    assert (held["status"], held["step"]) == ("JUDGEMENT", "briefs"), held
    road, checkpoint = held["road_id"], held["checkpoint_seq"]
    folders = _answer_the_briefs(original, held["checkpoint"])
    origin = Path(original.session.workspace)
    relative = folders[0].relative_to(origin)
    binding = EvidenceReviewBundles(original.review).agent_bundle(str(folders[0]))
    assert binding is not None
    record = original.review.artifacts._path(BUNDLE_CATEGORY, binding.record_hash)
    ledger = original.session.operations.roads.ledger
    raw = RoadLedger(ledger.workspace_id, log=ledger._log).read(road)
    assert raw is not None and raw.checkpoint[3]["answer_folders"] == [
        str(path) for path in folders
    ]
    if where == "legacy-checkpoint":
        assert all("bundle_reference" not in item for item in raw.checkpoint[3]["analyst_bundles"])
    reopened, root = original, origin
    if where == "second-copy":
        original.session.stop()
        root = tmp_path / "reopened"
        shutil.copytree(origin, root)
        first = host(origin, workspace_artifacts=True)
        sent = _lead(
            first, capsys, "bundle", "submit", "--dir", str(folders[0]),
            "--file", str(folders[0] / "answer.json"),
        )  # fmt: skip
        assert sent["status"] == "ACCEPTED", sent
        first.session.stop()
        reopened = host(root, workspace_artifacts=True)
    elif where != "in-place":
        original.session.stop()
        root = tmp_path / "reopened"
        if where == "moved-bundle":
            origin.rename(root)
        else:
            shutil.copytree(origin, root)
        if where == "copied-cold-host":
            _continue_with_cold_review_host(root, road, host, capsys, monkeypatch)
            return
        if where == "in-flight-copy":  # before a Host opens it: on Windows a reader holds the file
            (root / record.relative_to(origin)).unlink()
        reopened = host(root, workspace_artifacts=True)

    folder = root / relative
    if where == "second-copy":
        open_file = Path.open

        reads: list[Path] = []

        def record_read(path: Path, *args: Any, **options: Any) -> Any:
            if path == folder / "answer.json":
                reads.append(path)
            return open_file(path, *args, **options)

        monkeypatch.setattr(Path, "open", record_read)
        refused = _lead(
            reopened, capsys, "bundle", "submit", "--dir", str(folder),
            "--file", str(folder / "answer.json"), exits=None, view="summary",
        )  # fmt: skip
        assert refused.get("failure_code") == "agent_bundle.answer_settled", refused
        assert reads == [], "a second copy may not reopen the settled answer"
        assert EvidenceReviewBundles(reopened.review).agent_bundle(str(folder)) == binding
        return
    if where == "in-flight-copy":
        refused = _run(reopened, road_id=road)
        assert refused.get("failure_code") == "road.folder_outside_workspace", refused
        still_held = reopened.session.operations.roads.ledger.read(road)
        assert still_held is not None and not still_held.received
        return
    if where == "stored-reference":
        from alphalattice.control.product_host.composition import evidence_review_bundles

        stored = raw.checkpoint[3]["analyst_bundles"][0]["bundle_reference"]
        assert stored == binding.record_hash

        def derive_slot(_directory: str) -> str:
            pytest.fail("a sealed checkpoint already holds the bundle reference")

        monkeypatch.setattr(evidence_review_bundles, "bundle_slot", derive_slot)
        assert EvidenceReviewBundles(reopened.review).reopened_directory(
            str(folders[0]), stored
        ) == str(folder)
        return

    placed = _run(reopened, road_id=road)
    assert (placed.get("status"), placed.get("checkpoint_seq")) == ("JUDGEMENT", checkpoint), placed
    assert placed["checkpoint"]["answer_folders"] == [
        str(root / path.relative_to(origin)) for path in folders
    ]
    reopened_ledger = reopened.session.operations.roads.ledger
    assert (
        RoadLedger(reopened_ledger.workspace_id, log=reopened_ledger._log).read(road).checkpoint
        == raw.checkpoint
    )

    if where == "legacy-checkpoint":
        return
    if where in {"reprepare", "reprepare-after-write", "occupied-slot"}:
        if where == "occupied-slot":
            slot = bundle_slot(str(folder))
            occupied = type(binding).model_validate(
                {
                    **binding.model_dump(),
                    "bundle_directory": bundle_directory_key(str(folder)),
                    "record_hash": slot,
                    "role": "CRO",
                }
            )
            reopened.review.artifacts.publish(BUNDLE_CATEGORY, slot, occupied)
        fields = {
            k: v
            for k, v in binding.submission.items()
            if k not in {"operation", "analysis_context_hash"}
        }
        from alphalattice.interface.local_application.cli_contract import flag

        selected = [item for key, value in fields.items() for item in (flag(key), value)]
        arguments = ("bundle", "prepare", "--role", "ANALYST", "--dir", str(folder), *selected)
        if where == "reprepare-after-write":
            held_files = tuple((reopened.review.artifacts.root / BUNDLE_CATEGORY).glob("*.json"))
            for filename in (*binding.files, "answer.json", "workspace.json"):
                (folder / filename).unlink()
            open_file = Path.open

            @contextlib.contextmanager
            def partial_write(path: Path, *args: Any, **options: Any) -> Iterator[Any]:
                with open_file(path, *args, **options) as stream:

                    def fail_write(body: str) -> int:
                        stream.write(body[:1])
                        raise OSError("the bundle file could not be fully written")

                    yield SimpleNamespace(write=fail_write)

            def refuse_write(path: Path, *args: Any, **options: Any) -> Any:
                if path == folder / binding.files[-1] and args[:1] == ("x",):
                    return partial_write(path, *args, **options)
                return open_file(path, *args, **options)

            with monkeypatch.context() as failure:
                failure.setattr(Path, "open", refuse_write)
                refused = _lead(reopened, capsys, *arguments, exits=None, view="summary")
            failure_code = refused.get("local_failure", refused).get("failure_code")
            assert failure_code == "local_client.bundle_write_refused", refused
            assert list(folder.iterdir()) == []
            assert (
                reopened.review.artifacts.load(BUNDLE_CATEGORY, binding.record_hash, type(binding))
                == binding
            )
        prepared = _lead(
            reopened, capsys, *arguments, exits=None if where == "occupied-slot" else 0
        )
        if where == "occupied-slot":
            assert prepared.get("failure_code") == "agent_bundle.directory_holds_another_bundle", (
                prepared
            )
            assert reopened.review.artifacts.load(BUNDLE_CATEGORY, slot, type(binding)) == occupied
            return
        assert prepared["status"] == "AGENT_BUNDLE_READY", prepared
        assert "local_failure" not in prepared, prepared
        assert prepared["bundle_reference"] == binding.record_hash, prepared
        assert not reopened.review.artifacts.exists(BUNDLE_CATEGORY, bundle_slot(str(folder)))
        if where == "reprepare-after-write":
            assert (
                tuple((reopened.review.artifacts.root / BUNDLE_CATEGORY).glob("*.json"))
                == held_files
            )
            assert {p.name for p in folder.iterdir()} == {*binding.files, "workspace.json"}
            from alphalattice.capabilities.domain_contracts.project_layout import (
                bundle_workspace_location,
            )

            assert bundle_workspace_location(folder) == origin
            return
    if where == "copied-collection":
        continued = _lead(
            reopened, capsys, "review", "continue", "--dir", str(root / "output" / "review")
        )
        assert (continued["road_id"], continued["step"]) == (road, "analyses"), continued
    else:
        sent = _lead(reopened, capsys, "bundle", "submit", "--dir", str(folder),
                     "--file", str(folder / "answer.json"))  # fmt: skip
        assert sent["status"] == "ACCEPTED", sent
        state = reopened_ledger.read(road)
        assert state is not None and bundle_directory_key(str(folder)) in state.received
    assert EvidenceReviewBundles(reopened.review).agent_bundle(str(folder)) == binding


def _continue_with_cold_review_host(
    root: Path,
    road: str,
    host: Any,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Start the real test Host only on normal CLI attachment and count its folder proposal."""
    from alphalattice.interface.local_application.thin_cli import HostContact

    connect, request = client.connect_current_host, client.LocalResearchClient.request
    services, proposals = [], []

    def contact(workspace: Path, timeout: float, **options: Any) -> Any:
        if workspace == root.resolve() and not services:
            if options.get("mode") != "start":
                return HostContact("REFUSED", failure_code="local_client.service_not_running")
            services.append(host(root, workspace_artifacts=True))
        return connect(workspace, timeout, **options)

    def count(transport: Any, document: Any = None, **options: Any) -> Any:
        if (
            transport.workspace == root.resolve()
            and document
            and document["operation"] == "ROAD_PROPOSE"
        ):
            proposals.append(document["bundle_directory"])
        return request(transport, document, **options)

    def drain() -> None:
        if services:
            services[0].drain()
            services[0].session.activity.drain_wakes()

    monkeypatch.setattr(client, "connect_current_host", contact)
    monkeypatch.setattr(client.LocalResearchClient, "request", count)
    lead = SimpleNamespace(
        session=SimpleNamespace(workspace=root, activity=SimpleNamespace(drain_wakes=lambda: None)),
        drain=drain,
    )
    collection = str(root / "output" / "review")
    continued = _lead(lead, capsys, "review", "continue", "--dir", collection)
    assert (continued["road_id"], continued["step"]) == (road, "analyses"), continued
    assert len(services) == 1 and proposals == [collection]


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


@pytest.mark.proves("product_host.a_road_prepared_bundle_opens_its_thread")
def test_a_bundle_the_road_prepares_opens_its_committee_thread_for_the_lead(
    host: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], walks: _Walks
) -> None:
    """A road's walk prepares each bundle under its lead's Session and goal, so each opens its
    thread, and the member's keyed answer is the road's once that thread accepts it. A Chinese
    review sealed in two parts opens part by part, though its words today would make three."""
    from alphalattice.control.product_host.composition import committee, evidence_review_bundles
    from alphalattice.protocols.actor_execution import bundles
    from alphalattice.protocols.actor_execution.bundles import bundle_slot

    # The real Analyst offer is needed even for the fixture's single bundle.
    monkeypatch.setattr(evidence_review_bundles, "ANALYST_SESSION_BYTES", 0)
    # Lower admission's cutoff so this small packet exercises the oversized-unit route.
    monkeypatch.setattr(evidence_review_bundles, "ANALYST_PROMPT_LIMIT", 72_000)
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    monkeypatch.setenv("CODEX_THREAD_ID", "lead-thread")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    fields_ask = committee.fields_ask
    monkeypatch.setattr(committee, "fields_ask", lambda *_: None)  # 0.2.16's words, sealed first
    service = host()
    operations = service.session.operations
    store = operations.goals.store
    road = _inputs(service, "lead-analysts")
    roads = operations.roads
    road_id = roads.ledger.approve(
        roads.specs[road["road"]],
        road["road_inputs"],
        caller="EXTERNAL_AUTOMATION",
        wake=None,
        requester={"agent_vendor": "codex", "agent_session": "previous-thread"},
    )
    refusal = roads.ledger.checkpoint(
        road_id, "REFUSED", "preparation", {"failure_code": "road.step_stopped"}
    )
    declaration = {
        "title": "Review",
        "objective": "复核这本账的证据。",
        "kind": "RESEARCH",
        "criteria": [{"criterion_id": "review", "text": "The review is published."}],
    }
    lead = RequestProvenance("codex", "lead-thread")
    token = REQUEST_PROVENANCE.set(lead)
    try:
        goal = _execute(service, "GOAL_OPEN", goal_declaration=declaration, change_reason="Review")
        assert goal["status"] == "GOAL_SAVED", goal
        observer = operations.observer
        walks.own(observer, roads, observer.queue_road_advance, observer.drain_wakes)
        with walks.holding():  # the retried run's own walk, held for the case to let go
            retried = _run(service, wait_seconds=1, **road)
            assert (retried["road_id"], retried["status"]) == (road_id, "STILL_RUNNING")
        assert walks.held == [road_id]
        owner = roads.ledger.read(road_id).requester
        assert owner.get("agent_session") == "lead-thread", ("new advance", owner)

        entered, release = threading.Event(), threading.Event()
        execute_stage = AlternativeEvidenceDocumentTaskAdapter.execute_stage

        def held(adapter: Any, **stage: Any) -> Any:
            entered.set()
            assert release.wait(60)
            return execute_stage(adapter, **stage)

        with monkeypatch.context() as patch:
            patch.setattr(AlternativeEvidenceDocumentTaskAdapter, "execute_stage", held)
            try:
                walks.let_go()  # the retried run's walk goes on, into the held stage
                assert entered.wait(60)
                observer.drain_wakes()
                replacement = Roads(operations, tuple(roads.specs.values()), roads._live)
                rows = (("running preparation", roads), ("replacement before replay", replacement))
                for case, running in rows:
                    follower = REQUEST_PROVENANCE.set(
                        RequestProvenance("codex", "following-thread")
                    )
                    try:
                        following = running.run(
                            road=None,
                            given=None,
                            road_id=road_id,
                            decision=None,
                            checkpoint=None,
                            wake=None,
                            wait_seconds=1,
                            caller="EXTERNAL_AUTOMATION",
                        )
                    finally:
                        REQUEST_PROVENANCE.reset(follower)
                    retained = running.ledger.read(road_id)
                    assert retained.requester == owner, (case, retained.requester)
                    assert retained.checkpoint[0] == refusal, (case, retained.checkpoint)
                    assert following["status"] == "STILL_RUNNING", (case, following)
                    if running is roads:
                        assert following.get("running_task_id"), following
            finally:
                release.set()
        answer = _run(service, road_id=road_id)
        assert (answer["status"], answer["step"]) == ("PERSON_DECISION", "briefs"), repr(answer)
        (question,) = answer["checkpoint"]["person_questions"]
        checkpoint_seq = answer["checkpoint_seq"]
        explicit = [*_run_line(answer), "--decision", '{"read":"IN_SESSION"}']
        still_held = _lead(service, capsys, *explicit)
        assert (still_held["status"], still_held["checkpoint_seq"]) == (
            "PERSON_DECISION",
            checkpoint_seq,
        )
        assert roads.ledger.read(road_id).decisions == {}
        unbound = contextvars.Context().run(_run, service, **_inputs(service, "unbound-analysts"))
        assert unbound.get("failure_code") == "person_confirmation.session_required", repr(unbound)
        words = shlex.split(answer["checkpoint"]["ask_now"][-1])
        relay = words[words.index("analyst-reads") :]
        assert relay[relay.index("--asked") + 1] == question["words"]
        relay[relay.index("--person-said") + 1] = "Yes, use subagents."
        other = [*relay]
        other[other.index("--bundles") + 1] = "513"  # past the offer the person answered
        changed = _lead(service, capsys, *other, exits=None)
        assert changed["failure_code"] == "person_confirmation.analyst_offer_changed", changed
        offered = changed["next_requests"]["relay"]["person_confirmation"]
        assert (offered["question"], offered["question_id"]) == (  # red before: no way on
            question["words"],
            relay[relay.index("--question-id") + 1],
        )
        # The goal's own question for another count stays pending beside the road's, as at a
        # first use: the lead's relay without the road's id is the person's word on the road's.
        session_question = {key: question[key] for key in ("words", "words_zh", "choices")}
        store.decisions.ask(
            "question",
            "ANALYST_READS",
            {**session_question, "analyst_reads_bundles": 512},
            attended=True,
            key=question_key(ANALYST_READS_QUESTION, str(goal["goal_id"]), "lead-thread"),
        )
        # Two roads gone or moved on still hold rows asking the same words: no road asks them
        # now, so neither is eligible; were both asking, nothing would name one road (Q5).
        twins = {**session_question, "analyst_reads_bundles": question["analyst_reads_bundles"]}
        for road in ("cancelled-a", "cancelled-b"):
            store.decisions.ask(
                "question",
                "ANALYST_READS",
                {**twins, "road_id": road},
                attended=True,
                key=question_key(
                    ANALYST_READS_QUESTION, str(goal["goal_id"]), "lead-thread", road=road
                ),
            )
        at = relay.index("--question-id")
        unnamed = PortfolioResearchOperationRequest(
            operation="ANALYST_READS_SET",
            analyst_reads_mode="SUBAGENTS",
            analyst_reads_bundles=question["analyst_reads_bundles"],
        )
        unnamed = dataclasses.replace(
            unnamed,
            person_confirmation=PersonConfirmation(
                question=question["words"],
                question_code=ANALYST_READS_QUESTION,
                words="Yes, use subagents.",
                decision_hash=decision_hash(
                    {each.name: getattr(unnamed, each.name) for each in dataclasses.fields(unnamed)}
                ),
            ),
        )
        bound = store.bound(GoalSession(vendor="codex", session_id="lead-thread"))
        with pytest.raises(AnalystOfferChanged) as ambiguous:  # every row asked: two roads fit
            operations.goals.relayed(unnamed, "EXTERNAL_AUTOMATION", bound, lead, lambda *_: True)
        assert ambiguous.value.relay is None  # red before: the newest row's road was guessed
        line = [*relay[:at], *relay[at + 2 :]]
        printed = _lead(service, capsys, *line, view="summary")
        accepted = printed["data"]
        assert "output_file" not in printed
        assert accepted.get("analyst_reads") == "SUBAGENTS", accepted  # red before: the stale one
        assert not accepted.get("next_requests"), accepted  # red before: the switch back offered
        assert accepted.get("next_action") == "DISPATCH_ANALYSTS", accepted
        assert accepted["road_id"] == road_id
        assert accepted["checkpoint"]["analyst_bundles"] == answer["checkpoint"]["analyst_bundles"]
        assert accepted["checkpoint"]["analyst_packs"] == answer["checkpoint"]["analyst_packs"]
        assert accepted["next_command"].startswith("spawn_agent(")
        assert "alphalattice_evidence_analyst" in accepted["next_command"]
        ready = roads.ledger.read(road_id)
        assert ready.checkpoint[1:3] == ("JUDGEMENT", "briefs"), ready.checkpoint
        _oversized_analyst_dispatch(service, capsys, monkeypatch, line, accepted)
        later = PortfolioResearchOperationRequest(
            operation="ANALYST_READS_SET",
            analyst_reads_mode="IN_SESSION",
            analyst_reads_bundles=question["analyst_reads_bundles"],
        )
        standing = operations.execute(later, caller="HUMAN")
        assert standing["analyst_reads"] == "IN_SESSION" and "checkpoint" not in standing
        answer = accepted
    finally:
        REQUEST_PROVENANCE.reset(token)
    assert answer["checkpoint"]["analyst_reads"] == "SUBAGENTS"
    briefs = answer["checkpoint"]["analyst_bundles"]
    assert len(briefs) == 2 and len({bundle["analyst_parent"] for bundle in briefs}) == 1
    for bundle in answer["checkpoint"]["analyst_bundles"]:
        reference = bundle_slot(str(bundle["bundle_directory"]))
        thread = committee.thread_of(store, committee.thread_id(reference))
        assert thread is not None, bundle  # red before: the wake thread's prepare had no Session
        assert thread.opened["session"] == ["codex", "lead-thread"], thread.opened
        assert [m["kind"] for m in thread.messages] == ["ISSUE"], thread.messages
    parent = Path(briefs[0]["bundle_directory"]).parent
    monkeypatch.setattr(committee, "fields_ask", fields_ask)
    # The larger part just fitted as sealed; its words today do not, and a new split cuts it again.
    sealed = max(
        sum(
            bundles.estimate_cl100k_proxy_tokens(file.read_text("utf-8"))
            for file in Path(bundle["bundle_directory"]).glob("*.md")
        )
        for bundle in briefs
    )
    with monkeypatch.context() as fitted:
        fitted.setattr(
            bundles, "ANALYST_PROMPT_LIMIT", bundles.ANALYST_PROMPT_RESERVE + int(sealed) + 1
        )
        _parts_open_as_written(service, parent, road_id, goal["goal_id"], len(briefs))
    folder, *others = _answer_the_briefs(service, answer["checkpoint"])

    def as_lead() -> dict[str, Any]:  # the lead's keyless send of the folder's answer
        token = REQUEST_PROVENANCE.set(lead)
        try:
            return _submit(service, folder)
        finally:
            REQUEST_PROVENANCE.reset(token)

    relayed = as_lead()  # red before: the road took the lead's relay of an unaccepted answer
    assert relayed["failure_code"] == "committee.message_refused:MEMBER", relayed
    _part_bounds(service, folder)
    assert _member_submits(service, folder, "member-thread")["status"] == "ACCEPTED"
    assert _received(service, answer["road_id"]) == 1  # red before: 0, until the lead resent it
    service.session.activity.drain_wakes()
    waiting = roads.ledger.read(road_id)
    assert waiting.checkpoint[:3] == (answer["checkpoint_seq"], "JUDGEMENT", "briefs")
    premature = _execute(
        service,
        "AGENT_ANSWER_SUBMIT",
        bundle_directory=str(folder.parent),
        agent_answer={"findings": []},
    )
    assert premature["failure_code"] == "agent_bundle.analyst_parts_invalid", premature
    resent = as_lead()  # the thread's accepted answer, resent as `review continue` does
    assert resent["status"] == "ACCEPTED", resent
    assert _received(service, answer["road_id"]) == 1
    token = REQUEST_PROVENANCE.set(
        RequestProvenance("codex", "other-lead", goal_id=goal["goal_id"])
    )
    try:
        _exhausted_analyst_part(service)
    finally:
        REQUEST_PROVENANCE.reset(token)
    for index, other in enumerate(others, 2):
        assert _member_submits(service, other, f"member-thread-{index}")["status"] == "ACCEPTED"
    cro = _lead(service, capsys, "review", "continue", "--dir", str(folder.parent.parent))
    assert (cro["road_id"], cro["step"]) == (road_id, "analyses"), cro
    assert Path(cro["checkpoint"]["cro_bundle"]["bundle_directory"]).is_dir(), cro
    again = _lead(service, capsys, *relay)  # the answer it repeats stands, and nothing changes
    assert (again["status"], again["analyst_reads"]) == ("ANALYST_READS", "SUBAGENTS"), again
    state = roads.ledger.read(road_id)
    assert state.decisions == {
        checkpoint_seq: {
            "question_id": question["question_id"],
            "analyst_reads": ["SUBAGENTS", question["analyst_reads_bundles"]],
        },
    }
    assert state.checkpoint[0] == cro["checkpoint_seq"]


@pytest.mark.proves("product_host.a_briefed_answer_is_held_until_its_carry_holds")
@pytest.mark.parametrize("serve_linked", [True, False], ids=["serve-link", "submit-link"])
def test_a_briefed_preparations_keyed_answer_is_held_never_admitted_and_refused_once_unheld(
    host: Any,
    http_book: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    walks: _Walks,
    serve_linked: bool,
) -> None:
    """A briefed preparation's brief is a part, so its member's keyed answer is held for the
    road to file and admits no analysis; once no road holds its folder, it is refused. A part
    written in Chinese before the ask by field opens again as it was written."""

    from alphalattice.control.product_host.composition import committee
    from alphalattice.control.product_host.composition.evidence_review_application import (
        EvidenceReviewApplication,
    )
    from alphalattice.evidence.alternative_evidence.publication.contracts import (
        AlternativeEvidenceAnalysisPublication,
    )

    monkeypatch.setattr(EvidenceReviewApplication, "briefed_preparation", lambda *_: True)
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    monkeypatch.setenv("CODEX_THREAD_ID", "lead-thread")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    target, _ = http_book
    link = tmp_path / "linked-workspace"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)
    request_workspace = target if serve_linked else link
    service = host(link if serve_linked else target)
    _sub_agents_read(service)
    declaration = {
        "title": "Review",
        "objective": "复核这本账的证据。",
        "kind": "RESEARCH",
        "criteria": [{"criterion_id": "review", "text": "The review is published."}],
    }
    token = REQUEST_PROVENANCE.set(RequestProvenance("codex", "lead-thread"))
    try:
        goal = _execute(service, "GOAL_OPEN", goal_declaration=declaration, change_reason="Review")
        assert goal["status"] == "GOAL_SAVED", goal
        with monkeypatch.context() as earlier:  # 0.2.16 named the language at the head alone
            earlier.setattr(committee, "fields_ask", lambda *_: None)
            answer = _run(service, **_inputs(service, "briefed-analysts"))
    finally:
        REQUEST_PROVENANCE.reset(token)
    assert (answer["status"], answer["step"]) == ("JUDGEMENT", "briefs"), answer
    briefs = answer["checkpoint"]["analyst_bundles"]
    parents = [Path(bundle["analyst_parent"]) for bundle in briefs]  # each brief one part
    assert len(parents) == len(set(parents)) and all(
        Path(bundle["bundle_directory"]).parent == parent
        for bundle, parent in zip(briefs, parents, strict=True)
    ), briefs
    _parts_open_as_written(service, parents[0], answer["road_id"], goal["goal_id"], 1)
    folder, *_ = _answer_the_briefs(service, answer["checkpoint"])
    roads = service.session.operations.roads
    with monkeypatch.context() as patch:  # the road read again elsewhere: nothing holds it
        patch.setattr(roads, "holding", lambda _folder: None)
        late = _member_submits(service, folder, "member-thread")
    assert late["failure_code"] == "agent_bundle.analyst_part_not_held", late
    readme = (folder / "README.md").read_text("utf-8")
    key = re.search(r"--key (\S+)", readme)
    assert key is not None
    monkeypatch.setenv("CODEX_THREAD_ID", "member-thread")
    observer = roads.operations.observer
    observer.drain_wakes()  # every walk queued before the submit has ended
    walks.own(observer, roads, observer.queue_road_advance, observer.drain_wakes)
    try:
        with walks.holding():  # the submit's own effect, before the road files it
            held = _lead(
                service,
                capsys,
                "--goal",
                goal["goal_id"],
                "bundle",
                "submit",
                "--dir",
                str(folder),
                "--file",
                str(folder / "answer.json"),
                "--key",
                key[1].strip("`."),
                workspace=request_workspace,
            )
    finally:
        if link.is_junction():
            link.rmdir()
        else:
            link.unlink()
    assert held["status"] == "ACCEPTED", held
    assert _received(service, answer["road_id"]) == 1
    published = service.review.artifacts.values(
        "analysis-publications", AlternativeEvidenceAnalysisPublication
    )
    assert list(published) == []  # held for the road's filing, no analysis admitted
    assert walks.held == [answer["road_id"]]  # the road files it on its own walk


def _parts_open_as_written(
    service: Any, parent: Path, road_id: str, goal_id: str, count: int
) -> None:
    """The road prepares its written parts again: the files stay, whatever the route asks now."""
    from alphalattice.control.product_host.composition.evidence_review_bundles import (
        EvidenceReviewBundles,
    )
    from alphalattice.control.product_host.composition.roads import ROAD_STEP, RoadStepContext
    from alphalattice.interface.local_application import client
    from alphalattice.interface.local_application.cli_contract import entry

    bundle = EvidenceReviewBundles(service.review).agent_bundle(str(parent))
    assert bundle is not None
    prepare = {"agent_role": "ANALYST", "bundle_directory": str(parent), **bundle.submission}
    del prepare["operation"], prepare["analysis_context_hash"]
    provenance = REQUEST_PROVENANCE.set(RequestProvenance("codex", "lead-thread", goal_id=goal_id))
    step = ROAD_STEP.set(RoadStepContext(road_id, None))
    try:
        answer = _execute(service, "AGENT_BUNDLE_PREPARE", **prepare)
    finally:
        ROAD_STEP.reset(step)
        REQUEST_PROVENANCE.reset(provenance)
    assert answer["status"] == "AGENT_BUNDLE_READY", answer
    assert len(answer["parts"]) == count
    workspace = service.session.workspace
    asked = "reads these in Chinese"
    for part in answer["parts"]:
        readme = Path(part["bundle_directory"]) / "README.md"
        written = readme.read_text("utf-8")
        assert "in Chinese" in written
        assert asked in part["files"][0]["text"] and asked not in written
        client._write_bundle(readme.parent, part, workspace, prefix=tuple(entry(workspace)))
        assert readme.read_text("utf-8") == written


def _part_bounds(service: Any, folder: Path) -> None:
    """The part says and enforces its shares of both unit limits."""
    from alphalattice.control.product_host.composition.evidence_review_bundles import (
        EvidenceReviewBundles,
    )

    holder = EvidenceReviewBundles(service.review)
    parent = holder.agent_bundle(str(folder.parent))
    limits = [holder.agent_bundle(part).analyst_limits for part in parent.analyst_parts]
    assert sum(limit.findings for limit in limits) == 32
    assert sum(limit.notes for limit in limits) + 2 * (len(limits) - 1) <= 2_000
    own = holder.agent_bundle(str(folder)).analyst_limits
    brief = (folder / "README.md").read_text("utf-8")
    assert f"up to {own.findings} in one answer" in brief
    assert f"at most {own.notes:,} characters" in brief
    path = folder / "answer.json"
    original = path.read_bytes()
    finding = json.loads(original)["findings"][0]
    assert own.findings < 32
    try:
        oversized = {
            "findings": [finding] * own.findings + [None] * (33 - own.findings),
            "notes": "a" * (own.notes + 1),
        }
        path.write_text(json.dumps(oversized), encoding="utf-8")
        said = _member_submits(service, folder, "member-thread")
        assert said["status"] == "CORRECT", said
        problems = [problem["text"] for problem in said["problems"]]
        assert len(problems) == 2, problems
        assert any(f"the first {own.findings} are read" in text for text in problems)
        assert any(f"longer than {own.notes} characters" in text for text in problems)
    finally:
        path.write_bytes(original)


def _exhausted_analyst_part(service: Any) -> None:
    """A terminal part stops the unit while the other part still has no answer."""
    _sub_agents_read(service)
    begun = _run(service, **_inputs(service, "exhausted-analysts"))
    first, second = begun["checkpoint"]["analyst_bundles"]
    # Two real parts, each measured by the Host, share one Analyst: without their measure the
    # road would give each its own.
    assert begun["checkpoint"]["analyst_packs"] == [
        [first["bundle_directory"], second["bundle_directory"]]
    ]
    folder = Path(first["bundle_directory"])
    other = Path(second["answer_file"])
    path = folder / "answer.json"
    tasks = {task.task_id for task in service.registry.tasks()}
    for number in range(3):
        path.write_text(json.dumps({"findings": [number]}), encoding="utf-8")
        result = _member_submits(service, folder, "exhausted-member")
        assert result["status"] == ("CORRECT" if number < 2 else "REFUSED"), result
    assert result["failure_code"] == "agent_bundle.analyst_part_corrections_spent", result
    # The stored terminal verdict remains enough after the answer file changes.
    path.write_text('{"findings": []}', encoding="utf-8")
    service.session.activity.drain_wakes()
    refused = _run(service, road_id=begun["road_id"])
    assert (refused["status"], refused.get("step"), refused.get("failure_code")) == (
        "REFUSED",
        "analyses",
        "agent_bundle.analyst_part_corrections_spent",
    ), refused
    assert not other.exists()
    assert {task.task_id for task in service.registry.tasks()} == tasks


@pytest.mark.proves("product_host.a_first_use_briefs_its_date_beside_its_book")
def test_a_book_correction_keeps_the_date_briefed_beside_it(tmp_path: Path) -> None:
    """A book answer asked to correct holds the road at the whole pool, the date's brief and
    its preparation kept, so the date's answer and its check survive the correction."""
    from alphalattice.control.product_host.composition import evidence_road
    from alphalattice.control.product_host.composition.roads import RoadWalk

    bundles: list[dict[str, Any]] = [
        {"unit": "u01", "bundle_directory": str(tmp_path / "analyst-u01")},
        {"unit": "u04", "bundle_directory": str(tmp_path / "date" / "analyst-u04"), "date": True},
    ]
    inbox = {}
    for bundle in bundles:
        folder = Path(bundle["bundle_directory"])
        folder.mkdir(parents=True)
        (folder / "answer.json").write_text(json.dumps({"findings": []}), encoding="utf-8")
        digest = folder_answer(str(folder))
        assert digest is not None
        inbox[bundle_directory_key(str(folder))] = digest[1]
    sent: list[str] = []

    class _Filing:  # the owner asks the book's answer to correct a named item
        operations = SimpleNamespace(review=None)
        steps = ()

        def send(self, _step: str, document: dict[str, Any]) -> dict[str, Any]:
            sent.append(Path(document["bundle_directory"]).name)
            return {"status": "CORRECT", "agent_role": "ANALYST", "problems": [{"text": "x"}]}

    held = {"analyst_bundles": bundles, "book_listings": ["L-u01"], "early_date_task": "prep"}
    walk = RoadWalk({"book_task_id": "book"}, _Filing(), held=held, inbox=inbox)
    stopped = evidence_road._analyses(walk)
    assert stopped is not None and stopped["status"] == "REVIEW_ANSWERS_NEED_CORRECTION", stopped
    assert sent == ["analyst-u01"]  # the book's alone is filed
    kept = evidence_road._refs(stopped)
    assert kept["analyst_bundles"] == bundles and kept["early_date_task"] == "prep", kept


@pytest.mark.proves("product_host.a_first_use_filing_stops_at_a_spent_part")
def test_a_first_use_filing_stops_at_a_spent_part_before_its_unit_completes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A part whose corrections are spent stops a first use's filing at once, while its sibling
    part and the other unit still read; once every unit is in, each part's settled answer is
    read once and each answer once, as the filing sends it."""
    from alphalattice.control.product_host.composition import evidence_road
    from alphalattice.control.product_host.composition.roads import RoadWalk
    from alphalattice.protocols.actor_execution.answers import AnswerVerdict

    parent = tmp_path / "analyst-u01"
    parts = [parent / "part-01", parent / "part-02"]
    bundles: list[dict[str, Any]] = [
        {"unit": "u01", "bundle_directory": str(part), "analyst_parent": str(parent)}
        for part in parts
    ]
    bundles.append({"unit": "u02", "bundle_directory": str(tmp_path / "analyst-u02")})
    spent = SimpleNamespace(verdict=AnswerVerdict.DONE, answer_digest="d", record_hash="r")

    settled: list[Any] = []

    class _Parts:  # the owner's read of a part and its settled answer
        def __init__(self, _review: Any) -> None:
            pass

        def agent_bundle(self, folder: str) -> Any:
            keys = tuple(bundle_directory_key(str(part)) for part in parts)
            return SimpleNamespace(
                submission="s",
                analyst_issuers=("A",),
                analyst_parts=keys,
                bundle_directory=bundle_directory_key(folder),
            )

        def settled_analyst_part(self, part: Any) -> Any:
            settled.append(part)
            return spent

    class _Filing:  # the road's chain as a filing meets it: each answer accepted
        def __init__(self) -> None:
            self.operations = SimpleNamespace(review=None)
            self.sent: list[str] = []

        def send(self, _step: str, document: dict[str, Any]) -> dict[str, Any]:
            self.sent.append(str(document["bundle_directory"]))
            book = {"operation": "EVIDENCE_CRO"}
            return {"status": "ACCEPTED", "agent_role": "ANALYST", "next_requests": {"book": book}}

        def followed(self, _step: str, _body: Any) -> None:
            return None

        def offered(self, body: dict[str, Any], name: str) -> Any:
            return body["next_requests"].get(name)

    monkeypatch.setattr(evidence_road, "EvidenceReviewBundles", _Parts)
    chain = _Filing()
    walk = RoadWalk(
        {"book_task_id": "book"},
        chain,
        held={"analyst_bundles": bundles},
        inbox={bundle_directory_key(str(parts[0])): "d"},
    )
    stopped = evidence_road._analyses(walk)
    assert stopped is not None and stopped["failure_code"] == (
        "agent_bundle.analyst_part_corrections_spent"
    ), stopped

    inbox = {}
    for bundle in bundles:  # every unit in, each part's answer settled
        folder = Path(bundle["bundle_directory"])
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "answer.json").write_text(json.dumps({"findings": []}), encoding="utf-8")
        digest = folder_answer(str(folder))
        assert digest is not None
        inbox[bundle_directory_key(str(folder))] = digest[1]
    spent = SimpleNamespace(
        verdict=AnswerVerdict.ACCEPTED, answer_digest=digest[1], record_hash="r"
    )
    read_bytes, reads = Path.read_bytes, []

    def counted(path: Path) -> bytes:
        reads.extend([str(path.parent)] if path.name == "answer.json" else [])
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", counted)
    settled.clear()
    assert evidence_road._analyses(dataclasses.replace(walk, inbox=inbox)) is None
    assert len(settled) == len(parts)  # each part's settled answer read once
    assert sorted(reads) == sorted(b["bundle_directory"] for b in bundles)  # each answer once
    assert sorted(chain.sent) == sorted([str(parent), str(tmp_path / "analyst-u02")])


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


def _program_at(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """The release's program in the folder one start of it stands in, as uv gives each start."""
    from alphalattice.capabilities.domain_contracts import project_layout

    program = (f"C:/uv/archive-v0/{name}/Scripts/alphalattice.exe",)
    monkeypatch.setattr(project_layout, "bundle_tool_command", lambda: program)


@pytest.mark.parametrize("first", ["unanswered", "helpers"])
@pytest.mark.proves("product_host.a_road_goes_on_in_its_own_folder")
def test_a_road_goes_on_in_its_own_folder_after_a_restart_and_another_reader(
    first: str, host: Any, admitted: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Host stops before the person's answer, or after they chose helpers, and starts from
    another folder; asked again before any answer and again in session, the road goes on."""
    _program_at(monkeypatch, "one")
    service = host(workspace_artifacts=True)
    if first == "helpers":
        _sub_agents_read(service)
    asked = _run(service, **_inputs(service, "restart"))
    assert asked["step"] == "briefs", asked
    bundles = asked["checkpoint"]["analyst_bundles"]
    readme = Path(bundles[0]["bundle_directory"]) / "README.md"
    assert "/one/Scripts/" in readme.read_text("utf-8")
    service.session.stop()

    _program_at(monkeypatch, "two")
    service = host(workspace_artifacts=True)
    waiting = _run(service, wait_seconds=5, road_id=asked["road_id"])
    assert (waiting["status"], waiting["step"]) == (asked["status"], "briefs"), waiting
    _execute(service, "ANALYST_READS_SET", analyst_reads_mode="IN_SESSION", analyst_reads_bundles=8)
    seq = service.session.operations.roads.ledger.checkpoint(  # walked again, as when played
        asked["road_id"], "REFUSED", "briefs", {"failure_code": "road.step_stopped"}
    )
    again = _run(service, road_id=asked["road_id"], road_checkpoint=seq)
    assert (again["status"], again["step"]) == ("JUDGEMENT", "briefs"), again
    assert again["checkpoint"]["analyst_bundles"][0]["bundle_directory"] == str(readme.parent)
    assert "/two/Scripts/" in readme.read_text("utf-8")  # the command starts what runs now
    assert admitted == [_BOOK, _PREPARATION]


@pytest.mark.proves("product_host.a_road_goes_on_in_its_own_folder")
def test_a_road_finishes_a_half_written_folder_and_names_a_file_not_its_own(host: Any) -> None:
    """A bundle a stopped write left short is written whole; a changed one is refused by its
    file's name, kept as it stands, and the refused run is not offered again."""
    service = host()
    _sub_agents_read(service)
    first = _run(service, **_inputs(service, "half"))
    readme = Path(first["checkpoint"]["analyst_bundles"][0]["bundle_directory"]) / "README.md"
    whole = readme.read_bytes()
    ledger = service.session.operations.roads.ledger

    def walked_again() -> dict[str, Any]:
        stopped = {"failure_code": "road.step_stopped"}
        seq = ledger.checkpoint(first["road_id"], "REFUSED", "briefs", stopped)
        return _run(service, road_id=first["road_id"], road_checkpoint=seq)

    readme.write_bytes(whole[: len(whole) // 2])
    (readme.parent / f".README.md.{'0' * 32}.tmp").write_bytes(b"cut")
    (readme.parent / "workspace.json").unlink()  # it is written last
    finished = walked_again()
    assert finished["status"] == "JUDGEMENT", finished
    assert readme.read_bytes() == whole

    changed = whole + b"Another reading.\n"
    readme.write_bytes(changed)
    refused = walked_again()
    assert refused["failure_code"] == "road.file_in_the_way", refused
    assert str(readme) in refused["checkpoint"]["detail"], refused
    assert not refused["next_requests"] and refused["next_templates"]["run"]["request"], refused
    assert readme.read_bytes() == changed
    readme.write_bytes(whole)
    moved = _run(service, road_id=first["road_id"], road_checkpoint=refused["checkpoint_seq"])
    assert moved["status"] == "JUDGEMENT", moved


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


@pytest.mark.proves("product_host.a_refused_step_stops_its_road")
def test_a_preparation_replaced_outside_the_road_is_read_and_its_held_folder_refused_by_name(
    host: Any, admitted: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    """A road refused at its preparation, whose preparation the agent then replaced outside it,
    walks again on the settled preparation and answers within its run's bound: its folder holds
    the earlier preparation's bundles, which it refuses by name with its words and way on."""
    service = host()
    _sub_agents_read(service)
    first = _run(service, **_inputs(service, "analysts"))
    assert (first["status"], first["step"]) == ("JUDGEMENT", "briefs"), first
    service.now[0] = _NOW + timedelta(hours=2)  # the agent's own preview and preparation
    result_hash = first["checkpoint"]["book"]["result_hash"]
    offered = _execute(service, "EVIDENCE_PREVIEW", result_hash=result_hash)["next_requests"]
    prepare = {k: v for k, v in offered["prepare"].items() if k != "operation"}
    assert _execute(service, "EVIDENCE_PREPARE", **prepare).get("task_id"), prepare
    service.drain()
    roads = service.session.operations.roads  # the road's own preparation refused, as it was
    refused = {"failure_code": "alternative_evidence.book_sources_short"}
    seq = roads.ledger.checkpoint(first["road_id"], "REFUSED", "preparation", refused)
    began = time.monotonic()
    line = ["road", "run", "--road-id", first["road_id"], "--road-checkpoint", str(seq)]
    again = _lead(service, capsys, *line, "--wait-seconds", "20", exits=None)
    assert time.monotonic() - began < 20, again  # red before: STILL_RUNNING at its bound
    assert (again["status"], again["step"]) == ("REFUSED", "briefs"), again
    assert again["failure_code"] == client.HELD_BUNDLE, again
    assert again["checkpoint"]["detail"] and again["checkpoint"]["next_action"], again
    assert admitted == [_BOOK, _PREPARATION, _PREPARATION]  # the settled one read, none again


def _answer_the_briefs(service: Any, held: dict[str, Any]) -> list[Path]:
    """Each Analyst's answer, written to its bundle's answer file by the planted analyst."""
    from alphalattice.control.product_host.composition.evidence_review_bundles import (
        EvidenceReviewBundles,
    )
    from tests.alternative_evidence_desk.planted_corpus import _CitingActor

    adapter = service.review.evidence_task_adapter
    task = UUID(held["evidence"]["prepared_task_id"])
    actor = _CitingActor()
    folders = []
    for bundle in held["analyst_bundles"]:
        packet = adapter.prepared_packet(task, now=service.review.clock(), unit_id=bundle["unit"])
        folder = Path(bundle["bundle_directory"])
        answer = actor(packet=packet).answer.model_dump(mode="json")
        if bundle.get("analyst_parent"):
            brief = EvidenceReviewBundles(service.review).agent_bundle(str(folder))
            answer["findings"] = [
                item for item in answer["findings"] if item["issuer"] in brief.analyst_issuers
            ]
            answer["read"] = ["README.md"]
        (folder / "answer.json").write_text(json.dumps(answer), encoding="utf-8")
        folders.append(folder)
    return folders


def _submit(service: Any, folder: Path) -> dict[str, Any]:
    """The bundle's answer sent by its route, as `bundle submit` sends it."""
    answer = json.loads((folder / "answer.json").read_text("utf-8"))
    return _execute(
        service, "AGENT_ANSWER_SUBMIT", bundle_directory=str(folder), agent_answer=answer
    )


def _member_submits(service: Any, folder: Path, session: str) -> dict[str, Any]:
    """The bundle's answer sent keyed by the route its README gives its member, from the
    member's own Session on the goal that route names."""
    readme = (folder / "README.md").read_text("utf-8")
    goal, key = (re.search(rf"--{flag} (\S+)", readme) for flag in ("goal", "key"))
    assert goal is not None and key is not None, readme
    answer = json.loads((folder / "answer.json").read_text("utf-8"))
    token = REQUEST_PROVENANCE.set(RequestProvenance("codex", session, goal_id=goal[1]))
    try:
        return _execute(
            service,
            "AGENT_ANSWER_SUBMIT",
            bundle_directory=str(folder),
            agent_answer=answer,
            committee_key=key[1].strip("`."),
        )
    finally:
        REQUEST_PROVENANCE.reset(token)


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
    host: Any, monkeypatch: pytest.MonkeyPatch, walks: _Walks
) -> None:
    """An Analyst's answer the road received but did not file, as when the Host stops first, is
    filed by the Host's start replay from the road's ledger, with no second send."""

    service = host()
    _sub_agents_read(service)
    answer = _run(service, **_inputs(service, "replay-inbox"))
    assert answer["status"] == "JUDGEMENT", answer
    folders = _answer_the_briefs(service, answer["checkpoint"])
    roads = service.session.operations.roads
    observer = roads.operations.observer
    walks.own(observer, roads, observer.queue_road_advance, observer.drain_wakes)
    with walks.holding():  # the wake thread never files it: its walk is held, never let go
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
    host: Any, monkeypatch: pytest.MonkeyPatch, walks: _Walks
) -> None:
    """A resend of an earlier answer whose way to the inbox overlaps its correction's acceptance
    is acknowledged and moves nothing back, and the road files the folder's answer under the
    Session that sent it."""
    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        PortfolioResearchOperations,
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
    observer = roads.operations.observer
    walks.own(observer, roads, observer.queue_road_advance, observer.drain_wakes)
    # The road files nothing until the replay below: each walk a send queues is held.
    with monkeypatch.context() as patch, walks.holding():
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


@contextlib.contextmanager
def _write_outlasts_evidence_preparation(
    service: Any, monkeypatch: pytest.MonkeyPatch
) -> Iterator[list[str]]:
    """Hold the real gate across the request's 30-second deadline on the gate's clock."""
    from alphalattice.control.workspace_runtime import mutation_gate

    gate = service.session.activity.gate
    operations = service.session.operations
    owner = type(operations)
    execute = owner.execute
    requested, held, released = threading.Event(), threading.Event(), threading.Event()
    elapsed: contextvars.ContextVar[float] = contextvars.ContextVar("gate_elapsed", default=0.0)
    refusals: list[str] = []

    def writer() -> None:
        assert requested.wait(30)
        with gate.hold():
            held.set()
            assert released.wait(60)

    def attempt(
        instance: Any, request: PortfolioResearchOperationRequest, **kwargs: Any
    ) -> dict[str, Any]:
        if (
            instance is not operations
            or request.operation != "EVIDENCE_PREPARE"
            or released.is_set()
        ):
            return execute(instance, request, **kwargs)
        requested.set()
        assert held.wait(10)
        with mutation_gate.request_deadline(time.monotonic() + 30):
            token = elapsed.set(31)
            try:
                answer = execute(instance, request, **kwargs)
            finally:
                elapsed.reset(token)
        refusals.append(answer.get("failure_code", ""))
        return answer

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as worker:
        patch.setattr(mutation_gate, "monotonic", lambda: time.monotonic() + elapsed.get())
        patch.setattr(owner, "execute", attempt)
        writing = worker.submit(writer)
        try:
            yield refusals
        finally:
            released.set()
            requested.set()
            writing.result(timeout=10)


@pytest.mark.proves("product_host.a_road_admits_each_finished_step_once")
@pytest.mark.parametrize("cancel", [False, True], ids=["release", "cancel"])
def test_preparation_a_held_writer_refused_waits_for_the_gate(
    host: Any, admitted: list[str], monkeypatch: pytest.MonkeyPatch, cancel: bool
) -> None:
    """A preparation declined by the writer's gate stays with the Host until release or cancel."""
    service = host()
    _sub_agents_read(service)
    with _write_outlasts_evidence_preparation(service, monkeypatch) as refusals:
        waited = _sent(
            service, "ROAD_RUN", {**_inputs(service, "writer-busy"), "wait_seconds": 0.1}
        )
        road_id = waited["road_id"]
        state = _settled(service, road_id, "preparation")
        assert state.checkpoint is None, state.checkpoint
        assert refusals == ["workspace_context.writer_busy"]
        assert waited["status"] == "STILL_RUNNING", waited
        assert waited["next_requests"]["run"]["road_id"] == road_id
        roads = service.session.operations.roads
        roads.task_moved(str(uuid4()))
        roads.place_freed()
        assert refusals == ["workspace_context.writer_busy"]
        assert _PREPARATION not in admitted
        if cancel:
            cancelled = _execute(service, "ROAD_CANCEL", road_id=road_id)
            assert cancelled["status"] == "ROAD_CANCELLED", cancelled
            assert cancelled["cancelled_task_id"] is None
    resumed = _settled(service, road_id, "briefs")
    if cancel:
        assert resumed.ended == "CANCELLED"
        assert _PREPARATION not in admitted
    else:
        assert resumed.checkpoint is not None and resumed.checkpoint[1:3] == ("JUDGEMENT", "briefs")
        assert admitted.count(_PREPARATION) == 1


def _lead(
    service: Any,
    capsys: pytest.CaptureFixture[str],
    *words: str,
    exits: int | None = 0,
    during: Any = None,
    view: str = "full",
    workspace: Path | None = None,
) -> dict[str, Any]:
    """One command a lead with no history runs as the skill words it, through the real CLI and
    the Host's HTTP door, while the Host's own Tasks and wakes run, and `during` once it runs."""
    from alphalattice.control.product_host.plugins.registry import BUILTIN_NATIVE_HOSTS
    from alphalattice.interface.local_application.cli import main
    from alphalattice.interface.local_application.native_usage import native_host_scope

    line = ["--workspace", str(workspace or service.session.workspace), "--view", view, *words]
    ended: list[int] = []

    def run() -> None:
        with native_host_scope(BUILTIN_NATIVE_HOSTS):
            ended.append(main(line, serve=lambda _: 99))

    worker = threading.Thread(target=run)
    worker.start()
    if during is not None:
        during()
    deadline = time.monotonic() + 240
    while worker.is_alive() and time.monotonic() < deadline:
        service.drain()
        service.session.activity.drain_wakes()
        worker.join(0.2)
    assert not worker.is_alive(), words
    output = capsys.readouterr().out
    printed = json.loads(output)
    if view == "summary" and printed.get("next_action") == "DISPATCH_ANALYSTS":
        assert b"spawn_agent(" in output.encode()[:2048] and len(output) < 30_000
    assert exits is None or ended == [exits], printed
    return printed if view == "summary" else printed["data"]


def _oversized_analyst_dispatch(
    service: Any,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    line: list[str],
    accepted: dict[str, Any],
) -> None:
    """Exercise the accepted reply at the CLI boundary without preparing forty briefs."""
    from alphalattice.interface.local_application.client import LocalResearchClient

    workspace = service.session.workspace
    folders = [str(workspace / "output" / ("x" * 190) / f"analyst-{i:02}") for i in range(40)]
    bundles = [
        {"bundle_directory": folder, "answer_file": str(Path(folder) / "answer.json")}
        for folder in folders
    ]
    checkpoint = {
        **accepted["checkpoint"],
        "analyst_bundles": bundles,
        "answer_folders": folders,
        "analyst_packs": [folders[i : i + 2] for i in range(0, len(folders), 2)],
    }
    whole = accepted | {"checkpoint": checkpoint}
    raw = json.dumps(whole).encode()
    assert len(raw) > 30_000

    def exchange(_client, document):
        assert document["operation"] == "ANALYST_READS_SET"
        return whole, raw

    with monkeypatch.context() as patch:
        patch.setattr(LocalResearchClient, "exchange", exchange)
        summary = _lead(service, capsys, *line, view="summary")
    file = Path(summary["full_answer"]["file"])
    assert file == Path(summary["output_file"]) and file.is_relative_to(workspace / "output")
    assert json.loads(file.read_bytes()) == whole
    saved = _lead(
        service,
        capsys,
        "answer",
        "show",
        "--file",
        str(file),
        "--section",
        "checkpoint.analyst_packs",
        view="summary",
    )
    assert saved["data"]["value"] == checkpoint["analyst_packs"]


def _offered_run(answer: dict[str, Any]) -> dict[str, Any]:
    """The run offered now, or after the test has submitted the outstanding receipts."""
    return answer["next_requests"].get("run") or answer["next_templates"]["run"]["request"]


def _run_line(answer: dict[str, Any]) -> list[str]:
    """The answer's run request, as the command the skill has the lead run."""
    run = _offered_run(answer)
    return [
        "road",
        "run",
        "--road-id",
        run["road_id"],
        "--road-checkpoint",
        str(run["road_checkpoint"]),
    ]


def _cannot_store(*_args: Any, **_named: Any) -> None:
    raise OSError("no room")


def _begun_on_a_goal(
    service: Any, *, reads_only: bool, kind: str = "RESEARCH"
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A goal, and a review begun on it by a lead whose session may only read, or may write."""
    declaration = {
        "title": "Review",
        "objective": "The book's Evidence, reviewed.",
        "kind": kind,
        "criteria": [{"criterion_id": "review", "text": "The review is published."}],
    }
    lead = RequestProvenance("codex", "lead-thread", reads_only=reads_only)
    token = REQUEST_PROVENANCE.set(lead)
    try:
        goal = _execute(service, "GOAL_OPEN", goal_declaration=declaration, change_reason="Review")
        return goal, _run(service, **_inputs(service, "analysts-on-a-goal"))
    finally:
        REQUEST_PROVENANCE.reset(token)


@pytest.mark.proves("product_host.a_read_only_readers_answer_is_the_hosts_to_write")
@pytest.mark.parametrize(
    "case",
    ["changed", "missing", "received", "same", "no-thread", "other-goal", "unreadable", "reading"],
)
def test_first_use_names_a_restart_only_for_an_unreceived_acceptance(
    host: Any, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """A legacy folder gets a way on without filing other words or disturbing a receipt."""
    from alphalattice.control.product_host.composition import committee
    from alphalattice.control.product_host.composition.evidence_review_bundles import (
        EvidenceReviewBundles,
    )
    from alphalattice.interface.local_application.cli_contract import ANSWER_LANGUAGE
    from alphalattice.protocols.actor_execution.answers import answer_digest

    service = host()
    _sub_agents_read(service)
    if case == "no-thread":
        begun = _run(service, **_inputs(service, "review-without-a-thread"))
        _begun_on_a_goal(service, reads_only=False, kind="FIRST_USE")
    else:
        _, begun = _begun_on_a_goal(service, reads_only=False, kind="FIRST_USE")
    folder, *_ = _answer_the_briefs(service, begun["checkpoint"])
    kept = folder / "answer.json"
    answer = json.loads(kept.read_text("utf-8"))
    digest = answer_digest(answer)
    road = begun["road_id"]
    operations = service.session.operations
    state = operations.roads.ledger.read(road)
    update = str(uuid4())
    operations.roads.ledger.amended(road, {**state.inputs, "update_task_id": update})
    bundle = EvidenceReviewBundles(service.review).agent_bundle(str(folder))
    assert bundle is not None
    store = operations.goals.store
    thread = committee.thread_of(store, committee.thread_id(bundle.record_hash))

    if case == "no-thread":
        assert thread is None
    elif case != "reading":
        assert thread is not None
        reader = REQUEST_PROVENANCE.set(RequestProvenance("codex", "reader"))
        try:
            with monkeypatch.context() as legacy:
                legacy.setattr(operations.roads, "receive", lambda *_, **__: True)
                sent = _execute(
                    service,
                    "AGENT_ANSWER_SUBMIT",
                    bundle_directory=str(folder),
                    agent_answer=answer,
                    committee_key=thread.key("ANALYST"),
                )
            assert sent["status"] == "ACCEPTED", sent
        finally:
            REQUEST_PROVENANCE.reset(reader)
        assert committee.accepted_digest(store, bundle) == digest

    if case == "received":
        operations.roads.ledger.answered(road, str(folder), digest, {}, accepted=answer)
    if case == "missing":
        kept.unlink()
    elif case not in {"same", "unreadable", "reading"}:
        answer["notes"] = "The folder holds different words."
        kept.write_text(json.dumps(answer), encoding="utf-8")

    before = operations.roads.ledger.read(road)
    action = {"road": "evidence-review", "bundle_directory": str(folder)}
    other = None
    if case == "other-goal":
        other, _ = _begun_on_a_goal(service, reads_only=False)
    lead = REQUEST_PROVENANCE.set(
        RequestProvenance("codex", "lead-thread", goal_id=other["goal_id"] if other else None)
    )
    try:
        with monkeypatch.context() as fault:
            if case == "unreadable":
                read_bytes = Path.read_bytes

                def sharing_refusal(path: Path) -> bytes:
                    if path == kept:
                        raise PermissionError("answer file is in use")
                    return read_bytes(path)

                fault.setattr(Path, "read_bytes", sharing_refusal)
            elif case == "reading":

                def no_thread_read(*_args: Any) -> Any:
                    pytest.fail("the reader has not filed an answer")

                fault.setattr(committee, "thread_of", no_thread_read)
            found = _execute(service, "ROAD_PROPOSE", **action)
        if case in {"changed", "missing"}:
            assert found["failure_code"] == "road.review_restart_required", found
            assert "data already saved" in found["detail"]
            requests = found["next_requests"]
            assert set(requests) == {"cancel", "review"}
            assert requests["cancel"] == {"operation": "ROAD_CANCEL", "road_id": road}
            restart = requests["review"]["road_inputs"]
            assert (restart["strategy_package_id"], restart["update_task_id"]) == (
                state.inputs["strategy_package_id"],
                update,
            )
            directory = Path(restart["bundle_directory"])
            assert directory.is_relative_to(Path(service.session.workspace))
            assert not directory.exists()
            chinese = ANSWER_LANGUAGE.set("zh")
            try:
                translated = _execute(service, "ROAD_PROPOSE", **action)
            finally:
                ANSWER_LANGUAGE.reset(chinese)
            assert "无需重新获取数据" in translated["detail"]
            assert translated["next_requests"] == requests
        else:
            assert found["status"] == "ROAD_PROPOSED", found
            assert set(found["next_requests"]) == {"run"}
    finally:
        REQUEST_PROVENANCE.reset(lead)
    after = operations.roads.ledger.read(road)
    assert (after.checkpoint, after.received, after.ended) == (
        before.checkpoint,
        before.received,
        before.ended,
    )
    assert committee.accepted_digest(store, bundle) == (
        None if case in {"no-thread", "reading"} else digest
    )


def _handed(service: Any, folder: Path, answer: Any, **changed: Any) -> dict[str, Any]:
    """The answer handed to the server's tool by the call its bundle's README writes."""
    from alphalattice.interface.local_application.mcp_stdio import tool_request

    readme = (folder / "README.md").read_text("utf-8")
    call = re.search(r"`(\w+)\((\{.+?\}) *\)`", readme.replace("<your answer>", "null"))
    assert call is not None and "--file" not in readme, readme
    given = {**json.loads(call[2]), "agent_answer": answer, **changed}
    fields = tool_request(call[1], given)
    token = REQUEST_PROVENANCE.set(RequestProvenance("codex", "reader"))
    try:
        return _execute(service, fields.pop("operation"), **fields)
    finally:
        REQUEST_PROVENANCE.reset(token)


def _sent(service: Any, operation: str, fields: dict[str, Any]) -> dict[str, Any]:
    """One request sent as the caller's Session, while the Host's own Tasks and wakes run."""
    sent: list[Any] = []
    context = contextvars.copy_context()

    def send() -> None:
        try:
            sent.append(context.run(_execute, service, operation, **fields))
        except Exception as error:  # raised again on the test's thread
            sent.append(error)

    worker = threading.Thread(target=send)
    worker.start()
    deadline = time.monotonic() + 240
    while worker.is_alive() and time.monotonic() < deadline:
        service.drain()
        service.session.activity.drain_wakes()
        worker.join(0.2)
    assert not worker.is_alive(), (operation, fields)
    if isinstance(sent[0], Exception):
        raise sent[0]
    return cast(dict[str, Any], sent[0])


def _sub_agents_answer(service: Any, held: dict[str, Any]) -> None:
    """The briefs' readers: each writes its bundle's answer and sends it by the route its
    README gives it, keyed on its bundle's thread where the bundle has one."""
    checkpoint = held["checkpoint"]
    if analysts := checkpoint.get("analyst_bundles"):
        folders = _answer_the_briefs(service, {**checkpoint, "analyst_bundles": analysts})
    else:
        folder = Path(checkpoint["cro_bundle"]["bundle_directory"])
        book = checkpoint["book"]["result_hash"]
        code, dossier = service.request(f"/api/cro/dossier?result_hash={book}")
        assert code == 200, dossier
        review = answer_body(dossier["dossier"], _submission().model_dump(mode="json"))
        (folder / "answer.json").write_text(json.dumps(review), encoding="utf-8")
        folders = [folder]
    for at, folder in enumerate(folders):
        if "bundle_submit(" in (folder / "README.md").read_text("utf-8"):
            answer = json.loads((folder / "answer.json").read_text("utf-8"))
            (folder / "answer.json").unlink()  # this reader can write no file
            sent = _handed(service, folder, answer)
        elif "--key" in (folder / "README.md").read_text("utf-8"):
            sent = _member_submits(service, folder, f"reader-{at}")
        else:
            sent = _submit(service, folder)
        assert sent["status"] == "ACCEPTED", sent


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
@pytest.mark.parametrize("opening", [False, True, "restarted", "writer-wait", "read-only"])
def test_a_literal_follower_drives_a_first_day_review_to_its_publication(
    host: Any, monkeypatch: pytest.MonkeyPatch, opening: bool | str
) -> None:
    """A lead that only sends each answer's next requests, its readers answering keyed, reaches
    the published review with no resend and no checkpoint answered twice. Readers whose session
    may only read reach it by the server's tool."""
    from alphalattice.control.product_host.composition import evidence_review_bundles
    from alphalattice.interface.local_application.portfolio_research import decision_hash

    # The person is asked even for the fixture's single bundle, as on a first day's review.
    monkeypatch.setattr(evidence_review_bundles, "ANALYST_SESSION_BYTES", 0)
    monkeypatch.setenv("CODEX_THREAD_ID", "lead-thread")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    service = host()
    declaration = {
        "title": "Review",
        "objective": "The book's Evidence, reviewed.",
        "kind": "FIRST_USE" if opening else "RESEARCH",
        "criteria": [{"criterion_id": "review", "text": "The review is published."}],
    }
    lead = RequestProvenance("codex", "lead-thread", reads_only=opening == "read-only")
    token = REQUEST_PROVENANCE.set(lead)
    try:
        goal = _execute(service, "GOAL_OPEN", goal_declaration=declaration, change_reason="Review")
        assert goal["status"] == "GOAL_SAVED", goal
        asked = [question["code"] for question in goal.get("person_questions", [])]
        assert asked == (["network.daily_updates"] if opening else [])
        road = {**_inputs(service, "follower-analysts"), "wait_seconds": 20}
        interruption = (
            _write_outlasts_evidence_preparation(service, monkeypatch)
            if opening == "writer-wait"
            else contextlib.nullcontext()
        )
        with interruption as refusals:
            answer = _sent(
                service, "ROAD_RUN", {**road, "wait_seconds": 0.1} if refusals is not None else road
            )
            if opening:
                # The first-use activation records the road it approved on this goal.
                service.session.operations.goals.store.attribute(
                    UUID(goal["goal_id"]), {"review_road": answer["road_id"]}
                )
            if refusals is not None:
                state = _settled(service, answer["road_id"], "preparation")
                assert state.checkpoint is None, state.checkpoint
                assert refusals == ["workspace_context.writer_busy"]
                assert answer["status"] == "STILL_RUNNING", answer
        stopped: list[str] = []
        seen: list[tuple[Any, ...]] = []
        for _turn in range(16):
            held = (answer["status"], answer.get("checkpoint_seq"), answer.get("step"))
            assert held not in seen or held[0] == "STILL_RUNNING", ("answered twice", answer)
            seen.append(held)
            assert len([v for v in seen if v[0] == "STILL_RUNNING"]) < 6, ("stalled", seen)
            if answer["status"] in {"ENDED", "REFUSED"}:
                break
            if opening == "restarted" and answer["status"] == "JUDGEMENT" and not stopped:
                # Its delegation ended with the briefs written and unanswered: the Host stops the
                # road, then starts it again on the same inputs, in the same folder.
                stopped.append(answer["road_id"])
                service.session.operations.roads.cancel_when_free(stopped[0])
                ended = _sent(service, "ROAD_RUN", {"road_id": stopped[0], "wait_seconds": 20})
                assert ended["outcome"] == "CANCELLED", ended  # once its walk lets go
                answer = _sent(service, "ROAD_RUN", road)
                assert answer["road_id"] != stopped[0], answer
                continue
            requests = dict(answer["next_requests"])
            if answer["status"] == "JUDGEMENT":
                assert "run" not in requests
                template = answer["next_templates"]["run"]
                assert (
                    template["condition"] == "Run this after all specialist answer receipts are in."
                )
                commands = client._next_commands(answer, service.session.workspace) or {}
                templates = client._next_commands(answer, service.session.workspace, left=True)
                assert "run" not in commands and templates is not None
                assert templates["run"]["condition"] == template["condition"]
                assert "--road-checkpoint" in templates["run"]["command"]
                _sub_agents_answer(service, answer)
                requests["run"] = template["request"]
            for request in requests.values():
                fields = {k: v for k, v in request.items() if k != "operation"}
                assert request["operation"] != "AGENT_ANSWER_SUBMIT", ("a resend", answer)
                if (said := fields.get("person_confirmation")) is not None:  # the relay's template
                    fields["analyst_reads_mode"] = fields["analyst_reads_mode"] or "SUBAGENTS"
                    line = {**request, **fields}
                    del line["person_confirmation"]
                    words = "Use sub-agents."  # the person's own, as the CLI binds them
                    fields["person_confirmation"] = {
                        **said,
                        "words": words,
                        "decision_hash": decision_hash(line),
                    }
                if request["operation"] == "ROAD_RUN":
                    fields["wait_seconds"] = 20
                sent = _sent(service, request["operation"], fields)
                assert sent["status"] != "REFUSED", (request, sent)
                if request["operation"] == "ROAD_RUN":
                    answer = sent
    finally:
        REQUEST_PROVENANCE.reset(token)
    assert (answer["status"], answer.get("outcome")) == ("ENDED", "ENDED"), (seen, answer)
    assert answer["checkpoint"]["status"] == "REVIEW_PUBLISHED", answer
    briefed = [("JUDGEMENT", "briefs")] * (1 + len(stopped))  # started again, offered again
    assert [v[:3:2] for v in seen if v[0] != "STILL_RUNNING"] == [
        ("PERSON_DECISION", "briefs"),
        *briefed,
        ("JUDGEMENT", "analyses"),
        ("ENDED", None),
    ], seen


@pytest.mark.proves("product_host.a_read_only_readers_answer_is_the_hosts_to_write")
@pytest.mark.untyped_failure
@pytest.mark.parametrize("part", [False, True], ids=["whole-brief", "one-part"])
def test_a_read_only_readers_answer_is_checked_before_the_host_writes_it(
    host: Any, monkeypatch: pytest.MonkeyPatch, part: bool
) -> None:
    """The Host writes an answer only for the bundle's own key and never over a file nobody has
    sent, which it refuses before it accepts anything; the same call then finishes. The same
    answer by the command is the same record."""
    from alphalattice.control.product_host.composition.evidence_review_application import (
        ANSWER_CATEGORY,
        EvidenceReviewApplication,
    )
    from alphalattice.protocols.actor_execution.answers import ANSWER_CORRECTION_BOUND

    if part:
        monkeypatch.setattr(EvidenceReviewApplication, "briefed_preparation", lambda *_: True)
    service = host()
    _sub_agents_read(service)
    goal, begun = _begun_on_a_goal(service, reads_only=True)
    folder, *_ = _answer_the_briefs(service, begun["checkpoint"])
    kept = folder / "answer.json"
    answer = json.loads(kept.read_text("utf-8"))
    kept.unlink()

    wrong = {"committee_key": "0" * 32}, {"bundle_directory": str(folder.parent / "none")}
    refused = [_handed(service, folder, answer, **changed) for changed in wrong]
    codes = [one["failure_code"] for one in refused]
    assert codes == ["committee.message_refused:KEY", "agent_bundle.not_prepared"], refused
    assert not kept.exists()

    unsent, publish = '{"findings": []}', service.review.artifacts.publish
    exists = service.review.artifacts.exists

    def beside_a_count(category: str, *named: Any) -> Any:
        if category == ANSWER_CATEGORY:  # an answer is being counted: put there meanwhile
            kept.write_text(unsent, encoding="utf-8")
        return exists(category, *named)

    def not_filed(given):
        before = kept.read_bytes() if kept.exists() else None
        with monkeypatch.context() as down:
            down.setattr(service.review.artifacts, "publish", _cannot_store)
            with pytest.raises(OSError, match="no room"):
                _handed(service, folder, given)
        assert (kept.read_bytes() if kept.exists() else None) == before
        return before

    first = {"findings": [{**answer["findings"][0], "causal_channel": "y" * 20_001}]}
    assert not_filed(first) is None  # an answer that was not filed leaves no file nobody sent
    for used in range(1, ANSWER_CORRECTION_BOUND + 2):  # to the budget's edge, and past it
        held = kept.read_bytes() if kept.exists() else None  # the Host's own, once corrected
        long = {"findings": [{**answer["findings"][0], "causal_channel": "x" * (20_000 + used)}]}
        with monkeypatch.context() as late:
            late.setattr(service.review.artifacts, "exists", beside_a_count)
            beside = _handed(service, folder, long)
        assert beside["failure_code"] == "agent_bundle.answer_file_unsent", beside
        kept.unlink()
        if held is not None:
            kept.write_bytes(held)
        if used > ANSWER_CORRECTION_BOUND:
            break  # refused for its file, a last answer that is still wrong settles nothing
        for _again in range(2):  # sent again after its refusal, then once more: counted once
            over = _handed(service, folder, long)
            assert (over["status"], over["next_action"]) == (
                "CORRECT",
                "CORRECT_THE_NAMED_ITEMS_AND_SUBMIT_AGAIN",
            ), over
            assert over["rounds_left"] == ANSWER_CORRECTION_BOUND - used + 1, over
        assert over["problems"], over
    filed: list[Any] = []

    def filed_beside(category: str, *record: Any, **named: Any) -> Any:
        published = publish(category, *record, **named)
        if category == ANSWER_CATEGORY:
            filed.append(record)
            kept.write_text(unsent, encoding="utf-8")  # put there while the answer is taken
        return published

    ended, execute_stage = threading.Event(), AlternativeEvidenceDocumentTaskAdapter.execute_stage

    def at_work(adapter: Any, **stage: Any) -> Any:
        ended.wait(60)
        return execute_stage(adapter, **stage)

    # The answer's own Task stays at work: a finished one answers for itself and files nothing.
    monkeypatch.setattr(AlternativeEvidenceDocumentTaskAdapter, "execute_stage", at_work)
    try:
        assert not_filed(answer) is not None  # what its reader sent before is still there, whole

        monkeypatch.setattr(service.review.artifacts, "publish", filed_beside)
        kept.write_text(unsent, encoding="utf-8")  # written before it, never sent
        for taken_first in (0, 1):
            beside = _handed(service, folder, answer)
            assert beside["failure_code"] == "agent_bundle.answer_file_unsent", beside
            assert (len(filed), kept.read_text("utf-8")) == (taken_first, unsent)
            assert _received(service, begun["road_id"]) == 0
            kept.unlink()
    finally:
        ended.set()
        monkeypatch.undo()

    taken = _handed(service, folder, answer)
    assert taken["status"] == "ACCEPTED", taken
    assert json.loads(kept.read_text("utf-8")) == answer
    call = re.search(r'"committee_key": "([^"]+)"', (folder / "README.md").read_text("utf-8"))
    token = REQUEST_PROVENANCE.set(RequestProvenance("codex", "reader", goal_id=goal["goal_id"]))
    try:
        by_file = _execute(
            service,
            "AGENT_ANSWER_SUBMIT",
            bundle_directory=str(folder),
            agent_answer=json.loads(kept.read_text("utf-8")),
            committee_key=call[1] if call else None,
        )
    finally:
        REQUEST_PROVENANCE.reset(token)
    assert by_file["answer_reference"] == taken["answer_reference"], by_file
    assert _handed(service, folder, answer)["answer_reference"] == taken["answer_reference"]
    assert _received(service, begun["road_id"]) == 1
    assert _handed(service, folder, {"findings": []})["status"] == "REFUSED"
    assert json.loads(kept.read_text("utf-8")) == answer


@pytest.mark.proves("product_host.a_read_only_readers_answer_is_the_hosts_to_write")
@pytest.mark.parametrize("member", [False, True])
@pytest.mark.parametrize("wrote", [None, "other words"], ids=["no-file", "another-file"])
def test_a_folder_holds_the_answer_its_members_key_was_accepted_with(
    host: Any, member: bool, wrote: str | None
) -> None:
    """What a member's key was accepted with stands in its folder, whatever it wrote there before,
    and its lead's keyless filing reads the receipt; with no goal the Host writes nothing."""
    from alphalattice.control.product_host.composition.committee import ANSWER_TOOL

    service = host()
    _sub_agents_read(service)
    if member:
        _goal, begun = _begun_on_a_goal(service, reads_only=False)
    else:
        begun = _run(service, **_inputs(service, "no-member"))
    folder, *_ = _answer_the_briefs(service, begun["checkpoint"])
    kept, readme = folder / "answer.json", folder / "README.md"
    answer = json.loads(kept.read_text("utf-8"))
    kept.unlink()
    if wrote is not None:
        draft = {**answer, "findings": [{**answer["findings"][0], "summary": wrote}]}
        kept.write_text(json.dumps(draft), encoding="utf-8")
    before = kept.read_bytes() if wrote is not None else None
    route = readme.read_text("utf-8")
    readme.write_text(f"{route}\n> Call `{ANSWER_TOOL}{{...}})`.\n", encoding="utf-8")
    key = re.search(r"--key (\w+)", route)
    assert (key is not None) is member, route
    keyed = {"bundle_directory": str(folder), "agent_answer": answer}
    token = REQUEST_PROVENANCE.set(RequestProvenance("codex", "reader"))
    try:
        given = key[1] if key else "0" * 32
        told = _execute(service, "AGENT_ANSWER_SUBMIT", **keyed, committee_key=given)
    finally:
        REQUEST_PROVENANCE.reset(token)
    if member:
        assert told["status"] == "ACCEPTED", told
        assert json.loads(kept.read_text("utf-8")) == answer
    else:
        assert (kept.read_bytes() if kept.exists() else None) == before, told
        assert _received(service, begun["road_id"]) == 0, told
        kept.write_text(json.dumps(answer), encoding="utf-8")
    lead = REQUEST_PROVENANCE.set(RequestProvenance("codex", "lead-thread"))
    try:
        assert _submit(service, folder)["status"] == "ACCEPTED", told
    finally:
        REQUEST_PROVENANCE.reset(lead)
    assert _received(service, begun["road_id"]) == 1


_THREAD = str(uuid4())  # a Codex thread id, made per run


@pytest.fixture
def codex_queue(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """A `codex` first on PATH that answers its queue's help and records each queued line."""
    import sys

    folder, calls = tmp_path / "codex-bin", tmp_path / "codex-queue.jsonl"
    folder.mkdir()
    recorder = folder / "recorder.py"
    recorder.write_text(
        "import json, os, sys\n"
        "args = sys.argv[1:]\n"
        "if args[:2] == ['queue', '--thread']:\n"
        "    with open(os.environ['FAKE_CODEX_QUEUE'], 'a', encoding='utf-8') as out:\n"
        "        out.write(json.dumps(args) + '\\n')\n"
        "    print(f'Queued message fixture-item for thread {args[2]}.')\n",
        encoding="utf-8",
    )
    if os.name == "nt":
        (folder / "codex.cmd").write_text(f'@"{sys.executable}" "{recorder}" %*\r\n')
    else:
        (folder / "codex").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{recorder}" "$@"\n')
        (folder / "codex").chmod(0o755)
    monkeypatch.setenv("PATH", str(folder) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setenv("CODEX_THREAD_ID", _THREAD)
    monkeypatch.setenv("FAKE_CODEX_QUEUE", str(calls))
    return lambda: (
        [json.loads(line) for line in calls.read_text("utf-8").splitlines()]
        if calls.exists()
        else []
    )


@pytest.mark.proves("product_host.a_codex_lead_is_woken_at_each_road_checkpoint")
def test_a_codex_lead_is_woken_once_at_each_checkpoint_and_never_at_a_tasks_end(
    host: Any, capsys: pytest.CaptureFixture[str], codex_queue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With `--notify codex-queue`, `strategy-book review` returns at once and the Host queues
    one line to the thread at each of the road's checkpoints, naming the read that answers it;
    no Task's end queues one, and a call that answers at once leaves the road's wake as it was."""
    monkeypatch.setattr(session_wakes, "QUIET_SECONDS", 0.0)  # the lead has ended its turn
    service = host()
    _sub_agents_read(service)
    analysts = str(_place(service, "codex-analysts"))
    package = TEST_PACKAGE.strategy_id
    review = ("strategy-book", "review", "--package", package, "--dir", analysts)
    waked = _lead(service, capsys, *review, "--notify", "codex-queue", exits=None)
    assert (waked["status"], waked.get("wake")) == ("STILL_RUNNING", "REGISTERED"), waked
    road, roads = waked["road_id"], service.session.operations.roads
    assert _settled(service, road, "briefs").checkpoint[2] == "briefs"
    service.session.activity.drain_wakes()
    ((*queue, line),) = codex_queue()
    assert queue == ["queue", "--thread", _THREAD, "--message"]
    assert line.endswith(f"road run --road-id {road}"), line
    briefs = _lead(service, capsys, "road", "run", "--road-id", road)  # the line's read
    assert (briefs["status"], briefs["step"]) == ("JUDGEMENT", "briefs"), briefs
    held = _run(service, road_id=road, wake_thread=str(uuid4()))  # answers now, wake kept
    assert held["step"] == "briefs" and roads.ledger.read(road).wake == {"thread": _THREAD}
    for number, folder in enumerate(_answer_the_briefs(service, briefs["checkpoint"])):
        sub = _member_submits(service, folder, f"member-{number}")  # its bundle's own route
        assert sub["status"] == "ACCEPTED", sub
    sent_on = ("review", "continue", "--dir", analysts, "--notify", "codex-queue")
    again = _lead(service, capsys, *sent_on, exits=None)  # resends the accepted answers
    assert again["status"] in {"STILL_RUNNING", "JUDGEMENT"}, again
    assert _settled(service, road, "analyses").checkpoint[2] == "analyses"
    service.session.activity.drain_wakes()
    lines = [call[-1] for call in codex_queue()]  # the road's wake stands at each checkpoint
    assert len(lines) == 2 and lines[1].endswith(f"road run --road-id {road}"), lines


def _held_at_the_briefs(service: Any, folder: str, **more: Any) -> tuple[str, list[Path]]:
    """A road held at the Analysts' briefs, each answer written to its folder and none sent."""
    _sub_agents_read(service)
    started = _run(service, **_inputs(service, folder, **more))
    road = str(started["road_id"])
    state = _settled(service, road, "briefs")
    assert state.checkpoint is not None and state.checkpoint[2] == "briefs", state
    return road, _answer_the_briefs(service, state.checkpoint[3])


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
def test_review_continue_places_the_cros_bundle_in_its_cro_dir_and_the_road_keeps_it(
    host: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    """`review continue --cro-dir` on the road's folders sends the answers and the road writes
    the CRO's bundle in that folder; once read, another folder is refused."""
    service = host()
    road, _folders = _held_at_the_briefs(service, "cro-dir-analysts")
    analysts, cro = _place(service, "cro-dir-analysts"), _place(service, "named-cro")
    moved = _lead(
        service, capsys, "review", "continue", "--dir", str(analysts), "--cro-dir", str(cro)
    )
    assert (moved["road_id"], moved["step"]) == (road, "analyses"), moved
    placed = Path(moved["checkpoint"]["cro_bundle"]["bundle_directory"])
    assert cro.resolve() in (placed, placed.parent), placed
    elsewhere = {"cro_directory": str(_place(service, "elsewhere"))}
    refused = _run(service, road_id=road, road_inputs=elsewhere)
    assert refused.get("failure_code") == "road.input_used", refused


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
@pytest.mark.parametrize("order", ["given-first", "taken-first"])
def test_a_cro_folder_given_while_the_walk_runs_is_used_before_it_is_taken_and_refused_after(
    host: Any, monkeypatch: pytest.MonkeyPatch, order: str
) -> None:
    """The walk the last Analyst answer starts takes the CRO folder once, under the owner's
    lock: a folder given before that is the one it uses, one given after is refused by name."""
    from alphalattice.control.product_host.composition.roads import RoadLedger

    service = host()
    road, (folder, *_more) = _held_at_the_briefs(service, f"{order}-analysts")
    named = {"road_inputs": {"cro_directory": str(_place(service, f"{order}-cro"))}}
    at_take, amended, let_go = threading.Event(), threading.Event(), threading.Event()
    take, amend = Roads.take, RoadLedger.amended

    def taking(owner: Roads, road_id: str, key: str) -> Any:
        value = None if order == "given-first" else take(owner, road_id, key)
        at_take.set()
        assert let_go.wait(60)
        return take(owner, road_id, key) if order == "given-first" else value

    def recording(ledger: RoadLedger, *args: Any, **kwargs: Any) -> None:
        amend(ledger, *args, **kwargs)
        amended.set()

    monkeypatch.setattr(Roads, "take", taking)
    monkeypatch.setattr(RoadLedger, "amended", recording)
    assert _submit(service, folder)["status"] == "ACCEPTED"  # its walk waits at the take
    walk = threading.Thread(target=_settled, args=(service, road, "analyses"))
    walk.start()
    assert at_take.wait(60)
    given: list[dict[str, Any]] = []
    call = threading.Thread(target=lambda: given.append(_run(service, road_id=road, **named)))
    call.start()
    if order == "given-first":
        assert amended.wait(60)  # recorded while the walk waits to take the folder
    else:
        call.join(60)
        assert given[0].get("failure_code") == "road.input_used", given
    let_go.set()
    walk.join(120)
    call.join(60)
    cro = Path(_settled(service, road, "analyses").checkpoint[3]["cro_bundle"]["bundle_directory"])
    used = _place(service, f"{order}-cro").resolve() in (cro, cro.parent)
    assert used is (order == "given-first"), cro


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
def test_an_answer_rewritten_after_it_was_sent_is_awaited_again(host: Any) -> None:
    """The folders a held checkpoint awaits are read by what each holds now: an answer the road
    received and then rewritten in its folder is awaited again, so `review continue` sends it."""
    service = host()
    road, (folder, *_more) = _held_at_the_briefs(service, "rewritten-analysts")
    analysts = str(_place(service, "rewritten-analysts"))

    def awaited() -> list[str]:  # before the Host's wake thread walks the road on
        found = _execute(service, "ROAD_PROPOSE", road="evidence-review", bundle_directory=analysts)
        assert (found["road_id"], found["step"]) == (road, "briefs"), found
        return [str(Path(each)) for each in found["answers_awaited"]]

    assert _submit(service, folder)["status"] == "ACCEPTED"
    assert str(folder) not in awaited()
    answer = json.loads((folder / "answer.json").read_text("utf-8"))
    answer["findings"][0]["summary"] += " Corrected."
    (folder / "answer.json").write_text(json.dumps(answer), encoding="utf-8")
    assert str(folder) in awaited()


_HELD = {"status": "ROAD_PROPOSED", "road_id": "r1"}


class _RoadDoor:
    """A Host whose road awaits two Analyst folders; it answers ROAD_RUN as `run` says."""

    def __init__(self, root: Path, run: dict[str, Any], ended: str | None = None) -> None:
        self.workspace = root.parent
        self.awaited = [root / "a", root / "b"]
        self.run, self.sent, self.offer = run, list[dict[str, Any]](), dict[str, Any]()
        self.ended, self.evidence = ended, dict[str, Any]()
        self.timeouts: list[float | None] = []

    def request(self, document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        self.sent.append(document)
        self.timeouts.append(timeout)
        match document["operation"]:
            case "ROAD_PROPOSE":
                awaited = [] if self.ended else [str(each) for each in self.awaited]  # unended only
                ended = {"ended": self.ended} if self.ended else {}
                return {**_HELD, "checkpoint_seq": 3, "answers_awaited": awaited, **ended}
            case "AGENT_ANSWER_SUBMIT":
                return {"status": "ACCEPTED"}
            case "CONTROLS":
                return dict(self.offer)
            case "EVIDENCE_CRO":
                return dict(self.evidence)
        return dict(self.run)


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
@pytest.mark.parametrize(
    "case", ["one-written", "both-written", "one-outside", "standalone-collection"]
)
def test_review_continue_waits_past_the_checkpoint_only_when_it_sent_every_awaited_answer(
    tmp_path: Path, case: str
) -> None:
    """The road is run past its checkpoint only when this call sent each answer it awaits, never
    counting one it skipped; the CRO's folder goes to the road before any answer it sends.
    A standalone collection asks once per update before filing any of its answers."""
    root = tmp_path / "analysts"
    if case == "standalone-collection":
        from alphalattice.control.product_host.composition.evidence_review_application import (
            BUNDLE_CATEGORY,
        )
        from alphalattice.evidence.alternative_evidence.publication.artifacts import (
            AlternativeEvidenceArtifactStore,
        )
        from alphalattice.protocols.actor_execution.bundles import AgentBundleRecord, bundle_slot

        store = AlternativeEvidenceArtifactStore(tmp_path / "runtime" / "artifacts")
        first, second = str(uuid4()), str(uuid4())
        folders = [root / name for name in ("a", "b", "c")]
        for folder, update in zip(folders, (first, first, second), strict=True):
            folder.mkdir(parents=True)
            (folder / "answer.json").write_text("{}", encoding="utf-8")
            directory = bundle_directory_key(str(folder))
            slot = bundle_slot(directory)
            store.publish(
                BUNDLE_CATEGORY,
                slot,
                AgentBundleRecord(
                    role="ANALYST",
                    bundle_directory=directory,
                    record_hash=slot,
                    files=("README.md",),
                    submission={
                        "operation": "EVIDENCE_ANALYSIS_SUBMIT",
                        "update_task_id": update,
                    },
                ),
            )
        held = {
            "status": "REFUSED",
            "failure_code": "road.update_held",
            "next_requests": {"review": {"operation": "ROAD_RUN", "road_id": "holding"}},
        }
        proposed = []

        def request(document: dict[str, Any], *, timeout: float) -> dict[str, Any]:
            assert document["operation"] == "ROAD_PROPOSE", document
            folder = Path(document["bundle_directory"])
            proposed.append(folder)
            return held if folder == folders[2] else {"status": "ROAD_PROPOSED"}

        transport = SimpleNamespace(workspace=tmp_path, request=request)
        chain = client._Chain(cast(Any, transport), "review_continue", time.monotonic() + 30)
        assert client.review_continue(chain, root, package=None, cro_root=None) == held
        assert proposed == [folders[0], folders[2]], proposed

        proposed.clear()
        unbound = root / "d"
        unbound.mkdir()
        (unbound / "answer.json").write_text("{}", encoding="utf-8")
        with pytest.raises(client.LocalResearchClientError) as refusal:
            client.review_continue(chain, root, package=None, cro_root=None)
        assert refusal.value.document_location is not None
        assert refusal.value.document_location["file"] == str(unbound)
        assert proposed == []
        return
    door = _RoadDoor(root, {"status": "JUDGEMENT", "road_id": "r1"})
    if case == "one-outside":  # written, but in no folder this call names: never sent
        door.awaited[1] = tmp_path / "elsewhere" / "b"
    for folder in door.awaited[: 1 if case == "one-written" else 2]:
        folder.mkdir(parents=True)
        (folder / "answer.json").write_text("{}", encoding="utf-8")
    args = SimpleNamespace(bundle_root=root, cro_root=tmp_path / "cro", strategy_package_id=None)
    args.max_wait, road = None, cast(Any, door)
    client._continue_steps(road, args)
    sent = 2 if case == "both-written" else 1
    calls = ["ROAD_PROPOSE", "ROAD_RUN", *["AGENT_ANSWER_SUBMIT"] * sent, "ROAD_RUN"]
    assert [each["operation"] for each in door.sent] == calls, door.sent
    assert door.sent[1]["road_inputs"] == {"cro_directory": str((tmp_path / "cro").resolve())}
    assert ("road_checkpoint" in door.sent[-1]) is (sent == 2), door.sent[-1]


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
def test_road_run_keeps_an_explicit_wait_seconds_as_its_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`road run --wait-seconds` bounds the whole command, not only each read: a road still
    running answers at that cap, not at the command's own."""
    run = {"operation": "ROAD_RUN", "road_id": "r1"}
    door = _RoadDoor(tmp_path, {"status": "STILL_RUNNING", "next_requests": {"run": run}})
    now = [0.0]  # only the Host's blocking read moves the command's clock
    monkeypatch.setattr(client, "time", SimpleNamespace(monotonic=lambda: now[0]))
    held = door.request

    def running(document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        answer = held(document, timeout)
        assert timeout is not None
        now[0] += timeout  # the bounded reply uses its margin too
        return answer

    monkeypatch.setattr(door, "request", running)
    monkeypatch.setattr(client, "spaced", lambda *_: pytest.fail("the Road Host owns the wait"))
    answer = client.road_run(cast(Any, door), {**run, "wait_seconds": 0.5}, 3600.0)
    assert answer["wait_status"] == "MAX_WAIT_REACHED", answer
    assert now[0] == 0.5 and len(door.sent) == 1, door.sent
    assert door.timeouts == [0.5], door.timeouts  # its reply margin inside the cap, never past it
    # A checkpoint published in the last interval, inside the cap, is still read and returned.
    door = _RoadDoor(tmp_path, {"status": "STILL_RUNNING", "next_requests": {"run": run}})
    now[0] = 0.0
    held = door.request

    def published_at_17(document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        answer, ends = held(document, timeout), now[0] + float(document.get("wait_seconds", 0.0))
        now[0] = min(ends, 17.0)  # the Host holds the long poll until the checkpoint is published
        return answer if ends < 17.0 else {"status": "JUDGEMENT", "road_id": "r1"}

    monkeypatch.setattr(door, "request", published_at_17)
    answer = client.road_run(cast(Any, door), {**run, "wait_seconds": 20}, 3600.0)
    assert answer["status"] == "JUDGEMENT" and now[0] == 17.0, answer
    assert [each["wait_seconds"] for each in door.sent] == [15.0, 5.0], door.sent


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
@pytest.mark.parametrize("located_ended", [None, "ENDED"])
def test_review_continue_reads_another_packages_activation_offer_after_the_road_publishes(
    tmp_path: Path, located_ended: str | None
) -> None:
    """A road's published review is read by its recorded hashes and keeps its Evidence, the PM's
    view of it with the reviewed book's largest holdings, its dated committee and the
    activation offer of whatever package `review continue --package` names."""
    refs: dict[str, Any] = {"receipts": [{"bundle_directory": "cro"}]}
    refs["publication"] = {"review_publication_hash": "blake3:review"}
    refs["publication"]["subject"] = {"update_task_id": "u1"}  # a dated review's selector
    published = {"status": "ENDED", "checkpoint": {"status": "REVIEW_PUBLISHED", **refs}}
    door, other = _RoadDoor(tmp_path / "cro", published, ended=located_ended), "another-strategy"
    door.awaited = []
    activate = {"operation": "ACTIVATE", "strategy_package_id": other}
    door.offer = {"activation": {"next_requests": {"activate": activate}}}
    convene = {"operation": "COMMITTEE_OPEN", "update_task_id": "u1"}
    door.evidence = {"review": {"items": 1}, "coverage": {"issuers": 1}}
    # regression (a lead's Daily): the PM's view was read again from the update and the review
    held = [{"listing_id": "L9", "ticker": "L9", "ending_weight": 0.09}]
    book = {"held_count": 6, "update_subject": {"update_task_id": "u1"}, "largest_holdings": held}
    risk = {"issue_handle": "ISSUE-001", "affected_entities": ["XYZ"], "exposure_band": "HIGH"}
    pm = {"disposition": "ACCEPT_WITH_LIMITS", "review_state": "PARTIAL", "reasons": ["Why."]}
    door.evidence |= pm | {"book": book, "issue_cards": [risk | {"observed_source_text": ["T"]}]}
    door.evidence |= {
        "next_action": "CONVENE_THE_COMMITTEE",
        "next_requests": {"committee": convene},
    }
    (tmp_path / "cro").mkdir()
    (tmp_path / "cro" / "answer.json").write_text("{}", encoding="utf-8")
    args = SimpleNamespace(bundle_root=tmp_path / "cro", cro_root=None, max_wait=None)
    args.strategy_package_id = other
    answer = client._continue_steps(cast(Any, door), args)
    assert "road_inputs" not in door.sent[0], door.sent[0]  # located by the folder alone
    assert [each["operation"] for each in door.sent] == [
        "ROAD_PROPOSE",
        "ROAD_RUN",
        "EVIDENCE_CRO",
        "CONTROLS",
    ]
    assert door.sent[1]["road_id"] == "r1"
    read = door.sent[2]
    hashes = (read["update_task_id"], read["review_publication_hash"])
    assert hashes == ("u1", "blake3:review"), read
    assert door.sent[-1]["strategy_package_id"] == other, door.sent[-1]
    assert answer["status"] == "REVIEW_PUBLISHED", answer
    assert answer["evidence"] == {
        "review": {"items": 1},
        "coverage": {"issuers": 1},
        **pm,
        "book": book,
        "risks": [risk | {"cro_inference": None}],
    }, answer
    assert answer["next_requests"] == {"committee": convene, "activate": activate}, answer
    assert answer["next_action"] == "CONVENE_THE_COMMITTEE", answer
    assert answer["receipts"] == [{"bundle_directory": "cro"}], answer


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
@pytest.mark.parametrize("ended", ["CANCELLED", "ENDED"])
def test_review_continue_answers_a_cancelled_roads_end_and_hands_a_completed_one_to_the_review(
    tmp_path: Path, ended: str
) -> None:
    """Read a named road's end once and leave the answer files in their folders."""
    root = tmp_path / "analysts"
    door = _RoadDoor(root, {"status": "ENDED", "outcome": ended, "road_id": "r1"}, ended=ended)
    for folder in door.awaited:
        folder.mkdir(parents=True)
        (folder / "answer.json").write_text("{}", encoding="utf-8")
    args = SimpleNamespace(
        bundle_root=root, cro_root=tmp_path / "unused", strategy_package_id=None, max_wait=None
    )
    answer = client._continue_steps(cast(Any, door), args)
    assert [each["operation"] for each in door.sent] == ["ROAD_PROPOSE", "ROAD_RUN"]
    assert "road_inputs" not in door.sent[-1], door.sent[-1]
    assert answer == door.run


class _ScriptedHost:
    """The Host's owners as a first use's review road meets them, at the road's own boundary:
    a book of three holdings, a date's update whose positions change one, and an Evidence owner
    that carries each issuer an earlier filed analysis read, as its coverage does, by issuer:
    each issuer is held by its own listing unless `moved` names another for the date, and has a
    new filing at the date when `filed` names it. A date prepared while the book's packets are
    briefed (`BRIEFED`) counts their issuers as read, and stays the date's preparation while each
    issuer it carried is read by a filed answer; one whose answer read nothing (`skipped`) sends
    the date to a preparation of its own."""

    def __init__(
        self,
        workspace: Path,
        book: set[str],
        date: set[str],
        moved: dict[str, str],
        filed: set[str],
        skipped: set[str],
    ) -> None:
        self.workspace_session = SimpleNamespace(
            workspace=workspace, task_control_registry=SimpleNamespace(workspace_id="ws")
        )
        self.goals = SimpleNamespace(
            store=SimpleNamespace(
                decisions=SimpleNamespace(question_by_id=lambda *_args, **_kw: None)
            )
        )
        self.book, self.update = str(uuid4()), str(uuid4())
        self.dated = {  # the date's positions, by their publication
            "update_task_id": self.update,
            "update_publication_hash": "blake3:" + "d" * 64,
            "position_basis": "CONDITIONAL_ESTIMATE",
        }
        self.holdings = {"result_hash": book, "update_task_id": date}
        self.listings = {
            "result_hash": {issuer: [f"L-{issuer}"] for issuer in book},
            "update_task_id": {issuer: [moved.get(issuer, f"L-{issuer}")] for issuer in date},
        }
        self.install = str(uuid4())  # the first use's Evidence install
        self.states = {self.book: "SUCCEEDED", self.update: "RUNNING", self.install: "SUCCEEDED"}
        self.started: dict[str, str | None] = dict.fromkeys(self.states, "2026-12-07T20:00:00Z")
        self.stops: dict[str, dict[str, Any]] = {}  # a stopped Task's own words and way on
        self.dispatcher = SimpleNamespace(
            status=lambda task: SimpleNamespace(lifecycle=TaskLifecycle(self.states[str(task)]))
        )
        self.read: set[str] = set()  # issuers a filed Analyst answer read
        self.filed = filed
        self.partial: list[str] = []  # issuers briefed with an earlier read reused
        self.briefed: list[tuple[str, str]] = []  # (subject, issuer) per Analyst bundle
        self.folders: dict[str, tuple[dict[str, str], str]] = {}
        self.sent: list[str] = []
        self.previewed: list[str] = []  # each Evidence preview's subject kind
        self.observer: Any = None
        self.unread = False  # the update's readback refused
        self.skipped = skipped
        self.early_carried: set[str] | None = None  # what the date briefed beside the book carried
        self.preparations = 0
        self.review = SimpleNamespace(
            briefed_by=self._briefed_by,
            unfiled_briefs=lambda selector: frozenset(),  # every carried reading is filed
        )
        self.standing: int | None = None  # the person's answer: read here, up to this many
        self.asked: list[int] = []  # each reading choice asked, by its count of bundles

    def _briefed_by(self, task: str) -> Any:
        """The book's packets as their analyses will read them once filed: one filing each."""
        from alphalattice.evidence.alternative_evidence.runtime.reuse import BriefedReadings

        book = self.holdings["result_hash"]
        read_as_of = datetime(2026, 12, 7, 21, tzinfo=UTC)
        requests = {issuer: "blake3:" + "e" * 64 for issuer in book}
        return BriefedReadings(read_as_of, {i: frozenset({f"F-{i}"}) for i in book}, requests)

    def _subject(self, request: Any) -> dict[str, str]:
        if request.update_task_id:
            return dict(self.dated)
        return {"result_hash": str(request.result_hash)}

    def _left(self, kind: str) -> list[str]:
        """The issuers Evidence packs, as its owner counts them: an issuer an answer read is
        carried unless it filed again, a reuse that is partial; under an earlier pass's listings
        (`CARRIED_LISTINGS`) it is carried only on those listings with nothing new, else read
        whole again."""
        from alphalattice.control.product_host.composition.evidence_review_application import (
            CARRIED_LISTINGS,
        )
        from alphalattice.evidence.alternative_evidence.runtime.reuse import BRIEFED

        held, left, briefed = CARRIED_LISTINGS.get(), [], BRIEFED.get()
        read = self.read | (set() if briefed is None else set(briefed.accessions))
        for issuer in sorted(self.holdings[kind]):
            if issuer in read and held is None and issuer in self.filed:
                self.partial.append(issuer)
            elif issuer in read and (
                held is None
                or (set(self.listings[kind][issuer]) <= held and issuer not in self.filed)
            ):
                continue
            left.append(issuer)
        return left

    def _prepared(self, kind: str, left: list[str]) -> str:
        """The preparation's Task: the date's briefed one again while what it carried is read."""
        from alphalattice.evidence.alternative_evidence.runtime.reuse import BRIEFED

        if kind == "result_hash":
            return "prep-book"
        if BRIEFED.get() is not None:
            self.early_carried = self.holdings[kind] - set(left)
            return "prep-date-briefed"
        if self.early_carried is not None and self.early_carried <= self.read:
            return "prep-date-briefed"
        self.preparations += 1
        return f"prep-date-{self.preparations}"

    def execute(self, request: Any, caller: str = "HUMAN") -> dict[str, Any]:
        operation = request.operation
        self.sent.append(operation)
        match operation:
            case "STATUS":
                task = str(request.task_id)
                body = {"status": "TASK", "task_id": task, "lifecycle": self.states[task]}
                return {**body, "running_since": self.started[task], **self.stops.get(task, {})}
            case "RESEARCH_UPDATE_PLAN":
                return {"status": "PLANNED"}
            case "TASK_RECOVERY":
                return {"status": "TASK_RECOVERY"}
            case "RECOVER":  # as its owner answers: resumed, or refused as it stands
                task = str(request.task_id)
                if self.stops.get(task, {}).get("resume_refusal"):
                    return {"status": "REFUSED", "failure_code": "task_control.workflow_changed"}
                self.states[task] = "RUNNING"
                self.stops.pop(task, None)
                return {"status": "TASK", "task_id": task, "lifecycle": "RUNNING"}
            case "RESULTS":
                return {"results": [{"task_id": self.book, "result_hash": "blake3:" + "b" * 64}]}
            case "RESEARCH_UPDATE_READBACK" if self.unread:
                return {"status": "REFUSED", "failure_code": "research_update.not_installed"}
            case "REPORT" | "RESEARCH_UPDATE_READBACK":
                subject = (
                    dict(self.dated)
                    if operation == "RESEARCH_UPDATE_READBACK"
                    else {"result_hash": str(request.result_hash)}
                )
                return {
                    "status": operation,
                    "summary": {"positions_count": 2, "top_holdings": [{"name": "TXN"}]},
                    "exit_rows": [{"name": "PODD"}],
                    "strategy_package_id": "BAL",
                    "update": {"target_session": "2026-12-07"},
                    "review_selector": subject,
                    # as the Host offers them: a date's `review` is its review road's start
                    "next_requests": review_requests(subject, "BAL"),
                }
            case "EVIDENCE_PREVIEW":
                subject = self._subject(request)
                self.previewed.append(next(iter(subject)))
                prepare = {"operation": "EVIDENCE_PREPARE", **subject}
                kind = next(iter(subject))
                packing = {
                    "carried": sorted(self.holdings[kind] & self.read),
                    "issuer_listings": self.listings[kind],
                }
                return {
                    "status": "EVIDENCE_PREPARATION_READY",
                    "coverage": {"packing": packing},
                    "next_requests": {"prepare": prepare},
                }
            case "EVIDENCE_PREPARE":
                subject = self._subject(request)
                left = self._left(kind := next(iter(subject)))
                task = self._prepared(kind, left)
                packet = {"operation": "EVIDENCE_PACKET", "task_id": str(UUID(int=1)), **subject}
                return {
                    "status": "EVIDENCE_PREPARED",
                    "task_id": task,
                    "evidence_as_of": "2026-12-07T21:00:00+00:00",
                    "next_requests": {
                        f"packet_{issuer.lower()}": {**packet, "evidence_unit_id": issuer}
                        for issuer in left
                    },
                }
            case "AGENT_BUNDLE_PREPARE":
                subject, role = self._subject(request), request.agent_role
                unit = request.evidence_unit_id or role
                self.folders[os.path.normcase(str(request.bundle_directory))] = (subject, unit)
                if role == "ANALYST":
                    self.briefed.append((next(iter(subject)), str(unit)))
                return {
                    "status": "BUNDLE_PREPARED",
                    "files": [{"name": "README.md", "text": f"Read {unit}.\n"}],
                }
            case "ANALYST_READS":
                self.asked.append(request.analyst_reads_bundles)
                here = self.standing is not None and request.analyst_reads_bundles <= self.standing
                return {
                    "status": "ANALYST_READS",
                    "analyst_reads": "IN_SESSION" if here else "SUBAGENTS",
                }
            case "AGENT_ANSWER_SUBMIT":
                subject, unit = self.folders[os.path.normcase(str(request.bundle_directory))]
                role = "CRO" if unit == "CRO" else "ANALYST"
                if role == "ANALYST" and str(unit) not in self.skipped:
                    self.read.add(str(unit))
                receipt = {"review_publication_hash": "blake3:" + "c" * 64} if role == "CRO" else {}
                return {
                    "status": "ACCEPTED",
                    "agent_role": role,
                    "receipt": receipt,
                    "next_requests": {"book": {"operation": "EVIDENCE_CRO", **subject}},
                }
            case "EVIDENCE_CRO" if request.review_publication_hash:
                return {"status": "EVIDENCE_CRO", "state": "PUBLISHED"}
            case "EVIDENCE_CRO":
                dossier = {"operation": "CRO_REVIEW_DOSSIER", **self._subject(request)}
                return {"status": "EVIDENCE_CRO", "next_requests": {"dossier": dossier}}
            case "CRO_REVIEW_DOSSIER":
                return {
                    "status": "DOSSIER",
                    "submission_template": {
                        "operation": "CRO_REVIEW_SUBMIT",
                        **self._subject(request),
                    },
                }
            case "CONTROLS":
                activation = {"status": "ACTIVE", "book_task_id": self.book}
                return {"status": "CONTROLS", "activation": activation}
        raise AssertionError(operation)


# How a walk a case's request queues runs: "deferred", held until the case lets the road go on
# (a run, which waits on its own walk, or `settle`), or "at-queue", ended before the request
# returns. A case passes in both; the proof of either order sets this before the file runs.
WALK_ORDER = "deferred"
_WAKE: Final = "codex-wake"  # the Host's wake thread's name, and the scripted Host's


class _Walks:
    """The road walks a case's requests queue, owned by the case. A request's walk is held until
    the case lets the road go on, at a run (which waits on its own walk) or at `settle`, or, at
    queue time, ended before the request returns. A walk the wake thread queues (a walk's next
    step, a Task's end) and a run's own walk go on at once. Every walk let go runs on the one
    wake thread in the order it was let go, so a run answers after the walks before it."""

    def __init__(self) -> None:
        self.held: list[str] = []
        self._running, self._holding = threading.local(), False

    @contextlib.contextmanager
    def holding(self) -> Iterator[None]:
        """Hold every request's walk in either order, a run's own too: for a case whose claim
        is the request's own effect, before the road walks."""
        self._holding = True
        try:
            yield
        finally:
            self._holding = False

    def own(self, observer: Any, roads: Roads, wake: Any, drain: Any) -> None:
        """Hold the walks `observer` queues for `roads`; `wake` puts one on the wake thread and
        `drain` waits for what the wake thread holds."""
        self._wake, self._drain, run = wake, drain, roads.run

        def ran(**request: Any) -> dict[str, Any]:  # after the walks before it, and its own
            self.settle()
            self._running.on = True
            try:
                answer = run(**request)
            finally:
                self._running.on = False
            self._drain()
            return answer

        observer.queue_road_advance = self.queue
        roads.run = ran

    def queue(self, road: str) -> None:
        if threading.current_thread().name.startswith(_WAKE):
            self._wake(road)
        elif self._holding:
            self.held.append(road)  # the request's own effect is the case's claim
        elif getattr(self._running, "on", 0):
            self._wake(road)
        elif WALK_ORDER == "at-queue":
            self._wake(road)
            self._drain()
        else:
            self.held.append(road)  # a request's walk: held until the case lets it go

    def let_go(self) -> None:
        while self.held:
            self._wake(self.held.pop(0))

    def settle(self) -> None:
        """Let every held walk go and wait for it, and for each walk those walks queue."""
        self.let_go()
        self._drain()


@pytest.fixture
def walks() -> _Walks:
    """The case's owner of the road walks its requests queue."""
    return _Walks()


@pytest.fixture
def scripted(tmp_path: Path, walks: _Walks) -> Iterator[Any]:
    """The real Roads owner over a scripted Host whose wake thread is one worker the case's
    `walks` own, so no case reads road state a background walk can move; the wake thread ends
    before the Host's log closes."""
    from alphalattice.control.product_host.composition.evidence_road import EVIDENCE_REVIEW
    from alphalattice.control.product_host.composition.roads import RoadLedger
    from alphalattice.foundation.data_layer import create_data_root
    from alphalattice.foundation.data_layer.log import HostLog

    def start(
        book: set[str],
        date: set[str],
        moved: dict[str, str] | None = None,
        filed: set[str] | None = None,
        skipped: set[str] | None = None,
        live: tuple[str, ...] = ("RUNNING",),
    ) -> tuple[_ScriptedHost, Roads]:
        host = _ScriptedHost(
            tmp_path / "ws", book, date, moved or {}, filed or set(), skipped or set()
        )
        roads = Roads(host, (EVIDENCE_REVIEW,), frozenset(map(TaskLifecycle, live)))
        roads.ledger = RoadLedger("ws", log=lambda: log)
        host.observer = SimpleNamespace(queue_road_wake=lambda *_: None)
        walks.own(
            host.observer,
            roads,
            lambda road: walked.append(wake.submit(roads.advance, road)),
            drain,
        )
        host.settle = walks.settle
        return host, roads

    def drain() -> None:
        for each in walked:  # a walk a walk queues joins the list while it is read
            each.result(120)

    walked: list[Any] = []
    (tmp_path / "ws").mkdir()
    create_data_root(tmp_path / "root")
    with (
        HostLog.open(tmp_path / "root") as log,
        ThreadPoolExecutor(max_workers=1, thread_name_prefix=_WAKE) as wake,
    ):
        yield start
    drain()  # a walk that raised fails its case


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
@pytest.mark.parametrize(
    ("row", "offer"),
    [
        ("nothing-prepared", "start"),
        ("prepared", "start"),
        ("unit-answered", "start"),
        ("open-road", "resume"),
        ("published", None),
        ("older-review-carried", "start"),
        ("no-book", None),
        ("active-book", "start"),
        ("result", None),
        ("handoff", None),
        ("experiment", None),
        ("older-publication", None),
        ("another-basis", None),
    ],
)
def test_the_evidence_offer_names_only_the_road_that_can_review_this_book(
    scripted: Any, row: str, offer: str | None
) -> None:
    """Each printed road command reaches the checkpoint with its default folder."""
    from alphalattice.control.product_host.composition.evidence_review_application import (
        EvidenceReviewApplication,
    )
    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        PortfolioResearchOperations,
    )
    from alphalattice.investment.portfolio_strategy_lab.application.advancement_task import (
        ADVANCEMENT_TASK_KIND,
    )
    from alphalattice.oversight.chief_risk_officer.decision.book_evidence import BookSelector

    host, roads = scripted({"u01", "u02"}, {"u01", "u02"})
    host.states[host.update] = "SUCCEEDED"
    if row == "unit-answered":
        host.read.add("u01")
    registry = SimpleNamespace(task=lambda _: SimpleNamespace(task_kind=ADVANCEMENT_TASK_KIND))
    host.roads = roads
    selector = BookSelector(**{**host.dated, "update_task_id": UUID(host.update)})
    subject = SimpleNamespace(
        update_task_id=UUID(host.update),
        update_publication_hash=host.dated["update_publication_hash"],
        position_basis=host.dated["position_basis"],
        strategy_package_id="BAL",
    )
    result = "blake3:" + "a" * 64
    if row in {"active-book", "result"}:
        selector = BookSelector(result_hash=result)
        subject = None
    elif row == "no-book":
        selector = None
    elif row == "handoff":
        selector = BookSelector(handoff_hash=result)
    elif row == "experiment":
        selector = BookSelector(
            experiment_task_id=UUID(host.update),
            experiment_receipt_hash=result,
            portfolio_session="2026-12-07",
        )
    if row == "another-basis":
        selector = dataclasses.replace(selector, position_basis="OBSERVED_RESEARCH_ENTRY")
    app = SimpleNamespace(
        default_selector=lambda named: named,
        has_evidence_authority=True,
        session=SimpleNamespace(task_control_registry=registry),
        opened=lambda named: (
            None
            if named.position_basis == "OBSERVED_RESEARCH_ENTRY"
            else SimpleNamespace(update_subject=subject)
        ),
        _newest_book=lambda _: {
            "publication_is_previous": False,
            "publication": {
                "publication_hash": result
                if row == "older-publication"
                else host.dated["update_publication_hash"]
            },
        },
        active_review_book=lambda _: ("BAL", host.book) if row == "active-book" else None,
        _review_days=lambda _: None,
        _book_publications=lambda *_: [object()] if row == "published" else [],
        open_review_road=lambda *args: PortfolioResearchOperations._open_review_road(host, *args),
    )

    def send(document: dict[str, Any]) -> dict[str, Any]:
        request = validate_request_document(document).to_operation_request()
        return roads.run(
            road=request.road,
            given=request.road_inputs,
            road_id=request.road_id,
            decision=None,
            checkpoint=None,
            wake=None,
            wait_seconds=1 if row == "active-book" else 20,
            caller="EXTERNAL_AUTOMATION",
        )

    assert roads.ledger.unended() == []
    if row in {"prepared", "unit-answered"}:
        selector_fields = selector.request_fields()
        packet = host.execute(
            validate_request_document(
                {"operation": "EVIDENCE_PREPARE", **selector_fields}
            ).to_operation_request()
        )
        assert packet["next_requests"]["packet_u02"]["operation"] == "EVIDENCE_PACKET"
    if row == "open-road":
        previous = send(
            {
                "operation": "ROAD_RUN",
                "road": "evidence-review",
                "road_inputs": {"strategy_package_id": "BAL", "update_task_id": host.update},
            }
        )
        assert previous["status"] == "JUDGEMENT", json.dumps(previous)
    before = list(roads.ledger.unended())
    requests = EvidenceReviewApplication.review_offer(app, selector)
    assert roads.ledger.unended() == before
    if offer is None:
        assert requests == {}
        return
    request = requests["review"]
    if offer == "resume":
        assert request == {"operation": "ROAD_RUN", "road_id": previous["road_id"]}
    else:
        expected = (
            {"book_task_id": host.book} if row == "active-book" else {"update_task_id": host.update}
        )
        assert request == {
            "operation": "ROAD_RUN",
            "road": "evidence-review",
            "road_inputs": {"strategy_package_id": "BAL", **expected},
        }
    walked = send(request)
    road_id = walked["road_id"]
    state = roads.ledger.read(road_id)
    assert Path(state.inputs["bundle_directory"]).parent.name == "reviews", state.inputs
    if row == "active-book":
        assert walked["status"] == "STILL_RUNNING", walked
        assert roads.given(road_id, {"update_task_id": host.update}) is None
        walked = _ran(roads, road_id, None)
    assert walked["status"] == "JUDGEMENT" and walked["step"] == "briefs", json.dumps(walked)
    if offer == "resume":
        assert walked["road_id"] == previous["road_id"]


def _read_and_send(
    roads: Roads, answer: dict[str, Any], filed: set[str] | None = None, *, accepted: bool = False
) -> None:
    """Each brief's reader writes its answer and sends it into the road, as `bundle submit`
    does for a road's folder (`accepted`: by a key its thread's acceptance ended); with
    `filed`, the units the Host filed, each answer is filed alone before the next is sent."""
    held = answer["checkpoint"]
    folders = [b["bundle_directory"] for b in held.get("analyst_bundles") or []]
    folders = folders or [held["cro_bundle"]["bundle_directory"]]
    for count, folder in enumerate(folders, 1):
        (Path(folder) / "answer.json").write_text(json.dumps({"read": folder}), encoding="utf-8")
        digest = folder_answer(folder)
        assert digest is not None
        at = (answer["road_id"], answer["checkpoint_seq"])
        assert roads.receive(*at, folder, digest[1], {}, accepted=accepted)
        if filed is not None:
            roads.operations.settle()  # its walk let go: filed as its unit completes
            assert len(filed) >= count, (count, filed)


def _approve(roads: Roads, folder: Path, book: str, *, wait_seconds: float = 20) -> dict[str, Any]:
    """The Host's approval at the activation: the road bound to the activated book alone."""
    given = {"strategy_package_id": "BAL", "bundle_directory": str(folder), "book_task_id": book}
    answer = roads.run(
        road="evidence-review", given=given, road_id=None, decision=None, checkpoint=None,
        wake=None, wait_seconds=wait_seconds, caller="EXTERNAL_AUTOMATION",
    )  # fmt: skip
    roads.operations.settle()  # its walks done: what it holds at no longer races the case
    return answer


_MISMATCH: Final = "product_host.evidence_review_update_publication_mismatch"
_UNFILED: Final = "alternative_evidence.briefed_reading_unfiled"
_SAME: Final = {"u01", "u02", "u03"}
_ONE_CHANGED: Final = {"u01", "u02", "u04"}
_READ_AGAIN: Final = ["briefs", "date", "date_analyses"]


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
@pytest.mark.parametrize(
    ("date", "changes", "steps", "held", "rebriefed"),
    [
        pytest.param(_ONE_CHANGED, {}, _READ_AGAIN, False, ["u04"], id="one-changed"),
        pytest.param(_SAME, {}, ["briefs", "date"], False, [], id="none-changed"),
        pytest.param(_ONE_CHANGED, {}, _READ_AGAIN, True, ["u04"], id="held-before-data-ready"),
        pytest.param(
            _SAME, {"moved": {"u03": "L-GOOG"}}, _READ_AGAIN, False, ["u03"], id="another-listing"
        ),
        pytest.param(_SAME, {"filed": {"u01"}}, _READ_AGAIN, False, ["u01"], id="a-new-filing"),
    ],
)
def test_a_first_use_review_reads_its_book_beside_the_update_and_rereads_only_what_changed(
    scripted: Any,
    tmp_path: Path,
    date: set[str],
    changes: dict[str, Any],
    steps: list[str],
    held: bool,
    rebriefed: list[str],
) -> None:
    """The book prepares while the update waits. Briefs cover the book and the changed dated
    holdings once it publishes, then the CRO's dated judgment leads to publication."""
    host, roads = scripted({"u01", "u02", "u03"}, date, **changes)
    answer = _approve(roads, tmp_path / "ws" / "review", host.book, wait_seconds=1)
    road = answer["road_id"]
    assert answer["status"] == "STILL_RUNNING" and not host.briefed and not host.asked
    if not held:
        assert roads.given(road, {"update_task_id": host.update}) is None
        running = _ran(roads, road, None, wait_seconds=1)
        assert running["status"] == "STILL_RUNNING" and not host.briefed and not host.asked
    assert "RESEARCH_UPDATE_READBACK" not in host.sent
    host.states[host.update] = "SUCCEEDED"
    if held:  # the update is handed over only once the data is ready
        assert roads.given(road, {"update_task_id": host.update}) is None
    else:
        roads.task_moved(host.update)
    answer = _ran(roads, road, None)
    assert (answer["status"], answer["step"]) == ("JUDGEMENT", "briefs"), (
        answer.get("failure_code"),
        answer.get("checkpoint"),
    )
    assert [unit for kind, unit in host.briefed if kind == "result_hash"] == ["u01", "u02", "u03"]
    book_previews = host.previewed.count("result_hash")
    refs = answer["checkpoint"]
    book_bundles = [b for b in refs["analyst_bundles"] if not b.get("date")]
    book_answer = {**answer, "checkpoint": {**refs, "analyst_bundles": book_bundles}}
    _read_and_send(roads, book_answer, host.read)
    roads.advance(road)  # finish the Host's walk before reading the active checkpoint
    answer = _ran(roads, road, None)
    # a date with nothing left to read reaches its CRO's bundle through its own Evidence read
    assert (answer["status"], answer["step"]) == ("JUDGEMENT", "date"), (
        answer.get("failure_code"),
        answer.get("checkpoint"),
    )
    again = roads.given(road, {"update_task_id": str(uuid4())})
    assert again is not None and again["failure_code"] == "road.input_used"
    seen = ["briefs", "date"]
    for _turn in range(6):
        if held and "cro_bundle" in answer["checkpoint"]:  # as a road stored before it kept the
            refs = {**answer["checkpoint"], "book": {}}  # update's selector left it: read again
            seq = roads.ledger.checkpoint(answer["road_id"], answer["status"], answer["step"], refs)
            run = {**_offered_run(answer), "road_checkpoint": seq}
            answer = {**answer, "checkpoint_seq": seq, "next_requests": {"run": run}}
        _read_and_send(roads, answer)
        run = _offered_run(answer)
        answer = roads.run(
            road=None, given=None, road_id=run["road_id"], decision=None,
            checkpoint=run["road_checkpoint"], wake=None, wait_seconds=20,
            caller="EXTERNAL_AUTOMATION",
        )  # fmt: skip
        if answer["status"] == "ENDED":
            break
        assert answer["status"] == "JUDGEMENT", (
            answer.get("failure_code"),
            answer.get("checkpoint"),
        )
        seen.append(answer["step"])
    assert seen == steps, seen
    assert (answer["status"], answer["checkpoint"]["status"]) == ("ENDED", "REVIEW_PUBLISHED")
    assert answer["checkpoint"]["publication"]["subject"] == host.dated  # its publication too
    assert [
        unit
        for subject, unit in host.folders.values()
        if "update_task_id" in subject and unit != "CRO"
    ] == rebriefed
    assert not host.partial  # no holding is briefed on an earlier read it reuses
    assert host.previewed.count("result_hash") == book_previews


@pytest.mark.proves("product_host.a_first_use_briefs_its_date_beside_its_book")
@pytest.mark.parametrize(
    ("skipped", "answered", "again"),
    [
        pytest.param(set(), True, [], id="one-round"),
        pytest.param({"u02"}, False, ["u02", "u04"], id="not-read"),
    ],
)
def test_a_first_use_briefs_its_date_beside_its_book_and_reads_it_again_when_its_carry_fails(
    scripted: Any,
    tmp_path: Path,
    skipped: set[str],
    answered: bool,
    again: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A date briefed beside its book is read in the book's round, filed as accepted even when
    rewritten after its keys ended, and read again in its own collection when its carry fails."""
    host, roads = scripted({"u01", "u02", "u03"}, _ONE_CHANGED, skipped=skipped)
    host.states[host.install] = "RUNNING"  # the road holds on the install, as a first use's does
    host.standing = 3  # read here for the book's three alone: the pool of four is not
    pending = answered  # vary the date's source readiness in the one-round case
    from alphalattice.control.product_host.composition import evidence_road
    from alphalattice.control.product_host.composition import roads as owner

    execute, filed, reads = host.execute, {}, []
    for module in (owner, evidence_road):  # each read of a folder's answer, by its folder
        read = module.folder_answer
        monkeypatch.setattr(module, "folder_answer", lambda f, r=read: reads.append(f) or r(f))

    def preview(request: Any, caller: str = "HUMAN") -> dict[str, Any]:
        if request.operation == "AGENT_ANSWER_SUBMIT":
            filed[Path(str(request.bundle_directory)).name] = request.agent_answer
        if pending and request.operation == "EVIDENCE_PREVIEW" and request.update_task_id:
            return {
                "status": "EVIDENCE_PREREQUISITES_MISSING",
                "failure_code": "evidence_review.explicit_sec_network_consent_required",
                "source_ways": {"official": {"before": "The person's source decision is pending."}},
                "next_requests": {"network": {"operation": "NETWORK_ACCESS"}},
            }
        return execute(request, caller)

    monkeypatch.setattr(host, "execute", preview)
    folder = tmp_path / "ws" / "review"
    given = {
        "strategy_package_id": "BAL",
        "bundle_directory": str(folder),
        "book_task_id": host.book,
        "evidence_install": host.install,
    }
    answer = roads.run(
        road="evidence-review", given=given, road_id=None, decision=None, checkpoint=None,
        wake=None, wait_seconds=0.05, caller="EXTERNAL_AUTOMATION",
    )  # fmt: skip
    road = answer["road_id"]  # held on the install: its answer names the road
    assert roads.given(road, {"update_task_id": host.update}) is None  # handed at activation
    host.states[host.update] = host.states[host.install] = "SUCCEEDED"
    roads.task_moved(host.install)
    answer = _ran(roads, road, None)
    if pending:
        assert answer["status"] == "REFUSED", answer
        assert answer["next_requests"]["network"] == {"operation": "NETWORK_ACCESS"}
        assert host.asked == []
        pending = False  # the source owner can now prepare the date's new holding
        answer = _ran(roads, road, None)
    assert (answer["status"], answer["step"]) == ("JUDGEMENT", "briefs"), answer
    pool = [
        (b.get("date", False), Path(b["bundle_directory"]).name)
        for b in answer["checkpoint"]["analyst_bundles"]
    ]
    book = [(False, f"analyst-{unit}") for unit in ("u01", "u02", "u03")]
    assert sorted(pool) == [*book, (True, "analyst-u04")], pool  # the date's changed holding
    assert answer["checkpoint"]["analyst_reads"] == "SUBAGENTS"  # one choice, for all four
    assert host.asked == [4], host.asked  # asked once over the pool, neither half alone
    seen = [answer["step"]]
    for _turn in range(4):
        held = (answer["answers_received"], answer["answers_awaited"])
        if seen[-1] == "date":  # only a second round's bundles, whose answers the caller owes
            assert held[0] < held[1], held
        if seen[-1] == "briefs":  # the date's first, each walk settled, as a lead's packs arrive
            bundles = sorted(
                answer["checkpoint"]["analyst_bundles"], key=lambda b: not b.get("date")
            )
            for bundle in bundles:
                one = {**answer, "checkpoint": {"analyst_bundles": [bundle]}}
                _read_and_send(roads, one, accepted=bool(bundle.get("date")))
                roads.operations.settle()
                if bundle.get("date"):  # rewritten after its key ended: never owed again, nor read
                    rewritten = {"read": [], "findings": ["rewritten"]}
                    (Path(bundle["bundle_directory"]) / "answer.json").write_text(
                        json.dumps(rewritten)
                    )
                    reads.clear()
        else:
            _read_and_send(roads, answer)
        answer = _ran(roads, road, _offered_run(answer)["road_checkpoint"])
        if answer["status"] == "ENDED":
            break
        assert answer["status"] == "JUDGEMENT", answer
        seen.append(answer["step"])
    # a date whose answers came in with the book's never reaches the caller: its walk files them
    assert seen == ["briefs", *([] if answered else ["date"]), "date_analyses"], seen
    assert (answer["status"], answer["checkpoint"]["status"]) == ("ENDED", "REVIEW_PUBLISHED")
    if answered:  # the accepted answer filed as the road read it at receipt, never the rewrite
        assert filed["analyst-u04"]["read"].endswith("analyst-u04"), filed["analyst-u04"]
        assert not [f for f in reads if Path(f).name == "analyst-u04"], reads
    second = sorted(
        unit for key, (_subject, unit) in host.folders.items() if "positions-again" in key
    )
    assert [unit for unit in second if unit != "CRO"] == again


def _ran(
    roads: Roads, road: str, checkpoint: int | None, *, wait_seconds: float = 20
) -> dict[str, Any]:
    """The road's next answer, as the lead's `run` reads it."""
    return roads.run(
        road=None, given=None, road_id=road, decision=None, checkpoint=checkpoint,
        wake=None, wait_seconds=wait_seconds, caller="EXTERNAL_AUTOMATION",
    )  # fmt: skip


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
@pytest.mark.parametrize(
    ("case", "expected", "code"),
    [
        ("carried-published", "ENDED", None),
        ("carried-published-current", "ENDED", None),
        ("carried-published-other-current", "ENDED", None),
        ("carried-task-failed", "REFUSED", "chief_risk_officer.external_review_binding_changed"),
        ("carried-date-absent", "REFUSED", "road.step_stopped"),
        ("fresh-review", "JUDGEMENT", None),
        ("coded-refusal", "REFUSED", "chief_risk_officer.external_review_binding_changed"),
    ],
)
def test_a_dated_review_answers_from_its_cro_bundle(
    scripted: Any, case: str, expected: str, code: str | None, record_property: Any
) -> None:
    """Replay the second Daily at the dated CRO bundle and the Task it admitted."""
    from alphalattice.control.product_host.composition.roads import RoadStep, RoadWalk
    from alphalattice.interface.local_application import answer_heads

    host, roads = scripted(set(), set())
    folder = host.workspace_session.workspace / "review"
    task, publication = str(uuid4()), "blake3:" + "c" * 64
    book = {"operation": "EVIDENCE_CRO", **host.dated}
    failure = "chief_risk_officer.external_review_binding_changed"
    committee = {"operation": "COMMITTEE", **host.dated}
    prepares: list[str] = []
    reads: list[tuple[UUID | None, str | None, str | None]] = []
    statuses: list[str] = []
    carried = case.startswith("carried-")
    held = [
        {"listing_id": f"listing-{i}", "ticker": f"N{i}", "ending_weight": (10 - i) / 100}
        for i in range(5)
    ]
    coverage = {
        "reviewed_ending_weight": "70%",
        "accounted_ending_weight": "90%",
        "nothing_filed_ending_weight": "20%",
        "unreached_ending_weight": "10%",
    }
    view = {
        "disposition": "ACCEPT_WITH_LIMITS",
        "claim_limits": ["Filings only."],
        "limitations": ["Two holdings remain unread."],
        "coverage": coverage,
        "book": {
            "update_subject": host.dated,
            "held_count": 7,
            "largest_holdings": held,
        },
    }
    host.states[task] = "QUEUED"
    roads._live |= {TaskLifecycle.QUEUED}
    execute_original = host.execute

    def execute(request: PortfolioResearchOperationRequest, **kwargs: Any) -> dict[str, Any]:
        match request.operation:
            case "AGENT_BUNDLE_PREPARE":
                prepares.append(request.operation)
                if carried:
                    return {
                        "disposition": "REVIEW_CARRIED_FORWARD",
                        "task_id": task,
                        "lifecycle": "QUEUED",
                        "next_requests": {
                            "task": {"operation": "STATUS", "task_id": task},
                            "book": book,
                        },
                    }
                if case == "coded-refusal":
                    return {"status": "REFUSED", "failure_code": failure}
            case "STATUS":
                statuses.append(str(request.task_id))
                state = host.states[task]
                return {
                    "status": "STATUS",
                    "task_id": task,
                    "lifecycle": state,
                    **({"failure_code": failure} if state == "BLOCKED" else {}),
                    **(
                        {"artifact": {"artifact_hash": publication}} if state == "SUCCEEDED" else {}
                    ),
                }
            case "EVIDENCE_CRO":
                reads.append(
                    (
                        request.update_task_id,
                        request.update_publication_hash,
                        request.review_publication_hash,
                    )
                )
                if request.review_publication_hash is None:
                    if case == "carried-published":
                        return {"status": "EVIDENCE_CRO", "state": "EVIDENCE_REFRESH_IN_PROGRESS"}
                    return {
                        "status": "EVIDENCE_CRO",
                        "state": "REVIEW_PUBLISHED",
                        "review_publication_hash": (
                            "blake3:" + "e" * 64
                            if case == "carried-published-other-current"
                            else publication
                        ),
                        "next_requests": {"committee": committee},
                        **view,
                        "disposition": "HOLD"
                        if case == "carried-published-other-current"
                        else view["disposition"],
                    }
                return {
                    **view,
                    "status": "EVIDENCE_CRO",
                    "state": "REVIEW_PUBLISHED",
                    "review_publication_hash": (
                        "blake3:" + "e" * 64 if case == "carried-date-absent" else publication
                    ),
                }
        return execute_original(request, **kwargs)

    def read_bundle(walk: RoadWalk) -> dict[str, Any]:
        return client.review_read(
            walk.chain, "BAL",
            {"next_requests": {"dossier": {"operation": "CRO_REVIEW_DOSSIER", **host.dated}}},
            [], roles=set(), root=folder, folders=[], cro_root=folder / "cro",
        )  # fmt: skip

    host.execute = execute
    spec = roads.specs["evidence-review"]
    step = RoadStep(
        "analyses",
        "answers",
        ("CRO_REVIEW_DOSSIER", "AGENT_BUNDLE_PREPARE", "STATUS", "EVIDENCE_CRO"),
        read_bundle,
    )
    roads.specs[spec.name] = spec = dataclasses.replace(spec, steps=(step,), handed={})
    given = {
        "strategy_package_id": "BAL",
        "bundle_directory": str(folder),
        "update_task_id": host.update,
    }
    road = roads.ledger.approve(spec, given, caller="HUMAN", wake=None, requester={})
    answer = roads.advance(road)
    if carried:
        assert answer is None, answer
        assert statuses == [task]
        assert reads == []
        host.states[task] = "BLOCKED" if case == "carried-task-failed" else "SUCCEEDED"
        answer = roads.advance(road)

    assert answer is not None
    assert answer["status"] == expected, answer
    assert answer.get("failure_code") == code
    assert prepares == ["AGENT_BUNDLE_PREPARE"]
    assert statuses == ([task, task] if carried else [])
    if expected == "JUDGEMENT":
        assert answer["next_action"] == "DISPATCH_CRO"
        assert "run" in answer["next_requests"]  # this isolated spec has no following answers step
    if carried:
        assert answer["checkpoint"]["disposition"] == "REVIEW_CARRIED_FORWARD"
    date = (UUID(host.update), host.dated["update_publication_hash"])
    exact_read = (*date, publication)
    if expected == "ENDED":
        assert reads == [exact_read, (*date, None)]
        assert answer["checkpoint"]["status"] == "REVIEW_PUBLISHED"
        assert answer["checkpoint"]["publication"]["review_publication_hash"] == publication
        answer_bytes = len(
            json.dumps(answer, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        )
        record_property("daily_answer_bytes", answer_bytes)
        assert answer.get("summary") == {
            "verdict": view["disposition"],
            "limits": "Filings only. Two holdings remain unread.",
            "coverage": coverage,
            "positions_count": 7,
            "top_holdings": [
                {"name": row["ticker"], "weight": row["ending_weight"]} for row in held
            ],
        }, answer_bytes
        assert "summary" not in answer["checkpoint"]
        compact = answer_heads.draw(
            {"status": "ENDED", "data": answer}, answer_heads.HEADS[("road", "run")]
        )
        assert compact["data"]["summary"] == answer["summary"]
        offered = (answer.get("next_requests") or {}).get("committee")
        assert offered == (committee if case == "carried-published-current" else None)
    elif case == "carried-date-absent":
        assert reads == [exact_read]
    else:
        assert reads == []


def _first_use_at_its_book(scripted: Any, folder: Path, **more: str) -> tuple[Any, Roads, str]:
    """A first use approved with its install still running, then handed its date's update: the
    road holds at its install, with nothing briefed."""
    host, roads = scripted({"u01", "u02", "u03"}, _ONE_CHANGED)
    host.states[host.install] = "RUNNING"
    host.roads = roads  # the operations' own roads owner, as the Host composes it
    given = {
        "strategy_package_id": "BAL",
        "bundle_directory": str(folder),
        "book_task_id": host.book,
        "evidence_install": host.install,
        **more,
    }
    road = roads.run(
        road="evidence-review", given=given, road_id=None, decision=None, checkpoint=None,
        wake=None, wait_seconds=0.05, caller="EXTERNAL_AUTOMATION",
    )["road_id"]  # fmt: skip
    assert roads.given(road, {"update_task_id": host.update}) is None
    host.settle()  # its walks done: it holds at its install until that install's end
    return host, roads, road


@pytest.mark.proves("product_host.a_dates_road_names_the_road_that_files_its_carry")
def test_restart_of_an_unreceived_combined_first_use_reaches_the_dated_cro(
    scripted: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Follow the offered cancel and review, then file the new road's book and date answers."""
    from alphalattice.control.product_host.composition import committee
    from alphalattice.control.product_host.composition.evidence_review_bundles import (
        EvidenceReviewBundles,
    )
    from alphalattice.protocols.actor_execution.answers import AnswerVerdict

    host, roads, old = _first_use_at_its_book(scripted, tmp_path / "ws" / "review")
    host.observer.session_worked = lambda *_: None
    host.states[host.update] = host.states[host.install] = "SUCCEEDED"
    roads.task_moved(host.install)
    held = _ran(roads, old, None)
    assert (held["status"], held["step"]) == ("JUDGEMENT", "briefs"), held
    folder = held["checkpoint"]["answer_folders"][0]
    goal = SimpleNamespace(goal_id=uuid4(), state="OPEN")
    host.goals.store.first_use = lambda: goal
    digest = "blake3:" + "1" * 64
    bundle = SimpleNamespace(role="ANALYST", record_hash="blake3:" + "2" * 64)
    thread = SimpleNamespace(
        goal_id=goal.goal_id,
        opened={"session": ["codex", "lead-thread"]},
        messages=[
            {"id": "M2", "kind": "ANSWER", "answer_digest": digest},
            {"id": "M3", "kind": "ACCEPTANCE", "reply_to": "M2"},
        ],
    )
    monkeypatch.setattr(EvidenceReviewBundles, "agent_bundle", lambda *_: bundle)
    monkeypatch.setattr(
        EvidenceReviewBundles,
        "filed_answers",
        lambda *_: iter([SimpleNamespace(verdict=AnswerVerdict.ACCEPTED, answer_digest=digest)]),
    )
    monkeypatch.setattr(committee, "thread_of", lambda *_: thread)
    monkeypatch.setattr(committee, "accepted_digest", lambda *_: digest)
    token = REQUEST_PROVENANCE.set(RequestProvenance("codex", "lead-thread"))
    try:
        offered = roads.propose("evidence-review", None, folder, caller="EXTERNAL_AUTOMATION")[
            "next_requests"
        ]
        assert offered["cancel"]["operation"] == "ROAD_CANCEL"
        assert roads.cancel(offered["cancel"]["road_id"])["status"] == "ROAD_CANCELLED"
        restart = offered["review"]
        assert restart["operation"] == "ROAD_RUN"
        send = partial(
            roads.run,
            road=restart["road"],
            road_id=None,
            decision=None,
            checkpoint=None,
            wake=None,
            wait_seconds=20,
            caller="EXTERNAL_AUTOMATION",
        )
        answer = send(given=restart["road_inputs"])
        # Its reply lost, the same request is sent again once the road's folder stands.
        Path(restart["road_inputs"]["bundle_directory"]).mkdir(parents=True, exist_ok=True)
        again = send(given=restart["road_inputs"])
        other = send(given={**restart["road_inputs"], "update_task_id": "another-update"})
    finally:
        REQUEST_PROVENANCE.reset(token)
    assert again["road_id"] == answer["road_id"] != old, again
    assert other["failure_code"] == "road.inputs_invalid:update_task_id", other
    assert answer["checkpoint"]["book_listings"]
    assert restart["road_inputs"]["book_task_id"] == host.book
    for _ in range(2):
        if answer["checkpoint"].get("cro_bundle"):
            break
        _read_and_send(roads, answer)
        host.settle()
        answer = _ran(roads, answer["road_id"], _offered_run(answer)["road_checkpoint"])
    assert answer["checkpoint"]["cro_bundle"]


def _link(link: Path, target: Path) -> None:
    """A folder link: a junction on Windows, a symbolic link elsewhere."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def _earlier_round(folder: Path) -> Path:
    """A folder holding a round briefed for another preparation, as the paid leg's seed held."""
    earlier = folder / "analyst-u01" / "README.md"
    earlier.parent.mkdir(parents=True)
    earlier.write_text("Read the cancelled round's u01.\n", encoding="utf-8")
    return earlier


@pytest.mark.proves("product_host.a_replaced_book_preparation_is_briefed_in_a_fresh_collection")
@pytest.mark.parametrize(
    ("named_cro", "cro"),
    [
        pytest.param(None, "review-prep-book-cro", id="beside-its-collection"),
        pytest.param("cro", "cro-prep-book", id="a-named-cro-folder"),
    ],
)
def test_a_first_use_whose_book_preparation_was_replaced_briefs_beside_the_earlier_round(
    scripted: Any, tmp_path: Path, named_cro: str | None, cro: str
) -> None:
    """A first use stopped at a cancelled book preparation, whose folders hold the round briefed
    for it, briefs the preparation that replaced it in fresh folders beside them, its CRO's too,
    and reads on to its published review; the earlier round's folders are left as they were."""
    folder = tmp_path / "ws" / "review"
    earlier = [_earlier_round(folder)]
    more = {} if named_cro is None else {"cro_directory": str(tmp_path / "ws" / named_cro)}
    if named_cro is not None:
        earlier.append(_earlier_round(tmp_path / "ws" / named_cro))
    host, roads, road = _first_use_at_its_book(scripted, folder, **more)
    cancelled = {"stopped_at": "preparation", "task_id": "prep-cancelled", "lifecycle": "CANCELLED"}
    roads.ledger.checkpoint(road, "REFUSED", "preparation", cancelled)
    host.states[host.update] = host.states[host.install] = "SUCCEEDED"
    answer = _ran(roads, road, None)
    assert (answer["status"], answer["step"]) == ("JUDGEMENT", "briefs"), answer
    fresh = tmp_path / "ws" / "review-prep-book"
    briefed = {Path(b["bundle_directory"]).parent for b in answer["checkpoint"]["analyst_bundles"]}
    assert briefed == {fresh, tmp_path / "ws" / "review-prep-book-positions"}, briefed
    for _turn in range(4):
        if answer["step"] == "briefs":  # the book files once its own are in: the date's first
            answer["checkpoint"]["analyst_bundles"].sort(key=lambda bundle: not bundle.get("date"))
        _read_and_send(roads, answer)
        answer = _ran(roads, road, _offered_run(answer)["road_checkpoint"])
        if answer["status"] == "ENDED":
            break
        assert answer["status"] == "JUDGEMENT", answer
    assert answer["checkpoint"]["status"] == "REVIEW_PUBLISHED", answer
    written = {Path(key) for key, (_subject, unit) in host.folders.items() if unit == "CRO"}
    assert written == {Path(os.path.normcase(tmp_path / "ws" / cro))}, written
    for held in earlier:  # nothing of the new round is written in an earlier round's folder
        assert held.read_text(encoding="utf-8") == "Read the cancelled round's u01.\n"
        assert sorted(path.name for path in held.parent.parent.iterdir()) == ["analyst-u01"]


@pytest.mark.proves("product_host.a_replaced_book_preparation_is_briefed_in_a_fresh_collection")
def test_a_replaced_round_keeps_its_folders_through_a_waited_task_that_ended_unwell(
    scripted: Any, tmp_path: Path
) -> None:
    """A replaced round's fresh collection and its preparation outlive the stop of a Task the
    road waited on after its briefs, so the retry briefs on beside the earlier round."""
    folder = tmp_path / "ws" / "review"
    _earlier_round(folder)
    host, roads, road = _first_use_at_its_book(scripted, folder)
    cancelled = {"stopped_at": "preparation", "task_id": "prep-cancelled", "lifecycle": "CANCELLED"}
    roads.ledger.checkpoint(road, "REFUSED", "preparation", cancelled)
    host.states[host.update] = host.states[host.install] = "SUCCEEDED"
    answer = _ran(roads, road, None)
    assert (answer["status"], answer["step"]) == ("JUDGEMENT", "briefs"), answer
    kept = {"book_preparation": "prep-book", "round": "prep-book"}
    assert answer["checkpoint"]["kept"] == kept, answer["checkpoint"]
    host.states[host.update] = "RUNNING"  # the date's step waits on its update again
    answer["checkpoint"]["analyst_bundles"].sort(key=lambda bundle: not bundle.get("date"))
    _read_and_send(roads, answer)
    waited = _ran(roads, road, _offered_run(answer)["road_checkpoint"], wait_seconds=1)
    assert waited["status"] == "STILL_RUNNING", waited
    host.states[host.update] = "BLOCKED"
    roads.task_moved(host.update)  # its end answers the step's stop
    state = roads.ledger.read(road)
    assert state is not None and state.checkpoint is not None
    assert state.checkpoint[1] == "REFUSED", state.checkpoint
    assert state.kept == kept, state.kept  # red before: the stop's walk kept nothing


@pytest.mark.proves("product_host.a_dates_road_names_the_road_that_files_its_carry")
@pytest.mark.parametrize(
    ("sealed", "ended", "code"),
    [
        pytest.param(False, False, _UNFILED, id="prepared-its-holder-open"),
        pytest.param(True, False, _UNFILED, id="sealed-with-nothing-to-read-its-holder-open"),
        pytest.param(False, True, "road.briefs_holder_ended", id="its-holder-ended"),
    ],
)
def test_a_date_only_road_carrying_another_roads_book_briefs_is_refused_with_that_roads_run(
    scripted: Any,
    tmp_path: Path,
    sealed: bool,
    ended: bool,
    code: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Another Session joins an open review of its update. Once closed, a new review
    still refuses to use that road's unfiled briefs."""
    host, roads, first_use = _first_use_at_its_book(scripted, tmp_path / "ws" / "review")
    host.states[host.update] = host.states[host.install] = "SUCCEEDED"
    roads.task_moved(host.install)  # the install's end continues the road it held, as the Host's
    held = _ran(roads, first_use, None)  # its book prepared and briefed: the briefs it holds
    assert (held["status"], held["step"]) == ("JUDGEMENT", "briefs"), held
    if ended:
        roads.cancel(first_use)
    subjects: list[dict[str, str]] = []
    briefed = frozenset(host._briefed_by("prep-book").requests.values())
    host.review.unfiled_briefs = lambda subject: subjects.append(dict(subject)) or briefed
    execute = host.execute

    def prepare(request: Any, caller: str = "HUMAN") -> dict[str, Any]:
        if sealed and request.operation == "EVIDENCE_PREPARE" and request.update_task_id:
            return {"status": "REFUSED", "failure_code": _UNFILED}  # sealed, its dossier refused
        return execute(request, caller)

    host.execute = prepare
    given = {
        "strategy_package_id": "BAL",
        "bundle_directory": str(tmp_path / "ws" / "lead"),
        "update_task_id": host.update,
    }
    token = REQUEST_PROVENANCE.set(RequestProvenance("claude-code", "another-lead"))
    try:
        resolved: list[str] = []
        realpath = os.path.realpath

        def resolving(path, *args, **kwargs):
            resolved.append(os.fspath(path))
            return realpath(path, *args, **kwargs)

        with monkeypatch.context() as probe:
            probe.setattr(os.path, "realpath", resolving)
            proposal = roads.propose("evidence-review", given, caller="EXTERNAL_AUTOMATION")
        assert set(resolved).isdisjoint(held["checkpoint"]["answer_folders"]), resolved
        answer = roads.run(
            road="evidence-review", given=given, road_id=None, decision=None, checkpoint=None,
            wake=None, wait_seconds=20, caller="EXTERNAL_AUTOMATION",
        )  # fmt: skip
    finally:
        REQUEST_PROVENANCE.reset(token)
    if not ended:
        assert proposal.get("road_id") == first_use, proposal
        assert proposal["road_inputs"]["bundle_directory"] == str(tmp_path / "ws" / "review")
        assert (answer["road_id"], answer["checkpoint_seq"]) == (first_use, held["checkpoint_seq"])
        assert subjects == [] and not (tmp_path / "ws" / "lead").exists()
        return
    assert not proposal.get("road_id"), proposal
    assert answer["road_id"] != first_use  # its own road: another Session's
    step = "preparation" if sealed else "briefs"
    assert (answer["status"], answer["step"], answer["failure_code"]) == ("REFUSED", step, code)
    holding = None if ended else {"operation": "ROAD_RUN", "road_id": first_use}
    assert answer["next_requests"].get("holding_road") == holding, answer["next_requests"]
    assert subjects == [host.dated], subjects  # the date's own review, read once
    assert "stopped" not in answer  # its own code: never the road's default
    assert not (tmp_path / "ws" / "lead").exists()  # no Analyst was briefed


_MOVED: Final = "research_update.binding_changed"
_REPLAN: Final = {"operation": "RESEARCH_UPDATE_PLAN", "strategy_package_id": "BAL"}


@pytest.mark.proves("product_host.a_road_ends_where_its_given_task_was_refused_at_start")
@pytest.mark.parametrize(
    "when",
    [
        "refused-at-its-start",
        "cancelled",
        "ended-for-a-new-plan",
        "done-by-another",
        "blocked-after-it-ran",
        "rebuilt",
    ],
)
def test_a_literal_follower_meets_its_updates_refused_start_and_replans(
    scripted: Any, tmp_path: Path, when: str
) -> None:
    """A follower sending only offered requests meets its update's refused start or end, and
    replans."""
    host, roads = scripted({"u01", "u02", "u03"}, {"u01", "u02", "u03"})
    answer = _approve(roads, tmp_path / "ws" / "review", host.book, wait_seconds=1)
    assert answer["status"] == "STILL_RUNNING", answer
    road = answer["road_id"]

    led = {"operation": "STATUS", "task_id": str(UUID(int=77))}
    ways = {"ended-for-a-new-plan": {"successor": led, "replan": _REPLAN}}
    ways |= {"cancelled": {"replan": _REPLAN}, "done-by-another": {"successor": led}}
    anew = when in ways
    done = when == "done-by-another"
    host.states[host.update] = "RECOVERY_REQUIRED" if done else "CANCELLED" if anew else "BLOCKED"
    ran = anew or when == "blocked-after-it-ran"
    host.started[host.update] = "2026-12-07T20:01:00Z" if ran else None
    code = "task_control.ledger_rebuilt" if when == "rebuilt" else _MOVED  # rebuilt: never ran
    way = ways.get(when, {"replan": _REPLAN, "recovery": {"operation": "TASK_RECOVERY"}})
    said = {"failure_code": code, "latest_failure_code": code, "next_requests": way}
    host.stops[host.update] = said | {"task_kind": ADVANCEMENT_TASK_KIND}
    if done:
        host.stops[host.update]["attention"] = {"resolution": "SUCCESSOR_SUCCEEDED"}
    host.unread = not (ends := anew or when == "refused-at-its-start")
    assert roads.given(road, {"update_task_id": host.update}) is None
    answer = _ran(roads, road, None)
    if not ends:  # it published nothing: its own stop and way on, and no run its state refuses
        assert (answer["status"], answer["step"]) == ("REFUSED", "briefs"), answer
        assert (answer["failure_code"], {*answer["next_requests"]}) == (code, {*way}), answer
        assert roads.ledger.read(answer["road_id"]).ended is None  # its caller's step moves it
        return
    ended = (answer["status"], answer["outcome"], answer["failure_code"])
    assert ended == ("ENDED", "REFUSED_AT_START", _MOVED), answer  # as answers.json names it
    if "successor" in way:  # the Task in its place, whichever way it came to stand there
        assert answer["next_requests"] == {"successor": led}, answer
        return
    assert answer["next_requests"] == {"replan": _REPLAN}, answer  # the update's own way on
    assert _MOVED in answer["detail"], answer  # its words name the refusals that are permanent
    (request,) = answer["next_requests"].values()  # the follower sends what it was offered
    sent = host.execute(validate_request_document(request).to_operation_request())
    assert sent == {"status": "PLANNED"}, sent


_READ: Final = {"operation": "TASK_RECOVERY", "task_id": str(UUID(int=77))}


def _printed(answer: dict[str, Any]) -> dict[str, Any]:
    """The road's answer as `road run` prints it, its keys sorted as the Host sends them."""
    body = json.loads(json.dumps(answer, sort_keys=True))
    lines = {n: command(r, prefix=("alphalattice",)) for n, r in body["next_requests"].items()}
    ways = {"next_commands": lines, "next_templates": body.get("next_templates")}
    envelope = {"status": body["status"], "outcome": outcome_of(body), **ways, "data": body}
    return answer_heads.draw(envelope, answer_heads.HEADS[("road", "run")])


@pytest.mark.proves("product_host.a_roads_first_command_is_one_its_task_accepts")
@pytest.mark.parametrize("early", [True, False], ids=["beside-the-book", "dated"])
@pytest.mark.parametrize(
    ("state", "stop", "first"),
    [
        pytest.param("QUEUED", {}, "run", id="queued"),
        pytest.param("RUNNING", {}, "run", id="running"),
        pytest.param("CANCEL_REQUESTED", {}, "run", id="cancelling"),
        pytest.param("SUCCEEDED", {}, None, id="succeeded"),
        pytest.param("RECOVERY_REQUIRED", {"recovery": _READ}, "run", id="interrupted"),
        pytest.param("RECOVERY_REQUIRED", {"recovery": _READ}, "recovery", id="resume-refused"),
        pytest.param("BLOCKED", {"replan": _REPLAN, "recovery": _READ}, "recovery", id="blocked"),
        pytest.param("DEFERRED", {"resume": _REPLAN}, "resume", id="deferred"),
        pytest.param("CANCELLED", {"replan": _REPLAN}, "replan", id="cancelled"),
    ],
)
def test_a_road_prints_first_what_its_updates_state_accepts(
    scripted: Any, tmp_path: Path, state: str, stop: dict[str, Any], first: str | None, early: bool
) -> None:
    """Whatever became of the update a road was given: the first command is accepted there, an
    interrupted update is resumed by it, and asked again the road still names the same stop."""
    live = ("QUEUED", "RUNNING", "DEFERRED", "CANCEL_REQUESTED")  # what the Host's road waits on
    host, roads = scripted(_SAME, _SAME, live=live)
    folder = tmp_path / "ws" / "review"
    host.states[host.update], host.started[host.update] = state, "2026-12-07T20:01:00Z"
    if stop:
        host.stops[host.update] = {"next_requests": stop, "task_kind": ADVANCEMENT_TASK_KIND}
        host.stops[host.update] |= {"failure_code": _MOVED} if state == "BLOCKED" else {}
        host.unread = True  # it published nothing
    if first == "recovery" and state == "RECOVERY_REQUIRED":
        host.stops[host.update]["resume_refusal"] = "task_control.workflow_changed"
    if early:
        answer = _approve(roads, folder, host.book, wait_seconds=1)
        road = answer["road_id"]
        assert roads.given(road, {"update_task_id": host.update}) is None
        answer = _ran(roads, road, None, wait_seconds=1)
    else:
        given = {"strategy_package_id": "BAL", "bundle_directory": str(folder)}
        answer = roads.run(
            road="evidence-review", given={**given, "update_task_id": host.update}, road_id=None,
            decision=None, checkpoint=None, wake=None, wait_seconds=1, caller="EXTERNAL_AUTOMATION",
        )  # fmt: skip
        road = answer["road_id"]
    if first is None:
        assert answer["status"] == "JUDGEMENT", answer
        return
    printed = _printed(answer)
    assert next(iter(printed["next_commands"])) == first, printed
    if first != "run":
        request = answer["next_requests"][first]
        sent = host.execute(validate_request_document(request).to_operation_request())
        assert sent["status"] != "REFUSED", sent
        if state != "CANCELLED":  # its run comes after: said with what it waits for
            assert "run" not in answer["next_requests"], answer
            assert answer["next_templates"]["run"]["condition"], answer
            again = _ran(roads, road, None, wait_seconds=1)
            assert {**again, "checkpoint_seq": 0} == {**answer, "checkpoint_seq": 0}
        return
    host.unread = False
    again = _ran(roads, road, None, wait_seconds=1)
    assert again["status"] == "STILL_RUNNING", again
    assert host.sent.count("RECOVER") == (state == "RECOVERY_REQUIRED")
    host.states[host.update] = "SUCCEEDED"
    roads.task_moved(host.update)
    assert _ran(roads, road, None)["status"] == "JUDGEMENT"


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
def test_a_saved_first_use_briefs_accepts_its_first_dated_handoff(
    scripted: Any, tmp_path: Path
) -> None:
    """A version-3 book already briefed before its date arrived keeps its first Host handoff."""
    from alphalattice.control.product_host.composition.evidence_road import EVIDENCE_REVIEW

    host, roads = scripted({"u01"}, {"u01"})
    review = tmp_path / "ws" / "review"
    folder = str(review / "analyst-u01")
    inputs = {
        "strategy_package_id": "BAL",
        "bundle_directory": str(review),
        "book_task_id": host.book,
    }
    road = roads.ledger.approve(
        EVIDENCE_REVIEW, inputs, caller="EXTERNAL_AUTOMATION", wake=None, requester={}
    )
    seq = roads.ledger.checkpoint(
        road,
        "JUDGEMENT",
        "briefs",
        {
            "next_action": "DISPATCH_ANALYSTS",
            "analyst_bundles": [{"unit": "u01", "bundle_directory": folder}],
            "answer_folders": [folder],
        },
    )
    assert roads.ledger.read(road).version == 3
    before = _ran(roads, road, None)
    assert (before["status"], before["checkpoint_seq"]) == ("JUDGEMENT", seq)
    assert roads.ledger.read(road).inputs == inputs

    given = {"update_task_id": host.update}
    assert roads.given(road, given) is None
    assert roads.ledger.read(road).inputs == {**inputs, **given}
    assert roads.given(road, given) is None
    changed = roads.given(road, {"update_task_id": str(uuid4())})
    assert changed is not None and changed["failure_code"] == "road.input_used"
    assert _ran(roads, road, None) == before


@pytest.mark.proves("product_host.a_road_admits_each_finished_step_once")
def test_a_completed_update_cannot_rewake_a_road_waiting_for_its_writer(
    scripted: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Task event queued by a completed update's STATUS read cannot repeat preparation."""
    host, roads = scripted({"u01"}, {"u01"})
    host.review.unfiled_briefs = lambda _subject: frozenset()
    subscriptions: list[str] = []
    monkeypatch.setattr(
        host.observer, "queue_road_advance_at_release", subscriptions.append, raising=False
    )
    execute = host.execute
    busy_attempts = 0
    writer_busy = True

    def prepare(request: Any, caller: str) -> dict[str, Any]:
        nonlocal busy_attempts
        if request.operation == "EVIDENCE_PREPARE" and writer_busy:
            busy_attempts += 1
            return {"status": "REFUSED", "failure_code": "workspace_context.writer_busy"}
        return execute(request, caller)

    monkeypatch.setattr(host, "execute", prepare)
    opened = roads.run(
        road="evidence-review",
        given={
            "strategy_package_id": "BAL",
            "bundle_directory": str(host.workspace_session.workspace / "review"),
            "update_task_id": host.update,
        },
        road_id=None,
        decision=None,
        checkpoint=None,
        wake=None,
        wait_seconds=0.05,
        caller="EXTERNAL_AUTOMATION",
    )
    road_id = opened["road_id"]
    assert opened["status"] == "STILL_RUNNING", opened
    assert "STATUS" in host.sent and busy_attempts == 0

    host.states[host.update] = "SUCCEEDED"
    roads.task_moved(host.update)
    assert busy_attempts == 1
    assert subscriptions == [road_id]
    roads.task_moved(host.update)  # the completed update's STATUS read queues this event
    assert busy_attempts == 1
    assert subscriptions == [road_id]

    writer_busy = False
    host.observer.queue_road_advance(subscriptions.pop())
    host.settle()
    assert host.preparations == 1
    assert roads.ledger.read(road_id).checkpoint is not None


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
@pytest.mark.parametrize(
    ("came_in", "stands"),
    [
        pytest.param(set(), False, id="the-committee-reads-at-once"),
        pytest.param(set(), True, id="the-review-made-stands"),
        pytest.param({"u04"}, False, id="a-name-came-in"),
    ],
)
def test_a_later_day_with_nothing_newly_filed_ends_reviewed(
    scripted: Any, tmp_path: Path, came_in: set[str], stands: bool
) -> None:
    """A day whose holdings filed nothing since they were read goes on to its review by the
    readings that stand: the CRO is asked over the day's own positions, or the review already
    made of them is its end. Only a name that came in is read first."""
    host, roads = scripted(set(), {"u01", "u02"} | came_in)
    host.read, host.states[host.update] = {"u01", "u02"}, "SUCCEEDED"
    published, plain = "blake3:" + "c" * 64, host.execute

    def execute(request: Any, caller: str = "HUMAN") -> dict[str, Any]:
        answer: dict[str, Any] = plain(request, caller=caller)
        if stands and request.operation == "EVIDENCE_CRO":
            return answer | {
                "state": "REVIEW_PUBLISHED",
                "review_publication_hash": published,
                "next_requests": {},
            }
        return answer

    host.execute = execute
    given = {
        "strategy_package_id": "BAL",
        "bundle_directory": str(tmp_path / "ws" / "review"),
        "update_task_id": host.update,
    }
    answer = roads.run(
        road="evidence-review", given=given, road_id=None, decision=None, checkpoint=None,
        wake=None, wait_seconds=20, caller="EXTERNAL_AUTOMATION",
    )  # fmt: skip
    asked = []
    while answer["status"] == "JUDGEMENT":
        asked.append(answer["next_action"])
        _read_and_send(roads, answer)
        answer = _ran(roads, answer["road_id"], answer["checkpoint_seq"])
    assert asked == ["DISPATCH_ANALYSTS"] * bool(came_in) + ["DISPATCH_CRO"] * (not stands)
    assert host.briefed == [("update_task_id", name) for name in sorted(came_in)]
    assert (answer["status"], answer["checkpoint"]["status"]) == ("ENDED", "REVIEW_PUBLISHED")
    publication = answer["checkpoint"]["publication"]
    assert publication["review_publication_hash"] == published
    assert publication["subject"] == host.dated
    assert "review" not in (answer.get("next_requests") or {})


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
def test_an_updates_review_names_the_day_it_reads_and_the_days_that_one_replaced(
    scripted: Any, tmp_path: Path
) -> None:
    """regression (12-26): an update had published two entry days. Asked to review the earlier,
    an agent read the newest day's filings and its review first and found the day out last."""
    from alphalattice.control.product_host.composition.evidence_road import EVIDENCE_REVIEW

    host, roads = scripted(set(), {"u01"})
    host.states[host.update], plain, days = "SUCCEEDED", host.execute, {}

    def execute(request: Any, caller: str = "HUMAN") -> dict[str, Any]:
        answer: dict[str, Any] = plain(request, caller=caller)
        if request.operation == "RESEARCH_UPDATE_READBACK":
            answer["update"] |= days
        return answer

    host.execute = execute

    def started(folder: str) -> dict[str, Any]:
        given = {
            "strategy_package_id": "BAL",
            "bundle_directory": str(tmp_path / "ws" / folder),
            "update_task_id": host.update,
        }
        answer: dict[str, Any] = roads.run(
            road="evidence-review", given=given, road_id=None, decision=None, checkpoint=None,
            wake=None, wait_seconds=20, caller="EXTERNAL_AUTOMATION",
        )  # fmt: skip
        return answer

    one = started("one")
    roads.cancel(one["road_id"])
    earlier = {**host.dated, "update_publication_hash": "blake3:" + "a" * 64}
    days |= {
        "entry_session": "2026-12-28",
        "replaced": [{"entry_session": "2026-12-24", "review_selector": earlier}],
    }
    two = started("two")
    assert one["next_action"] == two["next_action"] == "DISPATCH_ANALYSTS"
    assert "2026-12" not in one["detail"]
    first = two["detail"].removesuffix(one["detail"])
    assert first != two["detail"] and first.index("2026-12-28") < first.index("2026-12-24")
    # So does a road that finds the newest day reviewed before: that answer brings its own `book`.
    found = {"book": {"result_hash": None}, "positions": {"update_task_id": host.update, **days}}
    assert EVIDENCE_REVIEW.refs(found | {"status": "REVIEW_PUBLISHED"})["says_first"] in first


@pytest.mark.proves("product_host.a_refused_step_stops_its_road")
def test_a_preparation_of_a_replaced_day_ends_its_road_and_leaves_the_update_free(
    scripted: Any, tmp_path: Path
) -> None:
    """regression (12-26): the road stayed open on a refusal no walk of it could pass, so each new
    start on the update joined it and met the refusal again. The start it offers now goes on."""
    code = "alternative_evidence.preparation_of_a_replaced_day"
    host, roads = scripted(set(), {"u01"})
    host.states[host.update], plain = "SUCCEEDED", host.execute
    words = "Prepared for 2026-12-24, which 2026-12-28 replaced."

    def execute(request: Any, caller: str = "HUMAN") -> dict[str, Any]:
        if request.operation == "EVIDENCE_PREPARE" and request.preparation_binding_hash:
            host.sent.append(request.operation)
            return {"status": "REFUSED", "failure_code": code, "detail": words}
        answer: dict[str, Any] = plain(request, caller=caller)
        return answer

    host.execute = execute
    given = {
        "strategy_package_id": "BAL",
        "bundle_directory": str(tmp_path / "ws" / "review"),
        "update_task_id": host.update,
        "evidence_as_of": "2026-12-26T09:33:08+00:00",
        "preparation_binding_hash": "blake3:" + "f" * 64,
    }

    def run(**sent: Any) -> dict[str, Any]:
        named = {"road": None, "given": None, "road_id": None} | sent
        answer: dict[str, Any] = roads.run(
            **named, decision=None, checkpoint=None, wake=None, wait_seconds=20,
            caller="EXTERNAL_AUTOMATION",
        )  # fmt: skip
        return answer

    ended = run(road="evidence-review", given=given)
    assert (ended["status"], ended["failure_code"], ended["detail"]) == ("ENDED", code, words)
    assert run(road_id=ended["road_id"]) == ended
    offered = ended["next_requests"]["review"]
    assert offered.pop("operation") == "ROAD_RUN"
    again = run(road=offered["road"], given=offered["road_inputs"])
    assert again["road_id"] != ended["road_id"]
    assert again["next_action"] == "DISPATCH_ANALYSTS", again


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
def test_a_day_whose_holdings_never_filed_ends_in_its_own_words(
    scripted: Any, tmp_path: Path
) -> None:
    """With no reading to stand on there is no review: the road ends saying why, and names no
    step, since every review request would be refused."""
    host, roads = scripted(set(), {"u01"})
    host.read, host.states[host.update], plain = {"u01"}, "SUCCEEDED", host.execute
    words = "No holding filed anything with the SEC in the last 90 days."

    def execute(request: Any, caller: str = "HUMAN") -> dict[str, Any]:
        answer: dict[str, Any] = plain(request, caller=caller)
        if request.operation == "EVIDENCE_PREPARE":
            return answer | {"disposition": "NOTHING_FILED", "detail": words}
        return answer | ({"next_requests": {}} if request.operation == "EVIDENCE_CRO" else {})

    host.execute = execute
    given = {
        "strategy_package_id": "BAL",
        "bundle_directory": str(tmp_path / "ws" / "review"),
        "update_task_id": host.update,
    }
    answer = roads.run(
        road="evidence-review", given=given, road_id=None, decision=None, checkpoint=None,
        wake=None, wait_seconds=20, caller="EXTERNAL_AUTOMATION",
    )  # fmt: skip
    assert (answer["status"], answer["checkpoint"]["detail"]) == ("ENDED", words)
    assert not answer.get("next_requests") and "CRO_REVIEW_DOSSIER" not in host.sent


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
def test_a_date_only_review_keeps_its_update_and_a_first_use_takes_its_own_from_the_host(
    scripted: Any, tmp_path: Path
) -> None:
    """A date-only review is keyed by its update; a first use's update comes from the Host only."""
    from dataclasses import replace

    from alphalattice.control.product_host.composition.evidence_road import EVIDENCE_REVIEW
    from alphalattice.control.product_host.composition.roads import road_identity

    def identity(**inputs: str) -> Any:
        given = {"strategy_package_id": "BAL", "bundle_directory": "review", **inputs}
        return road_identity("evidence-review", 3, given, EVIDENCE_REVIEW.late_of(given))

    assert identity(update_task_id="a") != identity(update_task_id="b")
    assert identity(book_task_id="k", update_task_id="a") == identity(book_task_id="k")
    host, roads = scripted({"u01"}, {"u01"})
    answer = _approve(roads, tmp_path / "ws" / "review", host.book, wait_seconds=1)
    given = {"update_task_id": host.update}
    by_id = roads.run(
        road=None, given=given, road_id=answer["road_id"], decision=None, checkpoint=None,
        wake=None, wait_seconds=1, caller="EXTERNAL_AUTOMATION",
    )  # fmt: skip
    joined = roads.run(
        road="evidence-review",
        given={
            "strategy_package_id": "BAL",
            "bundle_directory": str(tmp_path / "ws" / "review"),
            "book_task_id": host.book,
            **given,
        },
        road_id=None, decision=None, checkpoint=None, wake=None, wait_seconds=1,
        caller="EXTERNAL_AUTOMATION",
    )  # fmt: skip
    assert by_id["failure_code"] == joined["failure_code"] == "road.inputs_invalid:update_task_id"
    assert "update_task_id" not in roads.ledger.read(answer["road_id"]).inputs
    assert roads.given(answer["road_id"], given) is None
    # The road at rest, stopped at the update Task that still runs, as the Host's own walk may
    # already have left it: that Task's end continues it, and only then meets a newer release.
    roads.advance(answer["road_id"])
    roads.specs["evidence-review"] = replace(EVIDENCE_REVIEW, version=4)  # a newer release's
    host.states[host.update] = "SUCCEEDED"
    retired = roads.advance(answer["road_id"])
    assert retired is not None and retired["failure_code"] == "road.version_retired:evidence-review"


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
def test_a_first_use_review_refuses_a_book_its_activation_does_not_name(
    scripted: Any, tmp_path: Path
) -> None:
    """A first use's road refuses a book its strategy's activation does not name."""
    host, roads = scripted({"u01"}, {"u01"})
    other = _approve(roads, tmp_path / "ws" / "another", str(uuid4()))
    assert (other["status"], other["step"]) == ("REFUSED", "book"), other
    assert other["checkpoint"]["failure_code"] == "road.subject_not_activated"
    assert "RESULTS" not in host.sent  # no book read before its activation is checked


@pytest.mark.proves("product_host.a_lead_drives_a_review_in_three_road_runs")
def test_a_dates_question_is_read_with_its_positions_never_kept_in_its_checkpoint(
    scripted: Any, tmp_path: Path
) -> None:
    """A run at the question on a date's positions shows the update's summary and exits."""
    from alphalattice.control.product_host.composition.evidence_road import HOLDINGS_DETAIL
    from alphalattice.control.product_host.composition.roads import route

    host, roads = scripted(set(), set())
    host.roads = roads
    given = {"strategy_package_id": "BAL", "bundle_directory": str(tmp_path / "ws" / "r")}
    road_id = roads.ledger.approve(
        roads.specs["evidence-review"], given, caller="HUMAN", wake=None, requester={}
    )
    asked = {"next_action": "ASK_THE_PERSON_ONCE", "book": {"review_selector": host.dated}}
    fields = ("wake_thread", "road", "road_inputs", "road_decision", "road_checkpoint")
    request = SimpleNamespace(operation="ROAD_RUN", road_id=road_id, **dict.fromkeys(fields))
    call = SimpleNamespace(operations=host, request=request, caller="HUMAN")
    shown = []
    earlier = {**host.dated, "update_publication_hash": "blake3:" + "e" * 64}
    for kind, held, unread in (
        ("PERSON_DECISION", asked, False),
        ("PERSON_DECISION", asked, True),
        ("PERSON_DECISION", {**asked, "book": {"review_selector": earlier}}, False),
        ("PERSON_DECISION", {**asked, "book": {"review_selector": {"result_hash": "b"}}}, False),
        ("JUDGEMENT", {**asked, "next_action": "DISPATCH_ANALYSTS"}, False),
    ):
        host.unread, request.wait_seconds = unread, 1
        roads.ledger.checkpoint(road_id, kind, "briefs", held)
        answer = route(call)["checkpoint"]
        assert roads.ledger.read(road_id).checkpoint[3] == held  # never kept in the checkpoint
        shown.append((answer.get("holdings"), answer.get("detail") == HOLDINGS_DETAIL))
    summary = {"positions_count": 2, "top_holdings": [{"name": "TXN"}], "exits": ["PODD"]}
    refused = {"status": "REFUSED", "failure_code": "research_update.not_installed"}
    moved = {"status": "REFUSED", "failure_code": _MISMATCH}
    assert shown == [
        (summary, True),
        (refused, False),
        (moved, False),  # the update's readback names another publication than the question's
        (None, False),
        (None, False),
    ], shown


@pytest.mark.proves("product_host.a_road_keeps_its_folders_inside_its_workspace")
@pytest.mark.parametrize(
    "given",
    [
        "inside",
        "recorded-whole-at-its-old-place",
        "recorded-outside",
        "outside",
        "the-workspace-itself",
        "linked-outside",
        "held-at-its-old-place",
        "left-out-by-its-offer",
    ],
)
def test_a_road_records_its_folders_inside_its_workspace_and_reads_them_where_it_is_now(
    scripted: Any, tmp_path: Path, given: str
) -> None:
    """A road keeps its folders in its workspace, reading an old-place one here, refusing others."""
    changed = _ONE_CHANGED if given == "left-out-by-its-offer" else set()
    host, roads = scripted({"u01", "u02", "u03"}, changed)
    old, elsewhere = tmp_path / "old-place" / "ws" / "review", tmp_path / "elsewhere"
    spec = roads.specs["evidence-review"]
    if given == "left-out-by-its-offer":  # the offered start, sent as it is printed
        host.states[host.update] = "SUCCEEDED"
        start = review_road_start(host.update, "BAL")
        host.review.unfiled_briefs = lambda subject: frozenset()
        (tmp_path / "ws" / "output" / "reviews" / host.update[:8]).mkdir(parents=True)
        sent = [
            roads.run(
                road=start["road"], given=start["road_inputs"], road_id=None, decision=None,
                checkpoint=None, wake=None, wait_seconds=20, caller="EXTERNAL_AUTOMATION",
            )
            for _ in range(2)
        ]  # fmt: skip
        assert sent[0].get("failure_code") is None and sent[0]["status"] == "JUDGEMENT", sent[0]
        assert sent[1]["road_id"] == sent[0]["road_id"]
        inputs = roads.ledger.read(sent[0]["road_id"]).inputs
        assert inputs["bundle_directory"] == f"output/reviews/{host.update[:8]}-2"
        return
    if given in {"outside", "the-workspace-itself"}:
        named = elsewhere / "review" if given == "outside" else tmp_path / "ws"
        refused = _approve(roads, named, host.book, wait_seconds=1)
        assert refused["failure_code"] == "road.folder_outside_workspace", refused
        assert roads.ledger.unended() == [] and not host.briefed
        return
    if given in {"linked-outside", "held-at-its-old-place", "recorded-outside"}:
        stored = str(elsewhere / "review") if given == "recorded-outside" else "review"
        given_in = {"strategy_package_id": "BAL", "bundle_directory": stored}
        road = roads.ledger.approve(
            spec, given_in | {"book_task_id": host.book}, caller="EXTERNAL_AUTOMATION",
            wake=None, requester={}, advancing=given == "linked-outside",
        )  # fmt: skip
        elsewhere.mkdir()
        if given == "linked-outside":  # its folder a link out of the workspace
            _link(tmp_path / "ws" / "review", elsewhere)
            assert roads.given(road, {"update_task_id": host.update}) is None
            host.states[host.update] = "SUCCEEDED"
            roads.task_moved(host.update)
        else:  # an older road held absolute bundle paths at its briefs checkpoint
            folder = elsewhere / "review" if given == "recorded-outside" else old
            bundles = [{"unit": "u01", "bundle_directory": str(folder / "analyst-u01")}]
            refs = {"analyst_bundles": bundles, "answer_folders": [bundles[0]["bundle_directory"]]}
            roads.ledger.checkpoint(
                road, "JUDGEMENT", "briefs", refs | {"analyst_collection": str(folder)}
            )
        answer = _ran(roads, road, None)
        assert answer["failure_code"] == "road.folder_outside_workspace", answer
        if given != "linked-outside":
            assert "checkpoint" not in answer and answer["next_requests"] == {
                "cancel": {"operation": "ROAD_CANCEL", "road_id": road}
            }
        assert not host.briefed and not any(elsewhere.iterdir()) and not old.exists()
        return
    if given == "inside":
        road = _approve(roads, tmp_path / "ws" / "review", host.book, wait_seconds=1)["road_id"]
    else:  # as a road approved before its folders were kept relative recorded it
        whole = {
            "strategy_package_id": "BAL",
            "bundle_directory": str(old),
            "book_task_id": host.book,
        }
        road = roads.ledger.approve(
            spec, whole, caller="EXTERNAL_AUTOMATION", wake=None, requester={}, advancing=True
        )
        joined = _approve(roads, tmp_path / "ws" / "review", host.book, wait_seconds=1)
        assert joined["road_id"] == road, joined  # the same road, read at the workspace's place
    state = roads.ledger.read(road)
    assert state is not None
    if given == "inside":
        assert state.inputs["bundle_directory"] == "review", state.inputs
    assert roads.given(road, {"update_task_id": host.update}) is None
    host.states[host.update] = "SUCCEEDED"
    roads.task_moved(host.update)
    answer = _ran(roads, road, None)
    assert (answer["status"], answer["step"]) == ("JUDGEMENT", "briefs"), answer
    folders = {Path(b["bundle_directory"]) for b in answer["checkpoint"]["analyst_bundles"]}
    assert folders and all(f.is_relative_to(tmp_path / "ws" / "review") for f in folders), folders
    assert not (tmp_path / "old-place").exists()


_UPDATE: Final = str(UUID(int=11))


@pytest.fixture
def dated_evidence_readback(
    tmp_path: Path,
) -> tuple[Any, BookSelector, dict[str, Any], list[tuple[UUID, str | None]]]:
    """An exact sealed dated book and a counted update read port for Evidence."""
    from alphalattice.control.product_host.composition.evidence_review_application import (
        EvidenceReviewApplication,
    )
    from tests._support.committee_fixtures import committee_readback

    task = UUID(_UPDATE)
    newest = committee_readback(str(task), _NOW) | {"publication_is_previous": False}
    current = BookSelector(**(newest["review_selector"] | {"update_task_id": task}))
    reads: list[tuple[UUID, str | None]] = []

    def read_update(task_id: UUID, publication_hash: str | None) -> dict[str, object]:
        reads.append((task_id, publication_hash))
        return newest

    app: Any = EvidenceReviewApplication.__new__(EvidenceReviewApplication)
    app.workspace = tmp_path
    app.ledger = None
    app.registry = object()
    app.listing_authority = object()
    app.session = SimpleNamespace(
        task_control_registry=SimpleNamespace(
            task=lambda _: SimpleNamespace(task_kind=ADVANCEMENT_TASK_KIND)
        )
    )
    app.open_review_road = lambda *_: None
    app.read_update = read_update
    app.review_publications = SimpleNamespace(store=SimpleNamespace(values=lambda *_: ()))
    return app, current, newest, reads


@pytest.mark.proves("product_host.dated_evidence_preview_shares_its_latest_read")
def test_a_dated_preview_reads_the_latest_update_once(
    dated_evidence_readback: tuple[
        Any, BookSelector, dict[str, Any], list[tuple[UUID, str | None]]
    ],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The public preview shares the owner's update read between the offer and its wording."""
    from alphalattice.control.product_host.composition import evidence_review_application as owner
    from alphalattice.control.product_host.composition import review_operations

    app, current, newest, reads = dated_evidence_readback
    monkeypatch.setattr(
        owner, "adapter_absent", lambda *_: {"status": "EVIDENCE_PREREQUISITES_MISSING"}
    )
    host = SimpleNamespace(review=app, workspace_manifest=SimpleNamespace(purpose="RESEARCH"))
    request = validate_request_document(
        {"operation": "EVIDENCE_PREVIEW", **current.request_fields()}
    ).to_operation_request()
    answer = review_operations.execute(
        host,
        request,
        caller="EXTERNAL_AUTOMATION",
        read_files=None,
        agent_run=None,
        accepted_bundle=None,
    )
    assert answer["next_requests"] == {
        "review": {
            "operation": "ROAD_RUN",
            "road": "evidence-review",
            "road_inputs": {
                "update_task_id": _UPDATE,
                "strategy_package_id": newest["strategy_package_id"],
            },
        },
    }
    assert [task for task, publication in reads if publication is None] == [UUID(_UPDATE)]


@pytest.mark.proves("product_host.replaced_evidence_preparation_offers_the_current_review")
@pytest.mark.parametrize("reviewed", [False, True])
def test_a_replaced_preparation_offers_only_an_unreviewed_current_book(
    dated_evidence_readback: tuple[
        Any, BookSelector, dict[str, Any], list[tuple[UUID, str | None]]
    ],
    reviewed: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A standalone resend checks the exact replacement's review before naming a road."""
    from alphalattice.control.product_host.composition import evidence_review_application as owner

    app, current, newest, reads = dated_evidence_readback
    replaced = current.request_fields() | {
        "update_publication_hash": fixture_digest("replaced research day")
    }
    newest["update"] = {
        "entry_session": "2026-12-28",
        "replaced": [{"entry_session": "2026-12-24", "review_selector": replaced}],
    }
    book = app.opened(current)
    matching_review = SimpleNamespace(
        book_authority=book.authority,
        update_subject=book.update_subject,
        experiment_subject=None,
        report_hash=None,
    )
    reads.clear()
    run = SimpleNamespace(evidence_as_of=_NOW)
    app.evidence_task_adapter = SimpleNamespace(
        runtime=SimpleNamespace(
            days_of=lambda *_: SimpleNamespace(by_day=lambda _: (("review",),) if reviewed else ())
        )
    )
    app.review_publications.store.load = lambda *_: matching_review
    app.evidence_policy = SimpleNamespace(run_request=lambda _: {})
    app.resolve_coverage = lambda *_, **__: SimpleNamespace(run=run)
    claimed = fixture_digest("replaced preparation binding")
    monkeypatch.setattr(owner, "coverage_intent_hash", lambda *_, **__: claimed)

    preview = {"operation": "EVIDENCE_PREVIEW", **current.request_fields()}
    answer = app._run_binding_refusal(claimed, current, run=run, preview=preview)
    assert answer.failure_code == owner.REPLACED_DAY
    assert answer.next_requests == (
        {"preview": preview}
        if reviewed
        else {
            "review": {
                "operation": "ROAD_RUN",
                "road": "evidence-review",
                "road_inputs": {
                    "update_task_id": _UPDATE,
                    "strategy_package_id": newest["strategy_package_id"],
                },
            },
        }
    )
    assert reads == [(UUID(_UPDATE), None)]


@pytest.mark.proves("product_host.an_update_review_publishes_only_through_its_road")
@pytest.mark.parametrize(
    "row",
    [
        pytest.param("update-run-by-hand-offers-the-road", id="update-run-by-hand-offers-the-road"),
        pytest.param("road-held-keeps-its-holding-road", id="road-held-keeps-its-holding-road"),
        pytest.param("bare-route-refuses-with-the-road", id="bare-route-refuses-with-the-road"),
        pytest.param(
            "ended-road-refuses-a-cro-only-review", id="ended-road-refuses-a-cro-only-review"
        ),
        pytest.param("road-publishes", id="road-publishes"),
        pytest.param(
            "published-review-replays-without-its-road",
            id="published-review-replays-without-its-road",
        ),
        pytest.param("carried-forward-review-reopens", id="carried-forward-review-reopens"),
        pytest.param("study-book-unchanged", id="study-book-unchanged"),
    ],
)
def test_an_updates_review_is_offered_and_published_only_through_its_road(
    tmp_path: Path, row: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Replay the offer and the publication of a date's review against the road ledger, through
    the review owner's admission and through the CRO Task's own stages, which a recovered Task
    resumes without that admission."""
    from alphalattice.control.product_host.composition.evidence_review_application import (
        EvidenceReviewApplication,
        ReviewOutcome,
    )
    from alphalattice.control.product_host.composition.evidence_road import EVIDENCE_REVIEW
    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        PortfolioResearchOperations,
    )
    from alphalattice.control.product_host.composition.roads import RoadLedger
    from alphalattice.foundation.data_layer import create_data_root
    from alphalattice.foundation.data_layer.log import HostLog
    from alphalattice.oversight.chief_risk_officer.runtime import portfolio_review_task
    from tests._support.committee_fixtures import committee_readback
    from tests._support.goal_stores import goal_store

    readback = committee_readback(_UPDATE, _NOW)
    package = str(readback["strategy_package_id"])
    start = {
        "operation": "ROAD_RUN",
        "road": "evidence-review",
        "road_inputs": {"update_task_id": _UPDATE, "strategy_package_id": package},
    }
    create_data_root(tmp_path / "road-log")
    with HostLog.open(tmp_path / "road-log") as log:
        ledger = RoadLedger("workspace", log=lambda: log)
        if row in {
            "road-held-keeps-its-holding-road",
            "road-publishes",
            "ended-road-refuses-a-cro-only-review",
        }:
            inputs = {"strategy_package_id": package, "update_task_id": _UPDATE}
            road = ledger.approve(EVIDENCE_REVIEW, inputs, caller="HUMAN", wake=None, requester={})
            if row == "ended-road-refuses-a-cro-only-review":
                ledger.ended(road, "ENDED", {"status": "REVIEW_PUBLISHED"})
        operations = SimpleNamespace(roads=SimpleNamespace(ledger=ledger))
        review = SimpleNamespace(
            update_held=lambda task: PortfolioResearchOperations._update_held(operations, task),
            review_offer=lambda _: {"review": start},
            _selector_for_dossier=lambda _: object(),
        )
        review.road_refusal = lambda dossier: EvidenceReviewApplication.road_refusal(
            review, dossier
        )
        subject = SimpleNamespace(
            update_task_id=UUID(_UPDATE),
            strategy_package_id=package,
            update_publication_hash="f" * 64,
        )
        dossier = SimpleNamespace(
            update_subject=None if row == "study-book-unchanged" else subject,
            dossier_hash="d" * 64,
            book_authority="RESEARCH_UPDATE",
            report_hash=None,
            experiment_subject=None,
            result_hash=None,
            issuer_scope_hash="s" * 64,
            analysis_publication_hash="a" * 64,
        )
        if row in {"update-run-by-hand-offers-the-road", "road-held-keeps-its-holding-road"}:
            host = SimpleNamespace(
                roads=SimpleNamespace(ledger=ledger),
                review=None,
                dispatcher=SimpleNamespace(clock=lambda: _NOW),
                goals=SimpleNamespace(store=goal_store(tmp_path, "workspace")),
                _date_risk=lambda *_: {},
            )
            offered = PortfolioResearchOperations._positions(host, dict(readback), "HUMAN")
            requests = offered["next_requests"]
            if row == "road-held-keeps-its-holding-road":
                assert requests == {"review": {"operation": "ROAD_RUN", "road_id": road}}
            else:
                selector = readback["review_selector"]
                assert requests["review"] == start
                assert requests["evidence_state"] == {"operation": "EVIDENCE_CRO", **selector}
            return
        if row == "carried-forward-review-reopens":
            carried = ReviewOutcome("REVIEW_CARRIED_FORWARD", "Nothing the CRO read has changed.")
            app = SimpleNamespace(
                **vars(review),
                _review_selector=lambda selector: selector,
                model_authority_admitted=True,
                review_actor=object(),
                _resolve_review_dossier=lambda *_, **__: dossier,
                _carry_forward=lambda *_, **__: carried,
                _submit_review=lambda *_: pytest.fail("a carried review is never filed anew"),
            )
            assert (
                EvidenceReviewApplication.review(app, dispatcher=None, selector=object()) is carried
            )
            return
        if row == "study-book-unchanged":
            study = {"result_hash": "a" * 64}
            assert review_requests(study, package)["review"] == {
                "operation": "EVIDENCE_CRO",
                **study,
            }
            assert review.road_refusal(dossier) is None
            return
        # Every write either owner would make is counted: the review filed by the owner's
        # admission, the CRO Task's assessment and its publication.
        writes: list[str] = []
        published = ReviewOutcome("REVIEW_PUBLISHED", "Published through its road.")
        app = SimpleNamespace(
            **vars(review),
            _review_selector=lambda selector: selector,
            model_authority_admitted=True,
            review_actor=object(),
            _resolve_review_dossier=lambda *_, **__: dossier,
            _carry_forward=lambda *_, **__: None,
            _submit_review=lambda *_: writes.append("review") or published,
        )
        prior = None
        if row == "published-review-replays-without-its-road":
            publication = SimpleNamespace(
                dossier_hash=dossier.dossier_hash,
                decision_receipt_hash="r" * 64,
                publication_hash="blake3:" + "a" * 64,
                update_subject=None,
            )
            prior = SimpleNamespace(publication=publication)
        adapter = SimpleNamespace(
            resources=SimpleNamespace(
                update_held=review.update_held,
                actor=object(),
                publications=SimpleNamespace(
                    find_for_review_key=lambda _key: prior,
                    publish=lambda **_: writes.append("publication"),
                ),
            ),
            _dossier=lambda _task: dossier,
            _verify_external_context=lambda *_: None,
            _verify_subject=lambda _dossier: None,
            _receipt=lambda _task: SimpleNamespace(
                carried_forward=False, receipt_hash="r" * 64, decision_policy_hash="e" * 64
            ),
        )
        adapter._require_its_road = lambda d, carried: (
            portfolio_review_task.PortfolioReviewTaskAdapter._require_its_road(
                adapter, d, carried=carried
            )
        )

        # The publish stage's own compile and seal take a whole dossier; here they keep what they
        # are given, so the row reaches the publication writer with the update it names.
        monkeypatch.setattr(
            portfolio_review_task,
            "compile_portfolio_review_recommendation",
            lambda **_: SimpleNamespace(recommendation_hash="c" * 64),
        )
        monkeypatch.setattr(
            portfolio_review_task,
            "seal_contract",
            lambda _contract, _field, **fields: SimpleNamespace(
                **fields, publication_hash="blake3:" + "b" * 64
            ),
        )
        adapter.resources.clock = lambda: _NOW
        adapter._execute = lambda **given: (
            portfolio_review_task.PortfolioReviewTaskAdapter._execute(adapter, **given)
        )
        adapter.resources.publications.publish = lambda *, publication: writes.append(publication)
        task = SimpleNamespace(input=SimpleNamespace(input_hash="k" * 64))
        stage = SimpleNamespace(stage_id="publish_portfolio_review")

        def resumed() -> object:
            """The publish stage as Task Control runs it for a recovered Task."""
            return portfolio_review_task.PortfolioReviewTaskAdapter.execute_stage(
                adapter, task=task, execution=None, work_item=stage
            )

        if row == "published-review-replays-without-its-road":
            # The review this Task already published replays exactly, with no road to hold it.
            result = resumed()
            assert result.evidence, result
            assert result.evidence[0].content_hash == "blake3:" + "a" * 64, result
            assert writes == []
            return
        outcome = EvidenceReviewApplication.review(app, dispatcher=None, selector=object())
        if row == "road-publishes":
            assert outcome is published and writes == ["review"]
            result = resumed()
            assert result.evidence, result
            assert result.evidence[0].content_hash == "blake3:" + "b" * 64, result
            filed = [write for write in writes if write != "review"]
            assert len(filed) == 1 and filed[0].update_subject is subject, filed
            return
        assert outcome.failure_code == "evidence_cro.review_needs_its_road", outcome
        assert outcome.disposition == "REFUSED_REVIEW_NEEDS_ITS_ROAD"
        assert outcome.next_requests == {"review": start}
        # A recovered CRO Task resumes its publication with no admission: Task Control records
        # the named refusal, which reads in its own words with the road's start as its next step.
        from alphalattice.control.product_host.composition.task_recovery import stop_detail
        from alphalattice.interface.local_application.cli_contract import refusal_words

        result = resumed()
        assert result.failure_code == "evidence_cro.review_needs_its_road", result
        words = refusal_words(result.failure_code)
        assert words["next_action"] == "START_THE_REVIEW_ROAD"
        assert stop_detail("CRO_REVIEW", result.failure_code, "TASK_CONTROL") == words["detail"]
        assert writes == [], "nothing was filed, assessed or published"
