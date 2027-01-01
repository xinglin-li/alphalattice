"""Printed commands round-trip through the CLI grammar."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import UUID, uuid4, uuid7

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.project_layout import command_prefix
from alphalattice.interface.local_application import cli, client, tool_lines
from alphalattice.interface.local_application.cli import request_of
from alphalattice.interface.local_application.cli_contract import (
    BOUND_WORKSPACE,
    choices,
    command,
    command_table,
    entry,
    model_judgment_fields,
)
from alphalattice.interface.local_application.portfolio_research import full_request_document
from tests.portfolio_strategy_lab.cli_support import _assert_commands_parse
from tests.structural.refusal_support import door_words, fill_subject

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/run_alphalattice.py"

_AWKWARD = 'it\'s a "quoted" | %PATH% $HOME ~ value ü 中'

_SAMPLES: dict[str, list[Any]] = {
    "string": [_AWKWARD, "@handle", "-leads-with-a-dash", "", "two\nlines"],
    "integer": [7, 0, -3],
    "number": [0.25, -1.5],
    "boolean": [True, False],
    "object": [{"text": _AWKWARD, "at": "@x", "n": 1, "on": True, "items": [1, "two"]}, {}],
    "array": [["one two", "it's", "@x", "-y"], []],
}


def test_every_refusal_and_answer_template_command_parses(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    native_host_services: None,
) -> None:
    """Owner recovery words and generated answer offers use the real CLI parser."""
    # monkeypatch holds sys.path from here, so the retrieval site a parsed command's setup read
    # appends where this checkout has one is gone again at teardown (1207-T1-42).
    monkeypatch.syspath_prepend(tmp_path)
    from alphalattice.control.product_host.research_authoring.model_extensions import (
        ModelExtensions,
    )
    from alphalattice.interface.local_application import cli_contract, native_setup

    table = cli_contract.command_table()
    names = (
        set(table["commands"])
        | {" ".join(pair) for pair in cli.CLIENT_COMMANDS}
        | {"request", "serve"}
    )
    nouns = {name.split()[0] for name in names}
    heads = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    multi = "|".join(
        re.escape(name) for name in sorted(names, key=len, reverse=True) if " " in name
    )

    raw = re.compile(
        rf"(?<![\w.-])(?:alphalattice\s+(?P<full>{heads})|(?P<plain>{multi}))(?![\w.-])"
    )
    tokens = re.compile(r"<[^<>]+>|'(?:[^']|'')*'|\"[^\"]*\"|[^\s,;()]+")
    commands: list[tuple[str, str]] = []

    def filled(text: str) -> str:
        def value(match: re.Match[str]) -> str:
            name = match[1]
            field = name.split(":", 1)[0]
            dummy_id = "00000000-0000-4000-8000-000000000001"
            special = {
                "operation": "STATUS",
                "command": "STATUS",
                "bytes": "21474836480",
                "id": dummy_id,
                "task-id": dummy_id,
                "goal-id": dummy_id,
                "task": dummy_id,
                "component": "G2_R0_TREND",
                "its readback": dummy_id,
                "workspace id": dummy_id,
                "package": dummy_id,
                "verified generation hash": "1" * 64,
                "file": "fixture.yaml",
                "that answer": "answer.json",
                "new directory": "fixture-directory",
                "backup root": "fixture-backups",
                "dir": "fixture-directory",
                "model-id": "fixture_model",
                "output": "answer.json",
                "declaration": "fixture.yaml",
                "study.yaml": "fixture.yaml",
                "spec.json": "fixture.json",
                "hash": "1" * 64,
                "strategy-package-id": "fixture_package",
                "unit": "u01",
                "their words": "Turn the network off.",
            }
            if field in special:
                return shlex.quote(special[field])
            assert field in table["types"], (text, field)
            kinds = table["types"].get(field, [])
            if "object" in kinds:
                return shlex.quote("{}")
            if "array" in kinds:
                return shlex.quote("[]")
            if "boolean" in kinds:
                return "true"
            if "integer" in kinds or "number" in kinds:
                return "2"
            return shlex.quote(
                "1" * 64
                if "hash" in field or "binding" in field
                else "auto"
                if field == "storage_cap_bytes"
                else "fixture_model"
                if field == "model_id"
                else "2026-09-14"
                if field == "portfolio_session"
                else "CRO"
                if field == "agent_role"
                else dummy_id
            )

        return re.sub(r"<([^<>]+)>", value, text).removeprefix("alphalattice ")

    def offered(location: str, text: str) -> None:
        if location.endswith(".how_to_fill") and text.startswith("Read "):
            advice, _, text = text[5:].partition(";")
            commands.extend((location, filled(line.strip("`"))) for line in advice.split(" and "))
        if text.startswith("alphalattice "):
            commands.append((location, filled(text)))
            return
        for match in re.finditer(r"`([^`]+)`", text):
            line = match[1]
            parts = line.split()
            if parts[0] == "alphalattice" or (
                parts[0] in nouns and (len(parts) > 1 or parts[0] in {"request", "serve"})
            ):
                commands.append((location, filled(line)))
        prose = re.sub(r"`[^`]+`", lambda match: " " * len(match[0]), text)

        prose = prose.replace("model check command shown here", "")
        for match in raw.finditer(prose):
            head = match["full"] or match["plain"]
            parser = cli.command_parser(cli._named(head.split()))
            terminal = next(
                part for part in cli.command_parsers(parser) if part.prog == f"alphalattice {head}"
            )
            options = {
                option: action for action in terminal._actions for option in action.option_strings
            }
            tail = tokens.findall(prose[match.end() :])
            parts, index = head.split(), 0
            while index < len(tail):
                token = tail[index]
                if token.startswith("--"):
                    parts.append(token)
                    action = options.get(token.split("=", 1)[0])
                    index += 1
                    if (
                        "=" not in token
                        and (action is None or action.nargs != 0)
                        and index < len(tail)
                        and not tail[index].startswith("--")
                        and tail[index]
                        not in {"and", "or", "then", "with", "to", "which", "before", "after"}
                    ):
                        parts.append(tail[index])
                        index += 1
                elif token.startswith(("<", "'", '"')) or re.fullmatch(
                    r"[A-Z][A-Z0-9_]*|[0-9a-f-]{32,64}", token
                ):
                    parts.append(token)
                    index += 1
                else:
                    break
            commands.append((location, filled(" ".join(parts))))

    def walk(location: str, value: Any) -> None:
        if isinstance(value, str):
            offered(location, value)
        elif isinstance(value, dict):
            for name, inner in value.items():
                walk(f"{location}.{name}", inner)
        elif isinstance(value, list):
            for index, inner in enumerate(value):
                walk(f"{location}[{index}]", inner)

    root = SCRIPT.parents[1] / "src/alphalattice/interface/local_application"
    walk("refusal_words.json", door_words())
    walk("answers.json", json.loads((root / "answers.json").read_text(encoding="utf-8")))
    for host in ("codex", "claude-code"):
        walk(f"doctor.{host}", native_setup.host_readiness(tmp_path, host, None))
    for code, refusal in cli_contract._CLIENT_REFUSALS:
        offered(f"client_refusal.{code}", refusal.detail)
    operations = sorted({op for rows in table["commands"].values() for op in rows})
    requests: dict[str, Any] = {}
    for operation in operations:
        walk(f"schema.{operation}", cli.schema(operation))
        request = {"operation": operation}
        line = cli_contract.command(request, quoting="posix")
        assert line is not None, operation
        commands.append((f"template.{operation}", filled(line)))
        requests[operation] = request
    for name in table["commands"]:
        walk(f"command_schema.{name}", cli.command_schema(name))
    for operation in operations:
        for field in table["inner_required"]:
            if field not in table["fields"][operation]["allowed"]:
                continue
            request = {
                "operation": operation,
                field: {"expected_receipt_hash": "1" * 64},
            }
            requests[f"{operation}.{field}.partial"] = request
            line = cli_contract.command(request, quoting="posix")
            assert line is not None
            commands.append((f"partial.{operation}", filled(line)))
    monkeypatch.setattr(client, "entry", lambda _workspace, _options: ("alphalattice",))
    for listed in (False, True):
        for left in (False, True):
            body = {"next_requests": requests}
            walk(
                f"next_commands.listed={listed}.left={left}",
                client._next_commands(body, tmp_path, listed=listed, left=left),
            )
    walk(
        "model.review_refusal",
        ModelExtensions._review_refusal("dummy_model", ValueError("unreadable")),
    )
    assert len(commands) > len(operations) * 3
    _assert_commands_parse(commands, monkeypatch, capsys)


def test_a_door_refusal_filled_with_its_subject_reads_in_chinese(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Chinese door words preserve subjects, provider needs and unkeyed values."""

    from alphalattice.control.product_host.maintenance.data_update import NETWORK_WORK_WORDS
    from alphalattice.control.workspace_runtime.network_access import set_network_access
    from alphalattice.interface.local_application import cli_contract

    table = door_words()
    templated = [code for code, words in table.items() if "{subject}" in words["detail"]]
    assert templated, "the door's table words no sentence around a subject"

    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    now = datetime.now(UTC)
    set_network_access(tmp_path, enabled=False, now=now)
    keys = [key for key in cli_contract._zh() if key.count("{subject}") >= 2]
    assert keys, "no door sentence takes two subjects"
    # The door's own words are English: one with a message id reads in the answer's language.
    worded = {}
    for code in templated:
        refusal = fill_subject(code + ":{subject}", "2026-09-10")
        worded[code] = refusal, cli_contract.refusal_words(refusal, workspace=tmp_path, now=now)
    token = cli_contract.ANSWER_LANGUAGE.set("zh")
    try:
        for code, (refusal, words) in worded.items():
            detail = words["detail"]
            chinese = cli_contract.envelope(
                operation="PORTFOLIO_UPDATE",
                outcome="REFUSED",
                body={"status": "REFUSED", "failure_code": refusal, "detail": detail},
                elapsed_seconds=0,
            )["detail"]
            assert chinese != detail and "2026-09-10" in str(chinese), (code, chinese)
        session = "2026-09-14"
        unkeyed = "an unkeyed provider need"
        cases = (
            (
                ("DATA", "MEMBERSHIP", "CANDIDATES"),
                f"截至交易日 {session} 缺失的市场数据\uff1b交易日 {session} 的成员来源检查\uff1b"
                f"截至交易日 {session} 的失败候选数据重试",
            ),
            (("HISTORY",), "已准入的完整历史获取"),
            (
                ("REFERENCE", "SECTOR"),
                f"截至交易日 {session} 的 SPY 市场基准\uff1b交易日 {session} 的候选行业来源检查",
            ),
            (
                ("DATA", "UNKEYED", "MEMBERSHIP"),
                f"截至交易日 {session} 缺失的市场数据\uff1b{unkeyed}\uff1b"
                f"交易日 {session} 的成员来源检查",
            ),
        )
        for needs, expected in cases:
            subject = "; ".join(
                NETWORK_WORK_WORDS.get(need, unkeyed).format(session=session) for need in needs
            )
            detail = cli_contract.refusal_words(
                f"research_update.input_source_access_not_admitted:{subject}",
                workspace=tmp_path,
                now=now,
            )["detail"]
            assert cli_contract.worded(detail) == (
                f"研究更新需要{expected}。此工作区已关闭的网络不允许访问数据提供方\uff1b"
                "请由人允许访问\uff08`network set`\uff09\uff0c然后再次运行已保存的计划。"
            ), needs
        for key in keys:
            subjects = [
                "PKG_ONE",
                "PKG_TWO",
                *(f"PKG_{i}" for i in range(3, key.count("{subject}") + 1)),
            ]
            filled = key
            for subject in subjects:
                filled = filled.replace("{subject}", subject, 1)
            chinese = cli_contract.worded(filled)
            assert chinese != filled, key
            assert all(subject in str(chinese) for subject in subjects), chinese
            assert "{subject}" not in str(chinese), chinese
    finally:
        cli_contract.ANSWER_LANGUAGE.reset(token)


