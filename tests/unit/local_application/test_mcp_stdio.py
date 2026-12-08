"""The MCP argument boundary prepares only declared workspace operations."""

from uuid import UUID

import pytest
from mcp.shared.exceptions import McpError

from alphalattice.interface.local_application.mcp_stdio import tool_request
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
        ("recent_activity", {}, {"operation": "ACTIVITY_LIST", "limit": 10}),
        ("recent_activity", {"limit": 20}, {"operation": "ACTIVITY_LIST", "limit": 20}),
        ("recent_activity", {"limit": 21}, None),
        ("recent_activity", {"after": "a" * 257}, None),
        ("recent_activity", {"operation": "HOST_STOP"}, None),
        ("workspace_overview", {"workspace": "other"}, None),
        ("task_status", {}, None),
        ("task_status", {"task_id": "one", "wait_seconds": 600}, None),
        (
            "task_status",
            {"task_id": "12345678-abc"},
            {"operation": "STATUS", "task_id": "12345678-abc"},
        ),
        ("task_status", {"task_id": "one"}, None),
        ("decision_answer", {}, None),
        ("start_portfolio_run", {"spec": {}}, {"operation": "RUN", "spec": {}}),
        ("start_portfolio_run", {"spec": {}, "operation": "CANCEL"}, None),
        (
            "wait_task",
            {"task_id": "12345678-abc", "deadline_seconds": 3},
            {"operation": "STATUS", "task_id": "12345678-abc"},
        ),
        ("wait_task", {"task_id": "12345678-abc"}, None),
        ("wait_task", {"task_id": "12345678-abc", "deadline_seconds": 0}, None),
        (
            "cancel_task",
            {"task_id": "12345678-abc"},
            {"operation": "CANCEL", "task_id": "12345678-abc"},
        ),
        ("list_data_issues", {}, {"operation": "DATA_ISSUES"}),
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
        return

    with pytest.raises(McpError) as refused:
        tool_request(name, arguments)
    assert refused.value.error.code == -32602
