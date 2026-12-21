"""The text loop finds a run's friction steps and reads each changed text's forks, offline."""

import json
from pathlib import Path

import pytest

from devtools.evaluation import step_fork, text_loop
from devtools.evaluation.step_fork import Key

TEST_SOURCE = "src/devtools/evaluation/text_loop.py"
RUN = "run-artifacts/2026-12/2026-12-18/c1-text-loop-ab12cd/120000-build-0123abcd"
CLI = "alphalattice --workspace w"


def _ask(uuid, use, tool, data):
    content = [{"type": "tool_use", "id": use, "name": tool, "input": data}]
    return {"type": "assistant", "uuid": uuid, "message": {"model": "m", "content": content}}


def _answer(use, text, *, is_error=False):
    block = {"type": "tool_result", "tool_use_id": use, "content": text, "is_error": is_error}
    return {"type": "user", "message": {"content": [block]}}


def _refusal(code, detail="Choose an unused path."):
    answer = {"status": "REFUSED", "failure_code": code, "detail": detail}
    return "Exit code 2\n" + json.dumps(answer)


OK = json.dumps({"status": "DONE"})


def _call(n, verb, text, *, is_error=False, tool="Bash"):
    data = {"command": f"{CLI} {verb}"} if tool == "Bash" else {"file_path": verb}
    return [_ask(f"row{n}", f"t{n}", tool, data), _answer(f"t{n}", text, is_error=is_error)]


def _shell(n, command, text, *, is_error=False, tool="Bash"):
    return [
        _ask(f"row{n}", f"t{n}", tool, {"command": command}),
        _answer(f"t{n}", text, is_error=is_error),
    ]


def _run(tmp_path, *calls, name="lead.jsonl"):
    rows = [row for call in calls for row in call]
    path = tmp_path / name
    session = {"sessionId": path.stem}
    folder = {"cwd": str(tmp_path / "fresh" / "leg")}  # each step row records its own folder
    lines = (
        json.dumps(row | session | (folder if row["type"] == "assistant" else {})) for row in rows
    )
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    return path


@pytest.mark.proves("evaluation.text_loop_finds_friction_steps")
def test_a_failed_result_the_run_recovered_from_is_a_friction_step(tmp_path):
    """A product refusal names its code, a tool error without a product answer names none, and
    an admitted answer under an exit code, or one only quoting a refusal, has not failed."""
    admitted = "Exit code 3\n" + json.dumps({"status": "ADMITTED", "outcome": "PENDING"})
    transcript = _run(
        tmp_path,
        _call(1, "road run", _refusal("local.output_exists"), is_error=True),
        _call(2, "road run r2", OK),
        _call(3, "x.md", "File does not exist.", is_error=True, tool="Read"),
        _call(4, "y.md", "text", tool="Read"),
        _call(5, "review continue", admitted, is_error=True),
        _call(6, "workspace show", json.dumps({"status": None, "data": {"status": "REFUSED"}})),
    )
    found, skipped = text_loop.frictions([transcript])

    assert [(f.at, f.action, f.code) for f in found] == [
        ("row1", "Bash:alphalattice road run", "local.output_exists"),
        ("row3", "Read", None),
    ]
    assert skipped == []


@pytest.mark.proves("evaluation.text_loop_finds_friction_steps")
def test_distinct_refusal_codes_come_first_and_at_most_three(tmp_path):
    """One step per distinct code is taken before a repeated code or a codeless error."""
    transcript = _run(
        tmp_path,
        _call(1, "road run", _refusal("a.one"), is_error=True),
        _call(2, "road run", _refusal("a.one"), is_error=True),
        _call(3, "x.md", "File does not exist.", is_error=True, tool="Read"),
        _call(4, "goal show", _refusal("b.two"), is_error=True),
        _call(5, "task show", _refusal("c.three"), is_error=True),
        _call(6, "road run r2", OK),
        _call(7, "goal show g2", OK),
        _call(8, "task show", OK),
        _call(9, "y.md", "text", tool="Read"),
    )
    found, _ = text_loop.frictions([transcript])
    chosen, _ = text_loop.frictions([transcript], requests=["t5", "t2", "t1", "t4"])

    assert [(f.at, f.code) for f in found] == [
        ("row1", "a.one"),
        ("row4", "b.two"),
        ("row5", "c.three"),
    ]
    assert [f.request for f in chosen] == ["t5", "t2", "t1", "t4"]


