"""Everything done in a workspace read in one list and by its id."""

from __future__ import annotations

import html
import json
import re
import shutil
import threading
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple, cast
from uuid import UUID
from weakref import ref

import pytest

from alphalattice.capabilities.domain_contracts.telemetry_names import SPAN_PRODUCT_OPERATION
from alphalattice.capabilities.validation.chance import bar
from alphalattice.control.product_host.composition import record_operations as record
from alphalattice.control.product_host.composition import strategy_documents, strategy_scorecards
from alphalattice.control.product_host.composition import strategy_judge_task as judging
from alphalattice.control.product_host.composition.goal_ends import GoalEnds
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    publish_research_workspace_manifest,
)
from alphalattice.control.product_host.goals import standing
from alphalattice.control.product_host.publication.goals import (
    GoalStore,
    session_work_declaration,
)
from alphalattice.control.task_control.authored_file import keep
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.control.task_control.model_authoring import START
from alphalattice.control.task_control.model_file import MODEL, read_model
from alphalattice.control.task_control.strategy_authoring import STARTS
from alphalattice.control.task_control.strategy_file import STRATEGY, read_strategy
from alphalattice.control.workspace_runtime.content_store import verified_array_read_scope
from alphalattice.control.workspace_runtime.verified_facts import VerifiedRun, verified_file_scope
from alphalattice.foundation.data_layer import (
    directions,
    experiences,
    history,
    history_file_results,
)
from alphalattice.foundation.data_layer import history_file_tries as tries
from alphalattice.foundation.data_layer.history_entries import Done
from alphalattice.foundation.data_layer.history_file_results import (
    SESSIONS,
    ScoresResult,
    measures_of,
    record_failure,
    record_result,
)
from alphalattice.foundation.data_layer.history_forward_record import record_book, record_review
from alphalattice.foundation.data_layer.history_work_facts import conclude, open_work
from alphalattice.foundation.data_layer.log import HostLog, replay, uuid7
from alphalattice.foundation.data_layer.project import differences
from alphalattice.interface.local_application import goal_history
from alphalattice.interface.local_application.cli_contract import REQUEST_LANGUAGE
from alphalattice.interface.local_application.client import report_page
from alphalattice.interface.local_application.experiment_report import render_goal
from alphalattice.interface.local_application.goals import (
    Goal,
    GoalCompletion,
    GoalDeclaration,
    GoalDirection,
    GoalReference,
    GoalSession,
    GoalSubmission,
)
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.person_report import Language
from alphalattice.interface.local_application.process_page import ProcessPage
from alphalattice.interface.local_application.record_report import (
    STAYS,
    entry_word,
    step_word,
    why_said,
)
from alphalattice.interface.local_application.review_page import verdict_words
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import Lead, Word, word
from alphalattice.kernel.identity import blake3_from_filename
from tests._support.history_fixtures import FILE_ENTRY
from tests._support.history_fixtures import recording_history as recording_history
from tests.integration.data_layer.test_experiences import REQUESTED
from tests.integration.data_layer.test_history_file_results import AGENT, RESULT

TEST_SOURCE = "src/alphalattice/control/product_host/composition/record_operations.py"

KEY = "sk-" + "a" * 24
NOW = datetime(2026, 12, 24, 15, tzinfo=UTC)
DAY = "portfolio_public_watermark_advancement"
BOOK_DAY = "portfolio_decision_update"
SAID = GoalSubmission.model_validate(
    {
        "outcome": "PARTLY_ACHIEVED",
        "summary": "Calm names led, but not by more than luck.",
        "criteria": [
            {"criterion_id": "answer", "answer": "MET"},
            {"criterion_id": "costs", "answer": "NOT_ASSESSED", "note": "Costs were not varied."},
        ],
        "findings": [{"finding_id": "calm", "text": "Calm names fell less."}],
        "problems": [{"problem_id": "short", "text": "Two years are few."}],
        "follow_ups": ["Try it over nine years."],
    }
)

SCORECARD: dict[str, Any] = {
    "in_words": ["It earned 9.0% a year.", "Its lead is 30.0 points a year.", "It fell 21%."]
}
"""What a judged file's scorecard says today, as `test_strategy_judge_task` proves of a real one."""
FAULT = {"what": "It ran out of time.", "change": "Read less each day."}
"""What it says of a file its own fault stopped."""
SELECTOR = {
    "update_publication_hash": "blake3:" + "c" * 64,
    "position_basis": "CONDITIONAL_ESTIMATE",
}
TODAY: dict[str, Any] = {
    "status": "TODAY",
    "review": "DELIVERED",
    "reviewed": {"publication": "blake3:" + "d" * 64},
    "verdict": {"words": "The committee passed it", "tone": "good"},
    "notices": ["The review was made after the open."],
    "counts": {"held": 20, "opened": 3, "exited": 2},
    "top": {"count": 10, "now": "61.0%", "before": "60.2%"},
}
"""What a delivered day says first, as `test_portfolio_operations_views` proves of a real one."""

ENDED: dict[str, Any] = {
    "state": "COMPLETE",
    "submission": SAID,
    "completion": GoalCompletion(
        checked_at=NOW, sessions=(GoalSession(vendor="codex", session_id="s1"),), request_count=3
    ),
}


class Bench(NamedTuple):
    """A workspace made without a Host: its history, its goals and what each work is called."""

    log: HostLog
    workspace: str
    host: Any
    keys: dict[str, str]

    def goal(
        self,
        title: str,
        kind: str = "RESEARCH",
        beside: goal_history.Opening | None = None,
        declared: dict[str, Any] | None = None,
        **ended: Any,
    ) -> str:
        """A goal of this title, opened as `declared` where that is given, and ended when `ended`
        says how."""
        declaration = GoalDeclaration.model_validate(
            declared
            or {
                "title": title,
                "objective": f"What of {title}?",
                "kind": kind,
                "criteria": [
                    {"criterion_id": "answer", "text": "Answer it."},
                    {"criterion_id": "costs", "text": "Vary the costs."},
                ],
            }
        )
        values = {
            "goal_id": UUID(uuid7()),
            "workspace_id": self.workspace,
            "revision": 1,
            "recorded_at": NOW,
            "intent_registered_at": NOW,
            "submitted_by": "claude",
            "change_reason": "Opened.",
            "declaration": declaration,
        }
        goal = self.host.goals.store.publish(Goal.seal(**values), None)
        goal_history.opened(goal, "claude", {} if beside is None else beside.given())
        if ended:  # published alone, as an earlier release left an end
            values |= {"revision": 2, "parent_hash": goal.goal_hash} | ended
            self.host.goals.store.publish(Goal.seal(**values), goal.goal_hash)
        self.keys[title] = str(goal.goal_id)
        return str(goal.goal_id)

    def task(
        self,
        kind: str,
        lifecycle: str,
        failure: str | None = None,
        *,
        session: str = "2026-12-24",
        study: str | None = None,
        document: dict[str, Any] | None = None,
        **parent: str,
    ) -> str:
        """A Task of this kind as it stands; a day's decides this session, a study's runs this
        program as its document asks."""
        asked = {name: value for name, value in REQUESTED.items() if name != "goal_id"}
        named, task_id = asked | {"type": kind} | parent, uuid7()
        self.log.record(
            "task.requested", ("task", task_id), named, version=2, workspace=self.workspace
        )
        plan: dict[str, Any] = {
            "package_id": "calm-book",
            "decision_sessions": ["2026-12-01", session],
        }
        if kind == BOOK_DAY:
            plan = {"strategy_package_id": "calm-book", "observed_through": session}
        if study is not None:
            plan = {"program": {"kind": study}, "document": document or {}}
        saved = {"failure_code": failure, "input": {"payload": {"plan": plan}}}
        for moved in dict.fromkeys(("RUNNING", lifecycle)):
            self.log.record(
                "task.saved",
                ("task", task_id),
                {"lifecycle": moved, "updated_at": REQUESTED["admitted_at"]},
                text=json.dumps(saved),
                workspace=self.workspace,
            )
        return task_id

    def file(
        self,
        name: str,
        goal: str | None,
        lead: float | None,
        scorecard: str = RESULT.scorecard,
        model: ScoresResult | None = None,
    ) -> str:
        """A strategy file judged to this lead, or stopped by its own fault; or a `model`'s."""
        entry = replace(FILE_ENTRY, file=f"blake3:{name}", label=name, goal=goal)
        if model is not None:
            entry = replace(entry, kind="model", costs={})
        trial = tries.enter(self.log, self.workspace, entry, actor=AGENT).trial_id
        under = {"judge": entry.judge, "costs": entry.costs}
        tries.start(self.log, self.workspace, trial, entry.file, **under, actor=AGENT)
        if lead is None:
            fault, card = tries.FileFault.OVER_TIME, "blake3:" + "b" * 64
            record_failure(self.log, self.workspace, trial, fault, card, actor=AGENT)
        else:
            judged = replace(RESULT, lead=lead, sessions=1008, scorecard=scorecard)
            result = model or judged
            record_result(self.log, self.workspace, trial, result, actor=AGENT)
        self.keys[name] = trial
        return trial


@pytest.fixture
def bench(recording_history: str, tmp_path: Path) -> Iterator[Bench]:
    """An empty workspace whose history records, and whose days' reviews quote no filing."""
    opened = history.opened_log()
    assert opened is not None
    store = GoalStore(tmp_path / "artifacts", opened[1])
    publish_research_workspace_manifest(
        tmp_path, ResearchWorkspaceManifest.research_only(recording_history)
    )

    def read(request: Any, _caller: str) -> dict[str, Any]:
        """The owner's own page of a day's delivery."""
        if request.operation == "EXPERIMENT_DELIVERY_EXPORT":
            return {"html": f"<p>The day's page, reviewed as {request.review_publication_hash}</p>"}
        raise AssertionError(request.operation)

    def exported(goal: Goal, _caller: str, *, entry: dict[str, Any]) -> dict[str, Any]:
        """A goal's page around the entry it is given, as `GoalApplication` draws it."""
        page = {"goal": goal.model_dump(mode="json"), "entry": entry, "claim": "Checked."}
        page |= {"references": [], "gaps": [], "open_choices": []}
        return {"html": render_goal(page, workspace=tmp_path)}

    def recorded(goal: Goal) -> dict[str, Any]:
        """What the product kept of the conversations of a goal: three steps of an ended one's."""
        done = goal.completion
        kept = () if done is None else tuple(one.model_dump() for one in done.sessions)
        return {"sessions": kept, "message_count": 3 * len(kept)}

    host = SimpleNamespace(
        goals=SimpleNamespace(store=store, read=read, exported=exported, record=recorded),
        goal_ends=GoalEnds(store),
        # `test_strategy_set` reads a real one
        set_task=SimpleNamespace(tables=lambda *_: [], judging=dict),
        judge_task=SimpleNamespace(
            under_way=lambda *_: None,  # no Task judges a try here
            answer=lambda _trial, standing, **_: (
                SCORECARD | ({"failed": FAULT} if standing.lead is None else {})
            ),
        ),
        review_page=lambda _publication, _language: {"filings": {}},
        today=lambda _day, _language, update: (
            TODAY | {"selector": SELECTOR | {"update_task_id": update}}
        ),
        workspace_session=SimpleNamespace(workspace=tmp_path),
        review=None,
    )
    yield Bench(opened[0], opened[1], host, {})


