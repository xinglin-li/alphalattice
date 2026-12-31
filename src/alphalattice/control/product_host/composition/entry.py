"""Compose the root CLI, Local Web and model sandbox for both runtime legs."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from alphalattice.capabilities.domain_contracts.project_layout import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    RESEARCH_WORKSPACE_RECORD,
    DataRootInvalid,
    WorkspaceDataRootRefusal,
    apply_data_root_option,
    command_prefix,
    hand_on_launch,
    manifest_workspace_id,
    project_data_root,
    recorded_workspace,
    resolve_playpen_root,
    resolve_workspace_data_root,
    restored_and_unopened,
)
from alphalattice.kernel import storage
from alphalattice.kernel.config import (
    DATA_ROOT_ENV,
    Change,
    agent_app,
    data_root,
    declare,
    override,
)
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.files import path_spelling, resolved_path

if TYPE_CHECKING:
    from alphalattice.protocols.plugin_contract.agent_host import HostProfile


def _agent_host_profile(name: str) -> HostProfile:
    from alphalattice.control.product_host.plugins.registry import (  # lazy: native CLI
        agent_host_profile,
    )

    return agent_host_profile(name)


def serve(arguments: list[str]) -> int:
    """Bind the installed serve command to the Host's launch owner."""
    from alphalattice.control.product_host.serving import (  # lazy: CLI serve
        serve_profile,
    )

    return serve_profile(
        arguments,
        require_log_schema=_require_data_root_log_schema,
        refuse_copied_workspace=workspace_copied_from,
        install_storage_driver=_install_storage_driver,
    )


def restore(
    workspace: Path,
    target: Path,
    *,
    workspace_id: str | None,
    generation_hash: str | None,
    root: Path | None,
) -> dict[str, object]:
    """Restore one workspace backup from the backup root alone, with no Host."""
    _install_storage_driver()
    from alphalattice.control.product_host.storage.backup import restore_from_root

    _bound_module(restore_from_root.__module__)
    return restore_from_root(
        workspace, target, workspace_id=workspace_id, generation_hash=generation_hash, root=root
    )


def return_root(
    workspace: Path, named: Path | None, *, confirm: str | None, said: str | None, asked: str | None
) -> dict[str, object]:
    """Put the workspace's data root back to the approved backup from before the upgrade."""
    _install_storage_driver()
    from alphalattice.control.product_host.storage.backup import (  # lazy: this command only
        default_backup_root,
    )
    from alphalattice.foundation.data_layer.root_return import (  # lazy: as above
        RootReturnError,
        return_data_root,
    )
    from alphalattice.interface.local_application.failure_codes import (  # lazy: failed return
        public_failure,
    )
    from alphalattice.interface.local_application.message_catalog import filled  # lazy: as above
    from alphalattice.interface.local_application.request_offers import (  # lazy: as above
        join,
        shell,
    )
    from alphalattice.interface.local_application.thin_cli import (  # lazy: the return's Host
        HostStartOutcome,
        recover_host_after_stop,
        stop_host_of,
    )

    _bound_module(return_data_root.__module__)
    recorded, _identity = recorded_workspace(workspace)
    root = Path(recorded) if recorded else data_root()
    stopped: tuple[Path, str] | None = None

    def stop_requested(owner: Path, instance: str) -> None:
        nonlocal stopped
        stopped = (owner, instance)

    try:
        answer: dict[str, object] = return_data_root(
            root,
            default_backup_root("machine"),
            named,
            confirm=confirm,
            said=said,
            asked=asked,
            stop=partial(stop_host_of, root, stop_requested),
        )
    except (RuntimeError, ValueError, OSError) as error:
        original = error.original if isinstance(error, RootReturnError) else None
        used = list(error.in_use_by) if isinstance(error, RootReturnError) else []
        written = error.written if isinstance(error, RootReturnError) else None
        if stopped is None and original is None and not used and written is None:
            raise
        refused: dict[str, object] = {
            "status": "REFUSED",
            "failure_code": public_failure(error, "data_root_return.failed"),
        }
        if original is not None:
            refused["original_path"] = str(original)
        if used:
            refused["in_use_by"] = used
        if written is not None:
            refused["written"] = written
        if stopped is None:
            return refused
        owner, departing = stopped
        recovery = {"status": "RESTART_REQUIRED"}
        with (
            suppress(RuntimeError, ValueError, OSError),
            override(Change("return-host-recovery", {DATA_ROOT_ENV: str(root)})),
        ):
            started = recover_host_after_stop(root, owner, departing)
            if started is HostStartOutcome.READY:
                recovery["status"] = "RESTARTED"
            elif started is HostStartOutcome.REUSED:
                recovery["status"] = "SERVING"
        if recovery["status"] == "RESTART_REQUIRED":
            recovery["command"] = join(
                [
                    *command_prefix(),
                    "--workspace",
                    str(owner),
                    "serve",
                    "--data-root",
                    str(root),
                    "--no-browser",
                ],
                shell(),
                native=True,
            )
        return refused | {"host_recovery": recovery}
    if "confirm" in answer:  # else a return that was cut has ended on the yes it had
        slots = {"root": answer["data_root"], "until": answer["backup_until"]}
        answer["question"] = {
            "en": filled("data_root_return.question", slots, locale="en"),
            "zh-CN": filled("data_root_return.question", slots, locale="zh-CN"),
        }
    if "note_kept_in" in answer:
        slots = {"path": answer["note_kept_in"]}
        answer["note"] = {
            "en": filled("data_root_return.note_kept", slots, locale="en"),
            "zh-CN": filled("data_root_return.note_kept", slots, locale="zh-CN"),
        }
    return answer


