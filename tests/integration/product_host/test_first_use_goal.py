"""First-use authority is recorded, bounded and never silently widened."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import sqlite3
import sys
import time
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import closing, contextmanager
from dataclasses import fields as dataclass_fields
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock, patch
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest

import alphalattice.interface.local_application.portfolio_research as research_requests
from alphalattice.capabilities.domain_contracts import project_layout, spawn
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.project_layout import recorded_research_workspace
from alphalattice.control.product_host.composition import (
    entry,
    evidence_review_bundles,
    first_use_road,
)
from alphalattice.control.product_host.composition.entry import serve
from alphalattice.control.product_host.composition.evidence_review_bundles import (
    set_analyst_reads,
)
from alphalattice.control.product_host.composition.evidence_road import EVIDENCE_REVIEW
from alphalattice.control.product_host.composition.evidence_source_ways import (
    short_source_action,
    source_ways,
)
from alphalattice.control.product_host.composition.first_use_journey import FirstUseJourney
from alphalattice.control.product_host.composition.first_use_road import first_use_again
from alphalattice.control.product_host.composition.goals import GoalApplication
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.research_update_automation import (
    first_update,
    resume_first_use_review,
)
from alphalattice.control.product_host.composition.research_workspace import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    ResearchWorkspaceManifest,
    initialize_research_workspace,
    publish_research_workspace_manifest,
    read_research_workspace_manifest,
    select_tryout_workspace,
)
from alphalattice.control.product_host.data_preparation.application import (
    WorkspacePreparationApplication,
)
from alphalattice.control.product_host.publication.goals import (
    ASKED,
    RESUMES,
    first_use_review_road,
)
from alphalattice.control.workspace_runtime.network_access import NetworkAccess, network_access
from alphalattice.evidence.alternative_evidence.sources.admission import CONSENT
from alphalattice.foundation.data_layer import history
from alphalattice.interface.local_application import (
    cli,
    cli_contract,
    client,
    mcp_stdio,
    native_bridge,
    thin_cli,
)
from alphalattice.interface.local_application.cli_contract import (
    DELIVERY_LOST,
    REQUEST_PROVENANCE,
    ROAD_WAIT_EXPIRED,
    RequestProvenance,
    command,
    refusal_problem,
    worded,
)
from alphalattice.interface.local_application.goals import (
    DAILY_NETWORK_ASK,
    DAILY_NETWORK_RELAY,
    FIRST_USE_HOURS,
    NEW_RESEARCH_SCOPE,
    Goal,
    GoalCompletion,
    GoalDeclaration,
    GoalSession,
    GoalSubmission,
    declaration_hash,
    target_sessions,
)
from alphalattice.interface.local_application.operations import OPERATIONS
from alphalattice.kernel.config import data_root
from alphalattice.kernel.door.decisions import question_key
from devtools.architecture.answer_continuations import saved_request_line
from tests._support.earlier_opening import (
    EARLIER_NETWORK_ASK,
    EARLIER_READING,
    asked_by_an_earlier_release,
)
from tests._support.goal_stores import goal_store
from tests._support.history_fixtures import native_first_use
from tests._support.identity_fixtures import fixture_digest
from tests._support.storage_place_checks import assert_storage_places_known
from tests._support.workspace_reporting import assert_tryout_page
from tests.portfolio_strategy_lab.host_requests import _json, _request
from tests.portfolio_strategy_lab.local_web_support import _resolved, _Resolver
from tests.portfolio_strategy_lab.node_runner import run_node
from tests.researcher_methodology_surface.real_workspace import _source_loader_for
from tests.workspace_maintenance.local_data_provider import recording_provider

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/run_alphalattice.py"
Request = research_requests.PortfolioResearchOperationRequest
PortfolioResearchRequestDocument = research_requests.PortfolioResearchRequestDocument
decision_hash = research_requests.decision_hash
SESSION = "00000000-0000-4000-8000-0000000000f1"
OTHER_SESSION = "00000000-0000-4000-8000-0000000000f2"
ELSEWHERE = ("1" * 32, "2" * 16)  # a call the same session made in another workspace
PLANTED = ("3" * 32, "4" * 16)  # its next call there, after the planted gap
JUDGED = ("e" * 32, "e" * 16, None)
PLANTED_GAP_US = 5_000_000
PASSED = ("0af7651916cd43dd8448eb211c80319c", "b7ad6b7169203331")
"""A caller's own trace and span, passed as its TRACEPARENT."""
RELAY = ("--person-said", "Yes, go ahead.", "--asked", "May I widen the SEC budget?")
INSTALL = "--setup=--acquire-sec --entities AAPL --network-consent --install"
FIRST_USE = {
    "title": "First use",
    "objective": "Build me a reviewed book from public data.",
    "kind": "FIRST_USE",
    "criteria": [{"criterion_id": "book", "text": "A reviewed book stands for the person."}],
}


