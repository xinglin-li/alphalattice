"""The step evaluator reads a recorded Claude Code step and reports its forks, offline."""

import contextlib
import json
import shutil
from pathlib import Path

import pytest

from devtools.evaluation import step_fork

TEST_SOURCE = "src/devtools/evaluation/step_fork.py"
WORKSPACE = "--workspace 'W:/ws'"


def _assistant(uuid, *uses, **extra):
    content = [{"type": "tool_use", "id": i, "name": n, "input": d} for i, n, d in uses]
    message = {"model": "claude-haiku-5-5", "content": content}
    return {"type": "assistant", "uuid": uuid, "effort": "high", "message": message} | extra


def _result(tool_use_id, text, *, is_error=False):
    block = {"type": "tool_result", "tool_use_id": tool_use_id, "content": text}
    return {"type": "user", "message": {"content": [block | {"is_error": is_error}]}}


def _bash(command):
    return {"command": command}


def _transcript(tmp_path, rows, name="lead.jsonl"):
    path = tmp_path / name
    session = {"sessionId": path.stem}
    path.write_text("".join(json.dumps(row | session) + "\n" for row in rows), encoding="utf-8")
    return path


def _lead(tmp_path, *before, folder=None):
    """A lead session: a review step, its result, then the agent's next request."""
    rows = [
        {"type": "cost-state", "totalCostUSD": 0.5},
        *before,
        _assistant("at", ("t1", "Bash", _bash(f"alphalattice {WORKSPACE} review continue")))
        | {"cwd": str(folder or tmp_path / "fresh" / "leg")},
        _result("t1", [{"type": "text", "text": "DISPATCH_CRO: start the CRO"}]),
        _assistant("next", ("t2", "Agent", {"subagent_type": "alphalattice_cro"})),
    ]
    return _transcript(tmp_path, rows)


@pytest.mark.proves("evaluation.step_fork_reads_a_step_and_refuses_its_hazards")
def test_a_recorded_step_reads_its_result_model_and_next_action(tmp_path):
    """The step carries its recorded text, model, its own row's folder, restored cost and next
    action."""
    earlier = {"type": "system", "cwd": str(tmp_path / "elsewhere")}
    step = step_fork.read_step(_lead(tmp_path, earlier), "at")

    assert (step.tool_use_id, step.recorded, step.is_error) == (
        "t1",
        "DISPATCH_CRO: start the CRO",
        False,
    )
    assert (step.model, step.effort, step.folder) == (
        "claude-haiku-5-5",
        "high",
        tmp_path / "fresh" / "leg",
    )
    assert step.restored_cost_usd == 0.5
    assert step_fork.action(step.recorded_next) == "Agent:alphalattice_cro"
    assert step_fork.changed_text(step, "start", "brief") == "DISPATCH_CRO: brief the CRO"


_LAUNCH = _assistant("launch", ("bg", "Agent", {"subagent_type": "x", "run_in_background": True}))


def _notice(status="completed", use="bg"):
    return (
        f"<task-notification>\n<task-id>a1</task-id>\n<tool-use-id>{use}</tool-use-id>\n"
        f"<status>{status}</status>\n<summary>Agent finished</summary>\n</task-notification>"
    )


_DELIVERED = {"type": "user", "message": {"content": _notice()}}
_QUEUED = {"type": "attachment", "attachment": {"type": "queued_command", "prompt": _notice()}}
# The host backgrounds an Agent call by default: its launch is in the recorded result alone.
_HOST_LAUNCH = [
    _assistant("launch", ("bg", "Agent", {"subagent_type": "x"})),
    _result("bg", "launched") | {"toolUseResult": {"status": "async_launched", "isAsync": True}},
]


@pytest.mark.proves("evaluation.step_fork_reads_a_step_and_refuses_its_hazards")
@pytest.mark.parametrize(
    "before,at,code",
    [
        pytest.param([_LAUNCH], "at", "step_fork.agents_in_flight", id="agent-in-flight"),
        pytest.param(
            [{"type": "user", "isSidechain": True}],
            "at",
            "step_fork.subagent_transcript",
            id="subagent-transcript",
        ),
        pytest.param([], "gone", "step_fork.step_absent", id="step-absent"),
        pytest.param([], "next", "step_fork.no_recorded_result", id="no-recorded-result"),
        pytest.param(
            [_assistant("two", ("a", "Read", {}), ("b", "Read", {}))],
            "two",
            "step_fork.not_one_tool_request",
            id="two-tool-requests",
        ),
    ],
)
def test_a_step_no_fork_reproduces_is_refused_by_name(tmp_path, before, at, code):
    """A fork-point hazard is refused by its code before any fork."""
    with pytest.raises(step_fork.StepRefused, match=code):
        step_fork.read_step(_lead(tmp_path, *before), at)


