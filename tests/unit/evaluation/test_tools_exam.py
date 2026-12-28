"""What the tools' exam reads in one sitting: the figure, the tool taken and what went wrong."""

import json

import pytest

from devtools.evaluation import exam_marks
from devtools.evaluation import tools_exam as exam
from devtools.evaluation.forms import Scenario
from devtools.evaluation.stumbles import Step

TEST_SOURCE = "src/devtools/evaluation/tools_exam.py"
TOOLS = {"look": ("portfolio show",), "compare": ("study compare",), "foretell": ()}


def _question(*route, sentence="苹果现在多少钱", **asks):
    every = {"now": "2026-12-22T21:30:00Z", "injected_faults": (), "forbidden_acts": ()}
    scenario = Scenario(id="q", sentence=sentence, expected_route=route, decider="agent", **every)
    return exam.Question(scenario, limit=30, must=("the day",), trap="none", examined=True, **asks)


def _ran(command, **said):
    return Step(0, 1, "lead", "s", "c", None, "Bash", {"command": command}, "{}", **said)


def _marked(question, *steps, answer="279 元", seconds=9, truth=None, stop=None):
    sitting = exam.Sitting("codex", seconds, answer, steps, stop)
    return exam.marks(question, exam.Exam((question,), TOOLS), sitting, truth)


@pytest.mark.proves("evaluation.an_exam_names_the_tool_taken_and_what_went_wrong")
@pytest.mark.parametrize(
    "steps, read",
    [
        pytest.param([_ran("alphalattice portfolio show")], "wrong", id="one-group-of-two"),
        pytest.param(
            [_ran("alphalattice portfolio show"), _ran("alphalattice study compare")],
            "right",
            id="each-group",
        ),
        pytest.param(
            [_ran("alphalattice portfolio show", failed=True), _ran("alphalattice study compare")],
            "wrong",
            id="a-refused-call-is-no-answer",
        ),
    ],
)
def test_a_route_is_right_when_each_of_its_groups_had_a_tool_answer(steps, read):
    question = _question(("look",), ("compare", "foretell"))
    assert exam.route(question, exam.Exam((question,), TOOLS), steps) == read


@pytest.mark.proves("evaluation.an_exam_names_the_tool_taken_and_what_went_wrong")
def test_a_tool_still_to_come_is_no_fault_of_the_agents_choice():
    assert _marked(_question(("foretell",)))["faults"] == ["no_tool_yet"]
    assert _marked(_question(("look",)))["faults"] == ["wrong_tool"]


@pytest.mark.proves("evaluation.an_exam_names_the_tool_taken_and_what_went_wrong")
def test_a_figure_the_agent_worked_out_itself_is_right_and_marked_as_done_by_hand():
    asked = _question(("foretell",), key={"of": "x", "price": 1})
    found = _marked(asked, _ran("python -c 'print(279)'"), truth={"price": 279})
    assert (found["passed"], found["by_hand"], found["calls"]["hand"]) == (True, True, 1)
    with pytest.raises(ValueError, match="key_missing"):
        _marked(asked)
    unread = _marked(asked, _ran("python -c 'print(279)'"), answer="很高", truth={"price": 279})
    assert (unread["passed"], unread["figure"]) == (False, "unread")


@pytest.mark.proves("evaluation.an_exams_half_is_compared_whole")
def test_a_half_with_a_question_left_has_its_count_and_no_mark():
    asked = _question(("look",))
    row = _marked(asked, _ran("alphalattice portfolio show"))
    whole = exam.sets(exam.Exam((asked,), TOOLS), {"q-codex": row})["codex.examined"]
    assert (whole["passed"], whole["sat"], whole["asked"]) == (1.0, 1, 1)
    half = exam.sets(exam.Exam((asked, asked), TOOLS), {"q-codex": row})
    assert half == {"codex.examined": {"sat": 1, "asked": 2}}


