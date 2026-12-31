"""How a work was done, from its calls and what its owners kept: its steps in their order, what
stands under each, what was refused before it was taken, and what the next work should know."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from alphalattice.interface.local_application.cli_contract import command_table
from alphalattice.interface.local_application.process_page import (
    FEWEST,
    STEPS,
    TEXT,
    ProcessPage,
    Told,
    Work,
    lost_steps,
)
from alphalattice.interface.local_application.tool_shelf import tools_by_command

TEST_SOURCE = "src/alphalattice/interface/local_application/process_page.py"

COMMANDS, TOOLS = list(command_table()["commands"]), tools_by_command()  # both read once, here
S = 1_000_000
NOTHING: dict[str, list[Any]] = {
    name: []
    for name in ("tasks", "tries", "answers", "handed", "asked", "notes", "refused", "scripts")
}
READS = dict.fromkeys(
    ("companies", "days", "first", "last", "ahead", "model", "held", "factors"), None
)


def call(name: str, began: int, ended: int | None, code: int = 0, **more: Any) -> dict[str, Any]:
    """One call of the program, from one second of the work to another."""
    at = f"{name} {began}"
    own = {"trace_id": at, "span_id": at, "conversation": "c1", "name": name, "steps": []}
    own["parent_span_id"] = None
    times = {"started_us": began * S, "ended_us": None if ended is None else ended * S}
    return own | times | {"exit_code": None if ended is None else code} | more


def task(
    began: int, ended: int, kind: str = "workspace_preparation", **more: Any
) -> dict[str, Any]:
    own = {"id": f"task {began}", "kind": kind, "study": None, "lifecycle": "SUCCEEDED"}
    times = {"asked_us": began * S, "began_us": began * S, "ended_us": ended * S}
    return own | times | {"failure": None, "trial": None, "reads": READS} | more


def tried(name: str, began: int, ended: int, lead: float | None = 0.05) -> list[dict[str, Any]]:
    """A try as the log times it, and as its entry names it."""
    times = {"asked_us": began * S, "began_us": began * S, "ended_us": ended * S}
    word = "passed" if lead else "stopped"
    named = {"name": name, "change": "Fewer names", "left": "Too little", "lead": lead}
    return [
        {"trial": name, "state": "completed", "chance": 0.4, "scripts": None} | times,
        {"trial": name, "word": word} | named,
    ]


def page(
    calls: list[dict[str, Any]],
    told: Told | None = None,
    tries: list[list[dict[str, Any]]] | None = None,
    *,
    ended: int | None = 1000,
    **kept: list[Any],
) -> ProcessPage:
    """A work asked at its first second."""
    asked = tries or []
    work = Work(
        id="work",
        title="Calm",
        asked="Is it so?",
        conclusion="It is.",
        opened_us=0,
        ended_us=None if ended is None else ended * S,
        tries=[one[1] for one in asked],
    )
    held = NOTHING | {"tries": [one[0] for one in asked]} | kept
    return ProcessPage(work, {"calls": calls}, held, told or Told(), "en")


def tree(answer: Mapping[str, Any]) -> list[tuple[int, str, float | None, str]]:
    """Each step by how deep it stands, its name, its seconds and its one count."""
    deep: dict[str | None, int] = {None: -1}
    rows = []
    for step in answer["steps"]:
        deep[step["key"]] = deep[step["parent"]] + 1
        rows.append((deep[step["key"]], step["name"], step["seconds"], step["more"]))
    return rows


@pytest.mark.proves("local_application.a_works_steps_are_told_as_they_ran")
def test_calls_that_do_one_thing_are_one_step_with_what_ran_under_them() -> None:
    """A look is no step; a Task and a try stand under the call they began in, by its times."""
    calls = [
        call("strategy list", 1, 2),
        call("first-use prepare", 3, 60),
        call("task show", 61, 62),
        call("preparation confirm", 70, 90),
        call("strategy judge", 100, 110, 3),
        call("strategy judge", 111, 200),
        call("goal submit", 300, 310),
        call("backup run", 320, 321),
        call("a command no longer here", 330, 331),
    ]
    tries = [tried("20 names", 101, 140), tried("50 names", 112, 190, None)]

    shown = page(calls, tries=tries, tasks=[task(4, 80)], ended=331).answer()

    assert tree(shown) == [
        (0, "Full process", 331.0, ""),
        (1, "Request", 0.0, ""),
        (1, "Data and strategy preparation", 87.0, ""),
        (2, "First data download", 76.0, ""),
        (1, "Backtests", 100.0, ""),
        (2, "20 names", 39.0, "annual excess +5.0%"),
        (2, "50 names", 78.0, ""),
        (1, "Conclusion submitted", 10.0, ""),
        (1, "Workspace backup", 1.0, ""),
        (1, "Operation of another version", 1.0, ""),
    ]
    assert (shown["total"], shown["more"], shown["busy"], shown["lost"]) == (10, 0, 199.0, [])
    assert [line["said"] for line in shown["next"]] == [
        "First data download: 1 min. The result is retained and can be reused.",
        "Variants tested: 2, passed: 1. Refer to these results before adding a variant.",
    ]


@pytest.mark.proves("local_application.a_works_steps_are_told_as_they_ran")
@pytest.mark.parametrize("failed", [False, True])
def test_a_try_holds_the_task_that_judged_it_and_has_its_time(failed: bool) -> None:
    """The command is in the try, not beside it, and one that failed is not hidden by it."""
    ran = {"lifecycle": "BLOCKED"} if failed else {}
    judge = task(101, 141, "strategy_judge", trial="20 names", **ran)

    shown = page(
        [call("strategy judge", 100, 150)], tries=[tried("20 names", 102, 140)], tasks=[judge]
    ).answer()

    assert tree(shown)[2:] == [
        (1, "Backtests", 50.0, ""),
        (2, "20 names", 40.0, "annual excess +5.0%"),
        (3, "Assessing the strategy", 40.0, ""),
    ]
    assert [step["state"] for step in shown["steps"][3:]] == ["failed" if failed else "done"] * 2


@pytest.mark.proves("local_application.a_works_steps_are_told_as_they_ran")
def test_a_pause_of_more_than_half_an_hour_is_in_no_figure_of_time() -> None:
    """A usage limit stopped the agent at 20 for three hours; a long download and half an hour in
    which its app only thought are the work's own time."""
    calls = [
        call("strategy judge", 10, 20),
        call("strategy judge", 10_820, 10_850),
        call("first-use prepare", 10_860, 10_870),
        call("goal submit", 16_860, 16_870),
    ]
    shown = page(calls, tasks=[task(10_861, 15_060)], ended=16_880)

    assert shown.tally()["paused_seconds"] == shown.paused_seconds() == 10_800
    answer = shown.answer()
    assert [(step["seconds"], step["paused"]) for step in answer["steps"]] == [
        (6_080, 10_800),
        (0, 0),
        (40, 10_800),
        (4_200, 0),
        (4_199, 0),
        (10, 0),
    ]
    assert answer["busy"] == 4_250


