"""An answer an agent acts on prints its step first, within a bound, and names every other part."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.interface.local_application import answer_heads, cli_contract, client, mcp_stdio

TEST_SOURCE = "src/alphalattice/interface/local_application/answer_heads.py"

ASK = {
    "kind": "network.daily_updates",
    "prompt": {"question": "May I? " + "q" * 900},
    "prompt_zh": {"question": "\u53ef\u4ee5\u5417\uff1f"},
    "relay": [["alphalattice", "policy", "set"]],
}
LINE = "alphalattice --workspace " + "w" * 560 + " road run"


def _answer(body: dict[str, Any], **step: Any) -> dict[str, Any]:
    return {"status": "OK", "outcome": "OK", "output_file": "a.json", **step, "data": body}


def _head_size(shown: dict[str, Any]) -> int:
    """What an answer prints before all that did not fit its head."""
    head = [*shown][: [*shown].index("data") + 1]
    return answer_heads.size({key: shown[key] for key in head})


def _parts(body: dict[str, Any], shown: dict[str, Any]) -> set[str]:
    """The parts of an answer its print neither holds nor names."""
    names = shown["omitted_sections"]
    return {
        key
        for key in body
        if key not in {*shown, *shown["data"]}
        and not any(name.split(".")[0] in (key, answer_heads.WHOLE) for name in names)
    }


@pytest.mark.proves("local_application.an_answers_head_names_all_it_leaves")
@pytest.mark.parametrize("words", answer_heads.HEADS, ids=" ".join)
def test_each_commands_answer_prints_its_step_and_names_the_rest(
    words: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An answer of megabytes prints under the bound, encoded once however often its print is
    fitted, and `--section` reads each part it names. A step it owes, the wait for what it began
    among them, stands first and alone; else the offers that fit are the first by name."""
    weighed, size = list[int](), answer_heads.size
    monkeypatch.setattr(answer_heads, "size", lambda v: weighed.append(n := size(v)) or n)
    head = answer_heads.HEADS[words]
    offers = {name: {"operation": "STATUS", "note": name} for name in ("other", *head.leads)}
    body: dict[str, Any] = {"next_requests": offers, "record": {"text": "r" * 3_000_000}}
    for path in head.facts:
        if not path.startswith("next_requests."):
            answer_heads._put(body, path, f"the {path}")
    commands = {name: f"{LINE} {name}" for name in offers}

    answer, sizes = (
        _answer(body, detail="d" * 300, next_commands=commands),
        answer_heads.weigh(body, head),
    )
    owed = {**answer, "next_action": "WAIT_FOR_TASK"}
    shown, waits = (answer_heads.draw(one, head, sizes=sizes) for one in (answer, owed))
    assert shown == answer_heads.draw({**answer, "output_file": "b.json"}, head, sizes=sizes) | {
        "output_file": "a.json"
    }

    assert len(head.facts) <= 8 and list(shown)[:2] == ["status", "detail"]
    assert sum(n > 1_000_000 for n in weighed) == 1
    assert waits["next_commands"] == {(lead := (*head.leads, "other")[0]): commands[lead]}
    fit = [*shown["next_commands"]]
    held = [*head.leads, "other"] if "wait" in commands else sorted(commands)
    assert fit == held[: len(fit)] != []
    for one in (shown, waits):
        assert size(one) <= answer_heads.PRINT_BYTES
        assert _head_size(one) <= answer_heads.HEAD_BYTES
        assert not _parts(body, one) and "record" in one["omitted_sections"]
        for path in one["omitted_sections"]:
            whole = path == answer_heads.WHOLE
            part = body if whole else answer_heads.at(body, path)
            assert client.answer_part(body, path)["value"] == part


