"""CLI and saved-document consumers of the Local Web."""

from __future__ import annotations

import dataclasses
import http.client
import http.cookiejar
import json
import os
import shlex
import subprocess
import sys
import time
from argparse import Namespace
from contextlib import redirect_stdout, suppress
from io import BytesIO, TextIOWrapper
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import psutil
import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.project_layout import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
)
from alphalattice.control.product_host.composition.local_web_session import (
    LocalPortfolioWebSession,
)
from alphalattice.foundation.data_layer import history
from alphalattice.interface.local_application import cli_invocation, client, thin_cli, web
from alphalattice.interface.local_application.cli_contract import (
    ANSWER_LANGUAGE,
    LANGUAGE_HEADER,
    REQUEST_LANGUAGE,
)
from alphalattice.interface.local_application.client import (
    LocalResearchClient,
    LocalResearchConnection,
)
from alphalattice.interface.local_application.retrieval_environment import interpreter_path
from alphalattice.interface.local_application.thin_cli import workspace_connection_key
from tests.portfolio_strategy_lab.cli_support import _cli
from tests.portfolio_strategy_lab.host_requests import _json, _request
from tests.portfolio_strategy_lab.local_web_support import serve_conflict
from tests.pytest_environment import served_root


@pytest.mark.proves("local_application.a_commands_language_reaches_the_host")
@pytest.mark.parametrize(
    ("sent", "read"), [("zh", "zh"), ("en", "en"), ("fr", "en"), (None, "en")], ids=str
)
def test_a_commands_language_is_the_language_of_what_the_host_writes(
    monkeypatch, tmp_path, sent, read
):
    """The client's own exchange carries the language, the boundary sets it around the handler
    alone, and one it does not know is English."""
    app = web.LocalWebApplication(external_workspace_id=workspace_connection_key(tmp_path))
    app.allowed_hosts = frozenset({"127.0.0.1:9"})
    app.route("POST", "/api/page", mutates=True, external_client=True, traced=False)(
        lambda _query, _payload: {"language": REQUEST_LANGUAGE.get()}
    )

    class Exchange:
        """The loopback exchange, answered by the application in this process."""

        def request(self, method, path, body, headers):
            headers = headers | {"Host": "127.0.0.1:9", "Content-Length": str(len(body))}
            if sent is None:
                del headers[LANGUAGE_HEADER]
            admitted = app.preflight(method=method, target=path, headers=headers)
            assert isinstance(admitted, web.AdmittedRequest)
            self.answer = app.dispatch(admitted, body)

        def getresponse(self):
            answer = self.answer
            return SimpleNamespace(
                status=int(answer.status),
                read=lambda: answer.body,
                headers={},
                getheader=dict().get,
            )

        def close(self):
            """Nothing is held open."""

    monkeypatch.setattr(client, "loopback_connection", lambda *_: Exchange())
    connection = SimpleNamespace(
        token=app.external_token,
        instance=app.external_instance,
        url="http://127.0.0.1:9",
        workspace_key=workspace_connection_key(tmp_path),
    )
    caller = SimpleNamespace(
        workspace=tmp_path, connection=connection, goal=None, timeout=5.0, sender=None
    )
    token = ANSWER_LANGUAGE.set(sent or "en")
    try:
        _answer, raw = client.LocalResearchClient._exchange(caller, "/api/page", {})
    finally:
        ANSWER_LANGUAGE.reset(token)
    assert json.loads(raw) == {"language": read}
    assert REQUEST_LANGUAGE.get() == "en"


def test_a_controls_template_is_saved_as_its_declaration(tmp_path, monkeypatch, capsys):
    "`feature controls --declaration` refused the template its own answer"
    from alphalattice.interface.local_application import cli, client
    from alphalattice.protocols.research_authoring.selection import load_safe_yaml_document

    template = {
        "input_binding_hash": "a" * 64,
        "base_revision_hash": "b" * 64,
        "edits": [],
        "reason": "A formula factor of my own.",
    }
    answers = iter(
        (
            {"status": "READY", "template": template},
            {"status": "READY", "template": {"x": 1}, "yaml": "y: 2\n"},
        )
    )

    class Host:
        """The running Host, answering each controls request with the next answer."""

        workspace_purpose = None

        def __init__(self, workspace, **_kwargs):
            self.workspace, self.goal = (workspace, None)

        def exchange(self, _document):
            body = next(answers)
            return (body, json.dumps(body).encode("utf-8"))

    monkeypatch.setattr(client, "LocalResearchClient", Host)

    def controls(declaration):
        arguments = ["study", "controls", "--save-declaration", str(declaration)]
        cli.main(["--workspace", str(tmp_path), "--view", "full", *arguments], serve=lambda _: 99)
        capsys.readouterr()

    saved = tmp_path / "feature.yaml"
    controls(saved)
    assert load_safe_yaml_document(saved.read_text(encoding="utf-8")) == template
    written = tmp_path / "experiment.yaml"
    controls(written)
    assert written.read_text(encoding="utf-8") == "y: 2\n"


def test_a_request_that_fills_an_object_in_part_is_a_template_naming_the_fields_left(tmp_path):
    "A request that fills an object in part is a template naming the fields left."
    from alphalattice.interface.local_application.cli_contract import choices, command

    task = str(uuid4())
    curate = {
        "operation": "EXPERIMENT_CURATE",
        "task_id": task,
        "experiment_curation": {"expected_receipt_hash": "a" * 64},
    }
    left = ["experiment_curation.choices", "experiment_curation.limitations_acknowledged"]
    assert choices(curate) == left
    line = command(curate, quoting="posix")
    assert line is not None and "--experiment-curation.choices" not in line
    arguments = shlex.split(line)
    assert arguments[-2] == "--file"
    assert arguments[-1].endswith("with choices, limitations_acknowledged>")
    replan = {
        "operation": "EXPERIMENT_PLAN",
        "research_input_id": "in-1",
        "experiment_document": {"experiment": {"kind": "factor"}, "alpha": None},
    }
    assert choices(replan) == []


def test_an_operation_command_starts_from_a_saved_answer(tmp_path, monkeypatch, capsys):
    "`<noun> <verb> --from <answer>` (Z1b): the answer supplies what the command does not"
    from alphalattice.interface.local_application import cli, client

    sent = []

    class LocalClient:
        workspace = tmp_path
        goal = None
        workspace_purpose = None

        def exchange(self, document):
            sent.append(document)
            return ({"status": "ADMITTED", "task_id": str(uuid4())}, b"{}")

    monkeypatch.setattr(client, "LocalResearchClient", lambda *args, **kwargs: LocalClient())
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"status": "PLANNED", "plan_hash": "p" * 64}), encoding="utf-8")
    workspace = ["--workspace", str(tmp_path), "--view", "full"]
    assert cli.main([*workspace, "study", "run", "--from", str(plan)], serve=print) == 3
    assert sent == [{"operation": "EXPERIMENT_RUN", "experiment_plan_hash": "p" * 64}]
    capsys.readouterr()
    with pytest.raises(SystemExit) as stopped:
        cli.main([*workspace, "study", "run"], serve=print)
    assert stopped.value.code == 1 and "--plan" in capsys.readouterr().err
    code = cli.main([*workspace, "curation", "submit", "--from", "-", "--file", "-"], serve=print)
    answer = json.loads(capsys.readouterr().out)
    assert code == 1 and answer["failure_code"] == "local_client.document_multiple_stdin_sources"
    assert len(sent) == 1


def test_declaration_validation_feedback_names_fields_without_echoing_values(
    read_only_live, monkeypatch
):
    from alphalattice.investment.portfolio_strategy_lab.application.research_experiment import (
        PortfolioExperimentSpec,
    )

    def invalid_document(*args, **kwargs):
        return PortfolioExperimentSpec.model_validate(
            {"alpha_task_id": "known", "candidate_id": "known", "top_k": "private-input-marker"}
        )

    monkeypatch.setattr(read_only_live.operations.experiments, "operate", invalid_document)
    before = len(read_only_live.session.task_control_registry.tasks())
    reply = _json(
        read_only_live,
        "/api/experiments/plan",
        method="POST",
        payload={"experiment_yaml": "experiment: {}"},
    )
    assert reply["failure_code"] == "research_experiment.document_invalid"
    assert reply["fields"] == [["top_k"]]
    assert reply["next_action"] == "CORRECT_DECLARATION_AND_REPLAN"
    assert reply["next_requests"]["inputs"] == {"operation": "RESEARCH_INPUTS"}
    assert "private-input-marker" not in json.dumps(reply)
    assert len(read_only_live.session.task_control_registry.tasks()) == before


