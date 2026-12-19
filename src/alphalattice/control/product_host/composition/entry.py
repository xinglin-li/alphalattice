"""Compose the root CLI, Local Web and model sandbox for both runtime legs."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from alphalattice.capabilities.domain_contracts.project_layout import (
    DataRootInvalid,
    WorkspaceDataRootRefusal,
    apply_data_root_option,
    hand_on_launch,
    project_data_root,
    recorded_data_root,
    resolve_playpen_root,
    resolve_workspace_data_root,
)
from alphalattice.interface.local_application import thin_cli
from alphalattice.kernel import storage
from alphalattice.kernel.config import DATA_ROOT_ENV, Change, data_root, declare, override
from alphalattice.kernel.config import current as process_config

if TYPE_CHECKING:
    from alphalattice.protocols.plugin_contract.agent_host import HostProfile


def _agent_host_profile(name: str) -> HostProfile:
    from alphalattice.control.product_host.plugins.registry import (  # lazy: native CLI
        agent_host_profile,
    )

    return agent_host_profile(name)


def serve(arguments: list[str]) -> int:
    """Start the Local Web Host with its declared retrieval environment."""
    entry = argparse.ArgumentParser(add_help=False)
    entry.add_argument("--workspace", type=Path, required=True)
    entry.add_argument("--new-research", action="store_true")
    entry.add_argument("--detach", action="store_true")
    entry.add_argument("--stop-on-stdin", action="store_true")
    selected, _rest = entry.parse_known_args(arguments)

    from .web_launcher import (  # lazy: only serve prepares and launches a Host
        _refusal,
        attached_child,
        detached_refusal,
        prepare_native_threads,
        refuse_residency_setting,
    )
    from .web_launcher import main as start  # lazy: only serve starts a Host

    _bound_module(start.__module__)
    if thin_cli.configured_residency() is None:
        return refuse_residency_setting()
    if (
        selected.detach
        and (refusal := detached_refusal(selected.workspace, stop_on_stdin=selected.stop_on_stdin))
        is not None
    ):
        return refusal
    # Before anything loads numpy (the manifest read below does): OpenBLAS reads its ceiling
    # once, as it loads.
    prepare_native_threads(selected.workspace)
    from alphalattice.interface.local_application.cli_contract import refusal_words  # lazy: refusal

    from .research_workspace import (  # lazy: Host manifest
        RESEARCH_WORKSPACE_MANIFEST_NAME,
        ResearchWorkspaceError,
        read_research_workspace_manifest,
    )

    _bound_module(
        "alphalattice.interface.local_application.cli_contract",
        read_research_workspace_manifest.__module__,
    )
    try:
        manifest = (
            read_research_workspace_manifest(selected.workspace)
            if (selected.workspace / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file()
            else None
        )
    except ResearchWorkspaceError as error:
        code = str(error)
        if code != "research_workspace.manifest_before_blake3":
            raise
        words = refusal_words(code)
        return _refusal(code, words["detail"], words["next_action"])
    try:
        _require_data_root_log_schema(data_root())
    except WorkspaceDataRootRefusal as error:
        return _refusal(error.failure_code, error.detail, error.next_action)

    _install_storage_driver()

    from alphalattice.interface.local_application.retrieval_environment import (  # lazy: serve
        LOCKED_SETUP_DISCLOSURE,
        LOCKED_SETUP_WORDS,
        fill_command,
        interpreter_path,
        load,
    )

    from .first_use_road import serve_road

    _bound_module(interpreter_path.__module__, serve_road.__module__)

    # Before anything starts: the project's completed first use in another workspace is its
    # daily road, unless the person said yes to separate new research.
    if not selected.new_research and (road := serve_road(selected.workspace)) is not None:
        print(json.dumps(road))
        return 2
    arguments = [a for a in arguments if a != "--new-research"]
    interpreter = interpreter_path()
    root = resolve_playpen_root(Path(__file__))
    checkout = (root / "pyproject.toml").is_file()
    packaged = manifest is not None and manifest.evidence_review is not None
    # The Host runs in the declared retrieval environment whenever it exists, so an Evidence
    # package installed while it runs is served by it; a package with none to run in refuses.
    # An installed distribution reads the environment its setup built beside it (`load`).
    held = importlib.util.find_spec("fastembed") is not None if checkout else load()
    if not held and (packaged or (checkout and interpreter.is_file())):
        if not checkout or not interpreter.is_file():
            print(
                json.dumps(
                    {
                        "status": "REFUSED",
                        "failure_code": "local_client.retrieval_environment_required",
                        "next_action": "CREATE_DECLARED_RETRIEVAL_ENVIRONMENT",
                        "setup_command": fill_command(),
                        "network_setup_command": fill_command(offline=False),
                        "offline_setup_command": fill_command(offline=True),
                        "explanation": LOCKED_SETUP_WORDS,
                        "disclosure": LOCKED_SETUP_DISCLOSURE,
                    }
                )
            )
            return 2
        # Detach before a venv trampoline adds its own Job; that Job can mask the caller's.
        if selected.detach:
            return start(
                arguments,
                host_interpreter=interpreter,
                new_research=selected.new_research,
                native_threads_prepared=True,
            )
        # Inherit cwd/stdin/env. The workspace and input file arguments retain
        # their caller-relative meaning; no source is loaded from a sibling tree.
        # The checkout shim's sys.path bootstrap does not reach a new interpreter.
        # Give that child the same checkout source, even when its environment has
        # dependencies installed without an editable package installation.
        # Its import path is the installation's own source alone, never an inherited one.
        environment = process_config().child_environment()
        environment["PYTHONPATH"] = str(root / "src")
        return attached_child(
            [
                str(interpreter),
                "-m",
                "alphalattice.control.product_host.composition.web_launcher",
                *arguments,
            ],
            env=environment,
        )
    return (
        start(arguments, new_research=selected.new_research, native_threads_prepared=True)
        if selected.detach
        else start(arguments, own_process_tree=True, native_threads_prepared=True)
    )


def restore(
    workspace: Path,
    target: Path,
    *,
    workspace_id: str | None,
    generation_hash: str | None,
    root: Path | None,
) -> dict[str, object]:
    """Restore one backup generation from the backup root alone, with no Host."""
    _install_storage_driver()
    from alphalattice.control.product_host.storage.backup import restore_from_root

    _bound_module(restore_from_root.__module__)
    return restore_from_root(
        workspace, target, workspace_id=workspace_id, generation_hash=generation_hash, root=root
    )


def sandbox(workspace: Path, model_id: str, *, study: Path | None, keep: bool) -> dict[str, object]:
    """Try an agent's model on a copy of the workspace, at rest, and record the trial (EX).

    Its saved-object readback is shared with the checkout verification probe. Its numerical
    libraries hold the workspace's native ceiling, as a Host's do.
    """
    from .web_launcher import prepare_native_threads  # lazy: before any numerical import

    prepare_native_threads(workspace)
    _install_storage_driver()
    from .model_sandbox import run_sandbox  # lazy: a CLI call that sends no trial loads no store

    _bound_module(run_sandbox.__module__)
    answer: dict[str, object] = run_sandbox(workspace, model_id, study=study, keep=keep)
    return answer


def plugin(workspace: Path, verb: str, name: str) -> dict[str, object]:
    """Write (`new`) or verify (`verify`) a workspace plugin, with no Host and no confirmation."""
    from alphalattice.control.product_host.plugins.authoring import (  # lazy: a plugin call only
        new_plugin,
        verify_plugin,
    )

    _bound_module(new_plugin.__module__)
    answer: dict[str, object] = (new_plugin if verb == "new" else verify_plugin)(workspace, name)
    return answer


def _install_storage_driver() -> None:
    """The process's DuckDB driver, installed in the storage port before the CLI or Host opens a
    file; the thin path above loads no DuckDB."""
    from alphalattice.control.workspace_runtime import reader_threads  # lazy: past the thin path

    storage.install_driver(reader_threads.DRIVER)
    _bound_module(reader_threads.__name__)


def _bound_module(*names: str) -> None:
    from alphalattice.interface.local_application.cli_profile import note_loaded  # lazy: full CLI

    note_loaded(*names)


def main(argv: list[str] | None = None) -> int:
    """Run the declared command and return its exit status: one command, which makes one Host
    start attempt whichever path reaches it (`thin_cli.one_command`)."""
    with thin_cli.one_command():
        return _run(argv)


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


def _bind_workspace_data_root(workspace: Path, *, require_matching_override: bool) -> None:
    """Bind the same root for the caller, endpoint lookup and the Host it starts."""
    recorded = recorded_data_root(workspace)
    environ = process_config().public
    if recorded is None and os.name == "nt" and DATA_ROOT_ENV not in environ:
        # The normal root read stays on the thin client path.
        from alphalattice.interface.local_application.cli_contract import (  # lazy: fresh Codex
            agent_session,
        )

        session = agent_session(environ)
        if session is not None and session[0] == "codex":
            local = project_data_root(workspace, Path.cwd())
            if local is not None:
                declare(Change("workspace-data-root", {DATA_ROOT_ENV: str(local)}), native=True)
                return
    chosen, relocate = resolve_workspace_data_root(
        recorded, require_matching_override=require_matching_override
    )
    if recorded is None:
        return
    if relocate:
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


@contextmanager
def workspace_read_binding(workspace: Path) -> Iterator[None]:
    """Carry a workspace's root into one read and its Host launch without relocating it."""
    recorded = recorded_data_root(workspace)
    root, relocate = resolve_workspace_data_root(recorded, require_matching_override=False)
    if relocate:
        raise WorkspaceDataRootRefusal("research_workspace.data_root_missing", recorded)
    with override(Change("workspace-data-root", {DATA_ROOT_ENV: str(root)})):
        yield


