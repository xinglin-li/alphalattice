"""Saved answers retain their selection and lawful continuation."""

from __future__ import annotations

import argparse
import io
import json
import shlex
import shutil
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.interface.local_application import cli, client
from alphalattice.interface.local_application.answer_heads import HEADS, PRINT_BYTES
from alphalattice.interface.local_application.answers import (
    answer_problem,
    continuation_problem,
    declaration_problem,
)
from alphalattice.interface.local_application.cli_contract import (
    client_refusal,
    command_table,
    declaration_contracts,
    envelope,
    exit_problem,
    join,
    named_read,
    outcome_of,
    request_problem,
    shell,
    task_state,
)
from devtools.architecture.answer_continuations import saved_offer_line, saved_request_line
from tests._support.identity_fixtures import fixture_digest
from tests.portfolio_strategy_lab.cli_support import (
    _cli,
)

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/run_alphalattice.py"


def test_a_request_a_listed_item_offers_is_followed(tmp_path: Path, fake_host, capsys) -> None:
    """Saved offers preserve their selected subjects, choices and bound references."""
    task, other, alpha = (str(uuid4()), str(uuid4()), str(uuid4()))
    saved = tmp_path / "answer.json"
    acknowledge = {"operation": "UPGRADE_ACKNOWLEDGE", "upgrade_set_hash": "h"}
    decisions = {
        "status": "PENDING_DECISIONS",
        "decisions": [
            {
                "kind": "STOPPED_TASK",
                "task_id": value,
                "next_requests": {"recovery": {"operation": "TASK_RECOVERY", "task_id": value}},
            }
            for value in ("t-1", "t-2")
        ]
        + [{"kind": "UPGRADE", "next_requests": {"acknowledge": acknowledge}}],
    }
    saved.write_text(json.dumps({"data": decisions}), encoding="utf-8")
    assert sorted(client.offered_requests(decisions)) == [
        "acknowledge",
        "recovery:t-1",
        "recovery:t-2",
    ]
    chosen = argparse.Namespace(from_response=saved, action="recovery:t-2", file=None)
    assert client._next_request(chosen) == {"operation": "TASK_RECOVERY", "task_id": "t-2"}
    with pytest.raises(client.LocalResearchClientError, match="recovery:t-1,recovery:t-2"):
        client.continuation("TASK_RECOVERY", saved, {}, frozenset({"task_id"}))
    assert (
        client.continuation("UPGRADE_ACKNOWLEDGE", saved, {}, frozenset({"upgrade_set_hash"}))
        == acknowledge
    )
    assert client._next_commands(decisions, tmp_path) is None
    listed = client._next_commands(decisions, tmp_path, listed=True)
    assert listed is not None and sorted(listed) == ["acknowledge", "recovery:t-1", "recovery:t-2"]
    draft = {"operation": "EXPERIMENT_PORTFOLIO_DRAFT", "task_id": "t-1", "candidate_id": None}
    answer = {"status": "EXPERIMENT_PUBLISHED", "next_requests": {"portfolio-draft": draft}}
    assert client._next_commands(answer, tmp_path) is None
    templates = client._next_commands(answer, tmp_path, left=True)
    assert templates is not None
    assert templates["portfolio-draft"]["choose"] == ["candidate_id"]
    assert templates["portfolio-draft"]["command"].endswith(
        " " + join(["--candidate", "<candidate_id>"], shell())
    )

    plan = "blake3:" + "1" * 64
    confirm = {"operation": "DATA_CHANGE_CONFIRM", "update_plan_hash": plan}
    assert request_problem(confirm) is None
    audit = {"status": "CONFIRMATION_REQUIRED", "next_requests": {"confirm": confirm}}
    assert "confirm" in client._next_commands(audit, tmp_path)
    membership = {**confirm, "person_confirmation": {"question": None, "words": None}}
    for status in ("CONFIRMATION_REQUIRED", "REFUSED"):
        offered = {"status": status, "next_requests": {"confirm": membership}}
        assert client._next_commands(offered, tmp_path) is None
        confirmations = client._next_commands(offered, tmp_path, left=True)
        assert confirmations is not None
        relay = confirmations["confirm"]
        assert relay["choose"] == ["person_confirmation.question", "person_confirmation.words"]
        for flag, value in (
            ("--plan", plan),
            ("--asked", "<question as asked>"),
            ("--person-said", "<person_confirmation: their words>"),
        ):
            assert join([flag, value], shell()) in relay["command"]

    saved.write_text(json.dumps(answer), encoding="utf-8")
    ask = argparse.Namespace(from_response=saved, action="portfolio-draft", file=None)
    with pytest.raises(client.LocalResearchClientError, match="needs_choice:candidate_id"):
        client._next_request(ask)
    choice = tmp_path / "choice.yaml"
    choice.write_text("candidate_id: c-7\n", encoding="utf-8")
    ask.file = choice
    assert client._next_request(ask) == {**draft, "candidate_id": "c-7"}
    left = client_refusal("local_client.next_request_needs_choice:candidate_id")
    assert left.next_action == "GIVE_THE_CHOICE_WITH_THE_SAME_ACTION"
    assert "--choices" in left.detail and "same action" in left.detail
    assert (
        client_refusal("local_client.next_request_required:a,b").next_action
        == "CHOOSE_ONE_OFFERED_NEXT_REQUEST"
    )
    curation = {"operation": "EXPERIMENT_CURATION", "task_id": task}
    flow = {
        "status": "OK",
        "intents": [
            {
                "research_input_id": "input-1",
                "flows": {
                    "factor": {"next_requests": {"curation": curation}},
                    "alpha": {"next_requests": {"controls": {"operation": "EXPERIMENT_CONTROLS"}}},
                    "risk": {"next_requests": {"controls": {"operation": "RESEARCH_INPUTS"}}},
                },
            }
        ],
        "admission": {"next_requests": {"curation": curation}},
    }
    offered = client.offered_requests(flow)
    assert offered["curation"] == curation
    assert {name for name in offered if name.startswith("controls")} == {
        "controls:intents.0.flows.alpha",
        "controls:intents.0.flows.risk",
    }
    saved.write_text(json.dumps(flow), encoding="utf-8")
    assert (
        client._next_request(argparse.Namespace(from_response=saved, action="curation", file=None))
        == curation
    )
    entries = [
        {
            "entry_id": f"review:{review}",
            "task_id": task,
            "next_requests": {
                "task": {"operation": "STATUS", "task_id": task},
                "export": {"operation": "EVIDENCE_CRO_EXPORT", "review_publication_hash": review},
            },
        }
        for review in ("a" * 64, "b" * 64)
    ]
    offered = client.offered_requests({"entries": entries})
    assert offered[f"export:review:{'a' * 64}"]["review_publication_hash"] == "a" * 64
    assert offered[f"export:review:{'b' * 64}"]["review_publication_hash"] == "b" * 64
    assert offered["task"] == {"operation": "STATUS", "task_id": task}
    alike = [
        {"task_id": task, "next_requests": {"export": {"operation": "EXPORT", "n": i}}}
        for i in (1, 2)
    ]
    kept = client.offered_requests({"items": alike})
    assert sorted(kept) == ["export:items.0", "export:items.1"], kept
    table = command_table()
    selector = {
        "experiment_task_id": task,
        "experiment_receipt_hash": "c" * 64,
        "portfolio_session": "2026-09-10",
    }
    review = {"operation": "EVIDENCE_CRO", **selector}
    book = {"status": "EXPERIMENT_PUBLISHED", "task_id": task, "next_requests": {"review": review}}
    links = {"operation": "EXPERIMENT_RISK_LINKS", "task_id": task}
    receipt = {"status": "RISK_REPORT_LINKED", "task_id": None, "next_requests": {"links": links}}
    export = {"operation": "EXPERIMENT_EXPORT", "task_id": task}
    named = {**receipt, "next_requests": {"export": export}}
    promotion = {"status": "UPSTREAM_PROMOTION_ADMITTED", "task_id": task, "follow_task_id": alpha}
    goal = str(uuid4())
    note = {"goal_statement": "A finding.", "change_reason": "Noted."}
    goal_answer, task_answer = (
        {"status": "OPEN", "goal_id": goal},
        {"status": "ADMITTED", "task_id": task},
    )
    replan = {
        "operation": "EXPERIMENT_PLAN",
        "research_input_id": "in-1",
        "input_binding_hash": "b",
        "experiment_document": {"experiment": {}},
        "origin_task_id": "t-1",
    }
    preview = {
        "status": "EXPIRED",
        "plan_hash": "p",
        "next_requests": {
            "replan": replan,
            "inspect": {"operation": "EXPERIMENT_PREVIEW_READBACK", "experiment_plan_hash": "p"},
        },
    }
    structured_replan = {
        **replan,
        "experiment_document": {"experiment": {"kind": "risk.covariance-development"}},
    }
    structured_replan.pop("origin_task_id")
    recovery = {
        "status": {"lifecycle": "BLOCKED", "task_id": "t-1"},
        "lifecycle": "BLOCKED",
        "next_requests": {"replan": structured_replan},
        "read_request": {"operation": "TASK_RECOVERY", "task_id": "t-1"},
    }
    score_replan = {
        "operation": "STRATEGY_SCORE_PLAN",
        "strategy_package_id": "PKG",
        "formation_session": "2026-09-29",
        "component_id": "G2",
    }
    score = {
        "status": "PLANNED",
        "score_plan_hash": "a" * 64,
        "strategy_package_id": "PKG",
        "formation_session": "2026-09-29",
        "next_requests": {"replan": score_replan},
    }
    plan_fields = frozenset(replan) - {"operation"} | {"experiment_yaml"}
    note_fields = frozenset({"goal_id", "goal_hash", "goal_statement", "change_reason"})
    cases = {
        ("EXPERIMENT_PLAN", plan_fields): [
            (preview, {}, replan),
            (
                preview,
                {"experiment_yaml": "experiment: {}\n"},
                {key: value for key, value in replan.items() if key != "experiment_document"}
                | {"experiment_yaml": "experiment: {}\n"},
            ),
        ],
        ("EXPERIMENT_PLAN", plan_fields - {"origin_task_id"}): [
            (recovery, {}, structured_replan),
            (recovery, {"research_input_id": "in-2"}, "bound_reference_override:research_input_id"),
            ({**recovery, "next_requests": {}}, {}, "plan_source_unsupported"),
        ],
        ("EVIDENCE_PREVIEW", frozenset(table["fields"]["EVIDENCE_PREVIEW"]["allowed"])): [
            (book, {}, {"operation": "EVIDENCE_PREVIEW", **selector}),
            (
                {
                    **book,
                    "next_requests": {
                        "review": review,
                        "other": {"operation": "EVIDENCE_CRO", "result_hash": "d" * 64},
                    },
                },
                {},
                "answer_names_two_books",
            ),
        ],
        ("EXPERIMENT_RISK_LINKS", frozenset(table["fields"]["EXPERIMENT_RISK_LINKS"]["allowed"])): [
            (receipt, {}, links),
            (receipt, {"task_id": task}, links),
            (named, {}, {"task_id": task}),
            (
                {
                    **named,
                    "next_requests": {"export": export, "other": {**export, "task_id": other}},
                },
                {},
                "response_reference_missing",
            ),
        ],
        ("STATUS", frozenset({"task_id"})): [
            (promotion, {}, {"operation": "STATUS", "task_id": alpha}),
            (
                {**promotion, "next_requests": {"task": {"operation": "STATUS", "task_id": alpha}}},
                {},
                {"task_id": alpha},
            ),
            (task_answer, {"task_id": other}, "bound_reference_override:task_id"),
        ],
        ("EXPERIMENT_READBACK", frozenset({"task_id"})): [(promotion, {}, {"task_id": task})],
        ("GOAL_NOTE", note_fields): [
            (goal_answer, note, {"goal_id": goal}),
            (task_answer, note, "response_reference_missing:goal_id"),
            (goal_answer, {**note, "goal_id": other}, "bound_reference_override:goal_id"),
        ],
        ("GOAL_OPEN", frozenset({"goal_id", "goal_declaration"})): [
            (
                goal_answer,
                {"goal_declaration": {}},
                {"operation": "GOAL_OPEN", "goal_declaration": {}},
            )
        ],
        (
            "STRATEGY_SCORE_PLAN",
            frozenset({"component_id", "formation_session", "strategy_package_id"}),
        ): [
            (score, {}, {"formation_session": "2026-09-29", "component_id": "G2"}),
            (score, {"formation_session": "2026-09-30"}, "bound_reference_override"),
        ],
    }
    for (operation, allowed), variants in cases.items():
        for answer, given, expected in variants:
            saved.write_text(json.dumps(answer), encoding="utf-8")
            for read in (
                lambda operation=operation, answer=answer, given=given, allowed=allowed: (
                    client.continued(operation, answer, given, allowed)
                ),
                lambda operation=operation, given=given, allowed=allowed: client.continuation(
                    operation, saved, given, allowed
                ),
            ):
                if isinstance(expected, str):
                    with pytest.raises(client.LocalResearchClientError, match=expected) as bound:
                        read()
                    if operation == "STRATEGY_SCORE_PLAN":
                        assert client_refusal(str(bound.value)).detail
                else:
                    got = read()
                    assert (
                        got if "operation" in expected else {key: got.get(key) for key in expected}
                    ) == expected, operation
    fake_host.answer = {"status": "ADMITTED", "task_id": str(uuid4())}
    sent = fake_host.sent
    run = {"operation": "DATA_UPDATE_RUN", "update_plan_hash": "c" * 64}
    saved.write_text(
        json.dumps({"status": "PLANNED", "plan_hash": "c" * 64, "next_requests": {"run": run}}),
        encoding="utf-8",
    )
    arguments = ["--workspace", str(tmp_path), "data-update", "run", "--from", str(saved)]
    assert cli.main(arguments, serve=lambda _: 99) == 3, capsys.readouterr().out
    assert sent == [run]
    fake_host.sent.clear()
    fake_host.answer = {"refused": "task_control.task_not_found"}
    saved.write_text(
        json.dumps(
            {
                "decisions": [
                    {
                        "task_id": value,
                        "next_requests": {"recovery": {"operation": "STATUS", "task_id": value}},
                    }
                    for value in (task, other)
                ]
            }
        ),
        encoding="utf-8",
    )
    code = cli.main(
        [
            "--workspace",
            str(tmp_path),
            *saved_offer_line(saved, f"recovery:{task}"),
        ],
        serve=lambda _: 99,
    )
    body = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert (code, body["failure_code"]) == (2, "task_control.task_not_found"), body
    assert fake_host.sent == [{"operation": "STATUS", "task_id": task}]

    plan = {"operation": "WORKSPACE_PREPARE_PLAN"}
    aliases = (f"continue:{task}", "preparation_plan")
    answer = {"next_requests": dict.fromkeys(aliases, plan)}
    assert set(aliases) <= set(client.offered_requests(answer))
    saved.write_text(json.dumps(answer), encoding="utf-8")
    fake_host.sent.clear()
    fake_host.answer = {"status": "PLANNED", "plan_hash": "c" * 64}
    for alias in aliases:
        assert (
            cli.main(
                ["--workspace", str(tmp_path), *saved_offer_line(saved, alias)],
                serve=lambda _: 99,
            )
            == 0
        ), capsys.readouterr().out
    assert fake_host.sent == [plan] * len(aliases)

    from alphalattice.interface.local_application.portfolio_research import decision_hash

    plan_hash = confirm["update_plan_hash"]
    fake_host.answer = {
        "status": "CONFIRMATION_REQUIRED",
        "change": {"action": "UNIVERSE"},
        "next_templates": {
            "confirm": {
                **membership,
                "person_confirmation": {**membership["person_confirmation"], "decision_hash": None},
            }
        },
    }
    saved_plan = tmp_path / "plan.json"
    assert client._next_commands(fake_host.answer, tmp_path) is None
    templates = client._next_commands(fake_host.answer, tmp_path, left=True)
    assert templates is not None and templates["confirm"]["choose"] == [
        "person_confirmation.question",
        "person_confirmation.words",
    ]
    cli_prefix = ["--workspace", str(tmp_path), "data-update"]
    capsys.readouterr()
    for output in ([], ["--output", str(saved_plan)]):
        assert cli.main([*cli_prefix, "plan", *output], serve=lambda _: 99) == 0
        way = json.loads(capsys.readouterr().out)["next_templates"]["confirm"]
        assert way == templates["confirm"], "the command that sends the yes, never its raw request"
        assert "data-update confirm" in way["command"] and plan_hash in way["command"]
    fake_host.answer = {"status": "OK"}
    question, words = "Use the proposed list?", "Yes, use that list."
    relay = ["--asked", question, "--person-said", words]
    for selection in (["--from", str(saved_plan)], ["--plan", plan_hash]):
        result = cli.main([*cli_prefix, "confirm", *selection, *relay], serve=lambda _: 99)
        assert result == 0, capsys.readouterr().out
        assert fake_host.sent[-1] == {
            **confirm,
            "person_confirmation": {
                "question": question,
                "words": words,
                "decision_hash": decision_hash(confirm),
            },
        }


