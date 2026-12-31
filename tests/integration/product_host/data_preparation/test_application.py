"""A first use on the Nasdaq-100, offline: from one sentence to a reviewed portfolio, and the day
after by its schedule with nobody there. Every case reads one recorded journey."""

from __future__ import annotations

import contextlib
import functools
import importlib.util
import io
import json
import re
from collections import Counter
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from alphalattice.capabilities.domain_contracts import waits
from alphalattice.capabilities.domain_contracts.runtime_resources import (
    REQUESTS_RESOURCE,
    runtime_json,
)
from alphalattice.control.product_host.composition import (
    committee,
    entry,
    evidence_authority_setup,
    reported_figures_task,
    strategy_documents,
    years_behind_task,
)
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.portfolio_research_operations import (
    PortfolioResearchOperations,
)
from alphalattice.control.product_host.plugins.registry import BUILTIN_NATIVE_HOSTS
from alphalattice.evidence.alternative_evidence.sources.admission import admit_official_source
from alphalattice.foundation.data_layer import history, history_runtime, log
from alphalattice.foundation.data_layer import project as project_lock
from alphalattice.foundation.feature_engine.runtime.strategy_days import workspace_manifest
from alphalattice.foundation.market_data_ops.runtime.filing_prices import manifest_at
from alphalattice.foundation.market_data_ops.storage import company_sectors, world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application import native_bridge, thin_cli
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
)
from alphalattice.interface.local_application.native_usage import native_host_scope
from alphalattice.interface.local_application.portfolio_research import validate_request_document
from alphalattice.interface.local_application.tool_lines import Door, turned
from tests._support import nasdaq_100
from tests._support.development_universe import OBSERVED_AT
from tests._support.nasdaq_100_reports import Reports
from tests.alternative_evidence_desk.planted_corpus import review_store
from tests.alternative_evidence_desk.review_dossiers import _submission, answer_body
from tests.alternative_evidence_desk.review_http_support import _Service
from tests.alternative_evidence_desk.sec_fixture_transport import fixture_sec_read
from tests.integration.product_host.composition.test_evidence_road import (
    _answer_the_briefs,
    _member_submits,
)
from tests.pytest_environment import ConfigMonkeyPatch

TEST_SOURCE = "src/alphalattice/control/product_host/data_preparation/application.py"
SENTENCE = "Build me a reviewed portfolio for Monday."
EXAMPLE = "strongest-twenty"
LEAD = "first-use-lead"
UPDATE = "portfolio_public_watermark_advancement"


class _Machine:
    """One clock for the Host and for the history, which dates what it learns by its machine's."""

    def __init__(self, at: datetime) -> None:
        self.set(at)

    def set(self, at: datetime) -> None:
        self.behind = datetime.now(UTC) - at

    def __call__(self) -> datetime:
        return datetime.now(UTC) - self.behind

    def nanoseconds(self) -> int:
        return int(self().timestamp() * 1e6) * 1000


