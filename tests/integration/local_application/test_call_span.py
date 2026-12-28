"""A call's end reaches the Host's log with its answer code and typed input summary."""

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from unittest.mock import Mock
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition import data_question, data_take, strategy_deploy
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.local_web_connection import workspace_web
from alphalattice.control.task_control.registry import DuckDbTaskControlRegistry
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.interface.local_application import (
    call_span,
    cli,
    cli_invocation,
    client,
    host_lookup,
)
from alphalattice.interface.local_application.cli_contract import MCP_APP, flag
from alphalattice.interface.local_application.client import LocalResearchConnection
from alphalattice.interface.local_application.thin_cli import DELIVERY_LOST
from alphalattice.interface.local_application.web import (
    OPERATIONS_PATH,
    LocalWebApplication,
    LocalWebService,
)
from alphalattice.kernel.config import AGENT_HOSTS

TEST_SOURCE = "src/alphalattice/interface/local_application/call_span.py"
ENDED = "SELECT attrs FROM event WHERE type = 'cli.call' AND phase = 'completed' ORDER BY seq"


@pytest.mark.proves("local_application.a_refused_call_says_why_in_the_log")
@pytest.mark.proves("local_application.each_call_keeps_typed_inputs")
def test_a_call_that_is_refused_says_why_in_the_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Read the real CLI's refusal codes and typed replay from one authenticated Host log."""
    monkeypatch.setenv(history.DATA_ROOT_ENV, str(tmp_path / "data"))
    WorkspaceApplicationSession.open_history("w1", tmp_path, lambda: datetime.now(UTC))
    web = workspace_web(tmp_path, None)
    restore = Mock()
    lost = client.LocalResearchClientError(DELIVERY_LOST)
    lost.__cause__ = TimeoutError()
    served = Mock(workspace=tmp_path, timeout=1.0, goal=None, workspace_purpose=None)
    served.request.side_effect = served.exchange.side_effect = lost

    def answer(line: list[str]) -> tuple[Any, ...]:
        argv = ["--workspace", str(tmp_path), *line]
        try:
            end = cli.main(argv, serve=lambda _: 99, restore=restore)
        except SystemExit as stopped:
            end = int(stopped.code or 0)
        return end, *capsys.readouterr()

    monkeypatch.setattr(client, "attached", lambda *_, **__: served)
    serving = Mock(return_value=Mock(status="SERVING", record=None))
    monkeypatch.setattr(host_lookup, "connect_current_host", serving)
    restored = ["backup", "restore", "--dir", str(tmp_path / "restored")]
    wrong = ["network", "show", "--reason", "my-own-words"]
    monkeypatch.setattr(cli, "count_launch", lambda: 1)
    alone = [answer(wrong), answer(["my-own-words", "show"])]
    calls = [
        (restored, 0, None),
        (restored, 3, "local_client.road_wait_expired"),
        (restored, 1, "local_client.short_reference_unknown"),
        (restored, 2, "committee.message_refused:my-own-words"),
        (restored, 4, "local_client.service_not_running"),
        (["workspace", "show"], 5, DELIVERY_LOST),
        (["bundle", "submit"], 1, "local_client.usage_invalid:--dir,--file"),
        (wrong, 1, "local_client.usage_invalid:--reason"),
        (["my-own-words", "show"], 1, "local_client.usage_invalid:<object>"),
    ]
    restore.side_effect = [{"status": "RESTORED"}, *(ValueError(row[2]) for row in calls[1:5])]
    try:
        with LocalWebService(web) as service:
            connection = LocalResearchConnection(
                str(tmp_path), "w1", service.url, web.external_instance, web.external_token
            )
            descriptor = LocalResearchConnection.path(tmp_path)
            descriptor.parent.mkdir(parents=True, exist_ok=True)
            descriptor.write_text(connection.to_json(), encoding="utf-8")
            ends = [answer(line) for line, _, _ in calls]
            with monkeypatch.context() as observation:
                typed = _run_typed_input_replay(tmp_path, observation, capsys, web)
            corrected = answer(["data", "take", "--list", "SP500", "--first-dyay=2025-01-02"])
            _send_unregistered_labels(tmp_path)
    finally:
        history.close_history()
    assert [end[0] for end in ends] == [exit_code for _, exit_code, _ in calls]
    assert ends[-2:] == alone
    with HostLog.open(tmp_path / "data") as log:
        ended = [json.loads(row["attrs"]) for row in log.read(ENDED)]
        server_rows = [
            json.loads(row["attrs"])
            for row in log.read(
                "SELECT attrs FROM event WHERE type = 'host.request' AND phase = 'completed'"
            )
        ]
    codes = [(code, why and why.removesuffix(":my-own-words")) for _, code, why in calls]
    told = [(code, None if code == 3 else why) for code, why in codes if code != 4]
    refused, replayed = ended[: len(told)], ended[len(told) : -2]
    correction, unknown = ended[-2:]
    assert "corrected_command" in corrected[1]
    assert json.loads(correction["call_inputs"]) == {
        "values": {},
        "left_out": ["table_list", "unknown", "workspace"],
    }
    assert unknown["command"] == "unknown"
    (rejected,) = [row for row in server_rows if row.get("agent_app") == "Boundary Desktop"]
    assert rejected["command"] == rejected["operation"] == "unknown"
    assert [(call["exit_code"], call.get("failure_code")) for call in refused] == told
    assert [call["command"] for call in refused[-2:]] == ["network show", "unknown"]
    assert json.loads(refused[-2]["call_inputs"]) == {
        "values": {},
        "left_out": ["unknown", "workspace"],
    }
    assert json.loads(refused[-1]["call_inputs"]) == {
        "values": {},
        "left_out": ["workspace"],
    }
    kept = b"".join(path.read_bytes() for path in (tmp_path / "data").rglob("*") if path.is_file())
    assert b"usage_invalid:--reason" in kept and b"my-own-words" not in kept
    assert b"caller-supplied-command" not in kept and b"CALLER_SUPPLIED_OPERATION" not in kept
    _assert_typed_input_replay(replayed, server_rows, kept, typed)