@pytest.fixture
def worked(bench: Bench) -> Bench:
    """One of each: a first use, a research of three files that was reviewed, a loose file, a day,
    a dropped goal, a stopped one and one whose record is damaged."""
    first = bench.goal("First use", "FIRST_USE", **ENDED)
    bench.task(DAY, "SUCCEEDED", goal_id=first)
    calm = bench.goal("Calm names", **ENDED)
    for name, lead in (("calm", 0.2), ("calmer", 0.001), ("broken", None)):
        bench.file(name, calm, lead)
    note = experiences.note_text("Calm pays", "Three files", "Luck", ["Two years are few."])
    history.record_review("goal", calm, "failure", note, "claude", None)
    bench.file("loose", None, 0.3)
    bench.keys["day"] = bench.task(DAY, "SUCCEEDED")
    bench.goal("Dropped", state="ABANDONED", change_reason="The list was the wrong one.")
    stuck = bench.goal("Stuck")
    bench.task("research_experiment", "BLOCKED", "task_control.stage_raised", goal_id=stuck)
    bench.goal("Damaged")
    damaged(bench, "Damaged")
    bench.host.goal_ends.read()
    return bench


def listed(bench: Bench, **asked: Any) -> dict[str, dict[str, Any]]:
    """The list's rows by what each work is called."""
    called = {key: name for name, key in bench.keys.items()}
    answer: Any = record.listing(bench.host, **asked)
    return {called[row["id"]]: row for row in answer["entries"]}


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
def test_the_list_says_each_work_in_its_own_words(worked: Bench) -> None:
    """Each kind says what was asked, what it came to and how it stands, from the ledger alone, and
    what nobody wrote is null."""
    worked.host.goals = None  # no goal's own record is opened for the list
    rows = listed(worked)

    stands = {name: (row["kind"], row["state"], row["conclusion"]) for name, row in rows.items()}
    assert stands == {
        "First use": ("day", "finished", SAID.summary),
        "Calm names": ("research", "finished", SAID.summary),
        "loose": ("backtest", "finished", "cannot be told on this list"),
        "day": ("day", "finished", None),
        "Dropped": ("research", "dropped", None),
        "Stuck": ("research", "stopped", None),
        "Damaged": ("research", "unreadable", None),
    }
    calm, day = rows["Calm names"], rows["day"]
    assert (calm["asked"], calm["lesson"]) == ("What of Calm names?", "Two years are few.")
    assert (calm["tries"], calm["passed"], calm["word"]) == (3, 0, "untold")
    assert (calm["outcome"], calm["finished_at"]) == ("PARTLY_ACHIEVED", NOW.isoformat())
    assert (day["title"], day["conclusion_in_report"]) == ("calm-book · 2026-12-28", True)
    assert rows["Dropped"]["reason"] == "The list was the wrong one."
    assert rows["Stuck"]["reason_code"] == "task_control.stage_raised"
    assert rows["Damaged"]["title"] == "Damaged" and rows["Damaged"]["reason_code"]
    assert {row["lesson"] for name, row in rows.items() if name != "Calm names"} == {None}


def screened(horizon: int, *asked: tuple[str, float]) -> dict[str, Any]:
    """The readback of a factor study asked about these factors, each with its t value, beside
    others up to 53; none of them passed."""
    others = ((f"f{at:02d}", 0.1) for at in range(53 - len(asked)))
    items = [
        {
            "factor_id": factor,
            "classification": "DIRECTIONAL_NOT_CONFIRMED",
            "mean_oriented_rank_ic": 0.01,
            "rank_ic_hac_t_stat": t,
            "rank_ic_raw_p_value": 0.4,
            "rank_ic_by_q_value": 1.0,
            "mean_oriented_simple_spread": 0.001,
            "simple_spread_hac_t_stat": 0.5,
            "rank_ic_positive_hit_rate": 0.5,
            "fold_evidence": [],
        }
        for factor, t in (*asked, *others)
    ]
    named = [factor for factor, _ in asked]
    split = {
        "windows": [{"fold_index": 0, "validation_sessions": ["2020-01-29", "2025-01-31"]}],
        "sealed_holdout": {"first_session": "2025-12-22"},
    }
    return {
        "document": {"factor": {"factor_ids": named, "prediction_horizon_sessions": horizon}},
        "timing": {"temporal_scope": {}},
        "result": {
            "program": {"evidence_policy": {"fdr_alpha": 0.05}},
            "walk_forward_plan": {"formal_split": split},
            "redundancy_structure": {"clusters": []},
            "evidence_report": {"hypothesis_count": len(items), "items": items},
        },
    }


INTERNAL = "The 2026-12-24 daily update ran to success (update task 01a2ae29, seven of seven)."
"""What an agent closed a session's own work with: its own words, which no person reads."""
MOMENTUM, HALF_YEAR, REVERSAL = "mom_252_21", "mom_126_21", "rev_21"
FACTORS = "factor.screening-development"
BY_ITSELF: dict[str, tuple[str, list[dict[str, Any]], bool, tuple[Any, ...] | None]] = {
    "four factor tests": (
        "EXPERIMENT_PLAN",
        [
            screened(21, (MOMENTUM, -0.47)),
            screened(1, (MOMENTUM, 2.29)),
            screened(21, (HALF_YEAR, -0.47)),
            screened(21, (HALF_YEAR, -0.47)),
        ],
        False,
        (
            "factor",
            "Factor test of Momentum (1 year), 1 and 21 days \u00b7 Factor test of Momentum"
            " (6 months), 21 days",
            "Momentum (1 year), next 21 trading days; Momentum (1 year), next trading day; "
            "Momentum (6 months), next 21 trading days",
            "Next 21 trading days: 0 of 53 factors passed; Momentum (1 year): failed, t \u22120.47."
            " Next trading day: 0 of 53 factors passed; Momentum (1 year): failed, t 2.29."
            " Next 21 trading days: 0 of 53 factors passed; Momentum (6 months): failed,"
            " t \u22120.47.",
        ),
    ),
    "one factor test": (
        "EXPERIMENT_PLAN",
        [screened(21, (REVERSAL, 0.84), (MOMENTUM, -0.47))],
        True,
        (
            "factor",
            "Factor test, 21 days",
            "2 factors, next 21 trading days",
            "0 of 53 factors passed; best of the 2 asked, Reversal (1 month): failed, t 0.84.",
        ),
    ),
    "a look at the evidence": ("EVIDENCE_PREVIEW", [], False, None),
    "a day asked for": ("RESEARCH_UPDATE_PLAN", [], True, None),
    "a day asked for and reviewed": ("RESEARCH_UPDATE_PLAN", [], True, None),
}
"""What five sessions of a real workspace did before they had a question of a person's: the request
each began with, the factor studies it finished, whether its agent closed it, and the row it is."""