def _cli(
    live: Any, *arguments: str, session: str = SESSION, traced: bool = False, envelope: bool = False
) -> tuple[int, dict[str, Any]]:
    """One agent session's command, as its CLI sends it; `traced`, under the caller's PASSED."""
    passed = {"TRACEPARENT": f"00-{PASSED[0]}-{PASSED[1]}-01"} if traced else {}
    command = [sys.executable, str(SCRIPT)]
    if os.environ.get("ALPHALATTICE_TEST_FIRST_USE_WHEEL") == "1":
        cli = Path(sys.executable).with_name(
            "alphalattice.exe" if os.name == "nt" else "alphalattice"
        )
        command = [str(cli)]
    result = spawn.run(
        [
            *command,
            "--workspace",
            str(live.workspace),
            "--view",
            "full",
            *arguments,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        env={**os.environ, "CLAUDE_CODE_SESSION_ID": session, **passed},
    )
    answer = json.loads(result.stdout)
    return result.returncode, answer if envelope else answer["data"]


def _session_commands(
    live: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Any:
    """The same CLI entry and argv as ``_cli``, answered in this process for the named session."""
    from alphalattice.interface.local_application import cli

    def run(*arguments: str, session: str = SESSION) -> tuple[int, dict[str, Any]]:
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", session)
        argv = ["--workspace", str(live.workspace), "--view", "full", *arguments]
        try:
            code = cli.main(argv, serve=lambda _: 99)
        except SystemExit as stopped:
            code = int(stopped.code or 0)
        return code, json.loads(capsys.readouterr().out)["data"]  # the whole stdout is one answer

    return run


def _code(answer: dict[str, Any]) -> str | None:
    """A refusal's code, returned by its owner or raised and answered by the Host."""
    return answer.get("failure_code") or answer.get("refused")


def _network(live: Any) -> bool:
    """The workspace's own network control, read past the tests' offline switch."""
    return network_access(live.workspace, environment={}, now=live.clock()).allowed


@pytest.mark.proves("local_application.first_use_question_only_while_unanswered")
def test_a_reopened_first_use_only_asks_while_the_daily_answer_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from alphalattice.control.workspace_runtime.network_access import set_network_access
    from alphalattice.interface.local_application.goals import first_use_asks

    now = datetime(2026, 11, 6, tzinfo=UTC)
    app = GoalApplication(
        goal_store(tmp_path, "workspace"),
        lambda: now,
        lambda *_: {},
        lambda _: now,
        lambda _: None,
        workspace=tmp_path,
    )
    request = Request(operation="GOAL_OPEN", goal_declaration=FIRST_USE)
    opened = app.operate(request, "HUMAN")
    retry = app.operate(request, "HUMAN")
    [asked] = opened["person_questions"]
    assert asked["code"] == "network.daily_updates" and asked["words_zh"] != asked["words"]
    assert retry["person_questions"] == opened["person_questions"]
    # Who reads is not the opening's answer: with it alone the one question still stands.
    set_analyst_reads(tmp_path, mode="IN_SESSION", bundles=512, relayed_by=None)
    assert app.operate(request, "HUMAN")["person_questions"] == opened["person_questions"]
    for words in (EARLIER_NETWORK_ASK, DAILY_NETWORK_ASK):  # an earlier release's yes stands too
        set_network_access(tmp_path, enabled=True, relayed=("agent", "Yes", words), now=now)
        answered = app.operate(request, "HUMAN")
        assert answered["status"] == "REUSED_EXACT" and not answered.get("person_questions")
    # Another goal's opening, and its reuse, neither ask who reads nor read the standing answer.
    monkeypatch.setattr(
        evidence_review_bundles, "analyst_reading_record", lambda _: pytest.fail("read")
    )
    research = Request(operation="GOAL_OPEN", goal_declaration={**FIRST_USE, "kind": "RESEARCH"})
    for _ in range(2):
        assert not app.operate(research, "HUMAN").get("person_questions")
    batch = first_use_asks(["alphalattice"], [], [])
    assert batch["ask_now"] == []
    notices = batch["before_first_use"]
    assert any("default budget" in text and "retrieval model" in text for text in notices)
    assert all("delegation" not in text for text in notices)


@pytest.mark.proves("local_application.each_command_is_one_call_span")
def test_a_first_use_goal_lets_its_agent_take_the_first_steps_and_ends_with_them(
    live: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    native_host_services: None,
) -> None:
    """A first use goal lets its agent take the first steps and ends with them; each command is
    one call span, the root of its own trace, live before it ends, over its Host steps, acting
    for its session and linked to that session's call before it; a call naming none is marked."""
    command = _session_commands(live, monkeypatch, capsys)  # each agent command in process
    log = history.data_root() / "machine" / "log.sqlite"
    with closing(sqlite3.connect(log)) as con:
        (before,) = con.execute("SELECT coalesce(max(seq), 0) FROM event").fetchone()

    cursor = _json(live, "/api/activity")["cursor"]
    plan = fixture_digest("unconfirmed plan")
    code, refused = command("network", "set", "--enabled", "true")
    assert code == 2 and refused["failure_code"] == "local_application.network_access_human_only"
    assert refused["person_questions"][0]["code"] == "network.workspace_access"
    code, refused = command("preparation", "confirm", "--plan", plan)
    assert code == 2 and _code(refused) == "workspace_preparation.human_confirmation_required"
    declaration = tmp_path / "first-use.json"
    declaration.write_text(json.dumps(FIRST_USE), encoding="utf-8")
    # The opening and the other session's retry stay separate agent processes, each with its own
    # session at start; the rest of the agent's commands answer in process.
    code, opened = _cli(live, "goal", "open", "--file", str(declaration))
    assert code == 0, opened
    assert opened["person_questions"][0]["code"] == "network.daily_updates"
    page = _json(live, f"/api/activity?after={cursor}")
    questions = [
        q
        for item in page["items"]
        for q in (item["payload"] or {}).get("subject", {}).get("person_questions", [])
    ]
    assert {q["code"] for q in questions if q["state"] == "ASKED"} == {
        "network.daily_updates",
        "network.workspace_access",
    }
    code, set_ = command("network", "set", "--enabled", "true")
    assert code == 0 and set_["status"] == "NETWORK_ACCESS", set_
    assert _network(live)
    code, confirmed = command("preparation", "confirm", "--plan", plan)
    assert _code(confirmed) != "workspace_preparation.human_confirmation_required", confirmed
    # A step the goal does not delegate stays the person's.
    code, storage = command("storage", "confirm", "--plan", plan)
    assert code == 2 and _code(storage) == "storage.human_confirmation_required"
    code, shown = command("goal", "show", opened["goal_id"])
    # The goal offers no revision of the person's sentence (the review at 118f6378), and its
    # record says its delegation and its end.
    assert "revise" not in shown["next_requests"]
    assert shown["record"]["delegation"]["active"] is True
    assert set(shown["record"]["delegation"]["steps"]) >= {"NETWORK_ACCESS_SET"}
    code, network = command("network", "show")
    assert network["set_by"]["delegation"] == f"first-use-goal:{opened['goal_id']}"
    code, decisions = command("decision", "list")
    first = next(d for d in decisions["decisions"] if d["kind"] == "FIRST_USE")
    assert first["next_requests"]["stop"]["operation"] == "GOAL_ABANDON"
    steps = shown["record"]["delegated_steps"]
    assert [s["operation"] for s in steps] == ["NETWORK_ACCESS_SET", "WORKSPACE_PREPARE_CONFIRM"]
    assert steps[0]["network_enabled"] is True
    again = tmp_path / "again.json"
    again.write_text(json.dumps({**FIRST_USE, "objective": "Another sentence."}), encoding="utf-8")
    code, second = command("goal", "open", "--file", str(again))
    assert code == 2 and second["failure_code"] == "goal.first_use_already_opened"
    code, reused = _cli(
        live, "goal", "open", "--file", str(declaration), session=OTHER_SESSION, traced=True
    )
    assert reused["goal_id"] == opened["goal_id"], reused  # the same sentence, another session
    code, ended = command("goal", "abandon", opened["goal_id"], "--reason", "Stopped")
    assert code == 0 and ended["state"] == "ABANDONED"
    assert not _network(live)
    code, refused = command("network", "set", "--enabled", "true")
    assert code == 2 and refused["failure_code"] == "local_application.network_access_human_only"
    assert refused["person_questions"][0]["code"] == "network.workspace_access"

    # Only owner-accepted replies count; delegation and refused attempts above do not. The daily
    # question was issued under the goal that has ended, so its answer now is refused by name;
    # each coded relay names the question its offer carried.
    offered = {
        q["code"]: q["question_id"]
        for q in (*opened["person_questions"], *refused["person_questions"])
        if "question_id" in q  # who reads keeps its own offer
    }
    for question_code, enabled, admitted in zip(
        ("network.daily_updates", "network.workspace_access", None),
        ("true", "false", "true"),
        (False, True, True),
        strict=True,
    ):
        code, accepted = command(
            "network",
            "set",
            "--enabled",
            enabled,
            "--person-said",
            "Yes." if enabled == "true" else "No.",
            "--asked",
            DAILY_NETWORK_ASK
            if question_code == "network.daily_updates"
            else refused["person_questions"][0]["words"],
            *(
                ("--question-code", question_code, "--question-id", offered[question_code])
                if question_code
                else ()
            ),
        )
        assert (code, _code(accepted)) == (
            (0, None) if admitted else (2, "person_confirmation.question_not_issued")
        ), accepted
    rows = _json(live, f"/api/activity?after={cursor}")["items"]
    records = [
        q
        for row in rows
        for q in (row["payload"] or {}).get("subject", {}).get("person_questions", [])
    ]
    assert [q["code"] for q in records if q["state"] == "ANSWERED"] == [
        "network.workspace_access",
    ]
    assert [q["code"] for q in records if q["state"] == "LEGACY_UNCODED"] == [None]
    for row in rows:
        for q in (row["payload"] or {}).get("subject", {}).get("person_questions", []):
            road = {} if q["state"] == "ASKED" else {"road": "conversation"}
            assert set(q) == {"code", "catalog_hash", "state", "references", *road}
            assert road.items() <= q.items()  # an answer names the road it came by, never who
            assert q["references"]["operation_ref"] == row["payload"]["operation_ref"]
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    from alphalattice.interface.local_application import cli

    assert cli.main(["--workspace", str(live.workspace), "network", "show"], serve=print) == 0
    capsys.readouterr()
    elsewhere = history.workspace_on_log(tmp_path / "elsewhere", "elsewhere")
    with monkeypatch.context() as scoped:  # the same session, at work in another workspace
        scoped.setitem(history._open, "workspace", elsewhere)
        now = time.time_ns() // 1000
        history.call(
            (ELSEWHERE[0], ELSEWHERE[1], None),
            now,
            {"command": "goal list", "gen_ai.conversation.id": SESSION},
            caller=("agent", SESSION),
            conversation=SESSION,
            ended=(now + 1, 0),
        )
        # The gap the split is proved on is the test's own: the session's next call there five
        # seconds on, so a fast machine's microsecond gaps between real calls decide nothing.
        resumed = now + 1 + PLANTED_GAP_US
        history.call(
            (PLANTED[0], PLANTED[1], None),
            resumed,
            {"command": "goal show", "gen_ai.conversation.id": SESSION},
            caller=("agent", SESSION),
            conversation=SESSION,
            ended=(resumed + 1, 0),
        )
        # a session the goal does not list: its call's start names the goal, and its end does not
        judging, who = (
            {"command": "strategy judge"},
            {"caller": ("agent", "b"), "conversation": "b"},
        )
        history.call(JUDGED, now, judging | {"goal_id": opened["goal_id"]}, **who)
        history.call(JUDGED, now, judging, **who, ended=(now + 1, 0))
    goal = history.goal_trace(opened["goal_id"], [SESSION])  # the session that worked for it
    assert not {ELSEWHERE[1], PLANTED[1]} & {call["span_id"] for call in goal["calls"]}
    native = native_first_use(SESSION, now + 1, resumed)  # the spike's records over that gap
    split = history.goal_trace(opened["goal_id"], [SESSION], native, workspace=elsewhere)
    ends = {call["span_id"]: call["ended_us"] for call in split["calls"]}
    assert ends[JUDGED[1]] == now + 1
    _assert_each_command_is_one_call(log, before, goal)
    first = split["agent"][0]
    assert (first["started_us"], first["ended_us"]) == (now + 1, resumed)
    shares = {
        kind: first[f"{kind}_seconds"] / first["seconds"]
        for kind in ("person", "tool", "model", "unattributed")
    }
    planted = {"person": 0.18, "tool": 0.14, "model": 0.46, "unattributed": 0.22}
    assert shares == pytest.approx(planted, abs=1e-3)
    assert split["breakdown"]["agent_split"] == "NATIVE_EVENTS"
    breakdown = goal["breakdown"]  # the Host's own calls
    # The share is wall time, so its size moves with the machine's load (the bound itself is proved
    # on a planted gap); the run reads it as the untraced part of its calls, each over the bound
    # flagged on its own.
    calls = goal["calls"]
    walls = [c["ended_us"] - c["started_us"] for c in calls]
    assert breakdown["untraced_share"] == pytest.approx(
        breakdown["untraced_seconds"] / breakdown["call_seconds"], abs=1e-5
    )
    flagged = [
        c
        for c, wall in zip(calls, walls, strict=True)
        if c["untraced_seconds"] * 1e6 > breakdown["untraced_bound"] * wall
    ]
    assert breakdown["untraced_flagged_calls"] == len(flagged)
    assert all(c.get("untraced_flagged") for c in flagged)
    assert_storage_places_known(live.workspace, history.data_root())


def _assert_each_command_is_one_call(log: Path, before: int, goal: Any) -> None:
    """Each CLI call the log holds after `before`: live then ended, its own trace's root unless its
    caller passed a TRACEPARENT, over its Host steps, acting for its session, linked to its
    previous call and in its goal's trace."""
    here = history.opened_log()[1]  # this Host's workspace; the log is the machine's
    history.close_history()  # commits the Host's batch
    with closing(sqlite3.connect(log)) as con:
        con.row_factory = sqlite3.Row
        rows = con.execute(
            "SELECT * FROM event WHERE seq > ? AND type IN ('cli.call', 'host.request')"
            " AND workspace_id = ? ORDER BY seq",
            (before, here),
        ).fetchall()
    calls = [row for row in rows if row["type"] == "cli.call"]
    ended = {row["span_id"]: row for row in calls if row["phase"] == "completed"}
    assert [row["span_id"] for row in calls if row["phase"] == "started"] == list(ended)
    passed = [row for row in ended.values() if row["parent_span_id"] is not None]
    assert [(row["trace_id"], row["parent_span_id"]) for row in passed] == [PASSED]
    assert json.loads(passed[0]["attrs"])["gen_ai.conversation.id"] == OTHER_SESSION
    assert len({row["trace_id"] for row in ended.values()}) == len(ended)
    steps = [row for row in rows if row["type"] == "host.request"]
    assert steps and all(
        ended[step["parent_span_id"]]["trace_id"] == step["trace_id"] for step in steps
    )
    assert all(step["actor_id"] == ended[step["parent_span_id"]]["actor_id"] for step in steps)
    attrs = {span: json.loads(row["attrs"]) for span, row in ended.items()}
    sessions = [attrs[span].get("gen_ai.conversation.id") for span in ended]
    assert set(sessions) == {SESSION, OTHER_SESSION, None} and sessions[-1] is None
    mine = [span for span in ended if attrs[span].get("gen_ai.conversation.id") == SESSION]
    links = [[f"{ended[span]['trace_id']}-{span}"] for span in mine[:-1]]
    assert [attrs[span].get("links") for span in mine] == [None, *links]
    assert {ended[span]["actor_id"] for span in mine} == {SESSION}
    assert attrs[mine[0]]["gen_ai.provider.name"] == "anthropic"
    traced = {call["span_id"] for call in goal["calls"]}
    assert set(mine) <= traced and not traced & (set(ended) - set(mine))
    assert goal["breakdown"]["agent_seconds"] > 0 and goal["agent"][0]["inferred"]
    assert (ended[list(ended)[-1]]["actor_kind"], attrs[list(ended)[-1]]["unattributed"]) == (
        "host",
        True,
    )


def test_the_first_use_deadline_names_the_hosts_local_moment(live, monkeypatch, host_local_clock):
    """The deadline is an instant in both clocks, never a bare UTC calendar day."""
    app = live.operations.goals
    monkeypatch.setattr(app, "clock", lambda: host_local_clock - timedelta(days=1))
    app.operate(Request(operation="GOAL_OPEN", goal_declaration=FIRST_USE), "EXTERNAL_AUTOMATION")
    goal = app.first_use()
    answer = app.record(goal)["delegation"]
    assert answer["ends_at"] == host_local_clock.isoformat()
    assert "2026-10-17 22:44" in answer["ends_at_reading"]
    assert "-0400" in answer["ends_at_reading"] and answer["ends_at"] in answer["ends_at_reading"]


def test_sec_source_consent_is_the_persons_outside_a_first_use(
    live: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Daily can restate the person's budget and receive the Host's install."""
    consent_file = live.workspace / CONSENT
    offered = ["--acquire-sec", "--entities", "MSFT", "AAPL", "--network-consent", "--install"]
    review = live.operations.review
    assert review is not None
    granted = None
    with monkeypatch.context() as offers:
        offers.setattr(review, "offered_installs", lambda: [offered])
        for label, standing, arguments, accepted in (
            ("no standing consent", False, ("3",), False),
            ("equal budget", True, ("3",), True),
            ("larger budget", True, ("5",), False),
            ("different document cap", True, ("3", "--documents", "599"), False),
            ("different byte cap", True, ("3", "--bytes", "2999999999"), False),
        ):
            if standing and granted is None:
                granted = live.operations.execute(
                    Request(operation="EVIDENCE_CONSENT_SET", evidence_documents_per_issuer=3),
                    caller="HUMAN",
                )
                assert granted["consent"]["actor"] == "HUMAN"
            before = consent_file.read_bytes() if standing else None
            code, envelope = _cli(
                live, "evidence-consent", "set", "--per-issuer", *arguments, envelope=True
            )
            answer = envelope["data"]
            if accepted:
                assert code == 0, (label, answer)
                assert granted is not None
                assert answer["consent"] == granted["consent"]
                assert answer["detail"] == worded(
                    "evidence_review.consent_in_force_since",
                    slots={"at": granted["consent"]["granted_at"]},
                )
                install = answer["next_requests"]["install"]
                assert install["operation"] == "EVIDENCE_INSTALL"
                assert shlex.split(install["evidence_setup"]) == offered
                rendered = command(install, prefix=())
                assert rendered and envelope["next_commands"]["install"].endswith(rendered)
            else:
                assert code == 2 and _code(answer) == "evidence_review.consent_human_only", (
                    label,
                    answer,
                )
            if standing:
                assert consent_file.read_bytes() == before
            else:
                assert not consent_file.exists()
    code, refused = _cli(live, "evidence", "install", INSTALL)
    assert code == 2 and refused["failure_code"] == "evidence_review.consent_human_only"
    # Each names its reason in the parser's own words (an unquoted path with a space hid it).
    for malformed, why in (
        ('--setup=--entities "AAPL', "closing quotation"),
        (INSTALL.removesuffix(" --install"), "--install"),
        ("--setup=--source-artifact-root D:/a b --install", "unrecognized arguments: b"),
    ):
        code, invalid = _cli(live, "evidence", "install", malformed)
        assert code == 2 and invalid["failure_code"] == "local_client.request_invalid", invalid
        assert why in invalid["reasons"]["evidence_setup"], invalid
    two = INSTALL.replace(" --network", " --source-artifact-root x --network")
    code, both = _cli(live, "evidence", "install", two)
    assert code == 2 and "--source-set-hash" in both["detail"], both
    code, admitted = _cli(live, "evidence", "install", INSTALL, *RELAY)
    assert code == 3 and admitted["status"] == "ADMITTED", admitted
    invalid = live.operations.execute(
        Request(operation="EVIDENCE_CONSENT_SET", evidence_documents_per_issuer=2), caller="HUMAN"
    )
    assert invalid["failure_code"] == "evidence_review.consent_budget_invalid"
    given = live.operations.execute(
        Request(operation="EVIDENCE_CONSENT_SET", evidence_documents_per_issuer=5), caller="HUMAN"
    )
    assert given["consent"]["actor"] == "HUMAN" and given["consent"]["documents_per_issuer"] == 5
    # Under the daily yes an agent sends only the Host's offered install, as it stands (the
    # review of ce85582b9); its own issuers are the person's, and a wrong budget is a refusal.
    code, own = _cli(live, "evidence", "install", INSTALL)
    assert code == 2 and _code(own) == "evidence_review.consent_human_only", own
    wide = INSTALL.replace(" --network", " --maximum-documents-per-issuer 50 --network")[8:]
    answer = live.operations.execute(
        Request(operation="EVIDENCE_INSTALL", evidence_setup=wide), caller="HUMAN"
    )
    assert answer["status"] in {"ADMITTED", "REFUSED"}, answer


@pytest.mark.parametrize("end", ["abandoned", "resumed-past-its-hours"])
def test_a_first_use_gives_the_default_sec_budget_until_its_end(
    live: Any, tmp_path: Path, monkeypatch, end: str
) -> None:
    """requirement: under the goal the agent gives the default budget, recorded as the goal's
    delegation, more is refused by name, and the goal's end takes the consent back, also where
    a new session resumes the first use under a goal of its own."""
    declaration = tmp_path / "first-use.json"
    declaration.write_text(json.dumps(FIRST_USE), encoding="utf-8")
    code, opened = _cli(live, "goal", "open", "--file", str(declaration))
    assert code == 0, opened
    code, given = _cli(live, "evidence-consent", "set", "--per-issuer", "3")
    assert code == 0 and given["consent"]["actor"] == f"first-use-goal:{opened['goal_id']}"
    code, wider = _cli(live, "evidence-consent", "set", "--per-issuer", "5")
    assert code == 2 and wider["failure_code"] == "evidence_review.consent_beyond_delegation"
    for beyond in ("--maximum-documents-per-issuer 5", "--analyst-timeout-seconds 30"):
        code, wider = _cli(
            live, "evidence", "install", INSTALL.replace(" --network", f" {beyond} --network")
        )
        assert code == 2 and wider["failure_code"] == "evidence_review.consent_beyond_delegation"
    if end == "abandoned":
        code, _ended = _cli(live, "goal", "abandon", opened["goal_id"], "--reason", "Stopped")
    else:
        later = live.clock() + timedelta(hours=FIRST_USE_HOURS)
        monkeypatch.setattr(live.operations.goals, "clock", lambda: later)
        code, resumed = _cli(
            live, "goal", "open", "--file", str(declaration), session=OTHER_SESSION
        )
        assert resumed["goal_id"] != opened["goal_id"], resumed
    assert code == 0
    code, shown = _cli(live, "evidence-consent", "show")
    assert code == 0 and shown["consent"]["actor"] == "DEFAULT"


def test_a_first_use_never_raises_the_persons_sec_consent(live: Any, tmp_path: Path) -> None:
    """regression: a delegated agent could replace the person's narrower consent with the
    default budget; the delegation gives nothing past what the person gave, unless relayed."""
    narrower = live.operations.execute(
        Request(
            operation="EVIDENCE_CONSENT_SET",
            evidence_documents_per_issuer=3,
            evidence_total_bytes=1_000_000_000,
        ),
        caller="HUMAN",
    )
    assert narrower["consent"]["total_bytes"] == 1_000_000_000
    declaration = tmp_path / "first-use.json"
    declaration.write_text(json.dumps(FIRST_USE), encoding="utf-8")
    code, opened = _cli(live, "goal", "open", "--file", str(declaration))
    assert code == 0, opened
    code, raised = _cli(
        live, "evidence-consent", "set", "--per-issuer", "3", "--bytes", "3000000000"
    )
    assert code == 2 and raised["failure_code"] == "evidence_review.consent_beyond_delegation"
    code, relayed = _cli(
        live, "evidence-consent", "set", "--per-issuer", "3", "--bytes", "3000000000", *RELAY
    )
    assert code == 0 and relayed["consent"]["total_bytes"] == 3_000_000_000, relayed
    command = ("evidence-consent", "set", "--per-issuer", "3", "--bytes", "3000000000", *RELAY)
    code, repeated = _cli(live, *command)
    assert code == 0 and repeated["consent"] == relayed["consent"], repeated
    granted_at = relayed["consent"]["granted_at"]
    assert (
        repeated["detail"]
        == f"The person's SEC consent at this budget has stood since {granted_at}."
    )
    assert relayed["detail"] == "The workspace's SEC consent was recorded at this budget."
    replacement = live.operations.execute(
        Request(
            operation="EVIDENCE_CONSENT_SET",
            evidence_documents_per_issuer=3,
            evidence_total_bytes=2_000_000_000,
        ),
        caller="HUMAN",
    )
    assert replacement["consent"]["total_bytes"] == 2_000_000_000, replacement
    code, displaced = _cli(live, *command)
    assert code == 2 and (_code(displaced) or "").partition(":")[0] == (
        "person_confirmation.already_used"
    ), displaced
    code, shown = _cli(live, "evidence-consent", "show")
    assert code == 0 and shown["consent"] == replacement["consent"]


@pytest.mark.proves("local_application.daily_yes_gives_the_sec_budget_it_names")
def test_the_daily_yes_gives_the_sec_budget_its_question_names(live: Any) -> None:
    """regression (Luna, 12-21): the daily question asks for the network and the default SEC
    budget, its yes was relayed as the network's request alone, and the next Daily asked again.
    An earlier release's yes still gives both; today's question is answered under its id."""
    asked = ("--asked", EARLIER_NETWORK_ASK)
    on = ("network", "set", "--enabled", "true", "--person-said", "Yes, both.")
    ask_again = ("evidence-consent", "set", "--per-issuer", "3")
    standing = {"documents_per_issuer": 3, "total_documents": 600, "total_bytes": 3_000_000_000}

    def consent() -> dict[str, Any]:
        found: dict[str, Any] = json.loads((live.workspace / CONSENT).read_text(encoding="utf-8"))
        return found

    # A yes to another question is the network's alone.
    code, answer = _cli(live, *on, "--asked", "May I use the network?")
    assert code == 0, answer
    assert not (live.workspace / CONSENT).exists()
    code, answer = _cli(live, *ask_again)
    assert code == 2 and _code(answer) == "evidence_review.consent_human_only", answer
    code, answer = _cli(live, *on, "--asked", DAILY_NETWORK_ASK)
    assert code == 2 and _code(answer) == "person_confirmation.question_id_required", answer
    # The daily yes is both, and the agent's restated consent is already in force.
    code, answer = _cli(live, *on, *asked)
    assert code == 0, answer
    assert consent() == {**standing, "actor": "HUMAN", "granted_at": answer["set_by"]["at"]}
    code, answer = _cli(live, *ask_again)
    assert code == 0 and answer["detail"] == worded(
        "evidence_review.consent_in_force_since", slots={"at": consent()["granted_at"]}
    ), answer
    # A larger budget the person gave is left as it is.
    live.operations.execute(
        Request(operation="EVIDENCE_CONSENT_SET", evidence_documents_per_issuer=5), caller="HUMAN"
    )
    assert _cli(live, *ask_again)[0] == 2 and consent()["documents_per_issuer"] == 5
    # A workspace an earlier version left with that yes and no consent reads it the same.
    (live.workspace / CONSENT).unlink()
    code, answer = _cli(live, *ask_again)
    assert code == 0 and consent()["actor"] == "HUMAN", answer
    # A stop said after it stands.
    off = ("network", "set", "--enabled", "false", "--person-said", "Stop.", *asked)
    assert _cli(live, *off)[0] == 0 and consent()["actor"] == "REVOKED"
    code, answer = _cli(live, *ask_again)
    assert code == 2 and consent()["actor"] == "REVOKED", answer


@pytest.mark.parametrize(
    "relayed",
    [
        False,
    ],
)
def test_the_persons_own_record_wins_over_a_first_uses_delegation(
    live: Any, tmp_path: Path, relayed: bool
) -> None:
    """regression (the review of a36e210c4): a delegated `network set` or consent overwrote the
    person's own record, a reopen was offered and taken after their stop, and their stop left
    SEC consent standing for the network's next opening."""

    def person(line: tuple[str, ...], **request: Any) -> None:
        if relayed:
            code, answer = _cli(live, *line, "--person-said", "Yes.", "--asked", "May I?")
            assert code == 0, answer
        else:
            live.operations.execute(Request(**request), caller="HUMAN")

    declaration = tmp_path / "first-use.json"
    declaration.write_text(json.dumps(FIRST_USE), encoding="utf-8")
    code, opened = _cli(live, "goal", "open", "--file", str(declaration))
    assert code == 0, opened
    consent, network_on = ("evidence-consent", "set", "--per-issuer", "3"), ("network", "set")
    person(consent, operation="EVIDENCE_CONSENT_SET", evidence_documents_per_issuer=3)
    person((*network_on, "--enabled", "true"), operation="NETWORK_ACCESS_SET", network_enabled=True)
    _cli(live, *consent), _cli(live, *network_on, "--enabled", "true")
    assert _cli(live, "evidence-consent", "show")[1]["consent"]["actor"] == "HUMAN"
    assert "delegation" not in _cli(live, "network", "show")[1].get("set_by", {})
    goal, delegation = (
        RequestProvenance(goal_id=opened["goal_id"]),
        f"first-use-goal:{opened['goal_id']}",
    )
    assert live.operations.goals.network_delegation(goal, "EXTERNAL_AUTOMATION") == delegation
    stop = (*network_on, "--enabled", "false")
    person(stop, operation="NETWORK_ACCESS_SET", network_enabled=False)
    _cli(live, *network_on, "--enabled", "true")
    shown = network_access(live.workspace, environment={}, now=live.clock()).body(
        delegation=delegation
    )
    assert not _network(live) and shown["next_action"] == "ASK_A_PERSON_TO_ALLOW_NETWORK_ACCESS"
    # The same day's Evidence review offers the person's one-line ask, never a delegated set
    # (the review of a28b30c73: it still offered the default budget as the agent's to give).
    ways = {
        "source_ways": source_ways(
            live.workspace, entities=None, book=None, delegation=delegation, now=live.clock()
        )
    }
    assert "next_requests" not in ways["source_ways"], ways
    assert short_source_action(ways, delegation) == (
        "ASK_FOR_OFFICIAL_ACQUISITION_OR_A_COVERING_PACKAGE"
    )
    offered = {"source_ways": {"next_requests": {}}}
    assert short_source_action(offered, delegation) == "ACQUIRE_UNDER_THE_FIRST_USE_DELEGATION"
    assert short_source_action(offered, "tryout-goal:G") == "ACQUIRE_UNDER_THE_TRIALS_DELEGATION"
    code, again = _cli(live, *consent)
    assert code == 2 and again["failure_code"] == "evidence_review.consent_beyond_delegation"
    assert _cli(live, "goal", "abandon", opened["goal_id"], "--reason", "Stopped")[0] == 0
    assert not _network(live)
    assert _cli(live, "evidence-consent", "show")[1]["consent"]["actor"] == "REVOKED"


@pytest.mark.proves("composition.a_first_uses_questions_are_issued_once")
def test_the_openings_questions_are_issued_by_the_write_that_offers_them(
    live: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing is issued before the goal admits its preparation, nor by a Host that stopped before
    its offers were queued; the retry issues them by their own ids, and no later call does."""
    monkeypatch.chdir(live.workspace.parent)  # isolate the Host's project discovery from dogfood
    store = live.operations.goals.store
    opening = Request(operation="GOAL_OPEN", goal_declaration=FIRST_USE, opening_asks=True)

    def opened() -> dict[str, Any]:
        answer: dict[str, Any] = live.operations.execute(opening, caller="HUMAN")
        return answer

    first = opened()
    goal = UUID(first["goal_id"])
    assert len(first["person_questions"]) == 1 and first["opening_asks"] is False
    store.attribute(goal, {"operation": "WORKSPACE_PREPARE_CONFIRM", "task_id": "t-1"})
    with monkeypatch.context() as stopping:
        stopping.setattr(store.decisions, "ask_all", Mock(side_effect=SystemExit))
        with pytest.raises(SystemExit):
            opened()
    assert not any(ASKED in entry for entry in store.attributed(goal))

    issued = opened()
    assert issued["opening_asks"] is True and opened()["opening_asks"] is False
    (record,) = [entry[ASKED] for entry in store.attributed(goal) if ASKED in entry]
    assert sorted(record) == sorted(q["question_id"] for q in issued["person_questions"])


@pytest.mark.parametrize("said", ["yes", "yes-read-it-yourself", "no"])
def test_the_daily_yes_relayed_as_offered_outlives_the_first_use(
    live: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    setup_done: dict[str, str],
    tmp_path: Path,
    said: str,
) -> None:
    """Follow the one answer's offered relays, in order: after a yes its review asks nothing,
    and after a no it asks who reads."""
    monkeypatch.chdir(live.workspace.parent)  # isolate the Host's project discovery from dogfood
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    _, answer = _cli(
        live, "first-use", "prepare", "--sentence", "A book.", "--date", "2026-10-09", envelope=True
    )
    first = answer["data"]
    assert answer["workbench"]["launch_url"].startswith(live.url.rstrip("/") + "/launch?key=")
    from alphalattice.interface.local_application.goals import (
        FIRST_USE_ANALYST_MINUTES,
        first_use_asks,
    )

    body = first["first_use"]
    [question], [item] = body["person_questions"], body["ask_now"]
    [codex] = first_use_asks(item["relay"][0][0][:1], [], [question], vendor="codex")["ask_now"]
    for batch, fields, words in (
        (codex, {"title", "options"}, "title"),
        (item, {"header", "question", "multiSelect", "options"}, "question"),
    ):
        assert batch["kind"] == question["code"] == "network.daily_updates"
        assert batch["prompt"][words] == question["words"]
        assert batch["prompt_zh"][words] == question["words_zh"]
        assert set(batch["prompt"]) == fields and len(batch["prompt"]["options"]) == 2
        # One command an answer: it names the question by its id, and holds none of its words.
        assert [
            [line[line.index("decision") :] for line in option] for option in batch["relay"]
        ] == [
            [
                [
                    *("decision", "answer", "--decision", question["question_id"]),
                    *("--answer", choice, "--person-said", "<their words>"),
                ]
            ]
            for choice in ("approve", "decline")
        ]
    watch = body["before_first_use"][0]
    assert "workbench link" in watch and "http://" not in watch
    yes, no = item["relay"]
    command = _session_commands(live, monkeypatch, capsys)
    network_on = ("network", "set", "--enabled", "true")
    code, delegated = command(*yes[0][1 : yes[0].index("decision")], *network_on)
    assert code == 0 and "daily_question" in delegated, delegated
    agreed = said != "no"
    here = [item["yes_but"]["you_read_the_filings_yourself"]] if "yourself" in said else []
    words = "Yes." if said == "yes" else "Yes, but you read them." if agreed else "No, thanks."
    for offered in [*yes, *here] if agreed else no:
        line = [words if arg == "<their words>" else arg for arg in offered[1:]]
        code, read = command(*line)
        assert code == 0, (line, read)
        row = _json(live, "/api/activity")["items"][-1]
        asked = row["person_questions"][0]
        assert (asked["code"], asked["state"]) == ("network.daily_updates", "ANSWERED")
    # The committee was not asked about, and stays off on later dates until the person asks.
    assert command("workspace", "show")[1]["committee_daily"]["committee_daily"] == "UNANSWERED"
    saved = evidence_review_bundles.analyst_reading_record(live.workspace)
    mode = "IN_SESSION" if here else "SUBAGENTS"
    if agreed:
        assert (saved["mode"], saved["answered_for"], saved["standing"]) == (mode, 512, True)
        assert saved["estimated_minutes"] == FIRST_USE_ANALYST_MINUTES
        # regression (12-23): the opening told a new person "up to 220 minutes", its answer's
        # ceiling; neither the question nor the choice read back names it.
        assert str(FIRST_USE_ANALYST_MINUTES) not in question["words"] + question["words_zh"]
        assert not re.search(r"\d", evidence_review_bundles.analyst_standing_words(saved))
    else:
        assert saved is None
    # These are the briefing totals after the source decision, at the review's request boundary.
    request = tmp_path / "final-bundles.json"
    sized = {"operation": "ANALYST_READS", "analyst_reads_bundles": 12}
    sized |= {"analyst_reads_bytes": 1_775_004, "bundle_directory": str(tmp_path / "review")}
    request.write_text(json.dumps(sized), encoding="utf-8")
    goal = live.operations.goals.first_use()
    if said == "yes":
        # A later collection within the answer's limits reads it as the workspace's standing
        # choice: nothing is asked, and its answer names the choice it read.
        code, later = command(*saved_request_line(request))
        assert code == 0 and "person_questions" not in later, later
        assert later["standing_choice"].startswith("The person's standing choice, given in first")
    from alphalattice.control.product_host.composition.roads import ROAD_STEP, RoadStepContext

    road_id = "first-use-review-road"
    live.operations.goals.store.attribute(goal.goal_id, {"review_road": road_id})
    road = ROAD_STEP.set(RoadStepContext(road_id, None))
    sender = REQUEST_PROVENANCE.set(RequestProvenance("claude-code", SESSION, str(goal.goal_id)))
    try:
        offered = live.operations.execute(Request(**sized), caller="EXTERNAL_AUTOMATION")
    finally:
        REQUEST_PROVENANCE.reset(sender)
        ROAD_STEP.reset(road)
    if here:
        assert offered["next_action"] == "REPORT_ANALYST_READING_LIMIT", offered
        assert "300,000-byte" in offered["detail"]
        assert offered["next_requests"]["reading"] == {"operation": "ANALYST_READS"}
    elif agreed:
        assert offered["analyst_reads"] == mode, offered
    assert ("person_questions" in offered) is (not agreed), offered  # a no: before any helper
    # A no leaves this first use the network its own delegation opened, until it ends.
    assert _network(live)
    assert command("goal", "abandon", str(goal.goal_id), "--reason", "Done")[0] == 0
    day_two = network_access(live.workspace, environment={}, now=live.clock() + timedelta(days=1))
    assert (day_two.allowed, day_two.persons) == (agreed, agreed)
    if agreed:
        assert day_two.set_by["words"] == words
        assert command("evidence-consent", "show")[1]["consent"]["actor"] == "HUMAN"


def _own_relay(offer: list[str]) -> list[str]:
    """The daily yes's first request relayed by itself, as an earlier release's offer had it."""
    return [*offer[: offer.index("decision")], *DAILY_NETWORK_RELAY[0]]


def _assert_question_id_recovery(
    live: Any,
    case: str,
    refusal: str | None,
    asked: dict[str, Any],
    offered: dict[str, Any],
) -> None:
    """A refused relay reads only the open questions of its goal and session."""
    analyst = case in {"id_typo_analyst", "id_same_words_twice", "id_another_goal", "id_settled"}
    code = "review.analyst_reads" if analyst else "network.daily_updates"
    question = asked[code]
    qid = question["question_id"]
    typo = qid[:-1] + ("0" if qid[-1] != "0" else "1")
    words = "Yes, that's what I want."
    offer = offered[code]["relay"][0][0]
    offer = offer if analyst else _own_relay(offer)
    original = [words if value == "<their words>" else value for value in offer[1:]]
    if "--question-id" not in original:
        original.extend(_named(question))
    shown = question["words_zh"] if case == "id_typo_network_zh" else question["words"]
    if case == "id_other_words":
        shown = "May I fetch something else?"
    if "--asked" in original:
        at = original.index("--asked")
        original = original[:at] + original[at + 2 :]
    if case != "id_no_asked":
        original.extend(("--asked", shown))

    goals = live.operations.goals
    goal_id = str(goals.first_use().goal_id)
    if case in {"id_none_open", "id_another_goal", "id_settled"}:
        assert _cli(live, *original)[0] == 0
    pending = [qid]
    if case in {"id_same_words_twice", "id_another_goal", "id_settled"}:
        if case == "id_another_goal":
            another = live.operations._open_session_goal(
                "EXPERIENCE_RECALL", RequestProvenance(vendor="claude-code", session=OTHER_SESSION)
            )
            assert another is not None
            goal_id = str(another.goal_id)
        alternate = {
            **EARLIER_READING,
            "first_use_analyst_question": False,
            "analyst_review": "other-review",
        }
        other = goals.store.decisions.ask(
            "question",
            "ANALYST_READS",
            alternate,
            attended=True,
            key=question_key(code, goal_id, SESSION, road="other-review"),
        )
        pending.append(str(other.id))
    active_goal = goals.first_use().goal_id
    before = goals.store.attributed(active_goal)
    wrong = original.copy()
    if case != "id_settled":
        wrong[wrong.index("--question-id") + 1] = typo
    exit_code, envelope = _cli(live, *wrong, envelope=True)
    data = envelope["data"]
    assert (exit_code, _code(data)) == ((2, refusal) if refusal else (0, None)), data
    assert goals.store.attributed(active_goal) == before
    if case == "id_settled":  # the same answer again, while it stands: read back, nothing recorded
        assert data["analyst_reads"] == "SUBAGENTS"
        assert data["detail"] == worded("person_confirmation.already_stands")
        return

    if case.startswith("id_typo_"):
        retry = shlex.split(envelope["next_commands"]["relay"])
        operation = original[0]
        retried = retry[retry.index(operation) :]
        assert retried[retried.index("--question-id") + 1] == qid
        assert retried[retried.index("--person-said") + 1] == words
        assert retried[retried.index("--asked") + 1] == shown
        assert qid in data["detail"]
        result = spawn.run(
            retry,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
            env={
                **os.environ,
                "CLAUDE_CODE_SESSION_ID": SESSION,
                "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"],
            },
        )
        assert result.returncode == 0, (result.stdout, result.stderr)
    elif case in {"id_same_words_twice", "id_other_words", "id_no_asked"}:
        assert envelope["next_commands"] is None
        assert set(envelope["next_templates"]) == set(pending)
        for candidate, template in envelope["next_templates"].items():
            assert candidate in template["command"]
            assert words not in template["command"]
    else:
        assert envelope["next_commands"] is None
        assert envelope["next_templates"] is None
        assert data["detail"] == worded("person_confirmation.no_open_questions")


COMMITTEE_SHOWN = "你希望每日更新也召集委员会吗\uff1f"  # its fullwidth question mark
"""The committee question in an agent's own words, as a 0.2.13 Daily asked it."""
COMMITTEE_YES = ("committee", "daily", "--enabled", "true", "--person-said", "yes")
"""That Daily's relay: a bare yes under the registered code, naming no question the Host issued."""


def _named(question: dict[str, Any]) -> tuple[str, ...]:
    """The relay's name for an offered question: its id, when the offer carries one."""
    return ("--question-id", question["question_id"]) if "question_id" in question else ()


@pytest.mark.proves("local_application.a_coded_answer_matches_an_open_host_question")
@pytest.mark.parametrize(
    ("case", "refusal"),
    [
        ("open", None),
        ("unnamed", "person_confirmation.question_id_required"),
        ("answered", "person_confirmation.question_answered"),
        ("never_offered", "person_confirmation.question_not_issued"),
        ("another_answers_request", "person_confirmation.question_answered"),
        ("held", "person_confirmation.question_answered"),
        ("analyst_reads", None),
        ("id_typo_network_en", "person_confirmation.question_not_issued"),
        ("id_typo_network_zh", "person_confirmation.question_not_issued"),
        ("id_typo_analyst", "person_confirmation.analyst_offer_changed"),
        ("id_same_words_twice", "person_confirmation.analyst_offer_changed"),
        ("id_other_words", "person_confirmation.question_not_issued"),
        ("id_no_asked", "person_confirmation.question_not_issued"),
        ("id_another_goal", "person_confirmation.analyst_offer_changed"),
        ("id_settled", None),
        ("id_none_open", "person_confirmation.question_not_issued"),
        ("after_its_report", None),
        ("relay_id_after_report", None),
        ("relay_code_after_report", "person_confirmation.question_id_required"),
        ("relay_both_after_report", None),
        ("relay_wrong_code", "person_confirmation.question_mismatch"),
        ("relay_other_session", "person_confirmation.question_not_issued"),
        ("relay_network_id", None),
        ("relay_under_other_goal", None),
        ("relay_typo_without_code", "person_confirmation.question_not_issued"),
        ("workspace_daily_after_goal", None),
        ("first_daily_answer", None),
        ("change_daily_answer", None),
        ("old_daily_question_id", "person_confirmation.question_answered"),
        ("same_daily_words", "person_confirmation.already_used"),
        ("wrong_question_id", "person_confirmation.question_not_issued"),
        ("abandoned", "person_confirmation.question_not_issued"),
        ("another_session", "person_confirmation.question_not_issued"),
        ("another_workspace", "person_confirmation.question_not_issued"),
        ("another_question", "person_confirmation.question_not_issued"),
    ],
)
def test_a_coded_answer_is_admitted_only_against_the_hosts_open_question(
    live: Any,
    monkeypatch: pytest.MonkeyPatch,
    setup_done: dict[str, str],
    tmp_path: Path,
    case: str,
    refusal: str | None,
) -> None:
    """A coded answer is admitted only against the Host's open question, the committee question
    of its session's completed first use included, and recorded with the words shown beside
    the registered words; any other is refused by name, the setting kept."""
    from alphalattice.control.product_host.composition.committee import (
        committee_daily,
        set_daily,
        standing_daily,
    )

    monkeypatch.chdir(live.workspace.parent)  # isolate the Host's project discovery from dogfood
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    if case == "workspace_daily_after_goal":
        goal = live.operations._open_session_goal(
            "EXPERIENCE_RECALL", RequestProvenance(vendor="claude-code", session=SESSION)
        )
        assert goal is not None
        named = ("--goal", str(goal.goal_id))
        code, offered = _cli(
            live, "--view", "compact", *named, "committee", "ask-daily", envelope=True
        )
        assert code == 0, offered
        (question,) = offered["data"]["person_questions"]
        short = question["question_id"]
        assert len(short) == 12
        for name in ("ask", "set"):
            assert "--goal" not in shlex.split(offered["next_commands"][name])
        _, full = _cli(live, *named, "committee", "ask-daily")
        assert full["person_questions"][0]["question_id"].startswith(short)

        relay = (*COMMITTEE_YES, "--question-id", short)
        code, denied = _cli(live, *named, *relay, session=OTHER_SESSION)
        assert (code, _code(denied)) == (2, "person_confirmation.question_not_issued")
        assert _cli(live, "goal", "abandon", named[1], "--reason", "Stopped")[0] == 0
        code, settled = _cli(live, *named, *relay)
        assert (code, settled["committee_daily"]) == (0, "ON")

        code, offered = _cli(
            live, "--view", "compact", *named, "committee", "ask-daily", envelope=True
        )
        assert code == 0, offered
        (question,) = offered["data"]["person_questions"]
        assert all("--goal" not in shlex.split(line) for line in offered["next_commands"].values())
        directions = question["way_on"]
        question_ids = []
        for language in ("en", "zh-CN"):
            found = re.search(r"--question-id ([0-9a-f-]+)", directions[language])
            assert found, directions
            question_ids.append(str(UUID(found[1])))
        assert question_ids[0] == question_ids[1]
        assert question_ids[0].startswith(question["question_id"])
        code, settled = _cli(
            live,
            "committee",
            "daily",
            "--enabled",
            "false",
            "--person-said",
            "No",
            "--question-id",
            question_ids[0],
        )
        assert (code, settled["committee_daily"]) == (0, "OFF")
        return
    if case in {
        "first_daily_answer",
        "change_daily_answer",
        "old_daily_question_id",
        "same_daily_words",
    }:

        def ask_daily() -> str:
            exit_code, offered_again = _cli(live, "committee", "ask-daily")
            assert exit_code == 0, offered_again
            (offered_question,) = offered_again["person_questions"]
            assert offered_question["code"] == "committee.daily"
            return str(offered_question["question_id"])

        def daily(question_id: str, enabled: str, words: str) -> tuple[int, dict[str, Any]]:
            return _cli(
                live,
                "committee",
                "daily",
                "--enabled",
                enabled,
                "--person-said",
                words,
                "--question-code",
                "committee.daily",
                "--question-id",
                question_id,
            )

        first_id = ask_daily()
        assert ask_daily() == first_id
        assert committee_daily(live.workspace) is None
        yes, no = "Yes, convene it.", "No, use the PM's view."
        exit_code, settled = daily(first_id, "true", yes)
        assert (exit_code, settled["committee_daily"]) == (0, "ON"), settled
        expected = [(first_id, yes)]
        if case == "same_daily_words":
            exit_code, duplicate = daily(first_id, "true", yes)
            assert (exit_code, duplicate["committee_daily"]) == (0, "ON"), duplicate
            assert duplicate["detail"].endswith("Do not ask them again.")
            with patch.object(
                Path, "read_text", autospec=True, side_effect=Path.read_text
            ) as reads:
                assert standing_daily(live.workspace, enabled=True) is not None
            assert reads.call_count == 1  # compared and answered from one read
            set_daily(live.workspace, enabled=False, relayed_by=None)
            exit_code, duplicate = daily(first_id, "true", yes)
            assert exit_code == 2 and str(_code(duplicate)).partition(":")[0] == refusal
            assert committee_daily(live.workspace) is False
        if case in {"change_daily_answer", "old_daily_question_id"}:
            second_id = ask_daily()
            assert second_id != first_id and ask_daily() == second_id
            assert committee_daily(live.workspace) is True
            exit_code, changed = daily(second_id, "false", no)
            assert (exit_code, changed["committee_daily"]) == (0, "OFF"), changed
            expected.append((second_id, no))
            if case == "old_daily_question_id":
                assert ask_daily() not in {first_id, second_id}
                exit_code, old = daily(second_id, "true", yes)
                assert (exit_code, _code(old)) == (2, refusal), old
                assert "alphalattice committee ask-daily" in old["detail"]
                assert committee_daily(live.workspace) is False
        decisions = live.operations.goals.store.decisions.path
        with closing(sqlite3.connect(decisions)) as ledger:
            rows = ledger.execute(
                "SELECT id, answer FROM decision WHERE kind = 'question' AND answer IS NOT NULL "
                "AND json_extract(request, '$.code') = 'committee.daily' ORDER BY rowid"
            ).fetchall()
        assert rows == expected
        return
    if case == "never_offered":  # the person said no before this goal opened, as in that Daily
        set_daily(live.workspace, enabled=False, relayed_by=None)
    _, answer = _cli(live, "first-use", "prepare", "--sentence", "A book.", "--date", "2026-10-09")
    offered = {item["kind"]: item for item in answer["first_use"]["ask_now"]}

    def relay(
        kind: str,
        option: int,
        words: str,
        *more: str,
        goal: bool = True,
        session: str = SESSION,
        omit: tuple[str, ...] = (),
        envelope: bool = False,
    ) -> tuple[int, dict[str, Any]]:
        line = [
            words if arg == "<their words>" else arg for arg in offered[kind]["relay"][option][0]
        ][1:]
        for flag in omit if goal else (*omit, "--goal"):
            if flag in line:
                start = line.index(flag)
                line = line[:start] + line[start + 2 :]
        return _cli(live, *line, *more, session=session, envelope=envelope)

    asked = {q["code"]: q for q in answer["first_use"]["person_questions"]}
    if case != "never_offered":
        questions, relays = asked_by_an_earlier_release(live, SESSION)
        asked |= questions
        offered |= relays
    if case.startswith("id_"):
        _assert_question_id_recovery(live, case, refusal, asked, offered)
        return
    if case == "relay_under_other_goal":
        question = asked["network.daily_updates"]
        trail = live.operations.goals
        first = trail.first_use()
        other = live.operations._open_session_goal(
            "EXPERIENCE_RECALL", RequestProvenance(vendor="claude-code", session=SESSION)
        )
        assert first is not None and other is not None and first.goal_id != other.goal_id
        trail.store.bind(GoalSession(vendor="claude-code", session_id=SESSION), other.goal_id)
        offer = offered["network.daily_updates"]["relay"][0]
        offer[0] = [*_own_relay(offer[0]), *_named(question)]
        words = "Yes, you may read daily sources."
        exit_code, kept = relay(
            "network.daily_updates", 0, words, "--goal", str(other.goal_id), goal=False
        )
        assert (exit_code, _code(kept)) == (0, None), kept
        assert json.loads((live.workspace / CONSENT).read_text("utf-8"))["actor"] == "HUMAN"
        with closing(sqlite3.connect(trail.store.decisions.path)) as ledger:
            assert ledger.execute(
                "SELECT answer FROM decision WHERE id = ?", (question["question_id"],)
            ).fetchone() == (words,)
        return
    if case in {"relay_network_id", "relay_typo_without_code"}:
        question = asked["network.daily_updates"]
        offer = offered["network.daily_updates"]["relay"][0]
        offer[0] = [*_own_relay(offer[0]), *_named(question)]
        words = "Yes, keep it up to date."
        if case == "relay_typo_without_code":
            qid = question["question_id"]
            typo = qid[:-1] + ("0" if qid[-1] != "0" else "1")
            exit_code, refused = relay(
                "network.daily_updates",
                0,
                words,
                "--question-id",
                typo,
                "--asked",
                question["words_zh"],
                omit=("--question-code", "--asked"),
                envelope=True,
            )
            assert (exit_code, _code(refused["data"])) == (2, refusal), refused
            assert not (live.workspace / CONSENT).exists()
            command = shlex.split(refused["next_commands"]["relay"])
            assert "--question-code" not in command
            assert command[command.index("--question-id") + 1] == qid
            assert _cli(live, *command[command.index("evidence-consent") :])[0] == 0
        else:
            exit_code, accepted = relay(
                "network.daily_updates", 0, words, omit=("--question-code", "--asked")
            )
            assert (exit_code, _code(accepted)) == (0, None), accepted
        assert json.loads((live.workspace / CONSENT).read_text("utf-8"))["actor"] == "HUMAN"
        goal = live.operations.goals.first_use()
        assert any(
            entry.get("relayed", {}).get("question") == question["words"]
            and entry["relayed"]["words"] == words
            for entry in live.operations.goals.store.attributed(goal.goal_id)
        )
        return
    if case == "open":
        exit_code, repeated = _cli(live, "committee", "ask-daily")
        assert exit_code == 0, repeated
        (repeated_question,) = repeated["person_questions"]
        assert repeated_question["question_id"] == asked["committee.daily"]["question_id"]
    named_daily = {
        "relay_id_after_report": ("--question-code", "--asked"),
        "relay_code_after_report": ("--question-id", "--asked"),
        "relay_both_after_report": ("--asked",),
        "relay_wrong_code": ("--question-code", "--asked"),
        "relay_other_session": ("--question-code", "--asked"),
    }
    late = {
        *named_daily,
        "after_its_report",
        "wrong_question_id",
        "abandoned",
        "another_session",
        "another_workspace",
    }
    if case in late | {"another_question"}:
        goals = live.operations.goals
        first = goals.first_use()
        if case == "abandoned":
            assert _cli(live, "goal", "abandon", str(first.goal_id), "--reason", "Stopped")[0] == 0
        else:  # its report is delivered and its goal completed before the person answers
            now = goals.clock()
            submitted = GoalSubmission(
                outcome="NOT_ACHIEVED",
                summary="Reported.",
                criteria=tuple(
                    {"criterion_id": c.criterion_id, "answer": "NOT_ASSESSED", "note": "Reported."}
                    for c in first.declaration.criteria
                ),
            )
            completed = {k: getattr(first, k) for k in type(first).model_fields if k != "goal_hash"}
            completed |= {
                "parent_hash": first.goal_hash,
                "revision": first.revision + 1,
                "recorded_at": now,
                "change_reason": "Completed with its report.",
                "state": "COMPLETE",
                "submission": submitted,
                "completion": GoalCompletion(checked_at=now, request_count=0),
            }
            goals.store.publish(Goal.seal(**completed), first.goal_hash)
        if case == "another_question":  # the opening's network question does not outlive it
            code, kept = relay("network.daily_updates", 0, "好", goal=False)
            assert (code, _code(kept)) == (2, refusal), kept
            assert not _network(live)
            return
        if case in named_daily:
            session = OTHER_SESSION if case == "relay_other_session" else SESSION
            before = goals.store.goal_ids()
            words = "No, please keep it off."
            if case in {"relay_wrong_code", "relay_other_session"}:
                operation = {"operation": "COMMITTEE_DAILY_SET", "committee_daily_enabled": False}
                question = asked["committee.daily"]
                confirmation = {
                    "question": None,
                    "words": words,
                    "question_id": question["question_id"],
                    "decision_hash": decision_hash(operation),
                }
                if case == "relay_wrong_code":
                    open_goal = live.operations._open_session_goal(
                        "EXPERIENCE_RECALL",
                        RequestProvenance(vendor="claude-code", session=session),
                    )
                    assert open_goal is not None
                    before = goals.store.goal_ids()
                    confirmation |= {
                        "question": question["words"],
                        "question_code": "network.daily_updates",
                    }
                else:
                    # The resolver itself may not read another session's answer as this one's.
                    from alphalattice.interface.local_application.questions import (
                        PersonConfirmation,
                    )

                    request = Request(
                        operation="COMMITTEE_DAILY_SET",
                        committee_daily_enabled=False,
                        person_confirmation=PersonConfirmation.model_validate(confirmation),
                    )
                    with pytest.raises(ValueError, match=str(refusal)):
                        goals.identify_relay(
                            request,
                            "EXTERNAL_AUTOMATION",
                            RequestProvenance(vendor="claude-code", session=session),
                            live.operations.roads.asks,
                        )
                path = tmp_path / "named-relay.json"
                relay_offer = {**operation, "person_confirmation": confirmation}
                if case == "relay_wrong_code":
                    path.write_text(json.dumps({"next_requests": {"relay": relay_offer}}))
                    line = ["committee", "daily", "--from", str(path)]
                else:
                    path.write_text(json.dumps(relay_offer))
                    line = saved_request_line(path)
                exit_code, result = _cli(live, *line, session=session)
            else:
                exit_code, result = relay(
                    "committee.daily", 1, words, goal=False, session=session, omit=named_daily[case]
                )
            assert (exit_code, _code(result)) == ((0, None) if refusal is None else (2, refusal)), (
                result
            )
            assert committee_daily(live.workspace) is (False if refusal is None else None)
            assert goals.store.goal_ids() == before
            return
        question_override: tuple[str, ...] = ()
        if case == "wrong_question_id":
            question_override = _named(asked["network.daily_updates"])
        if case == "another_workspace":  # issued there under this session and first use's key:
            # only the workspace fence refuses it, and it stays open there
            other = goal_store(tmp_path / "elsewhere" / "artifacts", "elsewhere").decisions
            key = question_key("committee.daily", str(first.goal_id), SESSION)
            issued = other.ask(
                "question", "GOAL_OPEN", asked["committee.daily"], attended=True, key=key
            )
            question_override = ("--question-id", str(issued.id))
        session = OTHER_SESSION if case == "another_session" else SESSION
        owner = GoalSession(vendor="claude-code", session_id=session)
        if case == "after_its_report":
            open_goal = live.operations._open_session_goal(
                "EXPERIENCE_RECALL", RequestProvenance(vendor="claude-code", session=session)
            )
            assert open_goal is not None and goals.store.bound(owner) == open_goal
            other_goal = live.operations._open_session_goal(
                "AGENT_BUNDLE_PREPARE",
                RequestProvenance(vendor="claude-code", session=OTHER_SESSION),
            )
            assert other_goal is not None and other_goal.goal_id != open_goal.goal_id
            before = goals.store.attributed(other_goal.goal_id)
            code, wrong_goal = relay(
                "committee.daily", 1, "?", "--goal", str(other_goal.goal_id), session=OTHER_SESSION
            )
            assert (code, _code(wrong_goal)) == (2, "person_confirmation.question_not_issued")
            assert goals.store.attributed(other_goal.goal_id) == before
            assert goals.store.bound(owner) == open_goal
            assert committee_daily(live.workspace) is None
        prior_goals, prior_binding = goals.store.goal_ids(), goals.store.bound(owner)
        named_goal = ("--goal", str(first.goal_id))
        if case == "after_its_report":
            assert (
                _cli(
                    live,
                    "goal",
                    "abandon",
                    str(other_goal.goal_id),
                    "--reason",
                    "Stopped",
                    session=OTHER_SESSION,
                )[0]
                == 0
            )
            prior_goals, prior_binding = goals.store.goal_ids(), goals.store.bound(owner)
            code, offered_again = _cli(live, *named_goal, "committee", "ask-daily")
            assert code == 0, offered_again
            (seen_again,) = offered_again["person_questions"]
            assert seen_again["question_id"] == asked["committee.daily"]["question_id"]
            named_goal = ("--goal", str(other_goal.goal_id))
        if case == "abandoned":
            code, closed = relay("committee.daily", 1, "?", *named_goal)
            assert (code, _code(closed)) == (2, "goal.closed_open_a_follow_up"), closed
            named_goal = ()
        code, kept = relay(
            "committee.daily",
            1,
            "否",
            *named_goal,
            *question_override,
            session=session,
        )
        assert (code, _code(kept)) == ((0, None) if refusal is None else (2, refusal)), kept
        assert committee_daily(live.workspace) is (False if refusal is None else None)
        if case in {"wrong_question_id", "after_its_report"}:
            assert goals.store.goal_ids() == prior_goals
            assert goals.store.bound(owner) == prior_binding
        if case == "another_workspace":
            assert other.pending_question(key, "GOAL_OPEN") is not None
        if refusal is None:  # recorded once: a second answer to it is refused by name
            code, again = relay("committee.daily", 0, "还是召集吧", goal=False)
            assert (code, _code(again)) == (2, "person_confirmation.question_answered"), again
        return
    if case == "held":  # a second relay of one question, before the first one's decision runs
        from alphalattice.interface.local_application.questions import PersonConfirmation

        goals, goal = live.operations.goals, live.operations.goals.first_use()
        question = asked["committee.daily"]
        held = RequestProvenance(vendor="claude-code", session=SESSION)

        def admit(enabled: bool) -> dict[str, object]:
            request = Request(operation="COMMITTEE_DAILY_SET", committee_daily_enabled=enabled)
            said = PersonConfirmation(
                question=question["words"],
                words="Yes." if enabled else "No.",
                question_code="committee.daily",
                question_id=question.get("question_id"),
                decision_hash=decision_hash(
                    {f.name: getattr(request, f.name) for f in dataclass_fields(request)}
                ),
            )
            admitted = goals.relayed(
                replace(request, person_confirmation=said), "EXTERNAL_AUTOMATION", goal, held
            )
            assert admitted is not None
            return admitted

        first = admit(True)
        with pytest.raises(ValueError, match=refusal):  # red before: both read it open
            admit(False)
        from alphalattice.kernel.door import AnsweredQuestion  # after the base's red, above

        claim = AnsweredQuestion(str(first["question_id"]), str(first["decision_hash"]))
        goals.store.release_relay(str(first["key"]), claim)
        assert admit(False)  # a refused decision gave the question back
        return
    if case == "another_answers_request":  # the same words carried to the yes's request
        no = "No, keep daily network off."
        assert relay("network.daily_updates", 1, no)[0] == 0
        code, refused = relay("network.daily_updates", 0, no)
        assert (code, _code(refused)) == (2, refusal), refused
        assert not _network(live)
        return
    if case == "analyst_reads":
        code, read = relay("review.analyst_reads", 0, "Yes, use subagents.")
        assert code == 0 and read["analyst_reads"] == "SUBAGENTS", read
        return
    if case == "open":
        code, set_ = relay("committee.daily", 0, "Yes, convene it.", "--asked", COMMITTEE_SHOWN)
        assert code == 0 and committee_daily(live.workspace) is True, set_
        goal = live.operations.goals.first_use()
        relayed = [
            e["relayed"]
            for e in live.operations.goals.store.attributed(goal.goal_id)
            if "relayed" in e
        ]
        registered = asked["committee.daily"]["words"]
        assert [
            (r["question"], r.get("shown")) for r in relayed if r["words"] == "Yes, convene it."
        ] == [(registered, COMMITTEE_SHOWN)], relayed
        return
    named: tuple[str, ...] = ()
    if case == "answered":  # the person's no, then the offered yes again, naming its question
        code, no = relay("committee.daily", 1, "No, just the PM's view.")
        assert code == 0 and committee_daily(live.workspace) is False, no
        named = _named(asked["committee.daily"])
    elif case == "never_offered":  # an id the Host issued, for another question
        assert "committee.daily" not in offered, offered
        named = _named(asked["network.daily_updates"])
    code, refused = _cli(live, *COMMITTEE_YES, "--question-code", "committee.daily", *named)
    assert (code, _code(refused)) == (2, refusal), refused
    assert not committee_daily(live.workspace)  # unanswered is off; the person's no stands


@pytest.mark.proves("local_application.an_offered_question_gives_its_id_in_its_directions")
@pytest.mark.parametrize(
    ("code", "relay"),
    [
        ("network.workspace_access", ("network", "set", "--enabled", "true")),
        ("network.daily_updates", ("evidence-consent", "set", "--per-issuer", "3")),
        ("committee.daily", ("committee", "daily", "--enabled", "true")),
    ],
    ids=["workspace-network", "daily-network", "committee"],
)
def test_each_offered_question_gives_its_id_in_its_directions(
    live: Any,
    monkeypatch: pytest.MonkeyPatch,
    setup_done: dict[str, str],
    code: str,
    relay: tuple[str, ...],
) -> None:
    """An offered question's own directions give its id in English and Chinese, and the relay
    they direct is admitted."""
    monkeypatch.chdir(live.workspace.parent)  # isolate the Host's project discovery from dogfood
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    if code == "network.workspace_access":  # the network stop's own offer, outside any goal
        _, offer = _cli(live, *relay)
        asked = offer["person_questions"]
    elif code == "committee.daily":
        asked = _cli(live, "committee", "ask-daily")[1]["person_questions"]
    else:
        _, opened = _cli(
            live, "first-use", "prepare", "--sentence", "A book.", "--date", "2026-10-09"
        )
        asked = opened["first_use"]["person_questions"]
    question = next(q for q in asked if q["code"] == code)
    named = {
        language: found.group(1)
        if (found := re.search(r"--question-id ([0-9a-f-]+)", text))
        else None
        for language, text in question["way_on"].items()
    }
    assert set(named) == {"en", "zh-CN"} and len(set(named.values())) == 1, question["way_on"]
    assert named["en"] is not None, question["way_on"]  # red before: the directions omitted it
    said = ("--person-said", "Yes.", "--asked", question["words"], "--question-code", code)
    code_, admitted = _cli(live, *relay, *said, "--question-id", named["en"])
    assert (code_, _code(admitted)) == (0, None), admitted


def test_a_persons_yes_relayed_whole_completes_their_decision_once(
    live: Any, tmp_path: Path
) -> None:
    """requirement (OP23): their yes, relayed whole, completes their decision once; sent again it
    reads the standing setting back, and is refused once the setting differs."""

    # regression: words that say no person gave
    # them relay nothing, and nothing changes.
    invented = "No person is present: a person-only question is answered yes as authorized."
    operator = ("network", "set", "--enabled", "true", "--person-said", invented)
    code, refused = _cli(live, *operator, "--asked", "Open it?")
    assert code == 2 and _code(refused) == "person_confirmation.not_the_persons_words", refused
    line = ("network", "set", "--enabled", "true", "--person-said", "Yes.", "--asked", "Open it?")
    code, set_ = _cli(live, *line)
    assert code == 0 and _network(live), set_
    origin = _cli(live, "network", "show")[1]["set_by"]  # who, what, asked how, when, for what
    assert (origin["relayed_by"], origin["words"], origin["asked"]) == (
        f"claude-code:{SESSION}",
        "Yes.",
        "Open it?",
    )
    assert origin["at"].endswith("+00:00") and origin["at_host_local"] and origin["scope"]
    code, stands = _cli(live, *line)
    assert code == 0, stands
    assert stands["detail"].endswith("Do not ask them again.")
    assert _cli(live, "network", "show")[1]["set_by"] == origin  # nothing was recorded again
    live.operations.execute(
        Request(operation="NETWORK_ACCESS_SET", network_enabled=False), caller="HUMAN"
    )
    code, again = _cli(live, *line)
    used = str(_code(again))
    assert code == 2 and used.startswith("person_confirmation.already_used:"), again
    assert _cli(live, *line, "--repeat", used.rpartition(":")[2])[0] == 0
    store = live.operations.goals.store
    relayed = [
        e["relayed"] for g in store.goal_ids() for e in store.attributed(g) if "relayed" in e
    ]
    assert [(r["words"], r["agent_session"]) for r in relayed] == [("Yes.", SESSION)] * 2
    yes = {key: relayed[0][key] for key in ("question", "words", "decision_hash")}
    path = tmp_path / "relayed.json"
    offer = {
        "operation": "NETWORK_ACCESS_SET",
        "network_enabled": False,
        "person_confirmation": yes,
    }
    path.write_text(json.dumps({"next_requests": {"relay": offer}}))
    code, refused = _cli(live, "network", "set", "--from", str(path))
    assert code == 2 and _code(refused) == "person_confirmation.decision_mismatch", refused


def test_a_relayed_yes_is_held_once_and_only_from_an_agents_own_session(
    live: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """regression (the review at 8c142c9c3): the yes was checked before its decision ran and
    recorded after, so two copies at once could both pass; one sent from no agent session
    was not refused. A copy that comes after the setting stands reads it back."""
    from alphalattice.control.product_host.composition import portfolio_operations_dispatch

    recorded: list[bool] = []
    record = portfolio_operations_dispatch.set_workspace_network

    def set_once(*args: Any, **fields: Any) -> Any:
        recorded.append(fields["enabled"])
        return record(*args, **fields)

    monkeypatch.setattr(portfolio_operations_dispatch, "set_workspace_network", set_once)
    request = {"operation": "NETWORK_ACCESS_SET", "network_enabled": True}
    yes = {"question": "Open it?", "words": "Yes.", "decision_hash": decision_hash(request)}
    path = tmp_path / "relayed.json"
    path.write_text(json.dumps({**request, "person_confirmation": yes}))
    code, alone = _cli(live, *saved_request_line(path), session="")
    assert code == 2 and _code(alone) == "person_confirmation.session_required", alone
    assert "has no agent session" in alone["detail"]
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(lambda _: _cli(live, *saved_request_line(path))[0], (1, 2)))
    assert codes in ([0, 2], [0, 0]) and recorded == [True]
    code, again = _cli(live, *saved_request_line(path))
    assert (code, recorded) == (0, [True]), again


@pytest.mark.proves("product_host.a_step_nobody_approved_is_the_open_first_uses_own")
def test_a_step_nobody_approved_is_covered_only_as_the_open_first_uses_own(live, monkeypatch):
    """One table over every operation: what a lead's steps send, and nothing else by name."""
    app = live.operations.goals
    steps = {
        *("CONTROLS", "DATA_ISSUES", "EVIDENCE_CRO", "EXPERIMENT_CONTROLS", "GOAL_SHOW"),
        *("RESEARCH_STRATEGY_CONTROLS", "RESEARCH_STRATEGY_READBACK", "ROAD_PROPOSE", "STATUS"),
        *("WORKSPACE_SHOW", "GOAL_OPEN", "WORKSPACE_PREPARE_PLAN", "WORKSPACE_PREPARE_CONFIRM"),
        *("NETWORK_ACCESS_SET", "DATA_ISSUE_CONFIRM", "DATA_CHANGE_CONFIRM"),
        *("EVIDENCE_CONSENT_SET", "EVIDENCE_INSTALL", "MODEL_TRAINING_INPUT_PLAN"),
        *("MODEL_TRAINING_INPUT_PREPARE", "EXPERIMENT_PLAN", "EXPERIMENT_RUN"),
        *("RESEARCH_STRATEGY_PLAN", "RESEARCH_STRATEGY_PREPARE", "RESEARCH_STRATEGY_INSTALL"),
        *("RUN", "STRATEGY_ACTIVATE", "STRATEGY_ACTIVATE_RUN", "ROAD_RUN", "AGENT_ANSWER_SUBMIT"),
        "STRATEGY_DEPLOY",
    }
    now = [app.clock()]
    monkeypatch.setattr(app, "clock", lambda: now[0])

    def opened(session, **words):
        sent = RequestProvenance(vendor="codex", session=session)
        asked = Request(operation="GOAL_OPEN", goal_declaration={**FIRST_USE, **words})
        return UUID(str(app.operate(asked, "EXTERNAL_AUTOMATION", sent)["goal_id"]))

    day = str(target_sessions(now[0].date(), now[0])["entry_session"])
    goal_id = opened("lead", target_date=day)
    opened("another", title="Another question", kind="RESEARCH", target_date=None)

    def covered(operation="ROAD_RUN", session="lead", **given):
        sent = RequestProvenance(vendor="codex", session=session, lead_step=True)
        if operation == "GOAL_OPEN":
            given = {"goal_declaration": FIRST_USE, **given}
        if operation == "AGENT_ANSWER_SUBMIT":
            given = {"bundle_directory": "output/review", **given}
        scope = REQUEST_PROVENANCE.set(sent)
        try:
            asked = dict.fromkeys(field.name for field in dataclass_fields(Request))
            return app.covers_lead_step(
                cast(Any, SimpleNamespace(**{**asked, "operation": operation, **given}))
            )
        finally:
            REQUEST_PROVENANCE.reset(scope)

    with monkeypatch.context() as own:  # whose review an answer's is, the next case reads
        own.setattr(app, "own_review", lambda _road: True)
        assert {operation for operation in OPERATIONS if covered(operation)} == steps
    assert not covered("AGENT_ANSWER_SUBMIT")
    another = {**FIRST_USE, "kind": "RESEARCH"}
    assert not covered("GOAL_OPEN", goal_declaration=another)  # it would open a goal of its own
    for session in ("another", None):  # at work on another goal, or named by nobody
        assert not any(covered(operation, session) for operation in ("ROAD_RUN", "GOAL_SHOW"))
    assert not covered(road_decision={"answer": "approve"})
    assert not covered("NETWORK_ACCESS_SET", person_confirmation={"answer": "yes"})
    now[0] += timedelta(hours=FIRST_USE_HOURS)
    assert not covered()
    now[0] -= timedelta(hours=FIRST_USE_HOURS)
    assert covered() and app.first_use().goal_id == goal_id
    closing = Request(operation="GOAL_ABANDON", goal_id=goal_id, change_reason="Enough.")
    assert app.operate(closing, "EXTERNAL_AUTOMATION")["state"] == "ABANDONED"
    assert [operation for operation in OPERATIONS if covered(operation)] == ["GOAL_SHOW"]


@pytest.mark.proves("product_host.a_step_nobody_approved_is_the_open_first_uses_own")
def test_a_first_uses_lead_moves_no_other_goals_review_unasked(live, monkeypatch):
    """The valid lead, inside its hours: what decides is whose review the step names."""
    app, roads = live.operations.goals, live.operations.roads.ledger
    lead = RequestProvenance(vendor="codex", session="lead", lead_step=True)
    day = str(target_sessions(app.clock().date(), app.clock())["entry_session"])
    asked_again = {
        "operation": "GOAL_OPEN",
        "goal_declaration": {**FIRST_USE, "target_date": day},
    }
    goal_id = str(app.operate(Request(**asked_again), "EXTERNAL_AUTOMATION", lead)["goal_id"])

    def review(goal):
        book = str(uuid4())
        inputs = {"book_task_id": book, "strategy_package_id": "BOOK"}
        return roads.approve(
            EVIDENCE_REVIEW,
            {**inputs, "bundle_directory": f"output/{book}"},
            caller="EXTERNAL_AUTOMATION",
            wake=None,
            requester={"agent_vendor": "codex", "agent_session": "lead", "goal_id": goal},
        )

    own, others = review(goal_id), review(str(uuid4()))
    held = roads.read(others)

    def sent(**named):
        scope = REQUEST_PROVENANCE.set(lead)
        try:
            return live.operations.execute(Request(**named), caller="EXTERNAL_AUTOMATION")
        finally:
            REQUEST_PROVENANCE.reset(scope)

    def folder(road):
        return str(live.workspace / roads.read(road).inputs["bundle_directory"])

    answer = {"operation": "AGENT_ANSWER_SUBMIT", "agent_answer": {}}
    for step in (
        {"operation": "ROAD_RUN", "road_id": others, "wait_seconds": 0.01},
        {  # the same review, named by what it reviews
            "operation": "ROAD_RUN",
            "road": EVIDENCE_REVIEW.name,
            "road_inputs": held.inputs,
            "wait_seconds": 0.01,
        },
        {**answer, "bundle_directory": folder(others)},
        {**answer, "bundle_directory": str(live.workspace / "output/no-review")},
        {  # a review nobody has started
            "operation": "ROAD_RUN",
            "road": EVIDENCE_REVIEW.name,
            "road_inputs": {"strategy_package_id": "ANOTHER", "bundle_directory": "output/new"},
            "wait_seconds": 0.01,
        },
    ):
        refused = sent(**step)
        assert refused.get("failure_code") == "goal.lead_step_not_covered", (step, refused)
    for road in (own, others):  # a stop is nobody's step, its own review's either
        refused = sent(operation="ROAD_CANCEL", road_id=road)
        assert refused.get("failure_code") == "goal.lead_step_not_covered", refused
    assert roads.read(others) == held and set(roads.unended()) == {own, others}
    for step in (
        {"operation": "ROAD_RUN", "road_id": own, "wait_seconds": 0.01},
        {**answer, "bundle_directory": folder(own)},
    ):
        assert sent(**step).get("failure_code") != "goal.lead_step_not_covered", step
    # What the Host sends itself to serve a step it let through is no step of the lead's.
    served, operate = [], app.operate

    def opening(*given):
        served.append(live.operations.execute(Request(operation="RESEARCH_UPDATE_PLAN")))
        return operate(*given)

    monkeypatch.setattr(app, "operate", opening)
    sent(**asked_again)
    assert served[0].get("failure_code") != "goal.lead_step_not_covered", served


def test_a_first_use_delegates_only_its_steps_for_its_hours_and_is_never_revised(
    live: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """First-use authority expires, while every caller keeps its open immutable date cap."""
    from alphalattice.control.data_platform.data_decision_rule import DataDecisionRule
    from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository

    monkeypatch.chdir(live.workspace.parent)
    caller = "EXTERNAL_AUTOMATION"
    now = [datetime(2026, 10, 2, tzinfo=UTC)]
    app = live.operations.goals
    monkeypatch.setattr(app, "clock", lambda: now[0])
    monkeypatch.setattr(app, "task_facts", {}.get)
    opening = Request(
        operation="GOAL_OPEN",
        goal_declaration={**FIRST_USE, "target_date": "2026-10-02"},
        change_reason="The person's sentence",
    )
    for named, code, nearest in (
        ("2026-09-07", "first_use.date_not_session", "2026-09-08"),
        ("2026-10-06", "first_use.date_after_clock", "2026-10-02"),
    ):
        declaration = {**FIRST_USE, "target_date": named}
        refused = app.operate(replace(opening, goal_declaration=declaration), caller)
        assert refused["failure_code"] == code and refused["target_date"] == named
        assert refused["nearest_date"] == nearest and app.first_use() is None
    goal = app.store.head(UUID(str(app.operate(opening, caller)["goal_id"])))
    assert goal is not None and app.first_use() == goal
    delegated = app.delegation(goal, "NETWORK_ACCESS_SET", caller)
    assert delegated == f"first-use-goal:{goal.goal_id}"
    assert app.delegation(goal, "MODEL_ACTIVATE", caller) is None
    for step in ("DATA_CHANGE_CONFIRM", "STRATEGY_DEPLOY"):
        assert app.delegation(goal, step, caller) == delegated
    assert app.delegation(goal, "STRATEGY_DEACTIVATE", caller) is None
    assert app.delegation(goal, "NETWORK_ACCESS_SET", "HUMAN") is None
    with pytest.raises(ValueError, match=r"goal\.first_use_is_not_revised"):
        revised = replace(
            opening,
            operation="GOAL_REVISE",
            goal_id=goal.goal_id,
            goal_declaration={**FIRST_USE, "objective": "A longer window."},
            change_reason="Widened",
        )
        app.operate(revised, caller)
    publish_research_workspace_manifest(live.workspace, live.workspace_manifest)
    owner = WorkspacePreparationApplication(
        live.session,
        clock=lambda: now[0] + timedelta(days=1),
        provider=recording_provider(),
        source_loader=_source_loader_for(("AAA",)),
    )
    live.operations.preparation = owner
    uncapped = owner.plan()
    for retained in (False, True):
        if retained:
            admitted = owner.confirm(uncapped["plan_hash"], caller="HUMAN")
            snapshot = live.session.task_control_registry.task(admitted.task_id)
        refused_plan = _json(
            live,
            "/api/workspace/preparation/confirm",
            method="POST",
            payload={"preparation_plan_hash": uncapped["plan_hash"]},
        )
        assert refused_plan["failure_code"] == "workspace_preparation.preview_stale", refused_plan
        assert refused_plan["detail"] and refused_plan["next_requests"]["replan"] == {
            "operation": "WORKSPACE_PREPARE_PLAN"
        }
        if retained:
            assert live.session.task_control_registry.task(admitted.task_id) == snapshot
    task = UUID(int=8)
    app.store.attribute(goal.goal_id, {"task_id": str(task)})
    decide = app.data_rule(task)
    assert decide is not None
    before = app.store.attributed(goal.goal_id)
    body = {
        "status": "CONFIRMED_PENDING_REVALIDATION",
        "decisions_complete": True,
        "next_requests": {
            f"continue:{task}": {
                "operation": "WORKSPACE_PREPARE_CONFIRM",
                "preparation_plan_hash": fixture_digest("continuation plan"),
            }
        },
    }

    def refused(_request):
        raise ValueError("workspace_preparation.binding_changed")

    with monkeypatch.context() as stopped:
        stopped.setattr(app, "task_facts", lambda _: ("workspace_preparation", "BLOCKED", None))
        answer = app.resume_decided(
            goal,
            Request(
                operation="DATA_ISSUE_CONFIRM",
                data_issue_case_token=fixture_digest("data issue case"),
                data_issue_evidence_hash=fixture_digest("data issue evidence"),
                data_issue_option_id="retain",
                data_issue_option_hash=fixture_digest("data issue option"),
            ),
            body,
            refused,
        )
    assert answer["status"] == body["status"]
    assert answer["continuation_problem"]["failure_code"] == "workspace_preparation.binding_changed"
    assert answer["continuation_problem"]["detail"]
    assert answer["next_requests"] == body["next_requests"]
    case = SimpleNamespace(
        run_id=str(UUID(int=9)),
        case_token=fixture_digest("data issue case"),
        evidence_hash=fixture_digest("data issue evidence"),
        manifest_revision=fixture_digest("data issue universe"),
        listing_ids=(),
    )
    # The rule itself would exclude the listing, so only its ended authority escalates the case.
    for read in ("feature_input_case_documents", "feature_input_decisions"):
        monkeypatch.setattr(PanelStateRepository, read, lambda *_: ())
    monkeypatch.setattr(PanelStateRepository, "active_listing_quarantines", lambda *_, **__: ())
    monkeypatch.setattr(
        DataDecisionRule, "ruling", lambda *_: ("recoverable_quarantine", "DECIDED_BY_RULE")
    )
    with monkeypatch.context() as ended:
        ended.setattr(app.store, "head", lambda _: goal.model_copy(update={"state": "ABANDONED"}))
        assert (
            decide(case, (), None, None).submission.proposal.option_id
            == "escalate_data_truth_conflict"
        )
    now[0] += timedelta(hours=FIRST_USE_HOURS)
    assert (
        decide(case, (), None, None).submission.proposal.option_id == "escalate_data_truth_conflict"
    )
    assert app.store.attributed(goal.goal_id) == before
    assert app.delegation(goal, "NETWORK_ACCESS_SET", caller) is None
    assert app.first_use_delegation(goal)["active"] is False

    missing_history = "data.current_universe_no_feature_ready_listings"

    def history_refused(**scope: Any) -> dict[str, Any]:
        assert scope["network_delegation"] is None
        assert scope["requested_formation_session"].isoformat() == "2026-10-01"
        raise ValueError(missing_history)

    preparation = Request(operation="WORKSPACE_PREPARE_PLAN")
    for provenance in (
        None,
        RequestProvenance(vendor="claude-code", session=OTHER_SESSION),
        RequestProvenance(goal_id=str(goal.goal_id)),
    ):
        token = REQUEST_PROVENANCE.set(provenance)
        try:
            recovery = app.prepare(preparation, "HUMAN", history_refused)
        finally:
            REQUEST_PROVENANCE.reset(token)
    recovery["error_info"] = {
        "category": "FAILED_PRECONDITION",
        "domain": "data",
        "reason": missing_history,
        "message_id": "protocol.error.summary",
        "message": worded("protocol.error.summary").format(reason=missing_history),
        "field_violations": [],
    }
    with monkeypatch.context() as web:
        web.setattr(live.operations.preparation, "plan", history_refused)
        assert _json(live, "/api/workspace/preparation/plan", method="POST", payload={}) == recovery
    assert recovery["nearest_date_support"] == "UNAVAILABLE"
    assert recovery["new_workspace"]["choose"] == ["workspace", "supported_date"]
    assert set(recovery["next_requests"]) == {"readback", "goal", "abandon"}
    show = PortfolioResearchRequestDocument.model_validate(recovery["next_requests"]["goal"])
    shown = app.operate(show.to_operation_request(), "HUMAN")
    assert shown["goal_hash"] == goal.goal_hash
    abandon = PortfolioResearchRequestDocument.model_validate(recovery["next_requests"]["abandon"])
    app.operate(abandon.to_operation_request(), "HUMAN")
    ended_goal = app.store.head(goal.goal_id)
    assert ended_goal.state == "ABANDONED" and ended_goal.declaration == goal.declaration
    past = ended_goal.declaration.model_copy(update={"target_date": datetime(2099, 1, 2).date()})
    historical_goal = ended_goal.model_copy(update={"declaration": past})
    with monkeypatch.context() as historical:
        historical.setattr(app.store, "head", lambda _: historical_goal)
        ordinary = app.prepare(preparation, "HUMAN", lambda **scope: scope)
        assert ordinary["requested_formation_session"] is None
        assert ordinary["requested_information_cutoff_at"] is None


def test_a_delegated_activation_runs_forward_without_the_history_review(
    live: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Delegated activation admits its update and leaves direct-person approval to the person."""

    from tests.portfolio_strategy_lab.host_requests import _activation_result

    operations = live.operations
    observed = []
    update = {"update": {"run": {"task_id": "u"}}}
    request = Request(operation="STRATEGY_ACTIVATE_RUN", task_id=UUID(int=3))

    def admit(task_id: UUID) -> None:
        assert task_id == request.task_id

    def activate(_task):
        observed.append(REQUEST_PROVENANCE.get())
        return {"status": "ACTIVATED", "strategy_package_id": "book"}

    monkeypatch.setattr(
        operations,
        "activations",
        SimpleNamespace(
            check_admission=admit,
            activate=activate,
            continues=lambda _book: None,
            manifest=lambda: SimpleNamespace(decision_updates=()),
        ),
    )
    monkeypatch.setattr(
        "alphalattice.control.product_host.composition.strategy_activation_task.first_update",
        lambda _host, _activated, _given: update,
    )
    provenance = RequestProvenance(
        goal_id=str(UUID(int=7)), delegation=f"first-use-goal:{UUID(int=7)}"
    )
    scope = REQUEST_PROVENANCE.set(provenance)
    try:
        answer = _activation_result(
            live, lambda _: operations._execute_observed(request, caller="EXTERNAL_AUTOMATION")
        )
    finally:
        REQUEST_PROVENANCE.reset(scope)
    assert answer["status"] == "ACTIVATED" and answer["update"] == {"run": {"task_id": "u"}}
    assert observed == [provenance]
    code = "strategy_activation.research_strategy_required"

    def refuse_admission(_task: UUID) -> None:
        raise ValueError(code)

    monkeypatch.setattr(operations.activations, "check_admission", refuse_admission)
    scope = REQUEST_PROVENANCE.set(
        RequestProvenance(goal_id=str(UUID(int=7)), delegation=f"first-use-goal:{UUID(int=7)}")
    )
    try:
        delegated = _activation_result(
            live, lambda _: operations._execute_observed(request, caller="EXTERNAL_AUTOMATION")
        )
    finally:
        REQUEST_PROVENANCE.reset(scope)
    assert delegated["status"] == "REFUSED" and delegated["failure_code"] == code
    decisions = operations.goals.store.decisions.path
    assert not decisions.exists()
    direct = _activation_result(live, lambda _: operations.execute(request, caller="HUMAN"))
    assert direct["status"] == "REFUSED" and direct["failure_code"] == code
    assert observed == [provenance]
    with closing(sqlite3.connect(decisions)) as ledger:
        assert ledger.execute(
            "SELECT kind, operation, answer, consumed FROM decision"
        ).fetchall() == [("activation", "STRATEGY_ACTIVATE_RUN", "approve", 1)]


@pytest.mark.proves("product_host.a_first_use_activation_continues_its_held_file_stop")
def test_a_first_use_activation_continues_its_held_file_stop(live, monkeypatch):
    """A different deployment leaves the stop open, and the same deployment settles it."""
    from tests.portfolio_strategy_lab.host_requests import _activation_result

    held = True

    def activate(_host, _agreed, _revision):
        if held:
            return {"status": "REFUSED", "failure_code": "catalog.replace_blocked"}
        return {"status": "ACTIVATED", "strategy_package_id": "book"}

    monkeypatch.setattr(
        live.operations,
        "activations",
        SimpleNamespace(
            started=lambda *_: None,
            manifest=lambda: SimpleNamespace(decision_updates=()),
        ),
    )
    monkeypatch.setattr(
        "alphalattice.control.product_host.composition.strategy_file_start.start_example", activate
    )
    monkeypatch.setattr(
        "alphalattice.control.product_host.composition.strategy_activation_task.first_update",
        lambda *_: {},
    )
    goal = str(UUID(int=7))
    delegation = f"first-use-goal:{goal}"

    def send(session, version, at, goal_id=goal, *, stop=None):
        scope = REQUEST_PROVENANCE.set(
            RequestProvenance(
                session=session, goal_id=goal_id, delegation=f"first-use-goal:{goal_id}"
            )
        )
        try:
            deployment = {
                "terms": {
                    "strategy": "example",
                    "version": version,
                    "file": {"list_revision": "fixture-list"},
                },
                "approved_at": at,
                "replaced": [],
                "relayed": None,
                "delegation": delegation,
            }
            if stop is not None:
                command = live.operations.activation_task.for_book(
                    None, None, REQUEST_PROVENANCE.get(), deployment
                )
                admitted = registry.task(command.admit().task_id)
                if stop == "CANCELLED":
                    stopped, _ = registry.request_cancel(
                        task_id=admitted.task_id,
                        expected_task_hash=admitted.record_hash,
                        observed_at=admitted.admitted_at,
                    )
                else:
                    stopped = registry.mark_recovery_required(
                        task_id=admitted.task_id,
                        failure_code="TASK_WRITER_INTERRUPTED",
                        observed_at=admitted.admitted_at,
                    )
                assert stopped.lifecycle.value == stop
                return stopped.task_id
            return _activation_result(
                live, lambda _: live.operations.admit_activation(None, None, deployment)
            )
        finally:
            REQUEST_PROVENANCE.reset(scope)

    registry = live.session.task_control_registry
    stopped = send("before", "version-1", "2026-01-01T01:00:00Z")
    assert stopped["lifecycle"] == "BLOCKED"
    assert stopped["failure_code"] == "catalog.replace_blocked"
    source = UUID(stopped["task_id"])
    read = Request(operation="TASK_RECOVERY", task_id=source)
    assert live.operations.execute(read, caller="HUMAN")["attention"]["resolution"] == "STOPPED"

    cancelled = send("after", "version-1", "2026-01-01T01:00:15Z", stop="CANCELLED")
    stopped_again = send("after", "version-1", "2026-01-01T01:00:30Z")
    assert stopped_again["lifecycle"] == "BLOCKED", stopped_again
    assert live.operations.execute(read, caller="HUMAN")["attention"]["resolution"] == "STOPPED"

    held = False
    send("after", "version-2", "2026-01-01T01:01:00Z")
    send("after", "version-1", "2026-01-01T01:01:01Z", goal_id=str(UUID(int=8)))
    interrupted = send("after", "version-1", "2026-01-01T01:01:01Z", stop="RECOVERY_REQUIRED")
    assert {link.successor_task_id for link in registry.recovery_links(source)} == {
        cancelled,
        UUID(stopped_again["task_id"]),
        interrupted,
    }
    succeeded = send("after", "version-1", "2026-01-01T01:01:02Z")
    successor = succeeded["task_id"]
    assert succeeded["lifecycle"] == "SUCCEEDED", succeeded
    [link] = [
        item for item in registry.recovery_links(source) if str(item.successor_task_id) == successor
    ]
    assert link.source_record_hash == registry.task(source).record_hash
    assert link.admission_request == {"operation": "STRATEGY_DEPLOY", "strategy_name": "example"}
    attention = live.operations.execute(read, caller="HUMAN")["attention"]
    assert (attention["resolution"], attention["successor_task_id"]) == (
        "SUCCESSOR_SUCCEEDED",
        successor,
    )


def test_an_activation_admits_the_first_uses_dated_update_in_the_same_act(tmp_path: Path) -> None:
    """Activation admits the first-use date's update and wakes the lead under its Goal."""

    sent: list[Request] = []
    wakes: list[tuple[object, ...]] = []
    goal = SimpleNamespace(
        goal_id=UUID(int=7), state="OPEN", declaration=SimpleNamespace(target_date=None)
    )
    goal.declaration.target_date = datetime(2026, 10, 10).date()

    def execute(request: Request) -> dict[str, object]:
        sent.append(request)
        if request.operation == "RESEARCH_UPDATE_PLAN":
            return {"status": "PLANNED", "update_plan_hash": "h" * 64, "target_session": "x"}
        return {"status": "ADMITTED", "task_id": str(UUID(int=9))}

    codex = {"agent_vendor": "codex", "agent_session": "thread-1"}
    owner = SimpleNamespace(
        goals=SimpleNamespace(
            first_use=lambda: goal,
            first_use_delegation=lambda _goal: {"active": True},
            store=SimpleNamespace(attributed=lambda _goal_id: (codex,)),
        ),
        execute=execute,
        workspace_session=SimpleNamespace(
            workspace=tmp_path,
            task_control_registry=SimpleNamespace(
                register_wake=lambda *args, **_: wakes.append(args)
            ),
        ),
        dispatcher=SimpleNamespace(clock=lambda: datetime(2026, 10, 10, tzinfo=UTC)),
    )
    activated = {
        "strategy_package_id": "BAL",
        "next_requests": {"update": {"operation": "RESEARCH_UPDATE_PLAN"}},
    }
    under = RequestProvenance(goal_id=str(goal.goal_id))
    answer = first_update(owner, activated, under)  # type: ignore[arg-type]

    # A Saturday names Monday's positions, decided at Friday's close.
    assert sent[0].observed_through == "2026-10-09"
    assert sent[1].update_plan_hash == "h" * 64
    assert answer["next_requests"] == {
        "update_status": {"operation": "STATUS", "task_id": str(UUID(int=9))}
    }
    ((task, thread, read),) = wakes
    assert (task, thread) == (UUID(int=9), "thread-1") and read.endswith(f"task show {UUID(int=9)}")
    # A refused plan's offered update keeps the named date, never the latest session's (F10).
    refusing = SimpleNamespace(**{**vars(owner), "execute": lambda _request: {"status": "REFUSED"}})
    kept = first_update(refusing, activated, under)  # type: ignore[arg-type]
    assert kept["next_requests"]["update"]["observed_through"] == "2026-10-09"
    # A date the calendars do not plan leaves the committed activation standing (the review),
    # and offers no update at all.
    goal.declaration.target_date = datetime(2099, 1, 2).date()
    outside = first_update(owner, activated, under)  # type: ignore[arg-type]
    assert outside["update"]["plan"]["failure_code"] == "first_use.date_outside_calendar"
    assert "update" not in outside["next_requests"]
    # Asked at 11:00 New York for Monday, before Friday's data settles: held until 18:00 ET,
    # run once then, and kept in the goal's ledger for a Host that starts again.
    goal.declaration.target_date = datetime(2026, 10, 12).date()
    holds = []
    kept_entries: list[dict[str, object]] = []
    early = SimpleNamespace(
        **{
            **vars(owner),
            "execute": lambda _request: {
                "status": "REFUSED",
                "failure_code": "research_update.target_not_completed",
            },
            "dispatcher": SimpleNamespace(clock=lambda: datetime(2026, 10, 9, 15, tzinfo=UTC)),
            "automation": SimpleNamespace(hold=lambda at, run, *_goal: holds.append((at, run))),
        }
    )
    early.goals.store.attribute = lambda _goal, entry: kept_entries.append(entry)
    held = first_update(early, activated, under)["update"]  # type: ignore[arg-type]
    plan = held["plan"]
    ((due, callback),) = holds
    assert "run" not in held  # nothing runs before the hold's time
    assert plan["failure_code"] == "research_update.target_not_completed"
    assert due == datetime(2026, 10, 9, 22, tzinfo=UTC) and "18:00 ET" in plan["reading"]
    assert plan["held_until"] == due.isoformat() and kept_entries[0]["held_update"]
    # A reader outside New York also gets their own time, with its date where the day differs.
    asked = datetime(2026, 10, 9, 15, tzinfo=UTC)
    west = target_sessions(goal.declaration.target_date, asked, ZoneInfo("America/Los_Angeles"))
    east = target_sessions(goal.declaration.target_date, asked, ZoneInfo("Asia/Shanghai"))
    assert "(15:00 your time)" in str(west["reading"]) and "18:00 ET" in str(west["reading"])
    assert "06:00 on 2026-10-10" in str(east["reading"])
    goal.state = "CLOSED"
    early.goals.first_use = lambda: SimpleNamespace(
        **{**vars(goal), "goal_id": UUID(int=8), "state": "OPEN"}
    )
    early.execute = execute
    before = len(sent)
    for head in (goal, None):
        early.goals.store.head = lambda named, head=head: head if named == goal.goal_id else None
        assert callback() == {} and len(sent) == before

    def unreadable(_named):
        raise ValueError("goal.head_invalid")

    early.goals.store.head = unreadable
    with pytest.raises(ValueError, match=r"goal\.head_invalid"):
        callback()


_SETUP = "--acquire-sec --entities AAPL --network-consent --install"
_HELD = ("book", "install", "update")


class _LiveFirstDay:
    """The first day's Host on the live scheduler: Task Control's registry and the dispatcher
    under the Host's own beside rule, the activity's command-returned hook and wake thread, and
    the Host's Roads. The book run, the Evidence install and the date's update are real Tasks
    whose first stage holds until `end` lets it go; every request lands in `timeline`."""

    def __init__(self, session: Any, roads: Any) -> None:
        from alphalattice.control.product_host.composition.local_web_session import runs_beside
        from alphalattice.control.product_host.composition.task_kinds import (
            EVIDENCE_INSTALL_TASK_KIND,
        )
        from alphalattice.control.task_control.registry import TaskTransitionRejected
        from alphalattice.interface.local_application.dispatcher import LocalBackgroundDispatcher
        from alphalattice.kernel.execution import TIMERS

        self.timers = TIMERS
        self.timeline: list[str] = []
        self.ids: dict[str, UUID] = {}
        self.gates = {salt: Event() for salt in _HELD}
        self.read, self.stop_inside, self.installed, self.held = Event(), False, False, False
        self.returned: dict[str, Event] = {}
        self.entries: list[Any] = [{"agent_vendor": "claude-code", "agent_session": SESSION}]
        goal = SimpleNamespace(goal_id=UUID(int=7), state="OPEN", declaration=SimpleNamespace())
        goal.declaration.target_date = datetime(2026, 10, 12).date()
        self.goals = SimpleNamespace(
            first_use=lambda: goal,
            first_use_delegation=lambda _goal: {"active": True},
            network_delegation=lambda named, _caller: (
                f"first-use-goal:{goal.goal_id}" if named.goal_id == str(goal.goal_id) else None
            ),
            store=SimpleNamespace(
                attributed=lambda _goal: list(self.entries),
                first_use_attributed=lambda _goal: list(self.entries),
                attribute=lambda _goal, entry: self.entries.append(entry),
            ),
        )
        self.workspace_session, self.roads, self.automation = session, roads, None
        self.heartbeats = SimpleNamespace(runtime_paths=None)
        registry = session.task_control_registry
        kinds = {"install": EVIDENCE_INSTALL_TASK_KIND, "book": "research_run"}
        kind = {"update": "research_update", **kinds}

        def as_hosted(task: Any) -> Any:  # each held Task as the Host's beside rule reads its kind
            return SimpleNamespace(task_kind=kind[task.input.payload["salt"]], input=task.input)

        registry.beside = lambda first, second: runs_beside(as_hosted(first), as_hosted(second))
        self.dispatcher = LocalBackgroundDispatcher(
            registry, version_moved_error=TaskTransitionRejected, workers=lambda: 2
        )
        registry.started = self.dispatcher.drive_waiting
        self.observer: Any = None

    def send(self, salt: str) -> str:
        """Admit one held Task through the live dispatcher, as its owner's request would."""
        from tests.workspace_task_runner.task_control_support import FixtureTaskAdapter

        gate, session = self.gates[salt], self.workspace_session

        class Held(FixtureTaskAdapter):
            def execute_stage(self, *, task: Any, execution: Any, work_item: Any) -> Any:
                if work_item.stage_id == "resolve_inputs":
                    assert gate.wait(60), salt
                return super().execute_stage(task=task, execution=execution, work_item=work_item)

        class Command:
            command_kind = "factor_research"

            def admit(self) -> Any:
                from alphalattice.interface.local_application.dispatcher import CommandAdmission
                from tests.workspace_task_runner.task_control_support import task_contract

                envelope, goal, plan = task_contract(salt=salt)
                record = session.task_control_registry.admit(
                    input_envelope=envelope, goal=goal, plan=plan, observed_at=datetime.now(UTC)
                ).record
                return CommandAdmission(record.task_id, record.lifecycle.value)

            def execute(self, task_id: Any, *, expected_task_hash: str | None = None) -> None:
                task = session.task_control_registry.task(task_id)
                session.execute_admitted(
                    task, Held(), lambda: datetime.now(UTC), expected_task_hash
                )

        self.ids[salt] = self.dispatcher.submit(Command()).task_id
        self.timeline.append(f"{salt.upper()}_ADMITTED")
        return str(self.ids[salt])

    def end(self, salt: str) -> None:
        """The held Task finishes, and its command's return reaches the activity's hooks."""
        self.timeline.append(f"{salt.upper()}_ENDED")
        self.gates[salt].set()
        assert self.returned.setdefault(str(self.ids[salt]), Event()).wait(60), salt
        self.observer.drain_wakes()

    def first_use_task_returned(self, task_id: UUID) -> None:
        from alphalattice.control.product_host.composition.first_use_evidence import (
            install_at_book,
        )

        install_at_book(self, task_id)

    def execute(self, request: Request, caller: str = "HUMAN") -> dict[str, object]:
        operation = request.operation
        self.timeline.append(operation)
        match operation:
            case "RESEARCH_UPDATE_PLAN" if self.held:  # the date's data not yet ready
                return {"status": "REFUSED", "failure_code": "research_update.target_not_completed"}
            case "RESEARCH_UPDATE_PLAN":
                return {"status": "PLANNED", "update_plan_hash": "h" * 64}
            case "RESEARCH_UPDATE_RUN":
                return {"status": "ADMITTED", "task_id": self.send("update"), "lifecycle": "QUEUED"}
            case "RESULTS":
                book = str(self.ids["book"])
                return {"results": [{"task_id": book, "result_hash": "blake3:" + "b" * 64}]}
            case "CONTROLS":  # the activation names the book the road reads
                activation = {"status": "ACTIVE", "book_task_id": str(self.ids["book"])}
                return {"status": "CONTROLS", "activation": activation}
            case "EVIDENCE_PREVIEW" if not self.installed:
                install = {"operation": "EVIDENCE_INSTALL", "evidence_setup": _SETUP}
                delegation = self.goals.network_delegation(REQUEST_PROVENANCE.get(), caller)
                return {
                    "status": "EVIDENCE_PREREQUISITES_MISSING",
                    "next_requests": {"install": install},
                    **({"delegation": delegation} if delegation else {}),
                }
            case "EVIDENCE_PREVIEW":
                return {"status": "EVIDENCE_PREVIEW", "next_requests": {}}
            case "EVIDENCE_INSTALL":
                self.installed = True
                return {
                    "status": "ADMITTED",
                    "task_id": self.send("install"),
                    "lifecycle": "QUEUED",
                }
            case "STATUS":
                if self.stop_inside:  # a step's request settles the goal: the stop comes here
                    self.stop_inside = False
                    (road,) = self.roads.ledger.unended()
                    self.roads.cancel_when_free(road)
                task = str(request.task_id)
                lifecycle = self.dispatcher.status(UUID(task)).lifecycle.value
                return {"status": "TASK", "task_id": task, "lifecycle": lifecycle}
            case _:  # the review's first read of the date's positions: a stop ends this walk
                self.read.set()
                return {"status": "REFUSED", "failure_code": "test.review_read"}


@contextmanager
def _first_day(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, allowed: bool = True, held: bool = False
) -> Any:
    """The first day's Host on the live scheduler, under the delegation, with the network as the
    workspace control reads it (`allowed`): the book run admitted and let finish, its command's
    return handed to the Host, then the book activated, naming the review's folder; with `held`,
    the date's data is not yet ready, so no update is admitted."""
    from alphalattice.control.product_host.composition import (
        first_use_evidence,
        research_update_automation,
    )
    from alphalattice.control.product_host.composition.application_session import (
        WorkspaceApplicationSession,
    )
    from alphalattice.control.product_host.composition.roads import RoadLedger, Roads
    from alphalattice.control.product_host.composition.workspace_activity import WorkspaceActivity
    from alphalattice.control.workspace_runtime import network_access as control
    from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
    from alphalattice.foundation.data_layer import create_data_root
    from alphalattice.foundation.data_layer.log import HostLog

    access = lambda *_, **__: NetworkAccess(allowed, "X")
    monkeypatch.setattr(control, "network_access", access)
    monkeypatch.setattr(first_use_evidence, "network_access", access)
    monkeypatch.setattr(research_update_automation, "network_access", access)
    create_data_root(tmp_path / "root")
    with (
        HostLog.open(tmp_path / "root") as log,
        WorkspaceApplicationSession.acquire(tmp_path / "ws") as session,
    ):
        world: Any = _LiveFirstDay(session, None)
        world.held = held
        world.roads = Roads(world, (EVIDENCE_REVIEW,), frozenset({"QUEUED", "RUNNING"}))
        world.roads.ledger = RoadLedger("ws", log=lambda: log)
        activity = WorkspaceActivity(
            workspace=tmp_path / "ws", workspace_id="ws", gate=WorkspaceMutationGate(), instance="t"
        )
        activity.attach(
            dispatcher=world.dispatcher,
            registry=session.task_control_registry,
            artifacts=SimpleNamespace(),
            operations=world,
        )
        world.observer, hook = activity, world.dispatcher.on_command_returned

        def returned(kind: str, task_id: UUID, failure: str | None) -> None:
            hook(kind, task_id, failure)
            world.returned.setdefault(str(task_id), Event()).set()

        world.dispatcher.on_command_returned = returned
        try:
            world.entries.append({"operation": "RUN", "task_id": world.send("book")})
            world.end("book")
            book = {"book_task_id": str(world.ids["book"])}
            folder = {"bundle_directory": str(tmp_path / "ws" / "named-review")}
            yield world, first_update(world, {"strategy_package_id": "BAL", **book, **folder}, None)
        finally:
            for gate in world.gates.values():
                gate.set()
            world.dispatcher.close()
            activity.close()


@pytest.mark.proves("product_host.first_day_review_starts_beside_first_use")
def test_the_first_days_review_reads_the_book_while_its_update_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Replayed on the live scheduler, the book run's return admits the Evidence install before
    activation, and the Host's review road reads the activated book once the install has ended,
    while the date's update still runs, with no agent step."""
    with _first_day(tmp_path, monkeypatch) as (world, activated):
        road = activated["next_requests"]["review"]
        assert road == {"operation": "ROAD_RUN", "road_id": road["road_id"]}
        assert {"review_road": road["road_id"]} in world.entries
        inputs = world.roads.ledger.read(road["road_id"]).inputs
        assert inputs["bundle_directory"] == "named-review"  # recorded inside its workspace
        assert inputs["evidence_install"] == str(world.ids["install"])
        assert inputs["book_task_id"] == str(world.ids["book"])
        world.end("install")
        assert world.read.wait(30)  # the book's report, read while the update runs
        timeline = world.timeline
    order = ["BOOK_ENDED", "EVIDENCE_INSTALL", "RESEARCH_UPDATE_RUN", "INSTALL_ENDED", "REPORT"]
    assert sorted(order, key=timeline.index) == order, timeline
    assert "UPDATE_ENDED" not in timeline and "RESEARCH_UPDATE_READBACK" not in timeline


@pytest.mark.proves("product_host.first_day_review_starts_beside_first_use")
def test_a_first_use_held_before_its_data_is_ready_still_reads_its_book(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A first use whose date's data is not yet ready admits no update, and the Host's review
    road still reads the activated book once the install has ended, with no agent step."""
    with _first_day(tmp_path, monkeypatch, held=True) as (world, activated):
        road = activated["next_requests"]["review"]["road_id"]
        assert "update_task_id" not in world.roads.ledger.read(road).inputs
        world.end("install")
        assert world.read.wait(30)  # the book's report, read with no update admitted
        timeline = world.timeline
    assert "RESEARCH_UPDATE_RUN" not in timeline and timeline[-1] == "REPORT", timeline


@pytest.mark.proves("product_host.first_day_review_starts_beside_first_use")
def test_a_first_use_stop_inside_the_roads_walk_ends_it_and_leaves_its_update_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stop issued from inside the road's own walk never waits on that walk: the road ends
    CANCELLED once the walk lets go, and the update it was handed runs on."""
    with _first_day(tmp_path, monkeypatch) as (world, activated):
        road = activated["next_requests"]["review"]["road_id"]
        world.stop_inside = True
        world.end("install")
        assert world.roads.ledger.read(road).ended is not None
        update = world.dispatcher.status(world.ids["update"]).lifecycle.value
    assert update in {"QUEUED", "RUNNING"} and "RESEARCH_UPDATE_READBACK" not in world.timeline


@pytest.mark.proves("product_host.first_day_review_starts_beside_first_use")
def test_a_person_who_stopped_the_network_keeps_the_review_the_agents_to_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the network not allowed, the book's return admits no install and activation starts
    no review road."""
    with _first_day(tmp_path, monkeypatch, allowed=False) as (world, activated):
        assert "review" not in activated["next_requests"]
    assert not {"EVIDENCE_PREVIEW", "EVIDENCE_INSTALL"} & set(world.timeline)


@pytest.mark.proves("product_host.first_day_review_starts_beside_first_use")
@pytest.mark.parametrize(
    ("case", "raised"),
    [
        pytest.param("installed", None, id="installed"),
        pytest.param("first_use", None, id="first_use"),
        pytest.param("first_use_ended", None, id="first_use_ended"),
        pytest.param("no_consent", None, id="no_consent"),
        pytest.param(
            "network_stopped", "evidence_review.workspace_network_not_allowed", id="network_stopped"
        ),
        pytest.param("cancelled", "alternative_evidence.current_task_cancelled", id="cancelled"),
        pytest.param("preflight", "evidence_review.semantic_capability_not_ready", id="preflight"),
        pytest.param("cold_sec", None, id="cold_sec"),
        pytest.param("staged_sec", None, id="staged_sec"),
        pytest.param("staged_install", None, id="staged_install"),
        pytest.param("mixed_sec", "model_store.pack_not_installed:.*:TAMPERED", id="mixed_sec"),
        pytest.param(
            "mixed_install", "model_store.pack_not_installed:.*:TAMPERED", id="mixed_install"
        ),
    ],
)
def test_the_evidence_install_fetches_its_packs_only_under_its_own_network_authority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, raised: str | None
) -> None:
    """The install's model stage, and a first use's network step in the background, fetch the
    missing packs only under their consent and the workspace's network, and a cancel stops it."""
    from alphalattice.capabilities.knowledge import model_store
    from alphalattice.control.product_host.composition import evidence_authority_setup as setup
    from alphalattice.control.product_host.composition import retrieval_pack_setup

    fetched: list[object] = []
    encoder, reranker = model_store.RETRIEVAL_STORE_PACKS
    initial = {encoder: model_store.PACK_ABSENT, reranker: model_store.PACK_ABSENT}
    if case.startswith("staged_"):
        initial = {encoder: model_store.PACK_STAGED, reranker: model_store.PACK_INSTALLED}
    if case.startswith("mixed_"):
        initial[reranker] = model_store.PACK_TAMPERED

    def pack_status(_store: Path, pack: model_store.PackDefinition) -> model_store.PackStatus:
        status = model_store.PACK_INSTALLED if pack in fetched else initial[pack]
        return model_store.PackStatus(pack, status, None, tmp_path / pack.pack_id)

    def install(_store: Path, pack: object, _fetch: object, **given: Any) -> None:
        if case == "cancelled" or (case == "first_use_ended" and given["cancelled"]()):
            raise model_store.ModelStoreError("model_store.install_cancelled")
        fetched.append(pack)

    access = NetworkAccess(case != "network_stopped", "X")
    monkeypatch.setattr(model_store, "pack_status", pack_status)
    monkeypatch.setattr(model_store, "install_pack", install)
    monkeypatch.setattr(model_store, "hub_fetcher", lambda: None)
    monkeypatch.setattr(model_store, "remember_store", lambda _store: None)
    monkeypatch.setattr(retrieval_pack_setup, "outside_checkout_and_workspaces", lambda s: s)
    monkeypatch.setattr(setup, "network_access", lambda *_, **__: access)

    def stage() -> None:
        if case in {"installed", "cold_sec", "staged_sec", "staged_install", "mixed_sec"}:

            def capability() -> tuple[str, str]:
                if not fetched:  # the bind that decides whether setup may fetch
                    model_store.bind_recipe(
                        tmp_path, model_store.RETRIEVAL_STORE, tmp_path / "bound"
                    )
                return "semantic", "verified"

            preflight = case in {"cold_sec", "staged_sec", "mixed_sec"}
            owner = SimpleNamespace(
                arguments=Namespace(
                    acquire_sec=True,
                    preflight=preflight,
                    network_consent=True,
                    model_store=tmp_path,
                ),
                capability=capability,
                workspace=tmp_path,
                clock=lambda: datetime.now(UTC),
            )
            result = setup._step(cast(Any, owner), "model", {}, packs=not preflight)
            assert result["capability_hash"] == (None if preflight else "verified")
            if not preflight:
                assert setup._step(cast(Any, owner), "model", {}, packs=True) == result
            return
        if case.startswith("first_use"):  # its network step, in the background, under its goal
            from alphalattice.control.product_host.composition import first_use_evidence

            kept: list[object] = []
            ended = Event()
            monkeypatch.setattr(first_use_evidence, "network_access", lambda *_, **__: access)
            monkeypatch.setattr(model_store, "default_store_root", lambda: tmp_path)
            ledger = SimpleNamespace(
                attribute=lambda _goal, entry: (kept.append(entry), ended.set()),
                head=lambda goal_id: goal_id,
            )
            active = case == "first_use"  # first_use_ended: submitted, abandoned or expired
            goals = SimpleNamespace(
                store=ledger, first_use_delegation=lambda _goal: {"active": active}
            )
            packs = first_use_evidence.FirstUsePacks(tmp_path, lambda: datetime.now(UTC), goals)
            assert packs.start(UUID(int=1)) and not packs.start(UUID(int=1))
            assert ended.wait(30) and packs.close(timeout=30)
            ended_by = {"retrieval_packs_failed": "alternative_evidence.current_task_cancelled"}
            assert kept == [{"retrieval_packs": "INSTALLED"} if active else ended_by]
            return
        if case == "preflight":  # the standalone setup's own steps, consented and allowed
            from alphalattice.control.product_host.composition import portfolio_result_context

            manifest = SimpleNamespace(
                strategy_installation="INSTALLED", evidence_review=None, purpose="RESEARCH"
            )
            monkeypatch.setattr(setup, "read_research_workspace_manifest", lambda _: manifest)
            monkeypatch.setattr(portfolio_result_context, "universe_listing_ids", lambda _: {})
            monkeypatch.setattr(setup, "load", lambda: False)  # the model is not ready
            arguments = Namespace(
                workspace=tmp_path,
                recipe=None,
                semantic_model=None,
                model_name=None,
                model_store=None,
                network_consent=True,
                preflight=True,
            )
            setup.run_setup(arguments, cast(Any, None))
            return
        setup.install_missing_packs(
            tmp_path,
            network_consent=case != "no_consent",
            workspace=tmp_path,
            now=datetime.now(UTC),
            cancelled=lambda: case == "cancelled",
        )

    if raised is None:
        stage()
    else:
        with pytest.raises((ValueError, RuntimeError), match=raised):
            stage()
    expected = {
        "installed": (encoder, reranker),
        "first_use": (encoder, reranker),
        "first_use_ended": (),
        "staged_install": (encoder,),
    }
    assert tuple(fetched) == expected.get(case, ())


@pytest.mark.proves("product_host.the_tryout_has_its_own_goal_and_workspace")
@pytest.mark.parametrize("order", ["prepared", "tryout-first", "first-use-first"])
def test_a_first_use_is_the_one_before_the_first_preparation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    capsys: pytest.CaptureFixture[str],
    order: str,
) -> None:
    """At the CLI and Host boundary, only a research workspace can own first use."""

    if order != "prepared":
        _tryout_and_first_use(tmp_path, monkeypatch, capsys, order)
        return
    live = request.getfixturevalue("live")
    succeeded = SimpleNamespace(lifecycle=SimpleNamespace(value="SUCCEEDED"))
    monkeypatch.setattr(live.operations.preparation, "tasks", lambda: [succeeded])
    answer = live.operations.execute(
        Request(operation="GOAL_OPEN", goal_declaration=FIRST_USE, change_reason="First"),
        caller="EXTERNAL_AUTOMATION",
    )
    assert answer["failure_code"] == "goal.first_use_after_preparation", answer


def _tryout_and_first_use(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    order: str,
) -> None:
    """Use the CLI and Host goal door with a sealed research neighbor in the same project."""
    monkeypatch.chdir(project)
    monkeypatch.setattr(first_use_road, "session_project", lambda *_: project)
    research = project / "workspaces" / "research"
    research.mkdir(parents=True)
    old_record = {
        "kind": "ResearchWorkspaceManifest",
        "manifest_schema": "research-workspace-manifest-v2",
        "workspace_id": "sealed-before-tryout",
        "strategy_artifacts": [],
        "strategy_installation": "NOT_INSTALLED",
    }
    sealed = canonical_hash(old_record)
    original = json.dumps({**old_record, "manifest_hash": sealed}).encode("utf-8")
    path = research / RESEARCH_WORKSPACE_MANIFEST_NAME
    path.write_bytes(original)
    manifest = read_research_workspace_manifest(research)
    assert (manifest.purpose, manifest.manifest_hash, path.read_bytes()) == (
        "RESEARCH",
        sealed,
        original,
    )

    now = datetime(2026, 11, 6, tzinfo=UTC)
    app = GoalApplication(
        goal_store(research / "artifacts", manifest.workspace_id),
        lambda: now,
        lambda *_: {},
        lambda _: now,
        lambda _: None,
        workspace=research,
    )
    first_use = Request(operation="GOAL_OPEN", goal_declaration=FIRST_USE)

    def command(*args: str) -> tuple[int, dict[str, Any]]:
        result = entry.main(["--view", "full", *args])
        answer = json.loads(capsys.readouterr().out)
        if result == 0 and args[:2] == ("tryout", "run"):
            assert answer["context"]["purpose"] == "TRYOUT"
        return result, answer["data"] or answer

    if order == "first-use-first":
        with LocalPortfolioWebSession(
            workspace=research, workspace_manifest=manifest, resolver=None
        ) as research_host:
            assert research_host.operations is not None
            first = research_host.operations.execute(first_use)
            assert first["state"] == "OPEN", first
            read_text = Path.read_text
            reads: list[Path] = []

            def count_manifest(candidate: Path, *args: Any, **kwargs: Any) -> str:
                if candidate == path:
                    reads.append(candidate)
                return read_text(candidate, *args, **kwargs)

            with monkeypatch.context() as reading:
                reading.setattr(Path, "read_text", count_manifest)
                _, invalid = command(
                    "--workspace",
                    str(research),
                    "first-use",
                    "prepare",
                    "--sentence",
                    "Prepare my first use.",
                    "--date",
                    "not-a-date",
                )
                assert invalid["failure_code"] == "local_client.first_use_date_invalid"
                assert reads == [path]
            code, blocked = command("tryout", "run")
            assert (code, blocked["failure_code"], blocked["next_action"]) == (
                2,
                "data_layer.host_running",
                "USE_THE_SERVING_HOST_OR_NAME_A_FRESH_DATA_ROOT",
            ), blocked
            result, served = command("--workspace", str(research), "goal", "show", first["goal_id"])
            assert (result, served["goal_id"]) == (0, first["goal_id"]), served
        assert first["goal_id"] == str(app.first_use().goal_id)

    assert command("--workspace", str(research), "tryout", "run")[1]["failure_code"] == (
        "tryout.first_use_workspace"
    )
    workspace = select_tryout_workspace(project, None)
    initialize_research_workspace(workspace, purpose="TRYOUT")
    trial_manifest = read_research_workspace_manifest(workspace)
    assert workspace == project / "workspaces" / "tryout-1"
    assert trial_manifest.purpose == "TRYOUT"
    higher_research = project / "workspaces" / "tryout-2"
    with LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=trial_manifest,
        resolver=_Resolver(_resolved()) if order == "tryout-first" else None,
    ) as host:
        operations = host.operations
        assert operations is not None
        if order == "first-use-first":
            ordinary = operations.execute(
                Request(operation="GOAL_OPEN", goal_declaration={**FIRST_USE, "kind": "RESEARCH"})
            )
            wrapped = {**FIRST_USE, "kind": "TRYOUT"}
            collision = Request(
                operation="GOAL_OPEN", goal_id=UUID(ordinary["goal_id"]), goal_declaration=wrapped
            )
            key = declaration_hash(GoalDeclaration.model_validate(wrapped), "HUMAN")
            assert operations.execute(collision)["failure_code"] == "goal.already_open_revise_it"
            assert operations.goals.store.declared(key) is None

        # The CLI finds the running Host and uses its real GOAL_OPEN operation.
        opened = command("tryout", "run")
        assert (opened[0], opened[1]["state"]) == (0, "OPEN"), opened
        assert _json(host, "/api/session")["workspace_purpose"] == "TRYOUT"
        status, _, page = _request(host, "/workbench.html")
        assert status == 200
        assert_tryout_page(page.decode("utf-8"))
        exported = operations.execute(
            Request(operation="GOAL_EXPORT", goal_id=UUID(opened[1]["goal_id"]))
        )
        assert_tryout_page(exported["html"])
        if order == "tryout-first":
            assert entry.main(["--workspace", str(workspace), "workbench", "link"]) == 0
            assert json.loads(capsys.readouterr().out)["context"]["purpose"] == "TRYOUT"
            sealed_page = "<title>Saved Portfolio report</title><main>Sealed result</main>"
            service = operations.service
            assert service is not None
            with monkeypatch.context() as served:
                served.setattr(service, "open_html", lambda _: sealed_page)
                status, _, page = _request(host, "/report?result_hash=sealed-result")
            assert status == 200
            report_page = page.decode("utf-8")
            assert_tryout_page(report_page)
            assert "<main>Sealed result</main>" in report_page
            initialize_research_workspace(higher_research)
        else:
            assert operations.execute(collision)["failure_code"] == "goal.already_open_revise_it"
            explicit = operations.execute(replace(collision, goal_id=UUID(opened[1]["goal_id"])))
            assert explicit["goal_id"] == opened[1]["goal_id"]
        again = command("tryout", "run", "--sentence", "Continue the five-minute trial.")
        assert (again[0], again[1].get("goal_id")) == (0, opened[1]["goal_id"]), again
        assert (
            command(
                "--workspace",
                str(workspace),
                "first-use",
                "prepare",
                "--sentence",
                "Prepare my first use.",
                "--date",
                "not-a-date",
            )[1]["failure_code"]
            == "tryout.not_first_use"
        )
        monkeypatch.setattr(
            operations.preparation, "tasks", lambda: pytest.fail("read trial Tasks")
        )
        assert operations.goals.first_use() is None and not operations.goals.preparation_completed()
        trial = operations.goals.store.tryout()
        assert trial is not None and trial.declaration.kind == "TRYOUT"
        assert operations.execute(first_use)["failure_code"] == "tryout.not_first_use"
        for prohibited in (
            Request(operation="RUN", spec={}),
            Request(operation="STRATEGY_ACTIVATE_RUN", task_id=UUID(SESSION)),
        ):
            assert operations.execute(prohibited)["failure_code"] == ("tryout.write_refused")
        assert operations.workspace_session.task_control_registry.tasks() == ()
        completion = Request(
            operation="GOAL_SUBMIT",
            goal_id=trial.goal_id,
            goal_submission={
                "outcome": "NOT_ACHIEVED",
                "summary": "The trial left a closing report.",
                "criteria": [
                    {
                        "criterion_id": criterion.criterion_id,
                        "answer": "NOT_ASSESSED",
                        "note": "Closed.",
                    }
                    for criterion in trial.declaration.criteria
                ],
            },
        )
        if order == "first-use-first":
            assert operations.execute(completion)["state"] == "COMPLETE"
    if order == "tryout-first":
        with LocalPortfolioWebSession(
            workspace=workspace, workspace_manifest=trial_manifest, resolver=None
        ) as reopened:
            status, resumed = command("tryout", "run")
            assert (status, resumed["goal_id"]) == (0, str(trial.goal_id)), resumed
            assert reopened.operations is not None
            assert reopened.operations.execute(completion)["state"] == "COMPLETE"
    successor = project / "workspaces" / ("tryout-3" if order == "tryout-first" else "tryout-2")
    assert select_tryout_workspace(project, None) == successor
    if order == "tryout-first":
        initialize_research_workspace(successor, purpose="TRYOUT")
        with LocalPortfolioWebSession(
            workspace=successor,
            workspace_manifest=read_research_workspace_manifest(successor),
            resolver=None,
        ):
            status, new_trial = command("tryout", "run")
            assert (status, new_trial["state"]) == (0, "OPEN"), new_trial
            assert new_trial["goal_id"] != str(trial.goal_id)
    assert first_use_road.completed_first_use(research) is None
    assert app.operate(first_use, "HUMAN")["state"] == "OPEN"
    assert app.first_use() is not None and app.store.tryout() is None


def test_a_first_use_decides_its_own_preparations_data_issue_and_its_preparation_goes_on(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """Past the Host rule's cap the first use's agent decides each case, recorded and shown; its
    last decision resumes the same stopped Task in place (OP4, OP19)."""
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "1")  # its offline switch, not its runner's
    from alphalattice.control.data_platform import remediation_case
    from alphalattice.control.data_platform.contracts import (
        DataRemediationExecutionReceipt,
        DataRemediationExecutionSubmission,
    )
    from alphalattice.control.product_host.composition.local_web_session import (
        LocalPortfolioWebSession,
    )
    from alphalattice.foundation.feature_engine.inputs.gateway import FeatureInputExecutionStatus
    from alphalattice.foundation.market_data_ops.runtime.remediation import canonical_hash
    from alphalattice.protocols.actor_execution import ActorKind
    from tests._support import development_universe as universe
    from tests.researcher_methodology_surface.real_workspace import OBSERVED_AT

    # Keep the named cases and give Factor shared observations after the longest
    # lookback and before the sealed holdout.
    standard = replace(universe.STANDARD, minimum_history_calendar_years=5)
    listings = universe.LISTINGS + tuple(
        universe.Listing(f"DX{letter}", "SP500", sector)
        for letter, sector in zip("ABCDEF", ("Technology", "Healthcare") * 3, strict=True)
    )
    sessions = universe.calendar_sessions(standard=standard)
    provider = universe.DevelopmentProvider(
        moved=("DXA", "DXB", "DXC"),
        sessions=sessions,
        listings=listings,
        row_cap=(len(listings) + 1) * len(sessions),
    )
    live = LocalPortfolioWebSession.from_workspace(
        tmp_path / "first-use", clock=lambda: OBSERVED_AT
    )
    live.data_provider = provider
    live.data_source_loader = lambda **context: universe.bootstrap(
        context["observed_at"], listings=listings, standard=standard
    )

    def send(document: dict[str, Any], session: str = SESSION) -> tuple[int, dict[str, Any]]:
        path = tmp_path / f"request-{len(list(tmp_path.glob('request-*')))}.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        return _cli(live, *saved_request_line(path), session=session)

    with live:
        code, budget = send(
            {"operation": "CPU_BUDGET_SET", "cpu_budget": str(min(4, os.cpu_count() or 1))}
        )
        assert code == 0 and _code(budget) is None, budget
        declaration = tmp_path / "first-use.json"
        declaration.write_text(
            json.dumps({**FIRST_USE, "first_use_list": "large"}), encoding="utf-8"
        )
        code, opened = _cli(live, "goal", "open", "--file", str(declaration))
        assert code == 0, opened
        delegation = f"first-use-goal:{opened['goal_id']}"

        def closed(workspace: Path, *, now: datetime) -> NetworkAccess:
            assert now == OBSERVED_AT  # the Host's clock, never the machine's
            return NetworkAccess(False, "DEFAULT")

        with monkeypatch.context() as patch:
            patch.setattr(live.operations.preparation, "provider", None)
            patch.setattr(
                "alphalattice.control.product_host.data_preparation.application.network_access",
                closed,
            )
            for owner in ("portfolio_operations_dispatch", "portfolio_operations_sessions"):
                patch.setattr(
                    f"alphalattice.control.product_host.composition.{owner}.network_access",
                    closed,
                )
            code, preview = _cli(live, "preparation", "plan")
            code, hint = send({"operation": "NETWORK_ACCESS"})
            # The plan was held, so its words name a way out; the plain read orders nothing.
            held = {**preview["source_access"]["network_access"], "next_action": None}
            assert {key: hint[key] for key in held} == held
            token = REQUEST_PROVENANCE.set(RequestProvenance(goal_id=opened["goal_id"]))
            try:
                human = live.operations.execute(Request(operation="NETWORK_ACCESS"), caller="HUMAN")
            finally:
                REQUEST_PROVENANCE.reset(token)
            assert "delegation" not in human
            assert human["next_action"] == "ASK_A_PERSON_TO_ALLOW_NETWORK_ACCESS"
        code, offline = send({"operation": "NETWORK_ACCESS"})
        assert offline["decided_by"] == "OPERATOR_OFFLINE_SWITCH"
        assert "delegation" not in offline and offline["next_requests"] == {}
        access = preview["source_access"]["network_access"]
        assert access["delegation"] == delegation
        assert access["next_action"] == "SET_NETWORK_UNDER_FIRST_USE_DELEGATION"
        assert access["next_requests"]["set"] == {
            "operation": "NETWORK_ACCESS_SET",
            "network_enabled": True,
        }
        code, plan = _cli(live, "preparation", "plan")
        code, started = send(plan["next_requests"]["confirm"])
        assert started["status"] == "ADMITTED", started  # exit 3: the queued Task is pending
        live.dispatcher.drain_for_tests(timeout=900)
        registry = live.session.task_control_registry
        stopped = registry.task(UUID(started["task_id"]))
        assert stopped.failure_code == "data.truth_review_required", stopped

        def page_projection() -> dict[str, Any]:
            requests = {
                "preparation": Request(operation="WORKSPACE_PREPARE_READBACK"),
                "issues": Request(operation="DATA_ISSUES"),
                "decisions": Request(operation="PENDING_DECISIONS"),
                "recovery": Request(operation="TASK_RECOVERY", task_id=stopped.task_id),
                "dataUpdate": Request(operation="DATA_UPDATE_READBACK"),
                "activity": Request(operation="ACTIVITY_LIST", limit=200, watch=(stopped.task_id,)),
            }
            return {
                key: live.operations.execute(request, caller="HUMAN")
                for key, request in requests.items()
            }

        blocked_page = page_projection()

        code, issues = _cli(live, "issue", "list")
        assert issues["delegated_by"] == delegation
        code, prepared = _cli(
            live,
            "bundle",
            "prepare",
            "--role",
            "DATA",
            "--task",
            str(stopped.task_id),
            "--dir",
            str(tmp_path / "data-bundle"),
        )
        assert code == 0 and prepared["status"] == "AGENT_BUNDLE_READY", prepared
        material = "\n".join(
            (tmp_path / "data-bundle" / file["name"]).read_text("utf-8")
            for file in prepared["files"]  # the bundle is one Markdown file
        )
        payload = material.split("Current data issue readback for this Task\n", 1)[1]
        view = json.loads(
            "\n".join(
                line
                for line in payload.splitlines()
                if not line.startswith("The Task's data and issues (part ")
            )
        )
        assert view["delegated_by"] == issues["delegated_by"] == delegation
        assert str(stopped.task_id) in material
        for issue in issues["issues"]:
            case = issue["case"]
            assert case["case_token"] in material and case["evidence_hash"] in material
            assert all(option["option_id"] in material for option in case["options"])
        # Three names move at once, past the rule's 2%: each is left to the agent.
        assert issues["escalated_by_rule"]["listing_count"] == 3, issues
        escalated = [
            e
            for e in live.operations.goals.store.attributed(UUID(opened["goal_id"]))
            if e.get("operation") == "DATA_ISSUE_CONFIRM" and e.get("decided_by") == "RULE"
        ]
        assert {(e["status"], e["option_id"]) for e in escalated} == {
            ("ESCALATED", "escalate_data_truth_conflict")
        } and len(escalated) == 3, escalated
        assert not any(name.startswith("delegate:") for name in issues["next_requests"])
        previews = sorted(name for name in issues["next_requests"] if name.startswith("preview:"))
        choice = min(previews, key=lambda name: ("retain" not in name, name))
        code, preview = send(issues["next_requests"][choice])
        assert preview["confirmation"] == "FIRST_USE_DELEGATION", preview
        assert preview["executors"]["delegated_confirmation"] == delegation
        # The list already offers that confirm: the agent needs no preview to decide.
        confirm = issues["next_requests"][choice.replace("preview:", "confirm:", 1)]
        assert confirm == preview["next_requests"]["confirm"]

        # Another agent, outside the goal, may not decide it.
        code, refused = send(preview["next_requests"]["confirm"], session=OTHER_SESSION)
        assert code == 2 and _code(refused) == "feature_input.human_confirmation_required"
        # A stale case, or a choice the case never offered, is refused with the way back.
        offered = preview["next_requests"]["confirm"]
        for wrong, failure in (
            (
                {**offered, "data_issue_case_token": fixture_digest("stale case")},
                "feature_input.case_no_longer_pending",
            ),
            (
                {**offered, "data_issue_option_id": "use_unique_verified_alias_for_this_run"},
                "feature_input.option_changed",
            ),
        ):
            code, refused = send(wrong)
            assert code == 2 and _code(refused) == failure, refused
            assert refused["detail"] and refused["next_action"] == "DATA_ISSUES"
            [read] = list(refused["next_requests"].values())
            assert read == {"operation": "DATA_ISSUES"}
            code, recovered = send(read)
            assert code == 0 and recovered["case_count"] == len(issues["issues"]), recovered
            assert registry.task(stopped.task_id) == stopped  # A recovery read applies no choice.

        code, decided = send(preview["next_requests"]["confirm"])
        assert code == 0 and _code(decided) is None, decided
        page = page_projection()
        resolution = next(
            i for i in page["issues"]["issues"] if i["case"]["case_token"] == decided["case_token"]
        )["resolution"]
        assert resolution["receipt"]["actor_submission"]["actor_kind"] == "EXTERNAL_AUTOMATION"
        assert resolution["receipt"]["actor_submission"]["actor_id"] == f"claude-code:{SESSION}"
        assert resolution["receipt"]["submission"]["proposal"]["rationale"] == delegation
        operations = [
            i["payload"]
            for i in page["activity"]["items"]
            if i["payload"].get("operation") == "DATA_ISSUE_CONFIRM"
            and i["payload"].get("subject", {}).get("delegation") == delegation
        ]
        assert operations and all(p["caller"] == "EXTERNAL_AUTOMATION" for p in operations)
        receipt = DataRemediationExecutionReceipt.model_validate(resolution["receipt"])
        payload = receipt.submission.model_dump(mode="json", exclude={"submission_hash"})
        payload["proposal"]["rationale"] = "legacy decision"
        submission = DataRemediationExecutionSubmission(
            **payload, submission_hash=canonical_hash(payload)
        )
        common = receipt.model_dump(exclude={"kind", "actor_submission", "receipt_hash"})
        common["submission"] = submission
        legacy = remediation_case.seal_validated_data_remediation_execution(
            **common, actor_kind=ActorKind.HUMAN, actor_id=delegation
        )
        assert _cli(live, "goal", "take", opened["goal_id"], session=OTHER_SESSION)[0] == 0
        goals = live.operations.goals
        assert goals.recorded_data_confirmation(receipt)
        assert not goals.recorded_data_confirmation(legacy)
        foreign = remediation_case.seal_validated_data_remediation_execution(
            **receipt.model_dump(exclude={"kind", "actor_submission", "receipt_hash"}),
            actor_kind=ActorKind.EXTERNAL_AUTOMATION,
            actor_id=f"claude-code:{OTHER_SESSION}",
        )
        assert not goals.recorded_data_confirmation(foreign)
        accepted = next(
            e
            for e in goals.store.attributed(UUID(opened["goal_id"]))
            if e.get("status") == "CONFIRMED_PENDING_REVALIDATION"
        )
        for wrong in (
            {},
            *(
                {**accepted, key: value}
                for key, value in (
                    ("operation", "DATA_ISSUE_PREVIEW"),
                    ("status", "REFUSED"),
                    ("case_token", fixture_digest("different recorded case")),
                    ("option_id", "other"),
                    ("agent_session", OTHER_SESSION),
                    ("delegation", "other"),
                    ("recorded_at", (OBSERVED_AT - timedelta(seconds=1)).isoformat()),
                    ("recorded_at", (OBSERVED_AT + timedelta(hours=FIRST_USE_HOURS)).isoformat()),
                )
            ),
        ):
            with monkeypatch.context() as proof:
                proof.setattr(goals.store, "attributed", lambda _, entry=wrong: (entry,))
                assert not goals.recorded_data_confirmation(receipt), wrong
        head = goals.store.head(UUID(opened["goal_id"]))
        unrelated = head.model_copy(
            update={"declaration": head.declaration.model_copy(update={"kind": "RESEARCH"})}
        )
        with monkeypatch.context() as proof:
            proof.setattr(goals.store, "head", lambda _: unrelated)
            assert not goals.recorded_data_confirmation(receipt)
        with monkeypatch.context() as proof:
            proof.setattr(goals, "clock", lambda: OBSERVED_AT + timedelta(days=2))
            proof.setattr(
                goals.store, "head", lambda _: head.model_copy(update={"state": "ABANDONED"})
            )
            assert goals.recorded_data_confirmation(receipt)
        panel = live.operations.data_issues.panel
        for retained in (receipt, legacy):
            with monkeypatch.context() as readers:
                prior = {
                    "receipt": retained.model_dump(mode="json"),
                    "effect": {"failure_reasons": []},
                }
                readers.setattr(panel, "feature_input_resolution", lambda _, record=prior: record)
                code, repeated = send(preview["next_requests"]["confirm"], session=OTHER_SESSION)
                assert (code, repeated["status"]) == (0, "ALREADY_APPLIED")
                assert repeated["receipt_hash"] == retained.receipt_hash
        app_dir = SCRIPT.parent.parent / "src/alphalattice/interface/local_application/assets"
        (tmp_path / "page-feed.json").write_text(
            json.dumps({**blocked_page, "decided": page}), encoding="utf-8"
        )
        run_node(
            [
                str(
                    Path(__file__).resolve().parents[3]
                    / "tests/portfolio_strategy_lab"
                    / "workbench_workspace.cjs"
                ),
                str(app_dir / "workbench-source/js/app"),
                "--blocked-preparation",
            ],
            missing="The Workbench holder requires the installed Node runtime.",
            required=True,
            input=json.dumps({**blocked_page, "decided": page}),
            text=True,
            check=True,
            timeout=15,
        )
        # The other two decided, the last resumes the same Task in the same act.
        assert decided["decisions_complete"] is False and "continued" not in decided
        code, issues = _cli(live, "issue", "list")
        confirmations = [
            value
            for value in issues["next_requests"].values()
            if value["operation"] == "DATA_ISSUE_CONFIRM"
            and value["data_issue_option_id"] == "retain_isolated_raw_move_with_caveat"
        ]
        assert len(confirmations) == 2
        for index, confirmation in enumerate(confirmations):
            code, last = send(confirmation)
            assert code == (0 if index == 0 else 3) and _code(last) is None, last
        assert last["decisions_complete"] is True, last
        assert last["continued"]["status"] == "ADMITTED"
        assert last["continued"]["lifecycle"] == "QUEUED"
        assert last["continued"]["task_id"] == str(stopped.task_id), last
        assert last["next_requests"]["status"]["task_id"] == str(stopped.task_id)
        from alphalattice.control.product_host.data_preparation import application as preparing
        from alphalattice.control.product_host.research_authoring import factor_inputs

        answered = []  # a request the Host answers right after each of the publication's writes
        for owner in (preparing, factor_inputs):

            def written(
                *args: Any, write: Any = owner.update_research_workspace_manifest, **kw: Any
            ):
                result = write(*args, **kw)
                answered.append(_request(live, "/api/experiments/controls")[2])
                return result

            monkeypatch.setattr(owner, "update_research_workspace_manifest", written)
        live.dispatcher.drain_for_tests(timeout=900)
        continued = registry.task(stopped.task_id)
        # The development standard's Factor floor (ten listings) lets the first use run through.
        assert continued.lifecycle.value == "SUCCEEDED", continued.failure_code
        assert len(answered) == 2  # the experiment input's write, then the data update's
        assert not [body for body in answered if b"configuration_changed_restart" in body]
        assert [t.task_kind for t in registry.tasks()].count("workspace_preparation") == 1
        applied = panel.feature_input_resolution(decided["case_token"])
        assert applied["receipt"] == resolution["receipt"]
        assert applied["effect"]["status"] == FeatureInputExecutionStatus.RAW_VALUE_RETAINED.value
        pending = live.operations.data_issues.readback()
        assert not any(
            r.get("data_issue_case_token") == decided["case_token"]
            for r in pending["next_requests"].values()
        )

        code, shown = _cli(live, "goal", "show", opened["goal_id"])
        step = next(
            s
            for s in shown["record"]["delegated_steps"]
            if s["operation"] == "DATA_ISSUE_CONFIRM"
            and s.get("agent_session") == SESSION
            and s["status"] == "CONFIRMED_PENDING_REVALIDATION"
            and s["case_token"] == decided["case_token"]
        )
        assert (step["delegation"], step["agent_session"]) == (delegation, SESSION)
        assert (step["case_token"], step["option_id"]) == (
            preview["next_requests"]["confirm"]["data_issue_case_token"],
            preview["next_requests"]["confirm"]["data_issue_option_id"],
        )

        code, controls = send({"operation": "EXPERIMENT_CONTROLS"})
        assert code == 0 and controls["template"], controls
        code, plan = send(
            {"operation": "EXPERIMENT_PLAN", "experiment_document": controls["template"]}
        )
        assert code == 0 and plan["status"] == "PLANNED", plan
        _, admitted = send(
            {"operation": "EXPERIMENT_RUN", "experiment_plan_hash": plan["plan_hash"]}
        )
        assert admitted["status"] == "ADMITTED", admitted
        live.dispatcher.drain_for_tests(timeout=900)
        code, study = _cli(live, "study", "show", admitted["task_id"])
        assert code == 0 and study["status"] == "EXPERIMENT_PUBLISHED", (
            study.get("failure_code"),
            [
                (item.stage_id, item.failure_code, item.failure_cause)
                for item in registry.work_items(UUID(admitted["task_id"]))
            ],
        )
        assert study["standing"]["execution"] == "SUCCEEDED", study["standing"]
        assert study["standing"]["evidence"] == "DEVELOPMENT", study["standing"]
        assert study["evidence"]["artifact_uris"], study["evidence"]
        code, experience = send({"operation": "EXPERIENCE_READ"})
        assert code == 0, experience
        (trial,) = [row for row in experience["trials"] if row["task_id"] == study["task_id"]]
        assert trial["outcome"] == "completed" and trial["artifact_id"], trial
        assert trial["method"] == study["program"]["kind"], trial
        request.node.user_properties.extend(
            [
                ("first_use_result", study["standing"]["evidence"]),
                ("first_use_trial", trial["trial_id"]),
            ]
        )


@pytest.mark.proves("product_host.the_rule_settles_every_update_and_its_owner_keeps_the_choice")
def test_a_workspace_rule_decides_every_update_and_keeps_its_choices_with_the_owner(tmp_path):
    """An update's choices stand under the one open Goal that admitted it, else under its own
    Task, never a closed or unrelated Goal; each audit its Task ran is recorded once,
    whatever their number."""
    from alphalattice.control.data_platform.data_decision_rule import (
        FULL_HISTORY,
        DataDecisionRule,
    )

    def whose(decide):
        """The authority a rule's record would name, read from one audit it approves."""
        before = {record: len(app.store.attributed(record)) for record in (task, goal_id)}
        assert decide.audit({f"W{sum(before.values())}": "W"})
        (record,) = [r for r, n in before.items() if len(app.store.attributed(r)) > n]
        return record, app.store.attributed(record)[-1]["authority"]

    now, task = datetime(2026, 10, 2, tzinfo=UTC), UUID(int=8)
    update = UUID(int=10)
    app = GoalApplication(
        goal_store(tmp_path, "workspace"),
        lambda: now,
        lambda *_: {},
        lambda _: now,
        {
            task: ("portfolio_public_watermark_advancement", "RUNNING", None),
            update: ("workspace_data_update", "RUNNING", None),
        }.get,
        workspace=tmp_path,
    )
    opened = app.operate(
        Request(
            operation="GOAL_OPEN",
            goal_declaration={**FIRST_USE, "kind": "RESEARCH"},
            change_reason="Daily use",
        ),
        "EXTERNAL_AUTOMATION",
    )
    goal_id = UUID(str(opened["goal_id"]))
    publish_research_workspace_manifest(tmp_path, ResearchWorkspaceManifest.research_only("daily"))
    assert whose(app.data_rule(task)) == (task, "workspace-rule-task")
    app.store.attribute(goal_id, {"task_id": str(task), "operation": "STATUS"})
    assert whose(app.data_rule(task)) == (task, "workspace-rule-task")
    app.store.attribute(goal_id, {"task_id": str(task), "operation": "RESEARCH_UPDATE_RUN"})
    decide = app.data_rule(task)
    assert decide is not None
    assert app.data_rule(UUID(int=9)) is None

    def audits(goal: UUID = goal_id) -> list[tuple[str, list[str]]]:
        rows = app.store.attributed(goal)
        return [(e["status"], e["listing_ids"]) for e in rows if e.get("operation") == FULL_HISTORY]

    assert decide.audit({"L1": "AAA", "L2": "BBB"})
    assert decide.audit({"L1": "AAA", "L4": "DDD"})  # only what the ledger lacks is recorded
    assert not decide.audit({"L1": "AAA"})
    assert audits() == [("DECIDED_BY_RULE", ["L1", "L2"]), ("DECIDED_BY_RULE", ["L4"])]
    assert [
        pair[0] for pair in app.store.rule_audits(str(task), app.store.attributed(goal_id))
    ] == [
        "L1",
        "L2",
        "L4",
    ]
    # Inside an open first use its delegation comes first, even for a data update's run, and its
    # step names the audit's listings; a record that fails is not taken for one kept.
    opened = app.operate(
        Request(operation="GOAL_OPEN", goal_declaration=FIRST_USE), "EXTERNAL_AUTOMATION"
    )
    first_use = UUID(str(opened["goal_id"]))
    app.store.attribute(first_use, {"task_id": str(update), "operation": "DATA_UPDATE_RUN"})
    first = app.data_rule(update)
    attribute = app.store.attribute
    app.store.attribute = lambda *_: (_ for _ in ()).throw(OSError("locked"))  # type: ignore[method-assign]
    with pytest.raises(OSError, match="locked"):
        first.audit({"L6": "FFF"})
    app.store.attribute = attribute  # type: ignore[method-assign]
    payers = {f"PAYER{n}": f"PAYER{n}" for n in range(30)}  # a busy ex-dividend day
    assert first.audit(payers)
    head = app.store.head(first_use)
    steps = app.record(head)["delegated_steps"]
    assert [(s["status"], s["symbols"]) for s in steps if s["operation"] == FULL_HISTORY] == [
        ("DECIDED_BY_RULE", sorted(payers)),
    ]
    owned = [e for e in app.store.attributed(first_use) if e.get("operation") == FULL_HISTORY]
    assert {e["authority"] for e in owned} == {"first-use-goal"}
    publish_research_workspace_manifest(
        tmp_path,
        ResearchWorkspaceManifest.create(
            workspace_id="daily",
            default_strategy_package_id=None,
            default_score_source_mode=None,
            strategy_artifacts=(),
            data_decision_rule=DataDecisionRule(max_cases=0),
            strategy_installation="NOT_INSTALLED",
        ),
    )
    assert app.data_rule(task) is None
    publish_research_workspace_manifest(tmp_path, ResearchWorkspaceManifest.research_only("daily"))
    app.operate(
        Request(operation="GOAL_ABANDON", goal_id=goal_id, change_reason="Finished elsewhere"),
        "EXTERNAL_AUTOMATION",
    )
    assert not decide.audit({"L6": "FFF"})  # its Goal's authority has ended
    assert whose(app.data_rule(task)) == (task, "workspace-rule-task")


SENTENCES = {"first": ("The first sentence.", "2026-10-01"), "second": ("Another.", "2026-10-02")}


def _project_goals(release: Path, name: str, now: list[datetime], prepared: bool = False) -> Any:
    """The goals of a real, empty research workspace in a release folder's `workspaces/`."""
    workspace = release / "workspaces" / name
    initialize_research_workspace(workspace)
    manifest = read_research_workspace_manifest(workspace)
    store = goal_store(workspace / "artifacts", manifest.workspace_id)
    return GoalApplication(
        store,
        lambda: now[0],
        lambda *_: {},
        lambda _: now[0],
        lambda _: None,
        workspace=workspace,
        preparation_completed=lambda: prepared,
    )


def _ask(
    goals: Any, sentence: str, session: str, goal_id: UUID | None = None, **changes: Any
) -> dict[str, Any]:
    objective, named = SENTENCES[sentence]
    declaration = {**FIRST_USE, "objective": objective, "target_date": named, **changes}
    opened: dict[str, Any] = goals.operate(
        Request(operation="GOAL_OPEN", goal_id=goal_id, goal_declaration=declaration),
        "codex:lead",
        RequestProvenance(vendor="codex", session=session),
    )
    return opened


@pytest.mark.proves("product_host.a_first_use_keeps_the_list_it_started_on")
def test_a_first_use_starts_on_the_nasdaq_100_and_another_date_names_its_own_list(
    tmp_path: Path,
) -> None:
    """Named by nobody, a new one's list is the Nasdaq-100. Asked for another date, one begun on
    the large list is refused with its own command."""
    now = [datetime(2026, 9, 30, 21, tzinfo=UTC)]
    goals = _project_goals(tmp_path, "new", now)
    _ask(goals, "first", "lead")
    assert goals.first_use().declaration.first_use_list == "nasdaq-100"

    large = _project_goals(tmp_path / "other", "large", now)
    _ask(large, "first", "lead", first_use_list="large")
    refused = _ask(large, "second", "lead", first_use_list="nasdaq-100")
    assert refused["failure_code"] == "goal.first_use_already_opened"
    assert refused["next_command"].count("--list large") == 1


@pytest.mark.proves("product_host.a_first_use_keeps_the_list_it_started_on")
@pytest.mark.parametrize("began", ["nasdaq-100", "large", None], ids=["small", "large", "older"])
def test_a_first_use_goes_on_with_its_own_list_whatever_list_is_named(
    tmp_path: Path, began: str | None
) -> None:
    """Its sentence sent again with the other list named goes on with the list it began on and
    says so, in its own session and in another's, and in a new session once its permission has
    ended. One older than the choice wrote no list down: its list is the large one."""
    now = [datetime(2026, 9, 30, 21, tzinfo=UTC)]
    goals = _project_goals(tmp_path, "one", now)
    with pytest.MonkeyPatch.context() as before:
        if began is None:
            before.setattr(FirstUseJourney, "declared", lambda _, declaration: declaration)
        opened = _ask(
            goals, "first", "lead", **({} if began is None else {"first_use_list": began})
        )
    own, other = began or "large", "large" if began == "nasdaq-100" else "nasdaq-100"
    for session in ("lead", "second"):
        for named in ({}, {"first_use_list": own}, {"first_use_list": other}):
            taken = _ask(goals, "first", session, **named)
            assert (taken["status"], taken["goal_id"]) == ("REUSED_EXACT", opened["goal_id"])
            assert ("list_kept" in taken) == (named == {"first_use_list": other}), named
    assert taken["list_kept"].index(own) < taken["list_kept"].index(other)

    now[0] += timedelta(hours=FIRST_USE_HOURS)
    resumed = _ask(goals, "first", "third", first_use_list=other)
    assert resumed["goal_id"] != opened["goal_id"] and "list_kept" in resumed
    assert goals.first_use().declaration.first_use_list == began


@pytest.mark.proves("product_host.a_first_use_keeps_the_list_it_started_on")
@pytest.mark.parametrize(
    ("starts_on", "starts"),
    [("nasdaq-100", "STRATEGY_DEPLOY"), ("large", "STRATEGY_ACTIVATE")],
)
def test_a_first_use_delegates_the_one_start_of_its_list(
    tmp_path: Path, starts_on: str, starts: str
) -> None:
    """The small list's sentence is the yes to its example; the large list's, to its book."""
    goals = _project_goals(tmp_path, starts_on, [datetime(2026, 9, 30, 21, tzinfo=UTC)])
    _ask(goals, "first", "lead", first_use_list=starts_on)
    goal, ways = goals.first_use(), ("STRATEGY_DEPLOY", "STRATEGY_ACTIVATE")
    given = [way for way in ways if goals.delegation(goal, way, "EXTERNAL_AUTOMATION")]
    assert given == [starts]


TASK = {
    **dict.fromkeys(
        ("current_stage", "queued_next_task_id", "latest_failure_code", "submitted_by")
    ),
    **dict.fromkeys(("cancel_available", "cancel_pending"), False),
    **dict.fromkeys(("verified_stage_count", "total_stage_count"), 1),
    **{"task_id": str(UUID(int=7)), "task_kind": "factor_research", "lifecycle": "SUCCEEDED"},
    **{
        "goal_summary": "One study.",
        "running_since": None,
        "last_activity_at": "2026-10-02T15:00:00+00:00",
    },
}
BOOK = {"disposition": "REUSED_EXACT", "command_kind": "portfolio_public_development_replay"}
BOOK |= dict.fromkeys(("task_id", "refusal_detail", "lifecycle"))
BOOK["result_hash"] = fixture_digest("a kept book")
BRIEF, LONG, LONGEST = "Read today's book", "\U0001f4d6" * 1200, "\U0001f4d6" * 2400


@pytest.mark.proves("product_host.an_unfinished_first_use_is_found_again")
@pytest.mark.parametrize(
    ("code", "exit_code", "read", "goes_on", "sentence", "mode"),
    [
        pytest.param(DELIVERY_LOST, 4, None, True, BRIEF, "ordinary", id="cut-as-it-was-sent"),
        pytest.param(
            "local_client.service_not_running",
            4,
            "STATUS",
            True,
            BRIEF,
            "ordinary",
            id="host-stopped-after-work",
        ),
        pytest.param(DELIVERY_LOST, 2, "STATUS", True, BRIEF, "ordinary", id="cut-as-it-followed"),
        pytest.param("catalog.replace_blocked", 2, None, True, BRIEF, "ordinary", id="held-file"),
        pytest.param(
            "catalog.replace_blocked",
            2,
            "STATUS",
            False,
            BRIEF,
            "ordinary",
            id="held-file-with-a-way-on",
        ),
        pytest.param(
            DELIVERY_LOST, 4, None, True, LONG, "ordinary", id="cut-as-a-long-one-was-sent"
        ),
        pytest.param(
            DELIVERY_LOST, 4, None, True, LONGEST, "ordinary", id="cut-as-the-longest-was-sent"
        ),
        pytest.param(
            DELIVERY_LOST, 2, "STATUS", True, LONGEST, "ordinary", id="cut-as-the-longest-followed"
        ),
        pytest.param(DELIVERY_LOST, 4, None, True, BRIEF, "saved", id="cut-with-output"),
        pytest.param(ROAD_WAIT_EXPIRED, 3, None, True, BRIEF, "wait", id="wait-exhausted"),
        pytest.param(
            "local_client.service_not_running",
            4,
            "STATUS",
            True,
            BRIEF,
            "codex-mcp",
            id="host-stopped-with-mcp-start",
        ),
        pytest.param(
            "local_client.service_not_running",
            4,
            "STATUS",
            True,
            BRIEF,
            "codex-terminal",
            id="host-stopped-with-terminal-start",
        ),
    ],
)
def test_a_first_use_stopped_by_a_fault_prints_its_own_line(
    tmp_path, monkeypatch, capsys, code, exit_code, read, goes_on, sentence, mode
):
    """A cut connection or a held file leaves the same line to go on, unless a refusal offered its
    own way. A sentence too long for the answer's bound is left for the caller to put back; the
    full view prints it whole."""

    def step(*_: Any) -> dict[str, Any]:
        if exit_code in {3, 4}:
            if code == "local_client.service_not_running":
                sent = client._SENT_WORK.get()
                assert sent is not None
                sent.latest = {"operation": "EXPERIMENT_RUN", "task_id": TASK["task_id"]}
            raise client.LocalResearchClientError(code) from ConnectionResetError()
        offered = {"next_requests": {"read": {"operation": read, "task_id": TASK["task_id"]}}}
        return {"status": "REFUSED", "failure_code": code, **(offered if read else {})}

    workspace = tmp_path
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    if mode.startswith("codex-"):
        monkeypatch.setattr(cli_contract, "os", SimpleNamespace(**{**vars(os), "name": "nt"}))
        monkeypatch.setenv("CODEX_THREAD_ID", str(UUID(int=1)))
        monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        root_name = "alphalattice-data" if mode == "codex-mcp" else "other-data"
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(native_bridge, "session_project", lambda *_: tmp_path.resolve())
        monkeypatch.setattr(cli_contract, "data_root", lambda: tmp_path / root_name)
    served = SimpleNamespace(workspace=workspace, timeout=1.0, goal=None, workspace_purpose=None)
    monkeypatch.setattr(client, "attached", lambda *_, **__: served)
    monkeypatch.setitem(client.AGENT_STEPS, "first-use", step)
    line = ["first-use", "prepare", "--sentence", sentence, "--date", "2026-10-02"]
    options = ["--workspace", str(workspace), "--request-timeout", "37"]
    saved = tmp_path / "answer file.json"
    if mode == "saved":
        line += ["--output", str(saved)]
    if mode in {"saved", "wait"}:
        line += ["--max-wait", "43"]
    sent_line = [*options, *line]
    original_line = [*options, "--data-root", str(tmp_path / "data root"), *line]
    assert (
        cli.main(sent_line, serve=lambda _: pytest.fail("no serve"), original_line=original_line)
        == exit_code
    )
    printed = capsys.readouterr().out
    assert len(printed) <= client.BOUNDED_READ_BYTES
    answer = json.loads(printed)
    if goes_on and mode not in {"saved", "wait"}:
        cli.main([*options, "--view", "full", *line], serve=lambda _: 99)
        whole = shlex.split(json.loads(capsys.readouterr().out)["next_command"])
        assert whole[-len(line) :] == line
        assert whole[whole.index("--request-timeout") + 1] == "37"
    ways = {*(answer.get("next_commands") or {}), *answer.get("omitted_sections", ())}
    assert answer["failure_code"] == code
    if mode.startswith("codex-"):
        requests = answer["next_requests"]
        assert list(requests) == ["serve", "read"]
        assert requests["read"] == {"operation": "STATUS", "task_id": TASK["task_id"]}
        assert "read" not in (answer.get("next_commands") or {})
        assert shlex.join(["task", "show", TASK["task_id"]]) in answer["detail"]
        if mode == "codex-mcp":
            assert answer["next_action"] == "SERVE_WITH_THE_MCP_TOOL"
            assert requests["serve"] == {
                "mcp_tool": {
                    "server": "alphalattice",
                    "name": "serve_workspace",
                    "arguments": {"workspace": str(workspace.resolve())},
                }
            }
        else:
            assert answer["next_action"] == "RUN_TERMINAL_COMMAND_FROM_ANOTHER_TERMINAL"
            assert requests["serve"] == {"terminal_command": answer["terminal_command"]}
            assert answer["terminal_command"][-3:] == ["serve", "--no-browser", "--detach"]
    else:
        assert not read or {"read", "next_requests.read"} & ways
        if code == "local_client.service_not_running":
            commands = answer["next_commands"]
            assert list(commands) == ["serve", "read"]
            assert shlex.split(commands["serve"])[-3:] == ["serve", "--no-browser", "--detach"]
            assert shlex.split(commands["read"])[-3:] == ["task", "show", TASK["task_id"]]
    offered = answer.get("next_command")
    if mode in {"saved", "wait"}:
        sent = shlex.split(offered)
        assert "--request-timeout" in sent
        assert sent[sent.index("--request-timeout") + 1] == "37"
        output_index = next(
            i for i, part in enumerate(sent) if part.partition("=")[0] == "--output"
        )
        _, equals, token_value = sent[output_index].partition("=")
        output = token_value if equals else sent[output_index + 1]
        unchanged = [part for part in original_line if part not in {"--output", str(saved)}]
        assert sent[1:output_index] + sent[output_index + (1 if equals else 2) :] == unchanged
        assert Path(output).is_absolute()
        if mode == "saved":
            assert Path(output) == saved.with_name("answer file.wake1.json")
        return
    if sentence != BRIEF:
        assert offered is None
        offered, line[3] = answer["next_templates"]["first_use"], "<sentence>"
    sent = shlex.split(offered or "")
    assert sent[-len(line) :] == (line if goes_on else [])


@pytest.mark.proves("product_host.an_unfinished_first_use_is_found_again")
@pytest.mark.parametrize("accepted", [1, 0], ids=["after-its-first-request", "before-any"])
def test_a_first_use_whose_host_is_gone_prints_its_line_once_work_was_sent(
    tmp_path, monkeypatch, capsys, accepted
):
    """The Host dies between two of its requests, where nobody listens for the second: the line
    goes on, as where a request is cut. Gone before the first, it is started and nothing is sent."""
    connection = client.LocalResearchConnection(
        workspace=str(tmp_path),
        workspace_id="test",
        url="http://127.0.0.1:40003",
        instance="0" * 32,
        token="0" * 32,
    )
    taken = []

    class Exchange:
        def request(self, _verb, _path, *, body, headers):
            if len(taken) == accepted:
                raise ConnectionRefusedError
            taken.append(json.loads(body)["operation"])

        def getresponse(self):
            answer = {"status": "ACCEPTED", "task_id": TASK["task_id"]}
            read = lambda: json.dumps(answer).encode("utf-8")
            return SimpleNamespace(status=200, read=read, getheader=lambda _: None)

        def close(self):
            pass

    def step(served, _args):
        for _ in range(2):
            served.request({"operation": "WORKSPACE_PREPARE"})

    contact = thin_cli.HostContact("SERVING", json.loads(connection.to_json()))
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    monkeypatch.setattr(client, "connect_current_host", lambda *_, **__: contact)
    monkeypatch.setattr(client, "loopback_connection", lambda *_: Exchange())
    monkeypatch.setitem(client.AGENT_STEPS, "first-use", step)
    line = ["first-use", "prepare", "--sentence", BRIEF, "--date", "2026-10-02"]
    assert cli.main(["--workspace", str(tmp_path), *line], serve=lambda _: 99) == 4
    answer = json.loads(capsys.readouterr().out)
    assert answer["failure_code"] == "local_client.service_not_running"
    assert taken == ["WORKSPACE_PREPARE"] * accepted
    assert shlex.split(answer.get("next_command") or "")[-len(line) :] == line * accepted
    if accepted:
        assert answer["next_requests"]["read"] == {
            "operation": "STATUS",
            "task_id": TASK["task_id"],
        }
    else:
        assert {"serve", "retry"} <= answer["next_commands"].keys()


@pytest.mark.proves("local_application.a_plan_a_held_file_refused_is_sent_again")
@pytest.mark.parametrize("offered", [False, True], ids=["none", "its-own-way"])
def test_an_updates_plan_a_held_file_refused_prints_itself_again(
    tmp_path, monkeypatch, capsys, offered
):
    """Planning again is what goes on once the file is let go, unless the refusal offered its own
    way. A read that reports a stop with that code is never told to read it again."""
    way = {"next_requests": {"read": {"operation": "STATUS", "task_id": TASK["task_id"]}}}
    refusal = {"status": "REFUSED", "failure_code": "catalog.replace_blocked"}
    refusal |= way if offered else {}
    served = SimpleNamespace(workspace=tmp_path, timeout=1.0, goal=None, workspace_purpose=None)
    served.exchange = lambda *_, **__: (dict(refusal), json.dumps(refusal).encode())
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    monkeypatch.setattr(client, "attached", lambda *_, **__: served)

    def printed(*line: str) -> dict[str, Any]:
        assert cli.main(["--workspace", str(tmp_path), *line], serve=lambda _: 99) == 2
        return json.loads(capsys.readouterr().out)

    line = ["research-update", "plan", "--package", "RETURN_G6_MU_ONLY"]
    again = shlex.split(printed(*line).get("next_command") or "")
    assert again[-len(line) :] == ([] if offered else line)
    assert "next_command" not in printed("workspace", "show")


@pytest.mark.proves("product_host.an_unfinished_first_use_is_found_again")
def test_a_task_or_book_with_no_command_names_the_first_use_still_open(live, monkeypatch):
    """Its answer keeps every field and adds the first use's own line for attributed work,
    until that first use's hours have passed; other Tasks and unreadable Goals add nothing."""
    operations, goals = live.operations, live.operations.goals
    now = [datetime(2026, 10, 2, 15, tzinfo=UTC)]
    monkeypatch.setattr(goals, "clock", lambda: now[0])
    _ask(goals, "first", SESSION)
    first = goals.first_use()
    again, own, other = first_use_again(live.workspace, first), UUID(int=7), UUID(int=8)
    monkeypatch.setattr(goals.store, "first_use_attributed", lambda _: [{"task_id": str(own)}])
    for task in (own, other):
        status, run = ({**answer, "task_id": str(task)} for answer in (TASK, BOOK))
        monkeypatch.setattr(type(operations), "status", lambda *_, body=status, **__: dict(body))
        monkeypatch.setattr(type(operations), "run", lambda *_, body=run, **__: dict(body))
        for body, request in (
            (status, Request(operation="STATUS", task_id=task)),
            (run, Request(operation="RUN", spec={"strategy_package_id": "book"})),
        ):
            answer = operations.execute(request)
            assert {key: answer[key] for key in body} == body
            assert answer.get("next_command") == (again if task == own else None)

    def left(answer: dict[str, Any]) -> bool:
        before = dict(answer)
        goals.offer_first_use_recovery(answer, task_id=str(own))
        return answer == before

    assert left({"next_requests": {"read": {"operation": "WORKSPACE_SHOW"}}})
    with monkeypatch.context() as torn:
        torn.setattr(goals.store, "first_use", lambda: UUID("not a goal's id"))
        assert left({})
    now[0] += timedelta(hours=FIRST_USE_HOURS)
    assert left({})


def _completed_outside(
    release: Path, monkeypatch: pytest.MonkeyPatch, *, bound: bool
) -> list[Path]:
    """Link into the project a workspace outside it whose first use is complete, `bound` when a
    session of the project is bound to it; the workspaces whose first use is then read."""
    from alphalattice.control.product_host.composition import first_use_road
    from alphalattice.interface.local_application.native_setup import bind_session

    outside = (release.parent / "outside").resolve()
    outside.mkdir()
    (release / "workspaces" / "a-link").symlink_to(outside, True)
    if bound:
        roles = ("alphalattice_cro",)
        bind_session(release, host="codex", session_id="bound", workspace=outside, roles=roles)
    read: list[Path] = []
    runs = Mock(strategy_package_id="run", closes_after=None)
    done = SimpleNamespace(
        workspace_id=None, data_root=None, purpose="RESEARCH", decision_updates=[runs]
    )

    def manifest(workspace: Path) -> Any:
        read.append(workspace)
        return done if workspace == outside else read_research_workspace_manifest(workspace)

    def store(artifacts: Path, workspace_id: Any, root: str | None = None) -> Any:
        complete = SimpleNamespace(first_use=lambda: SimpleNamespace(state="COMPLETE"))
        return complete if workspace_id is None else goal_store(artifacts, workspace_id)

    monkeypatch.setattr(first_use_road, "read_research_workspace_manifest", manifest)
    monkeypatch.setattr(first_use_road, "GoalStore", store)
    return read


@pytest.mark.proves("product_host.an_unfinished_first_use_is_found_again")
@pytest.mark.parametrize("held", [True, False], ids=["held-start", "cli-serve"])
@pytest.mark.parametrize(
    ("case", "goes_on"),
    [
        ("recorded", "first"),
        ("ended", "first"),
        ("unrecorded-several", "second"),
        ("root-elsewhere", "first"),
        ("completed-linked", "first"),
        ("completed-bound", "first"),
        ("abandoned", None),
        ("deleted", None),
        ("new-research", None),
        ("existing-named", None),
        ("outside-the-project", None),
        ("root-missing", None),
        ("none", None),
    ],
)
def test_a_new_workspaces_serve_goes_on_in_the_unfinished_first_use(
    tmp_path, monkeypatch, capsys, case, goes_on, held
):
    """Each start of a new workspace serves the project's open first use on its own data root and
    says so in one line; an abandoned, deleted or separate one leaves the named workspace."""
    from alphalattice.control.product_host import serving
    from alphalattice.interface.local_application import retrieval_environment

    now, release = [datetime(2026, 10, 2, 15, tzinfo=UTC)], tmp_path / "release"
    named, root = release / "workspaces" / "new", tmp_path / "root"
    root.mkdir()
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(root))
    record = release / ".alphalattice" / "research-workspace.json"
    if case != "none":
        first = _project_goals(release, "first", now)
        opened = _ask(first, "first", "one")
        assert recorded_research_workspace(release) == first.workspace.resolve()  # as it opens
    if case == "unrecorded-several":  # 0.2.15 and earlier recorded nothing until completion
        record.unlink()
        now[0] += timedelta(hours=1)
        _ask(_project_goals(release, "second", now), "second", "two", scope=NEW_RESEARCH_SCOPE)
        record.unlink()
    elif case == "ended":
        now[0] += timedelta(hours=FIRST_USE_HOURS)
    elif case == "abandoned":
        gone = Request(operation="GOAL_ABANDON", goal_id=opened["goal_id"], change_reason="No.")
        first.operate(replace(gone, goal_id=UUID(str(opened["goal_id"]))), "HUMAN")
    elif case == "deleted":
        shutil.rmtree(release / "workspaces" / "first")
    elif case in {"completed-linked", "completed-bound"}:
        record.unlink()
        read = _completed_outside(release, monkeypatch, bound=case == "completed-bound")
    elif case == "existing-named":
        initialize_research_workspace(named)
    elif case in {"root-elsewhere", "root-missing"}:
        monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(tmp_path / "another"))
    elif case == "outside-the-project":  # reached by a link the project's folder holds
        record.unlink()
        (release / "workspaces" / "first").rename(tmp_path / "outside")
        (release / "workspaces" / "first").symlink_to(tmp_path / "outside", True)
    monkeypatch.chdir(release if release.is_dir() else tmp_path)
    if held:
        monkeypatch.setenv(serving.HOST_HELD_VARIABLE, "1")
    launched: list[tuple[Path, str]] = []
    bindings, recorded = [], project_layout.recorded_data_root

    def binding_of(workspace: Path) -> str | None:
        bindings.append(workspace)
        return recorded(workspace)

    for owner in (project_layout, serving):
        monkeypatch.setattr(owner, "recorded_data_root", binding_of)

    def launch(arguments: list[str], **_: Any) -> int:
        entry = argparse.ArgumentParser()
        entry.add_argument("--workspace", type=Path)
        launched.append((entry.parse_known_args(arguments)[0].workspace, str(data_root())))
        return 0

    monkeypatch.setattr(serving, "main", launch)
    monkeypatch.setattr(serving, "resolve_playpen_root", lambda _: tmp_path)
    monkeypatch.setattr(retrieval_environment, "load", lambda: True)
    options = ["--new-research"] if case == "new-research" else []
    if case == "root-missing":  # refused by name, its binding never moved
        history.close_history()
        shutil.rmtree(root)
        binding = first.workspace / "research-workspace.json"
        before = binding.read_bytes()
        assert serve(["--workspace", str(named), "--detach"]) == 2 and launched == []
        refused = json.loads(capsys.readouterr().out)
        assert refused["failure_code"] == "research_workspace.data_root_missing"
        assert refused["workspace"] == str(first.workspace.resolve())
        assert binding.read_bytes() == before
        return
    assert serve(["--workspace", str(named), "--detach", *options]) == 0
    ((served, on_root),) = launched
    printed = capsys.readouterr().out.splitlines()
    if goes_on is None:
        assert served == named and printed == []
        if case == "outside-the-project":
            assert_storage_places_known(tmp_path / "outside", root)
        return
    assert served == (release / "workspaces" / goes_on).resolve() and on_root == str(root)
    assert bindings.count(served) == 1  # its manifest answers once for its data root
    assert "completed" not in case or (tmp_path / "outside").resolve() not in read
    notice = json.loads(printed[0])["first_use"]
    objective, date_named = SENTENCES[goes_on]
    assert (notice["status"], notice["first_use_date"]) == ("UNFINISHED", date_named)
    assert "failure_code" not in notice  # the serve goes on: this is no refusal
    assert date_named in notice["detail"] and str(served) in notice["detail"]
    (resume,) = notice["next_commands"]
    assert "first-use prepare --sentence" in resume and f"--date {date_named}" in resume
    assert objective in resume and ("--new-research" in resume) == (goes_on == "second")
    # The held start's own answer names the workspace it went on to, beside that notice.
    lines = "\n".join([*printed, "STARTED: it serves.", "Portfolio Research workspace: x"])
    answer = mcp_stdio.served_answer(named, 0, lines)
    assert (answer["status"], answer["workspace"]) == ("STARTED", str(served))
    assert answer["first_use"] == notice and len(answer["lines"]) == 2


@pytest.mark.proves("product_host.an_unfinished_first_use_is_found_again")
@pytest.mark.parametrize(
    "held", ["open", "completed-bound", "none", "the-folder-itself", "only-linked", "only-bound"]
)
def test_a_held_start_naming_no_workspace_takes_the_projects_own_first_use(
    tmp_path, monkeypatch, capsys, held
):
    """A start naming no workspace serves only the open first use inside its project, or is refused
    by name; a completed one outside is found only through a session's binding."""
    from alphalattice.control.product_host import serving
    from alphalattice.control.product_host.composition.first_use_road import completed_first_use
    from alphalattice.interface.local_application import retrieval_environment

    release, root = (tmp_path / "release").resolve(), tmp_path / "root"
    root.mkdir()
    release.mkdir()
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(root))
    served = held in {"open", "completed-bound"}
    if held not in {"none", "only-linked", "only-bound"}:
        now = [datetime(2026, 10, 2, 15, tzinfo=UTC)]
        first = _project_goals(release, "first" if served else str(release), now)
        _ask(first, "first", "one")
        (release / ".alphalattice" / "research-workspace.json").unlink(missing_ok=not served)
    if held == "completed-bound":
        read = _completed_outside(release, monkeypatch, bound=True)
    elif held.startswith("only"):
        (release / "workspaces").mkdir()
        _completed_outside(release, monkeypatch, bound=held == "only-bound")
        found = ((tmp_path / "outside").resolve(), "run") if held == "only-bound" else None
        assert completed_first_use(release / "workspaces" / "new") == found
    assert mcp_stdio.serve_target({}, cwd=release) == (release, None)
    monkeypatch.chdir(release)
    monkeypatch.setenv(serving.HOST_HELD_VARIABLE, "1")
    launched: list[list[str]] = []
    asked: list[tuple[Path, Path]] = []
    monkeypatch.setattr(serving, "main", lambda arguments, **_: launched.append(arguments) or 0)
    monkeypatch.setattr(serving, "resolve_playpen_root", lambda _: tmp_path)
    monkeypatch.setattr(retrieval_environment, "load", lambda: True)
    copied_from = f"{serve.__module__}.workspace_copied_from"
    monkeypatch.setattr(copied_from, lambda *named: asked.append(named))
    status = serve(["--workspace", str(release), "--detach"])
    answer = mcp_stdio.served_answer(release, status, capsys.readouterr().out)
    if served:
        assert launched[0][-2:] == ["--workspace", str(first.workspace)]
        assert asked == [(first.workspace, root)]  # a copied project's own is refused by name
        assert answer["workspace"] == str(first.workspace)
        assert answer["first_use"]["first_use_date"] == "2026-10-01"
        assert held == "open" or (tmp_path / "outside").resolve() not in read
    else:
        assert launched == [] and status == 2
        assert answer["failure_code"] == "local_client.research_workspace_unrecorded"
        assert str(release) in answer["detail"]
        # An agent that opened an empty folder is told the first use begins there, in the words
        # its app's page holds, and how: the start's own call, then the command.
        begins = str(worded("first_use.begins_here"))
        assert answer["detail"].startswith(begins) and "first-use prepare" in answer["next_command"]
        codex = str(worded("first_use.begins_here_codex"))
        assert "cannot finish it" in begins and "finishes the review too" in codex
        for app, words in (("codex", codex), ("claude-code", begins)):
            page = Path(__file__).parents[3] / f"docs/agents/on-{app}.md"
            assert words in " ".join(page.read_text(encoding="utf-8").split())
        named = answer["mcp_tool"]["arguments"]
        workspace, _root = mcp_stdio.serve_target(named, cwd=release)
        assert str(workspace) in answer["next_command"]
        # So does the first workspace started there, until a first use is recorded.
        monkeypatch.setattr(mcp_stdio, "serve_held", lambda *_, **__: (0, "started"))
        begun = mcp_stdio.serve_workspace(named, cwd=release, client="codex-mcp-client")
        assert begun["status"] == "STARTED" and begun["next_command"] == answer["next_command"]
        assert begun["detail"].startswith(codex)  # in its own app's words, as every other's
        elsewhere = mcp_stdio.serve_workspace(named, cwd=release, client="claude-code")
        assert elsewhere["detail"].startswith(begins)
        monkeypatch.setattr(serving, "agent_session", lambda _: ("codex", "a-thread"))
        serve(["--workspace", str(release), "--detach"])
        told = mcp_stdio.served_answer(release, status, capsys.readouterr().out)
        assert told["detail"].startswith(codex)
        project_layout.record_research_workspace(release, workspace)
        assert "next_command" not in mcp_stdio.serve_workspace(named, cwd=release)


@pytest.mark.proves("product_host.an_unfinished_first_use_is_found_again")
def test_a_resumed_first_use_goes_on_with_the_review_its_ended_delegation_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Past the activation, the new goal's opening starts the stopped review again on the same
    book, folder and update, under its own delegated network, after the step it was in."""
    with _first_day(tmp_path, monkeypatch) as (world, activated):
        stopped = activated["next_requests"]["review"]["road_id"]
        given = world.roads.ledger.read(stopped).inputs
        ended, goals = list(world.entries), world.goals
        resumed = SimpleNamespace(goal_id=UUID(int=8), state="OPEN")
        resumed.declaration = goals.first_use().declaration
        own: list[Any] = [{"resumes_first_use": str(UUID(int=7))}]
        goals.first_use = lambda: resumed
        goals.store.attributed = lambda _goal: list(own)
        goals.store.first_use_attributed = lambda _goal: [*ended, *own]
        goals.store.attribute = lambda _goal, entry: own.append(entry)
        # Its walk is mid-step as the opening asks: the step finishes, then the road ends.
        walking = world.roads._road_lock(stopped)
        walking.acquire()
        world.roads.cancel_when_free(stopped)
        assert world.roads.ledger.read(stopped).ended is None
        with ThreadPoolExecutor(1) as opening:
            answer = opening.submit(resume_first_use_review, world)
            assert not wait([answer], 0.2).done
            walking.release()
            review = answer.result(60)
        assert world.roads.ledger.read(stopped).ended == "CANCELLED"
        (started,) = world.roads.ledger.unended()
        assert own[-1] == {"review_road": started} and started != stopped
        again = world.roads.ledger.read(started)
        assert dict(again.inputs) == dict(given)  # the date's update already admitted with it
        assert again.requester["goal_id"] == str(UUID(int=8))
        assert "NETWORK_ACCESS_SET" in world.timeline
        assert world.timeline.count("RESEARCH_UPDATE_RUN") == 1
        folder = str(tmp_path / "ws" / "named-review")
        assert review == {"strategy_package_id": "BAL", "bundle_directory": folder}
        assert resume_first_use_review(world) == review  # the next opening joins it
        assert len(world.roads.ledger.unended()) == 1
        own.pop(0)  # an open first use that resumed none answers as it always has
        assert resume_first_use_review(world) is None
        lead = RequestProvenance(vendor="codex", session="lead", reads_only=True)
        scope = REQUEST_PROVENANCE.set(lead)  # but a session that may only read goes on with it
        try:
            assert resume_first_use_review(world) == review
        finally:
            REQUEST_PROVENANCE.reset(scope)
        assert world.roads.ledger.unended() == [started]


@pytest.mark.proves("product_host.an_unfinished_first_use_is_found_again")
@pytest.mark.parametrize("by", ["its-id", "its-opener", "a-new-session", "a-crash-then-another"])
def test_an_ended_first_use_has_one_successor_and_every_history_opens(tmp_path, monkeypatch, by):
    """The ended goal named by its id stays that goal. Without an id its opener or a new session
    opens one goal after it, found again by a repeat and by whoever comes after a crash."""
    now = [datetime(2026, 10, 1, 15, tzinfo=UTC)]
    goals = _project_goals(tmp_path / "release", "first", now)
    ended = UUID(str(_ask(goals, "first", "one")["goal_id"]))
    now[0] += timedelta(hours=FIRST_USE_HOURS)
    session = "one" if by == "its-opener" else "two"
    if by == "its-opener":  # its session is bound to no goal now
        taken_since = GoalSession(vendor="codex", session_id="one")
        goals.store.bind(taken_since, uuid4())
    if by == "a-crash-then-another":
        with monkeypatch.context() as crash:
            crash.setattr(goals.store, "attribute", Mock(side_effect=KeyboardInterrupt))
            with pytest.raises(KeyboardInterrupt):
                _ask(goals, "first", "three")
    named = ended if by == "its-id" else None
    (opened,) = {_ask(goals, "first", session, named)["goal_id"] for _ in range(3)}
    held = goals.store.goal_ids()
    assert (UUID(str(opened)) == ended, len(held)) == ((True, 1) if named else (False, 2))
    assert goals.store.head(ended).state == ("OPEN" if named else "ABANDONED")
    after = UUID(str(_ask(goals, "first", "four")["goal_id"]))  # a named one is resumed after all
    assert named or str(after) == str(opened)
    assert goals.first_use().goal_id == after != ended and len(goals.store.goal_ids()) == 2
    for goal_id in goals.store.goal_ids():
        shown = goals.operate(Request(operation="GOAL_SHOW", goal_id=goal_id), "HUMAN")
        assert "failure_code" not in shown, shown
    assert [e for e in goals.store.first_use_attributed(after) if RESUMES in e] == [
        {RESUMES: str(ended)}
    ]
    for goal_id, earlier in ((ended, ended), (ended, after)):  # never behind itself
        with pytest.raises(ValueError, match=r"goal\.attribution_invalid"):
            goals.store.resume(goal_id, earlier)


@pytest.mark.proves("product_host.an_unfinished_first_use_is_found_again")
@pytest.mark.parametrize("attach_log", [False, True], ids=["ordinary", "unlogged"])
def test_an_open_first_use_is_resumed_before_a_later_date_and_past_its_hours(tmp_path, attach_log):
    """A second first use is refused in order: the open one's own command, then the later date.
    Past its hours a new session resumes it under a new goal, over its finished preparation; the
    session that worked under the ended delegation never renews it."""
    now, release = [datetime(2026, 10, 2, 15, tzinfo=UTC)], tmp_path / "release"
    first = _project_goals(release, "first", now, prepared=False)
    opened = _ask(first, "first", "one")
    beside = _project_goals(release, "beside", now)
    for goals, code in (
        (first, "goal.first_use_already_opened"),
        (beside, "local_client.first_use_unfinished"),
    ):
        refused = _ask(goals, "second", "two")
        assert (refused["failure_code"], refused["workspace"]) == (
            code,
            str(first.workspace.resolve() if goals is beside else first.workspace),
        )
        assert refusal_problem(refused) is None, refused
        resume, later = refused["next_commands"]
        assert refused["next_command"] == resume and "--date 2026-10-01" in resume
        assert "--sentence Another. --date 2026-10-02" in later
        assert str(first.workspace) in resume and str(first.workspace) in later
    assert beside.first_use() is None
    assert _ask(first, "first", "two")["goal_id"] == opened["goal_id"]  # within its hours

    # Its book was activated: the review road and the update are on the ended goal's record.
    held = UUID(str(opened["goal_id"]))
    update = {"operation": "RESEARCH_UPDATE_RUN", "task_id": str(UUID(int=5, version=4))}
    for attribution in (update, {"review_road": "road-one"}):
        first.store.attribute(held, attribution)
    now[0] += timedelta(hours=FIRST_USE_HOURS)
    first.preparation_completed = lambda: True
    for worked in ("one", "two"):  # each is bound to the goal whose hours ended
        same = _ask(first, "first", worked)
        assert (same["status"], same["goal_id"]) == ("REUSED_EXACT", opened["goal_id"])
    if attach_log:
        history.open_history(first.store.workspace_id, "test", first.workspace)
    try:
        resumed = _ask(first, "first", "three")
        if attach_log:
            log, _ = history.opened_log()
            rows = log.read("SELECT state FROM goal WHERE goal_id = ?", (str(held),))
            assert [row[0] for row in rows] == ["dropped"]
    finally:
        if attach_log:
            history.release_history()
    assert resumed["status"] == "GOAL_SAVED", resumed
    ended = first.store.head(UUID(str(opened["goal_id"])))
    current = first.first_use()
    assert ended.state == "ABANDONED" and "new session resumed it" in ended.change_reason
    assert str(current.goal_id) == str(resumed["goal_id"]) != str(opened["goal_id"])
    assert first.first_use_open(current) and current.declaration == ended.declaration
    assert _ask(first, "first", "three")["goal_id"] == resumed["goal_id"]
    entries = first.store.first_use_attributed(current.goal_id)  # one record, the new goal's own
    assert any(update.items() <= entry.items() for entry in entries)
    assert first_use_review_road(entries) == "road-one"
    assert first_use_review_road(first.store.attributed(current.goal_id)) is None
    # Separate research the person asked for opens beside it, and the record follows it.
    assert recorded_research_workspace(release) == first.workspace.resolve()
    assert _ask(beside, "second", "four", scope=NEW_RESEARCH_SCOPE)["status"] == "GOAL_SAVED"
    assert recorded_research_workspace(release) == beside.workspace.resolve()