@pytest.mark.parametrize(
    "spelling", ["printed", "whole", "short", "ambiguous", "unknown", "relay", "same-ms"]
)
def test_every_printed_command_reads_back_as_the_request_it_came_from(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any, fake_host: Any, spelling: str
) -> None:
    """Printed requests preserve their typed values when the client reads them back."""
    if spelling == "same-ms":
        from alphalattice.control.product_host.composition.reference_prefixes import ReferenceLedger
        from alphalattice.interface.local_application.cli import main

        earlier = uuid7()
        later = UUID(int=earlier.int ^ 1)
        assert earlier.time == later.time
        first, second = str(earlier), str(later)
        ledger = ReferenceLedger(tmp_path)
        args = ["--workspace", str(tmp_path), "task", "list"]
        for task, expected in ((first, first[:12]), (second, second)):
            ledger.record({"task_id": task})
            fake_host.answer = {"status": "OK", "task_id": task}
            assert main(args, serve=lambda _: pytest.fail("unexpected Host launch")) == 0
            answer = json.loads(capsys.readouterr().out)
            assert answer["data"]["task_id"] == expected
            read_back = {"operation": "STATUS", "task_id": answer["data"]["task_id"]}
            client.whole_references(read_back, tmp_path)
            assert read_back["task_id"] == task
        return
    if spelling == "relay":
        _assert_the_same_relay_for_a_compact_id(tmp_path)
        _assert_nested_readback(tmp_path, monkeypatch)
        return
    if spelling != "printed":
        _assert_the_typed_id_readback(tmp_path, spelling)
        return
    misread = []
    read = 0
    seen = set()
    table = command_table()
    assert table["commands"]["portfolio show"] == ["PORTFOLIO_READBACK"]
    assert table["commands"]["declaration convert"] == ["EXPERIMENT_DECLARATION_CONVERT"]
    for request in _offered_shapes():
        line = command(request, prefix=("alphalattice", "--workspace", "W"), quoting="posix")
        primary = None
        if line is None:
            primary = next(name for name in table["primary"] if isinstance(request.get(name), str))
            line = command(
                {**request, primary: None},
                prefix=("alphalattice", "--workspace", "W"),
                quoting="posix",
            )
            assert line is not None
        arguments = shlex.split(line)
        if primary is not None:
            placeholder = f"<{primary}>"
            if placeholder not in arguments:
                continue
            declaration = tmp_path / "the agent's declaration.yaml"
            declaration.write_text(request[primary], encoding="utf-8", newline="\n")
            arguments[arguments.index(placeholder)] = str(declaration)
        read += 1
        back = request_of(arguments[1:])
        expected = (
            model_judgment_fields(request)
            if request["operation"] == "STRATEGY_JUDGE" and request.get("file_kind") == "model"
            else request
        )
        if _same(back) != _same(expected):
            misread.append((line, back))
        for group in table["alternatives"].get(request["operation"], []):
            if all(request.get(field) is not None for field in group):
                seen.add((request["operation"], tuple(group)))
    assert read > 1500 and misread == []
    assert seen == {
        (operation, tuple(group))
        for operation, groups in table["alternatives"].items()
        for group in groups
    }
    status = {"operation": "STATUS", "task_id": "T"}
    task = ["task", "show", "T", "--section"]
    assert request_of([*task, "storage.reclaimable_bytes"]) == {
        **status,
        "status_section": "storage",
    }
    assert request_of([*task, "lifecycle"]) == status

    workspace = tmp_path / "a book's workspace 中"
    request = {"operation": "ACTIVITY_LIST", "after": "@file"}
    prefix = entry(workspace)
    offered = command_prefix()  # the person's command, with this data root
    assert prefix == (*offered, "--workspace", str(workspace.resolve()))
    token = BOUND_WORKSPACE.set(workspace.resolve())
    try:
        assert entry(workspace) == offered
        for initial in (str(workspace), "<new-workspace>"):
            assert entry(initial, full=True) == (*offered, "--workspace", initial)
    finally:
        BOUND_WORKSPACE.reset(token)
    posix = command(request, prefix=prefix, quoting="posix")
    assert posix is not None and shlex.split(posix)[: len(prefix)] == list(prefix)
    assert request_of(shlex.split(posix)[1:]) == request
    powershell = command(
        request, prefix=("C:/My Tools/python.exe", *prefix[1:]), quoting="powershell"
    )
    assert powershell is not None
    if os.name == "nt":  # one line for each of its shells, whichever was asked for
        assert powershell == command(
            request, prefix=("C:/My Tools/python.exe", *prefix[1:]), quoting="posix"
        )
        assert powershell.startswith('C":/My Tools/python.exe" ')
        assert f'"{workspace.resolve()}"' in powershell and powershell.endswith('--after "@@file"')
    else:
        assert powershell.startswith("& 'C:/My Tools/python.exe' ")
        assert "'" + str(workspace.resolve()).replace("'", "''") + "'" in powershell
        assert powershell.endswith("--after '@@file'")

    assert request_of(["network", "set", "--enabled", "true"])["network_enabled"] is True
    assert request_of(["network", "set", "--enabled", "False"])["network_enabled"] is False
    with pytest.raises(client.LocalResearchClientError, match="boolean_invalid"):
        request_of(["network", "set", "--enabled", "flase"])
    # A read's yes-or-no option may stand alone; a setting never turns on by a missing value.
    shown = request_of(["record", "show", "3f9a21bc", "--export"])
    assert (shown["record_id"], shown["record_export"]) == ("3f9a21bc", True)
    with pytest.raises(SystemExit):
        request_of(["network", "set", "--enabled"])
    assert (
        request_of(["bundle", "prepare", "--role", "@@home", "--dir", "B"])["agent_role"] == "@home"
    )
    for said in ('Use $USD, a "unit" of `mine`; 100%', "@Ana agreed"):  # whole, by file or by call
        (tmp_path / "said.txt").write_text(f"{said}\n", encoding="utf-8")
        by_file = [f"{one}=@{tmp_path / 'said.txt'}" for one in ("--person-said", "--asked")]
        yes = {"person_confirmation": {"words": said, "question": said}}
        by_call = tool_lines.line_of("strategy deactivate", yes, None)
        for line in (["strategy", "deactivate", *by_file], by_call):
            relayed = request_of([*line, "momentum"])["person_confirmation"]
            assert (relayed["words"], relayed["question"]) == (said, said)
    listed = tmp_path / "items.yaml"
    listed.write_text("- a\n- b\n", encoding="utf-8")
    assert request_of(["automation", "set", "--enabled", "false", "--packages", "@" + str(listed)])[
        "automation_package_ids"
    ] == ["a", "b"]

    fake_host.answer = {"status": "PLANNED", "plan_hash": "c" * 64}
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    document = {"experiment": {"kind": "factor.screening-development"}}
    task = str(uuid4())
    requests = [
        {
            "operation": "EXPERIMENT_PLAN",
            "research_input_id": "input-1",
            "experiment_document": document,
        },
        {
            "operation": "PORTFOLIO_READBACK",
            "task_id": task,
            "performance": "latest",
            "portfolio_session": "2026-09-10",
        },
        {"operation": "EXPERIMENT_DECLARATION_CONVERT", "experiment_document": document},
    ]
    for request in requests:
        printed = command(request, prefix=("alphalattice", "--workspace", str(tmp_path)))
        assert printed is not None, request
        arguments = shlex.split(printed)[1:]
        if request["operation"] == "PORTFOLIO_READBACK":
            assert arguments[2:] == [
                "portfolio",
                "show",
                task,
                "--performance",
                "latest",
                "--session",
                "2026-09-10",
            ]
        else:
            assert "--file" in arguments
            assert json.loads(arguments[arguments.index("--file") + 1]) == document
        assert cli.main(arguments, serve=lambda _: 99) == 0, capsys.readouterr().out
    assert fake_host.sent == requests