@pytest.mark.proves("local_application.a_works_steps_are_told_as_they_ran")
@pytest.mark.parametrize("ended", [None, 9_000], ids=["under way", "ended"])
def test_what_has_no_end_on_record_is_no_pause(ended: int | None) -> None:
    """A download still running for forty minutes when the next record comes is work; the pause
    before it began is one still."""
    download = task(4_010, 4_010) | {"ended_us": None, "lifecycle": "RUNNING"}
    calls = [call("strategy judge", 10, 20), call("goal note", 6_410, 6_411)]

    assert page(calls, tasks=[download], ended=ended).paused_seconds() == 3_990

    stopped = [call("strategy judge", 10, 20), call("first-use prepare", 30, None)]
    assert page([*stopped, call("goal note", 6_410, 6_411)], ended=ended).paused_seconds() == 0


@pytest.mark.proves("local_application.a_works_steps_are_told_as_they_ran")
def test_the_time_before_and_after_a_work_is_in_no_figure_of_it() -> None:
    """It took four minutes: what its agent did an hour before takes nothing off them, and what
    it did once the work had ended is no step of it."""
    calls = [
        call("experience record", -3_700, -3_699),
        call("strategy judge", 10, 200),
        call("experience weigh", 3_840, 3_841),
    ]
    shown = page(calls, ended=240)

    assert shown.answer() == page(calls[:-1], ended=240).answer()
    assert shown.tally()["paused_seconds"] == 0
    assert shown.answer()["steps"][0]["seconds"] == 241