@pytest.mark.parametrize("format", ["json", "yaml"])
def test_a_retry_replaces_only_a_saved_refusal(
    tmp_path: Path, capsys: Any, fake_host: Any, format: str, monkeypatch: Any
) -> None:
    """A saved refusal permits retry; accepted work and unrelated files remain protected."""
    saved = tmp_path / ("answer." + format)
    options = ["--output", str(saved), "--format", format]
    arguments = ["--workspace", str(tmp_path), "task", "list", "--view", "summary", *options]
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(tmp_path / "data"))
    fake_host.answer = refusal = {"status": "REFUSED", "failure_code": "task_control.queue_full"}
    assert cli.main(arguments, serve=lambda _: 99) == 2
    capsys.readouterr()
    assert client._response_document(saved) == fake_host.answer
    fake_host.answer = {"status": "OK", "tasks": []}
    assert cli.main(arguments, serve=lambda _: 99) == 0
    answer = json.loads(capsys.readouterr().out)
    expected = {**fake_host.answer, "read_request": {"operation": "TASKS"}}
    assert answer["output_note"] and client._response_document(saved) == expected
    for held in (
        saved.read_text("utf-8"),
        "{}",
        "not an answer",
        json.dumps({**refusal, "task_id": "held"}),
        json.dumps({**refusal, "admission": {"task_id": "held"}}),
    ):
        saved.write_text(held, "utf-8")
        assert cli.main(arguments, serve=lambda _: 99) == 1
        refused = json.loads(capsys.readouterr().out)
        assert refused["failure_code"] == "local_client.output_exists_choose_another_path"
        assert refused["detail"].startswith("The output cannot replace this file;")  # as measured
        assert refused["detail"].endswith("as given: it already names an unused output path.")
        assert saved.read_text("utf-8") == held and len(fake_host.sent) == 2
    # A save with no command line to retry (cli._saved: a restore's or an unbind's answer) names
    # no path, so it reads the family's words, not the next_commands sentence.
    failure = cli._saved(SimpleNamespace(output=saved), {"status": "OK"})["local_failure"]
    assert failure["failure_code"] == "local_client.output_exists_choose_another_path"
    assert failure["detail"].endswith("Choose an unused writable path.")
    # A retry that reads stdin lacks its input stream, so it reads the stdin words instead.
    encoded = json.dumps(expected).encode("utf-8")
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(encoded)))
    piped = [*arguments[:2], "answer", "show", "--file", "-", "--output", str(saved)]
    assert cli.main(piped, serve=lambda _: 99) == 1
    stdin = json.loads(capsys.readouterr().out)
    assert stdin["failure_code"] == "local_client.output_exists_choose_another_path"
    assert stdin["detail"].startswith("Input read from stdin cannot be sent again")
    assert shlex.split(stdin["next_commands"][0])[-3:-1] == ["--file", "-"]
    # A line repeated for PowerShell keeps a document's quotes, which 5.1 drops from an argument.
    with monkeypatch.context() as inside:
        inside.setenv("ALPHALATTICE_SHELL", "powershell")
        document = '{"strategy_package_id":"PKG"}'
        whole = join(["alphalattice", document], "powershell", native=True).split()[-2]
        sent = ["strategy-book", "run", "--file", document]
        for name in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"):
            inside.delenv(name, raising=False)
        bound = [*arguments[:2], *sent]
        for line in (
            [*sent, "--output", str(saved)],
            [*bound, "--output", str(saved)],
            [*bound[:-2], "--fiel", document],
        ):
            with suppress(SystemExit):  # as the parser ends a line it cannot read
                assert cli.main(line, serve=lambda _: 99) == 1
            again = json.loads(capsys.readouterr().out)
            shown = again.get("next_commands") or [again["detail"]]
            assert any(whole in w for w in getattr(shown, "values", shown.copy)()), again
    # A file named `request=-` is a disk file, not the input stream: the measured words.
    monkeypatch.chdir(tmp_path)
    declaration = {"title": "Retry", "objective": "Keep the refusal intact."}
    (tmp_path / "request=-").write_text(json.dumps(declaration), encoding="utf-8")
    named = [*arguments[:2], "goal", "open", "--file", "request=-", "--output", str(saved)]
    assert cli.main(named, serve=lambda _: 99) == 1
    named_refusal = json.loads(capsys.readouterr().out)
    assert named_refusal["detail"].endswith("an unused output path.")
    retry = shlex.split(named_refusal["next_commands"][0])[1:]
    assert "--data-root" not in retry
    assert cli.main(retry, serve=lambda _: 99) == 0
    retried = json.loads(capsys.readouterr().out)
    assert Path(retried["output_file"]).read_text("utf-8") and retried["output_file"] != str(saved)
    assert saved.read_text("utf-8") == held
    assert fake_host.sent[-1] == {"operation": "GOAL_OPEN", "goal_declaration": declaration}
    assert (
        cli.main(
            [*arguments[:2], "backup", "restore", "--dir", str(tmp_path), *options[:2]],
            serve=lambda _: 99,
            restore=lambda *a, **k: pytest.fail("output preflight comes first"),
        )
        == 1
    )
    stopped = json.loads(capsys.readouterr().out)
    assert stopped["failure_code"] == refused["failure_code"] and stopped["next_commands"]
    goal = str(uuid4())
    request = tmp_path / "submission.json"
    request.write_text('{"outcome":"PARTLY_ACHIEVED","summary":"The criterion was met."}', "utf-8")
    output = tmp_path / f"close.{format}"
    revision = fixture_digest("retry revision")
    output_options = ["--output", str(output), "--format", format]
    close = [
        *arguments[:2],
        "goal",
        "submit",
        goal,
        "--revision",
        revision,
        "--file",
        str(request),
        *output_options,
    ]
    fake_host.answer = {
        "status": "INCOMPLETE",
        "goal_id": goal,
        "missing": [{"outcome": "ACHIEVED"}],
    }
    assert cli.main(close, serve=lambda _: 99) == 0
    assert client._response_document(output)["status"] == "INCOMPLETE"
    capsys.readouterr()
    # Only this goal's own resend takes its place: a read, or another goal's close, does not.
    kept, sent = output.read_bytes(), len(fake_host.sent)
    for other in (["goal", "show", goal], ["goal", "submit", str(uuid4()), *close[5:9]]):
        assert cli.main([*close[:2], *other, *output_options], serve=lambda _: 99) == 1
        assert json.loads(capsys.readouterr().out)["failure_code"] == refused["failure_code"]
        assert (output.read_bytes(), len(fake_host.sent)) == (kept, sent)
    whole = {
        "operation": "GOAL_SUBMIT",
        "goal_id": goal,
        "goal_hash": revision,
        "goal_submission": {"outcome": None},
    }
    resend = tmp_path / "resend.json"
    resend.write_text(json.dumps(whole), "utf-8")
    assert (
        cli.main([*close[:2], *saved_request_line(resend), *output_options], serve=lambda _: 99)
        == 0
    ), capsys.readouterr().out
    assert fake_host.sent[-1] == whole
    capsys.readouterr()
    request.write_text('{"outcome":"ACHIEVED","summary":"The criterion was met."}', "utf-8")
    fake_host.answer = {"status": "COMPLETE", "goal_id": goal}
    assert cli.main(close, serve=lambda _: 99) == 0, capsys.readouterr().out
    assert client._response_document(output)["status"] == "COMPLETE"
    assert cli.main(close, serve=lambda _: 99) == 1