@pytest.mark.proves("evaluation.text_loop_finds_friction_steps")
def test_a_step_with_an_agent_in_flight_or_no_recovery_is_skipped_and_named(tmp_path):
    """An agent in flight would be told it failed, and a step never recovered has no key."""
    launch = [
        _ask("launch", "bg", "Agent", {"subagent_type": "x", "run_in_background": True}),
        _answer("bg", "launched"),
    ]
    transcript = _run(
        tmp_path,
        _call(1, "goal show", _refusal("b.two"), is_error=True),
        launch,
        _call(2, "road run", _refusal("a.one"), is_error=True),
        _call(3, "road run r2", OK),
    )
    found, skipped = text_loop.frictions([transcript])

    assert found == []
    assert [(s["at"], s["skipped"]) for s in skipped] == [
        ("row1", "no_recovery"),
        ("row2", "agents_in_flight"),
    ]


def _daily(n, text, *, is_error=True, args="--question-code q"):
    return _call(n, f"committee daily {args}", text, is_error=is_error)


PENDING = json.dumps({"status": "ADMITTED", "outcome": "PENDING"})
DAILY = "Bash:alphalattice committee daily"


@pytest.mark.proves("evaluation.text_loop_finds_friction_steps")
@pytest.mark.parametrize(
    "failed,later,key",
    [
        pytest.param(
            "--asked x",
            [_daily(2, OK, is_error=False)],
            (DAILY, "--question-code=q", "t2"),
            id="the-first-argument-the-failed-call-did-not-give",
        ),
        pytest.param(
            "--a 1 --b 2",
            [_daily(2, OK, is_error=False, args="--b=2 --a=1 --c 3")],
            (DAILY, "--c=3", "t2"),
            id="flag-forms-and-order-alike",
        ),
        pytest.param(
            "--output o\\\\x.json",
            [_daily(2, OK, is_error=False, args="--output o/x.json --c 3")],
            (DAILY, "--c=3", "t2"),
            id="path-separators-alike",
        ),
        pytest.param(
            None,
            [_shell(2, f"{CLI} committee daily --output o\\x.json", OK, tool="PowerShell")],
            ("PowerShell:alphalattice committee daily", "--output=o/x.json", "t2"),
            id="powershell-keeps-its-backslashes",
        ),
        pytest.param(
            "--asked x",
            [_shell(2, "cd w; pwd\nuvx --from p.whl alphalattice committee daily --c 3", OK)],
            (DAILY, "--c=3", "t2"),
            id="launchers-skipped-by-name",
        ),
        pytest.param(
            "--asked x",
            [_shell(2, f"{CLI} committee daily 2>&1 --c 3 | head", OK)],
            (DAILY, "--c=3", "t2"),
            id="a-redirection-is-no-argument",
        ),
        pytest.param(
            "--asked x",
            [_shell(2, f"cd /w && {CLI} committee daily --output /w/o/x.json", OK)],
            (DAILY, "--output=o/x.json", "t2"),
            id="a-path-read-from-its-folder",
        ),
        pytest.param(
            "--asked x",
            [_shell(2, f"{CLI} committee daily --output LEG/o/x.json", OK)],
            (DAILY, "--output=o/x.json", "t2"),
            id="a-path-read-from-its-rows-folder",
        ),
        pytest.param(
            "--asked x",
            [
                _shell(
                    2,
                    "export P='uvx --from w.whl alphalattice' && $P committee daily --c 3",
                    OK,
                )
            ],
            (DAILY, "--c=3", "t2"),
            id="a-variable-holding-the-launcher",
        ),
        pytest.param(
            None,
            [
                _shell(
                    2,
                    "try { uvx @prefix alphalattice committee daily --c 3 } finally { }",
                    OK,
                    tool="PowerShell",
                )
            ],
            ("PowerShell:alphalattice committee daily", "--c=3", "t2"),
            id="a-splat-of-the-launchers-options",
        ),
        pytest.param(
            "--asked x",
            [_shell(2, "python -m alphalattice --workspace w committee daily --c 3", OK)],
            (DAILY, "--c=3", "t2"),
            id="the-product-run-as-a-module",
        ),
        pytest.param(
            "--asked x",
            [_daily(2, OK, is_error=False, args="--help"), _daily(3, OK, is_error=False)],
            (DAILY, "--question-code=q", "t3"),
            id="a-help-read-recovers-nothing",
        ),
        pytest.param(
            "--a 1 --b 2",
            [_daily(2, OK, is_error=False, args="--a 1"), _call(3, "analyst-reads set", OK)],
            (DAILY, None, "t2"),
            id="no-new-argument-the-next-other-invocation-of-the-verb",
        ),
        pytest.param(
            "--a 1",
            [_call(2, "analyst-reads set", OK), _daily(3, OK, is_error=False, args="--a 1")],
            ("Bash:alphalattice analyst-reads set", None, "t2"),
            id="no-differing-argument-the-next-other-call",
        ),
        pytest.param(
            "--asked x",
            [
                _call(2, "analyst-reads set", OK),
                _daily(3, _refusal("q.other")),
                _daily(4, OK, is_error=False),
            ],
            (DAILY, "--question-code=q", "t4"),
            id="another-action-or-a-failed-retry",
        ),
        pytest.param(
            "--asked x",
            [
                [
                    _ask(
                        "row2",
                        "t2",
                        "Bash",
                        {"command": f"{CLI} committee daily --question-code q"},
                    )
                ],
                _daily(3, OK, is_error=False),
            ],
            (DAILY, "--question-code=q", "t3"),
            id="no-recorded-result",
        ),
        pytest.param(
            "--asked x",
            [_daily(2, 'Exit code 1\n{"echoed": "a line"}'), _daily(3, OK, is_error=False)],
            (DAILY, "--question-code=q", "t3"),
            id="incidental-json",
        ),
        pytest.param(
            "--asked x",
            [
                _daily(2, 'Exit code 3\n{"data": {"outcome": "PENDING"}}'),
                _daily(3, 'Exit code 3\nlog: "outcome": "PENDING"\n{"status": "WAITING"}'),
                _daily(4, OK, is_error=False),
            ],
            (DAILY, "--question-code=q", "t4"),
            id="exit-3-incidental-output",
        ),
        pytest.param(
            "--asked x",
            [_daily(2, "Exit code 3\n" + PENDING)],
            (DAILY, "--question-code=q", "t2"),
            id="the-product-admission",
        ),
    ],
)
def test_the_key_is_the_runs_own_eventual_successful_call_of_that_action(
    tmp_path, failed, later, key
):
    """The key is a proven recovery's product invocation and the first argument the failed call
    did not give, in one argument form, or else the next call of another invocation, and nothing
    else proves a recovery."""
    first = (
        _daily(1, _refusal("q.code"), args=failed)
        if failed is not None
        else _shell(
            1, f"{CLI} committee daily", _refusal("q.code"), is_error=True, tool="PowerShell"
        )
    )
    leg = (tmp_path / "fresh" / "leg").as_posix()  # the folder each step row records
    later = json.loads(json.dumps(later).replace("LEG", leg))
    transcript = _run(tmp_path, first, *later)
    found, _ = text_loop.frictions([transcript])

    assert (found[0].at, found[0].key, found[0].key_arg, found[0].key_request) == ("row1", *key)
    exact = None if found[0].key_exact is None else frozenset(found[0].key_exact)
    rows = step_fork.transcript_rows(transcript)
    use = step_fork.tool_uses(rows[0])[0]
    failed_call = {"tool": use["name"], "input": use["input"], "cwd": rows[0].get("cwd")}
    assert not step_fork.matches(Key(found[0].key, found[0].key_arg, exact), failed_call)