def _assert_the_typed_id_readback(tmp_path, spelling):
    """Exercise each verb and typed UUID and publication field at its parsed CLI boundary."""
    from alphalattice.control.product_host.composition.reference_prefixes import ReferenceLedger

    task = str(uuid4())[:-1] + "a"
    publication = "blake3:" + "e" * 64
    ledger = ReferenceLedger(tmp_path)
    if spelling == "ambiguous":
        ledger.record([task, task[:-1] + "b", publication, publication[:-1] + "f"])
    elif spelling != "unknown":
        ledger.record([task, publication])
    table = command_table()
    fields = {
        name
        for name in table["references"]
        if name.endswith(("_task_id", "_publication_hash"))
        or name in {"task_id", "goal_id", "watch"}
    }
    read = set()
    documents = (
        {
            "operation": "COMMITTEE_SUBMIT",
            "update_task_id": task,
            "committee_key": "fixture",
            "committee_role": "CRO",
            "committee_message": {"kind": "STANCE", "text": "Review the evidence."},
        },
        {
            "operation": "EXPERIMENT_CURATE",
            "task_id": task,
            "experiment_curation": {
                "expected_receipt_hash": publication,
                "choices": [],
                "limitations_acknowledged": [],
            },
        },
    )
    for request in (*documents, *_offered_shapes()):
        operation = request["operation"]
        for field in fields & request.keys():
            if (operation, field) in read:
                continue
            expected = (
                publication if field.endswith("_hash") else [task] if field == "watch" else task
            )
            given = {**request, field: expected}
            shown = (
                given
                if spelling == "whole"
                else {**given, **client.short_references({field: expected})}
            )
            line = command(shown, prefix=("alphalattice", "--workspace", "W"), quoting="posix")
            if line is None or "<" in line:
                continue
            parsed = request_of(shlex.split(line)[1:])
            if spelling in {"unknown", "ambiguous"}:
                with pytest.raises(
                    client.LocalResearchClientError, match=f"short_reference_{spelling}$"
                ):
                    client.whole_references(parsed, tmp_path)
            else:
                client.whole_references(parsed, tmp_path)
                assert parsed[field] == expected, (operation, field)
            read.add((operation, field))
    assert read == {
        (operation, field)
        for operations in table["commands"].values()
        for operation in operations
        for field in fields.intersection(table["fields"][operation]["allowed"])
    }