@pytest.mark.parametrize("view", ["compact", "full"])
def test_an_accepted_bundle_heads_the_compact_answer_before_its_queued_task_detail(
    tmp_path: Path, capsys: Any, fake_host: Any, view: str
) -> None:
    """Accepted submission succeeds while its queued Task remains visible and followable."""
    task = str(uuid4())
    accepted = {
        "status": "ACCEPTED",
        "answer_status": "ACCEPTED",
        "task_id": task,
        "task_lifecycle": "QUEUED",
        "next_action": "READ_TASK",
        "receipt": {"verdict": "ACCEPTED"},
        "next_requests": {"task": {"operation": "STATUS", "task_id": task}},
        "payload": "x" * 20_000,
    }
    bundle = (tmp_path / "bundle").resolve()
    bundle.mkdir()

    def reply(document: dict[str, Any]) -> dict[str, Any]:
        if document["operation"] == "ROAD_PROPOSE":
            assert document["bundle_directory"] == str(bundle)
            return {
                "status": "ROAD_PROPOSED",
                "bound_folder": str(bundle),
                "bundle_reference": "blake3:" + "b" * 64,
            }
        return accepted

    fake_host.answer = reply
    source = bundle / "answer.json"
    source.write_text("{}", "utf-8")
    saved = tmp_path / "saved.json"
    options = ["--dir", str(bundle), "--file", str(source), "--output", str(saved)]
    arguments = ["--workspace", str(tmp_path), "--view", view, "bundle", "submit", *options]
    assert cli.main(arguments, serve=lambda _: 99) == 0
    stdout = capsys.readouterr().out
    answer = json.loads(stdout)
    # The step leads, its exact next command inside the head an agent's `cut` keeps.
    assert list(answer)[:10] == [
        "status",
        "next_action",
        "detail",
        "failure_code",
        "next_commands",
        "next_templates",
        "task_id",
        "operation",
        "outcome",
        "output_file",
    ]
    assert stdout.index('"next_commands": {"') < 200 and answer["next_commands"]
    assert (answer["status"], answer["next_action"]) == ("ACCEPTED", "READ_TASK")
    shown_task = task[:12] if view == "compact" else task
    assert answer["task_id"] == shown_task and answer["outcome"] == "OK"
    assert answer["data"]["task_lifecycle"] == "QUEUED"
    assert answer["data"]["receipt"] == accepted["receipt"]
    assert answer["next_requests"]["task"] == {"operation": "STATUS", "task_id": shown_task}
    assert list(answer)[-1] == "data"
    assert f'"output_file": {json.dumps(str(saved.resolve()))}' in stdout[:9000]
    assert json.loads(saved.read_text("utf-8")) == accepted
    # A committee answer's step leads its data where the owner keeps it, in each view, and a
    # waiting member's reply, or its wait whose cap came first, prints its bounded wait from
    # the cursor past the messages it returned (3, not the request's 0).
    stance = tmp_path / "stance.yaml"
    stance.write_text("kind: STANCE\ntext: Hold.\n", "utf-8")
    keyed = ["--update", "u", "--role", "PM", "--key", "k"]
    floor = {"agenda": {"points": "x" * 40_000}, "seen": 3}
    waiting = floor | {"status": "COMMITTEE_FLOOR", "next_action": "WAIT_FOR_THE_TURNS"}
    waiting |= {"waiting_on": ["RISK"]}
    opened = floor | {"status": "COMMITTEE_OPEN", "next_action": "SEND_YOUR_STANCE", "pm_key": "k"}
    for shown in (view, "summary"):
        for answered, command, code in (
            (opened, ["committee", "open", "--update", "u"], 0),
            (
                waiting | {"status": "COMMITTEE_MESSAGE_ACCEPTED"},
                ["committee", "submit", *keyed, "--file", str(stance)],
                0,
            ),
            (waiting, ["committee", "wait", *keyed, "--max-wait", "0.05"], 3),  # PENDING
        ):
            fake_host.answer = answered
            line = ["--workspace", str(tmp_path), "--view", shown, *command]
            assert cli.main(line, serve=lambda _: 99) == code
            printed = json.loads(capsys.readouterr().out)
            fields = ("status", "next_action", "waiting_on", "wait_status", "pm_key")
            if shown != "full" and command[1] != "submit":  # its step stands at the top
                assert list(printed)[:2] == ["status", "next_action"]
                printed["data"] = {**printed, **printed["data"]}
            step = [key for key in fields if key in printed["data"]]
            assert shown != "full" or list(printed["data"])[: len(step)] == step
            assert len(step) >= 3
            assert ("wait_status" in step) == (code == 3)
            wait = (printed["next_commands"] or {}).get("wait", "")
            member = "committee wait --update u --role PM --key k --seen 3 --max-wait 540"
            assert wait.endswith(member) == ("waiting_on" in step)
    # A wait prints its reader's messages past its head's bound, and keeps its next command there.
    long = [{"id": f"M{n}", "role": "CRO", "kind": "REPLY", "text": "t" * 1_600} for n in (1, 2, 3)]
    fake_host.answer = waiting | {"seen": 3, "for_you": ["M1", "M2", "M3"], "messages": long}
    line = ["--workspace", str(tmp_path), "--view", "summary", "committee", "wait", *keyed]
    cli.main([*line, "--max-wait", "0.05"], serve=lambda _: 99)
    out = capsys.readouterr().out
    printed = json.loads(out)
    assert printed["data"]["messages"] == long and len(out) > PRINT_BYTES
    assert "committee wait" in (printed.get("next_command") or printed["next_commands"]["wait"])
    # The longest message the floor takes is longer than that in Chinese: the wait offered reads
    # its words, from the cursor before it, and that read's own wait goes on from after it.
    whole = {"id": "M2", "role": "CRO", "kind": "REPLY", "text": "长" * 4_000, "row": {"by": "长"}}
    fake_host.answer = waiting | {"seen": 3, "for_you": ["M2", "M3"]}
    fake_host.answer |= {"messages": [long[0], whole, long[2]]}
    cli.main([*line, "--max-wait", "0.05"], serve=lambda _: 99)
    out = capsys.readouterr().out
    offered = (json.loads(out)["next_commands"] or {})["wait"]
    assert len(out) <= PRINT_BYTES and "messages.1.text" in json.loads(out)["omitted_sections"]
    assert offered.endswith("--seen 1 --max-wait 540 --section messages.1.text")
    cli.main(
        [*line, "--seen", "1", "--max-wait", "0.05", *offered.split()[-2:]], serve=lambda _: 99
    )
    read = json.loads(capsys.readouterr().out)
    assert read["data"]["value"] == whole["text"]
    assert read["next_commands"]["wait"].endswith("--seen 2 --max-wait 540")
    # The stances addressed to a member show whole in each view, past the compact display's
    # cut of a long text, each message with all its fields while they fit (`step_payload`), and
    # the printed wait's cursor passes what the view delivers, the summary's projection too; a
    # stance longer than the compact step payload's share, or than one inline read holds beside
    # the rest (the summary's), keeps its read offer, and the cursor stays before it, so the next
    # wait returns it.
    submit = ["committee", "submit", *keyed, "--file", str(stance)]
    for length in (4_000, 30_000):
        said = (("ALPHA", "Hold."), ("RISK", "R" * length), ("CRO", "Keep."), ("PM", "Mine."))
        revealed = [
            {"id": f"M{n}", "role": role, "kind": "STANCE", "text": text, "row": {"by": role}}
            for n, (role, text) in enumerate(said, 1)
        ]
        addressed = {"seen": 4, "for_you": ["M1", "M2", "M3"], "messages": revealed}
        fake_host.answer = waiting | addressed | {"status": "COMMITTEE_MESSAGE_ACCEPTED"}
        for shown_view in (view, "summary"):
            line = ["--workspace", str(tmp_path), "--view", shown_view, *submit]
            if shown_view == "summary":  # a change prints its summary beside its saved answer
                line += ["--output", str(tmp_path / f"floor-{length}.json")]
            assert cli.main(line, serve=lambda _: 99) == 0
            printed = json.loads(capsys.readouterr().out)
            cut = shown_view != "full" and length > 4_000
            cursor = member.replace("--seen 3", f"--seen {1 if cut else 4}")
            assert printed["next_commands"]["wait"].endswith(cursor), (shown_view, length)
            assert ("messages.1.text" in printed.get("omitted_sections", [])) == cut
            shown = printed["data"]["messages"]
            assert shown[1]["text"]["_omitted"] == "text" if cut else shown == revealed
    # A PM's receipt the size of a measured one (six addressed messages, 28,399 bytes with their
    # rows) keeps every addressed text whole in the summary, within one inline read beside its
    # envelope, each row it leaves out named; the cursor passes them all.
    sizes = ((4_553, 3_520), (2_517, 1_320), (5_970, 1_710), (736, 930), (1_071, 1_270))
    revealed = [
        {"id": f"M{n}", "role": "CRO", "kind": "REPLY", "text": "t" * text, "row": {"s": "r" * row}}
        for n, (text, row) in enumerate((*sizes, (737, 0)), 2)
    ]
    revealed[-1]["row"]["s"] = "r" * (28_399 - len(json.dumps(revealed)))
    assert len(json.dumps(revealed)) == 28_399
    ids = [message["id"] for message in revealed]
    fake_host.answer = waiting | {"seen": 7, "for_you": ids, "messages": revealed}
    line = ["--workspace", str(tmp_path), "--view", "summary", *submit]
    assert cli.main([*line, "--output", str(tmp_path / "receipt.json")], serve=lambda _: 99) == 0
    out = capsys.readouterr().out
    printed = json.loads(out)
    assert len(out.encode()) <= 29_000
    shown = printed["data"]["messages"]
    assert [m["text"] for m in shown] == [m["text"] for m in revealed]
    cut = {f"messages.{i}.row" for i, m in enumerate(shown) if m["row"] != revealed[i]["row"]}
    assert cut and cut <= set(printed["omitted_sections"])
    assert printed["next_commands"]["wait"].endswith(member.replace("--seen 3", "--seen 7"))