ASKS = {
    "Bash:alphalattice road run": {"tool": "Bash", "input": {"command": f"{CLI} road run r2"}},
    "Read": {"tool": "Read", "input": {"file_path": "x"}},
    "road r9": {"tool": "Bash", "input": {"command": f"{CLI} road run r9"}},
    "road at its path": {"tool": "Bash", "input": {"command": f"{CLI} road run /w/r2"}},
}


def _arm(actions, forks=3):
    return {
        "forks": forks,
        "actions": actions,
        "refused": ["void" for found in actions if found == "refused"],
        "agreement": "-",
        "first_requests": [ASKS.get(found) for found in actions],
        "own_cost_usd": [],
    }


ROAD = "Bash:alphalattice road run"
KEY = Key(ROAD, "r2")


@pytest.mark.proves("evaluation.text_loop_reads_each_arm_against_its_key")
@pytest.mark.parametrize(
    "actions,forks,matches,readings,complete",
    [
        pytest.param([ROAD, ROAD, "Read"], 3, 2, 3, True, id="a-match-equals-the-key"),
        pytest.param([ROAD, "none", "none"], 3, 1, 3, True, id="a-text-ending-misses"),
        pytest.param(
            [ROAD, "road r9", ROAD], 3, 2, 3, True, id="the-verb-without-the-argument-misses"
        ),
        pytest.param(
            [ROAD, "road at its path", "Read"],
            3,
            2,
            3,
            True,
            id="the-keys-path-from-the-fork-folder",
        ),
        pytest.param([ROAD, "refused", ROAD], 3, 2, 2, True, id="a-refused-fork-leaves-the-count"),
        pytest.param([ROAD, "refused", "refused"], 3, 1, 1, False, id="under-two-readings"),
        pytest.param([ROAD, ROAD], 2, 2, 2, False, id="cut-short"),
    ],
)
def test_an_arm_reads_its_matches_over_its_readings(actions, forks, matches, readings, complete):
    """Matches count over readings; an arm under two readings or cut short is incomplete."""
    read = text_loop.score(_arm(actions, forks), KEY, "/w")

    assert (read["matches"], read["readings"], read["complete"]) == (matches, readings, complete)
    assert read["match_rate"] == f"{matches}/{readings}"