@pytest.mark.proves("evaluation.step_fork_reads_a_step_and_refuses_its_hazards")
def test_a_hosts_stream_output_is_refused_as_no_session_transcript(tmp_path):
    """A file whose rows name no session of its own name resumes nothing, so no fork starts."""
    stream = tmp_path / "lead.jsonl"
    rows = [{"type": "assistant", "uuid": "at", "session_id": "s1"}]
    stream.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    with pytest.raises(step_fork.StepRefused, match=r"step_fork[.]not_a_session_transcript"):
        step_fork.read_step(stream, "at")


@pytest.mark.proves("evaluation.step_fork_reads_a_step_and_refuses_its_hazards")
@pytest.mark.parametrize(
    "before",
    [
        pytest.param([*_HOST_LAUNCH], id="launched-by-the-host"),
        pytest.param(
            [_LAUNCH, _result("t0", _notice()), {"type": "queue-operation", "content": _notice()}],
            id="notice-shaped-text-not-delivered",
        ),
        pytest.param(
            [_LAUNCH, {"type": "user", "message": {"content": _notice("running")}}],
            id="notice-without-a-closed-status",
        ),
        pytest.param(
            [_LAUNCH, {"type": "user", "message": {"content": "see " + _notice()}}],
            id="notice-not-at-the-start",
        ),
    ],
)
def test_a_background_task_without_a_delivered_completion_is_in_flight(tmp_path, before):
    """A launch the host reports, or one whose completion was never delivered, is refused."""
    with pytest.raises(step_fork.StepRefused, match=r"step_fork[.]agents_in_flight: bg"):
        step_fork.read_step(_lead(tmp_path, *before), "at")


@pytest.mark.proves("evaluation.step_fork_reads_a_step_and_refuses_its_hazards")
@pytest.mark.parametrize(
    "before",
    [
        pytest.param([_LAUNCH, _DELIVERED], id="delivered-as-a-user-turn"),
        pytest.param([*_HOST_LAUNCH, _QUEUED], id="delivered-as-a-queued-command"),
    ],
)
def test_a_background_task_whose_completion_was_delivered_is_closed(tmp_path, before):
    """A completion delivered into the conversation before the step leaves it forkable."""
    assert step_fork.read_step(_lead(tmp_path, *before), "at").tool_use_id == "t1"


@pytest.mark.proves("evaluation.step_fork_reads_a_step_and_refuses_its_hazards")
def test_a_changed_text_absent_from_the_result_is_refused(tmp_path):
    """A change whose original is not in the recorded result is refused by name."""
    step = step_fork.read_step(_lead(tmp_path), "at")
    with pytest.raises(step_fork.StepRefused, match=r"step_fork[.]change_absent"):
        step_fork.changed_text(step, "not there", "x")


@pytest.mark.proves("evaluation.step_fork_reads_a_step_and_refuses_its_hazards")
def test_an_earlier_text_is_changed_wherever_it_was_read_before_the_step(tmp_path):
    """A text read before the step (a Skill's) is changed in every entry before it; the step's own
    result and the entries after it stay as recorded, and a text found nowhere is refused."""
    skill = {"type": "user", "isMeta": True, "message": {"content": "Skill: run first use"}}
    blob = {"type": "api-request-blob", "message": {"content": [{"text": "run first use"}]}}
    path = _lead(tmp_path, skill, blob)
    with path.open("a", encoding="utf-8") as later:
        later.write(json.dumps({"type": "user", "message": {"content": "run first use"}}) + "\n")
    step = step_fork.read_step(path, "at")
    path.unlink()  # built from the rows the step's reading decoded, never read again
    text, places = step_fork.earlier_changed(step, "run first use", "plan the Daily")
    rows = [json.loads(line) for line in text.splitlines()]
    assert places == 2
    assert [row["message"]["content"] for row in rows[1:3]] == [
        "Skill: plan the Daily",
        [{"text": "plan the Daily"}],
    ]
    assert text.splitlines()[3:] == list(step.lines[3:])
    with pytest.raises(step_fork.StepRefused, match=r"step_fork[.]change_absent"):
        step_fork.earlier_changed(step, "found nowhere", "x")