def test_schema_show_writes_its_output_file(tmp_path: Path, capsys: Any) -> None:
    """Schema, model, restore and scaffold commands save complete success and refusal answers."""

    saved = tmp_path / "schema.json"
    code, answer, _ = _cli(tmp_path, "schema", "show", "STATUS", "--output", str(saved))
    assert code == 0 and answer["output_file"] == str(saved.resolve())
    assert json.loads(saved.read_text(encoding="utf-8"))["operation"] == "STATUS"

    passed, refused = tmp_path / "check.json", tmp_path / "refused.json"
    code, answer, _ = _cli(
        tmp_path, "model", "check", "regularized_linear", "--output", str(passed)
    )
    assert code == 0 and answer["output_file"] == str(passed.resolve())
    assert json.loads(passed.read_text(encoding="utf-8"))["status"] == "PASSED"
    code, answer, _ = _cli(tmp_path, "model", "check", "no_such_model", "--output", str(refused))
    assert code != 0 and answer["output_file"] == str(refused.resolve())
    assert json.loads(refused.read_text(encoding="utf-8"))["failure_code"] == (
        "model_extension.not_found:no_such_model"
    )

    workspace_dir = tmp_path / "workspace"
    workspace = ["--workspace", str(workspace_dir)]
    restored = {"status": "RESTORED", "workspace": str(tmp_path / "restored")}
    done = tmp_path / "restore.json"
    arguments = [*workspace, "backup", "restore", "--dir", str(tmp_path / "restored")]
    code = cli.main(
        [*arguments, "--output", str(done)], serve=lambda _: 99, restore=lambda *a, **k: restored
    )
    assert code == 0 and json.loads(done.read_text(encoding="utf-8")) == restored
    refused = tmp_path / "refused.json"
    assert cli.main([*arguments, "--output", str(refused)], serve=lambda _: 99) != 0
    assert json.loads(refused.read_text(encoding="utf-8"))["status"] == "REFUSED"
    capsys.readouterr()
    workspace_dir.mkdir()
    answer_file = tmp_path / "scaffold.json"
    declaration = tmp_path / "model.yaml"
    model = [*workspace, "model", "scaffold", "--save-declaration", str(declaration)]
    assert cli.main([*model, "--output", str(answer_file)], serve=lambda _: 99) == 0
    assert json.loads(answer_file.read_text(encoding="utf-8"))["status"] == "DECLARATION_WRITTEN"