@pytest.mark.proves("local_application.an_answers_head_names_all_it_leaves")
@pytest.mark.parametrize("room", [answer_heads.PRINT_BYTES, 1_100], ids=["roomy", "tight"])
@pytest.mark.parametrize("words", answer_heads.HEADS, ids=" ".join)
def test_while_its_task_runs_every_head_goes_on_by_the_wait(
    words: tuple[str, str], room: int
) -> None:
    """The wait is a fact of the Task: no list of a head puts another offer before it, or gives it
    way where the print is tight."""
    head = answer_heads.HEADS[words]
    ways = {name: f"{LINE} {name}" for name in ("review", *head.leads, "wait")}
    body = {"task_id": "a-task", "status": "RUNNING", "summary": "s" * 300}

    shown = answer_heads.draw(
        _answer(body, status="RUNNING", outcome="PENDING", next_commands=ways), head, room=room
    )

    assert next(iter(shown["next_commands"])) == "wait"
    assert shown["next_commands"]["wait"] == ways["wait"]


@pytest.mark.proves("local_application.an_answers_head_names_all_it_leaves")
def test_while_its_task_runs_an_answer_offers_nothing_that_needs_its_end() -> None:
    """Its state, its stop and the run that joins it stay. What it has yet to make, and what is
    made of that, are there once it has ended, or stopped, as every other answer keeps its own."""
    stays = ("STATUS", "DATA_UPDATE_READBACK", "CANCEL", "ROAD_RUN", "RESEARCH_STRATEGY_CONTROLS")
    needs = ("EVIDENCE_PACKET", "EVIDENCE_CRO", "RESEARCH_UPDATE_PLAN")
    own, later = (
        {op: {"operation": op, "task_id": "a-task"} for op in ops} for ops in (stays, needs)
    )
    later["other"] = {"operation": "DATA_UPDATE_READBACK", "task_id": "another"}
    forms = {"verdict": {"request": later["EVIDENCE_CRO"], "choose": ["outcome"]}}
    answer = {"task_id": "a-task", "next_requests": {**later, **own}, "next_templates": forms}

    for state in ("QUEUED", "RUNNING", "CANCEL_REQUESTED"):
        runs = cli_contract.while_its_task_runs({**answer, "lifecycle": state})
        assert (runs["next_requests"], runs["next_templates"]) == (own, {})
    for state in ("SUCCEEDED", "BLOCKED", "DEFERRED", "REVIEW_PENDING", "RECOVERY_REQUIRED"):
        ended = {**answer, "lifecycle": state}
        assert cli_contract.while_its_task_runs(ended) is ended


@pytest.mark.proves("local_application.a_tight_first_use_answer_keeps_its_next_command")
@pytest.mark.parametrize("asks", [[ASK], [ASK, {**ASK, "kind": "review.analyst_reads"}]], ids=len)
def test_the_persons_words_and_the_next_command_are_never_cut(asks: list[dict[str, Any]]) -> None:
    """What does not fit the head stands whole right after it, and the names give way to `data`,
    which reads the whole answer; what each reply sends stays by its path."""
    first = {"ask_now": asks, "stopped_at": "s" * 900, "date": {"day": "d" * 900}}
    many = {f"part_{at}_of_the_first_use_answer": "p" * 90 for at in range(120)}
    body = {"first_use": first, "road": "r" * 9_000, **many}
    head = answer_heads.HEADS[("first-use", "prepare")]
    answer = _answer(body, detail="d" * 400, next_command=LINE, context={"workspace": "w" * 700})

    english, chinese = (answer_heads.draw(answer, head, language=said) for said in ("en", "zh"))

    assert [ask["prompt"] for ask in english["ask_now"]] == [ASK["prompt"]] * len(asks)
    assert [ask["prompt_zh"] for ask in chinese["ask_now"]] == [ASK["prompt_zh"]] * len(asks)
    assert not any("prompt" in ask for ask in chinese["ask_now"])
    for shown in (english, chinese):
        assert shown["next_command"] == LINE
        assert answer_heads.size(shown) <= answer_heads.PRINT_BYTES
        assert _head_size(shown) <= answer_heads.HEAD_BYTES and not _parts(body, shown)
        assert shown["omitted_sections"][-1] == answer_heads.WHOLE
    assert client.answer_part(body, "first_use.ask_now")["value"] == asks
    assert client.answer_part(body, answer_heads.WHOLE)["value"] == body