def test_workspace_context_is_opt_in_and_one_unreadable_section_stays_explicit(live, monkeypatch):
    def unavailable_inputs(_self):
        raise ValueError("research_input.test_unreadable")

    monkeypatch.setattr(
        type(live.operations.input_capture.revisions), "versions", unavailable_inputs
    )
    before = len(live.session.task_control_registry.tasks())
    client = LocalResearchClient(live.workspace)
    assert "research_context" not in client.request()
    # The page names the workspace by the folder a person chose, beside its id.
    assert client.request()["workspace_name"] == live.workspace.name
    context = client.request(include_context=True)["research_context"]
    assert context["inputs"] == {
        "status": "REFUSED",
        "failure_code": "research_input.test_unreadable",
    }
    assert context["recent_research"]["status"] == "AVAILABLE"
    assert context["tasks"]["tasks"] == []
    from alphalattice.control.workspace_runtime import database

    opens: list[tuple[str, bool]] = []
    fresh = database._fresh_connection

    def counted(path, *, read_only):
        opens.append((path.name, read_only))
        return fresh(path, read_only=read_only)

    monkeypatch.setattr(database, "_fresh_connection", counted)
    # A page opens on the same sections but the data's own state: the pages that show it ask.
    opening = {name: part for name, part in context.items() if name != "data_update"}
    assert opening == _json(live, "/api/session?context=1")["research_context"]
    assert opens == [("research-task-control.duckdb", True)] * len(opens)
    assert len(opens) <= 2
    assert len(live.session.task_control_registry.tasks()) == before


@pytest.mark.parametrize("fault", ["human_token", "workspace", "actor_payload", "goal_page"])
def test_external_client_refuses_spoofing_before_operation_dispatch(request, monkeypatch, fault):
    """External operations, including Goal continuations, require the serving client's authority."""
    if fault == "goal_page":
        _assert_goal_list_continuation_authority(request.getfixturevalue("live"), monkeypatch)
        return
    read_only_live = request.getfixturevalue("read_only_live")
    tasks_before = read_only_live.session.task_control_registry.tasks()
    client = LocalResearchClient(read_only_live.workspace)
    if fault == "human_token":
        client.connection = dataclasses.replace(
            client.connection, token=read_only_live.web.application.session_token
        )
    elif fault == "workspace":
        client.connection = dataclasses.replace(
            client.connection, workspace=str(read_only_live.workspace.parent / "another-workspace")
        )
    monkeypatch.setattr(
        type(read_only_live.operations),
        "execute",
        lambda *a, **k: pytest.fail("unauthorized operation dispatched"),
    )
    document = {"operation": "TASKS"}
    if fault == "actor_payload":
        document["caller"] = "HUMAN"
    result = client.request(document)
    assert "refused" in result or result.get("status") == "REFUSED"
    assert read_only_live.session.task_control_registry.tasks() == tasks_before


def _assert_goal_list_continuation_authority(live, monkeypatch):
    from alphalattice.interface.local_application.client import WHOLE_REFERENCE, short_references
    from tests.portfolio_strategy_lab.goal_support import DECLARATION

    client = LocalResearchClient(live.workspace)
    for title in ("Cost study", "Turnover study"):
        opened = client.request(
            {
                "operation": "GOAL_OPEN",
                "goal_declaration": {**DECLARATION, "title": title, "objective": f"Run {title}"},
            }
        )
        assert opened["status"] == "GOAL_SAVED"
    first_request = {"operation": "GOAL_LIST", "page_size": 1}
    first = client.request(first_request)
    token = first["next_page_token"]
    assert short_references(first)["next_page_token"] == token
    assert WHOLE_REFERENCE.search(token) is None
    continuation = {**first_request, "page_token": token}
    connection = client.connection
    with monkeypatch.context() as unauthenticated:
        unauthenticated.setattr(
            type(live.operations), "execute", lambda *_a, **_k: pytest.fail("page dispatched")
        )
        client.connection = dataclasses.replace(
            connection, token=live.web.application.session_token
        )
        refused = client.request(continuation)
        assert refused["refused"] == "local_web.external_token_invalid"
    client.connection = connection

    following = client.request(continuation)
    full, raw = client.exchange({"operation": "GOAL_LIST"})
    assert first["goals"] + following["goals"] == full["goals"]
    assert "next_page_token" not in following and b'"next_page_token"' not in raw
    assert (
        _json(live, "/api/goals?history_limit=1")["next_cursor"] == first["goals"][0]["goal_hash"]
    )
    for query in (f"page_token={token}", "page_size=1"):
        status, _headers, body = _request(live, f"/api/goals?{query}")
        assert status == 400 and json.loads(body)["refused"] == "local_web.operation_fields_invalid"

    task = str(uuid4())
    for supplied, expected in (
        ({"page_token": "broken"}, ("goal.page_token_invalid", "INVALID_ARGUMENT")),
        ({"task_id": task}, ("goal.page_token_scope_mismatch", "INVALID_ARGUMENT")),
    ):
        refusal = client.request({**continuation, **supplied})
        assert refusal["status"] == "REFUSED"
        assert (refusal["error_info"]["reason"], refusal["error_info"]["category"]) == expected
        assert refusal["failure_code"] == expected[0]
        assert refusal["next_action"] == "RESTART_GOAL_LIST"
        restart = refusal["next_requests"]["restart"]
        assert restart == first_request | ({"task_id": task} if "task_id" in supplied else {})
        assert len(client.request(restart)["goals"]) == 1


def test_cli_serve_starts_from_outside_the_repo_and_stale_discovery_is_replaced(
    tmp_path, capsys, monkeypatch
):
    root = Path(__file__).resolve().parents[3]
    workspace = tmp_path / "served-workspace"
    environment = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    environment["ALPHALATTICE_NETWORK_DISABLED"] = "1"
    # Its Host is another process on a data root of its own, never one a module Host here holds;
    # this process reads and later serves on that same root, so it finds the stopped Host's record.
    environment["ALPHALATTICE_DATA_ROOT"] = str(served_root(workspace))
    with history.own_root(served_root(workspace)):
        interpreter = interpreter_path()
        launcher = [
            str(interpreter) if interpreter.is_file() else sys.executable,
            str(root / "scripts/run_alphalattice.py"),
        ]
        with (
            (tmp_path / "startup.log").open("wb") as output,
            spawn.InteractiveSession(timeout=180, stop_scope="tree") as session,
        ):
            child = session.start(
                [
                    *launcher,
                    "--workspace",
                    str(workspace),
                    "serve",
                    "--no-browser",
                ],
                cwd=tmp_path,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
            )
            try:
                started = time.monotonic()
                deadline = started + 120
                while not LocalResearchConnection.path(workspace).exists():
                    if child.poll() is not None or time.monotonic() >= deadline:
                        log = (tmp_path / "startup.log").read_text("utf-8", errors="replace")
                        pytest.fail(
                            f"CLI did not start its own Host (exit {child.poll()}):\n{log[-4000:]}"
                        )
                    time.sleep(0.05)
                output.write(f"Ready after {time.monotonic() - started:.3f}s\n".encode())
                output.flush()
                client = LocalResearchClient(workspace)
                assert client.request()["caller"] == "EXTERNAL_AUTOMATION"
                instance = client.connection.instance
                _assert_serve_root_ownership(tmp_path, launcher, client, environment)
            finally:  # a child that already exited leaves no tree, and never masks the failure
                family: list[psutil.Process] = []
                with suppress(psutil.NoSuchProcess):
                    parent = psutil.Process(child.pid)
                    family = [*parent.children(recursive=True), parent]
                session.stop()
                assert not psutil.wait_procs(family, timeout=20)[1]
        from alphalattice.control.workspace_runtime.writer_lease import WorkspaceWriterLease

        lease = WorkspaceWriterLease.acquire(workspace)
        try:
            descriptor = LocalResearchConnection.path(workspace).read_bytes()
            assert serve_conflict(workspace, monkeypatch) == 2
            assert (  # its record names a Host that has ended: no Host is in this start's way
                json.loads(capsys.readouterr().out)["failure_code"]
                == "local_web.detached_breakaway_denied"
            )
            assert LocalResearchConnection.path(workspace).read_bytes() == descriptor and lease.held
        finally:
            lease.close()
        with LocalPortfolioWebSession.from_workspace(workspace) as reopened:
            assert LocalResearchConnection.read(workspace).instance != instance
            assert LocalResearchClient(workspace).request()["workspace_id"] == reopened.workspace_id
        assert not LocalResearchConnection.path(workspace).exists()