def test_a_catalog_of_refused_controls_is_an_answer() -> None:
    """Catalog refusals, Task states and reused results have one outcome and a usable owner."""
    catalog = {
        "controls": [],
        "refused": [{"control_id": "turnover_cap", "refusal_code": "portfolio_control.frozen"}],
    }
    assert outcome_of(catalog) == "OK"
    answer = envelope(operation="CONTROLS", outcome="OK", body=catalog, elapsed_seconds=0.0)
    assert answer["failure_code"] is None
    refusal = {"refused": "task_control.task_not_found"}
    assert outcome_of(refusal) == "REFUSED"
    answer = envelope(operation="TASK", outcome="REFUSED", body=refusal, elapsed_seconds=0.0)
    assert answer["failure_code"] == "task_control.task_not_found"
    outcomes = {state: outcome_of({"lifecycle": state.value}) for state in TaskLifecycle}
    assert {state for state, outcome in outcomes.items() if outcome == "OK"} == {
        TaskLifecycle.SUCCEEDED
    }
    assert set(outcomes.values()) == {"OK", "PENDING", "REFUSED"}
    running = {"status": "NO_UPDATE_PUBLICATION", "task_lifecycle": "RUNNING"}
    assert task_state(running) == "RUNNING" and outcome_of(running) == "PENDING"
    bare = {"status": "REUSED_EXACT", "task_id": None, "receipt": {"plan_hash": "a" * 64}}
    problem = exit_problem(bare)
    assert problem is not None and "REUSED_EXACT" in problem
    assert exit_problem({**bare, "publication_task_id": str(uuid4())}) is None
    assert exit_problem({"status": "REUSED_EXACT", "result_hash": "b" * 64}) is None
    assert exit_problem({"status": "REUSED_EXACT", "observation_id": "o-1"}) is None
    sealed = {"operation": "EXPERIMENT_FOUNDATION_EXPORT", "foundation_admission_hash": "c" * 64}
    assert exit_problem({**bare, "next_requests": {"export": sealed}}) is None
    assert exit_problem({**bare, "attributed_goal_id": str(uuid4())}) is not None
    assert exit_problem({"status": "SUCCEEDED"}) is None


def test_an_answer_saved_as_json_or_yaml_reads_back_alike(tmp_path: Path) -> None:
    """Saved JSON and YAML preserve the whole answer while declarations have their own file."""

    texts = [
        "yes",
        "no",
        "on",
        "off",
        "true",
        "null",
        "~",
        "",
        " ",
        "1e3",
        "0x10",
        "007",
        "1_000",
        "2026-10-01",
        "2026-10-01T12:30:00+00:00",
        "12:30",
        ".inf",
        ".nan",
        "-0",
        "+1",
        "#hash",
        "a: b",
        "- item",
        "[x]",
        "{y}",
        "two\nlines",
        "trailing\n",
        " lead",
        "quote ' and \"",
        "back\\slash",
        "ü 中 🙂",
        "@at",
        "!tag",
        "&anchor",
        "*alias",
        "|",
        ">",
        "%",
        "x" * 300,
        "crlf\r\nline",
    ]
    answer = {
        "status": "OK",
        "texts": texts,
        "keys": {text: index for index, text in enumerate(texts) if text},
        "numbers": [0, -1, 1.5, 1e-7, 1e300, 2**63, 0.1 + 0.2, 7.0],
        "parts": [{"none": None, "empty": [], "map": {}}, [[1, [2, [3]]]], True, False],
        "next_requests": {"status": {"operation": "STATUS", "task_id": str(uuid4())}},
    }
    export = {"json": json.dumps(answer), "yaml": "status: OK\n", "html": "<p/>"}
    for name, body in (("answer", answer), ("export", export)):
        client._save_output(tmp_path / f"{name}.json", body, "json")
        client._save_output(tmp_path / f"{name}.yaml", body, "yaml")
        as_json = client._response_document(tmp_path / f"{name}.json")
        as_yaml = client._response_document(tmp_path / f"{name}.yaml")
        assert as_yaml == as_json == json.loads(json.dumps(answer))

    answer = {
        "status": "DRAFT_READY",
        "plan_request": {"operation": "EXPERIMENT_PLAN", "origin_task_id": "t-1"},
        "document": {"experiment": {"kind": "factor.screening-development"}, "tolerance": "1e-10"},
        "yaml": "experiment:\n  kind: factor.screening-development\n",
    }
    saved = tmp_path / "draft.yaml"
    client._save_output(saved, answer, "yaml")
    assert client._response_document(saved) == answer
    declaration = tmp_path / "declaration.yaml"
    client._save_declaration(declaration, answer)
    assert declaration.read_text(encoding="utf-8") == answer["yaml"]
    with pytest.raises(client.LocalResearchClientError, match="declaration_unavailable"):
        client._save_declaration(tmp_path / "none.yaml", {"status": "OK"})