class _Agent:
    """The person's agent and its helpers, over the Host the command starts."""

    def __init__(self, root: Path, patch: pytest.MonkeyPatch) -> None:
        self.root, self.machine = root, _Machine(OBSERVED_AT)
        self.host: Any = None
        self.asked: Counter[str] = Counter()
        self.commands: list[str] = []
        patch.setenv("ALPHALATTICE_DATA_ROOT", str(root / "data"))
        for part in (log, history_runtime, project_lock):
            patch.setattr(part, "wall_time_ns", self.machine.nanoseconds)
        found = importlib.util.find_spec  # the planted models encode: the library is not installed
        patch.setattr(
            importlib.util,
            "find_spec",
            lambda name, *rest: object() if name == "fastembed" else found(name, *rest),
        )
        patch.setenv("ALPHALATTICE_NETWORK_DISABLED", "0")  # every source here is recorded
        patch.setattr(evidence_authority_setup, "install_missing_packs", lambda *_, **__: ())
        patch.setattr(native_bridge, "first_use_setup", lambda *_: ({}, None))
        reports = tuple(nasdaq_100.filings())
        patch.setattr(years_behind_task, "shipped_fund_filings", lambda _: reports)
        files = "workspace_files_transport"  # the companies' own reports, read behind the work
        patch.setattr(reported_figures_task, files, lambda *_, **__: Reports())
        self.holds, self.made_way = False, list[str]()
        patch.setattr(reported_figures_task, "keep_up", self._reads(reported_figures_task.keep_up))
        patch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
        patch.setenv("CODEX_THREAD_ID", LEAD)
        self.project = root / "project"
        self.project.mkdir()
        patch.chdir(self.project)
        patch.setattr(thin_cli, "start_host", self._start)
        execute = PortfolioResearchOperations.execute  # the one door, its checks too if they stand

        @functools.wraps(execute)  # the mark that its answers are judged comes with it
        def counted(host: Any, request: Any, **named: Any) -> Any:
            self.asked[request.operation] += 1
            return execute(host, request, **named)

        patch.setattr(PortfolioResearchOperations, "execute", counted)
        history.release_history()  # this file's fixtures hold the data root, as a Host would

    def _reads(self, keep_up: Callable[..., Any]) -> Callable[..., Any]:
        """The reports' reader, which stays inside one company while it `holds`, until something
        else waits in the queue; and what waited, by its kind."""

        def inside(*company: Any) -> Any:
            found = keep_up(*company)
            if self.holds:
                tasks = self.host.session.task_control_registry
                waits.wait_until(
                    lambda _: tasks.queued_task() or not self.holds,
                    timeout=240,
                    what="other work beside the reports",
                )
                self.made_way += [one.task_kind for one in [tasks.queued_task()] if one]
            return found

        return inside

    def _start(self, chosen: Path) -> Any:
        """The Host the first command starts, its sources recorded."""
        source = admit_official_source(
            network_consent=True,
            transport=Reports(),
            workspace_root=chosen,
            now=OBSERVED_AT,
            read_observations=fixture_sec_read,
        )
        host = LocalPortfolioWebSession.from_workspace(
            chosen, clock=self.machine, official_source=source
        )
        prices = nasdaq_100.provider(clock=self.machine)
        prices.fetches_locally = False  # it stands for the market's source, which needs the network
        host.data_provider = prices
        host.data_source_loader = nasdaq_100.source_loader
        host.start()
        self.host = host
        return thin_cli.HostStartOutcome.READY

    def run(self, *words: str) -> dict[str, Any]:
        """One command as the agent runs it, and its answer."""
        self.commands.append(" ".join(words[:2]))
        printed = io.StringIO()
        place = ["--workspace", str(self.project / "workspaces" / "first")]
        with contextlib.redirect_stdout(printed):
            entry.main([*place, "--view", "full", *words])
        envelope = json.loads(printed.getvalue())
        answer: dict[str, Any] = envelope["data"] or envelope
        return answer

    def first_use(self) -> dict[str, Any]:
        day = nasdaq_100.ENTRY.isoformat()
        return self.run("first-use", "prepare", "--sentence", SENTENCE, "--date", day)

    def says_yes(self, question: dict[str, Any]) -> None:
        """The commands the question offers for a yes, with the person's words."""
        for line in question["relay"][0]:
            words = [word.replace("<their words>", "Yes, every day.") for word in line]
            self.run(*words[words.index("--goal") :])

    def send(self, document: dict[str, Any], seat: str = LEAD) -> dict[str, Any]:
        """An offered request as it stands, from one agent's own session."""
        member = REQUEST_PROVENANCE.set(RequestProvenance("codex", seat))
        try:
            answer: dict[str, Any] = self.host.operations.execute(
                validate_request_document(document).to_operation_request(),
                caller="EXTERNAL_AUTOMATION",
            )
        finally:
            REQUEST_PROVENANCE.reset(member)
        return answer

    def go_on(self, answer: dict[str, Any]) -> dict[str, Any]:
        """The review's road from the stop it answered with."""
        offered = (answer.get("next_requests") or {}).get("run")
        ahead = offered or answer["next_templates"]["run"]["request"]
        at = str(ahead["road_checkpoint"])
        return self.run("road", "run", "--road-id", ahead["road_id"], "--road-checkpoint", at)

    def review(self, answer: dict[str, Any]) -> tuple[dict[str, Any], list[int]]:
        """The road walked to its end, every bundle of each stop answered, and how many each
        stop handed out."""
        service, handed = _Service(self.host, self.root), []
        while answer["status"] != "ENDED":
            assert answer["status"] == "JUDGEMENT", answer
            checkpoint = answer["checkpoint"]
            folders = (
                _answer_the_briefs(service, checkpoint)
                if checkpoint.get("analyst_bundles")
                else [self._challenge(service, checkpoint)]
            )
            handed.append(len(folders))
            for folder in folders:
                _member_submits(service, folder, f"reader-{folder.name}")
            answer = self.go_on(answer)
        return answer, handed

    def _challenge(self, service: Any, checkpoint: dict[str, Any]) -> Path:
        folder = Path(checkpoint["cro_bundle"]["bundle_directory"])
        selector = checkpoint["book"]["review_selector"]
        query = "&".join(f"{name}={value}" for name, value in selector.items())
        _code, dossier = service.request(f"/api/cro/dossier?{query}")
        review = answer_body(dossier["dossier"], _submission().model_dump(mode="json"))
        (folder / "answer.json").write_text(json.dumps(review), encoding="utf-8")
        return folder

    def convene(self, update: UUID) -> dict[str, Any]:
        """The committee on the date's positions: each member's bundle, the stances, the turns
        and the PM's verdict. The closed floor."""
        opened = self.run("committee", "open", "--update", str(update))
        output = self.project / "workspaces" / "first" / "output"
        for name, request in opened["next_requests"].items():
            if request.get("operation") == "AGENT_BUNDLE_PREPARE":
                place = str(output / f"committee-{name.partition(':')[2]}")
                made = self.send({**request, "bundle_directory": place})
                assert made["status"] == "AGENT_BUNDLE_READY", made
        floor = committee.floor_of(self.host.operations.goals.store, str(update))
        assert floor is not None
        about = {"operation": "COMMITTEE_READ", "update_task_id": str(update)}
        members = committee.ROLES[1:]
        turns = [(role, "stance") for role in committee.ROLES]
        for role, says in [*turns, *((m, "pass") for m in members), ("PM", "verdict:PROCEED")]:
            seat = LEAD if role == "PM" else f"seat-{role}"
            key = {"committee_role": role, "committee_key": floor.key(role)}
            read = self.send(about | key, seat)
            if (role, says) == ("CRO", "pass"):  # its words hold the message its file sends
                words = re.search(r"write (\{.*?\}) to your message file", read["detail"])
                assert words is not None, read
                offer = about | key | {"operation": "COMMITTEE_SUBMIT"}
                offer["committee_message"] = json.loads(words[1])
            else:
                offer = read["next_requests"][says]
            message = {**offer["committee_message"], "text": "I read the whole of it."}
            sent = self.send({**offer, "committee_message": message}, seat)
            assert sent["status"] == "COMMITTEE_MESSAGE_ACCEPTED", sent
        return self.send(about)

    def submits(self, report: dict[str, Any]) -> dict[str, Any]:
        """The goal's submission as the report offers it, filled in."""
        offer = report["next_requests"]["complete"]
        filled = offer["goal_submission"] | {"outcome": "ACHIEVED", "summary": "It is reviewed."}
        filled["criteria"] = [{**one, "answer": "MET"} for one in filled["criteria"]]
        return self.send({**offer, "goal_submission": filled})

    def edits_the_file(self) -> None:
        """The person changes how many names their copy of the example holds."""
        own = self.project / "workspaces" / "first" / "strategies" / f"{EXAMPLE}.py"
        text = own.read_text(encoding="utf-8")
        own.write_text(text.replace("HOLD = 20", "HOLD = 5"), encoding="utf-8")

    def takes_the_new_list(self) -> dict[str, Any]:
        """The change of the list, planned, and applied on the person's yes to the agent, while
        the Host is inside a company's reports."""
        waits.wait_until(
            lambda _: self.tasks("reported_figures")[-1].lifecycle == "RUNNING",
            timeout=240,
            what="the day's reports",
        )
        planned = self.run("data-update", "plan")
        yes = ["--asked", "Use the new list?", "--person-said", "Yes, use the new list."]
        self.run("data-update", "confirm", "--plan", planned["plan_hash"], *yes)
        admitted = self.run("data-update", "run", "--plan", planned["plan_hash"])
        tasks = self.host.session.task_control_registry
        waits.wait_until(
            lambda _: tasks.task(UUID(admitted["task_id"])).lifecycle == "SUCCEEDED",
            timeout=240,
            what="the new list",
        )
        return dict(planned["change"])

    def reports_come_in(self) -> dict[str, Any]:
        """The newest reading of the list's reports once it has ended, with every company of the
        list as it stands."""
        waits.wait_until(
            lambda _: [t.lifecycle for t in self.tasks("reported_figures")[-1:]] == ["SUCCEEDED"],
            timeout=240,
            what="the reports of the list",
        )
        reading = self.tasks("reported_figures")[-1]
        (kept,) = self.host.session.task_control_registry.work_items(reading.task_id)[0].evidence
        read = strategy_documents.read(self.host.session.workspace, kept.content_hash)
        listed = workspace_manifest(MarketDataRepository(self.host.session.workspace)).listings
        return dict(read) | {"listed": {one.symbol for one in listed}}

    def updates(self) -> list[Any]:
        """The dated updates' Tasks, in order."""
        return self.tasks(UPDATE)

    def tasks(self, kind: str) -> list[Any]:
        """The workspace's Tasks of a kind, in order."""
        tasks = self.host.session.task_control_registry.tasks()
        return [task for task in tasks if task.task_kind == kind]

    def years_come_in(self) -> dict[str, Any]:
        """What the Host does by itself after the first positions: the years behind them, then
        the example's judgement."""
        ended = {"SUCCEEDED", "BLOCKED", "RECOVERY_REQUIRED"}
        waits.wait_until(
            lambda _: any(task.lifecycle in ended for task in self.tasks("strategy_judge")),
            timeout=240,
            what="the example's judgement",
        )
        return {
            kind: [
                dict(self.host.operations.status(task.task_id, wait_seconds=0.0))
                for task in self.tasks(kind)
            ]
            for kind in ("years_behind", "strategy_judge")
        }

    def strategies(self) -> dict[str, Any]:
        """The Strategies page as it reads now."""
        _code, page = _Service(self.host, self.root).request("/api/workbench/strategies")
        return dict(page)

    def next_day(self, day: int, ends: str = "SUCCEEDED") -> dict[str, Any]:
        """What the Host makes by itself on that evening of August: the positions, or how its
        day stopped."""
        made = [*(task.lifecycle for task in self.updates()), ends]
        self.machine.set(datetime(2026, 8, day, 23, tzinfo=UTC))
        self.host.operations.automation.wake.event.set()  # as its timer does once data is ready
        waits.wait_until(
            lambda _: [task.lifecycle for task in self.updates()] == made,
            timeout=240,
            what=f"the update of August {day}",
        )
        if ends != "SUCCEEDED":
            stopped = self.updates()[-1].task_id
            waits.wait_until(  # its command returns a moment after its Task has ended
                lambda _: self.host.operations.status(stopped)["lifecycle"] == ends,
                timeout=60,
                what=f"the stop of August {day}",
            )
            return dict(self.host.operations.status(stopped))
        return self.positions(self.updates()[-1])

    def publishes_by_itself(self, day: date) -> tuple[Any, Any, str]:
        """The list the Host publishes by itself once that evening's day has ended: what its
        record says, its transition and where the workspace stands after it."""
        update = self.host.operations.data_update
        waits.wait_until(
            lambda _: (
                [one for one in update._registry().index_taken(day) if one.session == day]
                and self.tasks(update.task_kind)[-1].lifecycle == "SUCCEEDED"
            ),
            timeout=240,
            what=f"the list of {day}",
        )
        taken = update._registry().index_taken(day)[0]
        market = MarketDataRepository(self.host.session.workspace)
        inputs = self.send({"operation": "DATA_UPDATE_READBACK"})["inputs"]
        return taken, market.manifest_transition(taken.transition_id), inputs["readiness_status"]

    def told(self, day: dict[str, Any]) -> dict[str, Any]:
        """What the delivery of a day's positions says of the index."""
        subject = {**day["review_selector"], "operation": "EXPERIMENT_DELIVERY_EXPORT"}
        delivered = self.send(subject)
        (change,) = delivered["index_changes"]
        return dict(change)

    def positions(self, update: Any) -> dict[str, Any]:
        read = {"operation": "RESEARCH_UPDATE_READBACK", "task_id": str(update.task_id)}
        return self.send(read)


