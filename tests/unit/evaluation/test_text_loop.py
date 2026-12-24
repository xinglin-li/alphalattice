"""The text loop finds a run's friction steps and reads each changed text's forks, offline."""

import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.kernel.identity import change_xxh3_128_hex, integrity_blake3_path
from devtools.evaluation import codex_step, step_fork, text_loop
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
        json.dumps(
            row
            | session
            | {"timestamp": datetime.fromtimestamp(n, UTC).isoformat()}
            | (folder if row["type"] == "assistant" else {})
        )
        for n, row in enumerate(rows)
    )
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    return path


@pytest.mark.proves("evaluation.text_loop_finds_friction_steps")
def test_a_failed_result_the_run_recovered_from_is_a_friction_step(tmp_path):
    """Only the recorded product's completed operation can prove recovery."""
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
    ]
    assert [(s["at"], s["skipped"]) for s in skipped] == [("row3", "no_recovery")]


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
            [_shell(2, f'{CLI} committee daily --output "LEG/o/x.json"', OK)],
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
            None,
            id="a-pending-admission-proves-no-recovery",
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
    found, skipped = text_loop.frictions([transcript])
    if key is None:
        assert found == []
        assert [(step["request"], step["skipped"]) for step in skipped] == [("t1", "no_recovery")]
        return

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


def _loop(
    tmp_path, transcript, runner, changes, *, requests=None, answers=None, name="loop", **extra
):
    run = tmp_path / RUN if (tmp_path / RUN).exists() else _workshop(tmp_path)
    plan = {"transcripts": [str(transcript)], "changes": changes}
    plan |= {"requests": requests} if requests is not None else {}
    plan |= {"answers": answers} if answers is not None else {}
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


THREAD = "recorded-thread"
ROLLOUT = f"rollout-{THREAD}-evidence.jsonl"
SHELL = ["C:\\WINDOWS\\powershell.exe", "-NoProfile", "-Command"]
CONSENT = "evidence-consent set --per-issuer 3"
SAID = f"{CONSENT} --person-said yes"
PERSON = [{"type": "text", "text": "Update my positions."}]


def _response(kind, **payload):
    return "response_item", {"type": kind, **payload}


def _event(kind, **payload):
    return "event_msg", {"type": kind, **payload}


def _cell(n, verb, text, *, code=0, ran=1, envelope=False, more=(), late=False):
    """One model response's code-mode cell: its call, its usage, the commands it ran and its
    output, which a ``late`` command ends after."""
    shown = json.dumps({"exit_code": code, "output": text}, separators=(",", ":"))
    command = {"type": "CommandExecution", "command": [*SHELL, f"{CLI} {verb}"]}
    command |= {"aggregated_output": text, "exit_code": code}
    output = [
        {"type": "input_text", "text": "Script completed\nOutput:\n"},
        {"type": "input_text", "text": shown if envelope else text},
    ]
    ended = [_event("item_completed", item=command) for _ in range(ran)]
    answered = [_response("custom_tool_call_output", call_id=f"c{n}", output=output)]
    return [
        _response("custom_tool_call", call_id=f"c{n}", name="exec", input="await tools.x(`y`)"),
        *more,
        ("token_usage_record", {}),
        *([*answered, *ended] if late else [*ended, *answered]),
    ]


def _turn(name, *rows):
    said = _response("message", role="user", content=[{"type": "input_text", "text": name}])
    context = {"turn_id": name, "model": "luna", "effort": "high"}
    return [
        _event("task_started", turn_id=name),
        ("turn_context", context),
        said,
        _event("item_completed", item={"type": "UserMessage", "content": PERSON}),
        *(row for call in rows for row in call),
        _event("task_complete", turn_id=name),
    ]


def _rollout(tmp_path, *turns, source="vscode"):
    leg = tmp_path / "fresh" / "leg"
    rows = [("session_meta", {"id": THREAD, "cwd": str(leg), "source": source})]
    rows += [row for turn in turns for row in turn]
    lines = []
    for second, (kind, payload) in enumerate(rows):
        at = 1_797_872_424 + second
        stamp = datetime.fromtimestamp(at, UTC).isoformat()
        if payload.get("type") == "item_completed":
            payload = payload | {"started_at_ms": at * 1000}
        lines.append(json.dumps({"timestamp": stamp, "type": kind, "payload": payload}))
    path = tmp_path / ROLLOUT
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


REFUSED = _refusal("consent.human_only").removeprefix("Exit code 2\n")


def _refused_consent(tmp_path, *, before=(), envelope=False, more=()):
    """A recorded refusal in a thread's second turn, recovered from after one other call."""
    return _rollout(
        tmp_path,
        _turn("first", _cell(1, "goal show", OK)),
        _turn(
            "second",
            *before,
            _cell(2, CONSENT, REFUSED, code=1, envelope=envelope, more=more),
            _cell(3, f"{CONSENT} --person-said yes", OK),
            _cell(4, "road run --road-id r2", OK),
        ),
    )