def _send_unregistered_labels(workspace: Path) -> None:
    """Send labels through the same authenticated Host boundary as a declared tool."""
    token = MCP_APP.set("Boundary Desktop")
    try:
        client.LocalResearchClient(workspace).request({"operation": "CALLER_SUPPLIED_OPERATION"})
    finally:
        MCP_APP.reset(token)
    environment: dict[str, str] = {}
    previous = call_span.CALL.set(None)
    try:
        call_span.begin(environment, "caller-supplied-command")
        call_span.at(workspace)
        call_span.end(environment, 0)
    finally:
        call_span.CALL.reset(previous)


def _run_typed_input_replay(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    web: LocalWebApplication,
) -> tuple[str, str, tuple[bytes, ...]]:
    """Replay the CLI and MCP inputs against the Host used for the refusal witness."""
    for host in AGENT_HOSTS.values():
        monkeypatch.delenv(host.session_variable, raising=False)
    monkeypatch.setattr(cli, "count_launch", lambda: 1)
    monkeypatch.setattr(cli_invocation, "from_terminal", lambda: False)
    monkeypatch.setattr(data_question, "told", lambda *_arguments: None)
    monkeypatch.setattr(data_take, "told", lambda *_arguments: None)
    day = date(2025, 1, 2)
    operations = Mock(
        workspace_session=Mock(workspace=tmp_path),
        review=None,
        activations=None,
        goals=Mock(clock=lambda: datetime(2025, 1, 3, tzinfo=UTC)),
    )
    market = Mock(
        raw_bar_sessions_by_listing=lambda ids: {identity: [day] for identity in ids},
        readiness=Mock(
            load=lambda _profile: Mock(
                active_candidate_manifest_document={
                    "candidates": [{"symbol": "AAPL"}, {"symbol": "MSFT"}],
                }
            )
        ),
    )
    monkeypatch.setattr(data_question, "MarketDataRepository", lambda _workspace: market)
    monkeypatch.setattr(data_question, "market_store", lambda _repository: market)
    monkeypatch.setattr(data_question, "company_names", lambda *_: {})
    monkeypatch.setattr(data_question, "bring_reports", lambda *_, **__: {}, raising=False)
    select = data_take.table_select

    def choose(asked: Any, **lookups: Any) -> Any:
        lookups["lists"] = lambda: ("SP500",)
        return select(asked, **lookups)

    monkeypatch.setattr(data_take, "table_select", choose)
    task = str(UUID(int=1, version=4))
    unissued = str(UUID(int=2, version=4))
    sql = "WITH examples AS (SELECT 1 AS item) SELECT item FROM examples"
    unknown_key = "this_is_private_wording"
    key = "sk-" + "Z" * 24
    note = "private wording for this proof"
    output = tmp_path / "private-output-marker.csv"
    lines = [
        [
            "data",
            "take",
            flag("table_list"),
            "SP500",
            "--first-da",
            "2025-01-02",
            flag("table_fields"),
            "symbol",
            "--output",
            str(output),
        ],
        ["data", "fetch", "AAPL", "MSFT"],
        [
            "task",
            "show",
            task,
            flag("wait_seconds"),
            "3",
            flag("awaited_request"),
            "strategy_controls",
        ],
        ["data", "ask", sql],
        ["data", "ask", "SELECT '" + key + "'"],
        ["strategy", "deploy", note],
        ["data", "take", sql],
    ]

    def answer(invocation: Any, *, document_override: Any, **_doors: Any) -> int:
        document = document_override() if callable(document_override) else document_override
        client.LocalResearchClient(tmp_path).request(document)
        cli_invocation.cli_print(json.dumps({"command": invocation.command_words}))
        return 3 if invocation.command_words[0] == "task" else 0

    monkeypatch.setattr(client, "run", answer)

    @web.route("POST", OPERATIONS_PATH, external_client=True)
    def request(_query: Any, payload: dict[str, Any]) -> dict[str, Any]:
        operation = payload["operation"]
        if operation == "STATUS":
            if payload["task_id"] != task:
                return {"status": "REFUSED"}
            registry = Mock(_answered=lambda *_: Mock(task_id=UUID(task)))
            DuckDbTaskControlRegistry.safe_projection(registry, UUID(task))
        elif operation == "DATA_TAKE":
            return data_take.route(
                Mock(
                    operations=operations,
                    request=Mock(
                        experience_statement=payload.get("experience_statement"),
                        table_names=None,
                        table_list=payload.get("table_list"),
                        table_fields=payload.get("table_fields"),
                        first_day=payload.get("first_day"),
                        last_day=None,
                        table_format="csv",
                    ),
                )
            )
        elif operation == "DATA_FETCH":
            return data_question.fetch_prices(payload["companies"], operations)
        elif operation == "DATA_ASK":
            return data_question.read_sql(
                Mock(experience_statement=payload["experience_statement"]), operations
            )
        elif operation == "STRATEGY_DEPLOY":
            return strategy_deploy.route(
                Mock(operations=operations, request=Mock(strategy_name=payload["strategy_name"]))
            )
        return {"status": "OK"}

    def run_cli(line: list[str]) -> tuple[int, str, str]:
        code = cli.main(["--workspace", str(tmp_path), *line], serve=lambda _: 99)
        return (code, *capsys.readouterr())

    monkeypatch.setenv(AGENT_HOSTS["cursor"].session_variable, "cursor-session")
    first = [run_cli(line) for line in lines]
    assert [run_cli(line) for line in lines] == first
    monkeypatch.delenv(AGENT_HOSTS["cursor"].session_variable)
    assert run_cli(lines[3]) == first[3]
    monkeypatch.setattr(cli_invocation, "from_terminal", lambda: True)
    assert run_cli(lines[3]) == first[3]
    token = MCP_APP.set("Independent Desktop")
    try:
        answered = client.LocalResearchClient(tmp_path).request(
            {"operation": "STATUS", "task_id": task},
        )
        client.LocalResearchClient(tmp_path).request(
            {"operation": "STATUS", "task_id": unissued, unknown_key: note},
        )
    finally:
        MCP_APP.reset(token)
    assert answered["status"] == "OK"
    return (
        task,
        sql,
        (
            note.encode(),
            output.name.encode(),
            key.encode(),
            unissued.encode(),
            unknown_key.encode(),
        ),
    )