@pytest.mark.proves("local_application.an_answers_head_names_all_it_leaves")
def test_a_refusal_an_end_and_an_endless_command_each_say_the_way_on() -> None:
    """A refusal gives every way back the print holds, an end none, and a command or a question too
    long for the whole print its path."""
    head = answer_heads.HEADS[("goal", "submit")]
    ways = {"serve": f"{LINE} serve", "retry": f"{LINE} retry"}
    refused = {"status": "REFUSED", "failure_code": "a.b", "next_commands": ways, "data": None}
    assert answer_heads.draw(refused, head)["next_commands"] == ways
    lines = answer_heads.draw({**refused, "next_commands": [LINE]}, head)
    assert (lines["next_commands"], lines["failure_code"]) == ([LINE], "a.b")
    # A way back short enough for the head stands in it; a longer one is named by its path.
    asks = {way: {"operation": way} for way in ("TASKS", "STATUS", "s" * 1_500)}
    held = answer_heads.draw(
        {**refused, "next_requests": asks, "data": {"next_requests": asks}}, head
    )
    assert "TASKS" in held["next_requests"] and "STATUS" in held["next_requests"]
    assert held["omitted_sections"] == ["next_requests." + "s" * 1_500]

    ended = answer_heads.draw(_answer({"state": "ACHIEVED"}), head)
    assert ended["data"] == {"state": "ACHIEVED"} and ended["next_requests"] is None
    assert ended["next_commands"] is None and "next_templates" not in ended

    body = {"next_requests": {"complete": {"operation": "GOAL_SUBMIT"}}}
    endless = _answer(body, next_commands={"complete": "x" * 5_000})
    shown = answer_heads.draw(endless, head)
    assert shown["next_commands"] is None
    assert shown["omitted_sections"] == ["next_requests.complete"]
    asks = [{"kind": "review.analyst_reads", "prompt": {"question": "q" * 5_000}}]
    first = {"ask_now": asks, "continuation": "c" * 5_000}
    held = answer_heads.draw(
        _answer({"first_use": first}, next_command=first["continuation"]), head
    )
    assert {"first_use.ask_now", "first_use.continuation"} <= {*held["omitted_sections"]}
    # A command the client made is no part of the owner's answer: it stands though it is longer.
    made, few = LINE * 5, [{"kind": "a.b", "prompt": {"question": "q" * 2_000}}]
    shown = answer_heads.draw(_answer({"first_use": {"ask_now": few}}, next_command=made), head)
    assert shown["next_command"] == made and "first_use.ask_now" in shown["omitted_sections"]
    shown = answer_heads.draw(_answer({"state": "RUNNING"}, next_command="x" * 5_000), head)
    assert shown["omitted_sections"] == [] and shown["next_left"]["list"] == "--view full"
    shown = answer_heads.draw(_answer({"first_use": {"ask_now": asks}}, next_command=LINE), head)
    assert shown["next_command"] == LINE and "ask_now" not in shown
    assert "first_use.ask_now" in shown["omitted_sections"]
    assert answer_heads.size(shown) <= answer_heads.PRINT_BYTES