def sandbox(workspace: Path, model_id: str, *, study: Path | None, keep: bool) -> dict[str, object]:
    """Try an agent's model on a copy of the workspace, at rest, and record the trial (EX).

    Its saved-object readback is shared with the checkout verification probe. Its numerical
    libraries hold the workspace's native ceiling, as a Host's do.
    """
    from alphalattice.control.product_host.serving import (  # lazy: native ceiling
        prepare_native_threads,
    )

    prepare_native_threads(workspace)
    _install_storage_driver()
    from .model_sandbox import run_sandbox  # lazy: a CLI call that sends no trial loads no store

    _bound_module(run_sandbox.__module__)
    answer: dict[str, object] = run_sandbox(workspace, model_id, study=study, keep=keep)
    return answer


def plugin(
    workspace: Path, command: tuple[str, str], name: str, **chosen: Any
) -> dict[str, object]:
    """Write or check a workspace's own code, with no Host and no confirmation: a plugin
    (`plugin new`, `plugin library`, `plugin record`, `plugin verify`), a strategy or a model
    (`strategy new`, `model check`)."""
    if command[0] in {"strategy", "model"}:
        return _own_file(workspace, command, name, **chosen)
    from alphalattice.control.product_host.plugins.authoring import (  # lazy: a plugin call only
        library_plugin,
        new_plugin,
        record_plugin,
        verify_plugin,
    )

    _bound_module(new_plugin.__module__)
    runs: dict[str, Callable[..., dict[str, object]]] = {
        "new": new_plugin,
        "library": library_plugin,
        "record": record_plugin,
        "verify": verify_plugin,
    }
    answer: dict[str, object] = runs[command[1]](workspace, name, **chosen)
    return answer


