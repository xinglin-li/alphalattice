"""Resolve product resources and discover its command in the caller's installation."""

from __future__ import annotations

import contextlib
import filecmp
import functools
import importlib.metadata
import json
import os
import re
import shutil
import sys
from collections.abc import Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from sysconfig import get_path
from typing import Any, Final, Literal, NamedTuple
from urllib.parse import urlsplit

from alphalattice.capabilities.domain_contracts.identity import populated_identity
from alphalattice.capabilities.domain_contracts.runtime_resources import (
    REFUSAL_WORDS_RESOURCE as REFUSAL_WORDS_RESOURCE,
)
from alphalattice.capabilities.domain_contracts.runtime_resources import (
    json_file as json_file,
)
from alphalattice.capabilities.domain_contracts.runtime_resources import (
    resolve_playpen_root as resolve_playpen_root,
)
from alphalattice.capabilities.domain_contracts.runtime_resources import (
    resource_path as resource_path,
)
from alphalattice.capabilities.domain_contracts.runtime_resources import (
    runtime_json as runtime_json,
)
from alphalattice.capabilities.domain_contracts.runtime_resources import (
    source_root as source_root,
)
from alphalattice.capabilities.domain_contracts.runtime_resources import (
    tracked_path as tracked_path,
)
from alphalattice.kernel.config import DATA_ROOT_ENV, Change, data_root, declare, users_data_root
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.files import (
    path_spelling,
    publish_new,
    read_replaced,
    replace_with_retry,
    resolved_path,
)
from alphalattice.kernel.identity import identity_blake3, verified_install_file


@dataclass(slots=True)
class ResponseCommands:
    """The command prefix carried between the formatters for one served response."""

    agent: bool
    launcher: tuple[str, ...] | None = None


RELEASE_ROUTE_COMMANDS: ContextVar[ResponseCommands | None] = ContextVar(
    "release_route_commands", default=None
)
"""Agent requests served by the Host receive routes from its own installation."""
LAUNCH_SETTING: Final = "ALPHALATTICE_LAUNCH"
INSTALLATION_SETTING: Final = "ALPHALATTICE_INSTALLATION"
"""The forwarded setting that names the caller's installation kind (`installation`)."""
"""The forwarded setting that carries the caller's own uvx launch, as a JSON list, to the Host."""
DATA_ROOT_OPTION: Final = "--data-root"
"""The console entry applies this explicit override before anything reads the data root."""
RESEARCH_WORKSPACE_MANIFEST_NAME: Final = "research-workspace.json"
_RESTORED: Final = "held-state/generation.json"
"""What every restore writes, of each release."""
WORKSPACE_LOCK_NAME: Final = ".alphalattice-writer.lock"
"""What the first writer of a workspace leaves in it, a Host's start included, in every release;
no backup holds a lock file, so a restore never writes one."""
_UV_PROGRAMS: Final = frozenset({"uv", "uvx"})
_UV_FILE_OPTIONS: Final = frozenset(
    {"--from", "--with-requirements", "--overrides", "--constraints"}
)
_PRODUCT_COMMAND: Final = re.compile(r"alphalattice(?:[@=<>~!].*)?")
"""The product's command as a uvx line names it: bare, or with its version."""
_URL: Final = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s]*")
_SECRET_NAME: Final = re.compile(
    r"(?i)(?:^|[^a-z0-9])(?:token|secret|passw(?:or)?d|pwd|api[-_]?key|access[-_]?key|key|auth"
    r"|authorization|credentials?|sig|signature)(?:$|[^a-z0-9])"
)
"""A URL's user information (`https://user:token@host`): where a launch line can carry a
private package source's credential."""
_LAUNCH_ANCESTORS: Final = 4
"""How many parent processes a uvx launch is looked for in: uvx, the uv it starts and uv's
entry trampoline sit within three."""


BUNDLE_WORKSPACE: Final = "workspace.json"
_BUNDLE_LOCATOR_BYTES: Final = 128 * 1024
_BUNDLE_LOCATOR_KEYS: Final = frozenset(
    {"workspace", "release", "binding", "files", "read_through"}
)


def bundle_workspace_location(directory: Path) -> Path | None:
    """Read the workspace named by a bundle's locator or an earlier README marker."""
    locator = directory / BUNDLE_WORKSPACE
    if locator.is_file():
        with locator.open("rb") as stream:
            raw = stream.read(_BUNDLE_LOCATOR_BYTES + 1)
    elif (index := directory / "README.md").is_file():
        with index.open("rb") as stream:
            line = stream.readline(_BUNDLE_LOCATOR_BYTES + 1)
        marker, trailer = b"<!-- AlphaLattice workspace: ", b" -->"
        if not line.startswith(marker):
            return None
        if len(line) > _BUNDLE_LOCATOR_BYTES or not line.rstrip().endswith(trailer):
            raise ValueError("bundle workspace locator")
        raw = line.removeprefix(marker).rstrip().removesuffix(trailer)
    else:
        return None
    if len(raw) > _BUNDLE_LOCATOR_BYTES:
        raise ValueError("bundle workspace locator")
    record = json.loads(raw)
    value = (
        record.get("workspace")
        if isinstance(record, dict) and record.keys() <= _BUNDLE_LOCATOR_KEYS
        else None
    )
    if not isinstance(value, str) or not Path(value).is_absolute() or "\x00" in value:
        raise ValueError("bundle workspace locator")
    value.encode("utf-8")
    return Path(value)