@pytest.fixture(scope="module")
def journey(tmp_path_factory: pytest.TempPathFactory) -> SimpleNamespace:
    """What one first use and the day after it left behind."""
    with (
        ConfigMonkeyPatch.context() as patch,
        native_host_scope(BUILTIN_NATIVE_HOSTS),
        review_store(tmp_path_factory.mktemp("review-store")),
    ):
        agent = _Agent(tmp_path_factory.mktemp("first-use"), patch)
        try:
            seen = SimpleNamespace(opened=agent.first_use())
            assert seen.opened.get("status") == "PERSON_DECISION", seen.opened
            seen.page = agent.strategies()
            for question in seen.opened["first_use"]["ask_now"]:
                agent.says_yes(question)
            seen.reviewed, seen.handed = agent.review(agent.go_on(seen.opened))
            [first] = agent.updates()
            seen.years = agent.years_come_in()
            agent.reports_come_in()
            seen.again = agent.first_use()
            seen.closed = agent.convene(first.task_id)
            seen.report = agent.send(seen.closed["next_requests"]["report"])
            seen.goal = agent.submits(seen.report)
            seen.first = agent.positions(first)
            [most, *_] = seen.first["date_risk"]["top_contributors"]
            gone = ({most["listing_id"]}, None)
            seen.bare = [_without_sectors(patch, agent, first, one) for one in gone]
            automation = agent.host.operations.automation
            seen.schedule = automation.settings()
            seen.judged = agent.strategies()
            seen.asked, seen.commands = Counter(agent.asked), list(agent.commands)
            seen.tasks = Counter(
                task.task_kind for task in agent.host.session.task_control_registry.tasks()
            )
            seen.study = agent.send({"operation": "EXPERIMENT_CONTROLS"})
            seen.prepared = agent.send({"operation": "WORKSPACE_PREPARE_READBACK"})
            agent.edits_the_file()
            deploys = {"operation": "STRATEGY_DEPLOY", "strategy_name": EXAMPLE}
            seen.changed = [agent.send(deploys)["failure_code"]]
            agent.run("strategy", "check", EXAMPLE)
            seen.changed.append(agent.send(deploys)["failure_code"])
            agent.asked.clear()
            agent.holds = True  # from here on the reports are being read whenever they can be
            seen.second = agent.next_day(3)
            seen.asked_after = Counter(agent.asked)
            seen.log = agent.send({"operation": "RESEARCH_HISTORY"})["entries"]
            seen.stopped = agent.next_day(4, "BLOCKED")
            seen.stopped_day = agent.positions(agent.updates()[-1])
            seen.change = agent.takes_the_new_list()
            seen.third = agent.next_day(5)
            store = MarketDataRepository(agent.host.session.workspace)
            now, moment = workspace_manifest(store), datetime(2026, 8, 4, tzinfo=UTC)
            then = manifest_at(store, now, world_reads.cutoff(moment))
            seen.lists = [{one.symbol for one in lists.listings} for lists in (then, now)]
            agent.asked.clear()
            seen.swapping = [agent.next_day(day) for day in (6, 7, 10)]
            seen.asked_of_the_index = Counter(agent.asked)
            seen.said = [agent.told(day) for day in seen.swapping]
            seen.in_two = agent.publishes_by_itself(nasdaq_100.IN_TWO)
            agent.holds = False
            seen.made_way, seen.reports = Counter(agent.made_way), agent.reports_come_in()
        finally:
            if agent.host is not None:
                agent.host.stop()
    return seen