def _own_file(
    workspace: Path, command: tuple[str, str], name: str, **chosen: Any
) -> dict[str, object]:
    """Write or check a strategy's file or a model's. A model's name stands for one model alone:
    one the product has is refused. A check of what somebody handed over says what it needs."""
    if command == ("strategy", "check"):
        from alphalattice.control.task_control import handed_over  # lazy: as below

        _bound_module(handed_over.__name__)
        if (told := handed_over.what_to_bring(name, workspace)) is not None:
            return told if "question" in told else _what_to_bring(told)
    from alphalattice.capabilities.alpha_modeling.catalog import (  # lazy: its call
        build_installed_alpha_model_catalog,
    )
    from alphalattice.control.task_control import (  # lazy: as above
        model_authoring,
        strategy_authoring,
    )
    from alphalattice.foundation.feature_engine.catalog.contracts import (  # lazy: as above
        FeatureCatalog,
    )
    from alphalattice.interface.local_application.message_catalog import (  # lazy: as above
        factor_named,
    )

    from .research_workspace import named_workspace_id  # lazy: as above

    noun, verb = command
    _bound_module(model_authoring.__name__, strategy_authoring.__name__)
    named_workspace = named_workspace_id(workspace)
    if named_workspace is None:
        return {
            "status": "FAILED",
            noun: name,
            "failed": {
                "code": f"{noun}_new.workspace_absent",
                "what": "This folder has no research workspace manifest",
                "change": "If it contains files, move them to a safe location first.",
            },
            "next_action": "SERVE_A_RESEARCH_WORKSPACE",
        }
    factors = {
        each.factor_id: (
            f"{factor_named(each.factor_id)} Formula: {each.formula} "
            f"Return convention: {each.return_convention}"
        )
        for each in FeatureCatalog.load().factors
    }
    if noun == "model" and name in build_installed_alpha_model_catalog().adapter_ids:
        raise ValueError(f"model_new.name_taken:{name}")
    rule = chosen.pop("rule", None)
    if rule is not None:
        with _its_tables(workspace) as (own, root, ident):
            held = {"root": root, "ident": ident}
            if "weight" in rule:
                return dict(own.new_by_positions(workspace, name, factors, **rule, **held))
            return dict(own.new_by_rule(workspace, name, factors, own.Rule(**rule), **held))
    if verb == "new":
        written = model_authoring.new_model if noun == "model" else strategy_authoring.new_strategy
        return dict(written(workspace, name, factors, **chosen))
    if noun == "model":
        return dict(model_authoring.check_model_file(workspace, name, factors))

    def bind(file: Any) -> dict[str, str]:
        with _its_tables(workspace) as (own, root, ident):
            return dict(own.bound_now(root, ident, file))

    answer = dict(strategy_authoring.check_strategy(workspace, name, factors, bind=bind))
    if answer["status"] == "PASSED":
        from alphalattice.control.product_host.research_authoring import (  # lazy: after check
            earlier_strategy_tries,
        )
        from alphalattice.foundation.data_layer.root import data_root  # lazy: a passed file check

        answer["tried_before"] = earlier_strategy_tries.tried_before_check(
            data_root(), named_workspace, str(answer["universe"])
        )
    return answer


def _what_to_bring(told: dict[str, Any]) -> dict[str, object]:
    """What a strategy seen elsewhere needs, in the language spoken."""
    from alphalattice.interface.local_application.cli_contract import (  # lazy: its call
        worded,
    )

    needs = [
        {
            "kind": one["kind"],
            "bring": str(worded(f"strategy_check.bring_{one['bring']}")),
        }
        for one in told["needs"]
    ]
    claimed = {"claim": str(worded("strategy_check.bring_claim"))} if "claim" in told else {}
    return told | claimed | {"needs": needs}


@contextmanager
def _its_tables(workspace: Path) -> Iterator[tuple[Any, Path, str]]:
    """The owner of what a strategy reads of kept tables, with the root and the workspace whose
    tables they are, for a command with no Host."""
    from .research_workspace import named_workspace_id  # lazy: as above

    _install_storage_driver()
    with workspace_read_binding(workspace):
        from alphalattice.control.product_host.strategies import (  # lazy: as above
            kept_tables,
        )

        _bound_module(kept_tables.__name__)
        yield kept_tables, data_root(), str(named_workspace_id(workspace))


def _install_storage_driver() -> None:
    """The process's DuckDB driver, installed in the storage port before the CLI or Host opens a
    file; the thin path above loads no DuckDB."""
    from alphalattice.control.workspace_runtime import reader_threads  # lazy: past the thin path

    storage.install_driver(reader_threads.DRIVER)
    _bound_module(reader_threads.__name__)