@pytest.mark.proves("local_application.a_works_steps_are_told_as_they_ran")
def test_a_try_an_earlier_work_ran_takes_no_time_of_this_one() -> None:
    """A set names a file judged two days before: it stands under the call that named it, with
    what it came to and none of the days between."""
    earlier, own = tried("20 names", -172_800, -172_750), tried("50 names", 12, 60)
    earlier[0]["asked_us"] = 11 * S
    judged = task(-172_800, -172_750, "strategy_judge", trial="20 names")
    shown = page([call("strategy judge", 10, 61)], tries=[earlier, own], tasks=[judged], ended=70)

    whole, *steps = shown.answer()["steps"]
    told = {step["name"]: (step["seconds"], step["more"]) for step in steps}
    assert told["20 names"] == (0, told["50 names"][1]) and told["50 names"][0] == 48
    assert whole["seconds"] == 70


AGAIN = [call("goal submit", 10, 12, 2), call("goal submit", 13, 15, 1)]


@pytest.mark.proves("local_application.only_a_refused_step_taken_later_is_lost")
@pytest.mark.parametrize(
    ("calls", "found"),
    [
        pytest.param([*AGAIN, call("goal submit", 20, 25)], [(2, 10.0)], id="taken-at-last"),
        pytest.param([*AGAIN, call("goal submit", 20, 25, 3)], [(2, 10.0)], id="taken-to-work-on"),
        pytest.param(AGAIN, [], id="never-taken"),
        pytest.param([*AGAIN, call("goal note", 20, 25)], [], id="another-operation"),
        pytest.param(
            [*AGAIN, call("goal submit", 20, 25, conversation="c2")], [], id="another-conversation"
        ),
        pytest.param(
            [call("goal submit", 10, 20, 2), call("goal submit", 11, 21)], [], id="side-by-side"
        ),
        pytest.param(
            [one | {"conversation": None} for one in (*AGAIN, call("goal submit", 20, 25))],
            [],
            id="nobodys-conversation",
        ),
        pytest.param([*AGAIN, call("goal submit", 20, None)], [], id="not-answered"),
        pytest.param([call("goal submit", 1, 2), call("goal submit", 3, 4)], [], id="taken-twice"),
    ],
)
def test_a_step_is_lost_only_where_the_same_was_refused_and_then_taken(
    calls: list[dict[str, Any]], found: list[tuple[int, float]]
) -> None:
    assert [(len(one.refused), one.seconds) for one in lost_steps(calls)] == found


@pytest.mark.proves("local_application.only_a_refused_step_taken_later_is_lost")
@pytest.mark.parametrize(
    ("code", "category", "said"),
    [
        pytest.param(1, None, "format error, accepted on submission 3", id="its-form"),
        pytest.param(2, "INVALID_ARGUMENT", "format error, accepted on", id="its-words"),
        pytest.param(2, "FAILED_PRECONDITION", "conditions not met", id="too-soon"),
        pytest.param(2, "ABORTED", "rejected, accepted on submission 3", id="else"),
    ],
)
def test_a_lost_step_says_what_refused_it_and_each_attempt(
    code: int, category: str | None, said: str
) -> None:
    calls = [
        call("experience record", 10, 12, code, failure_code="a.b"),
        call("experience record", 13, 15, code, failure_code="a.b"),
        call("experience record", 20, 25),
    ]
    refused = [{"trace": one["trace_id"], "code": "a.b", "category": category} for one in calls[:2]]

    shown = page(calls, refused=refused).answer()

    (lost,), step = shown["lost"], shown["steps"][-1]
    assert (lost["step"], lost["seconds"], step["more"]) == (step["key"], 10.0, "submissions: 3")
    assert said in lost["said"]
    assert [one["ok"] for one in step["gives"][0]["attempts"]] == [False, False, True]
    assert step["refused"] == [{"call": one["span_id"], "code": "a.b"} for one in calls[:2]]


