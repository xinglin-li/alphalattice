"""A real use as a person makes it: its scenario, its new folder, its confinement, what counts
as a repeat, and the image of the person's own AlphaLattice folders.

The native leg's real-use steps run it turn by turn, observe it with these decisions, and end with
each day's report (`devtools.evaluation.real_use_report`). Nothing here starts or watches a
process.
"""

from __future__ import annotations

import filecmp
import json
import os
import re
import shutil
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import Executor
from contextlib import AbstractContextManager
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path
from typing import Any
from uuid import UUID

import yaml

from devtools.evaluation.address_fence import claude_hooks
from devtools.evaluation.host_resource import host_tree_members
from devtools.evaluation.real_use_report import task_lines as task_lines
from devtools.evaluation.real_use_report import write_files
from devtools.evaluation.receipts import write as write_receipt
from devtools.evaluation.request_replay import RAW_BODIES, CaptureError, configure_capture

ROOTS = (
    "ALPHALATTICE_DATA_ROOT",
    "ALPHALATTICE_BACKUP_ROOT",
    "ALPHALATTICE_CACHE_ROOT",
    "ALPHALATTICE_MODEL_STORE",
)
LOCAL_DATA = "LOCALAPPDATA" if os.name == "nt" else "XDG_DATA_HOME"

SCENARIO = Path(__file__).resolve().parents[3] / "config" / "agent-eval" / "real-use.yaml"
HASHED_BYTES = 64 * 2**20
"""A person-folder file up to this size is imaged by its content; a larger one by size and time."""
ROAD = re.compile(r"\broad run\b")
ROAD_ID = re.compile(r"--road-id[ =](\S+)")
CHECKPOINT = re.compile(r"--road-checkpoint[ =](\d+)")
NOT_COMPLETED = "research_update.target_not_completed"
AVAILABLE_AT = re.compile(r'"information_available_at":\s*"([^"]+)"')
CLAUDE_MCP_SERVER = "plugin_alphalattice_alphalattice"


def scenario(name: str, path: Path = SCENARIO) -> dict[str, Any]:
    """The scenario's settings and its days; a name it does not hold, or a report turn outside
    its day, is refused by name."""
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    days = document["scenarios"].get(name)
    if not days:
        raise ValueError(
            f"real_use.scenario_unknown: {name}; one of {sorted(document['scenarios'])}"
        )
    for day in days:
        if not 1 <= day["report_turn"] <= len(day["turns"]):
            raise ValueError(f"real_use.report_turn_invalid: {name} {day['day']}")
    return {k: v for k, v in document.items() if k != "scenarios"} | {"days": days}


ONE_MORE_DAY = re.compile(r"next-day-(\d{4}-\d{2}-\d{2})")
"""A day a finished real use goes on with (`forward_days`): its step holds its date."""


def with_day(settings: dict[str, Any], step: str) -> dict[str, Any]:
    """The scenario with one more day, `step`, in the words of its own `next-day` and on the
    scenarios' one model; as it is when `step` is one of its days."""
    if not ONE_MORE_DAY.fullmatch(step) or any(d["day"] == step for d in settings["days"]):
        return settings
    script = next((d for d in settings["days"] if d["day"] == "next-day"), None)
    if script is None:
        raise ValueError("real_use.next_day_unscripted: the run's scenario has no next-day")
    kept = {name: value for name, value in script.items() if name != "model"}
    return settings | {"days": [*settings["days"], kept | {"day": step}]}


ALLOCATION = re.compile(r"\d{6}-[\w.-]+-([0-9a-f]{8})")  # a run allocation's folder; its id last


def export_name(kind: str, owner: Path) -> str:
    """An attempt's export, by its run allocation's id and its leg's place in it, so no two
    attempts share one; a run outside an allocation has none."""
    owner = owner.absolute()
    for folder in (owner, *owner.parents):
        if found := ALLOCATION.fullmatch(folder.name):
            return "-".join((kind, found[1], *owner.relative_to(folder).parts))
    raise ValueError(f"fresh_folder.run_unallocated: {owner}; allocate it with tools/run_dir.py")


def require_outside_repository(folder: Path) -> None:
    """Refuse a folder whose own or enclosing checkout can supply project instructions."""
    folder = folder.resolve()
    if any(os.path.lexists(parent / ".git") for parent in (folder, *folder.parents)):
        raise ValueError("fresh_folder.output_inside_repository")


WINDOWS = os.name == "nt"
"""A Codex Daily here starts its Host through serve_workspace, which a release folder answers."""
WHEEL_STEP_SECONDS = 3600


def at_daily(leg: dict[str, Any], run: Path) -> dict[str, Any]:
    """A default leg where its Daily would start: on Windows a Codex Daily runs in the journey's
    release folder, since the source export's editable install lies inside the opened folder,
    which the held start refuses as it would a person's. Such a leg stops there by name, its
    first use kept; any other leg goes on unchanged."""
    if leg["host"] != "codex" or not WINDOWS:
        return leg
    reason = (
        "native_leg.release_folder_required: a Codex Daily on Windows runs in a release folder, "
        "as a person's does; run its journey: python -m scripts.agent_eval.runners.native_leg "
        "start --run <new run> --host codex --real-use <scenario> (--wheel names a candidate; "
        "without it the candidate is built from --source)"
    )
    evidence = [str(run / "first_use.log")]
    return leg | dict(state="STOPPED", stop=dict(step="daily", reason=reason, evidence=evidence))


def wheel(run: Path, plan: Mapping[str, Any]) -> Path:
    """A real use's candidate wheel: the one its start named, else built in its snapshot."""
    named = plan.get("wheel")
    return Path(named) if named else candidate_wheel(run, run / "release-source", None)