def _bound_module(*names: str) -> None:
    """Name them for the full CLI's profile. A thin command never loaded it, so it records none."""
    profile = sys.modules.get("alphalattice.interface.local_application.cli_profile")
    if profile is not None:
        profile.note_loaded(*names)


def _open_tryout_workspace(
    cwd: Path, requested: Path | None, *, bind: Callable[[Path], object]
) -> Path:
    """Open the selected workspace with the same data-root binding as serve."""
    from alphalattice.interface.local_application.failure_codes import (  # lazy: tryout command
        LocalResearchClientError,
        public_failure,
    )
    from alphalattice.interface.local_application.native_bridge import (  # lazy: tryout command
        NativeBridgeError,
        session_project,
    )

    from .research_workspace import (  # lazy: the trial command selects a sealed workspace
        initialize_research_workspace,
        read_research_workspace_manifest,
        select_tryout_workspace,
    )

    cwd = cwd.resolve()
    try:
        project = session_project(cwd, None)
    except NativeBridgeError:
        project = cwd.parent.parent if cwd.parent.name == "workspaces" else cwd
    if requested is not None:
        requested = Path(os.path.abspath(cwd / requested))
    try:
        workspace = select_tryout_workspace(project, requested)
        bind(workspace)
        initialize_research_workspace(workspace, purpose="TRYOUT")
        if read_research_workspace_manifest(workspace).purpose != "TRYOUT":
            raise ValueError("tryout.first_use_workspace")
    except WorkspaceDataRootRefusal:
        raise
    except (OSError, ValueError, RuntimeError) as error:
        code = public_failure(error, "research_workspace.manifest_unreadable")
        if code == "tryout.first_use_workspace":
            raise LocalResearchClientError("tryout.first_use_workspace") from error
        raise WorkspaceDataRootRefusal(code) from error
    return workspace


def main(argv: list[str] | None = None) -> int:
    """Run the declared command and return its exit status: one command, which makes one Host
    start attempt whichever path reaches it (`thin_cli.one_command`)."""
    line = sys.argv[1:] if argv is None else argv
    if line in (["--version"], ["-V"]):
        from importlib import metadata  # lazy: version flags

        try:
            version = metadata.distribution("alphalattice").version
        except metadata.PackageNotFoundError:
            stderr = sys.stderr  # noqa: TID251  # standalone version has no client streams
            print("alphalattice: installed distribution metadata is unavailable", file=stderr)
            return 1
        print(f"alphalattice {version}")
        return 0

    from alphalattice.interface.local_application import thin_cli  # lazy: version needs no client

    line = serve_defaults(meant_workspace(line))
    example = thin_cli.opens_example(line)
    if not example:
        thin_cli.name_the_folders_session()
    with thin_cli.one_command():
        return _run(line, example=example, thin=argv is None)


SERVE_WORKSPACE = "./alphalattice-workspace"
SERVE_DATA_ROOT = "alphalattice-data"