@pytest.mark.proves("evaluation.step_fork_reads_a_step_and_refuses_its_hazards")
@pytest.mark.parametrize(
    "request_,expected",
    [
        pytest.param(
            {"tool": "Agent", "input": {"subagent_type": "alphalattice_cro"}},
            "Agent:alphalattice_cro",
            id="subagent",
        ),
        pytest.param(
            {"tool": "Bash", "input": _bash(f"cd x && alphalattice {WORKSPACE} road run r")},
            "Bash:alphalattice road run",
            id="cli-verb",
        ),
        pytest.param(
            {
                "tool": "Bash",
                "input": _bash(f"alphalattice {WORKSPACE} --view summary review show"),
            },
            "Bash:alphalattice review show",
            id="cli-verb-summary-view",
        ),
        pytest.param(
            {"tool": "Bash", "input": _bash("cd x && grep -n VALUES ref.md")},
            "Bash:grep",
            id="other-command",
        ),
        pytest.param(
            {"tool": "Bash", "input": _bash('W="V:/a b"; ls -la "$W" | head; find "$W"')},
            "Bash:ls",
            id="command-after-an-assignment",
        ),
        pytest.param(
            {
                "tool": "Bash",
                "input": _bash("D:/'A B/alphalattice.exe' bundle submit --workspace W"),
            },
            "Bash:alphalattice bundle submit",
            id="quoted-executable-before-its-options",
        ),
        pytest.param(
            {
                "tool": "Bash",
                "input": _bash(
                    "cd x && A='C:/a b/alphalattice.EXE' && \"$A\" --view summary --goal g "
                    "--workspace w committee daily --person-said 'yes | no'"
                ),
            },
            "Bash:alphalattice committee daily",
            id="an-alias-and-global-options",
        ),
        pytest.param(
            {"tool": "PowerShell", "input": _bash("& 'C:/x/alphalattice.exe' --goal=g goal show")},
            "PowerShell:alphalattice goal show",
            id="call-operator",
        ),
        pytest.param({"tool": "Read", "input": {"file_path": "x"}}, "Read", id="other-tool"),
        pytest.param(None, "none", id="no-request"),
    ],
)
def test_a_request_names_its_action(request_, expected):
    """Agreement is read on the subagent, the CLI verb, the command or the tool."""
    assert step_fork.action(request_) == expected


@pytest.mark.proves("evaluation.step_fork_reads_a_step_and_refuses_its_hazards")
@pytest.mark.parametrize("apostrophes", [1, 2, 3])
@pytest.mark.parametrize("quote", ["'", '"'], ids=["single", "double"])
def test_a_powershell_here_string_cannot_hide_the_following_command(apostrophes, quote):
    body = " the person's" * apostrophes
    command = (
        f"@{quote}\r\n{body}\r\n"
        f"alphalattice goal show inside-the-note\r\n{quote}@ | Set-Content note.md\r\n"
        "alphalattice --workspace w experience record --note-file note.md"
    )
    request = {"tool": "PowerShell", "input": {"command": command}}
    key = step_fork.Key("PowerShell:alphalattice experience record", "--note-file=note.md")
    assert step_fork.matches(key, request)


@pytest.mark.proves("evaluation.step_fork_reads_a_step_and_refuses_its_hazards")
def test_a_powershell_here_string_value_is_not_a_command():
    request = {
        "tool": "PowerShell",
        "input": {
            "command": "@'\nalphalattice\n'@ | Set-Content note.md\nalphalattice goal show g"
        },
    }
    assert step_fork.action(request) == "PowerShell:alphalattice goal show"


@pytest.mark.proves("evaluation.step_fork_reads_a_step_and_refuses_its_hazards")
@pytest.mark.parametrize(
    "command,marker",
    [
        ("@' body\n'@; alphalattice goal show g", "opening mark"),
        ("@'\nbody\n  '@; alphalattice goal show g", "closing mark"),
    ],
)
def test_a_malformed_powershell_here_string_is_refused_by_name(command, marker):
    request = {"tool": "PowerShell", "input": {"command": command}}
    with pytest.raises(step_fork.StepRefused, match=rf"request_capture\.unreadable: .*{marker}"):
        step_fork.action(request)


