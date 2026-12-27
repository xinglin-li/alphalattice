"""A call's end reaches the Host's log with the code its answer gave, and nothing typed."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.interface.local_application import cli, client, host_lookup
from alphalattice.interface.local_application.client import (
    LocalResearchConnection,
    workspace_connection_key,
)
from alphalattice.interface.local_application.thin_cli import DELIVERY_LOST
from alphalattice.interface.local_application.web import LocalWebApplication, LocalWebService

TEST_SOURCE = "src/alphalattice/interface/local_application/call_span.py"
ENDED = "SELECT attrs FROM event WHERE type = 'cli.call' AND phase = 'completed' ORDER BY seq"


@pytest.mark.proves("local_application.a_refused_call_says_why_in_the_log")
def test_a_call_that_is_refused_says_why_in_the_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The log keeps the code each answer gave, and nothing typed on a refused line, whose answer
    is the same with no Host. An answer or work that goes on has no code; no Host, no end."""
    monkeypatch.setenv(history.DATA_ROOT_ENV, str(tmp_path / "data"))
    WorkspaceApplicationSession.open_history("w1", tmp_path, lambda: datetime.now(UTC))
    web = LocalWebApplication()
    web.external_workspace_id = workspace_connection_key(tmp_path)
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
    with LocalWebService(web) as service:
        connection = LocalResearchConnection(
            str(tmp_path), "w1", service.url, web.external_instance, web.external_token
        )
        descriptor = LocalResearchConnection.path(tmp_path)
        descriptor.parent.mkdir(parents=True, exist_ok=True)
        descriptor.write_text(connection.to_json(), encoding="utf-8")
        ends = [answer(line) for line, _, _ in calls]
    assert [end[0] for end in ends] == [exit_code for _, exit_code, _ in calls]
    assert ends[-2:] == alone
    history.close_history()
    with HostLog.open(tmp_path / "data") as log:
        ended = [json.loads(row["attrs"]) for row in log.read(ENDED)]
    codes = [(code, why and why.removesuffix(":my-own-words")) for _, code, why in calls]
    told = [(code, None if code == 3 else why) for code, why in codes if code != 4]
    assert [(call["exit_code"], call.get("failure_code")) for call in ended] == told
    assert [call["command"] for call in ended[-2:]] == ["network show", "unknown"]
    kept = b"".join(path.read_bytes() for path in (tmp_path / "data").rglob("*") if path.is_file())
    assert b"usage_invalid:--reason" in kept and b"my-own-words" not in kept
