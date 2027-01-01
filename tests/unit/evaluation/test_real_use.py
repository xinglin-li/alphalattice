"""A real use runs from a named wheel in a new folder, confined, and watched for repeats."""

import json
import os
from contextlib import nullcontext
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from scripts.release import install_smoke

from devtools.evaluation import real_use as real
from devtools.evaluation import real_use_report as report
from devtools.testing import isolation

TEST_SOURCE = "src/devtools/evaluation/real_use.py"
pytestmark = pytest.mark.proves("evaluation.a_real_use_runs_confined_from_a_named_wheel")


SETTINGS = {
    "release_files": ["AGENTS.md", ".claude"],
    "plugin_files": [".claude"],
    "local_files": [".claude/settings.local.json"],
    "runtime_files": ["requirements.txt"],
}


def test_a_scenario_names_its_days_turns_and_report_turn(tmp_path):
    """requirement: a real-use scenario gives each day its words and a report turn inside it,
    beside the shared settings; an unknown scenario, or a report turn past its day, is refused."""
    path = tmp_path / "real-use.yaml"
    path.write_text(
        "model: haiku\nscenarios:\n  small: [{day: d, report_turn: 1, turns: [hi]}]\n"
        "  bad: [{day: d, report_turn: 2, turns: [hi]}]\n",
        encoding="utf-8",
    )

    assert real.scenario("small", path) == {
        "model": "haiku",
        "days": [{"day": "d", "report_turn": 1, "turns": ["hi"]}],
    }
    with pytest.raises(ValueError, match="scenario_unknown"):
        real.scenario("nightly", path)
    with pytest.raises(ValueError, match="report_turn_invalid"):
        real.scenario("bad", path)