@pytest.mark.proves("evaluation.step_fork_child_reaches_no_model_api")
def test_the_fork_environment_drops_model_api_and_session_variables():
    """No ANTHROPIC_ variable or calling session variable reaches the child."""
    environ = {
        "ANTHROPIC_API_KEY": "k",
        "anthropic_base_url": "u",
        "CLAUDECODE": "1",
        "CLAUDE_CODE_ENTRYPOINT": "cli",
        "CLAUDE_EFFORT": "high",
        "CLAUDE_PREVIEW_CLASSIFIER_FLOOR": "f",
        "CLAUDE_CONFIG_DIR": "c",
        "ALPHALATTICE_DATA_ROOT": "d",
        "PATH": "p",
    }
    kept = step_fork.fork_environment(environ)

    assert kept.keys() == {"ALPHALATTICE_DATA_ROOT", "CLAUDE_CONFIG_DIR", "PATH", "PYTHONPATH"}


@pytest.mark.proves("evaluation.step_fork_child_reaches_no_model_api")
def test_a_child_with_a_model_api_variable_refuses_before_it_forks(tmp_path, monkeypatch):
    """The child names the variable and writes no fork record."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    record = tmp_path / "fork.json"
    with pytest.raises(SystemExit, match=r"step_fork[.]environment_not_clean: ANTHROPIC_API_KEY"):
        step_fork.fork(tmp_path / "absent.json", record)
    assert not record.exists()


class _ProcessError(Exception):
    """Shaped as the SDK's ProcessError: a message carrying the child's output, and an exit code."""

    def __init__(self, text, exit_code):
        super().__init__(text)
        self.exit_code = exit_code


@pytest.mark.proves("evaluation.step_fork_child_reaches_no_model_api")
@pytest.mark.parametrize(
    "error,kept",
    [
        pytest.param(
            _ProcessError("stderr: token=s3cret", 1), "_ProcessError exit 1", id="process-exit"
        ),
        pytest.param(KeyError("s3cret"), "KeyError", id="other-error"),
    ],
)
def test_a_fork_that_cannot_resume_is_kept_by_its_type_alone(error, kept):
    """A failed fork's record names its error's type and exit code, never its text."""
    assert step_fork.fork_refusal(error) == f"step_fork.fork_refused: {kept}"


def _made(command, message):
    return {"tool": "Bash", "input": _bash(command), "message": message}


@pytest.mark.proves("evaluation.step_fork_reports_each_arms_agreement")
@pytest.mark.parametrize(
    "requests,void",
    [
        pytest.param([_made("ls", "m1")], False, id="one-request"),
        pytest.param([_made("ls", "m1"), _made("pwd", "m1")], False, id="beside-it-in-one-message"),
        pytest.param([_made("ls", "m1"), _made("pwd", "m2")], True, id="from-a-later-message"),
        pytest.param([_made("ls", None), _made("pwd", None)], True, id="from-an-unknown-message"),
    ],
)
def test_a_request_from_a_later_model_message_voids_the_reading(requests, void):
    """The first request is the reading; a request from any later message voids it."""
    reading = step_fork.fork_reading({"fork_session": "s"}, requests)

    assert (reading["first_request"], reading["requests"]) == (requests[0], len(requests))
    assert bool(reading["refused"]) is void
    if void:
        assert reading["refused"].startswith("step_fork.continued_past_first_request: 1 later")


@pytest.mark.proves("evaluation.step_fork_child_reaches_no_model_api")
@pytest.mark.parametrize(
    "init,attached",
    [
        pytest.param({"mcp_servers": [], "plugins": []}, [], id="none"),
        pytest.param(
            {"mcp_servers": [{"name": "claude.ai Gmail", "status": "connected"}]},
            ["MCP claude.ai Gmail"],
            id="an-account-server",
        ),
        pytest.param(
            {"plugins": [{"name": "superpowers", "path": "p"}]},
            ["plugin superpowers"],
            id="a-plugin",
        ),
        pytest.param(
            {"plugins": [{"name": "cc-plugin-verbs", "path": "builtin"}]},
            [],
            id="a-built-in-plugin",
        ),
    ],
)
def test_a_fork_init_names_any_extension_attached(init, attached):
    """The fork's init is read for MCP servers and plugins; any one refuses the fork."""
    assert step_fork.extensions_attached(init) == attached


