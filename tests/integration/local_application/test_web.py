"""Native OTLP uses the existing local HTTP admission and decoder."""

import json
from types import SimpleNamespace

import pytest

from alphalattice.control.product_host.composition.local_web_connection import workspace_web
from alphalattice.control.product_host.composition.local_web_session import (
    build_local_web_application,
)
from alphalattice.interface.local_application import web

TEST_SOURCE = "src/alphalattice/interface/local_application/web.py"


@pytest.mark.proves("local_application.agent_otlp_keeps_host_authorization")
def test_native_otlp_uses_the_same_loopback_authorization_before_decoding(tmp_path, monkeypatch):
    """Binary is admitted only for the named OTLP route, with every existing secret checked."""
    from alphalattice.control.task_control.plugin_child import GuardedPlugin

    def guarded_request(*_args, **_kwargs):
        pytest.fail("Native OTLP started a guarded child for an admitted batch")

    monkeypatch.setattr(GuardedPlugin, "guarded", guarded_request)
    application = workspace_web(tmp_path / "project", None)
    application.allowed_hosts = frozenset({"127.0.0.1:12345"})
    received = []

    @application.route(
        "POST", "/v1/logs", mutates=True, external_client=True, otlp=("logs", "catalog-1")
    )
    def receive(_query, payload):
        received.extend(payload["rows"])
        return web.LocalWebResponse(web.HTTPStatus.OK, b"", "application/x-protobuf")

    headers = {
        "Host": "127.0.0.1:12345",
        web.WORKSPACE_HEADER: application.external_workspace_id,
        web.INSTANCE_HEADER: application.external_instance,
        web.CLIENT_HEADER: application.external_token,
        "Content-Type": "application/x-protobuf",
        "Content-Length": "0",
    }
    for change in (
        {"Host": "example.com:12345"},
        {web.CLIENT_HEADER: "wrong"},
        {"Origin": "http://127.0.0.1:12345"},
    ):
        refused = application.preflight(method="POST", target="/v1/logs", headers=headers | change)
        assert isinstance(refused, web.LocalWebResponse) and refused.status == 403
        assert received == []
    admitted = application.preflight(method="POST", target="/v1/logs", headers=headers)
    assert isinstance(admitted, web.AdmittedRequest)
    assert application.dispatch(admitted, b"").status == 200
    payload = json.dumps(
        {
            "resourceLogs": [
                {
                    "scopeLogs": [
                        {
                            "logRecords": [
                                {
                                    "eventName": "api_request",
                                    "body": {"stringValue": "PRIVATE_BODY"},
                                    "attributes": [
                                        {
                                            "key": "session.id",
                                            "value": {"stringValue": "session-1"},
                                        },
                                        {
                                            "key": "service.name",
                                            "value": {"stringValue": "claude-code"},
                                        },
                                    ],
                                }
                            ]
                        }
                    ]
                }
            ]
        }
    ).encode()
    admitted = application.preflight(
        method="POST",
        target="/v1/logs",
        headers=headers
        | {
            "Content-Type": "application/json",
            "Content-Length": str(len(payload)),
        },
    )
    assert isinstance(admitted, web.AdmittedRequest)
    assert application.dispatch(admitted, payload).status == 200
    assert received[0]["session_id"] == "session-1" and "PRIVATE_BODY" not in json.dumps(received)
    assert received[0]["name"] == "claude_code.api_request"
    other = workspace_web(tmp_path / "other", None)
    other.allowed_hosts = application.allowed_hosts
    other.route("POST", "/v1/logs", mutates=True, external_client=True, otlp=("logs", "catalog-2"))(
        receive
    )
    admitted = other.preflight(
        method="POST",
        target="/v1/logs",
        headers=headers
        | {
            web.WORKSPACE_HEADER: other.external_workspace_id,
            web.INSTANCE_HEADER: other.external_instance,
            web.CLIENT_HEADER: other.external_token,
            "Content-Type": "application/json",
            "Content-Length": str(len(payload)),
        },
    )
    assert isinstance(admitted, web.AdmittedRequest)
    assert other.dispatch(admitted, payload).status == 200
    assert [row["workspace_id"] for row in received] == ["catalog-1", "catalog-2"]
    assert received[0]["event_id"] != received[1]["event_id"]