def review_folder_requires_binding(directory: Path, workspace: Path, origin: Path | None) -> bool:
    """An outside folder or a different workspace locator needs proof from the selected owner."""
    root = workspace.resolve()
    return root not in directory.resolve().parents or (
        origin is not None and origin.resolve() != root
    )


def installation_kind(
    direct_url: Mapping[str, object] | None, prefix: Path, *, source_tree: bool = False
) -> str:
    """How this product is installed, from its installation's own record: ``checkout`` for a
    source tree (``source_tree``: its resource root holds pyproject.toml, as `native_setup`
    reads it), an install from a source folder (direct_url.json's ``dir_info``, editable or
    not) or no distribution record at all (None); ``uvx`` for an ephemeral environment in uv's
    cache archive (its ``prefix`` directly inside an ``archive-v*`` folder); else ``wheel``."""
    if source_tree or direct_url is None or isinstance(direct_url.get("dir_info"), Mapping):
        return "checkout"
    if prefix.parent.name.startswith("archive-v"):
        return "uvx"
    return "wheel"


@functools.cache
def installation() -> str:
    """This process's `installation_kind`, read once from its source tree and distribution
    record."""
    source_tree = (resolve_playpen_root(Path(__file__)) / "pyproject.toml").is_file()
    try:
        record = importlib.metadata.distribution("alphalattice").read_text("direct_url.json")
    except importlib.metadata.PackageNotFoundError:
        return installation_kind(None, Path(sys.prefix), source_tree=source_tree)
    try:
        direct = json.loads(record) if record else {}
    except ValueError:
        direct = {}
    return installation_kind(
        direct if isinstance(direct, dict) else {}, Path(sys.prefix), source_tree=source_tree
    )


def _absolute_launch_paths(parts: list[str], cwd: Path) -> list[str]:
    """Bind uv's local inputs while the launch's original directory is still known."""
    fixed = parts.copy()
    for index, part in enumerate(parts[1:-1], start=1):
        flag, equal, value = part.partition("=")
        if flag not in _UV_FILE_OPTIONS:
            continue
        if not equal:
            value = parts[index + 1]
        if not value or value.startswith(("-", "file:")) or "://" in value:
            continue
        if flag == "--from" and not (
            value.startswith(".")
            or "/" in value
            or "\\" in value
            or value.lower().endswith((".whl", ".zip", ".tar.gz", ".tar.bz2", ".tar.xz"))
        ):
            continue
        absolute = Path(os.path.abspath(cwd / value)).as_uri()
        fixed[index if equal else index + 1] = f"{flag}={absolute}" if equal else absolute
    return fixed


def launch_prefix(
    own: Sequence[str],
    ancestors: Sequence[Sequence[str]],
    search: str | None = None,
    *,
    module: str | None = None,
    cwd: Path | None = None,
) -> tuple[str, ...] | None:
    """The person's own uvx launch: the outermost of ``ancestors`` (command lines, nearest first)
    that runs uv or uvx and ends with this process's own arguments (``own``), cut before them.

    The cut ends in the product's command: `alphalattice` as uvx runs it, or, for a ``module``
    run as ``python -m`` (the documented doctor's ``uvx ... python -m ...native_setup``), the
    same uvx options with `alphalattice` in place of the interpreter and module. Its program is
    named as typed where the shell's ``search`` path finds that same file. Local uv inputs are
    recorded against the original directory. None when no ancestor
    is such a launch, or when its line names a credential (a URL with user information): a
    private source's token is never repeated in an offered command, a setting or a log."""
    found = None
    for line in ancestors:
        if not line or len(line) <= len(own) or (own and list(line[-len(own) :]) != list(own)):
            continue
        name = Path(line[0]).name.lower().removesuffix(".exe")
        if name in _UV_PROGRAMS:
            found = (name, line)
    if found is None:
        return None
    name, line = found
    kept = list(line[: len(line) - len(own)])
    run = ["-m", module] if module is not None else []
    if run and kept[-len(run) :] == run:  # the interpreter and its module become the command
        kept = [*kept[: -len(run)][:-1], "alphalattice"]
    command = Path(kept[-1]).name.lower().removesuffix(".exe")
    if not kept[1:] or not _PRODUCT_COMMAND.fullmatch(command):
        return None
    if any(map(carries_credential, kept)):
        return None
    typed = shutil.which(name, path=search)
    if Path(kept[0]).is_absolute() and typed is not None:
        try:
            if Path(typed).samefile(kept[0]):
                kept[0] = name
        except OSError:
            pass
    recorded = _absolute_launch_paths(kept, cwd or Path.cwd())
    return None if any(map(carries_credential, recorded)) else tuple(recorded)