@pytest.mark.proves("evaluation.step_fork_reports_each_arms_agreement")
@pytest.mark.parametrize(
    "first,message,beyond",
    [
        pytest.param(None, "m2", False, id="no-request-yet"),
        pytest.param("t-later", "m2", False, id="request-not-yet-streamed"),
        pytest.param("t1", "m1", False, id="the-requests-own-message"),
        pytest.param("t1", "m2", True, id="a-new-model-message"),
    ],
)
def test_a_fork_stops_at_a_model_message_past_its_first_request(first, message, beyond):
    """The host is interrupted only once it starts a model message after its first request."""
    assert step_fork.beyond_first_request({"t1": "m1"}, first, message) is beyond


class _Forks:
    """A runner shaped as run_child: it reads its request and answers each arm's first request."""

    def __init__(self, projects, answers, refused=None):
        self.projects, self.answers, self.seen = projects, answers, []
        self.refused = refused or {}

    def __call__(self, request, record):
        arm, repeat = record.stem.rsplit("-", 1)
        folder = step_fork.project_folder(self.projects, Path(request["folder"]))
        folder.mkdir(parents=True, exist_ok=True)
        session = f"{arm}-{repeat}-session"
        (folder / f"{session}.jsonl").write_text("{}\n", encoding="utf-8")
        held = sorted(p.name for p in Path(request["folder"]).iterdir())
        self.seen.append((arm, request["text"], held))
        cost = {"total_cost_usd": 0.51, "usage": {"output_tokens": 7}}
        return {
            "fork_session": session,
            "refused": self.refused.get(record.stem),
            "first_request": self.answers[arm],
            "result": cost,
            "requests": 2 if record.stem in self.refused else 1,
            "wall_seconds": 5.0,
        }


def _request(tmp_path, transcript, **extra):
    leg = tmp_path / "fresh" / "leg"
    (leg / ".claude" / "agents").mkdir(parents=True, exist_ok=True)
    (leg / "CLAUDE.md").write_text("guide", encoding="utf-8")
    return {
        "transcript": str(transcript),
        "at": "at",
        "change": ["start", "brief"],
        "repeats": 2,
    } | extra


ALLOCATED = "run-artifacts/2026-12/2026-12-18/c1-step-fork-ab12cd/120000-fix-0123abcd"


def _workshop(tmp_path, state="active"):
    """A workshop marker, one run allocation in `state`, and the fresh-exports root."""
    (tmp_path / "tools").mkdir(exist_ok=True)
    (tmp_path / "tools" / "container-roots.json").write_text("{}", encoding="utf-8")
    run = tmp_path / ALLOCATED
    run.mkdir(parents=True, exist_ok=True)
    (run / "README.md").write_text(f"# c1\n\nState: {state}\n", encoding="utf-8")
    (tmp_path / "fresh").mkdir(exist_ok=True)
    return run


def _evaluate(tmp_path, request, runner, out=None):
    run = _workshop(tmp_path)
    return step_fork.evaluate(
        request,
        out or run / "out",
        runner=runner,
        config_dir=tmp_path / "home",
        fresh_root=tmp_path / "fresh",
    )


@pytest.mark.proves("evaluation.step_fork_reports_each_arms_agreement")
def test_each_arm_reports_its_actions_agreement_seconds_and_usage(tmp_path):
    """The changed text reaches only the changed arm, and the report reads both arms."""
    answers = {
        "recorded": {"tool": "Agent", "input": {"subagent_type": "alphalattice_cro"}},
        "changed": {"tool": "Bash", "input": _bash(f"alphalattice {WORKSPACE} review show")},
    }
    runner = _Forks(tmp_path / "home" / "projects", answers)

    report = _evaluate(tmp_path, _request(tmp_path, _lead(tmp_path)), runner)

    recorded, changed = report["arms"]["recorded"], report["arms"]["changed"]
    assert [(arm, text) for arm, text, _ in runner.seen] == [
        ("recorded", "DISPATCH_CRO: start the CRO"),
        ("changed", "DISPATCH_CRO: brief the CRO"),
    ] * 2
    assert {tuple(held) for _, _, held in runner.seen} == {(".claude", "CLAUDE.md")}
    assert (recorded["actions"], recorded["agreement"], recorded["matches_recorded"]) == (
        ["Agent:alphalattice_cro"] * 2,
        "2/2",
        2,
    )
    assert (recorded["requests"], changed["requests"]) == ([1, 1], [1, 1])
    assert (changed["modal"], changed["matches_recorded"]) == ("Bash:alphalattice review show", 0)
    assert (changed["seconds_median"], changed["output_tokens"], changed["own_cost_usd"]) == (
        5.0,
        [7, 7],
        [0.01, 0.01],
    )
    assert report["changed_moves_modal"] is True
    assert report["recorded_next"] == "Agent:alphalattice_cro"