@pytest.mark.proves("local_application.a_works_steps_are_told_as_they_ran")
def test_what_has_no_kind_of_step_is_a_row_by_its_own_name_until_there_are_many() -> None:
    """Four questions of one command are four rows, the second with its first try in it; five in a
    row are one, with their number. The request sent bare is the command it stood for."""
    export = [{"type": "product.operation", "name": "EXPERIMENT_DELIVERY_EXPORT"}]
    asked = [call("data ask", at, at + 1) for at in (10, 14, 16, 18)]
    calls = [
        call("strategy judge", 1, 9, conversation="c2"),
        asked[0],
        call("data ask", 12, 13, 2),
        *asked[1:],
        call("request", 20, 21, steps=export),
        *(call("analyze look", at, at + 1) for at in range(30, 40, 2)),
    ]
    shown = page(calls, ended=50).answer()

    assert tree(shown)[3:] == [
        (1, "SQL query", 1.0, ""),
        (1, "SQL query", 3.0, "submissions: 2"),
        (1, "SQL query", 1.0, ""),
        (1, "SQL query", 1.0, ""),
        (1, "Conclusion submitted", 1.0, ""),
        (1, "Performance", 9.0, "calls: 5"),
    ]
    assert shown["total"] == len(shown["steps"])


@pytest.mark.proves("local_application.only_a_refused_step_taken_later_is_lost")
def test_a_refused_look_is_no_row_and_is_told_at_the_step_it_stood_before() -> None:
    """One before the work was opened is told at its request, as the work's own beginning."""
    calls = [
        call("goal open", -3, -2, 2),
        call("goal open", -1, 0),
        call("study plan", 1, 2, 2, failure_code="study.plan_invalid"),
        call("study plan", 4, 5),
        call("strategy judge", 10, 20, 2, failure_code="strategy_judge.list_too_short"),
        call("goal submit", 30, 31),
    ]
    refused = [
        {"trace": "one for all", "code": code, "category": category}
        for code, category in (
            ("study.plan_invalid", "INVALID_ARGUMENT"),
            ("strategy_judge.list_too_short", "FAILED_PRECONDITION"),
        )
    ]
    shown = page(calls, refused=refused).answer()

    assert [row[1] for row in tree(shown)[2:]] == ["Backtests", "Conclusion submitted"]
    (opened, lost), judged = shown["lost"], shown["steps"][2]
    assert (opened["step"], opened["said"].partition(":")[0]) == ("asked", "Creating the task")
    assert lost["step"] == judged["key"]
    assert lost["said"] == (
        "Preparation for \u201cBacktests\u201d: format error, accepted on submission 2"
    )
    (tries,) = judged["gives"]
    assert [one["said"] for one in tries["attempts"]] == [
        "A condition for the request was not met."
    ]


@pytest.mark.proves("local_application.a_works_steps_are_told_as_they_ran")
def test_every_command_and_task_has_a_name_and_none_opens_empty() -> None:
    """Nothing is kept of any of them but that it ran."""
    calls = [call(name, 10 * at, 10 * at + 9) for at, name in enumerate(COMMANDS, 1)]
    kinds = ("strategy_judge", "evidence_install", "a_kind_no_longer_here")
    tasks = [task(10 * at + 1, 10 * at + 2, kind) for at, kind in enumerate(kinds, 1)]
    held = page(calls, tasks=tasks, ended=None)
    steps = [step for step, _ in held.steps()]

    assert len(steps) > len(TOOLS) and not [
        step.name for step in steps if not (step.takes or step.gives or step.under)
    ]
    assert "Operation of another version" not in {step.name for step in steps}


def answered(bundle: str, at: int, by: str, **said: Any) -> dict[str, list[dict[str, Any]]]:
    """What one reader was handed, gave back in the call at this second, and wrote."""
    row = {"by": by, "to": None, "bundle": bundle, "trace": f"bundle submit {at}", "at_us": at * S}
    issue = row | {"kind": "issue", "trace": "road run 1", "at_us": 2 * S}
    return {
        "handed": [issue, row | {"kind": "answer"}],
        "answers": [{"at_us": at * S + 1, "bundle": bundle, "said": said or None}],
    }