@functools.cache
def own_launch() -> tuple[str, ...] | None:
    """This process's uvx launch (`launch_prefix`), read once from its parent processes under
    an ephemeral uvx environment, else the one the launch that started it handed on
    (`LAUNCH_SETTING`, as `serve --detach` gives its Host, whose launcher has gone), else the
    environment's own verified launcher, as a plugin starts it by its full path; None for any
    other installation, or where none can be read or verified."""
    if installation() != "uvx":
        return None
    found = launch_from_parents() or _forwarded_launch(process_config().public.get(LAUNCH_SETTING))
    if found is None:
        with contextlib.suppress(BundleLauncherUnavailable):
            found = bundle_tool_command()
    return found


def launch_from_parents() -> tuple[str, ...] | None:
    """`launch_prefix` over this process's nearest parents' command lines, as psutil reads them."""
    try:
        import psutil  # lazy: only a uvx run reads its launcher

        lines = []
        for parent in psutil.Process().parents()[:_LAUNCH_ANCESTORS]:
            try:
                lines.append(parent.cmdline())
            except (psutil.Error, OSError):
                lines.append([])
    except (ImportError, OSError) as error:  # pragma: no cover - psutil present and readable
        del error
        return None
    main = getattr(sys.modules.get("__main__"), "__spec__", None)
    return launch_prefix(sys.argv[1:], lines, module=getattr(main, "name", None))


def carries_credential(argument: str) -> bool:
    """Whether a launch argument may carry a credential, so no launch holding it is repeated in
    a setting, an offered command, a stop line or a log: a URL with user information, a query
    string or a fragment (a signed package URL), or an argument naming a token or key. Fail
    closed: only an argument with none of these is repeated."""
    for found in _URL.finditer(argument):
        url = urlsplit(found.group())
        if "@" in url.netloc or url.query or url.fragment or "?" in found.group():
            return True
    return _SECRET_NAME.search(argument) is not None


class DataRootInvalid(ValueError):
    """A data root override that names no absolute folder (`--data-root` or
    ALPHALATTICE_DATA_ROOT): refused by name before any command runs."""


def absolute_data_root(value: str, source: str) -> str:
    """``value`` as the data root ``source`` names, refused unless it is an absolute folder spelt
    as every reader takes it: one with leading or trailing space is ambiguous (a reader that trims
    it opens another folder), so it is refused rather than trimmed."""
    if not value.strip() or value != value.strip() or not Path(value).is_absolute():
        raise DataRootInvalid(
            f"{source} needs an absolute folder, and {value!r} is not one; name the data "
            "root's folder in full, or leave it out for the default"
        )
    return value


class WorkspaceDataRootRefusal(DataRootInvalid):
    """The selected workspace cannot use the root named by this invocation."""

    def __init__(
        self,
        code: str,
        recorded: str | None = None,
        *,
        detail: str = "",
        next_action: str = "",
        offered_data_root: str | None = None,
        copied: tuple[Path, Path] | None = None,
    ) -> None:
        """Carry the refusal name and the exact recorded root, when readable; for a copied folder
        (`copied`), that folder and the workspace it was copied from."""
        self.failure_code = code
        self.recorded = recorded
        self.offered_data_root = offered_data_root
        self.detail = detail
        self.next_action = next_action
        self.copied = copied
        super().__init__(code)


def read_research_workspace_document(workspace: Path) -> Any:
    """Read the manifest bytes at the workspace boundary without loading Host libraries."""
    return json.loads((workspace.resolve() / RESEARCH_WORKSPACE_MANIFEST_NAME).read_text("utf-8"))


type WorkspacePurpose = Literal["RESEARCH", "TRYOUT"]


def read_workspace_purpose(workspace: Path) -> WorkspacePurpose:
    """Project the purpose from the sealed workspace document, including older research records."""
    try:
        document = read_research_workspace_document(workspace)
    except (OSError, ValueError) as error:
        raise WorkspaceDataRootRefusal("research_workspace.manifest_unreadable") from error
    if not isinstance(document, dict) or (
        document.get("kind") != "ResearchWorkspaceManifest"
        or document.get("manifest_schema") != "research-workspace-manifest-v2"
    ):
        raise WorkspaceDataRootRefusal("research_workspace.manifest_unreadable")

    purpose = document.get("purpose", "RESEARCH")
    if purpose not in ("RESEARCH", "TRYOUT"):
        raise WorkspaceDataRootRefusal("research_workspace.manifest_unreadable")
    seal = document.pop("manifest_hash", None)
    document.pop("data_root", None)
    if purpose == "RESEARCH":
        document.pop("purpose", None)
    if seal != populated_identity(document):
        raise WorkspaceDataRootRefusal("research_workspace.manifest_identity_invalid")
    return "TRYOUT" if purpose == "TRYOUT" else "RESEARCH"