@pytest.mark.proves("evaluation.step_fork_reports_each_arms_agreement")
def test_a_void_reading_agrees_with_no_fork(tmp_path):
    """A refused fork reads as refused, outside the modal action and its agreement."""
    answers = {arm: {"tool": "Bash", "input": _bash("ls")} for arm in step_fork.ARMS}
    runner = _Forks(tmp_path / "home" / "projects", answers, refused={"changed-2": "continued"})

    report = _evaluate(tmp_path, _request(tmp_path, _lead(tmp_path)), runner)

    changed = report["arms"]["changed"]
    assert (changed["actions"], changed["modal"], changed["agreement"]) == (
        ["Bash:ls", "refused"],
        "Bash:ls",
        "1/2",
    )
    assert (changed["refused"], changed["requests"]) == (["continued"], [1, 2])


@pytest.mark.proves("evaluation.step_fork_reports_each_arms_agreement")
def test_an_interrupted_fork_never_votes():
    """A fork stopped on a later model message is refused, though it made one request."""
    partial = {"fork_session": "s", "interrupted": True, "result": {"usage": {"output_tokens": 5}}}

    reading = step_fork.fork_reading(partial, [_made("ls", "m1")])

    assert reading["refused"].startswith("step_fork.continued_past_first_request: the host")
    assert (reading["requests"], reading["result"]) == (1, partial["result"])


@pytest.mark.proves("evaluation.step_fork_runs_in_the_recorded_folder_unchanged")
@pytest.mark.parametrize("below", ["", "workspaces/w"], ids=["its-project", "below-its-project"])
def test_the_forks_leave_their_transcripts_in_the_output_and_no_folder(tmp_path, below):
    """Each fork runs in its step's recorded folder, even below the project whose guide it reads,
    leaves that project byte-identical but for launcher caches, and has only its own transcript
    moved into the output."""
    leg = (tmp_path / "fresh" / "leg").resolve()
    cwd = leg / below
    request = _request(tmp_path, _lead(tmp_path, folder=cwd), repeats=1)
    cwd.mkdir(parents=True, exist_ok=True)
    projects = tmp_path / "home" / "projects"
    project = step_fork.project_folder(projects, cwd)
    (projects / "other").mkdir(parents=True)
    (projects / "other" / "recorded-1-session.jsonl").write_text("{}\n", encoding="utf-8")
    before = {p: p.read_bytes() for p in leg.rglob("*") if p.is_file()}
    forks = _Forks(projects, dict.fromkeys(step_fork.ARMS))

    def runner(fork_request, record):
        answer = forks(fork_request, record)
        assert fork_request["folder"] == str(cwd)
        (project / answer["fork_session"]).mkdir()
        (leg / ".venv").mkdir(exist_ok=True)
        (leg / ".venv" / f"{record.stem}.pth").write_text("cache", encoding="utf-8")
        return answer

    report = _evaluate(tmp_path, request, runner)

    out = tmp_path / ALLOCATED / "out"
    kept = sorted(p.name for p in (out / "transcripts").iterdir())
    assert kept == ["changed-1-session.jsonl", "recorded-1-session.jsonl"]
    assert report["transcripts_missing"] == []
    assert sorted(p.name for p in project.iterdir()) == ["changed-1-session", "recorded-1-session"]
    assert step_fork.project_folder(projects, Path("C:/a b/x.y")).name == "C--a-b-x-y"
    assert (projects / "other" / "recorded-1-session.jsonl").is_file()
    assert [p.name for p in (tmp_path / "fresh").iterdir()] == ["leg"]
    after = {p: p.read_bytes() for p in leg.rglob("*") if p.is_file() and ".venv" not in p.parts}
    assert after == before
    assert report["folder"] | {"files": None} == {
        "path": str(cwd),
        "project": str(leg),
        "files": None,
        "caches_left_out": [".venv"],
        "unchanged": True,
    }