def _assert_nested_readback(tmp_path, monkeypatch):
    """Keep an authored id beside an issued id, even when their strings have the same shape."""
    from alphalattice.control.product_host.composition.reference_prefixes import ReferenceLedger
    from alphalattice.interface.local_application import operations

    task = str(uuid4())
    receipt = "blake3:" + "c" * 64
    ledger = ReferenceLedger(tmp_path)
    ledger.record({"task_id": task, "expected_receipt_hash": receipt})
    case = {
        "operation": "EXPERIMENT_CURATE",
        "task_id": task,
        "experiment_curation": {
            "expected_receipt_hash": receipt,
            "choices": [{"factor_id": task}],
            "limitations_acknowledged": [],
        },
    }
    shown = client.short_references(case)
    assert shown["experiment_curation"] == {
        "expected_receipt_hash": receipt[:19],
        "choices": [{"factor_id": task}],
        "limitations_acknowledged": [],
    }
    line = command(shown, prefix=("alphalattice",), quoting="posix")
    assert line is not None
    parsed = request_of(shlex.split(line)[1:])
    client.whole_references(parsed, tmp_path)
    assert parsed == case

    # No current request uses a typed reference inside an array of objects. Exercise the
    # generated path and both ends of readback with a schema shaped like that array.
    schema = full_request_document().model_json_schema()
    choice = schema["$defs"]["FactorCurationChoice"]["properties"]
    choice["task_id"] = {"type": "string", "format": "uuid"}
    with patch.object(operations, "full_request_document") as document:
        document.return_value.model_json_schema.return_value = schema
        table = operations.table()
    assert "experiment_curation.choices[].task_id" in table["references"]
    assert "experiment_curation.choices[].factor_id" not in table["references"]
    monkeypatch.setattr(client, "command_table", lambda: table)
    case["experiment_curation"]["choices"] = [{"task_id": task, "factor_id": task}]
    shown = client.short_references(case)
    assert shown["experiment_curation"]["choices"] == [{"task_id": task[:12], "factor_id": task}]
    client.whole_references(shown, tmp_path)
    assert shown == case
    ledger.record({"task_id": task[:-1] + ("1" if task[-1] == "0" else "0")})
    case.pop("task_id")
    with pytest.raises(
        client.LocalResearchClientError, match=r"short_reference_ambiguous$"
    ) as error:
        client.whole_references(client.short_references(case), tmp_path)
    assert error.value.short_reference["field"] == "experiment_curation.choices.0.task_id"


