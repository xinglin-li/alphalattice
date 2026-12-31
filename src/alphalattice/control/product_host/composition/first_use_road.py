"""The road a first-use sentence takes in a project that already holds a first use.

Owned by the Host's goals (the first use's `FIRST_USE` goal): its goal open asks this road
first, and `first-use prepare` relays the answer. A completed first use whose strategy runs forward
turns a sentence for a later date into that workspace's daily update, never a second first use:
the same sentence serves both roads, so the road is decided from state, not from wording. A
first use still open takes a new session back to its own workspace: it finishes for its own date,
and a later date is its daily update.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, NamedTuple, cast
from uuid import UUID

from alphalattice.capabilities.domain_contracts.project_layout import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    record_research_workspace,
    recorded_data_root,
    recorded_research_workspace,
    workspace_in_project,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceError,
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.task_recovery import asked_work
from alphalattice.control.product_host.plugins.registry import BUILTIN_NATIVE_HOSTS
from alphalattice.control.product_host.publication.goals import GoalStore, first_use_review_road
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    client_refusal,
    entry,
    join,
    refusal_words,
    shell,
    worded,
)
from alphalattice.interface.local_application.goals import (
    NASDAQ_100,
    NEW_RESEARCH_SCOPE,
    Goal,
    GoalDeclaration,
    first_use_command,
    first_use_launch,
    is_first_use,
    target_sessions,
)
from alphalattice.interface.local_application.native_bridge import (
    NativeBridgeError,
    NativeResearchBinding,
    session_project,
)
from alphalattice.interface.local_application.native_usage import native_host_scope

if TYPE_CHECKING:
    from .roads import RoadLedger, UpdateRoad


CODE = "local_client.first_use_completed"
UNFINISHED: Final = "local_client.first_use_unfinished"


def first_use_update_road(
    store: GoalStore, goal: Goal, roads: Callable[[], RoadLedger], task: str | None = None
) -> UpdateRoad | None:
    """The road this first use activated and the update it accepted."""
    entries = store.first_use_attributed(goal.goal_id)
    road_id = first_use_review_road(entries)
    if road_id is None or (
        task is not None
        and not any(
            e.get("operation") == "RESEARCH_UPDATE_RUN" and e.get("task_id") == task
            for e in entries
        )
    ):
        return None
    return roads().update_road(task, road_id=road_id)


def first_use_strategies(host: Any, goal: Goal) -> frozenset[str]:
    """The strategies a first use serves, whose updates alone keep its named date: those its
    record activated or holds an update of, else, where a person activated one beside it, those
    it updated on that date. Another strategy its session updates is not its own."""
    named = goal.declaration.target_date
    own, dated = set[str](), set[str]()
    for one in host.goals.store.first_use_attributed(goal.goal_id):
        if isinstance(held := one.get("held_update"), dict):
            own.add(str(held["package"]))
        operation, task = one.get("operation"), str(one.get("task_id"))
        # A Task that activated nothing, or that the ledger no longer holds, names none.
        with suppress(KeyError, OSError, ValueError):
            if operation in {"STRATEGY_ACTIVATE_RUN", "STRATEGY_DEPLOY"}:
                answer = host.activation_task.readback(UUID(task), "activate")
                own.add(str(answer["strategy_package_id"]))
            elif operation == "RESEARCH_UPDATE_RUN" and named is not None:
                ran = host.workspace_session.task_control_registry.task(UUID(task))
                plan = cast("Mapping[str, object]", ran.input.payload["plan"])
                if str(plan["target"]) == str(target_sessions(named)["formation_session"]):
                    dated.add(asked_work(ran)[1])
    return frozenset(own or dated)


def first_use_serves(
    host: Any, goal: Goal, activated: Mapping[str, object], asked_under: str | None
) -> bool:
    """Whether a strategy just put to work is this first use's: asked for under it, or one it
    serves already; where it serves none yet, one whose book it ran, or the file it starts with.
    Any other is a person's own beside it, whose date, record and review are not the goal's."""
    if asked_under == str(goal.goal_id):
        return True
    package = str(activated["strategy_package_id"])
    if own := first_use_strategies(host, goal):
        return package in own
    if (book := activated.get("book_task_id")) is not None:
        return any(
            (one.get("operation"), one.get("task_id")) == ("RUN", str(book))
            for one in host.goals.store.first_use_attributed(goal.goal_id)
        )
    if goal.declaration.first_use_list != NASDAQ_100:
        return False
    from alphalattice.control.task_control.strategy_authoring import (  # lazy: a file started
        EXAMPLE,
        example,
        runs_as,
    )

    return package == runs_as(EXAMPLE, example())


def project_of(workspace: Path) -> Path | None:
    """The agent project a workspace belongs to: the declared one up from it, else the folder
    whose `workspaces/` holds it, as both hosts' guides create each workspace; None for one
    outside both."""
    with native_host_scope(BUILTIN_NATIVE_HOSTS):
        try:
            return session_project(workspace, None)
        except NativeBridgeError:
            parent = workspace.resolve().parent
            return parent.parent if parent.name == "workspaces" else None


def record_first_use(workspace: Path) -> None:
    """Record the workspace as its project's research workspace, the one record a later session
    on either host serves (`recorded_research_workspace`)."""
    if (project := project_of(workspace)) is not None:
        record_research_workspace(project, workspace)


def _project(selected: Path, opened: Path | None) -> Path | None:
    """The project a start or an opening stands in: `opened`, the folder a held start's agent
    opened, when given; else the selected workspace's own (`project_of`), else the one of the
    folder the Host serves from."""
    if (project := opened or project_of(selected)) is not None:
        return project.resolve()
    with native_host_scope(BUILTIN_NATIVE_HOSTS):
        try:
            return session_project(Path.cwd(), None).resolve()
        except NativeBridgeError:
            return None


def _project_candidates(project: Path) -> Iterator[Path]:
    """Wherever this project's first use may stand beside the selected workspace: the workspace
    its record names; with no record, its first use opened before the record existed, each
    workspace its sessions are bound to, wherever it stands, and each inside its `workspaces/`."""
    try:
        recorded = recorded_research_workspace(project)
    except ValueError:
        recorded = None  # unreadable: the scan below finds the first use all the same
    if recorded is not None:
        yield recorded
        return
    with_errors = NativeResearchBinding.binding_entries(project)[0]
    yield from (binding.workspace for binding in with_errors)
    folder = project / "workspaces"
    held = sorted(p for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else ()
    yield from (p for p in held if workspace_in_project(p.resolve(), project))  # never by a link


class ProjectFirstUse(NamedTuple):
    """A project's first use as its own workspace's goal states it."""

    workspace: Path
    goal: Goal
    package: str | None
    """The package it runs forward once complete; None while it is open."""


def _first_use(workspace: Path) -> ProjectFirstUse | None:
    """A workspace's first use: complete with a strategy running forward, or open; else None."""
    try:
        manifest = read_research_workspace_manifest(workspace)
        if manifest.purpose == "TRYOUT":
            return None
        goal = GoalStore(
            workspace / "artifacts", manifest.workspace_id, manifest.data_root
        ).first_use()
    except (ResearchWorkspaceError, ValueError, OSError):
        return None  # not a workspace, or one this read cannot open: never this road's
    if goal is None or goal.state == "ABANDONED":
        return None
    active = [
        u.strategy_package_id for u in manifest.decision_updates or () if u.closes_after is None
    ]
    if goal.state == "COMPLETE":
        return ProjectFirstUse(workspace, goal, active[0]) if active else None
    return ProjectFirstUse(workspace, goal, None)