def _without_sectors(patch: Any, agent: Any, task: Any, gone: set[str] | None) -> dict[str, Any]:
    """The day's risk where no sector is held of the `gone`, or of any company."""
    at = company_sectors.at

    def fewer(*of: Any) -> Any:
        return {
            us: one._replace(
                current={k: v for k, v in one.current.items() if gone is not None and k not in gone}
            )
            for us, one in at(*of).items()
        }

    with patch.context() as without:
        without.setattr(company_sectors, "at", fewer)
        risk: dict[str, Any] = agent.positions(task)["date_risk"]
    return risk


@pytest.mark.proves("product_host.a_first_use_on_the_nasdaq_100_ends_in_reviewed_positions")
def test_one_sentence_ends_in_reviewed_positions(
    journey: SimpleNamespace, record_property: Any
) -> None:
    """One sentence, one question and the goal is complete: the example starts from cash, every
    holding is read, the committee closes and the report is written."""
    steps = [step["step"] for step in journey.opened["first_use"]["steps"]]
    assert [question["kind"] for question in journey.opened["first_use"]["ask_now"]] == [
        "network.daily_updates"
    ]
    offered = turned(journey.opened, Door())  # as the server gives that answer: by calls alone
    replies = offered["first_use"]["next_requests"]
    assert [*replies][:2] == ["relay_yes", "relay_no"]
    assert replies["relay_yes"]["to_give"] == {
        "person_confirmation": "the person, in their own words"
    }
    assert "mcp_tool" in offered["next_requests"]["run"] and not offered.get("next_templates")
    assert steps[-3:] == ["start", "start_task", "dated_update"]
    assert journey.tasks == {
        "workspace_preparation": 1,
        "strategy_activation": 1,
        UPDATE: 1,
        "evidence_install": 1,
        "alternative_evidence.document_intelligence": 3,
        "chief_risk_officer.portfolio_review": 1,
        "years_behind": 1,
        "strategy_judge": 1,
        "reported_figures": 1,
    }
    held = {row["name"] for row in journey.first["position_rows"]}
    assert held == {one.symbol for one in nasdaq_100.LISTINGS} - {nasdaq_100.NEWEST}
    assert (journey.reviewed["status"], journey.handed) == ("ENDED", [2, 1])
    assert (journey.closed["stage"], journey.closed["verdict"]["outcome"]) == ("CLOSED", "PROCEED")
    assert journey.report["status"] == "RESEARCH_DELIVERY_EXPORTED"
    assert journey.goal["state"] == "COMPLETE"
    for name, value in {
        "steps": len(steps),
        "commands": len(journey.commands),
        "requests": sum(journey.asked.values()),
        "tasks": sum(journey.tasks.values()),
        "agent_bundles": sum(journey.handed) + len(committee.ROLES[1:]),
        "seats": len(committee.ROLES),
    }.items():
        record_property(name, value)