def test_an_offered_request_is_one_the_host_accepts_as_it_stands() -> None:
    """Offered requests, refusals and declarations obey every registered checker contract."""
    task = str(uuid4())
    assert request_problem({"operation": "STATUS", "task_id": task}) is None
    assert request_problem({"operation": "STATUS", "task_id": None}) is None
    assert request_problem({"operation": "STATUS"}) is None
    problem = request_problem({"evidence_unit_id": "u01"})
    assert problem is not None and "operation" in problem
    window = {"operation": "EVIDENCE_PACKET", "task_id": task, "evidence_expires_at": "2026-08-13"}
    assert request_problem(window) == "evidence_expires_at is no field of EVIDENCE_PACKET"
    stand_in = {"operation": "EXPERIMENT_PORTFOLIO_DRAFT", "candidate_id": "<candidate_id>"}
    assert request_problem(stand_in) == "candidate_id holds the stand-in <candidate_id>"
    numbered = {"operation": "STATUS", "task_id": 5}
    assert request_problem(numbered) == "task_id is integer, not string"
    table = command_table()
    samples = {
        "string": "s-1",
        "integer": 3,
        "number": 1.5,
        "boolean": True,
        "object": {},
        "array": [],
    }
    for operation, contract in table["fields"].items():
        request = {"operation": operation}
        for name in contract["allowed"]:
            kinds = table["types"].get(name, [])
            if kinds:
                request[name] = samples[kinds[0]]
        assert continuation_problem({"next_requests": {"next": request}}) is None, operation
        template = {"operation": operation, **dict.fromkeys(contract["required"])}
        assert continuation_problem({"next_requests": {"next": template}}) is None, operation
    table = command_table()
    read_operation = next(
        (
            operation
            for operation, fields in table["fields"].items()
            if fields["required"] == ["task_id"]
        )
    )
    body = {
        "status": "REFUSED",
        "failure_code": "local_client.response_reference_missing",
        "detail": "This saved answer names no subject for the next request.",
        "next_action": "SELECT_THE_NAMED_SUBJECT",
        "next_requests": {"read": {"operation": read_operation, "task_id": 42}},
    }
    for operation in (*table["fields"], "UNMODELED_PROJECTION"):
        problem = answer_problem(operation, body)
        assert problem is not None and "task_id" in problem, operation
    body["next_requests"]["read"]["task_id"] = str(uuid4())
    for operation in (*table["fields"], "UNMODELED_PROJECTION"):
        assert answer_problem(operation, body) is None, operation
    for operation, row in declaration_contracts().items():
        for field in row["fields"]:
            if field["name"] not in {"yaml", "template"}:
                continue
            declaration = "book: editable\n" if field["name"] == "yaml" else {"book": "editable"}
            assert declaration_problem(operation, {field["name"]: declaration}) is None
        assert declaration_problem(operation, {"yaml": "", "template": {}}) is not None
        assert (
            declaration_problem(operation, {"status": "REFUSED", "failure_code": "test.refused"})
            is None
        )
        for item in row.get("declaration_exceptions", ()):
            for value in item["values"]:
                assert declaration_problem(operation, {item["field"]: value}) is None
        assert declaration_problem(operation, {"status": "UNDECLARED_STATE"}) is not None


def test_each_registered_collection_read_checks_item_refusal_routes() -> None:
    """Partial collections keep healthy rows and worded routes for each refused row."""
    from alphalattice.interface.local_application.answers import (
        ANSWERS,
        collection_answer_fields,
    )
    from alphalattice.interface.local_application.cli_contract import refusal_problem, refusal_words

    operations = sorted(operation for operation in ANSWERS if collection_answer_fields(operation))
    assert operations
    global_refusal = {
        "status": "REFUSED",
        "failure_code": "goal.not_found",
        **refusal_words("goal.not_found"),
    }
    task = str(uuid4())
    for operation in operations:
        fields = collection_answer_fields(operation)
        assert (
            refusal_problem(global_refusal, operation=operation, collection_fields=fields) is None
        ), operation
        model = ANSWERS.get(operation)
        assert model is not None, operation
        assert fields, operation
        for field in fields:
            key = task
            refused_item = {
                "task_id": task,
                "status": "REFUSED",
                "failure_code": "goal.not_found",
                "detail": "This item could not be read.",
                "next_action": "REPLAN",
            }
            healthy_item = {"task_id": str(uuid4()), "status": "READY"}
            if operation == "ACTIVITY_LIST" and field == "tasks":
                body = {
                    "status": "PARTIAL",
                    field: {healthy_item["task_id"]: healthy_item, key: refused_item},
                }
            else:
                body = {"status": "PARTIAL", field: [healthy_item, refused_item]}
            problem = refusal_problem(body, operation=operation, collection_fields=fields)
            item_path = (
                f"{operation}.{field}[{key}]"
                if isinstance(body[field], dict)
                else f"{operation}.{field}[1]"
            )
            assert problem and item_path in problem, operation

            refused_item["next_requests"] = {"read-task": {"operation": "STATUS", "task_id": task}}
            assert refusal_problem(body, operation=operation, collection_fields=fields) is None, (
                operation
            )
            body["status"] = "REFUSED"
            problem = refusal_problem(body, operation=operation, collection_fields=fields)
            assert problem and "refused the collection while returning item rows" in problem

    task_fields = collection_answer_fields("TASKS")
    assert "tasks" in task_fields
    failed_work = {
        "task_id": task,
        "lifecycle": "BLOCKED",
        "latest_failure_code": "feature_trial.step_failed",
        "failure_code": "feature_trial.step_failed",
        "detail": "The Task's work stopped at a failed step; its record was read.",
    }
    readable_tasks = {"status": "TASKS", "tasks": [failed_work]}
    assert refusal_problem(readable_tasks, operation="TASKS", collection_fields=task_fields) is None


