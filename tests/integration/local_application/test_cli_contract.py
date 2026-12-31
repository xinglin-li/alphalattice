"""The CLI's one answer shape and its exit codes.

Every command prints one envelope and exits by its outcome: 0 OK, 1 INVALID_INPUT, 2 REFUSED,
3 PENDING, 4 NO_HOST. `--output` holds the owner's answer whatever its status, and no answer
carries exception text or a path.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from functools import partial
from io import BytesIO, TextIOWrapper
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final, Literal
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.project_layout import (
    command_prefix,
    question_homes,
)
from alphalattice.control.product_host.composition import committee
from alphalattice.control.product_host.composition.local_web_session import (
    LocalPortfolioWebSession,
)
from alphalattice.control.product_host.composition.workspace_activity import WorkspaceActivity
from alphalattice.control.product_host.research_authoring.comparison import POSITION_UNITS
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.interface.local_application import cli, client, native_setup
from alphalattice.interface.local_application.answers import answer_problem
from alphalattice.interface.local_application.cli import main
from alphalattice.interface.local_application.cli_contract import (
    ANSWER_LANGUAGE,
    DECLARATION_OPERATION_EXCEPTIONS,
    MAXIMUM_REQUEST_BODY_BYTES,
    client_refusal,
    command,
    command_table,
    entry,
    envelope,
    refusal_code,
    refusal_words,
)
from alphalattice.interface.local_application.cli_profile import first_line
from alphalattice.interface.local_application.failure_codes import FAILURE_DETAIL_WITHHELD
from alphalattice.interface.local_application.labels import label
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchRequestDocument,
)
from alphalattice.interface.local_application.request_offers import join, shell
from alphalattice.kernel.door import (
    Decisions,
    Door,
    DoorRefusal,
    FamilyRoute,
    answer_bytes,
    request_bytes,
)
from alphalattice.kernel.door import port as door_port
from devtools.architecture.answer_continuations import request_line
from devtools.evaluation.forms import Scenario
from tests._support.history_fixtures import recording_history as recording_history
from tests._support.identity_fixtures import fixture_digest
from tests.portfolio_strategy_lab.cli_support import (
    _agent_project,
    _cli,
    _inprocess_cli,
    _session_cli,
)
from tests.portfolio_strategy_lab.host_requests import _json
from tests.structural.refusal_support import rerun_refusal_codes

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/run_alphalattice.py"

ENVELOPE = {
    "schema_version",
    "operation",
    "outcome",
    "status",
    "data",
    "failure_code",
    "detail",
    "next_requests",
    "timing",
}


def _powershell_parse(lines: list[str]) -> list[dict[str, Any]]:
    # Pass the offered lines as data. The real parser inspects them without executing them.
    parsed = spawn.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            """
            $ErrorActionPreference = 'Stop'
            [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
            $wordAst = [System.Management.Automation.Language.StringConstantExpressionAst]
            $lines = ConvertFrom-Json ([Console]::In.ReadToEnd())
            foreach ($line in $lines) {
                $errors = $null
                $ast = [System.Management.Automation.Language.Parser]::ParseInput(
                    $line, [ref]$null, [ref]$errors
                )
                $elements = @()
                if (!$errors) {
                    # The program's own call stands last, in the block that scopes its binder.
                    $command = $ast.FindAll({
                        param($node)
                        $node -is [System.Management.Automation.Language.CommandAst]
                    }, $true) | Select-Object -Last 1
                    if ($command) {
                        $elements = @($command.CommandElements | ForEach-Object {
                            if ($_ -is $wordAst) {
                                $_.Value
                            } else {
                                $_.Extent.Text
                            }
                        })
                    }
                }
                @{ errors = @($errors | ForEach-Object { $_.ErrorId }); argv = $elements } |
                    ConvertTo-Json -Compress
            }
            """,
        ],
        input=json.dumps(lines),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return [json.loads(line) for line in parsed.stdout.splitlines()]


def _assert_registered_commands_parse_in_powershell(monkeypatch: pytest.MonkeyPatch) -> None:
    """Read actual schema and refusal output in the shell that will read the command."""
    from alphalattice.capabilities.domain_contracts.project_layout import runtime_json
    from alphalattice.control.product_host.composition.plain_refusals import explain

    monkeypatch.setenv("ALPHALATTICE_SHELL", "powershell")
    registered = command_table()
    names = set(registered["commands"]) | {" ".join(words) for words in cli.CLIENT_COMMANDS}
    alternatives = "|".join(re.escape(name) for name in sorted(names, key=lambda n: (-len(n), n)))
    head = re.compile(rf"(?<![\w.-])(?:alphalattice\s+)?(?:{alternatives})(?![\w.-])")
    inline = re.compile(r"\x60([^\x60\n]+)\x60")
    bare_operands = re.compile(
        r"""(?:\s+(?:<[^<>\n]+>|'[^'\n]*'|"[^"\n]*"|--[\w-]+(?:=[^\s,;)]+)?))*"""
    )
    template_command = re.compile(r"alphalattice\s+.+?(?=,\s+or\b|$)")

    def words(value: Any) -> Iterator[str]:
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for field in value.values():
                yield from words(field)
        elif isinstance(value, list):
            for item in value:
                yield from words(item)

    def refusal_commands(text: str) -> Iterator[str]:
        yield from (span for span in inline.findall(text) if head.match(span))
        bare = inline.sub("", text)
        for match in head.finditer(bare):
            operands = bare_operands.match(bare, match.end())
            assert operands is not None
            yield bare[match.start() : operands.end()]

    def schema_commands(answer: dict[str, Any]) -> Iterator[str]:
        if "command" in answer:
            yield answer["command"]
        for line in answer.get("template", "").splitlines():
            if line.startswith("# "):
                yield from template_command.findall(line)
        yield from refusal_commands(answer.get("written_by", ""))
        for branch in answer.get("oneOf", ()):
            yield from schema_commands(branch)

    refusal_codes = runtime_json("config/registries/refusals.json")["entries"]
    task = str(uuid4())
    rows = {
        (f"refusal:{code}", line)
        for code in refusal_codes
        for variant in (code, f"{code}:recorded-subject")
        for text in words(explain(variant, task_id=task))
        for line in refusal_commands(text)
    }
    rows |= {
        (f"schema:{operation}", line)
        for operation in registered["fields"]
        for line in schema_commands(cli.schema(operation))
    }
    rows |= {
        (f"schema:{name}", line)
        for name in registered["commands"]
        if len(registered["commands"][name]) > 1
        for line in schema_commands(cli.command_schema(name))
    }
    assert any(label == "refusal:goal.goal_id_required" and "<id>" in line for label, line in rows)
    assert sum(label == "schema:GOAL_SHOW" for label, _ in rows) == 1
    ordered = sorted(rows)
    parsed = _powershell_parse([line for _, line in ordered])
    failures = {
        (label, line): result
        for (label, line), result in zip(ordered, parsed, strict=True)
        if result["errors"] or not result["argv"]
    }
    assert failures == {}


def _assert_offered_commands_parse_as_printed(
    quoting: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each printed form parses and preserves the field or choice as a single argument."""
    program = "C:/My Tools/alphalattice.exe"
    question = 'May I use the person\u2019s "exact words"?'
    cases: dict[str, tuple[dict[str, object], list[str]]] = {
        "complete": (
            {"operation": "STATUS", "task_id": "a task"},
            ["task", "show", "a task"],
        ),
        "named": (
            {"operation": "EXPERIMENT_PORTFOLIO_DRAFT", "task_id": "study", "candidate_id": None},
            ["book", "draft", "--task", "study", "--candidate", "<candidate_id>"],
        ),
        "nested": (
            {
                "operation": "EXPERIMENT_CURATE",
                "task_id": "study",
                "experiment_curation": {
                    "expected_receipt_hash": "receipt",
                    "limitations_acknowledged": True,
                },
            },
            [
                "curation",
                "submit",
                "study",
                "--file",
                '<experiment_curation: {"expected_receipt_hash":"receipt",'
                '"limitations_acknowledged":true} with choices>',
            ],
        ),
        "person_confirmation": (
            {
                "operation": "ANALYST_READS_SET",
                "analyst_reads_bundles": 1,
                "analyst_reads_mode": "SUBAGENTS",
                "person_confirmation": {
                    "question": question,
                    "question_code": "research.analyst_reads",
                    "question_id": "question-1",
                    "words": None,
                },
            },
            [
                "analyst-reads",
                "set",
                "--bundles",
                "1",
                "--mode",
                "SUBAGENTS",
                "--person-said",
                "<person_confirmation: their words>",
                "--asked",
                question,
                "--question-code",
                "research.analyst_reads",
                "--question-id",
                "question-1",
            ],
        ),
    }
    lines = [command(request, prefix=(program,), quoting=quoting) for request, _ in cases.values()]
    assert all(isinstance(line, str) for line in lines), lines
    expected = {name: [program, *arguments] for name, (_, arguments) in cases.items()}

    task = str(uuid4())
    opened = {"update_task_id": task, "session": ["claude-code", str(uuid4())]}
    floor = committee.Floor(uuid4(), "a" * 64, opened, [], frozenset())
    monkeypatch.setenv("ALPHALATTICE_SHELL", quoting)
    monkeypatch.setattr(committee, "bundle_route_command", lambda: (program,))
    route = " ".join(committee.pm_route(floor))
    for action, operands in (
        ("submit", ["--file", "<message.yaml>"]),
        ("wait", ["--seen", "<seen>", "--max-wait", "540"]),
    ):
        found = re.search(rf"`([^`]+ committee {action} [^`]+)`", route)
        assert found is not None, route
        lines.append(found[1])
        expected[f"pm_{action}"] = [
            program,
            "committee",
            action,
            "--update",
            task,
            "--role",
            "PM",
            "--key",
            floor.key("PM"),
            *operands,
        ]
    if quoting == "powershell":
        results = _powershell_parse([str(line) for line in lines])
        for line, read in zip(lines, results, strict=True):
            if str(line).startswith("& { $PSNativeCommandArgumentPassing"):
                # Each word still wears the quotes its program's own runtime takes off.
                read["argv"] = [
                    word[1:-1].replace('""', '"') if word[:1] == '"' == word[-1:] else word
                    for word in read["argv"]
                ]
    else:
        results = []
        for line in lines:
            lexer = shlex.shlex(str(line), posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            results.append({"errors": [], "argv": list(lexer)})
    assert dict(zip(expected, results, strict=True)) == {
        name: {"errors": [], "argv": arguments} for name, arguments in expected.items()
    }


def test_a_question_code_is_optional_and_cannot_expand_a_relayed_decision() -> None:
    """Uncoded replies keep their own question; a coded one carries its registered words and
    binds the catalog's permitted operations."""
    from alphalattice.interface.local_application.goals import relayed_decision
    from alphalattice.interface.local_application.portfolio_research import (
        PersonConfirmation,
        decision_hash,
    )

    request = {"operation": "EVIDENCE_CONSENT_SET", "evidence_documents_per_issuer": 3}
    legacy = PersonConfirmation(
        question="Allow?", words="Yes.", decision_hash=decision_hash(request)
    )
    assert legacy.model_dump().get("question_code", "absent") is None
    assert relayed_decision(request, legacy) == legacy.decision_hash
    from alphalattice.interface.local_application.goals import DAILY_NETWORK_ASK

    # Beside a code, other words are what the agent showed: the decision stands, and the Host
    # records them beside the registered words.
    shown = legacy.model_copy(update={"question_code": "network.daily_updates"})
    assert relayed_decision(request, shown) == legacy.decision_hash
    coded = legacy.model_copy(
        update={"question_code": "network.daily_updates", "question": DAILY_NETWORK_ASK}
    )
    assert relayed_decision(request, coded) == legacy.decision_hash
    wider = {**request, "evidence_documents_per_issuer": 10}
    with pytest.raises(ValueError, match=r"person_confirmation\.beyond_its_question"):
        relayed_decision(wider, coded.model_copy(update={"decision_hash": decision_hash(wider)}))
    for code, failure in (
        ("unknown", "question_unknown"),
        ("network.workspace_access", "question_mismatch"),
    ):
        with pytest.raises(ValueError, match=r"person_confirmation\." + failure):
            relayed_decision(request, legacy.model_copy(update={"question_code": code}))


_INTERNAL_CODE = re.compile(
    r"\b(?:V\d{2,3}|U\d{1,3}|(?:ID|OW|OP|PA|DA|EV|TE|PR|SC|LY|TY|ST|GY|WK|GR|AS|AX|NM|RR|FU|LS)"
    r"\d{1,3}|CLI-\d+)\b|\bGate [A-Z]\b|\bStage \d\b|\bPolicy [A-Z]\b"
    r"|\((?:[A-Z]{1,4}\d{0,3}[a-z]?)(?:, ?[A-Z]{1,4}\d{0,3}[a-z]?)*\)"
)

_PRODUCT_WORDS = frozenset({"(CLI)", "(CPU)", "(CRO)", "(ISO)", "(PM)", "(UTC)"})


@pytest.mark.parametrize(
    "failure", ["task_control.queue_full", "TASK_STAGE_RAISED:private-content"]
)
def test_problem_report_projects_real_activity_without_private_values(
    recording_history, tmp_path, monkeypatch, capsys, request, failure
) -> None:
    """A local report keeps replay facts and excludes private ledger and doctor values."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    activity = WorkspaceActivity(
        workspace=workspace,
        workspace_id=recording_history,
        gate=WorkspaceMutationGate(),
        instance="problem-report",
    )
    request.addfinalizer(activity.close)

    def local_client(path: Path, *, timeout: float) -> SimpleNamespace:
        assert path == workspace and timeout > 0
        return SimpleNamespace(activity_recent=activity.recent)

    monkeypatch.setattr(native_setup, "LocalResearchClient", local_client)
    private = [str(workspace), "private-holdings", "private-content"]
    private += [str(uuid4()), "987654.321"]
    operation = PortfolioResearchRequestDocument(operation="PLAN", spec={}).to_operation_request()
    span = activity.entered(operation, caller="EXTERNAL_AUTOMATION")
    assert span is not None
    answer = dict(status="REFUSED", failure_code=failure, next_action="READ_TASK")
    answer.update(task_id=private[3], holdings=private[1], figure=float(private[4]))
    answer.update(file_contents=private[2], conversation=private[2], workspace=private[0])
    answer["next_requests"] = {"retry": {"operation": "WORKSPACE_SHOW", "file": private[0]}}
    activity.returned(span, answer)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CODEX_THREAD_ID", "test-report-session")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    readiness = dict(key="disk", present=False, who_decides="PERSON")
    doctor = readiness | dict(facts={"path": private[0]}, how_to_fill=private[2])
    monkeypatch.setattr(native_setup, "host_readiness", lambda *_: [doctor])
    probe = dict(present=True, version="1.2.3", command=private)
    monkeypatch.setattr(native_setup, "command_readiness", lambda *args, **kwargs: probe)
    details = []
    for language in ("en", "zh"):
        saved = tmp_path / f"report-{language}.json"
        args = ["--lang", language, "problem", "report", "--output", str(saved)]
        sentence = "Report the WORKSPACE_SHOW problem to the developers."
        args += ["--sentence", sentence, "--expected-route", "WORKSPACE_SHOW"]
        code, shown, _ = _inprocess_cli(workspace, *args, capsys=capsys)
        expected = (0, "PROBLEM_REPORT", "PROBLEM_REPORT")
        assert (code, shown["operation"], shown["status"]) == expected
        report = json.loads(saved.read_text("utf-8"))
        assert not any(json.dumps(value)[1:-1] in json.dumps(report) for value in private)
        assert report["doctor"]["items"] == [readiness]
        assert report["host"]["kind"] == "codex" and report["host"]["version"] == "1.2.3"
        recent = report["operations"][0]
        fields = ("operation", "status", "failure_code", "next_action")
        expected = ("PLAN", "REFUSED", failure.partition(":")[0], "READ_TASK")
        assert tuple(recent[key] for key in fields) == expected
        assert recent["offered_requests"] == ["retry"] and recent["offers_recorded"] is True
        assert "task_id" in recent["identifier_kinds"]
        assert Scenario.from_dict(report["scenario"]).expected_route == (("WORKSPACE_SHOW",),)
        url = urlparse(report["issue_url"])
        assert (url.netloc, url.path) == ("github.com", "/xinglin-li/alphalattice/issues/new")
        query = parse_qs(url.query)
        assert query["labels"] == ["bug"] and "issue_url" not in json.loads(query["report"][0])
        assert json.loads(query["report"][0]) == {
            key: value for key, value in report.items() if key != "issue_url"
        }
        details.append(shown["detail"])
    assert details[0] == refusal_words("local_client.problem_report_ready")["detail"]
    assert details[1] != details[0] and re.search(r"[\u4e00-\u9fff]", details[1])


@pytest.mark.parametrize(
    "option, value, key",
    [
        ("--sentence", "private conversation", "local_client.report_sentence_not_admitted"),
        ("--expected-route", "private-operation", "local_client.report_route_not_admitted"),
    ],
)
def test_problem_report_refuses_unstructured_text_before_collecting(
    tmp_path, monkeypatch, capsys, option, value, key
):
    """Unsafe report inputs refuse by their door key before any readiness or activity collection."""

    monkeypatch.setattr(native_setup, "host_readiness", lambda *_: pytest.fail("readiness"))
    for language in ("en", "zh"):
        args = ["--lang", language, "problem", "report", "--output"]
        args += [str(tmp_path / "report.json"), option, value]
        code, shown, _ = _inprocess_cli(tmp_path, *args, capsys=capsys)
        assert (code, shown["failure_code"]) == (1, key)
        assert shown["next_action"] == refusal_words(key)["next_action"]
        assert shown["detail"] and not (tmp_path / "report.json").exists()
        if language == "zh":
            assert re.search(r"[\u4e00-\u9fff]", shown["detail"])


def test_serve_forwards_its_own_options_to_the_launcher(tmp_path: Path) -> None:
    """The serve options reach the launcher; the official source is the workspace's consent."""
    from alphalattice.interface.local_application.cli import main

    launches: list[list[str]] = []

    def launch(arguments: list[str]) -> int:
        launches.append(arguments)
        return 0

    command = ["--workspace", str(tmp_path), "serve", "--no-browser", "--stop-on-stdin"]
    assert main(command, serve=launch) == 0
    assert launches == [
        [
            "--workspace",
            str(tmp_path),
            "--port",
            "0",
            "--no-browser",
            "--stop-on-stdin",
            "--lang",
            "en",
        ]
    ]


def _assert_workspace_absence_boundary(
    tmp_path: Path,
    capsys: Any,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    line: tuple[str, ...],
    failure: str | None,
) -> None:
    """Read-only commands stop before Host discovery and the workspace creators keep their input."""
    from contextlib import nullcontext

    from alphalattice.interface.local_application import host_lookup, mcp_stdio, thin_cli

    workspace = tmp_path / "new workspace"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        host_lookup,
        "serving_workspaces",
        lambda _project, **_options: {"status": "CHECKED", "workspaces": []},
    )
    selected: list[Path] = []

    def dispatch(args: Any, **_options: Any) -> int:
        selected.append(args.workspace)
        if failure is not None:
            raise client.LocalResearchClientError(failure)
        return 0

    def launch(arguments: list[str]) -> int:
        selected.append(Path(arguments[arguments.index("--workspace") + 1]))
        return 0

    if case == "fast":

        def no_host(*_args: Any, **_options: Any) -> Any:
            pytest.fail("The thin client looked up a Host for an absent workspace.")

        monkeypatch.setattr(thin_cli, "connect_current_host", no_host)
        command_line = ["--workspace", str(workspace), *line]
        assert thin_cli.invoke(command_line) is None
        assert not workspace.exists()
        return
    if case == "mcp-serve":
        assert mcp_stdio.serve_target({"workspace": str(workspace)}, cwd=tmp_path)[0] == workspace
        assert not workspace.exists()
        return
    if case == "mcp":
        document = mcp_stdio.tool_request(
            "wait_task", {"task_id": str(uuid4()), "deadline_seconds": 30}
        )
        reply = mcp_stdio._request(workspace, lambda _workspace: nullcontext(), document)
        assert reply.answer["failure_code"] == failure
        assert str(workspace) in reply.answer["detail"] and not workspace.exists()
        return
    if case == "existing":
        workspace.mkdir()
    if case == "unreadable":
        stat = Path.stat

        def unreadable(path: Path, *args: Any, **kwargs: Any) -> Any:
            if path == workspace:
                raise PermissionError("workspace is unreadable")
            return stat(path, *args, **kwargs)

        monkeypatch.setattr(Path, "stat", unreadable)
    monkeypatch.setattr(client, "run", dispatch)
    code = cli.main(["--workspace", str(workspace), *line], serve=launch)
    if failure is None:
        assert code == 0 and selected == [workspace] and not workspace.exists()
        return
    answer = json.loads(capsys.readouterr().out)
    assert answer["failure_code"] == failure, answer
    if failure == "local_client.workspace_absent":
        assert selected == [] and not workspace.exists()
    else:
        assert selected == [workspace]


def test_storage_cap_is_one_operator_setting_through_the_real_cli(
    live: LocalPortfolioWebSession,
) -> None:
    """changing execution capacity preserves the workspace's sealed manifest and Tasks."""
    before = live.workspace_manifest.model_dump_json()
    tasks = _json(live, "/api/tasks")["tasks"]
    code, shown, _ = _cli(live.workspace, "storage", "cap")
    assert (code, shown["status"]) == (0, "AVAILABLE")
    assert shown["data"]["capacity"]["setting"]["cap_bytes"] == "auto"
    for cap in (13 * 1024**3, 20 * 1024**3):
        code, changed, _ = _cli(live.workspace, "storage", "set", "--cap-bytes", str(cap))
        assert (code, changed["status"]) == (0, "CONFIGURED")
        setting = changed["data"]["capacity"]["setting"]
        assert setting["cap_bytes"] == cap and setting["chosen_by"] == "EXTERNAL_AUTOMATION"
        assert _json(live, "/api/workspace/storage/cap")["capacity"]["cap_bytes"] == cap
    for invalid in ("0", "1.5", "unknown"):
        code, refusal, _ = _cli(live.workspace, "storage", "set", "--cap-bytes", invalid)
        assert (code, refusal["failure_code"]) == (2, "storage.cap_setting_invalid")
        assert "positive whole" in refusal["detail"]
        assert _json(live, "/api/workspace/storage/cap")["capacity"]["cap_bytes"] == 20 * 1024**3
    code, reset, _ = _cli(live.workspace, "storage", "set", "--cap-bytes", "auto")
    assert (code, reset["status"]) == (0, "CONFIGURED")
    assert reset["data"]["capacity"]["setting"]["cap_bytes"] == "auto"
    assert live.workspace_manifest.model_dump_json() == before
    assert _json(live, "/api/tasks")["tasks"] == tasks


def test_the_tasks_that_run_at_once_are_set_beside_the_waiting_places(live) -> None:
    """requirement: `cpu-budget set --running` sets how many Tasks run at once, keeping the
    waiting places, and a count past eight is refused by name."""
    assert _cli(live.workspace, "cpu-budget", "set", "--queue", "3")[0] == 0
    code, running, _ = _cli(live.workspace, "cpu-budget", "set", "--running", "2")
    queue = running["data"]["task_queue"]
    assert code == 0 and (queue["running_places"], queue["places"]) == (2, 3), running
    code, refused, _ = _cli(live.workspace, "cpu-budget", "set", "--running", "9")
    assert code == 2 and "task_control.tasks_running_invalid" in json.dumps(refused)


@pytest.mark.proves("local_application.an_agent_statement_is_answered_through_the_cli")
def test_an_agent_statement_is_answered_through_the_cli(
    read_only_live: LocalPortfolioWebSession, capsys: pytest.CaptureFixture[str]
) -> None:
    """`data ask` and `experience sql` answer one SELECT over the registered views alike through the
    real CLI entry, `data show` lists them, and the log's workspace table, whose folder only the
    Host holds, is refused by name."""
    workspace = read_only_live.workspace
    ask = partial(_inprocess_cli, workspace, capsys=capsys)
    statement = "SELECT count(*) AS trials FROM experience"
    for asked in (("experience", "sql", "--statement"), ("data", "ask")):
        code, body, _ = ask(*asked, statement)
        assert (code, body["outcome"]) == (0, "OK"), body
        read = {key: body["data"][key] for key in ("columns", "rows", "truncated", "notes")}
        assert read == {"columns": ["trials"], "rows": [[0]], "truncated": False, "notes": []}
        assert "types" not in body["data"], "a script alone is told them"
        code, body, _ = ask(*asked, "SELECT folder FROM log.workspace")
        assert body["failure_code"] == "experience.sql_off_the_surface", body
        assert body["data"]["statement_error"] in body["detail"], "what to change is read first"
        assert str(workspace.parent.resolve()).lower() not in json.dumps(body["data"]).lower()
    code, body, _ = ask("data", "show")
    assert (code, body["outcome"], body["operation"]) == (0, "OK", "DATA_SHOW"), body
    assert set(body["data"]["market"]) == {
        "price",
        "company",
        "member",
        "filing",
        "figure",
        "factor",
    }


def test_every_answer_is_one_envelope_and_exits_by_its_outcome(
    read_only_live: LocalPortfolioWebSession,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI and Host metadata preserve legacy envelopes, fields and exit codes."""
    cutoff = "2026-12-18T00:00:00+00:00"
    for known_at, expected in ((cutoff, (0, "OK")), ("2026-12-18", (2, "REFUSED"))):
        code, recalled, _ = _inprocess_cli(
            read_only_live.workspace,
            "experience",
            "recall",
            "--query",
            "Positions for 2026-12-18",
            "--known-at",
            known_at,
            capsys=capsys,
        )
        assert (code, recalled["outcome"]) == expected, recalled
        if code:
            assert recalled["failure_code"] == "local_client.request_invalid"
            [problem] = recalled["data"]["error_info"]["field_violations"]
            assert problem["field"] == ["experience_known_at"]
            assert cutoff in recalled["detail"]
            assert cutoff in recalled["error_info"]["message"]
    from alphalattice.interface.local_application.cli_contract import join, shell

    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")  # shlex replays POSIX commands.
    path = r"project\workspace"
    assert shlex.split(join(["tool", path], shell())) == ["tool", path]
    live = read_only_live
    code, body, _ = _inprocess_cli(live.workspace, "task", "list", capsys=capsys)
    assert (code, body["outcome"]) == (0, "OK")
    assert body.keys() >= ENVELOPE and body["schema_version"] == 1
    assert body["operation"] == "TASKS" and isinstance(body["data"]["tasks"], list)

    saved = tmp_path / "refusal.json"
    # One answer through the real script: its process exits by the outcome and its stdout names the
    # workspace it answered for; every other answer reads the same CLI entry in process.
    code, body, stdout = _cli(live.workspace, "task", "show", str(uuid4()), "--output", str(saved))
    assert (code, body["outcome"], body["failure_code"]) == (
        2,
        "REFUSED",
        "task_control.task_not_found",
    )
    assert body["detail"] and body["next_requests"]
    info = body["error_info"]
    assert (info["category"], info["reason"], info["domain"]) == (
        "NOT_FOUND",
        "task_control.task_not_found",
        "task_control",
    )
    assert info == body["data"]["error_info"] and info["message_id"] and info["message"]
    # The refusal is the owner's answer and is saved like any other.
    assert json.loads(saved.read_text("utf-8"))["failure_code"] == "task_control.task_not_found"
    # A path check on raw stdout only passed on Windows, where JSON escapes the backslashes.
    assert json.loads(stdout.strip().splitlines()[-1])["context"]["workspace"] == str(
        live.workspace.resolve()
    )

    code, body, _ = _inprocess_cli(live.workspace, "frobnicate", capsys=capsys)
    assert (code, body["outcome"], body["failure_code"]) == (
        1,
        "INVALID_INPUT",
        "local_client.usage_invalid",
    )
    assert not body["next_requests"]
    help_line = shlex.split(body["next_commands"]["help"])
    with pytest.raises(SystemExit, match=r"^0$"):
        main(help_line[1:], serve=lambda _: 99)
    code, body, _ = _inprocess_cli(live.workspace, "task", "list", "--hepl", capsys=capsys)
    assert (code, body["outcome"]) == (1, "INVALID_INPUT") and not body["next_requests"]
    for value in ("-", "@-"):
        code, body, _ = _inprocess_cli(
            live.workspace, "goal", "open", f"--flie={value}", capsys=capsys
        )
        assert (code, body["outcome"]) == (1, "INVALID_INPUT") and not body["next_requests"]
    for line in (
        ("tas", "list"),
        ("task", "lsit"),
    ):
        code, refusal, _ = _inprocess_cli(live.workspace, *line, capsys=capsys)
        assert code == 1 and refusal["usage_error"]["repair"]
        retried, accepted, _ = _inprocess_cli(
            live.workspace, *shlex.split(refusal["next_commands"]["correct"])[1:], capsys=capsys
        )
        assert (retried, accepted["operation"], accepted["outcome"]) == (0, "TASKS", "OK")
        correction = refusal["next_requests"]["correct"]
        assert correction == {"operation": "TASKS"}
        code, accepted, _ = _inprocess_cli(
            live.workspace, *request_line(correction, tmp_path / "tasks.json"), capsys=capsys
        )
        assert (code, accepted["operation"], accepted["outcome"]) == (0, "TASKS", "OK")
    saved = tmp_path / "goal.json"
    saved.write_text("{", encoding="utf-8")
    code, body, _ = _inprocess_cli(
        live.workspace, "goal", "open", "--flie", str(saved), capsys=capsys
    )
    assert (code, body["outcome"]) == (1, "INVALID_INPUT") and not body["next_requests"]


@pytest.mark.parametrize(
    ("operation", "missing"),
    [
        (op, missing)
        for op in (
            "DATA_UPDATE_RUN",
            "RESEARCH_UPDATE_RUN",
            "COMMITTEE_READ",
            "TASK_RECOVERY",
            "RECOVER",
            "RESEARCH_UPDATE_PLAN",
        )
        for missing in (False, True)
        # Unnamed, a plan continues the strategy that runs forward: no selector is missing.
        if not (op == "RESEARCH_UPDATE_PLAN" and missing)
    ]
    + [("COMMITTEE_SUBMIT", False), ("STATUS", False)],
    ids=lambda value: value if isinstance(value, str) else ("missing" if value else "invalid"),
)
def test_a_missing_or_invalid_selector_offers_an_admitted_discovery_read(
    read_only_live, tmp_path, operation, missing, monkeypatch
) -> None:
    """A request's field refusal names its rule and offers a read without choosing another plan."""
    if operation == "STATUS":
        monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
        task_id = str(uuid4())
        code, refusal, _ = _cli(
            read_only_live.workspace, "task", "show", task_id, "--wait-seconds", "3600"
        )
        assert (code, refusal["failure_code"]) == (2, "local_client.request_invalid")
        assert "--max-wait" in (refusal.get("detail") or "")
        follow = shlex.split(refusal["next_commands"]["wait"])
        assert follow[-4:] == ["task", "show", task_id, "--wait"]
        assert "--data-root" not in follow
        return

    saved = tmp_path / "request.json"
    request = {"operation": operation}
    field = {
        "COMMITTEE_SUBMIT": "committee_role",
        "RESEARCH_UPDATE_PLAN": "strategy_package_id",
        "TASK_RECOVERY": "task_id",
        "RECOVER": "task_id",
        "COMMITTEE_READ": "update_task_id",
    }.get(operation, "update_plan_hash")
    if operation == "COMMITTEE_SUBMIT":
        request.update(
            update_task_id=str(uuid4()),
            committee_role="UNKNOWN",
            committee_message={"kind": "STANCE", "text": "Support."},
        )
    if field.endswith("task_id") and not missing:
        request[field] = "?"
    if field == "strategy_package_id" and not missing:
        request[field] = "NOT_AN_INSTALLED_PACKAGE"
    line = request_line(request, saved)
    code, refusal, _ = _cli(read_only_live.workspace, *line)
    if refusal["failure_code"] == "local_client.usage_invalid":
        assert (code, refusal["outcome"]) == (1, "INVALID_INPUT")
        assert field not in request or operation == "COMMITTEE_SUBMIT"
        assert refusal["card"]["command"] == " ".join(line[:2])
        assert field in refusal["card"].get("needs", {}) or field in refusal["card"].get(
            "fields", {}
        )
        return
    assert (code, refusal["outcome"]) == (2, "REFUSED")
    assert [field] in refusal["data"]["fields"]
    assert field in refusal["data"]["reasons"] and refusal["detail"]
    schema_line = refusal["data"]["schema_command"]
    assert schema_line == [*command_prefix(), "schema", "show", operation]
    assert refusal["next_requests"]["schema"] == {
        "operation": "OPERATION_LIST",
        "schema_operation": operation,
    }
    code, form, _ = _cli(read_only_live.workspace, "schema", "show", operation)
    assert code == 0 and field in form["data"]["properties"]
    _, chinese, _ = _cli(read_only_live.workspace, "--lang", "zh", *line)
    assert chinese["detail"] != refusal_words("local_client.request_invalid")["detail"]
    assert any("一" <= char <= "鿿" for char in chinese["detail"])
    offer = refusal["next_requests"]["valid_values"]
    assert offer == (
        {"operation": "OPERATION_LIST", "schema_operation": operation}
        if operation == "COMMITTEE_SUBMIT"
        else {"operation": "WORKSPACE_SHOW"}
        if field == "strategy_package_id"
        else {"operation": "TASKS"}
        if field.endswith("task_id")
        else {"operation": "ACTIVITY_LIST", "limit": 200}
    )
    code, accepted, _ = _cli(
        read_only_live.workspace, *request_line(offer, tmp_path / "discovery.json")
    )
    expected = "SCHEMA" if offer["operation"] == "OPERATION_LIST" else offer["operation"]
    assert (code, accepted["outcome"], accepted["operation"]) == (0, "OK", expected)
    if field == "strategy_package_id":
        package = accepted["data"]["installed_strategies"][0]["strategy_id"]
        code, controls, _ = _cli(
            read_only_live.workspace, "strategy-book", "controls", "--package", package
        )
        assert (code, controls["data"]["strategy_package_id"]) == (0, package)


def test_no_answer_carries_a_failure_field_that_is_not_a_code(
    live: LocalPortfolioWebSession, monkeypatch: Any
) -> None:
    operations = live.operations
    assert operations is not None
    monkeypatch.setattr(
        type(operations),
        "_execute",
        lambda _self, request, **kwargs: {
            "status": "REFUSED",
            "failure_code": "not a code: C:/secret/spec.yaml",
            "sections": [{"failure_code": "TASK_EXECUTION_INTERRUPTED"}],
        },
    )
    body = _json(live, "/api/plan", method="POST", payload={"spec": {}})
    assert body["failure_code"] == FAILURE_DETAIL_WITHHELD
    # An owner's own code, an enum name included, passes unchanged.
    assert body["sections"] == [{"failure_code": "TASK_EXECUTION_INTERRUPTED"}]
    assert "secret" not in json.dumps(body)


def test_every_answer_counts_the_agent_sessions_launches_help_included(tmp_path: Path) -> None:
    """requirement: an agent reported 35 launches against a budget of 40 after 41,
    its help launches miscounted; every answer carries `session_launches`, the session's
    launches with help counted, and an answer outside an agent session carries none."""

    session = f"v364-{uuid4()}"
    environment = {**os.environ, "CODEX_THREAD_ID": session, "CLAUDE_CODE_SESSION_ID": ""}
    empty = tmp_path / "no-host"
    (empty / "runtime").mkdir(parents=True)
    asked = ("--request-timeout", "700", "task", "list")

    def launch(*arguments: str, env: dict[str, str] = environment) -> dict[str, Any]:
        result = spawn.run(
            [sys.executable, str(SCRIPT), "--workspace", str(empty), *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
            env=env,
        )
        lines = result.stdout.strip().splitlines()
        return json.loads(lines[-1]) if lines and lines[-1].startswith("{") else {}

    try:
        assert launch(*asked)["session_launches"] == 1
        assert launch(*asked)["session_launches"] == 2
        launch("task", "list", "--help")
        assert launch(*asked)["session_launches"] == 4
        outside = {
            key: value
            for key, value in environment.items()
            if key not in {"CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID"}
        }
        assert "session_launches" not in launch(*asked, env=outside)
    finally:
        count = (
            Path(tempfile.gettempdir()) / "alphalattice-cli-launches" / f"codex--{session}.count"
        )
        count.unlink(missing_ok=True)


def test_one_reader_names_the_session_a_request_and_its_launches_count_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One session reader assigns both requests and their counted launches to the same
    unambiguous session; a trace in the environment is sent only as one ASCII line."""

    from alphalattice.interface.local_application import cli_contract

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    claude = {"CLAUDE_CODE_SESSION_ID": "claude-1"}
    codex = {"CODEX_THREAD_ID": "codex-1"}
    both = {**claude, **codex}
    assert cli_contract.agent_session(both) is None
    assert cli_contract.agent_provenance_headers(both) == {}
    traced = {"TRACEPARENT": "00-1-2-01", "BAGGAGE": "a=1\r\nX-Injected: 1"}  # one line only
    assert cli_contract.agent_provenance_headers(traced) == {"traceparent": "00-1-2-01"}
    assert cli_contract.agent_provenance_headers({"BAGGAGE": "a=é"}) == {}  # ASCII only
    launches = [cli_contract.count_launch(env) for env in (claude, both, claude, codex)]
    assert launches == [1, None, 2, 1]
    assert cli_contract.agent_session(claude) == ("claude-code", "claude-1")
    assert cli_contract.agent_session({**codex, "CLAUDE_CODE_SESSION_ID": " "}) == (
        "codex",
        "codex-1",
    )


@pytest.mark.parametrize("case", ["empty", "large", "missing-and-unreadable"])
def test_an_empty_document_file_is_refused_by_its_own_code(
    case: str, tmp_path: Path, capsys: Any, fake_host: Any
) -> None:
    """Empty, oversized, missing and unreadable documents name their cause and way on."""
    if case == "empty":
        empty = tmp_path / "answer.json"
        empty.write_text("  \n", encoding="utf-8")
        with pytest.raises(client.LocalResearchClientError, match="document_empty") as refused:
            client._document(empty)
        assert refused.value.document_location == {
            "file": "answer.json",
            "expected": "a safe YAML mapping",
        }
        assert client_refusal("local_client.document_empty").next_action == (
            "WRITE_THE_DOCUMENT_INTO_THE_FILE"
        )
    elif case == "large":
        large = tmp_path / "completion.json"
        large.write_text(
            json.dumps({"summary": "x" * MAXIMUM_REQUEST_BODY_BYTES}), encoding="utf-8"
        )
        code = cli.main(
            [
                "--workspace",
                str(tmp_path),
                "--view",
                "full",
                "goal",
                "submit",
                str(uuid4()),
                "--revision",
                "a" * 64,
                "--file",
                str(large),
            ],
            serve=lambda _: 99,
        )
        body = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert (code, body["failure_code"]) == (1, "local_client.document_too_large"), body
        assert body["document_size"] == {
            "bytes": large.stat().st_size,
            "limit_bytes": MAXIMUM_REQUEST_BODY_BYTES,
        }
        assert body["next_action"] == "SEND_A_SMALLER_DOCUMENT"
        assert "references" in body["detail"] and "cannot be read" not in body["detail"]
    else:
        missing = tmp_path / "copies" / "01-controls.json"
        code, body, _ = _inprocess_cli(
            tmp_path, "goal", "open", "--file", str(missing), capsys=capsys
        )
        assert (code, body["failure_code"]) == (1, "local_client.document_missing"), body
        assert body["document_location"] == {"file": str(missing), "expected": "an existing file"}
        assert body["next_action"] == "CHECK_THE_FILE_PATH" and "schema" not in body["detail"]
        broken = tmp_path / "broken.json"
        broken.write_bytes(b"\xff\xfe not utf-8")
        code, body, _ = _inprocess_cli(
            tmp_path, "goal", "open", "--file", str(broken), capsys=capsys
        )
        assert (code, body["failure_code"]) == (1, "local_client.document_unreadable"), body
        assert body["document_location"]["file"] == str(broken)
        refusal = client_refusal("local_client.document_unreadable")
        assert "YAML or JSON" in refusal.detail
        assert refusal.next_action == "CORRECT_THE_DOCUMENT_WHERE_READING_STOPPED"
        assert "JSON;" not in client_refusal("local_client.document_missing").detail
        assert fake_host.sent == []
        assert body["next_requests"] == {
            "schema": {"operation": "OPERATION_LIST", "schema_operation": "GOAL_OPEN"}
        }, body
        saved = tmp_path / "refusal.json"
        saved.write_text(json.dumps(body), encoding="utf-8")
        offered = json.loads(saved.read_text("utf-8"))["next_requests"]["schema"]
        code, recovered, _ = _inprocess_cli(
            tmp_path, *request_line(offered, tmp_path / "schema-request.json"), capsys=capsys
        )
        assert code == 0 and recovered["outcome"] == "OK", recovered
        assert recovered["data"]["operation"] == "GOAL_OPEN"
        assert fake_host.sent == []
        return
    assert fake_host.sent == []


@pytest.mark.proves("local_application.cli_profile_loads_only_selected_modules")
def test_a_nouns_help_names_every_verbs_flags(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Fresh console help loads its grammar and names registered options in order."""
    check = r"""
import contextlib
import io
import logging
import os
import sys
from pathlib import Path
from alphalattice.control.product_host.composition.entry import main
from alphalattice.kernel.identity import identity_blake3, tagged_blake3

profile = logging.getLogger("alphalattice.interface.local_application.cli_profile")
receipts = []

class Capture(logging.Handler):
    def emit(self, record):
        receipts.append(record.composition_receipt)

profile.addHandler(Capture())
profile.setLevel(logging.DEBUG)
os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
os.environ.pop("CODEX_THREAD_ID", None)
workspace = Path(sys.argv[1])
stdout = io.StringIO()
with contextlib.redirect_stdout(stdout):
    assert main(["plugin", "run", "--help"]) == 0
expected = {
    "profile": "cli",
    "command": "plugin run",
    "modules": [
        "alphalattice.interface.local_application.cli",
        "alphalattice.interface.local_application.cli_profile",
    ],
}
sealed = (
    b"alphalattice.cli-composition\0\x01plugin run\0"
    b"alphalattice.interface.local_application.cli\0"
    b"alphalattice.interface.local_application.cli_profile"
)
assert receipts == [{**expected, "identity": tagged_blake3(identity_blake3(sealed))}]
assert set(expected["modules"]) <= sys.modules.keys()
assert "alphalattice.control.workspace_runtime.reader_threads" not in sys.modules
assert "alphalattice.interface.local_application.capability_options" not in sys.modules
assert "alphalattice.interface.local_application.client" not in sys.modules
assert "alphalattice.control.product_host.serving" not in sys.modules

with contextlib.redirect_stdout(stdout):
    assert main(["--workspace", str(workspace), "serve", "--detach", "--stop-on-stdin"]) == 2
assert "alphalattice.interface.local_application.client" not in sys.modules
assert "alphalattice.control.workspace_runtime.reader_threads" not in sys.modules

output = workspace / "report.json"
with contextlib.redirect_stdout(stdout):
    assert main([
        "--workspace", str(workspace), "problem", "report",
        "--expected-route", "UNREGISTERED_OPERATION", "--output", str(output),
    ]) == 1
receipt = receipts[-1]
assert receipt["command"] == "problem report"
assert "alphalattice.control.product_host.serving" not in receipt["modules"]
assert {
    "alphalattice.interface.local_application.native_bridge",
    "alphalattice.interface.local_application.native_setup",
} <= set(receipt["modules"])
seal = b"alphalattice.cli-composition\0\x01" + "\0".join(
    (receipt["command"], *receipt["modules"])
).encode("utf-8")
assert receipt["identity"] == tagged_blake3(identity_blake3(seal))
assert '"failure_code": "local_web.detach_with_stop_on_stdin"' in stdout.getvalue()
assert '"failure_code": "local_client.report_route_not_admitted"' in stdout.getvalue()
raise SystemExit(main(["feature", "--help"]))
"""
    result = spawn.run(
        [sys.executable, "-c", check, str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        env={**os.environ, "COLUMNS": "240"},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0, result.stderr
    text = " ".join(result.stdout.split())
    table = command_table()
    assert set(table["flags"]) == set(table["descriptions"])  # no flag's help is empty
    starts = {}
    for name, operations in table["commands"].items():
        if not name.startswith("feature "):
            continue
        verb = name.split()[1]
        purpose = " Or: ".join(dict.fromkeys(table["purposes"][op] for op in operations))
        purpose = first_line(name, "en") or purpose  # what one gets, where a command says it
        assert f"{verb} {purpose}" in text
        starts[verb] = text.index(f"{verb} {purpose}")
    ordered = sorted(starts, key=starts.__getitem__)
    rows = {
        verb: text[starts[verb] : starts[ordered[i + 1]] if i + 1 < len(ordered) else len(text)]
        for i, verb in enumerate(ordered)
    }
    assert "--binding [--plan]" in rows["controls"]
    assert "<id> --plan" in rows["review"]
    assert "<id> --plan" in rows["activate"]
    assert "FEATURE_ACTIVATE" in table["person_only"] and "person" in rows["activate"]
    assert "--from (a saved answer)" in text

    shown = spawn.run(
        [sys.executable, str(SCRIPT), "--help"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    words = " ".join(shown.stdout.split())
    positions = [words.index(command) for command in table["common_path"]]
    assert positions == sorted(positions)
    groups = [words.index(group + ":") for group, _nouns in table["help_groups"]]
    assert groups == sorted(groups) and positions[-1] < groups[0]
    for _group, nouns in table["help_groups"]:
        assert all(noun in words for noun, _purpose in nouns)

    with pytest.raises(SystemExit) as exited:
        cli.main(["first-use", "prepare", "--help"], serve=lambda _: 99)
    assert exited.value.code == 0
    guidance = " ".join(capsys.readouterr().out.split())
    directory = guidance.split("--dir BUNDLE_ROOT", 2)[-1].split("--package", 1)[0]
    assert "output/first-use/review" in directory and "continues" in directory


@pytest.mark.proves("local_application.an_invalid_data_root_is_refused_before_any_command")
@pytest.mark.parametrize(
    "line",
    [
        pytest.param(["--data-root=", "workspace", "show"], id="a joined empty one"),
        pytest.param(["--data-root", "relative", "host", "stop"], id="a relative one"),
    ],
)
def test_an_invalid_data_root_is_refused_by_name_before_any_command(
    capsys: pytest.CaptureFixture[str], line: list[str]
) -> None:
    """The console entry refuses a data root naming no absolute folder as a usage error, before
    the thin path or any command reads a root."""
    from alphalattice.control.product_host.composition import entry

    assert entry.main(line) == 1
    answer = json.loads(capsys.readouterr().out)
    assert answer["failure_code"] == "local_client.usage_invalid"
    assert answer["usage_error"]["observed"].startswith("--data-root ")  # the option, by name


_PROFILE: Final = pytest.mark.proves(
    "local_application.cli_profile_refuses_unregistered_and_duplicate_commands"
)


@pytest.mark.parametrize(
    "form",
    [
        pytest.param("unknown-operation", id="unknown-operation", marks=_PROFILE),
        pytest.param("missing", id="missing", marks=_PROFILE),
        pytest.param("duplicate", id="duplicate", marks=_PROFILE),
        pytest.param(
            "stdin-summary",
            id="stdin-summary",
            marks=pytest.mark.proves("local_application.a_lead_refusal_names_its_exact_recovery"),
        ),
    ],
)
def test_an_unknown_operation_is_answered_with_the_nearest_names(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: Any, form: str
) -> None:
    """The CLI and its profile name an unknown operation, command or duplicate registration;
    a summary of stdin input names its own line with an unused --output."""
    if form == "stdin-summary":
        monkeypatch.chdir(tmp_path)
        declaration = '{"title": "A goal", "objective": "Read the record."}'
        (tmp_path / "answer.json").write_bytes(b"{}")  # taken: the next free name is offered
        run = {"operation": "GOAL_OPEN", "goal_declaration": declaration}
        prefix = ("alphalattice", "--workspace", str(tmp_path), "--view", "summary")
        offered = str(command(run, prefix=prefix, quoting="posix", include_text=True))
        input_line, separator, invocation = offered.partition(" | ")
        assert separator
        printer, format_string, payload = shlex.split(input_line)
        assert (printer, format_string, payload) == ("printf", "%s", declaration)
        monkeypatch.setattr(sys, "stdin", io.StringIO(payload))
        with pytest.raises(SystemExit):
            main(shlex.split(invocation)[1:], serve=lambda _: 99)
        answer = json.loads(capsys.readouterr().out)
        tail = ["goal", "open", "--file", "-", "--output", str(tmp_path / "answer-1.json")]
        assert answer["next_commands"]["correct"].endswith(join(tail, shell())), answer
        return
    if form == "duplicate":
        from alphalattice.interface.local_application.cli_profile import LocalCommand, compose

        with pytest.raises(ValueError, match=r"cli\.command_duplicate: plugin run"):
            compose(
                {"plugin run": ["PLUGIN_INVOKE"]},
                (LocalCommand(("plugin", "run"), "Another owner"),),
                {},
            )
        return
    if form == "missing":
        with pytest.raises(SystemExit) as stopped:
            cli.command_parser(frozenset({"plugin"})).parse_args(["plugin", "unregistered"])
        assert stopped.value.code == 1
        answer = json.loads(capsys.readouterr().out)
        assert answer["failure_code"] == "local_client.usage_invalid"
        assert "unregistered" in answer["usage_error"]["observed"]
        return

    code, answer, _stderr = _cli(tmp_path, "schema", "show", "EXPERIMENT_COMPAR")
    assert code == 1 and answer["failure_code"] == "local_client.operation_unknown"
    assert "EXPERIMENT_COMPARE" in answer["nearest_operations"]

    plan = cli.schema("EXPERIMENT_PLAN")
    assert "`study controls`" in plan["written_by"]
    assert "`study draft`" in plan["written_by"]
    declaration_note = plan["template"].splitlines()[1]
    assert declaration_note.startswith("#") and plan["written_by"] in declaration_note
    assert "written_by" not in cli.schema("STATUS")

    parts = cli.schema("EXPERIMENT_READBACK")["answer_parts"]["factor.screening-development"]
    items = parts["result"]["evidence_report"]["items"]
    assert parts["result"]["evidence_report"]["hypothesis_count"] == "integer"
    assert items[0]["classification"] == "string"


@pytest.mark.proves("door.named_operations_preserve_bytes_and_person_authority")
@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("known", None),
        ("unknown", "door.operation_unknown"),
        ("question", None),
        ("unattended", "door.person_unavailable"),
        ("unattended update", "door.person_unavailable"),
        ("paid unattended", "door.paid_run_approval_required"),
        ("duplicate", "door.operation_duplicate"),
        ("unavailable family", "door.family_import_failed"),
    ],
)
def test_the_door_keeps_operation_bytes_and_names_its_refusals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, code: str | None
) -> None:
    """Resolve the named family once and give the person's decision a durable answer."""
    imports = []

    def load(module: str) -> SimpleNamespace:
        imports.append(module)
        if module == "unavailable":
            raise ImportError(module)
        return SimpleNamespace(execute=lambda document: answer_bytes(json.loads(document)))

    monkeypatch.setattr(door_port, "importlib", SimpleNamespace(import_module=load))
    route = FamilyRoute(("SHOW", "READBACK"), "family")
    door: Door[bytes, bytes] = Door([route, FamilyRoute(("BROKEN",), "unavailable")])
    assert door.operations == {"SHOW", "READBACK", "BROKEN"}
    document = request_bytes({"z": "你好", "operation": "SHOW"})
    assert document == b'{"z": "\\u4f60\\u597d", "operation": "SHOW"}'
    expected = b'{"operation": "SHOW", "z": "\\u4f60\\u597d"}'
    queue = Decisions(tmp_path / "decisions.sqlite3", uuid4)
    if case == "known":
        assert imports == []
        assert door.dispatch("SHOW", document) == expected
        assert door.dispatch("READBACK", document) == expected
        assert imports == ["family"]
    elif case == "question":
        prompt = {"prompt": "Which input?"}
        first, later = "DATA_UPDATE_PLAN", "RESEARCH_UPDATE_PLAN"
        question = queue.ask("question", first, prompt, attended=True, key="scope")
        assert queue.ask("question", first, prompt, attended=True, key="scope") == question
        reopened = Decisions(queue.path, uuid4)
        assert reopened.take(question) is None
        reopened.answer(question, "the generated copy", by_person=True)
        assert queue.take(question) == "the generated copy"
        assert reopened.take(question) is None
        reopened_again = queue.ask("question", later, prompt, attended=True, key="scope")
        assert reopened_again.id != question.id and reopened_again.operation == later
        assert queue.ask("question", later, prompt, attended=True, key="scope") == reopened_again
        with pytest.raises(DoorRefusal, match=r"^door\.decision_not_pending$"):
            queue.answer(question, "stale", by_person=True)
        try:
            queue.answer(reopened_again, "the new copy", by_person=True)
        except DoorRefusal as error:
            pytest.fail(f"The reopened ticket refused its own operation: {error.failure_code}")
        assert queue.ask("question", first, prompt, attended=True, key="scope") == reopened_again
        assert reopened.take(reopened_again) == "the new copy"
    elif case == "unattended update":
        from alphalattice.control.product_host.composition import portfolio_research_operations
        from alphalattice.interface.local_application.portfolio_research import (
            PortfolioResearchOperationRequest,
        )

        owner = SimpleNamespace(goals=SimpleNamespace(store=SimpleNamespace(decisions=queue)))
        try:
            answer = portfolio_research_operations.PortfolioResearchOperations._deliver_questions(
                owner,
                PortfolioResearchOperationRequest(
                    operation="RESEARCH_UPDATE_PLAN", strategy_package_id="example"
                ),
                {
                    "status": "REFUSED",
                    "failure_code": "local_application.network_access_required",
                    "person_questions": [{"code": "network.workspace_access"}],
                },
                "SERVICE_AUTOMATION",
            )
        except DoorRefusal as error:
            pytest.fail(f"The operation did not return its refusal: {error.failure_code}")
        assert answer["status"] == "REFUSED" and answer["failure_code"] == code
        assert "person_questions" not in answer and not queue.path.exists()
    else:
        actions = {
            "unknown": lambda: door.dispatch("UNKNOWN", document),
            "duplicate": lambda: Door([route, route]),
            "unavailable family": lambda: door.dispatch("BROKEN", document),
            "unattended": lambda: queue.ask("question", "SHOW", {}, attended=False),
            "paid unattended": lambda: queue.ask("paid_run", "SHOW", {}, attended=False),
        }
        with pytest.raises(DoorRefusal, match=f"^{re.escape(str(code))}$") as raised:
            actions[case]()
        assert raised.value.operation == {
            "unknown": "UNKNOWN",
            "unavailable family": "BROKEN",
        }.get(case, "SHOW")
        assert imports == (["unavailable"] if case == "unavailable family" else [])
        assert not queue.path.exists()
        if case == "paid unattended":
            paid = queue.ask("paid_run", "SHOW", {"limit": 1}, attended=True)
            with pytest.raises(DoorRefusal, match=r"^door\.person_required$"):
                queue.answer(paid, "approve", by_person=False)
            with pytest.raises(DoorRefusal, match=r"^door\.paid_run_approval_required$"):
                queue.spend_approval(paid, {"limit": 1})
            queue.answer(paid, "approve", by_person=True)
            with pytest.raises(DoorRefusal, match=r"^door\.paid_run_approval_required$"):
                queue.spend_approval(paid, {"limit": 2})
            queue.spend_approval(paid, {"limit": 1})
            with pytest.raises(DoorRefusal, match=r"^door\.paid_run_approval_required$"):
                queue.spend_approval(paid, {"limit": 1})


def test_a_metric_read_alone_carries_its_unit(tmp_path: Path, capsys: Any, fake_host: Any) -> None:
    """Section reads preserve the owner's outcome, available parts and each metric's unit."""
    fake_host.answer = {"status": "OK", "tasks": []}
    code = cli.main(
        ["--workspace", str(tmp_path), "--view", "full", "task", "list", "--section", "tasks"],
        serve=lambda _: 99,
    )
    body = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0 and body["data"]["section"] == "tasks"
    assert isinstance(body["data"]["value"], list)
    code = cli.main(
        [
            "--workspace",
            str(tmp_path),
            "--view",
            "full",
            "task",
            "list",
            "--section",
            "tasks.frobnicate",
        ],
        serve=lambda _: 99,
    )
    body = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert (code, body["outcome"]) == (0, "OK") and "tasks" in body["data"]
    assert body["local_failure"]["failure_code"] == "local_client.section_unknown:tasks.frobnicate"
    code = cli.main(
        ["--workspace", str(tmp_path), "--view", "full", "task", "list", "--section", "data.tasks"],
        serve=lambda _: 99,
    )
    body = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert (code, body["outcome"]) == (0, "OK")
    assert "tasks" in body["local_failure"]["sections"]
    fake_host.answer = {
        "status": "OK",
        "position": {"one_way_turnover": 0.12, "session": "2024-01-03"},
        "metric_units": {f"position.{key}": unit for key, unit in POSITION_UNITS.items()},
    }

    def section(path: str) -> Any:
        arguments = ["decision", "list", "--section", path]
        cli.main(["--workspace", str(tmp_path), *arguments], serve=lambda _: 99)
        return json.loads(capsys.readouterr().out)["data"]

    assert section("position.one_way_turnover") == {
        "section": "position.one_way_turnover",
        "value": 0.12,
        "unit": "portfolio fraction",
    }
    assert section("position.session") == {"section": "position.session", "value": "2024-01-03"}


@pytest.mark.parametrize(
    "existing",
    [
        "absent",
        "empty",
        "nonempty",
        "retry",
        "file",
        "same",
        "foreign",
        "diagnosis",
        "write-refused",
        pytest.param(
            "review",
            marks=pytest.mark.proves("local_application.a_lead_refusal_names_its_exact_recovery"),
        ),
        pytest.param(
            "unbound-review",
            marks=pytest.mark.proves("local_application.a_lead_refusal_names_its_exact_recovery"),
        ),
        pytest.param(
            "other-review",
            marks=pytest.mark.proves("local_application.a_lead_refusal_names_its_exact_recovery"),
        ),
        pytest.param(
            "ended-review",
            marks=pytest.mark.proves("local_application.a_lead_refusal_names_its_exact_recovery"),
        ),
        pytest.param(
            "other-binding-review",
            marks=pytest.mark.proves("local_application.a_lead_refusal_names_its_exact_recovery"),
        ),
    ],
)
def test_bundle_preparation_accepts_only_a_new_or_empty_directory(
    tmp_path: Path, capsys: Any, fake_host: Any, existing: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bundle output continues its own files and refuses unrelated content without overwriting;
    a review folder resumes the open road bound to it, and one
    holding other output keeps the new-folder recovery."""
    folder = tmp_path / "bundle"
    if existing == "diagnosis":
        _assert_bundle_diagnosis_leaves_hosts_stopped(tmp_path, folder, capsys, monkeypatch)
        return
    if existing.endswith("review"):
        folder.mkdir()
        (folder / "kept").write_bytes(b"kept")
        package = "Q" if existing == "other-review" else "P"  # another review's road there
        held = {"strategy_package_id": package, "preparation_binding_hash": "a" * 64}
        road = {"road_id": str(uuid4()), "road_inputs": held}
        ended = {"ended": "CANCELLED"} if existing == "ended-review" else {}
        bound = {} if existing == "unbound-review" else {**road, **ended}
        fake_host.answer = lambda doc: (
            {"status": "ROAD_PROPOSED", **bound}
            if doc["operation"] == "ROAD_PROPOSE"
            else {"status": "JUDGEMENT", "road_id": road["road_id"]}
        )
        line = ["--workspace", str(tmp_path), "--view", "full", "strategy-book", "review"]
        # The same package selecting another preparation than the folder's road holds.
        binding = "b" * 64 if existing == "other-binding-review" else "a" * 64
        line += ["--package", "P", "--dir", str(folder), "--preparation", binding]
        assert main(line, serve=lambda _: 99) == (0 if existing == "review" else 1)
        answer = json.loads(capsys.readouterr().out)
        if existing == "review":
            assert answer["status"] == "JUDGEMENT"
            assert answer["data"]["road_id"] == road["road_id"]
            proposed, resumed = fake_host.sent
            assert proposed["operation"] == "ROAD_PROPOSE"
            assert resumed["operation"] == "ROAD_RUN" and resumed["road_id"] == road["road_id"]
            return
        assert answer["failure_code"] == "local_client.bundle_directory_exists"
        assert [doc["operation"] for doc in fake_host.sent] == ["ROAD_PROPOSE"]
        assert not answer.get("next_commands"), answer
        return
    if existing in {"empty", "nonempty", "retry"}:
        folder.mkdir()
    if existing == "nonempty":
        (folder / "kept").write_bytes(b"kept")
    if existing == "retry":  # a retry name is a CRO review's own, never a fresh output's
        (folder / "retry-2").mkdir()
        (folder / "retry-2" / "kept").write_bytes(b"kept")
    if existing == "file":
        folder.write_bytes(b"kept")
    fake_host.answer = {
        "status": "AGENT_BUNDLE_READY",
        "files": [{"name": "README.md", "text": "Read.\n"}],
    }
    line = [
        *("--workspace", str(tmp_path), "--view", "full", "bundle", "prepare"),
        *("--role", "ALPHA", "--task", str(uuid4()), "--dir", str(folder)),
    ]
    if existing == "write-refused":
        fake_host.answer["files"].append({"name": "brief.md", "text": "Read this too.\n"})
        open_file = Path.open

        def open_output(path: Path, *args: Any, **options: Any) -> Any:
            if path == folder / "brief.md":
                assert (folder / "README.md").is_file()
                assert not (folder / "workspace.json").exists()
                raise OSError("the second output could not be created")
            return open_file(path, *args, **options)

        monkeypatch.setattr(Path, "open", open_output)
    if existing in {"same", "foreign"}:
        assert main(line, serve=lambda _: 99) == 0
        capsys.readouterr()
        fake_host.answer["files"][0]["text"] = "Other.\n" if existing == "foreign" else "Read.\n"
    result = main(line, serve=lambda _: 99)
    answer = json.loads(capsys.readouterr().out)
    if existing in {"nonempty", "retry", "file"}:
        assert result == 1 and answer["failure_code"] == "local_client.bundle_directory_exists"
        assert "empty" in answer["detail"] and answer["next_action"]
        assert fake_host.sent == []
        kept = {"nonempty": folder / "kept", "retry": folder / "retry-2" / "kept", "file": folder}
        assert kept[existing].read_bytes() == b"kept"
    elif existing == "write-refused":
        assert answer["local_failure"]["failure_code"] == "local_client.bundle_write_refused"
        assert list(folder.iterdir()) == []
    elif existing == "foreign":
        assert result == 0
        assert answer["local_failure"]["failure_code"] == "local_client.bundle_directory_exists"
        assert (folder / "README.md").read_bytes() == b"Read.\n"
    else:
        assert result == 0 and answer["status"] == "AGENT_BUNDLE_READY", answer
        assert (folder / "README.md").read_text("utf-8") == "Read.\n"


def _assert_bundle_diagnosis_leaves_hosts_stopped(
    workspace: Path, folder: Path, capsys: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mismatched prepare diagnoses the selected and requested workspace passively."""
    intended = workspace / "other-workspace"
    folder.mkdir()
    (folder / "workspace.json").write_text(
        json.dumps({"workspace": str(intended)}), encoding="utf-8"
    )
    inspected: list[Path] = []

    def stopped(root: Path, **options: Any) -> Any:
        inspected.append(root)
        assert not options.get("answering"), "diagnosis must use the passive transport"
        raise client.LocalResearchClientError("local_client.service_not_running")

    def start(_args: Any) -> int:
        pytest.fail("mismatch diagnosis must never start a Host")

    monkeypatch.setattr(client, "LocalResearchClient", stopped)
    result = main(
        [
            "--workspace",
            str(workspace),
            "bundle",
            "prepare",
            "--role",
            "ALPHA",
            "--task",
            str(uuid4()),
            "--dir",
            str(folder),
        ],
        serve=start,
    )
    answer = json.loads(capsys.readouterr().out)
    assert result == 1 and answer["failure_code"] == "local_client.workspace_context_mismatch"
    assert inspected == [workspace, intended]
    assert answer["binding_context"]["hosts"] == {
        "selected": {"status": "UNAVAILABLE", "failure_code": "local_client.service_not_running"},
        "requested": {"status": "UNAVAILABLE", "failure_code": "local_client.service_not_running"},
    }


@pytest.mark.proves("local_application.offered_commands_parse_as_printed")
@pytest.mark.parametrize(
    "action",
    [
        "continuation",
        "parse-posix",
        "reference-examples",
        pytest.param(
            "parse-powershell",
            marks=pytest.mark.skipif(
                sys.platform != "win32", reason="The real PowerShell parser is Windows-only"
            ),
        ),
        pytest.param(
            "registry-powershell",
            marks=pytest.mark.skipif(
                sys.platform != "win32", reason="The real PowerShell parser is Windows-only"
            ),
        ),
        "review",
        "bundle",
        "choices",
        "bundle-from",
        "linked-outside",
        "unbound-bundle",
        "unbound-choices",
        "unbound-review",
        pytest.param(("recover", "bound", "powershell"), id="recorded-line-with-bound-workspace"),
        pytest.param(("recover", "piped", "powershell"), id="piped-request-keeps-its-input"),
        pytest.param(("recover", "piped", "posix"), id="piped-posix-request-keeps-its-input"),
        pytest.param(("recover", "bound", "posix"), id="claude-bound-workspace"),
        pytest.param(
            ("recover", "recorded", "posix"), id="outside-binding-yields-to-project-record"
        ),
        pytest.param(("recover", "serving", "posix"), id="authenticated-project-host"),
        pytest.param(("recover", "folders", "posix"), id="lists-available-folders"),
        pytest.param(("boundary", "fast", ("input", "list"), None), id="absent-fast-read"),
        pytest.param(
            ("boundary", "existing", ("input", "list"), "local_client.service_not_running"),
            id="existing-folder",
        ),
        pytest.param(
            ("boundary", "unreadable", ("input", "list"), "local_client.connection_unreadable"),
            id="unreadable-folder",
        ),
        pytest.param(
            (
                "boundary",
                "cli",
                ("answer", "show", "--file", "answer.json"),
                "local_client.workspace_absent",
            ),
            id="absent-saved-read",
        ),
        pytest.param(
            ("boundary", "cli", ("session", "unbind"), "local_client.workspace_absent"),
            id="absent-unbind",
        ),
        pytest.param(
            ("boundary", "cli", ("backup", "list"), "local_client.workspace_absent"),
            id="absent-live-backup-read",
        ),
        pytest.param(
            (
                "boundary",
                "cli",
                ("first-use", "prepare", "--sentence", "Find positions", "--date", "2026-12-04"),
                None,
            ),
            id="first-use-opening",
        ),
        pytest.param(("boundary", "cli", ("serve",), None), id="serve-absent-folder"),
        pytest.param(("boundary", "mcp-serve", (), None), id="serve-workspace-absent-folder"),
        pytest.param(
            ("boundary", "mcp", (), "local_client.workspace_absent"), id="absent-mcp-read"
        ),
    ],
)
def test_a_next_command_keeps_the_context_its_answer_came_in(
    tmp_path: Path,
    capsys: Any,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    action: str
    | tuple[Literal["recover"], str, str]
    | tuple[Literal["boundary"], str, tuple[str, ...], str | None],
) -> None:
    """Printed commands parse and the reference's examples return their captured fields."""
    if action == "reference-examples":
        from alphalattice.capabilities.domain_contracts.runtime_resources import runtime_json
        from alphalattice.control.task_control import strategy_authoring
        from alphalattice.interface.local_application.cli_profile import COMMAND_EXAMPLES
        from tests._support.command_examples import capture, declarations, example_workspace
        from tests.integration.task_control.test_strategy_authoring import Here

        # Run the shipped sample on the same inputs without starting two interpreter children.
        monkeypatch.setattr(
            strategy_authoring,
            "check_strategy",
            partial(strategy_authoring.check_strategy, child=Here),
        )
        with example_workspace(tmp_path) as workspace:
            assert capture(workspace, declarations()) == runtime_json(COMMAND_EXAMPLES)
        return

    fake_host = request.getfixturevalue("fake_host")
    if isinstance(action, tuple):
        if action[0] == "recover":
            _assert_absent_workspace_recovery(tmp_path, capsys, monkeypatch, *action[1:])
        else:
            _assert_workspace_absence_boundary(tmp_path, capsys, monkeypatch, *action[1:])
        assert not fake_host.sent
        return
    if action == "registry-powershell":
        _assert_registered_commands_parse_in_powershell(monkeypatch)
        return
    if action.startswith("parse-"):
        _assert_offered_commands_parse_as_printed(action.removeprefix("parse-"), monkeypatch)
        return
    if action != "continuation":
        _assert_unproved_review_folder_refused(action, tmp_path, capsys, fake_host, monkeypatch)
        return

    task, goal = str(uuid4()), str(uuid4())
    body = {
        "status": "SUCCEEDED",
        "next_requests": {"show": {"operation": "EXPERIMENT_READBACK", "task_id": task}},
    }
    fake_host.answer = body
    context = ("--view", "full", "--lang", "zh", "--goal", goal)
    cli.main(["--workspace", str(tmp_path), *context, "decision", "list"], serve=lambda _: 99)
    whole = json.loads(capsys.readouterr().out)["next_commands"]["show"]
    assert f" --view full --lang zh --goal {goal} study show {task}" in whole, whole
    cli.main(["--workspace", str(tmp_path), "decision", "list"], serve=lambda _: 99)
    shown = json.loads(capsys.readouterr().out)["next_commands"]["show"]
    assert shown.endswith(f" study show {task}") and "--view" not in shown, shown

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    prefix = entry(workspace, ("--lang", "zh", "--goal", "goal-g"))
    body = {"status": "AGENT_BUNDLE_READY", "files": [{"name": "README.md", "text": "Read.\n"}]}
    folder = tmp_path / "bundle"
    bundle = client._write_bundle(folder, body, prefix=prefix, workspace=workspace)
    assert cli.bundle_workspace(folder) == workspace.resolve()
    assert cli._workspace(workspace, folder)[::2] == (workspace, "OPTION")
    assert cli._workspace(None, folder)[::2] == (workspace.resolve(), "BUNDLE")
    readme = folder / "workspace.json"
    kept = readme.read_text("utf-8")
    assert (folder / "README.md").read_text("utf-8") == body["files"][0]["text"]
    for malformed in (
        '{"workspace":"relative"}',
        '{"workspace":3}',
        '{"workspace":"',
        json.dumps({"workspace": str(workspace) + chr(0)}),
    ):
        readme.write_text(malformed, "utf-8")
        with pytest.raises(
            client.LocalResearchClientError, match=r"^local_client\.bundle_workspace_invalid$"
        ):
            cli.bundle_workspace(folder)
    readme.unlink()
    assert cli.bundle_workspace(folder) is None
    (folder / "README.md").write_text(
        "<!-- AlphaLattice workspace: " + kept.strip() + " -->\nRead.\n", "utf-8"
    )
    assert cli.bundle_workspace(folder) == workspace.resolve()
    assert cli._workspace(workspace, folder)[::2] == (workspace, "OPTION")
    readme.write_text(kept, "utf-8")
    assert bundle["submit_arguments"][:6] == [*prefix[prefix.index("--workspace") :]]
    assert bundle["submit_arguments"][6:8] == ["bundle", "submit"]
    if "submit_command" in bundle:
        words = shlex.split(bundle["submit_command"], posix=False)
        assert "--goal" in words and "goal-g" in [w.strip("'\"") for w in words]


def _assert_unproved_review_folder_refused(
    action: str, tmp_path: Path, capsys: Any, fake_host: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither ancestry nor a workspace locator proves a bundle."""
    unbound = action.startswith("unbound-")
    action = action.removeprefix("unbound-")
    workspace = tmp_path / "selected"
    folder = workspace / "review"
    if action == "linked-outside":
        outside = tmp_path / "other" / folder.name
        outside.mkdir(parents=True)
        workspace.mkdir()
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(outside), str(folder))
        else:
            folder.symlink_to(outside, target_is_directory=True)
    else:
        folder.mkdir(parents=True)
        if not unbound or action == "choices":
            origin = workspace if unbound else tmp_path / "other"
            (folder / "workspace.json").write_text(
                json.dumps({"workspace": str(origin)}), encoding="utf-8"
            )
    answer_file = folder.resolve() / "answer.json"
    answer_file.write_text(
        '{"agent_answer":{"findings":[]}}'
        if action == "choices"
        else '{"answer":"belongs to another workspace"}',
        encoding="utf-8",
    )
    fake_host.answer = {"status": "ROAD_PROPOSED", "road": "evidence-review"}
    monkeypatch.setattr(
        client.LocalResearchClient,
        "connection",
        SimpleNamespace(url="http://127.0.0.1:3210"),
        raising=False,
    )
    open_file = Path.open

    def read(path: Path, *args: Any, **kwargs: Any) -> Any:
        assert path.resolve() != answer_file, (
            "the workspace must be proved before reading this answer"
        )
        return open_file(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", read)
    prefix = ["--workspace", str(workspace)]
    if action in {"choices", "bundle-from"}:
        offer = tmp_path / "offer.json"
        offer.write_text(
            json.dumps(
                {
                    "next_requests": {
                        "submit": {
                            "operation": "AGENT_ANSWER_SUBMIT",
                            "bundle_directory": str(folder),
                            "agent_answer": None,
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        args = [
            *prefix,
            "bundle",
            "submit",
            "--from",
            str(offer),
            "--choices" if action == "choices" else "--file",
            str(answer_file),
        ]
    else:
        words = ["review", "continue"] if action == "review" else ["bundle", "submit"]
        args = [*prefix, *words, "--dir", str(folder)]
        if action in {"bundle", "linked-outside"}:
            args += ["--file", str(folder / "answer.json")]
    result = cli.main(args, serve=lambda _: 99)
    assert result != 0
    failure = "agent_bundle.not_prepared" if unbound else "local_client.workspace_context_mismatch"
    assert json.loads(capsys.readouterr().out)["failure_code"] == failure
    assert [request["operation"] for request in fake_host.sent] == ["ROAD_PROPOSE"]


def _assert_absent_workspace_recovery(
    tmp_path: Path, capsys: Any, monkeypatch: pytest.MonkeyPatch, source: str, quoting: str
) -> None:
    """A named workspace typo stops before dispatch and keeps the person's answer in the retry."""
    from alphalattice.capabilities.domain_contracts.project_layout import record_research_workspace
    from alphalattice.control.product_host.plugins.registry import BUILTIN_NATIVE_HOSTS
    from alphalattice.interface.local_application import host_lookup, thin_cli
    from alphalattice.interface.local_application.native_bridge import (
        PROJECT_DECLARATION_NAME,
        NativeResearchBinding,
    )
    from alphalattice.interface.local_application.native_usage import native_host_scope

    project = tmp_path / "journey-9e39bcb4-leg" / "alphalattice-release"
    target = project / "workspaces" / "positions-2026-12-04"
    target.mkdir(parents=True)
    (target / "research-workspace.json").write_text("{}", encoding="utf-8")
    typo = tmp_path / "journey-9e39b4-leg" / "alphalattice-release" / target.relative_to(project)
    alternative = project / "workspaces" / "another workspace"
    alternative.mkdir()
    outside = tmp_path / "other project" / "workspace"
    outside.mkdir(parents=True)
    (outside / "research-workspace.json").write_text("{}", encoding="utf-8")
    nested = project / "workspaces" / "nested checkout"
    if source in {"serving", "folders"}:
        (nested / ".claude").mkdir(parents=True)
        (nested / ".claude" / PROJECT_DECLARATION_NAME).write_text("{}", encoding="utf-8")
        (nested / "research-workspace.json").write_text("{}", encoding="utf-8")
    if source in {"bound", "piped", "recorded"}:
        record_research_workspace(project, target if source == "recorded" else alternative)
    if source in {"bound", "piped"}:
        (alternative / "research-workspace.json").write_text("{}", encoding="utf-8")
    lead = str(uuid4())
    host = "codex" if quoting == "powershell" else "claude-code"
    bound = target if source in {"bound", "piped"} else outside
    if source in {"bound", "piped", "recorded"}:
        monkeypatch.setattr(
            NativeResearchBinding,
            "find",
            classmethod(lambda cls, start, *, session: (project, cls(lead, bound, (), host=host))),
        )
    attempted = []

    def contact(workspace: Path, *_args: Any, **_options: Any) -> thin_cli.HostContact:
        attempted.append(workspace)
        return thin_cli.HostContact("SERVING" if source == "serving" else "ABSENT")

    def dispatch(_args: Any, **_options: Any) -> int:
        attempted.append(typo)
        raise cli.LocalResearchClientError("local_client.service_not_running")

    monkeypatch.chdir(project)
    monkeypatch.setenv("ALPHALATTICE_SHELL", quoting)
    monkeypatch.setattr(host_lookup, "connect_current_host", contact)
    monkeypatch.setattr(client, "run", dispatch)
    request = [
        "--goal",
        str(uuid4()),
        "network",
        "set",
        "--enabled",
        "true",
        "--person-said",
        "yes",
        "--asked",
        "May AlphaLattice keep this workspace's network on for your daily updates, to fetch new "
        "market data and SEC filings within the default budget (3 per issuer, 600 documents and "
        "3 GB overall), until you tell me to stop? Each use is recorded in the activity log "
        "and shown in the Workbench.",
        "--question-code",
        "network.daily_updates",
        "--question-id",
        str(uuid4()),
    ]
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.setenv("CODEX_THREAD_ID" if host == "codex" else "CLAUDE_CODE_SESSION_ID", lead)
    if source == "piped":
        document = {"detail": 'O\'Brien wrote "daily" (资料).'}
        monkeypatch.setattr(sys, "stdin", TextIOWrapper(BytesIO(json.dumps(document).encode())))
        request = [
            "--goal",
            request[1],
            "--view",
            "full",
            "--request-timeout",
            "27",
            "road",
            "propose",
            "decline",
            "--road-inputs",
            "@-",
            "--output",
            str(tmp_path / "out.json"),
        ]
    if source == "recorded":
        argv = [*request, f"--workspace={typo}"]
        corrected = [*request, f"--workspace={target}"]
    else:
        argv = ["--workspace", str(typo), *request]
        corrected = ["--workspace", str(target), *request]
    with native_host_scope(BUILTIN_NATIVE_HOSTS):
        code = cli.main(argv, serve=lambda _: 99)
    answer = json.loads(capsys.readouterr().out)
    assert (code, answer["failure_code"]) == (2, "local_client.workspace_absent"), answer
    assert str(typo) in answer["detail"] and not typo.exists()
    assert "terminal_command" not in answer and "serve" not in (answer.get("next_requests") or {})
    assert str(outside) not in answer["detail"] and str(nested) not in answer["detail"]
    assert attempted == ([target] if source in {"serving", "folders"} else [])
    if source == "folders":
        assert str(target) in answer["detail"] and str(alternative) in answer["detail"]
        assert not answer.get("next_commands")
    else:
        expected = [*command_prefix(), *corrected]
        (offered,) = answer["next_commands"]
        selected = join(expected, quoting, native=True)
        if source == "piped":
            input_text, _, sent = offered.rpartition(" | ")
            if quoting == "powershell":
                encoded = input_text.split("($false); ", 1)[1]
                assert json.loads(encoded[1:-1].replace("''", "'")) == document
                assert sent == f"{selected}; }}"
            else:
                program, format_string, encoded = shlex.split(input_text)
                assert (program, format_string) == ("printf", "%s")
                assert json.loads(encoded) == document and sent == selected
            assert not (tmp_path / "out.json").exists()
        else:
            assert offered == selected


def test_each_wait_takes_the_reread_its_compact_answer_offers() -> None:
    """A compact envelope offers `--section`; both waits take it, so the hint runs as written."""
    committee = ["committee", "wait", "--update", "u", "--role", "PM", "--key", "k"]
    for wait in (["activity", "wait"], committee):
        assert (
            cli.command_parser().parse_args([*wait, "--section", "messages"]).section == "messages"
        )
    parser = cli.command_parser()
    for word in committee[:2]:
        sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        parser = sub.choices[word]
    seen = next(a for a in parser._actions if a.dest == "committee_seen")
    assert "M7 or 7" in seen.help  # the floor's name or its number (#5)
    parse = cli.command_parser().parse_args
    for given in ("M3", "m3", "3"):
        assert parse(cli.floor_numbers([*committee, "--seen", given])).committee_seen == 3
    assert parse(cli.floor_numbers([*committee, "--seen=M3"])).committee_seen == 3
    for given in (["--seen", ""], ["--seen="]):  # a member that has seen no message yet
        assert parse(cli.floor_numbers([*committee, *given])).committee_seen == 0
    # One command judges a file of either kind, which the file itself says, and a research update's
    # Task is the update the committee verbs name.
    judged = parse(["strategy", "judge", "slow-ridge"])
    assert (judged.operations, judged.strategy_file) == (("STRATEGY_JUDGE",), ["slow-ridge"])
    assert getattr(judged, "file_kind", None) is None
    for option in ("--kind", "--file-kind"):
        with pytest.raises(SystemExit):
            parse(["strategy", "judge", "slow-ridge", option, "model"])
    assert parse(["research-update", "show", "--update", "u"]).task_id == "u"


def test_an_answer_carries_the_titles_of_the_installed_ids_it_names() -> None:
    """Answer titles follow installed label keys in either language without changing data."""

    body = {
        "status": "OK",
        "strategies": {"RETURN_G6_MU_ONLY": {"weight_rule": "ew"}},
        "component_id": "G2_R0_TREND",
    }
    answer = envelope(operation="STRATEGY_SHOW", outcome="OK", body=body, elapsed_seconds=0.0)
    identifiers = {"G2_R0_TREND", "RETURN_G6_MU_ONLY", "ew"}
    assert set(answer["titles"]) == identifiers
    for identifier in identifiers:
        installed = label(identifier)
        assert installed is not None and answer["titles"][identifier] == installed.title
    assert answer["data"] == body
    language = ANSWER_LANGUAGE.set("zh")
    try:
        chinese = envelope(operation="STRATEGY_SHOW", outcome="OK", body=body, elapsed_seconds=0)
    finally:
        ANSWER_LANGUAGE.reset(language)
    assert set(chinese["titles"]) == identifiers
    assert chinese["titles"] != answer["titles"]
    rebound = label("RETURN_G6_MU_ONLY")
    assert rebound is not None and chinese["titles"]["RETURN_G6_MU_ONLY"] == rebound.title_zh
    plain = envelope(operation="STATUS", outcome="OK", body={"status": "OK"}, elapsed_seconds=0)
    assert "titles" not in plain


def test_a_deprecated_command_still_answers_and_names_its_replacement(
    tmp_path, monkeypatch, capsys
) -> None:
    """A successful command keeps its answer while disclosing its announced retirement."""
    from alphalattice.interface.local_application import cli_contract

    manifest = {
        "surface_version": 1,
        "retirements": {
            "command:schema show": {
                "status": "Deprecated",
                "replacement": "operation:OPERATION_LIST",
                "announced": "0.2.0",
                "earliest_removal": "0.3.0",
                "reason": "Use the filtered operation read",
            }
        },
    }
    monkeypatch.setattr(cli_contract, "agent_surface_manifest", lambda: manifest)
    code, answer, _ = _inprocess_cli(tmp_path, "schema", "show", "STATUS", capsys=capsys)
    assert code == 0 and answer["outcome"] == "OK" and answer["operation"] == "SCHEMA"
    assert answer["surface_version"] == 1
    assert answer["deprecations"] == [
        {"entry": "command:schema show", **manifest["retirements"]["command:schema show"]}
    ]
    assert answer["data"]["operation"] == "STATUS"
    assert cli_contract.SURFACE_USE.get() == ()


def test_every_field_schema_prints_is_described() -> None:
    """requirement (SC3): a field's meaning is written once, in its contract, and `schema show`
    prints it: every request field of every operation, every field of a typed answer and every
    key of a Desk's declaration section carries its description."""

    from alphalattice.interface.local_application import cli
    from alphalattice.interface.local_application.operations import OPERATIONS

    bare: list[str] = []
    for operation in OPERATIONS:
        shown = cli.schema(operation)
        bare += [
            f"{operation}.{name}"
            for name, spec in shown["properties"].items()
            if not spec.get("description")
        ]
        answer = shown["answer_schema"] or {}
        if operation in {"DATA_UPDATE_PLAN", "RESEARCH_UPDATE_PLAN"}:
            access = answer["properties"]["source_access"]["description"]
            assert "WORKSPACE_NETWORK_ADMITTED" in access and "EXPLICIT_NETWORK_REQUIRED" in access
        for part in (answer, *answer.get("$defs", {}).values()):
            bare += [
                f"{operation} answer {part.get('title')}.{name}"
                for name, spec in part.get("properties", {}).items()
                if not spec.get("description")
            ]
    sections = cli.schema("EXPERIMENT_PLAN")["declaration_sections"]
    assert set(sections) == {
        "alpha",
        "alpha (MODEL_LIFECYCLE_REPLAY)",
        "factor",
        "portfolio",
        "risk",
    }
    # A Portfolio study sized by a linked Risk study is found from the CLI alone.
    assert {"risk_task_id", "policy", "weight_rule"} <= set(sections["portfolio"]["properties"])
    # What the catalog holds and a study may not declare yet, each with its reason.
    # Each says its field, its values and why, in words; the row that tracks it stays in the
    # plans (NM1b).
    assert all(
        row["reason"] and set(row) == {"field", "values", "reason"}
        for row in sections["portfolio"]["not_available"]
    )
    for name, section in sections.items():
        for part in (section, *section.get("$defs", {}).values()):
            bare += [
                f"EXPERIMENT_PLAN section {name} {part.get('title')}.{field}"
                for field, spec in part.get("properties", {}).items()
                if not spec.get("description")
            ]
    assert bare == []


def test_an_operation_only_a_person_completes_is_marked_so(
    read_only_live: LocalPortfolioWebSession,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An operation only a person completes is marked so."""
    live = read_only_live

    from alphalattice.interface.local_application.operations import (
        COMMANDS,
        GRAMMAR,
        PERSON_ONLY,
        fields,
        flag_name,
    )

    code = main(["schema", "show"], serve=lambda _: 99)
    body = json.loads(capsys.readouterr().out)
    contracts = body["data"]["operation_fields"]
    assert code == 0
    assert {op for op, contract in contracts.items() if contract.get("person_only")} == PERSON_ONLY
    assert body["data"]["operation_schema"] == PortfolioResearchRequestDocument.model_json_schema()
    assert answer_problem(
        "OPERATION_LIST",
        {key: body["data"][key] for key in ("operation_schema", "operation_fields")},
    )
    sizes = {}
    internal = client.LocalResearchClient(live.workspace)
    for operation in ("COMMITTEE_SUBMIT", "DATA_UPDATE_RUN", "EXPERIMENT_PLAN"):
        focused = internal.request({"operation": "OPERATION_LIST", "schema_operation": operation})
        data = focused
        assert {"operation_schema", "operation_fields"} <= data.keys()
        assert data["operation_fields"] == {operation: contracts[operation]}
        schema = data["operation_schema"]
        assert set(schema["properties"]) == {"operation", *contracts[operation]["allowed"]}
        assert schema["properties"]["operation"]["const"] == operation
        groups = command_table()["alternatives"].get(operation, [])
        assert schema.get("oneOf", []) == [{"required": group} for group in groups]
        refs = re.findall(r'"\$ref":\s*"#/\$defs/([^"]+)"', json.dumps(schema))
        assert set(refs) == set(schema["$defs"])
        sizes[operation] = len(json.dumps(focused, indent=1).encode("utf-8"))
    (tmp_path / "schema-sizes.json").write_text(json.dumps(sizes), encoding="utf-8")
    assert main(["schema", "show", "COMMITTEE_SUBMT"], serve=lambda _: 99) == 1
    assert json.loads(capsys.readouterr().out)["failure_code"] == "local_client.operation_unknown"
    values = {
        "network_enabled": "true",
        "evidence_documents_per_issuer": "3",
        "evidence_setup": "--acquire-sec --entities AAPL --network-consent --install",
        "usage_reading_enabled": "false",
        "committee_daily_enabled": "true",
        "analyst_reads_mode": "SUBAGENTS",
        "analyst_reads_bundles": "3",
        "data_issue_option_id": "recoverable_quarantine",
        "feature_factor_id": "fixture_factor",
        "input_pinned": "true",
        "model_id": "fixture_model",
        "strategy_package_id": "fixture_strategy",
        "task_id": str(uuid4()),
        "automation_enabled": "true",
        "automation_package_ids": '["a-package"]',
        "decision_id": str(uuid4()),
        "decision_answer": "approve",
        "record_id": str(uuid4()),
        "record_word": "adopted",
    }
    names = {op: command for command, ops in COMMANDS.items() for op in ops}
    digest = fixture_digest("person-only operation")
    for operation in sorted(PERSON_ONLY):
        if GRAMMAR[operation].internal:
            assert operation not in names
            answer = client.LocalResearchClient(live.workspace).request(
                {
                    "operation": operation,
                    **{
                        name: True if name == "input_pinned" else values.get(name, digest)
                        for name in fields(operation)[0]
                    },
                }
            )
            assert "human" in (refusal_code(answer) or ""), (operation, answer)
            continue
        noun, verb = names[operation]
        shown = GRAMMAR[operation].positional
        arguments = [
            part
            for name in sorted(fields(operation)[0])
            if name != shown
            for part in (f"--{flag_name(name)}", values.get(name, digest))
        ] + ([values.get(shown, digest)] if shown in fields(operation)[0] else [])
        code, body, _ = _inprocess_cli(live.workspace, noun, verb, *arguments, capsys=capsys)
        assert body["outcome"] == "REFUSED", (operation, body)
        if operation == "DECISION_ANSWER":
            assert (body["failure_code"], body["next_action"]) == (
                "door.person_required",
                "ASK_THE_PERSON",
            ), body
        else:
            assert "human" in body["failure_code"], (operation, body)


def test_every_door_whose_way_on_reruns_a_plan_resumes_its_stopped_task() -> None:
    """Control: Every door whose way on reruns plan resumes its stopped task."""

    from alphalattice.control.product_host.maintenance import data_update

    reruns = rerun_refusal_codes()
    assert reruns == {
        "workspace_data_update.retry_not_due",
        "workspace_data_update.source_access_not_admitted",
        "workspace_preparation.source_access_not_admitted",
    }
    owner = data_update.WorkspaceDataUpdateApplication
    for code in reruns:
        if code == "workspace_data_update.retry_not_due":
            pass
        elif code.startswith("workspace_data_update."):
            assert owner.resumes(code), code
        else:
            assert code.startswith("workspace_preparation."), code


def test_no_newer_plan_and_no_admitted_task_waits_behind_an_update_that_has_not_ended() -> None:
    """No newer plan and no admitted task waits behind an update that has not ended."""

    from alphalattice.interface.local_application import cli_contract

    # The preparation refuses a new preparation by name while any Task is unfinished
    # (`workspace_preparation.finish_or_recover_existing_task`); the updates answer theirs.
    # A research update's own data plan is sealed into its own Task, never a waiting one's.
    # The update that waits answers whatever target was asked: its match names the package alone.
    # The automation attends what it admitted: a deferral at its retry time, a later session
    # once its resumed update publishes, and a package refused while the inputs were held.
    # A refusal for the inputs names their state and the request that settles them.
    words = cli_contract.refusal_words(
        "strategy_score.workspace_inputs_not_ready:DATA_REVIEW_PENDING"
    )
    assert "DATA_REVIEW_PENDING" in words["detail"] and "data-update plan" in words["detail"]


@pytest.mark.parametrize(
    ("code", "detail", "chinese"),
    (
        (
            "data.empty_payload",
            "The provider returned no daily price history for a listing in the requested period, "
            "so no bars were admitted. Read the data update's current record for the affected "
            "listing and period. Retry the same approved update later when the source history "
            "is available.",
            "提供方没有返回某个标的在所请求期间的每日价格历史\uff0c因此没有准入任何行情记录。"
            "请读取数据更新的当前记录\uff0c查明受影响的标的和期间。待来源历史可用后\uff0c重试同一个"
            "已获批准的更新。",
        ),
        (
            "data.sanitizer.corrupted_payload",
            "The provider price history failed the Data owner's validation and was not admitted. "
            "Read the update's current record for the affected listing. Retry the same approved "
            "update later after the source is corrected, or preview a new membership change "
            "excluding that listing and have a person approve it separately. A new exclusion "
            "does not discharge an earlier formation obligation.",
            "行情提供方的价格历史未通过数据模块的验证\uff0c没有准入。请读取更新的当前记录\uff0c查明受影响的"
            "标的。待来源修正后\uff0c重试同一个已获批准的更新\uff1b也可以预览排除该标的新成员变更\uff0c由人"
            "另行批准。"
            "新排除不会解除已有的组合形成义务。",
        ),
        (
            "workspace_data_update.transition_not_verified",
            "The approved stock-list change could not be verified: the active membership is "
            "neither the one it approved nor one its own run recorded or the gateway's admission "
            "derives from it, or its prior Panel or approved candidate document changed. Nothing "
            "ran. The research and history already recorded stay readable; to keep updating, "
            "prepare a new workspace from the current source. Never edit a stored approval.",
            "已获批准的股票清单变更无法核验\uff1a当前生效的成员既不是它批准的成员\uff0c也不是它自身运"
            "行所记录、或网关准入从中派生的成员\uff1b或者此前的面板或已批准的候选文件已经改变。没"
            "有执行任何操作。已记录的研究和历史仍可读取\uff1b要继续更新\uff0c请从当前来源准备一个新的"
            "工作区。不要修改已存储的批准记录。",
        ),
    ),
)
def test_data_history_stops_have_installed_words_and_preserve_the_owners_way(
    code: str, detail: str, chinese: str
) -> None:
    """Data-history refusals keep bilingual owner words and offers beside optional metadata."""
    from alphalattice.control.product_host.composition.task_recovery import stop_detail
    from alphalattice.interface.local_application import cli_contract

    request = {"show": {"operation": "DATA_UPDATE_READBACK"}}
    bare = {"status": "REFUSED", "failure_code": code}
    worded = cli_contract.worded_refusal(bare)
    info = worded.pop("error_info", None)
    assert (info["category"], info["domain"], info["reason"]) == (
        "FAILED_PRECONDITION",
        code.partition(".")[0],
        code,
    )
    assert info["message_id"] == "protocol.error.summary" and code in info["message"]
    assert info["field_violations"] == []
    assert worded == {
        **bare,
        "detail": detail,
        "next_action": "DATA_UPDATE_READBACK",
    }
    assert cli_contract.refusal_problem(worded) is None
    offered = cli_contract.worded_refusal({**bare, "next_requests": request})
    assert offered.pop("error_info", None) == info
    assert offered == {**bare, "detail": detail, "next_requests": request}
    assert cli_contract.refusal_problem(offered) is None
    if code.startswith("data."):
        for kind in (
            "workspace_preparation",
            "workspace_data_update",
            "research_input_capture",
        ):
            assert stop_detail(kind, code, "TASK_CONTROL") == detail
    for language, expected in (("en", detail), ("zh", chinese)):
        token = cli_contract.ANSWER_LANGUAGE.set(language)
        try:
            assert cli_contract.worded(detail) == expected
        finally:
            cli_contract.ANSWER_LANGUAGE.reset(token)
    token = cli_contract.ANSWER_LANGUAGE.set("zh")
    try:
        for source_detail, translated in (
            ("The provider price history failed validation.", "行情提供方的价格历史未通过验证。"),
            ("The provider price history could not be read.", "无法读取行情提供方的价格历史。"),
            ("The source failure cause was not recorded.", "没有记录来源失败的原因。"),
            ("Provider price history", "提供方价格历史"),
        ):
            assert cli_contract.worded(source_detail) == translated
    finally:
        cli_contract.ANSWER_LANGUAGE.reset(token)


@pytest.mark.proves("local_application.a_terminals_line_goes_where_its_folder_says")
def test_a_line_that_names_no_workspace_goes_to_the_one_that_stands_there(
    tmp_path: Path, monkeypatch: Any, capsys: Any, fake_host: Any
) -> None:
    """Any line goes there and says so once. Where none stands, what is asked is kept outside the
    folder and work opens the project's own. What the person alone decides is refused and names
    it, or what makes one; several are named, each with the line to type."""
    from alphalattice.interface.local_application import cli, thin_cli

    for name in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"):
        monkeypatch.delenv(name, raising=False)
    project = tmp_path.resolve() / "first folder"
    mine, older = project / "alphalattice-workspace", project / "workspaces" / "older"

    def typed(*line: str) -> dict[str, Any]:
        cli.main([*line], serve=lambda _: 99)
        return json.loads(capsys.readouterr().out.strip().splitlines()[-1])

    mine.mkdir(parents=True)
    monkeypatch.chdir(project)
    begun: list[Path] = []

    def start(at: Path) -> thin_cli.HostStartOutcome:
        begun.append(at)
        return thin_cli.HostStartOutcome.REFUSED if len(begun) == 1 else READY

    READY = thin_cli.HostStartOutcome.READY
    monkeypatch.setattr(cli, "start_host", start)
    first, asked = project / "workspaces" / "my-research", question_homes(project)[0]
    assert typed("task", "list")["context"]["workspace_from"] == "FOLDER"
    assert fake_host.workspaces.pop() == asked and not begun
    new = ("strategy", "new", "mine")
    assert typed(*new)["failure_code"] == "local_client.service_not_running"
    assert typed(*new)["failure_code"] == "local_client.plugin_unavailable"
    assert begun == [first] * 2 and not fake_host.workspaces
    none = typed("strategy", "activate", "mine")
    assert none["failure_code"] == "local_client.workspace_unbound" and not fake_host.workspaces
    assert str(project) in none["detail"] and "alphalattice" in none["detail"]
    assert " serve`" in none["detail"]
    (mine / "research-workspace.json").write_text("{}", encoding="utf-8")
    for folder, line in ((project, ("task", "list")), (mine, ("analyze", "look", "KO"))):
        monkeypatch.chdir(folder)
        read = typed(*line)
        assert fake_host.workspaces.pop() == mine
        assert (read["context"]["workspace_from"], str(mine) in read["read_here"]) == (
            "FOLDER",
            True,
        )
    assert "read_here" not in typed("--workspace", str(mine), "task", "list")
    fake_host.workspaces.clear()
    rows = ("analyze", "table", "SELECT 1 AS one", "--steps", '[{"do": "count"}]')
    for line in ((*rows, "--save-as", "mine"), ("data", "take", "KO")):
        assert str(mine) in typed(*line)["read_here"] and fake_host.workspaces.pop() == mine
    for line in (("strategy", "activate", "mine"), ("network", "set")):
        changed = typed(*line)
        assert changed["failure_code"] == "local_client.workspace_unbound", changed
        assert str(mine) in changed["detail"] and [*changed["next_commands"]] == [mine.name]
    assert not fake_host.workspaces
    assert str(mine) in typed(*rows)["read_here"]
    fake_host.workspaces.clear()
    link = tmp_path.resolve() / "link"
    if os.name == "nt":  # a junction needs no privilege, as a symlink would
        __import__("_winapi").CreateJunction(str(project), str(link))
    else:
        link.symlink_to(project, target_is_directory=True)
        monkeypatch.setenv("PWD", str(link))
    monkeypatch.chdir(link)
    linked = typed("task", "list")
    assert "through a link" in linked["detail"] and str(mine) in linked["next_commands"][mine.name]
    monkeypatch.setenv("PWD", str(project))
    older.mkdir(parents=True)
    (older / "research-workspace.json").write_text("{}", encoding="utf-8")
    monkeypatch.chdir(project)
    for given, line in (
        (False, ("task", "list")),
        (True, ("task", "list")),
        (True, ("serve",)),
    ):
        several = typed(*(("--workspace", ".") if given else ()), *line)
        assert [*several["next_commands"]] == [mine.name, older.name]
        for one, again in zip((mine, older), several["next_commands"].values(), strict=True):
            assert str(one) in again and again.endswith(" ".join(line)) and " . " not in again
    assert not fake_host.workspaces


def test_the_global_options_are_read_anywhere_on_the_line(
    tmp_path: Path, monkeypatch: Any, capsys: Any, fake_host: Any
) -> None:
    """The global options are read anywhere on the line."""

    from alphalattice.interface.local_application import cli, cli_contract, example_host

    seen = fake_host.workspaces
    fake_host.answer = lambda document: {"status": "OK", "task_id": document["task_id"]}
    fake_host.raw = b"{}"

    task = str(uuid4())
    after = ["study", "show", task, "--view", "full", "--workspace", str(tmp_path)]
    assert cli.main(after, serve=lambda _: 99) == 0
    answer = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    read = {"operation": "EXPERIMENT_READBACK", "task_id": task}
    assert answer["data"] == {"status": "OK", "task_id": task, "read_request": read}, answer
    assert seen == [tmp_path]
    # Outside a bound session, wherever this runs, the person's own is refused by name and
    # nothing is sent.
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    assert cli.main(["strategy", "activate", "mine"], serve=lambda _: 99) == 1
    refused = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert refused["failure_code"] == "local_client.workspace_unbound", refused
    assert "--workspace" in refused["detail"] and seen == [tmp_path]
    # A command that runs without an action reads them too, and its mistyped option is named.
    opened: list[str] = []

    def open_example(*_: Any, **__: Any) -> int:
        opened.append(cli_contract.ANSWER_LANGUAGE.get())
        return 0

    monkeypatch.setattr(example_host, "open_example", open_example)
    assert cli.main(["demo", "--no-browser", "--lang", "zh"], serve=lambda _: 99) == 0
    for line, named in (
        (["demo", "--no-bowser"], "alphalattice demo --help"),
        (["search", "docs", "what fell most", "--viwe", "full"], "alphalattice search docs --help"),
    ):
        with pytest.raises(SystemExit) as ended:
            cli.main(line, serve=lambda _: 99)
        assert ended.value.code == cli_contract.EXIT_CODES["INVALID_INPUT"] and opened == ["zh"]
        assert named in capsys.readouterr().out


def test_a_compact_answer_holds_its_next_requests_to_the_read(
    tmp_path: Path, monkeypatch: Any, capsys: Any, fake_host: Any
) -> None:
    """A compact answer holds its next requests to the read."""

    from alphalattice.interface.local_application import cli, client
    from alphalattice.interface.local_application.cli_contract import (
        ANSWER_LANGUAGE,
        error_projection,
    )

    offered = {f"show_{i}": {"operation": "STATUS", "task_id": str(uuid4())} for i in range(200)}
    tasks = [
        {
            "task_id": str(uuid4()),
            "next_requests": {"recover": {"operation": "RECOVER", "task_id": str(uuid4())}},
        }
        for _ in range(60)
    ]
    body = {"status": "OK", "tasks": tasks, "next_requests": offered}
    fake_host.answer = body

    def answer(*extra: str) -> tuple[int, dict[str, Any]]:
        cli.main(["--workspace", str(tmp_path), "task", "list", *extra], serve=lambda _: 99)
        line = capsys.readouterr().out.strip().splitlines()[-1]
        return len(line.encode("utf-8")), json.loads(line)

    size, compact = answer()
    kept = compact["next_requests"]
    assert size <= client.COMPACT_ANSWER_BYTES, size
    # The owner's first, in its order.
    assert set(kept) == set(list(offered)[: len(kept)]) == set(compact["next_commands"])
    assert compact["next_left"] == {"count": 200 - len(kept), "list": "--list-next"}

    whole = answer("--list-next", "--view", "full")[1]["data"]
    listed = {**whole["next_commands"], **(whole["next_templates"] or {})}
    assert len(listed) == 260
    paged: dict[str, str] = {}
    start: str | None = None
    while True:
        size, page = answer("--list-next", *(("--next-from", start) if start else ()))
        assert size <= client.COMPACT_ANSWER_BYTES and page["next_commands"] is None, size
        assert not set(paged) & set(page["data"]["next_commands"])
        paged.update(page["data"]["next_commands"])
        if page["next_left"] is None:
            break
        start = page["next_left"]["list"].rsplit(" ", 1)[1]
    # Each listed once; a full view's command carries --view full and whole ids.
    assert set(paged) == set(listed)
    # Each page holds to the read whatever length the workspace path adds: next_left's
    # key was left out of a page's room, a page one byte over at one temporary path's length.
    for pad in (1, 16, 32, 64, 128, 160):
        command = ["--workspace", str(tmp_path / ("w" * pad)), "task", "list", "--list-next"]
        cli.main(command, serve=lambda _: 99)
        line = capsys.readouterr().out.strip().splitlines()[-1]
        assert len(line.encode("utf-8")) <= client.COMPACT_ANSWER_BYTES, pad
    refused = answer("--next-from", "3")[1]
    assert (refused["outcome"], refused["failure_code"]) == (
        "INVALID_INPUT",
        "local_client.next_from_invalid",
    ), refused

    corrected = {
        "operation": "COMMITTEE_SUBMIT",
        "update_task_id": str(uuid4()),
        "committee_role": "PM",
        "committee_key": "floor-test-key",
        "committee_message": {
            "kind": "RULING",
            "text": "请保留。" * 1000,  # the longest a message may be
            "reply_to": "M6",
            "outcome": "ADOPT",
        },
    }
    fake_host.answer = {
        "status": "REFUSED",
        "failure_code": "committee.message_refused:REPLY_TO",
        "detail": "This floor has a corrected request.",
        "next_action": "SEND_THE_CORRECTED_MESSAGE",
        "next_templates": {"corrected": corrected},
    }
    size, printed = answer()
    assert size <= client.PRINTED_BYTES, size
    assert printed["next_templates"]["corrected"] == corrected
    assert "next_templates" not in printed["data"]
    # A repair too long to print beside its refusal is named whole and saved whole, never cut.
    rare = chr(0x20000)  # a Chinese character that prints as two escapes
    long = corrected | {"committee_message": corrected["committee_message"] | {"text": rare * 4000}}
    refusal = fake_host.answer
    fake_host.answer = refusal | {"next_templates": {"corrected": long}}
    saved = tmp_path / "refused-floor-message.json"
    for view in ((), ("--view", "compact"), ("--view", "summary")):
        size, short = answer(*view)
        assert size <= client.PRINTED_BYTES, (view, size)
        assert not short["next_templates"] and rare not in json.dumps(
            short["data"], ensure_ascii=False
        ), view
        assert short["data"]["detail"] == refusal["detail"], view
        assert any(name.startswith("next_templates") for name in short["omitted_sections"]), view
    assert "--output" in answer()[1]["full_response"]
    # A list page names it too, beside the entries that fit, and the next page goes on.
    show = {"operation": "STATUS", "task_id": str(uuid4())}
    fake_host.answer |= {"next_requests": {"note": long, "show": show}}
    size, page = answer("--list-next")
    assert size <= client.PRINTED_BYTES, size
    assert set(page["data"]["next_commands"]) == {"show"} and not page["data"]["next_templates"]
    assert page["next_left"] is None and "--output" in page["full_response"]
    left = {"next_commands.note", "next_commands.corrected", "next_templates.corrected"}
    assert set(page["omitted_sections"]) == left
    listed = answer("--list-next", "--view", "full")[1]["data"]
    assert listed["next_templates"]["corrected"] == long
    size, page = answer("--list-next", "--next-from", "3")  # the repair is first on its page
    assert size <= client.PRINTED_BYTES, size
    assert page["omitted_sections"] == ["next_templates.corrected"]
    assert not page["data"]["next_commands"] and not page["data"]["next_templates"]
    fake_host.answer = refusal | {"next_templates": {"corrected": long}}
    size, short = answer("--output", str(saved))
    assert size <= client.PRINTED_BYTES, size
    assert json.loads(saved.read_text(encoding="utf-8"))["next_templates"]["corrected"] == long
    correction = tmp_path / "floor-repair.json"
    correction.write_text(json.dumps(printed["next_templates"]["corrected"]), encoding="utf-8")
    fake_host.answer = {"status": "COMMITTEE_MESSAGE_ACCEPTED", "message_id": "M7"}
    assert (
        cli.main(
            [
                "--workspace",
                str(tmp_path),
                *request_line(printed["next_templates"]["corrected"], correction),
            ],
            serve=lambda _: 99,
        )
        == 0
    )
    assert fake_host.sent[-1] == corrected
    capsys.readouterr()

    long_key = "中" * 8000
    offered = {
        "show": {"operation": "STATUS", "task_id": str(uuid4())},
        "note": {
            "operation": "GOAL_NOTE",
            "goal_id": str(uuid4()),
            "goal_statement": {
                "statement_id": "review",
                "kind": "CONCLUSION",
                "attribution": "Analyst",
                "text": "中" * 6000,
                "disposition": "OPEN",
            },
        },
    }
    for status, format in ((s, f) for s in ("OK", "REFUSED") for f in ("json", "yaml")):
        body = {
            "status": status,
            "payload": "x" * 1100000,
            long_key: True,
            "owner_hash": "b" * 64,
            "next_requests": offered,
            "read_request": {"operation": "TASKS"},
        }
        if status == "REFUSED":
            body.update(failure_code="goal.not_found", detail="missing", next_action="READ_GOALS")
        fake_host.answer, fake_host.raw = body, json.dumps(body, indent=1).encode()
        saved = tmp_path / f"summary-{status}.{format}"
        size, summary = answer("--view", "summary", "--output", str(saved), "--format", format)
        assert summary["representation"] == "alphalattice.read-summary.v1"
        assert size <= 32768 and summary["message_id"] == "read.summary"
        # Each part left out by name, the names held to their share: the over-long key counted.
        assert "payload" in summary["omitted_sections"] and summary["omitted_left"] == 1
        # The step and its commands lead the summary, ahead of its preamble.
        assert list(summary)[:3] == ["status", "next_action", "next_commands"]
        assert list(summary).index("next_commands") < list(summary).index("timing")
        assert summary["full_answer"] == {"file": str(saved.resolve())}
        assert summary["next_requests"]["show"] == offered["show"]
        assert "note" not in summary["next_requests"]
        assert summary["next_page"]["full_answer"] == summary["full_answer"]
        assert "error_info" not in summary["data"]  # a refusal without one reads as before
        assert client.saved_answer(saved)["answer"] == body
        before, sent = saved.read_bytes(), len(fake_host.sent)
        if format == "json":
            # The transport's whole value, not a projection, a line a part so a search ends.
            assert before == client.saved_answer_json(body)
        command = ["--view", "summary", "answer", "show", "--file", str(saved)]
        command += ["--section", long_key]
        assert cli.main(command, serve=lambda _: 99) == 0
        line = capsys.readouterr().out.strip().splitlines()[-1]
        assert len(line.encode()) <= 32768 and json.loads(line)["full_answer"]["file"] == str(saved)
        assert saved.read_bytes() == before and len(fake_host.sent) == sent
    # A registered refusal that fits prints whole, its error_info over its share included; an
    # oversized one keeps its category, reason, words and whole leading field paths in both views
    # and in Chinese; the saved answer keeps every violation.
    refused = {
        "status": "REFUSED",
        "failure_code": "local_client.request_invalid",
        "next_requests": {"show": offered["show"]},  # whole offers within their own share
    }
    for view, lang, count in (
        ("compact", "en", 40),
        ("compact", "en", 600),
        ("summary", "zh", 600),
    ):
        paths = [{"field": ["positions", i, "w" * 60]} for i in range(count)]
        language = ANSWER_LANGUAGE.set(lang)
        try:
            fake_host.answer = refused | error_projection(
                {**refused, "error_info": {"field_violations": paths}}
            )
        finally:
            ANSWER_LANGUAGE.reset(language)
        fake_host.raw, saved = (
            json.dumps(fake_host.answer).encode(),
            tmp_path / f"refused-{view}-{count}.json",
        )
        size, shown = answer("--view", view, "--lang", lang, "--output", str(saved))
        info, whole = shown["data"]["error_info"], fake_host.answer["error_info"]
        assert (
            size <= 32768
            and saved.read_bytes() == client.saved_answer_json(fake_host.answer)
            and "show" in shown["next_requests"]
        )
        if count == 40:  # about 10 KiB, over its 8 KiB share: the whole answer still fits
            assert len(json.dumps(whole)) > client.ERROR_INFO_BYTES
            assert info == whole and shown["error_info"] == whole
            continue
        head = ("category", "domain", "reason", "message_id", "message")
        assert [info[key] for key in head] == [whole[key] for key in head]
        kept, left = info["field_violations"], info["field_violations_left"]
        assert kept and kept == whole["field_violations"][: len(kept)]
        assert left["count"] == count - len(kept)
        assert (
            client.answer_part(client.saved_answer(saved)["answer"], left["section"])["value"]
            == (whole["field_violations"][len(kept) :])
        )
        assert lang == "en" or "无效" in kept[0]["message"]
    code, shown, raw = _inprocess_cli(
        tmp_path, "--view", "summary", "schema", "show", "GOAL_SUBMIT", capsys=capsys
    )
    assert code == 0
    assert len(raw.strip().splitlines()[-1].encode()) <= 32768 and shown["full_answer"]
    questions = [{"question_code": "network.daily_updates", "detail": "x" * 2000}]
    for field in ("padding", "summary", "result"):
        fake_host.answer = {"status": "OK", field: "x" * 30000, "person_questions": questions}
        size, priority = answer("--view", "summary")
        assert size <= 32768 and priority["data"]["person_questions"] == questions
    fake_host.answer = {
        "status": "OK",
        "task_id": str(uuid4()),
        "next_requests": {"note": offered["note"]},
    }
    size, oversized = answer("--view", "summary")
    assert size <= 32768 and not oversized["next_requests"]
    assert oversized["full_answer"] == {"request": {"operation": "TASKS"}}
    presentation = tmp_path / "presentation.json"
    presentation.write_text(json.dumps(oversized), encoding="utf-8")
    sent = len(fake_host.sent)
    code, rejected, _ = _inprocess_cli(
        tmp_path, "study", "show", "--from", str(presentation), capsys=capsys
    )
    assert code == 1 and rejected["failure_code"].startswith(
        "local_client.compact_reference_requires_full_response:"
    )
    assert len(fake_host.sent) == sent
    presentation.write_bytes(json.dumps({"representation": oversized["representation"]}).encode())
    code, rejected, _ = _inprocess_cli(
        tmp_path, "answer", "show", "--file", str(presentation), capsys=capsys
    )
    assert code == 1
    assert rejected["failure_code"] == "local_client.saved_answer_incomplete"
    stream = TextIOWrapper(BytesIO(b'{"operation":"TASKS"}'))
    monkeypatch.setattr(sys, "stdin", stream)
    sent = len(fake_host.sent)
    for args in (("goal", "open", "--file", "-"),):
        with pytest.raises(SystemExit) as stop:
            cli.main(["--view", "summary", *args], serve=lambda _: 99)
        refusal = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert stop.value.code == 1 and refusal["failure_code"] == "local_client.usage_invalid"
        assert "--output PATH" in refusal["usage_error"]["observed"]
        assert "command" not in refusal["full_answer"]
        assert stream.tell() == 0 and len(fake_host.sent) == sent
    with pytest.raises(SystemExit):
        cli.main(
            ["--view", "summary", "--lang", long_key, "goal", "open", "--file", "-"],
            serve=lambda _: 99,
        )
    line = capsys.readouterr().out.strip().splitlines()[-1]
    assert len(line.encode()) <= 32768
    assert "command" not in json.loads(line)["full_answer"]
    assert stream.tell() == 0 and len(fake_host.sent) == sent
    for language in ("en", "zh"):
        size, summary = answer("--view", "summary", "--lang", language)
        assert any("\u4e00" <= c <= "\u9fff" for c in summary["summary_detail"]) == (
            language == "zh"
        )
        full = answer("--view", "full", "--lang", language)[1]
        notice = next(n for n in full["deprecations"] if n["entry"] == "view:full")
        assert notice["message_id"] == "read.legacy_full_deprecated"
        assert any("\u4e00" <= c <= "\u9fff" for c in notice["reason"]) == (language == "zh")
        assert full["data"]["next_requests"] == fake_host.answer["next_requests"]


@pytest.mark.proves("local_application.an_ended_host_is_answered_by_its_breach")
def test_a_refusal_leaves_with_words_and_a_way_on(capsys: Any, tmp_path: Path) -> None:
    """Owner-supplied words and routes stay exact when registered metadata is added."""

    from alphalattice.interface.local_application.cli_contract import (
        ANSWER_LANGUAGE,
        refusal_problem,
        worded_refusal,
    )
    from alphalattice.interface.local_application.cli_contract import (
        worded as translated,
    )
    from alphalattice.interface.local_application.web import AdmittedRequest, LocalWebApplication

    bare = {"status": "REFUSED", "failure_code": "goal.not_found"}
    assert refusal_problem(bare) == "refusal goal.not_found lacks words and a way on"
    worded = worded_refusal(bare)
    assert worded["detail"].startswith("No goal in this workspace has that id")
    assert worded["next_action"] == "COPY_THE_GOAL_ID_FROM_THE_GOAL_LIST"
    assert refusal_problem(worded) is None
    panel_code = "workspace_data_update.panel_binding_mismatch"
    panel_bare = {"status": "REFUSED", "failure_code": panel_code, "detail": None}
    panel_words = worded_refusal(panel_bare)
    assert panel_words["status"] == "REFUSED" and panel_words["failure_code"] == panel_code
    assert panel_words["next_action"] == "DATA_UPDATE_READBACK"
    assert refusal_problem(panel_words) is None
    binding = worded_refusal(
        {"status": "REFUSED", "failure_code": "research_update.features_binding_invalid"}
    )
    assert "feature" in binding["detail"] and "plan" in binding["detail"]
    assert binding["next_action"] == "READ_UPDATE_AND_PLAN_AGAIN"
    assert refusal_problem(binding) is None
    language = ANSWER_LANGUAGE.set("zh")
    try:
        assert translated(binding["detail"]) != binding["detail"]
    finally:
        ANSWER_LANGUAGE.reset(language)
    panel_request = {"show": {"operation": "DATA_UPDATE_READBACK"}}
    panel = worded_refusal(
        {
            **panel_bare,
            "next_requests": panel_request,
        }
    )
    assert panel["status"] == "REFUSED" and panel["failure_code"] == panel_code
    assert panel["detail"] == (
        "The current Panel does not match the data binding required for this update. "
        "Read the data update's current record and the input state it reports; resolve "
        "that condition before planning the update again."
    )
    assert panel["detail"] == panel_words["detail"]
    assert panel["next_requests"] == panel_request
    assert refusal_problem(panel) is None
    for field in ("experiment.output_workspace", "experiment.universe_handle"):
        code = "factor_research.handoff_authority_field_mismatch:" + field
        handoff = worded_refusal({"status": "REFUSED", "failure_code": code})
        assert handoff["failure_code"] == code
        assert handoff["detail"] == (
            f"A Factor handoff fixes `{field}` of the Alpha study it opens: its kind, data, "
            "workspaces and publication intent come from the Factor study, and its universe is "
            "that study's or a declared sample of it. Leave the field out, or write the value "
            "`expected` gives, and plan again."
        )
        assert handoff["next_action"] == "EDIT_DECLARATION_AND_PLAN"
        assert refusal_problem(handoff) is None
    ended = "spawn.tree_memory_limit"
    assert cli.delivery_lost(["task", "show", "01a2"], cli.DeliveryLost(ended, tmp_path, 1.0)) == 4
    answer = json.loads(capsys.readouterr().out)
    assert (answer["outcome"], answer["failure_code"]) == ("NO_HOST", ended)
    assert answer["next_action"] == "RECONNECT_AND_INSPECT_SAME_TASK"
    assert "memory budget" in answer["detail"] and "connection" not in answer["detail"]
    stopped = refusal_words(ended, for_stop=True)
    assert (
        "memory budget" in stopped["detail"] and stopped["next_action"] == "READ_THE_RECOVERY_VIEW"
    )

    vague = {**bare, "detail": "A goal was not found.", "next_action": "REPLAN"}
    assert refusal_problem(vague) == "refusal goal.not_found lacks a usable way on"
    owned = {**bare, "detail": "Its owner's words.", "next_requests": {"goals": {}}}
    projected = worded_refusal(owned)
    info = projected.pop("error_info")
    assert (info["category"], info["reason"], info["domain"]) == (
        "NOT_FOUND",
        "goal.not_found",
        "goal",
    )
    assert projected == owned
    assert refusal_problem(owned) == "refusal goal.not_found lacks a usable way on"
    offered = {
        **vague,
        "next_requests": {"task": {"operation": "STATUS", "task_id": str(uuid4())}},
    }
    assert refusal_problem(offered) is None
    unbound = {**vague, "next_requests": {"task": {"operation": "STATUS"}}}
    assert refusal_problem(unbound) == "refusal goal.not_found lacks a usable way on"
    page = "feature_extension.extensions_page_out_of_range:2 of 1"
    assert "(2 of 1)" in worded_refusal({"status": "REFUSED", "failure_code": page})["detail"]
    web = LocalWebApplication()

    @web.route("POST", "/api/raises")
    def raises(_query: Any, _payload: Any) -> object:
        raise ValueError("goal.not_found")

    admitted = AdmittedRequest(web.routes[("POST", "/api/raises")], None, {}, 0, False)
    raised = json.loads(web.dispatch(admitted, b"").body)
    assert raised["refused"] == raised["failure_code"] == "goal.not_found"
    assert (raised["detail"], raised["next_action"]) == (worded["detail"], worded["next_action"])


@pytest.mark.parametrize(
    "case",
    [
        "book",
        "experiment",
        "bound_package",
        "no_document",
        "twice",
        "stdin",
        "unavailable",
        "study",
        "feature",
    ],
)
def test_an_offered_request_reads_its_operation_document_from_file(
    fake_host, tmp_path: Path, capsys, case
) -> None:
    """Declaration routing keeps bound selectors and refuses unsupported or ambiguous sources."""
    saved, declaration, choices = (
        tmp_path / name for name in ("answer.json", "declaration.yaml", "choices.json")
    )
    fake_host.answer = {"status": "OK"}
    file = tmp_path / "none.yaml"
    workspace = ["--workspace", str(tmp_path)]
    if case in {"book", "experiment"}:
        action, operation, field, document = {
            "book": (
                ("strategy-book", "preview"),
                "PLAN",
                "spec",
                {"strategy_package_id": "SYNTHETIC_SINGLE_BOOK", "top_k": 2},
            ),
            "experiment": (
                ("study", "plan"),
                "EXPERIMENT_PLAN",
                "experiment_yaml",
                "experiment:\n  kind: factor.screening-development\n",
            ),
        }[case]
        bound = {"strategy_package_id": "SYNTHETIC_SINGLE_BOOK"} if field == "spec" else None
        offered = {"operation": operation, **({field: bound} if bound else {})}
        saved.write_text(json.dumps({"next_requests": {"preview": offered}}), encoding="utf-8")
        declaration.write_text(
            json.dumps(document) if isinstance(document, dict) else document,
            encoding="utf-8",
            newline="\n",
        )
        seen = fake_host.sent
        assert (
            cli.main(
                [*workspace, *action, "--from", str(saved), "--file", str(declaration)],
                serve=lambda _: 99,
            )
            == 0
        )
        capsys.readouterr()
        assert seen == [{"operation": operation, field: document}]
        return
    if case == "unavailable":
        code, refusal, _ = _inprocess_cli(
            tmp_path, "task", "list", "--save-declaration", str(file), capsys=capsys
        )
        assert (code, refusal["failure_code"]) == (1, "local_client.usage_invalid")
        assert not file.exists()
        assert fake_host.sent == []
        request = tmp_path / "request.json"
        request.write_text(json.dumps({"operation": "TASKS"}), encoding="utf-8")
        code, retired, _ = _inprocess_cli(
            tmp_path,
            "request",
            "--file",
            str(request),
            "--save-declaration",
            str(file),
            capsys=capsys,
        )
        assert (code, retired["status"]) == (1, "REFUSED")
        replacement = retired["next_commands"]["replacement"]
        assert "task list" in replacement and "--save-declaration" not in replacement
        assert fake_host.sent == []
        code, answer, _ = _inprocess_cli(tmp_path, "task", "list", capsys=capsys)
        assert (code, answer["outcome"], fake_host.sent) == (0, "OK", [{"operation": "TASKS"}])
        assert not file.exists()
        return
    if case in {"study", "feature"}:
        command, operation = {
            "study": (["study", "show"], "EXPERIMENT_READBACK"),
            "feature": (["feature", "show", "--task"], "FEATURE_CATALOG_BUILD_READBACK"),
        }[case]
        code = cli.main(
            [*workspace, *command, str(uuid4()), "--save-declaration", str(file)],
            serve=lambda _: 99,
        )
        answer = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert (code, answer["failure_code"]) == (
            1,
            "local_client.operation_has_no_editable_declaration:" + operation,
        )
        assert answer["detail"] and answer["next_action"]
        assert DECLARATION_OPERATION_EXCEPTIONS[operation] and not file.exists()
        assert fake_host.sent == []
        return
    offered = {"operation": "PLAN", "spec": {"strategy_package_id": "SYNTHETIC_SINGLE_BOOK"}}
    document = {"strategy_package_id": "OTHER_PACKAGE"} if case == "bound_package" else {}
    if case == "no_document":
        offered = {"operation": "TASKS"}
    saved.write_text(json.dumps({"next_requests": {"preview": offered}}), encoding="utf-8")
    declaration.write_text(json.dumps(document), encoding="utf-8")
    arguments = ["strategy-book", "preview", "--from", str(saved), "--file", str(declaration)]
    expected = {
        "bound_package": "local_client.bound_reference_override:spec.strategy_package_id",
        "no_document": "local_client.operation_has_no_declaration_file:TASKS",
        "twice": "local_client.field_given_twice:spec",
        "stdin": "local_client.document_multiple_stdin_sources",
    }[case]
    if case == "no_document":
        arguments = [
            "task",
            "list",
            "--from",
            str(saved),
            "--file",
            str(declaration),
        ]
        expected = "local_client.usage_invalid"
    if case == "twice":
        choices.write_text(json.dumps({"spec": {}}), encoding="utf-8")
        arguments += ["--choices", str(choices)]
    if case == "stdin":
        arguments = ["strategy-book", "preview", "--from", "-", "--file", "-"]
    code, answer, _ = _inprocess_cli(tmp_path, *arguments, capsys=capsys)
    assert (code, answer["failure_code"]) == (1, expected), answer
    assert answer["detail"] and answer["next_action"]
    assert fake_host.sent == []


def test_a_bound_session_is_printed_its_commands_clean_and_any_other_the_full_form(
    live: LocalPortfolioWebSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A bound session receives its way-on commands in the clean form."""

    project = _agent_project(tmp_path, project=live.workspace.parent)
    monkeypatch.chdir(project)
    run = _session_cli(monkeypatch, capsys)
    lead = str(uuid4())
    named = ("--workspace", str(live.workspace))
    assert run(*named, "session", "bind", session=lead)[0] == 0

    def printed(body: dict[str, Any]) -> list[str]:
        found: list[str] = []
        pending: list[object] = [body]
        while pending:
            value = pending.pop()
            if isinstance(value, dict):
                pending.extend(value.values())
            elif isinstance(value, list):
                pending.extend(value)
            elif isinstance(value, str) and value.startswith("alphalattice "):
                found.append(value)
        return found

    # An unknown Task is refused with its next requests, each printed as a command.
    asked = ("task", "show", str(uuid4()))
    code, body = run(*asked, session=lead)
    assert code == 2, body
    commands = printed(body)
    assert commands and all("--workspace" not in command for command in commands), commands
    assert "--workspace" not in json.dumps(body)


def test_a_book_review_follows_the_real_book_and_stops_where_evidence_needs_its_source(
    live, tmp_path
) -> None:
    """A book review follows the real book and stops where evidence needs its source."""
    from alphalattice.interface.local_application.client import LocalResearchClient

    package = LocalResearchClient(live.workspace).request({"operation": "CONTROLS"})[
        "strategy_package_id"
    ]
    analysts = live.workspace / "output" / "analysts"  # a road's folders are its workspace's
    code, answer, _ = _cli(
        live.workspace,
        "strategy-book",
        "review",
        "--package",
        package,
        "--dir",
        str(analysts),
        "--max-wait",
        "100",
    )
    data = answer["data"]
    assert answer["outcome"] == "REFUSED" and code != 0, answer
    assert data["status"] == "EVIDENCE_PREREQUISITES_MISSING"
    assert data["step"] == "preparation"
    assert data["checkpoint"]["stopped_at"] == "evidence_preview"
    assert data["failure_code"] == data["checkpoint"]["failure_code"]
    assert data["next_action"] == "SELECT_A_BOOK_AND_ADMIT_ITS_LOCAL_EVIDENCE_PACKAGE"
    assert data["next_requests"]["workspace"]["operation"] == "WORKSPACE_SHOW"
    assert data["next_requests"]["run"]["road_id"] == data["road_id"]
    assert not analysts.exists()


def test_a_command_schema_names_both_admitted_declaration_forms(
    tmp_path: Path, capsys: Any, fake_host: Any
) -> None:
    """A command's schema names its operation and either admitted declaration representation."""
    code, body, _ = _inprocess_cli(tmp_path, "schema", "show", "study", "plan", capsys=capsys)
    assert (code, body["data"]["operation"]) == (0, "EXPERIMENT_PLAN"), body
    assert body["data"]["command"] == "alphalattice study plan"
    assert body["data"]["oneOf"] == [
        {"required": ["experiment_yaml"]},
        {"required": ["experiment_document"]},
    ]
    assert fake_host.sent == []


def test_a_saved_answer_from_stdin_selects_its_read_operation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any, fake_host: Any
) -> None:
    """A saved answer read from stdin selects its own read operation and exact task."""
    task = str(uuid4())
    monkeypatch.setattr(
        sys,
        "stdin",
        TextIOWrapper(BytesIO(json.dumps({"data": {"task_id": task}}).encode("utf8"))),
    )
    _code, answer, _ = _inprocess_cli(tmp_path, "study", "show", "--from", "-", capsys=capsys)
    assert answer["operation"] == "EXPERIMENT_READBACK" and "usage_error" not in answer, answer
    assert fake_host.sent == [{"operation": "EXPERIMENT_READBACK", "task_id": task}]

    legacy = tmp_path / "legacy-answer.json"
    legacy.write_text(
        json.dumps({"next_requests": {"status": {"operation": "STATUS", "task_id": task}}}),
        encoding="utf-8",
    )
    code, refusal, _ = _inprocess_cli(
        tmp_path, "request", "--from", str(legacy), "--action", "status", capsys=capsys
    )
    assert (code, refusal["status"]) == (1, "REFUSED")
    assert f"task show {task}" in refusal["next_commands"]["replacement"]
    from alphalattice.interface.local_application.mcp_stdio import tool_request

    internal = {"operation": "STORAGE_EVIDENCE_REBUILD", "evidence_index_id": "retired-index"}
    legacy.write_text(json.dumps(internal), encoding="utf-8")
    code, refusal, _ = _inprocess_cli(tmp_path, "request", "--file", str(legacy), capsys=capsys)
    tool = refusal["next_requests"]["replacement"]["mcp_tool"]
    assert (code, tool["name"]) == (1, "run")
    assert tool_request(tool["name"], tool["arguments"]) == internal
    assert fake_host.sent == [{"operation": "EXPERIMENT_READBACK", "task_id": task}]


def test_the_option_terminator_keeps_the_following_id_as_an_operand(
    tmp_path: Path, capsys: Any, fake_host: Any
) -> None:
    """The GNU option terminator sends the following identifier as an operand."""
    goal_id = str(uuid4())
    fake_host.answer = {"status": "OK", "goal_id": goal_id}
    code, body, _ = _inprocess_cli(tmp_path, "goal", "show", "--", goal_id, capsys=capsys)
    assert (code, body["data"]["goal_id"]) == (0, goal_id), body
    assert fake_host.sent == [{"operation": "GOAL_SHOW", "goal_id": goal_id}]
    # A strategy watched is named in first place, and a line with its released flag still reads.
    for line in (["mine"], ["--package=mine"], ["--package", "mine"]):
        assert cli.read_line(["strategy", "watch", *line]) == {"strategy_package_id": "mine"}
    assert cli.read_line(["strategy", "watch"]) == {}


def test_choices_require_the_saved_answer_they_fill(
    tmp_path: Path, capsys: Any, fake_host: Any
) -> None:
    """The choices flag requires the saved answer whose offered request it fills."""
    declaration = tmp_path / "goal.yaml"
    code, body, _ = _inprocess_cli(
        tmp_path, "goal", "open", "--choices", str(declaration), capsys=capsys
    )
    assert code == 1 and "--from" in body["usage_error"]["observed"], body
    assert fake_host.sent == []


def test_a_shared_read_schema_names_each_alternative_selector(
    tmp_path: Path, capsys: Any, fake_host: Any
) -> None:
    """A shared read command's schema names each operation and its alternative selector."""
    code, body, _ = _inprocess_cli(tmp_path, "schema", "show", "study", "show", capsys=capsys)
    branches = body["data"]["oneOf"]
    assert (code, body["data"]["operations"]) == (0, [b["operation"] for b in branches]), body
    assert sorted(tuple(b["required"]) for b in branches) == [
        ("experiment_plan_hash",),
        ("task_id",),
    ]
    assert fake_host.sent == []


def test_exclusive_read_selectors_are_refused_before_a_request_is_sent(
    tmp_path: Path, capsys: Any, fake_host: Any
) -> None:
    """A command refuses two mutually exclusive selectors before it sends a request."""
    code, body, _ = _inprocess_cli(
        tmp_path, "study", "show", str(uuid4()), "--plan", "a" * 64, capsys=capsys
    )
    assert code == 1 and "not both" in body["usage_error"]["observed"], body
    assert fake_host.sent == []


@pytest.mark.proves("local_application.a_lead_refusal_names_its_exact_recovery")
def test_a_goal_shown_with_its_saved_declaration_completes_from_that_file(
    tmp_path: Path, capsys: Any, fake_host: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its `complete` is the saved declaration sent from its file, not a request cut from text."""
    saved = tmp_path / "goal-completion.yaml"
    revision = fixture_digest("completion revision")
    complete = {
        "operation": "GOAL_SUBMIT",
        "goal_id": "G",
        "goal_hash": revision,
        "goal_submission": {"outcome": None},
    }
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    fake_host.answer = {
        "status": "GOAL_SHOW",
        "yaml": f"operation: GOAL_SUBMIT\ngoal_id: G\ngoal_hash: {revision}\n",
        "next_requests": {"complete": complete},
    }
    code, body, _ = _inprocess_cli(
        tmp_path, "goal", "show", "G", "--save-declaration", str(saved), capsys=capsys
    )
    assert code == 0 and saved.is_file(), body
    sent = shlex.split(body["next_commands"]["complete"])
    assert "goal submit" in " ".join(sent)
    assert revision in sent and str(saved.resolve()) in sent
    # A file of the submission alone, its goal named by `--goal` (12-22: refused for no goal id).
    alone = tmp_path / "submission.json"
    alone.write_text('{"outcome": "ACHIEVED"}', encoding="utf-8")
    fake_host.sent.clear()
    fake_host.answer = {"status": "COMPLETE", "goal_id": "G"}
    code, body, _ = _inprocess_cli(
        tmp_path,
        "goal",
        "submit",
        "--goal",
        "G",
        "--revision",
        revision,
        "--file",
        str(alone),
        capsys=capsys,
    )
    assert code == 0, body
    assert fake_host.sent == [{**complete, "goal_submission": {"outcome": "ACHIEVED"}}]
    fake_host.sent.clear()
    code, body, _ = _inprocess_cli(
        tmp_path,
        "goal",
        "submit",
        "H",
        "--goal",
        "G",
        "--revision",
        revision,
        "--file",
        str(alone),
        capsys=capsys,
    )
    assert (code, body["failure_code"]) == (1, "local_client.field_given_twice:goal_id"), body
    assert fake_host.sent == []


def test_a_declaration_and_choices_never_give_one_field_twice(
    tmp_path: Path, capsys: Any, fake_host: Any
) -> None:
    """A file and choices cannot silently overwrite the same request field."""
    declaration = tmp_path / "goal.yaml"
    fake_host.answer = {"status": "AVAILABLE", "template": {"title": "A goal"}}
    code, _, _ = _inprocess_cli(
        tmp_path, "schema", "show", "goal", "--save-declaration", str(declaration), capsys=capsys
    )
    assert code == 0
    fake_host.sent.clear()
    offered = tmp_path / "offered.json"
    offered.write_text(
        json.dumps(
            {"next_requests": {"open": {"operation": "GOAL_OPEN", "goal_declaration": None}}}
        ),
        encoding="utf-8",
    )
    choices = tmp_path / "choices.yaml"
    choices.write_text("goal_declaration: {title: twice}\n", encoding="utf-8")
    code, body, _ = _inprocess_cli(
        tmp_path,
        *("goal", "open", "--from", str(offered), "--file", str(declaration)),
        *("--choices", str(choices)),
        capsys=capsys,
    )
    assert (code, body["failure_code"]) == (1, "local_client.field_given_twice:goal_declaration"), (
        body
    )
    assert fake_host.sent == []


@pytest.mark.proves("composition.cli_names_a_closed_output_pipe")
def test_the_cli_names_a_closed_output_pipe(monkeypatch, capsys):
    import io
    import sys

    from alphalattice.control.product_host.composition import entry
    from alphalattice.interface.local_application import cli, cli_invocation

    class ClosedPipe(io.StringIO):
        def write(self, text):
            raise BrokenPipeError("pipe closed")

    with monkeypatch.context() as changed:
        changed.setattr(sys, "stdout", ClosedPipe())
        changed.setattr(cli, "main", lambda *args, **kwargs: print("answer"))
        try:
            code = entry.main([])
        except BrokenPipeError:
            code = None
    assert code is not None and code != 0
    assert "pipe" in capsys.readouterr().err.lower()
    assert not cli_invocation.closed_output_pipe(PermissionError("not a pipe failure"), sys.stdout)
    if sys.platform == "win32":
        import ctypes
        import errno
        import msvcrt
        from types import SimpleNamespace

        with monkeypatch.context() as changed:
            changed.setattr(msvcrt, "get_osfhandle", lambda _: 42)
            changed.setattr(ctypes.windll.kernel32, "GetFileType", lambda _: 3)
            output = SimpleNamespace(fileno=lambda: 1)
            assert cli_invocation.closed_output_pipe(OSError(errno.EINVAL, "closed"), output)
            changed.setattr(ctypes.windll.kernel32, "GetFileType", lambda _: 1)
            assert not cli_invocation.closed_output_pipe(OSError(errno.EINVAL, "other"), output)


@pytest.mark.proves("product_host.a_capability_runs_through_the_door_and_its_projections")
def test_a_capability_runs_over_the_hosts_route_and_its_command_reads_its_schema(
    live: LocalPortfolioWebSession, capsys: pytest.CaptureFixture[str]
) -> None:
    """`plugin list` names each capability from its manifest; a built-in run over the Host's
    route answers its receipt, keyed as the plugin contract keys it; `plugin run` takes its
    options, and its help, from the capability's input schema."""
    from alphalattice.protocols.plugin_contract import CatalogRead

    name, params = (
        "factor.session_dollar_volume",
        {"close_raw": [2.0, 3.0], "volume_raw": [4.0, 5.0]},
    )
    listed = _json(live, "/api/plugins")
    assert listed["status"] == "AVAILABLE"
    row = next(r for r in listed["capabilities"] if r["capability"] == name)
    assert (row["effect_mode"], row["workspace"]) == ("READ_ONLY", False), row
    assert row["input_schema"]["required"] == ["close_raw", "volume_raw"], row
    answer = _json(
        live, "/api/plugins/run", method="POST", payload={"capability": name, "params": params}
    )
    assert live.plugins is not None
    keyed = live.plugins.trusted_spec(name).invoke(
        params, CatalogRead(snapshot_id="lake:1", input_versions={})
    )
    receipt = answer["receipt"]
    assert (answer["status"], receipt["status"], receipt["output"]) == (
        "COMPLETED",
        "ok",
        {"values": [8.0, 15.0]},
    )
    assert receipt["idempotency_key"] == keyed.idempotency_key, answer
    # The route answers a refusal by its code and the capability it names, before any worker.
    from alphalattice.control.product_host.composition import plugin_operations
    from alphalattice.control.product_host.composition.operation_route_families import (
        WorkspaceOperationCall,
    )
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )

    unlisted = PortfolioResearchOperationRequest(
        operation="PLUGIN_INVOKE", capability="factor.not_installed", params={}
    )
    owned = plugin_operations.route(WorkspaceOperationCall(live.operations, unlisted, "HUMAN"))
    assert (owned["failure_code"], owned["capability"]) == (
        "plugin_registry.capability_unlisted",
        "factor.not_installed",
    ), owned
    run = ("plugin", "run", name, "--close-raw", "2", "3", "--volume-raw", "4", "5")
    code, body, _ = _inprocess_cli(live.workspace, *run, capsys=capsys)
    assert (code, body["data"]["receipt"]["output"]) == (0, {"values": [8.0, 15.0]}), body
    documented = live.workspace.parent / "params.json"  # the reference's own form: --params @file
    documented.write_text(json.dumps(params), encoding="utf-8")
    run = ("plugin", "run", name, "--params", f"@{documented}")
    code, body, _ = _inprocess_cli(live.workspace, *run, capsys=capsys)
    assert (code, body["data"]["receipt"]["output"]) == (0, {"values": [8.0, 15.0]}), body
    with pytest.raises(SystemExit) as helped:
        cli.main(
            ["--workspace", str(live.workspace), "plugin", "run", name, "--help"],
            serve=lambda _: 99,
        )
    shown = capsys.readouterr().out
    assert helped.value.code == 0 and "--close-raw NUMBER" in shown and "(required)" in shown, shown
    # A misspelled schema option is refused in the CLI's own envelope; another command's
    # misspelled verb keeps its corrected command, its line parsed as before.
    code, body, _ = _inprocess_cli(
        live.workspace, "plugin", "run", name, "--close-rw", "2", capsys=capsys
    )
    assert (code, body["failure_code"]) == (1, "local_client.usage_invalid"), body
    code, body, _ = _inprocess_cli(live.workspace, "cpu-budget", "shw", capsys=capsys)
    assert code == 1 and body["next_commands"]["correct"].endswith(" cpu-budget show"), body