@pytest.mark.proves("product_host.a_first_use_on_the_nasdaq_100_ends_in_reviewed_positions")
def test_a_first_use_taken_up_again_goes_on_where_it_stands(journey: SimpleNamespace) -> None:
    """The same command after the review offers the committee, and starts nothing anew."""
    assert journey.again["status"] == "ENDED"
    assert "committee" in journey.again["next_requests"]
    assert journey.asked["STRATEGY_DEPLOY"] == journey.asked["WORKSPACE_PREPARE_CONFIRM"] == 1


@pytest.mark.proves("product_host.a_first_use_on_the_nasdaq_100_ends_in_reviewed_positions")
def test_its_strategy_says_it_is_not_judged_and_shows_no_return(journey: SimpleNamespace) -> None:
    """The Strategies page holds the one file at work, with no figure, no line and no day."""
    [card] = journey.page["strategies"]
    assert (card["state"], card["judged"]) == ("in_use", {"kind": "none", "from": "", "to": ""})
    assert not any(card[part] for part in ("opened", "spans", "monthly", "rolling", "basis"))
    assert card["periods"] == {"year": [], "month": []}


@pytest.mark.proves("product_host.the_years_behind_a_first_use_come_in_by_themselves")
def test_the_years_behind_come_in_and_the_example_is_judged(journey: SimpleNamespace) -> None:
    """One Task reads the years and one judges the example on each day's own members, with nobody
    asked."""
    [years], [judged] = journey.years["years_behind"], journey.years["strategy_judge"]
    assert years["lifecycle"] == judged["lifecycle"] == "SUCCEEDED", journey.years
    [card] = journey.judged["strategies"]
    assert card["judged"]["word"] and card["judged"]["from"] < "2021" < card["judged"]["to"]
    assert "survivorship bias" not in card["basis"] and card["opened"] and card["spans"]
    read = {row["name"]: row["value"] for row in card["read"]}
    assert float(read["Members' days with a price"].rstrip("%")) >= 85, read
    assert read["Held back from the test"].startswith("All prices after 2025"), read


