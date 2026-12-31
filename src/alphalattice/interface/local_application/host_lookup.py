"""Find authenticated Hosts without coupling the transport to the native bridge."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.domain_contracts.project_layout import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    RESEARCH_WORKSPACE_RECORD,
    WORKSPACE_LOCK_NAME,
    WorkspaceDataRootRefusal,
    recorded_research_workspace,
    workspace_in_project,
)
from alphalattice.interface.local_application import cli_invocation
from alphalattice.interface.local_application.cli_contract import (
    READ_WHAT_IS_DONE,
    RESEND_KEYED,
    ClientRefusal,
    agent_session,
    client_failure,
    entry,
    for_one_shell,
    join,
    shell,
    worded,
)
from alphalattice.interface.local_application.failure_codes import WorkspaceAbsence
from alphalattice.interface.local_application.thin_cli import (
    CONTACT_TIMEOUT,
    DELIVERY_LOST,
    HostContact,
    connect_current_host,
)
from alphalattice.kernel.config import agent_app
from alphalattice.kernel.files import path_spelling, resolved_path

LATE_HOST_PROBE_SECONDS: Final = 3.0
"""Bound one listener check after an answer misses its deadline."""

WORKSPACE_SCAN_LIMIT: Final = 64
"""Maximum project workspaces checked; overflow is reported as partial."""


def link_command(workspace: Path) -> str:
    """Offer a fresh Workbench link in the serving workspace."""
    return join([*entry(workspace, full=True), "workbench", "link"], shell())


def serving_answer(contact: HostContact) -> dict[str, Any] | None:
    """Answer with the confirmed Host and its Workbench link, where one was issued."""
    record, profile = contact.record, contact.host
    if record is None or profile is None:
        return None
    message = "host.serving"
    answer: dict[str, Any] = {
        "status": "ALREADY_SERVING",
        "workspace": record["workspace"],
        "host": profile,
        "message_id": message,
        "detail": str(worded(message)).format(**profile),
        "next_commands": [link_command(Path(record["workspace"]))],
    }
    if contact.workbench is not None:
        answer["workbench"] = contact.workbench
    return answer | for_one_shell(answer)


def workspace_absence_recovery(absence: WorkspaceAbsence, detail: str) -> tuple[str, Path | None]:
    """Name the missing folder and choose a workspace inside the calling project."""
    from alphalattice.interface.local_application.native_bridge import (  # lazy: recovery
        NativeBridgeError,
        session_project,
    )

    cwd = cli_invocation.cwd().resolve()
    detail = detail.format(workspace=absence.named)
    no_choices = detail + " " + str(worded("local_client.workspace_absent_no_choices"))
    try:
        project = session_project(cwd, None)
    except NativeBridgeError as error:
        if str(error) != "native_bridge.project_declaration_missing":
            return no_choices, None
        project = absence.binding_project or cwd
    except OSError:
        return no_choices, None
    project = project.resolve()

    def own(workspace: Path) -> bool:
        if not workspace_in_project(workspace, project):
            return False
        try:
            return session_project(workspace, None) == project
        except NativeBridgeError as error:
            return str(error) == "native_bridge.project_declaration_missing"
        except OSError:
            return False

    def available(workspace: Path | None) -> Path | None:
        if workspace is not None:
            with suppress(OSError, RuntimeError):
                folder = workspace.resolve()
                if own(folder) and (folder / "research-workspace.json").is_file():
                    return folder
        return None

    choice = available(absence.bound)
    if choice is None:
        with suppress(ValueError, OSError, RuntimeError):
            choice = available(recorded_research_workspace(project))
    if choice is None:
        serving = map(Path, serving_workspaces(project, admissible=own)["workspaces"])
        choice = next((folder for folder in serving if own(folder)), None)
    if choice is not None:
        return detail + " " + str(worded("local_client.workspace_absent_retry")).format(
            workspace=choice
        ), choice
    root = project / "workspaces"
    with suppress(OSError, RuntimeError):
        if resolved_path(root) == path_spelling(root):
            folders = sorted(
                str(folder)
                for folder in root.iterdir()
                if not folder.is_symlink()
                and not folder.is_junction()
                and folder.is_dir()
                and own(folder)
            )
            if folders:
                listed = str(worded("local_client.workspace_absent_choices"))
                return detail + " " + listed.format(workspaces=", ".join(folders)), None
    return no_choices, None


OWN_WORKSPACE: Final = "workspaces/my-research"
"""The research workspace a project gets when nobody names another."""


def may_open(workspace: Path) -> bool:
    """Whether a question may make this folder a research workspace: nothing stands in it, and no
    research workspace stands in its project, so a misspelt path is told and never opened.

    Args:
        workspace: The folder the question names.
    """
    from alphalattice.interface.local_application.native_bridge import (  # lazy: a new folder
        NativeBridgeError,
        session_project,
    )

    try:
        asked, cwd = workspace.resolve(), cli_invocation.cwd().resolve()
        if asked.exists() and any(one.name != WORKSPACE_LOCK_NAME for one in asked.iterdir()):
            return False
        # The folder's own project, wherever the question is asked from, before the caller's.
        try:
            project = session_project(asked, None).resolve()
        except NativeBridgeError:
            project = cwd
        own = asked.parent.parent if asked.parent.name == "workspaces" else asked.parent
        projects = {project} if asked == project else {own}
        if workspace_in_project(asked, project):
            projects.add(project)
        for each in projects:
            if recorded_research_workspace(each) is not None:
                return False
            folders = [each, *_folders(each), *_folders(each / "workspaces")]
            if any((one / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file() for one in folders):
                return False
    except (OSError, ValueError):  # what cannot be read is not taken for a new project
        return False
    return True


def question_workspace(project: Path) -> Path | None:
    """The workspace of a question asked in a project that recorded none: the one research
    workspace that stands in it, else `workspaces/my-research`, which the question opens where it
    may (`may_open`); None where several stand, or where the folder is not one to open."""
    if standing := standing_workspaces(project):
        return standing[0] if len(standing) == 1 else None
    workspace = project / OWN_WORKSPACE
    return workspace if may_open(workspace) else None


def standing_workspaces(project: Path) -> list[Path]:
    """The research workspaces of a project: itself, its folders and those of `workspaces/`. One
    reached by a link is none of them, whatever it leads to, nor is the folder of the project's
    own record, whose file goes by a manifest's name."""
    root = project.resolve()
    beside = root / "workspaces"
    folders = [
        root,
        *_folders(root),
        *(_folders(beside) if resolved_path(beside) == path_spelling(beside) else ()),
    ]
    return [
        one
        for one in folders
        if one != root / RESEARCH_WORKSPACE_RECORD.parent
        and (one / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file()
        and holds_its_manifest(one)
    ]


def workspaces_here(folder: Path) -> tuple[list[Path], bool]:
    """The research workspaces a line typed in a folder may mean when it names none, and whether
    the folder was reached through a link, where the person names the one meant.

    The folder itself comes first, else those that stand directly in it, else the nearest above
    that contains it. The home folder, a drive's or a share's root and any other mount hold more
    than one project's work and are never meant. A folder that cannot be read has none."""
    try:
        here = resolved_path(folder)
        linked = here != path_spelling(Path(os.path.abspath(folder)))
        if here.name == RESEARCH_WORKSPACE_RECORD.parent.name:
            here = here.parent  # the project's own record, whose file goes by a manifest's name
        home = resolved_path(cli_invocation.home())

        def meant(one: Path) -> bool:
            stands = (one / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file() and holds_its_manifest(one)
            return stands and one != home and not os.path.ismount(one)

        if meant(here):
            return [here], linked
        if inside := [one for one in standing_workspaces(here) if meant(one)]:
            return inside, linked
        return [*filter(meant, here.parents)][:1], linked
    except OSError:
        return [], False


def holds_its_manifest(folder: Path) -> bool:
    """Whether no link leads to the folder or to its manifest, which says where its data is; one
    that is not made yet is reached by none."""
    manifest = folder / RESEARCH_WORKSPACE_MANIFEST_NAME
    return resolved_path(manifest) == path_spelling(manifest)


def _folders(folder: Path) -> list[Path]:
    return [one for one in folder.iterdir() if one.is_dir()] if folder.is_dir() else []


def serving_workspaces(
    project: Path, *, admissible: Callable[[Path], bool] | None = None
) -> dict[str, Any]:
    """Find authenticated Hosts in this project's workspaces, without switching: each direct
    folder of the project (the documented launch's `./alphalattice-workspace`) and of its
    `workspaces/` folder."""
    root = project.resolve()
    workspaces: list[Path] = []
    absent = unverified = 0
    for folder in (root, root / "workspaces"):
        try:
            if folder.is_symlink() or folder.is_junction():
                continue  # a linked workspaces directory can name another project
            with os.scandir(folder) as entries:
                for beside in entries:
                    if len(workspaces) > WORKSPACE_SCAN_LIMIT:
                        break
                    try:
                        path = Path(beside.path)
                        if (
                            beside.is_dir(follow_symlinks=False)
                            and not path.is_junction()
                            and (path / "research-workspace.json").is_file()
                            and (admissible is None or admissible(path))
                        ):
                            workspaces.append(path)
                    except OSError:
                        unverified += 1
        except FileNotFoundError:
            absent += 1
        except OSError as error:
            return {"status": "UNREADABLE", "workspaces": [], "reason": type(error).__name__}
    if absent == 2:
        return {"status": "ABSENT", "workspaces": [], "unverified": 0}
    found: list[str] = []
    for workspace in workspaces[:WORKSPACE_SCAN_LIMIT]:
        try:
            contact = connect_current_host(workspace, 1, mode="discover")
            if contact.status == "SERVING":
                found.append(str(workspace.resolve()))
            else:
                unverified += 1
        except WorkspaceDataRootRefusal:
            unverified += 1
    return {
        "status": "PARTIAL" if len(workspaces) > WORKSPACE_SCAN_LIMIT else "CHECKED",
        "workspaces": sorted(found),
        "unverified": unverified,
    }


def serving_workspace_notice(project: Path) -> str:
    """Disclose discovered Hosts and any incomplete workspace scan."""
    result = serving_workspaces(project)
    notices = []
    if result["workspaces"]:
        notices.append(
            str(worded("cli.serving_workspaces")).replace(
                "{subject}", ", ".join(result["workspaces"])
            )
        )
    if result["status"] in {"PARTIAL", "UNREADABLE"}:
        notices.append(
            str(worded("cli.serving_workspaces_incomplete")).replace(
                "{subject}", str(result.get("reason") or result["status"])
            )
        )
    return "" if not notices else " " + " ".join(notices)


def failure_with_hosts(
    code: str,
    document: Mapping[str, Any],
    cause: BaseException | None,
    request_timeout: float,
    answered: bool,
    workspace: Path,
    *,
    sent_work: Mapping[str, Any] | None = None,
) -> tuple[ClientRefusal, dict[str, Any]]:
    """Add authenticated Host discovery to the existing no-Host refusal."""
    cwd = cli_invocation.cwd()
    project = None
    no_host = code == "local_client.service_not_running"
    if no_host and os.name == "nt":
        session = agent_session(cli_invocation.environment())
        if session is not None and agent_app(session[0]).behavior.workspace_binding:
            from alphalattice.interface.local_application.native_bridge import (  # lazy: Windows
                NativeBridgeError,
                session_project,
            )

            with suppress(NativeBridgeError):
                project = session_project(cwd.resolve(), session[0])
    refusal, facts = client_failure(
        code,
        document,
        cause,
        request_timeout,
        answered,
        workspace,
        sent_work=sent_work,
        project=project,
    )
    if no_host:
        refusal = refusal._replace(detail=refusal.detail + serving_workspace_notice(cwd))
    if (
        code == DELIVERY_LOST
        and isinstance(cause, TimeoutError)
        and refusal.next_action != READ_WHAT_IS_DONE  # its wait is spent: nothing more is asked
        and ((keyed := refusal.next_action == RESEND_KEYED) or "next_requests" in facts)
    ):
        contact = connect_current_host(workspace, LATE_HOST_PROBE_SECONDS, mode="late")
        if contact.status == "SERVING" or contact.failure_code == CONTACT_TIMEOUT:
            words = (
                "local_client.answer_late"
                if contact.status == "SERVING"
                else "local_client.host_check_silent"
            )
            detail = refusal.detail if keyed else str(worded(words))
            refusal = ClientRefusal("NO_ANSWER", refusal.next_action, detail)
    return refusal, facts