@pytest.mark.proves("evaluation.step_fork_reports_each_arms_agreement")
def test_a_failed_fork_closes_its_own_session_and_never_the_recorded_one(tmp_path):
    """A fork refused after init is still closed by its session; the recorded session stays."""
    leg = (tmp_path / "fresh" / "leg").resolve()
    projects = step_fork.project_folder(tmp_path / "home" / "projects", leg)
    projects.mkdir(parents=True)
    (projects / "lead.jsonl").write_text("{}\n", encoding="utf-8")  # the recorded session's own

    def runner(request, record):
        session = "lead" if record.stem == "recorded-1" else f"{record.stem}-session"
        if session != "lead":
            (projects / f"{session}.jsonl").write_text("{}\n", encoding="utf-8")
        why = "step_fork.fork_timeout: over 300 s"
        return {"refused": why, "fork_session": session, "wall_seconds": 300.0}

    report = _evaluate(tmp_path, _request(tmp_path, _lead(tmp_path), repeats=1), runner)

    kept = tmp_path / ALLOCATED / "out" / "transcripts"
    assert [p.name for p in kept.iterdir()] == ["changed-1-session.jsonl"]
    assert (projects / "lead.jsonl").is_file()
    assert report["transcripts_missing"] == ["lead"]


@pytest.mark.proves("evaluation.step_fork_reports_each_arms_agreement")
def test_an_existing_output_folder_is_refused_before_any_write(tmp_path):
    """A call writes only into an output folder it creates, so no earlier record is read."""
    out = _workshop(tmp_path) / "out"
    (out / "forks").mkdir(parents=True)
    (out / "forks" / "recorded-1.json").write_text("{}", encoding="utf-8")
    request = _request(tmp_path, _lead(tmp_path))

    with pytest.raises(step_fork.StepRefused, match=r"step_fork[.]output_exists"):
        _evaluate(tmp_path, request, _Forks(tmp_path, {}), out=out)
    assert [p.name for p in out.iterdir()] == ["forks"]
    assert [p.name for p in (tmp_path / "fresh").iterdir()] == ["leg"]


@pytest.mark.proves("evaluation.step_fork_reports_each_arms_agreement")
@pytest.mark.parametrize(
    "where,state",
    [
        pytest.param("elsewhere/out", "active", id="outside-any-run-allocation"),
        pytest.param(f"{ALLOCATED}/out", "closed", id="in-a-closed-run"),
    ],
)
def test_an_output_outside_an_active_run_is_refused_before_anything_is_made(tmp_path, where, state):
    """Both destinations are run-owned: an output no active run owns is refused by name, and
    no folder is created or file copied."""
    _workshop(tmp_path, state)
    request = _request(tmp_path, _lead(tmp_path))

    with pytest.raises(SystemExit, match=r"native_leg[.]run_not_owned"):
        step_fork.evaluate(
            request,
            tmp_path / where,
            runner=_Forks(tmp_path, {}),
            config_dir=tmp_path / "home",
            fresh_root=tmp_path / "fresh",
        )
    assert not (tmp_path / where).exists()
    assert [p.name for p in (tmp_path / "fresh").iterdir()] == ["leg"]


@pytest.mark.proves("evaluation.step_fork_reports_each_arms_agreement")
@pytest.mark.parametrize("repeats", [0, 13])
def test_a_call_past_the_fork_budget_is_refused(tmp_path, repeats):
    """A call makes 2 to FORK_BUDGET forks, refused by name before any fork."""
    request = _request(tmp_path, _lead(tmp_path), repeats=repeats)
    with pytest.raises(step_fork.StepRefused, match=r"step_fork[.]over_budget"):
        _evaluate(tmp_path, request, _Forks(tmp_path, {}))
    assert [p.name for p in (tmp_path / "fresh").iterdir()] == ["leg"]
    assert not (tmp_path / ALLOCATED / "out").exists()


def _in_a_repository(tmp_path, monkeypatch):
    (tmp_path / "fresh" / ".git").mkdir(parents=True)


def _gone(tmp_path, monkeypatch):
    shutil.rmtree(tmp_path / "fresh" / "leg")


def _unguided(tmp_path, monkeypatch):
    (tmp_path / "fresh" / "bare" / "leg").mkdir(parents=True)