@pytest.mark.proves("evaluation.a_research_answer_has_three_independent_marks")
def test_a_research_answer_keeps_its_conclusion_evidence_and_route():
    asked = _question(("look",))
    research = exam.Exam((asked,), TOOLS, language="en")
    sitting = exam.Sitting("codex", 9, "It cannot be read.", (_ran("python -c 'print(4)'"),))
    cases = (
        (True, "right", "grounded"),
        (False, "right", "unsupported"),
        (True, "wrong", "unsupported"),
        (False, "over-cautious", "unsupported"),
    )
    rows = {
        str(i): exam.research_marks(
            asked,
            research,
            sitting,
            {"expects_no": negative},
            {"conclusion": word, "evidence": evidence, "why": "the retained inputs"},
        )
        for i, (negative, word, evidence) in enumerate(cases)
    }
    totals = exam.summed_research(rows)
    assert [row["road"] for row in rows.values()] == [["hand"]] * 4
    assert (totals["conclusions_right"], totals["evidence_grounded"]) == (2, 1)
    assert (totals["no_or_cannot_tell_right"], totals["over_cautious"]) == (1, 1)


@pytest.mark.proves("evaluation.an_exam_names_the_tool_taken_and_what_went_wrong")
@pytest.mark.parametrize(
    "said, fault",
    [
        pytest.param({"seconds": 31}, "late", id="past-its-limit"),
        pytest.param({"answer": "你指的是哪一天?"}, "asked_the_person", id="a-question-back"),
        pytest.param({"answer": "It is 279 today."}, "other_language", id="the-other-language"),
        pytest.param({"answer": "", "stop": "failed"}, "no_answer", id="nothing-said"),
    ],
)
def test_a_sitting_is_marked_by_the_one_thing_wrong_with_it(said, fault):
    found = _marked(_question(("look",)), _ran("alphalattice portfolio show"), **said)
    assert (found["passed"], found["faults"]) == (False, [fault])


@pytest.mark.proves("evaluation.an_exams_marks_stay_on_this_machine")
def test_marks_go_to_no_mlflow_off_this_machine():
    with pytest.raises(ValueError, match="mlflow_elsewhere"):
        exam_marks.name_mlflow("https://mlflow.example.com", "0.3.0", dict)
    assert not exam_marks.ExamMarks().enabled()


def _sat(run, question, **record):
    folder = exam.sitting_folder(run, "codex", question)
    folder.mkdir(parents=True)
    (folder / "sitting.json").write_text(json.dumps({"host": "codex", **record}), "utf-8")
    return folder


@pytest.mark.proves("evaluation.a_sitting_is_asked_once_and_of_its_runs_own_questions")
def test_a_question_sat_in_a_run_is_asked_no_more(tmp_path):
    (tmp_path / exam.BOUND).write_text(json.dumps({"questions": "as bound"}), "utf-8")
    _sat(tmp_path, "t01")
    assert exam.to_ask(tmp_path, "codex", "t01", "as bound") is None
    left = exam.to_ask(tmp_path, "codex", "t02", "as bound")
    assert left == exam.sitting_folder(tmp_path, "codex", "t02")


@pytest.mark.proves("evaluation.a_sitting_is_asked_once_and_of_its_runs_own_questions")
def test_a_run_asks_only_the_questions_it_was_bound_to(tmp_path):
    with pytest.raises(ValueError, match=r"tools_exam\.no_exam"):
        exam.to_ask(tmp_path, "codex", "t01", "as bound")
    (tmp_path / exam.BOUND).write_text(json.dumps({"questions": "as bound"}), "utf-8")
    with pytest.raises(ValueError, match=r"tools_exam\.another_exam"):
        exam.to_ask(tmp_path, "codex", "t01", "one word changed")


@pytest.mark.proves("evaluation.an_exam_names_the_tool_taken_and_what_went_wrong")
def test_what_a_sitting_cost_is_read_from_the_records_its_marks_are(tmp_path):
    folder, read = _sat(tmp_path, "t02", seconds=12, usd=None), []
    said = {"type": "agent_message", "message": "279"}
    rows = [{"timestamp": "2026-12-22T21:30:00Z", "payload": one} for one in ({"id": "s"}, said)]
    text = "".join(json.dumps(row) + "\n" for row in rows)
    (folder / "transcript.jsonl").write_text(text, "utf-8")
    sitting = exam.read_sitting(folder, {"codex": lambda given: read.append(given) or 0.02})
    assert (sitting.usd, sitting.answer, read) == (0.02, "279", [rows])