def test_the_folder_holds_the_release_files_and_the_named_wheel_without_local_settings(
    tmp_path, monkeypatch
):
    """requirement: the new folder holds the release files, the named wheel and its runtime
    files, with no local settings, and its plugin candidate beside it; an existing journey or a
    missing release or wheel file is refused by name."""
    source, dist = tmp_path / "source", tmp_path / "dist"
    (source / ".claude").mkdir(parents=True)
    (source / "AGENTS.md").write_text("agents", encoding="utf-8")
    (source / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    (source / ".claude" / "settings.local.json").write_text("{}", encoding="utf-8")
    dist.mkdir()
    wheel = dist / "alphalattice-1-py3-none-any.whl"
    wheel.write_bytes(b"wheel")
    (dist / "requirements.txt").write_text("x", encoding="utf-8")
    (source / ".claude-plugin").mkdir()
    installed = {"mcpServers": {"alphalattice": {"command": "alphalattice-mcp", "args": []}}}
    manifest = ".claude-plugin/plugin.json"
    (source / manifest).write_text(json.dumps(installed), encoding="utf-8")
    settings = SETTINGS | {"plugin_files": [*SETTINGS["plugin_files"], ".claude-plugin"]}

    def boot(local_wheel):
        return [local_wheel.as_uri(), install_smoke.sha256(local_wheel.read_bytes())]

    monkeypatch.setattr(
        install_smoke,
        "local_boot",
        lambda local_wheel: {"command": "uv", "args": boot(local_wheel)},
    )

    folder = real.make_folder(
        tmp_path / "journey", source, wheel, settings, install_smoke.pin_plugin
    )

    held = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
    assert held == [".claude/settings.json", "AGENTS.md", wheel.name, "requirements.txt"]
    assert (tmp_path / "journey" / "plugin-candidate" / ".claude" / "settings.json").is_file()
    release_manifest = json.loads((folder.parent / "plugin-candidate" / manifest).read_bytes())
    assert release_manifest["mcpServers"]["alphalattice"] == {
        "command": "uv",
        "args": boot(folder / wheel.name),
        "startup_timeout_sec": install_smoke.NATIVE_STARTUP_SECONDS,
        "tool_timeout_sec": install_smoke.NATIVE_TOOL_SECONDS,
        "env_vars": [*install_smoke.CODEX_VARIABLES],
    }
    assert json.loads((source / manifest).read_bytes()) == installed
    # The folder upgraded since: its next day's plugin is the release and the one wheel it holds.
    (folder / manifest).parent.mkdir()
    (folder / manifest).write_text(json.dumps(installed | {"version": "2"}), encoding="utf-8")
    follow = partial(real.follow_wheel, folder.parent, settings, sha256=install_smoke.sha256)
    follow(None)  # the wheel it names stands: left as it is
    later = (folder / wheel.name).rename(folder / "alphalattice-2-py3-none-any.whl")
    later.write_bytes(b"later")
    with pytest.raises(FileNotFoundError):  # a failed upgrade leaves the binding as it was
        follow(lambda *_: (tmp_path / "no-runtime-file").read_bytes())
    candidate = folder.parent / "plugin-candidate" / manifest
    assert json.loads(candidate.read_bytes()) == release_manifest
    follow(install_smoke.pin_plugin)
    followed = json.loads((folder.parent / "plugin-candidate" / manifest).read_bytes())
    assert followed["version"] == "2"
    assert followed["mcpServers"]["alphalattice"]["args"] == boot(later)
    (folder / wheel.name).write_bytes(b"wheel")
    with pytest.raises(ValueError, match=r"wheel_unproved: .* holds 2 wheels"):
        follow(install_smoke.pin_plugin)
    pinned: list[tuple[Path, ...]] = []  # the release folder's Codex server, bound to its files
    made = real.make_folder(
        tmp_path / "pinned", source, wheel, SETTINGS, None, lambda *given: pinned.append(given)
    )
    assert pinned == [(made, made / wheel.name)]
    with pytest.raises(ValueError, match="journey_exists"):
        real.make_folder(tmp_path / "journey", source, wheel, SETTINGS)
    with pytest.raises(ValueError, match="wheel_file_missing"):
        real.make_folder(tmp_path / "again", source, dist / "absent.whl", SETTINGS)
    with pytest.raises(ValueError, match="release_file_missing"):
        real.make_folder(tmp_path / "third", tmp_path / "empty", wheel, SETTINGS)


@pytest.mark.parametrize(
    ("nt", "expected"),
    [
        pytest.param(True, ["L/AlphaLattice", "L/AlphaLatticeCache", "H/.alphalattice"], id="nt"),
        pytest.param(
            False,
            ["H/.local/share/alphalattice", "H/.cache/alphalattice", "H/.alphalattice"],
            id="posix",
        ),
    ],
)
def test_the_persons_folders_are_where_the_product_writes_with_no_root_set(nt, expected):
    """requirement: the person's own AlphaLattice folders are the data, cache and home pointer
    folders the product falls back to with no root set, on each system."""
    roots = real.person_roots({"LOCALAPPDATA": "L"}, Path("H"), nt=nt)

    assert [p.as_posix() for p in roots] == expected


def test_a_root_left_unset_outside_the_run_or_in_the_persons_folder_is_named(tmp_path):
    """requirement: the confinement check names each product root the agent's environment
    leaves unset, outside the run, or inside or around one of the person's folders."""
    run = tmp_path / "run"
    person = run / "home" / "AppData" / "Local" / "AlphaLattice"  # a folder the run must not hold
    env = {name: str(run / "roots" / name.lower()) for name in (*real.ROOTS, real.LOCAL_DATA)}

    assert real.unconfined(env, run, [person]) == []
    env[real.ROOTS[0]] = str(person / "data")
    env[real.ROOTS[1]] = ""
    env[real.ROOTS[2]] = str(tmp_path / "elsewhere")
    env[real.LOCAL_DATA] = str(person.parent)
    assert real.unconfined(env, run, [person]) == [*real.ROOTS[:3], real.LOCAL_DATA]


def test_the_agent_starts_from_a_persons_shell_without_the_workshop_or_its_session():
    """requirement: the agent's environment holds neither the workshop's source path nor the
    launching agent session's variables, and keeps the person's own, their CLI's home among
    them, and the confined roots."""
    env = {
        "PATH": "bin",
        "HOME": "home",
        "ALPHALATTICE_DATA_ROOT": "run/data",
        "PYTHONPATH": "src",
        "VIRTUAL_ENV": "venv",
        "CLAUDECODE": "1",
        "CLAUDE_CODE_MESSAGING_SOCKET": "pipe",
        "CLAUDE_CODE_SUBAGENT_MODEL_FORCE": "1",
        "CODEX_THREAD_ID": "t",
        "ANTHROPIC_BASE_URL": "url",
        "CLAUDE_CONFIG_DIR": "home/claude",
    }

    assert real.as_a_person(env) == {
        "PATH": "bin",
        "HOME": "home",
        "ALPHALATTICE_DATA_ROOT": "run/data",
        "CLAUDE_CONFIG_DIR": "home/claude",
    }


def test_the_persons_folders_image_names_each_added_removed_and_changed_file(tmp_path, monkeypatch):
    """requirement: the image of the person's folders before and after names every file,
    directory and link the run added, removed or changed, beside them in the person's home too,
    and is clean when none moved."""
    home = tmp_path / "home"
    root = home / ".alphalattice"
    root.mkdir(parents=True)
    (home / ".claude.json").write_text("{}", encoding="utf-8")
    (root / "kept.json").write_text("same", encoding="utf-8")
    (root / "gone.json").write_text("old", encoding="utf-8")
    links = {"moved": "a"}  # stand-ins: directories the image is told are links, by target
    monkeypatch.setattr(Path, "is_junction", lambda path: path.name in links)
    monkeypatch.setattr(real.os, "readlink", lambda path: links[Path(path).name])
    (root / "moved").mkdir()
    (root / "moved" / "beyond.json").write_text("the target's", encoding="utf-8")
    before = real.image([root, tmp_path / "absent"], bytes.hex)
    assert not any(Path(p).name == "beyond.json" for p in before)  # a link is never entered
    assert real.image_changes(before, real.image([root], bytes.hex)) == {
        "added": [],
        "removed": [],
        "changed": [],
    }
    (root / "gone.json").unlink()
    (root / "kept.json").write_text("changed!", encoding="utf-8")
    (root / "new.json").write_text("new", encoding="utf-8")
    (home / "selfcheck.json").write_text("{}", encoding="utf-8")
    (home / ".claude.json.backup").write_text("{}", encoding="utf-8")
    (root / "empty").mkdir()
    (root / "planted").mkdir()
    links |= {"moved": "b", "planted": "a"}

    changes = real.image_changes(before, real.image([root], bytes.hex))

    assert {k: [Path(p).name for p in v] for k, v in changes.items()} == {
        "added": ["empty", "new.json", "planted", "selfcheck.json"],
        "removed": ["gone.json"],
        "changed": ["kept.json", "moved"],
    }


def test_a_write_while_no_day_ran_is_named_with_its_hour_and_is_not_the_runs(tmp_path):
    """requirement: of the files changed in the person's folders, one last written outside every
    step the run made is another process's; one written while a step ran, or while the driver of a
    step was lost, a removed one, and all of a run that kept no spans stay the run's."""
    at = 4_000_000_000.0  # past any time these files are made at
    for name, hour in (("in-a-day", 50), ("between", 5_000), ("driver-lost", 9_500)):
        (tmp_path / name).write_text("x", encoding="utf-8")
        os.utime(tmp_path / name, (at + hour, at + hour))
    changes = {
        "added": [str(tmp_path / "between"), str(tmp_path / "in-a-day")],
        "changed": [str(tmp_path / "driver-lost"), str(tmp_path / "gone-since")],
        "removed": [str(tmp_path / "gone")],
    }
    spans = [[at, at + 100], [at + 9_000, None], [at + 10_000, at + 10_100]]

    named = real.written_between(changes, spans)

    hour = datetime.fromtimestamp(at + 5_000).astimezone().isoformat(timespec="minutes")
    assert named == {str(tmp_path / "between"): hour}
    assert real.written_between(changes, []) == {}


FOLDER, FILE = ["directory"], [3, 1]


@pytest.mark.proves("evaluation.a_folder_put_back_holds_what_its_copy_does")
def test_what_differs_goes_from_the_deepest_up_and_comes_back_from_the_top_down():
    wanted = {"deep": FOLDER, "deep/one": FILE, "same": FILE, "two": FILE}
    now = {"grown": FOLDER, "grown/more": FOLDER, "grown/more/new": FILE, "same": FILE}

    lost, given = real.made_same(wanted, now | {"two": [3, 2]})

    assert lost == ["two", "grown/more/new", "grown/more", "grown"]
    assert given == ["deep", "deep/one", "two"]


@pytest.mark.proves("evaluation.a_folder_put_back_holds_what_its_copy_does")
def test_an_entry_of_another_kind_or_a_link_to_elsewhere_goes_and_comes_back():
    wanted = {"deep": FOLDER, "models": ["link", "kept"]}
    now = {"deep": FILE, "models": ["link", "elsewhere"]}

    assert real.made_same(wanted, now) == (["models", "deep"], ["deep", "models"])
    assert real.made_same(wanted, wanted) == ([], [])


@pytest.mark.proves("evaluation.a_folder_put_back_holds_what_its_copy_does")
def test_a_byte_changed_under_the_same_size_and_time_is_found(tmp_path, monkeypatch):
    monkeypatch.setattr(real, "HASHED_BYTES", 1)  # a file past it is compared by its bytes
    places = [tmp_path / name for name in ("place", "copy")]

    def write(place, words):
        (place / "two.txt").write_text(words, encoding="utf-8")
        os.utime(place / "two.txt", ns=(10**18, 10**18))

    for place in places:
        place.mkdir()
        write(place, "two")
    assert real.unlike(*places, bytes.hex) == []  # what a comparison may have remembered
    write(places[0], "twO")

    assert real.unlike(*places, bytes.hex) == ["two.txt"]


def _command(text: str) -> dict:
    return {"message": {"content": [{"type": "tool_use", "input": {"command": text}}]}}


def test_the_third_launch_of_one_road_checkpoint_is_a_repeat_counted_by_road_and_point(tmp_path):
    """requirement: the third launch of one road at one checkpoint in the turn's own commands is
    a repeat, two roads at one checkpoint count apart, and a line still being written waits."""
    first = _command("alphalattice road run --road-id first --road-checkpoint 1")
    second = _command("alphalattice road run --road-id second --road-checkpoint 1")
    text = {"type": "system", "message": "denied"}

    assert real.repeated([first, text, first, second, second], stop_after=3) is None
    assert real.repeated([first, second, first, first], 3) == "road first checkpoint 1"
    stream = tmp_path / "turn-1-stdout.jsonl"
    assert real.rows(stream) == []
    stream.write_text(json.dumps(first) + "\n" + '{"message": {"con', encoding="utf-8")
    assert real.rows(stream) == [first]


def test_a_later_day_names_the_session_after_the_day_before_and_waits_within_its_step(tmp_path):
    """requirement: the first day names today, or a dated leg's settled session, a later day the
    market session after the day before it ran, each turn the day it asks about in the person's
    words, and a day's step bound holds each turn's bound and one market wait."""
    days = [{"day": "first-day", "turns": ["a", "b"]}, {"day": "next-day", "turns": ["c"]}]
    (tmp_path / "first-day").mkdir()
    (tmp_path / "first-day" / "session.json").write_text('{"date": "2026-12-11"}', "utf-8")
    after = {date(2026, 12, 11): date(2026, 12, 14)}.__getitem__

    assert real.day_date(tmp_path, days, "first-day", date(2026, 12, 11), after) == date(
        2026, 12, 11
    )
    assert real.day_date(tmp_path, days, "next-day", date(2026, 12, 12), after) == date(
        2026, 12, 14
    )
    assert real.as_of({"as_of": "2026-12-08"}) == date(2026, 12, 8)  # a leg started with --date
    assert real.as_of({"as_of": None}) is None  # an undated leg asks as of today
    same = {"first": "今天", "later": "今天", "dated": "{date}这个交易日"}
    said = {"day": same | {"later": "今天{date}"}, "same_day": same}
    asked = [
        {"day": "first-day", "turns": ["给我{day}的持仓", "好"]},
        {"day": "next-day", "turns": ["{day}呢", "继续{same_day}"]},
    ]
    words = {"day_words": said, "days": asked}
    assert real.turn_words(words, "first-day", "2026-12-11", dated=False) == [
        "给我今天的持仓",
        "好",
    ]
    assert real.turn_words(words, "next-day", "2026-12-14", dated=False) == [
        "今天2026-12-14呢",
        "继续今天",
    ]
    assert (
        real.turn_words(words, "first-day", "2026-12-08", dated=True)[0]
        == "给我2026-12-08这个交易日的持仓"
    )
    assert real.turn_words(words, "next-day", "2026-12-09", dated=True) == [
        "2026-12-09这个交易日呢",
        "继续2026-12-09这个交易日",
    ]
    settings = {"turn_bound_seconds": 10, "market_wait_bound_seconds": 100, "days": days}
    assert real.step_bounds(settings) == {
        "folder": 3600,
        "close": 3600,
        "first-day": 120,
        "next-day": 110,
    }


def test_the_market_wait_ends_at_the_time_the_product_named():
    """requirement: a turn whose product reply refuses with research_update.target_not_completed
    yields the information_available_at the product named; a turn without one yields none."""
    refusal = json.dumps(
        {
            "status": "REFUSED",
            "failure_code": "research_update.target_not_completed",
            "information_available_at": "2026-12-08T23:00:00Z",
        }
    )
    part = {"type": "tool_result", "content": refusal}
    row = {"type": "user", "message": {"content": [part]}}

    denied = {"type": "system", "subtype": "permission_denied", "message": "denied"}
    assert real.market_available_at([denied, row]) == datetime(2026, 12, 8, 23, tzinfo=UTC)
    part["content"] = '{"status": "OK"}'
    assert real.market_available_at([row]) is None


def test_a_days_report_inputs_hold_its_tasks_and_words(tmp_path):
    """requirement: a day's report inputs hold each Host Task its workspace started in the day,
    an earlier start of a restarted one given no seconds, and its words one file per turn."""
    execution = tmp_path / "folder" / "my-research" / "runtime" / "execution"
    execution.mkdir(parents=True)
    tasks = [
        {"task_id": "a", "task_kind": "prepare", "started_at": "2026-12-08T17:00:00.000000Z"},
        {"task_id": "a", "task_kind": "prepare", "started_at": "2026-12-08T17:00:30.000000Z"},
        {"task_id": "b", "task_kind": "update", "started_at": "2026-12-08T17:05:00.000000Z"},
        {"task_id": "c", "task_kind": "old", "started_at": "2026-12-07T17:00:00.000000Z"},
    ]
    (execution / "tasks.jsonl").write_text("\n".join(map(json.dumps, tasks)), encoding="utf-8")
    released = {"task_id": "a", "at": "2026-12-08T17:01:00.000000Z"}
    (execution / "memory.jsonl").write_text(json.dumps(released), encoding="utf-8")
    stage = tmp_path / "stage"
    stage.mkdir()
    began = datetime(2026, 12, 8, 16, 59, tzinfo=UTC)

    audit = {"roots": {"data": {"bytes": 1, "files": 1}}}  # the native leg's, read after its turns
    folder, samples = tmp_path / "folder", tmp_path / "s"

    def read_log(path: Path):
        pytest.fail(f"No product log is kept at {path}")

    files = real.day_files(
        stage, folder, tmp_path, ["hello", "yes"], began, samples, read_log, audit
    )

    lines = files["tasks"].read_text(encoding="utf-8").splitlines()
    assert [line.split("\t")[2] for line in lines] == ["prepare", "prepare", "update"]
    # its Host restarted: the earlier start ends where it began, the last at the release
    assert [line.split("\t")[1] for line in lines[:2]] == [
        "2026-12-08T17:00:00.000000Z",
        "2026-12-08T17:01:00.000000Z",
    ]
    assert sorted(p.name for p in files["words"].iterdir()) == ["1.txt", "2.txt"]
    assert files["storage"] is audit  # the report carries it as given


@pytest.mark.parametrize(
    ("verdict_seq", "deadline", "floor_review", "closed"),
    [
        pytest.param(1, "17:20", "review", True, id="verdict-before-request"),
        pytest.param(3, "17:20", "review", False, id="verdict-during-export"),
        pytest.param(1, "17:20", "other", False, id="different-floor-review"),
        pytest.param(None, "17:00", "review", True, id="timed-close-before-request"),
        pytest.param(None, "17:20", "review", False, id="floor-open"),
    ],
)
@pytest.mark.parametrize("home", ["the-log", "an-earlier-releases-folder"])
def test_delivery_proof_reads_a_closed_floor_and_text_backed_operations(
    tmp_path, home, verdict_seq, deadline, floor_review, closed
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    goal = str(UUID(int=1))
    (workspace / "research-workspace.json").write_text(
        json.dumps({"workspace_id": "research", "data_root": str(tmp_path / "data")})
    )
    selector = dict(
        update_task_id="dated", update_publication_hash="positions", position_basis="held"
    )
    opened = json.dumps(
        {
            "committee_open": {
                "selector": selector,
                "review": {"review_publication_hash": floor_review},
                "closes_at": f"2026-12-08T{deadline}:00Z",
            }
        }
    )
    if home != "the-log":
        floor = workspace / "artifacts" / "product-host" / "goals" / "attribution" / goal
        floor.mkdir(parents=True)
        (floor / "00000000.json").write_text(opened)
    log = tmp_path / "data" / "machine" / "log.sqlite"
    log.parent.mkdir(parents=True)
    requested = datetime(2026, 12, 8, 17, 1, tzinfo=UTC)
    stamp = int(requested.timestamp() * 1e6)
    export = "EXPERIMENT_DELIVERY_EXPORT"
    log.touch()

    def text_backed(operation, **fields):
        index = dict(operation=operation, observation={"in_text": True})
        text = dict(attributes=dict(operation=operation, **fields), text=None)
        return json.dumps(index), json.dumps(text)

    request = text_backed(export, observation={"observed_at": requested.isoformat()})
    delivery = text_backed(
        export,
        status="RESEARCH_DELIVERY_EXPORTED",
        subject=dict(
            selector, goal_id=goal, review_publication_hash="review", export_hash="export"
        ),
    )
    daily = text_backed("GOAL_SUBMIT", status="COMPLETE", subject={"goal_id": goal})
    verdict = json.dumps(
        {
            "producer_id": "alphalattice-committee",
            "subject": {
                "authorship_basis": "HOST_ACCEPTED",
                "input_channel": "PRODUCT_COMMITTEE",
                "message_kind": "verdict",
                "goal_id": goal,
                "reference": "dated",
            },
        }
    )

    def execute(sql, _params):
        if "goal.entry_recorded" in sql:
            assert home == "the-log"
            return [(opened,)]
        rows = [
            (stamp + 4, "research", None, "product.operation", *delivery, 4, 2, *request),
            (stamp + 5, "research", None, "product.operation", *daily, 5, None, None, None),
        ]
        if "req.seq" not in sql:
            return [row[:6] for row in rows]
        if verdict_seq is not None:
            rows.insert(
                0,
                (
                    stamp + verdict_seq,
                    "research",
                    None,
                    "agent.activity",
                    verdict,
                    None,
                    verdict_seq,
                    None,
                    None,
                    None,
                ),
            )
        return rows

    rows = real.journey_records(
        tmp_path,
        [workspace],
        requested,
        datetime(2026, 12, 8, 17, 2, tzinfo=UTC),
        lambda _: nullcontext(SimpleNamespace(execute=execute)),
        tmp_path,
    )

    delivery, daily = rows
    assert delivery["status"] == "RESEARCH_DELIVERY_EXPORTED"
    assert delivery["subject"].get("review_publication_hash") == "review"
    assert delivery["closed_committee"] is closed
    assert (daily["status"], daily["subject"]) == ("COMPLETE", {"goal_id": goal})


_PUBLISHED = {
    "state": "REVIEW_PUBLISHED",
    "review_publication_hash": "review",
    "subject": {"update_task_id": "dated", "update_publication_hash": "positions"},
}
_RUN_ROOT = "journey/leg/data-root"


@pytest.mark.parametrize(
    ("data_root", "road", "task_published", "missing", "external"),
    [
        ("journey/alphalattice-release/alphalattice-data", _PUBLISHED, True, None, False),
        (_RUN_ROOT, _PUBLISHED, True, None, False),
        (_RUN_ROOT, None, True, "review published outside a road", False),
        (_RUN_ROOT, {}, False, "dated Evidence and CRO review published", False),
        (_RUN_ROOT, {**_PUBLISHED, "subject": {"update_task_id": "dated"}}, True,
         "dated Evidence and CRO review published", False),  # a road end that lost a key
        ("../elsewhere/data-root", _PUBLISHED, True, "one journey ledger admitted", False),
        ("leg/data-root", _PUBLISHED, True, None, True),
        ("../../run/data-root", _PUBLISHED, True, "one journey ledger admitted", True),
    ],
    ids=["folder-root", "run-root", "outside-a-road", "no-publication", "key-lost", "outside-run",
         "split-folder", "split-folder-refuses-report-root"],
)  # fmt: skip
def test_a_day_reads_its_published_review_from_the_one_ledger_its_run_holds(
    tmp_path, data_root, road, task_published, missing, external
):
    """requirement: a day credits only a road's published review, from the one log its run holds."""
    run, began = tmp_path / "run", datetime(2026, 12, 8, 17, tzinfo=UTC)
    journey = tmp_path / "fresh_exports" / "journey" if external else run / "journey"
    ledger_root = journey if external else run
    workspace = journey / "alphalattice-release" / "my-research"
    (workspace / "runtime" / "execution").mkdir(parents=True)
    (workspace / "runtime" / "execution" / "tasks.jsonl").touch()
    data = (ledger_root / data_root).resolve()
    (data / "machine").mkdir(parents=True)
    (data / "machine" / "log.sqlite").touch()
    manifest = {"workspace_id": "research", "data_root": str(data)}
    (workspace / "research-workspace.json").write_text(json.dumps(manifest))
    (stage := run / "real-use" / "next-day").mkdir(parents=True)
    goal = {"goal_id": str(UUID(int=1))}
    task = dict(
        task_class="chief_risk_officer.portfolio_review",
        task_lifecycle="SUCCEEDED",
        last_verified_result_ref="semantic://chief-risk-officer/cro_review_publication/review",
    )
    events = [("task.transition", task, None)] if task_published else []
    if road is not None:
        events = [
            ("road.approved", goal, None),
            *events,
            ("road.ended", {}, json.dumps({"publication": road} if road else {})),
            ("product.operation", dict(operation="ROAD_RUN", status="ENDED", subject=goal), None),
        ]
    events.append(
        ("product.operation", dict(operation="GOAL_SUBMIT", status="COMPLETE", subject=goal), None)
    )
    stamp, read = int(began.timestamp() * 1e6), []
    rows = [
        (stamp + seq, "research", "road", kind, json.dumps(attrs), text, seq, None, None, None)
        for seq, (kind, attrs, text) in enumerate(events, 1)
    ]

    def read_log(root):
        read.append(root)
        return nullcontext(SimpleNamespace(execute=lambda _sql, _params: rows))

    files = real.day_files(
        stage, workspace.parent, ledger_root, None, began, stage / "s.jsonl", read_log
    )
    reading = report.journey_completion(files["records"], stamp / 1e6, stamp / 1e6 + 60, daily=True)

    assert files["tasks"] == stage / real.TASKS
    end = (stamp + len(events)) / 1e6
    assert reading == (
        (missing, None, None) if missing else (None, end, ("dated", "positions", "review"))
    )
    assert read == ([] if data_root.startswith("..") else [data])


def test_an_agents_home_is_its_own_and_its_sign_in_the_persons(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "person")
    home = tmp_path / "leg/home"
    env = real.own_home({real.LOCAL_DATA: str(home / "AppData/Local"), "KEPT": "yes"})
    assert (env["HOME"], env["KEPT"], home.is_dir()) == (str(home), "yes", True)
    assert env["CLAUDE_CONFIG_DIR"] == str(tmp_path / "person/.claude")
    if os.name == "nt":
        assert env["USERPROFILE"] == env["HOMEDRIVE"] + env["HOMEPATH"] == str(home)
    assert real.own_home(env | {"CLAUDE_CONFIG_DIR": "named"})["CLAUDE_CONFIG_DIR"] == "named"


def test_an_examinees_scratch_is_in_its_own_local_data_and_never_in_the_exams_run(tmp_path):
    local, run = tmp_path / "leg/local", str(tmp_path / "run/child-temp")
    given = {real.LOCAL_DATA: str(local), "KEPT": "yes", "TEMP": run, "TMP": run, "TMPDIR": run}
    env = real.own_scratch(given)
    assert {env[name] for name in ("TEMP", "TMP", "TMPDIR")} == {str(local / "Temp")}
    assert (local / "Temp").is_dir() and env["KEPT"] == "yes"


def test_an_examinee_is_fenced_and_remembers_in_a_home_of_its_own(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "person")
    given = real.guards(None, {"HOME": str(tmp_path / "leg/home")})
    persons = (tmp_path / "person/.claude").as_posix()
    assert f"Write({persons}/**)" in given["permissions"]["deny"]
    assert given["hooks"] == real.claude_hooks()
    kept = given["autoMemoryDirectory"]
    assert kept == str(tmp_path / "leg/home/memory") and Path(kept).is_dir()
    assert given["permissions"]["additionalDirectories"] == [kept]
    for home in ({}, {"HOME": str(tmp_path / "person")}):  # what is the person's is not named
        assert "autoMemoryDirectory" not in real.guards(None, home)


def test_the_agents_flags_deny_writes_into_its_own_home_and_load_the_candidate_plugin(tmp_path):
    """requirement: the agent CLI loads only project and local settings and the candidate plugin,
    with its server named by a file, and is denied writes into its own home and its plugin and
    config commands."""
    home = tmp_path / "home" / ".claude"
    journey = tmp_path / "journey"
    manifest = journey / "plugin-candidate/.claude-plugin/plugin.json"
    manifest.parent.mkdir(parents=True)
    server = {"command": "uv", "args": ["-c", "x" * 32_000]}  # as long as Windows takes
    manifest.write_text(json.dumps({"mcpServers": {"alphalattice": server}}))
    flags = real.claude_flags(journey, home)

    assert flags[:4] == [
        "--setting-sources",
        "project,local",
        "--plugin-dir",
        str(tmp_path / "journey" / "plugin-candidate"),
    ]
    assert json.loads(flags[5])["hooks"] == real.claude_hooks()
    deny = json.loads(flags[5])["permissions"]["deny"]
    assert f"Write({home.as_posix()}/**)" in deny and "Bash(claude config:*)" in deny
    declared = json.loads(Path(flags[flags.index("--mcp-config") + 1]).read_bytes())
    assert declared == {"mcpServers": {real.CLAUDE_MCP_SERVER: server}}
    assert sum(map(len, flags)) < 2_000
    default = json.loads(real.claude_flags(journey, None)[5])["permissions"]["deny"]
    assert f"Write({(Path.home() / '.claude').as_posix()}/**)" in default
    research = real.claude_flags(journey, home, research=True)
    restricted = json.loads(research[5])
    assert restricted["disableAllHooks"]
    assert {"WebFetch", "WebSearch", "PowerShell", "Bash", "Agent"} <= set(
        restricted["permissions"]["deny"]
    )
    assert research[research.index("--tools") + 1] == "Read,Grep,Glob"
    assert research[research.index("--mcp-config") + 1] == flags[flags.index("--mcp-config") + 1]


def test_the_confined_roots_are_the_isolation_owners_and_a_sample_counts_the_journey():
    """requirement: the roots a real use confines are the isolation owner's, and a load sample
    counts only the processes that name the journey."""
    memory = SimpleNamespace(used=2 * 2**30, percent=12.5)
    mine = {
        "exe": "V:/j/tools/python.exe",
        "cmdline": [],
        "memory_info": SimpleNamespace(rss=2**21),
    }
    other = {"exe": "C:/other.exe", "cmdline": [], "memory_info": SimpleNamespace(rss=2**30)}

    row = real.sample_row(Path("V:/j"), [mine, other, {"exe": None}], 25.0, memory, 8)

    assert (real.ROOTS, real.LOCAL_DATA) == (isolation.ROOTS, isolation.LOCAL_DATA)
    assert {k: row[k] for k in ("cpu", "idle_processors", "procs", "sum_rss_mb")} == {
        "cpu": 25.0,
        "idle_processors": 6.0,
        "procs": 1,
        "sum_rss_mb": 2,
    }
    # The grant is the journey's Host's own affinity, never the sampler's: none while no Host
    # runs, the Host's where it states one, all of the machine's where its platform states none.
    assert (row["processors"], row["granted_processors"]) == (8, None)
    host = {
        "exe": "V:/j/tools/python.exe",
        "cmdline": ["-m", next(iter(real.HOST_MARKS - {"serve"}))],
        "pid": 40,
        "create_time": 180.0,
        "memory_info": SimpleNamespace(rss=2**21, private=2**22),
    }
    child = {
        "pid": 41,
        "ppid": 40,
        "create_time": 181.0,
        "memory_info": SimpleNamespace(rss=2**20, private=2**21),
    }
    older = child | {"pid": 39, "create_time": 179.0}  # its parent PID has since been reused
    wide = {**mine, "cpu_affinity": list(range(8))}  # another journey process, not the Host
    pinned = real.sample_row(
        Path("V:/j"), [wide, older, host | {"cpu_affinity": [0, 1, 2, 3]}, child], 25.0, memory, 8
    )
    assert (pinned["processors"], pinned["granted_processors"]) == (8, 4)
    assert pinned["host_instances"] == [(40, 180.0)]
    assert [(p["pid"], p["rss"], p["private"]) for p in pinned["host_processes"]] == [
        (40, 2**21, 2**22),
        (41, 2**20, 2**21),
    ]
    assert row["host_instances"] == []
    assert real.sample_row(Path("V:/j"), [host], 25.0, memory, 8)["granted_processors"] == 8