class RecordedWorkspace(NamedTuple):
    """What a manifest says of a launch: its data root, and the id its folder holds."""

    data_root: str | None = None
    workspace_id: str | None = None


def recorded_workspace(workspace: Path, *, for_first_use: bool = False) -> RecordedWorkspace:
    """Read the launch location and the id from an existing manifest, in one read."""
    try:
        document = read_research_workspace_document(workspace)
    except FileNotFoundError:
        # One not made yet goes where its project's questions are, since it takes them over.
        asked = questions_of(project_of(workspace))
        return RecordedWorkspace(None if asked is None else str(asked.parents[1]))
    except (OSError, ValueError) as error:
        raise WorkspaceDataRootRefusal("research_workspace.manifest_unreadable", None) from error
    if not isinstance(document, dict):
        raise WorkspaceDataRootRefusal("research_workspace.manifest_unreadable", None)
    if for_first_use and document.get("purpose") == "TRYOUT":
        raise WorkspaceDataRootRefusal("tryout.not_first_use")
    root = document.get("data_root")
    if root is not None and not isinstance(root, str):
        raise WorkspaceDataRootRefusal("research_workspace.manifest_unreadable", None)
    named = document.get("workspace_id")
    return RecordedWorkspace(root, named if isinstance(named, str) else None)


def recorded_data_root(workspace: Path, *, for_first_use: bool = False) -> str | None:
    """The launch location alone (`recorded_workspace`)."""
    return recorded_workspace(workspace, for_first_use=for_first_use).data_root


def absolute_recorded_data_root(value: str) -> str:
    """Preserve the path written by a workspace, including paths from another platform."""
    if value != value.strip() or not (
        PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute()
    ):
        raise WorkspaceDataRootRefusal("research_workspace.manifest_unreadable", None)
    return value


def restored_and_unopened(workspace: Path) -> bool:
    """Whether a restore wrote this folder and nothing opened it to write yet: its first open is
    the one the person's restore asked for.

    Two folders are taken for the other kind. A copy of an opened restore, made by a tool that
    left the lock file out, reads as unopened. A restore whose first open failed after it took
    the lock reads as opened, so its next open asks whether it is a copy."""
    return (workspace / _RESTORED).is_file() and not (workspace / WORKSPACE_LOCK_NAME).exists()


def restore_awaits_its_open(workspace: Path) -> bool:
    """Whether a restore left Tasks or a record here that no open has taken in: a start that
    failed before it did leaves them waiting, though it took the lock."""
    left = ("runtime/research-task-control.duckdb", "held-state/record")
    return (workspace / _RESTORED).is_file() and any((workspace / one).exists() for one in left)


def manifest_workspace_id(workspace: Path) -> str | None:
    """The id a folder's manifest names, or None where none can be read."""
    try:
        document = read_research_workspace_document(workspace)
    except (OSError, ValueError):
        return None
    named = document.get("workspace_id") if isinstance(document, dict) else None
    return named if isinstance(named, str) else None


def _refuse_redirected_appdata() -> None:
    """Offer the user's usual local folder only when the profile corroborates its location."""
    values = process_config().public
    local = Path(values.get("LOCALAPPDATA") or "")
    package = local.parent
    packages = package.parent
    if not (
        packages.name.casefold() == "packages"
        and package.name.casefold().startswith("sandbox.")
        and local.name.casefold() == "ac"
    ):
        return
    profile = Path(values.get("USERPROFILE") or "")
    normal = profile / "AppData" / "Local"
    offered = (
        str(normal / "AlphaLattice")
        if profile.is_absolute() and normal == packages.parent
        else None
    )
    raise WorkspaceDataRootRefusal(
        "research_workspace.data_root_redirected", offered_data_root=offered
    )


def workspace_in_project(workspace: Path, project: Path) -> bool:
    """Whether the resolved workspace is strictly inside the resolved agent project."""
    workspace, project = path_spelling(workspace), path_spelling(project)
    return workspace != project and workspace.is_relative_to(project)


def question_home(project: Path, root: Path) -> Path:
    """Where the workspace of a question stands that is asked in a project with none: under the data
    root, by the project's own place, so that the person's folder stays as it was. The first work
    in the project takes it over, wherever it makes the project's workspace."""
    place = os.fsencode(os.path.normcase(resolved_path(project)))
    return root / "questions" / identity_blake3(place).hexdigest()[:16]


ARRIVING: Final = ".arriving"
"""The folder that stands in a project's new workspace while what its questions left moves in:
from its first step on, the project's workspace is this one, and a start of it goes on with the
move wherever it was cut off."""