def _out_of_reach(project: Path | None) -> Path | None:
    """The workspace the project's record names, where the data root its goals are on is gone."""
    try:
        recorded = None if project is None else recorded_research_workspace(project)
        root = None if recorded is None else recorded_data_root(recorded)
    except ValueError:
        return None
    return recorded if root is not None and not Path(root).is_dir() else None


def project_first_use(selected: Path, opened: Path | None = None) -> ProjectFirstUse | None:
    """The project's first use: the completed one its strategy runs forward from, else the open
    one its record names, or with no record the one opened last. One outside the project, which
    only its own sessions' bindings name, is read only when none is inside, and only a completed
    one is found there."""
    selected, project = selected.resolve(), _project(selected, opened)
    inside: dict[Path, None] = {selected: None}
    outside: dict[Path, None] = {}
    for workspace in () if project is None else map(Path.resolve, _project_candidates(project)):
        (inside if workspace_in_project(workspace, project) else outside)[workspace] = None
    unfinished = []
    for found in filter(None, map(_first_use, inside)):
        if found.package is not None:
            return found
        unfinished.append(found)
    if unfinished:
        return max(unfinished, key=lambda found: found.goal.intent_registered_at)
    beyond = filter(None, map(_first_use, outside))
    return next((found for found in beyond if found.package is not None), None)