@pytest.mark.proves("local_application.a_works_steps_are_told_as_they_ran")
def test_each_reader_is_a_step_from_when_its_reading_reached_it() -> None:
    """The readers' answers stand under one step, each with what it wrote, whoever's Task took it
    in, and the risks are a step apart; one whose words are gone never says that none was found."""
    found = {"issuer": "OXY", "direction": "ADVERSE", "topic": "LIQUIDITY_GOING_CONCERN"}
    risk = {"line": "It owes much", "why": "Much is due.", "recommendation": "Watch it."}
    analyst, all_of = "alphalattice_evidence_analyst", {"handed": [], "answers": []}
    for one in (
        answered("a", 40, analyst, findings=[found | {"summary": "It owes."}], notes="Read."),
        answered("b", 50, analyst, notes="All read."),
        answered("d", 60, analyst),
        answered("c", 80, "alphalattice_cro", risks=[risk], summary="One to watch."),
    ):
        all_of = {name: [*rows, *one[name]] for name, rows in all_of.items()}
    calls = [
        call("road run", 1, 30),
        *(call("bundle submit", at, at + 2) for at in (40, 50, 60, 80)),
    ]
    named = Told(companies={"OXY": "Occidental"})

    shown = page(calls, named, tasks=[task(41, 60)], **all_of).answer()

    assert tree(shown)[2:] == [
        (1, "Filing analysis (3 analysts)", 32.0, "findings: 1"),
        (2, "Analyst 1", 12.0, "findings: 1"),
        (2, "Analyst 2", 22.0, "no finding"),
        (2, "Analyst 3", 32.0, ""),
        (1, "Risk summary", 52.0, "risks: 1"),
    ]
    reader, risks = shown["steps"][3], shown["steps"][6]
    assert reader["takes"][0]["facts"][0]["value"] == "Occidental"
    (finding,) = reader["gives"][0]["findings"]
    said = {name: finding[name] for name in ("name", "ticker", "way", "says", "text")}
    assert said == {
        "name": "Occidental",
        "ticker": "OXY",
        "way": "bad",
        "says": "Adverse",
        "text": "It owes.",
    }
    assert risks["gives"][0]["findings"][0]["next"] == "Watch it."


@pytest.mark.proves("local_application.a_works_steps_are_told_as_they_ran")
@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({}, True),
        ({"sessions": "aba"}, False),
        ({"sessions": "aab"}, False),
        ({"accepted": (40,)}, False),
        ({"accepted": (60,)}, False),
        ({"codes": (0, 0, 2)}, False),
        ({"kind": "STANCE"}, False),
        ({"alone": False}, False),
    ],
    ids=[
        "one-session",
        "another-reads-the-risks",
        "another-rules",
        "risks-refused",
        "reading-refused",
        "verdict-refused",
        "no-verdict",
        "helpers",
    ],
)
def test_the_report_says_where_one_session_did_every_part(
    change: dict[str, Any], says: bool
) -> None:
    """Only a review whose reading, risks and verdict were each accepted from one session, by an
    app without helpers, says so: an answer sent and refused did no part of it."""
    case = {"sessions": "aaa", "accepted": (40, 60), "codes": (0, 0, 0), "kind": "VERDICT"} | change
    at = {"id": "M1", "member": "PM", "of": None, "at": "1970-01-01T00:01:25+00:00"}
    ruled = [at | {"kind": case["kind"], "words": ["Held."], "facts": []}]
    kept: dict[str, list[dict[str, Any]]] = {"handed": [], "answers": []}
    for second, reader in ((40, "alphalattice_evidence_analyst"), (60, "alphalattice_cro")):
        kept["handed"] += answered(f"bundle submit {second}", second, reader)["handed"]
        host = {"kind": "acceptance", "by": "alphalattice_host", "to": reader, "bundle": "b"}
        if second in case["accepted"]:
            kept["handed"].append(host | {"trace": f"bundle submit {second}", "at_us": second * S})
    steps = (("bundle submit", 40), ("bundle submit", 60), ("committee submit", 80))
    codes = [
        code if name == "committee submit" or second in case["accepted"] else 2
        for (name, second), code in zip(steps, case["codes"], strict=True)
    ]
    calls = [
        call(name, began, began + 10, code, conversation=session)
        for (name, began), code, session in zip(steps, codes, case["sessions"], strict=True)
    ]
    alone = case.get("alone", True)
    shown = page(calls, Told(said=ruled, one_agent=alone), **kept).answer()
    said = [part.get("text", "") for part in shown["steps"][0]["gives"]]
    assert any("were done in one session" in text for text in said) is says
    names = {row[1] for row in tree(shown)}
    assert (("Part 1" if alone else "Analyst 1") in names) == (40 in case["accepted"])
    if 40 in case["accepted"]:
        assert any(name.endswith(" (1 part)" if alone else " (1 analyst)") for name in names)


