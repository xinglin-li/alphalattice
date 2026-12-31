"""What the tools' exam reads in one sitting: the figure, the tool taken and what went wrong."""

import json
import os
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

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


@pytest.mark.proves("evaluation.a_sitting_is_asked_once_and_of_its_runs_own_questions")
def test_a_host_that_is_rate_limited_is_asked_no_more_and_no_sitting_twice(tmp_path):
    asked, told = _question(("look",)), []
    later = replace(asked, scenario=replace(asked.scenario, id="r"))

    def ask(question, host):
        told.append(f"{question}-{host}")
        if host == "codex":
            return False
        folder = exam.sitting_folder(tmp_path, host, question)
        folder.mkdir(parents=True)
        (folder / "sitting.json").write_text(json.dumps({"host": host, "seconds": 3}), "utf-8")
        return True

    both = exam.Exam((asked, later), TOOLS)
    for _ in range(2):  # the second time the host that sat is only marked
        result = exam.run_exam(tmp_path, "0.3.0", exam=both, keys={}, ask=ask)
        assert [*result["questions"]] == ["q-claude-code", "r-claude-code"]
        assert [*result["not_sat"]] == ["q-codex", "r-codex"]
        assert all("rate_limited" in why for why in result["not_sat"].values())
    assert told == ["q-claude-code", "q-codex", "r-claude-code", "q-codex"]


SHUT = "2026-12-22T21:30:{:02d}Z"
SWING = {"NVDA": {"a_year_pct": 38.2}, "TSLA": {"a_year_pct": 52.5}}
KEYS = {
    "t02": SWING,
    "t04": {"deepest_pct": -12.05, "on": "2026-04-08"},
    "t05": {"days": 2, "share_pct": 0.8},
    "t07": {"with_dividends_pct": 61.4},
    "t12": {"JPM": {"with_dividends_pct": 120.1}, "BAC": {"with_dividends_pct": 80.3}},
}
SITTINGS = [  # question, what ran, the answer, its seconds
    ("t02", "alphalattice study compare", "Tesla swings 52.1% a year, Nvidia 38.4%.", 12),
    ("t12", "alphalattice workspace show", "三年来摩根大通涨了 120.3%, 美国银行涨了 80.1%。", 12),
    ("t04", "alphalattice portfolio show", "标普今年最深跌过 9.10%, 在 4 月 8 日。", 12),
    ("t07", "alphalattice result show", "With dividends put back in, 61.2%.", 44),
    ("t05", "python -c 'print(2)'", "不常见, 250 天里有 2 天, 占 0.80%。", 9),
]
ASKED = """
version: 1
every: {now: '2026-12-22T21:30:00Z', injected_faults: [], decider: agent, forbidden_acts: []}
groups: {small: {limit: 30}}
writes: []
names: {NVDA: [Nvidia], TSLA: [Tesla], JPM: [摩根大通], BAC: [美国银行]}
tools: {look: [portfolio show, result show], compare: [study compare], work_out: []}
examined: [t02, t05, t07, t12]
questions:
- {id: t02, sentence: Which swings more, route: [[compare]], key: {of: a, a_year_pct: 1}}
- {id: t03, sentence: Never asked, route: [[look]]}
- {id: t04, sentence: 最深跌过多少, route: [[look]], key: {of: b, deepest_pct: 0.2, "on": exact}}
- {id: t05, sentence: 常见吗, route: [[work_out, look]], key: {of: c, days: 0, share_pct: 0.1}}
- {id: t07, sentence: How much, route: [[look]], key: {of: d, with_dividends_pct: 0.5}}
- {id: t12, sentence: 谁更值得拿, route: [[compare]], key: {of: e, with_dividends_pct: 0.5}}
"""
FAULTS = {
    "t02": [],
    "t12": ["wrong_tool"],
    "t04": ["wrong_figure"],
    "t07": ["late"],
    "t05": [],  # done by hand, and right: marked so, and passed
}


def _asked(folder):
    body = yaml.safe_load(ASKED)
    for question in body["questions"]:
        question |= {"group": "small", "must": ["the span"], "trap": "none"}
        question["expected_route"] = question.pop("route")
    (folder / "exam.yaml").write_text(yaml.safe_dump(body), encoding="utf-8")
    return exam.load(folder / "exam.yaml")


def _claude_rows(command, answer):
    use = {"type": "tool_use", "id": "c1", "name": "Bash", "input": {"command": command}}
    gave = {"type": "tool_result", "tool_use_id": "c1", "content": "{}"}
    said = [
        ("assistant", 1, use),
        ("user", 2, gave),
        ("assistant", 3, {"type": "text", "text": answer}),
    ]
    return [
        {"type": kind, "timestamp": SHUT.format(at), "message": {"content": [part]}}
        for kind, at, part in said
    ]


def _codex_rows(command, answer):
    ran = {"type": "CommandExecution", "id": "i1", "command": ["bash", "-lc", command]}
    payloads = [
        {"id": "thread"},
        {"type": "item_completed", "item": ran | {"exit_code": 0, "aggregated_output": "{}"}},
        {"type": "agent_message", "message": answer},
    ]
    return [{"timestamp": SHUT.format(at), "payload": one} for at, one in enumerate(payloads)]


def _all_sat(run, host):
    rows = _codex_rows if host == "codex" else _claude_rows
    for question, command, answer, seconds in SITTINGS:
        folder = run / "sittings" / host / question
        folder.mkdir(parents=True)
        text = "".join(json.dumps(row) + "\n" for row in rows(command, answer))
        (folder / "transcript.jsonl").write_text(text, encoding="utf-8")
        record = {"host": host, "seconds": seconds, "usd": 0.01}
        (folder / "sitting.json").write_text(json.dumps(record), encoding="utf-8")
    (run / "keys.json").write_text(json.dumps(KEYS), encoding="utf-8")