@pytest.mark.proves("product_host.a_first_use_on_the_nasdaq_100_ends_in_reviewed_positions")
def test_the_risk_seat_reads_the_lists_own_prices(journey: SimpleNamespace) -> None:
    """The risk desk answers on the positions with no trained strategy installed; the companies
    younger than its window are held and stand outside what is covered."""
    risk, rows = journey.first["date_risk"], journey.first["position_rows"]
    assert risk["risk_status"] == "EVALUATED" and risk["volatility_annualized"] > 0
    assert "measured_on" not in risk, "the first-use example uses the workspace list"
    assert {row["weight"] for row in rows} == {"5.00%"}
    young = {nasdaq_100.YOUNG, nasdaq_100.GROWING}
    assert young <= {row["name"] for row in rows}
    assert risk["covered_weight"] == pytest.approx(1 - len(young) / len(rows))
    assert "without_a_sector" not in risk
    one, every = journey.bare
    assert len(one["without_a_sector"]) == 1
    assert len(every["without_a_sector"]) == len(rows) - len(young)
    for bare in (one, every):
        assert bare["risk_status"] == "EVALUATED" and bare["volatility_annualized"] > 0
        assert bare["covered_weight"] == risk["covered_weight"]


@pytest.mark.proves("product_host.a_first_use_on_the_nasdaq_100_runs_the_next_day_by_itself")
def test_the_next_day_is_made_with_nobody_there(journey: SimpleNamespace) -> None:
    """The one yes schedules the file, and the Host alone makes the day after."""
    assert journey.schedule.enabled and journey.schedule.approval.daily
    assert journey.schedule.approval.relayed["words"] == "Yes, every day."
    assert set(journey.asked_after) <= {
        "RESEARCH_UPDATE_PLAN",
        "RESEARCH_UPDATE_RUN",
        "RESEARCH_UPDATE_READBACK",
    }
    days = (journey.first, journey.second)
    assert [day["schedule"]["formation_session"] for day in days] == ["2026-07-31", "2026-08-03"]
    kinds = ("CONTINUOUS_UPDATE", "CRO_REVIEW")
    of_it = {(row["kind"], row["strategy_name"]) for row in journey.log if row["kind"] in kinds}
    assert of_it == {(kind, "The strongest twenty") for kind in kinds}, "each row says whose it is"