@pytest.mark.proves("local_application.a_works_steps_are_told_as_they_ran")
def test_two_readers_that_answer_at_once_keep_their_own_words() -> None:
    """Two calls that overlap each hold both answers; the bundle says whose each one is."""
    analyst, found = "alphalattice_evidence_analyst", {"issuer": "OXY", "summary": "It owes."}
    first = answered("a", 40, analyst, findings=[found])
    second = answered("b", 41, analyst, notes="Nothing.")
    calls = [call("bundle submit", 40, 50), call("bundle submit", 41, 49)]
    second["answers"][0]["at_us"] = 42 * S
    first["answers"][0]["at_us"] = 43 * S

    held = {name: [*second[name], *first[name]] for name in ("handed", "answers")}
    shown = page(calls, **held).answer()

    assert [row[3] for row in tree(shown)[3:]] == ["findings: 1", "no finding"]


@pytest.mark.proves("local_application.a_works_steps_are_told_as_they_ran")
def test_a_ruling_stands_under_the_challenge_it_answers() -> None:
    """A message begins where the one before it ended, and what it answers stands before it."""

    def line(ident: str, member: str, kind: str, at: int, of: str | None = None) -> dict[str, Any]:
        moment = f"1970-01-01T00:00:{at}+00:00"
        words = [f"{member} says, see ", 1, "."]
        own = {"id": ident, "member": member, "kind": kind, "of": of, "at": moment}
        return own | {"words": words, "facts": ["A fact."]}

    said = [
        line("M1", "RISK", "STANCE", 20),
        line("M2", "CRO", "CHALLENGE", 25, "M1"),
        line("M3", "PM", "ADOPT", 31, "M2"),
    ]

    shown = page(
        [call("committee open", 8, 10), call("committee wait", 11, 32)], Told(said=said)
    ).answer()

    assert tree(shown)[2:] == [
        (1, "Review committee", 24.0, "messages: 3"),
        (2, "Risk analyst · opinion", 10.0, ""),
        (2, "Reviewer · challenge", 5.0, ""),
        (3, "Portfolio manager · adopted", 6.0, ""),
    ]
    challenge = shown["steps"][4]
    assert challenge["takes"][0]["text"] == "RISK says, see [1]."
    assert challenge["gives"][0]["rests_on"] == ["A fact."]
    assert shown["next"][-1]["step"] == shown["steps"][5]["key"]


@pytest.mark.proves("local_application.a_works_steps_are_told_as_they_ran")
def test_a_question_runs_from_when_it_was_put_to_the_answer() -> None:
    """What the agent asked is given, and what the person said is what it came to."""
    put = {"code": "daily", "words": "Each day?", "answer": "Yes."}
    at = {"code": "daily", "trace": "road run 5"}
    asked = [at | {"state": "ASKED", "at_us": 9 * S}]
    asked.append(
        {"code": "daily", "trace": "automation set 60", "state": "ANSWERED", "at_us": 61 * S}
    )
    calls = [call("road run", 5, 10), call("automation set", 60, 62)]

    shown = page(calls, Told(questions=[put]), asked=asked).answer()

    assert tree(shown)[2:] == [(1, "User confirmations: 1", 53.0, "")]
    step = shown["steps"][2]
    assert [step[side][0]["text"] for side in ("takes", "gives")] == ["Each day?", "Yes."]
    assert (step["takes"][0]["person"], step["gives"][0]["person"]) == (False, True)