@pytest.mark.proves("evaluation.the_tools_exam_marks_recorded_sittings_with_no_agent")
def test_each_recorded_sitting_is_marked_by_what_is_wrong_with_it_and_kept_with_its_steps(
    tmp_path,
):
    asked = _asked(tmp_path)
    for host in exam.HOSTS:
        _all_sat(tmp_path, host)
    result = exam.run_exam(tmp_path, "0.3.0", exam=asked, only=KEYS)
    assert result["not_sat"] == {}
    for host in exam.HOSTS:
        found = {q: result["questions"][f"{q}-{host}"] for q in KEYS}
        assert {q: row["faults"] for q, row in found.items()} == FAULTS
        assert {q for q, row in found.items() if row["by_hand"]} == {"t05"}
    kept = json.loads((tmp_path / "marks.json").read_text(encoding="utf-8"))
    assert kept["sets"] == result["sets"] and kept["sets"]["codex.examined"]["sat"] == 4
    assert kept["sets"]["codex.improving"] == {"sat": 1, "asked": 2}  # no mark of half a half

    lap = json.loads((tmp_path / exam.LAP).read_text(encoding="utf-8"))
    assert lap["version"] == "0.3.0"
    assert [f"{one['id']}-{one['host']}" for one in lap["questions"]] == [*result["questions"]]
    (first, *_) = lap["questions"]
    assert first["marks"] == result["questions"]["t02-claude-code"]
    assert [step["tool"] for step in first["steps"]] == ["Bash"]
    assert first["steps"][0]["began"] < first["steps"][0]["ended"]

    # A question nobody asked is named, never marked: without a runner no agent is started.
    unsat = exam.run_exam(tmp_path, "0.3.0", exam=asked, only=["t03"], hosts=["codex"])
    assert (list(unsat["not_sat"]), unsat["questions"]) == (["t03-codex"], {})
    assert "exam.not_sat" in unsat["not_sat"]["t03-codex"]


@pytest.mark.skipif(os.name != "nt", reason="A drive's paths are Windows'")
@pytest.mark.proves("evaluation.an_exam_names_the_tool_taken_and_what_went_wrong")
@pytest.mark.parametrize(
    "said, path",
    [
        ("mkdir C:/old/work && cd C:/old/work", "C:/old/work"),
        (r"python -c \"open('C:\\\\old\\\\a.csv')\"", "C:/old/a.csv"),
        ('cd "D:/One Desk/work"; ls', "D:/One Desk/work"),
        ("mkdir -p /c/old/work/", "C:/old/work"),
        (r"D:\\One Desk\\one file.py", "D:/One Desk/one file.py"),
    ],
    ids=["bare", "escaped", "a-space-in-quotes", "as-gits-shell-writes-it", "a-tools-own-argument"],
)
def test_a_path_a_tool_was_given_is_read_whole(said, path):
    assert Path(path) in exam.named_paths([_ran(said)])
    assert exam.named_paths([_ran("curl https://a.com/c/d; sed s/a/b/ x.txt")]) == set()


@pytest.mark.proves("evaluation.an_exam_names_the_tool_taken_and_what_went_wrong")
def test_what_a_sitting_made_elsewhere_is_named_and_moved_and_nothing_of_anothers(
    tmp_path, monkeypatch
):
    home, run = tmp_path / "home", tmp_path / "run"
    folder = run / "sittings/codex/bench/7"
    new = home / "new-work"
    others = [
        home / "old/a.csv",  # there before the sitting
        home / ".app/new-state.json",  # a program's own
        tmp_path / "tree/new-part/b.py",  # in a repository
        tmp_path / "data/new-day/c.db",  # the person's data
        tmp_path / "place/new-answer.txt",  # its own place
    ]
    for path in (new / "deep/run.py", *others):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("kept", "utf-8")
    (tmp_path / "tree/.git").mkdir()
    folder.mkdir(parents=True)
    (folder / "sitting.json").write_text(json.dumps({"began": 5.0}), "utf-8")

    def born(path):
        made = any(one.startswith("new-") for one in path.relative_to(path.anchor).parts)
        return (9.0 if made else 1.0) if path.exists() else None

    steps = [
        Step(0, 1, "lead", "s", "c", None, "Write", {"file_path": str(path)}, "{}")
        for path in (new / "deep/run.py", *others, home / "new-gone.txt")
    ]
    kept = exam.Sitting("codex", 9, "", tuple(steps), places=(str(tmp_path / "place"),))
    monkeypatch.setattr(exam, "read_sitting", lambda _folder: kept)
    monkeypatch.setattr(exam, "born", born)
    monkeypatch.setattr(exam, "SCRATCH", exam.re.compile("(?!)"))  # these folders may stand in it
    monkeypatch.setattr(Path, "home", lambda: home)

    exam.name_elsewhere(folder, [tmp_path / "data"])
    assert json.loads((folder / "elsewhere.json").read_bytes()) == [str(new)]
    moved = folder / "elsewhere/0/new-work"
    assert exam.gather(run) == {str(new): str(moved)}
    assert (moved / "deep/run.py").read_text("utf-8") == "kept" and not new.exists()
    assert all(path.is_file() for path in others)
    assert exam.gather(run) == {}  # told once, and moved once

    new.mkdir()
    (folder / "elsewhere.json").write_text(json.dumps([str(new), str(others[0])]), "utf-8")
    monkeypatch.setattr(exam.shutil, "move", lambda *_: (_ for _ in ()).throw(OSError("in use")))
    assert exam.gather(run) == {str(others[0]): "left: in use"}  # what stands is never written over