def completed_first_use(selected: Path, opened: Path | None = None) -> tuple[Path, str] | None:
    """The workspace whose first use is complete, and the package of its forward strategy.

    None when the project holds no first use that completed with a strategy running forward.
    """
    found = project_first_use(selected, opened)
    return None if found is None or found.package is None else (found.workspace, found.package)


def record_open_first_use(workspace: Path) -> None:
    """Record the workspace whose first use opens, so a later session finds it unfinished. A
    project whose first use is complete keeps its record until separate research completes."""
    if completed_first_use(workspace) is None:
        record_first_use(workspace)


def daily_road(selected: Path, declaration: GoalDeclaration) -> dict[str, Any] | None:
    """A first use refused by name where the project already holds one; else None.

    Where that first use is complete, the refusal offers the daily update planned for the
    sentence's date in its workspace; where it is open in another workspace and this one has
    none, the refusal offers its resumption there, then the sentence's date.

    Args:
        selected: The workspace this Host serves, where the first use would open.
        declaration: The first use's declaration: its date names the positions' entry session.

    Returns:
        The refusal, naming the workspace and the plan's command; in that same workspace, the
        plan ready to send.
    """
    if not is_first_use(declaration.kind) or declaration.scope == NEW_RESEARCH_SCOPE:
        return None  # not a first use, or the person's yes to separate research
    found = project_first_use(selected) if declaration.target_date else None
    if found is None:
        return None
    if found.package is None:
        own = _first_use(selected.resolve()) if found.workspace != selected.resolve() else found
        return unfinished_road(found.workspace, found.goal, declaration) if own is None else None
    named = target_sessions(declaration.target_date)  # type: ignore[arg-type]
    return _road(selected, found.workspace, found.package, str(named["entry_session"]))