def _used(batch, thread, tokens):
    """A held fork's own rollout: its turn's usage, another turn's, and the row its stop cut."""
    rows = [
        {"type": "token_usage_record", "payload": {"turn_id": turn, "turn_token_usage": used}}
        for turn, used in (("asked", {"total_tokens": tokens}), ("before", {"total_tokens": 0}))
    ]
    path = batch / "codex-home" / "sessions" / "2026" / f"rollout-{thread}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    cut = '{"type": "token_usage_record", "pay'
    path.write_text("".join(json.dumps(row) + "\n" for row in rows) + cut, encoding="utf-8")


UNHELD = "step_fork.unadmitted: 04-step-1-changed: ran unheld"
ESCAPED = "step_fork.escaped: 06-step-1-changed changed what is outside its run"
LATE = "step_fork.fork_timeout: the fork command ran over 7000 s"


class _Command:
    """A stand-in fork command: it reads STEPS and PLAN, writes each planned fork's record and
    rollout and ends as told, as the harness's driver does: a held fork's record has no usage,
    and the fork it stops at is written before it is judged. An arm's answer is one verb, or one
    for each repeat."""

    def __init__(self, answers, *, lost=(), stops_at=None, why=UNHELD):
        self.answers, self.lost, self.stops_at, self.why = answers, lost, stops_at, why
        self.steps, self.plan = {}, []

    def __call__(self, run, steps, plan):
        self.steps = json.loads(steps.read_text(encoding="utf-8"))
        self.plan = json.loads(plan.read_text(encoding="utf-8"))
        for number, (step, arm) in enumerate(self.plan, 1):
            if number in self.lost:
                continue
            fork = run / "step-forks-1" / "forks" / f"{number:02d}-{step}-{arm}"
            fork.mkdir(parents=True)
            verb = self.answers[arm]
            verb = verb[(number - 1) // 2] if isinstance(verb, tuple) else verb
            held = {"tool_name": "Bash", "tool_input": {"command": f"{CLI} {verb}"}}
            record = {"cwd": str(run / "copy"), "stopped": "held" if verb else "turn_completed"}
            record |= {"first_request": held if verb else None, "error": None, "seconds": 1.0}
            record |= {"token_usage": None, "fork_thread": f"fork-{number}", "fork_turn": "asked"}
            _used(run / "step-forks-1", f"fork-{number}", number)
            if number == self.stops_at and self.why == UNHELD:
                record |= {"stopped": "unadmitted", "first_request": None, "error": "ran unheld"}
            (fork / "record.json").write_text(json.dumps(record), encoding="utf-8")
            if number == self.stops_at:
                return 1, self.why
        return 0, ""


CHANGE = {"c2": ["unused path", "new path"]}


def _codex(tmp_path, transcript, command, changes=None, **plan):
    run = _workshop(tmp_path)
    plan = {"transcripts": [str(transcript)], "changes": changes or CHANGE} | plan
    return text_loop.run(
        plan,
        run / "loop",
        runner=_Forks({}),
        fresh_root=tmp_path / "fresh",
        product_root=tmp_path / "product",
        codex_fork=command,
    )


@pytest.mark.proves("evaluation.text_loop_finds_friction_steps")
def test_a_codex_command_that_failed_and_recovered_is_a_friction_step(tmp_path):
    """The host is read from the recording's form, and a cell is read by the command it ran."""
    found, skipped = text_loop.frictions([_refused_consent(tmp_path)])

    assert [(f.host, f.at, f.action, f.code, f.key, f.key_arg, f.key_request) for f in found] == [
        (
            "codex",
            "c2",
            "PowerShell:alphalattice evidence-consent set",
            "consent.human_only",
            "PowerShell:alphalattice evidence-consent set",
            "--person-said=yes",
            "c3",
        )
    ]
    assert skipped == []


def _parallel(first, second):
    """Two cells of one response, the second one's command ending first."""
    asked, usage, *ran = first
    other, _, *ended = second
    return [asked, other, usage, ended[0], ran[0], ran[1], ended[1]]


def _yielded_into_next_response(command, text, *, code=0, later_output=OK):
    """The first cell yields, then its command runs while a second exec cell is open."""
    asked, usage, ran, answered = _cell(2, command, text, code=code)
    yielded = _response(
        "custom_tool_call_output", call_id="c2", output="Script running with cell ID 7"
    )
    later, later_usage, later_result = _cell(3, "goal show", later_output, ran=0)
    waited = _response("function_call", call_id="wait2", name="wait", arguments='{"cell_id":"7"}')
    waited_result = _response("function_call_output", call_id="wait2", output=answered[1]["output"])
    return [
        asked,
        usage,
        yielded,
        later,
        later_usage,
        ran,
        later_result,
        waited,
        ("token_usage_record", {}),
        waited_result,
    ]


@pytest.mark.proves("evaluation.text_loop_finds_friction_steps")
@pytest.mark.parametrize(
    "unproven,requests,skipped,unproved_key",
    [
        pytest.param(
            _cell(2, SAID, OK, late=True), None, [], None, id="still-running-at-its-output"
        ),
        pytest.param(
            _parallel(_cell(2, CONSENT, REFUSED, code=1), _cell(3, SAID, OK)),
            None,
            [("c2", "not_one_tool_request")],
            None,
            id="parallel-commands-that-end-in-reverse",
        ),
        pytest.param(
            _parallel(_cell(2, CONSENT, REFUSED, code=1, envelope=True), _cell(3, SAID, OK)),
            ["c1", "c2"],
            [("c2", "not_one_tool_request")],
            None,
            id="a-requested-parallel-refusal-in-an-envelope",
        ),
        pytest.param(
            _cell(2, CONSENT, REFUSED, code=1, ran=2),
            ["c1", "c2"],
            [("c2", "unresolved")],
            None,
            id="a-requested-cell-that-ran-two-commands",
        ),
        pytest.param(
            _yielded_into_next_response(CONSENT, REFUSED, code=1),
            None,
            [("wait2", "unresolved")],
            None,
            id="a-yielded-refusal-is-owned-by-its-recorded-output",
        ),
        pytest.param(
            _yielded_into_next_response(SAID, OK),
            None,
            [],
            "c3",
            id="a-yielded-success-is-not-the-next-cells-key",
        ),
        pytest.param(
            [*_cell(2, CONSENT, REFUSED, code=1)[:-1], _cell(2, CONSENT, OK)[-1]],
            None,
            [],
            None,
            id="a-command-needs-the-result-in-its-own-output",
        ),
    ],
)
def test_a_codex_command_its_cell_does_not_prove_recovers_nothing(
    tmp_path, unproven, requests, skipped, unproved_key
):
    """The recovery is the next call whose own recorded output proves its command."""
    calls = [_cell(1, CONSENT, REFUSED, code=1), unproven, _cell(4, SAID, OK)]
    transcript = _rollout(tmp_path, _turn("first", *calls))
    found, left = text_loop.frictions([transcript], requests=requests)

    assert [(f.at, f.key_request) for f in found] == [("c1", "c4")]
    assert [(step["request"], step["skipped"]) for step in left] == skipped
    assert all(step["code"] == "consent.human_only" for step in left)
    if unproved_key is not None:
        with pytest.raises(step_fork.StepRefused, match=r"step_fork\.key_request_unresolved"):
            text_loop.frictions([transcript], requests=["c1"], keys={"c1": unproved_key})


STARTED = _event(
    "item_completed",
    item={"type": "SubAgentActivity", "kind": "started", "agent_thread_id": "agent-1"},
)
ENDED = _event(
    "item_completed",
    item={"type": "SubAgentActivity", "kind": "completed", "agent_thread_id": "agent-1"},
)
WAIT = _response("function_call", call_id="w", name="wait", arguments="{}")


@pytest.mark.proves("evaluation.text_loop_finds_friction_steps")
@pytest.mark.parametrize(
    "before,more,hazard",
    [
        pytest.param([[("compacted", {})]], (), ["compaction_in_turn"], id="compaction"),
        pytest.param((), [WAIT], ["not_one_tool_request"], id="two-calls-in-one-response"),
        pytest.param([[STARTED]], (), ["agents_in_flight"], id="a-subagent-still-running"),
        pytest.param([[STARTED, ENDED]], (), [], id="a-subagent-that-ended"),
    ],
)
def test_a_codex_step_no_fork_reproduces_is_skipped_and_named(tmp_path, before, more, hazard):
    """A compacted turn, a response with two calls and a running subagent each name the step."""
    transcript = _refused_consent(tmp_path, before=before, more=more)
    found, skipped = text_loop.frictions([transcript])

    assert ([s["skipped"] for s in skipped], len(found)) == (hazard, 0 if hazard else 1)


@pytest.mark.proves("evaluation.text_loop_finds_friction_steps")
def test_a_codex_subagents_own_rollout_is_refused(tmp_path):
    """A subagent's thread is never forked, on either host."""
    transcript = _rollout(tmp_path, source={"subagent": {"thread_spawn": {}}})
    with pytest.raises(step_fork.StepRefused, match=r"step_fork\.subagent_transcript"):
        text_loop.frictions([transcript])


@pytest.mark.proves("evaluation.text_loop_reads_each_arm_against_its_key")
@pytest.mark.parametrize("ran", [0, 2])
def test_a_codex_cell_that_ran_no_one_command_is_unresolved_and_matches_nothing(tmp_path, ran):
    """A cell is no action unless it ran one command; unresolved requests never match."""
    transcript = _rollout(tmp_path, _turn("first", _cell(1, "goal show", OK, ran=ran)))
    (call,) = codex_step.rollout(transcript).calls

    assert (step_fork.action(call.ask), call.block) == ("unresolved", None)
    assert not step_fork.matches(Key("unresolved", None), call.ask)


@pytest.mark.proves("evaluation.text_loop_forks_one_changed_text")
@pytest.mark.parametrize("envelope", [False, True])
def test_a_codex_step_is_written_from_its_rollout_with_one_text_changed(tmp_path, envelope):
    """STEPS holds the last whole turn, the partial turn up to the call and each arm's output,
    the changed one alike but for the text."""
    transcript = _refused_consent(tmp_path, envelope=envelope)
    command = _Command({"recorded": CONSENT, "changed": SAID})
    _codex(tmp_path, transcript, command)
    step = command.steps["step-1"]
    recorded = json.dumps(step["recorded"])

    assert (step["thread"], step["last_turn"], step["rollout"]) == (
        THREAD,
        "first",
        str(transcript),
    )
    assert (step["model"], step["effort"]) == ("luna", "high")
    assert [item["type"] for item in step["items"]] == ["message", "custom_tool_call"]
    assert step["recorded_next"] == {"name": "exec", "input": "await tools.x(`y`)"}
    assert json.loads(recorded.replace("unused path", "new path")) == step["changed"]
    assert step["changed"] != step["recorded"]


@pytest.mark.proves("evaluation.text_loop_forks_one_changed_text")
def test_a_step_in_the_first_turn_forks_a_run_owned_copy_of_the_opening(tmp_path):
    """The copy ends before the person's first message, closed as a turn; the recording is
    unchanged and the report names the step."""
    calls = [_cell(1, CONSENT, REFUSED, code=1), _cell(2, SAID, OK)]
    transcript = _rollout(tmp_path, _turn("first", *calls))
    before = transcript.read_bytes()
    command = _Command({"recorded": CONSENT, "changed": SAID})
    report = _codex(tmp_path, transcript, command, {"c1": CHANGE["c2"]})
    step = command.steps["step-1"]
    copy = Path(step["rollout"])
    rows = [json.loads(line) for line in copy.read_text(encoding="utf-8").splitlines()]

    assert transcript.read_bytes() == before
    assert (copy.name, copy.is_relative_to(tmp_path / RUN)) == (transcript.name, True)
    assert [row["payload"].get("type") for row in rows] == [
        None,
        "task_started",
        None,
        "task_complete",
    ]
    assert [item["type"] for item in step["items"]] == ["message", "custom_tool_call"]
    assert (step["last_turn"], report["steps"][0]["first_turn"]) == ("first", True)


@pytest.mark.proves("evaluation.text_loop_reads_each_arm_against_its_key")
@pytest.mark.parametrize(
    "changed,ends,stopped,rates,outcome",
    [
        pytest.param(SAID, {}, None, ("0/3", "3/3"), "gain", id="gain"),
        pytest.param(CONSENT, {}, None, ("0/3", "0/3"), "no gain", id="no-gain"),
        pytest.param(None, {}, None, ("0/3", "0/3"), "no gain", id="a-text-ending-misses"),
        pytest.param(SAID, {"lost": (2,)}, None, ("0/3", "2/2"), "gain", id="a-lost-fork"),
        pytest.param(
            SAID,
            {"stops_at": 4},
            UNHELD,
            ("0/2", "1/1"),
            f"incomplete: {UNHELD}",
            id="a-stopped-batch",
        ),
        pytest.param(
            (SAID, CONSENT, SAID),
            {"stops_at": 6, "why": ESCAPED},
            ESCAPED,
            ("0/3", "1/2"),
            "no gain",
            id="a-held-fork-the-command-rejected",
        ),
        pytest.param(
            (SAID, CONSENT, SAID),
            {"stops_at": 6, "why": LATE},
            LATE,
            ("0/3", "2/3"),
            "gain",
            id="a-deadline-after-a-whole-step",
        ),
    ],
)
def test_codex_forks_are_judged_as_claude_codes_are(
    tmp_path, changed, ends, stopped, rates, outcome
):
    """The one judge reads a Codex step: a lost fork, or the one the command names as it stops its
    batch, whatever its record says, leaves the denominator, and its arm keeps the reason. A stop
    that names no fork, as at the deadline, ends the loop and leaves every reading."""
    command = _Command({"recorded": CONSENT, "changed": changed}, **ends)
    report = _codex(tmp_path, _refused_consent(tmp_path), command)
    step = report["steps"][0]

    assert (tuple(step["arms"][arm]["match_rate"] for arm in step_fork.ARMS), step["outcome"]) == (
        rates,
        outcome,
    )
    lost, ran = ends.get("lost", ()), ends.get("stops_at", 6)
    assert report["stopped"] == stopped
    named = [stopped] if stopped in (UNHELD, ESCAPED) else []
    assert step["arms"]["changed"]["refused"] == ["no record"] * len(lost) + named
    tokens = [None if n in lost else {"total_tokens": n} for n in range(1, ran + 1)]
    assert [fork["tokens"] for fork in report["codex"]["forks"]] == tokens


@pytest.mark.proves("evaluation.text_loop_stops_at_its_cost_cap")
def test_a_codex_run_starts_at_most_eighteen_forks(tmp_path, monkeypatch):
    """A fourth step a plan names would pass the cap: it is named incomplete and never forked. One
    read of the rollout gives every step's key, injected items and comparison."""
    read, reads = codex_step.rollout, []
    monkeypatch.setattr(
        codex_step, "rollout", lambda path, **kw: reads.append(path) or read(path, **kw)
    )
    retries = [_cell(n, f"{CONSENT} --a {n}", REFUSED, code=1) for n in range(1, 5)]
    transcript = _rollout(tmp_path, _turn("first", *retries, _cell(5, SAID, OK)))
    names = ["c1", "c2", "c3", "c4"]
    command = _Command({"recorded": CONSENT, "changed": SAID})
    changes = dict.fromkeys(names, CHANGE["c2"])
    report = _codex(tmp_path, transcript, command, changes, requests=names)

    assert (len(command.plan), report["codex"]["cap"], reads) == (18, 18, [transcript])
    assert [step["outcome"] for step in report["steps"]] == [
        "gain",
        "gain",
        "gain",
        "incomplete: the run's cap of 18 Codex forks was reached",
    ]


@pytest.mark.proves("evaluation.text_loop_forks_one_changed_text")
def test_a_codex_plan_with_no_fork_command_is_refused_before_any_output(tmp_path):
    """The product names no command of its own."""
    with pytest.raises(step_fork.StepRefused, match=r"step_fork\.codex_fork_unnamed"):
        _codex(tmp_path, _refused_consent(tmp_path), None)
    assert not (tmp_path / RUN / "loop").exists()


ROAD_KEY = ("PowerShell:alphalattice road run", "--road-id=r2", "c4", "c3")


@pytest.mark.proves("evaluation.text_loop_reads_each_arm_against_its_key")
@pytest.mark.parametrize(
    "named,refused",
    [
        pytest.param("c4", None, id="a-later-request"),
        pytest.param("c1", "key_request_not_later", id="an-earlier-request"),
        pytest.param("c9", "key_request_not_later", id="no-such-request"),
        pytest.param("c5", "key_request_unresolved", id="an-unresolved-request"),
    ],
)
def test_a_plan_names_one_later_request_as_the_key(tmp_path, named, refused):
    """The named request's invocation is the key of both arms, and the one it replaced is named."""
    transcript = _rollout(
        tmp_path,
        _turn(
            "first",
            _cell(1, "goal show", OK),
            _cell(2, CONSENT, REFUSED, code=1),
            _cell(3, SAID, OK),
            _cell(4, "road run --road-id r2", OK),
            _cell(5, "goal show", OK, ran=2),
        ),
    )
    if refused:
        with pytest.raises(step_fork.StepRefused, match=rf"step_fork\.{refused}"):
            text_loop.frictions([transcript], keys={"c2": named})
        return
    found, _ = text_loop.frictions([transcript], keys={"c2": named})
    assert (found[0].key, found[0].key_arg, found[0].key_request, found[0].key_replaced) == ROAD_KEY


@pytest.mark.proves("evaluation.text_loop_finds_friction_steps")
@pytest.mark.parametrize("host", ["claude-code", "codex"])
def test_index_plan_names_the_judged_request_and_key_without_forking(tmp_path, host, monkeypatch):
    """A successful substitute is chosen explicitly, and a cut answer is named."""
    run = _workshop(tmp_path)
    attached = json.dumps(
        {
            "surface_version": "1",
            "outcome": "OK",
            "attachment_preflight": {"outcome": "REFUSED", "failure_code": "gate.owed"},
        }
    )
    unreadable = '{"surface_version": "1", "outcome":'
    if host == "codex":
        (tmp_path / "fresh" / "leg" / "AGENTS.md").touch()
        transcript = _rollout(
            tmp_path,
            _turn(
                "first",
                _cell(1, "road run", attached),
                _cell(2, "road run", unreadable),
                _cell(3, "goal show g2", OK),
            ),
        )
        at, request, key_request, cut = "c1", "c1", "c3", "c2"
    else:
        transcript = _run(
            tmp_path,
            _call(1, "road run", attached),
            _call(2, "road run", unreadable),
            _call(3, "goal show g2", OK),
        )
        at, request, key_request, cut = "row1", "t1", "t3", "t2"
    index = tmp_path / "index.jsonl"
    index.write_text(
        json.dumps(
            {
                "id": "step-a",
                "target": {
                    "verb": f"{'PowerShell' if host == 'codex' else 'Bash'}:alphalattice goal show",
                    "argument": "g2",
                    "exact": None,
                    "request": key_request,
                },
                "metadata": {
                    "dataset_version": 1,
                    "level": "step",
                    "source": "recorded",
                    "origin_run": "run-a",
                    "split_group": "run-a",
                    "split": "development",
                    "setup": {
                        "kind": "fork-step",
                        "host": host,
                        "at": at,
                        "request": request,
                        "folder": str(tmp_path / "fresh" / "leg"),
                        "transcript": {
                            "path": str(transcript),
                            "blake3": integrity_blake3_path(transcript),
                        },
                    },
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    plan_path = run / "PLAN"
    digest = integrity_blake3_path(transcript)
    opens = []
    original_open = type(transcript).open

    def count_open(path, mode="r", *args, **kwargs):
        if path == transcript and mode == "rb":
            opens.append(path)
        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(type(transcript), "open", count_open)
    text_loop.write_plan(index, "development", ["step-a"], plan_path, held_out=False)
    assert opens == [transcript]
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    assert plan == {
        "transcripts": [str(transcript)],
        "transcript_seals": {str(transcript): digest},
        "requests": [request],
        "key_requests": {at: key_request},
        "changes": {},
    }
    found, skipped = text_loop.frictions(
        [transcript], requests=[request, cut], keys=plan["key_requests"]
    )
    (friction,) = found
    assert (friction.request, friction.code, friction.key_request, friction.key_arg) == (
        request,
        "gate.owed",
        key_request,
        "g2",
    )
    assert [(row["request"], row["skipped"]) for row in skipped] == [(cut, "unreadable")]

    def unexpected_fork(*args, **kwargs):
        pytest.fail("An unchanged plan started a fork")

    opens.clear()
    report = text_loop.run(
        plan, run / "loop", runner=unexpected_fork, fresh_root=tmp_path / "fresh"
    )
    assert opens == [transcript]
    assert [step["outcome"] for step in report["steps"]] == ["no proposal"]

    with transcript.open("ab") as stream:
        stream.write(b"\n")
    with pytest.raises(step_fork.StepRefused, match=r"evaluation\.fork_transcript_changed"):
        text_loop.run(plan, run / "replaced", runner=unexpected_fork, fresh_root=tmp_path / "fresh")
    assert not (run / "replaced").exists()


@pytest.mark.proves("evaluation.text_changes_have_replay_receipts")
@pytest.mark.parametrize("case", ["mapped", "unread", "stale"])
def test_text_replay_receipt_maps_recorded_inputs_without_starting_a_fork(
    tmp_path, monkeypatch, case
):
    from devtools.evaluation import replay_receipt

    dated = _workshop(tmp_path)
    run = tmp_path / "run-artifacts" / "active" / "c1" / dated.parent.name / dated.name
    run.parent.mkdir(parents=True)
    dated.rename(run)
    repo = tmp_path / "product"
    folder = tmp_path / "fresh" / "leg"
    claude = _run(
        tmp_path,
        [_ask("skill-row", "skill-call", "Skill", {"skill": "sample"}), _answer("skill-call", OK)],
        _call(1, "goal show g1", _refusal("goal.absent", "Choose a recorded Goal.")),
        _call(2, "goal show g2", OK),
    )
    (folder / "AGENTS.md").touch()
    codex = _rollout(
        tmp_path,
        _turn(
            "first",
            _cell(1, "goal show g1", _refusal("goal.absent", "Choose a recorded Goal.")),
            _cell(2, "goal show g2", OK),
        ),
    )
    base, head = "a" * 40, "b" * 40
    if case == "mapped":
        changes = {
            replay_receipt.REFUSALS: (
                b'{"goal.absent": {"detail":"Choose a recorded Goal."}}',
                b'{"goal.absent": {"detail":"Choose one of the listed Goals."}}',
            ),
            "CLAUDE.md": (b"Old guide\n", b"New guide\n"),
            ".claude/skills/sample/SKILL.md": (b"Old Skill.\n", b"New Skill.\n"),
            replay_receipt.COMMANDS: (b"### goal show\nOld help.\n", b"### goal show\nNew help.\n"),
        }
    else:
        changes = {"notes/unused.md": (b"Old words.\n", b"New words.\n")}
    for path, (_, new) in changes.items():
        file = repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(new)
    for name in replay_receipt.ENGINES:
        file = repo / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"engine")

    def git(command, **options):
        program, flag, root, verb, *words = command
        assert (program, flag, Path(root)) == ("git", "-C", repo)
        if verb == "rev-parse":
            output = (base if words[-1].startswith(base) else head).encode()
        elif verb in {"diff", "ls-tree"}:
            output = ("\0".join(changes) + "\0").encode()
        else:
            assert verb == "show"
            ref, _, path = words[-1].partition(":")
            output = changes[path][ref == head]
        return SimpleNamespace(returncode=0, stdout=output)

    monkeypatch.setattr("alphalattice.capabilities.domain_contracts.spawn.run", git)
    monkeypatch.setattr(text_loop, "PRODUCT_ROOT", repo)
    index = run / "index.jsonl"
    rows = []
    for host, path, shell, at, request, key in [
        ("claude-code", claude, "Bash", "row1", "t1", "t2"),
        ("codex", codex, "PowerShell", "c1", "c1", "c2"),
    ]:
        rows.append(
            {
                "id": host,
                "target": {
                    "verb": f"{shell}:alphalattice goal show",
                    "argument": "g2",
                    "exact": None,
                    "request": key,
                },
                "metadata": {
                    "dataset_version": 1,
                    "source": "recorded",
                    "level": "step",
                    "origin_run": host,
                    "split_group": host,
                    "split": "development",
                    "model": "m",
                    "versions": {
                        "native_cli": "1.2.3",
                        "guide_source_sha256": (
                            "3042e3848135c4fef473d91fbf5b3991c246d120891a8519979f41d0074d81d3"
                            if host == "claude-code"
                            else None
                        ),
                    },
                    "failure_category": {"code": "goal.absent", "verb": "goal show"},
                    "setup": {
                        "kind": "fork-step",
                        "host": host,
                        "folder": str(folder),
                        "at": at,
                        "request": request,
                        "transcript": {"path": str(path), "blake3": integrity_blake3_path(path)},
                    },
                },
            }
        )
    index.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    receipt_path = run / "text-replay-receipt.json"
    parses = Counter()
    read = step_fork.recorded_lines

    def tracked_read(transcript, content=None):
        parses[transcript] += 1
        return read(transcript, content)

    for reader in (step_fork, codex_step):
        monkeypatch.setattr(reader, "recorded_lines", tracked_read)
    expected = "INCOMPLETE" if case == "mapped" else "UNREAD"
    assert (
        replay_receipt.receipt(repo, index, base, head, "CARD", receipt_path, [], text_loop.gain)
        == expected
    )
    assert parses == {claude: 1, codex: 1}
    document = json.loads(receipt_path.read_bytes())
    assert document["index"] == {"kind": "run", "path": "index.jsonl"}
    assert document["items_scanned"] == 2 and document["head"] == head
    assert document["card"] == "CARD"
    assert "Choose a recorded Goal." not in receipt_path.read_text(encoding="utf-8")
    if case == "unread":
        assert document["verdict"] == "UNREAD" and document["items"] == []
        assert replay_receipt.current(repo, document, head=head, path=receipt_path)["mapped"] == []
        return
    if case == "stale":
        assert document["verdict"] == "UNREAD"
        (repo / "notes/unused.md").write_text("Changed again.")
        with pytest.raises(ValueError, match="replay receipt is stale"):
            replay_receipt.current(repo, document, head=head, path=receipt_path)
        return

    assert document["verdict"] == "INCOMPLETE"
    reasons = {row["id"]: {why["kind"] for why in row["reason"]} for row in document["items"]}
    assert reasons == {
        "claude-code": {"refusal", "guide", "read", "help"},
        "codex": {"refusal", "help"},
    }
    for host in ("codex", "claude-code"):
        plan_path = run / f"{host}-plan.json"
        text_loop.write_plan(
            index, "development", [host], plan_path, held_out=False, receipt=receipt_path
        )
        plan = json.loads(plan_path.read_bytes())
        setup = next(row["metadata"]["setup"] for row in rows if row["id"] == host)
        plan["changes"] = {
            setup["at"]: ["Choose a recorded Goal.", "Choose one of the listed Goals."]
        }
        binding, places = replay_receipt.checked_plan(repo, plan)
        assert places == {setup["at"]: [replay_receipt.REFUSALS + ":1"]}
        result = {
            "receipt": binding,
            "proposed": [setup["at"]],
            "steps": [
                {
                    "step": 1,
                    "friction": {
                        "transcript": setup["transcript"]["path"],
                        "request": setup["request"],
                        "host": host,
                        "at": setup["at"],
                        "key_request": plan["key_requests"][setup["at"]],
                    },
                    "arms": {
                        name: {
                            "readings": 3,
                            "matches": matches,
                            "complete": True,
                            "actions": ["recorded"] * 3,
                            "own_cost_usd": [] if host == "codex" else [0.02, 0.03, 0.05],
                        }
                        for name, matches in (("recorded", 0), ("changed", 2))
                    },
                }
            ],
        }
        report = run / f"{host}-report.json"
        report.write_text(json.dumps(result), encoding="utf-8")
        if host == "claude-code":
            no_proposal = result["steps"][0]["friction"]
            report.write_text(
                json.dumps(
                    {
                        "receipt": binding,
                        "proposed": [],
                        "steps": [{"friction": no_proposal, "outcome": "no proposal"}],
                    }
                ),
                encoding="utf-8",
            )
            assert (
                replay_receipt.receipt(
                    repo, index, base, head, "CARD", receipt_path, [report], text_loop.gain
                )
                == "INCOMPLETE"
            )
            report.write_text(json.dumps(result), encoding="utf-8")
        verdict = replay_receipt.receipt(
            repo, index, base, head, "CARD", receipt_path, [report], text_loop.gain
        )
        assert verdict == ("INCOMPLETE" if host == "codex" else "PASS")
        judged = json.loads(receipt_path.read_bytes())
        assert judged["verdict"] == ("INCOMPLETE" if host == "codex" else "PASS")
        assert [item["id"] for item in judged["items"] if item["verdict"] == "PASS"] == (
            ["codex"] if host == "codex" else ["claude-code", "codex"]
        )
        item = next(item for item in judged["items"] if item["host"] == host)
        assert item["cost"]["recorded"]["usd"] == (None if host == "codex" else 0.1)

    for arm in result["steps"][0]["arms"].values():
        arm.update(
            readings=0,
            matches=0,
            complete=False,
            actions=["refused"] * 3,
            own_cost_usd=[0.0] * 3,
        )
    report.write_text(json.dumps(result), encoding="utf-8")
    assert (
        replay_receipt.receipt(
            repo, index, base, head, "CARD", receipt_path, [report], text_loop.gain
        )
        == "UNREPLAYABLE"
    )
    refused = json.loads(receipt_path.read_bytes())["items"][0]
    assert refused["id"] == "claude-code" and refused["verdict"] == "UNREPLAYABLE"
    assert refused["cost"]["recorded"] == {"usd": 0.0, "tokens": None}

    run.rename(dated)
    (dated / "README.md").write_text("# c1\n\nState: complete\n", encoding="utf-8")
    (dated / index.name).unlink()
    relocated = dated / receipt_path.name
    document = json.loads(relocated.read_bytes())
    assert len(replay_receipt.current(repo, document, head=head, path=relocated)["mapped"]) == 2
    retained = dated / "text-replay-receipt-index-evidence.jsonl"
    with retained.open("ab") as stream:
        stream.write(b"\n")
    with pytest.raises(ValueError, match="replay receipt is stale"):
        replay_receipt.current(repo, document, head=head, path=relocated)


IN_FORCE = json.dumps({"status": "DONE", "detail": "Consent at a new path is in force."})


@pytest.mark.proves("evaluation.text_loop_forks_one_changed_text")
@pytest.mark.parametrize("host", ["codex", "codex-envelope", "claude-code"])
def test_a_plan_gives_the_changed_arm_a_whole_product_answer(tmp_path, host):
    """The changed arm reads the answer the changed build wrote, no longer an error; the report
    carries the file's digest and its build."""
    answer = tmp_path / "answer.json"
    answer.write_text(IN_FORCE, encoding="utf-8")
    given = {"file": str(answer), "build": "a87c1227d"}
    if host != "claude-code":
        command = _Command({"recorded": CONSENT, "changed": SAID})
        transcript = _refused_consent(tmp_path, envelope=host == "codex-envelope")
        report = _codex(tmp_path, transcript, command, answers={"c2": given})
        text = command.steps["step-1"]["changed"]["output"][1]["text"]
        printed = {"exit_code": 0, "output": IN_FORCE}
        assert (json.loads(text) == printed) if host == "codex-envelope" else (text == IN_FORCE)
    else:
        seen = []

        def runner(request, record):
            seen.append((record.stem, request["text"], request["is_error"]))
            return _Forks({"recorded": DETOUR, "changed": RETRY})(request, record)

        changes = {"row1": CHANGE["c2"]}
        report = _loop(tmp_path, _recovered(tmp_path), runner, changes, answers={"row1": given})
        assert seen[:2] == [
            ("recorded-1", _refusal("a.one"), True),
            ("changed-1", IN_FORCE, False),
        ]
    assert report["steps"][0]["change"]["answer"] == given | {
        "xxh3_128": change_xxh3_128_hex(answer.read_bytes())
    }


@pytest.mark.proves("evaluation.text_loop_forks_one_changed_text")
@pytest.mark.parametrize(
    "written,named",
    [
        pytest.param(OK, "step_fork.answer_lacks_the_change", id="without-the-new-text"),
        pytest.param(None, "step_fork.answer_unreadable", id="no-file"),
    ],
)
def test_an_answer_that_does_not_hold_the_change_is_never_forked(tmp_path, written, named):
    """An answer is the changed build's own file, holding the new text."""
    answer = tmp_path / "answer.json"
    if written is not None:
        answer.write_text(written, encoding="utf-8")
    command = _Command({})
    given = {"c2": {"file": str(answer), "build": "b"}}
    report = _codex(tmp_path, _refused_consent(tmp_path), command, answers=given)

    assert report["steps"][0]["outcome"].startswith(f"refused: {named}")
    assert command.plan == []