@pytest.mark.proves("evaluation.text_loop_reads_each_arm_against_its_key")
def test_agreement_is_reported_and_never_scored():
    """An arm that agrees on a wrong action matches nothing."""
    read = text_loop.score(_arm(["Read", "Read", "Read"]) | {"agreement": "3/3"}, KEY, "/w")

    assert (read["matches"], read["agreement"]) == (0, "3/3")


@pytest.mark.proves("evaluation.text_loop_reads_each_arm_against_its_key")
@pytest.mark.parametrize(
    "recorded,changed,gains",
    [
        pytest.param(0, 2, True, id="two-more"),
        pytest.param(1, 2, False, id="one-more"),
        pytest.param(1, 3, True, id="all"),
    ],
)
def test_a_changed_text_gains_at_two_more_matches(recorded, changed, gains):
    """The changed arm must match the key at least twice more than the recorded arm."""
    arms = {"recorded": {"matches": recorded}, "changed": {"matches": changed}}
    assert text_loop.gain(arms) is gains


def _workshop(tmp_path):
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "container-roots.json").write_text("{}", encoding="utf-8")
    run = tmp_path / RUN
    run.mkdir(parents=True)
    (run / "README.md").write_text("# c1\n\nState: active\n", encoding="utf-8")
    (tmp_path / "fresh").mkdir()
    (tmp_path / "home" / "projects").mkdir(parents=True)
    leg = tmp_path / "fresh" / "leg"
    leg.mkdir()
    (leg / "CLAUDE.md").write_text("guide", encoding="utf-8")
    product = tmp_path / "product"
    (product / "src" / "alphalattice").mkdir(parents=True)
    (product / "src" / "devtools").mkdir()
    (product / "config" / "registries").mkdir(parents=True)
    (product / "src" / "alphalattice" / "refusals.py").write_text(
        'DETAIL = (\n    "Choose an unused path."\n)\n', encoding="utf-8"
    )
    (product / "config" / "registries" / "messages.json").write_text(
        '{"entries": {"code.x": {"en": "Name the question code."}}}\n', encoding="utf-8"
    )
    (product / "src" / "devtools" / "loop.py").write_text('SAID = "Only a harness file."\n')
    return run