def serve_road(selected: Path, *, opened: Path | None = None) -> dict[str, Any] | None:
    """What a serve does in a project that already holds a first use, before anything starts.

    A first use completed in another workspace refuses the serve by name: a new workspace's Host
    would open a second first use there. The refusal offers that workspace's daily update, and to
    a held start (Windows Codex's `serve_workspace`, whose project is `opened`, the folder its
    agent opened, wherever the workspace sits in it) the start of that workspace.

    A first use still open answers `status` UNFINISHED with its `workspace` and next commands:
    the serve goes on there when `selected` is new, and a held start of that workspace itself
    reads the same answer. So does the workspace the project's record names where its data root,
    which holds its goals, is gone: going on there refuses that root by name. None otherwise.
    """
    found = project_first_use(selected, opened)
    new = not (selected.resolve() / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file()
    if found is None and new and (kept := _out_of_reach(_project(selected, opened))) is not None:
        return {"status": "UNFINISHED", "workspace": str(kept)}
    selected = selected.resolve()
    if found is not None and found.package is None:
        if not new:
            # An existing workspace is served as named; only its own first use is told of.
            found = _first_use(selected) if opened is not None else None
        if found is None:
            return None
        return {"status": "UNFINISHED", **_unfinished(found.workspace, found.goal, None)}
    if found is None or found.package is None or found.workspace == selected:
        return None
    road = _road(selected, found.workspace, found.package, None)
    if opened is not None:
        start = {"workspace": str(found.workspace)}
        tool = {"server": "alphalattice", "name": "serve_workspace", "arguments": start}
        road["next_requests"] = {"serve": {"mcp_tool": tool}}
    return road


def unfinished_road(
    workspace: Path, goal: Goal, asked: GoalDeclaration, *, code: str = UNFINISHED
) -> dict[str, Any]:
    """A second first use refused by name, with the open one's steps (`_unfinished`)."""
    return {"status": "REFUSED", "failure_code": code, **_unfinished(workspace, goal, asked)}


def _unfinished(workspace: Path, goal: Goal, asked: GoalDeclaration | None) -> dict[str, Any]:
    """An open first use and its steps in order: its own sentence and date again, which resume
    it and show each question still unanswered, then a later date asked for, which its
    completed first use answers as its daily update."""
    own = goal.declaration
    named = str(own.target_date or "no named date")
    steps = [first_use_again(workspace, goal)]
    if asked and asked.target_date and own.target_date and asked.target_date > own.target_date:
        steps.append(first_use_command(workspace, asked.objective, str(asked.target_date)))
    return {
        "detail": str(worded(UNFINISHED + ".detail")).format(date=named, workspace=workspace),
        "next_action": "RESUME_THE_FIRST_USE",
        "workspace": str(workspace),
        "first_use_date": named,
        "next_command": steps[0],
        "next_commands": steps,
        "next_command_launch": _launch(),
    }


def _launch() -> str:
    provenance = REQUEST_PROVENANCE.get()
    return first_use_launch(None if provenance is None else provenance.vendor)


def first_use_again(workspace: Path, goal: Goal) -> str:
    """An open first use's own command, sent again to go on; its goal's read when undated."""
    own, separate = goal.declaration, goal.declaration.scope == NEW_RESEARCH_SCOPE
    if own.target_date is None:
        return join([*entry(workspace), "goal", "show", str(goal.goal_id)], shell())
    return first_use_command(
        workspace,
        own.objective,
        str(own.target_date),
        new_research=separate,
        starts_on=own.first_use_list,
        goal=str(goal.goal_id),
    )


def _road(selected: Path, workspace: Path, package: str, date: str | None) -> dict[str, Any]:
    """The refusal naming the first use's workspace and its daily update's plan, for the date
    or the latest settled close; in that same workspace, the plan ready to send."""
    plan = {"operation": "RESEARCH_UPDATE_PLAN", "strategy_package_id": package}
    command = [*entry(workspace), "research-update", "plan", "--package", package]
    if date is not None:
        plan["positions_date"] = date
        command += ["--date", date]
    words = client_refusal(CODE)
    return {
        "status": words.outcome,
        "failure_code": CODE,
        "detail": words.detail,
        "next_action": words.next_action,
        "workspace": str(workspace),
        "strategy_package_id": package,
        "next_command": join(command, shell()),
        **({"next_requests": {"plan": plan}} if workspace == selected.resolve() else {}),
    }


def undated(workspace: Path, declaration: GoalDeclaration, now: datetime) -> dict[str, Any] | None:
    """A first use refused for a date the calendar cannot place; else None.

    The refusal offers the nearest date's command. Any other goal gets None.
    """
    if not is_first_use(declaration.kind) or declaration.target_date is None:
        return None
    dated = target_sessions(declaration.target_date, now, for_preparation=True)
    if not (code := dated.get("failure_code")):
        return None
    nearest = str(dated["nearest_date"])
    return {
        "status": "REFUSED",
        "failure_code": code,
        "target_date": dated["target_date"],
        "nearest_date": dated["nearest_date"],
        "next_command": first_use_command(
            workspace, declaration.objective, nearest, starts_on=declaration.first_use_list
        ),
        "next_command_launch": _launch(),
        **refusal_words(str(code) + ":" + nearest),
    }