def _assert_the_same_relay_for_a_compact_id(tmp_path):
    """A relay binds the actual request sent to the Host, with its whole Task ID."""
    from alphalattice.control.product_host.composition.reference_prefixes import ReferenceLedger

    task = str(uuid4())
    ReferenceLedger(tmp_path).record({"task_id": task})
    requests = []
    for selector in (task, task[:12]):
        line = command(
            {"operation": "STRATEGY_ACTIVATE", "task_id": selector},
            prefix=("alphalattice", "--workspace", str(tmp_path)),
            quoting="posix",
        )
        assert line is not None
        requests.append(
            request_of(
                [
                    *shlex.split(line)[1:],
                    "--asked",
                    "Activate the strategy?",
                    "--person-said",
                    "Yes",
                ]
            )
        )
    assert requests[0] == requests[1]
    assert requests[1]["task_id"] == task


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell is a Windows shell")
@pytest.mark.parametrize("emit_bom", [False, True])
def test_a_command_printed_for_powershell_sends_the_request_it_came_from(
    tmp_path: Path, emit_bom: bool
) -> None:
    """A command printed for PowerShell sends the request it came from."""

    from alphalattice.interface.local_application.cli import request_of
    from alphalattice.interface.local_application.cli_contract import command
    from alphalattice.interface.local_application.request_offers import join

    echo = tmp_path / "echo.py"
    echo.write_text(
        "import json, sys\nprint(json.dumps({'argv': sys.argv[1:], 'stdin': sys.stdin.read()}))\n",
        encoding="utf-8",
    )
    task = str(uuid4())
    requests: list[dict[str, Any]] = [
        {
            "operation": "EXPERIMENT_PLAN",
            "experiment_document": {"experiment": {"q": 'say "hi" | 50% ü 中', "n": 1}},
        },
        {"operation": "STATUS", "task_id": 'it\'s "quoted"'},
        {"operation": "TASKS", "history_cursor": "@handle", "history_limit": 3},
        {"operation": "ACTIVITY_LIST", "after": "-leads with a dash ü 中", "limit": 2},
        {"operation": "CANCEL", "task_id": task},
        {"operation": "ACTIVITY_LIST", "after": "\u2018single\u2019 \u201cdouble\u201d"},
    ]
    prefix = (sys.executable, str(echo), "--workspace", str(tmp_path / "workspace"))
    lines = [command(request, prefix=prefix, quoting="powershell") for request in requests]
    assert all(line is not None for line in lines)
    script = tmp_path / "lines.ps1"
    encoding = "$true" if emit_bom else "$false"
    script.write_text(
        f"$OutputEncoding = New-Object System.Text.UTF8Encoding({encoding})\n"
        + "\n".join(str(line) for line in lines)
        + f"\nif ($OutputEncoding.GetPreamble().Length -ne {3 if emit_bom else 0}) "
        + "{ throw 'The output encoding changed' }\n",
        encoding="utf-8-sig",
    )
    ran = spawn.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        stdin=subprocess.DEVNULL,
        timeout=120,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    received = [json.loads(row) for row in ran.stdout.splitlines() if row.startswith("{")]
    assert len(received) == len(requests)
    for request, got in zip(requests, received, strict=True):
        assert not got["stdin"]
        assert request_of(got["argv"]) == request
    # A wake's read_command is this join over its rerun: its output path keeps every backslash.
    output = str(tmp_path / "answer.wake1.json")
    considered = '["two words"]'
    arguments = ["--output", output, "--considered", considered]
    script.write_text(
        join([sys.executable, str(echo), *arguments], "powershell", native=True),
        encoding="utf-8-sig",
    )
    read = spawn.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        stdin=subprocess.DEVNULL,
        timeout=120,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert json.loads(read.stdout.splitlines()[-1])["argv"] == arguments