@pytest.mark.proves("product_host.a_first_use_on_the_nasdaq_100_runs_the_next_day_by_itself")
def test_a_company_that_leaves_the_index_is_sold_once_the_person_takes_the_new_list(
    journey: SimpleNamespace,
) -> None:
    """The day that finds the index changed stops with the names, the day and the words to say.
    After the person's yes the next day is made by itself: the two that left are sold, and the
    one that has now traded long enough is bought."""
    stopped = journey.stopped
    assert stopped["failure_code"] == "workspace_maintenance.manifest_update_consent_required"
    cause = stopped["failure_cause"]["detail"]
    assert cause.startswith("Left: NEB, NTE. Seen: 2026-08-04. Asked because: the page lists fewer")
    assert journey.stopped_day["detail"].startswith("The index changed its companies")
    assert (journey.change["additions"], journey.change["removals"]) == ([], ["NEB", "NTE"])
    then, now = journey.lists  # a judge that began before the change reads the list it began on
    assert then - now == {"NEB", "NTE"}
    assert journey.third["schedule"]["formation_session"] == "2026-08-05"
    held, kept = (
        {row["name"] for row in day["position_rows"]} for day in (journey.second, journey.third)
    )
    assert (kept - held, held - kept) == ({nasdaq_100.NEWEST}, nasdaq_100.LEFT)