def _assert_serve_root_ownership(tmp_path, launcher, client, environment):
    """Two data roots can serve at once. A competing serve on the held root names its Host."""
    separate = tmp_path / "separate"
    with (
        history.own_root(served_root(separate)),
        LocalPortfolioWebSession.from_workspace(separate) as independent,
    ):
        requested = LocalResearchClient(separate)
        assert requested.request()["workspace_id"] == independent.workspace_id
        assert requested.connection.instance != client.connection.instance
        assert client.request()["workspace_id"] == client.connection.workspace_id

    contender = tmp_path / "contender"
    declined = spawn.run(
        [*launcher, "--workspace", str(contender), "serve", "--no-browser"],
        cwd=tmp_path,
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert declined.returncode == 2, declined.stderr
    answer = json.loads(declined.stdout)
    assert answer["failure_code"] == "data_layer.host_running"
    assert "address" not in answer and "://" not in declined.stdout  # its descriptor holds it
    assert answer["next_action"] == "USE_THE_SERVING_HOST_OR_NAME_A_FRESH_DATA_ROOT"


def test_failed_output_keeps_compact_feedback_and_the_completed_operation(
    tmp_path, monkeypatch, capsys
):
    from alphalattice.interface.local_application import cli, cli_contract, client

    task = str(uuid4())
    payload = {"status": "ADMITTED", "task_id": task, "html": "private detail " * 10000}
    calls = []

    class LocalClient:
        workspace = tmp_path
        goal = None
        workspace_purpose = None

        def exchange(self, document):
            calls.append(document)
            return (payload, json.dumps(payload).encode())

    def refuse_output(*args, **kwargs):
        raise client.LocalResearchClientError("local_client.output_write_refused")

    monkeypatch.setattr(client, "LocalResearchClient", lambda *args, **kwargs: LocalClient())
    monkeypatch.setattr(client, "_save_output", refuse_output)
    for view in ("compact", "full"):
        code = cli.main(
            [
                "--workspace",
                str(tmp_path),
                "--view",
                view,
                "study",
                "export",
                task,
                "--output",
                str(tmp_path / "unwritten.html"),
                "--format",
                "html",
            ],
            serve=lambda _: 99,
        )
        raw = capsys.readouterr().out
        result = json.loads(raw)
        assert result["outcome"] == "PENDING" and result["status"] == "ADMITTED"
        assert code == cli_contract.EXIT_CODES["PENDING"]
        assert len(calls) == (1 if view == "compact" else 2)
        assert result["local_failure"]["failure_code"] == "local_client.output_write_refused"
        assert (
            result["local_failure"]["next_action"] == "USE_STDOUT_OR_A_WRITABLE_UNUSED_OUTPUT_PATH"
        )
        assert "output_file" not in result
        if view == "compact":
            assert result["representation"] == "COMPACT_DISPLAY_NOT_AN_AUTHORITY_DOCUMENT"
            assert result["data"]["task_id"] == task[:12]
            assert result["data"]["status"] == "ADMITTED"
            assert result["data"]["html"]["_omitted"] == "text"
            assert len(raw) < 2000 and "private detail" not in raw
        else:
            assert result["data"].pop("read_request")["operation"] == "EXPERIMENT_EXPORT"
            assert result["data"] == payload
    assert not (tmp_path / "unwritten.html").exists()


@pytest.mark.proves("local_application.only_reconnects_named_host_failures")
@pytest.mark.proves("local_application.a_disconnected_waiter_reports_the_task_continues")
def test_a_wait_that_loses_its_host_keeps_the_admission_in_the_output(
    tmp_path, monkeypatch, capsys
):
    "A disconnected follow names its lost Host and preserves the admitted Task."
    from alphalattice.interface.local_application import cli, cli_contract, client

    task = str(uuid4())
    admitted = {"status": "ADMITTED", "task_id": task, "publication_task_id": task}

    class LocalClient:
        workspace = tmp_path
        goal = None
        workspace_purpose = None
        connection = SimpleNamespace(launch="foreground")

        def exchange(self, document):
            return (admitted, json.dumps(admitted).encode())

        def request(self, document, **_options):
            raise client.LocalResearchClientError("local_client.connection_lost_task_may_still_run")

    monkeypatch.setattr(client, "LocalResearchClient", lambda *args, **kwargs: LocalClient())
    receipt = tmp_path / "run.json"
    code = cli.main(
        [
            "--workspace",
            str(tmp_path),
            "study",
            "run",
            "--plan",
            "a" * 64,
            "--wait",
            "--max-wait",
            "0.5",
            "--output",
            str(receipt),
        ],
        serve=lambda _: 99,
    )
    result = json.loads(capsys.readouterr().out)
    assert result["outcome"] == "REFUSED" and code == cli_contract.EXIT_CODES["REFUSED"]
    saved = json.loads(receipt.read_text(encoding="utf-8"))
    assert saved["admission"] == admitted
    assert saved["task_id"] == task
    assert saved["failure_code"] == "local_client.connection_lost_task_may_still_run"
    assert saved["next_requests"]["read"] == {"operation": "STATUS", "task_id": task}
    assert result["output_file"] == str(receipt.resolve())

    class RefusingClient:
        workspace = tmp_path

        def request(self, document, timeout=None):
            raise client.LocalResearchClientError("fixture.not_a_restart")

    with pytest.raises(client.LocalResearchClientError, match=r"fixture\.not_a_restart"):
        client._read_through_restarts(RefusingClient(), {"operation": "STATUS"}, 0.0)

    class DisconnectedClient(RefusingClient):
        connection = SimpleNamespace(launch="foreground")

        def request(self, document, timeout=None):
            raise client.LocalResearchClientError("local_client.service_not_running")

    waiting = client._follow(
        DisconnectedClient(),
        {"status": "TASK_ADMITTED", "task_id": "task-a", "lifecycle": "QUEUED"},
        1,
        deadline=0.0,
        receipt=lambda *_: None,
    )
    assert waiting["failure_code"] == "local_client.connection_lost_task_may_still_run"
    assert waiting["next_requests"]["read"] == {"operation": "STATUS", "task_id": "task-a"}


def test_a_chinese_request_is_sent_in_utf8_within_the_body_limit() -> None:
    "requirement (): two comments of 11,000 Chinese characters each fit the Host's body"
    from alphalattice.interface.local_application import cli_contract, client

    comment = "风险" * 5500
    document = {"operation": "EVIDENCE_REVIEW", "comments": [comment, comment]}
    body = client.request_body(document)
    assert len(body) < cli_contract.MAXIMUM_REQUEST_BODY_BYTES
    assert json.loads(body.decode("utf-8")) == document
    assert len(json.dumps(document).encode()) > cli_contract.MAXIMUM_REQUEST_BODY_BYTES


def test_continuation_references_preserve_owner_fields_and_reject_the_wrong_template(tmp_path):
    from alphalattice.interface.local_application.client import (
        _next_request,
        continuation,
        continued,
    )
    from alphalattice.interface.local_application.operations import fields
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )

    allowed = fields("EXPERIMENT_PLAN")[1]
    task_id = uuid4()
    assert (
        PortfolioResearchOperationRequest(
            operation="EXPERIMENT_DRAFT", task_id=task_id
        ).input_binding_hash
        is None
    )
    reply = tmp_path / "draft.json"
    edited = tmp_path / "edited.yaml"
    edited.write_text("experiment: {}\n", encoding="utf-8")
    template = {
        "operation": "EXPERIMENT_PLAN",
        "origin_task_id": str(task_id),
        "research_input_id": "same-input",
        "input_binding_hash": "blake3:" + "a" * 64,
        "factor_task_id": str(uuid4()),
        "curation_receipt_hash": "blake3:" + "b" * 64,
    }
    reply.write_text(
        json.dumps({"status": "DRAFT_READY", "plan_request": template}), encoding="utf-8"
    )
    edits = {"experiment_yaml": edited.read_text(encoding="utf-8")}
    assert continuation("EXPERIMENT_PLAN", reply, edits, allowed) == {**template, **edits}
    with pytest.raises(ValueError, match="bound_reference_override:input_binding_hash"):
        continuation("EXPERIMENT_PLAN", reply, {**edits, "input_binding_hash": "a" * 64}, allowed)
    same = {**edits, "input_binding_hash": "blake3:" + "a" * 12}
    assert continuation("EXPERIMENT_PLAN", reply, same, allowed) == {**template, **edits}
    for status in ("DRAFT_INCOMPLETE", "INPUT_COMPILER_PREFLIGHT_PASSED", "PORTFOLIO_DRAFT_READY"):
        reply.write_text(json.dumps({"status": status, "plan_request": template}), encoding="utf-8")
        assert continuation("EXPERIMENT_PLAN", reply, edits, allowed) == {**template, **edits}
    with pytest.raises(ValueError, match="plan_file_or_draft_document_required"):
        continuation("EXPERIMENT_PLAN", reply, {}, allowed)
    for field in ("document", "template"):
        declaration = {"experiment": {"kind": "owner-declared-kind"}}
        reply.write_text(
            json.dumps({"status": "DRAFT_READY", "plan_request": template, field: declaration}),
            encoding="utf-8",
        )
        assert continuation("EXPERIMENT_PLAN", reply, {}, allowed) == {
            **template,
            "experiment_document": declaration,
        }
    template["operation"] = "EXPERIMENT_RUN"
    reply.write_text(
        json.dumps({"status": "DRAFT_READY", "plan_request": template}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="continuation_bundle_invalid"):
        continuation("EXPERIMENT_PLAN", reply, edits, allowed)
    controls = {
        "status": "READY",
        "research_input_id": "the-input",
        "input_binding_hash": "blake3:" + "c" * 64,
        "template": {"experiment": {"kind": "factor.screening-development"}},
    }
    reply.write_text(json.dumps(controls), encoding="utf-8")
    planned = {
        "operation": "EXPERIMENT_PLAN",
        "research_input_id": "the-input",
        "input_binding_hash": "blake3:" + "c" * 64,
    }
    assert continuation("EXPERIMENT_PLAN", reply, {}, allowed) == {
        **planned,
        "experiment_document": controls["template"],
    }
    assert continuation("EXPERIMENT_PLAN", reply, edits, allowed) == {**planned, **edits}
    with pytest.raises(ValueError, match="bound_reference_override:input_binding_hash"):
        continuation(
            "EXPERIMENT_PLAN", reply, {"input_binding_hash": "blake3:" + "d" * 64}, allowed
        )
    reply.write_text(json.dumps({"status": "AVAILABLE", "experiments": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="plan_source_unsupported:AVAILABLE"):
        continuation("EXPERIMENT_PLAN", reply, edits, allowed)
    task = str(uuid4())
    template = {
        "operation": "EXPERIMENT_CURATE",
        "task_id": task,
        "experiment_curation": {"expected_receipt_hash": "blake3:" + "a" * 64},
    }
    response = tmp_path / "response.json"
    choices = tmp_path / "choices.yaml"
    response.write_text(json.dumps({"next_requests": {"curate": template}}), encoding="utf-8")
    choices.write_text(
        "experiment_curation:\n  choices: []\n  limitations_acknowledged: []\n", encoding="utf-8"
    )
    args = Namespace(from_response=response, action="curate", file=choices)
    with pytest.raises(ValueError, match="needs_choice:experiment_curation\\.choices,"):
        _next_request(Namespace(from_response=response, action="curate", file=None))
    filled = _next_request(args)
    assert filled == {
        **template,
        "experiment_curation": {
            **template["experiment_curation"],
            "choices": [],
            "limitations_acknowledged": [],
        },
    }
    assert template["experiment_curation"] == {"expected_receipt_hash": "blake3:" + "a" * 64}
    cut = {**template, "experiment_curation": {"_omitted": "collection", "item_count": 1}}
    compact = {
        "representation": "COMPACT_DISPLAY_NOT_AN_AUTHORITY_DOCUMENT",
        "omitted_sections": ["next_requests.curate.experiment_curation"],
        "data": {"task_id": task, "next_requests": {"curate": cut}},
    }
    response.write_text(json.dumps(compact), encoding="utf-8")
    with pytest.raises(ValueError, match="compact_reference_requires_full_response:curate"):
        _next_request(args)
    shown = json.loads(response.read_text(encoding="utf-8"))["data"]
    assert continued("EXPERIMENT_READBACK", shown, {}, frozenset({"task_id"}))["task_id"] == task
    compact["omitted_sections"] = ["result"]
    compact["data"] = {
        "task_id": task,
        "result": {"_omitted": "collection", "item_count": 9},
        "next_requests": {"curate": template},
    }
    response.write_text(json.dumps(compact), encoding="utf-8")
    assert _next_request(args) == filled
    response.write_text(json.dumps(template), encoding="utf-8")
    with pytest.raises(ValueError, match="operation_document_has_no_next_request"):
        _next_request(args)
    response.write_text(json.dumps({"next_requests": {"curate": template}}), encoding="utf-8")
    choices.write_text("experiment_curation:\n  expected_receipt_hash: bad\n", encoding="utf-8")
    with pytest.raises(
        ValueError, match=r"bound_reference_override:experiment_curation.expected_receipt_hash"
    ):
        _next_request(args)
    args.action = None
    with pytest.raises(ValueError, match="next_request_required:curate"):
        _next_request(args)
    book, risk = (tmp_path / "book.json", tmp_path / "risk.json")
    book.write_text(json.dumps({"task_id": task}), encoding="utf-8")
    risk_id = str(uuid4())
    risk.write_text(json.dumps({"task_id": risk_id}), encoding="utf-8")
    linked = continuation(
        "EXPERIMENT_LINK_RISK", book, {"risk_task_id": risk_id}, fields("EXPERIMENT_LINK_RISK")[1]
    )
    assert linked == {"operation": "EXPERIMENT_LINK_RISK", "task_id": task, "risk_task_id": risk_id}


def test_authored_text_is_never_a_reference_and_one_reference_has_two_spellings(tmp_path):
    "Authored text is never a reference and one reference has two spellings."
    from alphalattice.control.product_host.composition.reference_prefixes import ReferenceLedger
    from alphalattice.interface.local_application.client import (
        LocalResearchClientError,
        continuation,
        short_references,
        whole_references,
    )

    authored = "abcdefabcdef"
    first, second = ("blake3:" + authored + digit * 52 for digit in "01")
    task = "927be8a3-305b-5237-9f9e-f765da4fa147"
    declared = {"goal_declaration": {"criteria": [{"criterion_id": authored, "text": "t"}]}}
    for held in ([], [first], [first, second]):
        if held:
            ReferenceLedger(tmp_path).record(held)
        request = {"operation": "GOAL_OPEN", **declared}
        whole_references(request, tmp_path)
        assert request["goal_declaration"]["criteria"][0]["criterion_id"] == authored
        for field in ("research_input_id", "component_id", "strategy_package_id"):
            sent = {"operation": "X", field: authored}
            whole_references(sent, tmp_path)
            assert sent[field] == authored, field
    ReferenceLedger(tmp_path).record({"next": [f"x --task-id {task}"]})
    entry = {"operation": "RESEARCH_HISTORY", "history_entry_id": f"experiment:{task[:12]}"}
    whole_references(entry, tmp_path)
    assert entry["history_entry_id"] == f"experiment:{task}"
    with pytest.raises(LocalResearchClientError, match="ambiguous"):
        whole_references({"result_hash": "blake3:" + authored}, tmp_path)
    compact_plan = "blake3:abcdef123456"
    plan = compact_plan + "0" * 52
    other = str(uuid4())
    for _start in range(2):  # a Host started again writes no line twice
        ReferenceLedger(tmp_path).record({"last": [plan, task], "tasks": [{"task_id": other}]})
    kept = (tmp_path / "runtime" / client.REFERENCE_LEDGER_NAME).read_text("utf-8").splitlines()
    assert kept[-3:] == [plan, other, f"{other} task_id"] and len(set(kept)) == len(kept)
    issued = {"history_entry_id": f"result:{plan}", "result_hash": plan}
    compact = short_references(issued)
    assert compact == {"history_entry_id": f"result:{compact_plan}", "result_hash": compact_plan}
    whole_references(compact, tmp_path)
    assert compact == issued
    with pytest.raises(LocalResearchClientError, match="unknown"):
        whole_references({"result_hash": "abcdef123456"}, tmp_path)
    request = {
        "operation": "GOAL_OPEN",
        "goal_declaration": {
            "title": compact_plan,
            "objective": compact_plan,
            "notes": [task[:12]],
        },
        "goal_submission": {"references": [{"request": {"task_id": task[:12]}}]},
    }
    whole_references(request, tmp_path)
    assert request["goal_declaration"] == {
        "title": compact_plan,
        "objective": compact_plan,
        "notes": [task[:12]],
    }
    assert request["goal_submission"]["references"][0]["request"]["task_id"] == task
    nested = {
        "operation": "GOAL_SUBMIT",
        "goal_submission": {
            "references": [
                {
                    "reference_id": task,
                    "request": {"operation": "EXPERIMENT_READBACK", "task_id": task},
                }
            ],
        },
    }
    for document in (
        nested,
        {"operation": "GOAL_ATTACH", "goal_reference": nested["goal_submission"]["references"][0]},
    ):
        compact = short_references(document)
        ref = (
            compact["goal_reference"]
            if "goal_reference" in compact
            else compact["goal_submission"]["references"][0]
        )
        assert ref["reference_id"] == task
        assert ref["request"]["task_id"] == task[:12]
        whole_references(compact, tmp_path)
        assert compact == document

    with pytest.raises(LocalResearchClientError, match="unknown"):
        whole_references({"task_id": "00000000-000"}, tmp_path)
    answer = tmp_path / "answer.json"
    answer.write_text(
        json.dumps(
            {"next_requests": {"show": {"operation": "EXPERIMENT_READBACK", "task_id": task}}}
        ),
        encoding="utf-8",
    )
    allowed = frozenset({"task_id"})
    chosen = continuation("EXPERIMENT_READBACK", answer, {"task_id": task[:12]}, allowed)
    assert chosen == {"operation": "EXPERIMENT_READBACK", "task_id": task}
    with pytest.raises(LocalResearchClientError, match="bound_reference_override:task_id"):
        continuation(
            "EXPERIMENT_READBACK",
            answer,
            {"task_id": "00000000-0000-0000-0000-000000000000"},
            allowed,
        )


def test_compact_output_is_non_authoritative_and_saved_exports_stay_exact(tmp_path):
    from alphalattice.interface.local_application.client import _save_output, compact_display

    document = {
        "status": "REVIEW_PUBLISHED",
        "publication_hash": "a" * 64,
        "review": {"recommendation": {"route": "REQUEST_EVIDENCE_REFRESH", "limits": ["PARTIAL"]}},
        "html": "<p>Unicode Ω and source evidence</p>" * 10000,
        "rows": list(range(1000)),
    }
    original = json.dumps(document, ensure_ascii=False)
    body = {"json": original, "review_publication_hash": "a" * 64, "status": "REVIEW_PUBLISHED"}
    view = compact_display(body)
    assert view["representation"] == "COMPACT_DISPLAY_NOT_AN_AUTHORITY_DOCUMENT"
    assert view["data"]["review_publication_hash"] == "a" * 64
    assert view["data"]["json"]["preview"]["review"]["recommendation"]["limits"] == ["PARTIAL"]
    assert view["omitted_sections"] and len(json.dumps(view)) < len(original) / 10
    assert body["json"] == original
    output = tmp_path / "exact.json"
    _save_output(output, body, "json")
    assert output.read_bytes() == original.encode("utf-8")


def test_a_compact_answer_is_one_read_and_names_each_part_it_left_out() -> None:
    "A compact answer is one read and names each part it left out."
    from alphalattice.interface.local_application.client import (
        COMPACT_ANSWER_BYTES,
        answer_part,
        compact_display,
    )
    from alphalattice.protocols.actor_execution.bundles import BUNDLE_FILE_BYTES

    assert COMPACT_ANSWER_BYTES == BUNDLE_FILE_BYTES
    body: dict[str, Any] = {
        f"group{g}": {f"text{i:02d}": "x" * 899 for i in range(30)} for g in range(8)
    }
    body["standing"] = {"comparison": "NOT_APPLICABLE", "statements": ["Ran."] * 5}
    assert len(json.dumps(body)) > 200000
    view = compact_display(body)
    assert len(json.dumps(view)) <= COMPACT_ANSWER_BYTES
    assert view["data"]["standing"] == body["standing"] and view["omitted_sections"]
    for part in view["omitted_sections"]:
        answer_part(body, part)
    assert len(json.dumps(compact_display(body, budget=8 * 1024))) <= 8 * 1024
    linked = {
        **body,
        "local_web_url": "http://127.0.0.1:1/workbench.html#page=book",
        "navigation": {"url": "http://127.0.0.1:1/workbench.html#page=book"},
        "activation": {"status": "INACTIVE", "detail": "Offered.", "reasons": ["REVIEWED"]},
    }
    shown = compact_display(linked)["data"]
    assert shown["local_web_url"] == linked["local_web_url"]
    assert shown["navigation"] == linked["navigation"]
    assert shown["activation"] == linked["activation"]
    # What the next move reads shows whole past each cut of the display, in the compact and the
    # summary view alike (`step_payload`): a road's checkpoint, the PM's route, the owner's
    # digest and the floor's citable facts.
    from alphalattice.interface.local_application.cli_contract import READ_VIEW
    from alphalattice.interface.local_application.read_views import summary_display

    bundles = [{"unit": f"u{i:02d}", "bundle_directory": "d" * 300} for i in range(12)]
    payload = {
        "checkpoint": {"next_action": "DISPATCH_ANALYSTS", "analyst_bundles": bundles},
        "pm_route": ["Send your stance.", "r" * 1_200],
        "summary": {"positions_count": 63, "committee_verdict": {"notes": "n" * 1_500}},
        "facts": [{"alias": f"S{i}", "text": "f" * 150} for i in range(40)],
    }
    stepped = {**body, **payload}
    reading = READ_VIEW.set(("summary", (), summary_display))
    try:
        summarized = summary_display({"data": stepped})
    finally:
        READ_VIEW.reset(reading)
    compact = compact_display(stepped)
    assert len(json.dumps(compact)) <= COMPACT_ANSWER_BYTES
    for view in (compact, summarized):
        assert {key: view["data"].get(key) for key in payload} == payload
    # ...within the room its caller gives (an MCP answer's or what a CLI envelope leaves).
    assert len(json.dumps(compact_display(stepped, budget=7 * 1024))) <= 7 * 1024
    # A step part too large whole shows its next requests and proof, its evidence named by path
    # for its full answer: a completed Goal's report, a book's activation, a road's checkpoint and
    # its packs; a settled floor's verdict reads the debate.
    proof = {"status": "COMPLETE", "export_hash": "blake3:e", "open_choices": []}
    report = {**proof, "html": "h" * 60_000, "record": {"tasks": [1], "conversation": "c" * 40_000}}
    activation = {"next_requests": {"activate": {"task_id": "t"}}, "dates": "d" * 40_000}
    checkpoint = {"next_action": "DISPATCH_ANALYSTS", "analyst_packs": [["a"]]}
    folders = {"analyst_bundles": [{"bundle_directory": "b" * 300}] * 120}
    debate = [{"id": f"M{i}", "role": "CRO", "text": "s" * 3_500} for i in range(1, 5)]
    for answer in (
        {"report": report},
        {"activation": activation},
        {"checkpoint": {**checkpoint, **folders}},
        {  # the sizes of a measured settled floor: its holdings, facts and tensions beside it
            **{"settled": True, "for_you": [], "messages": debate, "holdings": "h" * 25_000},
            **{"facts": ["f" * 6_700], "tension_points": ["t" * 3_600]},
        },
    ):
        reading = READ_VIEW.set(("summary", (), summary_display))
        try:
            printed = summary_display({"data": answer})
        finally:
            READ_VIEW.reset(reading)
        shown = printed["data"]
        assert len(json.dumps(printed)) <= 29_000
        if "report" in answer:
            assert {k: shown["report"][k] for k in proof} == proof
            assert shown["report"]["record"]["tasks"] == [1]
            assert {"report.html", "report.record.conversation"} <= set(printed["omitted_sections"])
        if "activation" in answer:
            assert shown["activation"]["next_requests"] == activation["next_requests"]
        if "checkpoint" in answer:
            assert {k: shown["checkpoint"][k] for k in checkpoint} == checkpoint
            assert "checkpoint.analyst_bundles" in printed["omitted_sections"]
        if "messages" in answer:
            assert shown["messages"] == debate
    refusal = {"refused": True, "failure_code": "x.y", "allowed": [f"OP_{i}" for i in range(20)]}
    assert compact_display(refusal, whole=True)["data"] == refusal
    # Registered refusal metadata too large whole keeps its head and whole leading field paths in
    # its share; the page it names reads every other path exactly.
    field = {"field": ["rows", 0, "x" * 80], "message": "The request field is invalid."}
    info = {"category": "INVALID_ARGUMENT", "reason": "x.y", "field_violations": [field] * 400}
    view = compact_display({**refusal, "error_info": info, "pad": "p" * 40000}, whole=True)
    left = view["data"]["error_info"]["field_violations_left"]
    assert (
        left["section"] in view["omitted_sections"]
        and len(json.dumps(view)) <= COMPACT_ANSWER_BYTES
    )
    kept = view["data"]["error_info"]["field_violations"]
    assert view["data"]["error_info"]["category"] == "INVALID_ARGUMENT" and kept == [field] * len(
        kept
    )
    assert (
        len(answer_part({"error_info": info}, left["section"])["value"])
        == left["count"]
        == 400 - len(kept)
    )
    rows = {"items": [{"row": i, "text": "y" * 500} for i in range(200)]}
    assert compact_display(rows)["omitted_sections"] == ["items.3:"]
    first = compact_display(answer_part(rows, "items")["value"], section="items")
    shown = len(first["data"]["preview"])
    assert first["omitted_sections"] == [f"items.{shown}:"]
    assert len(json.dumps(first)) <= COMPACT_ANSWER_BYTES
    page = first["omitted_sections"][0]
    second = compact_display(answer_part(rows, page)["value"], section=page)
    assert second["data"]["preview"][0]["row"] == shown
    assert second["omitted_sections"] == [f"items.{shown + len(second['data']['preview'])}:"]
    assert answer_part({"files": {"manifest.json": 1}}, "files.manifest.json")["value"] == 1
    structured = {
        "status": "EXPERIMENT_PUBLISHED",
        "receipt": {f"entry-{i}": {f"trace-{j}": j for j in range(12)} for i in range(40)},
        "result": {"annualized_return": 0.1, "anchor_relative_return": None},
        "position": {"session": "2024-08-12", "cash": 0.0},
        "data_quality": {"policy": "quarantine_listings", "effective_listing_count": 457},
        "standing": {
            "comparison": "NOT_APPLICABLE",
            "reasons": {},
            "statements": ["No comparison.", "Ran.", "Passed.", "Development.", "Nothing."],
        },
        "prerequisites": {
            "flow": "BOOK",
            "missing": [],
            "next_requests": {"portfolio-draft": {"task_id": "t-1", "candidate_id": None}},
        },
    }
    bounded = compact_display(structured)
    for key in ("result", "position", "data_quality", "standing", "prerequisites"):
        assert bounded["data"][key] == structured[key]
    assert any(path.startswith("receipt") for path in bounded["omitted_sections"])
    compared = compact_display(
        {
            "left": {"task_id": "left", **structured},
            "right": {"task_id": "right", **structured},
            "claim": "NO_WINNER",
        }
    )
    for side in ("left", "right"):
        assert compared["data"][side]["task_id"] == side
        assert compared["data"][side]["result"] == structured["result"]


def test_cli_document_reader_keeps_utf8_and_byte_limits_for_files_and_stdin(
    tmp_path, monkeypatch, capsys, fake_host
):
    "The request file preserves UTF-8 and newlines and refuses invalid bytes or excess size."
    from alphalattice.interface.local_application.cli import main
    from alphalattice.interface.local_application.web import MAXIMUM_REQUEST_BODY_BYTES

    response = tmp_path / "answer.json"
    template = {
        "operation": "EXPERIMENT_PLAN",
        "research_input_id": "same-input",
        "input_binding_hash": "a" * 64,
    }
    response.write_text(json.dumps({"next_requests": {"preview": template}}), encoding="utf-8")
    document = tmp_path / "document.yaml"
    for payload, expected in (
        ("备注".encode(), "备注"),
        (b"a\r\nb\rc", "a\nb\nc"),
        (b"x" * (MAXIMUM_REQUEST_BODY_BYTES + 1), "too_large"),
        (b"\xff", "unreadable"),
    ):
        document.write_bytes(payload)
        for path in (document, Path("-")):
            monkeypatch.setattr(sys, "stdin", TextIOWrapper(BytesIO(payload), encoding="utf-8"))
            before = len(fake_host.sent)
            code = main(
                [
                    "--workspace",
                    str(tmp_path),
                    "study",
                    "plan",
                    "--from",
                    str(response),
                    "--file",
                    str(path),
                ],
                serve=lambda _: 99,
            )
            reply = json.loads(capsys.readouterr().out)
            if expected not in {"too_large", "unreadable"}:
                assert code == 0, reply
                assert fake_host.sent[before:] == [{**template, "experiment_yaml": expected}]
            else:
                assert code == 1 and reply["failure_code"] == "local_client.document_" + expected, (
                    reply
                )
                assert len(fake_host.sent) == before
                if expected == "too_large":
                    assert reply["document_size"]["limit_bytes"] == MAXIMUM_REQUEST_BODY_BYTES


def test_declaration_comparison_preserves_absence_and_nested_parameter_changes():
    "The plan projection distinguishes absent fields from null and names nested changes."
    from alphalattice.control.product_host.composition.research_experiment_projection import (
        plan_impact,
    )

    before = {"portfolio": {"top_k": 35}, "old": None, "same": [1, 2]}
    after = {"portfolio": {"top_k": 40}, "new": None, "same": [1, 2]}
    common = {
        "program": SimpleNamespace(kind="factor.screening-development"),
        "binding": SimpleNamespace(input_id="same-input", binding_hash="a" * 64),
        "portfolio_source": None,
        "alpha_source": None,
        "model_training_source": None,
        "execution_preview": {},
        "origin_task_id": None,
        "implementation_hash": "b" * 64,
    }
    experiment = {"data_snapshot_handle": "snapshot", "sessions": {}}
    origin = SimpleNamespace(**common, document={"experiment": experiment, **before})
    plan = SimpleNamespace(**common, document={"experiment": experiment, **after})
    changes = plan_impact(plan, origin, None)["change"]["declared_fields"]
    assert [c["path"] for c in changes] == [["new"], ["old"], ["portfolio", "top_k"]]
    assert changes[0]["before_present"] is False and changes[0]["after_present"] is True
    assert changes[1]["before_present"] is True and changes[1]["after_present"] is False
    assert (changes[2]["before"], changes[2]["after"]) == (35, 40)


def test_cli_attaches_to_the_existing_host_and_reopens_exact_results(
    live, tmp_path, monkeypatch, capsys
):
    "CLI attachment reads the existing Host's public context and operation contracts."
    from importlib.metadata import version

    from alphalattice.kernel.identity import is_blake3

    endpoint = json.loads(LocalResearchConnection.path(live.workspace).read_bytes())
    build_version, build_code = endpoint.get("build_version"), endpoint.get("build_code")
    assert build_version == version("alphalattice")
    assert isinstance(build_code, str) and is_blake3(build_code)
    client = LocalResearchClient(live.workspace)
    view = client.request()
    assert view["caller"] == "EXTERNAL_AUTOMATION" and "session_token" not in view
    assert "research_context" not in view
    from alphalattice.interface.local_application.cli import main

    assert (
        main(
            ["--workspace", str(live.workspace), "--view", "full", "task", "list"],
            serve=lambda _: 99,
        )
        == 0
    )
    tasks_output = capsys.readouterr().out
    tasks = json.loads(tasks_output)["data"]
    assert tasks.pop("read_request") == {"operation": "TASKS"}
    assert tasks == client.request({"operation": "TASKS"})
    monkeypatch.setattr(sys, "stdin", TextIOWrapper(BytesIO(b"{}"), encoding="utf-8"))
    code = main(
        ["--workspace", str(live.workspace), "study", "plan", "--choices", "-", "--from", "-"],
        serve=lambda _: 99,
    )
    conflict_output = capsys.readouterr().out
    conflict = json.loads(conflict_output)
    assert code == 1 and conflict["failure_code"] == "local_client.document_multiple_stdin_sources"
    manifest = live.workspace / RESEARCH_WORKSPACE_MANIFEST_NAME
    held_manifest = manifest.rename(tmp_path / "held-workspace-manifest.json")
    try:
        _reply1 = _cli(live.workspace, "workspace", "show")
        browser_context = _json(live, "/api/session?context=1")["research_context"]
    finally:
        held_manifest.replace(manifest)
    workspace = _reply1[1]["data"]
    assert workspace["workspace_id"] == live.workspace_id
    context = workspace["research_context"]
    assert {k: v for k, v in context.items() if k != "data_update"} == browser_context
    assert {item["action"] for item in context["actions"]} == {
        "update_data",
        "capture_input",
        "research",
    }
    assert context["inputs"]["status"] == "REFUSED"
    assert context["tasks"]["tasks"] == []
    for name, answer, status, failure in (
        ("workspace show", context["data_update"], "AWAITING_PREPARATION", None),
        (
            "selected update",
            _json(live, f"/api/data-update?task_id={uuid4()}"),
            "REFUSED",
            "workspace_data_update.not_configured",
        ),
        (
            "update plan",
            _json(live, "/api/data-update/plan", method="POST", payload={}),
            "REFUSED",
            "workspace_data_update.not_configured",
        ),
    ):
        assert answer["status"] == status and answer.get("failure_code") == failure, name
        if failure is None:
            assert "error_info" not in answer and "failure_code" not in answer
            assert answer["detail"].startswith("No list is chosen here, so nothing is updated")
            assert answer["inputs"] is None and answer["next_action"] is None
            assert answer == _json(live, "/api/data-update")
    assert context["actions"][0]["configured"] is (
        live.operations.data_update is not None
        and live.operations.workspace_manifest.data_update is not None
    )
    _reply2 = _cli(live.workspace, "schema", "show", "EXPERIMENT_RUN")
    contract = _reply2[1]["data"]
    assert contract["required"] == ["experiment_plan_hash"]
    assert contract["properties"]["operation"] == {
        "type": "string",
        "const": "EXPERIMENT_RUN",
        "description": "This operation, by its name.",
    }
    assert contract["$defs"] == {}
    _reply3 = _cli(live.workspace, "schema", "show", "EXPERIMENT_DELIVERY_EXPORT")
    delivery_contract = _reply3[1]["data"]
    assert set(delivery_contract["$defs"]) == {"ResearchDeliveryCommentary"}
    _reply4 = _cli(live.workspace, "schema", "show", "EVIDENCE_ANALYSIS_SUBMIT")
    analyst_contract = _reply4[1]["data"]
    assert "AlternativeEvidenceAnswerFinding" in analyst_contract["$defs"]
    assert "EvidenceDirection" in analyst_contract["$defs"]
    assert "PortfolioReviewAnswer" not in analyst_contract["$defs"]
    for name, definition in analyst_contract["$defs"].items():
        assert definition == view["operation_schema"]["$defs"][name]
    malformed = client.request({"operation": "EXPERIMENT_RUN"})
    assert "experiment_plan_hash" in malformed["message"]
    transcript = "\n".join(
        [tasks_output, conflict_output, _reply1[2], _reply2[2], _reply3[2], _reply4[2]]
    )
    assert live.web.application.session_token not in transcript
    assert live.web.application.external_token not in transcript


def test_cli_saves_owner_refusals_and_rejects_removed_submit_commands(live, tmp_path):
    "Owner refusals are saved and a removed submit command admits no Task."
    refusal_output = tmp_path / "refused-task.json"
    _reply1 = _cli(live.workspace, "task", "show", str(uuid4()), "--output", str(refusal_output))
    code, refused, _ = _reply1
    assert (code, refused["failure_code"]) == (2, "task_control.task_not_found")
    assert json.loads(refusal_output.read_text(encoding="utf-8")) == refused["data"]
    empty_assessment = tmp_path / "assessment.json"
    empty_assessment.write_text("{}", encoding="utf-8")
    before_review = len(live.session.task_control_registry.tasks())
    _reply2 = _cli(
        live.workspace, "review-submit", "--from", "x.json", "--answer", str(empty_assessment)
    )
    code, rejected, _ = _reply2
    assert code == 1 and rejected["failure_code"] == "local_client.usage_invalid"
    assert len(live.session.task_control_registry.tasks()) == before_review
    transcript = "\n".join([_reply1[2], _reply2[2]])
    assert live.web.application.session_token not in transcript
    assert live.web.application.external_token not in transcript


_DETACHED_START_CASES = {
    "start-ready": (0, "READY"),
    "start-reused": (3, "REUSED"),
    "start-refused": (2, "REFUSED"),
    "start-timed-out": (None, "REFUSED"),
}


def _check_detached_start(exit_code, outcome, tmp_path, monkeypatch, capsys):
    """The implicit launcher reports what happened within the existing start bound."""
    from alphalattice.interface.local_application import thin_cli

    (tmp_path / thin_cli.MANIFEST_NAME).touch()
    requested = []

    def start(command, *, timeout, env, stdout, **_kwargs):
        assert command[-2:] == ["--detach", "--no-browser"]
        assert timeout == thin_cli.START_SECONDS and stdout == subprocess.DEVNULL
        requested.append((env or {}).get(thin_cli.HOST_START_REPLY_VARIABLE))
        if exit_code is None:
            raise subprocess.TimeoutExpired(command, timeout)
        return subprocess.CompletedProcess(command, exit_code, stderr=b"")

    monkeypatch.setattr(subprocess, "run", start)
    started = thin_cli.start_host(tmp_path.resolve())
    assert getattr(started, "name", None) == outcome
    assert requested == ["1"]
    assert capsys.readouterr() == ("", "")


_INFLIGHT_HOST_CASES = {
    "reply": (None, None),
    "abort": ("CONFIRMED_HOST_LOSS", "spawn.host_aborted"),
    "memory": ("CONFIRMED_HOST_LOSS", "spawn.tree_memory_limit"),
    "old-memory": ("CONFIRMED_HOST_LOSS", "spawn.tree_memory_limit"),
    "old-abort": ("CONFIRMED_HOST_LOSS", "spawn.host_aborted"),
    "unrecorded": ("AMBIGUOUS", "local_client.connection_lost_task_may_still_run"),
    "unbound-abort": ("AMBIGUOUS", "local_client.connection_lost_task_may_still_run"),
    "replacement-abort": ("AMBIGUOUS", "local_client.connection_lost_task_may_still_run"),
    "replacement-memory": ("AMBIGUOUS", "local_client.connection_lost_task_may_still_run"),
}


@pytest.mark.parametrize(
    "fault",
    (
        *(
            pytest.param(
                case,
                marks=pytest.mark.proves("local_application.inflight_host_loss_names_the_evidence"),
            )
            for case in (
                "incomplete_body",
                "timeout_body",
                "timeout_open",
                "timeout_frozen",
                "timeout_gone",
                "body_deadline",
                "reply",
                "abort",
                "memory",
                "unrecorded",
                "unbound-abort",
                "replacement-abort",
                "replacement-memory",
            )
        ),
        *(
            pytest.param(
                case, marks=pytest.mark.proves("local_application.one_host_serves_its_data_root")
            )
            for case in _DETACHED_START_CASES
        ),
        *(
            pytest.param(
                case,
                marks=(
                    pytest.mark.proves("local_application.inflight_host_loss_names_the_evidence"),
                    pytest.mark.skipif(sys.platform != "win32", reason="Windows extended path"),
                ),
            )
            for case in ("old-memory", "old-abort")
        ),
    ),
    ids=str,
)
def test_cli_reports_an_interrupted_response_body_without_retrying_work(
    request, monkeypatch, capsys, tmp_path, fault
):
    """A launch reports its own outcome, and an interrupted delivery keeps its evidence."""
    if fault in _DETACHED_START_CASES:
        _check_detached_start(*_DETACHED_START_CASES[fault], tmp_path, monkeypatch, capsys)
        return
    from alphalattice.interface.local_application.call_span import CALL_PATH
    from alphalattice.interface.local_application.cli import main
    from alphalattice.interface.local_application.thin_cli import (
        CLIENT_HEADER,
        INSTANCE_HEADER,
        OPERATIONS_PATH,
        WORKSPACE_HEADER,
    )

    if fault == "body_deadline":
        _check_loopback_body_deadline(monkeypatch)
        return
    if fault in _INFLIGHT_HOST_CASES:
        _check_inflight_host_loss(tmp_path, monkeypatch, fault, *_INFLIGHT_HOST_CASES[fault])
        return
    read_only_live = request.getfixturevalue("read_only_live")
    tasks_before = read_only_live.session.task_control_registry.tasks()

    class InterruptedResponse:
        status = 200

        def __init__(self, probe=False):
            self.probe = probe

        def getheader(self, _name):
            return None

        def read(self):
            if self.probe and fault != "timeout_frozen":
                return b'{"status":"ANSWERED"}'
            if self.probe or fault == "timeout_body":
                raise TimeoutError("private transport detail must not be printed")
            raise http.client.IncompleteRead(b"", 100)

    requests, closed, connections = ([], [], [])

    class Connection:
        def __init__(self, host, port, *, timeout):
            assert host == "127.0.0.1"
            self.timeout = timeout
            self.path = None

        def connect(self):
            connections.append(self.timeout)
            if fault == "timeout_gone" and self.timeout == 3.0:
                raise ConnectionRefusedError("fixture listener has gone")

        def request(self, method, path, **kwargs):
            self.path = path
            requests.append((path, self.timeout))
            if self.timeout == 3.0:
                assert json.loads(kwargs["body"]) == {
                    "operation": "OPERATION_LIST",
                    "schema_operation": "WORKSPACE_SHOW",
                }
                assert all(
                    kwargs["headers"][key]
                    for key in (CLIENT_HEADER, INSTANCE_HEADER, WORKSPACE_HEADER)
                )
            elif fault in {"timeout_open", "timeout_frozen", "timeout_gone"}:
                raise TimeoutError("private transport detail must not be printed")

        def getresponse(self):
            return InterruptedResponse(probe=self.timeout == 3.0)

        def close(self):
            if self.path is not None:
                closed.append(self.path)
                self.path = None

    monkeypatch.setattr(http.client, "HTTPConnection", Connection)
    timeout_arguments = [] if fault == "timeout_body" else ["--request-timeout", "120"]
    code = main(
        ["--workspace", str(read_only_live.workspace), *timeout_arguments, "task", "list"],
        serve=lambda _: 99,
    )
    body = json.loads(capsys.readouterr().out)
    # A late answer asks once whether the Host is still up, and sends the work no second time.
    late = fault in {"timeout_body", "timeout_open", "timeout_frozen"}
    assert code == (5 if late else 4)
    expected_requests = [(OPERATIONS_PATH, 120.0)]
    if late:
        expected_requests.append((OPERATIONS_PATH, 3.0))  # only a passive, authenticated check
        expected_requests.append((CALL_PATH, 2.0))  # finish the invocation's span, never the work
    assert requests == expected_requests
    assert closed == [path for path, _ in expected_requests]
    assert connections.count(3.0) == int(fault.startswith("timeout"))
    assert body["failure_code"] == "local_client.connection_lost_task_may_still_run"
    assert body["outcome"] == ("NO_ANSWER" if late else "NO_HOST")
    assert body["transport_reason"] == (
        "HTTP_WAIT_EXPIRED" if fault.startswith("timeout") else "CONNECTION_INTERRUPTED"
    )
    assert body["request_timeout_seconds"] == 120
    assert body["operation_outcome"] == "UNKNOWN"
    assert body["next_requests"]["read"]["operation"] == body["operation"]  # the same read
    assert body["next_action"] == "SEND_THE_SAME_READ_AGAIN" and "Task" not in body["detail"]
    if fault == "timeout_frozen":
        assert "stuck" in body["detail"] and "restart it through its launcher" in body["detail"]
        assert "Host is running" not in body["detail"]
    from alphalattice.interface.local_application.cli_contract import client_failure

    # Answered, then lost while following: the read was answered, so its Task words stand.
    lost, read = "local_client.connection_lost_task_may_still_run", body["next_requests"]["read"]
    refusal, answered = client_failure(lost, read, TimeoutError(), 120.0, True)
    assert refusal.next_action == "RECONNECT_AND_INSPECT_SAME_TASK"
    assert "next_requests" not in answered
    # A lost member submit has no returned Task ID; its keyed route must name a usable recovery.
    member = {
        "operation": "AGENT_ANSWER_SUBMIT",
        "bundle_directory": "analyst-bundle",
        "agent_answer": {"findings": []},
        "committee_key": "0123456789abcdef0123456789abcdef",
    }
    retry, details = client_failure(lost, member, TimeoutError(), 120.0, False)
    assert retry.next_action == "RESEND_THE_SAME_KEYED_SUBMISSION"
    assert "same" in retry.detail.lower() and "key" in retry.detail.lower()
    assert details["operation_outcome"] == "UNKNOWN"
    assert member["committee_key"] not in json.dumps(details)
    checked, _ = client_failure(
        lost, member, TimeoutError(), 120.0, False, read_only_live.workspace
    )
    assert checked.next_action == retry.next_action and "serve --no-browser" not in checked.detail
    assert str(read_only_live.workspace.resolve()) in checked.detail
    already_answered, _ = client_failure(lost, member, TimeoutError(), 120.0, True)
    assert already_answered.next_action == "RECONNECT_AND_INSPECT_SAME_TASK"
    keyless, _ = client_failure(
        lost, {**member, "committee_key": None}, TimeoutError(), 120.0, False
    )
    assert keyless.next_action == "RECONNECT_AND_INSPECT_SAME_TASK"
    assert "private transport detail" not in json.dumps(body)
    assert read_only_live.session.task_control_registry.tasks() == tasks_before
    if fault == "timeout_gone":
        return
    from alphalattice.evidence.alternative_evidence.publication.artifacts import (
        AlternativeEvidenceArtifactStore,
    )
    from alphalattice.protocols.actor_execution.bundles import (
        BUNDLE_CATEGORY,
        AgentBundleRecord,
        bundle_directory_key,
        bundle_slot,
    )

    bundle = read_only_live.workspace / "analyst"
    bundle.mkdir()
    directory = bundle_directory_key(str(bundle.resolve()))
    slot = bundle_slot(directory)
    store = AlternativeEvidenceArtifactStore(read_only_live.workspace / "runtime" / "artifacts")
    store.publish(
        BUNDLE_CATEGORY,
        slot,
        AgentBundleRecord(
            role="ANALYST",
            bundle_directory=directory,
            submission={"operation": "EVIDENCE_ANALYSIS_SUBMIT"},
            files=("README.md",),
            record_hash=slot,
        ),
    )
    answer = bundle / "answer.json"
    answer.write_text(json.dumps(member["agent_answer"]), encoding="utf-8")
    code = main(
        [
            "--workspace",
            str(read_only_live.workspace),
            "bundle",
            "submit",
            "--dir",
            str(bundle),
            "--file",
            str(answer),
            "--key",
            member["committee_key"],
        ],
        serve=lambda _: 99,
    )
    output = capsys.readouterr().out
    result = json.loads(output)
    assert code == (5 if late else 4), result
    assert result["next_action"] == "RESEND_THE_SAME_KEYED_SUBMISSION"
    assert result["operation_outcome"] == "UNKNOWN" and member["committee_key"] not in output
    assert read_only_live.session.task_control_registry.tasks() == tasks_before


@pytest.mark.proves("local_application.a_commands_language_reaches_the_host")
@pytest.mark.parametrize(
    ("language_words", "encoding"),
    [
        pytest.param(["--lang=en"], "utf-16-le", id="english-preserves-caller-codec"),
        pytest.param(["--lang", "zh"], "utf-8", id="chinese-uses-utf8-pipe"),
    ],
)
def test_a_forwarded_pipe_uses_the_selected_language(
    language_words: list[str], encoding: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Host's captured stream bytes reach the caller through the thin CLI."""
    monkeypatch.setattr(thin_cli, "pipe_answer_encoding", lambda: "utf-8")
    record = {"workspace": str(tmp_path), "token": "fixture", "instance": "fixture"}
    replies: list[dict[str, object]] = []

    def dispatch(_argv: list[str]) -> int:
        cli_invocation.cli_print("answer")
        return 0

    def receive(_method: str, _path: str, *, body: bytes, headers: dict[str, str]) -> None:
        del headers
        request = json.loads(body)
        if encoding == "utf-16-le":
            assert request["streams"][0] == ["utf-16-le", "strict"]
        replies.append(cli_invocation.invoke(request, tmp_path, dispatch, lambda: tmp_path))

    exchange = SimpleNamespace(
        request=receive,
        getresponse=lambda: SimpleNamespace(
            status=200, read=lambda: json.dumps(replies[0]).encode()
        ),
        close=lambda: None,
    )
    monkeypatch.setattr(
        thin_cli,
        "connect_current_host",
        lambda _workspace, _timeout, *, mode: thin_cli.HostContact("SERVING", record, exchange),
    )
    with TextIOWrapper(BytesIO(), encoding="utf-16-le", errors="strict", newline="\n") as pipe:
        with redirect_stdout(pipe):
            code = thin_cli.invoke(["--workspace", str(tmp_path), *language_words, "task", "list"])
        assert code == 0
        assert pipe.buffer.getvalue().decode(encoding).splitlines() == ["answer"]


def _check_inflight_host_loss(tmp_path, monkeypatch, end, state, code):
    from alphalattice.interface.local_application import thin_cli
    from alphalattice.interface.local_application.cli_contract import client_failure
    from alphalattice.interface.local_application.failure_codes import LocalResearchClientError

    canonical = tmp_path / "host.ended"
    monkeypatch.setattr(thin_cli, "ended_path", lambda _path: canonical)
    receipt = canonical
    if end.startswith("old-"):
        from alphalattice.kernel.identity import blake3_filename

        old_workspace = Path(os.sep * 2 + "?" + os.sep + str(tmp_path.resolve()))
        name = blake3_filename(thin_cli.issued_workspace_key(old_workspace))
        receipt = LocalResearchConnection.path(tmp_path).with_name(f"{name}.ended")
        receipt.parent.mkdir(parents=True, exist_ok=True)
    connection = LocalResearchConnection(
        workspace=str(tmp_path),
        workspace_id="fixture",
        url="http://127.0.0.1:34100",
        instance="a" * 16,
        token="b" * 32,
    )
    monkeypatch.setattr(LocalResearchConnection, "read", lambda _path: connection)
    request = {"operation": "CANCEL", "task_id": str(uuid4())}
    reply = {"status": "CANCEL_REQUESTED", "task_id": request["task_id"]}

    class Exchange:
        def __init__(self, _host, _port, *, timeout):
            assert timeout == 2.0

        def request(self, *_args, **_kwargs):
            instance = "c" * 16 if end.startswith("replacement-") else connection.instance
            if end.endswith("abort"):
                header = "" if end == "unbound-abort" else f"Host instance: {instance}\n"
                trace = header + "Fatal Python error: Aborted\n"
                receipt.with_suffix(".abort").write_bytes(trace.encode())
            elif end.endswith("memory"):
                record = {"failure_code": "spawn.tree_memory_limit", "instance": instance}
                receipt.write_text(json.dumps(record), encoding="utf-8")

        def getresponse(self):
            return SimpleNamespace(
                status=200, getheader=lambda _name: None, read=lambda: json.dumps(reply).encode()
            )

        def close(self):
            pass

    def interrupted(_exchange):
        if end == "unrecorded":
            raise TimeoutError("fixture deadline")
        raise http.client.RemoteDisconnected("fixture Host ended")

    monkeypatch.setattr(http.client, "HTTPConnection", Exchange)
    local = LocalResearchClient(tmp_path, timeout=2.0)
    if end == "reply":
        assert local.request(request) == reply
        return
    monkeypatch.setattr(Exchange, "getresponse", interrupted)
    loss_codes = (
        r"^(?:local_client\.connection_lost_task_may_still_run|"
        r"spawn\.host_aborted|spawn\.tree_memory_limit)$"
    )
    with pytest.raises(LocalResearchClientError, match=loss_codes) as lost:
        local.request(request)
    record = {
        "workspace": connection.workspace,
        "instance": connection.instance,
        "token": connection.token,
    }
    with pytest.raises(thin_cli.DeliveryLost, match=loss_codes) as relayed:
        thin_cli.send(
            record, Exchange("127.0.0.1", 34100, timeout=2.0), ["task", "list"], tmp_path, tmp_path
        )
    assert (str(lost.value), str(relayed.value)) == (code, code)
    if end.startswith("old-"):
        expired, _, used = thin_cli.host_end_receipt(tmp_path, instance=connection.instance)
        assert expired == code
        assert used == receipt.with_suffix(".abort" if end.endswith("abort") else ".ended")
        assert not canonical.exists()
        assert thin_cli.host_end(tmp_path, instance="c" * 16) == (None, {})
    refusal, facts = client_failure(code, request, lost.value.__cause__, 2.0, False)
    assert facts.get("transport_state") == state
    assert facts["next_requests"]["read"] == {"operation": "STATUS", "task_id": request["task_id"]}
    if end == "unrecorded":
        assert facts["transport_reason"] == "HTTP_WAIT_EXPIRED"
        assert "deadline" in str(refusal.detail).lower()
    elif state == "AMBIGUOUS":
        assert "host_end_cause" not in facts
    else:
        assert facts["host_end_cause"] == code


def _check_loopback_body_deadline(monkeypatch):
    """Readability of another body chunk cannot restart the HTTP allowance."""
    import socket

    from alphalattice.interface.local_application import thin_cli

    tick = 10.0
    monkeypatch.setattr(thin_cli, "monotonic", lambda: tick)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        with thin_cli._DeadlineSocket(12.0) as client:
            client.connect(listener.getsockname())
            writer, _ = listener.accept()
            with writer, client.makefile("rb", buffering=0) as response:
                writer.sendall(b"ab")
                assert response.read(1) == b"a"
                tick = 12.0
                with pytest.raises(TimeoutError, match="Host exchange deadline"):
                    response.read(1)


def test_cli_refuses_timeout_values_outside_the_public_range(tmp_path, capsys, fake_host):
    "Invalid request timeouts are refused before constructing a Host client or sending work."
    from alphalattice.interface.local_application.cli import main

    for timeout in ("0", "-1", "nan", "inf", "601"):
        assert (
            main(
                ["--workspace", str(tmp_path), "--request-timeout", timeout, "task", "list"],
                serve=lambda _: 99,
            )
            == 1
        )
        assert (
            json.loads(capsys.readouterr().out)["failure_code"]
            == "local_client.request_timeout_outside_0_600"
        )
    assert fake_host.workspaces == []
    assert fake_host.sent == []
