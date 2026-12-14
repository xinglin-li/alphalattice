"""The MCP argument boundary prepares only declared workspace operations."""

from unittest.mock import Mock
from uuid import UUID

import pytest
from mcp.shared.exceptions import McpError

from alphalattice.interface.local_application import mcp_stdio
from alphalattice.interface.local_application.cli_contract import command_table
from alphalattice.interface.local_application.mcp_stdio import TOOLS, tool_request
from alphalattice.interface.local_application.operations import tool_name
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/interface/local_application/mcp_stdio.py"
_ISSUE = {
    "data_issue_case_token": fixture_digest("a"),
    "data_issue_evidence_hash": fixture_digest("b"),
    "data_issue_option_id": "retain_isolated_raw_move_with_caveat",
    "data_issue_option_hash": fixture_digest("c"),
}
_PREPARATION_TASK = str(UUID(int=1, version=4))


@pytest.mark.proves("local_application.mcp_tools_bind_only_declared_read_fields")
@pytest.mark.parametrize(
    ("name", "arguments", "expected"),
    [
        ("activity_list", {}, {"operation": "ACTIVITY_LIST", "limit": 10}),
        ("activity_list", {"limit": 20}, {"operation": "ACTIVITY_LIST", "limit": 20}),
        ("activity_list", {"limit": 21}, None),
        ("activity_list", {"after": "a" * 257}, None),
        ("activity_list", {"operation": "HOST_STOP"}, None),
        ("workspace_show", {"workspace": "other"}, None),
        ("task_show", {}, None),
        ("task_show", {"task_id": "one", "wait_seconds": 600}, None),
        (
            "task_show",
            {"task_id": "12345678-abc"},
            {"operation": "STATUS", "task_id": "12345678-abc"},
        ),
        ("task_show", {"task_id": "one"}, None),
        ("decision_answer", {}, None),
        ("strategy_book_run", {"spec": {}}, {"operation": "RUN", "spec": {}}),
        ("strategy_book_run", {"spec": {}, "operation": "CANCEL"}, None),
        (
            "wait_task",
            {"task_id": "12345678-abc", "deadline_seconds": 540},
            {"operation": "STATUS", "task_id": "12345678-abc"},
        ),
        ("wait_task", {"task_id": "12345678-abc", "deadline_seconds": 541}, None),
        ("wait_task", {"task_id": "12345678-abc"}, None),
        ("wait_task", {"task_id": "12345678-abc", "deadline_seconds": 0}, None),
        (
            "task_cancel",
            {"task_id": "12345678-abc"},
            {"operation": "CANCEL", "task_id": "12345678-abc"},
        ),
        ("issue_list", {}, {"operation": "DATA_ISSUES"}),
        (
            "resolve_data_issue",
            {**_ISSUE, "task_id": _PREPARATION_TASK},
            {"operation": "DATA_ISSUE_CONFIRM", **_ISSUE},
        ),
        (
            "resolve_data_issue",
            {**_ISSUE, "data_issue_grant_hash": fixture_digest("d")},
            {
                "operation": "DATA_ISSUE_CONFIRM",
                **_ISSUE,
                "data_issue_grant_hash": fixture_digest("d"),
            },
        ),
        (
            "resolve_data_issue",
            {**_ISSUE, "task_id": _PREPARATION_TASK, "data_issue_grant_hash": fixture_digest("d")},
            None,
        ),
        ("resolve_data_issue", _ISSUE, None),
        ("resolve_data_issue", {**_ISSUE, "task_id": _PREPARATION_TASK, "approve": True}, None),
    ],
    ids=[
        "activity-default",
        "activity-limit",
        "activity-over-limit",
        "activity-overlong-cursor",
        "operation-override",
        "workspace-override",
        "missing-task-id",
        "undeclared-wait",
        "task-status",
        "malformed-task-id",
        "person-decision",
        "start-portfolio",
        "start-operation-override",
        "wait-bound-stays-at-adapter",
        "wait-deadline-capped",
        "wait-deadline-required",
        "wait-deadline-positive",
        "cancel-registered-operation",
        "data-issues",
        "pending-exact-data-issue",
        "data-issue-with-person-grant",
        "grant-refuses-a-competing-task",
        "missing-preparation-id",
        "tool-approval-cannot-grant",
    ],
)
def test_mcp_tool_arguments_bind_to_one_declared_read(name, arguments, expected):
    if expected is not None:
        assert tool_request(name, arguments) == expected
        if name == "wait_task":
            host = Mock()
            host.exchange.side_effect = [
                ({"lifecycle": state}, b"") for state in ("RUNNING", "SUCCEEDED")
            ]
            mcp_stdio._wait_task(host, expected, mcp_stdio.monotonic() + 432, None)
            reads = host.exchange.call_args_list
            assert len(reads) == 2
            assert all(read.kwargs["timeout"] <= 120 for read in reads)
            assert all(read.args[0]["task_id"] == expected["task_id"] for read in reads)
        return

    with pytest.raises(McpError) as refused:
        tool_request(name, arguments)
    assert refused.value.error.code == -32602