@pytest.fixture
def by_themselves(bench: Bench) -> Bench:
    """Those five, beside the day another goal ran and a person's own question."""
    bodies: dict[str, dict[str, Any]] = {}
    for name, (operation, studied, closed, _) in BY_ITSELF.items():
        declared = session_work_declaration(operation, "claude-code")
        ended = ENDED | {"submission": SAID.model_copy(update={"summary": INTERNAL})}
        goal = bench.goal(name, declared=declared, **(ended if closed else {}))
        for body in studied:
            task = bench.task(
                "research_experiment",
                "SUCCEEDED",
                study=FACTORS,
                document=body["document"],
                goal_id=goal,
            )
            bodies[task] = body
        if name.endswith("reviewed"):
            bench.task("chief_risk_officer.portfolio_review", "SUCCEEDED", goal_id=goal)
        if name in {"one factor test", "a day asked for"}:
            note = experiences.note_text("A claim", "A test", INTERNAL, ["One month is short."])
            history.record_review("goal", goal, "failure", note, "claude", None)
    bench.keys["the day"] = bench.task(DAY, "SUCCEEDED")
    bench.goal("Calm names", **ENDED)
    bench.host.goal_ends.read()
    bench.host.goals.clock = lambda: datetime.now(UTC)
    bench.host.experiments = SimpleNamespace(readback=lambda task: bodies[str(task)])
    return bench


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
def test_what_a_session_did_by_itself_is_listed_by_what_it_finished(by_themselves: Bench) -> None:
    """Nobody asked for it by a question, so it says what was done and what came, never its command
    nor what its agent closed it with; one that finished nothing of its own is in no list, no count
    and no search. The day it asked for stands once, as itself."""
    rows = listed(by_themselves)
    held = {name: row for name, (*_, row) in BY_ITSELF.items() if row is not None}

    assert rows.keys() == {*held, "the day", "Calm names"}
    said = ("kind", "title", "asked", "conclusion")
    assert {name: tuple(rows[name][one] for one in said) for name in held} == held
    assert {name: (rows[name]["outcome"], rows[name]["lesson"]) for name in held} == {
        "four factor tests": (None, None),
        "one factor test": (None, "One month is short."),
    }
    whole: Any = record.listing(by_themselves.host)
    assert (whole["total"], whole["counts"]) == (
        4,
        {"research": 1, "backtest": 0, "factor": 2, "day": 1},
    )
    paged: Any = record.listing(by_themselves.host, limit=3)
    rest: Any = record.listing(by_themselves.host, limit=3, cursor=paged["next"])
    assert (len(paged["entries"]), len(rest["entries"]), rest["next"]) == (3, 1, None)
    for words, found in {
        "research-update": set(),
        "seven of seven": set(),
        "momentum": {"four factor tests"},
        "session work": set(),
    }.items():
        assert listed(by_themselves, words=words).keys() == found, words
    states: Any = record.read_workbench_record(by_themselves.host, {"states": ["1"]})
    assert sum(states["states"].values()) == 4
    done: Any = record.read_workbench_record(by_themselves.host, {"done": ["366"]})
    assert sum((Counter(day["counts"]) for day in done["days"]), Counter()) == {
        "day": 1,
        "research": 1,
        "factor": 5,
    }


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
def test_a_title_alone_is_the_one_the_list_has(
    by_themselves: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Of a page read without its words, whatever names the work: its question, its day, what was
    tested, its one file, or the idea of several, which is read for that work alone."""
    declared = session_work_declaration("STRATEGY_JUDGE", "codex")
    for name, files in {"one file": ["calm"], "several files": ["calmer", "calmest"]}.items():
        goal = by_themselves.goal(name, declared=declared, **ENDED)
        for file in files:
            by_themselves.file(file, goal, 0.1)
    by_themselves.host.goal_ends.read()
    log, host = by_themselves.log, by_themselves.host
    page = standing.works_held(log, by_themselves.workspace, told=False)
    assert not [one for one in page.entries if one.asked or one.came or one.note]
    assert {one.title for one in page.entries if not standing.of_the_host(one)} == {None}
    ideas, idea_of = [], record.idea_of

    def read(held: HostLog, goal: str, trial: str) -> str | None:
        ideas.append(goal)
        return idea_of(held, goal, trial)

    monkeypatch.setattr(record, "idea_of", read)
    alone = {one.subject: record.listed_title(host, log, page, one) for one in page.entries}
    whole: Any = record.listing(host)
    assert alone == {row["id"]: row["title"] for row in whole["entries"]}
    assert alone[by_themselves.keys["several files"]] == FILE_ENTRY.idea.rstrip(".")
    assert ideas == [by_themselves.keys["several files"]]


@pytest.mark.proves("composition.an_id_finds_its_work_whole")
@pytest.mark.parametrize("name", BY_ITSELF.keys(), ids=BY_ITSELF.keys())
def test_what_a_session_did_by_itself_is_found_by_its_id(
    by_themselves: Bench, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """Listed or not, and nothing of it reads as a person's question or its answer."""
    entry: Any = record.show(by_themselves.host, by_themselves.keys[name], faced=True)

    row = BY_ITSELF[name][-1]
    assert (entry["title"], entry["asked"], entry["conclusion"]) == (row or (None,) * 4)[1:]
    assert entry["session_work"] is True
    assert (entry["found"], entry["next"], entry["not_done"]) == ([], [], [])

    # nobody closes it: once its session has left it, it is finished, and its steps have all ended
    later = standing.wall_time_ns() + 1_000_000_000 * (standing.DEFAULT_IDLE_TIMEOUT_SECONDS + 60)
    monkeypatch.setattr(standing, "wall_time_ns", lambda: later)
    left: Any = record.show(by_themselves.host, by_themselves.keys[name], faced=True)
    took: Any = record.read_workbench_process(
        by_themselves.host, {"goal_id": [by_themselves.keys[name]]}
    )
    assert left["state"] == "finished"
    assert [
        one["state"] for one in took["steps"] if one["state"] != "done" or not one["ended"]
    ] == []


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
def test_a_factor_test_reads_in_the_readers_language(by_themselves: Bench) -> None:
    spoken = REQUEST_LANGUAGE.set("zh")
    try:
        row = listed(by_themselves)["one factor test"]
    finally:
        REQUEST_LANGUAGE.reset(spoken)

    assert (row["title"], row["asked"]) == (
        "\u56e0\u5b50\u68c0\u9a8c \u00b7 21 \u65e5",
        "2 \u4e2a\u56e0\u5b50\uff0c\u9884\u6d4b\u5176\u540e 21 \u4e2a\u4ea4\u6613\u65e5",
    )
    assert not re.search("[A-Za-su-z]", row["conclusion"]), row["conclusion"]


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
def test_a_factor_line_survives_its_experiment_reader(by_themselves: Bench) -> None:
    """The workspace reuses a finished Task's result without retaining the reader."""
    host = by_themselves.host
    readback = host.experiments.readback

    class Reader:
        def readback(self, task: UUID) -> dict[str, Any]:
            return readback(task)

    host.experiments = Reader()
    owner = ref(host.experiments)
    first = listed(by_themselves)["one factor test"]

    def unexpected_read(task: UUID) -> dict[str, Any]:
        pytest.fail(f"Reading a finished factor line again: {task}")

    host.experiments = SimpleNamespace(readback=unexpected_read)
    assert owner() is None
    assert listed(by_themselves)["one factor test"]["conclusion"] == first["conclusion"]


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
def test_a_day_or_a_file_under_a_sessions_own_work_stands_as_itself(bench: Bench) -> None:
    """The day by its strategy and session, whose report has its answer; a file by its name."""
    declared = session_work_declaration("RESEARCH_UPDATE_RUN", "codex")
    day = bench.goal("its own day", declared=declared, **ENDED)
    bench.task(DAY, "SUCCEEDED", goal_id=day)
    tried = bench.goal("its own file", declared=declared, **ENDED)
    bench.file("calm", tried, 0.2)
    again = bench.goal("a file of before", declared=declared)
    tries.join(bench.log, bench.workspace, bench.keys["calm"], again, actor=AGENT)
    broken = bench.goal("a broken file", declared=declared)
    bench.file("broken", broken, None)
    running = bench.goal("a study that runs", declared=declared)
    bench.task("research_experiment", "RUNNING", study=FACTORS, goal_id=running)

    rows = listed(bench)

    assert rows.keys() == {"its own day", "its own file", "a file of before"}
    own, file = rows["its own day"], rows["its own file"]
    assert (own["kind"], own["title"], own["asked"]) == ("day", "calm-book \u00b7 2026-12-28", None)
    assert (own["conclusion"], own["conclusion_in_report"]) == (None, True)
    needed = f"{100 * bar(2, 1008) * RESULT.error:.1f}"  # two files were ever tried here
    assert (file["title"], file["asked"]) == ("calm", FILE_ENTRY.idea)
    assert file["conclusion"] == f"Undetermined: 20.0 points a year ahead, needed {needed}."


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
@pytest.mark.parametrize(
    ("language", "came"),
    [
        ("en", "0 of 3 versions passed; best, twenty: 1.2 points a year ahead, needed {needed}."),
        (
            "zh",
            "3 \u4e2a\u7248\u672c\u4e2d 0 \u4e2a\u901a\u8fc7\uff1b"
            "\u6700\u597d\u7684\u662f twenty\uff1a\u6bcf\u5e74\u9886\u5148 1.2 "
            "\u4e2a\u767e\u5206\u70b9\uff0c\u9700\u8981 {needed}\u3002",
        ),
    ],
    ids=["en", "zh"],
)
def test_versions_a_session_tried_by_itself_go_by_their_idea(
    bench: Bench, language: Language, came: str
) -> None:
    """The first one's idea was written before its first day, so it names the work; what came is a
    sentence of the page's language, and the lesson is its review's. What its agent closed it with
    is the goal's alone, and the person's sentence stands in no row and no shared report."""
    declared = session_work_declaration("STRATEGY_JUDGE", "codex")
    ended = ENDED | {"submission": SAID.model_copy(update={"summary": INTERNAL})}
    asked = goal_history.Opening(sentence="少碰大盘股")
    goal = bench.goal("eight versions", declared=declared, beside=asked, **ended)
    for name, lead in {"baseline": 0.007, "twenty": 0.012, "fifty": -0.004}.items():
        bench.file(name, goal, lead)
    note = experiences.note_text("Nothing holds", "Three files", INTERNAL, ["Count the tries."])
    history.record_review("goal", goal, "inconclusive", note, "codex", None)
    spoken = REQUEST_LANGUAGE.set(language)
    try:
        row = listed(bench)["eight versions"]
        whole: Any = record.show(bench.host, goal, faced=True)
        shared: Any = record.show(bench.host, goal, export=True)
    finally:
        REQUEST_LANGUAGE.reset(spoken)

    assert whole["sentence"] == "少碰大盘股"
    assert "少碰大盘股" not in json.dumps([row, shared], ensure_ascii=False)
    said = came.format(needed=f"{100 * bar(3, 1008) * RESULT.error:.1f}")
    assert (row["title"], row["asked"]) == (FILE_ENTRY.idea.rstrip("."), None)
    assert row["conclusion"] == said
    assert (row["lesson"], row["outcome"]) == ("Count the tries.", None)
    assert [one["line"] for one in whole["taught"]] == ["Count the tries."]
    assert INTERNAL not in json.dumps(whole)


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
def test_a_test_whose_results_are_lost_keeps_its_place(by_themselves: Bench) -> None:
    def lost(_task: UUID) -> None:
        raise ValueError("research_experiment.evidence_missing")

    by_themselves.host.experiments = SimpleNamespace(readback=lost)
    row = listed(by_themselves)["one factor test"]

    assert (row["title"], row["asked"], row["conclusion"]) == ("Factor test, 21 days", None, None)


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
@pytest.mark.parametrize("kind", [DAY, BOOK_DAY], ids=["a-strategys", "a-saved-books"])
def test_every_day_is_named_by_its_strategy_and_its_session(
    bench: Bench, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A person speaks of a work by its name and the day its positions are for, one that stopped
    too: here the prices are Thursday's, Friday is a holiday, and the positions are Monday's."""
    names = {("calm-book", "en"): "Calm"}
    monkeypatch.setattr(record, "strategy_name", lambda *asked: names[asked])
    work = bench.task(kind, "BLOCKED", "data.truth_review_required")

    found: dict[str, Any] = record.show(bench.host, work)

    assert found["title"] == "Calm · 2026-12-28"
    for asked in ("calm 12-28", work[-8:]):
        by_name: Any = record.listing(bench.host, words=asked)
        assert [row["id"] for row in by_name["entries"]] == [work]
    asks = entry_word("go_on.doubt", "en", name=found["title"], id=work[-8:])
    assert found["stopped"]["go_on"] == asks


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
def test_a_first_use_is_a_day_of_its_strategy(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Until its update ran it stands under its title; its later review, a Task that names no
    strategy, leaves the day's names as they are, a goal's of another kind too."""
    first, other = bench.goal("First use", "FIRST_USE"), bench.goal("Bring it up to date")
    before = [(row["kind"], row["title"]) for row in listed(bench).values()]
    assert before == [("research", "Bring it up to date"), ("day", "First use")]
    for goal in (first, other):
        bench.task(DAY, "SUCCEEDED", goal_id=goal)
        bench.task("chief_risk_officer_portfolio_review", "SUCCEEDED", goal_id=goal)
    named = {name: f"blake3:{name}" for name in ("publication", "proposal", "chain")}
    opens, closes = (
        round(datetime(2026, 12, day, 14, 30, tzinfo=UTC).timestamp() * 1e6) for day in (28, 29)
    )
    moments = {"entry_open_us": opens, "holding_end_open_us": closes}
    formed = date(2026, 12, 24)
    record_book(bench.log, bench.workspace, **named, formation_session=formed, **moments)
    monkeypatch.setattr(record, "next_us_session", None)  # the log holds the day: no calendar

    rows = [*listed(bench).values(), cast(Any, record.show(bench.host, first))]

    day = ("day", "calm-book · 2026-12-28")
    assert [(row["kind"], row["title"]) for row in rows] == [day] * 3


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
@pytest.mark.parametrize(
    ("days", "members", "word"),
    [
        (1008, {"todays_members": False}, "passed"),
        (1008, {}, "untold"),
        (60, {}, "short"),
        (None, {}, "none"),
    ],
    ids=["long", "long-on-todays-members", "short", "lost"],
)
def test_a_try_of_before_is_judged_by_its_scorecards_days(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    days: int | None,
    members: dict[str, bool],
    word: str,
) -> None:
    """The log did not always keep how many days a file was judged on. A number that is missing is
    never one: with the scorecard lost as well there is no word."""
    kept = [one for one in measures_of(replace(RESULT, lead=0.2)) if one[0] != SESSIONS]
    monkeypatch.setattr(history_file_results, "measures_of", lambda _result: kept)
    scorecard = {"span": {"sessions": days} | members, "strategy": {"deepest_fall": -0.2}}
    digest = strategy_documents.publish(bench.host.workspace_session.workspace, scorecard)
    bench.file("calm", None, 0.2, scorecard=RESULT.scorecard if days is None else digest)

    row = listed(bench)["calm"]

    assert (row["word"], row["passed"]) == (word, int(word == "passed"))


WHOLE: dict[str, dict[str, Any]] = {
    "strategy": {
        "lead": {"yearly": 0.3, "error": RESULT.error},
        "strategy": {
            "yearly_return": 0.4,
            "deepest_fall": -0.21,
            "traded_a_year": 3.0,
            "costs_a_year": 0.003,
        },
        "held_list": {"yearly_return": 0.1, "deepest_fall": -0.3},
        "daily": {"sessions": [], "strategy": [], "list": []},
    },
    "model": {
        "kind": "model",
        "ahead": 21,
        "ranking": {"mean": 0.05, "error": 0.01, "sessions_together": 84},
        "first_names": {"names": 35, "above_the_rest": 0.004, "error": 0.002},
        "lately": {"sessions": 126, "mean": 0.011},
        "names_read": {"fewest": 430, "middle": 470, "most": 492},
        "days_left_out": {"too_few_names": 2, "no_order": 1},
        "daily": {
            "sessions": ["2025-12-04", "2025-12-05"],
            "ranking": [0.05, 0.05],
            "first_names": [0.01, 0.01],
        },
    },
}
"""A scorecard of each kind as its judge keeps it, on a list of today's members."""
SPAN = {
    "first": "2017-01-03",
    "last": "2025-12-05",
    "prices_through": "2025-12-23",
    "sessions": 2247,
}


@pytest.mark.proves("composition.an_id_finds_its_work_whole")
@pytest.mark.parametrize("kind", ["strategy", "model"])
@pytest.mark.parametrize("tongue", ["en", "zh"])
@pytest.mark.parametrize("export", [False, True], ids=["read", "report"])
def test_a_loose_file_says_that_its_list_cannot_tell_in_the_reports_words_from_one_opening(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, kind: str, tongue: str, export: bool
) -> None:
    """Its word, its days and its judge's whole answer come from its scorecard, opened once. The
    strategy judge's conclusion and findings use the report's language."""
    folder = bench.host.workspace_session.workspace
    kept = {"name": "own", "file": "blake3:own", "span": SPAN} | WHOLE[kind]
    digest = strategy_documents.publish(folder, kept)
    ranked = ScoresResult(digest, 0.05, 0.01, 2247, 84, [], tells=True)
    asked = "Do calm names lead?"
    monkeypatch.setitem(globals(), "FILE_ENTRY", replace(FILE_ENTRY, idea=asked))
    trial = bench.file("own", None, 0.3, digest, ranked if kind == "model" else None)
    session = bench.host.workspace_session
    monkeypatch.setattr(judging, "sessions_held", lambda _folder: (NOW.date(), NOW.date()))
    judge = SimpleNamespace(session=session)
    bench.host.judge_task.answer = partial(judging.StrategyJudgeCommand.answer, judge)
    opened = openings(monkeypatch)
    language = REQUEST_LANGUAGE.set(tongue)
    try:
        with a_request():
            found: Any = record.show(bench.host, trial, export=export)
    finally:
        REQUEST_LANGUAGE.reset(language)

    words = catalog_words()
    said, way = (words[f"report.strategy.{key}"] for key in ("untold", "untold_way"))
    own, other = ("zh-CN", "en") if tongue == "zh" else ("en", "zh-CN")
    assert opened == [digest]
    assert found["word"] == "untold" and said[own] in found["conclusion"]
    assert (way[own] in found["conclusion"]) == (kind == "strategy")
    for text in (found["conclusion"], found.get("html", "")):
        assert not any(html.escape(one[other]) in text or one[other] in text for one in (said, way))
    assert not export or html.escape(said[own]) in found["html"]
    if kind == "strategy" and tongue == "zh":
        assert "年化收益率" in found["conclusion"]
        assert "年化超额收益" in found["conclusion"]
        assert any("最大回撤" in one for one in found["found"])
        assert not any("At its deepest" in one for one in found["found"])


@contextmanager
def a_request(session: VerifiedRun | None = None) -> Iterator[None]:
    """What the Host's dispatcher puts around every request it serves, `session` its own memory."""
    with verified_array_read_scope(), verified_file_scope(models_of=session):
        yield


def openings(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The scorecards opened from now on, each by its name at each opening of its file."""
    strategy_scorecards.kept_line.cache_clear()  # a folder's name may be an earlier case's
    opened: list[str] = []
    read = Path.read_bytes

    def counted(path: Path) -> bytes:
        if strategy_documents.CATEGORY in path.parts and (name := blake3_from_filename(path.stem)):
            opened.append(name)
        return read(path)

    monkeypatch.setattr(Path, "read_bytes", counted)
    return opened


@pytest.mark.proves("composition.an_id_finds_its_work_whole")
def test_a_request_opens_its_scorecard_once_and_a_removed_one_is_not_answered_from_memory(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another request reads a second scorecard between this one's line and its whole answer; and
    a scorecard removed after it was read is missing to the next request."""
    folder = bench.host.workspace_session.workspace
    mine, other = (
        strategy_documents.publish(
            folder, {"name": name, "file": f"blake3:{name}", "span": SPAN} | WHOLE["strategy"]
        )
        for name in ("mine", "other")
    )
    trial, second = (
        bench.file(name, None, 0.3, card) for name, card in (("mine", mine), ("other", other))
    )
    monkeypatch.setattr(judging, "sessions_held", lambda _folder: (NOW.date(), NOW.date()))
    judge = SimpleNamespace(session=bench.host.workspace_session)
    whole = partial(judging.StrategyJudgeCommand.answer, judge)
    between: list[Any] = []
    memory = VerifiedRun()

    def answered(asked: str, standing: Any, **words: Any) -> dict[str, Any]:
        if asked == trial and not between:
            with ThreadPoolExecutor(1) as beside:
                between.append(beside.submit(shown, second).result())
        return whole(asked, standing, **words)

    def shown(asked: str) -> Any:
        with a_request(memory):
            return record.show(bench.host, asked)

    bench.host.judge_task.answer = answered
    opened = openings(monkeypatch)

    assert shown(trial)["word"] == between[0]["word"] == "untold"
    assert sorted(opened) == sorted([mine, other])

    store = strategy_documents.store(folder)
    category = strategy_documents.CATEGORY
    store.artifact_path(category=category, content_hash=mine, extension="json").unlink()
    lost = shown(trial)
    assert (lost["state"], lost["found"]) == ("unreadable", [])
    assert lost["reason_code"].startswith("content_store.artifact_missing")


@pytest.mark.proves("composition.an_id_finds_its_work_whole")
def test_a_file_passes_only_where_its_scorecard_says_each_days_members(bench: Bench) -> None:
    """The log says how far a file led; its scorecard, on whose members and how much of it earlier
    files had shown. One that cannot tell by either, or whose scorecard is lost, is counted apart
    in the list, in what a session's own work came to and in why it was left."""
    folder = bench.host.workspace_session.workspace
    span = {"first": "2021-12-01", "last": "2025-12-05", "sessions": 1008}
    own = {"judged": 1, "against": 1, "shown_by": []}
    known, todays, joined = (
        strategy_documents.publish(
            folder, {"span": span | said, "strategy": {"deepest_fall": -0.2}} | kept
        )
        for said, kept in (
            ({"todays_members": False}, {}),
            ({}, {}),
            (
                {"todays_members": False},
                {"before_it": own | {"yearly": 0.001, "error": 0.001}},
            ),
        )
    )
    declared = session_work_declaration("STRATEGY_JUDGE", "codex")
    work = bench.goal("its own files", declared=declared, **ENDED)
    bench.file("known", work, 0.3, scorecard=known)
    bench.file("todays", work, 0.2, scorecard=todays)
    bench.file("joined", work, 0.25, scorecard=joined)
    bench.file("lost", work, 0.1)

    row = listed(bench)["its own files"]
    shown = record.show(bench.host, work)

    assert (row["word"], row["passed"], row["tries"]) == ("passed", 1, 4)
    assert row["conclusion"].startswith("1 of 4 versions passed, 3 undetermined; best, known: ")
    words = [one["word"] for one in shown["tries_list"]]
    assert words == ["passed", "untold", "repeats", "untold"]
    best = f"{0.3 / RESULT.error:.2f}"
    assert [one["left"] for one in shown["tries_list"]] == [
        None,
        entry_word("left.untold", "en", t=f"{0.2 / RESULT.error:.2f}", best=best),
        entry_word("left.repeats", "en", t=f"{0.25 / RESULT.error:.2f}", best=best),
        entry_word("left.untold", "en", t=f"{0.1 / RESULT.error:.2f}", best=best),
    ]


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
@pytest.mark.parametrize(
    ("asked", "found"),
    [
        ({"kind": "day"}, {"First use", "day"}),
        ({"state": "finished", "kind": "research"}, {"Calm names"}),
        ({"state": "unreadable"}, {"Damaged"}),
        ({"words": "LUCK calm"}, {"First use", "Calm names"}),
        ({"words": "two years few"}, {"Calm names"}),
        ({"words": "nothing said so"}, set()),
    ],
    ids=lambda value: "-".join(map(str, value.values())) if isinstance(value, dict) else "",
)
def test_a_filter_finds_by_kind_state_and_words(
    worked: Bench, asked: dict[str, str], found: set[str]
) -> None:
    """The counts by kind stand whatever is asked for."""
    answer: Any = record.listing(worked.host, **asked)

    assert set(listed(worked, **asked)) == found
    assert answer["total"] == len(found)
    assert answer["counts"] == {"research": 4, "backtest": 1, "factor": 0, "day": 2}


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
@pytest.mark.parametrize(
    ("clock", "days"),
    [
        ("America/New_York", {"22": {"backtest": 1}, "23": {"research": 1}, "24": {"day": 1}}),
        ("UTC", {"22": {"backtest": 1}, "23": {}, "24": {"research": 1, "day": 1}, "25": {}}),
    ],
    ids=["the-markets", "utc"],
)
def test_the_last_days_count_what_was_done_by_the_readers_own_clock(
    worked: Bench, monkeypatch: pytest.MonkeyPatch, clock: str, days: dict[str, dict[str, int]]
) -> None:
    """From the first day anything was done on, an empty one too, a file two works asked once; and
    a day finds what was done on it."""
    calm, first, day = (worked.keys[name] for name in ("Calm names", "First use", "day"))
    ended = [("backtest", "22T15", "calm", calm), ("backtest", "22T15", "calm", first)]
    ended += [("research", "24T03", calm, calm), ("day", "24T15", day, day)]
    held = tuple(
        Done(kind, int(datetime.fromisoformat(f"2026-12-{at}+00").timestamp() * 1e6), own, work)
        for kind, at, own, work in ended
    )
    monkeypatch.setattr(record, "done", lambda *_: held)
    worked.host.goals.clock = lambda: datetime(2026, 12, 25, 2, tzinfo=UTC)

    def read(**asked: str) -> Any:
        return record.read_workbench_record(worked.host, {k: [v] for k, v in asked.items()})

    none = dict.fromkeys(("day", "research", "backtest", "factor", "model"), 0)
    shown = [{"date": f"2026-12-{on}", "counts": none | said} for on, said in days.items()]
    assert read(done="14", tz=clock) == {"status": "DONE", "days": shown}
    assert read(done="2", tz=clock)["days"] == shown[-2:]
    found = {on: read(day=f"2026-12-{on}", tz=clock)["entries"] for on in days}
    assert {on: {one["id"] for one in rows} for on, rows in found.items()} == {
        on: {work for kind, _, _, work in ended if kind in said} for on, said in days.items()
    }
    one_kind = read(day="2026-12-22", tz=clock, kind="research")  # the first use is a day's work
    assert (one_kind["total"], [one["id"] for one in one_kind["entries"]]) == (1, [calm])
    assert one_kind["counts"] == {"research": 1, "backtest": 0, "factor": 0, "day": 1}
    for wrong in ({"done": "0"}, {"done": "367"}, {"day": "24"}, {"tz": "Nowhere"}):
        with pytest.raises(LocalWebError, match=r"^local_web\.query_parameter_invalid:"):
            read(**wrong)


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
def test_the_page_says_each_work_as_a_person_would_name_it(worked: Bench) -> None:
    """Beside an agent's row: a day and a first use by its strategy and session, with the update
    whose report it opens, and why a work stopped by its kind, never by a code or by what an agent
    does of it; one is found by the end of its id."""
    called = {key: name for name, key in worked.keys.items()}
    answer: Any = record.read_workbench_record(worked.host, {})
    rows = {called[row["id"]]: row for row in answer["entries"]}

    plain = listed(worked)
    assert all(rows[name].items() >= row.items() for name, row in plain.items())
    assert {name: row["why"] for name, row in rows.items() if row["why"]} == {
        "Dropped": "The list was the wrong one.",
        "Stuck": entry_word("why.fault", "en"),
        "Damaged": entry_word("why.lost", "en"),
    }
    leads = {name: round(row["lead"], 2) for name, row in rows.items() if row["lead"] is not None}
    assert leads == {"Calm names": 0.2, "loose": 0.3}, "the best try's, where one was judged"
    stood = Counter(row["state"] for row in rows.values())
    held: Any = record.read_workbench_record(worked.host, {"states": ["1"]})
    assert {state: n for state, n in held["states"].items() if n} == stood
    days = {name: row for name, row in rows.items() if row["update"]}
    assert days.keys() == {"First use", "day"}
    assert days["day"]["update"] == worked.keys["day"]
    assert {(row["strategy"], row["session"]) for row in days.values()} == {
        ("calm-book", "2026-12-28")
    }
    assert [name for name, row in rows.items() if row["first_use"]] == ["First use"]
    worked.host.today = worked.host.judge_task.answer = None  # a page reads neither report again
    opened: dict[str, Any] = {
        name: record.read_workbench_record(worked.host, {"id": [row["id"]]})
        for name, row in rows.items()
    }
    assert {name: one["state"] for name, one in opened.items()} == {
        name: row["state"] for name, row in rows.items()
    }
    assert opened["Stuck"]["why"] == rows["Stuck"]["why"]
    found: Any = record.read_workbench_record(worked.host, {"words": [worked.keys["Stuck"][-8:]]})
    assert [row["id"] for row in found["entries"]] == [worked.keys["Stuck"]]


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
def test_a_work_opens_on_the_last_update_it_finished(bench: Bench) -> None:
    """One that failed after it gave nothing, and a goal still open has its day all the same; a
    saved book's own update has no day's report to open."""
    goal = bench.goal("Positions for a day")
    ran = [bench.task(DAY, end, goal_id=goal) for end in ("SUCCEEDED", "SUCCEEDED", "FAILED")]
    book = bench.task(BOOK_DAY, "SUCCEEDED")

    answer: Any = record.read_workbench_record(bench.host, {})

    assert {row["id"]: row["update"] for row in answer["entries"]} == {goal: ran[1], book: None}


@pytest.mark.proves("composition.every_finished_work_has_a_report")
@pytest.mark.parametrize(
    ("code", "source", "said"),
    [
        ("research_update.input_source_access_not_admitted:2026-12-24", "day", "network"),
        ("workspace.settings_denied", "goal", "fault"),
        ("data.truth_review_required", "day", "doubt"),
        ("workspace_maintenance.membership_revision_mismatch", "day", "relisted"),
        ("strategy_file.not_checked", "file", "unready"),
        (None, "file", "file"),
        (None, "goal", "halted"),
    ],
)
def test_a_stop_is_said_by_its_kind(code: str | None, source: str, said: str) -> None:
    """The network that is off, what a day's update stops on, a refusal by its registered
    category, a file's own fault and a work cut off; a code no register holds is the program's."""
    stopped = {"state": "stopped", "reason_code": code, "reason": "What an agent does."}

    assert why_said(stopped, source, "en") == entry_word(f"why.{said}", "en")


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
@pytest.mark.parametrize("asked", [{}, {"words": "what of"}], ids=["whole", "filtered"])
def test_pages_hold_each_work_once(worked: Bench, asked: dict[str, str]) -> None:
    """Pages of two give what one page gives, in its order."""
    whole: Any = record.listing(worked.host, **asked)
    seen, cursor = [], None
    while True:
        page: Any = record.listing(worked.host, **asked, cursor=cursor, limit=2)
        seen += page["entries"]
        if (cursor := page["next"]) is None:
            break

    assert seen == whole["entries"] and len(seen) == whole["total"]
    refused = record.listing(worked.host, cursor="elsewhere")
    assert refused["failure_code"] == "record.cursor_unknown"


def damaged(bench: Bench, title: str) -> None:
    """The goal's own record, no longer what was sealed."""
    head = bench.host.goals.store.head(UUID(bench.keys[title]))
    next(bench.host.goals.store.content.root.rglob(f"*{head.goal_hash[7:]}*")).write_text("{}")


@pytest.mark.proves("composition.an_older_end_is_written_once")
def test_an_older_end_is_written_once_and_never_said_before(bench: Bench) -> None:
    """Goals an earlier release ended are read behind the start: until one is, the list says that
    it is still being read. A stop goes on where it stood, a later start writes nothing twice, and
    a record that cannot be read is named and passed over."""
    for title in ("One", "Lost", "Two"):
        bench.goal(title, state="ABANDONED", change_reason=f"{title} was wrong.")
    bench.goal("Open")
    damaged(bench, "Lost")

    class Stopped(GoalEnds):
        """The Host's reader, stopped as it reads its first goal."""

        def _settled(self, goal_id: str) -> str | None:
            self.close(0.0)
            return super()._settled(goal_id)

    class Host(GoalEnds):
        """The reader on its own worker, which says when its pass is over."""

        def read(self) -> None:
            super().read()
            over.set()

    store, over = bench.host.goals.store, threading.Event()
    before = {row["state"] for row in listed(bench).values()}
    bench.host.goal_ends = Stopped(store)
    bench.host.goal_ends.read()
    halfway = {name: row["state"] for name, row in listed(bench).items()}
    for _ in range(2):  # the Host's next two starts
        bench.host.goal_ends = Host(store)
        over.clear()
        bench.host.goal_ends.start()
        assert over.wait(30) and bench.host.goal_ends.close(None)
    rows = listed(bench)

    assert before == {"reading"}
    assert halfway == {"One": "dropped", "Lost": "reading", "Two": "reading", "Open": "reading"}
    ends = bench.log.read("SELECT subject_id FROM event WHERE type = 'goal.closed' ORDER BY seq")
    assert [row[0] for row in ends] == [bench.keys["One"], bench.keys["Two"]]
    stands = {name: (row["state"], row["reason"]) for name, row in rows.items() if name != "Lost"}
    assert stands == {
        "One": ("dropped", "One was wrong."),
        "Two": ("dropped", "Two was wrong."),
        "Open": ("running", None),
    }
    assert rows["Lost"]["state"] == "unreadable" and rows["Lost"]["reason_code"]
    assert rows["Two"]["finished_at"] == NOW.isoformat()  # its own moment, not the reading's


@pytest.mark.proves("composition.an_older_end_is_written_once")
def test_an_end_that_quotes_a_credential_is_kept_without_its_words(bench: Bench) -> None:
    """The ledger never holds one: the list says how the goal ended, and its own record alone says
    the words."""
    bench.goal("Keyed", state="ABANDONED", change_reason=f"It was run with {KEY}.")
    bench.host.goal_ends.read()

    (row,) = listed(bench).values()
    found: dict[str, Any] = record.show(bench.host, row["id"])

    assert (row["state"], row["reason"]) == ("dropped", None)
    assert found["reason"] == f"It was run with {KEY}."


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
def test_a_goals_words_and_its_end_reach_the_list_as_they_are_saved(
    bench: Bench, tmp_path: Path
) -> None:
    """A revision that words it otherwise is the same work; its end stands once,
    also where a review had closed it before, and a replay of the ledger gives the same."""
    goal_id = UUID(bench.goal("Calm"))
    bench.goal("Later")
    bench.host.goal_ends.read()
    ((later, first), store) = (listed(bench).values(), bench.host.goals.store)
    prior = store.head(goal_id)
    words = prior.declaration.model_copy(update={"title": "Calm names", "objective": "Are they?"})

    def saved(prior: Goal, **changed: Any) -> Goal:
        """The next revision, saved as the goal's application saves it."""
        held = {name: getattr(prior, name) for name in type(prior).model_fields}
        held |= {"revision": prior.revision + 1, "parent_hash": prior.goal_hash} | changed
        held.pop("goal_hash")
        goal: Goal = store.publish(Goal.seal(**held), prior.goal_hash)
        goal_history.saved(prior, goal, "claude")
        return goal

    reworded = saved(prior, declaration=words)
    note = experiences.note_text("Calm pays", "One file", "It did not", [])
    history.record_review("goal", str(goal_id), "failure", note, "claude", None)
    (open_still,) = [row for row in listed(bench).values() if row["id"] == str(goal_id)]
    saved(reworded, state="ABANDONED", change_reason="Not this.")
    GoalEnds(store).read()
    (ended,) = [row for row in listed(bench).values() if row["id"] == str(goal_id)]

    assert (first["title"], later["title"]) == ("Calm", "Later")
    said = [(row["id"], row["title"], row["asked"], row["state"]) for row in (open_still, ended)]
    assert said == [
        (first["id"], "Calm names", "Are they?", "running"),
        (first["id"], "Calm names", "Are they?", "dropped"),
    ]
    assert (open_still["kind"], ended["reason"]) == ("research", "Not this.")
    assert len(bench.log.read("SELECT seq FROM event WHERE type = 'goal.closed'")) == 1
    with bench.log.reading() as con, closing(replay(con, tmp_path / "again.sqlite")) as again:
        assert differences(con, again) == []


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
def test_the_work_last_acted_on_stands_first(worked: Bench) -> None:
    """An operation on a goal moves it up, though it left nothing else of the goal on the log."""
    assert next(iter(listed(worked))) != "Damaged"
    subject = {"goal_id": worked.keys["Damaged"]}
    acted = {"operation": "GOAL_NOTE", "caller": "HUMAN", "subject": subject}
    step = history.begin(SPAN_PRODUCT_OPERATION, acted, None, workspace=worked.workspace)
    history.finish(
        step, SPAN_PRODUCT_OPERATION, acted, None, failed=False, workspace=worked.workspace
    )

    assert next(iter(listed(worked))) == "Damaged"


@pytest.mark.proves("composition.an_id_finds_its_work_whole")
def test_an_id_opens_its_work_whole(worked: Bench) -> None:
    """The entry of an id is its row of the list with what stands behind it; a try is said by its
    own name."""
    rows = listed(worked)

    def shown(name: str, *own: str) -> dict[str, Any]:
        """The entry, which says what its row does but for what its own record adds (`own`)."""
        found: dict[str, Any] = record.show(worked.host, rows[name]["id"])
        assert {key for key in rows[name] if rows[name][key] != found[key]} == set(own)
        return found

    calm = shown("Calm names")
    assert [(one["name"], one["word"]) for one in calm["tries_list"]] == [
        ("calm", "untold"),
        ("calmer", "failed"),
        ("broken", "none"),
    ]
    assert calm["not_done"] == ["Costs were not varied.", "Two years are few."]
    assert (calm["found"], calm["next"]) == (["Calm names fell less."], ["Try it over nine years."])
    assert [one["line"] for one in calm["taught"]] == ["Two years are few."]
    assert (calm["by"], calm["stopped"]) == ({"host": "codex", "model": None}, None)
    assert calm["sessions"] == [{"host": "codex", "session": "s1"}]
    # its files' days are their scorecards' to say, and this folder holds none of them
    assert (calm["lists"], calm["span"]) == ([FILE_ENTRY.window["universe"]], None)
    assert calm["conversation"]["steps"] == 3
    assert calm["conversation"]["request"]["operation"] == "GOAL_NARRATIVE"
    assert calm["best"] == worked.keys["calm"]
    assert [one["left"] for one in calm["tries_list"]] == [
        None,
        entry_word("left.luck", "en", t=f"{0.001 / RESULT.error:.2f}", mark=f"{bar(4, 1008):.2f}"),
        entry_word("left.stopped", "en"),
    ]
    assert calm["next_requests"]["goal"] == {"operation": "GOAL_SHOW", "goal_id": calm["id"]}
    assert calm["rests_on"][0]["value"] == entry_word("lead", "en", points="+20.0")
    stuck, stuck_id = shown("Stuck")["stopped"], rows["Stuck"]["id"]
    assert (stuck["step"], stuck["request"]["operation"]) == (
        "research_experiment",
        "TASK_RECOVERY",
    )
    assert stuck["go_on"] == entry_word("go_on", "en", name="Stuck", id=stuck_id[-8:])
    assert shown("Dropped")["stopped"]["why"] == "The list was the wrong one."
    assert shown("Stuck")["conversation"] is None
    loose = shown("loose", "conclusion")
    assert loose["conclusion"] == "It earned 9.0% a year. Its lead is 30.0 points a year."
    assert loose["found"] == ["It fell 21%."]
    day = shown("day", "conclusion", "conclusion_in_report")
    assert (day["conclusion"], day["found"]) == ("The committee passed it", TODAY["notices"])
    assert [one["value"] for one in day["rests_on"]] == ["20", "3", "2", "61.0%"]
    damaged = shown("Damaged")
    assert (damaged["rests_on"], damaged["stopped"]["code"]) == ([], damaged["reason_code"])


@pytest.mark.proves("composition.every_finished_work_stands_in_one_list")
def test_a_day_says_the_word_its_review_came_to(bench: Bench) -> None:
    """In the reader's language; one no review was published of was not reviewed, once a later day
    has come to its word, and until then nothing is said."""
    days = {}
    for session in ("2026-12-21", "2026-12-22", "2026-12-23"):
        days[session] = bench.keys[session] = bench.task(DAY, "SUCCEEDED", session=session)

    def said() -> list[tuple[str | None, bool]]:
        rows = listed(bench)
        return [(rows[one]["conclusion"], rows[one]["conclusion_in_report"]) for one in days]

    for session in ("2026-12-22", "2026-12-23"):
        named = {"publication": f"book {session}", "proposal": "p", "chain": "c"}
        moments = {"entry_open_us": 1, "holding_end_open_us": 2}
        formed = date.fromisoformat(session)
        record_book(bench.log, bench.workspace, **named, formation_session=formed, **moments)
        review = {"publication": named["publication"], "review": f"review {session}"}
        record_review(bench.log, bench.workspace, **review)
    assert said() == [(None, True)] * 3

    word = {"word": "passed_disputed", "slots": {"count": 2}, "tone": "good"}
    under = {"review": "review 2026-12-23", "verdict": word}
    conclude(bench.log, bench.workspace, days["2026-12-23"], **under)

    last = (verdict_words(word, "en")["words"], False)
    assert said() == [("Not reviewed", False), (None, True), last]
    token = REQUEST_LANGUAGE.set("zh")
    try:
        assert said()[2] == (verdict_words(word, "zh")["words"], False) != last
    finally:
        REQUEST_LANGUAGE.reset(token)


@pytest.mark.proves("composition.an_id_finds_its_work_whole")
def test_an_entry_says_who_asked_it_and_which_step_was_taken_up(bench: Bench) -> None:
    """In the person's own sentence, on this computer alone: its report has the rest and neither
    that sentence nor whether the person looked."""
    weighed = {"idea": "Trade it daily.", "why": "The costs would take the lead."}
    came = GoalSubmission.model_validate(
        SAID.model_dump()
        | {"considered": [weighed], "follow_ups": ["Go on.", "Vary the list."]}
        | {"taught": {"nothing_new": "It was known."}}
    )
    first = bench.goal("First", **ENDED | {"submission": came})
    asked = goal_history.Opening("少碰大盘股", "claude-code", f"{first[-8:]}-b")
    later = bench.goal("Later", beside=asked, **ENDED)
    more: Any = {"workspace": bench.workspace, "goal": None, "actor": ("agent", "A")}
    wish = directions.keep(bench.log, "多往小公司找", **more)
    given = GoalDirection(direction=wish.id[-8:], followed=False, why="名单里没有小公司")
    ending = goal_history.Ending("claude-code", "a-model", {wish.id: given})
    store = bench.host.goals.store
    ended = store.head(UUID(later))
    goal_history.prepare_end(ended, ending)
    goal_history.closed(ended)
    assert open_work(bench.log, bench.workspace, later)

    before, found = (cast(Any, record.show(bench.host, one)) for one in (first, later))

    names = [(one["name"], one["taken_up_by"]) for one in before["steps"]]
    assert names == [(f"{first[-8:]}-a", None), (f"{first[-8:]}-b", later)]
    assert (before["considered"], found["considered"]) == ([weighed], None)
    assert [one["line"] for one in before["taught"]] == ["Nothing new: It was known."]
    assert (before["sentence"], before["opened_in_workbench_at"]) == (None, None)
    assert (found["sentence"], found["took_up"]) == ("少碰大盘股", f"{first[-8:]}-b")
    assert found["by"] == {"host": "claude-code", "model": "a-model"}
    answer = {"id": wish.id, "said": "多往小公司找", "followed": False, "why": "名单里没有小公司"}
    assert (before["directions"], found["directions"]) == ([], [answer])
    assert found["opened_by"] == "agent" and found["opened_in_workbench_at"]
    for one in (first, later):
        shared: Any = record.show(bench.host, one, export=True)
        assert set(found) - set(shared) == STAYS
        told: Any = record.steps_of(bench.host, one)
        assert told.root.gives and told.work.state == "COMPLETE"  # as another tool is told it
        steps = [[step.name, step.takes, step.gives] for step, _ in told.steps()]
        said = json.dumps([shared, steps], ensure_ascii=False)
        assert not [one for one in ("少碰大盘股", "多往小公司找", "没有小公司") if one in said]
    assert "a-model" in shared["html"] and f"{first[-8:]}-b" in shared["html"]


@pytest.mark.proves("composition.an_id_finds_its_work_whole")
def test_a_try_says_what_was_changed_from_its_parent(bench: Bench) -> None:
    """In its agent's sentence, and in the lines that differ, read from the two files as they were
    checked; where one is no longer kept, the sentence alone."""
    folder = bench.host.workspace_session.workspace / STRATEGY.checked
    source = STARTS["hold-the-list"]
    files = [read_strategy(f"{top}{source}".encode()) for top in ("", "# It says more.\n")]
    for one in files:
        keep(folder, one)
    parent = None
    weighed = (tries.Considered("Weight by size.", "It is the list again."),)
    for one, change in zip(files, (None, "It says more."), strict=True):
        entry = replace(FILE_ENTRY, file=one.hash, parent=parent, change=change)
        entry = replace(entry, considered=weighed if parent else None)
        parent = tries.enter(bench.log, bench.workspace, entry, actor=AGENT).trial_id

    def shown() -> dict[str, Any]:
        found: Any = record.show(bench.host, str(parent))
        assert found["considered"] == [weighed[0]._asdict()]
        return cast("dict[str, Any]", found["tries_list"][0])

    changed = shown()
    assert changed["change"] == "It says more."
    assert changed["difference"] == ["@@ -0,0 +1 @@", "+# It says more."]
    shutil.rmtree(folder)
    assert shown() == changed | {"difference": None}


@pytest.mark.proves("composition.an_id_finds_its_work_whole")
def test_a_models_try_is_said_by_its_ranking_and_its_own_word(bench: Bench) -> None:
    """The fourth file tried: 2.35 errors pass over days a month of which stays together, and not
    over a model's 84, whose word its scorecard has too. A work of a session's own says the same."""
    for name in ("one", "two", "three"):
        bench.file(name, None, 0.1)
    ranked = ScoresResult(RESULT.scorecard, 0.0235, 0.01, 2247, 84, [], tells=True)
    found = Lead(0.0235, 0.01)
    assert word(found, 4, 2247, adds=None, todays_members=False) is Word.BETTER
    assert word(found, 4, 2247, adds=None, todays_members=False, together=84) is Word.LUCK

    declared = session_work_declaration("STRATEGY_JUDGE", "codex")
    work = bench.goal("its own model", declared=declared, **ENDED)
    bench.file("ranks", work, 0.0, model=ranked)

    shown: Any = record.show(bench.host, work, faced=True)
    needed = f"{bar(4, 2247, together=84) * 0.01:.3f}"
    assert shown["conclusion"] == f"Failed: mean IC 0.024, needed {needed}."
    (one,) = shown["tries_list"]
    assert (one["name"], one["word"]) == ("ranks", "failed")
    assert one["value"] == entry_word("ranking", "en", ic="0.024") == "mean IC 0.024"


@pytest.mark.proves("composition.an_id_finds_its_work_whole")
def test_a_model_is_left_for_how_it_ranked_and_never_for_points_a_year(bench: Bench) -> None:
    """A goal may try strategies and models: beside the best, each says why it was left in the
    measure of its own kind, against the bar its own days give."""
    goal = bench.goal("Quiet names", state="OPEN")
    bench.file("held", goal, 0.3)
    for name, ic in (("luck", 0.012), ("nothing", -0.004), ("backwards", -0.08)):
        ranked = ScoresResult(RESULT.scorecard, ic, 0.01, 2247, 84, [], tells=True)
        bench.file(name, goal, 0.0, model=ranked)

    shown = record.show(bench.host, goal)

    assert [one["left"] for one in shown["tries_list"]] == [
        None,
        entry_word("left.luck", "en", t="1.20", mark=f"{bar(4, 2247, together=84):.2f}"),
        entry_word("left.ranked_nothing", "en", ic="-0.004"),
        entry_word("left.ranked_wrong", "en", ic="-0.080"),
    ]


@pytest.mark.proves("composition.an_id_finds_its_work_whole")
def test_versions_under_one_label_go_by_the_names_their_files_have(bench: Bench) -> None:
    """A label that names one version alone is its name; two that share one are told apart by what
    each file calls itself, a model's as a strategy's, those copied with that name too by what was
    changed in each, and by the label again where a file is no longer kept."""
    workspace = bench.host.workspace_session.workspace

    def called(source: str, name: str) -> bytes:
        title = re.search(r'name = "([^"]*)"', source)
        assert title is not None
        return source.replace(title[1], name).encode()

    held = STARTS["hold-the-list"]
    files = {
        read_strategy(called(held, "Winners 10")): "momentum",
        read_strategy(called(held, "Winners monthly")): "momentum",
        read_model(called(START, "Winners ranked")): "momentum",
        read_strategy(called(held, "Winners 60")): "60 names",
    }
    goal = bench.goal("Winners", **ENDED)
    for one, label in files.items():
        keep(workspace / one.kind.checked, one)
        entry = replace(FILE_ENTRY, file=one.hash, label=label, goal=goal)
        if one.kind is MODEL:
            entry = replace(entry, kind="model", costs={})
        tries.enter(bench.log, bench.workspace, entry, actor=AGENT)

    def names() -> list[str]:
        found: Any = record.show(bench.host, goal)
        return [one["name"] for one in found["tries_list"]]

    assert names() == ["Winners 10", "Winners monthly", "Winners ranked", "60 names"]
    for more, change in {"": None, "# 10\n": "Held 10 names.", "# 60\n": "Held 60 names."}.items():
        copied = read_strategy(more.encode() + called(held, "Copied"))
        keep(workspace / STRATEGY.checked, copied)
        entry = replace(FILE_ENTRY, file=copied.hash, label="momentum", goal=goal, change=change)
        tries.enter(bench.log, bench.workspace, entry, actor=AGENT)
    request = SimpleNamespace(goal_id=UUID(goal), experience_known_at=None)
    call: Any = SimpleNamespace(request=request, operations=bench.host)
    whole: Any = judging.read_research(call)
    copies = ["Copied", "Held 10 names", "Held 60 names"]
    assert names()[4:] == [one["name"] for one in whole["tries"]][4:] == copies
    for kind in (STRATEGY, MODEL):
        shutil.rmtree(workspace / kind.checked)
    assert names()[:5] == ["momentum", "momentum", "momentum", "60 names", "momentum"]


@pytest.mark.proves("composition.an_id_finds_its_work_whole")
def test_a_reviewed_goal_names_the_filings_its_review_quotes(bench: Bench) -> None:
    """Each with its page at the SEC, which its report opens; one the review only read is not among
    them, and a review that cannot be read says why."""
    asked = {"operation": "EVIDENCE_CRO_EXPORT", "review_publication_hash": "blake3:" + "d" * 64}
    cited = GoalReference(
        reference_id="review",
        label="The day's review",
        stage="EVIDENCE_CRO",
        request=asked,
        identity={"readback_hash": "blake3:" + "e" * 64},
        reference_hash="blake3:" + "f" * 64,
        intent_relation="POST_HOC",
    )
    bench.goal("Reviewed", state="OPEN", references=(cited,))
    (row,) = listed(bench).values()
    page = "https://www.sec.gov/Archives/edgar/data/320193/a10-k.htm"
    told = {"form": "10-K", "filed": "2026-10-30", "address": page, "accession": "a"}
    shown = {
        "holdings": [{"entity": "E1", "name": "Apple", "ticker": "AAPL"}],
        "filings": {"E1": [told | {"passages": [{}]}, told | {"accession": "b", "passages": []}]},
    }
    bench.host.review_page = lambda *_: shown

    found: Any = record.show(bench.host, row["id"], export=True)

    report, filing = found["rests_on"]
    assert (report["kind"], report["request"], filing["name"]) == ("report", asked, "Apple")
    assert told.items() <= filing.items() and f'<a href="{page}"' in found["html"]

    def lost(*_: object) -> Any:
        raise ValueError("research_history.entry_unreadable")

    bench.host.review_page = lost
    found = record.show(bench.host, row["id"])
    assert found["state"] == "running"
    assert found["rests_on"][1]["code"] == "research_history.entry_unreadable"


@pytest.mark.proves("composition.an_id_finds_its_work_whole")
def test_an_entry_whose_own_record_is_lost_says_why(worked: Bench) -> None:
    """A day or a file whose record cannot be opened keeps its row, its id and the reason."""

    def lost(*_: object, **__: object) -> Any:
        raise ValueError("research_history.entry_unreadable")

    worked.host.today = worked.host.judge_task.answer = lost
    for name in ("day", "loose"):
        row = listed(worked)[name]
        found: dict[str, Any] = record.show(worked.host, row["id"])
        assert (found["state"], found["title"]) == ("unreadable", row["title"])
        assert found["reason_code"] == "research_history.entry_unreadable"


def left(bench: Bench, kind: str, state: str) -> None:
    """One work of this kind, left in this state."""
    why = "task_control.stage_raised" if STANDS.get(state) == "stopped" else None
    if kind == "day":
        bench.task(DAY, state, why)
    elif kind == "goal's Task":
        bench.task("research_experiment", state, why, goal_id=bench.goal("Goal"))
    elif kind == "goal":
        ends = {"OPEN": {}, "COMPLETE": ENDED, "ABANDONED": {"state": "ABANDONED"}}
        bench.goal("Goal", **ends[state])
    else:
        entry = replace(FILE_ENTRY, file="blake3:file", label="file", goal=None)
        trial = tries.enter(bench.log, bench.workspace, entry, actor=AGENT).trial_id
        under = {"judge": entry.judge, "costs": entry.costs}
        if state != "registered":
            tries.start(bench.log, bench.workspace, trial, entry.file, **under, actor=AGENT)
        if state == "completed":
            record_result(bench.log, bench.workspace, trial, RESULT, actor=AGENT)
        elif state == "failed":
            fault, card = tries.FileFault.OVER_TIME, "blake3:" + "b" * 64
            record_failure(bench.log, bench.workspace, trial, fault, card, actor=AGENT)
        elif state == "cancelled":
            tries.cancel(bench.log, bench.workspace, trial, person="me")


STANDS = {
    "QUEUED": "running",
    "RUNNING": "running",
    "DEFERRED": "running",
    "REVIEW_PENDING": "running",
    "CANCEL_REQUESTED": "running",
    "CANCELLED": "dropped",
    "SUCCEEDED": "finished",
    "BLOCKED": "stopped",
    "RECOVERY_REQUIRED": "stopped",
}
"""How a day stands in each state of its Task."""
EVERY_STATE: dict[str, tuple[str, str, str]] = {
    **{f"day-{one}": ("day", one, STANDS[one]) for one in TaskLifecycle},
    **{
        f"goal-with-a-task-{one}": (
            "goal's Task",
            one,
            "stopped" if STANDS[one] == "stopped" else "running",
        )
        for one in TaskLifecycle
    },
    "goal-open": ("goal", "OPEN", "running"),
    "goal-complete": ("goal", "COMPLETE", "finished"),
    "goal-dropped": ("goal", "ABANDONED", "dropped"),
    "file-entered": ("file", "registered", "running"),
    "file-running": ("file", "running", "running"),
    "file-judged": ("file", "completed", "finished"),
    "file-at-fault": ("file", "failed", "stopped"),
    "file-cancelled": ("file", "cancelled", "dropped"),
}
"""Each kind of work in each state it can be left in, and how it stands."""


@pytest.mark.proves("composition.an_id_finds_its_work_whole")
@pytest.mark.parametrize(("kind", "state", "stands"), EVERY_STATE.values(), ids=EVERY_STATE.keys())
def test_a_work_opens_by_its_id_however_it_stands(
    bench: Bench, kind: str, state: str, stands: str
) -> None:
    """Every state of every kind that can stand in the list opens as it stands there and has its
    report; one that stopped or was dropped says why and gives the request that opens it."""
    left(bench, kind, state)
    bench.host.goal_ends.read()
    answer: Any = record.listing(bench.host)
    (row,) = answer["entries"]

    found: dict[str, Any] = record.show(bench.host, row["id"])
    page: Any = record.show(bench.host, row["id"], export=True)

    assert (row["state"], found["state"]) == (stands, stands) and page["html"]
    if stands in {"stopped", "dropped"}:
        assert found["stopped"]["why"] and found["stopped"]["request"]["operation"]
    else:
        assert found["stopped"] is None


@pytest.mark.proves("composition.an_id_finds_its_work_whole")
@pytest.mark.parametrize(
    ("kind", "state", "stands"),
    [
        pytest.param("goal", "OPEN", "open", id="no-task"),
        pytest.param("goal's Task", "SUCCEEDED", "open", id="its-task-ended"),
        pytest.param("goal's Task", "RUNNING", "running", id="its-task-runs"),
        pytest.param("goal's Task", "QUEUED", "running", id="its-task-is-queued"),
        pytest.param("file", "running", "running", id="a-file-is-no-goal"),
    ],
)
def test_a_goal_is_under_way_while_something_works_on_it(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, kind: str, state: str, stands: str
) -> None:
    """After a quarter of an hour in which no Task of it ran and nothing moved, a goal nobody closed
    is left open: it is found as such, says what a person says to go on, and claims no fault."""
    left(bench, kind, state)
    bench.host.goal_ends.read()
    later = standing.wall_time_ns() + 1_000_000_000 * (standing.DEFAULT_IDLE_TIMEOUT_SECONDS + 60)
    monkeypatch.setattr(standing, "wall_time_ns", lambda: later)

    answer: Any = record.listing(bench.host, state=stands)
    (row,) = answer["entries"]
    found: dict[str, Any] = record.show(bench.host, row["id"])

    assert (row["state"], found["state"]) == (stands, stands)
    assert (found["stopped"] is not None) == (stands == "open")
    if stands == "open":
        page: Any = record.show(bench.host, row["id"], export=True)
        parts = page["html"].partition("</main>")[0].split("<h2>")
        said = {one.partition("</h2>")[0]: html.unescape(one) for one in parts[1:]}
        assert entry_word("left", "en") in said[entry_word("conclusion", "en")]
        assert found["stopped"]["go_on"] in said[entry_word("next", "en")]
        assert row["reason"] is None and entry_word("stopped", "en") not in said


FORM = ("asked", "conclusion", "rests_on", "not_done", "taught", "next")
"""The parts of every report, in their order."""


@pytest.mark.proves("composition.every_finished_work_has_a_report")
@pytest.mark.parametrize(
    ("name", "says"),
    [
        pytest.param(
            "Calm names",
            [SAID.summary, "Two years are few.", "<span>calm · ", "nine years"],
            id="research",
        ),
        pytest.param("First use", [SAID.summary, "What of First use?"], id="first-use"),
        pytest.param("loose", [*SCORECARD["in_words"][1:]], id="loose-file"),
        pytest.param("Dropped", ["The list was the wrong one."], id="dropped"),
        pytest.param("Stuck", [step_word("research_experiment", "en")], id="stopped"),
        pytest.param("Damaged", [entry_word("state.unreadable", "en")], id="unreadable"),
    ],
)
def test_every_work_has_a_report_in_one_form(worked: Bench, name: str, says: list[str]) -> None:
    """The same parts in the same order however it ended, under its own id; a part
    nobody wrote says so."""
    row = listed(worked)[name]

    answer: dict[str, Any] = record.show(worked.host, row["id"], export=True)

    page = answer["html"].partition("</main>")[0]
    asked = {"loose": "asked_file", "First use": "asked_day"}.get(name, "asked")
    form = [asked, *FORM[1:]]
    places = [page.index(f"<h2>{entry_word(part, 'en')}</h2>") for part in form]
    assert places == sorted(places)
    assert f"ID {row['id'][-8:]}</span>" in page and row["id"] in page
    assert all(line in page for line in says)
    assert (entry_word("unsaid", "en") in page) == (name != "Calm names")
    ended = name in {"Dropped", "Stuck", "Damaged"}
    assert (f"<h2>{entry_word('stopped', 'en')}</h2>" in page) == ended


@pytest.mark.proves("composition.every_finished_work_has_a_report")
def test_a_days_report_is_its_own_page(worked: Bench) -> None:
    """A day keeps its whole report, of the review it was delivered with; one with no positions
    has the one form."""
    work = listed(worked)["day"]["id"]

    page: Any = record.show(worked.host, work, export=True)["html"]
    assert page == f"<p>The day's page, reviewed as {TODAY['reviewed']['publication']}</p>"

    worked.host.today = lambda *_, **__: {"status": "NO_BOOK", "date": None}
    form = str(record.show(worked.host, work, export=True)["html"])
    assert entry_word("in_report", "en") in html.unescape(form)


@pytest.mark.proves("composition.every_finished_work_has_a_report")
def test_an_exported_report_is_a_file_named_by_its_id(worked: Bench, tmp_path: Path) -> None:
    """The person opens it from the workspace's output folder; the same report exported again is
    the file already there."""
    work = listed(worked)["Dropped"]["id"]
    asked = {"operation": "RECORD_SHOW", "record_id": work, "record_export": True}
    answer: Any = record.show(worked.host, work, export=True)

    kept, again = (report_page(tmp_path, asked, answer)["report_page"] for _ in range(2))

    assert (Path(kept["file"]).parent.name, Path(kept["file"]).name) == (
        "output",
        f"record-{work[-8:]}.html",
    )
    assert again == kept and Path(kept["file"]).read_text("utf-8") == answer["html"]
    assert report_page(tmp_path, asked, record.show(worked.host, work)) == {}


@pytest.mark.proves("composition.every_finished_work_has_a_report")
def test_a_report_is_written_in_the_language_of_its_question(bench: Bench) -> None:
    """The page's own words follow the question's; the words of the work stay as written."""
    bench.goal("低波动选股")
    (row,) = listed(bench).values()

    page: Any = record.show(bench.host, row["id"], export=True)["html"]

    form = page.partition("</main>")[0]
    assert '<html lang="zh-CN">' in form and entry_word("unfinished", "zh") in form
    assert all(entry_word(part, "zh") in form for part in FORM)


@pytest.mark.proves("composition.an_id_finds_its_work_whole")
def test_an_id_opens_one_work_of_this_workspace_or_none(worked: Bench) -> None:
    """Its last eight characters do too. An id nothing has, one of another workspace and an end
    that two works share each say so; the last names both, and one elsewhere is no second."""
    twin = "00000000-0000-4000-8000-0000" + worked.keys["Calm names"][-8:]
    theirs = str(uuid7())
    worked.log.record("workspace.created", ("workspace", "w2"), {"name": "w2"}, workspace="w2")
    for work, workspace in ((theirs, "w2"), (twin, "w2")):
        worked.log.record("goal.set", ("goal", work), {"title": "Theirs"}, workspace=workspace)

    def asked(work: str) -> dict[str, Any]:
        answer: dict[str, Any] = record.show(worked.host, work)
        return answer

    whole = worked.keys["Calm names"]
    assert [asked(one)["id"] for one in (whole, whole[-8:], whole[-8:].upper())] == [whole] * 3
    assert asked(theirs[-8:])["failure_code"] == "record.in_another_workspace"
    assert asked(str(uuid7()))["failure_code"] == "record.id_unknown"
    assert asked(whole[-3:])["failure_code"] == "record.id_unknown"
    here = "00000000-0000-4000-9000-0000" + whole[-8:]
    title = {"title": "Same end"}
    worked.log.record("goal.set", ("goal", here), title, workspace=worked.workspace)
    both = asked(whole[-8:])
    assert both["failure_code"] == "record.id_ambiguous"
    assert set(both["next_requests"]) == {whole, here}


@pytest.mark.proves("composition.a_work_opens_with_how_it_was_done")
def test_a_work_opens_on_the_steps_it_took(worked: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its entry counts them, the page reads them all, and one is read whole by its key; a work
    of too few steps, or that is no goal's, has none; and one whose steps cannot be read keeps
    its entry and the counts of the others."""
    calm = worked.keys["Calm names"]

    answer = record.read_workbench_process(worked.host, {"goal_id": [calm]})
    steps = cast(list[dict[str, Any]], answer["steps"])

    asked: Any = record.read_workbench_record(worked.host, {"id": [calm]})
    assert (answer["status"], answer["total"], asked["process"]) == ("PROCESS", 5, 5)
    assert (asked["later"], asked["paused_seconds"], steps[0]["paused"]) == ([], 0, 0)
    with monkeypatch.context() as patch:
        kept = [{"step": "calm", "said": "Kept: read it, do not run it again."}]
        patch.setattr(ProcessPage, "later", lambda _: kept)
        taught: Any = record.read_workbench_record(worked.host, {"id": [calm]})
        assert taught["later"] == [kept[0]["said"]]
    named = [(step["name"], step["more"], step["state"]) for step in steps]
    assert named == [
        ("Full process", "", "done"),
        ("Request", "", "done"),
        ("calm", "annual excess +20.0%", "done"),
        ("calmer", "annual excess +0.1%", "done"),
        ("broken", "", "failed"),
    ]
    assert steps[1]["gives"][0]["text"] == "What of Calm names?"
    assert steps[3]["gives"][1]["text"] == asked["tries_list"][1]["left"]
    one: Any = record.read_workbench_process(
        worked.host, {"goal_id": [calm], "step": [worked.keys["calmer"]]}
    )
    assert one["step"]["name"] == "calmer"
    for query, code in (
        ({"goal_id": [calm], "step": ["none"]}, "local_web.query_parameter_invalid:step"),
        ({"goal_id": [calm], "page": ["1"]}, "workbench.query_field_unknown"),
        ({"goal_id": [calm], "of": [calm]}, "workbench.query_field_unknown"),
        ({"of": [calm] * 11}, "local_web.query_parameter_invalid:of"),
    ):
        with pytest.raises(LocalWebError, match=re.escape(code)):
            record.read_workbench_process(worked.host, query)
    short: Any = record.read_workbench_record(worked.host, {"id": [worked.keys["Dropped"]]})
    assert short["process"] is None
    dropped, day = worked.keys["Dropped"], worked.keys["day"]
    several = record.read_workbench_process(worked.host, {"of": [calm, dropped, day]})
    none_lost = {"lost": 0, "lost_seconds": 0, "paused_seconds": 0}
    assert several["works"] == {
        calm: {"steps": 5} | none_lost,
        dropped: {"steps": None} | none_lost,
        day: None,
    }
    steps_of = record.process_of

    def spoiled(host: Any, goal: Any, *rest: Any) -> Any:
        if str(goal.goal_id) == calm:
            raise ValueError("goal.narrative_invalid")
        return steps_of(host, goal, *rest)

    with monkeypatch.context() as patch:  # one goal's own records: the others keep their counts
        patch.setattr(record, "process_of", spoiled)
        others: Any = record.read_workbench_process(worked.host, {"of": [calm, dropped]})
        assert others["works"] == {calm: None, dropped: several["works"][dropped]}
        entry: Any = record.read_workbench_record(worked.host, {"id": [calm]})
        assert (entry["status"], "process" in entry) == ("RECORD_ENTRY", False)
    for name in ("day", "loose", "Damaged"):
        none = record.read_workbench_process(worked.host, {"goal_id": [worked.keys[name]]})
        assert none["status"] == "NO_PROCESS"
        assert "process" not in record.show(worked.host, worked.keys[name])