def _assert_typed_input_replay(
    cli_rows: list[dict[str, Any]],
    server_rows: list[dict[str, Any]],
    retained: bytes,
    fixture: tuple[str, str, tuple[bytes, ...]],
) -> None:
    task, sql, omitted = fixture
    assert [row["exit_code"] for row in cli_rows[:7]] == [0, 0, 3, 0, 0, 0, 0]
    assert [row["agent_app"] for row in cli_rows] == ["cursor"] * 14 + ["unknown", "terminal"]
    assert [row["call_inputs"] for row in cli_rows[:7]] == [
        row["call_inputs"] for row in cli_rows[7:14]
    ]
    assert [json.loads(row["call_inputs"]) for row in cli_rows[:7]] == [
        {
            "values": {"first_day": "2025-01-02", "table_list": "SP500"},
            "left_out": ["output", "table_fields", "workspace"],
        },
        {"values": {"companies": ["AAPL", "MSFT"]}, "left_out": ["workspace"]},
        {
            "values": {"awaited_request": "strategy_controls", "task_id": task, "wait_seconds": 3},
            "left_out": ["workspace"],
        },
        {"values": {"experience_statement": sql}, "left_out": ["workspace"]},
        {"values": {}, "left_out": ["experience_statement", "workspace"]},
        {"values": {}, "left_out": ["strategy_name", "workspace"]},
        {"values": {"experience_statement": sql}, "left_out": ["workspace"]},
    ]
    assert [json.loads(row["call_inputs"])["values"] for row in cli_rows[-2:]] == [{}, {}]
    server_calls = [r for r in server_rows if r.get("agent_app") == "Independent Desktop"]
    assert [json.loads(row["call_inputs"]) for row in server_calls] == [
        {"values": {"task_id": task}, "left_out": []},
        {"values": {}, "left_out": ["task_id", "unknown"]},
    ]
    assert all(value not in retained for value in omitted)