class _Forks:
    """A runner shaped as run_child: each fork answers by arm, and costs what it is told."""

    def __init__(self, answers, cost=0.01, costs=(), writes=0):
        self.answers, self.cost, self.costs, self.seen = answers, cost, list(costs), []
        self.writes = writes  # the fork, counted from 1, that makes a folder where it runs

    def __call__(self, request, record):
        arm = record.stem.rsplit("-", 1)[0]
        self.seen.append((arm, request["text"]))
        if len(self.seen) == self.writes:
            (Path(request["folder"]) / "made").mkdir()
        cost = self.costs.pop(0) if self.costs else self.cost
        fork = {"first_request": self.answers[arm], "requests": 1, "wall_seconds": 1.0}
        if cost is None:  # a session started and ended with no result, as at a deadline
            return fork | {"fork_session": "started", "refused": "step_fork.fork_timeout"}
        return fork | {"fork_session": None, "result": {"total_cost_usd": cost}}


def _loop(tmp_path, transcript, runner, changes, *, requests=None, name="loop", **extra):
    run = tmp_path / RUN if (tmp_path / RUN).exists() else _workshop(tmp_path)
    plan = {"transcripts": [str(transcript)], "changes": changes}
    plan |= {"requests": requests} if requests is not None else {}
    return text_loop.run(
        plan,
        run / name,
        runner=runner,
        fresh_root=tmp_path / "fresh",
        config_dir=tmp_path / "home",
        product_root=tmp_path / "product",
        **extra,
    )


def _recovered(tmp_path):
    return _run(
        tmp_path,
        _call(1, "road run", _refusal("a.one"), is_error=True),
        _call(2, "goal show g2", OK),
        _call(3, "road run r2", OK),
    )


RETRY = {"tool": "Bash", "input": {"command": f"{CLI} road run r2"}}
DETOUR = {"tool": "Bash", "input": {"command": f"{CLI} goal show"}}


@pytest.mark.proves("evaluation.text_loop_forks_one_changed_text")
def test_only_the_proposed_text_changes_in_the_fork_point_result(tmp_path, monkeypatch):
    """The changed arm is given the recorded result with the one text replaced, and each step
    names where that text sits in the product's text, read once for every proposal: its package
    and its message catalog."""
    readings = []

    class Counted(text_loop.ProductText):
        def __init__(self, root):
            readings.append(root)
            super().__init__(root)

    monkeypatch.setattr(text_loop, "ProductText", Counted)
    question = _refusal("b.two", detail="Name the question code.")
    transcript = _run(
        tmp_path,
        _call(1, "road run", _refusal("a.one"), is_error=True),
        _call(2, "goal show", question, is_error=True),
        _call(3, "road run r2", OK),
        _call(4, "goal show g2", OK),
    )
    runner = _Forks({"recorded": DETOUR, "changed": RETRY})
    changes = {"row1": ["unused path", "path next_commands names"], "row2": ["question code", "x"]}
    report = _loop(tmp_path, transcript, runner, changes)
    recorded = _refusal("a.one")

    assert {text for arm, text in runner.seen if arm == "recorded"} == {recorded, question}
    assert {text for arm, text in runner.seen if arm == "changed"} == {
        recorded.replace("unused path", "path next_commands names"),
        question.replace("question code", "x"),
    }
    assert len(readings) == 1
    assert [step["change"]["product_source"] for step in report["steps"]] == [
        ["src/alphalattice/refusals.py:2"],
        ["config/registries/messages.json:1"],
    ]
    step = report["steps"][0]
    assert (step["arms"]["recorded"]["match_rate"], step["arms"]["changed"]["match_rate"]) == (
        "0/3",
        "3/3",
    )
    assert (step["gain"], step["outcome"]) == (True, "gain")
    assert step["recorded_next"] == {
        "action": "Bash:alphalattice goal show",
        "holds_the_key": False,
    }
    rerun = _loop(tmp_path, transcript, runner, changes, requests=["t2"], name="rerun")
    assert [step["friction"]["request"] for step in rerun["steps"]] == ["t2"]