@pytest.mark.proves("local_application.an_answers_head_names_all_it_leaves")
@pytest.mark.parametrize(("folder", "sent"), [(420, True), (780, False)], ids=["long", "longer"])
def test_a_refusal_in_a_long_folder_keeps_its_way_back_in_both_forms(
    folder: int, sent: bool
) -> None:
    """The line a person types always, and the request an agent sends while the print holds it;
    where the command stands gives way before either."""
    line = ["alphalattice", "--workspace", "f" * folder, "serve"]
    answer = {
        "status": "REFUSED",
        "detail": " ".join(["Run", *line, "then", *line]),
        "failure_code": "local_client.service_not_running",
        "next_commands": {"serve": " ".join(line), "retry": " ".join([*line[:3], "task show"])},
        "next_requests": {"serve": {"argv": line}},
        "context": {"workspace": "f" * folder, "purpose": "p" * 1_400},
        "data": None,
    }
    assert answer_heads.size(answer) > answer_heads.PRINT_BYTES
    shown = answer_heads.draw(answer, answer_heads.HEADS["task", "show"])
    assert answer_heads.size(shown) <= answer_heads.PRINT_BYTES
    assert shown["next_commands"] == answer["next_commands"] and "context" not in shown
    assert shown["next_requests"] == (answer["next_requests"] if sent else None)


@pytest.mark.proves("local_application.an_answers_head_names_all_it_leaves")
@pytest.mark.parametrize(
    ("stopped", "first"), [("BLOCKED", "network"), ("RECOVERY_REQUIRED", "run")], ids=str.lower
)
def test_a_road_at_a_blocked_task_prints_the_step_it_owes_first(stopped: str, first: str) -> None:
    """The run sent again meets a blocked Task's refusal until the owed step is done; it resumes
    an interrupted one."""
    head, lines = answer_heads.HEADS[("road", "run")], {"network": "read it", "run": "again"}
    body = {"next_requests": lines, "checkpoint": {"lifecycle": stopped}}
    answer = _answer(body, outcome="REFUSED", next_commands=lines)
    assert next(iter(answer_heads.draw(answer, head)["next_commands"])) == first


@pytest.mark.proves("local_application.an_answers_head_names_all_it_leaves")
def test_the_templates_of_one_choice_stand_as_one() -> None:
    """The first of a verdict's outcomes alone would read as the answer's own choice; those whose
    commands differ stand beside each other."""
    head = answer_heads.HEADS[("committee", "wait")]
    outcomes = ("DECLINE", "PROCEED", "PROCEED_WITH_NOTES")
    ways: dict[str, Any] = {f"verdict:{said}": {"command": f"send {said}"} for said in outcomes}
    body = {"next_requests": {way: {"outcome": way} for way in ways}}

    shown = answer_heads.draw(_answer(body, next_templates=ways), head)

    words = "|".join(outcomes)
    one = {"command": f"send <{words}>", "choose": [words]}
    assert shown["next_templates"] == {f"verdict:<{words}>": one}
    assert shown["omitted_sections"] == []
    apart = {**ways, "verdict:DECLINE": {"command": "send no"}}
    each = answer_heads.draw(_answer(body, next_templates=apart), head)
    assert each["next_templates"] == apart and each["omitted_sections"] == []


@pytest.mark.proves("local_application.an_answers_head_names_all_it_leaves")
def test_a_wait_prints_each_message_addressed_to_its_reader_whole() -> None:
    """Messages past their room wait for the next wait, the first of them named by its path; a
    first one that alone is longer stands without its words, which are named."""
    said = [{"id": f"m{at}", "text": "t" * 5_000, "row": "<li>"} for at in range(4)]
    body = {"for_you": ["m1", "m2", "m3"], "messages": said, "waiting_on": []}

    delivered = answer_heads.addressed(body)
    shown = answer_heads.draw(
        _answer(body), answer_heads.HEADS[("committee", "wait")], messages=delivered
    )

    assert shown["data"]["messages"] == [{"id": f"m{at}", "text": "t" * 5_000} for at in (1, 2)]
    rest = {**shown, "data": {**shown["data"], "messages": []}}
    assert answer_heads.size(rest) <= answer_heads.PRINT_BYTES
    assert "messages.3" in shown["omitted_sections"]
    assert client.answer_part(body, "messages.3")["value"] == said[3]
    long = {"id": "m9", "role": "CRO", "text": "\u957f" * 4_000, "lines": {"H1": "Why"}}
    printed, left = answer_heads.addressed({"for_you": ["m9"], "messages": [long]})
    words = {"_omitted": "text", "utf8_bytes": 12_000}
    assert printed == [{"id": "m9", "role": "CRO", "text": words}]
    assert left == ["messages.0.text", "messages.0.lines"]