@pytest.mark.proves("local_application.a_long_work_is_shown_in_part_and_says_so")
def test_a_long_text_is_cut_and_read_whole_by_its_step() -> None:
    long = "word " * TEXT
    note = {"trace": "experience record 5", "at_us": 6 * S, "said": {"lessons": [long]}}

    shown = page([call("experience record", 5, 7)], notes=[note])

    step = shown.answer()["steps"][-1]
    (cut,), whole = step["gives"], shown.whole(step["key"])
    assert (cut["cut"], len(cut["text"]) <= TEXT + 1, cut["text"][-1]) == (True, True, "…")
    assert whole is not None and whole["gives"][0]["text"] == long
    assert shown.whole("no such step") is None


@pytest.mark.proves("local_application.a_long_work_is_shown_in_part_and_says_so")
def test_a_short_work_shows_no_steps_and_a_long_one_counts_the_rest() -> None:
    assert page([call("goal show", 1, 2)]).count() is None
    assert page([call("goal submit", 1, 2)]).count() == FEWEST
    names = ("goal submit", "experience record")
    calls = [call(names[at % 2], 2 * at, 2 * at + 1) for at in range(STEPS)]

    shown = page(calls).answer()

    assert (len(shown["steps"]), shown["total"], shown["more"]) == (STEPS, STEPS + 2, 2)


@pytest.mark.proves("local_application.a_works_steps_are_told_as_they_ran")
@pytest.mark.parametrize("ended", [pytest.param(None, id="open"), pytest.param(90, id="closed")])
def test_a_call_that_never_answered_runs_only_while_its_work_does(ended: int | None) -> None:
    """A program stopped in the middle of a call never says that it ended."""
    calls = [call("study run", 5, 9), call("study run", 10, None)]

    root, _, step = page(calls, ended=ended).answer()["steps"]

    state = ("running", None) if ended is None else ("done", 4.0)
    assert (step["state"], step["seconds"]) == state
    assert root["state"] == ("running" if ended is None else "done")


def ran(call_of: Mapping[str, Any], name: str, code: int | None, printed: str | None) -> Any:
    """A script's run as the log keeps it, under the call that ran it."""
    ended = None if code is None else call_of["ended_us"]
    own = {"run": call_of["span_id"], "name": name, "code": "SECRET = 1", "calls": 2}
    return (
        own
        | {"exit_code": code, "printed": printed, "began_us": call_of["started_us"]}
        | {"ended_us": ended}
    )


@pytest.mark.proves("local_application.a_works_steps_are_told_as_they_ran")
@pytest.mark.parametrize("ended", [100, None], ids=["the-work-ended", "the-work-goes-on"])
def test_a_script_is_one_step_with_its_print_and_never_its_code(ended: int | None) -> None:
    """Its calls stand in it, a refused one among them, and are no steps beside it. One that was
    stopped ended at the last thing it did, once its agent went on."""
    whole, bad, killed = (
        call("script run", 10, 20),
        call("script run", 21, 25, 2),
        call("script run", 30, None),
    )
    inside = [
        call("analyze look", 11 + at, 12 + at, at, parent_span_id=whole["span_id"])
        for at in range(2)
    ]
    last = call("data ask", 40, 44, parent_span_id=killed["span_id"])
    runs = [
        ran(whole, "pairs.py", 0, "a  b\n1  2\n"),
        ran(bad, "typo.py", 1, "NameError"),
        ran(killed, "long.py", None, None),
    ]
    calls = [whole, *inside, bad, killed, last, call("goal note", 50, 51)]

    answer = page(calls, ended=ended, scripts=runs).answer()

    under = [(1, "Scripts run", 34.0, "")]
    under += [(2, "pairs", 10.0, "calls: 2"), (2, "typo", 4.0, "calls: 2")]
    assert tree(answer)[2:6] == [*under, (2, "long", 14.0, "calls: 2")]
    steps = {step["name"]: step for step in answer["steps"]}
    assert [steps[name]["state"] for name in ("pairs", "typo", "long")] == ["done"] + 2 * ["failed"]
    ends = [steps[name]["gives"][0]["facts"][1]["value"] for name in ("pairs", "typo", "long")]
    assert ends == ["Completed", "Ended with an error", "Not finished"]
    assert steps["pairs"]["gives"][1:] == [{"printed": True, "text": "a  b\n1  2\n", "cut": False}]
    assert "SECRET" not in str(answer) and answer["lost"] == []