@pytest.mark.proves("evaluation.text_loop_forks_one_changed_text")
def test_a_text_the_product_does_not_hold_is_never_forked(tmp_path):
    """A proposal names the product's own text; one only a harness file holds runs no fork."""
    transcript = _run(
        tmp_path,
        _call(1, "road run", _refusal("a.one", detail="Only a harness file."), is_error=True),
        _call(2, "road run r2", OK),
    )
    runner = _Forks({"recorded": DETOUR, "changed": RETRY})
    report = _loop(tmp_path, transcript, runner, {"row1": ["harness file", "product file"]})

    assert report["steps"][0]["outcome"].startswith("no product source")
    assert runner.seen == []


CAP = "incomplete: the loop's cost cap was reached"
UNKNOWN = "incomplete: a started fork's cost is unknown"


CHANGED = "the recorded folder changed: step_fork.folder_changed: LEG/made"


@pytest.mark.proves("evaluation.text_loop_stops_at_its_cost_cap")
@pytest.mark.parametrize(
    "cost,costs,writes,forks,spent,stopped,unknown,outcomes",
    [
        pytest.param(
            0.3,
            (),
            2,
            2,
            0.6,
            CHANGED,
            [],
            [f"stopped: {CHANGED[29:]}", f"incomplete: {CHANGED}"],
            id="a-fork-that-changes-its-folder-keeps-the-steps-spend",
        ),
        pytest.param(
            0.3, (), 0, 4, 1.2, CAP[12:], [], ["dropped: an arm is incomplete", CAP], id="cap"
        ),
        pytest.param(
            0.01,
            (0.01, None),
            0,
            2,
            0.01,
            UNKNOWN[12:],
            ["step-1/changed-1"],
            [UNKNOWN, UNKNOWN],
            id="a-started-fork-without-a-cost",
        ),
        pytest.param(
            0.16666,
            (),
            0,
            7,
            7 * 0.16666,
            CAP[12:],
            [],
            ["gain", "dropped: an arm is incomplete"],
            id="the-allowance-unrounded",
        ),
    ],
)
def test_the_loop_stops_at_its_cost_cap_and_names_the_cut_arms_incomplete(
    tmp_path, cost, costs, writes, forks, spent, stopped, unknown, outcomes
):
    """Each fork's cost is read, unrounded, before the next, and none starts once the forks spent
    the cap, after a fork with no cost or after one that changed its folder, its spend kept."""
    transcript = _run(
        tmp_path,
        _call(1, "road run", _refusal("a.one"), is_error=True),
        _call(2, "goal show", _refusal("b.two"), is_error=True),
        _call(3, "road run r2", OK),
        _call(4, "goal show g2", OK),
    )
    runner = _Forks({"recorded": DETOUR, "changed": RETRY}, cost=cost, costs=costs, writes=writes)
    change = ["unused path", "new path"]
    report = _loop(tmp_path, transcript, runner, {"row1": change, "row2": change})
    leg = str((tmp_path / "fresh" / "leg").resolve())

    def shown(text):
        return text.replace(leg, "LEG").replace("\\", "/")

    assert len(runner.seen) == forks
    assert (shown(report["stopped"]), report["costs_unknown"]) == (stopped, unknown)
    assert report["own_cost_usd"] == pytest.approx(spent)
    assert report["overshoot_usd"] == pytest.approx(max(0.0, spent - text_loop.LOOP_DOLLARS))
    assert [shown(step["outcome"]) for step in report["steps"]] == outcomes