def _workspace_near(here: Path) -> bool:
    """Whether `here` lies in a workspace, records one, or holds another than the one bare `serve`
    makes: a manifest in the folder or above it, in a folder of it, or in a folder of `workspaces`.
    A folder that cannot be listed counts as holding one, so nothing is made in it, and so does one
    whose own two names lead elsewhere by a link."""
    own, named = here / Path(SERVE_WORKSPACE).name, [here, *here.parents]
    try:
        if any(
            resolved_path(path) != path_spelling(path) for path in (own, here / SERVE_DATA_ROOT)
        ):
            return True
        for shelf in filter(Path.is_dir, (here, here / "workspaces")):
            with os.scandir(shelf) as entries:
                named += [Path(item.path) for item in entries if item.is_dir()]
    except OSError:
        return True
    return (here / RESEARCH_WORKSPACE_RECORD).is_file() or any(
        (folder / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file() for folder in named if folder != own
    )


def meant_workspace(line: list[str]) -> list[str]:
    """`--workspace <folder>`, where the folder is no workspace and one alone stands in it, names
    that one; any other line is the line as typed."""
    for at, item in enumerate(line):
        option, equals, value = item.partition("=")
        if option != "--workspace" or (not equals and at + 1 == len(line)):
            continue
        folder = Path(value if equals else line[at + 1])
        if not folder.is_dir() or (folder / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file():
            return line
        from alphalattice.interface.local_application.host_lookup import (  # lazy: a folder named
            standing_workspaces,
        )

        standing = standing_workspaces(folder)
        if len(standing) != 1:
            return line
        return [*line[:at], option, str(standing[0]), *line[at + (1 if equals else 2) :]]
    return line


def serve_defaults(line: list[str]) -> list[str]:
    """`serve` alone in a folder that holds or lies in no workspace names its own: the workspace
    `./alphalattice-workspace` and, unless a data root is given or set, the data root
    `./alphalattice-data`, both made there at the first start (the release's install line names
    the same two). A folder with a workspace in it or above it, a line naming a workspace, or a
    line that is not `serve` is the line as typed."""
    if not line or line[0] != "serve":
        return line
    if any(item == "--workspace" or item.startswith("--workspace=") for item in line):
        return line
    here = Path.cwd().resolve()
    if _workspace_near(here):
        return line
    if DATA_ROOT_ENV not in process_config().public and not any(
        item == "--data-root" or item.startswith("--data-root=") for item in line
    ):
        declare(
            Change("serve-default-data-root", {DATA_ROOT_ENV: str(here / SERVE_DATA_ROOT)}),
            native=True,
        )
    return ["--workspace", SERVE_WORKSPACE, *line]


def _require_data_root_log_schema(root: Path) -> None:
    """Read the log format before a workspace or Host can write."""
    from alphalattice.capabilities.data.errors import DataError  # lazy: Host format refusal
    from alphalattice.foundation.data_layer.root import require_log_schema  # lazy: Host log

    _bound_module(DataError.__module__, require_log_schema.__module__)
    log = root / "machine" / "log.sqlite"
    if log.is_file():
        try:
            require_log_schema(log)
        except DataError as error:
            raise WorkspaceDataRootRefusal(
                error.failure.code,
                None,
                detail=str(error),
                next_action="USE_THE_ORIGINAL_RELEASE_OR_START_A_FRESH_DATA_ROOT",
            ) from error


def workspace_copied_from(
    workspace: Path, root: Path, *, starts: bool = True, identity: str | None = None
) -> Path | None:
    """The workspace that `workspace` is a copied folder of: the folder this data root's log last
    saw its id open in, when that is another folder, still there and still holding the id. None
    for the workspace itself under any spelling, and for a renamed, moved or restored one.

    A command that `starts` a Host is refused in a copy, and where the log cannot say. A caller
    that read the manifest passes the `identity` it names, so a command reads it once."""
    identity = identity or manifest_workspace_id(workspace)
    if identity is None or restored_and_unopened(workspace):
        return None
    import sqlite3  # lazy: a command that names a workspace

    from alphalattice.foundation.data_layer.root import last_opened_folder  # lazy: Host log

    _bound_module(last_opened_folder.__module__)
    try:
        folder = last_opened_folder(root, identity)
    except sqlite3.Error as error:
        if not starts:
            return None
        with suppress(sqlite3.Error):
            _require_data_root_log_schema(root)  # another release's log has its own refusal
        raise WorkspaceDataRootRefusal(
            "data_layer.log_unavailable",
            detail=f"the log at {root} did not open ({error}); restore it from its last backup",
            next_action="RESTORE_THE_DATA_ROOT_FROM_ITS_LAST_BACKUP",
        ) from error
    if folder is None:
        return None
    original = Path(folder)
    try:
        if original.samefile(workspace) or manifest_workspace_id(original) != identity:
            return None
    except OSError:  # its folder, or the drive that held it, is gone
        return None
    if starts:
        raise WorkspaceDataRootRefusal(
            "research_workspace.copy_of_an_open_workspace", copied=(workspace.resolve(), original)
        )
    return original


def _bind_workspace_data_root(
    workspace: Path,
    for_first_use: bool = False,
    *,
    named: bool,
    copy: Literal["refuse", "read", "take"] = "refuse",
) -> Path | None:
    """Bind the same root for the caller, endpoint lookup and the Host it starts. A root that
    differs from the recorded one is refused, `named` by the command or only inherited; one a
    restored folder inherits gives way until the folder's first open.

    A copied folder is refused before a relocation is written or a Host looked up. A command that
    only reads one is given the workspace it was copied from, and writes nothing in the copy: a
    moved root is bound for the read alone. One that takes the copy over, on the person's yes,
    binds it as any workspace."""

    def copied_from(root: Path) -> Path | None:
        if copy == "take":
            return None
        return workspace_copied_from(workspace, root, starts=copy == "refuse", identity=identity)

    recorded, identity = recorded_workspace(workspace, for_first_use=for_first_use)
    environ = process_config().public
    if recorded is None and os.name == "nt" and DATA_ROOT_ENV not in environ:
        # The normal root read stays on the thin client path.
        from alphalattice.interface.local_application.cli_contract import (  # lazy: fresh Codex
            agent_session,
        )

        session = agent_session(environ)
        if session is not None and agent_app(session[0]).behavior.workspace_binding:
            local = project_data_root(workspace, Path.cwd())
            if local is not None:
                original = copied_from(local)
                declare(Change("workspace-data-root", {DATA_ROOT_ENV: str(local)}), native=True)
                return original
    chosen, relocate = resolve_workspace_data_root(
        recorded, require_matching_override=named or not restored_and_unopened(workspace)
    )
    original = copied_from(chosen)
    if recorded is None:
        return original
    if relocate and original is None:
        from .research_workspace import relocate_workspace_data_root  # lazy: only relocation writes

        _bound_module(relocate_workspace_data_root.__module__)
        before, after = relocate_workspace_data_root(workspace, admit=_require_data_root_log_schema)
        if before != after:
            from alphalattice.interface.local_application.cli_contract import (  # lazy: relocation
                worded,
            )

            notice = str(worded("research_workspace.data_root_relocated.detail"))
            print(notice.format(before=before, after=after), file=sys.stderr)  # noqa: TID251
    if process_config().public.get(DATA_ROOT_ENV) != str(chosen):
        declare(Change("workspace-data-root", {DATA_ROOT_ENV: str(chosen)}), native=True)
    return original


@contextmanager
def workspace_read_binding(workspace: Path) -> Iterator[None]:
    """Carry a workspace's root into one read and its Host launch without relocating it."""
    recorded, identity = recorded_workspace(workspace)
    root, relocate = resolve_workspace_data_root(
        recorded, require_matching_override=not restored_and_unopened(workspace)
    )
    if relocate:
        raise WorkspaceDataRootRefusal("research_workspace.data_root_missing", recorded)
    workspace_copied_from(workspace, root, identity=identity)
    with override(Change("workspace-data-root", {DATA_ROOT_ENV: str(root)})):
        yield


def run_line(line: list[str]) -> int:
    """Run one command line in this process, whose workspace its caller has bound. It starts no
    Host: what holds a terminal is refused before it comes here."""

    def refuse_serve(_arguments: list[str]) -> int:
        raise ValueError("a line run for another starts no Host")

    return _command(line, line, refuse_serve, partial(_bind_workspace_data_root, named=False))


def _command(
    arguments: list[str],
    line: list[str],
    serve_with: Callable[[list[str]], int],
    bind_data_root: Callable[..., Any],
) -> int:
    from alphalattice.interface.local_application.cli import main as root  # lazy: CLI dispatch

    return int(
        root(
            arguments,
            serve=serve_with,
            restore=restore,
            return_root=return_root,
            sandbox=sandbox,
            plugin=plugin,
            bind_data_root=bind_data_root,
            open_tryout_workspace=partial(_open_tryout_workspace, bind=bind_data_root),
            original_line=line,
        )
    )


def _run(line: list[str], *, example: bool, thin: bool) -> int:
    from alphalattice.interface.local_application import thin_cli  # lazy: command dispatch

    try:
        arguments = line if example else apply_data_root_option(line)
    except DataRootInvalid as error:  # refused before the thin path or any command reads it
        from alphalattice.interface.local_application.cli import refuse_usage  # lazy: refusal

        return refuse_usage(str(error))
    if not example:
        hand_on_launch()
    process_config()
    bind_data_root = partial(_bind_workspace_data_root, named=len(arguments) != len(line))
    try:
        if thin:
            try:
                if (code := thin_cli.invoke(arguments, bind_data_root=bind_data_root)) is not None:
                    return code
            except thin_cli.DeliveryLost as error:
                from alphalattice.interface.local_application.cli import (  # lazy: lost reply
                    delivery_lost,
                )

                return delivery_lost(arguments, error)
        from alphalattice.interface.local_application.native_usage import (  # lazy: full CLI
            native_host_scope,
        )

        with native_host_scope(_agent_host_profile):
            result = _command(arguments, line, serve, bind_data_root)
        sys.stdout.flush()  # noqa: TID251  # detect a closed CLI output pipe
        return result
    except thin_cli.HostStartRefusal as error:
        if error.contact is not None:
            from alphalattice.interface.local_application.cli import (  # lazy: contact refusal
                refuse_host_contact,
            )

            return refuse_host_contact(arguments, error.contact, error.workspace)
        print(json.dumps(error.answer), flush=True)
        return 2
    except WorkspaceDataRootRefusal as error:
        from alphalattice.interface.local_application.cli import (  # lazy: named root refusal
            refuse_workspace_data_root,
        )

        return refuse_workspace_data_root(arguments, error)
    except OSError as error:
        from alphalattice.interface.local_application import (  # lazy: closed-pipe diagnosis
            cli_contract,
            cli_invocation,
        )

        if not cli_invocation.closed_output_pipe(error, sys.stdout):  # noqa: TID251
            raise
        # Avoid a second flush of buffered stdout during interpreter shutdown.
        with suppress(OSError, ValueError, AttributeError), open(os.devnull, "w") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())  # noqa: TID251  # stop shutdown flush
        stderr = sys.stderr  # noqa: TID251  # CLI stderr
        try:
            print(cli_contract.worded("cli.output_pipe_closed"), file=stderr, flush=True)
        except OSError as diagnostic_error:
            if not cli_invocation.closed_output_pipe(diagnostic_error, stderr):
                raise
        return 1
    except ModuleNotFoundError as error:
        # A runtime dependency this interpreter lacks, named with the locked setup that
        # provides it; a missing product module is a broken tree and is raised as one.
        if error.name is None or error.name.split(".")[0] in {"alphalattice", "scripts"}:
            raise
        checkout_root = resolve_playpen_root(Path(__file__))
        print(
            json.dumps(
                {
                    "status": "REFUSED",
                    "failure_code": "local_runtime.dependency_unavailable",
                    "missing_module": error.name,
                    "next_action": "SYNC_LOCKED_ENVIRONMENT_AND_USE_ITS_INTERPRETER",
                    "setup_command": (
                        [
                            "uv",
                            "sync",
                            "--project",
                            str(checkout_root),
                            "--locked",
                            "--all-extras",
                        ]
                        if (checkout_root / "pyproject.toml").is_file()
                        else [
                            "uv",
                            "pip",
                            "install",
                            "--python",
                            sys.executable,
                            "alphalattice[data,data-live,live-evidence,quant,semantic]==0.3.3.1",
                        ]
                    ),
                    "interpreter": sys.executable
                    if not (checkout_root / "pyproject.toml").is_file()
                    else str(
                        checkout_root
                        / ".venv"
                        / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
                    ),
                    "claim_limit": "NO_INSTALLATION_OR_WORKSPACE_WORK_PERFORMED",
                }
            )
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