def _limited(limits: dict[str, str], name: str) -> object | None:
    """A sample satisfies each field's declared limit."""
    words = limits.get(name, "")
    if (one_of := re.match(r"one of ([A-Z_]+)", words)) is not None:
        return one_of.group(1)
    if (ranged := re.match(r"(?:from|above) (\d+)", words)) is not None:
        return int(ranged.group(1)) + 1
    return None


def _offered_shapes() -> Iterator[dict[str, Any]]:
    """Every alternative and admitted value kind round-trips through the printed grammar."""
    table = command_table()
    properties = full_request_document().model_json_schema()["properties"]
    constants = {
        name: option["const"]
        for name, spec in properties.items()
        for option in spec.get("anyOf", [spec])
        if "const" in option
    }
    never_empty = {
        name
        for name, spec in properties.items()
        if any(option.get("minItems") for option in spec.get("anyOf", [spec]))
    }
    plain = {"string": "plain", "integer": 2, "number": 1.5, "boolean": True}
    plain |= {"object": {"a": 1}, "array": ["a"]}
    for operation in sorted({op for ops in table["commands"].values() for op in ops}):
        contract = table["fields"][operation]
        groups = table["alternatives"].get(operation, [])
        for group in groups or [()]:
            base: dict[str, Any] = {"operation": operation}
            for name in [*contract["required"], *group]:
                fixed = constants.get(name, _limited(table["limits"], name))
                base[name] = plain[table["types"][name][0]] if fixed is None else fixed
            for name in contract["allowed"]:
                fixed = constants.get(name, _limited(table["limits"], name))
                kinds = table["types"][name]
                values = [fixed] if fixed is not None else [v for k in kinds for v in _SAMPLES[k]]
                for value in values:
                    if value == [] and name in never_empty:
                        continue
                    request = {**base, name: value}
                    given = [
                        g for g in groups if all(request.get(field) is not None for field in g)
                    ]
                    if not choices(request) and len(given) <= 1:
                        yield request


def _same(value: Any) -> Any:
    """Numbers and optional null fields compare as their JSON requests do, and a list of one as
    that one where a field takes both."""
    if isinstance(value, dict):
        either = {
            key for key in value if {"array", "string"} <= {*command_table()["types"].get(key, ())}
        }
        return {
            key: _same(inner[0] if key in either and len(inner) == 1 else inner)
            for key, inner in value.items()
            if inner is not None
        }
    if isinstance(value, list):
        return [_same(inner) for inner in value]
    if isinstance(value, int) and not isinstance(value, bool):
        return float(value)
    return value