@pytest.mark.proves("local_application.ingress_capacity_never_holds_a_stop")
def test_work_past_the_ingress_capacity_is_refused_and_a_stop_still_runs(monkeypatch, tmp_path):
    """A full app refuses ordinary work and still serves Workbench and Agent controls."""
    answered = []

    def answer(_query, payload):
        answered.append(payload.get("operation"))
        return {"status": "OK", "encoding_probe": payload.get("operation") == "ENCODE"}

    def workbench(request):
        answered.append(request.operation)
        return {"status": "OK"}

    application = build_local_web_application(
        operations=SimpleNamespace(
            workspace_manifest=SimpleNamespace(purpose="RESEARCH"),
            workspace_session=SimpleNamespace(workspace=tmp_path, mutation_gate=None),
            execute=workbench,
        )
    )
    application.allowed_hosts = frozenset({"127.0.0.1:12345"})

    for path, control in (("/api/work", False), ("/api/cancel", True)):
        application.route("POST", path, mutates=True, external_client=True, control=control)(answer)
    application.route("POST", web.OPERATIONS_PATH, mutates=True, external_client=True)(answer)
    headers = {
        "Host": "127.0.0.1:12345",
        web.WORKSPACE_HEADER: application.external_workspace_id,
        web.INSTANCE_HEADER: application.external_instance,
        web.CLIENT_HEADER: application.external_token,
        "Content-Type": "application/json",
    }

    browser = {
        "Host": "127.0.0.1:12345",
        "Origin": "http://127.0.0.1:12345",
        "Cookie": f"{application.cookie_name}={application.session_token}",
        web.SESSION_HEADER: application.session_token,
        "Content-Type": "application/json",
    }

    def send(path, payload, credentials=headers):
        body = json.dumps(payload).encode("utf-8")
        admitted = application.preflight(
            method="POST", target=path, headers=credentials | {"Content-Length": str(len(body))}
        )
        assert isinstance(admitted, web.AdmittedRequest)
        return application.dispatch(admitted, body)

    for _place in range(web.INGRESS_CAPACITY):  # every place held by running work
        assert application.ingress.acquire(blocking=False)
    refused = send("/api/work", {"operation": "STATUS"})
    assert refused.status == 503
    body = json.loads(refused.body)
    assert body["refused"] == "local_web.ingress_full"
    assert body["detail"]
    assert body["next_action"] == "RETRY_WHEN_THE_HOST_HAS_CAPACITY"
    assert body["error_info"]["category"] == "RESOURCE_EXHAUSTED"
    assert send("/api/work", {"operation": "HOST_STOP"}).status == 503
    for path, operation in (
        ("/api/cancel", None),
        (web.OPERATIONS_PATH, "HOST_STOP"),
        (web.OPERATIONS_PATH, "CANCEL"),
    ):
        assert send(path, {"operation": operation}).status == 200
    abandon = {
        "goal_id": "00000000-0000-0000-0000-000000000001",
        "change_reason": "Stopped by the person in the Workbench",
    }
    assert send("/api/goals/abandon", abandon, browser).status == 200
    assert answered == [None, "HOST_STOP", "CANCEL", "GOAL_ABANDON"]

    encode = web.answer_bytes

    def while_encoding(answer):
        if isinstance(answer, dict) and answer.get("encoding_probe"):
            assert send("/api/work", {"operation": "STATUS"}).status == 503
        return encode(answer)

    monkeypatch.setattr(web, "answer_bytes", while_encoding)
    application.ingress.release()  # one running request ends: the next is served
    assert send("/api/work", {"operation": "ENCODE"}).status == 200
    assert application.ingress.acquire(blocking=False), "a served request gives its place back"


@pytest.mark.proves("local_application.connection_threads_are_bounded")
def test_connections_past_their_slots_are_answered_busy_and_a_stop_runs_once_one_frees(
    tmp_path, monkeypatch
):
    """Idle loopback connections hold at most CONNECTION_SLOTS threads, a slot whose thread never
    started is given back, and a stop is served once the idle timeout frees one."""
    import http.client
    import select
    import socket
    import threading
    import time
    from contextlib import suppress

    application = build_local_web_application(
        operations=SimpleNamespace(
            workspace_manifest=SimpleNamespace(purpose="RESEARCH"),
            workspace_session=SimpleNamespace(workspace=tmp_path, mutation_gate=None),
            execute=lambda _request: {"status": "OK"},
        )
    )
    application.route("POST", web.OPERATIONS_PATH, mutates=True, external_client=True)(
        lambda _query, payload: {"status": "OK", "operation": payload.get("operation")}
    )
    service = web.LocalWebService(application)
    service.start()
    port = service.bound_port
    slots, opened = web.CONNECTION_SLOTS, 100

    # A request thread the system will not start leaves its slot free: as many as there are
    # slots fail, and the bound below still holds every slot for the connections that follow.
    starting, refusals = threading.Thread.start, [slots]

    def start(thread):
        if thread.name == "local-web-request" and refusals[0]:
            refusals[0] -= 1
            raise RuntimeError("can't start new thread")
        starting(thread)

    monkeypatch.setattr(threading.Thread, "start", start)
    for _ in range(slots):
        with (
            socket.create_connection(("127.0.0.1", port), timeout=30) as unstarted,
            suppress(ConnectionResetError),
        ):
            assert unstarted.recv(64) == b""  # closed by the accept loop, unanswered
    assert refusals == [0]
    monkeypatch.undo()

    idle = [socket.create_connection(("127.0.0.1", port), timeout=30) for _ in range(opened)]
    try:
        refused: dict[socket.socket, bytes] = {}
        deadline = time.monotonic() + 30
        while len(refused) < opened - slots and (left := deadline - time.monotonic()) > 0:
            waiting = [value for value in idle if value not in refused]
            ready, _, _ = select.select(waiting, [], [], left)
            refused |= {value: value.recv(4096) for value in ready}
        assert len(refused) == opened - slots  # each past the slots, answered as accepted
        assert all(
            answer.startswith(b"HTTP/1.1 503") and b"local_web.ingress_full" in answer
            for answer in refused.values()
        )
        assert len(service.live_request_threads()) <= slots

        # The held peers stay open and silent: the handler's idle timeout ends their threads.
        for thread in service.live_request_threads():
            thread.join(30)
        stop = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        stop.request(
            "POST",
            web.OPERATIONS_PATH,
            json.dumps({"operation": "HOST_STOP"}).encode("utf-8"),
            {
                "Host": f"127.0.0.1:{port}",
                web.WORKSPACE_HEADER: application.external_workspace_id,
                web.INSTANCE_HEADER: application.external_instance,
                web.CLIENT_HEADER: application.external_token,
                "Content-Type": "application/json",
            },
        )
        answer = stop.getresponse()
        assert (answer.status, json.loads(answer.read())["operation"]) == (200, "HOST_STOP")
        stop.close()
    finally:
        for value in idle:
            value.close()
        service.stop(timeout=60)