LEAVING: Final = "research-workspace.leaving.json"
"""The manifest of a question's workspace from the first step of its move: it is no workspace any
more, and what is asked meanwhile finds the project's."""


def keep_question_home(home: Path, project: Path, workspace: Path | None = None) -> None:
    """Write beside a question's workspace which project it is of, which its own name does not say,
    and, as a move begins, which `workspace` takes it over, after any that did before. The record
    stays, for whoever still names the old place and for the backups made of it.

    The move writes under the lease of the place it empties. A question holds none, and its start
    may have met no other, so it only ever makes a record: one that stands, read or not, may say
    what took the place over, and stays."""
    from uuid import uuid4  # lazy: only a place's first question and its move write one

    home.parent.mkdir(parents=True, exist_ok=True)
    record = home.with_suffix(".project")
    taken = _question_record(home).get("taken_over_by", [])
    if workspace is not None and str(resolved_path(workspace)) not in taken[-1:]:
        taken = [*taken, str(resolved_path(workspace))]
    kept = {"project": str(resolved_path(project)), "taken_over_by": taken}
    staged = record.with_name(f".{record.name}.{uuid4().hex}.tmp")
    try:
        staged.write_text(json.dumps(kept), encoding="utf-8")
        (publish_new if workspace is None else replace_with_retry)(staged, record)
    except FileExistsError:
        pass  # another start's, or the move's, stands
    finally:
        staged.unlink(missing_ok=True)


def _question_record(home: Path) -> dict[str, Any]:
    """What `keep_question_home` wrote of a question's place; empty for any other folder."""
    if home.parent.name != "questions":
        return {}
    try:
        record = json.loads(read_replaced(home.with_suffix(".project")))
        ours = question_home(Path(record["project"]), home.parents[1]) == home
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    return record if ours else {}


def project_asked_in(workspace: Path) -> Path | None:
    """The project whose questions this workspace holds, or held until its first work; None for a
    workspace that a project or a person made."""
    record = _question_record(workspace)
    return Path(record["project"]) if record else None