@pytest.mark.proves("product_host.a_first_use_on_the_nasdaq_100_runs_the_next_day_by_itself")
def test_the_index_changes_itself_under_the_one_yes(journey: SimpleNamespace) -> None:
    """One company takes another's place in the index and nobody is asked: a day waits, the next
    takes the change under the person's yes, and the one after sells what left, by name."""
    assert journey.schedule.approval.covers_index_changes
    assert "DATA_CHANGE_CONFIRM" not in journey.asked_of_the_index
    before, waited, taken, applied = (
        {row["name"] for row in day["position_rows"]} for day in (journey.third, *journey.swapping)
    )
    joined, left = nasdaq_100.JOINED.symbol, nasdaq_100.OUT
    assert waited == taken == before
    assert (applied - before, before - applied) == ({joined}, {left})
    read = ["2026-08-06", "2026-08-07"]
    assert [(said["state"], said["read_on"], said["sold"]) for said in journey.said] == [
        *(("WAITS", read[:1], []), ("TAKEN", read, []), ("APPLIED", read, [left])),
    ]
    for said in journey.said:
        assert (set(said["joined"]), set(said["left"])) == ({joined}, {left})
    yes = journey.schedule.approval.recorded_at.isoformat()
    assert {said["yes_at"] for said in journey.said[1:]} == {yes}
    # A company that only enters a second index is nobody's question: published that same evening.
    entered, transition, stands = journey.in_two
    assert (entered.joined, entered.left, entered.under.yes_at) == ((), (), None)
    assert transition.lifecycle == "SOURCE_CHANGED_ACTIVE_SET_UNCHANGED"
    assert (transition.approved_by["by"], stands) == ("RULE", "RESEARCH_READY")


@pytest.mark.proves("product_host.a_first_use_on_the_nasdaq_100_runs_the_next_day_by_itself")
def test_the_reports_read_behind_make_way_and_go_on_over_the_new_list(
    journey: SimpleNamespace,
) -> None:
    """The person's yes to the new list, the Host's own list and each day's update were all asked
    for while the Host was inside a company's reports: each was admitted, and went first."""
    assert journey.made_way["workspace_data_update"] >= 2, journey.made_way
    assert journey.made_way[UPDATE] >= 1, journey.made_way
    assert journey.reports["through"] == nasdaq_100.IN_TWO.isoformat()
    assert journey.reports["unreadable"] == journey.reports["not_filers"] == []
    assert journey.reports["companies"] == len(journey.reports["listed"])
    assert nasdaq_100.JOINED.symbol in journey.reports["listed"]


@pytest.mark.proves("product_host.a_first_use_on_the_nasdaq_100_runs_the_next_day_by_itself")
def test_a_changed_file_runs_only_once_it_is_judged(journey: SimpleNamespace) -> None:
    """The person changes their copy before its first scheduled day: the bytes that started go
    on running, and the changed ones are checked and judged before they may take their place."""
    unchecked, unjudged = journey.changed
    assert unchecked == "strategy_file.not_checked"
    assert unjudged.partition(":")[0] == "strategy_deploy.not_judged"
    days = (journey.first, journey.second, journey.third)
    assert len({day["publication"]["checkpoint_hash"] for day in days}) == 1


@pytest.mark.proves("product_host.a_first_use_on_the_nasdaq_100_ends_in_reviewed_positions")
def test_a_study_on_the_small_list_is_refused_by_name(journey: SimpleNamespace) -> None:
    """A study measures a company against its sector, and this list's sectors are too small. The
    ways on are ready to run: first the same question of the whole list, as its command shows it,
    then what a study needs, then a strategy's file."""
    assert journey.study["failure_code"] == "research_authoring.list_too_small"
    prepared_offers = journey.prepared["next_requests"].values()
    assert not {offer["operation"] for offer in prepared_offers} & {
        "EXPERIMENT_CONTROLS",
        "RESEARCH_STRATEGY_CONTROLS",
    }
    (table,) = journey.study["next_requests"].values()
    shown = runtime_json(REQUESTS_RESOURCE)["commands"]["analyze table"]["example"]["fields"]
    assert table == {"operation": "ANALYZE_TABLE", **shown}
    ways = journey.study["next_commands"]
    assert list(ways) == ["new", "check"]
    assert ways["new"].endswith("strategy new question-1 --like strongest-twenty")
    assert ways["check"].endswith("strategy check question-1")
    said = journey.study["detail"]
    order = [said.index(way) for way in ("`table`", "--list large", "strategy judge")]
    assert order == sorted(order)