@pytest.mark.proves("local_application.an_answers_head_names_all_it_leaves")
def test_a_commands_lines_leave_its_answer_the_room_of_its_step() -> None:
    """Previews and steps take little, a question and a receipt more; the rest are counted."""
    allowance, printed = client._PrintAllowance(answer_heads.PRINT_BYTES, head=True), io.StringIO()
    for kind, line in (
        ("preview", "p" * 3_000),
        ("step", "s" * 300),
        ("step", "t" * 300),
        ("receipt", "r" * 500),
        ("prompt", "a" * 700),
        ("prompt", "b" * 700),
    ):
        allowance.emit(line, printed, kind=kind)

    assert [line[0] for line in printed.getvalue().splitlines()] == ["s", "r", "a"]
    assert allowance.withheld == {"preview": 1, "step": 1, "prompt": 1}
    assert answer_heads.PRINT_BYTES - allowance.spent >= client._HEAD_ROOM_ASKED


@pytest.mark.proves("local_application.an_answers_head_names_all_it_leaves")
def test_a_servers_reply_is_written_out_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """A large reply is weighed for its head and not written out whole beside it."""
    written, dumps = list[int](), json.dumps
    monkeypatch.setattr(
        json, "dumps", lambda *a, **k: written.append(len(s := dumps(*a, **k))) or s
    )
    resources = SimpleNamespace(save=lambda _reply: "alphalattice://answer/1")
    answer = {"status": "OK", "goal_id": "g", "record": {"text": "r" * 3_000_000}}
    reply = mcp_stdio._OwnerReply(answer, raw=b"{}")

    result = mcp_stdio._tool_result(reply, resources, answer_heads.HEADS[("goal", "show")])

    assert sum(characters > 1_000_000 for characters in written) == 1
    assert "record" in result.structured_content["omitted_sections"]
    assert result.structured_content["resource_uri"] == "alphalattice://answer/1"


@pytest.mark.proves("local_application.a_saved_answer_is_searched_line_by_line")
def test_two_writers_of_one_file_each_put_their_own_answer_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second answer kept between the first's staging and its replacement takes none of the
    first's bytes, and the last put in place stands whole."""
    path, placed = tmp_path / "answers" / "goal.json", list[bytes]()
    replace_file = client.replace_with_retry

    def replace(staged: Path, target: Path, **options: Any) -> None:
        if not placed:
            placed.append(b"")
            client._write_new(path, b"second", replace=True)
        replace_file(staged, target, **options)
        placed.append(target.read_bytes())

    monkeypatch.setattr(client, "replace_with_retry", replace)
    client._write_new(path, b"first", replace=True)
    assert placed == [b"", b"second", b"first"]
    assert [kept.name for kept in path.parent.iterdir()] == ["goal.json"]


@pytest.mark.proves("local_application.a_saved_answer_is_searched_line_by_line")
def test_a_saved_answer_stands_on_a_line_a_part_with_its_value_equal() -> None:
    """A part too long for a line gives each member its own, and a list of numbers fills its."""
    body = {
        "status": "OK",
        "record": {"rows": [{"n": at, "text": "t" * 90} for at in range(50)], "of": {}},
        "days": list(range(3_000)),
        "none": [],
    }
    saved = client.saved_answer_json(body)
    lines = saved.decode("utf-8").splitlines()

    assert json.loads(saved) == body
    assert lines[1] == '"status": "OK",' and '"none": []' in lines
    assert max(map(len, lines)) <= client._SAVED_LINE_BYTES + 100