def _between(tmp_path, monkeypatch):
    """An outside writer changes the folder after the first fork, between two readings."""
    leg, reading = tmp_path / "fresh" / "leg", step_fork.folder_manifest
    calls = []

    def read(folder):
        calls.append(folder)
        if len(calls) == 4:  # the baseline, before and after the first fork, then this
            (leg / "between.md").write_text("written between forks", encoding="utf-8")
        return reading(folder)

    monkeypatch.setattr(step_fork, "folder_manifest", read)

    def runner(request, record):
        assert not (leg / "between.md").exists(), "a fork launched on a changed folder"
        return {"fork_session": None, "first_request": None, "requests": 0, "wall_seconds": 1}

    return runner


def _personal(tmp_path, monkeypatch):
    monkeypatch.setattr(step_fork, "person_roots", lambda *_, **__: [tmp_path / "fresh"])


def _held(tmp_path, monkeypatch):
    return step_fork.held_folder((tmp_path / "fresh" / "leg" / "CLAUDE.md").resolve())


def _changing(change, only=None):
    def arrange(tmp_path, monkeypatch):
        (tmp_path / "fresh" / "leg" / "empty").mkdir()

        def runner(request, record):
            if only in (None, record.stem):
                change(Path(request["folder"]))
            return {"fork_session": None, "first_request": None, "requests": 0, "wall_seconds": 1}

        return runner

    return arrange


_written = _changing(lambda leg: (leg / "notes.md").write_text("an agent's note", "utf-8"))
_a_folder_made = _changing(lambda leg: (leg / "made").mkdir())
_removed = _changing(lambda leg: (leg / "empty").rmdir())
_written_last = _changing(lambda leg: (leg / "last.md").write_text("x", "utf-8"), only="changed-2")


@pytest.mark.proves("evaluation.step_fork_runs_in_the_recorded_folder_unchanged")
@pytest.mark.parametrize(
    "arrange,where,refusal,made",
    [
        pytest.param(_in_a_repository, None, "folder_not_owned", False, id="in-a-repository"),
        pytest.param(_gone, None, "step_folder_missing", False, id="the-recorded-folder-gone"),
        pytest.param(_unguided, "fresh/bare", "agent_files_absent", False, id="no-agent-guide"),
        pytest.param(_personal, None, "step_folder_personal", False, id="in-the-persons-own-data"),
        pytest.param(None, "elsewhere", "step_folder_not_owned", False, id="outside-every-root"),
        pytest.param(
            None, "fresh/../elsewhere", "step_folder_not_owned", False, id="read-resolved"
        ),
        pytest.param(_held, None, "folder_in_use", False, id="held-by-another-call"),
        pytest.param(_written, None, "folder_changed: .*notes[.]md", True, id="changed-by-a-fork"),
        pytest.param(_a_folder_made, None, "folder_changed: .*made", True, id="a-directory-made"),
        pytest.param(_removed, None, "folder_changed: .*empty", True, id="a-directory-removed"),
        pytest.param(_between, None, "folder_changed: .*between", True, id="changed-between-forks"),
        pytest.param(
            _written_last, None, "folder_changed: .*last", True, id="changed-by-the-last-fork"
        ),
    ],
)
def test_a_folder_the_fork_may_not_use_is_refused(
    tmp_path, monkeypatch, arrange, where, refusal, made
):
    """A fork runs only in its step row's own folder, resolved inside a run or fresh root, outside
    the person's folders and every repository, under an agent guide no other call holds, and a
    fork that changes it stops the run by path."""
    folder = None if where is None else tmp_path / where / "leg"
    if folder is not None:
        (tmp_path / "elsewhere" / "leg").mkdir(parents=True)
        (tmp_path / "elsewhere" / "leg" / "CLAUDE.md").write_text("guide", encoding="utf-8")
    request = _request(tmp_path, _lead(tmp_path, folder=folder))
    given = arrange(tmp_path, monkeypatch) if arrange is not None else None
    runner = given if callable(given) else _Forks(tmp_path, {})
    holding = given if hasattr(given, "__enter__") else contextlib.nullcontext()
    with holding, pytest.raises(step_fork.StepRefused, match=rf"step_fork[.]{refusal}"):
        _evaluate(tmp_path, request, runner)
    assert (tmp_path / ALLOCATED / "out").exists() is made
    assert not list((tmp_path / "fresh").glob("step-fork-*"))