_FIRST_USE = frozenset(
    {
        *("WORKSPACE_SHOW", "ACTIVITY_LIST", "STATUS", "CANCEL", "RUN", "GOAL_SHOW", "GOAL_SUBMIT"),
        *("DATA_ISSUES", "NETWORK_ACCESS_SET", "EVIDENCE_CONSENT_SET", "ANALYST_READS_SET"),
        *("COMMITTEE_DAILY_SET", "CONTROLS", "STRATEGY_ACTIVATE", "RESEARCH_UPDATE_PLAN"),
        *("RESEARCH_UPDATE_RUN", "RESEARCH_UPDATE_READBACK", "ROAD_RUN"),
        *("AGENT_ANSWER_SUBMIT", "COMMITTEE_OPEN", "COMMITTEE_SUBMIT", "COMMITTEE_READ"),
        "EXPERIMENT_DELIVERY_EXPORT",
    }
)
"""The Host operations a Claude Code first use sent, from its lead's and specialists' commands,
less `bundle prepare`, whose client writes the folder it names."""


@pytest.mark.proves("local_application.mcp_tools_bind_only_declared_read_fields")
def test_the_tools_are_the_registrys_journey_each_named_by_its_command() -> None:
    """Each journey operation the registry names is one tool, named by its command."""
    table = command_table()
    named = {op: tool_name(line) for line, ops in table["commands"].items() for op in ops}
    composed = {"wait_task": "STATUS", "resolve_data_issue": "DATA_ISSUE_CONFIRM"}
    served = {name: operation for name, (operation, _, _) in TOOLS.items()}
    assert served == {named[op]: op for op in table["journey"]} | composed
    assert set(table["journey"]) >= _FIRST_USE, _FIRST_USE - set(table["journey"])
    road = tool_request("road_run", {"road_id": str(UUID(int=9)), "wait_seconds": 20})
    assert road == {"operation": "ROAD_RUN", "road_id": str(UUID(int=9)), "wait_seconds": 20}
    for refused in ({"wait_seconds": 21}, {"road": "x", "workspace": "other"}):
        with pytest.raises(McpError):
            tool_request("road_run", refused)
    assert "AGENT_BUNDLE_PREPARE" not in table["journey"]
    # A tool keeps its operation's selector groups: the export takes exactly one, whole.
    export = TOOLS["book_export"][2]
    groups = table["alternatives"]["EXPERIMENT_DELIVERY_EXPORT"]
    assert export["oneOf"] == [{"required": group} for group in groups]
    assert "operation" not in export["properties"]
    study = {"task_id": str(UUID(int=1)), "experiment_receipt_hash": "a" * 64}
    for arguments in ({}, study, {**study, "update_task_id": str(UUID(int=2))}):
        with pytest.raises(McpError):
            tool_request("book_export", arguments)
    whole = {**study, "portfolio_session": "2026-12-04"}
    assert tool_request("book_export", whole)["operation"] == "EXPERIMENT_DELIVERY_EXPORT"