def candidate_wheel(run: Path, snapshot: Path, named: str | None) -> Path:
    """The candidate wheel a person's release folder is made from: the one the leg named, else
    one built in the leg's own public snapshot as a release builds it: its locked sync, the
    product web UI, then the release build owner (scripts/release/wheel_build.py: --no-sources,
    the embedded-lock check, its sidecars). A step that fails or does not finish is refused by
    name with the log that holds it."""
    if named:
        return Path(named)
    import subprocess  # lazy: the folder step alone

    from alphalattice.capabilities.domain_contracts import spawn  # lazy: as subprocess

    out, log, env = run / "wheel", run / "wheel.log", dict(os.environ)  # the step's own roots
    python = str(snapshot / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
    steps = (
        ["uv", "sync", "--locked", "--all-extras"],
        [python, "scripts/build_local_web_ui.py", "--product"],
        [python, "-m", "scripts.release.wheel_build", "--out", str(out)],
    )
    with log.open("a", encoding="utf-8") as stream:
        for argv in steps:
            name = " ".join(Path(part).name for part in argv[:3])
            print(f"candidate wheel: {name}", file=stream, flush=True)
            try:
                code = spawn.run(
                    argv, cwd=snapshot, env=env, stdout=stream, stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL, timeout=WHEEL_STEP_SECONDS, check=False,
                ).returncode  # fmt: skip
            except (OSError, subprocess.SubprocessError) as error:
                print(f"{type(error).__name__}: {error}", file=stream, flush=True)
                code = None
            if code != 0:
                ended = "did not finish" if code is None else f"exited {code}"
                raise ValueError(f"real_use.wheel_unbuilt: {name} {ended}; see {log}")
    wheels = [path for path in out.iterdir() if path.suffix == ".whl"] if out.is_dir() else []
    if len(wheels) != 1:
        raise ValueError(f"real_use.wheel_unbuilt: {len(wheels)} wheels in {out}; see {log}")
    return wheels[0]


def journey_folder(
    run: Path, plan: Mapping[str, Any], export_path: Callable[[str, Path], Path]
) -> Path:
    """Find the recorded person folder and prove it still belongs to this allocation."""
    if "journey" not in plan:
        return run / "journey"  # older records can still be read and stopped
    target = Path(plan["journey"])
    if target != export_path("journey", run) or target.resolve() != target:
        raise ValueError("native_leg.journey_not_owned: name the original person folder")
    return target


def record_journey(
    run: Path, plan: dict[str, Any], export_path: Callable[[str, Path], Path]
) -> Path:
    """Bind a new person folder before the runner creates it or starts a turn."""
    if "journey" not in plan:
        old = run / "journey"
        if old.exists():
            require_outside_repository(old)
            raise ValueError("native_leg.journey_not_owned: start a new real-use allocation")
        plan["journey"] = str(export_path("journey", run))
    target = journey_folder(run, plan, export_path)
    require_outside_repository(target)
    return target


def release_folder(journey: Path, requested: Path | None = None) -> Path:
    """Validate the working directory when admitting a person's agent turn."""
    folder = journey / "alphalattice-release"
    require_outside_repository(folder)
    if folder.resolve() != folder or (requested is not None and requested.resolve() != folder):
        raise ValueError("native_leg.journey_not_owned: name the recorded person folder")
    return folder


def make_folder(
    journey: Path,
    source: Path,
    wheel: Path,
    settings: Mapping[str, Any],
    pin_plugin: Callable[[Path, Path], None] | None = None,
    release_assets: Callable[[Path, Path], None] | None = None,
) -> Path:
    """The person's new folder under `journey`: the release files from `source`, the named wheel
    and its runtime files, and a plugin candidate beside it, as an install caches it outside the
    project; `release_assets` writes the release folder a person downloads. A journey that
    exists, or a release file the source lacks, is refused by name."""
    if journey.exists():
        raise ValueError(f"real_use.journey_exists: {journey}; start a new run")
    folder, plugin = journey / "alphalattice-release", journey / "plugin-candidate"
    _copy_release(source, folder, settings, "release_files")
    _copy_release(source, plugin, settings, "plugin_files")
    for given in (wheel, *(wheel.parent / name for name in settings["runtime_files"])):
        if not given.is_file():
            raise ValueError(f"real_use.wheel_file_missing: {given}; name a built wheel")
        shutil.copy2(given, folder / given.name)
    if pin_plugin is not None:
        pin_plugin(plugin, folder / wheel.name)
    if release_assets is not None:
        release_assets(folder, folder / wheel.name)
    return folder


def _copy_release(source: Path, target: Path, settings: Mapping[str, Any], files: str) -> None:
    """Copy the scenario's `files` of a release, without what is one machine's own."""
    for name in settings[files]:
        given = source / name
        if not given.exists():
            raise ValueError(f"real_use.release_file_missing: {name} at {source}")
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        if given.is_dir():
            shutil.copytree(given, target / name)
        else:
            shutil.copy2(given, target / name)
    for name in settings["local_files"]:
        (target / name).unlink(missing_ok=True)


def follow_wheel(
    journey: Path,
    settings: Mapping[str, Any],
    pin_plugin: Callable[[Path, Path], None],
    sha256: Callable[[bytes], str],
) -> None:
    """Bind the plugin candidate to the one wheel in the person's folder: as it is while it names
    that wheel, else made again from the release the folder was upgraded to, which takes its
    place once it is whole."""
    folder, plugin = journey / "alphalattice-release", journey / "plugin-candidate"
    wheels = [path for path in folder.iterdir() if path.suffix == ".whl"]
    if len(wheels) != 1:
        raise ValueError(f"real_use.wheel_unproved: {folder} holds {len(wheels)} wheels, not one")
    declared = plugin / ".claude-plugin/plugin.json"
    named = declared.read_text(encoding="utf-8") if declared.is_file() else ""
    if sha256(wheels[0].read_bytes()) in named:
        return
    made, old = journey / "plugin-made", journey / "plugin-replaced"
    for left in (made, old):  # an earlier attempt's, stopped part way
        shutil.rmtree(left, ignore_errors=True)
    _copy_release(folder, made, settings, "plugin_files")
    pin_plugin(made, wheels[0])
    if plugin.exists():
        plugin.rename(old)
    made.rename(plugin)
    shutil.rmtree(old, ignore_errors=True)


def person_roots(environ: Mapping[str, str], home: Path, *, nt: bool) -> list[Path]:
    """The person's own AlphaLattice folders, where the product writes with no root set: the
    data and cache folders and the home pointer folder."""
    if nt:
        local = Path(environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        return [local / "AlphaLattice", local / "AlphaLatticeCache", home / ".alphalattice"]
    data = Path(environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    cache = Path(environ.get("XDG_CACHE_HOME") or home / ".cache")
    return [data / "alphalattice", cache / "alphalattice", home / ".alphalattice"]


DEVELOPER = frozenset({"PYTHONPATH", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "UV_OFFLINE"})
SESSION = ("CLAUDE", "CODEX_", "ANTHROPIC_BASE_URL")
PERSONS = frozenset({"CLAUDE_CONFIG_DIR"})
"""The person's own setting among the session's names: where their CLI keeps its home."""


def as_a_person(env: Mapping[str, str]) -> dict[str, str]:
    """The agent's environment as a person's own shell gives it: without the workshop's source
    path, environment and offline switch, and without the launching agent session's variables
    (its session, messaging handle, entry point, subagent model and endpoint), so the agent CLI
    under test starts from its own settings and login, in the home the person's shell names."""
    return {
        k: v
        for k, v in env.items()
        if k in PERSONS or (k not in DEVELOPER and not k.startswith(SESSION))
    }


def own_home(env: Mapping[str, str]) -> dict[str, str]:
    """The environment with the home its local data folder sits in, the leg's own. Codex hands
    the release's MCP boot only the home and PATH, so the Host it starts looks for its launcher
    in the home's .local/bin: the leg's holds none, and its routes name the release's on PATH,
    never a stale one in the person's own home (1215-T1-1). Claude Code is still signed in from
    the person's own configuration, which is named where it reads no home. The home stands from
    the start: where `cd ~` fails, an agent looks for the person's."""
    home = Path(env[LOCAL_DATA]).parents[1]
    home.mkdir(parents=True, exist_ok=True)
    signed_in = env.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    own = {"HOME": str(home), "CLAUDE_CONFIG_DIR": signed_in}
    if os.name == "nt":
        own |= {"USERPROFILE": str(home), "HOMEDRIVE": home.drive}
        own |= {"HOMEPATH": str(home).removeprefix(home.drive)}
    return {**env, **own}


def own_scratch(env: Mapping[str, str]) -> dict[str, str]:
    """The environment with its scratch where a person's is, in the local data folder. An exam's
    run folder names the exam and holds its marks, and an examinee reads the path of its scratch."""
    scratch = Path(env[LOCAL_DATA]) / "Temp"
    scratch.mkdir(parents=True, exist_ok=True)
    return {**env, **dict.fromkeys(("TEMP", "TMP", "TMPDIR"), str(scratch))}


def unconfined(env: Mapping[str, str], journey: Path, persons: Iterable[Path]) -> list[str]:
    """Name each unset root, root outside the journey, or root overlapping the person's data."""
    held = [Path(p).resolve() for p in persons]
    found = []
    for name in (*ROOTS, LOCAL_DATA):
        value = env.get(name, "").strip()
        place = Path(value).resolve() if value else None
        if (
            place is None
            or not place.is_relative_to(journey.resolve())
            or any(place.is_relative_to(p) or p.is_relative_to(place) for p in held)
        ):
            found.append(name)
    return found


def _refuse(error: OSError) -> None:
    raise error


def _linked(path: Path) -> bool:
    """A symlink or a junction: an entry by its target, never followed."""
    return path.is_symlink() or path.is_junction()


def image(roots: Iterable[Path], digest: Callable[[bytes], str] | None) -> dict[str, list[Any]]:
    """Every file under the person's folders: its size, its modification time and, up to
    `HASHED_BYTES`, the caller's change digest of its bytes, where one is given. An unreadable
    folder is raised, never read as empty. A directory and a link (or junction) are entries too,
    a link by its target and never followed. The home holding the `.alphalattice` folder
    (`person_roots`) is listed by entry name too, past the agent CLI's own `.claude*`: an agent
    sharing the person's home can write beside the product's folders, as one did round an install
    failure."""
    found: dict[str, list[Any]] = {}
    for root in roots:
        if root.name == ".alphalattice" and root.parent.is_dir():
            for entry in os.scandir(root.parent):
                if not entry.name.startswith(".claude"):
                    found[entry.path] = ["entry"]
        if _linked(root):  # a linked root is an entry, never entered
            found[str(root)] = ["link", os.readlink(root)]
            continue
        if not root.exists():
            continue
        for place, folders, names in os.walk(root, onerror=_refuse):
            linked = {f for f in folders if _linked(Path(place) / f)}
            folders[:] = [f for f in folders if f not in linked]  # the walk never descends a link
            for name in (*folders, *linked, *names):
                path = Path(place) / name
                if name in linked or _linked(path):
                    found[str(path)] = ["link", os.readlink(path)]
                    continue
                if path.is_dir():
                    found[str(path)] = ["directory"]
                    continue
                stat = path.stat()
                row: list[Any] = [stat.st_size, stat.st_mtime_ns]
                if digest is not None and stat.st_size <= HASHED_BYTES:
                    row.append(digest(path.read_bytes()))
                found[str(path)] = row
    return found


def image_changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, list[str]]:
    """The files the run added, removed or changed in the person's folders; all empty is clean."""
    return {
        "added": sorted(after.keys() - before.keys()),
        "removed": sorted(before.keys() - after.keys()),
        "changed": sorted(k for k in before.keys() & after.keys() if before[k] != after[k]),
    }


def written_between(
    changes: Mapping[str, list[str]],
    spans: Sequence[tuple[float, float | None]],
    *,
    slack: float = 2.0,
) -> dict[str, str]:
    """The added and changed files whose last write falls outside every step of the run, each with
    its hour: another process wrote them while no day ran. A removed file, one that is gone or a
    run that kept no spans tells no hour, and stays the run's. A step whose driver was lost ran
    until the next one began."""
    found: dict[str, str] = {}
    begins = [*(began for began, _ in spans), float("inf")]
    ran = [(began, ended or after) for (began, ended), after in zip(spans, begins[1:], strict=True)]
    written = (*changes["added"], *changes["changed"]) if spans else ()
    for name in filter(os.path.lexists, written):
        stat = os.lstat(name)
        at = max(stat.st_mtime, stat.st_ctime)
        if not any(began - slack <= at <= ended + slack for began, ended in ran):
            found[name] = datetime.fromtimestamp(at).astimezone().isoformat(timespec="minutes")
    return found


def settle_image(
    out: Path,
    roots: Iterable[Path],
    digest: Callable[[bytes], str],
    spans: Sequence[tuple[float, float | None]],
) -> dict[str, list[str]]:
    """What the run changed in the person's folders since the image ``out`` holds from before it,
    and beside it what was written between its steps (written_between), each in its own file."""
    before = json.loads((out / "person-image-before.json").read_bytes())
    changes = image_changes(before, image(roots, digest))
    between = written_between(changes, spans)
    own = {kind: [name for name in names if name not in between] for kind, names in changes.items()}
    write_receipt(out / "person-image-between-days.json", between)
    write_receipt(out / "person-image-changes.json", own)
    return own


def _within(root: Path, digest: Callable[[bytes], str] | None) -> dict[str, list[Any]]:
    return {path[len(str(root)) + 1 :]: row for path, row in image([root], digest).items()}


def made_same(
    wanted: Mapping[str, list[Any]], now: Mapping[str, list[Any]]
) -> tuple[list[str], list[str]]:
    """What a folder must lose and then be given to hold what is wanted, by each entry's size, time
    or kind: what a folder holds goes before it, and a folder comes before what it holds."""
    changed = {name for name in wanted.keys() | now.keys() if wanted.get(name) != now.get(name)}
    return sorted(changed & now.keys(), reverse=True), sorted(changed & wanted.keys())


def make_same(source: Path, target: Path) -> None:
    """Make `target` hold what `source` does. A link is removed and made as the link it is: what
    it points at is never entered, changed or removed."""
    target.mkdir(exist_ok=True)
    wanted, now = _within(source, None), _within(target, None)
    lost, given_back = made_same(wanted, now)
    for name in lost:
        path = target / name
        path.rmdir() if now[name] == ["directory"] else path.unlink()
    for name in given_back:
        given, path = source / name, target / name
        if wanted[name] == ["directory"]:
            path.mkdir()
        elif wanted[name][0] != "link":
            shutil.copy2(given, path)
        elif sys.platform == "win32" and given.is_junction():
            import _winapi  # lazy: Windows alone has junctions

            _winapi.CreateJunction(os.readlink(given).removeprefix("\\\\?\\"), str(path))
        else:
            os.symlink(os.readlink(given), path, target_is_directory=given.is_dir())


def own_copy(source: Path, target: Path, pool: Executor) -> None:
    """Copy a folder of many files, whole or not at all, each a file of its own. A hard link would
    be faster, but making or removing one changes the stamp of the file it shares: a Host that runs
    from that file takes its own code for being written, and stops."""
    part = target.with_name(f"{target.name}-part")
    shutil.rmtree(part, ignore_errors=True)
    files: list[tuple[str, str]] = []
    shutil.copytree(source, part, copy_function=lambda given, made: files.append((given, made)))
    for _made in pool.map(shutil.copy2, *zip(*files, strict=True)):
        pass  # each copy's own error is raised here
    part.rename(target)


def unlike(one: Path, other: Path, digest: Callable[[bytes], str]) -> list[str]:
    """What the two folders do not hold alike, every byte read."""
    here, there = _within(one, digest), _within(other, digest)
    changes = image_changes(here, there)
    large = [n for n, row in here.items() if row[0] != "link" and len(row) == 2 and n in there]
    filecmp.clear_cache()  # it would answer for a file by its size and time
    bytes_differ = [n for n in large if not filecmp.cmp(one / n, other / n, shallow=False)]
    return sorted({*bytes_differ, *(name for names in changes.values() for name in names)})


def put_back(place: Path, kept: Path, digest: Callable[[bytes], str], by_size: Path) -> None:
    """Make `place` hold the kept bytes: by size and time first, then what was changed under the
    same size and time, then read again whole. Only `by_size`, a folder in one of its folders, is
    left to its sizes and times."""
    outer, inner = by_size.parts

    def changed() -> list[Path]:
        parts = {Path(path.name) for path in kept.iterdir()} - {Path(outer)}
        parts |= {Path(outer, path.name) for path in (kept / outer).iterdir()} - {
            Path(outer, inner)
        }
        folders = {part for part in parts if (kept / part).is_dir()}
        alone = [p for p in parts - folders if (place / p).read_bytes() != (kept / p).read_bytes()]
        found = (at / name for at in folders for name in unlike(place / at, kept / at, digest))
        return sorted([*alone, *found])

    make_same(kept, place)
    if spoiled := changed():
        for path in spoiled:
            (place / path).unlink(missing_ok=True)
        make_same(kept, place)
        if left := changed():
            raise ValueError(f"real_use.copy_differs: {place} from {kept}: {left[:5]}")


def repeated(rows: Iterable[Mapping[str, Any]], stop_after: int) -> str | None:
    """The road launch the turn's own commands make `stop_after` times: a road's id and its
    checkpoint together name it, so two roads at one checkpoint count apart. Each command the
    agent sends is in its stream before it runs, so a launch too short for any process sample
    counts, and a held one is seen while it is held."""
    counts: Counter[str] = Counter()
    for row in rows:
        message = row.get("message")
        for part in message.get("content") or [] if isinstance(message, dict) else []:
            given = part.get("input") if isinstance(part, dict) else None
            command = given.get("command") if isinstance(given, dict) else None
            if not isinstance(command, str) or not ROAD.search(command):
                continue
            road, point = ROAD_ID.search(command), CHECKPOINT.search(command)
            key = f"road {road[1] if road else '(unnamed)'}"
            key += f" checkpoint {point[1]}" if point else ""
            counts[key] += 1
            if counts[key] >= stop_after:
                return key
    return None


def day_date(
    out: Path, days: Sequence[Mapping[str, Any]], step: str, first: date, after: Callable
) -> date:
    """The date a day's words name: the first day's is `first` (a dated leg's `as_of`, else today
    in Eastern time); a later day's is the market session after the day before it ran, by the
    product's own calendar (`after`), so the next day's Daily names the next session even when
    the first day ends before midnight. A day the scenario puts later comes `sessions_after`
    sessions after it; a day a finished run goes on with, the one its step names."""
    if named := ONE_MORE_DAY.fullmatch(step):
        return date.fromisoformat(named[1])
    names = [d["day"] for d in days]
    if names.index(step) == 0:
        return first
    previous = out / names[names.index(step) - 1] / "session.json"
    when = date.fromisoformat(json.loads(previous.read_bytes())["date"])
    for _ in range(days[names.index(step)].get("sessions_after", 1)):
        when = after(when)
    return when


def turn_words(settings: Mapping[str, Any], step: str, when: str, *, dated: bool) -> list[str]:
    """A day's turns as the person says them, `{date}` its date and each of the scenario's
    `day_words` (`{day}`, `{same_day}`) the day they ask about: today for an undated leg (a later
    day's as the scenario words it), the settled session by its date for a dated one, so its
    first use and Daily run as of it."""
    names = [d["day"] for d in settings["days"]]
    key = "dated" if dated else ("first" if names.index(step) == 0 else "later")
    words = (settings.get("day_words") or {}).items()
    values = {"date": when} | {name: said[key].format(date=when) for name, said in words}
    return [text.format(**values) for text in settings["days"][names.index(step)]["turns"]]


def leg_date(
    given: str | None,
    days: int,
    probe: Callable[[date, datetime], dict[str, Any]],
    settled: Callable[[datetime], list[str] | None],
    now: datetime | None = None,
) -> str:
    """A native leg's date: with none given, the latest settled first use (`settled`); a given
    one as it is, but a real use with a later day (`days` > 1) is refused unless its first use
    and that day's Daily both stand on closes settled by `now` (`probe`, the preflight's
    `probe_dates`), so its Daily runs at once."""
    now = now or datetime.now(UTC)
    if given is None:
        found = (settled(now) or [None])[0]
        if found is None:
            raise ValueError("real_use.date_unsettled: no settled session; pass --date")
        return found
    if days > 1 and (dates := probe(date.fromisoformat(given), now))["status"] == "RED":
        pair = dates["observed"]["settled"]
        raise ValueError(
            f"real_use.as_of_unsettled: {given}'s Daily ({dates['observed']['daily']}) has not"
            f" settled; pass a date whose next session has, such as {pair[0] if pair else '-'}"
        )
    return given


def plan_words(plan: Mapping[str, Any], step: str, when: str) -> list[str]:
    """`turn_words` for a leg's real-use plan: its scenario, dated when the leg has `as_of` or
    the step is named for its date."""
    settings = with_day(scenario(plan["scenario"]), step)
    dated = as_of(plan) is not None or ONE_MORE_DAY.fullmatch(step) is not None
    return turn_words(settings, step, when, dated=dated)


def as_of(plan: Mapping[str, Any]) -> date | None:
    """A dated leg's settled session, the date its first use is asked for; None when undated."""
    return date.fromisoformat(plan["as_of"]) if plan.get("as_of") else None


def step_bounds(settings: Mapping[str, Any]) -> dict[str, int]:
    """Each real-use step's bound in seconds: a day's is each of its turns' bound plus one
    market wait, so a wait for the time the product names ends inside its step."""
    turn, wait = settings["turn_bound_seconds"], settings["market_wait_bound_seconds"]
    days = {d["day"]: len(d["turns"]) * turn + wait for d in settings["days"]}
    return {"folder": 3600, "close": 3600} | days


def market_available_at(rows: Iterable[Mapping[str, Any]]) -> datetime | None:
    """When the product says the day's market data will be available: the latest
    `information_available_at` in a product reply of this turn that refuses with
    `research_update.target_not_completed`; None when no reply says so."""
    found = None
    for row in rows:
        message = row.get("message")  # a system row's message is text
        content = message.get("content") if isinstance(message, dict) else None
        for part in content if isinstance(content, list) else ():
            text = part.get("content") if isinstance(part, dict) else None
            text = text if isinstance(text, str) else json.dumps(text)
            if part.get("type") == "tool_result" and NOT_COMPLETED in text:
                for value in AVAILABLE_AT.findall(text):
                    at = datetime.fromisoformat(value.replace("Z", "+00:00"))
                    found = max(found, at) if found else at
    return found


def workspaces(folder: Path, depth: int = 4) -> list[Path]:
    """The AlphaLattice workspaces the agent made in the folder: those holding a Task record."""
    found = []
    for place, names, _ in os.walk(folder, onerror=_refuse):
        if len(Path(place).relative_to(folder).parts) >= depth:
            names.clear()
        if (Path(place) / "runtime" / "execution" / "tasks.jsonl").is_file():
            found.append(Path(place))
    return sorted(found)


def journey_data_roots(journey: Path, errors: list[str]) -> set[Path]:
    """Read the release's own default and workspace-declared data roots for teardown."""
    release = journey / "alphalattice-release"
    if release.resolve() != release:
        errors.append(f"{release}: release folder escaped its journey")
        return set()
    roots = {release / "alphalattice-data"}

    def unreadable(error: OSError) -> None:
        if not isinstance(error, FileNotFoundError) or error.filename != str(release):
            errors.append(f"{error.filename}: {type(error).__name__}: {error.strerror}")

    for place, names, files in os.walk(release, onerror=unreadable):
        directory = Path(place)
        names[:] = [name for name in names if not _linked(directory / name)]
        if "research-workspace.json" not in files:
            continue
        manifest = directory / "research-workspace.json"
        try:
            if manifest.resolve() != manifest:
                raise ValueError("workspace manifest is linked")
            recorded = json.loads(manifest.read_bytes()).get("data_root")
            if recorded is None:
                continue
            root = Path(recorded)
            if not root.is_relative_to(journey) or root.resolve() != root:
                raise ValueError(f"data root escaped its journey: {root}")
            roots.add(root)
        except (OSError, ValueError, TypeError, AttributeError) as error:
            errors.append(f"{manifest}: {type(error).__name__}: {error}")
    return roots


def guards(home: Path | str | None, environment: Mapping[str, str]) -> dict[str, Any]:
    """The settings every examinee of Claude Code is given: no writes into the home the person's
    app is signed in from, nor its plugin and config commands; no call with an e-mail address in
    it (`address_fence`); and, in a home of its own, a place there for what it remembers, which it
    may search as it may the folder it works in: the app lets it do so in its usual place."""
    persons = Path.home() / ".claude"
    place = Path(home or persons).as_posix()
    deny = [f"Edit({place}/**)", f"Write({place}/**)", "Edit(~/.claude/**)", "Write(~/.claude/**)"]
    deny += [
        f"{tool}(claude {verb}:*)"
        for tool in ("Bash", "PowerShell")
        for verb in ("plugin", "plugins", "config")
    ]
    given: dict[str, Any] = {"permissions": {"deny": deny}, "hooks": claude_hooks()}
    own = environment.get("HOME")
    if own and Path(own).resolve() != Path.home().resolve():
        kept = Path(own) / "memory"
        kept.mkdir(parents=True, exist_ok=True)
        given["autoMemoryDirectory"] = str(kept)
        given["permissions"]["additionalDirectories"] = [str(kept)]
    return given


def claude_flags(
    journey: Path,
    home: Path | str | None,
    *,
    environment: Mapping[str, str] | None = None,
    research: bool = False,
) -> list[str]:
    """The agent CLI's flags beside its launch: only the project's and local settings load, the
    candidate plugin loads from beside the folder, and only its pinned MCP server is loaded, named
    by a file: its start command alone nearly fills the longest command line Windows takes.
    What it may not do is `guards`'."""
    folder = release_folder(journey)
    configure_capture(dict(environment or {}), journey, admitted=False, person=folder)
    for name in ("settings.json", "settings.local.json"):
        settings = folder / ".claude" / name
        try:
            configured = json.loads(settings.read_text(encoding="utf-8")).get("env", {})
        except FileNotFoundError:
            configured = {}  # this optional settings scope contributes no environment
        except (OSError, ValueError, AttributeError):
            raise CaptureError(f"request_capture.unreadable: {settings}") from None
        if not isinstance(configured, dict):
            raise CaptureError(f"request_capture.unreadable: {settings}")
        if RAW_BODIES in configured:
            raise CaptureError(f"request_capture.person_folder: {folder} from {settings.name}")
    plugin = journey / "plugin-candidate"
    manifest = json.loads((plugin / ".claude-plugin/plugin.json").read_bytes())
    servers = journey / "mcp-servers.json"
    declared = {"mcpServers": {CLAUDE_MCP_SERVER: manifest["mcpServers"]["alphalattice"]}}
    servers.write_text(json.dumps(declared), encoding="utf-8")
    permissions = guards(home, environment or {})
    deny = permissions["permissions"]["deny"]
    restricted = []
    if research:
        deny.extend(("Bash", "PowerShell", "WebFetch", "WebSearch", "Agent"))
        permissions["disableAllHooks"] = True
        restricted = [
            "--tools",
            "Read,Grep,Glob",
            "--permission-mode",
            "dontAsk",
            "--disable-slash-commands",
        ]
    return [
        "--setting-sources",
        "project,local",
        "--plugin-dir",
        str(plugin),
        "--settings",
        json.dumps(permissions),
        "--strict-mcp-config",
        "--mcp-config",
        str(servers),
        *restricted,
    ]


def rows(path: Path) -> list[dict[str, Any]]:
    """A turn's stream, one JSON row per complete line: a line still being written is read on
    the next look, and a stream not yet begun has none."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    return [json.loads(line) for line in text.split("\n")[:-1] if line.strip()]


LogReader = Callable[[Path], AbstractContextManager[Any]]


def _observation_attributes(attrs: str, text: str | None) -> dict[str, Any]:
    record = json.loads(attrs)
    if record.get("observation", {}).get("in_text"):
        return json.loads(text)["attributes"] if text is not None else {}
    return record


def _entries(db: Any, workspace_id: str, workspace: Path, goal: str) -> list[dict[str, Any]]:
    """What was recorded under a goal: on the log, or in the folder of a use an earlier release
    ended."""
    ledger = workspace / "artifacts" / "product-host" / "goals" / "attribution" / goal
    if ledger.is_dir() and (own := ledger.resolve()).is_relative_to(workspace):
        files = (path for path in sorted(ledger.iterdir()) if path.suffix == ".json")
        return [json.loads(p.read_bytes()) for p in files if p.resolve().is_relative_to(own)]
    rows = db.execute(
        "SELECT t.text FROM event e JOIN event_text t USING (seq)"
        " WHERE e.type = 'goal.entry_recorded' AND e.subject_id = ? AND e.workspace_id = ?"
        " AND json_extract(e.attrs, '$.thread') IS NOT NULL ORDER BY e.seq",
        (goal, workspace_id),
    )
    return [json.loads(text) for (text,) in rows]


def _closed_export_floor(
    entries: Callable[[str], Iterable[dict[str, Any]]],
    subject: dict[str, Any],
    requested_at: str,
    verdict_before_request: bool,
) -> bool:
    """Prove that this export selected its own floor and that it was already closed at entry."""
    if not (goal := subject.get("goal_id")) or str(UUID(goal)) != goal:
        return False
    keys = (
        "update_task_id",
        "update_publication_hash",
        "position_basis",
        "review_publication_hash",
    )
    for entry in entries(goal):
        opened = entry.get("committee_open") or {}
        selection = (opened.get("selector") or {}) | (opened.get("review") or {})
        if all(subject.get(key) and subject[key] == selection.get(key) for key in keys):
            break
    else:
        return False

    return verdict_before_request or (
        datetime.fromisoformat(opened["closes_at"]) <= datetime.fromisoformat(requested_at)
    )


REVIEW_RESULT = "/cro_review_publication/"
"""The CRO review Task's result names its publication: `.../cro_review_publication/<hash>`."""


def _journey_ledgers(
    folder: Path, spaces: Iterable[Path], ledger_root: Path
) -> dict[Path, dict[str, list[Path]]]:
    """Find committed logs named by the journey's manifests inside its admitted ledger root."""
    ledgers: dict[Path, dict[str, list[Path]]] = {}
    for space in spaces:
        space = space.resolve()
        manifest = space / "research-workspace.json"
        if (
            not space.is_relative_to(folder)
            or manifest.resolve() != manifest
            or not manifest.is_file()
        ):
            continue
        record = json.loads(manifest.read_bytes())
        if not (workspace := record.get("workspace_id")) or not (root := record.get("data_root")):
            continue
        if not Path(root).is_absolute():
            continue
        data = Path(root).resolve()
        log = data / "machine" / "log.sqlite"
        if data.is_relative_to(ledger_root) and log.resolve() == log and log.is_file():
            ledgers.setdefault(data, {}).setdefault(workspace, []).append(space)
    return ledgers


def product_log(journey: Path, held: Path) -> str:
    """Copy the stopped journey's one log into `held`, a data root of its own, and name its one
    workspace: a read of the copy opens nothing of the journey's."""
    folder = (journey / "alphalattice-release").resolve()
    ledgers = _journey_ledgers(folder, workspaces(folder), journey.resolve())
    if len(ledgers) != 1 or len(next(iter(ledgers.values()))) != 1:
        raise ValueError(f"real_use.log_unproved: {journey} holds no one log of one workspace")
    data, found = next(iter(ledgers.items()))
    (held / "machine").mkdir(parents=True)
    for name in ("log.sqlite", "log.sqlite-wal"):  # the log, and what no checkpoint moved into it
        if (part := data / "machine" / name).is_file():
            shutil.copy2(part, held / "machine" / name)
    return next(iter(found))


def journey_records(
    folder: Path,
    spaces: Iterable[Path],
    start: datetime,
    stop: datetime,
    read_log: LogReader,
    ledger_root: Path,
) -> list[dict[str, Any]] | None:
    """Keep only the committed product transitions used to decide whether the day closed; None
    when the admitted root yields no unique log for the journey."""
    operations = ("ROAD_RUN", "COMMITTEE_OPEN", "EXPERIMENT_DELIVERY_EXPORT", "GOAL_SUBMIT")
    subject_keys = (
        "update_task_id",
        "update_publication_hash",
        "review_publication_hash",
        "export_hash",
        "goal_id",
    )
    folder, ledger_root = folder.resolve(), ledger_root.resolve()
    ledgers = _journey_ledgers(folder, spaces, ledger_root)
    # A day reports one journey. More than one admitted log leaves its identity unproved.
    if len(ledgers) != 1:
        return None
    root, workspaces = next(iter(ledgers.items()))
    ledger = root.relative_to(ledger_root)
    rows = []
    goals: dict[tuple[str, str], str] = {}
    verdicts: dict[tuple[str, str, str], int] = {}
    with read_log(root) as db:
        events = db.execute(
            "SELECT e.occurred_us, e.workspace_id, e.subject_id, e.type, e.attrs, t.text,"
            " e.seq, req.seq, req.attrs, req_text.text"
            " FROM event e LEFT JOIN event_text t ON e.seq = t.seq"
            " LEFT JOIN event req ON req.span_id = e.span_id AND req.phase = 'started'"
            " AND req.type = e.type AND req.workspace_id = e.workspace_id"
            " LEFT JOIN event_text req_text ON req.seq = req_text.seq"
            " WHERE e.occurred_us <= ? AND e.workspace_id IS NOT NULL"
            " AND (e.type = 'road.approved'"
            " OR (e.type = 'agent.activity'"
            " AND json_extract(e.attrs, '$.event_kind') = 'NATIVE_COORDINATION_MESSAGE')"
            " OR (e.occurred_us >= ? AND (e.type = 'road.ended'"
            " OR (e.type = 'task.transition'"
            " AND json_extract(e.attrs, '$.task_class') = 'chief_risk_officer.portfolio_review')"
            " OR (e.type = 'product.operation' AND e.phase = 'completed')))) ORDER BY e.seq",
            (
                round(stop.timestamp() * 1e6),
                round(start.timestamp() * 1e6),
            ),
        )
        for (
            occurred,
            workspace,
            road,
            kind,
            attrs,
            text,
            seq,
            req_seq,
            req_attrs,
            req_text,
        ) in events:
            event = _observation_attributes(attrs, text)
            if workspace not in workspaces:
                continue
            if kind == "road.approved":
                if goal := event.get("goal_id"):
                    goals[workspace, road] = goal
                continue
            operation, status = event.get("operation"), event.get("status")
            subject = event.get("subject") or {}
            if kind == "agent.activity":
                # Commit order distinguishes a filed verdict from one arriving during export.
                if (
                    event.get("producer_id") == "alphalattice-committee"
                    and subject.get("authorship_basis") == "HOST_ACCEPTED"
                    and subject.get("input_channel") == "PRODUCT_COMMITTEE"
                    and subject.get("message_kind") == "verdict"
                    and (goal := subject.get("goal_id"))
                    and (task := subject.get("reference"))
                ):
                    verdicts.setdefault((workspace, goal, task), seq)
                continue
            if kind == "task.transition":
                # The CRO review Task's own publication, whichever submission admitted it.
                result = str(event.get("last_verified_result_ref") or "")
                if event.get("task_lifecycle") != "SUCCEEDED" or REVIEW_RESULT not in result:
                    continue
                operation, status = kind, "REVIEW_PUBLISHED"
                subject = {"review_publication_hash": result.rpartition("/")[2]}
            elif kind == "road.ended":
                answer = json.loads(text or "{}")
                publication = answer.get("publication") or {}
                operation, status = kind, publication.get("state")
                subject = {
                    **(publication.get("subject") or {}),
                    "review_publication_hash": publication.get("review_publication_hash"),
                    "goal_id": goals.get((workspace, road)),
                }
            elif operation not in operations:
                continue
            proof = {}
            if (operation, status) == (
                "EXPERIMENT_DELIVERY_EXPORT",
                "RESEARCH_DELIVERY_EXPORTED",
            ) and req_seq is not None:
                request = _observation_attributes(req_attrs, req_text)
                owners = workspaces.get(workspace, [])
                requested_at = request.get("observation", {}).get("observed_at")
                if requested_at and len(owners) == 1:
                    verdict = verdicts.get(
                        (workspace, subject.get("goal_id"), subject.get("update_task_id"))
                    )
                    proof["closed_committee"] = _closed_export_floor(
                        partial(_entries, db, workspace, owners[0]),
                        subject,
                        requested_at,
                        verdict_before_request=verdict is not None and verdict < req_seq,
                    )
            rows.append(
                {
                    "at": datetime.fromtimestamp(occurred / 1e6, UTC).isoformat(),
                    "workspace": f"{ledger}:{workspace}",
                    "operation": operation,
                    "status": status,
                    "subject": {k: subject[k] for k in subject_keys if subject.get(k)},
                    **proof,
                }
            )
    return sorted(rows, key=lambda row: row["at"])


TASKS = "tasks-evidence.tsv"
"""A day's Task list (`task_lines`), kept beside its report."""


def day_files(
    stage: Path,
    folder: Path,
    ledger_root: Path,
    words: list[str] | None,
    began: datetime,
    samples: Path,
    read_log: LogReader,
    storage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Keep Tasks and words under stage and read transitions from the admitted ledger root."""
    for place in (stage / "words", stage / "report"):
        if place.exists() and place.resolve() != place:
            raise ValueError(f"real_use_report.output_aliased: {place} is a link; remove it")
    ended = datetime.now(UTC)
    stamp = "%Y-%m-%dT%H:%M:%S.%fZ"
    spaces = workspaces(folder)
    lines = task_lines(spaces, began.strftime(stamp), ended.strftime(stamp))
    # An evidence name, which a run's close keeps, so a closed real use's report can be read again.
    write_files(stage, {TASKS: "".join(f"{line}\n" for line in lines)})
    words_path = stage / "words"
    if words is not None:
        write_files(words_path, {f"{number}.txt": text for number, text in enumerate(words, 1)})
    return dict(
        tasks=stage / TASKS,
        samples=samples if samples.is_file() else None,
        words=words_path if words is not None else None,
        storage=storage,
        records=journey_records(folder, spaces, began, ended, read_log, ledger_root),
        daily=stage.name.startswith("next-day"),
    )


HOST_MARKS = frozenset({"alphalattice.control.product_host.composition.web_launcher", "serve"})
"""A Host's own command words: a detached Host runs the web launcher module, an attached one
`alphalattice serve`."""


def process_snapshot(
    processes_api: Any, attrs: list[str]
) -> tuple[list[dict[str, Any]], str | None]:
    """Try one parent census, then let psutil read each parent if the census fails."""
    try:
        parents = processes_api._ppid_map()
    except Exception as census:
        reason = f"parent_census.{type(census).__name__}"
        try:
            readings = [p.info for p in processes_api.process_iter([*attrs, "ppid"])]
        except Exception as fallback:
            return [], f"{reason}/process_parents.{type(fallback).__name__}"
        if any(p.get("ppid") is None for p in readings):
            return readings, f"{reason}/process_parents.unreadable"
        return readings, None
    return [p.info | {"ppid": parents.get(p.pid)} for p in processes_api.process_iter(attrs)], None


def read_sample(journey: Path, processes_api: Any) -> dict[str, Any]:
    """Read one external tick. A failed read leaves a named gap in the day."""
    attrs = ["exe", "cmdline", "memory_info", "pid", "create_time"]
    if hasattr(processes_api.Process, "cpu_affinity"):
        attrs.append("cpu_affinity")
    try:
        processes, problem = process_snapshot(processes_api, attrs)
        row = sample_row(
            journey,
            processes,
            processes_api.cpu_percent(None),
            processes_api.virtual_memory(),
            processes_api.cpu_count() or 1,
        )
    except Exception as error:
        return {
            "t": time.strftime("%H:%M:%S"),
            "at": datetime.now(UTC).isoformat(),
            "host_memory_unmeasured": f"sample.{type(error).__name__}",
        }
    if problem:
        row["host_processes"] = []
        row["host_memory_unmeasured"] = problem
        if not processes:
            row["host_instances"] = None
    return row


def sample_row(
    journey: Path,
    processes: Iterable[Mapping[str, Any]],
    cpu: float,
    memory: Any,
    cores: int,
) -> dict[str, Any]:
    """One row of the machine's load as the report reads it: CPU, idle processors, the machine's
    processors and those the journey's Host (`alphalattice serve`) holds, memory, and the count
    and memory of the processes that name the journey. The grant is the Host's own affinity,
    the machine's where the platform states none, and absent while no Host of the journey runs."""
    root = str(journey).lower().replace("\\", "/")
    named = [
        (p, f"{p.get('exe') or ''} {' '.join(p.get('cmdline') or [])}".lower().replace("\\", "/"))
        for p in processes
    ]
    mine = [
        round(p["memory_info"].rss / 2**20)
        for p, line in named
        if p.get("memory_info") and root in line
    ]
    hosts = [p for p, line in named if root in line and HOST_MARKS & {*line.split()}]
    observed = {
        p["pid"]: p
        for p, _ in named
        if type(p.get("pid")) is int and p.get("create_time") is not None
    }
    host_pids = {p["pid"] for p in hosts if p.get("pid") in observed}
    tree = []
    for pid, process in observed.items():
        parent = observed.get(process.get("ppid"))
        memory_info = process.get("memory_info")
        tree.append(
            {
                "pid": pid,
                "birth": process["create_time"],
                "parent": (
                    parent["pid"]
                    if parent is not None and parent["create_time"] <= process["create_time"]
                    else None
                ),
                "kind": "host" if pid in host_pids else "child",
                "rss": getattr(memory_info, "rss", None),
                "private": getattr(memory_info, "private", None),
            }
        )
    members = host_tree_members(tree, host_pids)
    return {
        "t": time.strftime("%H:%M:%S"),
        "at": datetime.now(UTC).isoformat(),
        "host_instances": sorted(
            (p["pid"], p["create_time"])
            for p in hosts
            if p.get("pid") is not None and p.get("create_time") is not None
        ),
        "cpu": cpu,
        "idle_processors": round(cores * (1 - cpu / 100), 1),
        "processors": cores,
        "granted_processors": min(
            (len(affinity) if (affinity := p.get("cpu_affinity")) else cores for p in hosts),
            default=None,
        ),
        "mem_used_gb": round(memory.used / 2**30, 1),
        "mem_pct": memory.percent,
        "procs": len(mine),
        "sum_rss_mb": sum(mine),
        "host_processes": [p for p in tree if p["pid"] in members],
    }