def test_every_read_reads_its_whole_selection_again_from_its_answer() -> None:
    """Every saved read preserves its explicit selection, defaults and absent first Task."""
    table = command_table()
    samples = {"string": "s-1", "integer": 3, "number": 1.5, "boolean": True}
    scalar_checked = defaults_checked = 0
    readbacks = []
    for operation in sorted(table["reads"]):
        fields = table["fields"][operation]
        allowed = frozenset(fields["allowed"])
        if operation == "REFLECTION_READ":
            for (selector,) in table["alternatives"][operation]:
                request = {"operation": operation, selector: str(uuid4())}
                body = {"status": "REFLECTION_READ", "goal_id": str(uuid4())}
                saved = named_read(request, body)
                assert client.continued(operation, saved, {}, allowed) == request
                with pytest.raises(
                    client.LocalResearchClientError, match="bound_reference_override"
                ):
                    client.continued(operation, saved, {selector: str(uuid4())}, allowed)
            bare = named_read({"operation": operation}, {"status": "REFLECTION_READ"})
            with pytest.raises(
                client.LocalResearchClientError, match=r"observation\.question_scope_invalid"
            ):
                client.continued(operation, bare, {}, allowed)
            defaults_checked += 1
            continue
        targets = {name: str(uuid4()) for name in ("task_id", "goal_id") if name in allowed}
        named = {
            name: (str(uuid4()) if name.endswith("_id") else "a" * 64)
            for name in sorted(set(fields["required"]) | ({"goal_id"} & allowed))
        }
        answer = {
            "status": "AVAILABLE",
            **named,
            "next_requests": {"next": {"operation": operation, **named, "next_page_marker": 2}},
        }
        saved = named_read({"operation": operation, **named}, answer)
        assert saved["read_request"] == {"operation": operation, **named}, operation
        again = client.continued(operation, saved, {}, allowed)
        assert "next_page_marker" not in again, (operation, again)
        assert {name: again.get(name) for name in named} == named, (operation, again)
        defaults_checked += 1
        if "task_id" in allowed and "task_id" not in fields["required"]:
            readbacks.append(operation)
            before = named_read({"operation": operation}, {"status": "NOT_STARTED"})
            assert client.continued(operation, before, {}, allowed) == {"operation": operation}
            task = str(uuid4())
            after = named_read({"operation": operation}, {"status": "SUCCEEDED", "task_id": task})
            assert client.continued(operation, after, {}, allowed) == {
                "operation": operation,
                "task_id": task,
            }
        for name in sorted(allowed - set(targets)):
            kinds = [kind for kind in table["types"].get(name, ()) if kind in samples]
            if not kinds:
                continue
            request = {"operation": operation, **targets, name: samples[kinds[0]]}
            echoed = {key: value for key, value in request.items() if key != "operation"}
            other = {"next_requests": {"next": {**request, name: samples[kinds[0]]}}}
            other["next_requests"]["next"].update(dict.fromkeys(targets, str(uuid4())))
            for body in ({"status": "OK"}, {"status": "OK", **echoed}, {"status": "OK", **other}):
                again = client.continued(operation, named_read(request, body), {}, allowed)
                assert {key: again.get(key) for key in request} == request, (operation, name)
            scalar_checked += 1
    assert scalar_checked > 100, scalar_checked
    assert defaults_checked == len(table["reads"]) and defaults_checked > 50
    assert "DATA_UPDATE_READBACK" in readbacks, readbacks
    status = frozenset(table["fields"]["STATUS"]["allowed"])
    bare = named_read({"operation": "STATUS"}, {"status": "AVAILABLE"})
    with pytest.raises(client.LocalResearchClientError, match="response_reference_missing"):
        client.continued("STATUS", bare, {}, status)
    assert named_read({"operation": "RUN", "spec": {}}, {"status": "OK"}) == {"status": "OK"}
    refusal = {"status": "REFUSED", "failure_code": "goal.not_found"}
    assert named_read({"operation": "REPORT", "result_hash": "a" * 64}, refusal) == refusal
    assert named_read({"operation": "REPORT"}, {"status": "OK"}) == {
        "status": "OK",
        "read_request": {"operation": "REPORT"},
    }
    goal, first, latest = str(uuid4()), "1" * 64, "2" * 64
    revision = named_read(
        {"operation": "GOAL_SHOW", "goal_id": goal, "goal_hash": first},
        {
            "status": "GOAL",
            "goal_id": goal,
            "goal_hash": first,
            "next_requests": {
                "show": {"operation": "GOAL_SHOW", "goal_id": goal},
                "prior_revision": {"operation": "GOAL_SHOW", "goal_hash": latest},
            },
        },
    )
    shown_again = client.continued(
        "GOAL_SHOW", revision, {}, frozenset(table["fields"]["GOAL_SHOW"]["allowed"])
    )
    assert (shown_again["goal_id"], shown_again["goal_hash"]) == (goal, first)


def test_an_unrelated_saved_answer_never_reads_default_controls() -> None:
    """A continuation without an input refuses before reading an anchor."""
    from alphalattice.interface.local_application.cli_contract import client_refusal, command_table
    from alphalattice.interface.local_application.client import LocalResearchClientError, continued

    allowed = frozenset(command_table()["fields"]["EXPERIMENT_CONTROLS"]["allowed"])
    with pytest.raises(
        LocalResearchClientError, match=r"local_client\.response_reference_missing"
    ) as caught:
        continued("EXPERIMENT_CONTROLS", {"status": "SUCCEEDED", "publication": {}}, {}, allowed)
    assert client_refusal(str(caught.value)).detail


def test_a_continued_page_keeps_the_ids_its_list_watches() -> None:
    """A continued page keeps the identities its list watches."""

    from alphalattice.interface.local_application.cli_contract import named_read
    from alphalattice.interface.local_application.client import continued

    task = str(uuid4())
    sent = {"operation": "ACTIVITY_LIST", "watch": [task], "limit": 1}
    page = named_read(sent, {"status": "ACTIVITY", "events": [], "next_cursor": "c-1"})
    assert page["read_request"] == {"operation": "ACTIVITY_LIST", "watch": [task], "limit": 1}
    following = continued(
        "ACTIVITY_LIST", page, {"after": "c-1"}, frozenset({"after", "limit", "watch"})
    )
    assert following["watch"] == [task] and following["limit"] == 1
    assert following["after"] == "c-1"


def test_a_saved_default_read_reads_its_own_page_again(
    tmp_path: Path, monkeypatch: Any, capsys: Any, fake_host: Any
) -> None:
    """A saved default read reads its own page again."""

    from alphalattice.interface.local_application import cli

    sent = fake_host.sent
    first = {
        "status": "AVAILABLE",
        "factors": [{"factor_id": "first-page"}],
        "next_requests": {"next": {"operation": "FEATURE_EXTENSIONS", "extensions_page": 2}},
    }

    fake_host.answer = lambda _: json.loads(json.dumps(first))
    saved = tmp_path / "p.json"
    listing = ["--workspace", str(tmp_path), "feature", "list"]
    assert cli.main([*listing, "--output", str(saved)], serve=lambda _: 99) == 0
    kept = json.loads(saved.read_text(encoding="utf-8"))
    assert kept["read_request"] == {"operation": "FEATURE_EXTENSIONS"}, kept
    capsys.readouterr()
    again = [*listing, "--from", str(saved), "--section", "factors.0.factor_id"]
    assert cli.main(again, serve=lambda _: 99) == 0
    assert "first-page" in capsys.readouterr().out
    assert sent == [{"operation": "FEATURE_EXTENSIONS"}] * 2, sent
    next_page = ["--workspace", str(tmp_path), *saved_offer_line(saved, "next")]
    assert cli.main(next_page, serve=lambda _: 99) == 0
    assert sent[-1] == {"operation": "FEATURE_EXTENSIONS", "extensions_page": 2}, sent


def test_a_read_alias_preserves_its_field_map_and_explicit_selection() -> None:
    """Read aliases preserve owner field maps and let an explicit selection replace a default."""
    table = command_table()
    plan, task = "a" * 64, str(uuid4())

    def allowed(operation: str) -> frozenset[str]:
        return frozenset(table["fields"][operation]["allowed"])

    report = named_read({"operation": "REPORT", "result_hash": plan}, {"status": "OK"})
    assert report["read_request"] == {"operation": "REPORT", "result_hash": plan}
    finding = named_read(
        {"operation": "CRO_REVIEW_FINDING", "finding_handle": "f-1", "result_hash": None},
        {"status": "FINDING"},
    )
    kept = {"operation": "CRO_REVIEW_FINDING", "finding_handle": "f-1"}
    assert finding == {"status": "FINDING", "read_request": kept}
    review = {"status": "FEATURE_REVIEW", "feature_plan_hash": plan, "factor_id": "f1"}
    again = client.continued("FEATURE_REVIEW", review, {}, allowed("FEATURE_REVIEW"))
    assert (again["feature_plan_hash"], again["feature_factor_id"]) == (plan, "f1")
    flagged = client.continued(
        "FEATURE_REVIEW", review, {"feature_factor_id": "f2"}, allowed("FEATURE_REVIEW")
    )
    assert flagged["feature_factor_id"] == "f2"
    packet = client.continued(
        "EVIDENCE_PACKET",
        {"status": "PACKET", "prepared_task_id": task, "prepared_unit_id": "u02"},
        {},
        allowed("EVIDENCE_PACKET"),
    )
    assert (packet["task_id"], packet["evidence_unit_id"]) == (task, "u02")
    assert (
        client.continued("CRO_REVIEW_FINDING", finding, {}, allowed("CRO_REVIEW_FINDING"))[
            "finding_handle"
        ]
        == "f-1"
    )
    for operation in ("EXPERIMENT_READBACK", "PORTFOLIO_READBACK"):
        day = {"operation": operation, "task_id": task, "portfolio_session": "2026-09-01"}
        if operation == "PORTFOLIO_READBACK":
            day["performance"] = "latest"
        shown = named_read(day, {"status": "EXPERIMENT_PUBLISHED", "task_id": task})
        assert client.continued(operation, shown, {}, allowed(operation)) == day
        moved = client.continued(
            operation, shown, {"portfolio_session": "2026-09-02"}, allowed(operation)
        )
        assert moved == {**day, "portfolio_session": "2026-09-02"}
    package = {"operation": "CONTROLS", "strategy_package_id": "pkg-b"}
    controls = named_read(package, {"status": "CONTROLS", "strategy_package_id": "pkg-b"})
    assert client.continued("CONTROLS", controls, {}, allowed("CONTROLS")) == package