def _run(argv: list[str] | None) -> int:
    line = sys.argv[1:] if argv is None else argv
    try:
        arguments = apply_data_root_option(line)
    except DataRootInvalid as error:  # refused before the thin path or any command reads it
        from alphalattice.interface.local_application.cli import refuse_usage  # lazy: refusal

        return refuse_usage(str(error))
    hand_on_launch()
    process_config()
    bind_data_root = partial(
        _bind_workspace_data_root, require_matching_override=len(arguments) != len(line)
    )
    try:
        if argv is None:
            try:
                if (code := thin_cli.invoke(arguments, bind_data_root=bind_data_root)) is not None:
                    return code
            except thin_cli.DeliveryLost as error:
                from alphalattice.interface.local_application.cli import (  # lazy: lost reply
                    delivery_lost,
                )

                return delivery_lost(arguments, error)
        from alphalattice.interface.local_application.cli import main as root  # lazy: CLI dispatch
        from alphalattice.interface.local_application.native_usage import (  # lazy: full CLI
            native_host_scope,
        )

        with native_host_scope(_agent_host_profile):
            result = int(
                root(
                    arguments,
                    serve=serve,
                    restore=restore,
                    sandbox=sandbox,
                    plugin=plugin,
                    bind_data_root=bind_data_root,
                )
            )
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
                            "alphalattice[data,data-live,live-evidence,quant,semantic]==0.2.15",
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