def taken_over_by(home: Path) -> Path | None:
    """The workspace that took over what a question's place held, or is taking it over; None while
    the place holds it."""
    if not (taken := _question_record(home).get("taken_over_by")):
        return None
    workspace = Path(taken[-1])
    stands = (workspace / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file()
    return workspace if stands or (workspace / ARRIVING).is_dir() else None


def held_questions_of(place: Path, workspace: Path) -> bool:
    """Whether this very workspace took over what a question's place held, itself lost since or
    not; a copy of it did not."""
    return str(resolved_path(workspace)) in _question_record(place).get("taken_over_by", ())


def question_homes(project: Path) -> tuple[Path, ...]:
    """Where a question's workspace of this project may stand: in this process's data root, in the
    project's own that a Windows Codex start and a bare `serve` take, and, for a process that took
    that one, in the user's, which every other app has."""
    own = project_data_root(project / "workspaces" / "my-research", project)
    roots = [data_root().resolve(), *([] if own is None else [own.resolve()])]
    if own is not None and roots[0] == roots[1]:
        roots.append(users_data_root().resolve())
    return tuple(question_home(project, root) for root in dict.fromkeys(roots))


def questions_of(project: Path) -> Path | None:
    """The one place that holds what a project was asked and no workspace took over whole."""
    return next(
        (
            home
            for home in question_homes(project)
            if (home / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file() or (home / LEAVING).is_file()
        ),
        None,
    )


def project_of(workspace: Path) -> Path:
    """The project a workspace is laid out in: the folder above it, or above its `workspaces`."""
    above = resolved_path(workspace).parent
    return above.parent if above.name == "workspaces" else above


def project_data_root(workspace: Path, project: Path) -> Path | None:
    """The data root a Windows Codex start gives a workspace not yet bound to one: the opened
    project's own `alphalattice-data`, when the workspace sits inside the project (neither the
    project itself nor inside that root) and the root is reached through no link; else None,
    and the ordinary default applies."""
    project = project.resolve()
    target = resolved_path(workspace)
    local = project / "alphalattice-data"
    if (
        workspace_in_project(target, project)
        and not target.is_relative_to(path_spelling(local))
        and resolved_path(local) == path_spelling(local)
    ):
        return local
    return None


RESEARCH_WORKSPACE_RECORD: Final = PurePosixPath(".alphalattice/research-workspace.json")
"""The project's one record of its research workspace, written when its first use completes."""
_RECORD_SCHEMA: Final = "alphalattice.research-workspace.v1"
RECORD_UNREADABLE: Final = "local_client.research_workspace_record_unreadable"


def _record_path(project: Path, *paths: Path) -> Path:
    """The record's path in the project's own metadata folder, the folder and `paths` beside the
    record reached through no link.

    Raises:
        ValueError: `local_client.research_workspace_record_unreadable`: a link or junction would
            take the record outside the project.
    """
    path = project / RESEARCH_WORKSPACE_RECORD
    linked = (p for p in (path.parent, path, *paths) if p.is_symlink() or p.is_junction())
    if next(linked, None) is not None or not resolved_path(path).is_relative_to(
        path_spelling(project)
    ):
        raise ValueError(RECORD_UNREADABLE)
    return path


def record_research_workspace(project: Path, workspace: Path) -> None:
    """Record `workspace` as the project's research workspace, relative to the project, so a
    later session on either host serves it (`recorded_research_workspace`); nothing outside the
    project is recorded, nor written through a link out of its metadata folder."""
    project, workspace = project.resolve(), workspace.resolve()
    if not workspace_in_project(workspace, project):
        return
    staged = (project / RESEARCH_WORKSPACE_RECORD).with_name(
        f".research-workspace.json.{os.getpid()}.tmp"
    )
    try:
        path = _record_path(project, staged)
    except ValueError:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    named = path_spelling(workspace).relative_to(path_spelling(project)).as_posix()
    staged.write_text(json.dumps({"schema": _RECORD_SCHEMA, "workspace": named}), "utf-8")
    replace_with_retry(staged, path)  # whole or absent; each reader checks its completion
    keep_release_files(project)


def keep_release_files(project: Path) -> None:
    """Keep the running release's two runtime files beside the project's record, where the
    hosts' server start finds them by sha256, so a later session starts with the network away.

    Only a project with a record gets them, only from an installed wheel (a checkout holds
    none), and never through a link out of its metadata folder. A file that cannot be kept
    costs the next session a download, never this one its server.
    """
    project, root = project.resolve(), resolve_playpen_root(Path(__file__))
    if root.name != "_runtime":
        return
    for name in ("runtime-requirements.txt", "runtime-overrides.txt"):
        kept = (project / RESEARCH_WORKSPACE_RECORD).with_name(f"alphalattice-{name}")
        staged = kept.with_name(f".{kept.name}.{os.getpid()}.tmp")
        with contextlib.suppress(OSError, ValueError):
            if not _record_path(project, kept, staged).is_file():
                return
            data = (root / "config/release" / name).read_bytes()
            if not kept.is_file() or kept.read_bytes() != data:
                staged.write_bytes(data)
                replace_with_retry(staged, kept)


def recorded_research_workspace(project: Path) -> Path | None:
    """The research workspace the project's record names, None when it holds none.

    Raises:
        ValueError: `local_client.research_workspace_record_unreadable`: the record is not one this
            product wrote, names a folder outside the project, or is reached through a link.
    """
    project = project.resolve()
    try:
        data = _record_path(project).read_bytes()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise ValueError(RECORD_UNREADABLE) from error
    try:
        document = json.loads(data)
    except (ValueError, RecursionError):
        document = None
    named = document.get("workspace") if isinstance(document, dict) else None
    if not isinstance(named, str) or document != {"schema": _RECORD_SCHEMA, "workspace": named}:
        raise ValueError(RECORD_UNREADABLE)
    workspace = (project / named).resolve()
    if not workspace_in_project(workspace, project):
        raise ValueError(RECORD_UNREADABLE)
    return workspace


def held_serve_data_root(workspace: Path, project: Path) -> Path | None:
    """Select the data root a held start uses, preserving an existing workspace's binding."""
    recorded = recorded_data_root(workspace)
    if recorded is None:
        return project_data_root(workspace, project)
    root = Path(recorded)
    if not root.is_dir():
        # Refuse before serve, whose ordinary resolution can relocate a missing root.
        raise WorkspaceDataRootRefusal("research_workspace.data_root_missing", recorded)
    return root


def resolve_workspace_data_root(
    recorded: str | None, *, require_matching_override: bool = True
) -> tuple[Path, bool]:
    """Resolve the process override and the workspace's recorded root before using either.

    Return the chosen folder and whether relocation must be recorded by the manifest owner. An
    override that differs from a recorded folder still there is refused, or with
    `require_matching_override` off, or where the program only inferred it, gives way to it.
    """
    override = process_config().public.get(DATA_ROOT_ENV)
    chosen = (
        Path(absolute_data_root(override, DATA_ROOT_ENV)).resolve()
        if override is not None
        else None
    )
    if recorded is None:
        if chosen is not None:
            return chosen, False
        if os.name == "nt":
            _refuse_redirected_appdata()
        return data_root().absolute(), False
    original = Path(absolute_recorded_data_root(recorded))
    if original.is_absolute() and original.is_dir():
        original = original.resolve()
        named = require_matching_override and process_config().named(DATA_ROOT_ENV)
        if named and chosen is not None and chosen != original:
            raise WorkspaceDataRootRefusal("research_workspace.data_root_conflict", recorded)
        return original, False
    if chosen is None:
        raise WorkspaceDataRootRefusal("research_workspace.data_root_missing", recorded)
    return chosen, not original.is_absolute() or chosen != original.resolve()


def apply_data_root_option(arguments: list[str]) -> list[str]:
    """Apply a global `--data-root <dir>` as this process's data root, before the thin path or
    any owner reads it, and return the line without it; the Host and every child inherit it as
    ALPHALATTICE_DATA_ROOT. A later option wins, and every one leaves the line so no parser
    meets one it would not apply. A missing, empty, option-like or relative value, or an
    ALPHALATTICE_DATA_ROOT that is set but names no absolute folder, is refused by name
    (`DataRootInvalid`) before any command runs, on the thin and the full path alike."""
    kept: list[str] = []
    chosen = None
    rest = iter(arguments)
    for argument in rest:
        if argument == "--":
            kept += [argument, *rest]
            break
        name, equal, value = argument.partition("=")
        if name != DATA_ROOT_OPTION:
            kept.append(argument)
            continue
        chosen = absolute_data_root(value if equal else next(rest, ""), DATA_ROOT_OPTION)
    if chosen is None:
        if (inherited := process_config().public.get(DATA_ROOT_ENV)) is not None:
            absolute_data_root(inherited, DATA_ROOT_ENV)
        return arguments
    declare(Change("data-root-option", {DATA_ROOT_ENV: chosen}), native=True)
    return kept


def hand_on_launch() -> None:
    """Hand this process's uvx launch (`own_launch`) to every process it starts, as
    `LAUNCH_SETTING`, so a Host it starts, attached or detached, offers commands that start
    with the person's line once this launcher has gone. Any other installation hands on none."""
    launch = own_launch()
    if launch and not process_config().public.get(LAUNCH_SETTING):
        declare(Change("uvx-launch", {LAUNCH_SETTING: json.dumps(list(launch))}), native=True)


def command_prefix(
    *,
    portable: bool = False,
    environment: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    action: tuple[str, ...] = (),
    tool: bool = False,
) -> tuple[str, ...]:
    """Return the command that starts the running program: its name where this process's shell, or
    the shell whose `environment` and `cwd` a forwarded command carries, finds that very program
    by it, else its whole path. Another installation's command may stand on any PATH, and be dead.
    A bundled action uses the same installed tool as its role's permission, and ``tool`` asks for
    that tool's command in the shell, whichever program runs."""
    if portable:
        return ("alphalattice",)
    response = RELEASE_ROUTE_COMMANDS.get()
    if action or (response is not None and response.agent):
        return (*bundle_route_command(), *action)
    values = process_config().public if environment is None else environment
    search = None if environment is None else environment.get("PATH")
    forwarded = None if environment is None else _forwarded_launch(values.get(LAUNCH_SETTING))
    launch = own_launch() if environment is None else forwarded
    kind = installation() if environment is None else values.get(INSTALLATION_SETTING)
    if launch is None and kind == "uvx":  # a uvx line not repeated: its environment's command
        found = shutil.which("alphalattice", path=search)
        launch = (str(Path(found).absolute()),) if found else None
    if launch is not None:
        return launch
    named = _tool(values, search, cwd)
    return named if tool else _running(named, search)


def own_launcher() -> Path:
    """Where the running installation's own command stands, beside its interpreter."""
    name = "alphalattice.exe" if os.name == "nt" else "alphalattice"
    return Path(sys.executable or "").with_name(name)


def _running(named: tuple[str, ...], search: str | None) -> tuple[str, ...]:
    """`named` where it starts the running program, else that program's own launcher; an
    installation that has none, as a bare interpreter's, keeps the name."""
    own = own_launcher()
    found = shutil.which(named[0], path=search)
    if not own.is_file() or (found is not None and _same_program(Path(found), own)):
        return named
    return (str(own.absolute()),)


def _same_program(found: Path, own: Path) -> bool:
    """Whether a command starts the program `own` does: uv links it on POSIX and copies it on
    Windows, where the file names its interpreter."""
    try:
        return found.samefile(own) or filecmp.cmp(found, own, shallow=False)
    except OSError:
        return False


class BundleLauncherUnavailable(ValueError):
    """The installation's launcher path and the reason it could not be verified."""

    def __init__(self, launcher: Path, reason: str) -> None:
        """Name the installation's launcher and its failed check."""
        super().__init__("local_client.bundle_launcher_unavailable")
        self.launcher = launcher
        self.reason = reason


def bundle_route_command() -> tuple[str, ...]:
    """Format bundled routes with the launcher already verified for this response."""
    response = RELEASE_ROUTE_COMMANDS.get()
    if response is None:
        return bundle_tool_command()
    if response.launcher is None:
        response.launcher = bundle_tool_command()
    return response.launcher


def bundle_tool_command() -> tuple[str, ...]:
    """Use only the console launcher proved by the serving installation's RECORD."""
    interpreter = Path(sys.executable or "")
    launcher = own_launcher()
    if not interpreter.is_absolute() or not interpreter.is_file():
        raise BundleLauncherUnavailable(launcher, "INTERPRETER_UNAVAILABLE")
    try:
        record = _install_record(launcher)
        matches = record is not None and verified_install_file(launcher, *record)
        if not matches:
            launcher.lstat()  # distinguish a missing or unreadable file from a RECORD mismatch
    except FileNotFoundError:
        raise BundleLauncherUnavailable(launcher, "LAUNCHER_MISSING") from None
    except OSError:
        raise BundleLauncherUnavailable(launcher, "LAUNCHER_UNREADABLE") from None
    except ValueError:
        raise BundleLauncherUnavailable(launcher, "LAUNCHER_RECORD_UNAVAILABLE") from None
    if record is None:
        raise BundleLauncherUnavailable(launcher, "LAUNCHER_RECORD_UNAVAILABLE")
    if not matches:
        raise BundleLauncherUnavailable(launcher, "LAUNCHER_MISMATCH")
    if not os.access(launcher, os.X_OK):
        raise BundleLauncherUnavailable(launcher, "LAUNCHER_NOT_EXECUTABLE")
    return (str(launcher),)


@functools.lru_cache(maxsize=1)
def _install_record(launcher: Path) -> tuple[str, int] | None:
    """Read the serving interpreter's recorded launcher checksum and size."""
    roots = list(dict.fromkeys((get_path("purelib"), get_path("platlib"))))
    distribution = next(
        iter(importlib.metadata.distributions(name="alphalattice", path=roots)), None
    )
    files = (distribution.files or ()) if distribution is not None else ()
    record = next(
        (
            row
            for row in files
            if row.name == launcher.name and Path(os.path.abspath(row.locate())) == launcher
        ),
        None,
    )
    if record is None or record.hash is None or record.hash.mode != "sha256" or record.size is None:
        return None
    return record.hash.value, record.size


def tool_command() -> tuple[str, ...]:
    """The tool-installed command alone, with no launch or data root, for shipped allowlists."""
    return _tool(process_config().public, None, None)


def _tool(values: Mapping[str, str], search: str | None, cwd: Path | None) -> tuple[str, ...]:
    if "UV_RUN_RECURSION_DEPTH" not in values and shutil.which("alphalattice", path=search):
        return ("alphalattice",)
    if shutil.which("uv", path=search) is not None:
        command = shutil.which("alphalattice", path=str(tool_bin(values, cwd or Path.cwd())))
        if command:
            return (str(Path(command).absolute()),)
    return ("alphalattice",)


def _forwarded_launch(value: str | None) -> tuple[str, ...] | None:
    """A forwarded command's launch (`LAUNCH_SETTING`): a nonempty JSON list of strings, else
    none, so an unreadable value, or one an argument of which may carry a credential
    (`carries_credential`), names the tool-installed command."""
    try:
        launch = json.loads(value) if value else None
    except ValueError:
        return None
    if isinstance(launch, list) and launch and all(isinstance(p, str) and p for p in launch):
        return None if any(map(carries_credential, launch)) else tuple(launch)
    return None


def tool_bin(environment: Mapping[str, str], cwd: Path) -> Path:
    """uv's tool executable directory, the one `uv tool dir --bin` names, read without starting
    uv: UV_TOOL_BIN_DIR, then XDG_BIN_HOME, then the bin beside XDG_DATA_HOME, then the home's
    .local/bin (uv's storage reference, "Tool executables" and "Executable directory"). As uv
    reads them, a nonempty UV_TOOL_BIN_DIR may be relative, to the caller's `cwd`, while an XDG
    setting counts only when absolute."""
    override = environment.get("UV_TOOL_BIN_DIR")
    if override:
        return Path(os.path.abspath(cwd / override))
    for name in ("XDG_BIN_HOME", "XDG_DATA_HOME"):
        value = environment.get(name)
        if value and Path(value).is_absolute():
            return Path(value).parent / "bin" if name == "XDG_DATA_HOME" else Path(value)
    home = environment.get("USERPROFILE" if os.name == "nt" else "HOME")
    return Path(home if home else Path.home(), ".local", "bin")


def uv_cache(environment: Mapping[str, str], cwd: Path) -> Path:
    """uv's cache, the folder `uv cache dir` names where no file of uv's sets another, read
    without starting uv: UV_CACHE_DIR, then `%LOCALAPPDATA%/uv/cache` on Windows, and elsewhere uv's
    folder in XDG_CACHE_HOME, by default `~/.cache` (uv's storage reference, "Cache directory")."""
    if override := environment.get("UV_CACHE_DIR"):
        return Path(os.path.abspath(cwd / override))
    if os.name == "nt":
        local = environment.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local, "uv", "cache")
    shared = environment.get("XDG_CACHE_HOME", "")
    home = environment.get("HOME") or str(Path.home())
    return Path(shared if Path(shared).is_absolute() else Path(home, ".cache"), "uv")