@pytest.mark.proves("local_application.a_reports_page_stands_in_its_own_file")
@pytest.mark.parametrize("pages", [("one", "one"), ("one", "two")], ids=["same", "different"])
def test_coming_to_the_same_report_name_together(tmp_path, monkeypatch, pages):
    """Real file publication interleaves two exports between name selection and exclusive create."""
    import errno

    from alphalattice.interface.local_application.record_report import short

    goal, barrier = str(uuid4()), Barrier(2)
    stem = f"record-{short(goal)}"
    document = {"operation": "GOAL_EXPORT", "goal_id": goal}
    opened = Path.open

    def first(path):
        return path.parent == tmp_path / "output" and path.name == stem + ".html"

    def open_together(path, mode="r", *args, **kwargs):
        sibling = path.parent == tmp_path / "output" and path.name.startswith(f".{stem}.html.")
        if mode == "xb" and (first(path) or sibling):
            barrier.wait(timeout=5)
        return opened(path, mode, *args, **kwargs)

    def unsupported_link(path, target):
        raise OSError(errno.EOPNOTSUPP, "This project volume has no hardlinks", path)

    read, scanned = Path.read_bytes, set()

    def held_once(path):  # a virus scanner opens each new page before its writer reads it again
        if path.parent == tmp_path / "output" and path.is_file() and path not in scanned:
            scanned.add(path)
            raise PermissionError(errno.EACCES, "Another program holds the file", path)
        return read(path)

    monkeypatch.setattr(Path, "open", open_together)
    monkeypatch.setattr(Path, "hardlink_to", unsupported_link)
    monkeypatch.setattr(Path, "read_bytes", held_once)

    def export(text):
        return client.report_page(tmp_path, document, {"goal_id": goal, "html": text})

    with ThreadPoolExecutor(max_workers=2) as workers:
        replies = list(workers.map(export, pages))
    assert all("report_page" in reply for reply in replies), replies
    names = [Path(reply["report_page"]["file"]) for reply in replies]
    assert tuple(name.read_text("utf-8") for name in names) == pages
    assert len(set(names)) == len(set(pages))
    assert sorted(name.name for name in set(names)) == [
        f"{stem}{suffix}.html" for suffix in ([""] if pages[0] == pages[1] else ["-2", ""])
    ]


@pytest.mark.proves("local_application.a_reports_page_stands_in_its_own_file")
def test_a_completed_goal_names_its_page_and_keeps_the_answer_it_gives_once(
    tmp_path: Path, fake_host, capsys, monkeypatch
) -> None:
    """Given no `--output`, a goal's one file keeps its latest whole answer, each page in it named
    by its file; its next step is sent from there. A page that cannot be written is named by its
    refusal, and any other write keeps nothing: run again, it reads by `--section`."""
    goal, page, inner = str(uuid4()), f"<!doctype html><p>{'g' * 40_000}</p>", "<p>Delivery</p>"
    delivery = {"html": inner, "rows": ["r" * 5_000]}
    report = {"goal_id": goal, "html": page, "portfolio_deliveries": [delivery]}
    export = {"operation": "GOAL_EXPORT", "goal_id": goal}
    sealed = {"status": "COMPLETE", "goal_id": goal, "next_requests": {"export": export}}
    fake_host.answer = {**sealed, "report": report}
    done = tmp_path / "done.yaml"
    done.write_text("outcome: ACHIEVED\nsummary: Done.\n", encoding="utf-8")
    here = ["--workspace", str(tmp_path)]
    line = [*here, "goal", "submit", goal, "--revision", f"blake3:{'a' * 64}", "--file", str(done)]

    printed = []
    for _ in range(2):
        assert cli.main(line, serve=lambda _: 99) == 0
        printed.append(capsys.readouterr().out)

    first, again = map(json.loads, printed)
    assert all(len(text) <= PRINT_BYTES for text in printed)
    opened = first["report_page"]["file"]
    assert again["report_page"]["file"] == opened and Path(opened).read_text("utf-8") == page
    saved = Path(first["output_file"])
    folder = tmp_path / "output" / "answers"
    assert saved == folder / f"goal-submit-{goal}.json" and again["output_file"] == str(saved)
    kept = json.loads(saved.read_text("utf-8"))["report"]
    assert kept["html"] == {"file": opened}
    apart = kept["portfolio_deliveries"][0]
    assert Path(apart["html"]["file"]).read_text("utf-8") == inner
    assert apart["rows"] == delivery["rows"] and "report" in first["omitted_sections"]
    read = [*here, "answer", "show", "--file", str(saved), "--section", "report"]
    assert cli.main(read, serve=lambda _: 99) == 0
    sent = [*here, *saved_offer_line(saved, "export", tmp_path / "export-request.json")]
    assert cli.main(sent, serve=lambda _: 99) == 0
    assert fake_host.sent[-1] == export
    capsys.readouterr()

    fake_host.answer = {"status": "PLANNED", "calibration": {"rows": ["r" * 9_000]}}
    plan = [*here, "research-update", "plan", "--package", "p", "--date", "2026-12-24"]
    assert cli.main(plan, serve=lambda _: 99) == 0
    shown = json.loads(capsys.readouterr().out)
    assert "calibration" in shown["omitted_sections"] and "output_file" not in shown
    assert [path.name for path in folder.iterdir()] == [saved.name]
    given = {
        ("activity", "wait"): ["--goal", goal],
        ("committee", "wait"): ["--update", "u", "--role", "PM", "--key", "k"],
        ("review", "continue"): ["--dir", str(tmp_path)],
        ("committee", "open"): ["--update", goal],
        ("goal", "show"): [goal],
        ("research-update", "run"): ["--plan", f"blake3:{'a' * 64}"],
        ("task", "show"): [goal],
    }
    asked = list[object]()
    with monkeypatch.context() as patched:
        patched.setattr(client, "run", lambda args, *_a, **_k: asked.append(args.section) or 0)
        read = [words for words, head in HEADS.items() if not head.kept_by]
        for words in read:  # a part its head leaves out is asked of the command itself
            cli.main([*here, *words, *given.get(words, ()), "--section", "a.b"], serve=lambda _: 99)
    assert asked == ["a.b"] * len(read)

    fake_host.answer = {**sealed, "report": {**report, "html": page + "<!-- another -->"}}
    pages = tmp_path / "output" / "pages"
    shutil.rmtree(pages)
    pages.write_text("A file where the pages' folder stood.", encoding="utf-8")
    Path(opened).with_stem(f"{Path(opened).stem}-2").mkdir()
    for view in ("summary", "full"):
        assert cli.main([*here, "--view", view, *line[2:]], serve=lambda _: 99) == 0
        out = capsys.readouterr().out
        failed = json.loads(out)
        assert failed["local_failure"]["failure_code"] == client.PAGE_REFUSED
        assert failed["status"] == "COMPLETE" and "ggg" not in out
